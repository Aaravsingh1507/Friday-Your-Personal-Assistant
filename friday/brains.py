"""Three brains behind one interface.

  Groq     online, very fast
  Claude   online
  Ollama   offline, on this laptop

Your voice is always turned into text on this laptop. Online, only text is sent: what you
said, her tools' answers and the facts you let her remember. Anything that looks like a
key, card or ID number is blanked out first."""
from __future__ import annotations

import asyncio
import json
import re
import ssl
import time
import uuid
from typing import Callable

import httpx
import psutil

from .notes import note

from .config import Settings, is_cloud_model, pick_model

LOCAL_CHOICES = ["qwen3.5:9b", "qwen3.5:4b", "qwen3.5:2b", "qwen3:8b", "qwen3:4b", "gemma4:e4b", "llama3.1:8b", "llama3.2:3b"]
SECRETS = re.compile(
    r"sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|xox[abpr]-[\w-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}"
    r"|\b(?:\d[ -]?){15}\d\b|\b[2-9]\d{3} ?\d{4} ?\d{4}\b|\b[A-Z]{5}\d{4}[A-Z]\b"
    r"|(?i:\b(?:password|passwd|secret|api[_-]?key|access[_-]?token)\b\s*[=:]\s*)\S{6,}")


KEYS = {"groq": ("Groq", re.compile(r"gsk_[\x21-\x7e]+")), "claude": ("Claude", re.compile(r"sk-ant-[\x21-\x7e]+"))}


def looks_real(name: str, key: str) -> bool:
    """Has it the shape of a key? Pasting with Ctrl+V into some Windows terminals gives a stray character instead of the key."""
    return bool(KEYS[name][1].fullmatch(key))


def redact(text: str) -> str:
    return SECRETS.sub("[removed]", text)


class BrainError(Exception):
    """The message is spoken, so it says what is wrong in plain words.

    busy: another brain may still work. why: key, credit, day, limit, large, model, slow, network, secure or other.
    wait: seconds until this one can be asked again."""

    def __init__(self, message: str, busy: bool = False, why: str = "other", wait: float = 0.0):
        super().__init__(message)
        self.busy, self.why, self.wait = busy, why, wait


def _call(name: str, args, call_id: str = "") -> dict:
    if isinstance(args, str):
        try:
            args = json.loads(args or "{}")
        except ValueError:
            args = {"_unreadable": args[:200]}
    return {"id": call_id or f"call_{uuid.uuid4().hex[:12]}", "type": "function", "function": {"name": name, "arguments": args or {}}}


def trust() -> ssl.SSLContext | bool:
    """Trust what this laptop's own browsers trust. College networks and some antivirus programs add a
    certificate of their own, and without this every secure connection would fail there."""
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return True


def _client(url: str, read: float, connect: float = 5) -> httpx.AsyncClient:
    # trust_env=False: no proxy from the environment can sit in between. read is the longest silence
    # she accepts. Idle lines are closed early, because a dead one costs that whole wait.
    return httpx.AsyncClient(base_url=url, trust_env=False, timeout=httpx.Timeout(5, read=read, connect=connect), limits=httpx.Limits(keepalive_expiry=25),
                             verify=trust() if url.startswith("https") else True)


def _seconds(text: str) -> float:
    """"2m59.56s", "7.66s", "120ms" or "20"."""
    parts = re.findall(r"([\d.]+)(ms|h|m|s|$)", text or "")
    return sum(float(n) * {"ms": 0.001, "h": 3600, "m": 60, "s": 1, "": 1}[unit] for n, unit in parts if n.strip("."))


