"""Everything that turns sound into meaning, on this laptop: the wake phrase, speech or silence,
words, and whose voice it is. Audio stays in memory and is never saved or sent."""
from __future__ import annotations

import base64
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

import numpy as np
import psutil

from . import hindi
from .models import KWS, SPEECH, VOICE_PRINT, verify
from .config import MODELS_DIR
from .notes import note

RATE = 16000
CALL = 46  # frames, a second and a half: her name with a little before it
FRAME = 512  # 32 ms, the size the speech detector expects
WAKE_PHRASES = ("WAKE UP FRIDAY", "HELLO FRIDAY", "HEY FRIDAY", "HI FRIDAY")
STOP_PHRASES = ("FRIDAY STOP", "STOP FRIDAY")
NAME = "FRIDAY"  # alone it is no call yet, only a reason to take the second look at once


# The same phrases as the recogniser may write them. Used as a second look when the quick detector heard nothing.
CALLED = re.compile(r"\b(?:wake\W*up|we'?re up|make up|week up)\W+(?:my |the )?(?:fri\W?day|fry\W?day|fr[ae]y?day|freddy|frida)\b(?!\W+(?:morning|afternoon|evening|night|at|and|for|with|early|then))"
                    r"|^\W*(?:hello|hey|hi|hallo|halo|yellow)\W+(?:fri\W?day|fry\W?day|frida)\b(?=\W*$|[,.!?])", re.I)
# Many laptop microphones swallow the first moment of a sound. Of "Hey Friday" only "Friday" is left then, and "Wake up Friday"
# is written as "Pick up Friday" or "Got Friday": with a tenth of a second missing, nine calls in ten were lost. "On Friday" and "next Friday" are answers.
ALONE = re.compile(r"^\W*(?!(?:on|by|this|next|last|every|each|till|until|from|since|for|before|after|the|that|and|or|not|only|is|was|its?|to|of|in|at|than|then|so|see|black|happy|busy|maybe|about|today|day)\b)"
                   r"(?:\w{1,5}\W+(?:up|a)\W+|\w{1,6}\W+)?(?:fri\W?day|fry\W?day|frida)\b\W*(?P<rest>.*)$", re.I)
ORDER = re.compile(r"^(?:(?:please|can you|could you|will you|would you)\W+)*(?:what|who|how|tell|show|open|play|find|search|make|create|write|send|set|add|remind|explain|give|help|start|close|check|turn|read|stop|pause|take|call|delete|lock)\b", re.I)


def called(text: str) -> tuple[str, str, bool] | None:
    """Is she being called? Returns the phrase, what was said after it, and whether that is certain.
    If it isn't, because only her name was left, it counts only in the owner's voice."""
    if m := CALLED.search(text):
        found, rest, certain = m[0], text[m.end():].lstrip(" ,.!?"), True
    elif (m := ALONE.match(text)) and (not m["rest"] or ORDER.match(m["rest"])):
        found, rest, certain = text[:m.start("rest")], m["rest"], False
    else:
        return None
    return "WAKE UP FRIDAY" if re.search(r"up\W", found, re.I) else "HELLO FRIDAY", rest, certain


class Gain:
    """Brings a quiet microphone up to a normal level. Many laptop microphones are ten to thirty times
    quieter than a headset, and the wake phrase was then missed about half the time."""

    def __init__(self):
        self.peak = 0.05

    def __call__(self, frame: np.ndarray) -> np.ndarray:
        self.peak = max(float(np.sqrt(np.mean(frame**2))), self.peak * 0.9957)  # falls by half in 5 seconds. In 15, a call soon after a loud sound was too quiet
        by = min(20.0, max(1.0, 0.09 / max(self.peak, 1e-6)))
        return np.clip(frame * by, -1, 1).astype(np.float32) if by > 1.05 else frame


