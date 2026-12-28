"""Does what was asked, and says so. Knows the player, the timers and the weather."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime

import aiohttp

from commands import say_duration, say_time, understand
from spotify import NotReady, NotSetUp
from voice import system_volume
from weather import describe

log = logging.getLogger("voice")
HELP = "Ask me to play a song, skip, change the volume, set timers and alarms, or tell you the time and weather."


class Assistant:
    def __init__(self, server):
        self.s = server

    async def answer(self, text: str) -> tuple[str, bool, str]:
        """(reply, say it out loud?, start of an unfinished sentence)"""
        what, args = understand(text)
        log.info("Understood: %s %s", what, args or "")
        if what == "ask":
            return args["text"], True, args["lead"]
        try:
            reply = await getattr(self, f"do_{what}")(**args)
        except NotSetUp:
            reply = "I can't look up songs yet. Run spotify dot S H search on your PC first.", True
        except NotReady:
            reply = f"First pick {self.s.cfg['spotify_speaker'] or 'this speaker'} once in the Spotify app.", True
        except (aiohttp.ClientError, TimeoutError) as e:
            log.info("No answer from the internet: %s", str(e) or type(e).__name__)
            reply = "I couldn't reach the internet just now.", True
        return *(reply if isinstance(reply, tuple) else (reply, True)), ""

    # ---- small talk

    async def do_unknown(self):
        return "Sorry, I don't know how to do that."

    async def do_nothing(self):
        self.s.timers.stop()
        return "", False

    async def do_help(self):
        return HELP

    async def do_time(self):
        return f"It's {say_time(datetime.now())}."

    async def do_date(self):
        d = datetime.now()
        end = "th" if 10 < d.day < 14 else {1: "st", 2: "nd", 3: "rd"}.get(d.day % 10, "th")
        return f"It's {d:%A}, {d:%B} {d.day}{end}."

    async def do_weather(self, day: str, wet: bool):
        return describe(self.s.weather.current if self.s.weather else None, day, wet)

    # ---- timers and alarms

    async def do_set_timer(self, seconds: float, name: str):
        if not 1 <= seconds <= 86400:
            return "Timers can run for up to 24 hours."
        self.s.timers.add("timer", time.time() + seconds, name)
        return f"{say_duration(seconds)}{f' for {name}' if name else ''}, starting now.".capitalize()

    async def do_timer_left(self):
        timers = self.s.timers.of("timer")
        if not timers:
            return "There's no timer running."
        left = [f"{say_duration(t['at'] - time.time())} left{' for ' + t['name'] if t['name'] else ''}" for t in timers[:3]]
        return ", and ".join(left).capitalize() + "."

    async def _cancel(self, kind: str, name: str):
        t = self.s.timers
        if t.ringing and t.ringing["kind"] == kind:
            t.stop()
            return "", False
        found = [i for i in t.of(kind) if not name or name in i["name"]]
        if not found:
            return f"There's no {name + ' ' if name else ''}{kind} set."
        t.remove(found)
        return f"{kind.capitalize()} cancelled." if len(found) == 1 else f"All {len(found)} {kind}s cancelled."

    async def do_cancel_timer(self, name: str = ""):
        return await self._cancel("timer", name)

    async def do_cancel_alarm(self, name: str = ""):
        return await self._cancel("alarm", "")

    @staticmethod
    def _when(at: float) -> str:
        d, now = datetime.fromtimestamp(at), datetime.now()
        days = (d.date() - now.date()).days
        return say_time(d) + ("" if days == 0 else " tomorrow" if days == 1 else f" on {d:%A}")

    async def do_set_alarm(self, at: datetime):
        same = [i for i in self.s.timers.of("alarm") if abs(i["at"] - at.timestamp()) < 30]
        if not same:
            self.s.timers.add("alarm", at.timestamp())
        return f"Alarm set for {self._when(at.timestamp())}."

    async def do_alarm_when(self):
        alarms = self.s.timers.of("alarm")
        return f"Your next alarm is at {self._when(alarms[0]['at'])}." if alarms else "There's no alarm set."

    async def do_snooze(self, seconds: float):
        return f"Okay, {say_duration(seconds)} more." if self.s.timers.snooze(seconds) else "Nothing is ringing."

    # ---- music

    async def _control(self, what: str, said: str, position: float = 0.0):
        if self.s.timers.ringing and what == "pause":  # "stop" while something rings means the ringing
            self.s.timers.stop()
            return "", False
        t = self.s.track or self.s.paused()
        if not t:
            return "Nothing is playing."
        if {"pause": "play"}.get(what, what) not in t.can:
            return "I can't control that player."
        return (said, False) if await self.s.control(t, what, position) else "The player didn't react."

    async def do_pause(self):
        return await self._control("pause", "Paused")

    async def do_resume(self):
        return await self._control("play", "Playing")

    async def do_next(self):
        return await self._control("next", "Next song")

    async def do_prev(self):
        return await self._control("prev", "Previous song")

    async def do_restart(self):
        return await self._control("seek", "From the start")

    async def do_whats_playing(self):
        t = self.s.track
        return f"This is {t.title}{' by ' + t.artist if t.artist else ''}." if t else "Nothing is playing."

    async def do_volume(self, to: int | None = None, by: int = 0, mute: bool | None = None):
        if self.s.voice:  # first undo our own turning down, or it would put the old volume back later
            await asyncio.to_thread(self.s.voice.ducking.up)
        speaker, t = self.s.speaker, self.s.track
        if speaker and t and t.source == "spotify" and mute is None:
            new = await speaker.set_volume(to, by)
        else:
            new = await asyncio.to_thread(system_volume, to, by, mute)
        if mute is not None:
            return "Muted" if mute else "Sound on", False
        return (f"Volume {new}%", False) if new is not None else "I couldn't change the volume."

    def _speaker(self):
        if not self.s.speaker:
            raise NotReady
        return self.s.speaker

    async def do_shuffle(self, on: bool):
        await self._speaker().command("set_shuffle", enabled=on)
        return f"Shuffle {'on' if on else 'off'}", False

    async def _find(self, kind: str, name: str, artist: str):
        if not self.s.search:
            raise NotSetUp
        place = (self.s.weather.place if self.s.weather else None) or {}
        return await self.s.search.find(kind, name, artist, place.get("country_code") or "US")

    async def do_play(self, kind: str, name: str, artist: str):
        speaker = self._speaker()
        found = await self._find(kind, name, artist)
        if not found:
            return f"I couldn't find {name}{' by ' + artist if artist else ''}."
        uris, label = found
        t = self.s.track
        if t and t.playing and t.source != "spotify" and "play" in t.can:
            await self.s.control(t, "pause")  # one player at a time
        await speaker.play(uris)
        return f"Playing {label}."

    async def do_queue(self, kind: str, name: str, artist: str):
        speaker = self._speaker()
        found = await self._find("song", name, artist)
        if not found:
            return f"I couldn't find {name}."
        await speaker.command("add_to_queue", uri=found[0][0])
        return f"Added {found[1]}."
