# SteamVault — Steam Screenshot Manager

A stylish, cross-platform (**Linux** & **Windows**) desktop web app for discovering, browsing, organizing, and uploading your Steam screenshots to **Google Drive**.

## Features

- **Automatic Steam Discovery (Linux & Windows)**:
  - **Linux**: Automatically checks `~/.local/share/Steam`, `~/.steam/steam`, Flatpak, and Snap Steam paths.
  - **Windows**: Queries the Windows Registry (`HKCU\Software\Valve\Steam`, `HKLM\SOFTWARE\WOW6432Node\Valve\Steam`) and standard `Program Files` / drive paths.
  - Supports **custom Steam paths** and **multiple Steam accounts**.
- **Lists Only Games With Screenshots**:
  - Resolves game titles from local `appmanifest_*.acf` files, `screenshots.vdf` (`shortcutnames` for non-Steam shortcuts), and an optional locally cached Steam Store API fallback for uninstalled games.
  - Displays game cover art, screenshot counts, total disk usage, and exact folder locations.
- **Simple, Effective, Stylish UI**:
  - Dark glassmorphic Steam-inspired interface with blurred game-art hero headers.
  - Search, sort (Recent, Most Shots, A–Z, Largest Size), and grid density controls (S / M / L).
  - Full-screen lightbox with keyboard navigation (`←` / `→` / `Esc`), multi-select (checkbox or `Shift`/`Ctrl`-click), local export, delete, and **Open in File Manager**.
- **Google Drive Upload**:
  - Connects via OAuth 2.0 (`drive.file` least-privilege scope).
  - Uploads selected screenshots or entire games into `Steam Screenshots/<Game Name>/` with duplicate skipping, live progress bar, and direct Drive folder link.

## Quick Start

### Linux
```bash
chmod +x run.sh
./run.sh
```

### Windows
Double-click `run.bat` or run in PowerShell / Command Prompt:
```bat
run.bat
```

### Manual (Any OS)
```bash
python3 -m venv .venv
# Linux:
.venv/bin/pip install -r requirements.txt
.venv/bin/python run.py
# Windows:
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python run.py
```

## Google Drive Setup

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create (or select) a project.
2. Enable the **Google Drive API**.
3. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID** and choose **Desktop app**.
4. Download the JSON file (`credentials.json`).
5. In SteamVault, click **Google Drive** in the bottom-left sidebar, upload `credentials.json`, and click **Connect Google Drive**.

> Credentials and OAuth tokens are stored locally in `.data/` and are excluded from Git via `.gitignore`.

## Running Tests

```bash
.venv/bin/pytest -v
```
