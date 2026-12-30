"""Everything that depends on Windows, macOS or Linux. Programs are always started
from a fixed argument list, never through a shell, and user text is passed on
standard input or as a separate argument, never built into a script."""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import webbrowser
from difflib import get_close_matches
from pathlib import Path

from .policy import Refused

OS = platform.system()  # "Windows", "Darwin" or "Linux"
QUIET = {"creationflags": 0x08000000} if OS == "Windows" else {}  # no console window


def run(args: list[str], text: str | None = None, timeout: float = 15, env: dict | None = None) -> str:
    done = subprocess.run(args, input=text, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env={**os.environ, **(env or {})}, **QUIET)
    if done.returncode:
        raise Refused(f"{Path(args[0]).stem} reported a problem: {(done.stderr or done.stdout).strip()[:200] or done.returncode}")
    return done.stdout


def start(args: list[str]) -> None:
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=OS != "Windows", **QUIET)


def powershell(script: str, text: str | None = None, env: dict | None = None, timeout: float = 30) -> str:
    return run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], text, timeout, env)


# Apps
_apps: dict[str, str] | None = None
APP_ALIASES = {"vs code": "visual studio code", "vscode": "visual studio code", "code": "visual studio code", "chrome": "google chrome",
               "edge": "microsoft edge", "word": "microsoft word", "excel": "microsoft excel", "powerpoint": "microsoft powerpoint",
               "antigravity": "antigravity ide", "chat gpt": "chatgpt", "file manager": "file explorer", "files": "file explorer", "explorer": "file explorer"}


def nice(app: str) -> str:
    """An app's name the way people say it."""
    said = {"antigravity ide": "Antigravity", "visual studio code": "VS Code", "whatsapp": "WhatsApp", "youtube": "YouTube", "github desktop": "GitHub Desktop",
            "google chrome": "Chrome", "microsoft edge": "Edge", "chatgpt": "ChatGPT", "vlc media player": "VLC"}
    return said.get(app, app.title())


def installed_apps(refresh: bool = False) -> dict[str, str]:
    """App name (lower case) to the thing that launches it."""
    global _apps
    if _apps is not None and not refresh:
        return _apps
    apps: dict[str, str] = {}
    if OS == "Windows":
        out = powershell("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress")
        found = json.loads(out or "[]")
        for app in found if isinstance(found, list) else [found]:
            apps[app["Name"].lower()] = app["AppID"]
    elif OS == "Darwin":
        for folder in ("/Applications", "/System/Applications", "/System/Applications/Utilities", str(Path.home() / "Applications")):
            for app in Path(folder).glob("*.app"):
                apps[app.stem.lower()] = str(app)
    else:
        folders = [Path.home() / ".local/share"] + [Path(p) for p in os.environ.get(
            "XDG_DATA_DIRS", "/usr/local/share:/usr/share:/var/lib/flatpak/exports/share:/var/lib/snapd/desktop").split(":")]
        for folder in folders:
            for entry in (folder / "applications").glob("*.desktop"):
                name = hidden = None
                for line in entry.read_text("utf-8", "replace").splitlines():
                    if line.startswith("[") and line != "[Desktop Entry]" and name:
                        break
                    if line.startswith("Name=") and not name:
                        name = line[5:].strip()
                    hidden = hidden or line.strip() == "NoDisplay=true"
                if name and not hidden:
                    apps.setdefault(name.lower(), entry.stem)
    _apps = apps
    return apps


def find_app(name: str) -> tuple[str, str]:
    want = name.lower().strip()
    want = want.removesuffix(" app").removeprefix("the ")
    apps = installed_apps()
    for attempt in (want, APP_ALIASES.get(want, "")):
        if attempt in apps:
            return attempt, apps[attempt]
    want = APP_ALIASES.get(want, want)
    partial = [a for a in apps if len(want) > 2 and want in a]
    if partial:
        best = min(partial, key=len)
        return best, apps[best]
    close = get_close_matches(want, apps, n=1, cutoff=0.7)  # "sparify" is Spotify; she asks before opening it anyway
    if close:
        return close[0], apps[close[0]]
    raise Refused(f"I can't find an app called {name}.")


