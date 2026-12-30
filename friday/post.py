"""Sends mail and tidies your inbox, each time only after your OK.

You hear the whole email first, and it goes out once you read the number on her screen. Archiving and
binning wait for your yes and can be undone. Nothing here can erase a mail: Gmail keeps what is in
its bin for 30 days. What your mail says never goes to an online brain: a reply is written from what
you told her to say."""
from __future__ import annotations

import imaplib
import re
import smtplib
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formatdate

from . import hindi
from .addresses import WHOLE as ADDRESS
from .mail import HEAD, KEEP, Mail, Mailbox, search_words, term
from .netguard import SEND
from .online import draft_email
from .policy import Plan, Refused, Result, Risk
from .tools import Context, choice, join, tool

MOST = 100       # mails in one go
LONGEST = 5000   # letters in one email. She reads all of it out
NO_REPLY = re.compile(r"^(?:no|do|don)[-_.']?(?:t|not)?[-_.]?reply|^(?:mailer-daemon|postmaster|bounces?)\b", re.I)
ME = re.compile(r"(?:me|myself|my (?:own )?(?:e?-?mail|gmail|address|inbox|self))", re.I)
TITLES = {"dr", "mr", "mrs", "ms", "miss", "prof", "professor", "sir", "madam", "ma'am", "maam", "my", "the", "ji", "sahab"}
MY_NAME = re.compile(r"\[(?:your|my|sender'?s?)(?: (?:full|own))? name\]", re.I)
GAP = re.compile(r"\[[^\]\n]*[^\W\d][^\]\n]*\]|_{4,}|<(?:your|my|name|insert)[^>\n]*>", re.I)
GOES_TO = {"archive": "All", "bin": "Trash"}
NOT_YET = "I can do that once you connect your Gmail. Run setup again, and it will ask for your Gmail address and an app password."
OFFLINE = "You're offline right now, and that needs the internet."
ASKED = ("(More than one person or email fits, so they were asked out loud which one they mean. You can't see the choices. "
         "When they answer, call the same tool again with their answer added to the name.)")


class Unsure(Refused):
    """An address that has to be checked first: it was only heard, or she has none for that name. One wrong letter and a stranger gets the mail."""

    def __init__(self, said: str, guess: str):
        super().__init__(f"I need the email address of {said} first." if not guess else "I need to check that address first.")
        self.said, self.guess = said, guess


@dataclass
class Person:
    name: str
    address: str
    known: bool = True  # you have written to this address before


def name_words(said: str) -> list[str]:
    return [w for w in (w.strip(".,'\"") for w in said.lower().split()) if w and w not in TITLES]


def fits(text: str, said: str) -> int:
    """2: everything they said is in it, word for word. 1: as the beginning of words, Ravi in ravikumar99. 0: no.
    Never the middle of a word, or Ma would be Kumar. A name in Hindi letters is tried in English letters too."""
    words = [w for w in re.split(r"[\s.,:;!?<>()\"'@_+/-]+", text.lower()) if w]
    ways = [re.split(r"[\s.@_+-]+", " ".join(name_words(way))) for way in (said, *hindi.spellings(said).split(" OR "))]
    ways = [way for way in ways if way != [""]]
    if any(all(w in words for w in way) for way in ways):
        return 2
    return int(any(all(any(x.startswith(w) for x in words) for w in way) for way in ways))


def closest(mails: list[Mail], who: str, about: str) -> list[Mail]:
    """Those that fit what they said, and only the exact ones if there are any."""
    for said, text in ((who, lambda m: f"{m.who} {m.address}"), (about, lambda m: f"{m.subject} {m.text}")):
        if said:
            how = [fits(text(m), said) for m in mails]
            mails = [m for m, n in zip(mails, how) if n and n == max(how)]
    return mails