def fit(messages: list[dict], room: int) -> list[dict]:
    """The instructions, then the newest messages that fit in room characters, starting at something the user said."""
    system, history = [m for m in messages if m["role"] == "system"], [m for m in messages if m["role"] != "system"]
    longest = max(1500, room // 2)
    history = [{**m, "content": m["content"][:longest] + " [cut short]"} if m["role"] == "tool" and len(m["content"]) > longest else m for m in history]
    start = len(history)
    for i in range(len(history) - 1, -1, -1):
        room -= len(json.dumps(history[i], ensure_ascii=False))
        if room < 0 and start < len(history):
            break
        if history[i]["role"] == "user":
            start = i
    if start == len(history):
        start = max((i for i, m in enumerate(history) if m["role"] == "user"), default=0)
    return system + history[start:]


class Groq:
    """Its free plan is small (in December 2026: 10 requests a minute, 100 a day and 8,000 tokens a minute, for each
    model), so requests are kept short, three models share the work, and she watches what is left."""
    name, online, url = "Groq", True, "https://api.groq.com/openai/v1"
    room = 7000
    CHOICES = ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b")

    def __init__(self, settings: Settings, key: str, url: str = ""):
        self.models = [settings.groq_model, *(m for m in self.CHOICES if m != settings.groq_model)]
        self.http = _client(url or self.url, 10)
        self.head = {"Authorization": f"Bearer {key}"}
        self.rest: dict[str, float] = {}       # model: when it may be used again
        self.why: dict[str, BrainError] = {}   # model: what it said last time it refused
        self.left: dict[str, dict] = {}        # model: requests and tokens left, from its last answer
        self.looked = False

    @property
    def label(self) -> str:
        return f"Groq, {self._model().split('/')[-1]}"

    def _model(self) -> str:
        return min(self.models, key=lambda m: max(self.rest.get(m, 0), time.time()))

    @property
    def spare(self) -> bool:
        """Is there enough left for things she does on the side, like noticing facts?"""
        return any(left["requests"] > 400 for left in self.left.values())

    @staticmethod
    def _messages(messages: list[dict]) -> list[dict]:
        out = []
        for m in messages:
            m = {k: v for k, v in m.items() if k != "tool_name"}
            m["content"] = redact(m.get("content") or "")
            if m.get("tool_calls"):
                m["tool_calls"] = [{**c, "function": {"name": c["function"]["name"], "arguments": json.dumps(c["function"]["arguments"])}} for c in m["tool_calls"]]
            out.append(m)
        return out

    @staticmethod
    def _effort(model: str) -> dict:
        return {"reasoning_effort": "low", "include_reasoning": False} if "gpt-oss" in model else {"reasoning_effort": "none"} if "qwen3" in model else {}

    def _refused(self, model: str, status: int, head, problem: str) -> BrainError:
        """Turn Groq's answer into something she can say, and remember when this model may be asked again."""
        try:
            text = json.loads(problem)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            text = problem
        note(f"Groq {model} refused: {status} {re.sub(r'org_\w+', '(account)', redact(text))[:300]}")
        low = text.lower()
        if status == 401:
            return BrainError("Groq didn't accept the key.", why="key")
        if status == 403:
            return BrainError("Groq isn't allowing this key, or this network, to use it.", busy=True, why="key")
        if status == 413 or "request too large" in low:
            return BrainError("That was too much for Groq at once.", busy=True, why="large")
        if status == 429:
            wait = _seconds(head.get("retry-after", "")) or _seconds((re.search(r"try again in ([\dhms.]+)", low) or [None, ""])[1]) or 20
            day = "per day" in low or "(tpd)" in low or "(rpd)" in low or wait > 600
            exc = BrainError("Groq's free limit for today is used up." if day else "Groq has reached its limit for this minute.", busy=True, why="day" if day else "limit", wait=wait)
        elif status in (400, 404) and "model" in low and re.search(r"decommission|not exist|not found|no access|not have access|terms", low):
            exc = BrainError("Groq no longer offers that model.", busy=True, why="model", wait=86400)
        elif status >= 500 or status == 498:
            exc = BrainError("Groq is having trouble right now.", busy=True, wait=30)
        else:
            return BrainError("Groq couldn't handle that request.", busy=True)
        self.rest[model], self.why[model] = time.time() + min(exc.wait, 86400), exc
        return exc

    def _count(self, model: str, head) -> None:
        try:
            self.left[model] = {"requests": int(head["x-ratelimit-remaining-requests"]), "tokens": int(head["x-ratelimit-remaining-tokens"]),
                                "again": time.time() + _seconds(head.get("x-ratelimit-reset-tokens", ""))}
        except (KeyError, ValueError):
            pass

    def _short_of(self, model: str, size: int) -> float:
        """Seconds until this model has room for a request of about this many tokens. 0 when it has room now."""
        left = self.left.get(model)
        if not left or left["again"] <= time.time() or left["tokens"] >= size:
            return 0.0
        return left["again"] - time.time()

    async def _look(self) -> None:
        """Ask once which models exist, for the day the names in CHOICES are retired."""
        self.looked = True
        reply = await self.http.get("/models", headers=self.head)
        if reply.status_code == 200:
            here = [m["id"] for m in reply.json().get("data", []) if m.get("active", True)]
            usable = [m for m in here if re.search(r"gpt-oss-\d|qwen|llama-\d|kimi|glm", m) and not re.search(r"guard|whisper|tts|orpheus|vision", m)]
            self.models += [m for m in usable if m not in self.models][:3]

    async def chat(self, messages: list[dict], tools: list[dict], on_text: Callable[[str], None]) -> dict:
        last, tried = None, set()
        small = self._messages(fit(messages, self.room))
        size = (len(json.dumps(small)) + len(json.dumps(tools))) // 4 + 700
        while True:
            model = next((m for m in self.models if m not in tried and self.rest.get(m, 0) <= time.time() and not self._short_of(m, size)), None)
            if model is None:
                if last and last.why == "model" and not self.looked:
                    await self._look()
                    continue
                break
            tried.add(model)
            body = {"model": model, "messages": small, "stream": True, "max_completion_tokens": 900, "temperature": 0.4, **self._effort(model)}
            if tools:
                body["tools"] = tools
            try:
                return await self._stream(body, on_text)
            except BrainError as exc:
                last = exc
                if not exc.busy:
                    raise
                if exc.why == "large" and len(small) > 2:  # once more with only what was just said
                    small = self._messages(fit(messages, 1500))
                    tried.discard(model)
        # Nothing left to ask. Say what is wrong and how soon it will pass.
        waits = {m: max(self.rest.get(m, 0) - time.time(), self._short_of(m, size)) for m in self.models}
        soonest = min(waits.values(), default=0)
        if last is None:
            last = self.why.get(min(waits, key=lambda m: waits[m]))
        if soonest > 0 and (last is None or last.why in ("limit", "day")):
            day = soonest > 600 or (last is not None and last.why == "day")
            last = BrainError("Groq's free limit for today is used up." if day else "Groq has reached its limit for this minute.", busy=True, why="day" if day else "limit", wait=soonest)
        raise last or BrainError("Groq has reached its limit for this minute.", busy=True, why="limit", wait=20)

    async def _stream(self, body: dict, on_text) -> dict:
        text, parts = "", {}
        async with self.http.stream("POST", "/chat/completions", json=body, headers=self.head) as reply:
            self._count(body["model"], reply.headers)
            if reply.status_code != 200:
                raise self._refused(body["model"], reply.status_code, reply.headers, (await reply.aread()).decode("utf-8", "replace"))
            async for line in reply.aiter_lines():
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                chunk = json.loads(line[5:])
                if chunk.get("error"):
                    note(f"Groq stopped midway: {redact(json.dumps(chunk['error']))[:300]}")
                    raise BrainError("Groq stopped in the middle of an answer.", busy=not text)
                delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
                if piece := delta.get("content"):
                    text += piece
                    on_text(piece)
                for c in delta.get("tool_calls") or []:
                    part = parts.setdefault(c.get("index", 0), {"id": "", "name": "", "args": ""})
                    part["id"] = c.get("id") or part["id"]
                    part["name"] += (c.get("function") or {}).get("name") or ""
                    part["args"] += (c.get("function") or {}).get("arguments") or ""
        calls = [_call(p["name"], p["args"], p["id"]) for _, p in sorted(parts.items())]
        return {"role": "assistant", "content": text, **({"tool_calls": calls} if calls else {})}

    async def search(self, question: str) -> str:
        last = None
        for model in [m for m in self.models if "gpt-oss" in m and self.rest.get(m, 0) <= time.time()]:
            body = {"model": model, "messages": [{"role": "user", "content": redact(question)}], "tools": [{"type": "browser_search"}],
                    "tool_choice": "required", "reasoning_effort": "low", "max_completion_tokens": 1500}
            reply = await self.http.post("/chat/completions", json=body, headers=self.head, timeout=httpx.Timeout(5, read=40))
            self._count(model, reply.headers)
            if reply.status_code == 200:
                return reply.json()["choices"][0]["message"].get("content") or ""
            last = self._refused(model, reply.status_code, reply.headers, reply.text)
        raise last or BrainError("Groq has reached its limit for the moment.", busy=True, why="limit")

    async def ask_json(self, prompt: str, schema: dict) -> str:
        model = self.CHOICES[1]
        body = {"model": model, "messages": [{"role": "user", "content": redact(prompt)}], "reasoning_effort": "low",
                "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}}, "max_completion_tokens": 800}
        reply = await self.http.post("/chat/completions", json=body, headers=self.head, timeout=httpx.Timeout(5, read=30))
        self._count(model, reply.headers)
        return reply.json()["choices"][0]["message"].get("content") or "" if reply.status_code == 200 else ""


class Claude:
    name, online, url = "Claude", True, "https://api.anthropic.com"
    room = 30000
    spare = True

    def __init__(self, settings: Settings, key: str, url: str = ""):
        self.model = settings.claude_model
        self.http = _client(url or self.url, 15)
        self.head = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        self.rest = 0.0
        self.why: BrainError | None = None

    @property
    def label(self) -> str:
        return re.sub(r"(\d) (\d)", r"\1.\2", self.model.replace("-", " ")).title()

    @staticmethod
    def _messages(messages: list[dict]) -> tuple[str, list[dict]]:
        system, out = "", []

        def put(role: str, blocks: list[dict]) -> None:
            if out and out[-1]["role"] == role:
                out[-1]["content"] += blocks
            else:
                out.append({"role": role, "content": blocks})
        for m in messages:
            text = redact(m.get("content") or "")
            if m["role"] == "system":
                system = text
            elif m["role"] == "tool":
                put("user", [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": text}])
            else:
                blocks = [{"type": "text", "text": text}] if text.strip() else []
                blocks += [{"type": "tool_use", "id": c["id"], "name": c["function"]["name"], "input": c["function"]["arguments"]} for c in m.get("tool_calls") or []]
                if blocks:
                    put(m["role"], blocks)
        return system, out

    def _body(self, messages: list[dict], tools: list[dict]) -> dict:
        system, turns = self._messages(fit(messages, self.room))
        body = {"model": self.model, "max_tokens": 1200, "messages": turns,
                "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]}
        if tools:
            body["tools"] = [{"name": t["function"]["name"], "description": t["function"]["description"], "input_schema": t["function"]["parameters"]} for t in tools]
        return body

    def _refused(self, status: int, head, problem: str) -> BrainError:
        try:
            text = json.loads(problem)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            text = problem
        note(f"Claude refused: {status} {redact(text)[:300]}")
        low = text.lower()
        if status == 401:
            return BrainError("Claude didn't accept the key.", why="key")
        if "credit" in low or status == 402:
            exc = BrainError("Your Claude key has no API credit.", busy=True, why="credit", wait=300)
        elif status == 403:
            exc = BrainError("Claude isn't allowing this key to be used.", busy=True, why="key", wait=300)
        elif status == 404:
            exc = BrainError("Claude no longer offers that model.", busy=True, why="model", wait=3600)
        elif status == 429:
            exc = BrainError("Claude has reached its limit for the moment.", busy=True, why="limit", wait=_seconds(head.get("retry-after", "")) or 20)
        elif status >= 500:
            exc = BrainError("Claude is overloaded right now.", busy=True, wait=10)
        else:
            return BrainError("Claude couldn't handle that request.", busy=True)
        self.rest, self.why = time.time() + exc.wait, exc
        return exc

    def _check_rest(self) -> None:
        if self.why and self.rest > time.time():
            raise BrainError(str(self.why), busy=True, why=self.why.why, wait=self.rest - time.time())

    async def chat(self, messages: list[dict], tools: list[dict], on_text: Callable[[str], None]) -> dict:
        self._check_rest()
        text, blocks = "", {}
        async with self.http.stream("POST", "/v1/messages", json={**self._body(messages, tools), "stream": True}, headers=self.head) as reply:
            if reply.status_code != 200:
                raise self._refused(reply.status_code, reply.headers, (await reply.aread()).decode("utf-8", "replace"))
            async for line in reply.aiter_lines():
                if not line.startswith("data:"):
                    continue
                e = json.loads(line[5:])
                if e["type"] == "content_block_start" and e["content_block"]["type"] == "tool_use":
                    blocks[e["index"]] = {"id": e["content_block"]["id"], "name": e["content_block"]["name"], "args": ""}
                elif e["type"] == "content_block_delta":
                    if e["delta"]["type"] == "text_delta":
                        text += e["delta"]["text"]
                        on_text(e["delta"]["text"])
                    elif e["delta"]["type"] == "input_json_delta" and e["index"] in blocks:
                        blocks[e["index"]]["args"] += e["delta"]["partial_json"]
                elif e["type"] == "error":
                    note(f"Claude stopped midway: {redact(json.dumps(e.get('error')))[:300]}")
                    raise BrainError("Claude stopped in the middle of an answer.", busy=not text)
        calls = [_call(b["name"], b["args"], b["id"]) for _, b in sorted(blocks.items())]
        return {"role": "assistant", "content": text, **({"tool_calls": calls} if calls else {})}

    async def _once(self, prompt: str, **extra) -> str:
        self._check_rest()
        reply = await self.http.post("/v1/messages", headers=self.head, timeout=httpx.Timeout(5, read=45), json={
            "model": self.model, "max_tokens": 1200, "messages": [{"role": "user", "content": redact(prompt)}], **extra})
        if reply.status_code != 200:
            raise self._refused(reply.status_code, reply.headers, reply.text)
        return "".join(b.get("text", "") for b in reply.json()["content"] if b["type"] == "text")

    async def search(self, question: str) -> str:
        return await self._once(question, tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}])

    async def ask_json(self, prompt: str, schema: dict) -> str:
        text = await self._once(prompt + "\n\nReply with JSON only, matching this schema:\n" + json.dumps(schema))
        return text[text.find("{"):text.rfind("}") + 1]


class Local:
    """Ollama on this laptop."""
    name, online = "Ollama", False
    room = 9000
    spare = True

    def __init__(self, settings: Settings):
        self.s = settings
        self.http = _client(settings.ollama_url, 150, connect=0.7)  # a slow laptop may need a while for the first word
        self.model = ""
        self.plain = False  # True for models that don't know the "think" switch
        self.alone: Callable[[], bool] = lambda: True  # is it the only brain for now?
        self.usual = 30.0   # seconds its last answer took
        self.loaded = False

    @property
    def label(self) -> str:
        return self.model or "no local model"

    async def find_model(self) -> str:
        want = self.s.model if self.s.model != "auto" else pick_model(psutil.virtual_memory().total)
        self.model = ""
        try:
            reply = await self.http.get("/api/tags")
            reply.raise_for_status()
        except (httpx.HTTPError, OSError) as exc:
            raise BrainError("My offline brain isn't running. It needs the Ollama app.", why="missing") from exc
        here = [m["name"] for m in reply.json().get("models", []) if not (m.get("remote_host") or m.get("remote_model") or is_cloud_model(m["name"]))]
        for name in ([want] if self.s.model != "auto" else [want, *LOCAL_CHOICES]):
            if name in here or f"{name}:latest" in here:
                self.model = name
                return name
        raise BrainError(f"My offline brain isn't downloaded yet. In a terminal, run: ollama pull {want}", why="missing")

    def _body(self, messages: list[dict], tools: list[dict], **extra) -> dict:
        self.loaded = True  # it takes up to 9 GB of memory, so it only stays while she really needs it
        body = {"model": self.model, "messages": messages, "keep_alive": "10m" if self.alone() else "2m", "options": {"num_ctx": self.s.context_tokens, "temperature": 0.3}, **extra}
        if tools:
            body["tools"] = tools
        if not self.plain:
            body["think"] = False
        return body

    async def release(self) -> None:
        """Give the memory back now, instead of after the usual wait."""
        if self.loaded and self.model:
            self.loaded = False
            try:
                await self.http.post("/api/generate", json={"model": self.model, "keep_alive": 0})
            except (httpx.HTTPError, OSError):
                pass

    async def warm_up(self, system: dict, tools: list[dict]) -> None:
        """Load the model and the fixed part of the prompt now, so the first real answer is quick."""
        body = self._body([system, {"role": "user", "content": "hi"}], tools, stream=False)
        body["options"]["num_predict"] = 1
        await self.http.post("/api/chat", json=body)

    async def chat(self, messages: list[dict], tools: list[dict], on_text: Callable[[str], None]) -> dict:
        if not self.model:
            await self.find_model()
        text, calls = "", []
        async with self.http.stream("POST", "/api/chat", json=self._body(fit(messages, self.room), tools, stream=True)) as reply:
            if reply.status_code != 200:
                problem = (await reply.aread()).decode("utf-8", "replace")
                if reply.status_code == 400 and not self.plain and "think" in problem:
                    self.plain = True
                    return await self.chat(messages, tools, on_text)
                raise BrainError(f"Ollama reported a problem: {problem[:160]}")
            async for line in reply.aiter_lines():
                if not line.strip():
                    continue
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise BrainError(f"Ollama reported a problem: {chunk['error'][:160]}")
                message = chunk.get("message") or {}
                if piece := message.get("content"):
                    text += piece
                    on_text(piece)
                calls += [_call(c["function"]["name"], c["function"].get("arguments")) for c in message.get("tool_calls") or []]
        return {"role": "assistant", "content": text, **({"tool_calls": calls} if calls else {})}

    async def ask_json(self, prompt: str, schema: dict) -> str:
        reply = await self.http.post("/api/chat", json=self._body([{"role": "user", "content": prompt}], [], stream=False, format=schema))
        return (reply.json().get("message") or {}).get("content", "") if reply.status_code == 200 else ""


def _reach(brain, exc: Exception) -> BrainError:
    """What a broken connection means, in words."""
    note(f"{brain.name} connection: {type(exc).__name__}: {str(exc)[:200]}")
    if not brain.online:
        return BrainError("My offline brain is taking too long on this laptop." if isinstance(exc, httpx.TimeoutException) else "My offline brain stopped answering.", busy=True, why="slow")
    if isinstance(exc, httpx.ReadTimeout):
        return BrainError(f"{brain.name} is taking too long to answer.", busy=True, why="slow")
    if "certificate" in str(exc).lower() or "ssl" in str(exc).lower():
        return BrainError(f"This network or an antivirus program is blocking a secure connection to {brain.name}.", busy=True, why="secure")
    return BrainError(f"I couldn't reach {brain.name}.", busy=True, why="network")


class Brains:
    """Picks the brain for each turn: online when there is internet and a key, otherwise local.
    If one fails before it has said anything, the next one takes over in the same turn."""

    def __init__(self, settings: Settings, keys: dict[str, str], urls: dict[str, str] | None = None):
        self.s, self.connected = settings, False
        self.local = Local(settings)
        self.local.alone = lambda: self.alone
        self.problems: dict[str, BrainError] = {}  # brain: what is wrong with it now
        self.failed_at: dict[str, float] = {}
        self.told = -600.0
        self.used = ""                             # which brain gave the last answer
        self.set_keys(keys, urls or {})

    def set_keys(self, keys: dict[str, str], urls: dict[str, str] | None = None) -> None:
        made = {"groq": lambda: Groq(self.s, keys["groq"], (urls or {}).get("groq", "")), "claude": lambda: Claude(self.s, keys["claude"], (urls or {}).get("claude", ""))}
        order = ["groq", "claude"] if self.s.provider == "auto" else [self.s.provider]
        self.remote = [made[name]() for name in order if keys.get(name) and looks_real(name, keys[name])]
        self.broken = [BrainError(f"The {KEYS[name][0]} key I have isn't a complete key.", why="key") for name in order if keys.get(name) and not looks_real(name, keys[name])]

    @property
    def online(self) -> bool:
        return self.s.online and self.connected

    @property
    def alone(self) -> bool:
        """Is the offline brain the one that answers for now? Not when an online one only needs a moment."""
        lasting = ("key", "credit", "day", "model")
        return not (self.online and any(b.name not in self.problems or self.problems[b.name].why not in lasting for b in self.remote))

    def ready(self) -> list:
        """Best first. One that couldn't be reached goes to the back for three minutes: some networks block one of them,
        and waiting for it in every turn would make her slow."""
        late = lambda b: b.name in self.problems and self.problems[b.name].why in ("network", "secure", "slow") and time.monotonic() - self.failed_at.get(b.name, 0) < 180
        return [*(sorted(self.remote, key=late) if self.online else []), self.local]

    @property
    def current(self):
        """The one that would answer now: the first without a known problem."""
        ready = self.ready()
        return next((b for b in ready if b.name not in self.problems), ready[0])

    async def _ask(self, brain, messages, tools, heard, said) -> dict:
        for attempt in (1, 2):
            try:
                return await brain.chat(messages, tools, heard)
            except (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError, httpx.PoolTimeout) as exc:
                if attempt == 2 or said():  # the line had gone stale: a new one usually works
                    raise _reach(brain, exc) from exc
            except (httpx.HTTPError, OSError) as exc:
                raise _reach(brain, exc) from exc
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                note(f"{brain.name} sent something unreadable: {type(exc).__name__}: {exc}")
                raise BrainError(f"{brain.name} sent an answer I couldn't read.", busy=True) from exc
        raise BrainError(f"I couldn't reach {brain.name}.", busy=True, why="network")

    async def chat(self, messages: list[dict], tools: list[dict], on_text: Callable[[str], None], on_wait: Callable[[str], None] = lambda text: None) -> dict:
        """on_wait gets a line to say when this will take longer than usual."""
        spoken = False

        def heard(piece: str) -> None:
            nonlocal spoken
            spoken = True
            on_text(piece)
        for again in (False, True):
            failed: list[BrainError] = list(self.broken) if self.online else []
            for brain in self.ready():
                if brain is self.local and failed and self.remote:
                    if all(e.why == "network" for e in failed):
                        self.connected = False  # the internet is gone. The link check will notice when it is back
                    try:
                        await self.local.find_model()
                    except BrainError as exc:
                        failed.append(exc)
                        break
                    if not again and min((e.wait for e in failed if e.why == "limit"), default=99) <= min(30, max(8, self.local.usual)):
                        break  # waiting a little beats loading a big model for a slow answer
                    if time.monotonic() - self.told > 600:  # once is enough
                        self.told = time.monotonic()
                        on_wait("My online brains aren't answering, so I'm using the offline one. It takes longer.")
                began = time.monotonic()
                try:
                    message = await self._ask(brain, messages, tools, heard, lambda: spoken)
                    self.problems.pop(brain.name, None)
                    self.used = brain.name
                    if brain is self.local:
                        self.local.usual = time.monotonic() - began
                    note(f"answered by {brain.label} in {time.monotonic() - began:.1f} s")
                    return message
                except BrainError as exc:
                    self.problems[brain.name], self.failed_at[brain.name] = exc, time.monotonic()
                    failed.append(exc)
                    if spoken:
                        raise
            wait = min((e.wait for e in failed if e.why == "limit"), default=99)
            if again or wait > 30:
                raise self._sum_up(failed)
            if wait > 3:
                on_wait(f"I've hit a limit. Give me {'a few' if wait < 8 else f'about {round(wait / 5 + 0.5) * 5}'} seconds.")
            await asyncio.sleep(wait + 0.3)
        raise BrainError("No brain is available.")

    @staticmethod
    def _sum_up(failed: list[BrainError]) -> BrainError:
        """Every reason, once, and what would help."""
        online = [str(e) for e in failed if e.why != "missing"]
        missing = next((str(e) for e in failed if e.why == "missing"), "")
        whys = {e.why for e in failed}
        if not online:
            return BrainError(missing or "No brain is available.", why="missing")
        help_ = ("Run setup again to enter a new key." if whys <= {"key", "missing"} else
                 "Add credit at platform dot claude dot com. A Claude subscription doesn't include it." if "credit" in whys and not whys & {"limit"} else "")
        return BrainError(" ".join(["I can't answer that right now.", *dict.fromkeys(online), help_, "And there's no offline brain on this laptop yet." if missing else ""]).replace("  ", " ").strip(), why=failed[0].why)

    async def search(self, question: str) -> str:
        last = None
        for brain in self.remote if self.online else []:
            try:
                return await brain.search(question)
            except BrainError as exc:
                last = exc
            except (httpx.HTTPError, OSError, KeyError, ValueError) as exc:
                last = _reach(brain, exc)
        last = last or next(iter(self.broken), None)
        if last:
            raise BrainError(f"I couldn't search the web. {last}", why=last.why)
        raise BrainError("Web answers need an online brain. Run setup to add a Groq or Claude key.")

    async def at_home(self, messages: list[dict], on_text: Callable[[str], None] = lambda piece: None) -> str:
        """An answer from the offline brain, whatever else is available, for things that must not leave this laptop."""
        await self.local.find_model()
        began, spoken = time.monotonic(), []

        def heard(piece: str) -> None:
            spoken.append(piece)
            on_text(piece)
        reply = await self._ask(self.local, messages, [], heard, lambda: bool(spoken))
        note(f"answered at home by {self.local.label} in {time.monotonic() - began:.1f} s")
        return re.sub(r"[*#`]+", "", reply["content"]).strip()

    async def ask_json(self, prompt: str, schema: dict) -> str:
        return await self.current.ask_json(prompt, schema)

    async def reachable(self) -> bool:
        """Is there internet? Tries a service she uses anyway, so no extra company learns about it."""
        for host in ("api.groq.com", "api.anthropic.com", "api.open-meteo.com"):
            try:
                _, writer = await asyncio.wait_for(asyncio.open_connection(host, 443), 2.5)
                writer.close()
                return True
            except (OSError, asyncio.TimeoutError):
                continue
        return False

    async def check(self) -> list[tuple[str, bool, str]]:
        """Ask every brain one short question for real. (name, works, what to say)"""
        out = [("Key", False, str(e) + " Run setup again and paste it with a right-click.") for e in self.broken]
        for brain in self.ready():
            began = time.monotonic()
            try:
                if brain is self.local:
                    await self.local.find_model()
                await self._ask(brain, [{"role": "system", "content": "Answer in one word."}, {"role": "user", "content": "Say ready."}], [], lambda piece: None, lambda: True)
                self.problems.pop(brain.name, None)
                out.append((brain.name, True, f"{brain.label}, answered in {time.monotonic() - began:.1f} seconds"))
            except BrainError as exc:
                self.problems[brain.name] = exc
                out.append((brain.name, False, str(exc)))
        return out

    async def try_key(self) -> tuple[bool, str]:
        """For setup: does this one key work?"""
        if not self.s.online or not await self.reachable():
            return True, "there's no internet right now, so I couldn't test it."
        self.connected = True
        try:
            began = time.monotonic()
            await self._ask(self.remote[0], [{"role": "system", "content": "Answer in one word."}, {"role": "user", "content": "Say ready."}], [], lambda piece: None, lambda: True)
            return True, f"it works, and answered in {time.monotonic() - began:.1f} seconds."
        except BrainError as exc:
            return False, f"{exc}" + (" Add some at https://platform.claude.com/settings/billing" if exc.why == "credit" else "")
