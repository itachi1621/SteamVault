# SteamVault — Steam Screenshot Manager

A stylish, cross-platform (**Linux** & **Windows**) desktop app for discovering, browsing, organizing, and backing up your Steam screenshots to a local/cloud-synced folder or **Google Drive**.

## Features

- **Automatic Steam Discovery (Linux & Windows)**:
  - **Linux**: Automatically checks `~/.local/share/Steam`, `~/.steam/steam`, Flatpak, and Snap Steam paths.
  - **Windows**: Queries the Windows Registry (`HKCU\Software\Valve\Steam`, `HKLM\SOFTWARE\WOW6432Node\Valve\Steam`) and standard `Program Files` / drive paths.
  - Supports **custom Steam paths** and **multiple Steam accounts**.
- **Lists Only Games With Screenshots**:
  - Resolves game titles from local `appmanifest_*.acf` files, `screenshots.vdf` (`shortcutnames` for non-Steam shortcuts), and an optional locally cached Steam Store API fallback for uninstalled games.
  - Displays game cover art, screenshot counts, total disk usage, and exact folder locations.
- **Zero-Setup Copy / Sync to Folder (Local or Cloud-Synced)**:
  - Auto-detects **Google Drive for Desktop** (`G:\My Drive` on Windows), **GNOME Online Accounts Google Drive** (Linux), **OneDrive / Dropbox / Nextcloud**, and `Pictures/Steam Screenshots`.
  - Includes a native OS folder picker (**Browse…**), organizes by game subfolder, and skips duplicates for fast incremental backups.
- **Optional Direct Google Drive API Upload**:
  - Connects via OAuth 2.0 (`drive.file` least-privilege scope) for direct cloud uploads without installing Drive for Desktop.
- **Installable Standalone Desktop App**:
  - Bundles into a single self-contained executable (`SteamVault` on Linux, `SteamVault.exe` on Windows) and launches in a standalone app window (no browser tabs/address bar).

## Install as a Desktop App

### Linux (Applications Menu + Dock)
```bash
./install_linux.sh
```
This builds the standalone `SteamVault` binary, installs it to `~/.local/bin/SteamVault`, adds the icon, and creates an Applications menu entry (`~/.local/share/applications/steamvault.desktop`). To uninstall: `./uninstall_linux.sh`.

### Windows (Start Menu + Desktop Shortcut)
Double-click `install_windows.bat` (or run it in PowerShell/Command Prompt). It builds `SteamVault.exe`, installs it to `%LOCALAPPDATA%\SteamVault`, and creates Start Menu and Desktop shortcuts.

### Build Standalone Binary Only
```bash
.venv/bin/python build.py   # Linux -> dist/SteamVault
.venv\Scripts\python.exe build.py   # Windows -> dist\SteamVault.exe
```
A GitHub Actions workflow in `.github/workflows/build.yml` also builds both Linux and Windows executables automatically on every push to `main`.

## Run Directly from Source

- **Linux:** `./run.sh`
- **Windows:** `run.bat`

## Running Tests

```bash
.venv/bin/pytest -v
```
