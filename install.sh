#!/usr/bin/env bash
# Gen OS installer for Raspberry Pi OS (Bookworm or later, desktop edition).
#   ./install.sh              install Gen OS and add it to the app menu
#   ./install.sh --autostart  also open Gen OS full screen every time you log in
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$HOME/.local/share/genos"
BIN_DIR="$HOME/.local/bin"
AUTOSTART=0
for arg in "$@"; do
  case "$arg" in
    --autostart) AUTOSTART=1 ;;
    -h|--help) sed -n '2,4p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 1 ;;
  esac
done

say() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

command -v python3 >/dev/null || { echo "python3 is missing: sudo apt install python3" >&2; exit 1; }
if ! command -v chromium-browser >/dev/null && ! command -v chromium >/dev/null; then
  say "Installing Chromium (asks for your password)"
  sudo apt-get update && sudo apt-get install -y chromium-browser || sudo apt-get install -y chromium
fi

say "Copying Gen OS to $APP_DIR"
rm -rf "$APP_DIR"
mkdir -p "$APP_DIR" "$BIN_DIR"
cp -r "$SRC/genos/." "$APP_DIR/"
install -m 755 "$SRC/genos-launch.sh" "$BIN_DIR/genos"

# Server as a user service, so it restarts if it ever stops.
if command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
  say "Starting the Gen OS service"
  mkdir -p "$HOME/.config/systemd/user"
  cat > "$HOME/.config/systemd/user/genos.service" <<EOF
[Unit]
Description=Gen OS shell server

[Service]
ExecStart=/usr/bin/env python3 $APP_DIR/server.py --port 8765
Restart=on-failure

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now genos.service
  systemctl --user restart genos.service
fi

say "Adding Gen OS to the app menu"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/genos.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Gen OS
Comment=Full-screen Gen OS shell
Exec=$BIN_DIR/genos
Icon=$APP_DIR/web/icon.svg
Categories=Utility;
EOF

mkdir -p "$HOME/.config/autostart"
if [ "$AUTOSTART" = 1 ]; then
  cp "$HOME/.local/share/applications/genos.desktop" "$HOME/.config/autostart/genos.desktop"
  say "Gen OS will open full screen when you log in"
else
  rm -f "$HOME/.config/autostart/genos.desktop"
fi

say "Done. Open Gen OS from the app menu, or run: genos"
say "To leave it: power button (top right) -> Exit Gen OS"
