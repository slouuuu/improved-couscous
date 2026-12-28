# Now Playing

Shows the current song, cover and time-synced lyrics on a screen in your room. No Spotify needed.

## Start on Linux

Needs git, Python 3.11+ and a normal desktop session (GNOME, KDE, ...). On Debian, Ubuntu or Mint also `sudo apt install python3-venv`.

```
git clone https://github.com/slouuuu/improved-couscous.git ~/now-playing
cd ~/now-playing
./start.sh                # http://localhost:8765
./start.sh --demo         # invented songs
./start.sh --listen mic   # also recognise music in the room
./autostart.sh            # start at login (takes --listen mic too; "off" undoes it)
```

**Updates:** every start pulls the newest version from GitHub first. If a new version doesn't load on your device, it goes back to the one before. Without internet it starts what is there. `--no-update` skips it. Settings, timers, keys and speech models stay on the device and are never part of the repo.

## Steam Deck and other dedicated displays

In Desktop Mode, with Chrome or Firefox installed:

```
git clone https://github.com/slouuuu/improved-couscous.git ~/now-playing
~/now-playing/kiosk.sh          # screen off after 10 quiet minutes
~/now-playing/kiosk.sh 30       # or after 30; 0 = never
~/now-playing/kiosk.sh off      # undo
```

It then starts at every login, full screen. Music, the wake word, an alarm or a touch turns the screen back on. The device itself stays awake, or Spotify and alarms couldn't reach it. Nothing is installed into the system, so SteamOS updates don't break it.

**Power:** half a minute after the music stops, the page stops drawing, which takes its processor use to about zero. The wake word is the only thing that keeps working all the time; `./voice.sh off` saves that too.

To see it on other devices with a firewall running, let your home network in (change the range if yours isn't 192.168.x.x):

```
# ufw (Ubuntu, Mint)
sudo ufw allow from 192.168.0.0/16 to any port 8765 proto tcp
# firewalld (Fedora, openSUSE)
sudo firewall-cmd --permanent --add-port=8765/tcp && sudo firewall-cmd --reload
```

If a player isn't noticed, check that `playerctl -a metadata` lists it. mpv needs the `mpv-mpris` plugin.

## Start on Windows

Install Python 3.11+ from python.org and Git from git-scm.com, clone the repo, then double-click `try the demo.bat`, `start.bat` or `start with microphone.bat`. Allow **private networks** if the firewall asks. For autostart, press Win+R, enter `shell:startup`, and put a shortcut to `start.bat` there.

## Screens

Open http://localhost:8765 on the PC, or on another device the "phone/tablet/TV" address that the program prints. Use the button in the top corner for full screen.

## As a Spotify speaker (Linux)

Pick this PC as the playing device in the Spotify app on your phone:

```
./spotify.sh                 # once; downloads Spotify's own player and asks for a key
./spotify.sh "Living room"   # the same, with your own name for the speaker
./spotify.sh off             # switch it off again
```

The key is free but needs a Premium account: https://developer.spotify.com/dashboard/soloist. It is stored in `~/.local/share/now-playing-spotify`; keep it to yourself. The phone must be on the same network the first time. Spotify's player stops working 90 days after it was built, so `start.sh` fetches a new one from Spotify every 60 days.

## Touch, mouse and keys

- Tap the screen or move the mouse to show the buttons. They hide again after a few seconds.
- Swipe left or right for the next or previous song.
- Tap a lyric line to jump there. Drag or scroll the lyrics to look around first.
- Drag the progress bar to move through the song.
- Keys: Space, left/right for 5 seconds, N and P for next and previous, F for full screen.

This works for apps on the PC that allow it and for the Spotify speaker, not for music heard through the microphone. Anyone on your Wi-Fi who opens the page can use it too; set `touch_controls` to `false` if you don't want that.

## Voice (Linux)

```
./voice.sh                 # once; downloads about 550 MB
./voice.sh "hey sunny"     # the same, with your own wake word
./voice.sh test            # see what your microphone hears
./voice.sh off
./spotify.sh search        # needed for "play some Daft Punk"
```

Say "Hey Computer", then for example:

- "play Bohemian Rhapsody by Queen", "play some jazz", "play the album Discovery", "add Get Lucky to the queue"
- "pause", "skip", "go back", "what song is this", "turn it down", "volume 30", "shuffle on"
- "set a pasta timer for ten minutes", "how much time is left", "cancel the timer"
- "wake me up at half past seven", "when is my alarm", "snooze"; just "stop" while something rings
- "what time is it", "will it rain tonight", "what's the weather tomorrow"

It understands English. Listening and speaking happen on this PC and nothing you say is sent anywhere; only the song name goes to Spotify when you ask for one. It uses about 1 GB of memory. With loud music, speak up, or use the microphone button that appears when you touch the screen. Alarms ring from this PC, so it has to be on and awake.

Settings in `config.json`: `voice`, `wake_word`, and `speak` (`false` answers only on screen).

## The clock

When nothing plays, the page shows the date, the time and the weather. Add `?clock` to the address to keep the clock up even while music plays. Weather comes from Open-Meteo, which gets the name and position of the town and nothing else.

## What it can see

- Any app or browser tab on the PC
- Anything else in the room (Bluetooth speaker, vinyl, radio), with the microphone option

With the microphone on, the PC records 12 seconds at a time, only while nothing plays on the PC. A sound fingerprint goes to Shazam; the recording itself stays on the PC. This uses an unofficial Shazam library, so it could stop working one day.

## Settings (`config.json`, created on first start)

- `city`: your town for the weather. Empty means the city of your time zone
- `spotify_speaker`: name in the Spotify app, empty for off. Set it with `./spotify.sh`
- `listen`: `"off"`, `"mic"`, or `"pc"` (recognise the PC's own sound, for apps that don't report what they play)
- `lyrics_offset`: seconds; `0.5` shows lyrics half a second earlier, `-0.5` later
- `keep_screen_minutes`: how long the song stays up after you pause
- `screen_off_minutes`: turn the display off after this many quiet minutes; `0` = never. `./kiosk.sh` sets it
- `guess_word_timing`: `false` lights up whole lines when there are no real word times
- `touch_controls`: `false` turns the buttons and gestures off
- `ignore_apps`: parts of app names to ignore, e.g. `["firefox"]`
- `port`: change it if 8765 is taken

## Limits

- The PC has to be on.
- Lyrics come from LRCLIB. Songs uploaded with word timing are exact; for the rest, the line timing is real and the words inside it are estimated. The log says which one you got.

Background: Kawarp by Better Lyrics (MIT, `web/kawarp/LICENSE`). Lyrics animation inspired by Spicy Lyrics; the code is written from scratch.

Font: Figtree (SIL Open Font License, `web/fonts/OFL.txt`).
