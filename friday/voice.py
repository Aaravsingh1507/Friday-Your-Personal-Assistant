"""Her voice. Replies start playing as soon as the first sentence is made, common answers are
made in advance, and she can be cut off at any moment."""
from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from typing import Callable

import numpy as np

from . import hindi, system
from .config import Settings
from .models import HINDI_VOICE, KOKORO, VOICES, speaks_hindi, verify


def for_speech(text: str) -> str:
    text = re.sub(r"https?://(?:www\.)?([^/\s]+)\S*", r"\1", text)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"[*(\[](?:\w+ly )?(?:smil|laugh|chuckl|giggl|sigh|grin|wink|nod|paus|blush|gasp|whisper|shrug)\w*(?: \w+){0,2}[*)\]]", " ", text, flags=re.I)  # feelings are for her tone, not for reading out
    text = re.sub(r"[*_`#>|~]+", " ", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text)
    text = re.sub(r"\.(py|js|ts|tsx|jsx|json|html|css|md|cpp|env)\b", lambda m: " dot " + (m[1] if len(m[1]) > 3 or m[1] in ("json", "env") else " ".join(m[1])), text)
    return re.sub(r"\s+", " ", text).strip()


def chime(name: str, rate: int) -> np.ndarray:
    """Short soft tones, made here rather than loaded."""
    notes = {"wake": ((660, 0.0), (990, 0.05)), "sleep": ((740, 0.0), (494, 0.09)), "reminder": ((880, 0.0), (1175, 0.12), (880, 0.24))}[name]
    out = np.zeros(int(rate * (notes[-1][1] + 0.22)), np.float32)
    for pitch, at in notes:
        t = np.arange(int(rate * 0.2)) / rate
        tone = (np.sin(2 * np.pi * pitch * t) + 0.25 * np.sin(4 * np.pi * pitch * t)) * np.exp(-t * 26) * np.minimum(1, t * 400) * 0.13
        i = int(rate * at)
        out[i:i + len(tone)] += tone[:len(out) - i].astype(np.float32)
    return out


# How a feeling sounds: speed, pitch, loudness. Small steps, because big ones sound like a cartoon. It costs no memory: it is the same voice.
MOODS = {"sorry": (0.93, 0.972, 0.92), "careful": (0.95, 0.985, 1.0), "glad": (1.05, 1.035, 1.06), "curious": (1.0, 1.018, 1.0), "": (1.0, 1.0, 1.0)}
FEELINGS = [(m, re.compile(p, re.I)) for m, p in (
    ("sorry", r"\bsorry\b|unfortunately|i'm afraid|bad news|oh no\b|that hurts|\b(?:sounds|must be|that's) (?:rough|hard|tough|awful|sad)|\bi could(?:n't| not) (?!be )|\bi can(?:'t|not) (?!wait)|didn't work|went wrong|failed|miss (?:you|him|her|them)|माफ़|अफ़सोस"),
    ("careful", r"careful|watch out|warning|overdue|running (?:low|out)|battery (?:is )?(?:low|at \d\b)|suspicious|not safe|take care|get some (?:rest|sleep)|take a (?:break|breath)|ध्यान"),
    ("glad", r"!\s*$|\b(?:great|lovely|wonderful|brilliant|amazing|awesome|perfect|congratulations|congrats|well done|good news|proud|glad|happy|love (?:it|that|this)|nice (?:one|work)|yay|haha)\b|बढ़िया|शाबाश"),
    ("curious", r"\?\s*$"))]


def mood(sentence: str) -> str:
    return next((name for name, pattern in FEELINGS if pattern.search(sentence)), "")


def with_feeling(voice, text: str, speed: float, feeling: str | None = None) -> tuple[np.ndarray, int]:
    faster, higher, louder = MOODS[mood(text) if feeling is None else feeling]
    sound, rate = voice.make(text, speed * faster / higher)
    if higher != 1:  # played a little faster than it was made: higher, and as long as it should be
        sound = np.interp(np.arange(0, len(sound), higher), np.arange(len(sound)), sound).astype(np.float32)
    return (np.clip(sound * louder, -1, 1) if louder != 1 else sound), rate


