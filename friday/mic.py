"""Finds a microphone that works and keeps it working.

Laptops go wrong here in many ways: the default device is a silent virtual one, Windows blocks
desktop apps from the microphone, a device refuses the sample rate, or headphones come and go.
Each case is recognised, worked around where possible, and otherwise said in plain words."""
from __future__ import annotations

import queue
import re
import sys
import threading
import time
from typing import Callable

import numpy as np

from .ears import FRAME, RATE
from .notes import note

NOT_REAL = re.compile(r"stereo mix|what u hear|wave out|loopback|monitor of|\.monitor|sound mapper|primary sound|virtual cable output|line in|spdif|digital audio", re.I)
SILENT = 2e-5  # below the smallest step of a 16-bit recording: no microphone is this quiet, unless it is off, blocked or has a noise gate


class NoSound(RuntimeError):
    pass


class Resampler:
    """From any rate to 16,000 a second, block by block, without clicks at the edges."""

    def __init__(self, rate: int):
        self.step = rate / RATE
        n = max(1, int(rate / RATE * 12)) | 1
        t = np.arange(n) - n // 2
        cut = 0.45 / self.step
        f = 2 * cut * np.sinc(2 * cut * t) * np.hamming(n)
        self.filter = (f / f.sum()).astype(np.float32)
        self.tail = np.zeros(n - 1, np.float32)
        self.last, self.at = 0.0, 0.0

    def __call__(self, block: np.ndarray) -> np.ndarray:
        joined = np.concatenate([self.tail, block])
        self.tail = joined[len(joined) - len(self.filter) + 1:]
        smooth = np.concatenate([[self.last], np.convolve(joined, self.filter, "valid")])
        where = np.arange(self.at, len(smooth) - 1, self.step)
        out = np.interp(where, np.arange(len(smooth)), smooth).astype(np.float32)
        self.at = (where[-1] + self.step if len(where) else self.at) - (len(smooth) - 1)
        self.last = smooth[-1]
        return out


class Frames:
    """Whatever the sound card delivers, cut into frames of 512 at 16,000 a second."""

    def __init__(self, rate: int, channels: int):
        self.queue: queue.Queue[np.ndarray] = queue.Queue()
        self.change = None if rate == RATE else Resampler(rate)
        self.channels = channels
        self.rest = np.zeros(0, np.float32)

    def take(self, data: np.ndarray, *_) -> None:
        self.queue.put(data.copy())

    def get(self, timeout: float) -> list[np.ndarray]:
        data = self.queue.get(timeout=timeout)
        block = data[:, 0] if self.channels == 1 else data[:, int(np.argmax(np.abs(data).max(axis=0)))]
        self.rest = np.concatenate([self.rest, self.change(block) if self.change else block])
        whole = len(self.rest) // FRAME
        out = [self.rest[i * FRAME:(i + 1) * FRAME] for i in range(whole)]
        self.rest = self.rest[whole * FRAME:]
        return out


def _wanted(name: str, devices) -> int | None:
    return next((i for i, d in enumerate(devices) if d["max_input_channels"] and (name.lower() in d["name"].lower() or name == str(i))), None) if name else None


def choices(chosen: str = "") -> list[int]:
    """Every microphone worth trying, best first: your choice, the system's default, then the rest."""
    import sounddevice as sd

    devices, apis = sd.query_devices(), sd.query_hostapis()
    order = [_wanted(chosen, devices)]
    try:
        order.append(sd.query_devices(kind="input")["index"])
    except (ValueError, sd.PortAudioError):
        pass
    order += [a["default_input_device"] for a in apis if a["default_input_device"] >= 0]
    rank = {"MME": 0, "Windows WASAPI": 1, "Windows DirectSound": 2, "Windows WDM-KS": 9}
    order += sorted((i for i, d in enumerate(devices) if d["max_input_channels"] and not NOT_REAL.search(d["name"])), key=lambda i: rank.get(apis[devices[i]["hostapi"]]["name"], 0))
    seen, out = set(), []
    for i in order:
        if i is None or i in seen or apis[devices[i]["hostapi"]]["name"] == "Windows WDM-KS":  # WDM-KS takes the device away from every other program
            continue
        seen.add(i)
        out.append(i)
    return out


def name_of(device: int) -> str:
    import sounddevice as sd

    return re.sub(r"\s+", " ", sd.query_devices(device)["name"]).strip()


