#!/usr/bin/env bash
# Removes Gen OS. Photos in ~/Pictures/GenOS are kept.
set -u
systemctl --user disable --now genos.service 2>/dev/null
pkill -f "$HOME/.config/genos/kiosk" 2>/dev/null
pkill -f "$HOME/.local/share/genos/server.py" 2>/dev/null
# Take Gen OS's lines back out of the window settings (labwc).
[ -f "$HOME/.local/share/genos/labwc_setup.py" ] && python3 "$HOME/.local/share/genos/labwc_setup.py" remove
rm -rf "$HOME/.local/share/genos" "$HOME/.config/genos" \
       "$HOME/.local/bin/genos" "$HOME/.config/systemd/user/genos.service" \
       "$HOME/.local/share/applications/genos.desktop" "$HOME/.config/autostart/genos.desktop" \
       "$HOME/.cache/genos-apps" "$HOME/.cache/genos-apps.log" "$HOME/.cache/genos-update" \
       "$HOME/.cache/genos.log"
systemctl --user daemon-reload 2>/dev/null
[ -f /etc/systemd/system/genos-touch-guard.service ] && \
  echo "The touchscreen guard is a system service and stays. To remove it: sudo python3 /usr/local/lib/genos/touch_guard.py uninstall"
echo "Gen OS removed. Your photos in ~/Pictures/GenOS were kept."
