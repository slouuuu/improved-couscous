"""Timers and alarms. They survive a restart."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

log = logging.getLogger("timers")


class Timers:
    RING_FOR = {"timer": 300, "alarm": 900}

    def __init__(self, path: Path, changed):
        self.path, self.changed = path, changed
        self.items: list[dict] = []  # {id, kind, name, at, total}
        self.ringing: dict | None = None
        self.rang_at = 0.0
        self.count = 0
        try:
            self.items = [i for i in json.loads(path.read_text()) if i["at"] > time.time() - 600 and i["kind"] in self.RING_FOR]
            self.count = max((i["id"] for i in self.items), default=0)
        except (OSError, ValueError, KeyError, TypeError):
            self.items = []

    def of(self, kind: str) -> list[dict]:
        return sorted((i for i in self.items if i["kind"] == kind), key=lambda i: i["at"])

    def add(self, kind: str, at: float, name: str = "") -> dict:
        self.count += 1
        item = {"id": self.count, "kind": kind, "name": name, "at": at, "total": max(at - time.time(), 1)}
        self.items.append(item)
        self._save()
        return item

    def remove(self, items: list[dict]) -> None:
        gone = {i["id"] for i in items}
        self.items = [i for i in self.items if i["id"] not in gone]
        self._save()

    def stop(self) -> bool:
        was, self.ringing = self.ringing, None
        if was:
            self.changed()
        return bool(was)

    def snooze(self, seconds: float) -> bool:
        item = self.ringing
        if not item:
            return False
        self.ringing = None
        self.add(item["kind"], time.time() + seconds, item["name"])
        return True

    def _save(self) -> None:
        try:
            new = self.path.with_suffix(".new")
            new.write_text(json.dumps(self.items))
            new.replace(self.path)
        except OSError as e:
            log.warning("Could not save the timers: %s", e)
        self.changed()

    def message(self) -> dict:
        now = time.time()  # screens get "how long from now", because their own clocks may differ
        show = lambda i: {"id": i["id"], "kind": i["kind"], "name": i["name"], "left": i["at"] - now, "total": i["total"]}
        return {"type": "timers", "timers": [show(i) for i in self.of("timer")], "alarms": [show(i) for i in self.of("alarm")],
                "ringing": show(self.ringing) if self.ringing else None}

    async def run(self) -> None:
        while True:
            now = time.time()
            if self.ringing and now - self.rang_at > self.RING_FOR[self.ringing["kind"]]:
                log.info("Nobody stopped the %s; giving up", self.ringing["kind"])
                self.stop()
            due = [i for i in self.items if i["at"] <= now]
            if due and not self.ringing:
                self.ringing, self.rang_at = due[0], now
                log.info("Ringing: %s", due[0]["name"] or due[0]["kind"])
                self.remove(due[:1])
            await asyncio.sleep(0.2)