def out_loud(address: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[@._+-]", lambda m: {"@": " at ", ".": " dot ", "_": " underscore ", "+": " plus ", "-": " dash "}[m[0]], address))


class Post(Mailbox):
    """Your Gmail, with the few changes she may make once you have agreed."""
    names: dict[str, str] = {}  # your own name, as your sent mail shows it
    contacts: dict[str, str] = {}  # what you say: the address you confirmed for it

    @staticmethod
    def _folders(box) -> dict[str, str]:
        """Gmail names its folders in your language, "Bin" or "Trash", but marks what each one is for."""
        found = {}
        for row in box.list()[1] or []:
            if isinstance(row, bytes) and (m := re.match(rb'\((.*?)\) (?:"[^"]*"|NIL) (.+?)\s*$', row)):
                name = m[2].decode("ascii", "replace")
                for mark in m[1].split():
                    found[mark.decode("ascii", "replace").lstrip("\\")] = name if name.startswith('"') else f'"{name}"'
        return found

    def _folder(self, box, use: str) -> str:
        if folder := self._folders(box).get(use):
            return folder
        raise Refused("Gmail doesn't show me that folder. In Gmail's settings, under Labels, turn on \"Show in IMAP\" for All Mail and the bin.")

    # Who is meant
    def whom(self, said: str) -> tuple[list[Person], str] | Result:
        """The people they named, and the user's own name. A Result asks which one, when there are several."""
        parts = [p for p in re.split(r"\s*(?:[,;&]|\band\b)\s*", said.strip()) if p]
        if not parts or len(parts) > 5:
            raise Refused("Who should it go to? Up to five people at a time.")
        people = []
        with self.inside() as box:
            sent = self._folders(box).get("Sent", "")
            for part in parts:
                part = part.strip("<>\"' ")
                if ME.fullmatch(part):
                    people.append(Person("yourself", self.address))
                elif address := self.contacts.get(" ".join(name_words(part))):
                    people.append(Person(address if "@" in part else part, address))
                elif ADDRESS.fullmatch(part):
                    if part.lower() not in map(str.lower, self.contacts.values()) and not (sent and self._look(box, sent, f"to:({part})", 1, HEAD)[1]):
                        raise Unsure(part, self._like(box, sent, part))
                    people.append(Person(part, part))
                elif "@" in part:
                    raise Refused(f"{part} isn't a complete email address.")
                else:
                    found, known = self._people(box, sent, part)
                    if not found:
                        raise Unsure(part, "")
                    if len(found) > 1:
                        return Result(False, f"I know more than one address for {part}: {join([out_loud(a) for a in list(found)[:4]])}. Which one?", private=True, told=ASKED)
                    address, name = next(iter(found.items()))
                    people.append(Person(name, address, known))
            return people, self._my_name(box, sent)

    def _like(self, box, sent: str, heard: str) -> str:
        """An address you know that sounds nearly the same: she hears "varma" where your friend writes "verma"."""
        known = list(self.contacts.values())
        if first := re.match(r"[a-z]{3,}", heard.lower()):
            known += self._people(box, sent, first[0])[0]
        like = max(known, key=lambda a: SequenceMatcher(None, a.lower(), heard.lower()).ratio(), default="")
        return like if like and SequenceMatcher(None, like.lower(), heard.lower()).ratio() >= 0.88 else heard

    def _people(self, box, sent: str, said: str) -> tuple[dict[str, str], bool]:
        """Addresses that go with a name: of people you wrote to, or else of people who wrote to you."""
        if not (words := term(hindi.spellings(" ".join(name_words(said))))):
            return {}, False
        found: dict[bool, dict[int, dict[str, str]]] = {True: {}, False: {}}  # written to before? how well does it fit?

        def add(known: bool, name: str, address: str) -> None:
            if ADDRESS.fullmatch(address) and (how := fits(f"{name} {address}", said)):
                found[known].setdefault(how, {}).setdefault(address.lower(), name or address)
        if sent:
            for m in self._look(box, sent, f"to:({words})", 40, HEAD)[0]:
                for name, address in m.to:
                    add(True, name, address)
        if 2 not in found[True]:
            for m in self._look(box, "INBOX", f"from:({words})", 40, HEAD)[0]:
                if not NO_REPLY.match(m.address):
                    add(False, m.who, m.address)
        for how in (2, 1):
            for known in (True, False):
                if how in found[known]:
                    return found[known][how], known
        return {}, False

    def _my_name(self, box, sent: str) -> str:
        if self.address not in self.names and sent:
            last = self._look(box, sent, "in:sent", 1, HEAD)[0]
            self.names[self.address] = last[0].who if last and last[0].address.lower() == self.address.lower() and "@" not in last[0].who else ""
        return self.names.get(self.address, "")

    def my_name(self) -> str:
        with self.inside() as box:
            return self._my_name(box, self._folders(box).get("Sent", ""))

    # Changes in the inbox
    @staticmethod
    def _still(box, mails: list[Mail]) -> dict[tuple[str, str], bool]:
        """Which of these are in the open folder at this moment, and whether they are marked as read."""
        found = {}
        for row in box.uid("FETCH", ",".join(m.uid for m in mails), "(X-GM-MSGID FLAGS)")[1] or []:
            if isinstance(row, bytes) and (uid := re.search(rb"\bUID (\d+)", row)) and (gid := re.search(rb"X-GM-MSGID (\d+)", row)):
                found[uid[1].decode(), gid[1].decode()] = b"\\Seen" in row
        return found

    def _change(self, box, action: str, mails: list[Mail], folder: str = "") -> list[Mail]:
        """Exactly these mails and no others: each is checked by the number Gmail never uses twice."""
        if box.select("INBOX")[0] != "OK":
            raise Refused("I couldn't open your Gmail inbox.")
        there = self._still(box, mails)
        mails = [m for m in mails if (m.uid, m.gid) in there and (folder or there[m.uid, m.gid] != (action == "read"))]
        if not mails:
            return []
        ids = ",".join(m.uid for m in mails)
        state, _ = box.uid("MOVE", ids, folder) if folder else box.uid("STORE", ids, "+FLAGS" if action == "read" else "-FLAGS", r"(\Seen)")
        if state != "OK":
            raise Refused("Gmail didn't do that, so nothing was changed.")
        left = self._still(box, mails) if folder else {}
        return [m for m in mails if (m.uid, m.gid) not in left]

    def change(self, action: str, mails: list[Mail]) -> list[Mail]:
        """Archive, bin, or mark as read or unread. Returns the ones it really happened to."""
        with self.inside() as box:
            return self._change(box, action, mails, self._folder(box, GOES_TO[action]) if action in GOES_TO else "")

    def take_back(self, action: str, mails: list[Mail]) -> int:
        """How many are back as they were."""
        with self.inside() as box:
            if action not in GOES_TO:
                return len(self._change(box, "unread" if action == "read" else "read", mails))
            if box.select(self._folder(box, GOES_TO[action]), readonly=action == "archive")[0] != "OK":
                raise Refused("I couldn't open that folder in Gmail.")
            numbers = [f"X-GM-MSGID {m.gid}" for m in mails]
            ids = (box.uid("SEARCH", *(f"OR {n}" for n in numbers[:-1]), numbers[-1])[1][0] or b"").split()
            if ids and box.uid("COPY" if action == "archive" else "MOVE", b",".join(ids).decode(), "INBOX")[0] != "OK":
                raise Refused("Gmail didn't do that, so nothing was changed.")
            return len(ids)

    # Sending
    def _counter(self) -> smtplib.SMTP_SSL:
        try:  # the name it gives is not this laptop's, which would end up inside your mail
            post = smtplib.SMTP_SSL(SEND, 465, local_hostname="[127.0.0.1]", timeout=20, context=self._secure())
        except OSError as exc:
            raise Refused("I can read your Gmail, but I couldn't reach the part that sends, so nothing was sent. Some networks block it.") from exc
        try:
            post.login(self.address, self.password)
        except OSError as exc:
            self._leave(post)
            raise Refused("Gmail didn't accept the app password, so nothing was sent. Run setup again to enter a new one." if isinstance(exc, smtplib.SMTPAuthenticationError)
                          else "Gmail stopped answering, so nothing was sent. Try again in a moment.") from exc
        return post

    @staticmethod
    def _leave(post) -> None:
        try:
            post.quit()
        except OSError:
            post.close()

    def test_sending(self) -> None:
        """Raises Refused, with the reason, if she couldn't send. Sends nothing."""
        self._leave(self._counter())

    def send(self, message: EmailMessage) -> None:
        post = self._counter()
        try:
            post.send_message(message)
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError, smtplib.SMTPHeloError) as exc:
            raise Refused("Gmail didn't accept that email, so it wasn't sent. The address may be wrong, or you have reached today's limit.") from exc
        except OSError as exc:  # it may have broken after Gmail took the mail
            raise Refused("The connection broke while I was sending. It may have gone out, so look in your Sent folder before you try again.") from exc
        finally:
            self._leave(post)


