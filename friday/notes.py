"""A small diary of technical events, so a problem can be found later: friday.log in her folder.
It holds times, errors and device names. Never what you said, her answers or your keys."""
from __future__ import annotations

import threading
import time

from .config import DATA_DIR

LOG = DATA_DIR / "friday.log"
_lock = threading.Lock()


def note(text: str) -> None:
    try:
        with _lock:
            if LOG.exists() and LOG.stat().st_size > 400_000:
                LOG.replace(LOG.with_suffix(".old.log"))
            with LOG.open("a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {' '.join(text.split())}\n")
    except OSError:
        pass