class VoiceLock:
    """Knows the owner's voice. A print is 256 numbers that describe a voice; it is stored encrypted,
    and speech cannot be rebuilt from it. This keeps out other people and videos. It is not proof
    against a good recording of you, which is why serious actions also need a fresh number."""

    LIKELY, SHORT = 0.42, 0.28

    def __init__(self, store):
        self.store = store
        self.first = self.now = None
        if saved := store.kept("voice_print"):
            both = np.frombuffer(base64.b64decode(saved), dtype=np.float32).reshape(2, -1)
            self.first, self.now = both[0].copy(), both[1].copy()

    @property
    def known(self) -> bool:
        return self.now is not None

    def score(self, print_: np.ndarray) -> float:
        return float(print_ @ self.now) if self.now is not None else 1.0

    def _save(self) -> None:
        self.store.keep("voice_print", base64.b64encode(np.stack([self.first, self.now]).astype(np.float32).tobytes()).decode())

    def learn(self, prints: list) -> bool:
        stack = np.stack(prints)
        alike = [float(a @ b) for i, a in enumerate(stack) for b in stack[i + 1:]]
        if min(alike) < 0.35 or np.mean(alike) < 0.45:
            return False
        mean = stack.mean(axis=0)
        self.first = self.now = (mean / np.linalg.norm(mean)).astype(np.float32)
        self._save()
        return True

    def adapt(self, print_: np.ndarray, score: float) -> None:
        """Get used to how you sound over time, but only from speech that is clearly you, and never far from the first lesson."""
        if self.now is None or score < 0.65:
            return
        moved = self.now * 0.97 + print_ * 0.03
        moved = (moved / np.linalg.norm(moved)).astype(np.float32)
        if float(moved @ self.first) > 0.85:
            self.now = moved
            self._save()

    def forget(self) -> None:
        self.first = self.now = None
        self.store.drop("voice_print")