def connected(ctx: Context) -> Post | None:
    address, password = ctx.store.kept("gmail_address"), ctx.store.kept("gmail_password")
    if not address or not password:
        return None
    if not ctx.brains.online:  # type: ignore[attr-defined]
        raise Refused(OFFLINE)
    post = Post(address, password)
    post.contacts = {c["key"]: c["body"]["address"] for c in ctx.store.learned("contact")}
    return post


def letter(ctx: Context, post: Post, people: list[Person], me: str, subject: str, body: str, answers: Mail | None = None) -> tuple[EmailMessage, str]:
    """The finished email and its text, with your real name where the brain didn't know it."""
    called = ctx.settings.user_name
    nickname = called.lower() in ("boss", "sir", "madam", "ma'am")
    body = MY_NAME.sub(lambda m: me or ("" if nickname else called), body)
    if nickname:
        body = re.sub(rf"(\n\s*){re.escape(called)}\W*$", lambda m: m[1] + me, body, flags=re.I)
    m = EmailMessage(policy=SMTP)
    m["From"] = Address(me, addr_spec=post.address)
    m["To"] = [Address("" if p.name in (p.address, "yourself") else p.name, addr_spec=p.address) for p in people]
    m["Subject"] = re.sub(r"\s+", " ", subject).strip()[:200]
    m["Date"] = formatdate(localtime=True)
    if answers and (key := re.search(r"<[^<>\s]+>", answers.key)):
        m["In-Reply-To"] = key[0]
        m["References"] = " ".join([*re.findall(r"<[^<>\s]+>", answers.thread)[-10:], key[0]])
    m.set_content(body.strip() + "\n")
    return m, body.strip()


