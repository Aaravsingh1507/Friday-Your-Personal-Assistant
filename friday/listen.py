"""The conversation loop: microphone in, finished sentences out.

Asleep, it only checks for the wake phrase. Awake, it follows everything you say, and gets a head
start: it begins writing down your words in the first short pause, so by the time it is sure you
have finished, the text is ready. If you go on after a pause, the pieces are joined."""
from __future__ import annotations

import queue
import re
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from difflib import SequenceMatcher
from typing import Callable

import numpy as np

from . import hindi, mic, quick
from .config import Settings
from .core import Heard
from .ears import CALLED, FRAME, RATE, STOP_PHRASES, Ears, Gain, VoiceLock
from .notes import note
from .policy import PathGuard
from .voice import Speaker

FIXED = {"volume", "media", "set_timer", "list_tasks", "take_screenshot", "lock_screen", "laptop_status", "open_app", "shortcut", "briefing"}  # no free words in these, so nothing to mishear
NOT_SPEECH = {"", "you", "bye", "so", "the", "uh", "um", "hmm", "mm", "mhm", "ah", "oh", "a", "and"}
HANGING = re.compile(r"\b(?:and|or|but|to|the|a|an|in|on|at|for|with|of|my|then|that|which|because|so|if|um|uh|into|from|by|also)\W*$|,\s*$", re.I)
STEP = FRAME / RATE
FILLERS = {*Speaker.READY.values(), "Still working on it."}


def after_her_name(text: str) -> str:
    """The command in "Hello Friday, open Chrome". The recording starts at "Hello", because half
    a name is misheard ("Today, open Chrome"). A Friday later in the sentence is a date and stays."""
    text = text.strip().strip("\"“”'")
    cut = re.sub(r"^\W*(?:[\w']+\W+){0,3}?friday\b[\s,.!?:;-]*", "", text, count=1, flags=re.I)
    if cut == text:
        cut = re.sub(r"^\W*(?:(?:hey|hello|hi|and|wake up)\W+)?(?:(?:fri|to)?day|fry\W*day|they|say)\b[\s,.!?]*", "", text, count=1, flags=re.I)
    return cut


def plain(text: str) -> list[str]:
    return [w for w in (re.sub(r"[^a-z0-9]", "", hindi.loose(w)) for w in text.split()) if w]


def is_echo(text: str, said: list[str]) -> bool:
    """Is this only the end of something she just said, picked up by the microphone a moment late?
    One or two words count only for her little fillers: "Edge" can be your answer to "Chrome or Edge?"."""
    mine = plain(text)
    for line in said:
        hers = plain(line)
        short = line in FILLERS
        if not mine or len(mine) > len(hers) + 1 or (len(mine) < 3 and not short):
            continue
        end = hers[-len(mine):]
        if SequenceMatcher(None, " ".join(mine), " ".join(end)).ratio() > 0.78 or (short and set(mine) <= set(hers)):
            return True
    return False


def without_her_words(text: str, hers: str) -> str:
    """The microphone also hears her. Drop words at the start that are the end of what she was saying."""
    words, mine, tail = text.split(), plain(text), plain(hers)
    for n in range(min(len(mine), len(tail)), 0, -1):
        if any(tail[i:i + n] == mine[:n] for i in range(max(0, len(tail) - n - 3), len(tail) - n + 1)):
            return " ".join(words[n:])
    return text


class Piece:
    """One stretch of speech, from its first sound to the pause that ends it."""

    def __init__(self, before: list[np.ndarray], called: str = ""):
        self.frames, self.voiced = list(before), []
        self.called = called       # it started with her name; this is her answer if nothing follows
        self.spoken = self.quiet = self.total = 0.0
        self.guess: Future | None = None
        self.started = time.monotonic()
        self.trusted = False       # already known to be the owner
        self.over_greeting = False
        self.after = ""            # what she was saying when they started, since the microphone hears that too

    def add(self, frame: np.ndarray, speech: bool) -> None:
        self.frames.append(frame)
        self.total += STEP
        if speech:
            self.voiced.append(frame)
            self.spoken += STEP
            self.quiet = 0.0
            self.guess = None      # they went on, so the early guess is out of date
        else:
            self.quiet += STEP


