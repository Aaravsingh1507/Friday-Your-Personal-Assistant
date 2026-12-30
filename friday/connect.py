"""Connections to your apps through MCP, the open standard that Claude, Antigravity, VS Code and
others use. Any app with an MCP server works: GitHub, Notion, Google Drive, Slack, Figma...

FRIDAY reads two lists: apps.json in her own folder, and the one Claude's desktop app keeps, if
you have it. She only starts a connection after you agree. An app's tools that only read need that
connection, no more; anything that changes something in the app asks you to read out a number."""
from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from difflib import get_close_matches
from pathlib import Path

from . import system
from .config import DATA_DIR
from .policy import Plan, Refused, Result, Risk
from .tools import Context, Tool, join, tool

LIMIT = 24  # tools taken from one app, so the model is not swamped


@dataclass
class App:
    name: str
    setup: dict
    tools: dict[str, Tool] = field(default_factory=dict)
    session: object = None
    job: asyncio.Task | None = None
    stop: asyncio.Event | None = None


def lists() -> list[Path]:
    claude = {"Windows": Path(os.environ.get("APPDATA", "")) / "Claude", "Darwin": Path.home() / "Library/Application Support/Claude"}.get(
        system.OS, Path.home() / ".config/Claude")
    return [DATA_DIR / "apps.json", claude / "claude_desktop_config.json"]


class Apps:
    def __init__(self, sources: list[Path] | None = None):
        self.sources = sources
        self.open: dict[str, App] = {}

    def known(self) -> dict[str, dict]:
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

    def find(self, name: str) -> tuple[str, dict]:
        known = self.known()
        want = re.sub(r"\b(my|the|app|account)\b", "", re.sub(r"[^a-z0-9]+", " ", name.lower())).strip()
        want = " ".join(want.split())
        hit = next((k for k in known if want and (want == k or want in k or k in want)), None) or next(iter(get_close_matches(want, known, n=1, cutoff=0.7)), None)
        if not hit:
            raise Refused(f"I can't connect to {name} yet. " + (f"I can connect to {join(sorted(known)[:5])}." if known else "Add it to apps.json in my folder first."))
        return hit, known[hit]

    def tools(self) -> dict[str, Tool]:
        return {n: t for app in self.open.values() for n, t in app.tools.items()}

    async def connect(self, name: str, setup: dict) -> App:
        app, ready = App(name, setup, stop=asyncio.Event()), asyncio.get_running_loop().create_future()
        app.job = asyncio.ensure_future(self._serve(app, ready))  # one task owns the connection from start to end
        try:
            await asyncio.wait_for(asyncio.shield(ready), 60)
        except Exception as exc:
            app.job.cancel()
            raise Refused(f"{name.title()} didn't answer. {'It took too long.' if isinstance(exc, asyncio.TimeoutError) else ''}".strip()) from exc
        self.open[name] = app
        return app

    async def _serve(self, app: App, ready: asyncio.Future) -> None:
        from mcp import ClientSession, StdioServerParameters, stdio_client

        try:
            command = app.setup["command"]
            params = StdioServerParameters(command=command, args=[str(a) for a in app.setup.get("args", [])], env={k: str(v) for k, v in (app.setup.get("env") or {}).items()} or None)
            with open(os.devnull, "w") as quiet:
                async with stdio_client(params, errlog=quiet) as (read, write), ClientSession(read, write) as session:
                    await session.initialize()
                    offered = (await session.list_tools()).tools
                    app.session = session
                    app.tools = {t.name: t for o in offered[:LIMIT] if (t := self._wrap(app, o))}
                    if not ready.done():
                        ready.set_result(True)
                    await app.stop.wait()  # type: ignore[union-attr]
        except Exception as exc:
            if not ready.done():
                ready.set_exception(exc)
        finally:
            app.session = None
            self.open.pop(app.name, None)

    def _wrap(self, app: App, offer) -> Tool | None:
        """An app's tool as one of hers. Names and descriptions come from outside, so they are trimmed."""
        raw = offer.model_dump(by_alias=True, exclude_none=True)
        schema = raw.get("inputSchema") or {}
        prefix = re.sub(r"\W+", "_", app.name)
        name = f"{prefix}__{re.sub(r'[^a-zA-Z0-9_]', '_', raw['name'])}"[:60]
        reads = bool((raw.get("annotations") or {}).get("readOnlyHint"))
        title = f"{app.name.title()}: {re.sub(r'[_-]+', ' ', raw['name'])}"[:80]
        known = set(schema.get("properties", {}))

        def make(ctx: Context, **args) -> Plan:
            async def go() -> Result:
                if app.session is None:
                    raise Refused(f"{app.name.title()} is no longer connected.")
                try:
                    reply = await asyncio.wait_for(app.session.call_tool(raw["name"], args), 60)  # type: ignore[attr-defined]
                except asyncio.TimeoutError:
                    raise Refused(f"{app.name.title()} took too long.") from None
                except Exception as exc:
                    raise Refused(f"{app.name.title()} reported a problem: {str(exc)[:120]}") from exc
                out = reply.model_dump(by_alias=True, exclude_none=True)
                text = "\n".join(c.get("text", "") for c in out.get("content", []) if c.get("type") == "text")
                failed = bool(out.get("isError"))
                return Result(not failed, f"{app.name.title()} {'reported a problem' if failed else 'answered'}.", {"text": text[:9000]}, untrusted=True)
            return Plan(title, go, [f"{k}: {str(v)[:160]}" for k, v in args.items()][:8])
        return OutsideTool(name, Risk.WRITE if reads else Risk.CRITICAL, str(raw.get("description", ""))[:300], schema.get("properties", {}), list(schema.get("required", [])),
                           make, always="tool" if reads else "", known=known)

    async def close(self) -> None:
        for app in list(self.open.values()):
            app.stop.set()  # type: ignore[union-attr]
        await asyncio.gather(*(a.job for a in self.open.values() if a.job), return_exceptions=True)


