#!/usr/bin/env python3
"""Cross-platform launcher for Steam Screenshot Manager (Linux & Windows)."""

from __future__ import annotations

import argparse
import socket
import threading
import time
import webbrowser

import uvicorn


def find_open_port(host: str, preferred: int) -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if sock.connect_ex((host, port)) != 0:
                return port
    return preferred


def main() -> None:
    parser = argparse.ArgumentParser(description="Steam Screenshot Manager")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Preferred port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    args = parser.parse_args()

    port = find_open_port(args.host, args.port)
    url = f"http://{args.host}:{port}"

    if not args.no_browser:
        def _open() -> None:
            time.sleep(0.9)
            webbrowser.open(url)

        threading.Thread(target=_open, daemon=True).start()

    print(f"Steam Screenshot Manager running at {url}")
    print("Press Ctrl+C to stop.")
    uvicorn.run("app.server:app", host=args.host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