def open_stream(device: int):
    """Open this microphone at 16,000 a second, or at the rate it prefers. Returns (stream, frames)."""
    import sounddevice as sd

    info, last = sd.query_devices(device), None
    own = int(info["default_samplerate"]) or 48000
    for rate, channels in dict.fromkeys([(RATE, 1), (own, 1), (own, min(2, info["max_input_channels"])), (48000, min(2, info["max_input_channels"])), (44100, 1)]):
        frames = Frames(rate, channels)
        try:
            stream = sd.InputStream(samplerate=rate, channels=channels, dtype="float32", blocksize=round(FRAME * rate / RATE), latency="low", device=device, callback=frames.take)
            stream.start()
            return stream, frames
        except Exception as exc:
            last = exc
    raise RuntimeError(str(last).split("[")[0].strip() or "it can't be opened")


def loudness(device: int, seconds: float = 0.8) -> float:
    """The loudest moment on this microphone right now, 0 when it is dead or can't be opened."""
    try:
        stream, frames = open_stream(device)
    except Exception:
        return 0.0
    peak, until = 0.0, None
    try:
        while until is None or time.monotonic() < until:
            got = frames.get(2.5 if until is None else 0.6)  # some devices take a second or two to begin
            until = until or time.monotonic() + seconds
            for f in got:
                peak = max(peak, float(np.abs(f).max()))
    except queue.Empty:
        pass
    finally:
        stream.close()
    return peak


def better(than: int, chosen: str = "", stop: Callable[[], bool] = lambda: False) -> int | None:
    """Another microphone that does carry sound, tried while the silent one stays open."""
    for device in choices(chosen):
        if stop():
            return None
        if NOT_REAL.search(name_of(device)):  # another name for the default, which is silent
            continue
        if device != than and (peak := loudness(device)) > SILENT * 3:
            note(f"microphone: {name_of(device)} has sound, peak {peak:.5f}")
            return device
    return None


def blocked() -> str:
    """Has Windows been told to keep programs away from the microphone? Returns what to do about it."""
    if sys.platform != "win32":
        return ""
    import winreg

    base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, base), (winreg.HKEY_CURRENT_USER, base), (winreg.HKEY_CURRENT_USER, base + r"\NonPackaged")):
        try:
            with winreg.OpenKey(root, path) as key:
                if winreg.QueryValueEx(key, "Value")[0] == "Deny":
                    return "Windows is keeping me away from the microphone. In Settings, under Privacy and security, Microphone, turn on Let desktop apps access your microphone."
        except OSError:
            continue
    return ""


def advice(device: int | None) -> str:
    """What to tell them when the microphone gives nothing at all."""
    if told := blocked():
        return told
    where = {"win32": "Check the mute key on your keyboard and the input volume in Sound settings.",
             "darwin": "In System Settings, under Privacy and Security, Microphone, allow Python or Terminal."}.get(sys.platform, "Check the input level in your sound settings.")
    return f"I'm getting no sound at all from {'the ' + name_of(device) if device is not None else 'any microphone'}. {where}"


def count() -> int:
    """How many microphones Windows sees now. Cheap enough to ask every few seconds, so new headphones are noticed."""
    if sys.platform != "win32":
        return 0
    import ctypes

    return ctypes.windll.winmm.waveInGetNumDevs()


