#!/usr/bin/env bash
# Turns a device into a dedicated display, such as a Steam Deck in Desktop Mode:
# Now Playing starts at login, fills the screen, and the screen goes dark when it's quiet.
#   ./kiosk.sh          set it up; screen off after 10 quiet minutes
#   ./kiosk.sh 30       the same, after 30 minutes (0 = never)
#   ./kiosk.sh open     just open the page full screen
#   ./kiosk.sh off      undo it
set -e
cd "$(dirname "$(readlink -f "$0")")"
entry="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/now-playing-screen.desktop"

setting() {  # setting NAME          reads it
  .venv/bin/python - "$@" <<'PY'
import json, pathlib, sys
path = pathlib.Path("config.json")
cfg = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
if len(sys.argv) == 2:
    print(cfg.get(sys.argv[1], 8765 if sys.argv[1] == "port" else ""))
else:
    cfg[sys.argv[1]] = float(sys.argv[2])
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY
}

open_page() {
  local url="http://localhost:$(setting port)/?kiosk" app
  for _ in $(seq 180); do curl -fs -o /dev/null --max-time 2 "$url" && break; sleep 1; done
  # Its own profile, so it never mixes with a browser that is already open.
  for app in com.google.Chrome org.chromium.Chromium com.brave.Browser com.microsoft.Edge; do
    if flatpak info "$app" >/dev/null 2>&1; then
      exec flatpak run "$app" --kiosk --no-first-run --user-data-dir="$HOME/.var/app/$app/data/now-playing" "$url"
    fi
  done
  for app in google-chrome chromium chromium-browser brave-browser microsoft-edge; do
    command -v "$app" >/dev/null && exec "$app" --kiosk --no-first-run --user-data-dir="$HOME/.local/share/now-playing-browser" "$url"
  done
  command -v firefox >/dev/null && exec firefox --kiosk "$url"
  flatpak info org.mozilla.firefox >/dev/null 2>&1 && exec flatpak run org.mozilla.firefox --kiosk "$url"
  echo "No browser found. Install Google Chrome or Firefox (on a Steam Deck: from Discover), then run this again."
  exit 1
}

case "$1" in
  open) open_page ;;
  off)
    rm -f "$entry"; setting screen_off_minutes 0; ./autostart.sh off
    echo "Back to normal. Close the full screen page with Alt+F4."; exit ;;
esac
minutes="${1:-10}"
[[ "$minutes" =~ ^[0-9]+$ ]] || { echo "Usage: ./kiosk.sh [minutes | open | off]"; exit 1; }
./start.sh --install
setting screen_off_minutes "$minutes"
./autostart.sh
mkdir -p "$(dirname "$entry")"
cat > "$entry" <<DESK
[Desktop Entry]
Type=Application
Name=Now Playing screen
Exec="$PWD/kiosk.sh" open
X-GNOME-Autostart-enabled=true
DESK
echo "Done. It opens by itself at every login. Leave full screen with Alt+F4, undo with ./kiosk.sh off"
open_page
