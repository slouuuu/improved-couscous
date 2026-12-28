#!/usr/bin/env bash
# Start Now Playing at login.   ./autostart.sh [--listen mic]     undo: ./autostart.sh off
set -e
here="$(dirname "$(readlink -f "$0")")"
unit="$HOME/.config/systemd/user/now-playing.service"
if [ "$1" = off ]; then
  systemctl --user disable --now now-playing.service; rm -f "$unit"; echo "Autostart is off."; exit
fi
"$here/start.sh" --install
mkdir -p "$(dirname "$unit")"
cat > "$unit" <<UNIT
[Unit]
Description=Now Playing room display
After=graphical-session.target
[Service]
Environment=NOW_PLAYING_SERVICE=1
ExecStart="$here/start.sh" $*
Restart=on-failure
RestartSec=10
[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user enable now-playing.service
systemctl --user restart now-playing.service
echo "Running now and at every login. Log: journalctl --user -u now-playing -f"
