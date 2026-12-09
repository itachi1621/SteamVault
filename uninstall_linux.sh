#!/usr/bin/env bash
set -euo pipefail

rm -f "$HOME/.local/bin/SteamVault"
rm -f "$HOME/.local/share/icons/hicolor/scalable/apps/steamvault.svg"
rm -f "$HOME/.local/share/icons/hicolor/256x256/apps/steamvault.png"
rm -f "$HOME/.local/share/applications/steamvault.desktop"
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

echo "SteamVault desktop app uninstalled. (Your settings in ~/.config/SteamVault were kept.)"
