"""Her window: a small page served only to this laptop. It shows what she does. Names, addresses, numbers and
your own details can be typed in it, because they are misheard too often. Anything else is said: no typed text is a command.

Every request must name this laptop as its host (stops DNS rebinding), and the live
connection must come from this page and carry this session's secret. Other websites
open in your browser fail all three checks. No cookies are used."""
from __future__ import annotations

import asyncio
import json
import secrets
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import psutil
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from . import day, details, events, github, growth, hackathons, mail, netguard, online, papers, post, projects, sight, system, world  # noqa: F401  (most of these register their tools)
from .catalog import READY
from .config import Settings
from .core import Friday, Heard
from .ears import VoiceLock
from .listen import Listener
from .models import installed_voices
from .notes import note
from .store import Store
from .voice import Speaker

WEB = Path(__file__).parent / "web"
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.css": ("app.css", "text/css"), "/app.js": ("app.js", "text/javascript"),
         "/fonts/saira.woff2": ("fonts/saira.woff2", "font/woff2")}
# Everything the window may change. Folders, permissions rules and the voice lock are not reachable from here.
MUTED = "My microphone is off, so I can't hear you, not even my name. Click Unmute mic when you want me to listen."
UI_SETTINGS = {"voice": str, "speech_speed": float, "sleep_after_seconds": int, "learn": bool, "hide_when_asleep": bool, "speak_up": bool, "remember_talk": bool, "news": bool}


class Hub:
    """Passes events to every open window, from any thread."""

    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self.clients: set[asyncio.Queue] = set()
        self.past: list[dict] = []

    def publish(self, event: dict) -> None:
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self._send, event)

    def _send(self, event: dict) -> None:
        if event["type"] in ("action", "reminder", "learned"):
            self.past = [*self.past[-7:], event]
        for client in list(self.clients):
            if client.qsize() < 500:
                client.put_nowait(event)


class Guarded:
    """Refuses any request that was not addressed to this laptop, and sets strict page rules."""

    def __init__(self, app, port: int):
        self.app, self.hosts = app, {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.headers = [(b"content-security-policy", (
            "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; "
            f"connect-src 'self' ws://127.0.0.1:{port} ws://localhost:{port}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'").encode()),
            (b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer"), (b"cache-control", b"no-store"),
            (b"cross-origin-resource-policy", b"same-origin"), (b"cross-origin-opener-policy", b"same-origin"),
            (b"permissions-policy", b"microphone=(), camera=(), geolocation=()")]

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        if headers.get(b"host", b"").decode("latin-1").lower() not in self.hosts:
            if scope["type"] == "websocket":
                await receive()
                return await send({"type": "websocket.close", "code": 1008})
            return await PlainTextResponse("Not here.", 421)(scope, receive, send)

        async def with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), *self.headers]
            await send(message)
        await self.app(scope, receive, with_headers)


