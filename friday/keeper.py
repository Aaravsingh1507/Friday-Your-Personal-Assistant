"""Keeps her running in the background, without a window of its own. If she ever crashes, she is started again.
After "Bye bye Friday" it leaves a small ear in her place, and starts her again when you call."""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path

from . import remote, system
from .config import DATA_DIR, ensure_dirs
from .notes import note

HERE = Path(__file__).resolve().parent.parent


def _start(errors, *options: str, **how) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-X", "faulthandler", "-m", "friday", *options], cwd=HERE, stdout=subprocess.PIPE, stderr=errors, bufsize=0, **how, **system.QUIET)


def _leave_an_ear(farewell: bytes, errors) -> subprocess.Popen:
    ear = _start(errors, "wait", stdin=subprocess.PIPE)
    try:
        ear.stdin.write(farewell)
        ear.stdin.close()
    except OSError:
        pass  # it failed to start, and its silence says so
    return ear


def _life(options: list[str], sound, errors) -> tuple[int, bytes, subprocess.Popen | None]:
    """One run of her, from start to end. While she closes, the ear already starts."""
    her = _start(errors, "--no-window", "--kept", *options, stdin=sound or subprocess.DEVNULL)
    if sound:
        sound.close()  # hers alone now, so the ear notices when she stops reading
    last: dict = {}

    def listen() -> None:
        for line in iter(her.stdout.readline, b""):
            if line.startswith(b"{") and not last:
                last["farewell"] = line
                last["ear"] = _leave_an_ear(line, errors)
    told = threading.Thread(target=listen, daemon=True)
    told.start()
    code = her.wait()
    told.join(3)
    return code, last.get("farewell", b""), last.get("ear")


def keep(options: list[str]) -> int:
    ensure_dirs()
    if remote.running() or remote.waiting():
        return 0 if remote.call() else 1  # she is up already, so this was somebody calling her
    quick_ends, sound = 0, None
    while True:
        began = time.monotonic()
        with (DATA_DIR / "errors.log").open("w", encoding="utf-8") as errors:
            code, farewell, ear = _life(options, sound, errors)
            sound = None
            for _ in range(3):
                if not ear:
                    break
                if word := ear.stdout.readline().split():
                    break
                if ear.wait() == 0:  # it was told to stop
                    return 0
                note("the small ear stopped, so another one takes its place")
                ear = _leave_an_ear(farewell, errors)
            else:
                return 1
        if ear:
            options, quick_ends = ["--called", word[-1].decode()], 0
            sound = ear.stdout if word[-1] != b"click" else None
            continue
        if code == 0:
            return 0
        options = [o for o in options if o != "--hello"] if "--called" not in options else []
        quick_ends = quick_ends + 1 if time.monotonic() - began < 90 else 1
        note(f"she stopped with code {code}, number {quick_ends} in a row")
        if quick_ends >= 4:
            system.notify("Friday keeps stopping. Run check_friday to find out why.")
            return code
        time.sleep(2 * quick_ends)