class ModelVoice:
    def __init__(self, name: str):
        import sherpa_onnx as so

        folder, self.speaker, _ = (HINDI_VOICE, 0, "") if name == "hindi" else VOICES[name]
        path = verify(folder)
        config = so.OfflineTtsConfig()
        if folder == KOKORO:
            region = "gb" if name == "emma" else "us"
            config.model.kokoro.model = str(path / "model.onnx")
            config.model.kokoro.voices = str(path / "voices.bin")
            config.model.kokoro.tokens = str(path / "tokens.txt")
            config.model.kokoro.data_dir = str(path / "espeak-ng-data")
            config.model.kokoro.lexicon = ",".join(str(path / f"lexicon-{x}.txt") for x in (f"{region}-en", "zh") if (path / f"lexicon-{x}.txt").exists())
        else:
            config.model.vits.model = str(next(path.glob("*.onnx")))
            config.model.vits.tokens = str(path / "tokens.txt")
            config.model.vits.data_dir = str(path / "espeak-ng-data")
        config.model.num_threads = max(2, min(4, (os.cpu_count() or 4) // 2))
        self.tts = so.OfflineTts(config)
        self.rate = self.tts.sample_rate

    def make(self, text: str, speed: float) -> tuple[np.ndarray, int]:
        audio = self.tts.generate(text, sid=self.speaker, speed=speed)
        return np.asarray(audio.samples, dtype=np.float32), audio.sample_rate


WINDOWS_VOICE = """
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female)
$s.Rate = [int]$env:FRIDAY_RATE
[Console]::InputEncoding = [Text.Encoding]::UTF8
$s.Speak([Console]::In.ReadToEnd())
"""


def at_rate(sound: np.ndarray, rate: int, wanted: int) -> np.ndarray:
    """The same sound for speakers that are open at another rate, since her two voices may differ."""
    if rate == wanted or not wanted:
        return sound
    return np.interp(np.arange(0, len(sound), rate / wanted), np.arange(len(sound)), sound).astype(np.float32)


class SystemVoice:
    """The female voice that comes with the laptop, for when Jenny isn't installed. It plays itself."""

    rate = 22050

    def __init__(self):
        self.process = None

    def play(self, text: str, speed: float) -> None:
        env = None
        if system.OS == "Windows":
            args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_VOICE]
            env = {**os.environ, "FRIDAY_RATE": str(round((speed - 1) * 10))}
        elif system.OS == "Darwin":
            args = ["say", "-v", "Samantha", "-r", str(round(180 * speed)), "-f", "-"]
        elif found := shutil.which("espeak-ng") or shutil.which("espeak"):
            args = [found, "-v", "en-gb+f3", "-s", str(round(165 * speed)), "--stdin"]
        else:
            raise RuntimeError("This laptop has no built-in voice. Run setup to download Jenny.")
        self.process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, **system.QUIET)
        try:
            self.process.communicate(text.encode("utf-8"))
        except (BrokenPipeError, OSError):
            pass

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()


