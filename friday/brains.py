"""Four brains behind one interface.

  Groq     online, very fast
  Nvidia   online, many questions a day, but its free trial learns from what it reads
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

from . import netguard
from .notes import note

from .config import Settings, is_cloud_model, pick_model

KEEP_FREE = 0.12  # of the memory. Windows and your own programs need that much to stay quick
LOCAL_CHOICES = ["qwen3.5:9b", "qwen3.5:4b", "qwen3.5:2b", "qwen3:8b", "qwen3:4b", "gemma4:e4b", "llama3.1:8b", "llama3.2:3b"]
SECRETS = re.compile(
    r"sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}|\bAQ\.[\w-]{20,}|nvapi-[\w-]{20,}|xox[abpr]-[\w-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}"
    r"|\b(?:\d[ -]?){15}\d\b|\b[2-9]\d{3} ?\d{4} ?\d{4}\b|\b[A-Z]{5}\d{4}[A-Z]\b"
    r"|(?i:\b(?:password|passwd|secret|api[_-]?key|access[_-]?token)\b\s*[=:]\s*)\S{6,}")


KEYS = {"groq": ("Groq", re.compile(r"gsk_[\x21-\x7e]+")), "nvidia": ("Nvidia", re.compile(r"nvapi-[\w-]{20,}")), "claude": ("Claude", re.compile(r"sk-ant-[\x21-\x7e]+"))}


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


VEILED = "(This is private and stays on the laptop, so you can't see it. They have heard it. If they ask about it, use the tool again.)"


def veiled(messages: list[dict]) -> list[dict]:
    """For a brain whose maker learns from what it reads: the same conversation without what came from their files,
    apps, lists and memories. Those messages carry the mark "own"."""
    out = []
    for m in messages:
        if m.get("own"):
            m = {**m, "content": VEILED}
            if m.get("tool_calls"):
                m["tool_calls"] = [{**c, "function": {**c["function"], "arguments": {}}} for c in m["tool_calls"]]
        out.append(m)
    return out


def _newest(messages: list[dict]) -> int:
    """Where the last thing the user said is."""
    return max((i for i, m in enumerate(messages) if m["role"] == "user"), default=-1)


def plain_form(form) -> dict:
    """A tool's form in words every service knows. Apps describe theirs with many more, and some services refuse a whole request over one they don't know."""
    form = form if isinstance(form, dict) else {}
    for key in ("anyOf", "oneOf", "allOf"):
        if options := [o for o in form.get(key) or [] if isinstance(o, dict) and o.get("type") != "null"]:
            form = {**options[0], **{k: v for k, v in form.items() if k != key}}
    kind = form.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), None)
    kind = kind or ("object" if "properties" in form else "array" if "items" in form else "string")
    out: dict = {"type": kind}
    if form.get("description"):
        out["description"] = str(form["description"])
    if kind == "string" and (allowed := [str(e) for e in form.get("enum") or [] if e not in (None, "")]):
        out["enum"] = allowed
    if kind == "array":
        out["items"] = plain_form(form.get("items"))
    if kind == "object" and (fields := {k: plain_form(v) for k, v in (form.get("properties") or {}).items()}):
        out["properties"] = fields
        if needed := [r for r in form.get("required") or [] if r in fields]:
            out["required"] = needed
    return out


def _error(problem: str) -> dict:
    """What a service says went wrong."""
    try:
        told = json.loads(problem)
        return dict(told.get("error", told))
    except (ValueError, TypeError, AttributeError):
        return {}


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
                             verify=trust() if url.startswith("https") else ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))  # on this laptop there are no certificates, so none are read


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


def rescued(error: dict) -> list[dict]:
    """The calls in an answer that Groq threw away.

    It refuses the whole answer when the brain names a tool that wasn't in its list, or gets one word of a form
    wrong. What the brain wanted is in the refusal. She checks every call herself before anything happens, so
    she can take it from there, instead of paying for the question again."""
    if error.get("code") != "tool_use_failed":
        return []
    try:
        made = json.loads(error.get("failed_generation") or "", strict=False)
        return [_call(c["name"], c.get("arguments") or c.get("parameters")) for c in (made if isinstance(made, list) else [made]) if isinstance(c.get("name"), str)]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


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
        self.answered = ""                     # which one gave the last answer
        self.saving = False                    # another brain can chat, so one model that can search the web is kept for that

    @property
    def label(self) -> str:
        return f"{self.name}, {self._model().split('/')[-1]}"

    def _chatting(self) -> list[str]:
        """The models for talking. Only two of Groq's can search the web, and an evening of chat used both up, so the last of them is saved."""
        searching = [m for m in self.models if "gpt-oss" in m]
        return [m for m in self.models if not (self.saving and len(searching) > 1 and m == searching[-1])]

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
            m = {k: v for k, v in m.items() if k not in ("tool_name", "own", "past")}
            m["content"] = redact(m.get("content") or "")
            if m.get("tool_calls"):
                m["tool_calls"] = [{"id": c["id"], "type": "function", "function": {"name": c["function"]["name"], "arguments": json.dumps(c["function"]["arguments"])}} for c in m["tool_calls"]]
            out.append(m)
        return out

    @staticmethod
    def _effort(model: str) -> dict:
        return {"reasoning_effort": "low", "include_reasoning": False} if "gpt-oss" in model else {"reasoning_effort": "none"} if "qwen3" in model else {}

    @staticmethod
    def _tools(tools: list[dict]) -> list[dict]:
        return tools

    def _extras(self, model: str) -> dict:
        return {"max_completion_tokens": 900, "temperature": 0.3, **self._effort(model)}

    def _refused(self, model: str, status: int, head, problem: str) -> BrainError:
        """Turn Groq's answer into something she can say, and remember when this model may be asked again."""
        try:
            text = json.loads(problem)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            text = problem
        reason = re.sub(r"org_\w+", "(account)", redact(text))[:300]
        note(f"Groq {model} refused: {status} {reason}")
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
        elif '"tool_use_failed"' in problem:
            return BrainError("Groq garbled an answer.", busy=True, why="garbled", wait=0.5)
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
                                "minute": int(head.get("x-ratelimit-limit-tokens", 8000)), "at": time.time()}
        except (KeyError, ValueError):
            pass

    def _short_of(self, model: str, size: int) -> float:
        """Seconds until this model has room for a request of about this many tokens. 0 when it has room now."""
        if not (left := self.left.get(model)):
            return 0.0
        each = max(left["minute"], 1) / 60  # it comes back bit by bit, not all at once after a minute
        missing = min(size, left["minute"]) - left["tokens"] - (time.time() - left["at"]) * each
        return max(0.0, missing / each)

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
            model = next((m for m in self._chatting() if m not in tried and self.rest.get(m, 0) <= time.time() and not self._short_of(m, size)), None)
            if model is None:
                if last and last.why == "model" and not self.looked:
                    await self._look()
                    continue
                break
            tried.add(model)
            body = {"model": model, "messages": small, "stream": True, **self._extras(model)}
            if tools:
                body["tools"] = self._tools(tools)
            try:
                return await self._stream(body, on_text)
            except BrainError as exc:
                last = exc
                if not exc.busy or exc.why == "garbled" and len(tried) > 1:
                    raise
                if exc.why == "large" and len(small) > 2:  # once more with only what was just said
                    small = self._messages(fit(messages, 1500))
                    tried.discard(model)
        # Nothing left to ask. Say what is wrong and how soon it will pass.
        waits = {m: max(self.rest.get(m, 0) - time.time(), self._short_of(m, size)) for m in self._chatting()}
        soonest = min(waits.values(), default=0)
        if last is None:
            last = self.why.get(min(waits, key=lambda m: waits[m]))
        if soonest > 0 and (last is None or last.why in ("limit", "day")):
            day = soonest > 600 or (last is not None and last.why == "day")
            last = BrainError(f"{self.name}'s free limit for today is used up." if day else f"{self.name} has reached its limit for this minute.", busy=True, why="day" if day else "limit", wait=soonest)
        raise last or BrainError(f"{self.name} has reached its limit for this minute.", busy=True, why="limit", wait=20)

    async def _stream(self, body: dict, on_text) -> dict:
        text, parts = "", {}
        async with self.http.stream("POST", "/chat/completions", json=body, headers=self.head) as reply:
            self._count(body["model"], reply.headers)
            self.answered = body["model"].split("/")[-1]
            if reply.status_code != 200:
                problem = (await reply.aread()).decode("utf-8", "replace")
                if calls := rescued(_error(problem)):
                    note(f"kept what {self.answered} wanted, {len(calls)} call")
                    return {"role": "assistant", "content": "", "tool_calls": calls}
                raise self._refused(body["model"], reply.status_code, reply.headers, problem)
            async for line in reply.aiter_lines():
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                chunk = json.loads(line[5:])
                if chunk.get("error"):
                    if calls := rescued(chunk["error"]):
                        note(f"kept what {self.answered} wanted, {len(calls)} call")
                        return {"role": "assistant", "content": text, "tool_calls": calls}
                    garbled = chunk["error"].get("code") == "tool_use_failed"
                    note(f"{self.name} stopped midway: {str(chunk['error'].get('code'))[:40]} {redact(str(chunk['error'].get('message')))[:160]}")
                    raise BrainError(f"{self.name} garbled an answer." if garbled else f"{self.name} stopped in the middle of an answer.", busy=not text, why="garbled" if garbled else "other", wait=0.5)
                delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
                if piece := delta.get("content"):
                    text += piece
                    on_text(piece)
                for c in delta.get("tool_calls") or []:
                    part = parts.setdefault(c.get("index") or 0, {"id": "", "name": "", "args": ""})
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


