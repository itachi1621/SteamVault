#!/usr/bin/env python3
"""Build a standalone SteamVault executable for the current OS (Linux or Windows)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> None:
    sep = ";" if sys.platform == "win32" else ":"
    static_src = ROOT / "app" / "static"
    assets_src = ROOT / "assets"
    add_static = f"{static_src}{sep}app/static"
    add_assets = f"{assets_src}{sep}assets"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        "SteamVault",
        "--add-data",
        add_static,
        "--add-data",
        add_assets,
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--hidden-import",
        "tkinter",
        "--hidden-import",
        "tkinter.filedialog",
    ]

    if sys.platform == "win32":
        # Hide console window on Windows so it launches like a native desktop app
        cmd.append("--noconsole")
        ico = ROOT / "assets" / "steamvault.ico"
        if ico.is_file():
            cmd.extend(["--icon", str(ico)])

    cmd.append(str(ROOT / "run.py"))

    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=str(ROOT))

    ext = ".exe" if sys.platform == "win32" else ""
    out = ROOT / "dist" / f"SteamVault{ext}"
    print(f"\nBuild complete! Standalone executable: {out}")


if __name__ == "__main__":
    main()