@dataclass
class OutsideTool(Tool):
    known: set = field(default_factory=set)

    def clean(self, args) -> dict:
        """The app checks its own arguments; here only unknown names are dropped and sizes limited."""
        if not isinstance(args, dict) or len(json.dumps(args, default=str)) > 40000:
            raise Refused(f"{self.name} got arguments it can't use.")
        missing = [r for r in self.required if r not in args]
        if missing:
            raise Refused(f"{self.name} needs {missing[0]}.")
        return {k: v for k, v in args.items() if k in self.known}


@tool(Risk.SENSITIVE, "Connect to one of the user's apps, such as Notion, GitHub, Drive or Slack, to work inside it.", app="App name")
def connect_app(ctx: Context, app: str) -> Plan | Result:
    apps: Apps = ctx.apps  # type: ignore[assignment]
    name, setup = apps.find(app)
    if name in apps.open:
        return Result(True, f"{name.title()} is already connected.")

    async def go() -> Result:
        made = await apps.connect(name, setup)
        return Result(True, f"{name.title()} is connected. I can use {len(made.tools)} of its tools, and I'll ask before I change anything.", {"tools": list(made.tools)})
    return Plan(f"Connect to {name.title()}", go, [f"Starts: {setup['command']} {' '.join(str(a) for a in setup.get('args', []))}"[:200]])


@tool(Risk.READ, "List the user's apps that can be connected, and which are connected now.")
def list_connections(ctx: Context) -> Result:
    apps: Apps = ctx.apps  # type: ignore[assignment]
    known = sorted(apps.known())
    now = sorted(apps.open)
    return Result(True, (f"Connected now: {join(now)}. " if now else "") + (f"I can connect to {join([k for k in known if k not in now][:6])}." if set(known) - set(now) else "" if now else
                  "No app connections are set up yet. I can still open, control and type in any app."))


@tool(Risk.WRITE, "Disconnect an app.", app="App name")
def disconnect_app(ctx: Context, app: str) -> Plan:
    apps: Apps = ctx.apps  # type: ignore[assignment]
    name, _ = apps.find(app)
    if name not in apps.open:
        raise Refused(f"{name.title()} isn't connected.")

    async def go() -> Result:
        apps.open[name].stop.set()  # type: ignore[union-attr]
        return Result(True, f"{name.title()} is disconnected.")
    return Plan(f"Disconnect {name.title()}", go)
