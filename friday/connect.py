"""Connections to your apps through MCP, the open standard that Claude, Antigravity, VS Code and
others use.

The apps in catalog.py are reached on the web: you sign in on their own page, and what they give her
is kept encrypted like your keys. She remembers their tools and calls the app only when you need it.
Others can be added by hand: she reads apps.json in her own folder, and the list Claude's desktop app
keeps, if you have it. She only connects after you agree. Looking things up in a connected app is
free after that; anything that changes something there asks you to read out a number."""
from __future__ import annotations

import asyncio
import importlib
import json
import os
import re
import shutil
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from difflib import get_close_matches
from functools import partial
from pathlib import Path
from typing import Callable

from . import netguard, system
from .brains import trust
from .catalog import READY, Web, elsewhere
from .config import DATA_DIR
from .policy import Plan, Refused, Result, Risk
from .tools import Context, Tool, join, tool

LIMIT = 80        # tools taken from one app. A brain only sees the few that fit your words
IDLE = 10 * 60    # seconds after which an unused connection is closed. The next question opens it again
SIGN_IN = 300     # seconds to sign in on the app's page


@dataclass(eq=False)
class App:
    name: str
    setup: dict = field(default_factory=dict)
    web: Web | None = None
    tools: dict[str, Tool] = field(default_factory=dict)
    offers: list[dict] = field(default_factory=list)  # its tools as the app describes them
    session: object = None
    job: asyncio.Task | None = None
    stop: asyncio.Event | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    used: float = 0.0

    @property
    def label(self) -> str:
        return self.web.label if self.web else self.name.title()

    @property
    def prefix(self) -> str:
        return re.sub(r"\W+", "_", self.name)


def lists() -> list[Path]:
    claude = {"Windows": Path(os.environ.get("APPDATA", "")) / "Claude", "Darwin": Path.home() / "Library/Application Support/Claude"}.get(
        system.OS, Path.home() / ".config/Claude")
    return [DATA_DIR / "apps.json", claude / "claude_desktop_config.json"]


def github_tool() -> str:
    """Where GitHub's own tool is."""
    gh = shutil.which("gh") or next((str(p) for p in (Path("C:/Program Files/GitHub CLI/gh.exe"), Path("/opt/homebrew/bin/gh"), Path("/usr/local/bin/gh")) if p.is_file()), "")
    if not gh:
        raise Refused("For GitHub I use the login of GitHub's own tool, which isn't on this laptop. Install it from cli dot github dot com and sign in there once.")
    return gh


def github_login() -> str:
    """The login of GitHub's own tool. It is asked for each time and never written down."""
    gh = github_tool()
    try:
        login = system.run([gh, "auth", "token", "--hostname", "github.com"]).strip()
    except (Refused, OSError):
        login = ""
    if not re.fullmatch(r"\w{20,}", login):
        raise Refused("GitHub's own tool isn't signed in on this laptop. Open a terminal, type g h, auth, login, and then ask me again.")
    return login


def why(exc: BaseException, label: str) -> str:
    """What went wrong while connecting, in words that help. Text from outside is not repeated."""
    from mcp.client.oauth import AuthorizationFailedError, AuthorizationRequiredError, OAuthError, OAuthUnavailableError, PreRegistrationRequiredError

    while inside := getattr(exc, "exceptions", None):  # several at once, wrapped by the library
        exc = inside[0]
    if isinstance(exc, Refused):
        return str(exc)
    if isinstance(exc, AuthorizationRequiredError):
        return f"{label} wants you to sign in again. Say \"connect to {label}\"."
    if isinstance(exc, AuthorizationFailedError):
        return {"access_denied": f"{label} says you didn't allow it, so nothing is connected.", "expired": f"Nobody signed in to {label} within five minutes, so I stopped waiting."}.get(
            exc.reason, f"Signing in to {label} didn't work.")
    if isinstance(exc, PreRegistrationRequiredError):
        return f"{label} only lets in programs it has approved, and I'm not one of them yet."
    if isinstance(exc, OAuthUnavailableError):
        return f"I can't reach {label} right now."
    if isinstance(exc, OAuthError):
        return f"{label} didn't let me in. It may only accept programs it has approved."
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return f"{label} took too long."
    return f"{label} didn't answer."


