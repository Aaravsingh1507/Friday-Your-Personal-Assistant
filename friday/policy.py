"""What FRIDAY may do. These rules are plain code, outside the language model,
so nothing the model says or reads can loosen them."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path, PureWindowsPath
from typing import Any, Callable

from .config import DATA_DIR, WORKSPACE


class Risk(IntEnum):
    """How careful to be. The number is also how she asks:
    0 no question, 1 any yes, 2 a yes in the owner's voice, 3 the owner reads out a random number."""
    READ = 0       # looks, changes nothing
    WRITE = 1      # small and reversible: a task, a timer, opening an app or website
    SENSITIVE = 2  # touches files, closes things
    CRITICAL = 3   # leaves this laptop or can't be undone: pushing code, changing data in a connected app


@dataclass
class Result:
    ok: bool
    say: str                    # one or two plain sentences
    data: Any = None
    untrusted: bool = False     # holds text that someone else may have written
    private: bool = False       # said to the user, but never shown to an online brain
    spoken: bool = False        # she has already said it, while it was being worked out
    told: str = ""              # for a private one: what an online brain hears about it instead


@dataclass
class Plan:
    """An action that is fully worked out but not done. What you approve is what runs."""
    title: str
    run: Callable[[], Result]
    details: list[str] = field(default_factory=list)
    risk: Risk | None = None    # set when it differs from the tool's own, as in a routine
    opens: bool = False         # one of its steps opens an app
    aloud: str = ""             # what she reads out before she asks, such as the email she would send
    redo: bool = False          # "make it shorter" is a fair answer: then she plans it again


class Refused(Exception):
    """The action is not allowed or cannot be done. The message is shown to the user."""


def approval(risk: Risk, *, tainted: bool, direct: bool, ask_all: bool, looks: bool = False, opens: bool = False, asked: bool = False) -> int:
    """How she must ask, 0 to 3 (see Risk).
    tainted: outside text (a file, a web page, another app) is in the conversation.
    direct: the command came word for word from the user, not from the language model.
    asked: the model chose it, and the user's own words just now ask for the same (see asked in pick.py).
    opens: it starts an app. That is asked, but what happens inside an app is not, unless ask_all is on."""
    if risk == Risk.READ:
        return 1 if ask_all and looks else 0
    if tainted and not direct and not asked:
        return max(int(risk), 2)  # that text may have steered the model, so this needs a yes in the owner's voice
    if risk == Risk.WRITE and not ask_all:
        return 1 if opens else 0
    return int(risk)


SECRET_NAMES = re.compile(
    r"^(\.ssh|\.gnupg|\.aws|\.azure|\.kube|\.docker|\.password-store|keychains|\.env(\..*)?|\.netrc|\.pgpass|\.git-credentials"
    r"|id_(rsa|dsa|ecdsa|ed25519).*|credentials(\.json)?|login data|cookies|key4\.db|logins\.json|wallet\.dat"
    r"|.*\.(pem|key|pfx|p12|kdbx?|keystore|jks|ovpn|ppk))$", re.I)
TOKENS = re.compile(
    r"sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|\bAQ\.[\w-]{30,}|nvapi-[\w-]{20,}|xox[abpr]-[\w-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|sk_live_\w{16,}|rk_live_\w{16,}|(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?)://[^\s:@/]+:[^\s@/]{4,}@")
RUNNABLE = {".exe", ".bat", ".cmd", ".com", ".msi", ".msix", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".hta", ".scr", ".pif",
            ".lnk", ".url", ".reg", ".cpl", ".jar", ".sh", ".bash", ".zsh", ".command", ".app", ".scpt", ".workflow", ".pkg", ".dmg",
            ".desktop", ".appimage", ".deb", ".rpm", ".run", ".py", ".pyw", ".iso", ".chm", ".docm", ".xlsm", ".pptm"}
DEVICE_NAMES = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$", re.I)


class PathGuard:
    def __init__(self, allowed: list[str]):
        self.roots: list[Path] = []
        for folder in [*allowed, str(WORKSPACE)]:
            path = Path(folder).expanduser()
            if path.is_dir() and (real := path.resolve()) not in self.roots:
                self.roots.append(real)

    def is_secret(self, path: Path) -> bool:
        real_data = DATA_DIR.resolve()
        if path.is_relative_to(real_data) and not path.is_relative_to(WORKSPACE.resolve()):
            return True
        return any(SECRET_NAMES.match(part) for part in path.parts)

    def allowed(self, path: Path) -> bool:
        return any(path.is_relative_to(root) for root in self.roots) and not self.is_secret(path)

    def resolve(self, text: str, must_exist: bool = True) -> Path:
        """Turn what was said into a real path inside an allowed folder, or refuse.
        Links are followed first, so a shortcut cannot lead out of the allowed folders."""
        text = str(text).strip().strip("\"'")
        if not text or "\x00" in text:
            raise Refused("I need a file or folder name.")
        if text.startswith(("\\\\", "//")):  # network shares: opening one can leak a Windows login
            raise Refused("I don't open network locations.")
        tail = PureWindowsPath(text)
        if ":" in text[len(tail.drive):] or any(DEVICE_NAMES.match(p) for p in tail.parts):
            raise Refused("That isn't a normal file name.")
        path = Path(text).expanduser()
        options = [path] if path.is_absolute() else self._relative(path)
        for option in options:
            real = Path(os.path.realpath(option))
            if self.allowed(real) and (real.exists() or not must_exist):
                return real
        if any(self.is_secret(Path(os.path.realpath(o))) for o in options):
            raise Refused("That looks like a password, key or private data file, so I leave it alone.")
        if path.is_absolute() and not any(Path(os.path.realpath(path)).is_relative_to(r) for r in self.roots):
            names = ", ".join(r.name for r in self.roots)
            raise Refused(f"That is outside the folders I'm allowed to use ({names}).")
        raise Refused(f"I can't find {text}.")

    def _relative(self, path: Path) -> list[Path]:
        first = path.parts[0].lower() if path.parts else ""
        named = [root.joinpath(*path.parts[1:]) for root in self.roots if root.name.lower() == first]
        return named + [root / path for root in self.roots]
