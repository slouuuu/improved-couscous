"""Where the music comes from.

Every source keeps its own `current` Track (or None). The server picks one.
  PcSource    whatever is playing on this PC (Windows), in any app or browser tab
  LinuxSource the same on Linux
  EarSource   recognises music by listening (microphone, or the PC's own audio)
  DemoSource  invented songs, to try the screen without playing anything
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import logging
import re
import sys
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlparse

log = logging.getLogger("source")


@dataclass
class Track:
    source: str
    title: str
    artist: str = ""
    album: str = ""
    duration: float = 0.0
    position: float = 0.0
    at: float = field(default_factory=time.monotonic)  # when `position` was true
    playing: bool = True
    timed: bool = True  # False when the position is a guess
    art_url: str = ""
    art_bytes: bytes = b""
    can: tuple[str, ...] = ()  # what the screen may ask for: play, seek, next, prev

    @property
    def key(self) -> str:
        raw = f"{self.title}\0{self.artist}".lower()
        return hashlib.sha1(raw.encode()).hexdigest()[:16]

    def now(self) -> float:
        pos = self.position
        if self.playing:
            pos += time.monotonic() - self.at
        return min(pos, self.duration) if self.duration else pos


_NOISE = re.compile(
    r"\s*[\(\[][^\)\]]*\b(official|lyrics?|video|audio|visuali[sz]er|hd|hq|4k|mv|m/v)\b[^\)\]]*[\)\]]",
    re.I,
)


def tidy(title: str, artist: str) -> tuple[str, str]:
    """Turn 'Artist - Song (Official Video)' by 'ArtistVEVO' into clean names."""
    title = _NOISE.sub("", title).strip()
    artist = re.sub(r"\s+- Topic$", "", artist).strip()
    channel = re.sub(r"(VEVO|\s+Official)$", "", artist, flags=re.I).strip()
    if " - " in title:
        left, right = (p.strip() for p in title.split(" - ", 1))
        squash = lambda s: re.sub(r"\W", "", s).lower()
        # Only split when the left part really is the artist: "Song - Remastered" must survive.
        if left and right and (not channel or squash(channel) in squash(left) or squash(left) in squash(channel)):
            return right, left
    return title, channel or artist


class PcSource:
    """Reads the same info Windows shows on its media keys overlay."""

    name = "pc"

    def __init__(self, ignore_apps: list[str]):
        self.current: Track | None = None
        self.ignore = [a.lower() for a in ignore_apps]
        self._seen: tuple[str, float] = ("", 0.0)
        self._art: dict[str, bytes] = {}
        self._art_tries: dict[str, int] = {}
        self._session = None

    async def run(self) -> None:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as Manager,
        )

        manager = await Manager.request_async()
        log.info("Watching what plays on this PC")
        while True:
            try:
                self.current = await self._read(manager)
            except Exception as e:  # sessions vanish when apps close
                log.debug("PC read failed: %s", e)
                self.current = None
            await asyncio.sleep(0.7)

    async def _read(self, manager) -> Track | None:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
        )

        def allowed(s) -> bool:
            app = s.source_app_user_model_id.lower()
            return not any(a in app for a in self.ignore)

        sessions = [s for s in manager.get_sessions() if allowed(s)]
        front = manager.get_current_session()
        if front is not None and allowed(front):
            sessions.insert(0, front)

        def playing(s) -> bool:
            return s.get_playback_info().playback_status == Status.PLAYING

        session = next((s for s in sessions if playing(s)), sessions[0] if sessions else None)
        if session is None:
            return None

        props = await session.try_get_media_properties_async()
        if props is None or not props.title:
            return None
        title, artist = tidy(props.title, props.artist or props.album_artist)
        is_playing = playing(session)
        line = session.get_timeline_properties()
        duration = (line.end_time - line.start_time).total_seconds()

        track = Track("pc", title, artist, props.album_title or "", max(duration, 0.0), playing=is_playing)
        if self._seen[0] != track.key:
            self._seen = (track.key, time.monotonic())

        if duration > 0:
            pos = line.position.total_seconds()
            if is_playing:
                # Apps report the position only now and then, so add the time since.
                age = time.time() - line.last_updated_time.timestamp()
                if 0 < age < 6 * 3600:
                    pos += age * (session.get_playback_info().playback_rate or 1.0)
            track.position = min(max(pos, 0.0), duration)
        else:
            track.position = time.monotonic() - self._seen[1]
            track.timed = False

        track.art_bytes = await self._thumbnail(track.key, props)
        c = session.get_playback_info().controls
        track.can = tuple(n for n, ok in (
            ("play", True), ("seek", c.is_playback_position_enabled and duration > 0),
            ("next", c.is_next_enabled), ("prev", c.is_previous_enabled)) if ok)
        self._session = session
        return track

    async def control(self, what: str, position: float) -> None:
        s = self._session
        if s is None:
            return
        if what == "play":
            await s.try_play_async()
        elif what == "pause":
            await s.try_pause_async()
        elif what == "next":
            await s.try_skip_next_async()
        elif what == "prev":
            await s.try_skip_previous_async()
        elif what == "seek":
            await s.try_change_playback_position_async(int(position * 10_000_000))

    async def _thumbnail(self, key: str, props) -> bytes:
        # The cover often arrives a moment after the title, so look a few times.
        tries = self._art_tries.get(key, 0)
        if tries < 4 and props.thumbnail is not None:
            from winrt.windows.storage.streams import Buffer, InputStreamOptions

            stream = await props.thumbnail.open_read_async()
            size = stream.size
            if 0 < size < 20_000_000:
                buf = Buffer(size)
                await stream.read_async(buf, size, InputStreamOptions.READ_AHEAD)
                if len(self._art) > 30:
                    self._art.clear()
                    self._art_tries.clear()
                self._art[key] = bytes(memoryview(buf))
            stream.close()
        self._art_tries[key] = tries + 1
        return self._art.get(key, b"")


class LinuxSource:
    """Reads MPRIS, the desktop standard behind media keys and `playerctl`."""

    name = "pc"
    PREFIX = "org.mpris.MediaPlayer2."

    def __init__(self, ignore_apps: list[str]):
        self.current: Track | None = None
        self.ignore = [a.lower() for a in ignore_apps] + ["playerctld"]  # playerctld mirrors the others
        self._seen: tuple[str, float] = ("", 0.0)
        self._art: tuple[str, bytes] = ("", b"")
        self._bus = None
        self._track_id = ""
        self._last = ""  # player shown last; wins when several are playing

    async def run(self) -> None:
        from dbus_fast.aio import MessageBus

        while True:
            try:
                bus = self._bus = await MessageBus().connect()
                log.info("Watching what plays on this PC")
                while bus.connected:
                    try:
                        self.current = await self._read(bus)
                    except (ValueError, TypeError, asyncio.TimeoutError) as e:
                        log.debug("PC read failed: %s", e)
                    await asyncio.sleep(0.7)
            except Exception as e:
                log.warning("No desktop session bus (%s); trying again in 15 s", str(e) or type(e).__name__)
            self.current = None
            await asyncio.sleep(15)

    async def _call(self, bus, to: str, path: str, interface: str, member: str, *args,
                    signature: str | None = None):
        from dbus_fast import Message, MessageType, unpack_variants

        reply = await asyncio.wait_for(
            bus.call(Message(destination=to, path=path, interface=interface, member=member,
                             signature=signature or "s" * len(args), body=list(args))), 2)
        if reply is None or reply.message_type == MessageType.ERROR:
            return None  # the player just closed, or is badly behaved
        return unpack_variants(reply.body[0]) if reply.body else None

    async def _read(self, bus) -> Track | None:
        dbus = "org.freedesktop.DBus"
        names = await self._call(bus, dbus, "/org/freedesktop/DBus", dbus, "ListNames") or []
        best = None
        for name in sorted(names, key=lambda n: (n != self._last, n)):
            if not name.startswith(self.PREFIX) or any(a in name.lower() for a in self.ignore):
                continue
            try:
                p = await self._call(bus, name, "/org/mpris/MediaPlayer2", f"{dbus}.Properties", "GetAll",
                                     "org.mpris.MediaPlayer2.Player")
            except asyncio.TimeoutError:
                continue
            if not p or p.get("PlaybackStatus") not in ("Playing", "Paused"):
                continue
            if not (p.get("Metadata") or {}).get("xesam:title"):
                continue
            if best is None or (p["PlaybackStatus"] == "Playing" and best[1]["PlaybackStatus"] != "Playing"):
                best = (name, p)
        if best is None:
            return None
        self._last, props = best
        return self.to_track(props)

    def to_track(self, props: dict) -> Track:
        meta = props["Metadata"]
        artist = meta.get("xesam:artist") or meta.get("xesam:albumArtist") or ""
        if isinstance(artist, (list, tuple)):
            artist = ", ".join(a for a in artist if a)
        title, artist = tidy(str(meta["xesam:title"]), artist)
        track = Track("pc", title, artist, str(meta.get("xesam:album") or ""),
                      duration=max(float(meta.get("mpris:length") or 0) / 1e6, 0.0),
                      playing=props["PlaybackStatus"] == "Playing")
        if self._seen[0] != track.key:
            self._seen = (track.key, time.monotonic())
        track.position = max(float(props.get("Position") or 0) / 1e6, 0.0)
        if track.playing and not track.position:
            # Some players never report a position: count from when the song appeared.
            track.position = track.at - self._seen[1]
        self._add_art(track, str(meta.get("mpris:artUrl") or ""))
        self._track_id = str(meta.get("mpris:trackid") or "")
        if props.get("CanControl", True):
            track.can = tuple(n for n, prop in (
                ("play", "CanPause"), ("seek", "CanSeek"), ("next", "CanGoNext"), ("prev", "CanGoPrevious"),
            ) if props.get(prop, False) and (n != "seek" or track.duration))
        return track

    async def control(self, what: str, position: float) -> None:
        if not self._bus or not self._last:
            return
        ask = lambda member, *args, signature="": self._call(
            self._bus, self._last, "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player",
            member, *args, signature=signature)
        if what in ("play", "pause", "next", "prev"):
            await ask({"play": "Play", "pause": "Pause", "next": "Next", "prev": "Previous"}[what])
        elif what == "seek":
            if re.fullmatch(r"(/[A-Za-z0-9_]+)+", self._track_id):
                await ask("SetPosition", self._track_id, int(position * 1e6), signature="ox")
            elif self.current:  # no proper track id: move by the difference instead
                await ask("Seek", int((position - self.current.now()) * 1e6), signature="x")
        await asyncio.sleep(0.12)  # give the player a moment, then look at once
        self.current = await self._read(self._bus)

    def _add_art(self, track: Track, url: str) -> None:
        if url.startswith(("http://", "https://")):
            track.art_url = url
            return
        if url and url != self._art[0]:
            data = b""
            try:
                if url.startswith("file://"):
                    path = Path(unquote(urlparse(url).path))
                    if path.is_file() and path.stat().st_size < 20_000_000:
                        data = path.read_bytes()
                elif url.startswith("data:image/") and ";base64," in url:
                    data = base64.b64decode(url.split(",", 1)[1])
            except (OSError, ValueError) as e:
                log.debug("No cover: %s", e)
            if data[:4] == b"\x89PNG" or data[:3] == b"\xff\xd8\xff" or data[8:12] == b"WEBP":
                self._art = (url, data)
        track.art_bytes = self._art[1] if url == self._art[0] else b""


class EarSource:
    """Listens for a few seconds and asks Shazam what it is.

    Only a fingerprint of the sound leaves the PC, never the recording.
    `wanted()` lets the server keep it quiet while another source already knows.
    """

    name = "listening"
    RATE = 16000

    def __init__(self, what: str, wanted):
        self.what = what  # "mic" or "pc"
        self.wanted = wanted
        self.current: Track | None = None

    def _record(self, seconds: float) -> tuple[bytes, float, float]:
        """Blocking. Returns (wav, loudness, monotonic start time)."""
        import numpy as np
        import soundcard as sc

        if self.what == "pc":
            speaker = str(sc.default_speaker().id)
            if sys.platform != "win32":
                speaker += ".monitor"  # what PulseAudio and PipeWire call a speaker's output
            mic = sc.get_microphone(speaker, include_loopback=True)
        else:
            mic = sc.default_microphone()
        with mic.recorder(samplerate=self.RATE, channels=1) as rec:
            rec.record(numframes=self.RATE // 5)  # let the stream settle
            started = time.monotonic()
            data = rec.record(numframes=int(self.RATE * seconds))
        mono = np.asarray(data).reshape(len(data), -1).mean(axis=1)
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.RATE)
            w.writeframes((np.clip(mono, -1, 1) * 32767).astype("<i2").tobytes())
        return out.getvalue(), float(np.sqrt((mono**2).mean())), started

    async def run(self) -> None:
        from concurrent.futures import ThreadPoolExecutor

        from shazamio import Shazam

        shazam = Shazam()
        thread = ThreadPoolExecutor(1)  # Windows audio likes to stay on one thread
        misses = 0
        log.info("Listening for music with the %s", "microphone" if self.what == "mic" else "PC audio")
        while True:
            if not self.wanted():
                self.current = None
                await asyncio.sleep(2)
                continue
            pause = 8.0
            try:
                wav, loudness, started = await asyncio.get_running_loop().run_in_executor(
                    thread, self._record, 12.0
                )
                track = None
                if loudness > 0.0015:
                    answer = await asyncio.wait_for(shazam.recognize(wav), 25)
                    track = self.parse(answer, started)
                if track:
                    misses = 0
                    self.current = track
                    pause = 12.0
                else:
                    misses += 1
                    if misses >= 2:  # one miss is often just a quiet passage
                        self.current = None
            except Exception as e:
                log.warning("Listening failed (%s); trying again in 30 s", str(e) or type(e).__name__)
                pause = 30.0
            await asyncio.sleep(pause)

    @staticmethod
    def parse(answer: dict, started: float) -> Track | None:
        song, matches = answer.get("track"), answer.get("matches") or []
        if not song or not song.get("title"):
            return None
        album = ""
        for section in song.get("sections", []):
            for item in section.get("metadata", []):
                if item.get("title") == "Album":
                    album = item.get("text", "")
        images = song.get("images", {})
        offset = matches[0].get("offset") if matches else None
        return Track(
            "listening", song["title"], song.get("subtitle", ""), album,
            position=max(float(offset or 0), 0.0), at=started, timed=offset is not None,
            art_url=images.get("coverarthq") or images.get("coverart") or "",
        )


DEMO_LINES = [
    (3.0, "Streetlights hum in a minor key"),
    (7.0, "Rain on the glass, keeping time with me"),
    (11.5, "I left the radio on for the empty room"),
    (16.0, "And it filled up with you"),
    (20.0, "Oh, the walls are glowing blue"),
    (24.5, "Every colour that I never knew"),
    (29.0, "Turn it up till the neighbours sing"),
    (33.0, "We don't have to say a thing"),
    (37.0, ""),
    (45.0, "Midnight folds like a paper plane"),
    (49.0, "Lands on the roof and it leaves my name"),
    (53.5, "I left the radio on for the empty room"),
    (58.0, "And it filled up with you"),
]


def demo_lines() -> list[dict]:
    lines: list[dict] = [{"t": t, "text": text} for t, text in DEMO_LINES]
    held = [(20.0, 20.8, "Oh, "), (20.9, 21.1, "the "), (21.1, 21.6, "walls "), (21.6, 21.8, "are "),
            (21.8, 22.5, "glowing "), (22.5, 24.3, "blue")]
    lines[4]["words"] = [{"t": a, "end": b, "text": w} for a, b, w in held]
    return lines


class DemoSource:
    name = "demo"
    LENGTH = 66.0

    def __init__(self):
        self.t0 = time.monotonic()
        self.held: float | None = None  # where it stands while paused

    async def run(self) -> None:
        return

    async def control(self, what: str, position: float) -> None:
        now = time.monotonic()
        total = self.held if self.held is not None else now - self.t0
        start = total // self.LENGTH * self.LENGTH
        if what == "pause":
            self.held = total
            return
        if what == "play":
            if self.held is None:
                return
            self.held = None
        elif what == "seek":
            total = start + min(max(position, 0), self.LENGTH - 0.1)
        else:
            total = max(start + (self.LENGTH if what == "next" else -self.LENGTH), 0)
        self.t0 = now - total
        if self.held is not None:
            self.held = total

    @staticmethod
    def art(second: bool) -> bytes:
        a, b, c, d = ("#ff5e3a", "#2b1055", "#ffc46b", "#d4145a") if not second else ("#19c2a0", "#06283d", "#e8f97c", "#1363df")
        return f"""<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600" viewBox="0 0 600 600">
<rect width="600" height="600" fill="{b}"/><circle cx="430" cy="190" r="230" fill="{d}"/>
<circle cx="300" cy="330" r="190" fill="{a}"/><circle cx="215" cy="395" r="105" fill="{c}"/>
<path d="M0 470 Q150 400 300 470 T600 470 V600 H0Z" fill="{b}"/></svg>""".encode()

    @property
    def current(self) -> Track:
        total = self.held if self.held is not None else time.monotonic() - self.t0
        n, pos = divmod(total, self.LENGTH)
        second = bool(int(n) % 2)
        title, artist = ("Blue Room Radio", "The Demo Tapes") if not second else ("No Words Needed", "Placeholder Trio")
        return Track("demo", title, artist, "Not A Real Album", self.LENGTH, pos, playing=self.held is None,
                     art_bytes=self.art(second), can=("play", "seek", "next", "prev"))
