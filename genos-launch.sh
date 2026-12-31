#!/usr/bin/env bash
# Opens Gen OS full screen. Starts the local server first, inside this desktop
# session so apps it opens can show their windows, and replaces a server left
# over from an older version.
APP_DIR="$HOME/.local/share/genos"
PORT=8765
URL="http://localhost:$PORT/"
WANT="$(cat "$APP_DIR/VERSION" 2>/dev/null)"

running_version() {
  python3 - "$URL" <<'EOF' 2>/dev/null
import json, sys, urllib.request
req = urllib.request.Request(sys.argv[1] + "api/ping", headers={"X-GenOS": "1"})
print(json.load(urllib.request.urlopen(req, timeout=1)).get("version", "old"))
EOF
}

start_server() {
  # An older install ran the server as a systemd service, outside the desktop session.
  systemctl --user disable --now genos.service >/dev/null 2>&1
  pkill -f "$APP_DIR/server.py" 2>/dev/null
  sleep 0.3
  mkdir -p "$HOME/.cache"
  nohup python3 "$APP_DIR/server.py" --port "$PORT" >"$HOME/.cache/genos.log" 2>&1 &
  for _ in $(seq 1 40); do [ -n "$(running_version)" ] && return; sleep 0.2; done
  echo "Gen OS server didn't start; see ~/.cache/genos.log" >&2
}

[ "$(running_version)" = "$WANT" ] || start_server

BROWSER="$(command -v chromium || command -v chromium-browser)"
[ -n "$BROWSER" ] || { echo "Chromium is not installed" >&2; exit 1; }

# On a Wayland desktop (Raspberry Pi OS's labwc), always run Chromium as a
# Wayland app. Started from a terminal or over SSH (XDG_SESSION_TYPE missing or
# "tty", WAYLAND_DISPLAY maybe missing), Chromium picks X11, and through
# Xwayland touch lags and the window is drawn twice. Chromium finds the
# compositor through XDG_RUNTIME_DIR, so that is exported along with the flag.
RT="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -z "$WAYLAND_DISPLAY" ]; then
  for s in "$RT"/wayland-*; do [ -S "$s" ] && { WAYLAND_DISPLAY="${s##*/}"; break; }; done
fi
PLATFORM=()
case "$WAYLAND_DISPLAY" in
  "") ;;
  /*) [ -S "$WAYLAND_DISPLAY" ] && { export WAYLAND_DISPLAY; PLATFORM=(--ozone-platform=wayland); } ;;
  *) [ -S "$RT/$WAYLAND_DISPLAY" ] && { export XDG_RUNTIME_DIR="$RT" WAYLAND_DISPLAY; PLATFORM=(--ozone-platform=wayland); } ;;
esac

# Its own profile keeps the kiosk apart from your normal browser, so the
# camera permission below applies to Gen OS only.
exec "$BROWSER" "${PLATFORM[@]}" \
  --user-data-dir="$HOME/.config/genos/kiosk" \
  --kiosk --app="$URL" \
  --noerrdialogs --disable-infobars --no-first-run \
  --disable-session-crashed-bubble --disable-features=Translate \
  --password-store=basic \
  --use-fake-ui-for-media-stream \
  --overscroll-history-navigation=0 \
  --disable-pinch
