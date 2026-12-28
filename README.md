<div align="center">
  <img src="assets/steamvault.png" alt="SteamVault Logo" width="128" height="128" />

  <h1>SteamVault</h1>
  <p><strong>A sleek, cross-platform desktop manager for Steam screenshots and Game Recording video clips.</strong></p>

  <p>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-38bdf8?style=for-the-badge" alt="MIT License" /></a>
    <img src="https://img.shields.io/badge/Platform-Linux%20%7C%20Windows%20%7C%20Android%20%7C%20Steam%20Deck-6366f1?style=for-the-badge" alt="Platforms" />
    <img src="https://img.shields.io/badge/Python-3.10%2B-0ea5e9?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+" />
    <img src="https://img.shields.io/badge/Docker-Ready-2496ed?style=for-the-badge&logo=docker&logoColor=white" alt="Docker Ready" />
    <a href="https://steamvault.zerosystems.org"><img src="https://img.shields.io/badge/Website-steamvault.zerosystems.org-0ea5e9?style=for-the-badge" alt="Website" /></a>
    <a href="https://github.com/itachi1621/SteamVault/releases"><img src="https://img.shields.io/github/v/release/itachi1621/SteamVault?style=for-the-badge&color=22c55e" alt="Latest Release" /></a>
  </p>

  <p>
    <a href="https://steamvault.zerosystems.org">Website</a> &bull;
    <a href="#-features">Features</a> &bull;
    <a href="#-how-it-works">Architecture</a> &bull;
    <a href="#-install-as-a-desktop-app">Desktop Install</a> &bull;
    <a href="#-android-companion-app">Android App</a> &bull;
    <a href="#-steam-deck--headless-background-service">Steam Deck Agent</a> &bull;
    <a href="#-docker">Docker</a> &bull;
    <a href="#-license">License</a>
  </p>
</div>

---

## ✨ Features

| | Feature | Details |
| :---: | :--- | :--- |
| 🔍 | **Automatic Steam Discovery** | Finds Steam installs automatically on Linux (`~/.local/share/Steam`, Flatpak, Snap) and Windows (Registry + `Program Files`), supporting multiple Steam accounts and custom paths. |
| 🎮 | **Games With Media Only** | Lists only games that actually have screenshots or video clips, resolving names from `appmanifest_*.acf`, `screenshots.vdf` (non-Steam shortcuts), and cached Steam Store metadata with official cover art. |
| 🎬 | **Steam Video Clips (Lossless MP4)** | Discovers Steam Game Recording clips (`.m4s` DASH segments), plays them in-app, and muxes them losslessly to `.mp4` via `ffmpeg` with zero re-encoding. |
| 📡 | **LAN Quick Connect & Steam Deck Agent** | Run a lightweight headless background service on your Steam Deck or another PC, then browse, play, and download media over Wi-Fi with 1-click Quick Connect (plus optional 6-digit PIN hardening). |
| 🖥️ | **All Machines View & Filtering** | Switch between individual machines or browse **All Machines** in one unified library, with per-machine badges and filtering. |
| 🖱️ | **Right-Click Context Menu** | Right-click any photo or video to preview, copy image to clipboard, download (`Save As`), copy to folder, open in file manager, upload to Drive, or delete. |
| 📂 | **Zero-Setup Folder Sync** | Auto-detects Google Drive for Desktop, GNOME Online Accounts Google Drive, OneDrive, Dropbox, and Pictures. Organizes by game folder and skips duplicates automatically. |
| ☁️ | **Optional Google Drive API** | Connect via OAuth 2.0 (`drive.file` least-privilege scope) for direct cloud uploads with live progress tracking. |
| 📱 | **Android Companion App** | Browse, play, and batch-download or share screenshots and MP4 clips straight from any awake PC or Steam Deck over Wi-Fi (UDP auto-discovery) or Tailscale IP. Long-press to multi-select, with a built-in GitHub Releases update checker. |
| 🔄 | **Built-In Update Checker** | Notifies you when a new GitHub Release is available and updates both the app and background sharing service in place. |

