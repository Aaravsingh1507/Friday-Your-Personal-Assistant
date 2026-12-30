"""A small Gmail for the tests. It speaks the real mail protocols on this computer, so what she sends is checked word for word."""
import re
import socketserver
import threading
from email import message_from_bytes, policy

BIN, ALL, SENT = "[Gmail]/Bin", "[Gmail]/All Mail", "[Gmail]/Sent Mail"  # as an account in India sees them


class Gmail:
    def __init__(self, password="a" * 16):
        self.password, self.mails, self.boxes, self.uid = password, {}, {"INBOX": {}, SENT: {}, BIN: {}, ALL: {}}, 100
        self.did, self.sent, self.hello, self.refuse, self.hang_up = [], [], "", b"", False
        self.imap, self.smtp = self.serve(Imap), self.serve(Smtp)

    def serve(self, kind):
        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), kind)
        server.daemon_threads, server.gmail = True, self
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        return server

    def stop(self):
        for server in (self.imap, self.smtp):
            server.shutdown()
            server.server_close()

    def put(self, box, gid):
        self.uid += 1
        self.boxes[box][str(self.uid)] = gid

    def add(self, raw, box="INBOX", seen=False):
        gid = str(1800000000000000000 + len(self.mails))
        self.mails[gid] = {"raw": raw, "seen": seen}
        self.put(box, gid)
        self.put(ALL, gid)
        return gid

    def where(self, gid):
        return {name for name, mails in self.boxes.items() if gid in mails.values()}

    def fits(self, gid, query):
        m = message_from_bytes(self.mails[gid]["raw"], policy=policy.default)
        for word, words in re.findall(r"(from|to):\(([^)]*)\)", query):
            if not any(all(w in str(m[word] or "").lower() for w in way.split()) for way in words.lower().split(" or ")):
                return False
        rest = re.search(r"(?<![:\w])\(([^)]*)\)", query)
        return (not rest or all(w.encode() in self.mails[gid]["raw"].lower() for w in rest[1].lower().split())) and not ("is:unread" in query and self.mails[gid]["seen"])


class Imap(socketserver.StreamRequestHandler):
    def say(self, *lines):
        for line in lines:
            self.wfile.write((line if isinstance(line, bytes) else line.encode()) + b"\r\n")

    def handle(self):
        g, here = self.server.gmail, ""
        self.say("* OK Gimap ready")
        while line := self.rfile.readline():
            text = line.decode().rstrip("\r\n")
            literal = ""
            if m := re.search(r"\{(\d+)\}$", text):
                self.say("+ go ahead")
                literal = self.rfile.read(int(m[1])).decode()
                self.rfile.readline()
            tag, command, *rest = text.split(" ", 2)
            rest = rest[0] if rest else ""
            if command == "UID":
                command, rest = rest.split(" ", 1)
            if command not in ("CAPABILITY", "LOGIN", "LOGOUT"):
                g.did.append(f"{command} {rest} {literal}".strip())
            ok, box = f"{tag} OK done", g.boxes.get(here, {})
            if command == "CAPABILITY":
                self.say("* CAPABILITY IMAP4rev1 UIDPLUS MOVE X-GM-EXT-1 SPECIAL-USE")
            elif command == "LOGIN":
                ok = ok if rest.endswith(f'"{g.password}"') else f"{tag} NO [AUTHENTICATIONFAILED] Invalid credentials"
            elif command == "LIST":
                self.say('* LIST (\\HasNoChildren) "/" "INBOX"', '* LIST (\\HasChildren \\Noselect) "/" "[Gmail]"', f'* LIST (\\All \\HasNoChildren) "/" "{ALL}"',
                         f'* LIST (\\HasNoChildren \\Trash) "/" "{BIN}"', f'* LIST (\\HasNoChildren \\Sent) "/" "{SENT}"')
            elif command in ("SELECT", "EXAMINE"):
                here = rest.strip('"')
                ok = ok if here in g.boxes else f"{tag} NO unknown folder"
                self.say(f"* {len(g.boxes.get(here, {}))} EXISTS")
            elif command == "SEARCH":
                wanted = re.findall(r"X-GM-MSGID (\d+)", rest)
                after = re.search(r"\bUID (\d+|\*)(?::\*)?", rest)  # "UID *" is the newest. "UID 9:*" always includes the newest too, as in Gmail
                last = max(map(int, box), default=0)
                first = 0 if not after else last if after[1] == "*" else min(int(after[1]), last)
                self.say("* SEARCH " + " ".join(u for u, gid in box.items() if int(u) >= first and (gid in wanted if wanted else g.fits(gid, literal))))
            elif command == "FETCH":
                for u in rest.split(" ")[0].split(","):
                    if gid := box.get(u):
                        raw = g.mails[gid]["raw"]
                        start = f"* {list(box).index(u) + 1} FETCH (X-GM-MSGID {gid} UID {u}"
                        if "BODY" in rest:
                            raw = raw.split(b"\r\n\r\n")[0] + b"\r\n\r\n" if "HEADER" in rest else raw
                            self.say(f"{start} BODY[] {{{len(raw)}}}")
                            self.wfile.write(raw)
                            self.say(")")
                        else:
                            self.say(f"{start} FLAGS ({chr(92) + 'Seen' if g.mails[gid]['seen'] else ''}))")
            elif command in ("MOVE", "COPY", "STORE"):
                ids, what = rest.split(" ", 1)
                for u in [u for u in ids.split(",") if u in box]:
                    if command == "STORE":
                        g.mails[box[u]]["seen"] = what.startswith("+")
                        continue
                    gid, to = box[u], what.strip('"')
                    if command == "MOVE":
                        for name in g.boxes if to == BIN else [here]:  # what goes to the bin leaves every other folder
                            g.boxes[name] = {k: v for k, v in g.boxes[name].items() if v != gid}
                    if gid not in g.boxes[to].values():
                        g.put(to, gid)
            elif command == "LOGOUT":
                self.say("* BYE", ok)
                return
            else:
                ok = f"{tag} BAD no such command"
            self.say(ok)


class Smtp(socketserver.StreamRequestHandler):
    def handle(self):
        g = self.server.gmail
        say = lambda line: self.wfile.write(line + b"\r\n")
        say(b"220 smtp ready")
        while line := self.rfile.readline():
            word = line.split()[0].upper()
            if word == b"EHLO":
                g.hello = line.decode().split()[1]
                say(b"250-at your service\r\n250 AUTH LOGIN PLAIN")
            elif word == b"AUTH":
                import base64
                right = g.password.encode() in base64.b64decode(line.split()[2])
                say(b"235 accepted" if right else b"535 5.7.8 Username and Password not accepted")
            elif word == b"RCPT" and g.refuse:
                say(g.refuse)
            elif word == b"DATA":
                say(b"354 go ahead")
                raw = b""
                while (part := self.rfile.readline()) != b".\r\n":
                    raw += part
                g.sent.append(raw)
                if g.hang_up:
                    return
                say(b"250 2.0.0 OK")
            elif word == b"QUIT":
                return say(b"221 bye")
            else:
                say(b"250 fine")