KEEP = ("enum", "minimum", "maximum", "minItems", "maxItems")


def slim(part, shared: dict, depth: int = 0) -> dict:
    """Only what a brain needs to fill in a tool. Some apps send pages of text for each one, which would use up a free plan's minute."""
    if not isinstance(part, dict):
        return {}
    for ref in [str(part.get("$ref", ""))]:
        if ref:
            part = {**shared.get(ref.rsplit("/", 1)[-1], {}), **{k: v for k, v in part.items() if k != "$ref"}}
    for piece in part.get("allOf") or []:
        part = {**slim(piece, shared, depth + 1), **part}
    out = {}
    if about := " ".join(str(part.get("description", "")).split()):
        out["description"] = about[:140 if depth < 2 else 60]
    kind = part.get("type")
    kind = next((k for k in kind if k != "null"), "string") if isinstance(kind, list) else kind
    options = [o for o in (part.get("anyOf") or part.get("oneOf") or []) if isinstance(o, dict) and o.get("type") != "null"]
    if options and not kind:
        if len(options) == 1 or depth > 2:
            return {**slim(options[0], shared, depth + 1), **out}
        return {**out, "anyOf": [slim(o, shared, depth + 1) for o in options[:4]]}
    out["type"] = kind or ("object" if "properties" in part else "string")
    for key in KEEP:
        if key in part:
            out[key] = part[key][:40] if key == "enum" else part[key]
    if out["type"] == "array":
        out["items"] = slim(part.get("items"), shared, depth + 1) or {"type": "string"}
    if out["type"] == "object" and depth < 4 and isinstance(part.get("properties"), dict):
        out["properties"] = {k: slim(v, shared, depth + 1) for k, v in list(part["properties"].items())[:30]}
        if needed := [r for r in part.get("required") or [] if r in out["properties"]]:
            out["required"] = needed
    return out


NOISE = re.compile(r"(?:_url|_urls|url_template|node_id|avatar\w*|gravatar\w*|_links|etag|verification|reactions|performed_via\w*|permissions|tree|parents|stats|committer)$", re.I)
ANSWER = 5000  # characters of an app's answer that reach a brain. A free plan has 8,000 tokens a minute, and this is about 1,300


def digest(part, depth: int = 0):
    """An app's answer without what no one would say out loud: empty fields, picture addresses, inner links. Lists keep their first ten."""
    if isinstance(part, dict):
        kept = {k: d for k, v in part.items() if (k == "url" or k == "html_url" and depth < 2 or not NOISE.search(k)) and (d := digest(v, depth + 1)) not in (None, "", [], {})}
        return kept["login"] if depth and "login" in kept and not {"title", "body"} & set(kept) else kept
    if isinstance(part, list):
        return [digest(x, depth + 1) for x in part[:10]] + ([f"and {len(part) - 10} more"] if len(part) > 10 else [])
    if isinstance(part, str) and re.fullmatch(r"[0-9a-f]{40}", part):
        return part[:12]  # a commit. Its first letters are enough to ask for it
    if isinstance(part, str) and len(part) > 300 and depth > 1:
        return part[:300] + "..."
    return part


def shorter(text: str) -> str:
    if len(text) > 600:
        try:
            text = json.dumps(digest(json.loads(text)), ensure_ascii=False, separators=(",", ":"))
        except ValueError:
            pass
    return text if len(text) <= ANSWER else text[:ANSWER] + " [cut short. Ask for one item, or for less, to see the rest]"


class Sealed:
    """Where the library that signs in keeps what the apps gave it: in her own encrypted store."""
    def __init__(self, store):
        self.store = store

    def _read(self, key) -> str | None:
        kept = self.store.kept(f"oauth:{key}")
        value, until = json.loads(kept) if kept else (None, None)
        return value if until is None or time.time() < until else None

    async def get(self, key) -> str | None:
        return self._read(key)

    async def compare_and_set(self, key, expected: str | None, value: str | None, ttl: int | None) -> bool:
        if self._read(key) != expected:
            return False
        if value is None:
            self.store.drop(f"oauth:{key}")
        else:
            self.store.keep(f"oauth:{key}", json.dumps([value, time.time() + ttl if ttl else None]))
        return True


