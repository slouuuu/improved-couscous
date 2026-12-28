"""Hears "Hey Computer", understands the sentence after it, and answers out loud.

Everything runs on this PC: no recording and no text leaves it. ./voice.sh sets it up.
  python voice.py setup     download the speech models
  python voice.py test      say something and see what it hears
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path

log = logging.getLogger("voice")
HERE = Path(__file__).parent
MODELS = HERE / "voice"
RATE = 16000
BLOCK = 1600  # a tenth of a second

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
KWS, ASR, TTS = "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01", "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8", "vits-piper-en_GB-alba-medium"
FILES = [  # where, what, size in MB, sha256
    ("asr-models/silero_vad.onnx", "hears when you start and stop", 1, "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"),
    (f"kws-models/{KWS}.tar.bz2", "wake word", 17, "f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a"),
    (f"tts-models/{TTS}.tar.bz2", "speaking voice", 65, "fcd45962906933eec4431d3688f7d74aaac8713c87c6717f91fd3b23463aa1a1"),
    (f"asr-models/{ASR}.tar.bz2", "speech recognition", 466, "45894326b0394a80b928be7f80dad937e94275acd0ebbd8de356c95f4d539f9d"),
]


def ready() -> bool:
    return (MODELS / "ready").exists()


def setup() -> None:
    MODELS.mkdir(exist_ok=True)
    for path, what, size, want in FILES:
        name = path.rsplit("/", 1)[1]
        done = MODELS / name.removesuffix(".tar.bz2")
        if done.exists():
            continue
        part = MODELS / (name + ".part")
        digest, got = hashlib.sha256(), 0
        with urllib.request.urlopen(BASE + path, timeout=60) as r, open(part, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
                digest.update(chunk)
                got += len(chunk)
                print(f"\r  {what}: {got >> 20} of {size} MB ", end="", flush=True)
        if digest.hexdigest() != want:
            part.unlink()
            raise SystemExit("\nThat download was damaged. Please run this again.")
        if name.endswith(".tar.bz2"):
            print("- unpacking", end="", flush=True)
            unpack = MODELS / "unpack"
            shutil.rmtree(unpack, ignore_errors=True)
            with tarfile.open(part) as t:
                t.extractall(unpack, filter="data")
            shutil.rmtree(unpack / done.name / "test_wavs", ignore_errors=True)
            (unpack / done.name).rename(done)
            shutil.rmtree(unpack)
            part.unlink()
        else:
            part.rename(done)
        print("- done")
    (MODELS / "ready").touch()


# ---- the computer's sound

def pactl(*args: str) -> str:
    try:
        return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=3,
                              env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def system_volume(to: int | None = None, by: int = 0, mute: bool | None = None) -> int | None:
    if mute is not None:
        pactl("set-sink-mute", "@DEFAULT_SINK@", "1" if mute else "0")
        return None
    x = re.search(r"(\d+)%", pactl("get-sink-volume", "@DEFAULT_SINK@"))
    if not x:
        return None
    new = max(0, min(100, to if to is not None else int(x[1]) + by))
    pactl("set-sink-mute", "@DEFAULT_SINK@", "0")
    pactl("set-sink-volume", "@DEFAULT_SINK@", f"{new}%")
    return new


class Ducking:
    """Turns everything else down while someone talks, then back up."""

    SHARE = 0.22

    def __init__(self):
        self.lock = threading.Lock()
        self.saved: dict[int, tuple[str, int, int]] = {}  # stream: (app, volume before, volume now)
        # Linux remembers a volume per app. An app that closed its stream while turned down would
        # come back quiet, even hours later, so it is owed its old volume until it is seen again.
        self.owed: dict[str, tuple[int, int]] = {}

    @staticmethod
    def streams() -> list[tuple[int, str, int]]:
        try:
            found = json.loads(pactl("-f", "json", "list", "sink-inputs") or "[]")
        except ValueError:
            return []
        out = []
        for s in found:
            props, volume = s.get("properties", {}), s.get("volume") or {}
            if props.get("application.process.id") == str(os.getpid()) or not volume:
                continue
            level = max(int(str(v.get("value_percent", "0")).strip("% ") or 0) for v in volume.values())
            out.append((s["index"], props.get("application.name") or props.get("node.name") or "", level))
        return out

    def down(self) -> None:
        with self.lock:
            for n, app, level in self.streams():
                if n not in self.saved and level > 5:
                    low = max(int(level * self.SHARE), 1)
                    self.saved[n] = (app, level, low)
                    pactl("set-sink-input-volume", str(n), f"{low}%")

    def up(self) -> None:
        with self.lock:
            if self.saved:
                now = {n for n, _, _ in self.streams()}
                for n, (app, before, low) in self.saved.items():
                    if n not in now:
                        self.owed[app] = (before, low)
                saved, self.saved = self.saved, {}
                for n, app, level in self.streams():
                    if n in saved and abs(level - saved[n][2]) <= 1:  # if someone changed it by hand, leave it
                        pactl("set-sink-input-volume", str(n), f"{saved[n][1]}%")
        self.settle()

    def settle(self) -> None:
        with self.lock:
            if self.owed and not self.saved:
                for n, app, level in self.streams():
                    if app in self.owed:
                        before, low = self.owed.pop(app)
                        if abs(level - low) <= 1:
                            pactl("set-sink-input-volume", str(n), f"{before}%")


class Speaker:
    """Plays short sounds, one at a time."""

    def __init__(self):
        self.lock = threading.Lock()
        self.halt = threading.Event()
        self.busy = False

    def play(self, samples, rate: int, level: float = 1.0) -> None:
        import numpy as np
        import soundcard as sc

        with self.lock:
            self.halt.clear()
            self.busy = True
            try:
                data = np.asarray(samples, np.float32) * level
                with sc.default_speaker().player(samplerate=rate, channels=1, blocksize=1024) as out:
                    for i in range(0, len(data), rate // 10):
                        if self.halt.is_set():
                            break
                        out.play(data[i:i + rate // 10])
                    else:
                        out.play(np.zeros(rate // 5, np.float32))  # push the last bit out
            finally:
                self.busy = False

    @staticmethod
    def tone(notes: list[tuple[float, float, float]], length: float, rate: int = 24000):
        """Soft bell notes: (start, pitch, loudness)."""
        import numpy as np

        out = np.zeros(int(rate * length), np.float32)
        for start, pitch, loud in notes:
            t = np.arange(len(out) - int(start * rate)) / rate
            bell = np.sin(2 * np.pi * pitch * t) * np.exp(-t * 5) + 0.35 * np.sin(2 * np.pi * pitch * 2.01 * t) * np.exp(-t * 9)
            out[int(start * rate):] += (bell * np.minimum(t * 200, 1) * loud).astype(np.float32)
        return out, rate

    def blip(self) -> None:
        self.play(*self.tone([(0, 660, 0.12), (0.07, 990, 0.12)], 0.35))

    def ring(self, kind: str, step: int) -> None:
        loud = min(0.12 + step * 0.03, 0.45)
        if kind == "alarm":  # rises gently
            notes = [(0, 523, loud), (0.25, 659, loud), (0.5, 784, loud), (0.85, 1047, loud)]
        else:
            notes = [(0, 880, loud), (0.18, 1109, loud), (0.55, 880, loud), (0.73, 1109, loud)]
        self.play(*self.tone(notes, 1.7))


# ---- the microphone

class Brain:
    """The speech models."""

    def __init__(self, wake_word: str, speak: bool = True):
        import sentencepiece
        import sherpa_onnx as so

        threads = min(4, max(1, (os.cpu_count() or 2) - 1))
        k, end = MODELS / KWS, "-epoch-12-avg-2-chunk-16-left-64.int8.onnx"
        pieces = sentencepiece.SentencePieceProcessor()
        pieces.load(str(k / "bpe.model"))
        spell = lambda words, tag, tune="": " ".join(pieces.encode(words.upper(), out_type=str)) + f" {tune}@{tag}"
        (MODELS / "keywords.txt").write_text(
            spell(wake_word, "WAKE") + "\n" + spell("stop", "STOP", ":3.0 #0.05 ") + "\n", encoding="utf-8")
        self.kws = so.KeywordSpotter(
            tokens=str(k / "tokens.txt"), encoder=str(k / f"encoder{end}"), decoder=str(k / f"decoder{end}"),
            joiner=str(k / f"joiner{end}"), keywords_file=str(MODELS / "keywords.txt"), num_threads=1,
            keywords_score=2.5, keywords_threshold=0.06)
        a = MODELS / ASR
        self.asr = so.OfflineRecognizer.from_transducer(
            encoder=str(a / "encoder.int8.onnx"), decoder=str(a / "decoder.int8.onnx"), joiner=str(a / "joiner.int8.onnx"),
            tokens=str(a / "tokens.txt"), num_threads=threads, model_type="nemo_transducer")
        c = so.VadModelConfig()
        c.silero_vad.model = str(MODELS / "silero_vad.onnx")
        c.silero_vad.threshold = 0.45
        c.silero_vad.min_silence_duration = 0.25
        c.silero_vad.min_speech_duration = 0.1
        c.sample_rate = RATE
        self.vad = so.VoiceActivityDetector(c, buffer_size_in_seconds=30)
        self.tts = None
        if speak:
            v = MODELS / TTS
            self.tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
                vits=so.OfflineTtsVitsModelConfig(model=str(v / "en_GB-alba-medium.onnx"), tokens=str(v / "tokens.txt"),
                                                  data_dir=str(v / "espeak-ng-data")), num_threads=threads)))

    def hear(self, audio) -> str:
        import numpy as np

        s = self.asr.create_stream()
        loud = float(np.abs(audio).max()) or 1.0
        s.accept_waveform(RATE, np.concatenate([np.zeros(RATE // 4, np.float32), audio * min(0.7 / loud, 20), np.zeros(RATE // 3, np.float32)]))
        self.asr.decode_stream(s)
        return s.result.text.strip()

    def say(self, text: str):
        a = self.tts.generate(text, sid=0, speed=1.05)
        return a.samples, a.sample_rate


class Voice:
    """Listens in its own thread and hands sentences to `answer(text) -> (reply, say it?)`."""

    def __init__(self, cfg: dict, answer, show, ringing, stop_ringing):
        self.cfg, self.answer, self.show = cfg, answer, show
        self.ringing, self.stop_ringing = ringing, stop_ringing
        self.speaker, self.ducking = Speaker(), Ducking()
        self.tapped = threading.Event()  # someone pressed the microphone button
        self.quit = threading.Event()
        self.on = False
        words = [re.escape(w) for w in cfg["wake_word"].lower().split()]
        # The wake word, or its end, is often still in the recording: "...puter, play some jazz".
        last = rf"\w*{words[-1][-4:]}s?"
        self.wake_tail = re.compile(rf"^.{{0,14}}?\b{last}\b\W*|^\W*{words[0]}\b\W*$", re.I)

    async def run(self) -> None:
        if not ready():
            log.warning("Voice: run ./voice.sh once to set it up")
            return
        self.loop = asyncio.get_running_loop()
        done = self.loop.create_future()

        def work() -> None:
            error = None
            try:
                self._listen()
            except Exception as e:
                error = e
            finally:
                self.ducking.up()
            self.loop.call_soon_threadsafe(lambda: done.done() or (done.set_exception(error) if error else done.set_result(None)))

        threading.Thread(target=work, daemon=True, name="voice").start()
        ring = asyncio.create_task(self._ring())
        try:
            await done
        finally:
            self.quit.set()
            self.speaker.halt.set()
            ring.cancel()
            self.ducking.up()
            self.on = False

    async def _ring(self) -> None:
        step, ducked = 0, False
        while True:
            item = self.ringing()
            if item:
                if not ducked:
                    ducked = True
                    await asyncio.to_thread(self.ducking.down)
                await asyncio.to_thread(self.speaker.ring, item["kind"], step)
                step += 1
                await asyncio.sleep(1.0)  # a gap, so "stop" can be heard
            else:
                step = 0
                if ducked:
                    ducked = False
                    await asyncio.to_thread(self.ducking.up)
                if self.ducking.owed:
                    await asyncio.to_thread(self.ducking.settle)
                await asyncio.sleep(0.2 if not self.ducking.owed else 1)

    def _show(self, state: str, **more) -> None:
        self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.show({"type": "voice", "state": state, **more})))

    def _listen(self) -> None:
        import numpy as np
        import soundcard as sc

        brain = self.brain = Brain(self.cfg["wake_word"], self.cfg["speak"])
        fails = 0
        while not self.quit.is_set():
            try:
                mic = sc.default_microphone()
                stream = brain.kws.create_stream()
                recent: deque = deque(maxlen=10)
                with mic.recorder(samplerate=RATE, channels=1, blocksize=BLOCK) as rec:
                    read = lambda: np.asarray(rec.record(numframes=BLOCK), np.float32).reshape(BLOCK, -1).mean(axis=1)
                    log.info('Voice is on: say "%s" (microphone: %s)', self.cfg["wake_word"].title(), mic.name)
                    self.on, fails = True, 0
                    while not self.quit.is_set():
                        block = read()
                        recent.append(block)
                        stream.accept_waveform(RATE, block)
                        word = ""
                        while brain.kws.is_ready(stream):
                            brain.kws.decode_stream(stream)
                            if found := brain.kws.get_result(stream):
                                word = found
                                brain.kws.reset_stream(stream)
                        if word == "STOP" and self.ringing():
                            log.info('Heard "stop"')
                            self.speaker.halt.set()
                            self.loop.call_soon_threadsafe(self.stop_ringing)
                        elif word == "WAKE" or self.tapped.is_set():
                            self.tapped.clear()
                            self._command(brain, read, list(recent) if word == "WAKE" else [])
                            catch_up(read)
                            stream = brain.kws.create_stream()
                            recent.clear()
            except Exception as e:  # unplugged microphone, restarted sound server
                self.on = False
                fails += 1
                log.warning("The microphone stopped (%s); trying again", str(e) or type(e).__name__)
                self.quit.wait(min(3 * fails, 30))

    def _record(self, brain: Brain, read, before: list, patience: float = 5.0):
        """Record until the sentence is over. None when nobody said anything."""
        import numpy as np

        brain.vad.reset()
        audio, talked, silent, shown = list(before), 0.0, 0.0, 0.0
        while not self.quit.is_set():
            block = read()
            audio.append(block)
            brain.vad.accept_waveform(block)
            while not brain.vad.empty():
                brain.vad.pop()
            if brain.vad.is_speech_detected():
                talked += 0.1
                silent = 0.0
            else:
                silent += 0.1
            total = (len(audio) - len(before)) * 0.1
            if time.monotonic() - shown > 0.09:
                shown = time.monotonic()
                level = min(float(np.sqrt((block**2).mean())) * 12, 1.0)
                self._show("listening", level=round(level**0.6, 2))
            if talked >= 0.35 and silent >= 0.75 or total > 12:
                break
            if before and talked < 0.35 and silent >= 1.0:
                break  # a short command may already be in there, spoken in one breath with the wake word
            if talked < 0.35 and total > patience:
                return None
        return np.concatenate(audio)

    def _command(self, brain: Brain, read, before: list) -> None:
        self.speaker.halt.set()
        self._show("listening", level=0)
        threading.Thread(target=self.ducking.down, daemon=True).start()
        lead = ""
        try:
            for attempt in range(3):
                audio = self._record(brain, read, before)
                if audio is None:
                    log.info("Woke up, but nobody said anything")
                    return
                self._show("thinking", heard="")
                started = time.monotonic()
                text = brain.hear(audio)
                log.debug("Raw: %s", text)
                if before:
                    text = self.wake_tail.sub("", text, count=1).strip()
                log.info('Heard "%s" (%.1f s)', text, time.monotonic() - started)
                before = []
                if not text:  # only the wake word so far; the sentence is still to come
                    self._show("listening", level=0)
                    continue
                self._show("thinking", heard=text)
                spoken = f"{lead} {text}".strip()
                future = asyncio.run_coroutine_threadsafe(self.answer(spoken), self.loop)
                reply, aloud, lead = future.result(20)
                self._show("answer", heard=text, text=reply)
                if reply and aloud and brain.tts:
                    self.speaker.play(*brain.say(reply), level=0.9)
                if not lead:
                    if reply:
                        time.sleep(0.6 if aloud and brain.tts else 1.6)
                    return
                catch_up(read)
        except Exception as e:
            log.warning("That went wrong: %s", str(e) or type(e).__name__)
            self._show("answer", heard="", text="Sorry, that didn't work.")
            time.sleep(1.5)
        finally:
            self._show("off")
            self.ducking.up()


def catch_up(read) -> None:
    """Skip what piled up while we were talking ourselves."""
    for _ in range(400):
        started = time.monotonic()
        read()
        if time.monotonic() - started > 0.06:  # had to wait for it, so this is now
            return


def test() -> None:
    import numpy as np
    import soundcard as sc

    if not ready():
        raise SystemExit("Run ./voice.sh first")
    print("Loading...", flush=True)
    brain = Brain("hey computer", speak=False)
    mic = sc.default_microphone()
    print(f"Microphone: {mic.name}\nSay something, like \"set a timer for ten minutes\". You have 5 seconds.", flush=True)
    with mic.recorder(samplerate=RATE, channels=1, blocksize=BLOCK) as rec:
        audio = np.asarray(rec.record(numframes=RATE * 5), np.float32).reshape(-1)
    loud = float(np.sqrt((audio**2).mean()))
    print(f"Loudness: {loud:.4f}" + ("  - very quiet. Is this the right microphone, and is it turned up?" if loud < 0.002 else ""))
    print(f"Heard: {brain.hear(audio) or '(nothing)'}")


if __name__ == "__main__":
    {"setup": setup, "test": test}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: print(__doc__))()
