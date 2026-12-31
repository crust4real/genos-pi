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
if ! command -v chromium >/dev/null && ! command -v chromium-browser >/dev/null; then
  say "Installing Chromium (asks for your password)"
  sudo apt-get update || say "apt-get update failed; trying with the package lists already on this Pi"
  # Raspberry Pi OS trixie ships the current build as "chromium"; bookworm as "chromium-browser".
  # LC_ALL=C keeps the "Candidate:" label in English; no grep -q, so apt-cache isn't cut off mid-write under pipefail.
  if LC_ALL=C apt-cache policy chromium 2>/dev/null | grep 'Candidate:.*rpt' >/dev/null; then PKG=chromium; else PKG=chromium-browser; fi
  sudo apt-get install -y "$PKG" || sudo apt-get install -y chromium
fi

say "Copying Gen OS to $APP_DIR"
rm -rf "$APP_DIR"
mkdir -p "$APP_DIR" "$BIN_DIR"
cp -r "$SRC/genos/." "$APP_DIR/"
install -m 755 "$SRC/genos-launch.sh" "$BIN_DIR/genos"

# The server starts with Gen OS, inside the desktop session (see genos-launch.sh).
# Remove the systemd service older versions used, and stop any old server.
WAS_RUNNING=0
pgrep -f "$APP_DIR/server.py" >/dev/null 2>&1 && WAS_RUNNING=1
if command -v systemctl >/dev/null; then
  systemctl --user disable --now genos.service >/dev/null 2>&1 || true
  rm -f "$HOME/.config/systemd/user/genos.service"
  systemctl --user daemon-reload >/dev/null 2>&1 || true
fi
pkill -f "$APP_DIR/server.py" 2>/dev/null || true
if [ "$WAS_RUNNING" = 1 ]; then
  say "Restarting the Gen OS server with the new version"
  mkdir -p "$HOME/.cache"
  nohup python3 "$APP_DIR/server.py" --port 8765 >"$HOME/.cache/genos.log" 2>&1 &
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

# Real touch instead of mouse emulation for a touchscreen Gen OS hasn't set
# before (so a swipe scrolls in every app), title bars with a close button on
# Android (Waydroid) windows, and finger-sized title bar buttons.
say "Setting up touch: real touch for apps, title bars for Android windows"
python3 "$APP_DIR/labwc_setup.py" apply || say "Couldn't change the window settings; Gen OS works without them"

# The touchscreen guard is a system service an admin installs once (see
# touch_guard.py). An update never touches it; it only says when it has a newer one.
if [ -f /etc/systemd/system/genos-touch-guard.service ] && ! cmp -s "$APP_DIR/touch_guard.py" /usr/local/lib/genos/touch_guard.py; then
  say "This update has a newer touchscreen guard. To use it: sudo python3 $APP_DIR/touch_guard.py install"
fi

mkdir -p "$HOME/.config/autostart"
if [ "$AUTOSTART" = 1 ]; then
  cp "$HOME/.local/share/applications/genos.desktop" "$HOME/.config/autostart/genos.desktop"
  say "Gen OS will open full screen when you log in"
else
  rm -f "$HOME/.config/autostart/genos.desktop"
fi

say "Done. Open Gen OS from the app menu, or run: genos"
say "To leave it: power button (top right) -> Exit Gen OS"
