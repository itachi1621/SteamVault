#!/usr/bin/env bash
set -euo pipefail

APP_ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_ROOT"

if [ ! -d ".venv" ]; then
  echo "Setting up Python virtual environment..."
  python3 -m venv --system-site-packages .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
else
  sed -i 's/include-system-site-packages = false/include-system-site-packages = true/' .venv/pyvenv.cfg 2>/dev/null || true
  .venv/bin/pip install -q -r requirements.txt
fi

BIN_DIR="$HOME/.local/bin"
ICON_PNG_DIR="$HOME/.local/share/icons/hicolor/256x256/apps"
ICON_SVG_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
APP_DIR="$HOME/.local/share/applications"

mkdir -p "$BIN_DIR" "$ICON_PNG_DIR" "$ICON_SVG_DIR" "$APP_DIR"

# Install clean native launcher (instant launch, native GTK+WebKit2 window, exits cleanly on close)
cat > "$BIN_DIR/SteamVault" <<EOF
#!/usr/bin/env bash
exec "$APP_ROOT/.venv/bin/python" "$APP_ROOT/run.py" "\$@"
EOF
chmod +x "$BIN_DIR/SteamVault"

cp -f "$APP_ROOT/assets/steamvault.svg" "$ICON_SVG_DIR/steamvault.svg"
ICON_PATH="$ICON_SVG_DIR/steamvault.svg"
if [ -f "$APP_ROOT/assets/steamvault.png" ]; then
  cp -f "$APP_ROOT/assets/steamvault.png" "$ICON_PNG_DIR/steamvault.png"
  ICON_PATH="$ICON_PNG_DIR/steamvault.png"
fi

cat > "$APP_DIR/steamvault.desktop" <<EOF
[Desktop Entry]
Name=SteamVault
GenericName=Steam Screenshot Manager
Comment=Browse, manage, and sync your Steam screenshots and video clips
Exec=$BIN_DIR/SteamVault
Icon=$ICON_PATH
Terminal=false
Type=Application
Categories=Game;Utility;Graphics;
StartupNotify=true
StartupWMClass=steamvault
EOF

chmod +x "$APP_DIR/steamvault.desktop"
update-desktop-database "$APP_DIR" 2>/dev/null || true
gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

echo ""
echo "Installed SteamVault desktop app!"
echo "  Launcher: $BIN_DIR/SteamVault"
echo "  Icon:     $ICON_PATH"
echo "  Desktop:  $APP_DIR/steamvault.desktop"
echo "You can now launch 'SteamVault' from your Applications menu."