class Apps:
    def __init__(self, sources: list[Path] | None = None, store=None):
        self.sources, self.store = sources, store
        self.open: dict[str, App] = {}  # those she may use. One on the web may be resting until it is needed
        self.signing: dict[str, asyncio.Task] = {}  # waiting for you to sign in
        self.tell: Callable[[str], None] = lambda line: None  # says how a sign-in ended
        self.changed: Callable[[], None] = lambda: None
        for name, web in READY.items() if store is not None else ():
            try:
                if offers := json.loads(store.kept(f"app:{name}") or "null"):
                    self.open[name] = self._fill(App(name, web=web), offers)
            except (ValueError, KeyError, TypeError):
                continue

    # ------------------------------------------------------------ which apps there are
    def known(self) -> dict[str, dict]:
        """Those set up by hand."""
        found: dict[str, dict] = {}
        for file in self.sources if self.sources is not None else lists():
            try:
                servers = json.loads(file.read_text("utf-8")).get("mcpServers", {})
            except (OSError, ValueError, AttributeError):
                continue
            for name, setup in servers.items():
                if isinstance(setup, dict) and isinstance(setup.get("command"), str):
                    found.setdefault(re.sub(r"[^a-z0-9]+", " ", name.lower()).strip(), setup)
        return found

    def find(self, name: str) -> App:
        known = self.known()
        want = re.sub(r"\b(?:my|the|app|account|please|to|with)\b", "", re.sub(r"[^a-z0-9]+", " ", name.lower()))
        want = " ".join(want.split())
        every = {**{k: k for k in known}, **{n: k for k, w in READY.items() if k not in known for n in (k, w.label.lower().replace(".", " "), *w.also)}}
        hit = every.get(want) or next((k for n, k in every.items() if len(want) > 3 and (want in n or n in want)), None)
        if not hit and (instead := elsewhere(want)):
            raise Refused(instead)
        hit = hit or next((every[n] for n in get_close_matches(want, every, n=1, cutoff=0.75)), None)
        if not hit:
            raise Refused(f"I can't connect to {name} yet. I can connect to {join([w.label for w in list(READY.values())[:5]])}, and more under Apps in my window.")
        return self.open.get(hit) or App(hit, setup=known.get(hit, {}), web=None if hit in known else READY[hit])

    def several(self, names: str) -> list[App]:
        found = [self.find(n) for n in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+|\s+aur\s+", names.strip()) if n.strip()]
        return list({a.name: a for a in found}.values())

    def tools(self) -> dict[str, Tool]:
        return {n: t for app in self.open.values() for n, t in app.tools.items()}

    def meant(self, text: str) -> set[str]:
        """The connected apps a sentence points to, as groups of tools."""
        return {f"app:{a.prefix}" for a in self.open.values() if (a.web.meant(text) if a.web else re.search(rf"\b{re.escape(a.name)}", text, re.I))}

    # ------------------------------------------------------------ connecting
    async def connect(self, app: App) -> App:
        """For an app that needs no sign-in page."""
        try:
            await self._start(app, wait=60)
        except Exception as exc:
            raise Refused(why(exc, app.label)) from exc
        return self._keep(app)

    def sign_in(self, app: App) -> None:
        """Open the app's own page in the browser and go on. You hear when it is done."""
        if old := self.signing.pop(app.name, None):
            old.cancel()

        async def go() -> None:
            try:
                if app.job:
                    await self._end(app)
                await self._start(app, wait=SIGN_IN + 30, ask=True)
                self._keep(app)
                self.tell(f"{app.label} is connected. I can use {len(app.tools)} of its tools. What I look up there goes to my online brain, like your questions do. I'll ask for a number before I change anything.")
            except Exception as exc:
                self.tell(why(exc, app.label))
            finally:
                if self.signing.get(app.name) is asyncio.current_task():
                    del self.signing[app.name]
                self.changed()
        self.signing[app.name] = asyncio.ensure_future(go())
        self.changed()

    def _keep(self, app: App) -> App:
        self.open[app.name] = app
        if app.web and self.store is not None:
            self.store.keep(f"app:{app.name}", json.dumps(app.offers))
        self.changed()
        return app

    async def forget(self, app: App) -> None:
        """Disconnect, and for one on the web give the access back and delete it here."""
        if waiting := self.signing.pop(app.name, None):
            waiting.cancel()
        self.open.pop(app.name, None)
        await self._end(app)
        if app.web and self.store is not None:
            self.store.drop(f"app:{app.name}")
            if app.web.login == "browser":
                try:
                    await asyncio.wait_for(self._auth(app.web).delete_tokens(), 15)
                except Exception:  # offline, or the app is down: at least nothing stays here
                    await self._auth(app.web).delete_tokens(revoke=False)
            netguard.allow_app(app.name, ())
        self.changed()

    async def _start(self, app: App, wait: float, ask: bool = False) -> None:
        app.stop, app.used, ready = asyncio.Event(), time.time(), asyncio.get_running_loop().create_future()
        app.job = asyncio.ensure_future(self._serve(app, ready, ask))  # one task owns the connection from start to end
        try:
            await asyncio.wait_for(asyncio.shield(ready), wait)
        except BaseException:
            app.job.cancel()
            raise

    async def _end(self, app: App) -> None:
        if app.job and app.stop:
            app.stop.set()
            await asyncio.wait({app.job}, timeout=5)
            app.job.cancel()

    async def _serve(self, app: App, ready: asyncio.Future, ask: bool) -> None:
        await asyncio.to_thread(importlib.import_module, "mcp.client.oauth")  # a big library: loading it here would hold up her voice
        from mcp import ClientSession
        from mcp.types import PaginatedRequestParams

        try:
            async with (self._on_the_web(app, ask) if app.web else self._on_this_laptop(app)) as (read, write), ClientSession(read, write) as session:
                await session.initialize()
                offers, page = [], None
                more = lambda: PaginatedRequestParams(cursor=page) if page else None
                while len(offers) < LIMIT:
                    got = await session.list_tools(params=more())
                    offers += [o.model_dump(by_alias=True, exclude_none=True) for o in got.tools]
                    page = got.model_dump(by_alias=True).get("nextCursor")
                    if not page:
                        break
                before = app.offers
                self._fill(app, offers[:LIMIT])
                app.session = session
                if app.offers != before and self.open.get(app.name) is app:
                    self._keep(app)
                if not ready.done():
                    ready.set_result(True)
                while not app.stop.is_set() and not (app.web and time.time() - app.used > IDLE):  # type: ignore[union-attr]
                    try:
                        await asyncio.wait_for(app.stop.wait(), 30)  # type: ignore[union-attr]
                    except asyncio.TimeoutError:
                        pass
        except Exception as exc:
            if not ready.done():
                ready.set_exception(exc)
        finally:
            if app.job is asyncio.current_task():
                app.session = None
                if not app.web:
                    self.open.pop(app.name, None)

    @asynccontextmanager
    async def _on_this_laptop(self, app: App):
        from mcp import StdioServerParameters, stdio_client

        params = StdioServerParameters(command=app.setup["command"], args=[str(a) for a in app.setup.get("args", [])], env={k: str(v) for k, v in (app.setup.get("env") or {}).items()} or None)
        with open(os.devnull, "w") as quiet:
            async with stdio_client(params, errlog=quiet) as streams:
                yield streams

    @staticmethod
    def _http(**extra):
        import httpx2

        return httpx2.AsyncClient(verify=trust(), trust_env=False, timeout=httpx2.Timeout(30, read=300), **extra)

    def _auth(self, web: Web, ask: bool = False):
        """ask: may open the browser. Otherwise a sign-in that has run out only leads to a sentence."""
        from mcp.client.oauth import OAuthApp, ServerSettings, authorize_in_browser

        async def show(address: str) -> None:
            await asyncio.to_thread(system.open_url, address)
        return OAuthApp("FRIDAY", store=Sealed(self.store), http_client_factory=self._http, server_settings={web.url: ServerSettings(scopes=web.scopes or None)},
                        authorization_handler=partial(authorize_in_browser, open_url=show, timeout=SIGN_IN) if ask else None).auth(web.url, user_id="you")

    @asynccontextmanager
    async def _on_the_web(self, app: App, ask: bool):
        from mcp.client.streamable_http import streamable_http_client

        web: Web = app.web  # type: ignore[assignment]
        netguard.allow_app(app.name, web.hosts)
        headers = dict(web.headers)
        if web.login == "github":
            headers["Authorization"] = f"Bearer {await asyncio.to_thread(github_login)}"
        async with self._http(headers=headers, auth=None if web.login == "github" else self._auth(web, ask)) as http, streamable_http_client(web.url, http_client=http) as streams:
            yield streams[0], streams[1]

    # ------------------------------------------------------------ using
    async def call(self, app: App, name: str, args: dict, safe: bool):
        """safe: it only looks something up, so it may be tried twice. A change is never sent again."""
        for last in (False, True):
            try:
                async with app.lock:
                    if app.session is None:
                        if not app.web:
                            raise Refused(f"{app.label} is no longer connected.")
                        await self._start(app, wait=40)
                    session, app.used = app.session, time.time()
            except Refused:
                raise
            except Exception as exc:
                raise Refused(why(exc, app.label)) from exc
            try:
                return await asyncio.wait_for(session.call_tool(name, args), 60)  # type: ignore[attr-defined]
            except asyncio.TimeoutError:
                raise Refused(f"{app.label} took too long.") from None
            except Exception as exc:
                known = why(exc, app.label)
                gone = type(exc).__name__ in ("ConnectionClosedError", "SessionNotFoundError", "ClosedResourceError", "BrokenResourceError")
                if gone:
                    await self._end(app)
                    app.session = None
                    if safe and not last and app.web:
                        continue
                    raise Refused(f"I lost the connection to {app.label}. " + ("Ask me again." if safe else "Check there whether it was done before you ask me again.")) from exc
                raise Refused(known if "didn't answer" not in known else f"{app.label} reported a problem: {str(exc)[:120]}") from exc
        raise Refused(f"{app.label} didn't answer.")

    def _fill(self, app: App, offers: list[dict]) -> App:
        app.offers = offers
        app.tools = {t.name: t for o in offers if (t := self._wrap(app, o))}
        return app

    def _wrap(self, app: App, raw: dict) -> Tool | None:
        """An app's tool as one of hers. Names and descriptions come from outside, so they are trimmed."""
        schema = raw.get("inputSchema") or {}
        name = f"{app.prefix}__{re.sub(r'[^a-zA-Z0-9_]', '_', raw['name'])}"[:60]
        reads = bool((raw.get("annotations") or {}).get("readOnlyHint"))
        title = f"{app.label}: {re.sub(r'[_-]+', ' ', raw['name'].removeprefix(app.prefix + '-'))}"[:80]
        small = slim({"type": "object", "properties": schema.get("properties") or {}, "required": schema.get("required")}, schema.get("$defs") or schema.get("definitions") or {})
        fields = small.get("properties", {})
        if len(json.dumps(fields)) > (900 if reads else 2400):  # still a whole form: keep the names and the first words
            fields = {k: {**({"description": v["description"][:60]} if "description" in v else {}), "type": v.get("type", "string"), **({"items": {"type": v["items"].get("type", "string")}} if "items" in v else {})} for k, v in fields.items()}

        def make(ctx: Context, **args) -> Plan:
            async def go() -> Result:
                reply = await self.call(app, raw["name"], args, reads)
                out = reply.model_dump(by_alias=True, exclude_none=True)
                text = "\n".join(c.get("text", "") for c in out.get("content", []) if c.get("type") == "text")
                failed = bool(out.get("isError"))
                return Result(not failed, f"{app.label} {'reported a problem' if failed else 'answered'}.", {"text": shorter(text)}, untrusted=True)
            return Plan(title, go, [f"{k}: {str(v)[:160]}" for k, v in args.items()][:8])
        return OutsideTool(name, Risk.WRITE if reads else Risk.CRITICAL, " ".join(str(raw.get("description", "")).split())[:300], fields, [r for r in schema.get("required") or [] if r in fields],
                           make, always="tool" if reads else "", online=app.web is not None, known=set(schema.get("properties") or {}), app=app.name if app.web else "", reads=reads)

    async def close(self) -> None:
        for task in list(self.signing.values()):
            task.cancel()
        await asyncio.gather(*(self._end(a) for a in list(self.open.values())), return_exceptions=True)


@dataclass
class OutsideTool(Tool):
    known: set = field(default_factory=set)
    app: str = ""        # the official app on the web it belongs to
    reads: bool = False  # it says that it changes nothing

    def clean(self, args) -> dict:
        """The app checks its own arguments; here only unknown names are dropped and sizes limited."""
        if not isinstance(args, dict) or len(json.dumps(args, default=str)) > 40000:
            raise Refused(f"{self.name} got arguments it can't use.")
        missing = [r for r in self.required if r not in args]
        if missing:
            raise Refused(f"{self.name} needs {missing[0]}.")
        return {k: v for k, v in args.items() if k in self.known}


@tool(Risk.SENSITIVE, "Connect to one of the user's apps, such as GitHub, Notion, Todoist or Trello, to work inside it.", app="App name")
def connect_app(ctx: Context, app: str) -> Plan | Result:
    apps: Apps = ctx.apps  # type: ignore[assignment]
    want = apps.several(app)
    new = [a for a in want if a.name not in apps.open or a.web and a.web.login == "browser" and a.session is None and not a.tools]
    if not new:
        return Result(True, f"{join([a.label for a in want])} {'is' if len(want) == 1 else 'are'} already connected.")
    if any(a.web for a in new) and not getattr(ctx.brains, "online", True):
        raise Refused("You're offline right now, and that needs the internet.")
    pages = [a for a in new if a.web and a.web.login == "browser"]

    async def go() -> Result:
        said = []
        for a in new:
            if a in pages:
                apps.sign_in(a)
            else:
                await apps.connect(a)
                said.append(f"{a.label} is connected. I can use {len(a.tools)} of its tools, and I'll ask for a number before I change anything.")
        if pages:
            said.append(f"I'm opening the sign-in page of {join([a.label for a in pages])} in your browser. Sign in there and allow FRIDAY. I don't see your password, and I'll tell you when it's done.")
        return Result(True, " ".join(said), {"tools": [t for a in new for t in list(a.tools)[:20]]})
    lines = [f"{a.label}: " + ("uses the GitHub login that is already on this laptop" if a.web and a.web.login == "github" else "you sign in on its own page in your browser" if a.web
                               else f"starts {a.setup['command']} {' '.join(str(x) for x in a.setup.get('args', []))}")[:200] for a in new]
    return Plan(f"Connect to {join([a.label for a in new])}", go, [*lines, *(["What she looks up there goes to her online brain, like your questions do."] if any(a.web for a in new) else [])])


@tool(Risk.READ, "List the user's apps that can be connected, and which are connected now.")
def list_connections(ctx: Context) -> Result:
    apps: Apps = ctx.apps  # type: ignore[assignment]
    now = [a.label for a in apps.open.values()]
    left = [n.title() for n in apps.known() if n not in apps.open] + [w.label for n, w in READY.items() if n not in apps.open and n not in apps.known()]
    return Result(True, (f"Connected now: {join(now)}. " if now else "No app is connected yet. ")
                  + (f"I can {'also ' if now else ''}connect to {join(left[:6]) if len(left) < 7 else ', '.join(left[:6]) + f' and {len(left) - 6} more'}. Say \"connect to {left[0]}\", or press Apps in my window." if left else ""))


@tool(Risk.WRITE, "Disconnect an app and forget its sign-in.", app="App name")
def disconnect_app(ctx: Context, app: str) -> Plan:
    apps: Apps = ctx.apps  # type: ignore[assignment]
    found = apps.find(app)
    if found.name not in apps.open and found.name not in apps.signing:
        raise Refused(f"{found.label} isn't connected.")

    async def go() -> Result:
        await apps.forget(found)
        return Result(True, f"{found.label} is disconnected" + (", and I've deleted its sign-in." if found.web and found.web.login == "browser" else ". The login of GitHub's own tool stays on this laptop." if found.web else "."))
    return Plan(f"Disconnect {found.label}", go)
