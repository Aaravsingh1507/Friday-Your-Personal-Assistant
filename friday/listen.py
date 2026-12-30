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
from .voice import Speaker, at_rate

FIXED = {"volume", "media", "set_timer", "list_tasks", "take_screenshot", "lock_screen", "laptop_status", "open_app", "shortcut", "briefing"}  # no free words in these, so nothing to mishear
NOT_SPEECH = {"", "you", "bye", "so", "the", "uh", "um", "hmm", "mm", "mhm", "ah", "oh", "a", "and"}
HANGING = re.compile(r"\b(?:and|or|but|to|the|a|an|in|on|at|for|with|of|my|then|that|which|because|so|if|um|uh|into|from|by|also)\W*$|,\s*$", re.I)
LETTERS = re.compile(r"\b(?:dot|underscore|dash|double|triple|at the rate|at the rate of)\W*$|(?:\b[a-z0-9]\b\W*){2,}$", re.I)  # in the middle of an address
STEP = FRAME / RATE
PAUSE = 1.3      # seconds of quiet after which even an unfinished sentence is over
STRANGER = 0.25  # below this it is clearly not the owner's voice
BREATH = 0.2     # a pause between two words is shorter than this
LONGEST = 28     # seconds. No request is longer; that is a video, or people talking
FILLERS = {"Still working on it."}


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
        self.turn = 0              # goes up when they go on after a pause, which makes the guess from before it worthless
        self.last_sound = time.monotonic()
        self.started = time.monotonic()
        self.trusted = False       # already known to be the owner
        self.over_greeting = False
        self.over_her = False      # she has paused for this, and goes on if it turns out to be nothing
        self.sure = False          # that a person spoke, even if there are no words in it
        self.near: list[np.ndarray] = []  # the moment in which she fell silent: a short "stop" is over by then
        self.after = ""            # what she was saying when they started, since the microphone hears that too

    def add(self, frame: np.ndarray, speech: bool) -> None:
        self.frames.append(frame)
        self.total += STEP
        if speech:
            self.voiced.append(frame)
            self.spoken += STEP
            self.quiet = 0.0
            self.last_sound = time.monotonic()
            self.drop_guess()      # they went on, so the early guess is out of date
        else:
            self.quiet += STEP

    def drop_guess(self) -> None:
        """A guess that is still waiting in line is never started. Without this, the slow Hindi model once worked
        through hundreds of them, while the real question waited behind them."""
        self.turn += 1
        if self.guess:
            self.guess.cancel()
        self.guess = None


