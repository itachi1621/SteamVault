"""Check GitHub Releases for newer versions and apply updates in place."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from . import __version__
from .config import PROJECT_ROOT, load_config
from .remote_service import (
    SYSTEMD_UNIT_NAME,
    disable_os_background_service,
    enable_os_background_service,
    get_os_service_status,
)

GITHUB_REPO = "itachi1621/SteamVault"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"


def parse_version(tag: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", tag or "")
    return tuple(int(n) for n in nums) if nums else (0,)


def _install_mode() -> str:
    if getattr(sys, "frozen", False):
        return "frozen"
    if (PROJECT_ROOT / ".git").exists() and shutil.which("git"):
        return "git"
    return "source"


def _pick_asset_url(assets: list[dict[str, Any]]) -> str | None:
    wanted = "windows" if sys.platform == "win32" else "linux"
    for asset in assets:
        name = str(asset.get("name", "")).lower()
        if wanted in name and name.endswith(".zip"):
            return str(asset.get("browser_download_url", "")) or None
    return None


def check_for_update() -> dict[str, Any]:
    """Query GitHub Releases and compare the latest tag with the running version."""
    req = urllib.request.Request(
        LATEST_RELEASE_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"SteamVault/{__version__}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        return {
            "checked": False,
            "error": str(exc),
            "current_version": __version__,
            "latest_version": __version__,
            "update_available": False,
            "install_mode": _install_mode(),
        }

    tag = str(data.get("tag_name") or "").strip()
    latest_ver = tag.lstrip("vV") or __version__
    update_available = parse_version(latest_ver) > parse_version(__version__)
    assets = data.get("assets") if isinstance(data.get("assets"), list) else []

    return {
        "checked": True,
        "error": None,
        "current_version": __version__,
        "latest_version": latest_ver,
        "tag_name": tag,
        "update_available": update_available,
        "release_url": str(data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases"),
        "release_notes": str(data.get("body") or "")[:800],
        "download_url": _pick_asset_url(assets),
        "install_mode": _install_mode(),
    }


def _refresh_linux_desktop_icon(assets_dir: Path | None = None) -> bool:
    """Sync the installed Linux desktop icon and refresh GTK/GNOME icon caches."""
    if not sys.platform.startswith("linux"):
        return False

    src_dir = assets_dir or (PROJECT_ROOT / "assets")
    if not src_dir.is_dir():
        return False

    home = Path.home()
    hicolor_root = home / ".local" / "share" / "icons" / "hicolor"
    icon_png_dir = hicolor_root / "256x256" / "apps"
    icon_svg_dir = hicolor_root / "scalable" / "apps"
    app_dir = home / ".local" / "share" / "applications"
    desktop_file = app_dir / "steamvault.desktop"

    # only update user icon dirs if SteamVault was installed as a desktop app (or icon already exists)
    if not desktop_file.is_file() and not (icon_png_dir / "steamvault.png").is_file():
        return False

    updated = False
    try:
        png_src = src_dir / "steamvault.png"
        svg_src = src_dir / "steamvault.svg"
        installed_png = icon_png_dir / "steamvault.png"

        if png_src.is_file():
            icon_png_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(png_src, installed_png)
            updated = True

        if svg_src.is_file():
            icon_svg_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(svg_src, icon_svg_dir / "steamvault.svg")
            updated = True

        if updated and desktop_file.is_file():
            text = desktop_file.read_text(encoding="utf-8", errors="ignore")
            if installed_png.is_file():
                new_text = re.sub(
                    r"^Icon=.*$",
                    f"Icon={installed_png}",
                    text,
                    flags=re.MULTILINE,
                )
                if new_text != text:
                    desktop_file.write_text(new_text, encoding="utf-8")
            # bump mtime so GNOME Shell / Ubuntu Dock reloads the icon immediately
            os.utime(desktop_file, None)

        if updated:
            if shutil.which("gtk-update-icon-cache"):
                subprocess.run(
                    ["gtk-update-icon-cache", "-f", "-t", str(hicolor_root)],
                    capture_output=True,
                )
            if shutil.which("update-desktop-database") and app_dir.is_dir():
                subprocess.run(
                    ["update-desktop-database", str(app_dir)],
                    capture_output=True,
                )
    except Exception:
        return False
    return updated


def _restart_background_service_if_active() -> bool:
    """Restart the persistent LAN sharing/discovery background service if it is running."""
    cfg = load_config()
    port = int(cfg.get("remote_port", 8766))
    status = get_os_service_status(port)
    if not status.get("installed") and not status.get("active"):
        return False

    try:
        if status.get("backend") == "systemd":
            res = subprocess.run(
                ["systemctl", "--user", "restart", SYSTEMD_UNIT_NAME],
                capture_output=True,
                text=True,
            )
            return res.returncode == 0
        if status.get("backend") == "windows_startup":
            disable_os_background_service(port)
            enable_os_background_service(port)
            return True
    except Exception:
        return False
    return False


def apply_update() -> dict[str, Any]:
    """Update SteamVault via git pull (source install) or binary replacement (frozen build)."""
    info = check_for_update()
    if not info.get("checked"):
        raise RuntimeError(f"Could not check GitHub for updates: {info.get('error')}")
    if not info.get("update_available"):
        return {
            "updated": False,
            "restart_required": False,
            "message": f"You are already on the latest version (v{__version__}).",
        }

    mode = info["install_mode"]
    latest = info["latest_version"]

    if mode == "git":
        pull = subprocess.run(
            ["git", "pull", "--ff-only", "origin", "main"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
        )
        if pull.returncode != 0:
            raise RuntimeError(
                pull.stderr.strip()
                or "git pull failed (you may have uncommitted local changes)."
            )

        req_file = PROJECT_ROOT / "requirements.txt"
        if req_file.is_file():
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "-q", "-r", str(req_file)],
                cwd=str(PROJECT_ROOT),
                capture_output=True,
                text=True,
            )

        icon_refreshed = _refresh_linux_desktop_icon(PROJECT_ROOT / "assets")
        svc_restarted = _restart_background_service_if_active()
        svc_note = " Background sharing/discovery service was also restarted." if svc_restarted else ""
        return {
            "updated": True,
            "restart_required": True,
            "service_restarted": svc_restarted,
            "icon_refreshed": icon_refreshed,
            "version": latest,
            "message": f"Updated to v{latest}.{svc_note} Close and reopen SteamVault to use the new version.",
        }

    if mode == "frozen":
        download_url = info.get("download_url")
        if not download_url:
            raise RuntimeError("No matching prebuilt binary found in the latest release.")

        current_exe = Path(sys.executable).resolve()
        with tempfile.TemporaryDirectory(prefix="steamvault_update_") as tmpdir:
            tmp = Path(tmpdir)
            zip_path = tmp / "release.zip"
            req = urllib.request.Request(download_url, headers={"User-Agent": f"SteamVault/{__version__}"})
            with urllib.request.urlopen(req, timeout=120.0) as resp, zip_path.open("wb") as out_f:
                shutil.copyfileobj(resp, out_f)

            extract_dir = tmp / "extracted"
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)

            target_name = "SteamVault.exe" if sys.platform == "win32" else "SteamVault"
            matches = list(extract_dir.rglob(target_name))
            if not matches:
                raise RuntimeError(f"Downloaded archive did not contain {target_name}.")
            new_bin = matches[0]

            if sys.platform == "win32":
                # Windows locks a running .exe, so stage the new binary and swap via a detached helper script
                staged = current_exe.with_suffix(".exe.new")
                shutil.copy2(new_bin, staged)
                helper = current_exe.with_name("steamvault_finish_update.bat")
                helper.write_text(
                    "@echo off\n"
                    "timeout /t 2 /nobreak >nul\n"
                    f'move /y "{staged}" "{current_exe}" >nul\n'
                    f'start "" "{current_exe}"\n'
                    'del "%~f0"\n',
                    encoding="utf-8",
                )
                subprocess.Popen(
                    ["cmd", "/c", str(helper)],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                return {
                    "updated": True,
                    "restart_required": True,
                    "version": latest,
                    "message": f"Downloaded v{latest}. Close SteamVault now and it will automatically swap and relaunch.",
                }

            # Linux / macOS: copy alongside executable and atomically rename
            staged = current_exe.with_name(f"{current_exe.name}.new")
            shutil.copy2(new_bin, staged)
            staged.chmod(staged.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            os.replace(staged, current_exe)
            extracted_assets = next((p.parent for p in extract_dir.rglob("steamvault.png")), None)
            icon_refreshed = _refresh_linux_desktop_icon(extracted_assets)
            svc_restarted = _restart_background_service_if_active()
            svc_note = " Background sharing/discovery service was also restarted." if svc_restarted else ""
            return {
                "updated": True,
                "restart_required": True,
                "service_restarted": svc_restarted,
                "icon_refreshed": icon_refreshed,
                "version": latest,
                "message": f"Updated binary to v{latest}.{svc_note} Close and reopen SteamVault to use the new version.",
            }

    return {
        "updated": False,
        "restart_required": False,
        "release_url": info["release_url"],
        "message": f"SteamVault v{latest} is available on GitHub Releases.",
    }
