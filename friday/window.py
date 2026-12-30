"""Her window: opened when you call her, put away when she sleeps.

It is a page from this laptop shown by Edge, Chrome or Brave without tabs or an address bar. On
Windows it is hidden rather than closed, so the next time it is there at once."""
from __future__ import annotations

import os
import shutil
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import system
from .notes import note

TITLE = "FRIDAY"


def browser() -> Path | None:
    spots = {
        "Windows": [Path(os.environ.get(v, "")) / p for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA") for p in (
            "Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe", "BraveSoftware/Brave-Browser/Application/brave.exe")],
        "Darwin": [Path(f"/Applications/{n}.app/Contents/MacOS/{n}") for n in ("Google Chrome", "Microsoft Edge", "Brave Browser")],
    }.get(system.OS) or [Path(p) for n in ("google-chrome", "chromium", "microsoft-edge", "brave-browser", "chromium-browser") if (p := shutil.which(n))]
    return next((p for p in spots if p.is_file()), None)


def _handles() -> list[int]:
    """Her windows, found by their exact title and by belonging to a browser."""
    import ctypes
    from ctypes import wintypes

    user, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(hwnd, _):
        title, kind = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
        user.GetWindowTextW(hwnd, title, 64)
        if title.value == TITLE:
            user.GetClassNameW(hwnd, kind, 64)
            if kind.value.startswith("Chrome_WidgetWin"):
                found.append(hwnd)
        return True
    user.EnumWindows(look, 0)
    return found


def _to_front(hwnd: int) -> None:
    """Windows doesn't let a background program take the front by asking, but it may place its window on top."""
    import ctypes

    user = ctypes.windll.user32
    user.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, *[ctypes.c_int] * 4, ctypes.c_uint]
    keep = 0x0001 | 0x0002 | 0x0040  # same size, same place, show
    user.ShowWindow(hwnd, 9 if user.IsIconic(hwnd) else 5)
    user.SetWindowPos(hwnd, -1, 0, 0, 0, 0, keep)  # above everything
    user.SetWindowPos(hwnd, -2, 0, 0, 0, 0, keep)  # and then an ordinary window again
    user.SetForegroundWindow(hwnd)


class Window:
    def __init__(self, link: str, profile: Path):
        self.link, self.profile = link, profile
        self.watched = lambda: False   # is the page open and connected
        self.wanted = 0                # goes up with every show or hide, so an old one can't undo a newer one
        self.opened = 0.0
        self.lock = threading.Lock()

    def show(self) -> None:
        self.wanted += 1
        threading.Thread(target=self._show, args=(self.wanted,), daemon=True).start()

    def hide(self) -> None:
        self.wanted += 1
        threading.Thread(target=self._hide, daemon=True).start()

    def close(self) -> None:
        """For good, when she shuts down. The page closes itself too, but a window that hangs would stay."""
        self.wanted += 1
        if sys.platform != "win32":
            return
        try:
            import ctypes

            for hwnd in _handles():
                ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)  # the same as pressing X
        except Exception as exc:
            note(f"window: {type(exc).__name__}: {exc}")

    def _show(self, turn: int) -> None:
        try:
            with self.lock:
                if turn != self.wanted:
                    return
                if sys.platform == "win32" and self.watched() and (found := _handles()):
                    return _to_front(found[0])
                if self.watched() or time.monotonic() - self.opened < 6:  # there already, or on its way
                    return
                self.opened = time.monotonic()
                began = time.monotonic()
                self._open()
                while not self.watched() and time.monotonic() - began < 12:
                    time.sleep(0.05)
                note(f"window {'ready' if self.watched() else 'did not appear'} after {time.monotonic() - began:.1f} s")
                if sys.platform == "win32" and turn == self.wanted:
                    for hwnd in _handles()[:1]:
                        _to_front(hwnd)
        except Exception as exc:
            note(f"window: {type(exc).__name__}: {exc}")

    EXTRAS = ("component_crx_cache", "extensions_crx_cache", "ProvenanceData", "Edge Wallet", "Edge Shopping", "Edge Entity Extraction", "Subresource Filter")

    def _tidy(self) -> None:
        """The browser had fetched 400 MB of its own extras into her folder: a wallet, shopping, tools for pictures. Her one page uses none of them."""
        for name in self.EXTRAS:
            shutil.rmtree(self.profile / name, ignore_errors=True)

    def _open(self) -> None:
        if program := browser():
            self._tidy()
            system.start([str(program), f"--app={self.link}", f"--user-data-dir={self.profile}", "--window-size=1180,760", "--no-first-run",
                          "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-component-update", "--disable-background-networking", "--disk-cache-size=20000000", "--hide-crash-restore-bubble",
                          "--disable-background-timer-throttling", "--disable-features=CalculateNativeWinOcclusion"])
        else:
            webbrowser.open(self.link)

    def _hide(self) -> None:
        """Only Windows can hide a browser window. Elsewhere the page closes itself when she sleeps."""
        if sys.platform != "win32":
            return
        try:
            import ctypes

            with self.lock:
                for hwnd in _handles():
                    ctypes.windll.user32.ShowWindow(hwnd, 0)
        except Exception as exc:
            note(f"window: {type(exc).__name__}: {exc}")
