"""Speaks up by herself: a briefing in the morning, what is next on your calendar, mail that matters,
a break when you have worked too long, and a laptop in trouble.

Mail is looked at the way mail.py does it, read-only, and what she finds is said aloud and never
shown to a brain. She keeps it to herself at night, while the laptop is locked or left alone, and
while you are in a call or use the whole screen. Nothing gets lost: she looks again afterwards."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import psutil

from . import system
from .brains import redact
from .day import briefing, safety, say_safety
from .github import github
from .mail import Found, Mail, Mailbox, matters
from .policy import Refused
from .post import out_loud
from .tools import join, size

MAIL_EVERY = 5 * 60       # seconds between two looks at your inbox
GITHUB_EVERY = 20 * 60    # and at your repositories
NIGHT = (23, 7)           # from eleven to seven she only speaks up if you are talking to her
AWAY = 3 * 60             # no key or mouse for this long, and you may not be there to hear it
PAUSE = 8                 # seconds of silence before she brings up something new
MORNING = (5, 12)         # the briefing comes when you first use the laptop between these hours
AHEAD = 10                # minutes before something on your calendar
LONG, REST = 2 * 3600, 5 * 60  # after two hours without five minutes away from the keys she suggests a break
LITTLE_DISK, ENOUGH_DISK = 5e9, 8e9
FULL_MEMORY, FULL_FOR = 93, 3 * 60
MINE = re.compile(r"ollama|llama|python", re.I)  # her own brains give their memory back by themselves


def subject(text: str) -> str:
    """A subject line fit to be said in a room: no codes, no "Re: Fwd:", not endless."""
    text = re.sub(r"^(?:\s*(?:re|fwd?|aw)\s*:)+\s*", "", redact(text), flags=re.I)
    text = re.sub(r"\d{3,}" if re.search(r"\b(?:otp|code|pin|pass\w*|verif\w*|log.?in|sign.?in)\b", text, re.I) else r"\d[\d -]{3,}\d", "a number", text)
    text = re.sub(r"[^\w\s.,:;!?'&%+/()-]+", " ", text)
    return re.sub(r"\s+", " ", text)[:90].strip(" .,:;-") or "no subject"


def sender(mail: Mail) -> str:
    return out_loud(mail.who) if "@" in mail.who else re.sub(r"[^\w\s.&'-]+", " ", mail.who)[:40].strip() or "someone"


def about_mail(mails: list[Mail], name: str) -> str:
    if len(mails) == 1:
        return f"{name}, an email just came from {sender(mails[0])}: {subject(mails[0].subject)}. Shall I read it?"
    who = list(dict.fromkeys(map(sender, mails)))
    return f"{name}, {len(mails)} emails came that look important, from {join(who[:3] + (['others'] if len(who) > 3 else []))}. Shall I read them?"


class Watch:
    def __init__(self, friday):
        self.f = friday
        self.quiet_until = 0.0     # "don't disturb me for an hour"
        self.next_mail = 0.0
        self.next_github = 0.0
        self.full_since = 0.0
        self.told: dict[str, float] = {}
        self.born = time.monotonic()
        self.reminded: set = set()
        self.next_events = 0.0
        self.since = self.seen = time.time()

    def may_speak(self) -> bool:
        """Is this a good moment to bring something up?"""
        f, now = self.f, time.time()
        if not f.s.speak_up or now < self.quiet_until or f.guest or f.meeting or f.occupied():
            return False
        if f.awake:  # you are talking to her, so you are there
            return now - f.last_active > PAUSE and not f.offer
        hour = datetime.now().hour
        return not (hour >= NIGHT[0] or hour < NIGHT[1]) and system.idle_seconds() < AWAY and not system.do_not_disturb()

    async def run(self) -> None:
        while True:
            await asyncio.sleep(15)
            try:
                await self.look()
            except Refused:  # no way into Gmail now. "Check my mail" says why
                self.next_mail = time.time() + 30 * 60
            except Exception as exc:  # its text could quote a mail, so only its kind is kept
                self.f.store.log(kind="error", error=f"watching: {type(exc).__name__}")

    async def look(self) -> None:
        self.full_since = (self.full_since or time.time()) if psutil.virtual_memory().percent >= FULL_MEMORY else 0.0
        tired = self.tired()
        await self.coming_up()
        if not await asyncio.to_thread(self.may_speak):
            return
        if await self.greet():
            return
        if line := await asyncio.to_thread(self.laptop) or await self.unsafe() or tired and self.rest():
            return self.f.announce([line])
        if time.time() >= self.next_mail and self.f.brains.online:
            self.next_mail = time.time() + MAIL_EVERY
            if (mails := await self.new_mail()) and not self.f.occupied():
                return self.f.bring_up_mail(Found(mails, len(mails), "new"), about_mail(mails, self.f.s.user_name))
        if time.time() >= self.next_github and self.f.brains.online and "github" in self.f.apps.open:
            self.next_github = time.time() + GITHUB_EVERY
            if line := await asyncio.to_thread(self.repositories):
                self.f.announce([line], "Something new on GitHub.")

    def repositories(self) -> str:
        """A failed build, or an issue or pull request from someone else. The first look only learns what is there already."""
        store = self.f.store
        was = store.kept("github_seen")
        lines, seen = github.news(json.loads(was) if was else [])
        store.keep("github_seen", json.dumps(seen))
        if not was or not lines:
            return ""
        return f"{self.f.s.user_name}, {lines[0]}{f' And {len(lines) - 1} more on GitHub.' if len(lines) > 1 else ''}"

    # ------------------------------------------------------------ your day
    async def coming_up(self) -> None:
        """Something on your calendar starts soon. That is said at any hour, but during a call it is only a notification."""
        f, now = self.f, datetime.now()
        if not f.s.speak_up or time.time() < self.quiet_until or f.guest or f.meeting or f.occupied() or time.time() < self.next_events or not f.calendar.link:
            return
        self.next_events = time.time() + 60
        try:
            events = await f.calendar.between(now, now + timedelta(minutes=AHEAD))
        except Refused:
            return
        for e in events:
            if e.all_day or e.start <= now or (e.title, e.start) in self.reminded:
                continue
            self.reminded.add((e.title, e.start))
            left = max(1, round((e.start - now).total_seconds() / 60))
            soon = f"starts in {left} minute{'' if left == 1 else 's'}"
            if await asyncio.to_thread(system.do_not_disturb):
                await asyncio.to_thread(system.notify, f"Something on your calendar {soon}.")
            else:
                f.announce([f"{f.s.user_name}, {e.title} {soon}{f', in {e.where}' if e.where and e.where != 'online' else ''}."], f"Something on your calendar {soon}.")

    async def greet(self) -> bool:
        """The first time you use the laptop in the morning."""
        f, now = self.f, datetime.now()
        if f.awake or not MORNING[0] <= now.hour < MORNING[1] or f.store.get_meta("greeted") == f"{now:%Y-%m-%d}" or system.idle_seconds() > 60:
            return False
        if not f.brains.online and time.monotonic() - self.born < 90:  # the internet may still be on its way
            return False
        told = await briefing(f.ctx)
        f.store.set_meta("last_news", str(time.time()))  # she would say the same again when you wake her
        f.announce([told.say + ("" if f.s.city else " Tell me which city you live in, and I'll add the weather.")], "Good morning. I have your briefing.")
        f.history += [{"role": "user", "content": "(The morning briefing.)"}, {"role": "assistant", "content": told.told}]
        return True

    def tired(self) -> bool:
        """Have you been at the keys for hours? Time in which the laptop slept counts as a break."""
        now = time.time()
        if system.idle_seconds() > REST or now - self.seen > REST or system.OS != "Windows":
            self.since = now
        self.seen = now
        return now - self.since > LONG

    def rest(self) -> str:
        self.since = time.time()
        return f"{self.f.s.user_name}, you've been working for two hours without a break. Get up for five minutes and look at something far away."

    async def unsafe(self) -> str:
        """Once a day: is virus protection on, and does something new start by itself?"""
        today = f"{datetime.now():%Y-%m-%d}"
        if time.monotonic() - self.born < 300 or self.f.store.get_meta("safe_on") == today:
            return ""
        self.f.store.set_meta("safe_on", today)
        try:
            wrong, _ = await asyncio.to_thread(safety, self.f.store)
        except Refused:
            return ""
        return f"{self.f.s.user_name}, about your laptop's safety. {say_safety(wrong, [])}" if wrong else ""

    # ------------------------------------------------------------ mail
    async def new_mail(self) -> list[Mail]:
        """Unread mail that came since the last look and that Gmail marks as important, or that is from someone you write to."""
        store = self.f.store
        address, password = store.kept("gmail_address"), store.kept("gmail_password")
        if not address or not password:
            return []
        people = [c["body"]["address"] for c in store.learned("contact")]
        box, (was, _, mark) = hashlib.sha256(address.encode()).hexdigest()[:12], (store.get_meta("mail_seen") or "").partition(" ")
        mails, newest = await asyncio.to_thread(Mailbox(address, password).since, int(mark or 0) if was == box else 0, matters(people))
        store.set_meta("mail_seen", f"{box} {newest}")
        return [m for m in mails if m.address.lower() != address.lower()]

    # ------------------------------------------------------------ the laptop
    def _once(self, what: str, every: float) -> bool:
        if time.time() - self.told.get(what, 0) < every:
            return False
        self.told[what] = time.time()
        return True

    def laptop(self) -> str:
        free = psutil.disk_usage(str(Path.home())).free
        if free > ENOUGH_DISK:
            self.told.pop("disk", None)
        elif free < LITTLE_DISK and self._once("disk", 24 * 3600):
            return f"{self.f.s.user_name}, your laptop has only {size(free)} of disk left. It gets slow and can't update when that runs out."
        if self.full_since and time.time() - self.full_since > FULL_FOR and time.time() - self.told.get("memory", 0) > 2 * 3600:
            use: Counter = Counter()
            for p in psutil.process_iter(["name", "memory_info"]):
                if p.info["memory_info"] and p.info["name"]:
                    use[p.info["name"]] += p.info["memory_info"].rss
            app, much = use.most_common(1)[0] if use else ("", 0)
            if app and not MINE.search(app) and self._once("memory", 0):
                app = system.nice(re.sub(r"\.exe$", "", app, flags=re.I))
                return f"{self.f.s.user_name}, your memory is almost full. {app} uses the most, {size(much)}. Say close {app} if you don't need it."
        return ""