def checked(body: str) -> str:
    if gap := GAP.search(MY_NAME.sub("", body)):
        raise Refused(f"The text still has a gap in it: {gap[0]}. Leave that out, or ask them for it, and try again.")
    if len(body) > LONGEST:
        raise Refused("That's too long to read out. Make it shorter, or use draft_email.")
    return body


def sending(ctx: Context, post: Post, message: EmailMessage, people: list[Person], body: str, title: str, intro: str, warning: str, done: str) -> Plan:
    def go() -> Result:
        post.send(message)
        return Result(True, done)
    lines = re.sub(r"\s*\n+\s*", " ", re.sub(r"(?<![.,!?:;।\s])[^\S\n]*\n+", ".\n", body))
    return Plan(title, go, [*([warning] if warning else []), "To: " + ", ".join(p.address if p.name == p.address else f"{p.name}, {p.address}" for p in people),
                            f"Subject: {message['Subject']}", "\n" + body], aloud=f"{intro} {warning + ' ' if warning else ''}It says: {lines}", redo=True)


@tool(Risk.CRITICAL, "Write and send a new email. The user hears all of it and confirms before it goes, so write it straight away and never ask them to check it. No attachments.", online=True,
      to="The person's name or email address, as the user said it", subject="Subject", body="The full text, ready to send, in the language it should be in. Never leave gaps like [name].")
def send_email(ctx: Context, to: str, subject: str, body: str) -> Plan | Result:
    if not (post := connected(ctx)):  # then it opens in the browser, and the user presses send
        plan = draft_email(ctx, subject, body, to)
        plan.risk = Risk.WRITE
        return plan
    checked(body)
    found = post.whom(to)
    if isinstance(found, Result):
        return found
    people, me = found
    message, body = letter(ctx, post, people, me, subject, body)
    new = [p for p in people if not p.known]
    names = join([p.name for p in people])
    return sending(ctx, post, message, people, body, f"Send this email to {names}",
                   f"An email to {join([out_loud(p.address) if p.name == p.address else p.name if p.address == post.address else f'{p.name}, {out_loud(p.address)}' for p in people])}. The subject is {message['Subject']}.",
                   f"You haven't written to {'this address' if len(people) == 1 else join([p.address for p in new])} before." if new else "", "Sent." if ME.fullmatch(to.strip()) or "@" in to else f"Sent to {to}.")


def recent(ctx: Context, who: str = "", about: str = "") -> list[Mail]:
    """Those of the mails they were just told about that fit."""
    if ctx.mail is None or time.time() - ctx.mail.at > KEEP:  # type: ignore[attr-defined]
        return []
    return closest([m for m in ctx.mail.mails if m.uid], who, about)  # type: ignore[attr-defined]


def which_one(mails: list[Mail]) -> Result:
    alike = len({m.who for m in mails}) < len({m.address.lower() for m in mails})  # two people with one name, or someone pretending
    names = [f"{m.who[:60]}{', ' + out_loud(m.address) if alike else ''}, about {m.subject[:80]}" for m in mails[:4]]
    return Result(False, f"Which one do you mean? {join(names)}{f', or one of {len(mails) - 4} others' if len(mails) > 4 else ''}.", private=True, told=ASKED)


def described(who: str, about: str) -> str:
    return (f" from {who}" if who else "") + (f" about {about}" if about else "")


@tool(Risk.CRITICAL, "Reply to an email the user received. You can't see that email, so write only what the user told you to say. They hear all of it and confirm before it goes.", online=True,
      body="The full reply, ready to send. Never leave gaps like [name].", who="Who the email is from?", about="Words from that email, if they said any?")