class Listener:
    def __init__(self, settings: Settings, speaker: Speaker, lock: VoiceLock, guard: PathGuard, publish: Callable[[dict], None], *,
                 is_awake: Callable[[], bool], on_wake: Callable[[str, bool], None], on_words: Callable[[str, Heard, bool], None],
                 is_busy: Callable[[], bool] = lambda: False, learning_voice: Callable[[], bool] = lambda: False, asking: Callable[[], bool] = lambda: False,
                 met: Callable[[], bool] = lambda: True, on_guess: Callable[[str], None] = lambda text: None, on_cut: Callable[[], None] = lambda: None,
                 spelling: Callable[[], bool] = lambda: False):
        self.s, self.speaker, self.lock, self.guard, self.publish = settings, speaker, lock, guard, publish
        self.is_awake, self.on_wake, self.on_words, self.is_busy = is_awake, on_wake, on_words, is_busy
        self.learning_voice, self.asking, self.met, self.on_guess, self.on_cut, self.spelling = learning_voice, asking, met, on_guess, on_cut, spelling
        self.ears: Ears | None = None
        self.mic_on, self.alive = True, True
        self.level = 0.0
        self.gain = Gain()
        self.piece: Piece | None = None
        self.late: Piece | None = None                     # a finished sentence whose words are still being written down
        self.state = {"type": "mic", "state": "starting", "text": "Loading her hearing."}
        self.recent: deque[np.ndarray] = deque(maxlen=94)  # 3 s: enough to record her whole name again
        self.over: list[np.ndarray] = []                   # speech heard while she is talking
        self.over_checked = 0
        self.run = 0                                       # frames of speech in a row while she is talking
        self.unheard = 0                                   # frames in a row in which she was loud and the microphone heard nothing
        self.clear = False                                 # you wear earphones: what the microphone hears now is not her
        self.alarms = 0                                    # how often she paused for nothing since she began
        self.her_print: np.ndarray | None = None
        self.usual = 0.3                                   # how much like herself she sounds in this room, once she has listened a little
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
        return self.late is not None or self.piece is not None and self.piece.spoken > 0.1

    def stop(self) -> None:
        """She is closing. Python waits for work that is still in line, so there must not be any."""
        self.alive = False
        self.worker.shutdown(wait=False, cancel_futures=True)

    def _let_go(self) -> None:
        """Forget what was being said."""
        if self.piece and self.piece.over_her:
            self.speaker.go_on()
        for p in (self.piece, self.late):
            if p:
                p.drop_guess()
        self.piece = self.late = None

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
                self._let_go()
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
                if not self.alive:
                    return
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
        held = self.speaker.held
        sounding = self.speaker.talking and not held
        self.tail = 0 if sounding else self.tail + 1
        talking = sounding or not (held and self.clear) and time.monotonic() - self.speaker.player.ended < self.speaker.player.late + 0.2
        if phrase and talking and not self.clear and "friday" in self.speaker.current.lower():
            phrase = ""  # that was her own voice
        if phrase and self.learning_voice():
            phrase = ""  # part of a line she asked for
        if phrase in STOP_PHRASES:
            if self.is_awake():
                self._cut()
                self._pass_on("stop", Heard(1.0), False)
            return
        if phrase:
            return self._called(phrase)
        if not self.is_awake():
            self._let_go()
            return self._second_look(frame, talking)
        self.asleep_speech, self.second = [], None
        if self.late and self.late.guess and self.late.guess.done():
            done, self.late = self.late, None
            self._finish(done, *done.guess.result()[:2])
        speech = ears.is_speech(frame)
        if talking:
            if not held:
                return self._over_her(frame, speech)
            if speech and self.piece:  # the last of her own sound is still in the room, so this is not yet a sentence
                self.piece.near.append(frame)
            return
        if self.since_she_began:
            self._after_her(speech)
        self.since_she_ended += 1
        if self.piece is None:
            if speech:  # with a little of what came before, but never any of her own words
                self.piece = Piece(list(self.recent)[-min(12, self.since_she_ended):-1])
                self.piece.add(frame, True)
            return
        if speech and self.piece.quiet > PAUSE and self.piece.guess and self.late is None:
            # That sentence was over, only the Hindi model is slow or still loading. What comes now is a new one, perhaps from someone else.
            self.late, self.piece = self.piece, Piece(list(self.recent)[-12:-1])
        self.piece.add(frame, speech)
        self._follow(self.piece)

    def _second_look(self, frame: np.ndarray, talking: bool) -> None:
        """The quick detector is tuned to clear speech. A short stretch in which it found nothing is also written
        down, on this laptop, and thrown away unless it says her name. This catches accents and noisy rooms."""
        assert self.ears
        if self.second and self.second.done():
            text, heard, audio = self.second.result()
            self.second = None
            if quick.goodbye(text, asleep=True):  # she wakes only to check that it was you, and goes
                return self._called("WAKE UP FRIDAY", audio, "goodbye", heard)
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
        self._cut()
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
        self._let_go()
        self.ears.warm_hindi()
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
        """Someone speaks while she does: she pauses and hears them out, as a person would. With earphones any speech
        is someone else's. From a loudspeaker the microphone hears her too, so there the sound must have stopped being like her voice."""
        player = self.speaker.player
        if self.piece:
            self.piece.drop_guess()
        self.piece = None
        self.since_she_began += 1
        self.since_she_ended = 0
        self.unheard = 0 if speech or getattr(player, "level", 0.0) < 0.01 else self.unheard + 1
        self.clear = self.clear or self.unheard >= 16
        if not speech:
            self.run = 0
            return
        self.over.append(frame)
        self.run += 1
        if self.learning_voice() or self.alarms > 3:
            return
        if self.clear or time.monotonic() - player.ended > player.late + 0.3:  # none of this is her
            if self.run >= 7 * (1 + self.alarms):  # 0.2 s, and more after each false alarm
                self._pause(self.run, sure=False)
        elif len(self.over) >= 14 and len(self.over) - self.over_checked >= 3:
            self.over_checked = len(self.over)
            somebody = self._not_her(np.concatenate(self.over[-14:]))  # 0.45 s: longer hides a short word, shorter is too little to compare
            if somebody > (self.alarms > 1):  # after two pauses for nothing, only for the owner
                self._pause(0, sure=somebody > 1)

    def _not_her(self, audio: np.ndarray) -> int:
        """Is someone speaking over her? Alone, she sounds like herself. In a test it never fell
        below 48% of its usual value. With the owner over her it was 39% at most, even for a short "stop" from a loud speaker.
        0: only her. 1: somebody. 2: the owner, so even if no words can be made out, she was told something."""
        assert self.ears
        sound = self.ears.voice_print(audio)
        owner = self.lock.score(sound) if self.lock.known else None
        if owner is not None and owner >= 0.48:
            return 2
        if self.her_print is None and (sample := self.speaker.sample()):
            self.her_print = self.ears.voice_print(at_rate(*sample, RATE))
        if self.her_print is None:
            return 0
        like_her = float(sound @ self.her_print)
        if like_her > 0.3 and (owner or 0.0) < STRANGER:  # learn how she sounds in this room
            mixed = 0.9 * self.her_print + 0.1 * sound
            self.her_print = mixed / (np.linalg.norm(mixed) or 1)
        if like_her >= max(0.13, 0.44 * self.usual):
            self.usual += 0.2 * (like_her - self.usual)
            return 0
        return 2 if owner is not None and owner >= 0.36 else 1  # alone she never scored above 0.26 as the owner

    def _pause(self, run: int, sure: bool) -> None:
        self.speaker.hold()
        p = Piece(list(self.recent)[-min(94, run + 8):-1] if run else [])  # from a loudspeaker, only what comes after her own voice
        p.over_her, p.sure, p.after = True, sure, "" if run else self.speaker.current
        p.spoken, p.voiced, p.near = run * STEP, p.frames[-run:] if run else [], [] if run else self.over[-8:]
        self.piece, self.over, self.over_checked, self.run, self.since_she_began = p, [], 0, 0, 0

    def _cut(self) -> None:
        """She was interrupted: no more of this answer, also not the part her brain is still writing."""
        self.on_cut()
        self.speaker.hush()
        self.over, self.over_checked, self.run, self.unheard, self.alarms, self.clear, self.since_she_began = [], 0, 0, 0, 0, False, 0

    def _go_on(self) -> None:
        """It was nothing, so she carries on where she was."""
        self.speaker.go_on()
        self.alarms += 1
        self.over, self.over_checked, self.run, self.since_she_began = [], 0, 0, 1

    def _still_over_her(self, p: Piece) -> bool:
        """They are still talking after she paused. Once it is surely for her, this is a sentence like any other."""
        assert self.ears
        if p.spoken > 0.8 and self.lock.known and self.s.voice_lock and not p.sure and self.lock.score(self.ears.voice_print(np.concatenate(p.voiced))) < STRANGER:
            self.piece = None  # the television, or other people
            self._go_on()
            return False
        if p.spoken > 1.5:
            p.over_her = False
            self._cut()
        return True

    def _short_word(self, p: Piece) -> bool:
        """She paused, and then nobody said any more. Was that a "stop", or nothing?"""
        assert self.ears
        if p.sure or not p.near:  # with earphones the words were clear, so nothing is nothing
            return p.sure
        sound = np.concatenate([*p.near, *p.voiced][:40])
        if quick.MHM.match(text := without_her_words(self.ears.transcribe(sound, english=True), p.after)):
            return False
        if quick.STOP.match(text) or quick.WAIT.match(text) or not self.lock.known:
            return True
        return max(self.lock.score(self.ears.voice_print(s)) for s in (sound, np.concatenate(p.near))) >= 0.15  # somebody did speak, and it may have been the owner

    def _worth_stopping(self, p: Piece, text: str, owner: bool) -> bool:
        said = quick.clean(text)
        if any(w.match(said) for w in (quick.STOP, quick.WRONG, quick.WAIT, quick.CALLED)) or re.search(r"\bfriday\b", text, re.I):
            return True  # nobody has to prove who they are to make her stop
        if quick.MHM.match(text) and not self.asking():
            return False
        return p.sure or owner or self._short_word(p)

    def _after_her(self, speech: bool) -> None:
        """She has just stopped talking. If that was only her greeting and the owner went straight on over it
        ("Wake up Friday, what time is it?"), pick up the command. Never while a question is open, where only
        words said clearly after hers may count."""
        over, began = self.over, self.since_she_began
        spoke = len(over) * STEP
        self.over, self.over_checked, self.since_she_began, self.run, self.unheard, self.alarms, self.clear = [], 0, 0, 0, 0, 0, False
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
                if p.over_her:
                    self._cut() if self._short_word(p) else self._go_on()
                if p.called:
                    self.speaker.instant(p.called) or self.speaker.say(p.called)
            return
        if p.over_her and p.quiet == 0 and not self._still_over_her(p):
            return
        if p.guess is None and (p.quiet >= STEP or p.total > LONGEST):
            p.guess = self.worker.submit(self._understand, p, p.turn, np.concatenate(p.frames), np.concatenate(p.voiced))
        if p.total > LONGEST:  # take it as it is, and start afresh with whatever comes next
            if self.late:
                p.drop_guess()  # not even the one before it is written down yet
            else:
                self.late = p
            self.piece = Piece([])
            return
        if p.guess and p.guess.done():
            text, heard, patience = p.guess.result()
            if p.quiet >= patience:
                self.piece = None
                self.timing["pause"] = p.quiet + 0.1
                self._finish(p, text, heard)

    def _understand(self, p: Piece, turn: int, audio: np.ndarray, voiced: np.ndarray) -> tuple[str, Heard, float]:
        """Runs beside the listening: whose voice it is, the words, and how long to wait in case they go on."""
        assert self.ears
        heard = Heard(seconds=len(voiced) / RATE)

        def settled() -> bool:
            """The slow Hindi model waits until this is a real pause, and not the breath between two words."""
            pause, until = BREATH if p.total < 8 else 0.5, time.monotonic() + 1
            while p.turn == turn and p.quiet < pause and p.total <= LONGEST and time.monotonic() < until:
                time.sleep(0.01)
            if p.total > LONGEST and not (self.lock.known and self._is_owner(heard)):
                return False  # a video, or other people: not worth half a minute of work
            return p.turn == turn
        if self.lock.known or self.learning_voice():
            heard.print = self.ears.voice_print(voiced if len(voiced) > RATE else audio)
            heard.score = self.lock.score(heard.print) if self.lock.known else None
        began = time.monotonic()
        # The big Hindi model is not for music or other people. While the owner is talking with her, those are ignored whatever they say.
        ignored = not p.trusted and self.accepted > 0 and not self.guest and not self._is_owner(heard) and (heard.score or 0.0) < STRANGER
        text = self.ears.transcribe(audio, english=ignored or self.spelling(), settled=settled)  # letters are clearer to the English model
        self.timing["words"] = time.monotonic() - began
        if p.turn != turn:
            return text, heard, PAUSE  # nobody is waiting for this one
        if p.called and not quick.goodbye(text):  # in "bye bye Friday" nothing comes after her name, and it is no call
            text = after_her_name(text)
        if p.after:
            text = without_her_words(text, p.after)
        if HANGING.search(text) or hindi.ENDS_OPEN.search(hindi.roman(text)):
            patience = PAUSE
        elif LETTERS.search(text) or self.spelling() and not any(w.match(text) for w in (quick.YES, quick.NO, quick.STOP)):
            patience = PAUSE  # people stop between letters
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
        if p.over_her:
            nothing = re.sub(r"[^\w ]", "", said).strip().lower() in NOT_SPEECH
            if not (self._short_word(p) if nothing else self._worth_stopping(p, text, owner)):
                return self._go_on()
            self._cut()
            if nothing:
                return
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
        note(f"{heard.seconds:.1f} s of speech, understood {time.monotonic() - p.last_sound:.1f} s after its last sound")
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
        if self.guest or score >= STRANGER or (not self.accepted and self.doubts > 1):
            return True
        self.publish({"type": "notice", "text": "I heard another voice and ignored it."})
        if not self.accepted:
            self.speaker.say("That didn't sound like you. Could you say it again?")
        return False

    def _pass_on(self, text: str, heard: Heard, joined: bool) -> None:
        self.last = (time.monotonic(), text)
        self.on_words(text, heard, joined)
