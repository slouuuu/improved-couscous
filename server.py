"""Now Playing: a room display for whatever music is on.   python server.py --help"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import ipaddress
import json
import logging
import signal
import socket
import sys
import time
from pathlib import Path

import aiohttp
from aiohttp import web

from lyrics import Lookup, finish
from assistant import Assistant
from sources import DemoSource, EarSource, LinuxSource, PcSource, Track, demo_lines
from screen import Screen
from spotify import Search, SpotifySource
from timers import Timers
from voice import Voice
from weather import Weather

HERE = Path(__file__).parent
log = logging.getLogger("server")
DEFAULTS = {
    "port": 8765,
    "listen": "off",
    "city": "",
    "spotify_speaker": "",
    "lyrics_offset": 0.0,
    "keep_screen_minutes": 3,
    "screen_off_minutes": 0,
    "ignore_apps": [],
    "touch_controls": True,
    "guess_word_timing": True,
    "voice": False,
    "wake_word": "hey computer",
    "speak": True,
}


def my_address() -> str:
    """This PC's address on the home network."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # sends nothing; only asks which way out
            return s.getsockname()[0]
        except OSError:
            return "localhost"


def choose(sources: list) -> Track | None:
    """First source that is playing; otherwise the first that is paused."""
    tracks = [t for t in (s.current for s in sources) if t]
    return next((t for t in tracks if t.playing), tracks[0] if tracks else None)


def at_home(host: str) -> bool:
    """Is the page opened by this PC's own address? A website posing as us would use its own name."""
    name = host.rsplit(":", 1)[0].strip("[]").lower()
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return "." not in name or name.endswith((".local", ".lan", ".home", ".box", ".internal", ".home.arpa"))


