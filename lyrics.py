"""Time-synced lyrics from LRCLIB (free, no account) and missing covers from iTunes."""

from __future__ import annotations

import logging
import re

import aiohttp
import yaml

log = logging.getLogger("lyrics")

_STAMP = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
_WORD = re.compile(r"<(\d+):(\d+(?:\.\d+)?)>")


def _seconds(m: str, s: str) -> float:
    return int(m) * 60 + float(s.replace(":", "."))


def parse_lrc(text: str) -> list[dict]:
    """[{t, text, words?}] sorted by time. `words` only when the file has word timing."""
    lines = []
    for raw in text.splitlines():
        stamps = _STAMP.findall(raw)
        if not stamps:
            continue
        body = _STAMP.sub("", raw).strip()
        words = []
        if _WORD.search(body):
            parts = _WORD.split(body)  # [before, m, s, word, m, s, word...]
            for i in range(1, len(parts) - 2, 3):
                if parts[i + 2].strip():
                    words.append({"t": _seconds(parts[i], parts[i + 1]), "text": parts[i + 2]})
            body = " ".join(_WORD.sub("", body).split())
        for m, s in stamps:
            line = {"t": _seconds(m, s), "text": body}
            if words and len(stamps) == 1:
                line["words"] = words
            lines.append(line)
    return sorted(lines, key=lambda l: l["t"])


def parse_lyricsfile(text: str) -> list[dict]:
    """LRCLIB's newer format, which can hold a time for every word."""
    try:
        doc = yaml.load(text, getattr(yaml, "CSafeLoader", yaml.SafeLoader))
        lines = []
        for raw in doc.get("lines") or []:
            if raw.get("start_ms") is None:
                continue
            words = []
            for w in raw.get("words") or []:
                if w.get("text") and w.get("start_ms") is not None:
                    word = {"t": w["start_ms"] / 1000, "text": str(w["text"])}
                    if w.get("end_ms"):
                        word["end"] = w["end_ms"] / 1000
                    words.append(word)
            full = "".join(str(w.get("text") or "") for w in raw.get("words") or [])
            line = {"t": raw["start_ms"] / 1000, "text": (full or str(raw.get("text") or "")).strip()}
            if raw.get("end_ms"):
                line["end"] = raw["end_ms"] / 1000
            if words and "".join(w["text"] for w in words) == full:
                line["words"] = words
            lines.append(line)
        return sorted(lines, key=lambda l: l["t"])
    except (yaml.YAMLError, AttributeError, TypeError) as e:
        log.info("Unreadable word timing: %s", type(e).__name__)
        return []


def read_hit(hit: dict | None) -> list[dict]:
    if not hit:
        return []
    if hit.get("hasWordSync") and hit.get("lyricsfile"):
        lines = parse_lyricsfile(hit["lyricsfile"])
        if lines:
            return lines
    return parse_lrc(hit.get("syncedLyrics") or "")


_NO_SPACES = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\u0e00-\u0e7f]")


def _weight(word: str) -> float:
    """Roughly how long a word takes to sing: vowel groups, plus a breath after punctuation."""
    beats = len(re.findall(r"[aeiouyäöüàáâèéêëìíîòóôùúûæøåœаеёиоуыэюя]+", word.lower())) or 1
    return beats + 0.05 * len(word) + (0.6 if word.rstrip()[-1:] in ",.;:!?…" else 0)


def finish(lines: list[dict], guess: bool) -> list[dict]:
    """Give every word a start and an end. Words without real times get estimated ones."""
    for i, line in enumerate(lines):
        after = lines[i + 1]["t"] if i + 1 < len(lines) else line["t"] + 6
        words = line.get("words")
        if words:
            for n, w in enumerate(words):
                if "end" not in w:
                    limit = words[n + 1]["t"] if n + 1 < len(words) else min(line.get("end", after), w["t"] + 1.5)
                    w["end"] = min(limit, w["t"] + 4)
                w["end"] = max(w["end"], w["t"] + 0.05)
        elif guess and line["text"]:
            if _NO_SPACES.search(line["text"]):
                parts = re.findall(r"[A-Za-z0-9']+\s*|\S\s*", line["text"])
            else:
                parts = re.findall(r"\S+\s*", line["text"])
            weights = [_weight(p) for p in parts]
            total = sum(weights)
            # Fill the time until the next line, but don't crawl when a long pause follows.
            span = min(max(after - line["t"], 0.3) * 0.9, 0.4 + total * 0.38)
            t, line["words"], line["guess"] = line["t"], [], True
            for part, weight in zip(parts, weights):
                d = span * weight / total
                line["words"].append({"t": round(t, 3), "end": round(t + d, 3), "text": part})
                t += d
    return lines


def pick(results: list[dict], duration: float) -> dict | None:
    """Best synced search hit. A different length means a different recording, so skip those."""
    synced = [r for r in results if r.get("syncedLyrics")]
    if not duration:
        return next((r for r in synced if r.get("hasWordSync")), synced[0] if synced else None)
    close = [r for r in synced if abs((r.get("duration") or 0) - duration) <= 4]
    # Real word timing beats a slightly closer length.
    rank = lambda r: (not (r.get("hasWordSync") and abs(r["duration"] - duration) <= 2), abs(r["duration"] - duration))
    return min(close, key=rank) if close else None


def simple(title: str) -> str:
    """'Song (feat. X) - 2011 Remaster' -> 'Song'"""
    title = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", title)
    title = re.sub(r"\s+-\s+.*(remaster|version|edit|mix|live|mono|stereo).*$", "", title, flags=re.I)
    return title.strip()


class Lookup:
    API = "https://lrclib.net/api"

    def __init__(self, session: aiohttp.ClientSession):
        self.http = session

    async def _json(self, url: str, params: dict):
        timeout = aiohttp.ClientTimeout(total=15)
        async with self.http.get(url, params=params, timeout=timeout) as r:
            if r.status == 404:
                return None
            r.raise_for_status()
            return await r.json(content_type=None)

    async def lyrics(self, title: str, artist: str, album: str, duration: float) -> list[dict]:
        if not title or not artist:
            return []
        lines: list[dict] = []
        if duration:
            exact = {"track_name": title, "artist_name": artist, "duration": str(round(duration))}
            if album:
                exact["album_name"] = album
            try:
                hit = await self._json(f"{self.API}/get", exact)
                lines = read_hit(hit)
                if any("words" in l for l in lines):
                    return lines
            except (aiohttp.ClientError, TimeoutError) as e:
                log.info("Exact lookup failed: %s", str(e) or type(e).__name__)
        first_artist = re.split(r",|;| & | feat\.? | x ", artist)[0].strip()
        query = {"track_name": simple(title) or title, "artist_name": first_artist}
        try:
            found = pick(await self._json(f"{self.API}/search", query) or [], duration)
        except (aiohttp.ClientError, TimeoutError):
            if lines:
                return lines
            raise
        # Someone may have uploaded the same song with word timing.
        if lines and not (found and found.get("hasWordSync")):
            return lines
        return read_hit(found) or lines

    async def cover(self, title: str, artist: str) -> str:
        data = await self._json(
            "https://itunes.apple.com/search",
            {"term": f"{artist} {simple(title)}", "entity": "song", "limit": "1"},
        )
        hits = (data or {}).get("results") or []
        return hits[0].get("artworkUrl100", "").replace("100x100", "600x600") if hits else ""
