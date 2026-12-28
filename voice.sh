#!/usr/bin/env bash
# Talk to it.   ./voice.sh                     set it up (downloads about 550 MB once)
#               ./voice.sh "hey sunny"         the same, with your own wake word
#               ./voice.sh test                see what your microphone hears
#               ./voice.sh off                 switch it off
set -e
cd "$(dirname "$(readlink -f "$0")")"
save() {
  .venv/bin/python - "$1" "$2" <<'PY'
import json, pathlib, sys
path = pathlib.Path("config.json")
cfg = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
cfg["voice"] = sys.argv[1] == "on"
if sys.argv[2]:
    cfg["wake_word"] = sys.argv[2].lower()
path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY
}
./start.sh --install --no-update
case "$1" in
  off) save off ""; echo "Voice is off. Restart Now Playing."; exit ;;
  test) exec .venv/bin/python voice.py test ;;
esac
echo "Installing the speech software..."
.venv/bin/python -m pip install -q -r requirements-voice.txt
cp requirements-voice.txt .venv/voice.txt
echo "Downloading the speech models, about 550 MB..."
.venv/bin/python voice.py setup
save on "$1"
echo
echo "Done. Check your microphone with: bash voice.sh test"
echo "Then start it with: bash start.sh, and say \"${1:-Hey Computer}\"."
