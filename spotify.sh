#!/usr/bin/env bash
# Makes this PC a speaker in the Spotify app.
#   ./spotify.sh                 set it up (asks for a key once)
#   ./spotify.sh "Living room"   the same, with your own name for the speaker
#   ./spotify.sh search          let voice commands find songs (asks for a second key once)
#   ./spotify.sh update          get the newest version of Spotify's player
#   ./spotify.sh off             switch it off
set -e
cd "$(dirname "$(readlink -f "$0")")"
data="${XDG_DATA_HOME:-$HOME/.local/share}/now-playing-spotify"

save_name() {
  "${PYTHON:-python3}" - "$1" <<'PY'
import json, pathlib, sys
path = pathlib.Path("config.json")
cfg = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
cfg["spotify_speaker"] = sys.argv[1]
path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY
}
download() {
  case "$(uname -m)" in
    x86_64) arch=x86_64 ;; aarch64|arm64) arch=arm64 ;; armv7l) arch=arm32 ;;
    *) echo "Spotify has no version for this kind of processor ($(uname -m))."; return 1 ;;
  esac
  tmp="$(mktemp -d)"
  if curl -fsSL --proto '=https' --max-time 300 -o "$tmp/s.tar.gz" "https://soloist-builds.spotifycdn.com/soloist_release_$arch.tar.gz" \
     && tar -xzf "$tmp/s.tar.gz" -C "$tmp" && found="$(find "$tmp" -type f -name soloist | head -n 1)" && [ -n "$found" ]; then
    mkdir -p soloist
    install -m 755 "$found" soloist/soloist.new && mv -f soloist/soloist.new soloist/soloist && touch soloist/fetched
    rm -rf "$tmp"
  else
    rm -rf "$tmp"; echo "Couldn't download Spotify's player."; return 1
  fi
}

case "$1" in
  off) save_name ""; echo "Spotify speaker is off. Restart Now Playing."; exit ;;
  search)
    mkdir -p -m 700 "$data"
    echo "To find songs by voice, Spotify wants a small app of your own. It's free with Premium:"
    echo "  1. Open https://developer.spotify.com/dashboard and choose \"Create app\""
    echo "  2. Any name works. Redirect URI: http://127.0.0.1:8080/callback  API: Web API"
    echo "  3. Open its settings and copy the Client ID and the Client secret"
    echo
    read -rp "Client ID: " client
    read -rsp "Client secret (stays hidden): " secret; echo
    (umask 077; CLIENT="$client" SECRET="$secret" "${PYTHON:-python3}" - "$data/search.json" <<'PY'
import json, os, sys
keys = {"client": os.environ["CLIENT"].strip(), "secret": os.environ["SECRET"].strip()}
if not all(keys.values()):
    sys.exit("Both are needed. Nothing was saved.")
json.dump(keys, open(sys.argv[1], "w"))
PY
    )
    echo "Saved. Restart Now Playing, then try: \"Hey Computer, play some Daft Punk\"."; exit ;;
  update) download; echo "Updated. Restart Now Playing."; exit ;;
  refresh) # start.sh calls this: versions stop working after 90 days, so renew after 60
    if [ -f soloist/soloist ] && [ -z "$(find soloist/fetched -mtime -60 2>/dev/null)" ]; then
      echo "Getting the newest version of Spotify's player..."; download || true
    fi
    exit 0 ;;
esac

pid="$(cat "$data/soloist.pid" 2>/dev/null || true)"
if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
  echo "Now Playing is still running. Stop it first (Ctrl+C in its window), then run this again."; exit 1
fi
echo "Downloading Spotify's own player (Soloist) from Spotify..."
download
mkdir -p -m 700 "$data"
echo
echo "Now you need a free key from Spotify. Making one takes a Premium account:"
echo "  1. Open https://developer.spotify.com/dashboard/soloist and log in"
echo "  2. Accept the terms and generate a key"
echo "  3. Paste it here and press Enter (it stays hidden while you paste)"
echo
./soloist/soloist setup-api-key --data-dir "$data"
save_name "${1:-Now Playing}"
echo
echo "Done. Start it with: bash start.sh"
echo "Then open Spotify on your phone, tap the speaker icon and pick \"${1:-Now Playing}\"."