class Server:
    def __init__(self, cfg: dict, demo: bool):
        self.cfg, self.demo = cfg, demo
        self.clients: set[web.WebSocketResponse] = set()
        self.track: Track | None = None
        self.message: dict = {"type": "idle"}
        self.arts: dict[str, tuple[bytes, str]] = {}  # the last few covers
        self.weather: Weather | None = None
        self.details: asyncio.Task | None = None
        self.sources: list = []
        self.wake = asyncio.Event()
        self.speaker: SpotifySource | None = None
        self.search: Search | None = None
        self.voice: Voice | None = None
        self.screen: Screen | None = None
        self.fronts: dict[web.WebSocketResponse, bool] = {}  # pages on this device: in front?
        self.timers = Timers(HERE / "timers.json", self.timers_changed)

    # ---- the loop that decides what is on screen

    async def watch(self) -> None:
        last_pos = (0.0, 0.0, None)  # position, when, playing
        paused_since = 0.0
        while True:
            new = choose(self.sources)
            if new and not new.playing:
                paused_since = paused_since or time.monotonic()
                if time.monotonic() - paused_since > 60 * self.cfg["keep_screen_minutes"]:
                    new = None
            else:
                paused_since = 0.0

            changed = (new.key if new else None) != (self.track.key if self.track else None)
            old_art = self.track.art_bytes if self.track else b""
            self.track = new
            if new is None:
                if changed:
                    if self.details:
                        self.details.cancel()
                    self.message = {"type": "idle"}
                    await self.send(self.message)
                    await self.send_info()
            else:
                if changed:
                    log.info("Now playing: %s, %s (%s)", new.title, new.artist or "unknown", new.source)
                    if self.details:
                        self.details.cancel()
                    self.message = self.describe(new)
                    await self.send({**self.message, **self.clock(new)})
                    self.details = asyncio.create_task(self.look_up(new))
                elif new.art_bytes and new.art_bytes != old_art:
                    self.set_art(new.art_bytes)
                    await self.send({**self.message, **self.clock(new)})
                expected = last_pos[0] + (time.monotonic() - last_pos[1] if last_pos[2] else 0)
                drift = abs(expected - new.now())
                if changed or drift > 0.3 or last_pos[2] != new.playing or time.monotonic() - last_pos[1] > 5:
                    last_pos = (new.now(), time.monotonic(), new.playing)
                    await self.send({"type": "clock", **self.clock(new)})
            try:
                await asyncio.wait_for(self.wake.wait(), 0.5)
            except TimeoutError:
                pass
            self.wake.clear()

    def paused(self) -> Track | None:
        """Something that can be resumed, even if it already left the screen."""
        return choose(self.sources)

    async def control(self, t: Track, what: str, position: float = 0.0) -> bool:
        source = next((s for s in self.sources if s.name == t.source), None)
        if source is None or not hasattr(source, "control"):
            return False
        try:
            await source.control(what, max(position, 0.0))
        except Exception as e:
            log.info("The player ignored \"%s\": %s", what, str(e) or type(e).__name__)
            return False
        finally:
            self.wake.set()
        return True

    def timers_changed(self) -> None:
        if self.screen and self.timers.ringing:
            self.screen.poke()
        if self.clients:
            asyncio.ensure_future(self.send(self.timers.message()))

    def info(self) -> dict:
        return {"type": "info", "weather": self.weather.current if self.weather else None, "voice": bool(self.voice)}

    async def send_info(self) -> None:
        await self.send(self.info())

    def clock(self, t: Track) -> dict:
        return {"position": t.now() + self.cfg["lyrics_offset"], "playing": t.playing, "duration": t.duration,
                "can": t.can if self.cfg["touch_controls"] else ()}

    def describe(self, t: Track) -> dict:
        message = {
            "type": "track", "key": t.key, "title": t.title, "artist": t.artist,
            "album": t.album, "source": t.source, "art": "", "lines": [],
        }
        if t.art_bytes:
            self.message = message
            self.set_art(t.art_bytes)
        return message

    def set_art(self, data: bytes) -> None:
        kind = "image/png" if data[:4] == b"\x89PNG" else "image/svg+xml" if data[:4] == b"<svg" else "image/webp" if data[8:12] == b"WEBP" else "image/jpeg"
        name = hashlib.sha1(data).hexdigest()[:16]
        self.arts.pop(name, None)
        self.arts[name] = (data, kind)
        for old in list(self.arts)[:-4]:
            del self.arts[old]
        self.message["art"] = f"/art/{name}"

    async def look_up(self, t: Track) -> None:
        """Lyrics and cover arrive after the title is already on screen."""

        async def lines() -> None:
            if self.demo:
                found = demo_lines() if "Radio" in t.title else []
            elif not t.timed:
                return
            else:
                found = await self.lookup.lyrics(t.title, t.artist, t.album, t.duration)
            real = any("words" in l for l in found)
            log.info("Lyrics: %s", f"{len(found)} lines, {'real' if real else 'no'} word timing" if found else "none found")
            self.message["lines"] = finish(found, self.cfg["guess_word_timing"])

        async def cover() -> None:
            if self.message["art"]:
                return
            url = t.art_url
            if not url:
                await asyncio.sleep(2)  # the PC's own cover may still arrive
                if self.message["art"]:
                    return
                url = await self.lookup.cover(t.title, t.artist)
            if url:
                async with self.http.get(url, timeout=aiohttp.ClientTimeout(total=15)) as r:
                    r.raise_for_status()
                    if r.content_type.startswith("image/"):
                        self.set_art(await r.content.read())

        async def attempt(job, what: str) -> None:
            for wait in (4, 15, 0):
                try:
                    await job()
                    if self.track and self.track.key == t.key:
                        await self.send({**self.message, **self.clock(self.track)})
                    return
                except (aiohttp.ClientError, TimeoutError, ValueError) as e:
                    log.info("Fetching the %s failed: %s", what, str(e) or type(e).__name__)
                    await asyncio.sleep(wait)

        await asyncio.gather(attempt(lines, "lyrics"), attempt(cover, "cover"))

    # ---- talking to the screens

    async def send(self, message: dict) -> None:
        if self.screen and message["type"] == "voice":
            self.screen.poke()
        for ws in list(self.clients):
            try:
                await asyncio.wait_for(ws.send_json(message), 3)
            except Exception:
                self.clients.discard(ws)

    async def on_socket(self, request: web.Request) -> web.WebSocketResponse:
        origin = request.headers.get("Origin", "")
        if (origin and origin.split("://")[-1] != request.host) or not at_home(request.host):
            raise web.HTTPForbidden()  # other websites don't get to see what you play
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        first = {**self.message, **self.clock(self.track)} if self.track else self.message
        await ws.send_json(self.info())
        await ws.send_json(first)
        await ws.send_json(self.timers.message())
        self.clients.add(ws)
        try:
            async for m in ws:
                if m.type == aiohttp.WSMsgType.TEXT:
                    if m.data.startswith('{"front"'):
                        self.on_front(ws, request, m.data)
                    else:
                        await self.on_touch(m.data)
        finally:
            self.clients.discard(ws)
            self.fronts.pop(ws, None)
        return ws

    def on_front(self, ws: web.WebSocketResponse, request: web.Request, text: str) -> None:
        """A page says whether it is in front, and that someone touched it."""
        try:
            m = json.loads(text)
        except ValueError:
            return
        if request.remote in ("127.0.0.1", "::1"):
            self.fronts[ws] = bool(m.get("front"))
            if self.screen and m.get("touched"):
                self.screen.poke()

    async def on_touch(self, text: str) -> None:
        """A screen asks to pause, skip or jump. Goes to whatever player is on screen."""
        try:
            ask = json.loads(text)
            what, position = ask["do"], float(ask.get("position", 0)) - self.cfg["lyrics_offset"]
        except (ValueError, TypeError, KeyError, AttributeError):
            return
        if what in ("ring_stop", "ring_snooze", "listen"):
            if what == "ring_stop":
                self.timers.stop()
            elif what == "ring_snooze":
                self.timers.snooze(540)
            elif self.voice and self.voice.on:
                self.voice.tapped.set()
            return
        if what == "timer_cancel":
            self.timers.remove([i for i in self.timers.of("timer") if i["id"] == ask.get("id")])
            return
        t = self.track
        if not t or not self.cfg["touch_controls"] or {"pause": "play"}.get(what, what) not in t.can:
            return
        await self.control(t, what, position)

    async def on_art(self, request: web.Request) -> web.Response:
        if request.match_info["name"] not in self.arts:
            raise web.HTTPNotFound()
        data, kind = self.arts[request.match_info["name"]]
        return web.Response(body=data, content_type=kind, headers={"Cache-Control": "max-age=86400"})

    async def on_page(self, _request: web.Request) -> web.FileResponse:
        return web.FileResponse(HERE / "web" / "index.html", headers={"Cache-Control": "no-cache"})

    # ---- start

    async def run(self) -> None:
        app = web.Application()
        app.router.add_get("/", self.on_page)
        app.router.add_get("/ws", self.on_socket)
        app.router.add_get("/art/{name}", self.on_art)
        app.router.add_static("/static", HERE / "web")

        async def fresh(request: web.Request, response: web.StreamResponse) -> None:
            if request.path.startswith("/static"):  # so an update shows after one reload
                response.headers["Cache-Control"] = "no-cache"

        app.on_response_prepare.append(fresh)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        try:
            await web.TCPSite(runner, "0.0.0.0", self.cfg["port"]).start()
        except OSError:
            raise SystemExit(f"Port {self.cfg['port']} is busy. Is Now Playing already running?")

        if sys.platform != "win32":  # leave tidily when told to stop, and take Spotify's player along
            asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, asyncio.current_task().cancel)
        agent = {"User-Agent": "NowPlayingRoomDisplay/1.0 (personal use)"}
        async with aiohttp.ClientSession(headers=agent, trust_env=True) as self.http:
            self.lookup = Lookup(self.http)
            self.weather = Weather(self.http, self.cfg["city"])
            jobs = [self.watch(), self.timers.run(), guard(self.weather.run(self.send_info), "weather")]
            if self.demo:
                self.sources = [DemoSource()]
            else:
                local = PcSource if sys.platform == "win32" else LinuxSource
                pc = local(self.cfg["ignore_apps"])
                self.sources = [pc]
                jobs.append(guard(pc.run(), "PC"))
                if self.cfg["spotify_speaker"] and sys.platform == "linux":
                    speaker = self.speaker = SpotifySource(self.http, self.cfg["spotify_speaker"])
                    self.search = Search.load(self.http)
                    self.sources.insert(0, speaker)
                    jobs.append(guard(speaker.run(), "Spotify"))
                if self.cfg["listen"] in ("mic", "pc"):
                    others = list(self.sources)
                    known = lambda: any(t.playing for t in (s.current for s in others) if t)
                    ear = EarSource(self.cfg["listen"], lambda: not known())
                    self.sources.append(ear)
                    jobs.append(guard(ear.run(), "listening"))
            if self.cfg["voice"] and sys.platform == "linux":
                self.voice = Voice(self.cfg, Assistant(self).answer, self.send, lambda: self.timers.ringing, self.timers.stop)
                jobs.append(guard(self.voice.run(), "voice"))
            if self.cfg["screen_off_minutes"] > 0 and sys.platform == "linux":
                self.screen = Screen(self.cfg["screen_off_minutes"],
                                     lambda: bool(self.track and self.track.playing) or bool(self.timers.ringing),
                                     lambda: any(self.fronts.values()))
                jobs.append(guard(self.screen.run(), "screen"))
            print(f"\n  On this PC:              http://localhost:{self.cfg['port']}/"
                  f"\n  Only the clock:          http://localhost:{self.cfg['port']}/?clock"
                  f"\n  On a phone/tablet/TV:    http://{my_address()}:{self.cfg['port']}/"
                  "\n  Ctrl+C or closing this window stops it.\n", flush=True)
            await asyncio.gather(*jobs)


