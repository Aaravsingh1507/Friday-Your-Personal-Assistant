import atexit
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(tempfile.mkdtemp(prefix="friday-test-"))
atexit.register(shutil.rmtree, ROOT, True)
os.environ["HOME"] = os.environ["USERPROFILE"] = str(ROOT)
os.environ["FRIDAY_HOME"] = str(ROOT / ".friday")
os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"  # never touch the real keychain
sys.path[:0] = [str(Path(__file__).parent.parent), str(Path(__file__).parent)]


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A fresh home folder with Downloads and Documents, and a fresh data folder."""
    from friday import config, connect, ears, growth, models, notes, online, policy, tools

    for name in ("Downloads", "Documents", "Private", "projects"):
        (tmp_path / name).mkdir()
    data = tmp_path / ".friday"
    for module in (config, policy, tools, online, connect, models, ears, growth):
        for attr, value in {"DATA_DIR": data, "WORKSPACE": data / "workspace", "TRASH": data / "trash", "MODELS_DIR": data / "models",
                            "SETTINGS_FILE": data / "settings.json"}.items():
            if hasattr(module, attr):
                monkeypatch.setattr(module, attr, value)
    monkeypatch.setattr(notes, "LOG", data / "friday.log")
    config.ensure_dirs()
    return tmp_path


@pytest.fixture
def settings(home):
    from friday.config import Settings

    return Settings(allowed_folders=[str(home / "Downloads"), str(home / "Documents")], project_folders=[str(home / "projects")], voice="system", news=False)  # no test reads a real news site


@pytest.fixture
def paper():
    """The news sites, on this laptop. pages: what each of them sends. asked: which page was asked for, and with what."""
    def get(h):
        name = h.path.rsplit("/", 1)[-1]
        server.asked.append((name, dict(h.headers)))
        page = server.pages.get(name)
        if page is None:
            return h.reply(b"no", 404)
        if h.headers.get("If-None-Match") == f'"{len(page)}"':
            return h.reply(b"", 304)
        h.reply(page if isinstance(page, bytes) else page.encode(), 200, ETag=f'"{len(page)}"')
    server = serve(get, lambda h, body: h.reply({}, 404))
    server.asked, server.pages, server.url = [], {}, f"http://127.0.0.1:{server.server_port}"
    yield server
    server.shutdown()


@pytest.fixture
def store(home):
    from friday.store import Store

    s = Store(home / ".friday")
    yield s
    s.close()


def serve(do_get, do_post):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args): ...

        def reply(self, data, code=200, **headers):
            data = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            for k, v in headers.items():
                self.send_header(k.replace("_", "-"), v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            do_get(self)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            body["_headers"] = dict(self.headers)
            do_post(self, body)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class Fake:
    """A stand-in for a brain. script: what it answers, a string or a list of (tool, arguments)."""

    def __init__(self):
        self.script, self.requests, self.facts, self.found, self.status = [], [], [], "", 200
        self.models = [{"name": "qwen3.5:4b"}]
        self.message, self.wait, self.delay = "no", 40, 0.0
        self.summed = None  # what it makes of the news
        self.delay_words = 0.0
        self.running: list | None = None  # what Ollama has in memory now. None: whatever it has at all
        self.server = serve(lambda h: h.reply({"models": self.running if self.running is not None and h.path == "/api/ps" else self.models, "data": []}), self._post)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def next(self):
        return self.script.pop(0) if self.script else "Okay."


class FakeOllama(Fake):
    def _post(self, h, body):
        if body.get("format"):
            return h.reply({"message": {"content": json.dumps({"facts": self.facts})}})
        if not body.get("stream"):
            return h.reply({"message": {"content": ""}, "done": True})
        self.requests.append(body)
        reply = self.next()
        lines = [{"message": {"content": w}} for w in reply.split(" ")] if isinstance(reply, str) else [
            {"message": {"content": "", "tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in reply]}}]
        if isinstance(reply, str):
            lines = [{"message": {"content": (" " if i else "") + w}} for i, w in enumerate(reply.split(" "))]
        lines = [json.dumps(x).encode() + b"\n" for x in [*lines, {"message": {"content": ""}, "done": True}]]
        if not self.delay_words:
            return h.reply(b"".join(lines))
        h.send_response(200)
        h.send_header("Content-Length", str(sum(map(len, lines))))
        h.end_headers()
        for line in lines:  # a slow laptop: one word at a time
            time.sleep(self.delay_words)
            h.wfile.write(line)
            h.wfile.flush()


class FakeGroq(Fake):
    def _post(self, h, body):
        self.requests.append(body)
        time.sleep(self.delay)
        status = self.status(body) if callable(self.status) else self.status
        if status != 200:
            return h.reply({"error": {"message": self.message}}, status, retry_after=str(self.wait))
        if any(t.get("type") == "browser_search" for t in body.get("tools", [])):
            return h.reply({"choices": [{"message": {"content": self.found}}]})
        if body.get("response_format"):
            return h.reply({"choices": [{"message": {"content": json.dumps(self.summed if "news headlines" in json.dumps(body["messages"]) else {"facts": self.facts})}}]})
        reply, out = self.next(), []
        if isinstance(reply, dict):  # it stops in the middle
            return h.reply(b"data: " + json.dumps(reply).encode() + b"\n\n")
        if isinstance(reply, str):
            out = [{"content": (" " if i else "") + w} for i, w in enumerate(reply.split(" "))]
        else:
            for i, (n, a) in enumerate(reply):
                a = json.dumps(a)
                out += [{"tool_calls": [{"index": i, "id": f"id{len(self.requests)}{i}", "function": {"name": n, "arguments": a[:6]}}]},
                        {"tool_calls": [{"index": i, "function": {"arguments": a[6:]}}]}]
        h.reply("".join("data: " + json.dumps({"choices": [{"delta": d}]}) + "\n\n" for d in out).encode() + b"data: [DONE]\n\n")


class FakeNvidia(FakeGroq):
    """As strict as NVIDIA's pages say: a field a model doesn't know is refused, and so are retired models. Errors look like the real ones."""
    KNOWN = {"model", "messages", "tools", "stream", "max_tokens", "temperature", "response_format"}
    retired: tuple = ()

    def _post(self, h, body):
        head = body["_headers"]
        odd = {k for k in body if k != "_headers"} - self.KNOWN - ({"chat_template_kwargs"} if "nemotron" in body["model"] else {"reasoning_effort"} if "glm" in body["model"] else set())
        odd |= {k for m in body["messages"] for k in m} - {"role", "content", "tool_calls", "tool_call_id"}
        odd |= {"parameters" for t in body.get("tools", []) if "properties" not in t["function"]["parameters"]}
        status = self.status(body) if callable(self.status) else self.status
        if not head["Authorization"].startswith("Bearer nvapi-"):
            status, self.message = 403, "Authorization failed"
        elif body["model"] in self.retired:
            self.requests.append(body)
            return h.reply({"type": "about:blank", "title": "Gone", "status": 410, "detail": f"The model '{body['model']}' has reached its end of life"}, 410)
        elif odd and status == 200:
            self.requests.append(body)
            return h.reply({"detail": [{"type": "extra_forbidden", "loc": ["body", *sorted(odd)], "msg": "Extra inputs are not permitted", "input": body["messages"][-1]["content"]}]}, 422)
        if status != 200:
            self.requests.append(body)
            return h.reply({"status": status, "title": "Refused", "detail": self.message}, status, retry_after=str(self.wait))
        super()._post(h, body)


class FakeClaude(Fake):
    def _post(self, h, body):
        self.requests.append(body)
        if self.status != 200:
            return h.reply({"type": "error", "error": {"type": "x", "message": self.message}}, self.status)
        if not body.get("stream"):
            return h.reply({"content": [{"type": "server_tool_use", "id": "s", "name": "web_search", "input": {}}, {"type": "text", "text": self.found}]})
        reply = self.next()
        if isinstance(reply, str):
            out = [{"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}]
            out += [{"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": (" " if i else "") + w}} for i, w in enumerate(reply.split(" "))]
        else:
            out = []
            for i, (n, a) in enumerate(reply):
                a = json.dumps(a)
                out += [{"type": "content_block_start", "index": i, "content_block": {"type": "tool_use", "id": f"tu{len(self.requests)}{i}", "name": n, "input": {}}},
                        *({"type": "content_block_delta", "index": i, "delta": {"type": "input_json_delta", "partial_json": p}} for p in (a[:6], a[6:])), {"type": "content_block_stop", "index": i}]
        h.reply("".join(f"event: {x['type']}\ndata: {json.dumps(x)}\n\n" for x in [{"type": "message_start", "message": {}}, *out, {"type": "message_stop"}]).encode())


def _fixture(kind):
    @pytest.fixture
    def make():
        fake = kind()
        yield fake
        fake.server.shutdown()
    return make


ollama, groq, claude, nvidia = _fixture(FakeOllama), _fixture(FakeGroq), _fixture(FakeClaude), _fixture(FakeNvidia)