class Ears:
    """The models, loaded once. Each file's fingerprint is checked first."""

    REST = 300   # after this many seconds without Hindi, its model leaves the memory again
    LATELY = 2 * 86400  # someone who spoke Hindi this recently will probably do so again
    THREADS = 3    # measured on a 16-core laptop: more only keep the processor busy, the words come no sooner
    PART = 8       # seconds. After about ten the Hindi model stops writing, and long sound makes it take gigabytes more
    SURE = -0.2  # the English model's average confidence. Hindi speech scores lower, clear English higher

    coming: tuple | None = None
    stt = None        # the small ear has it only for moments
    knows_hindi = False
    other = None      # the second model, for Hindi. Only in memory while it is being used
    other_used = 0.0
    spoke_hindi = 0.0  # when, by the clock on the wall: it is remembered when she is closed. Only the time, never the words
    remember: Callable[[], None] = staticmethod(lambda: None)
    loading = threading.Lock()
    asleep = True     # only then is her name alone worth anything
    named = False     # it was just heard

    def __init__(self, speech_model: str):
        """speech_model: how she writes down words. Empty for the small ear, which only knows her name and whose voice it is."""
        import sentencepiece
        import sherpa_onnx as so

        def vad(silence: float):
            c = so.VadModelConfig()
            c.silero_vad.model = str(verify("silero_vad.onnx"))
            c.silero_vad.min_silence_duration = silence
            c.silero_vad.min_speech_duration = 0.08
            c.sample_rate = RATE
            return so.VoiceActivityDetector(c, buffer_size_in_seconds=60)
        self.vad, self.wake_vad = vad(0.1), vad(0.2)
        self.lead: deque[np.ndarray] = deque(maxlen=16)  # half a second before speech was noticed
        self.quiet, self.resting = 0, True
        self.stretch = 0          # frames since this stretch of speech began

        kws = verify(KWS)
        words = sentencepiece.SentencePieceProcessor(model_file=str(kws / "bpe.model"))
        self.spell = lambda phrase: " ".join(words.encode(phrase, out_type=str))
        keywords = MODELS_DIR / "wake_words.txt"
        keywords.write_text("".join(" ".join(words.encode(p, out_type=str)) + f" :2.0 #0.1 @{p.replace(' ', '_')}\n" for p in (*WAKE_PHRASES, *STOP_PHRASES)), "utf-8")

        def part(name: str) -> str:
            return str((sorted(kws.glob(f"{name}-*.int8.onnx")) or sorted(kws.glob(f"{name}-*.onnx")))[0])
        self.kws = so.KeywordSpotter(tokens=str(kws / "tokens.txt"), encoder=part("encoder"), decoder=part("decoder"), joiner=part("joiner"),
                                     keywords_file=str(keywords), num_threads=1, num_trailing_blanks=0)
        self.kws_stream = self.kws.create_stream()
        self.hint = f"{self.spell(NAME)} :1.5 #0.12 @{NAME}"

        self.known: Callable[[str], bool] = lambda text: False  # is this a command that can't mean anything else?
        self.knows_hindi = speech_model == "hindi"
        self.prints = so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(model=str(verify(VOICE_PRINT)), num_threads=1))
        self.voice_print(np.random.default_rng(0).normal(0, 0.01, RATE).astype(np.float32))  # the first run is slow, so do it now
        if speech_model:
            self.load_words(speech_model)

    def load_words(self, speech_model: str) -> None:
        """The big part: what turns speech into words."""
        import sherpa_onnx as so

        path = verify(SPEECH["parakeet" if speech_model == "hindi" else speech_model])
        if speech_model in ("parakeet", "hindi"):
            self.stt = so.OfflineRecognizer.from_transducer(encoder=str(path / "encoder.int8.onnx"), decoder=str(path / "decoder.int8.onnx"),
                                                            joiner=str(path / "joiner.int8.onnx"), tokens=str(path / "tokens.txt"), num_threads=self.THREADS, model_type="nemo_transducer")
        else:
            self.stt = so.OfflineRecognizer.from_moonshine(preprocessor=str(path / "preprocess.onnx"), encoder=str(path / "encode.int8.onnx"),
                                                           uncached_decoder=str(path / "uncached_decode.int8.onnx"), cached_decoder=str(path / "cached_decode.int8.onnx"),
                                                           tokens=str(path / "tokens.txt"), num_threads=self.THREADS)
        self._write_down(self.stt, np.zeros(RATE, np.float32))

    @classmethod
    def early(cls, speech_model: str) -> None:
        """Begin now, beside everything else that has to start. It takes the longest."""
        cls.coming = (speech_model, ThreadPoolExecutor(1).submit(cls, speech_model))

    @classmethod
    def get(cls, speech_model: str) -> Ears:
        coming, cls.coming = cls.coming, None
        return coming[1].result() if coming and coming[0] == speech_model else cls(speech_model)

    def load_hindi(self) -> bool:
        """Get the second model, if it isn't there already. It is big, so it doesn't wait in memory all day."""
        with self.loading:
            self.other_used = time.monotonic()
            if self.other is None and self.knows_hindi:
                import sherpa_onnx as so
                try:
                    path = verify(SPEECH["hindi"])
                    self.other = so.OfflineRecognizer.from_qwen3_asr(conv_frontend=str(path / "conv_frontend.onnx"), encoder=str(path / "encoder.int8.onnx"),
                                                                     decoder=str(path / "decoder.int8.onnx"), tokenizer=str(path / "tokenizer"),
                                                                     num_threads=self.THREADS)
                    note(f"hindi model loaded in {time.monotonic() - self.other_used:.1f} s")
                except Exception as exc:  # she still understands English
                    note(f"hindi model: {type(exc).__name__}: {exc}")
            return self.other is not None

    def warm_hindi(self) -> None:
        """She was called by someone who spoke Hindi a short while ago: get its model now, beside everything else, so their first sentence doesn't wait for it."""
        if psutil.virtual_memory().percent > 80:
            return  # it takes over a gigabyte. A Hindi sentence still loads it
        if self.other is None and self.knows_hindi and time.time() - self.spoke_hindi < self.LATELY:
            threading.Thread(target=self.load_hindi, daemon=True, name="friday-hindi").start()

    def hindi_idle(self) -> bool:
        return self.other is not None and time.monotonic() - self.other_used > (60 if psutil.virtual_memory().percent > 85 else self.REST)

    def drop_hindi(self) -> None:
        with self.loading:
            if self.hindi_idle():
                self.other = None
                note("hindi model left the memory")

    def heard_wake_word(self, frame: np.ndarray) -> str:
        """The phrase that was just said, or an empty string.

        The detector rests while the room is quiet and starts fresh with each stretch of
        speech. On one endless stream it slowly gets worse: it missed about one call in seven.
        Her name without a greeting is no phrase. While she sleeps it only sets `named`."""
        speaking = self._speech(self.wake_vad, frame)
        self.quiet = 0 if speaking else self.quiet + 1
        if speaking and self.resting:
            self.resting, self.stretch = False, 0
            self.kws_stream = self.kws.create_stream(self.hint) if self.asleep else self.kws.create_stream()  # awake, it would get in the way of "Friday stop"
            for part in (np.zeros(4800, np.float32), *self.lead):
                self.kws_stream.accept_waveform(RATE, part)
        self.lead.append(frame)
        self.stretch += 1
        if self.resting:
            return ""
        self.resting = self.quiet > 30  # about a second
        self.kws_stream.accept_waveform(RATE, frame)
        hit = ""
        while self.kws.is_ready(self.kws_stream):
            self.kws.decode_stream(self.kws_stream)
            if found := self.kws.get_result(self.kws_stream):
                self.kws.reset_stream(self.kws_stream)
                if found.upper() == NAME:
                    self.named = True
                else:
                    hit = found.replace("_", " ").upper()
        return hit

    def is_speech(self, frame: np.ndarray) -> bool:
        return self._speech(self.vad, frame)

    @staticmethod
    def _speech(vad, frame: np.ndarray) -> bool:
        vad.accept_waveform(frame)
        while not vad.empty():
            vad.pop()
        return vad.is_speech_detected()

    @staticmethod
    def _write_down(model, audio: np.ndarray, language: str = ""):
        stream = model.create_stream()
        if language:
            stream.set_option("language", language)
        edge = np.zeros(RATE // 4, np.float32)  # very short words are missed without a little room around them
        stream.accept_waveform(RATE, np.concatenate([edge, audio, edge]))
        model.decode_stream(stream)
        return stream.result, stream.result.text.strip().strip("\"“”").strip()

    def transcribe(self, audio: np.ndarray, english: bool = False, settled: Callable[[], bool] = lambda: True) -> str:
        """The words. The quick English model goes first, and it can tell when it isn't sure. Only then does the
        slower one listen too, which knows Hindi. english: don't bother with Hindi, as for the wake phrase.
        settled: asked before the slow one starts. False means they went on talking, so nobody needs these words any more."""
        result, text = self._write_down(self.stt, audio)
        if english or not (self.knows_hindi or self.other):
            return text
        sure = list(result.ys_log_probs)
        if text and (sure and sum(sure) / len(sure) >= self.SURE and not hindi.sounds_like(text) and not self._left_out(text, audio) or self.known(text)):
            return text
        if self.other is None and len(audio) > 1.5 * RATE and not self.loading.locked():  # loading takes seconds, so begin while they are still talking
            threading.Thread(target=self.load_hindi, daemon=True, name="friday-hindi").start()
        if not settled() or not self.load_hindi():
            return text
        said = [self._hindi(part) for part in self._parts(audio)]
        other = " ".join([*(re.sub(r"[.।,]+$", "", s) for s in said[:-1] if s), said[-1]]).strip()
        if hindi.has(other) or hindi.sounds_like(other):
            before, self.spoke_hindi = self.spoke_hindi, time.time()
            if self.spoke_hindi - before > 3600:
                self.remember()
        return hindi.tidy(other) or text

    def _hindi(self, audio: np.ndarray) -> str:
        other = self._write_down(self.other, audio)[1]
        if hindi.FOREIGN.search(other):  # on a short word it may guess Chinese, so tell it what to expect
            other = self._write_down(self.other, audio, "Hindi")[1]
        if hindi.FOREIGN.search(other) or re.search(r"(\S+(?: \S+){0,3})(?: \1){3}", other):  # nonsense, or going round in circles
            return ""
        return other

    @classmethod
    def _parts(cls, audio: np.ndarray) -> list[np.ndarray]:
        """A long sentence in pieces the Hindi model can manage, cut where the voice is quietest."""
        parts, step = [], RATE // 50
        while len(audio) > cls.PART * RATE:
            first, last = cls.PART * RATE // 2, min(cls.PART * RATE, len(audio) - RATE)
            power = np.add.reduceat(audio[first:last] ** 2, np.arange(0, last - first, step))
            calm = np.convolve(power, np.ones(8), "valid")  # 0.16 s together, the length of a small pause
            cut = first + (int(np.argmin(calm)) + 4) * step
            parts.append(audio[:cut])
            audio = audio[cut:]
        return [*parts, audio]

    @staticmethod
    def _left_out(text: str, audio: np.ndarray) -> bool:
        """Far fewer letters than sound: the English model skips the Hindi words it can't place, and is quite sure of the rest."""
        loud = np.sqrt(np.mean(audio[:len(audio) // 320 * 320].reshape(-1, 320) ** 2, axis=1)) if len(audio) >= 320 else np.zeros(1)
        seconds = float(np.sum(loud > 0.12 * loud.max())) * 0.02
        return seconds > 1.0 and len(re.sub(r"\W", "", text)) / seconds < 10

    def voice_print(self, audio: np.ndarray) -> np.ndarray:
        stream = self.prints.create_stream()
        stream.accept_waveform(RATE, audio)
        stream.input_finished()
        v = np.array(self.prints.compute(stream), dtype=np.float32)
        return v / (np.linalg.norm(v) or 1)
