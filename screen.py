"""Turns the display off when nothing has happened for a while, and on again when something does.

Only acts while our page is the thing being looked at on this very device: a screen that
someone uses for something else is never touched.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import time

log = logging.getLogger("screen")


def session_env() -> dict[str, str]:
    """Started at login, we can be earlier than the desktop. Ask systemd what it has announced since."""
    env = dict(os.environ)
    if "WAYLAND_DISPLAY" not in env and shutil.which("systemctl"):
        try:
            out = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return env
        for line in out.splitlines():
            name, _, value = line.partition("=")
            if name in ("WAYLAND_DISPLAY", "DISPLAY", "XAUTHORITY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE"):
                env.setdefault(name, value)
    return env


def commands() -> tuple[list[str], list[str]] | None:
    """(turn off, turn on) for this desktop."""
    desktop = session_env().get("XDG_CURRENT_DESKTOP", "").lower()
    if shutil.which("kscreen-doctor") and "gnome" not in desktop:
        return ["kscreen-doctor", "--dpms", "off"], ["kscreen-doctor", "--dpms", "on"]
    if shutil.which("busctl") and "gnome" in desktop:
        name = "org.gnome.Mutter.DisplayConfig"
        put = ["busctl", "--user", "set-property", name, "/org/gnome/Mutter/DisplayConfig", name, "PowerSaveMode", "i"]
        return [*put, "3"], [*put, "0"]
    return None


class Screen:
    def __init__(self, minutes: float, busy, watched):
        self.quiet_for = minutes * 60
        self.busy, self.watched = busy, watched  # is something going on? / is our page in front here?
        self.last = time.monotonic()
        self.off = False
        self.wake = asyncio.Event()

    def poke(self) -> None:
        """Something happened: a touch, the wake word, an alarm."""
        self.last = time.monotonic()
        self.wake.set()

    def step(self, now: float) -> str:
        if self.busy():
            self.last = now
        quiet = now - self.last
        if self.off and quiet < self.quiet_for:
            self.off = False
            return "on"
        if not self.off and quiet >= self.quiet_for and self.watched():
            self.off = True
            return "off"
        return ""

    async def run(self) -> None:
        try:
            while True:
                if todo := self.step(time.monotonic()):
                    log.info("Screen %s", todo)
                    await self._switch(todo)
                try:
                    await asyncio.wait_for(self.wake.wait(), 1)
                except TimeoutError:
                    pass
                self.wake.clear()
        finally:
            if self.off:  # never leave someone with a black screen
                await self._switch("on")

    async def _switch(self, to: str) -> None:
        do = commands()
        if do is None:
            log.warning("Don't know how to turn the screen off on this desktop")
            return
        command = do[0 if to == "off" else 1]
        try:
            proc = await asyncio.create_subprocess_exec(
                *command, env=session_env(), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            _, error = await asyncio.wait_for(proc.communicate(), 10)
            if proc.returncode:
                log.warning("%s: %s", command[0], error.decode(errors="replace").strip()[:200])
        except (OSError, TimeoutError) as e:
            log.warning("%s: %s", command[0], str(e) or type(e).__name__)
