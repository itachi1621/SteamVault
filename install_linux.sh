#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "Setting up Python virtual environment..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

if ! .venv/bin/python -c "import PyInstaller" 2>/dev/null; then
  echo "Installing PyInstaller..."
  .venv/bin/pip install pyinstaller
fi

echo "Building standalone SteamVault desktop binary..."
.venv/bin/python build.py

BIN_DIR="$HOME/.local/bin"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
APP_DIR="$HOME/.local/share/applications"

mkdir -p "$BIN_DIR" "$ICON_DIR" "$APP_DIR"

cp -f "dist/SteamVault" "$BIN_DIR/SteamVault"
chmod +x "$BIN_DIR/SteamVault"
cp -f "assets/steamvault.svg" "$ICON_DIR/steamvault.svg"

cat > "$APP_DIR/steamvault.desktop" <<EOF
[Desktop Entry]
Name=SteamVault
GenericName=Steam Screenshot Manager
Comment=Browse, manage, and sync your Steam screenshots
Exec=$BIN_DIR/SteamVault
Icon=steamvault
Terminal=false
Type=Application
Categories=Game;Utility;Graphics;
StartupNotify=true
EOF

chmod +x "$APP_DIR/steamvault.desktop"
update-desktop-database "$APP_DIR" 2>/dev/null || true

echo ""
echo "Installed SteamVault!"
echo "  Binary:  $BIN_DIR/SteamVault"
echo "  Desktop: $APP_DIR/steamvault.desktop"
echo "You can now launch 'SteamVault' from your Applications menu."
