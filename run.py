#!/usr/bin/env python3
"""Cross-platform launcher for SteamVault (Steam Screenshot Manager)."""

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

import uvicorn

from app.server import app as fastapi_app


def find_open_port(host: str, preferred: int) -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if sock.connect_ex((host, port)) != 0:
                return port
    return preferred


def _find_chromium_app_browser() -> str | None:
    """Find a Chromium-based browser that supports --app=<url> standalone window mode."""
    if sys.platform == "win32":
        candidates = [
            Path_str
            for Path_str in [
                os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), r"Microsoft\Edge\Application\msedge.exe"),
                os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), r"Microsoft\Edge\Application\msedge.exe"),
                os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), r"Google\Chrome\Application\chrome.exe"),
                os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), r"Google\Chrome\Application\chrome.exe"),
                os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
                os.path.join(os.environ.get("LOCALAPPDATA", ""), r"BraveSoftware\Brave-Browser\Application\brave.exe"),
            ]
            if Path_str and os.path.isfile(Path_str)
        ]
        return candidates[0] if candidates else None

    for binary in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
        found = shutil.which(binary)
        if found:
            return found
    return None


def open_desktop_window(url: str, app_window: bool = True) -> None:
    """Open SteamVault in a standalone desktop app window (or default browser) silently."""
    try:
        if app_window:
            browser = _find_chromium_app_browser()
            if browser:
                cmd = [browser, f"--app={url}", "--window-size=1280,820"]
                kwargs: dict = {
                    "stdout": subprocess.DEVNULL,
                    "stderr": subprocess.DEVNULL,
                    "stdin": subprocess.DEVNULL,
                }
                if sys.platform != "win32":
                    kwargs["start_new_session"] = True
                subprocess.Popen(cmd, **kwargs)
                return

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
                )
            else:
                webbrowser.open(url)
    except Exception:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="SteamVault — Steam Screenshot Manager")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Preferred port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open a window automatically")
    parser.add_argument("--browser-tab", action="store_true", help="Open in a normal browser tab instead of app window")
    args = parser.parse_args()

    port = find_open_port(args.host, args.port)
    url = f"http://{args.host}:{port}"

    if not args.no_browser:
        def _open() -> None:
            time.sleep(0.8)
            open_desktop_window(url, app_window=not args.browser_tab)

        threading.Thread(target=_open, daemon=True).start()

    print(f"SteamVault running at {url}")
    print("Press Ctrl+C to stop.")
    uvicorn.run(fastapi_app, host=args.host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
