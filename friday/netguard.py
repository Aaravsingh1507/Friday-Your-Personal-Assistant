"""The network gate. This process may talk to this laptop and to a short fixed list of
services over HTTPS. Everything else is blocked, whatever asks for it.

A Python audit hook does the blocking and cannot be removed once installed. It covers all
Python code in this process, including third-party packages. It does not cover other
programs (your browser, git, Ollama) or sockets opened by compiled libraries, so it is a
second line of defence and not a firewall.
"""
from __future__ import annotations

import ipaddress
import socket
import sys

SERVICES = frozenset({
    "api.groq.com",                    # online brain and web answers
    "api.anthropic.com",               # online brain and web answers
    "api.open-meteo.com",              # weather
    "geocoding-api.open-meteo.com",    # finds your city for the weather
    "calendar.google.com",             # your calendar, only when you have connected it
    "www.youtube.com",                 # finds the video you ask her to play
})
MAIL = "imap.gmail.com"    # your inbox, only when you have connected it, on its own secure port
SEND = "smtp.gmail.com"    # where the mail you approved is handed in, on its own secure port too
_apps: dict[str, frozenset[str]] = {}  # and the addresses of apps you have connected (see catalog.py)
_open = False          # only true while online use is switched on
_known: set[str] = set()   # addresses that came from looking up a service above
_mail: set[str] = set()    # and those of the inbox
_post: set[str] = set()    # and those for sending
_installed = False


class OfflineError(PermissionError):
    pass


def _text(host) -> str:
    return bytes(host).decode("ascii", "replace") if isinstance(host, (bytes, bytearray)) else str(host)


def _local(host) -> bool:
    if host is None:
        return True
    host = _text(host)
    if host in ("", "localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return False
    return (getattr(ip, "ipv4_mapped", None) or ip).is_loopback


def _service(host) -> bool:
    return _open and host is not None and _text(host).lower().rstrip(".") in {*SERVICES, MAIL, SEND, *(h for hosts in _apps.values() for h in hosts)}


def _hook(event: str, args: tuple) -> None:
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = args[1]
        # Unix sockets use a plain path; those never leave the machine.
        if isinstance(address, tuple) and address and not _local(address[0]):
            if not (event == "socket.connect" and _open and _text(address[0]) in {443: _known, 993: _mail, 465: _post}.get(address[1], ())):
                raise OfflineError(f"FRIDAY's network gate blocked a connection to {address[0]}")
    elif event == "socket.bind":
        address = args[1]
        # An empty host would open the port to the whole network.
        if isinstance(address, tuple) and address and (address[0] == "" or not _local(address[0])):
            raise OfflineError("FRIDAY only listens on this laptop")
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        if not _local(args[0]) and not (event == "socket.getaddrinfo" and _service(args[0])):
            raise OfflineError(f"FRIDAY's network gate blocked a lookup of {args[0]}")


def install() -> None:
    global _installed
    if _installed:
        return
    lookup = socket.getaddrinfo

    def getaddrinfo(host, port, *args, **kwargs):
        found = lookup(host, port, *args, **kwargs)
        if _service(host):
            {MAIL: _mail, SEND: _post}.get(_text(host).lower().rstrip("."), _known).update(entry[4][0] for entry in found if ipaddress.ip_address(entry[4][0].split("%")[0]).is_global)
        return found

    socket.getaddrinfo = getaddrinfo
    sys.addaudithook(_hook)
    if sys.platform == "win32":
        # On Windows, asyncio opens its connections through a system call that raises no audit event, so raise it here.
        from asyncio import windows_events

        connect = windows_events.IocpProactor.connect

        def checked(self, conn, address):
            sys.audit("socket.connect", conn, address)
            return connect(self, conn, address)
        windows_events.IocpProactor.connect = checked
    _installed = True


def allow_app(name: str, hosts: tuple[str, ...]) -> None:
    """Open the gate for an app you have connected, or close it again with no hosts."""
    if hosts:
        _apps[name] = frozenset(hosts)
    elif _apps.pop(name, None):
        _known.clear()  # the others are looked up again when they are needed


def allow_online(on: bool) -> None:
    global _open
    _open = on
    if not on:
        for addresses in (_known, _mail, _post):
            addresses.clear()