def reply_email(ctx: Context, body: str, who: str = "", about: str = "") -> Plan | Result:
    if not (post := connected(ctx)):
        raise Refused(NOT_YET)
    checked(body)
    mails = recent(ctx, who, about)
    if not mails:
        if not who and not about:
            raise Refused("Which email? Tell me who it's from, or ask me to read your mail first.")
        mails, _ = post.find(search_words("ever", who, about), 10, HEAD)
        if not mails:
            raise Refused(f"I can't find an email{described(who, about)} in your inbox.")
    if len({m.answer_to.lower() for m in mails}) > 1 or (len(mails) > 1 and not who and not about):
        return which_one(mails)
    mail = mails[0]
    if not ADDRESS.fullmatch(mail.answer_to) or NO_REPLY.match(mail.answer_to):
        raise Refused("That email came from an address that doesn't take replies.")
    person = Person(mail.who, mail.answer_to)
    message, body = letter(ctx, post, [person], post.my_name(), mail.subject if re.match(r"re:", mail.subject, re.I) else f"Re: {mail.subject}", body, mail)
    elsewhere = mail.answer_to.lower() != mail.address.lower()
    return sending(ctx, post, message, [person], body, f"Send this reply to {mail.who[:60]}", f"Your reply to {mail.who[:60]}, about {mail.subject[:120]}.",
                   f"Careful, it goes to {mail.answer_to}, which isn't the address it came from." if elsewhere else "", f"Sent to {who}." if who else "Sent.")


@tool(Risk.SENSITIVE, "Tidy the user's Gmail inbox: archive emails, move them to the bin (this is how to delete), or mark them as read or unread.", online=True,
      action=choice("What to do", "archive", "bin", "read", "unread"), who="Only from this person or company?", about="Only containing these words?",
      which=choice("one: a single email. same: all those they were just told about. newest: the newest that fits. all: every one that fits. unread: every unread one?", "one", "same", "newest", "all", "unread"))
def tidy_mail(ctx: Context, action: str, who: str = "", about: str = "", which: str = "same") -> Plan | Result:
    if not (post := connected(ctx)):
        raise Refused(NOT_YET)
    mails = recent(ctx, who, about) if which in ("one", "same") else []
    if which == "one" and len(mails) > 1:
        return which_one(mails)
    total = len(mails)
    if not mails:
        if not who and not about and which in ("one", "same"):
            raise Refused("Which emails? Ask me to read your mail first, or tell me who they're from.")
        if not who and not about and which == "all":
            raise Refused("That would be your whole inbox. Tell me who the emails are from, or what they're about.")
        many = which in ("all", "unread")
        mails, total = post.find(search_words("new" if which == "unread" else "ever", who, about), MOST if many else 1, HEAD)
        if not mails:
            raise Refused(f"I found no {'unread ' if which == 'unread' else ''}email{described(who, about)} in your inbox.")
        total = total if many else 1
    one = len(mails) == 1
    what = f"the email from {mails[0].who[:60]}" if one else f"{len(mails)} emails" + (f" from {who}" if who else "")
    title = {"archive": f"Archive {what}", "bin": f"Move {what} to Gmail's bin", "read": f"Mark {what} as read", "unread": f"Mark {what} as unread"}[action]
    aloud = f"It's about {mails[0].subject[:120]}." if one else join([f"{m.who[:60]}, about {m.subject[:80]}" for m in mails]) + "." if len(mails) <= 3 else ""
    if total > len(mails):
        aloud = f"{total} emails fit, and I do {MOST} at a time."

    def undo() -> Plan:
        def back() -> Result:
            count = post.take_back(action, done)
            ctx.tidied = None
            return Result(count > 0, f"Undone. {count} {'email is' if count == 1 else 'emails are'} back as before." if count else "I couldn't find those emails any more.")
        return Plan(f"Undo: {title[0].lower()}{title[1:]}", back)
    done: list[Mail] = []

    def go() -> Result:
        done[:] = post.change(action, mails)
        if not done:
            return Result(False, "Nothing to do: they were already moved or marked.")
        ctx.tidied = undo
        gone = {m.gid for m in done}
        if ctx.mail is not None and action in GOES_TO:  # so "archive the rest" means the rest
            ctx.mail.mails = [m for m in ctx.mail.mails if m.gid not in gone]  # type: ignore[attr-defined]
        said = {"archive": "Archived.", "bin": "Moved to Gmail's bin, which keeps mail for 30 days.", "read": "Marked as read.", "unread": "Marked as unread."}[action]
        return Result(True, said if len(done) == len(mails) else f"{said} That was {len(done)} of {len(mails)}, the others had already changed.")
    return Plan(title, go, [f"{m.who[:60]}: {m.subject[:120]}" for m in mails[:11]] + ([f"And {len(mails) - 11} more"] if len(mails) > 11 else []), aloud=aloud)