def open_app(target: str) -> None:
    if OS == "Windows":
        start(["explorer.exe", f"shell:AppsFolder\\{target}"])
    elif OS == "Darwin":
        start(["open", target])
    else:
        start([shutil.which("gtk-launch") or "gtk-launch", target])


def open_path(path: Path) -> None:
    """Open a file or folder in its usual app. Callers have already refused programs and scripts."""
    if OS == "Windows":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif OS == "Darwin":
        start(["open", str(path)])
    else:
        start(["xdg-open", str(path)])


def open_url(url: str) -> None:
    webbrowser.open(url)


def open_link(link: str) -> None:
    """Hand a link such as claude:// or mailto: to the app registered for it."""
    if OS == "Windows":
        os.startfile(link)  # type: ignore[attr-defined]
    else:
        start(["open" if OS == "Darwin" else "xdg-open", link])


# "Open this file in that app"
SHELLS = re.compile(r"\b(cmd|command prompt|powershell|pwsh|terminal|iterm2?|bash|zsh|git bash|wsl|ubuntu|console|konsole|alacritty|kitty|ghostty|wezterm|warp"
                    r"|python|idle|node|wscript|script editor|automator|run|registry editor|regedit|task scheduler)\b", re.I)
# Programs that turn typed text into commands, by their own name.
CONSOLES = re.compile(r"py|pyw|pythonw?[\d.]*|ipython\d*|windows ?terminal\w*|openconsole|conhost|mintty|k?putty|conemu\w*|cmder|hyper|tabby|mobaxterm\w*|xterm|u?rxvt|terminator|tilix|foot|ssh|mmc", re.I)
# A title only counts when it plainly names a terminal, or is the Run box. "Python tutorial" or "How to run" is just a page.
CONSOLE_TITLES = re.compile(r"^\W*run\W*$|\b(?:cmd|command prompt|powershell|pwsh|terminal|bash|zsh|wsl|mingw(?:32|64)|msys2?)\b", re.I)
CONSOLE_WINDOWS = ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "mintty", "PuTTY")  # Windows' own label for a terminal window, whatever runs in it
EDITORS = re.compile(r"antigravity|visual studio|vs ?code|vscodium|cursor|windsurf|zed|sublime|notepad|textedit|intellij|pycharm|webstorm|clion|goland|rider|android studio|xcode|atom|kate|gedit|nova|claude", re.I)
WINDOWS_TARGET = r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$s = New-Object -ComObject WScript.Shell
$dirs = "$env:ProgramData\Microsoft\Windows\Start Menu\Programs", "$env:APPDATA\Microsoft\Windows\Start Menu\Programs"
Get-ChildItem $dirs -Recurse -Filter *.lnk -ErrorAction SilentlyContinue | ForEach-Object {
  $t = $s.CreateShortcut($_.FullName).TargetPath; if ($t -like '*.exe') { [pscustomobject]@{n=$_.BaseName;t=$t} } } | ConvertTo-Json -Compress