async def guard(job, what: str) -> None:
    """One broken part must not take the display down."""
    try:
        await job
    except Exception as e:
        log.error("The %s part stopped: %s: %s", what, type(e).__name__, e)


def load_config() -> dict:
    path = HERE / "config.json"
    if not path.exists():
        path.write_text(json.dumps(DEFAULTS, indent=2) + "\n", encoding="utf-8")
    try:
        return {**DEFAULTS, **json.loads(path.read_text(encoding="utf-8-sig"))}
    except ValueError as e:
        raise SystemExit(f"config.json has a typo: {e}")


def main() -> None:
    p = argparse.ArgumentParser(description="Show what's playing on any screen in the room.")
    p.add_argument("--demo", action="store_true", help="play invented songs")
    p.add_argument("--listen", choices=["off", "mic", "pc"], help="recognise music by ear")
    p.add_argument("--verbose", action="store_true")
    p.add_argument("--check", action="store_true", help=argparse.SUPPRESS)  # start.sh: does this version load?
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    if args.verbose:
        logging.getLogger("source").setLevel(logging.DEBUG)
        logging.getLogger("spotify").setLevel(logging.DEBUG)
        logging.getLogger("voice").setLevel(logging.DEBUG)
    cfg = load_config()
    if args.check:
        return
    if args.listen:
        cfg["listen"] = args.listen
    try:
        asyncio.run(Server(cfg, args.demo).run())
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass


if __name__ == "__main__":
    main()
