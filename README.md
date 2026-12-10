# SteamVault — Steam Screenshot Manager

[![License: MIT](https://img.shields.io/badge/License-MIT-38bdf8.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Linux%20%7C%20Windows-6366f1.svg)](#install-as-a-desktop-app)

A stylish, cross-platform (**Linux** & **Windows**) desktop app for discovering, browsing, organizing, and backing up your Steam screenshots to a local/cloud-synced folder or **Google Drive**.

---

## Features

- **Automatic Steam Discovery (Linux & Windows)**
  - **Linux:** Automatically scans `~/.local/share/Steam`, `~/.steam/steam`, Flatpak, and Snap Steam directories.
  - **Windows:** Queries the Windows Registry (`HKCU\Software\Valve\Steam`, `HKLM\SOFTWARE\WOW6432Node\Valve\Steam`) and standard `Program Files` / drive locations.
  - Supports **custom Steam library paths** and **multiple Steam accounts**.
- **Lists Only Games With Screenshots**
  - Resolves game titles from local `appmanifest_*.acf` manifests, `screenshots.vdf` (`shortcutnames` for non-Steam shortcuts), and an optional locally cached Steam Store API fallback for uninstalled games.
  - Shows game cover art, blurred hero backdrops, screenshot counts, total disk usage, and exact folder locations.
- **Simple, Effective, Stylish UI**
  - Dark glassmorphic Steam-inspired interface that launches in a standalone desktop window.
  - Instant game search, sorting (Recent, Most Screenshots, Name A–Z, Largest Size), and grid density toggle (`S` / `M` / `L`).
  - Multi-select (`Shift`/`Ctrl`-click or checkboxes), full-screen lightbox (`←` / `→` / `Esc`), delete, and one-click **Open in File Manager**.
- **Zero-Setup Copy / Sync to Local or Cloud Folder**
  - Auto-detects **Google Drive for Desktop** (`G:\My Drive` on Windows), **GNOME Online Accounts Google Drive** (Linux), **OneDrive / Dropbox / Nextcloud**, and `Pictures/Steam Screenshots`.
  - Native OS folder picker (**Browse…**), automatic `<Destination>/<Game Name>/` subfolders, and duplicate skipping for fast incremental syncs.
- **Optional Direct Google Drive API Upload**
  - Connect via OAuth 2.0 (`drive.file` least-privilege scope) to upload selected screenshots or entire games directly into `Steam Screenshots/<Game Name>/` with live progress tracking.

---

## Install as a Desktop App

### Linux (Applications Menu + Dock)
```bash
chmod +x install_linux.sh
./install_linux.sh
```
Builds the standalone `SteamVault` binary, installs it to `~/.local/bin/SteamVault`, adds the icon, and registers **SteamVault** in your Applications menu (`~/.local/share/applications/steamvault.desktop`).

To uninstall:
```bash
./uninstall_linux.sh
```

### Windows (Start Menu + Desktop Shortcut)
Double-click `install_windows.bat` (or run it in PowerShell / Command Prompt). It builds `SteamVault.exe`, installs it to `%LOCALAPPDATA%\SteamVault`, and creates **Start Menu** and **Desktop** shortcuts.

---

## Standalone Background Service (Steam Deck / Headless Agent)

Want to leave SteamVault running quietly on your **Steam Deck** (including in Gaming Mode) or another PC so you can browse and download screenshots/videos from your main PC over Wi-Fi?

### Steam Deck / Linux (No `sudo` needed)
```bash
chmod +x install_service_linux.sh uninstall_service_linux.sh

# 1-click Quick Connect (read-only on your local network)
./install_service_linux.sh --name "Steam Deck"

# Or require a PIN for extra hardening
./install_service_linux.sh --name "Steam Deck" --pin 482910
```
This installs a lightweight `systemd --user` service (`steamvault-share.service`) with no GUI dependencies and starts it automatically on boot. To remove it:
```bash
./uninstall_service_linux.sh
```

### Windows (Headless Background Service)
Run `install_service_windows.bat` (optionally pass a custom port, default `8766`). It registers a hidden background startup task so the machine stays reachable on your LAN automatically.

Then open **SteamVault** on your main PC, click the **Network** icon in the top-left sidebar, and click **Quick Connect**.

### Build Standalone Binary Only
```bash
# Linux -> dist/SteamVault
.venv/bin/python build.py

# Windows -> dist\SteamVault.exe
.venv\Scripts\python.exe build.py
```
Pushing to `main` on GitHub also triggers `.github/workflows/build.yml` to build both Linux and Windows standalone executables automatically.

---

## Run from Source

### Linux
```bash
./run.sh
```

### Windows
```bat
run.bat
```

---

## Run with Docker

### Docker Compose (Recommended)
```bash
# Linux (uses ~/.local/share/Steam by default)
docker compose up -d --build

# Custom Steam / export paths
STEAM_PATH="/path/to/Steam" EXPORT_PATH="/path/to/Exports" docker compose up -d --build
```

### Docker CLI
```bash
docker build -t steamvault .

# Linux
docker run -d --name steamvault -p 8765:8765 \
  -v "$HOME/.local/share/Steam:/steam:ro" \
  -v "$HOME/Pictures/Steam Screenshots:/exports" \
  -v "$(pwd)/.data:/data" \
  steamvault

# Windows (PowerShell)
docker run -d --name steamvault -p 8765:8765 `
  -v "C:\Program Files (x86)\Steam:/steam:ro" `
  -v "$env:USERPROFILE\Pictures\Steam Screenshots:/exports" `
  -v "${PWD}\.data:/data" `
  steamvault
```

Then open **http://localhost:8765** in your browser. (`ffmpeg` is pre-installed inside the container for Steam video clip playback and MP4 export.)

---

## Optional: Direct Google Drive API Setup

If you prefer direct Google Drive API uploads instead of syncing to a local/Google Drive Desktop folder:

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create or select a project.
2. Enable the **Google Drive API**.
3. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID** and choose **Desktop app**.
4. Download the JSON file (`credentials.json`).
5. In SteamVault, click **Drive API** in the bottom-left sidebar, upload `credentials.json`, and click **Connect Google Drive**.

> Credentials and OAuth tokens are stored locally (`.data/` in dev mode, `~/.config/SteamVault` on Linux, or `%APPDATA%\SteamVault` on Windows) and are excluded from Git via `.gitignore`.

---

## Running Tests

```bash
.venv/bin/pytest -v
```

---

## License

This project is licensed under the **MIT License** — Copyright (c) 2026 **itachi1621**. See the [LICENSE](LICENSE) file for details.
