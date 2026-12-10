#!/usr/bin/env python3
"""Cross-platform native desktop launcher for SteamVault (Linux & Windows)."""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from app.config import ensure_remote_pin, load_config
from app.remote_service import LanDiscoveryResponder, remote_manager
from app.server import app as fastapi_app


def _clean_subprocess_env() -> dict[str, str]:
    # PyInstaller overrides LD_LIBRARY_PATH on Linux, which breaks system binaries like xdg-open
    env = os.environ.copy()
    if getattr(sys, "frozen", False) and sys.platform != "win32":
        orig = env.get("LD_LIBRARY_PATH_ORIG")
        if orig is not None:
            env["LD_LIBRARY_PATH"] = orig
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


def _resolve_icon_path() -> str | None:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    else:
        base = Path(__file__).resolve().parent
    for rel in ("assets/steamvault.png", "assets/steamvault.svg"):
        cand = base / rel
        if cand.is_file():
            return str(cand)
    return None


def find_open_port(host: str, preferred: int) -> int:
    # bump port if 8765 is already taken so multiple instances don't collide
    for port in range(preferred, preferred + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if sock.connect_ex((host, port)) != 0:
                return port
    return preferred


def wait_for_server(host: str, port: int, timeout: float = 8.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex((host, port)) == 0:
                return True
        time.sleep(0.08)
    return False


def open_browser_fallback(url: str) -> None:
    """Fallback: open URL in the user's default browser without terminal noise."""
    try:
        if sys.platform == "win32":
            os.startfile(url)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(
                ["open", url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        else:
            opener = shutil.which("xdg-open")
            if opener:
                subprocess.Popen(
                    [opener, url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                    env=_clean_subprocess_env(),
                )
            else:
                webbrowser.open(url)
    except Exception:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="SteamVault — Steam Screenshot Manager")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Preferred port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Headless server mode (no window)")
    parser.add_argument("--browser", action="store_true", help="Open in web browser instead of native app window")
    parser.add_argument("--share-only", action="store_true", help="Run LAN sharing background service only (no GUI)")
    args = parser.parse_args()

    # headless LAN sharing daemon mode (used by systemd user service / Windows startup)
    if args.share_only:
        cfg = load_config()
        ensure_remote_pin(cfg)
        share_port = int(args.port if args.port != 8765 else cfg.get("remote_port", 8766))
        responder = LanDiscoveryResponder(
            lambda: {
                "device_name": cfg.get("device_name") or socket.gethostname() or "SteamVault",
                "port": share_port,
                "platform": sys.platform,
                "require_pin": bool(cfg.get("remote_require_pin", False)),
            }
        )
        responder.start()
        print(f"SteamVault sharing service listening on 0.0.0.0:{share_port}")
        try:
            uvicorn.run(fastapi_app, host="0.0.0.0", port=share_port, log_level="warning")
        finally:
            responder.stop()
        return

    port = find_open_port(args.host, args.port)
    url = f"http://{args.host}:{port}"

    if args.no_browser or args.browser:
        if args.browser:
            threading.Thread(
                target=lambda: (wait_for_server(args.host, port), open_browser_fallback(url)),
                daemon=True,
            ).start()
        print(f"SteamVault running at {url}")
        print("Press Ctrl+C to stop.")
        uvicorn.run(fastapi_app, host=args.host, port=port, log_level="warning")
        return

    # run uvicorn on a background thread and tie its lifetime to the webview window
    config = uvicorn.Config(fastapi_app, host=args.host, port=port, log_level="error")
    server = uvicorn.Server(config)
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    wait_for_server(args.host, port)

    # resume in-app LAN sharing if it was left enabled
    if load_config().get("remote_sharing_enabled"):
        try:
            remote_manager.start_in_app(fastapi_app)
        except Exception:
            pass

    try:
        if sys.platform != "win32" and sys.platform != "darwin":
            try:
                import gi

                gi.require_version("GLib", "2.0")
                from gi.repository import GLib

                # GNOME Wayland matches the dock icon to steamvault.desktop via prgname
                GLib.set_prgname("steamvault")
                GLib.set_application_name("SteamVault")
            except Exception:
                pass

        import webview

        webview.create_window(
            "SteamVault — Steam Screenshot Manager",
            url=url,
            width=1280,
            height=820,
            min_size=(940, 620),
            background_color="#0a0e17",
        )
        icon_path = _resolve_icon_path()
        if icon_path and sys.platform != "win32":
            webview.start(icon=icon_path)
        else:
            webview.start()
    except Exception as exc:
        print(f"Native window unavailable ({exc}); opening in browser at {url}")
        open_browser_fallback(url)
        try:
            server_thread.join()
        except KeyboardInterrupt:
            pass
    finally:
        remote_manager.stop_in_app(persist=False)
        server.should_exit = True
        server_thread.join(timeout=2.0)


if __name__ == "__main__":
    main()
