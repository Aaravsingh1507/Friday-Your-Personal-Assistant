"""Starts FRIDAY in the background. Your desktop shortcut and log-in both use this."""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.chdir(HERE)
sys.path.insert(0, str(HERE))
if sys.stdout is None:  # there is no console
    sys.stdout = sys.stderr = open(os.devnull, "w")

from friday.keeper import keep  # noqa: E402

sys.exit(keep(sys.argv[1:]))
