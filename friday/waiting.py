"""What stays after "Bye bye Friday": a small ear that knows her name and your voice, and nothing else.

Everything else of her is closed and out of the memory. The ear has no internet, opens none of your files and keeps
no sound. A clear call it knows at once. When you say something else that is short, it borrows her English model for a
moment to see whether that was a call, on this laptop, and forgets the words. When you call, it answers in her voice, she is
started again, and what you say until she is ready goes straight from its memory to hers. "Shut down Friday" ends the ear too."""
from __future__ import annotations

import base64
import json
import os
import queue
import sys
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor

import numpy as np
import psutil

from . import mic, remote
from .ears import CALL, FRAME, RATE, WAKE_PHRASES, Ears, Gain, called
from .notes import note

DAYS = ("ON FRIDAY", "THIS FRIDAY", "NEXT FRIDAY", "LAST FRIDAY", "EVERY FRIDAY", "TILL FRIDAY", "IS FRIDAY", "IT'S FRIDAY", "BLACK FRIDAY")  # said about the day
CLEARLY = 0.4  # her name in a voice this much like yours is a call, if it was short and nothing else was heard in it
BRIEF = 44     # frames: "Wake up Friday" and the moment of quiet after it
MINE = 0.25    # from this likeness on, a short sentence is worth a second look. In a test the owner never scored below 0.59, even in one word
LONGEST = 140  # frames, four and a half seconds. Longer is a conversation, not a call
BORROW = 45    # seconds the English model stays after the last sentence it was needed for


def farewell(speaker, lock, locked: bool) -> str:
    """What the ear needs to know, as one line. It goes from process to process and never to the disk."""
    clip = speaker.clips.get(speaker.hellos()[0])
    return json.dumps({"locked": bool(locked and lock.known), "voice": base64.b64encode(lock.now.astype(np.float32).tobytes()).decode() if lock.known else "",
                       "hello": base64.b64encode((np.clip(clip, -1, 1) * 32767).astype(np.int16).tobytes()).decode() if clip is not None else "", "rate": speaker.player.rate or 22050})


