"""Talks to a Friday that is already running on this laptop, or to the small ear that waits after a goodbye: call her, or ask her to stop.
Plain Python only, so setup can use it before anything is installed."""
from __future__ import annotations

import base64
import json
import os
import socket
import struct
import time
from pathlib import Path


def data_dir() -> Path:
    return Path(os.environ.get("FRIDAY_HOME") or Path.home() / ".friday").resolve()


def _port() -> int:
    try:
        return int(json.loads((data_dir() / "settings.json").read_text("utf-8")).get("port", 4774))
    except (OSError, ValueError):
        return 4774


def running(port: int | None = None) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port or _port())) == 0


def _frame(message: dict) -> bytes:
    data, mask = json.dumps(message).encode(), os.urandom(4)
    head = struct.pack("!BB", 0x81, 0x80 | len(data)) if len(data) < 126 else struct.pack("!BBH", 0x81, 0x80 | 126, len(data))
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data))


def tell(kind: str) -> bool:
    """Send one message with this session's secret, which only your own account can read."""
    port = _port()
    try:
        token = (data_dir() / "session").read_text().strip()
        with socket.create_connection(("127.0.0.1", port), 3) as s:
            s.sendall((f"GET /live HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
            if b" 101 " not in s.recv(4096).split(b"\r\n")[0]:
                return False
            s.sendall(_frame({"type": "hello", "token": token, "window": False}) + _frame({"type": kind}))
            time.sleep(0.5)  # let it arrive before the line closes
        return True
    except OSError:
        return False


# The small ear has no door of its own on the network. It touches a file every two seconds, and reads orders from it.
def _flag() -> Path:
    return data_dir() / "waiting"


def waiting() -> bool:
    try:
        return time.time() - _flag().stat().st_mtime < 8
    except OSError:
        return False


def here() -> None:
    _flag().write_text("here")


def ordered() -> str:
    try:
        return _flag().read_text().strip()
    except OSError:
        return "here"


def gone() -> None:
    _flag().unlink(missing_ok=True)


def call() -> bool:
    if running():
        return tell("call")
    if waiting():
        _flag().write_text("call")
        return True
    return False


def stop(wait: float = 15) -> bool:
    """True when nothing is running any more."""
    if not running() and not waiting():
        return True
    until, quiet = time.monotonic() + wait, 0
    asked = False
    while time.monotonic() < until:
        if waiting():
            _flag().write_text("quit")
            quiet = 0
        elif running():
            asked, quiet = asked or tell("quit"), 0
        else:
            quiet += 1
            if quiet > 4:  # her files are let go a moment later, and she could just have been called back
                return True
        time.sleep(0.3)
    return False
