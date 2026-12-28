#!/usr/bin/env bash
# ./start.sh                get the newest version, then start
# ./start.sh --no-update    start what is here
# ./start.sh --install      only install, don't start
# ./start.sh --demo         ./start.sh --listen mic
set -e
cd "$(dirname "$(readlink -f "$0")")"

update() {
  [ -d .git ] && command -v git >/dev/null || return 0
  local before tries=1
  before="$(git rev-parse HEAD 2>/dev/null)" || return 0
  [ -n "$NOW_PLAYING_SERVICE" ] && tries=6  # right after login the Wi-Fi may still be connecting
  while ! GIT_TERMINAL_PROMPT=0 timeout 25 git pull -q --ff-only 2>/tmp/now-playing-update.$UID; do
    tries=$((tries - 1))
    if [ $tries -le 0 ]; then
      echo "No update this time ($(tail -n 1 /tmp/now-playing-update.$UID | cut -c1-120)). Starting the version that's here."
      return 0
    fi
    sleep 4
  done
  if [ "$(git rev-parse HEAD)" != "$before" ]; then
    echo "Updated: $(git log -1 --format=%s)"
    export NOW_PLAYING_BEFORE="$before"
  fi
}

install() {
  local py=${PYTHON:-python3} want
  "$py" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null || {
    echo "Python 3.11 or newer is needed. If you have it under another name: PYTHON=python3.12 ./start.sh"; exit 1; }
  # A system update can bring a new Python, and the old packages don't work with it.
  want="$("$py" -c 'import sys; print(sys.version_info[:2])') $(pwd)"
  if [ "$(cat .venv/python.txt 2>/dev/null)" != "$want" ] || ! cmp -s requirements.txt .venv/ready.txt; then
    echo "Installing what it needs, this can take a minute..."
    [ "$(cat .venv/python.txt 2>/dev/null)" = "$want" ] || rm -rf .venv
    "$py" -m venv .venv || { echo "On Debian, Ubuntu or Mint, run first: sudo apt install python3-venv"; rm -rf .venv; exit 1; }
    .venv/bin/python -m pip install -q -r requirements.txt || return 1
    echo "$want" > .venv/python.txt
    cp requirements.txt .venv/ready.txt
  fi
  if [ -f voice/ready ] && ! cmp -s requirements-voice.txt .venv/voice.txt; then
    echo "Installing the speech software..."
    .venv/bin/python -m pip install -q -r requirements-voice.txt && cp requirements-voice.txt .venv/voice.txt
  fi
}

# In a function, because an update replaces this very file while it runs.
main() {
  local only_install="" args=()
  for a in "$@"; do
    case "$a" in
      --no-update) export NOW_PLAYING_UPDATED=1 ;;
      --install) only_install=1 ;;
      *) args+=("$a") ;;
    esac
  done
  if [ -z "$NOW_PLAYING_UPDATED" ]; then
    export NOW_PLAYING_UPDATED=1
    update
    [ -n "$NOW_PLAYING_BEFORE" ] && exec ./start.sh "$@"
  fi
  if ! install || ! .venv/bin/python server.py --check; then
    if [ -n "$NOW_PLAYING_BEFORE" ]; then
      echo "The new version doesn't start here. Going back to the one before."
      local before="$NOW_PLAYING_BEFORE"
      unset NOW_PLAYING_BEFORE
      git reset -q --keep "$before" && exec ./start.sh "$@"
    fi
    exit 1
  fi
  unset NOW_PLAYING_BEFORE
  [ -n "$only_install" ] && exit 0
  ./spotify.sh refresh
  exec .venv/bin/python server.py "${args[@]}"
}
main "$@"; exit