"""
_programs: dict[str, str] | None = None


def windows_program(app: str) -> str:
    """The .exe behind a Start menu entry, so a file can be passed to it."""
    global _programs
    if _programs is None:
        found = json.loads(powershell(WINDOWS_TARGET) or "[]")
        _programs = {x["n"].lower(): x["t"] for x in (found if isinstance(found, list) else [found])}
    name = app if app in _programs else next(iter(get_close_matches(app, _programs, n=1, cutoff=0.8)), "")
    if not name or not Path(_programs[name]).is_file():
        raise Refused(f"I can open {nice(app)}, but I can't find a way to pass it a file.")
    return _programs[name]


def open_with(app: str, target: str, path: Path) -> None:
    if OS == "Windows":
        start([windows_program(app), str(path)])
    elif OS == "Darwin":
        start(["open", "-a", target, str(path)])
    else:
        start([shutil.which("gtk-launch") or "gtk-launch", target, str(path)])


# Small controls
WINDOWS_KEYS = {"play": 0xB3, "next": 0xB0, "previous": 0xB1}


def _tap(*codes: int) -> None:
    import ctypes

    for code in codes:
        ctypes.windll.user32.keybd_event(code, 0, 0, 0)  # type: ignore[attr-defined]
    for code in reversed(codes):
        ctypes.windll.user32.keybd_event(code, 0, 2, 0)  # type: ignore[attr-defined]


def media(action: str) -> None:
    """Play or pause, next, previous, for whatever is playing."""
    if OS == "Windows":
        _tap(WINDOWS_KEYS[action])
    elif OS == "Darwin":
        verb = {"play": "playpause", "next": "next track", "previous": "previous track"}[action]
        for app in ("Spotify", "Music"):
            if run(["osascript", "-e", f'application "{app}" is running']).strip() == "true":
                run(["osascript", "-e", f'tell application "{app}" to {verb}'])
                return
        raise Refused("Neither Spotify nor Music is open.")
    elif shutil.which("playerctl"):
        run(["playerctl", {"play": "play-pause"}.get(action, action)])
    else:
        raise Refused("I need playerctl for that. Install it with your package manager.")


def lock_screen() -> None:
    if OS == "Windows":
        import ctypes

        ctypes.windll.user32.LockWorkStation()  # type: ignore[attr-defined]
    elif OS == "Darwin":
        run(["pmset", "displaysleepnow"])  # locks when "require password" is on in System Settings
    else:
        run(["loginctl", "lock-session"])


def volume(action: str) -> None:
    if OS == "Windows":
        for _ in range(1 if action == "mute" else 5):  # 5 presses = 10%
            _tap({"mute": 0xAD, "down": 0xAE, "up": 0xAF}[action])
    elif OS == "Darwin":
        run(["osascript", "-e", {
            "mute": "set volume output muted not (output muted of (get volume settings))",
            "up": "set volume output volume ((output volume of (get volume settings)) + 10)",
            "down": "set volume output volume ((output volume of (get volume settings)) - 10)"}[action]])
    elif shutil.which("wpctl"):
        run(["wpctl", *{"mute": ["set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"],
                        "up": ["set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "10%+"],
                        "down": ["set-volume", "@DEFAULT_AUDIO_SINK@", "10%-"]}[action]])
    else:
        run(["pactl", *{"mute": ["set-sink-mute", "@DEFAULT_SINK@", "toggle"],
                        "up": ["set-sink-volume", "@DEFAULT_SINK@", "+10%"],
                        "down": ["set-sink-volume", "@DEFAULT_SINK@", "-10%"]}[action]])


def active_window() -> str:
    """The program you are working in, then its title where the system gives one. An empty string if it won't tell."""
    try:
        if OS == "Windows":
            import ctypes
            from ctypes import wintypes

            import psutil

            user = ctypes.windll.user32  # type: ignore[attr-defined]
            handle, pid, title, label = user.GetForegroundWindow(), wintypes.DWORD(), ctypes.create_unicode_buffer(300), ctypes.create_unicode_buffer(100)
            user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
            user.GetWindowTextW(handle, title, 300)
            user.GetClassNameW(handle, label, 100)
            return f"{'terminal.exe' if label.value in CONSOLE_WINDOWS else psutil.Process(pid.value).name()} {title.value}"
        if OS == "Darwin":
            return run(["osascript", "-e", 'tell application "System Events" to get name of first process whose frontmost is true']).strip()
        if shutil.which("xdotool"):
            return run(["xdotool", "getactivewindow", "getwindowclassname", "getwindowname"]).strip()
    except Exception:
        pass
    return ""


def idle_seconds() -> float:
    """Since your last key press or mouse move. 0 where the system doesn't tell."""
    if OS != "Windows":
        return 0.0
    import ctypes

    last = (ctypes.c_uint32 * 2)(8, 0)
    kernel = ctypes.WinDLL("kernel32")
    kernel.GetTickCount.restype = ctypes.c_uint32
    return (kernel.GetTickCount() - last[1]) % 2**32 / 1000 if ctypes.WinDLL("user32").GetLastInputInfo(ctypes.byref(last)) else 0.0


def _in_a_call() -> bool:
    """Does another program that is running use the microphone? Windows keeps this list for its privacy settings."""
    import winreg

    import psutil

    place = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
    running = {(p.info["name"] or "").lower() for p in psutil.process_iter(["name"])}
    for part in (place, place + r"\NonPackaged"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, part) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    name = winreg.EnumKey(key, i)
                    with winreg.OpenKey(key, name) as app:
                        try:
                            using = winreg.QueryValueEx(app, "LastUsedTimeStart")[0] and not winreg.QueryValueEx(app, "LastUsedTimeStop")[0]
                        except OSError:
                            continue
                    program = name.split("#")[-1].lower()
                    if using and not program.startswith("python") and (part == place or program in running):  # python is FRIDAY herself
                        return True
        except OSError:
            continue
    return False