class Always:
    """Keeps a working microphone open and hands over every frame of it, whatever happens to devices and headphones.
    Her full hearing and the small ear that waits after a goodbye both stand on this."""

    def __init__(self, settings, publish: Callable[[dict], None] = lambda event: None):
        self.s, self.publish = settings, publish
        self.ears = None
        self.gain: Callable[[np.ndarray], np.ndarray] = lambda frame: frame
        self.mic_on, self.alive = True, True
        self.level = 0.0
        self.deaf = ""                                     # why her hearing could not be loaded
        self.device: int | None = None
        self.device_name = ""
        self.sound = False                                 # has this microphone ever carried any sound
        self.searching = False
        self.told = ""
        self.refresh = False
        self.refreshed = time.monotonic()
        self.handed: Callable[[], list[np.ndarray]] | None = None  # what the small ear heard while she was starting
        self.state = {"type": "mic", "state": "starting", "text": "Loading her hearing."}

    def hear(self, frame: np.ndarray) -> None: ...

    def take_over(self, frames: list[np.ndarray]) -> None: ...

    stumbled = -100.0  # when a microphone that worked last fell silent

    def is_awake(self) -> bool:
        return False

    def say(self, text: str) -> None: ...

    def close_speakers(self) -> None: ...

    def open_speakers(self) -> None: ...

    def _let_go(self) -> None: ...

    def _save_memory(self) -> None: ...

    def _set(self, state: str, text: str = "") -> None:
        self.state = {"type": "mic", "state": state, "text": text}
        self.publish(self.state)

    def _load_ears(self) -> None: ...

    def listen(self) -> None:
        threading.Thread(target=self._load_ears, daemon=True, name="friday-loading").start()  # the microphone is already on meanwhile
        self._keep_listening()
        if self.deaf:
            self._trouble("error", self.deaf)

    def _keep_listening(self) -> None:
        bad: set[str] = set()
        while self.alive and not self.deaf:
            if not self.mic_on:
                self._let_go()
                self.level = 0.0
                self._set("muted")
                while not self.mic_on:
                    self._save_memory()
                    time.sleep(0.1)
            try:
                order = {d: name_of(d) for d in choices(self.s.microphone)}
            except Exception as exc:
                note(f"microphone list: {exc}")
                order = {}
            device = self.device if self.device in order else next((d for d, n in order.items() if n not in bad), None)
            if device is None:
                bad.clear()
                self._trouble("error", advice(None))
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
                if self.sound and time.monotonic() - self.stumbled > 60:  # it has worked until now. The same one again is better than the next best
                    self.stumbled, self.refresh = time.monotonic(), True
                else:
                    bad.add(order[device])
                self.device = None
            if self.alive and self.mic_on and (self.refresh or bad):
                self._restart_audio()

    def _restart_audio(self) -> None:
        """Make the sound system look again, so that new headphones or speakers are found."""
        import sounddevice as sd

        self.refresh, self.refreshed = False, time.monotonic()
        try:
            self.close_speakers()
            sd._terminate()
            sd._initialize()
            self.open_speakers()
        except Exception as exc:
            note(f"sound system: {exc}")

    def _trouble(self, state: str, text: str) -> None:
        """Show what is wrong with her hearing, and say it aloud once: someone she can't hear can still hear her."""
        self._set(state, text)
        if text != self.told:
            self.told = text
            note(f"hearing: {text}")
            self.say(text)

    def _listen_to(self, device: int, name: str) -> None:
        stream, frames = open_stream(device)
        before, self.handed = self.handed() if self.handed else [], None
        try:
            while not self.ears:  # who calls her in the first seconds after her start is heard too, only a little later
                if self.deaf or not self.alive:
                    return
                time.sleep(0.05)
            while frames.queue.qsize() > 10 * RATE / FRAME:  # ten seconds are enough
                frames.queue.get_nowait()
            self.device, self.device_name, self.sound = device, name, False
            note(f"listening to {name}")
            self._set("on", name)
            if before:
                self.take_over(before)
            opened = looked = time.monotonic()
            many, searched = count(), 0.0
            while self.mic_on and self.alive and not self.refresh and self.device == device:
                try:
                    got = frames.get(1.5 if self.sound else 5)  # a device may need a moment to begin
                except queue.Empty:
                    raise NoSound("it stopped sending sound") from None
                for frame in got:
                    if not self.sound and np.abs(frame).max() > SILENT:
                        self.sound, self.told = True, ""
                        self._set("on", name)
                    self.hear(self.gain(frame))
                now = time.monotonic()
                if not self.sound and now - opened > 4 and now - searched > 30 and not self.searching:
                    searched, self.searching = now, True
                    threading.Thread(target=self._find_another, args=(device,), daemon=True).start()
                if now - looked > 3 and not self.is_awake():
                    looked = now
                    if count() != many:  # headphones came or went
                        self.device, self.refresh = None, True
        finally:
            stream.close()

    def _find_another(self, silent: int) -> None:
        """This microphone gives nothing at all. Look for one that does, while still listening to this one."""
        try:
            if not (told := blocked()) and (other := better(silent, self.s.microphone, lambda: self.sound or not self.alive)) is not None and not self.sound:
                self.device = other
            elif told and not self.sound:
                self._trouble("silent", told)
            elif not self.sound:  # some laptops send pure silence until you speak, so this is shown but not said
                self._set("silent", advice(silent))
        except Exception as exc:
            note(f"looking for a microphone: {exc}")
        finally:
            self.searching = False

    def check(self) -> tuple[bool, str]:
        """For "check yourself"."""
        if self.state["state"] == "on" and self.sound:
            return True, f"I hear you through the {self.device_name}."
        return False, self.state["text"] or advice(self.device)
