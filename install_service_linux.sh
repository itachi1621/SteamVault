#!/usr/bin/env bash
set -euo pipefail

# Standalone headless background service installer for Steam Deck / SteamOS / Linux.
# Installs entirely in $HOME with no sudo required, and runs in both Desktop and Gaming Mode.

APP_ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$APP_ROOT"

DEVICE_NAME="$(hostname 2>/dev/null || echo 'Steam Deck')"
PORT="8766"
PIN=""
REQUIRE_PIN="false"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --name)
      DEVICE_NAME="$2"
      shift 2
      ;;
    --port)
      PORT="$2"
      shift 2
      ;;
    --pin)
      PIN="$2"
      REQUIRE_PIN="true"
      shift 2
      ;;
    --update)
      if [ -d ".git" ]; then
        echo "Pulling latest SteamVault updates..."
        git pull --ff-only origin main
      fi
      shift
      ;;
    -h|--help)
      echo "Usage: ./install_service_linux.sh [--name \"Steam Deck\"] [--port 8766] [--pin 123456] [--update]"
      echo "  --name    Friendly name shown in SteamVault Quick Connect (default: hostname)"
      echo "  --port    LAN listening port (default: 8766)"
      echo "  --pin     Optional access PIN (if omitted, 1-click Quick Connect is enabled)"
      echo "  --update  Pull the latest code from GitHub before restarting the service"
      exit 0
      ;;
    *)
      echo "Unknown option: $1"
      exit 1
      ;;
  esac
done

if [ ! -d ".venv" ]; then
  echo "Setting up lightweight Python environment (no GUI dependencies)..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip -q
  .venv/bin/pip install -q -r requirements-agent.txt
else
  .venv/bin/pip install -q -r requirements-agent.txt
fi

# Save host sharing settings into config.json
.venv/bin/python - "$DEVICE_NAME" "$PORT" "$REQUIRE_PIN" "$PIN" <<'PY'
import sys
from app.config import ensure_remote_pin, load_config, save_config

device_name, port_s, req_pin_s, pin = sys.argv[1:5]
cfg = load_config()
cfg["device_name"] = device_name
cfg["remote_port"] = int(port_s)
cfg["remote_sharing_enabled"] = True
cfg["remote_require_pin"] = (req_pin_s == "true")
if pin:
    cfg["remote_pin"] = pin
else:
    ensure_remote_pin(cfg)
save_config(cfg)
PY

UNIT_DIR="$HOME/.config/systemd/user"
UNIT_FILE="$UNIT_DIR/steamvault-share.service"
mkdir -p "$UNIT_DIR"

cat > "$UNIT_FILE" <<EOF
[Unit]
Description=SteamVault LAN Sharing Background Service
After=network-online.target

[Service]
Type=simple
WorkingDirectory=$APP_ROOT
ExecStart=$APP_ROOT/.venv/bin/python $APP_ROOT/run.py --share-only --port $PORT
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now steamvault-share.service
loginctl enable-linger "$USER" 2>/dev/null || true

LAN_IP="$(.venv/bin/python -c 'from app.remote_service import get_lan_ips; ips = get_lan_ips(); print(ips[0] if ips else "localhost")')"

echo ""
echo "SteamVault background service is installed and running!"
echo "  Device name: $DEVICE_NAME"
echo "  LAN address: http://$LAN_IP:$PORT"
if [ "$REQUIRE_PIN" = "true" ]; then
  echo "  Security:    PIN required ($PIN)"
else
  echo "  Security:    1-click Quick Connect (read-only, no PIN)"
fi
echo ""
echo "Open SteamVault on your PC -> Network & Remote Sharing -> Quick Connect."
echo "Check status:  systemctl --user status steamvault-share.service"
echo "Uninstall:     ./uninstall_service_linux.sh"