def do_not_disturb() -> bool:
    """Is the screen locked or all taken by one program, or are you in a call?"""
    if OS != "Windows":
        return False
    import ctypes

    state = ctypes.c_int(5)
    try:
        ctypes.WinDLL("shell32").SHQueryUserNotificationState(ctypes.byref(state))
    except OSError:
        pass
    return state.value not in (5, 7) or _in_a_call()  # 5: notices are welcome, 7: a Store app is open


SHORTCUTS = {"save": "mod+s", "copy": "mod+c", "paste": "mod+v", "cut": "mod+x", "undo": "mod+z", "redo": "mod+shift+z" if OS == "Darwin" else "mod+y",
             "select all": "mod+a", "find": "mod+f", "new tab": "mod+t", "close tab": "mod+w", "reopen tab": "mod+shift+t", "refresh": "mod+r",
             "next tab": "ctrl+tab", "previous tab": "ctrl+shift+tab", "go back": "cmd+[" if OS == "Darwin" else "alt+left", "switch window": "cmd+tab" if OS == "Darwin" else "alt+tab",
             "scroll down": "page_down", "scroll up": "page_up", "escape": "esc"}


def _keyboard():
    try:
        from pynput.keyboard import Controller, Key

        return Controller(), Key
    except Exception as exc:
        raise Refused("I can't use the keyboard on this system.") from exc


def _where() -> str:
    """Refuse to type where text would become a command, or where we can't tell."""
    window = active_window()
    if not window:
        raise Refused("I can't see which window is in front, so I won't type.")
    program, title = (re.split(r"(?<=\.exe) |\n", window, maxsplit=1, flags=re.I) + [""])[:2]  # Windows gives "chrome.exe Title", Linux two lines
    program = re.sub(r"\.exe$", "", program, flags=re.I).replace("_", " ").strip()
    if SHELLS.search(program) or CONSOLES.fullmatch(program) or CONSOLE_TITLES.search(title):
        raise Refused("A terminal is in front. I never type into those.")
    return window


def type_text(text: str) -> None:
    _where()
    board, _ = _keyboard()
    board.type(text)


def shortcut(name: str) -> None:
    _where()
    board, Key = _keyboard()
    keys = [Key.cmd if k in ("cmd", "mod") and OS == "Darwin" else Key.ctrl if k in ("ctrl", "mod") else getattr(Key, k, k) for k in SHORTCUTS[name].split("+")]
    for key in keys:
        board.press(key)
    for key in reversed(keys):
        board.release(key)


def clipboard() -> str:
    if OS == "Windows":
        return powershell("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw")
    for args in (["pbpaste"], ["wl-paste", "-n"], ["xclip", "-selection", "clipboard", "-o"], ["xsel", "-b"]):
        if shutil.which(args[0]):
            return run(args)
    raise Refused("I can't read the clipboard on this system.")


def screenshot(path: Path) -> None:
    import mss
    import mss.tools

    with mss.mss() as screen:
        shot = screen.grab(screen.monitors[0])
        mss.tools.to_png(shot.rgb, shot.size, output=str(path))


TOAST = """
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $xml.GetElementsByTagName('text')
$t.Item(0).AppendChild($xml.CreateTextNode('FRIDAY')) | Out-Null
$t.Item(1).AppendChild($xml.CreateTextNode($env:FRIDAY_TEXT)) | Out-Null
$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def notify(text: str) -> None:
    """Desktop notification. Never raises: the reminder is also spoken and shown in the window."""
    try:
        if OS == "Windows":
            powershell(TOAST, env={"FRIDAY_TEXT": text})
        elif OS == "Darwin":
            run(["osascript", "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "FRIDAY"', "-e", "end run", text])
        elif shutil.which("notify-send"):
            run(["notify-send", "--app-name=FRIDAY", "--", "FRIDAY", text])
    except Exception as exc:
        print(f"Notification not shown: {exc}", file=sys.stderr)
