#!/usr/bin/env bash
set -euo pipefail

systemctl --user disable --now steamvault-share.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/steamvault-share.service"
systemctl --user daemon-reload 2>/dev/null || true

echo "SteamVault background service stopped and removed."