---

## 🗺️ How It Works

```mermaid
flowchart LR
    subgraph DECK["🎮 Steam Deck / Secondary PC"]
        D_STEAM["Steam Screenshots &<br/>Game Recording Clips"]
        D_SVC["SteamVault Background Service<br/>(read-only, optional PIN)"]
        D_STEAM --> D_SVC
    end

    subgraph PC["🖥️ Main PC (Linux / Windows)"]
        P_STEAM["Local Steam Library<br/>(userdata + librarycache)"]
        APP["SteamVault Desktop App<br/>(Native Window + FastAPI)"]
        P_STEAM --> APP
    end

    D_SVC <-->|"LAN UDP Discovery +<br/>HTTP Media Stream"| APP

    APP -->|"Copy / Incremental Sync"| LOCAL["📁 Local or Synced Cloud Folder<br/>(Drive Desktop, OneDrive, Pictures)"]
    APP -->|"Optional OAuth 2.0"| GDRIVE["☁️ Google Drive API"]
    APP -->|"Native Save As"| DL["⬇️ Downloads (JPG / PNG / MP4)"]
```

---

## 🚀 Install as a Desktop App

### 🐧 Linux (Applications Menu + Dock Icon)
```bash
git clone https://github.com/itachi1621/SteamVault.git
cd SteamVault
chmod +x install_linux.sh uninstall_linux.sh
./install_linux.sh
```
Installs **SteamVault** to `~/.local/bin/SteamVault` with its icon and desktop entry (`~/.local/share/applications/steamvault.desktop`), launching in a native GTK + WebKit2GTK window that exits cleanly on close.

To uninstall: `./uninstall_linux.sh`