class SmallEar(mic.Always):
    def __init__(self, settings, told: dict, out):
        super().__init__(settings)
        self.out, self.locked, self.rate = out, bool(told.get("locked")), int(told.get("rate") or 22050)
        self.voice = np.frombuffer(base64.b64decode(told.get("voice") or ""), np.float32)
        self.hello = np.frombuffer(base64.b64decode(told.get("hello") or ""), np.int16)
        self.louder, self.raw = Gain(), np.zeros(FRAME, np.float32)
        self.gain = self._turn_up
        self.recent: deque[np.ndarray] = deque(maxlen=LONGEST + 14)  # as she needs it to compare a voice
        self.untouched: deque[np.ndarray] = deque(maxlen=400)   # 13 s as it came from the microphone, for her
        self.speech = 0                                         # frames of the sentence that is being said, with a little before it
        self.named, self.day = 0, False                         # frames since her name in it, and whether it was about the day
        self.look: Future | None = None
        self.looked_from = 0                                    # how many frames ago that sentence began
        self.used = 0.0
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="friday-look")
        self.line: queue.Queue[bytes] | None = None             # to her, once you have called
        self.since = self.spoken = self.calm = 0                # frames since then
        self.answered = False
        self.quiet_from = 0.0                                   # her own answer is not for passing on
        self.talking: threading.Thread | None = None

    def _turn_up(self, frame: np.ndarray) -> np.ndarray:
        self.raw = frame
        return self.louder(frame)

    def _load_ears(self) -> None:
        try:
            ears = Ears("")
            ears.hint = "/".join([ears.hint, *(ears.spell(d) + f" :2.0 #0.1 @{d.replace(' ', '_')}" for d in DAYS)])
            self.ears = ears
        except Exception as exc:
            note(f"small ear: {type(exc).__name__}: {exc}")
            self.deaf = str(exc)

    def hear(self, frame: np.ndarray) -> None:
        ears = self.ears
        self.recent.append(frame)
        self.untouched.append(self.raw)
        if self.line is not None:
            return self._go_on(frame)
        phrase = ears.heard_wake_word(frame)
        if phrase in WAKE_PHRASES:
            return self._called(self._likeness(np.concatenate(list(self.recent)[-CALL:])) < 0.28, CALL)
        self.looked_from += 1
        if self.look and self.look.done():
            rest, self.look = self.look.result(), None
            if rest is not None:
                self.answered = bool(rest)  # they already said what they want, and her answer to that is enough
                return self._called(False, self.looked_from)
        self.day = self.day or bool(phrase)
        self.named, ears.named = 1 if ears.named else self.named + 1 if self.named else 0, False
        if ears.quiet < 9:
            self.speech = self.speech + 1 if self.speech else 14
            if self.speech == 28 and not ears.stt and self.look is None:  # half a second in: if it is the owner, get the model while they go on
                self.worker.submit(self._borrow, np.concatenate(list(self.recent)[-24:]))
            if self.named and ears.quiet >= 2 and self.look is None and self.speech < LONGEST:  # her name, and nothing after it: don't wait any longer
                last, self.named = self.named < 18, 0  # a call ends with it. "Friday was a good day" begins with it
                if last and not self.day and ears.stretch <= BRIEF and self._likeness(np.concatenate(list(self.recent)[-ears.stretch:])) >= CLEARLY:
                    return self._called(False, self.speech)
                self._second_look()
        elif self.speech:
            if 24 < self.speech < LONGEST and self.look is None:
                self._second_look()
            self.speech, self.named, self.day = 0, 0, False
        elif ears.stt and self.look is None and time.monotonic() - self.used > BORROW:
            self.used = time.monotonic()
            self.worker.submit(self._give_back)

    def _likeness(self, audio: np.ndarray) -> float:
        return float(self.ears.voice_print(audio) @ self.voice) if self.locked and len(self.voice) else 1.0

    def _borrow(self, audio: np.ndarray) -> bool:
        self.used = time.monotonic()
        if self.ears.stt is None and self._likeness(audio) >= MINE and psutil.virtual_memory().percent < 92:
            self.ears.load_words("light" if self.s.speech_model == "light" else "parakeet")
        return self.ears.stt is not None

    def _give_back(self) -> None:
        self.ears.stt = None

    def _second_look(self) -> None:
        self.looked_from = self.speech
        self.look = self.worker.submit(self._was_it_a_call, np.concatenate(list(self.recent)[-self.speech:]))

    def _was_it_a_call(self, audio: np.ndarray) -> str | None:
        """What was said after her name, or None if this was no call."""
        if self._likeness(audio) < MINE or not self._borrow(audio):
            return None
        found = called(self.ears.transcribe(audio, english=True))
        self.used = time.monotonic()
        return found[1] if found else None

    def _called(self, guest: bool, since: int) -> None:
        """since: how many frames ago the call began."""
        note("called back" + (" by a voice that doesn't sound like the owner" if guest else ""))
        self.ears.vad.reset()
        self.line = queue.Queue()
        self.line.put(b"called guest\n" if guest else b"called owner\n")
        for frame in list(self.untouched)[-since:]:
            self.line.put(self._packed(frame))
        threading.Thread(target=self._send, daemon=True).start()

    def opened(self) -> None:
        """Somebody clicked her icon."""
        if self.line is None:
            self.line = queue.Queue()
            self.out.write(b"called click\n")
            self.alive = False

    @staticmethod
    def _packed(frame: np.ndarray) -> bytes:
        return (np.clip(frame, -1, 1) * 32767).astype(np.int16).tobytes()

    def _send(self) -> None:
        """She reads this from the moment she starts, and stops as soon as her own microphone is on."""
        until = time.monotonic() + 40
        try:
            while time.monotonic() < until:
                self.out.write(self.line.get(timeout=5))
        except (OSError, ValueError, queue.Empty):
            pass
        self.alive = False

    def _go_on(self, frame: np.ndarray) -> None:
        speech = self.ears.is_speech(frame)
        self.since += 1
        self.spoken, self.calm = self.spoken + speech, 0 if speech else self.calm + 1
        if not self.answered and self.calm >= 8:  # a quarter of a second of quiet
            self.answered = True
            if self.spoken < 16:  # else they went straight on with what they want, and her answer to that is enough
                self.talking = threading.Thread(target=self._say_hello, daemon=True)
                self.talking.start()
                self.quiet_from = float("inf")
        self.line.put(bytes(FRAME * 2) if time.monotonic() < self.quiet_from else self._packed(self.raw))

    def _say_hello(self) -> None:
        import sounddevice as sd

        try:
            sound, rate = self.hello, self.rate
            if not len(sound):
                from .voice import chime

                sound = (chime("wake", rate) * 32767).astype(np.int16)
            sd.play(sound, rate)
            sd.wait()
        except Exception as exc:
            note(f"small ear can't speak: {exc}")
        self.quiet_from = time.monotonic() + 0.35


def wait() -> int:
    """Run by the keeper. Its first line in says whose voice to expect, its first line out that she was called."""
    from .config import load_settings

    ear = SmallEar(load_settings(), json.loads(sys.stdin.buffer.readline() or b"{}"), open(sys.stdout.fileno(), "wb", buffering=0, closefd=False))
    remote.here()

    def orders() -> None:
        """Setup, the icon on the desktop and "python -m friday stop" speak to the ear through a small file."""
        turn = 0
        while ear.alive:
            time.sleep(0.4)
            word, turn = remote.ordered(), turn + 1
            if word == "quit":
                ear.alive = False
            elif word == "call":
                ear.opened()
            elif turn % 5 == 0:
                remote.here()
    threading.Thread(target=orders, daemon=True).start()
    note("a small ear waits for her name")
    try:
        ear.listen()
        if ear.talking:
            ear.talking.join(4)
        ear.worker.shutdown(wait=False, cancel_futures=True)
    finally:
        remote.gone()
    return 1 if ear.deaf else 0


class Handed:
    """Her side of it: the sound from the small ear, until her own microphone is on."""

    def __init__(self, pipe):
        self.pipe, self.frames, self.enough = pipe, [], False
        threading.Thread(target=self._read, daemon=True, name="friday-handed").start()

    def _read(self) -> None:
        try:
            while not self.enough and len(data := self.pipe.read(FRAME * 2)) == FRAME * 2:
                self.frames.append(np.frombuffer(data, np.int16).astype(np.float32) / 32767)
        except (OSError, ValueError):
            pass
        try:
            self.pipe.close()  # that is how the ear knows it can go
        except OSError:
            pass

    def take(self) -> list[np.ndarray]:
        self.enough = True
        return list(self.frames)