class Listener:
    def __init__(self, settings: Settings, speaker: Speaker, lock: VoiceLock, guard: PathGuard, publish: Callable[[dict], None], *,
                 is_awake: Callable[[], bool], on_wake: Callable[[str, bool], None], on_words: Callable[[str, Heard, bool], None],
                 is_busy: Callable[[], bool] = lambda: False, learning_voice: Callable[[], bool] = lambda: False, asking: Callable[[], bool] = lambda: False,
                 met: Callable[[], bool] = lambda: True, on_guess: Callable[[str], None] = lambda text: None):
        self.s, self.speaker, self.lock, self.guard, self.publish = settings, speaker, lock, guard, publish
        self.is_awake, self.on_wake, self.on_words, self.is_busy = is_awake, on_wake, on_words, is_busy
        self.learning_voice, self.asking, self.met, self.on_guess = learning_voice, asking, met, on_guess
        self.ears: Ears | None = None
        self.mic_on, self.alive = True, True
        self.level = 0.0
        self.gain = Gain()
        self.piece: Piece | None = None
        self.state = {"type": "mic", "state": "starting", "text": "Loading her hearing."}
        self.recent: deque[np.ndarray] = deque(maxlen=94)  # 3 s: enough to record her whole name again
        self.over: list[np.ndarray] = []                   # speech heard while she is talking
        self.over_checked = 0
        self.since_she_began = 0                           # in frames
        self.since_she_ended = 12
        self.tail = 0                                      # frames since her last sound, while its echo may still arrive
        self.last: tuple[float, str] = (0.0, "")           # when and what was last passed on
        self.refresh = False
        self.refreshed = time.monotonic()
        self.guest = False                                 # woken by a voice that didn't sound like the owner
        self.accepted = self.doubts = 0                    # since she woke
        self.asleep_speech: list[np.ndarray] = []          # for the second look at the wake phrase
        self.second: Future | None = None
        self.resting: Future | None = None
        self.device: int | None = None
        self.device_name = ""
        self.sound = False                                 # has this microphone ever carried any sound
        self.searching = False
        self.told = ""
        self.timing: dict[str, float] = {}
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="friday-words")

    @property
    def someone_talking(self) -> bool:
        return self.piece is not None and self.piece.spoken > 0.1

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="friday-ears").start()

    def _set(self, state: str, text: str = "") -> None:
        self.state = {"type": "mic", "state": state, "text": text}
        self.publish(self.state)

    def _run(self) -> None:
        try:
            ears = Ears(self.s.speech_model)
            ears.known = self._unmistakable
            self.ears = ears
        except Exception as exc:
            note(f"ears: {type(exc).__name__}: {exc}")
            return self._trouble("error", f"I can't hear yet. {exc}")
        bad: set[str] = set()
        while self.alive:
            if not self.mic_on:
                self.piece = None
                self.level = 0.0
                self._set("muted")
                while not self.mic_on:
                    self._save_memory()
                    time.sleep(0.1)
            try:
                order = {d: mic.name_of(d) for d in mic.choices(self.s.microphone)}
            except Exception as exc:
                note(f"microphone list: {exc}")
                order = {}
            device = self.device if self.device in order else next((d for d, n in order.items() if n not in bad), None)
            if device is None:
                bad.clear()
                self._trouble("error", mic.advice(None))
                time.sleep(4)
                self._restart_audio()
                continue
            try:
                self._listen_to(device, order[device])
                bad.clear()
            except Exception as exc:
                note(f"microphone {order[device]}: {type(exc).__name__}: {exc}")
                bad.add(order[device])
                self.device = None
            if self.alive and self.mic_on and (self.refresh or bad):
                self._restart_audio()

    def _restart_audio(self) -> None:
        """Make the sound system look again, so that new headphones or speakers are found."""
        import sounddevice as sd

        self.refresh, self.refreshed = False, time.monotonic()
        try:
            self.speaker.player.close()
            sd._terminate()
            sd._initialize()
            self.speaker.player.open(self.speaker.player.rate or 22050)
        except Exception as exc:
            note(f"sound system: {exc}")

    def _trouble(self, state: str, text: str) -> None:
        """Show what is wrong with her hearing, and say it aloud once: someone she can't hear can still hear her."""
        self._set(state, text)
        if text != self.told:
            self.told = text
            note(f"hearing: {text}")
            self.speaker.say(text)

    def _listen_to(self, device: int, name: str) -> None:
        stream, frames = mic.open_stream(device)
        self.device, self.device_name, self.sound = device, name, False
        note(f"listening to {name}")
        self._set("on", name)
        opened = looked = time.monotonic()
        many, searched = mic.count(), 0.0
        try:
            while self.mic_on and self.alive and not self.refresh and self.device == device:
                try:
                    got = frames.get(1.5 if self.sound else 5)  # a device may need a moment to begin
                except queue.Empty:
                    raise mic.NoSound("it stopped sending sound") from None
                for frame in got:
                    if not self.sound and np.abs(frame).max() > mic.SILENT:
                        self.sound, self.told = True, ""
                        self._set("on", name)
                    self.hear(self.gain(frame))
                now = time.monotonic()
                if not self.sound and now - opened > 4 and now - searched > 30 and not self.searching:
                    searched, self.searching = now, True
                    threading.Thread(target=self._find_another, args=(device,), daemon=True).start()
                if now - looked > 3 and not self.is_awake():
                    looked = now
                    if mic.count() != many:  # headphones came or went
                        self.device, self.refresh = None, True
        finally:
            stream.close()

    def _find_another(self, silent: int) -> None:
        """This microphone gives nothing at all. Look for one that does, while still listening to this one."""
        try:
            if not (told := mic.blocked()) and (other := mic.better(silent, self.s.microphone, lambda: self.sound or not self.alive)) is not None and not self.sound:
                self.device = other
            elif told and not self.sound:
                self._trouble("silent", told)
            elif not self.sound:  # some laptops send pure silence until you speak, so this is shown but not said
                self._set("silent", mic.advice(silent))
        except Exception as exc:
            note(f"looking for a microphone: {exc}")
        finally:
            self.searching = False

    def check(self) -> tuple[bool, str]:
        """For "check yourself"."""
        if self.state["state"] == "on" and self.sound:
            return True, f"I hear you through the {self.device_name}."
        return False, self.state["text"] or mic.advice(self.device)

    # ------------------------------------------------------------ one frame at a time
    def _save_memory(self) -> None:
        if self.ears and self.ears.hindi_idle() and (self.resting is None or self.resting.done()):
            self.resting = self.worker.submit(self.ears.drop_hindi)  # in line with the listening, never in the middle of it

    def hear(self, frame: np.ndarray) -> None:
        ears = self.ears
        assert ears
        self._save_memory()
        self.level = float(np.sqrt(np.mean(frame**2)))
        phrase = ears.heard_wake_word(frame)
        self.recent.append(frame)
        sounding = self.speaker.talking
        self.tail = 0 if sounding else self.tail + 1
        talking = sounding or time.monotonic() - self.speaker.player.ended < self.speaker.player.late + 0.2
        if phrase and talking and "friday" in self.speaker.current.lower():
            phrase = ""  # that was her own voice
        if phrase and self.learning_voice():
            phrase = ""  # part of a line she asked for
        if phrase in STOP_PHRASES:
            if self.is_awake():
                self._pass_on("stop", Heard(1.0), False)
            return
        if phrase:
            return self._called(phrase)
        if not self.is_awake():
            self.piece = None
            return self._second_look(frame, talking)
        self.asleep_speech, self.second = [], None
        speech = ears.is_speech(frame)
        if talking:
            return self._over_her(frame, speech)
        if self.since_she_began:
            self._after_her(speech)
        self.since_she_ended += 1
        if self.piece is None:
            if speech:  # with a little of what came before, but never any of her own words
                self.piece = Piece(list(self.recent)[-min(12, self.since_she_ended):-1])
                self.piece.add(frame, True)
            return
        self.piece.add(frame, speech)
        self._follow(self.piece)

    def _second_look(self, frame: np.ndarray, talking: bool) -> None:
        """The quick detector is tuned to clear speech. A short stretch in which it found nothing is also written
        down, on this laptop, and thrown away unless it says her name. This catches accents and noisy rooms."""
        assert self.ears
        if self.second and self.second.done():
            text, heard, audio = self.second.result()
            self.second = None
            if m := CALLED.search(text):
                phrase = "WAKE UP FRIDAY" if re.search(r"up\W", m[0], re.I) else "HELLO FRIDAY"
                note("woken by the second look")
                rest = text[m.end():].lstrip(" ,.!?")
                return self._called(phrase, audio, rest, heard)
        if talking:
            self.asleep_speech = []
        elif self.ears.quiet < 9:
            if not self.asleep_speech:
                self.asleep_speech = list(self.recent)[-14:-1]
            if len(self.asleep_speech) < 140:  # longer than 4 seconds is a conversation, not a call
                self.asleep_speech.append(frame)
        elif self.asleep_speech:
            speech, self.asleep_speech = self.asleep_speech, []
            if 24 < len(speech) < 140 and self.second is None:
                self.second = self.worker.submit(self._write_down, np.concatenate(speech))

    def _write_down(self, audio: np.ndarray) -> tuple[str, Heard, np.ndarray]:
        assert self.ears
        return self.ears.transcribe(audio, english=True), Heard(seconds=len(audio) / RATE), audio

    def _unmistakable(self, text: str) -> bool:
        """A command without names or titles in it. Then it doesn't matter how sure the English model was."""
        if any(p.match(text) for p in (quick.YES, quick.NO, quick.STOP, quick.SLEEP)):
            return True
        found = quick.control(text) or quick.match(text, self.guard)
        return isinstance(found, str) or bool(found) and (found[0] in FIXED or not found[1])

    def _called(self, phrase: str, audio: np.ndarray | None = None, rest: str = "", heard: Heard | None = None) -> None:
        """Her name. Answer now; everything else can wait. rest: a command that came in the same breath, already written down."""
        assert self.ears
        began = time.monotonic()
        loud = [float(np.sqrt(np.mean(f**2))) for f in list(self.recent)[-46:]]
        going_on = max(loud[-3:]) > 0.12 * max(loud)  # still talking: "Hello Friday, open Chrome" in one breath
        guest = False
        if self.lock.known and self.s.voice_lock:
            score = self.lock.score(self.ears.voice_print(audio if audio is not None else np.concatenate(list(self.recent)[-46:])))
            guest = score < 0.28  # she still answers: a cold or a new microphone must not lock you out. Actions then need the number on her screen.
            if guest:
                note(f"woken by a voice that scored {score:.2f}")
        self.guest, self.accepted, self.doubts = guest, 0, 0
        self.speaker.hush()
        more, answer = 0.0, ""
        if self.met():
            hellos = self.speaker.hellos()
            answer = hellos[2 + int(began * 10) % 2] if guest else hellos[0] if phrase == "WAKE UP FRIDAY" else hellos[1 + int(began * 10) % 3]
            # "Wake up Friday" is answered at once. After "Hello Friday" people often go straight on, so she leaves a quarter of a second for that.
            going_on = going_on or phrase != "WAKE UP FRIDAY"
            stretch = self.ears.stretch * STEP
            if self.speaker.player.ended < began - stretch - 0.1:  # none of it is her own voice
                more = stretch - 1.4  # above 0, her name was noticed late, after they had already gone on
            going_on = (going_on or more > 0) and audio is None
            if not going_on and not rest:
                self.speaker.instant(answer) or self.speaker.say(answer)
        self.timing["wake"] = time.monotonic() - began
        self.piece = None
        if going_on and audio is None:
            self.piece = Piece(list(self.recent)[-(94 if more > 0 else 46):], called=answer if self.met() else "Yes?")
            if more > 0:
                self.piece.spoken, self.piece.quiet = 0.4, max(0, self.ears.quiet * STEP)
                self.piece.voiced = self.piece.frames[-31:]
        self.ears.vad.reset()
        self.on_wake(phrase, guest)
        if rest and self.met():
            self._pass_on(rest, Heard(heard.score if heard else None, None, heard.seconds if heard else 0, guest), False)

    def _over_her(self, frame: np.ndarray, speech: bool) -> None:
        """Someone speaks while she does. If it is clearly the owner, she stops and listens.
        The microphone also picks up her own voice, so this needs a learned voice to compare with."""
        self.piece = None
        self.since_she_began += 1
        self.since_she_ended = 0
        if not speech:
            return
        self.over.append(frame)
        if not (self.lock.known and self.ears):
            return
        if len(self.over) - self.over_checked < 12 or len(self.over) < 18:  # at least 0.6 s, then every 0.4 s
            return
        self.over_checked = len(self.over)
        if self.lock.score(self.ears.voice_print(np.concatenate(self.over[-40:]))) >= 0.48:
            self.speaker.hush()
            self.piece = Piece(list(self.recent)[-min(46, len(self.over) + 8):-1])
            self.piece.add(frame, True)
            self.piece.spoken, self.piece.trusted, self.piece.after = len(self.over) * STEP, True, self.speaker.current
            self.over.clear()

    def _after_her(self, speech: bool) -> None:
        """She has just stopped talking. If that was only her greeting and the owner went straight on over it
        ("Wake up Friday, what time is it?"), pick up the command. Never while a question is open, where only
        words said clearly after hers may count."""
        over, began = self.over, self.since_she_began
        spoke = len(over) * STEP
        self.over, self.over_checked, self.since_she_began = [], 0, 0
        if speech and self.tail > 2:  # they began to answer the moment she finished, while her echo could still be in the air
            self.piece = Piece(list(self.recent)[-min(94, self.tail):-1])
            self.piece.after, self.piece.spoken = self.speaker.current, min(self.tail, len(over)) * STEP
            self.piece.voiced = self.piece.frames[-31:]
            return
        if (self.lock.known and self.ears and not self.asking() and spoke > 0.4 and self.speaker.current in self.speaker.hellos()
                and self.lock.score(self.ears.voice_print(np.concatenate(over))) >= 0.36):  # the owner, not just her echo
            self.piece = Piece(list(self.recent)[-min(94, began + 8):])
            self.piece.after, self.piece.spoken, self.piece.over_greeting = self.speaker.current, spoke, True
            self.piece.voiced = self.piece.frames[-min(40, began):]

    def _follow(self, p: Piece) -> None:
        if p.spoken < (0.32 if p.called else 0.15):  # after her name, this is only the end of "Friday"
            if p.quiet > (0.3 if p.called else 0.6):
                self.piece = None
                if p.called:
                    self.speaker.instant(p.called) or self.speaker.say(p.called)
            return
        if p.guess is None and (p.quiet >= STEP or p.total > 28):
            p.guess = self.worker.submit(self._understand, np.concatenate(p.frames), np.concatenate(p.voiced), bool(p.called), p.after)
        if p.guess and p.guess.done():
            text, heard, patience = p.guess.result()
            if p.quiet >= patience or p.total > 28:
                self.piece = None
                self.timing["pause"] = p.quiet + 0.1
                self._finish(p, text, heard)

    def _understand(self, audio: np.ndarray, voiced: np.ndarray, called: bool, after: str) -> tuple[str, Heard, float]:
        """Runs beside the listening: the words, whose voice it is, and how long to wait in case they go on."""
        assert self.ears
        began = time.monotonic()
        text = self.ears.transcribe(audio)
        self.timing["words"] = time.monotonic() - began
        if called:
            text = after_her_name(text)
        if after:
            text = without_her_words(text, after)
        heard = Heard(seconds=len(voiced) / RATE)
        if self.lock.known or self.learning_voice():
            heard.print = self.ears.voice_print(voiced if len(voiced) > RATE else audio)
            heard.score = self.lock.score(heard.print) if self.lock.known else None
        if HANGING.search(text) or hindi.ENDS_OPEN.search(hindi.roman(text)):
            patience = 1.3
        elif quick.is_complete(text, self.guard) or (self.asking() and re.search(r"\d|\b(yes|no)\b", text, re.I)):
            patience = 0.2
        else:
            patience = 0.4 if text[-1:] in ".?!" else 0.5
            if self._is_owner(heard) and not self.asking():
                self.on_guess(text)  # very likely the whole sentence, so the brain can start on it
        return text, heard, patience

    def _is_owner(self, heard: Heard) -> bool:
        if heard.score is None or not self.s.voice_lock or self.learning_voice():
            return True
        # A single "yes" holds little to compare, so short answers get some slack. Anything serious needs more than a yes anyway.
        return heard.score >= (VoiceLock.LIKELY if heard.seconds >= 1.0 else VoiceLock.SHORT)

    def _finish(self, p: Piece, text: str, heard: Heard) -> None:
        owner = self._is_owner(heard)
        said = hindi.loose(text) if hindi.has(text) else text
        if re.sub(r"[^\w ]", "", said).strip().lower() in NOT_SPEECH or (said != text and len(re.sub(r"\W", "", said)) < 3 and not quick.is_complete(text, self.guard)):
            if self.asking() and p.spoken > 0.3 and owner:
                self.speaker.say("Sorry, I didn't catch your answer.")
            if p.called:
                self.speaker.instant(p.called) or self.speaker.say(p.called)
            return
        if p.started - self.speaker.player.ended < self.speaker.player.late + 1.3 and not (self.lock.known and owner) and is_echo(text, list(self.speaker.said)):
            return
        if not (p.trusted or owner):
            if p.over_greeting:  # then it was only her own echo
                return
            if not self._let_in(heard):
                return
            heard.guest = True
        else:
            self.accepted += 1
            self.guest = False
        if heard.score is not None and not self.learning_voice() and not p.trusted and not heard.guest:
            self.lock.adapt(heard.print, heard.score)
        # They paused, she took it as finished, and they went on: join the two.
        joined = p.started - self.last[0] < 0.9 and self.last[1] and self.is_busy() and not self.speaker.talking and not self.asking()
        self._pass_on(f"{self.last[1].rstrip('.!? ')} {text}" if joined else text, heard, joined)

    def _let_in(self, heard: Heard) -> bool:
        """It didn't sound like the owner. Being ignored without a word is worse than being asked for a number, so:
        a doubtful voice, or one that woke her, may talk to her, and every action needs the number on her screen.
        A clearly different voice in the middle of your conversation is ignored."""
        score = heard.score or 0.0
        note(f"a voice scored {score:.2f} over {heard.seconds:.1f} s")
        self.doubts += 1
        if self.guest or score >= 0.25 or (not self.accepted and self.doubts > 1):
            return True
        self.publish({"type": "notice", "text": "I heard another voice and ignored it."})
        if not self.accepted:
            self.speaker.say("That didn't sound like you. Could you say it again?")
        return False

    def _pass_on(self, text: str, heard: Heard, joined: bool) -> None:
        self.last = (time.monotonic(), text)
        self.on_words(text, heard, joined)