### 🪟 Windows (Start Menu + Desktop Shortcut)
1. Download `SteamVault.exe` directly (or `SteamVault-Windows.zip`) from [steamvault.zerosystems.org](https://steamvault.zerosystems.org) / [GitHub Releases](https://github.com/itachi1621/SteamVault/releases), **or** clone the repo and double-click `install_windows.bat`.
2. Launches in a native Edge WebView2 desktop window with Start Menu and Desktop shortcuts.

---

## 📱 Android Companion App

Access screenshots and lossless Game Recording clips directly on your phone from any awake PC or Steam Deck running SteamVault - no main hub PC required.

1. Download **`SteamVault-Android.apk`** from [steamvault.zerosystems.org](https://steamvault.zerosystems.org) or [GitHub Releases](https://github.com/itachi1621/SteamVault/releases/latest) (Android 7.0+).
2. Tap **Scan Wi-Fi** to auto-discover running SteamVault hosts via UDP, or tap **Add IP / Tailscale** to connect over LAN or Tailscale (`100.x.y.z:8766`).
3. **Long-press** any screenshot or clip (or tap **Select**) to multi-select and batch **Save** to your Android gallery (`Pictures/SteamVault` and `Movies/SteamVault`) or batch **Share** straight to Discord, Messages, and other apps.
4. Built-in **Check Updates** notifies you when a new signed APK release is available.

---

## 🎮 Steam Deck / Headless Background Service

Leave a lightweight sharing agent running quietly on your **Steam Deck** (including in Gaming Mode) or another Linux/Windows machine, then pull screenshots and video clips from your main PC over your local network.

### Steam Deck / Linux (Zero `sudo`, SteamOS Safe)
```bash
git clone https://github.com/itachi1621/SteamVault.git
cd SteamVault
chmod +x install_service_linux.sh uninstall_service_linux.sh

# 1-click Quick Connect (read-only on your local LAN)
./install_service_linux.sh --name "Steam Deck"

# Optional hardening with a 6-digit PIN
./install_service_linux.sh --name "Steam Deck" --pin 482910

# Update an existing installation later
./install_service_linux.sh --update
```
Uses `requirements-agent.txt` (only `fastapi`, `uvicorn`, and `python-multipart` with no GUI packages) and installs a `systemd --user` service (`steamvault-share.service`). Remove anytime with `./uninstall_service_linux.sh`.

### Windows (Headless Background Agent)
Run `install_service_windows.bat` (optionally pass a custom port, default `8766`).

Then open **SteamVault** on your main PC, click the **Network** icon at the top of the sidebar, and click **Quick Connect**.

---

## 🐳 Docker

### Docker Compose
```bash
# Linux (defaults to ~/.local/share/Steam and ~/Pictures/Steam Screenshots)
docker compose up -d

# Custom paths
STEAM_PATH="/path/to/Steam" EXPORT_PATH="/path/to/Exports" docker compose up -d
```

### Docker CLI
Pull the prebuilt image from GitHub Container Registry (or build locally with `docker build -t steamvault .`):
```bash
docker pull ghcr.io/itachi1621/steamvault:latest

# Linux
docker run -d --name steamvault -p 8765:8765 \
  -v "$HOME/.local/share/Steam:/steam:ro" \
  -v "$HOME/Pictures/Steam Screenshots:/exports" \
  -v "$(pwd)/.data:/data" \
  ghcr.io/itachi1621/steamvault:latest

# Windows (PowerShell)
docker run -d --name steamvault -p 8765:8765 `
  -v "C:\Program Files (x86)\Steam:/steam:ro" `
  -v "$env:USERPROFILE\Pictures\Steam Screenshots:/exports" `
  -v "${PWD}\.data:/data" `
  ghcr.io/itachi1621/steamvault:latest
```
Open **http://localhost:8765** in your browser. `ffmpeg` is bundled inside the image for Steam video clip playback and MP4 export.

---

## 🛠️ Run from Source & Advanced Options

<details>
<summary><strong>💻 Run directly from source (Linux / Windows)</strong></summary>

```bash
# Linux
./run.sh

# Windows
run.bat
```

</details>

<details>
<summary><strong>📦 Build standalone executable (PyInstaller)</strong></summary>

```bash
# Linux -> dist/SteamVault
.venv/bin/python build.py

# Windows -> dist\SteamVault.exe
.venv\Scripts\python.exe build.py
```
Tagging a release (such as `v1.2.0`) automatically triggers `.github/workflows/build.yml` to build and publish `SteamVault-Linux.zip` and `SteamVault-Windows.zip` on GitHub Releases.

</details>

<details>
<summary><strong>☁️ Optional: Direct Google Drive API setup</strong></summary>

If you prefer direct Google Drive API uploads instead of syncing to a local or Google Drive Desktop folder:

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create or select a project.
2. Enable the **Google Drive API**.
3. Go to **APIs & Services > Credentials > Create Credentials > OAuth client ID** and choose **Desktop app**.
4. Download `credentials.json`.
5. In SteamVault, click **Drive API** in the bottom-left sidebar, upload `credentials.json`, and click **Connect Google Drive**.

Credentials and OAuth tokens are stored locally (`.data/` in dev mode, `~/.config/SteamVault` on Linux, or `%APPDATA%\SteamVault` on Windows) and are excluded from Git via `.gitignore`.

</details>

---

## ⌨️ Controls & Shortcuts

| Action | Shortcut / Gesture |
| :--- | :--- |
| Preview screenshot / play video | Click card |
| Select multiple items | Checkbox, `Ctrl+Click`, or `Shift+Click` (range) |
| Quick actions (copy image, download, reveal) | Right-click any card |
| Next / previous in lightbox | `←` / `→` arrow keys |
| Close lightbox or modal | `Esc` |

---

## 🧪 Running Tests

```bash
.venv/bin/pytest -v
```

---

## 📄 License

Licensed under the **MIT License**, Copyright (c) 2026 **itachi1621**. See [LICENSE](LICENSE) for full details.
