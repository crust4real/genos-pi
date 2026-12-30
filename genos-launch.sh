#!/usr/bin/env bash
# Opens Gen OS full screen. Starts the local server first if it isn't running.
APP_DIR="$HOME/.local/share/genos"
PORT=8765
URL="http://localhost:$PORT/"

up() { python3 -c "import urllib.request,sys; r=urllib.request.Request('${URL}api/ping', headers={'X-GenOS':'1'}); urllib.request.urlopen(r, timeout=1)" 2>/dev/null; }

if ! up; then
  systemctl --user start genos.service 2>/dev/null
  sleep 1
  if ! up; then
    mkdir -p "$HOME/.cache"
    nohup python3 "$APP_DIR/server.py" --port "$PORT" >"$HOME/.cache/genos.log" 2>&1 &
  fi
  for _ in $(seq 1 30); do up && break; sleep 0.2; done
fi

BROWSER="$(command -v chromium-browser || command -v chromium)"
[ -n "$BROWSER" ] || { echo "Chromium is not installed" >&2; exit 1; }

# Its own profile keeps the kiosk apart from your normal browser, so the
# camera permission below applies to Gen OS only.
exec "$BROWSER" \
  --user-data-dir="$HOME/.config/genos/kiosk" \
  --kiosk --app="$URL" \
  --noerrdialogs --disable-infobars --no-first-run \
  --disable-session-crashed-bubble --disable-features=Translate \
  --password-store=basic \
  --use-fake-ui-for-media-stream \
  --overscroll-history-navigation=0