class Player:
    """One open line to the speakers. Sound starts within a few hundredths of a second and stops at once."""

    def __init__(self):
        self.parts: deque[tuple[np.ndarray, Callable[[], None] | None]] = deque()
        self.lock = threading.Lock()
        self.at = 0
        self.level = 0.0
        self.ended = 0.0   # when the last sound was handed over
        self.late = 0.1    # how long after that it is really heard
        self.rate = 0
        self.held = 0.0    # she is silent until then, because someone seems to be speaking to her
        self.stream = None

    @property
    def busy(self) -> bool:
        return bool(self.parts)

    def fill(self, out: np.ndarray) -> None:
        """Called by the sound system for every block."""
        out[:] = 0
        if self.held > time.monotonic():
            self.level = 0.0
            return
        done, starts = 0, []
        with self.lock:
            while done < len(out) and self.parts:
                sound, on_start = self.parts[0]
                if self.at == 0 and on_start:
                    starts.append(on_start)
                piece = sound[self.at:self.at + len(out) - done]
                out[done:done + len(piece)] = piece
                done += len(piece)
                self.at += len(piece)
                if self.at >= len(sound):
                    self.parts.popleft()
                    self.at = 0
            if done:
                self.ended = time.monotonic()
        self.level = float(np.sqrt(np.mean(out**2))) if done else 0.0
        for start in starts:
            start()

    def open(self, rate: int) -> None:
        if self.stream is not None and self.rate == rate and self.stream.active:
            return
        self.close()
        import sounddevice as sd

        self.rate = rate
        self.stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32", latency=0.06, callback=lambda out, *_: self.fill(out[:, 0]))
        self.stream.start()
        self.late = min(1.0, max(0.05, float(self.stream.latency)))

    def close(self) -> None:
        if self.stream is not None:
            try:
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def add(self, sound: np.ndarray, on_start: Callable[[], None] | None = None) -> None:
        with self.lock:
            self.parts.append((sound, on_start))

    def clear(self) -> None:
        with self.lock:
            self.parts.clear()
            self.at, self.held = 0, 0.0

    def go_on(self) -> None:
        """Carry on after a pause, a third of a second earlier, so that no word is lost."""
        with self.lock:
            if self.at:
                self.at = max(1, self.at - self.rate // 3)
            self.held = 0.0


class Speaker:
    def __init__(self, settings: Settings, publish: Callable[[dict], None], player: Player | None = None):
        self.s, self.publish = settings, publish
        self.player = player or Player()
        self.lines: queue.Queue[tuple[int, str]] = queue.Queue()
        self.round = 0  # goes up on every interruption, which makes older lines stale
        self.voice: ModelVoice | SystemVoice | None = None
        self.voice_name = ""
        self.hindi: ModelVoice | None = None  # loaded the first time she needs it
        self.making = False
        self.current = ""
        self.said: deque[str] = deque(maxlen=3)  # her last few lines, to know an echo when the microphone hears one
        self.clips: dict[str, np.ndarray] = {}
        self._remake = threading.Event()
        threading.Thread(target=self._loop, daemon=True, name="friday-voice").start()

    # What she can say without a moment's delay
    def hellos(self) -> list[str]:
        name = self.s.user_name
        return [f"I'm up, {name}.", f"Yes, {name}?", "Right here.", "Hey. What's up?", f"I'm listening, {name}.", "I'm all ears.", "I'm listening."]

    def prepare(self) -> None:
        """Make the common answers in advance, and again when your name or her voice changes."""
        self._remake.set()
        self.lines.put((self.round, ""))

    def instant(self, text: str) -> bool:
        """Play a ready-made line now. False if it isn't ready."""
        if text not in self.clips:
            return False
        self._play(self.clips[text], text)
        return True

    def sound(self, name: str) -> None:
        if self.player.rate:
            self._play(chime(name, self.player.rate), "")

    def say(self, text: str) -> None:
        if text := for_speech(text):
            if self.lines.empty() and not self.making and self.instant(text):
                return
            # One sentence at a time, so the first one is heard while the rest are still being made.
            for part in re.split(r"(?<=[.!?।])(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bMrs\.)(?<!\bProf\.)\s+(?=[A-Z\"“\u0900-\u097F])", text) if len(text) > 40 else [text]:
                self.lines.put((self.round, part))

    def hush(self) -> None:
        self.round += 1
        self.player.clear()
        if isinstance(self.voice, SystemVoice):
            self.voice.stop()

    def hold(self) -> None:
        """Pause in the middle of the word. At most a few seconds, or a mistake could silence her for good."""
        self.player.held = time.monotonic() + 8
        if isinstance(self.voice, SystemVoice):  # that one can't pause
            self.voice.stop()

    def go_on(self) -> None:
        self.player.go_on()

    @property
    def held(self) -> bool:
        return self.player.held > time.monotonic()

    def sample(self) -> tuple[np.ndarray, int] | None:
        """A few seconds of her own voice, once her ready-made lines exist."""
        clips = list(self.clips.values())[:5]
        return (np.concatenate(clips), self.voice.rate) if clips and isinstance(self.voice, ModelVoice) else None

    @property
    def talking(self) -> bool:
        return self.making or not self.lines.empty() or self.player.busy

    def _play(self, sound: np.ndarray, text: str) -> None:
        def started() -> None:
            self.current = text
            if text:
                self.said.append(text)
                self.publish({"type": "saying", "text": text})
        try:
            self.player.open(self.player.rate or getattr(self.voice, "rate", 22050))
        except Exception as exc:
            return self.publish({"type": "notice", "text": f"I can't use the speakers: {exc}"})
        self.player.add(sound, started)

    def _load(self) -> None:
        if self.voice and self.voice_name == self.s.voice:
            return
        self.voice_name = self.s.voice
        self.clips.clear()
        try:
            self.voice = SystemVoice() if self.s.voice == "system" else ModelVoice(self.s.voice)
        except Exception as exc:
            self.publish({"type": "notice", "text": f"{exc} Using this laptop's own voice for now."})
            self.voice = SystemVoice()
        try:
            self.player.open(self.voice.rate)
        except Exception as exc:
            self.publish({"type": "notice", "text": f"I can't use the speakers: {exc}"})

    def _voice_for(self, text: str) -> tuple[ModelVoice | SystemVoice | None, str]:
        """Hindi letters need her Hindi voice. Without it, the words are spelled out in English letters.
        So is a Hindi name or song title in an English sentence: one voice for one sentence."""
        if not hindi.has(text):
            return self.voice, text
        words = [hindi.has(w) for w in text.split() if re.search(r"\w", w)]
        if self.s.answer_in == "english" and words and (not words[0] or sum(words) * 2 <= len(words)):
            return self.voice, hindi.roman(text)
        if self.hindi is None and speaks_hindi():
            try:
                self.hindi = ModelVoice("hindi")
            except Exception as exc:
                self.publish({"type": "notice", "text": f"My Hindi voice doesn't work: {exc}"})
        return (self.hindi, text) if self.hindi else (self.voice, hindi.roman(text))

    def _make_clips(self) -> None:
        self._remake.clear()
        if isinstance(self.voice, ModelVoice):
            wanted = [*self.hellos(), "Okay.", "Done.", "Still working on it.", "I can hear you. Go on.", "Sorry, I didn't catch your answer.", "If I needn't check next time, tell me so.", "To go ahead, read me the number on the screen."]
            self.clips = {t: with_feeling(self.voice, t, self.s.speech_speed)[0] for t in wanted}

    def _loop(self) -> None:
        while True:
            turn, text = self.lines.get()
            self.making = bool(text) and turn == self.round  # also while her voice still loads
            try:
                self._load()
                if self._remake.is_set() and self.lines.empty():
                    self._make_clips()
                if turn != self.round or not text:
                    continue
                voice, aloud = self._voice_for(text)
                if isinstance(voice, SystemVoice):
                    self.current = text
                    self.said.append(text)
                    self.publish({"type": "saying", "text": text})
                    voice.play(aloud, self.s.speech_speed)
                    self.player.ended = time.monotonic()
                else:
                    sound, rate = with_feeling(voice, aloud, self.s.speech_speed, mood(text))
                    self.player.rate = self.player.rate or rate
                    sound = at_rate(sound, rate, self.player.rate)
                    if turn == self.round:  # nobody interrupted while it was being made
                        self._play(np.concatenate([sound, np.zeros(int(self.player.rate * 0.09), np.float32)]), text)
            except Exception as exc:
                self.publish({"type": "notice", "text": f"I can't speak right now: {exc}"})
            finally:
                self.making = False
