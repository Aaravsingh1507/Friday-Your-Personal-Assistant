"""Finds a microphone that works and keeps it working.

Laptops go wrong here in many ways: the default device is a silent virtual one, Windows blocks
desktop apps from the microphone, a device refuses the sample rate, or headphones come and go.
Each case is recognised, worked around where possible, and otherwise said in plain words."""
from __future__ import annotations

import queue
import re
import sys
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
