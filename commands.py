"""Turns a spoken sentence into something to do. Plain rules, no internet, no AI service."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from difflib import get_close_matches

_ONES = dict(zip("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                 "sixteen seventeen eighteen nineteen".split(), range(20)))
_TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10)))
_TENS["fourty"] = 40


def digits(text: str) -> str:
    """'twenty five minutes' -> '25 minutes'"""
    out: list[str] = []
    open_tens = False  # the last word was "twenty": "five" may still join it
    for word in re.sub(r"(?<=[a-z])-(?=[a-z])", " ", text).split():
        if word in _TENS:
            out.append(str(_TENS[word]))
            open_tens = True
            continue
        if word in _ONES:
            if open_tens and 0 < _ONES[word] < 10:
                out[-1] = str(int(out[-1]) + _ONES[word])
            else:
                out.append(str(_ONES[word]))
        elif word == "hundred":
            if out and out[-1] in ("a", "1"):
                out.pop()
            out.append("100")
        else:
            out.append(word)
        open_tens = False
    return " ".join(out)


def clean(text: str) -> str:
    text = text.lower().replace("’", "'").replace("o'clock", " ").replace("a.m.", "am").replace("p.m.", "pm")
    text = re.sub(r"(?<!\d)[.,!?;:]|[.,!?;:](?!\d)|[\"“”]", " ", text).replace("%", " percent")
    text = " ".join(text.split())
    polite = r"^(?:(?:please|okay|ok|hey|so|um|uh|and|now|can you|could you|would you|will you|i want you to|i'd like you to|i want to|let's) )+"
    text = re.sub(polite, "", text)
    return re.sub(r" (?:please|for me|thanks|thank you)$", "", text)


def duration(text: str) -> float | None:
    """Seconds in 'an hour and a half', '90 seconds', '2 minutes 30'."""
    t = digits(text)
    t = re.sub(r"\bhalf an? hour\b", "30 minutes", t)
    t = re.sub(r"\bhalf an? minute\b", "30 seconds", t)
    t = re.sub(r"\b(?:a )?quarter of an hour\b", "15 minutes", t)
    t = re.sub(r"\b(?:an?|1) (hour|minute) and a half\b", r"1.5 \1", t)
    t = re.sub(r"\b(\d+) and a half (hour|minute)", r"\1.5 \2", t)
    t = re.sub(r"\b(\d+) (hour|minute)s? and a half\b", r"\1.5 \2", t)
    t = re.sub(r"\ban? (hour|minute|second)\b", r"1 \1", t)
    unit = {"h": 3600, "m": 60, "s": 1}
    found = re.findall(r"(\d+(?:\.\d+)?) ?(hours?|hrs?|minutes?|mins?|seconds?|secs?)\b", t)
    if found:
        total = sum(float(n) * unit[u[0]] for n, u in found)
        rest = re.search(r"(hour|minute)s?(?: and)? (\d+)$", t)  # "2 minutes 30"
        if rest:
            total += int(rest[2]) * (60 if rest[1] == "hour" else 1)
        return total
    bare = re.search(r"\b(?:for|to|of) (\d+(?:\.\d+)?)$", t)
    return float(bare[1]) * 60 if bare else None


def clock_time(text: str, now: datetime) -> datetime | None:
    """The next time it is 'half past seven', '7:30', '6 pm tomorrow'..."""
    t = digits(text)
    evening = bool(re.search(r"\b(pm|evening|tonight|afternoon)\b", t))
    morning = bool(re.search(r"\b(am|morning)\b", t))
    if re.search(r"\bmidnight\b", t):
        h, m = 0, 0
    elif re.search(r"\b(noon|midday)\b", t):
        h, m = 12, 0
    elif x := re.search(r"\b(half|quarter|\d{1,2})(?: minutes?)? (past|to) (\d{1,2})\b", t):
        m = {"half": 30, "quarter": 15}.get(x[1]) or int(x[1]) if x[1].isdigit() else {"half": 30, "quarter": 15}[x[1]]
        h = int(x[3])
        if x[2] == "to":
            h, m = h - 1, 60 - m
    elif x := re.search(r"\b(\d{1,2})(?:[:. ](\d{2}))?(?= ?(?:am|pm)\b|\b)", t):
        h, m = int(x[1]), int(x[2] or 0)
    else:
        return None
    if h > 24 or h < 0 or m > 59:
        return None
    if 0 < h < 12 and evening:
        h += 12
    elif h == 12 and morning:
        h = 0
    elif 1 <= h <= 4 and not morning and "wake" not in t:
        h += 12  # nobody means three at night
    day = now + timedelta(days=1 if "tomorrow" in t else 0)
    when = day.replace(hour=h % 24, minute=m, second=0, microsecond=0)
    return when if when > now else when + timedelta(days=1)


VERBS = ["play", "skip", "pause", "stop", "next", "set", "cancel", "resume", "volume", "louder", "quieter", "previous",
         "turn", "what's", "what", "how", "will", "add", "wake", "shuffle", "mute", "snooze", "remind"]
MISHEARD = {"place": "play", "plays": "play", "played": "play", "paws": "pause", "pose": "pause", "clay": "play",
            "kip": "skip", "hit": "skip", "sat": "set", "said": "set", "weigh": "play", "week": "wake"}


def understand(text: str, now: datetime | None = None) -> tuple[str, dict]:
    """(what to do, details). ('unknown', {}) when nothing fits."""
    now = now or datetime.now()
    t = clean(text)
    if not t:
        return "nothing", {}
    found = _match(t, now)
    if found[0] == "unknown":  # one misheard first word is common: try again with the likeliest verb
        first, _, rest = t.partition(" ")
        guess = MISHEARD.get(first) or next(iter(get_close_matches(first, VERBS, 1, 0.7)), "")
        if guess and guess != first:
            found = _match(f"{guess} {rest}".strip(), now)
    if found[0] == "unknown":  # a line of the song that's playing can get in before the command
        parts = [p for p in re.split(r"[.!?]\s+", text.strip()) if p.strip()]
        if len(parts) > 1:
            found = understand(parts[-1], now)
    return found


def _match(t: str, now: datetime) -> tuple[str, dict]:
    n = digits(t)
    has = lambda p: re.search(rf"\b(?:{p})\b", t)

    if re.fullmatch(r"never ?mind|forget it|nothing|cancel|be quiet|shut up|no", t):
        return "nothing", {}
    if re.fullmatch(r"(what can (you do|i say)|help)( me)?", t):
        return "help", {}
    if has("snooze"):
        return "snooze", {"seconds": duration(t) or 540}

    # timers and alarms
    timerish = has("timers?") or re.match(r"(remind me|count ?down)", t)
    alarmish = has("alarms?") or has("wake me")
    if (timerish or alarmish) and has("cancel|delete|remove|stop|clear|turn off|switch off"):
        what = "alarm" if alarmish else "timer"
        name = re.search(r"(?:cancel|delete|remove|stop|clear) (?:the |my )?(.*?) ?(?:timers?|alarms?)", t)
        name = re.sub(r"\b(all|the|my|of|both|every)\b", "", name[1]).strip() if name else ""
        return f"cancel_{what}", {"name": name}
    if timerish and has("how (?:much|long)|left|remaining"):
        return "timer_left", {}
    if alarmish and has("when|what time|which|do i have|is there"):
        return "alarm_when", {}
    if alarmish:
        ahead = duration(t) if re.search(r"\bin (?:an? |half |\d)", n) else None
        when = now + timedelta(seconds=ahead) if ahead else clock_time(t, now)
        return ("set_alarm", {"at": when}) if when else ("ask", {"text": "For what time?", "lead": "set an alarm for"})
    if timerish:
        seconds = duration(t)
        name = re.search(r"\b(?:called|named|labell?ed) (.+)$", t) or re.search(r"\bset (?:a |an |the |another )?(?!timer|an? timer|the timer)(.+?) timer\b", n) \
            or re.search(r"remind me (?:in .*? )?to (.+?)(?: in \d.*)?$", n)
        label = name[1] if name else ""
        if re.search(r"\d|\b(hour|minute|second|new|new)s?\b", label) and not re.search(r"called|named|remind", t):
            label = ""
        label = re.sub(r" (?:for|in) \d.*$", "", label)
        return ("set_timer", {"seconds": seconds, "name": label.strip()}) if seconds else ("ask", {"text": "For how long?", "lead": "set a timer for"})

    # time, date, weather
    if re.search(r"\bwhat(?:'s| is)? (?:the )?time\b|what time is it|tell me the time", t):
        return "time", {}
    if re.search(r"\bwhat(?:'s| is)? (?:the |today's )?(?:date|day)\b|what day is it", t):
        return "date", {}
    if has("weather|temperature|forecast|rain|raining|snow|snowing|umbrella|cold|warm|hot|degrees|jacket") and not re.match(r"(play|add|queue)\b", t) \
            and (has("weather|temperature|forecast") or len(t.split()) <= 3 or re.match(r"(will|is|are|do|does|should|what|what's|how|how's|when|tell)\b", t)):
        return "weather", {"day": "tomorrow" if has("tomorrow") else "tonight" if has("tonight|evening") else "today",
                           "wet": bool(has("rain|raining|umbrella|snow|snowing"))}

    # volume
    if has("volume|louder|quieter|softer|mute|unmute|turn it (?:up|down)|turn (?:up|down)") or re.fullmatch(r"(turn )?(the )?(music |sound )?(up|down)", t):
        if has("unmute"):
            return "volume", {"mute": False}
        if has("mute"):
            return "volume", {"mute": True}
        if has("max|maximum|full"):
            return "volume", {"to": 100}
        x = re.search(r"\b(by )?(\d{1,3})\b", n)
        down = bool(has("down|quieter|softer|lower|decrease|reduce"))
        if x and not x[1]:
            return "volume", {"to": min(int(x[2]), 100)}
        step = int(x[2]) if x else 25 if has("a lot|much|way") else 10
        return "volume", {"by": -step if down else step}

    # music
    if re.search(r"\bwhat(?:'s| is)? (?:this|playing|that song|that)\b|what (?:song|track|music) is|who (?:sings|is this|is singing|made this)|which song|name of (?:this|the) song", t):
        return "whats_playing", {}
    if re.fullmatch(r"(?:skip|next)(?: (?:this|the|that|to the next|it))?(?: (?:song|track|one|next|next song))?|play the next(?: (?:song|track|one))?|i don't like this(?: song)?", t):
        return "next", {}
    if re.fullmatch(r"(?:previous|last|go back|back)(?: (?:to|the|a|one|last|previous|song|track))*|play (?:the )?(?:previous|last)(?: (?:song|track|one))?(?: again)?", t):
        return "prev", {}
    if re.fullmatch(r"(?:restart|start over|replay|play (?:this|that|it) again|again|start again|from the (?:start|beginning))(?: (?:the|this|song|track|from the beginning))*", t):
        return "restart", {}
    if re.fullmatch(r"(?:pause|stop|halt|quiet|silence)(?: (?:the|this|playing|music|song|playback|spotify|it))*|turn off the music|turn the music off", t):
        return "pause", {}
    if re.fullmatch(r"(?:play|resume|continue|unpause|go on|keep going|start)(?: (?:the|some|playing|music|song|playback|spotify|it|again))*", t):
        return "resume", {}
    if x := re.fullmatch(r"(?:turn )?(?:on )?(?:shuffle|random)(?: (?:the music|songs|mode))?(?: (on|off))?|turn (?:shuffle )?(on|off)(?: shuffle)?", t):
        if "shuffle" in t:
            return "shuffle", {"on": "off" not in t}
    if x := re.fullmatch(r"(?:add|queue|play next|put) (.+?)(?: (?:to|in|on) (?:the |my )?queue| next)?", t):
        return "queue", _music(x[1])
    if x := re.fullmatch(r"(?:play|put on|start|listen to|i want to hear|i wanna hear|throw on) (.+)", t):
        return "play", _music(x[1])
    return "unknown", {}


def _music(t: str) -> dict:
    t = re.sub(r"(?: on| from| in| with)? spotify$", "", t).strip()
    t = re.sub(r"^(?:me |us )", "", t)
    if x := re.fullmatch(r"(?:the |an? |some )?(album|playlist|song|track|record)s? (?:called |named )?(.+)", t):
        kind = {"track": "song", "record": "album"}.get(x[1], x[1])
        if x[2].startswith("by "):  # "a song by Falco"
            return {"kind": "artist", "name": x[2][3:], "artist": ""}
        name, _, artist = x[2].rpartition(" by ")
        return {"kind": kind, "name": name or x[2] if name else x[2], "artist": artist if name else ""}
    if x := re.fullmatch(r"(?:the )?(.+?) (album|playlist)", t):
        return {"kind": x[2], "name": re.sub(r"^(?:an? |some )", "", x[1]), "artist": ""}
    if x := re.fullmatch(r"(?:something|anything|music|songs?|stuff|tracks?|some (?:music|songs?|stuff)|(?:the )?(?:best|top songs|hits)) (?:by|of|from) (.+)", t):
        return {"kind": "artist", "name": x[1], "artist": ""}
    if t.startswith("some "):
        name = re.sub(r" (?:music|songs?)$", "", t[5:])
        return {"kind": "some", "name": name, "artist": ""}
    if x := re.fullmatch(r"(.+) (?:music|songs)", t):
        return {"kind": "some", "name": x[1], "artist": ""}
    name, _, artist = t.rpartition(" by ")
    return {"kind": "song" if name else "any", "name": name or t, "artist": artist if name else ""}


# ---- saying things

def say_time(when: datetime) -> str:
    return f"{when.hour}:{when.minute:02d}"


def say_duration(seconds: float) -> str:
    s = int(round(seconds))
    parts = [(s // 3600, "hour"), (s % 3600 // 60, "minute"), (s % 60, "second")]
    if s >= 3600:
        parts = parts[:2]
    said = [f"{n} {u}{'' if n == 1 else 's'}" for n, u in parts if n]
    return " and ".join(said) if said else "less than a second"
