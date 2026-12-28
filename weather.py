"""Weather for the clock page, from Open-Meteo (free, no account)."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path

import aiohttp

log = logging.getLogger("weather")


def home_zone() -> str:
    """This PC's time zone, such as Europe/Vienna. Empty when it can't be told."""
    zone = os.environ.get("TZ", "").lstrip(":")
    if not zone:
        try:
            zone = str(Path("/etc/localtime").resolve()).split("zoneinfo/", 1)[1]
        except (OSError, IndexError):
            return ""
    return zone if "/" in zone and not zone.startswith("Etc/") else ""


class Weather:
    EVERY = 15 * 60

    def __init__(self, session: aiohttp.ClientSession, city: str):
        self.http, self.city = session, city.strip()
        self.place: dict | None = None
        self.current: dict | None = None

    async def _json(self, url: str, params: dict) -> dict:
        async with self.http.get(url, params=params, timeout=aiohttp.ClientTimeout(total=20)) as r:
            r.raise_for_status()
            return await r.json(content_type=None)

    async def find_place(self) -> dict | None:
        zone = home_zone()
        name = self.city or zone.rsplit("/", 1)[-1].replace("_", " ")
        if not name:
            return None
        data = await self._json("https://geocoding-api.open-meteo.com/v1/search", {"name": name, "count": "10"})
        hits = data.get("results") or []
        if not self.city:  # there is more than one Vienna; ours is in this time zone
            hits = [h for h in hits if h.get("timezone") == zone] or hits
        return hits[0] if hits else None

    async def fetch(self) -> dict | None:
        if self.place is None:
            self.place = await self.find_place()
            if self.place is None:
                return None
            log.info("Weather for %s, %s", self.place["name"], self.place.get("country", "?"))
        data = await self._json("https://api.open-meteo.com/v1/forecast", {
            "latitude": str(self.place["latitude"]), "longitude": str(self.place["longitude"]),
            "current": "temperature_2m,apparent_temperature,weather_code,is_day",
            "hourly": "temperature_2m,weather_code,precipitation_probability",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset",
            "timezone": "auto", "timeformat": "unixtime", "past_days": "1", "forecast_days": "5",
        })
        return self.shape(data, self.place["name"], time.time())

    @staticmethod
    def shape(data: dict, city: str, now: float) -> dict:
        cur, hourly, daily = data["current"], data["hourly"], data["daily"]
        hours = [
            {"t": t, "temp": temp, "code": code, "rain": rain or 0}
            for t, temp, code, rain in zip(
                hourly["time"], hourly["temperature_2m"], hourly["weather_code"], hourly["precipitation_probability"])
            if temp is not None and now - 4 * 3600 <= t <= now + 25 * 3600
        ]
        days = [
            {"code": code, "hi": hi, "lo": lo}
            for code, hi, lo in zip(daily["weather_code"], daily["temperature_2m_max"], daily["temperature_2m_min"])
        ][1:3]  # today and tomorrow; the first one is yesterday
        return {
            "city": city, "at": now, "temp": cur["temperature_2m"], "feels": cur["apparent_temperature"],
            "code": cur["weather_code"], "day": bool(cur["is_day"]), "hours": hours, "days": days,
            "sun": [[up, down] for up, down in zip(daily["sunrise"], daily["sunset"]) if up and down],
        }

    async def run(self, changed) -> None:
        while True:
            wait = self.EVERY
            try:
                self.current = await self.fetch()
                if self.place is None:
                    log.info('No weather: put your town in config.json, like "city": "Vienna"')
                    return
                await changed()
            except (aiohttp.ClientError, TimeoutError, KeyError, ValueError) as e:
                log.info("Weather failed (%s); trying again soon", str(e) or type(e).__name__)
                wait = 120
            await asyncio.sleep(wait)


WORDS = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "foggy", 48: "foggy with frost",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
    82: "heavy showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms", 96: "thunderstorms with hail",
    97: "heavy thunderstorms", 99: "thunderstorms with hail",
}


def describe(w: dict | None, day: str, wet: bool, now: float | None = None) -> str:
    """The answer to a spoken question about the weather."""
    if not w:
        return "I don't have the weather right now."
    now = now or time.time()
    deg = lambda x: f"{'minus ' if round(x) < 0 else ''}{abs(round(x))} degree{'' if abs(round(x)) == 1 else 's'}"
    word = lambda code: WORDS.get(code, "mixed")
    if wet:
        midnight = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
        start, end = {"today": (now, midnight + 86400), "tonight": (max(now, midnight + 18 * 3600), midnight + 30 * 3600),
                      "tomorrow": (midnight + 86400, midnight + 2 * 86400)}[day]
        when = {"today": "today", "tonight": "tonight", "tomorrow": "tomorrow"}[day]
        hours = [h for h in w["hours"] if start - 3600 < h["t"] < end]
        falls = [h for h in hours if h["code"] >= 51 and h["rain"] >= 35]
        if day == "tomorrow" and w["days"][1:] and not falls and w["days"][1]["code"] >= 51:
            return f"Yes, {word(w['days'][1]['code'])} tomorrow."
        if not falls:
            return f"No, it should stay dry {when}."
        if w["code"] >= 51 and day == "today" and falls[0]["t"] <= now:
            return f"Yes, there's {word(w['code'])} right now."
        first = time.localtime(max(falls[0]["t"], now))
        return f"Yes, {word(falls[0]['code'])} from around {first.tm_hour}:00 {when}."
    if day == "tomorrow" and len(w["days"]) > 1:
        d = w["days"][1]
        return f"Tomorrow will be {word(d['code'])}, between {deg(d['lo']).rsplit(' ', 1)[0]} and {deg(d['hi'])}." if d["code"] < 51 \
            else f"Tomorrow there'll be {word(d['code'])}, between {deg(d['lo']).rsplit(' ', 1)[0]} and {deg(d['hi'])}."
    if day == "tonight":
        later = [h for h in w["hours"] if h["t"] > now and h["t"] < now + 12 * 3600]
        if later:
            low = min(later, key=lambda h: h["temp"])
            return f"Tonight it goes down to {deg(low['temp'])}, {word(max(h['code'] for h in later))}."
    text = f"It's {deg(w['temp'])} and {word(w['code'])} in {w['city']}." if w["code"] < 51 else f"It's {deg(w['temp'])} with {word(w['code'])} in {w['city']}."
    if abs(w["feels"] - w["temp"]) >= 3:
        text += f" It feels like {deg(w['feels'])}."
    return text
