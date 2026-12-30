"""Starts FRIDAY when you log in, using each system's own per-user method, and makes a shortcut on your desktop."""
from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path

from .system import OS, QUIET

HERE = Path(__file__).resolve().parent.parent
RUN = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"


def command() -> list[str]:
    python = Path(sys.executable)
    if OS == "Windows" and python.with_name("pythonw.exe").exists():
        python = python.with_name("pythonw.exe")  # no console window
    return [str(python), str(HERE / "friday_background.pyw")]


def place() -> Path:
    if OS == "Darwin":
        return Path.home() / "Library/LaunchAgents/local.friday.assistant.plist"
    return Path.home() / ".config/autostart/friday.desktop"


def _reg(*args: str) -> int:
    return subprocess.run(["reg.exe", *args], stdin=subprocess.DEVNULL, capture_output=True, **QUIET).returncode


def switch(on: bool) -> str:
    if OS == "Windows":
        old = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/FRIDAY.vbs"
        old.unlink(missing_ok=True)  # how the version before this one did it
        if on:
            done = _reg("add", RUN, "/v", "FRIDAY", "/t", "REG_SZ", "/d", " ".join(f'"{c}"' for c in command()), "/f")
            return "Friday will start when you log in." if done == 0 else "Windows didn't let me set that. Run setup.bat again."
        _reg("delete", RUN, "/v", "FRIDAY", "/f")
        return "Friday won't start by herself any more."
    file = place()
    if not on:
        file.unlink(missing_ok=True)
        return "Friday won't start by herself any more."
    file.parent.mkdir(parents=True, exist_ok=True)
    if OS == "Darwin":
        file.write_bytes(plistlib.dumps({"Label": "local.friday.assistant", "ProgramArguments": command(), "WorkingDirectory": str(HERE), "RunAtLoad": True}))
    else:
        file.write_text(entry(), encoding="utf-8")
    return "Friday will start when you log in."


def entry() -> str:
    return "[Desktop Entry]\nType=Application\nName=FRIDAY\nComment=Call Friday\nPath={}\nExec={}\nTerminal=false\n".format(HERE, " ".join(f'"{c}"' for c in command()))


SHORTCUT = """
$place = [Environment]::GetFolderPath('Desktop')
$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $place 'FRIDAY.lnk'))
$s.TargetPath = $env:FRIDAY_PROGRAM
$s.Arguments = '"' + $env:FRIDAY_SCRIPT + '"'
$s.WorkingDirectory = $env:FRIDAY_FOLDER
$s.IconLocation = $env:FRIDAY_ICON
$s.Description = 'Call Friday'
$s.Save()
"""


def shortcut() -> bool:
    """A FRIDAY icon on the desktop, for the days you have told her to quit."""
    program, script = command()
    try:
        if OS == "Windows":
            env = {**os.environ, "FRIDAY_PROGRAM": program, "FRIDAY_SCRIPT": script, "FRIDAY_FOLDER": str(HERE), "FRIDAY_ICON": str(HERE / "friday" / "friday.ico")}
            return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", SHORTCUT], env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=40, **QUIET).returncode == 0
        desktop = Path.home() / "Desktop"
        if not desktop.is_dir():
            return False
        if OS == "Darwin":
            file = desktop / "FRIDAY.command"
            file.write_text(f'#!/bin/sh\nnohup "{program}" "{script}" >/dev/null 2>&1 &\n', encoding="utf-8")
        else:
            file = desktop / "FRIDAY.desktop"
            file.write_text(entry(), encoding="utf-8")
        file.chmod(0o755)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False