class Nvidia(Groq):
    """NVIDIA's free trial, spoken to the way Groq is: up to 40 requests a minute and 10,000 a day for each model (December
    2026). NVIDIA may improve its products with what is sent there, AI models included, so she keeps back what is private
    (see veiled)."""
    name, online, url = "Nvidia", True, "https://integrate.api.nvidia.com/v1"
    HOST = "integrate.api.nvidia.com"
    room = 16000
    learns, spare = True, False
    CHOICES = ("nvidia/nemotron-3.5-lightning-30b-a3b", "z-ai/glm-5.3-flash", "nvidia/nemotron-3.5-bolt-e4b")  # fast, free, and able to use tools

    def __init__(self, settings: Settings, key: str, url: str = ""):
        super().__init__(settings, key, url)
        self.models = [settings.nvidia_model, *(m for m in self.CHOICES if m != settings.nvidia_model)]
        self.again: dict[str, int] = {}  # model: refusals since its last answer
        self.plain: set[str] = set()     # models that don't know the switch for thinking less
        self.proved = False              # has this key worked since she started?

    @staticmethod
    def _tools(tools: list[dict]) -> list[dict]:
        return [{"type": "function", "function": {"name": t["function"]["name"], "description": t["function"]["description"],
                                                  "parameters": {"properties": {}, **plain_form(t["function"].get("parameters"))}}} for t in tools]

    def _extras(self, model: str) -> dict:
        """Thinking first makes a voice wait, so it is switched off, or low where it can't be."""
        if model in self.plain:
            return {"max_tokens": 2000, "temperature": 0.3}
        if "nemotron" in model:
            return {"max_tokens": 900, "temperature": 0.3, "chat_template_kwargs": {"enable_thinking": False}}
        return {"max_tokens": 2000, "temperature": 0.3, **({"reasoning_effort": "low"} if "glm" in model else {})}

    async def _stream(self, body: dict, on_text) -> dict:
        message = await super()._stream(body, on_text)
        self.again.pop(body["model"], None)
        self.proved = True
        return message

    def _refused(self, model: str, status: int, head, problem: str) -> BrainError:
        error = _error(problem)
        text = error.get("message") or error.get("detail") or problem
        if isinstance(text, list):  # which field was wrong. What was in it are your words, and those don't belong in the log
            text = "; ".join(f"{'.'.join(map(str, d.get('loc', [])))}: {d.get('msg')}" for d in text[:4] if isinstance(d, dict))
        note(f"Nvidia {model} refused: {status} {redact(str(text))[:300]}")
        everywhere = None
        if status == 401 or status == 403 and not self.proved:
            everywhere = BrainError("Nvidia didn't accept the key.", why="key", wait=3600)
        elif status == 402:
            everywhere = BrainError("Nvidia's free credits are used up.", why="blocked", wait=6 * 3600)
        if everywhere:  # that holds for every model, and asking again with each question changes nothing
            self.rest.update({m: time.time() + everywhere.wait for m in self.models})
            self.why.update({m: everywhere for m in self.models})
            return everywhere
        self.again[model] = self.again.get(model, 0) + 1
        if status == 429:  # also when many others are using it
            wait = 600 if self.again[model] > 2 else _seconds(head.get("retry-after", "")) or 20
            exc = BrainError("Nvidia has reached its limit for this minute.", busy=True, why="limit", wait=wait)
        elif status in (403, 404, 410):  # they are retired after some months
            exc = BrainError("Nvidia no longer offers that model.", busy=True, why="model", wait=86400)
        elif status >= 500:
            exc = BrainError("Nvidia is having trouble right now.", busy=True, wait=30)
        else:
            exc = BrainError("Nvidia couldn't handle that request.", busy=True, wait=3600)
            if self.again[model] < 3:  # perhaps it was the switch, or only this one question
                self.plain.add(model)
                return exc
        self.rest[model], self.why[model] = time.time() + exc.wait, exc
        return exc

    async def _look(self) -> None:
        self.looked = True
        reply = await self.http.get("/models", headers=self.head)
        if reply.status_code == 200:
            here = [m["id"] for m in reply.json().get("data", [])]
            usable = [m for m in here if re.search(r"nemotron-[\d.]+-(?:lightning|nano|super|bolt)|glm-[\d.]+-flash|minimax.*flash|gpt-oss|qwen", m) and not re.search(r"embed|guard|omni|-vl|safety|coder", m)]
            self.models += [m for m in usable if m not in self.models][:3]

    async def search(self, question: str) -> str:
        raise BrainError("Nvidia can't search the web for me.")

    async def ask_json(self, prompt: str, schema: dict) -> str:
        model = self._model()
        body = {"model": model, "messages": [{"role": "user", "content": redact(prompt)}], **self._extras(model),
                "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}}}
        reply = await self.http.post("/chat/completions", json=body, headers=self.head, timeout=httpx.Timeout(5, read=30))
        if reply.status_code != 200:
            raise self._refused(model, reply.status_code, reply.headers, reply.text)
        return reply.json()["choices"][0]["message"].get("content") or ""


class Claude:
    name, online, url = "Claude", True, "https://api.anthropic.com"
    room = 30000

    @property
    def spare(self) -> bool:
        return self.rest <= time.time()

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
            exc = BrainError("Your Claude key has no API credit.", busy=True, why="credit", wait=6 * 3600)  # nobody buys credit between two sentences. "Check yourself" asks again at once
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
    room = 4000  # a laptop reads about 40 tokens a second, so every hundred words of talk before are three seconds of waiting
    spare = True

    def __init__(self, settings: Settings):
        self.s = settings
        self.http = _client(settings.ollama_url, 150, connect=0.7)  # a slow laptop may need a while for the first word
        self.model = ""
        self.plain = False  # True for models that don't know the "think" switch
        self.alone: Callable[[], bool] = lambda: True  # is it the only brain for now?
        self.usual = 30.0   # seconds its last answer took
        self.loaded = False
        self.passed = ("", 0.0)            # the one that fitted, and when
        self.sizes: dict[str, float] = {}  # the ones on this laptop, and how much memory each takes

    @property
    def label(self) -> str:
        return self.model or "no local model"

    async def make_room(self) -> None:
        """Before it is loaded: does it fit? A laptop whose memory is full gets slow in everything, so then a
        smaller one is used, or none, and she says why."""
        want = await self.find_model()
        if self.passed[0] == want and time.monotonic() - self.passed[1] < 90:
            return  # it is on its way into the memory, or has just been used
        try:
            running = [m.get("name") for m in (await self.http.get("/api/ps")).json().get("models", [])]
        except (httpx.HTTPError, OSError, ValueError):
            running = []
        if want in running:
            self.passed = want, time.monotonic()
            return
        memory = psutil.virtual_memory()
        spare = memory.available - memory.total * KEEP_FREE
        if self.sizes.get(want, 0) <= spare:
            self.passed = want, time.monotonic()
            return
        for name in LOCAL_CHOICES[LOCAL_CHOICES.index(want) + 1:] if self.s.model == "auto" and want in LOCAL_CHOICES else []:
            if 0 < self.sizes.get(name, 0) <= spare:
                self.model, self.passed = name, (name, time.monotonic())
                return
        note(f"offline brain left out, memory {memory.percent:.0f}% full")
        raise BrainError(f"My offline brain needs about {self.sizes[want] / 1e9:.0f} gigabytes of memory, and that would fill your laptop. Close something big, like your browser, and ask me again.", why="memory")

    async def find_model(self) -> str:
        want = self.s.model if self.s.model != "auto" else pick_model(psutil.virtual_memory().total)
        self.model = ""
        try:
            reply = await self.http.get("/api/tags")
            reply.raise_for_status()
        except (httpx.HTTPError, OSError) as exc:
            raise BrainError("My offline brain isn't running. It needs the Ollama app.", why="missing") from exc
        here = [m["name"] for m in reply.json().get("models", []) if not (m.get("remote_host") or m.get("remote_model") or is_cloud_model(m["name"]))]
        self.sizes = {m["name"].removesuffix(":latest"): m["size"] + 5e8 for m in reply.json().get("models", []) if m.get("size")}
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
            self.loaded, self.passed = False, ("", 0.0)
            try:
                await self.http.post("/api/generate", json={"model": self.model, "keep_alive": 0})
            except (httpx.HTTPError, OSError):
                pass

    async def warm_up(self, system: dict, tools: list[dict]) -> None:
        """Load the model and the fixed part of the prompt now, so the first real answer is quick."""
        await self.make_room()
        body = self._body([system, {"role": "user", "content": "hi"}], tools, stream=False)
        body["options"]["num_predict"] = 1
        await self.http.post("/api/chat", json=body)

    async def chat(self, messages: list[dict], tools: list[dict], on_text: Callable[[str], None]) -> dict:
        await self.make_room()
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
        await self.make_room()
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
        self.lighter = lambda messages, tools: (messages, tools)  # what the offline brain gets to read instead
        self.careful = lambda messages: messages   # the same request without what they let her remember, for a brain that learns
        self.learning = False                      # was the last answer from one that learns?
        self.trouble: Callable[[str, BrainError], None] = lambda name, exc: None  # so she can say later what keeps getting in the way
        self.set_keys(keys, urls or {})

    def set_keys(self, keys: dict[str, str], urls: dict[str, str] | None = None) -> None:
        made = {"groq": lambda: Groq(self.s, keys["groq"], (urls or {}).get("groq", "")),
                "nvidia": lambda: Nvidia(self.s, keys["nvidia"], (urls or {}).get("nvidia", "")), "claude": lambda: Claude(self.s, keys["claude"], (urls or {}).get("claude", ""))}
        order = ["groq", "nvidia", "claude"] if self.s.provider == "auto" else [self.s.provider]
        wanted = "nvidia" in order and looks_real("nvidia", keys.get("nvidia") or "")
        netguard.allow_app("nvidia", (Nvidia.HOST,) if wanted else ())  # without a key her network gate stays closed for it
        self.remote = [made[name]() for name in order if keys.get(name) and looks_real(name, keys[name])]
        self.broken = [BrainError(f"The {KEYS[name][0]} key I have isn't a complete key.", why="key") for name in order if keys.get(name) and not looks_real(name, keys[name])]

    @property
    def online(self) -> bool:
        return self.s.online and self.connected

    @property
    def alone(self) -> bool:
        """Is the offline brain the one that answers for now? Not when an online one only needs a moment."""
        lasting = ("key", "credit", "day", "model", "blocked")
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
        newest = _newest(messages)
        private = any(m.get("own") for m in messages[newest + 1:]) or newest >= 0 and bool(messages[newest].get("past"))  # what a tool has just found for this question, or a question about your earlier talks
        for patience in (45, 20, 0):  # seconds a limit may last to be waited for, the first time, the second, and never a third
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
                    if self._soon(failed) <= patience:
                        break  # waiting a little beats filling the memory with a big model for a slow answer
                    if time.monotonic() - self.told > 600:  # once is enough
                        self.told = time.monotonic()
                        on_wait(f"{next((str(e) for why in ('private', 'day') for e in failed if e.why == why), 'My online brains are not answering.')} So I'm using my offline one, which takes longer.")
                learns = getattr(brain, "learns", False)
                if learns and private:
                    failed.append(BrainError(f"{brain.name} doesn't get to see what is yours.", busy=True, why="private"))
                    continue
                if type(brain) is Groq:
                    brain.saving = any(b is not brain and b.name not in self.problems and not (private and getattr(b, "learns", False)) for b in self.remote)
                began = time.monotonic()
                try:
                    message = await self._ask(brain, *(self.lighter(messages, tools) if brain is self.local else (veiled(self.careful(messages)) if learns else messages, tools)), heard, lambda: spoken)
                    self.problems.pop(brain.name, None)
                    self.used, self.learning = brain.name, learns
                    if brain is self.local:
                        self.local.usual = time.monotonic() - began
                    note(f"answered by {brain.name + ', ' + brain.answered if getattr(brain, 'answered', '') else brain.label} in {time.monotonic() - began:.1f} s")
                    return message
                except BrainError as exc:
                    self.problems[brain.name], self.failed_at[brain.name] = exc, time.monotonic()
                    failed.append(exc)
                    self.trouble(brain.name, exc)
                    if spoken:
                        raise
            wait = self._soon(failed)
            if wait > patience:
                raise self._sum_up(failed)
            note(f"waiting {wait:.0f} s for a limit to pass")
            await asyncio.sleep(wait + 0.3)
        raise BrainError("No brain is available.")

    @staticmethod
    def _soon(failed: list[BrainError]) -> float:
        """Seconds until an online brain can be asked again, or a day when only time or you can help."""
        return min((e.wait for e in failed if e.why in ("limit", "garbled")), default=86400)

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
        for brain in [b for b in self.remote if not isinstance(b, Nvidia)] if self.online else []:
            try:
                return await brain.search(question)
            except BrainError as exc:
                last = exc if last is None or exc.why == "limit" else last  # a limit passes, so that is the one worth knowing
            except (httpx.HTTPError, OSError, KeyError, ValueError) as exc:
                last = last or _reach(brain, exc)
        last = last or next(iter(self.broken), None)
        if last:
            raise BrainError(f"I couldn't search the web. {last}", why=last.why, wait=last.wait)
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

    async def ask_json(self, prompt: str, schema: dict, own: bool = False) -> str:
        """own: there is something in it from what they let her remember."""
        brain = self.current
        if own and getattr(brain, "learns", False):
            brain = next((b for b in self.ready() if not getattr(b, "learns", False)), self.local)
        return await brain.ask_json(prompt, schema)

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
                elif isinstance(brain, Claude):
                    brain.rest = 0.0  # they may have bought credit
                elif isinstance(brain, Nvidia):
                    brain.rest.clear()  # nor should an old refusal be the answer to "check yourself"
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
        if not self.remote:
            return True, f"her settings say to use only {self.s.provider.title()}, so she won't use this one yet."
        self.connected = True
        try:
            began = time.monotonic()
            await self._ask(self.remote[0], [{"role": "system", "content": "Answer in one word."}, {"role": "user", "content": "Say ready."}], [], lambda piece: None, lambda: True)
            return True, f"it works, and answered in {time.monotonic() - began:.1f} seconds."
        except BrainError as exc:
            return False, f"{exc}" + (" Add some at https://platform.claude.com/settings/billing" if exc.why == "credit" else "")
