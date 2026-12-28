"""Makes this PC a speaker in the Spotify app, using Spotify's own headless player, Soloist.

./spotify.sh downloads it and saves your key. This file starts it, listens to what it
reports, and turns that into a Track. Soloist plays the sound itself.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections import deque
from difflib import SequenceMatcher
from pathlib import Path

import aiohttp

from sources import Track

log = logging.getLogger("spotify")
PROGRAM = Path(__file__).parent / "soloist" / "soloist"
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "now-playing-spotify"


class NotSetUp(Exception):
    """./spotify.sh search has not been run."""


class NotReady(Exception):
    """The speaker is off, or nobody has picked it in the Spotify app yet."""


def _name(entity: dict | None) -> str:
    return (((entity or {}).get("decorations") or {}).get("identity") or {}).get("name") or ""


class SpotifySource:
    name = "spotify"

    def __init__(self, session: aiohttp.ClientSession, device: str, program: Path = PROGRAM, data: Path = DATA):
        self.http, self.device, self.program, self.data = session, device, program, data
        self.ws: aiohttp.ClientWebSocketResponse | None = None
        self._forget()

    def _forget(self) -> None:
        self.item: dict = {}
        self.status = "idle"
        self.active = False
        self.position: dict = {}
        self.actions: dict = {}
        self.volume: int | None = None
        self.logged_in = False

    # ---- what it is playing

    def handle(self, m: dict) -> None:
        kind = m.get("type")
        if kind == "playback_state":
            self.item = m.get("item") or {}
            self.status = m.get("status", "idle")
            self.active = bool(m.get("is_active"))
            self.position = m.get("position") or {}
            self.actions = m.get("available_actions") or {}
            self.volume = m.get("volume", self.volume)
            self.logged_in = True
        elif kind == "volume_changed":
            self.volume = m.get("volume", self.volume)
        elif kind == "track_changed":
            new = m.get("item") or {}
            if new.get("uri") != self.item.get("uri"):  # its position follows in a moment
                self.position = {"position_ms": 0, "timestamp_ms": time.time() * 1000, "speed": 1.0}
            self.item = new
        elif kind == "playback_changed":
            self.status = m.get("status", "idle")
        elif kind == "position_sync":
            self.position = m.get("position") or {}
        elif kind in ("device_changed", "auth_state"):
            self.active = bool(m.get("is_active"))
            if kind == "auth_state":
                self.logged_in = bool(m.get("logged_in"))
            if kind == "auth_state" and not m.get("logged_in"):
                log.info('Ready. Open Spotify on your phone, tap the speaker icon and pick "%s"', self.device)
        elif kind == "error":
            log.debug("Soloist: %s", m.get("message"))

    @property
    def current(self) -> Track | None:
        title = _name(self.item)
        if not self.active or self.status == "idle" or not title:
            return None
        more = self.item.get("decorations") or {}
        parent = _name((more.get("parent") or {}).get("entity"))
        song = self.item.get("entity_type") in ("track", "", None)
        artists = [_name(c.get("entity")) for c in more.get("creators") or []]
        covers = {c.get("size"): c.get("url") for c in (more.get("visual_identity") or {}).get("cover") or []}
        p = self.position
        pos = p.get("position_ms") or 0
        if self.status == "playing":
            pos += max(time.time() * 1000 - (p.get("timestamp_ms") or 0), 0) * (p.get("speed") or 0) if p.get("timestamp_ms") else 0
        length = ((more.get("playback") or {}).get("duration_ms") or 0) / 1000
        return Track(
            "spotify", title, ", ".join(a for a in artists if a) or (parent if not song else ""),
            parent if song else "", length, min(pos / 1000, length) if length else pos / 1000,
            playing=self.status in ("playing", "buffering"),
            timed=song,  # no point in looking up lyrics for a podcast
            can=("play",) + tuple(n for n, action in (("seek", "seek"), ("next", "skip_next"), ("prev", "skip_prev"))
                                  if not self.actions or action in self.actions),
            art_url=next((covers[s] for s in ("large", "xlarge", "default", "small") if covers.get(s)), ""),
        )

    async def control(self, what: str, position: float) -> None:
        if self.ws is None or self.ws.closed:
            return
        command = {"play": "play", "pause": "pause", "next": "skip_next", "prev": "skip_prev", "seek": "seek"}[what]
        extra = {"position_ms": int(position * 1000)} if what == "seek" else {}
        await self.ws.send_json({"type": "command", "command": command, **extra})
        await asyncio.sleep(0.15)

    async def command(self, name: str, **fields) -> None:
        if self.ws is None or self.ws.closed or not self.logged_in:
            raise NotReady
        await self.ws.send_json({"type": "command", "command": name, **fields})

    async def set_volume(self, to: int | None, by: int = 0) -> int | None:
        if to is None and self.volume is None:
            return None
        new = max(0, min(100, to if to is not None else self.volume + by))
        await self.command("set_volume", volume=new)
        self.volume = new
        return new

    async def play(self, uris: list[str]) -> None:
        """Play the first one; the rest go into the queue."""
        if not self.active:
            await self.command("activate")
            await asyncio.sleep(0.4)
        await self.command("play", uri=uris[0])
        if len(uris) > 1:
            await asyncio.sleep(1.5)
            for uri in uris[1:]:
                await self.command("add_to_queue", uri=uri)
                await asyncio.sleep(0.1)

    # ---- keeping it running

    async def run(self) -> None:
        if not os.access(self.program, os.X_OK):
            log.warning("Spotify speaker: run ./spotify.sh once to set it up")
            return
        wait = 5
        while True:
            started = time.monotonic()
            code, last = await self._session()
            self._forget()
            if code == 10:
                log.error("This version of Spotify's player has expired. Run ./spotify.sh update, then start again")
                return
            if any("api key" in l.lower() for l in last):
                log.error("Spotify speaker: the key is missing or was refused. Run ./spotify.sh again")
                return
            wait = 5 if time.monotonic() - started > 60 else min(wait * 2, 120)
            log.warning("Spotify's player stopped (%s). Trying again in %d s", last[-1] if last else f"code {code}", wait)
            await asyncio.sleep(wait)

    async def _session(self) -> tuple[int, list[str]]:
        self.data.mkdir(parents=True, exist_ok=True, mode=0o700)
        port_file = self.data / "ws.port"
        port_file.unlink(missing_ok=True)
        # Any free port on this PC only: its control channel has no password, so don't make it easy to find.
        proc = await asyncio.create_subprocess_exec(
            str(self.program), "--device-name", self.device, "--data-dir", str(self.data), "--ws", "127.0.0.1:0",
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            limit=1 << 20,
        )
        last: deque[str] = deque(maxlen=5)

        async def read_log() -> None:
            async for raw in proc.stdout:
                line = raw.decode(errors="replace").strip()
                if line:
                    last.append(line)
                    log.debug("%s", line)

        jobs = [asyncio.create_task(read_log()), asyncio.create_task(self._follow(port_file))]
        try:
            code = await proc.wait()
            await asyncio.wait(jobs[:1], timeout=1)
            return code, list(last)
        finally:
            for job in jobs:
                job.cancel()
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), 4)
                except (TimeoutError, asyncio.CancelledError):
                    proc.kill()

    async def _follow(self, port_file: Path) -> None:
        said = False
        while True:
            try:
                port = int(port_file.read_text())
                async with self.http.ws_connect(f"http://127.0.0.1:{port}", heartbeat=30, max_msg_size=0, proxy=None) as ws:
                    self.ws = ws
                    if not said:
                        log.info('This PC is now "%s" in the Spotify app', self.device)
                        said = True
                    async for m in ws:
                        if m.type == aiohttp.WSMsgType.TEXT:
                            try:
                                self.handle(json.loads(m.data))
                            except (ValueError, AttributeError, TypeError) as e:
                                log.debug("Unexpected message: %s", e)
            except (OSError, ValueError, aiohttp.ClientError, TimeoutError):
                pass
            self.active = False
            await asyncio.sleep(1)


def _alike(a: str, b: str) -> float:
    plain = lambda s: re.sub(r"[^\w]+", " ", re.sub(r"\s*[\(\[].*|\s+-\s.*", "", s.lower())).strip().removeprefix("the ")
    a, b = plain(a), plain(b)
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


class Search:
    """Finds songs through Spotify's Web API, with your own app's key."""

    FILE = "search.json"

    def __init__(self, session: aiohttp.ClientSession, client: str, secret: str):
        self.http, self.client, self.secret = session, client, secret
        self.token, self.until = "", 0.0

    @classmethod
    def load(cls, session: aiohttp.ClientSession, data: Path = DATA) -> "Search | None":
        try:
            keys = json.loads((data / cls.FILE).read_text())
            return cls(session, keys["client"], keys["secret"])
        except (OSError, ValueError, KeyError):
            return None

    async def _login(self) -> str:
        if time.monotonic() > self.until:
            async with self.http.post(
                "https://accounts.spotify.com/api/token", data={"grant_type": "client_credentials"},
                auth=aiohttp.BasicAuth(self.client, self.secret), timeout=aiohttp.ClientTimeout(total=10),
            ) as r:
                if r.status in (400, 401):
                    log.error("Spotify refused the song search key. Run ./spotify.sh search again")
                    raise NotSetUp
                r.raise_for_status()
                answer = await r.json()
            self.token, self.until = answer["access_token"], time.monotonic() + answer.get("expires_in", 3600) - 60
        return self.token

    async def _get(self, query: str, kinds: str, market: str, limit: int = 10) -> dict:
        async with self.http.get(
            "https://api.spotify.com/v1/search", params={"q": query, "type": kinds, "market": market, "limit": str(limit)},
            headers={"Authorization": f"Bearer {await self._login()}"}, timeout=aiohttp.ClientTimeout(total=10),
        ) as r:
            r.raise_for_status()
            answer = await r.json()
        return {k: [i for i in (v or {}).get("items") or [] if i] for k, v in answer.items() if isinstance(v, dict)}

    async def find(self, kind: str, name: str, artist: str = "", market: str = "US") -> tuple[list[str], str] | None:
        """(what to play, what to call it)"""
        by = lambda item: ", ".join(a["name"] for a in item.get("artists", [])[:2])
        song = lambda t: ([t["uri"]], f"{t['name']} by {by(t)}")
        if kind == "playlist":
            hits = (await self._get(name, "playlist", market)).get("playlists")
            return ([hits[0]["uri"]], f"the playlist {hits[0]['name']}") if hits else None
        if kind == "album":
            hits = (await self._get(f"{name} {artist}".strip(), "album", market)).get("albums")
            if not hits:
                return None
            best = max(hits, key=lambda a: _alike(a["name"], name) + _alike(by(a), artist))
            return [best["uri"]], f"{best['name']} by {by(best)}"
        if kind in ("artist", "some", "any"):
            got = await self._get(name, "artist,track" if kind == "any" else "artist,playlist" if kind == "some" else "artist", market)
            artists, tracks = got.get("artists") or [], got.get("tracks") or []
            who = max(artists[:5], key=lambda a: _alike(a["name"], name), default=None)
            fit = _alike(who["name"], name) if who else 0
            if kind == "any" and tracks and fit < max(0.85, _alike(tracks[0]["name"], name)):
                return song(tracks[0])
            if kind == "some" and fit < 0.6 and got.get("playlists"):  # "some jazz": a mood, not a person
                hit = got["playlists"][0]
                return [hit["uri"]], f"the playlist {hit['name']}"
            if who:
                top = (await self._get(f'artist:"{who["name"]}"', "track", market)).get("tracks") or []
                own = [t for t in top if any(a["id"] == who["id"] for a in t["artists"])] or top
                if own:
                    return [t["uri"] for t in own], who["name"]
            return song(tracks[0]) if tracks else None
        hits = (await self._get(f"{name} {artist}".strip(), "track", market)).get("tracks")
        if not hits:
            return None
        # Spotify's own order is good; only step in when another hit clearly fits what was said better.
        fit = lambda t: _alike(t["name"], name) + (max((_alike(a["name"], artist) for a in t["artists"]), default=0) if artist else 0)
        best = max(hits, key=fit)
        return song(best if fit(best) > fit(hits[0]) + 0.25 else hits[0])
