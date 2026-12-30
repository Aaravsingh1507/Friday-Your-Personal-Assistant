"""Keeps her running in the background, without a window of its own. If she ever crashes, she is started again."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from . import remote, system
from .config import DATA_DIR, ensure_dirs
from .notes import note

HERE = Path(__file__).resolve().parent.parent


def keep(options: list[str]) -> int:
    ensure_dirs()
    if remote.running():
        return 0 if remote.tell("call") else 1  # she is up already, so this was somebody calling her
    quick_ends = 0
    while True:
        began = time.monotonic()
        with (DATA_DIR / "errors.log").open("w", encoding="utf-8") as errors:
            code = subprocess.Popen([sys.executable, "-X", "faulthandler", "-m", "friday", "--no-window", *options], cwd=HERE,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors, **system.QUIET).wait()
        if code == 0:
            return 0
        options = [o for o in options if o != "--hello"]
        quick_ends = quick_ends + 1 if time.monotonic() - began < 90 else 1
        note(f"she stopped with code {code}, number {quick_ends} in a row")
        if quick_ends >= 4:
            system.notify("Friday keeps stopping. Run check_friday to find out why.")
            return code
        time.sleep(2 * quick_ends)
