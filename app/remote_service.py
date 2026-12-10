"""LAN sharing server, UDP peer discovery, and OS background service control."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .config import PROJECT_ROOT, ensure_remote_pin, load_config, save_config

DISCOVERY_UDP_PORT = 47654
DISCOVERY_MAGIC = "STEAMVAULT_DISCOVER_V1"
SYSTEMD_UNIT_NAME = "steamvault-share.service"


def get_lan_ips() -> list[str]:
    """Return non-loopback IPv4 addresses for this machine."""
    ips: list[str] = []
    # UDP connect trick finds the primary outbound LAN interface without sending packets
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            primary = s.getsockname()[0]
            if primary and not primary.startswith("127."):
                ips.append(primary)
    except OSError:
        pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addr = info[4][0]
            if addr and not addr.startswith("127.") and addr not in ips:
                ips.append(addr)
    except OSError:
        pass

    return ips


def is_port_listening(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.35)
        return s.connect_ex((host, port)) == 0


class LanDiscoveryResponder:
    """Listens for UDP broadcast probes so other SteamVault instances can auto-find this host."""

    def __init__(self, get_info_fn: Any) -> None:
        self._get_info = get_info_fn
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.settimeout(0.6)
            sock.bind(("", DISCOVERY_UDP_PORT))
        except OSError:
            return

        with sock:
            while not self._stop.is_set():
                try:
                    data, addr = sock.recvfrom(1024)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if data.decode("utf-8", errors="ignore").strip() == DISCOVERY_MAGIC:
                    payload = json.dumps(self._get_info()).encode("utf-8")
                    try:
                        sock.sendto(payload, addr)
                    except OSError:
                        pass


def scan_lan_peers(timeout: float = 1.6) -> list[dict[str, Any]]:
    """Broadcast a UDP discovery probe and collect responding SteamVault hosts on the LAN."""
    found: dict[str, dict[str, Any]] = {}
    local_ips = set(get_lan_ips())

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.3)
        sock.bind(("", 0))
    except OSError:
        return []

    with sock:
        try:
            sock.sendto(DISCOVERY_MAGIC.encode("utf-8"), ("255.255.255.255", DISCOVERY_UDP_PORT))
        except OSError:
            pass

        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                data, addr = sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break

            ip = addr[0]
            if ip in local_ips or ip.startswith("127."):
                continue
            try:
                info = json.loads(data.decode("utf-8", errors="ignore"))
                port = int(info.get("port", 8766))
                url = f"http://{ip}:{port}"
                found[url] = {
                    "name": str(info.get("device_name") or f"SteamVault ({ip})"),
                    "ip": ip,
                    "port": port,
                    "url": url,
                    "platform": str(info.get("platform") or ""),
                    "require_pin": bool(info.get("require_pin", False)),
                }
            except Exception:
                continue

    return list(found.values())


# --- Persistent OS background service helpers (Linux systemd --user & Windows Startup) ---


def _systemd_available() -> bool:
    return sys.platform != "win32" and sys.platform != "darwin" and shutil.which("systemctl") is not None


def _systemd_unit_path() -> Path:
    return Path.home() / ".config" / "systemd" / "user" / SYSTEMD_UNIT_NAME


def _share_exec_command(port: int) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--share-only", "--port", str(port)]
    return [sys.executable, str(PROJECT_ROOT / "run.py"), "--share-only", "--port", str(port)]


def _windows_startup_vbs() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "SteamVaultShare.vbs"


def get_os_service_status(port: int) -> dict[str, Any]:
    """Check whether the persistent background sharing service is installed and running."""
    if _systemd_available():
        unit = _systemd_unit_path()
        installed = unit.is_file()
        active = False
        if installed:
            res = subprocess.run(
                ["systemctl", "--user", "is-active", SYSTEMD_UNIT_NAME],
                capture_output=True,
                text=True,
            )
            active = res.returncode == 0 and res.stdout.strip() == "active"
        return {
            "supported": True,
            "backend": "systemd",
            "installed": installed,
            "active": active,
        }

    if sys.platform == "win32":
        vbs = _windows_startup_vbs()
        return {
            "supported": True,
            "backend": "windows_startup",
            "installed": vbs.is_file(),
            "active": is_port_listening(port),
        }

    return {"supported": False, "backend": "in_app", "installed": False, "active": False}


def enable_os_background_service(port: int) -> dict[str, Any]:
    """Install and start the persistent background sharing service (survives closing the GUI)."""
    cmd = _share_exec_command(port)

    if _systemd_available():
        unit_path = _systemd_unit_path()
        unit_path.parent.mkdir(parents=True, exist_ok=True)
        exec_line = " ".join(f'"{part}"' if " " in part else part for part in cmd)
        unit_text = (
            "[Unit]\n"
            "Description=SteamVault Remote LAN Sharing Service\n"
            "After=network-online.target\n\n"
            "[Service]\n"
            "Type=simple\n"
            f"WorkingDirectory={PROJECT_ROOT}\n"
            f"ExecStart={exec_line}\n"
            "Restart=on-failure\n"
            "RestartSec=3\n\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )
        unit_path.write_text(unit_text, encoding="utf-8")
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
        res = subprocess.run(
            ["systemctl", "--user", "enable", "--now", SYSTEMD_UNIT_NAME],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or "Failed to enable systemd user service")
        return get_os_service_status(port)

    if sys.platform == "win32":
        vbs_path = _windows_startup_vbs()
        vbs_path.parent.mkdir(parents=True, exist_ok=True)
        # launch hidden so no console window pops up on login
        escaped_cmd = " ".join(f'""{p}""' for p in cmd)
        vbs_path.write_text(
            'Set sh = CreateObject("WScript.Shell")\n'
            f'sh.Run "{escaped_cmd}", 0, False\n',
            encoding="utf-8",
        )
        if not is_port_listening(port):
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(cmd, creationflags=creationflags)
            time.sleep(0.6)
        return get_os_service_status(port)

    raise RuntimeError("Persistent OS background service is only supported on Linux (systemd) and Windows.")


def disable_os_background_service(port: int) -> dict[str, Any]:
    """Stop and disable the persistent background sharing service."""
    if _systemd_available():
        subprocess.run(["systemctl", "--user", "disable", "--now", SYSTEMD_UNIT_NAME], capture_output=True)
        unit_path = _systemd_unit_path()
        if unit_path.is_file():
            unit_path.unlink()
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
        return get_os_service_status(port)

    if sys.platform == "win32":
        vbs_path = _windows_startup_vbs()
        if vbs_path.is_file():
            vbs_path.unlink()
        # stop any running --share-only background python/exe process
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*--share-only*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }",
            ],
            capture_output=True,
        )
        return get_os_service_status(port)

    return get_os_service_status(port)


class RemoteSharingManager:
    """Coordinates both the in-app LAN sharing server and the optional persistent OS background service."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._server: Any = None
        self._server_thread: threading.Thread | None = None
        self._responder: LanDiscoveryResponder | None = None
        self._active_port: int | None = None

    def _discovery_payload(self) -> dict[str, Any]:
        cfg = load_config()
        return {
            "device_name": cfg.get("device_name") or socket.gethostname() or "SteamVault",
            "port": int(cfg.get("remote_port", 8766)),
            "platform": sys.platform,
            "require_pin": bool(cfg.get("remote_require_pin", False)),
        }

    def start_in_app(self, fastapi_app: Any) -> dict[str, Any]:
        """Start the LAN sharing listener inside the current process."""
        import uvicorn

        cfg = load_config()
        ensure_remote_pin(cfg)
        port = int(cfg.get("remote_port", 8766))

        with self._lock:
            if self._server_thread and self._server_thread.is_alive() and self._active_port == port:
                return self.get_status()

            # if the persistent OS background service is already listening on this port, don't conflict
            if is_port_listening(port):
                return self.get_status()

            config = uvicorn.Config(fastapi_app, host="0.0.0.0", port=port, log_level="error")
            server = uvicorn.Server(config)
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            self._server = server
            self._server_thread = thread
            self._active_port = port

            if not self._responder:
                self._responder = LanDiscoveryResponder(self._discovery_payload)
            self._responder.start()

        # brief wait so status reflects the bound port
        for _ in range(15):
            if is_port_listening(port):
                break
            time.sleep(0.08)

        cfg["remote_sharing_enabled"] = True
        save_config(cfg)
        return self.get_status()

    def stop_in_app(self, persist: bool = True) -> dict[str, Any]:
        with self._lock:
            if self._server is not None:
                self._server.should_exit = True
                if self._server_thread:
                    self._server_thread.join(timeout=2.0)
                self._server = None
                self._server_thread = None
                self._active_port = None
            if self._responder:
                self._responder.stop()
                self._responder = None

        if persist:
            cfg = load_config()
            cfg["remote_sharing_enabled"] = False
            save_config(cfg)
        return self.get_status()

    def get_status(self) -> dict[str, Any]:
        cfg = load_config()
        pin = ensure_remote_pin(cfg)
        port = int(cfg.get("remote_port", 8766))
        ips = get_lan_ips()
        os_svc = get_os_service_status(port)
        in_app_running = bool(self._server_thread and self._server_thread.is_alive())
        listening = in_app_running or os_svc.get("active", False) or is_port_listening(port)

        return {
            "enabled": listening,
            "in_app_running": in_app_running,
            "os_service": os_svc,
            "port": port,
            "require_pin": bool(cfg.get("remote_require_pin", False)),
            "pin": pin,
            "device_name": cfg.get("device_name") or socket.gethostname() or "SteamVault",
            "lan_ips": ips,
            "urls": [f"http://{ip}:{port}" for ip in ips],
            "peers": cfg.get("remote_peers", []),
        }


remote_manager = RemoteSharingManager()