def build(settings: Settings, store: Store, token: str, *, voice_on: bool = True, on_quit=lambda: None, window=None, brain_urls: dict | None = None, player=None):
    hub = Hub()
    friday = Friday(store, settings, hub.publish, brain_urls=brain_urls)
    speaker = Speaker(settings, hub.publish, player)
    lock = VoiceLock(store)
    jobs: set[asyncio.Future] = set()
    late: list[dict] = []  # what her window should show as soon as it is there

    def background(coro) -> None:
        job = asyncio.ensure_future(coro)
        jobs.add(job)
        job.add_done_callback(jobs.discard)

    # The listening thread hands over to the main loop through these two.
    def called(phrase: str, guest: bool = False) -> None:
        fresh = not friday.awake
        friday.awake, friday.last_active = True, time.time()  # at once, so the very next word is followed
        assert hub.loop
        hub.loop.call_soon_threadsafe(friday.wake, phrase, guest, fresh)

    def words(text: str, heard: Heard, joined: bool) -> None:
        assert hub.loop
        hub.loop.call_soon_threadsafe(lambda: background(friday.handle(text, heard, joined)))

    def guess(text: str) -> None:
        if hub.loop:
            hub.loop.call_soon_threadsafe(friday.think_ahead, text)

    listener = Listener(settings, speaker, lock, friday.guard, hub.publish, is_awake=lambda: friday.awake, on_wake=called, on_words=words,
                        is_busy=friday._busy.locked, learning_voice=lambda: bool(friday.meeting and friday.meeting["step"] == "voice"),
                        asking=lambda: bool(friday._cards or friday._fill), spelling=lambda: bool(friday._fill), on_guess=guess, on_cut=friday.cut_off, met=lambda: bool(store.get_meta("met")))
    friday.speak, friday.hush, friday.sound = speaker.say, speaker.hush, speaker.sound
    friday.talking = lambda: speaker.talking
    friday.listening = lambda: listener.someone_talking
    friday.voice_changed = speaker.prepare
    friday.voice_known = lambda: lock.known and settings.voice_lock and voice_on
    friday.learn_print, friday.forget_print = lock.learn, lock.forget
    if window:
        window.watched = lambda: bool(hub.clients)
        friday.need_window = friday.show_window = window.show
        friday.hide_window = lambda: window.hide() if settings.hide_when_asleep and listener.mic_on else None  # hidden and muted, nobody would know why she is deaf
    friday.check_ears = listener.check
    def leave() -> None:
        """Her window fades and closes first, then she stops."""
        hub.publish({"type": "bye"})

        def go() -> None:
            if window:
                window.close()
            on_quit()
        asyncio.get_running_loop().call_later(0.45, go)

    friday.on_quit = leave

    def settings_state() -> dict:
        return {"type": "settings", **{k: getattr(settings, k) for k in UI_SETTINGS}, "user_name": settings.user_name, "voices": installed_voices(),
                "folders": [str(r) for r in friday.guard.roots], "key_place": store.key_place, "ask_all": settings.ask_before_everything,
                "voice_known": lock.known, "voice_lock": settings.voice_lock, "can_hide": sys.platform == "win32"}

    def panel(name: str) -> dict:
        if name == "people":
            return {"type": "panel", "name": name, **details.form(friday.ctx)}
        if name == "learned":
            return {"type": "panel", "name": name, **friday.learner.overview(), "talk": friday.recent.overview()}
        if name == "permissions":
            return {"type": "panel", "name": name, "allowed": [{"id": a["id"], "text": a["title"]} for a in store.allowed()]}
        if name == "apps":
            return {"type": "panel", "name": name, "apps": [{"id": n, "text": w.label, "about": w.about, "state": "on" if n in friday.apps.open else "waiting" if n in friday.apps.signing else ""} for n, w in READY.items()],
                    "own": [{"id": n, "text": n.title(), "about": "set up in a list on this laptop", "state": "on" if n in friday.apps.open else ""} for n in friday.apps.known()]}
        ok, text = store.verify_log()
        return {"type": "panel", "name": "activity", "ok": ok, "text": text, "entries": store.read_log(80)}

    async def page(request):
        name, kind = FILES[request.url.path]
        return Response((WEB / name).read_bytes(), media_type=kind)

    async def live(ws: WebSocket):
        if ws.headers.get("origin", "").removeprefix("http://") not in guarded.hosts:
            return await ws.close(1008)
        await ws.accept()
        try:
            hello = await asyncio.wait_for(ws.receive_json(), 5)
            if not secrets.compare_digest(str(hello.get("token", "")).encode(), token.encode()):
                return await ws.close(4401)
        except (asyncio.TimeoutError, WebSocketDisconnect, ValueError, AttributeError, KeyError):
            return
        outbox: asyncio.Queue = asyncio.Queue()
        left = settings.sleep_after_seconds - (time.time() - friday.last_active)
        for event in (settings_state(), *hub.past, friday.task_state(), friday.link, listener.state, {"type": "caution", "on": friday.tainted},
                      {"type": "awake", "on": friday.awake, "seconds": settings.sleep_after_seconds, "left": max(0, left)}, *friday.open_cards(), *(late if hello.get("window", True) else ())):
            outbox.put_nowait(event)
        if hello.get("window", True):  # the shortcut and setup connect too, and they are not her window
            hub.clients.add(outbox)
            late.clear()

        async def send() -> None:
            while True:
                await ws.send_text(json.dumps(await outbox.get()))
        sender = asyncio.ensure_future(send())
        try:
            while True:
                message = await ws.receive_json()
                try:
                    command(message, outbox)
                except (LookupError, TypeError, ValueError, StopIteration) as exc:
                    outbox.put_nowait({"type": "notice", "text": f"That request didn't make sense: {exc}"})
        except (WebSocketDisconnect, ValueError, KeyError, RuntimeError):
            pass
        finally:
            hub.clients.discard(outbox)
            sender.cancel()

    def command(m: dict, outbox: asyncio.Queue) -> None:
        kind = m["type"]
        if kind == "decide":
            friday.decide(str(m["id"]), str(m["answer"]))
        elif kind == "fill":
            friday.fill(str(m["id"]), m["ok"] is True)
        elif kind == "typed":  # a key in the box for a name and an address
            friday.typed(str(m["id"]), int(m["row"]), str(m["field"]), str(m["value"]))
        elif kind == "details":  # the form behind People. It is kept, and never read as something to do
            wrong, call, line = details.keep(friday.ctx, m)
            outbox.put_nowait({"type": "details", "wrong": wrong})
            if call and call != settings.user_name:
                friday.rename(call)
            if line:
                friday._say(line)
        elif kind == "core":  # a click on the rings: wake her, or stop her and let her sleep
            if friday.awake:
                friday.stop()
                friday.sleep()
            elif not listener.mic_on:
                friday.speak(MUTED)
            else:
                if store.get_meta("met"):
                    speaker.instant(speaker.hellos()[1])
                friday.wake("CLICK")
        elif kind == "stop":
            friday.stop()
        elif kind == "call":  # her shortcut was opened while she was already running
            if not listener.mic_on:
                friday.speak(MUTED)
            elif not friday.awake:
                called("CLICK")
                if store.get_meta("met"):
                    speaker.instant(speaker.hellos()[1])
            friday.show_window()
        elif kind == "busy":  # someone is using the window, so she shouldn't put it away
            if friday.awake:
                friday.last_active = time.time()
                hub.publish({"type": "awake", "on": True, "seconds": settings.sleep_after_seconds})
        elif kind == "check":
            background(friday.handle("Check yourself."))
        elif kind == "mic":
            if (on := m["on"] is True) != listener.mic_on:
                listener.mic_on = on
                note("microphone switched on in her window" if on else "microphone muted in her window")
                friday.speak("I can hear you again." if on else MUTED)
        elif kind == "done":
            background(friday.tick(int(m["id"])))
        elif kind == "panel":
            outbox.put_nowait(panel(str(m["name"])))
        elif kind == "app":  # a click on Connect is the yes
            background(friday.app_button(str(m["name"]), m["on"] is True))
        elif kind == "fact":
            friday.learner.decide_fact(int(m["id"]), m["keep"] is True)
            outbox.put_nowait(panel("learned"))
        elif kind == "remove":
            group = m["group"]
            if group == "allowed":
                store.disallow(int(m["id"]))
            elif group == "facts":
                store.forget(int(m["id"]))
            elif group == "habits":
                friday.learner.forget_habit(str(m["id"]))
            elif group == "talk":  # 0 is all of it
                friday.recent.forget(int(m["id"]) or None)
            else:
                store.unlearn(int(m["id"]))
            outbox.put_nowait(panel("permissions" if group == "allowed" else "learned"))
        elif kind == "setting":
            name, value = m["name"], m["value"]
            want = UI_SETTINGS[name]
            value = want(value) if want in (int, float) and not isinstance(value, bool) else value
            if not isinstance(value, want) or (name == "voice" and value not in installed_voices()):
                raise ValueError(name)
            setattr(settings, name, value)
            settings.check().save()
            if name == "news":
                friday.world.switch()
            if name == "remember_talk" and not value:
                friday.recent.forget()
            if name in ("voice", "speech_speed"):
                speaker.prepare()
                speaker.hush()
                speaker.say(f"Hello {settings.user_name}, this is how I sound now.")
            hub.publish(settings_state())
        elif kind == "quit":
            leave()

    def tell(event: dict) -> None:  # a few events need the server to fill them in
        if event["type"] == "settings_changed":
            event = settings_state()
        elif event["type"] == "show":
            event = {**panel(event["panel"]), "who": event.get("who", "")}
            if not hub.clients:  # her window is only just opening
                late[:] = [event]
        hub.publish(event)
    friday.publish = tell

    async def body() -> None:
        """The laptop's own state, and a refresh of the sound devices when she falls asleep."""
        net, was_awake = psutil.net_io_counters(), False
        psutil.cpu_percent()
        while True:
            await asyncio.sleep(1.5)
            if was_awake and not friday.awake and time.monotonic() - listener.refreshed > 900:
                listener.refresh = True
            was_awake = friday.awake
            if not hub.clients:
                continue
            now = psutil.net_io_counters()
            battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
            hub.publish({"type": "body", "cpu": psutil.cpu_percent(), "memory": psutil.virtual_memory().percent, "disk": psutil.disk_usage(str(Path.home())).percent,
                         "battery": round(battery.percent) if battery else None, "charging": bool(battery and battery.power_plugged),
                         "down": max(0, now.bytes_recv - net.bytes_recv) / 1.5, "up": max(0, now.bytes_sent - net.bytes_sent) / 1.5})
            net = now

    def meter() -> None:
        """Sound levels for the rings, about 20 times a second, only while someone is watching."""
        while listener.alive:
            time.sleep(0.05)
            if hub.clients:
                hub.publish({"type": "level", "mic": round(min(1.0, listener.level * 9), 3), "voice": round(min(1.0, speaker.player.level * 6), 3)})

    async def tidy_up() -> None:
        """Once a day she throws away what is too old to be of use."""
        while True:
            await asyncio.sleep(90)
            try:
                await asyncio.to_thread(store.tidy)
            except Exception as exc:
                store.log(kind="error", error=f"tidying up: {type(exc).__name__}")
            await asyncio.sleep(24 * 3600)

    async def look_around() -> None:
        """Learn the installed apps and your projects now, so that asking for one is instant."""
        for job in (system.installed_apps, lambda: projects.projects.scan(settings.project_folders)):
            try:
                await asyncio.to_thread(job)
            except Exception as exc:
                store.log(kind="error", error=f"looking around: {exc}"[:300])

    @asynccontextmanager
    async def lifespan(app):
        hub.loop = asyncio.get_running_loop()
        netguard.allow_online(settings.online)
        store.log(kind="start")
        for job in (friday.reminders(), friday.link_watch(), friday.learn_quietly(), friday.sleep_watch(), friday.watch.run(), friday.world.run(), body(), look_around(), tidy_up()):
            background(job)
        if voice_on:
            speaker.prepare()
            listener.start()
            threading.Thread(target=meter, daemon=True).start()
        else:
            listener.state = {"type": "mic", "state": "error", "text": "Voice is off."}
        yield
        listener.stop()
        await friday.apps.close()
        for job in list(jobs):
            job.cancel()
        try:
            await asyncio.wait_for(friday.brains.local.release(), 2)  # or the big offline brain would stay in memory for minutes after she has gone
        except asyncio.TimeoutError:
            pass
        speaker.hush()
        speaker.player.close()

    app = Starlette(routes=[*(Route(p, page) for p in FILES), WebSocketRoute("/live", live)], lifespan=lifespan)
    guarded = Guarded(app, settings.port)
    guarded.friday, guarded.speaker, guarded.listener, guarded.lock, guarded.hub = friday, speaker, listener, lock, hub  # type: ignore[attr-defined]
    return guarded
