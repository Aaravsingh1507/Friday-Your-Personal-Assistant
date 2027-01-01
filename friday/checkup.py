"""python -m friday check: tries every part for real, says what is wrong and how to fix it, and keeps a report
without any keys or personal words in it."""
from __future__ import annotations

import asyncio
import platform
import queue
import re
import socket
import sys
import time

import numpy as np

from . import netguard
from .config import DATA_DIR

REPORT = DATA_DIR / "check.txt"


def checkup(settings, listen: bool = True) -> int:
    from . import mic, models, system
    from .brains import KEYS, Brains
    from .crypto import VaultError
    from .events import Calendar
    from .policy import Refused
    from .post import Post
    from .store import Store

    lines, fixes, good = [f"FRIDAY check, {time.strftime('%d %B %Y %H:%M')}, {platform.system()} {platform.release()}, Python {sys.version.split()[0]}"], [], True

    def line(ok: bool | None, name: str, text: str, fix: str = "") -> None:
        nonlocal good
        good = good and ok is not False
        lines.append(f"{'OK      ' if ok else 'NOTE    ' if ok is None else 'PROBLEM '} {name}: {text}")
        print(lines[-1], flush=True)
        if fix:
            fixes.append(fix)

    # Hearing
    ears = None
    for name in models.links(settings.voice, settings.speech_model):
        try:
            models.verify(name)
        except Exception as exc:
            line(False, "Speech file", str(exc), "Run setup again with the internet on, to download the missing speech file.")
    try:
        from .ears import Ears, Gain, called as her_name

        ears = Ears(settings.speech_model)
        line(True, "Hearing", f"loaded, {settings.speech_model}")
        if settings.speech_model == "hindi":
            if ears.load_hindi():
                line(True, "Hindi", "its model loads")
            else:
                line(False, "Hindi", "its model didn't load", "Run setup again. Until then she understands English only.")
    except Exception as exc:
        line(False, "Hearing", str(exc), "Run setup again.")
    if told := mic.blocked():
        line(False, "Microphone permission", "blocked by Windows", told)
    try:
        import sounddevice as sd

        order = mic.choices(settings.microphone)
        line(bool(order), "Microphones", ", ".join(dict.fromkeys(mic.name_of(d) for d in order)) or "none found", "" if order else "Connect a microphone, or turn it on in Sound settings.")
        line(True, "Speakers", sd.query_devices(kind="output")["name"])
    except Exception as exc:
        order = []
        line(False, "Audio", str(exc), "Check that a microphone and speakers are connected and turned on.")
    if order and ears and listen:
        device = order[0]
        stream = None
        try:
            stream, frames = mic.open_stream(device)
        except Exception as exc:
            line(False, "Microphone", f"{mic.name_of(device)} can't be opened: {exc}")
        if stream:
            print(f"\n  Say \"Wake up Friday\" now, a few times, for eight seconds ({mic.name_of(device)}).", flush=True)
            raw_peak, level, sound, gain, quick = 0.0, 0.0, [], Gain(), False
            until, shown = time.monotonic() + 8, 0.0
            try:
                while time.monotonic() < until:
                    for f in frames.get(2):
                        raw_peak, level = max(raw_peak, float(np.abs(f).max())), max(level, float(np.sqrt(np.mean(f**2))))
                        f = gain(f)
                        sound.append(f)
                        quick = bool(ears.heard_wake_word(f)) or quick
                    if sys.stdout.isatty() and time.monotonic() - shown > 0.1 and sound:
                        shown = time.monotonic()
                        print("  " + "#" * min(50, int(float(np.sqrt(np.mean(sound[-1]**2))) * 500)) + " " * 20, end="\r", flush=True)
            except queue.Empty:
                line(False, "Microphone", "stopped sending sound")
            finally:
                stream.close()
            print(" " * 72, end="\r")
            if raw_peak <= mic.SILENT:
                other = mic.better(device, settings.microphone)
                line(False, "Microphone", f"{mic.name_of(device)} gives no sound at all" + (f", but {mic.name_of(other)} works, and she will use that one" if other is not None else ""), "" if other is not None else mic.advice(device))
            else:
                words = ears.transcribe(np.concatenate(sound))
                called = quick or bool(her_name(words))
                line(True, "Microphone", f"{mic.name_of(device)} works, loudest moment {level:.4f}" + (" (quiet, so she turns it up)" if level < 0.02 else ""))
                line(called, "Wake phrase", "heard" if called else f"not heard. {len(words.split())} words were understood", "" if called else "Speak a little closer to the laptop and turn up the microphone in Sound settings.")

    # Thinking
    try:
        store = Store(DATA_DIR)
    except VaultError as exc:
        line(False, "Your data", str(exc))
        store = None

    async def think() -> None:
        netguard.allow_online(settings.online)
        b = Brains(settings, {n: store.kept(f"{n}_key") for n in KEYS})
        b.connected = settings.online and await b.reachable()
        line(b.connected or None, "Internet", "connected" if b.connected else "she is set to stay offline" if not settings.online else "not connected")
        if not b.remote:
            line(None, "Online brain", "no key yet", "Add a free Groq key: run the keys command, or setup again.")
        for name, ok, text in await b.check():
            local = name == "Ollama"
            line(ok or (None if local and any(x[1] for x in answers) else False), "Offline brain" if local else name, text)
            answers.append((name, ok, text))
            if name == "Nvidia" and ok:
                line(None, "Nvidia's free trial", "Nvidia improves its AI with what you ask, so she keeps your files, mail, apps, lists and memories from it")
        if b.connected and (password := store.kept("gmail_password")):
            box = Post(store.kept("gmail_address"), password)
            try:
                await asyncio.to_thread(box.test)
                line(True, "Gmail", "she can read your inbox")
                await asyncio.to_thread(box.test_sending)
                line(True, "Sending mail", "ready, and nothing goes out without your OK")
            except Refused as exc:
                line(False, "Gmail", str(exc))
        if b.connected and (link := store.kept("calendar_link")):
            try:
                await asyncio.to_thread(Calendar.fetch, link)
                line(True, "Calendar", "she can read it")
            except Refused as exc:
                line(False, "Calendar", str(exc))
        if not any(ok for _, ok, _ in answers):
            fixes.append(str(b._sum_up(list(b.problems.values()))) if b.problems else "Add a Groq key, or install Ollama.")
    answers: list = []
    if store:
        print("\n  Asking each brain one short question.", flush=True)
        asyncio.run(think())
        store.close()

    # Safety and the rest
    try:
        socket.create_connection(("1.1.1.1", 443), 1).close()
        line(False, "Network gate", "a connection to an unknown address was possible")
    except netguard.OfflineError:
        line(True, "Network gate", "only her own services can be reached" if settings.online else "closed, fully offline")
    except OSError:
        line(False, "Network gate", "not active")
    try:
        line(True, "Apps", f"{len(system.installed_apps())} found")
    except Exception as exc:
        line(False, "Apps", str(exc))
    if fixes:
        lines += ["", "What to do:"] + [f"- {f}" for f in dict.fromkeys(fixes)]
        print("\n".join(lines[-len(dict.fromkeys(fixes)) - 2:]))
    try:
        recent = (DATA_DIR / "friday.log").read_text("utf-8", "replace").splitlines()[-60:]
    except OSError:
        recent = []
    errors = DATA_DIR / "errors.log"
    crash = errors.read_text("utf-8", "replace")[-3000:] if errors.exists() else ""
    home = re.escape(str(DATA_DIR.parent))
    text = "\n".join([*lines, "", "Recent events:", *recent, *(["", "Last crash:", crash] if crash.strip() else [])])
    REPORT.write_text(re.sub(home, "(home)", text), encoding="utf-8")
    print(f"\n{'Everything works.' if good else 'Something needs attention.'} The report is in {REPORT}. It holds no keys and none of your words.")
    return 0 if good else 1
