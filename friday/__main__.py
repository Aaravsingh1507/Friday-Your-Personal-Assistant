"""python -m friday            start FRIDAY in this terminal
python -m friday call       wake her and bring up her window
python -m friday stop       stop her
python -m friday check      try the microphone, the wake phrase and every brain, and say what is wrong
python -m friday keys       add or change the key for the online brain, and connect your Gmail
python -m friday autostart  start her when you log in (no-autostart turns it off)
python -m friday verify-log check that the activity log was not altered"""
from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import socket
import sys

from . import netguard, remote
from .config import DATA_DIR, load_settings


def main() -> int:
    parser = argparse.ArgumentParser(prog="friday", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", default="run", choices=["run", "call", "stop", "check", "doctor", "verify-log", "autostart", "no-autostart", "shortcut", "keys"])
    parser.add_argument("--no-voice", action="store_true", help="for testing: window only")
    parser.add_argument("--no-window", action="store_true", help="don't show her window until you call her")
    parser.add_argument("--hello", action="store_true", help="say hello once she is ready")
    options = parser.parse_args()

    if sys.stdout is None:  # started without a console, as at log-in on Windows
        sys.stdout = sys.stderr = open(os.devnull, "w")
    if options.command.endswith("autostart"):
        from .autostart import switch

        print(switch(options.command == "autostart"))
        return 0
    if options.command == "shortcut":
        from .autostart import shortcut

        return 0 if shortcut() else 1
    if options.command == "stop":
        ok = remote.stop()
        print("Friday isn't running now." if ok else "I couldn't stop her.")
        return 0 if ok else 1
    if options.command == "call":
        ok = remote.tell("call")
        print("Called her." if ok else "Friday isn't running.")
        return 0 if ok else 1
    netguard.install()  # before anything else gets a chance to open a connection
    try:
        settings = load_settings()
    except ValueError as exc:
        print(f"Problem in {DATA_DIR / 'settings.json'}: {exc}")
        return 1
    if options.command in ("check", "doctor"):
        from .checkup import checkup

        return checkup(settings)

    from .crypto import VaultError
    from .notes import note
    from .store import Store

    session = DATA_DIR / "session"
    if options.command == "run" and in_use(settings.port):
        if remote.tell("call"):
            print("Friday is already running, so I called her.")
            return 0
        print(f"Port {settings.port} is used by another program. Change \"port\" in {DATA_DIR / 'settings.json'}.")
        note(f"port {settings.port} is taken by another program")
        return 0
    try:
        store = Store(DATA_DIR)
    except VaultError as exc:
        print(exc)
        note(f"vault: {exc}")
        return 1
    if options.command == "keys":
        return keys(settings, store)
    if options.command == "verify-log":
        ok, text = store.verify_log()
        print(text)
        return 0 if ok else 2

    import uvicorn

    from .server import build
    from .window import Window

    token = secrets.token_urlsafe(32)
    session.unlink(missing_ok=True)
    with os.fdopen(os.open(session, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as fh:
        fh.write(token)
    window = Window(f"http://127.0.0.1:{settings.port}/#{token}", DATA_DIR / "window")
    server: uvicorn.Server

    def quit_() -> None:
        server.should_exit = True

    app = build(settings, store, token, voice_on=not options.no_voice, on_quit=quit_, window=window)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=settings.port, log_level="warning", access_log=False,
                                           server_header=False, ws_max_size=65536, timeout_graceful_shutdown=2))

    async def serve() -> None:
        async def ready() -> None:
            while not server.started:
                await asyncio.sleep(0.05)
            note("she is running")
            print("Friday is running. Say \"Wake up Friday\". Press Ctrl+C here to stop her.\n")
            if not options.no_window:
                window.show()
            if options.hello:
                await app.friday.first_hello(lambda: app.listener.state["state"] != "starting")
        opening = asyncio.ensure_future(ready())
        await server.serve()
        opening.cancel()

    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass
    finally:
        session.unlink(missing_ok=True)
        store.close()
        note("she was stopped")
    return 0


def in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def keys(settings, store) -> int:
    """Typed here, in your own terminal, and hidden while you type. Stored encrypted. Never spoken, shown or logged."""
    import re
    from getpass import getpass

    from .brains import KEYS, Brains, looks_real

    print("An online brain makes her fast and lets her look things up. Leave a line empty to skip it.")
    print("  Groq has a free plan and is the fastest: https://console.groq.com/keys")
    print("  Claude: https://platform.claude.com/settings/keys (needs API credit, which a Claude subscription doesn't include)")
    print("  Nothing shows while you type or paste. In a black Windows terminal, paste with a right-click, not Ctrl+V.\n")
    netguard.allow_online(settings.online)
    for name, start in (("groq", "gsk_"), ("claude", "sk-ant-")):
        label, old = KEYS[name][0], store.kept(f"{name}_key")
        for _ in range(4):
            value = getpass(f"  {label} key{' (already saved, Enter keeps it, a dash removes it)' if old and looks_real(name, old) else ''}: ")
            pasted = re.sub(r"[^\x21-\x7e]", "", value).strip("\"'")
            if pasted == "-":
                store.drop(f"{name}_key")
                print(f"  {label} key removed.")
                break
            if not pasted and "\x16" not in value:
                if old and looks_real(name, old):
                    pasted = old
                else:
                    if old:
                        store.drop(f"{name}_key")
                        print(f"  The {label} key saved before wasn't a real key, so I removed it.")
                    break
            if not looks_real(name, pasted):
                print(f"  That isn't a {label} key: they start with {start}. Copy the whole key and paste it with a right-click.")
                continue
            store.keep(f"{name}_key", pasted)
            print(f"  Saved. Trying it... ", end="", flush=True)
            ok, text = asyncio.run(Brains(settings, {name: pasted}).try_key())
            print(text)
            if ok:
                break
            if "accept the key" not in text:  # no credit or a limit: the key itself is fine
                break
            old = ""
    gmail(store)
    return 0


def gmail(store) -> None:
    """The address and an app password for reading Gmail. An app password works for this one thing and can be taken back at any time."""
    import re
    from getpass import getpass

    from .mail import Mailbox
    from .policy import Refused

    old = store.kept("gmail_address") if store.kept("gmail_password") else ""
    print("\nShe can also read your Gmail and sum it up. She only reads: she can't send, change or delete anything.")
    print("  What your mail says stays on this laptop. Leave the line empty to skip it.")
    print("  You need an app password, which is not your normal password:")
    print("    1. Turn on 2-Step Verification: https://myaccount.google.com/security")
    print("    2. Make an app password called FRIDAY: https://myaccount.google.com/apppasswords")
    try:
        address = input(f"  Gmail address{f' ({old} is connected, Enter keeps it, a dash removes it)' if old else ''}: ").strip()
    except EOFError:  # nobody is there to type
        return
    if address == "-":
        store.drop("gmail_address")
        store.drop("gmail_password")
        return print("  Gmail is disconnected.")
    if not address:
        return
    if not re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", address):
        return print("  That isn't an email address. Run setup again to try once more.")
    for _ in range(3):
        password = re.sub(r"[^a-z]", "", getpass("  App password (16 letters, nothing shows while you paste it): ").lower())
        if not password:
            return
        if len(password) != 16:
            print("  An app password has 16 letters. Your normal password doesn't work here, and shouldn't be typed here.")
            continue
        print("  Trying it... ", end="", flush=True)
        try:
            Mailbox(address, password).test()
        except Refused as exc:
            print(exc)
            continue
        store.keep("gmail_address", address)
        store.keep("gmail_password", password)
        return print("it works. Ask her: \"Read my mail\".")


if __name__ == "__main__":
    sys.exit(main())
