"""Knows your calendar: what is on, when you are free, what overlaps and what starts soon.

Google gives every calendar a private address that anyone who has it can read and nobody can write
to. She uses that one, so nothing here could change your calendar. The address is kept encrypted
like your keys. What she finds she tells you herself, and no brain ever sees it."""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

import httpx

from .brains import redact, trust
from .dates import parse_when, spoken
from .policy import Refused, Result, Risk
from .tools import Context, join, tool

LINK = re.compile(r"https://calendar\.google\.com/calendar/ical/([^/\s]+)/private-[0-9a-f]{16,64}/basic\.ics")
FRESH = 10 * 60       # seconds before she fetches it again
BIGGEST = 20_000_000  # bytes
NOT_YET = "I can tell you once you connect your calendar. Run setup again, and it will ask for its private address."
TOLD = "(They have heard the answer out loud. Their calendar is private and stays on this laptop, so you can't see it. For more about it, call read_calendar again.)"
DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Event:
    title: str
    start: datetime  # by this laptop's clock
    end: datetime
    all_day: bool = False
    where: str = ""
    busy: bool = True


# ---------------------------------------------------------------- reading the calendar file
def _in_month(year: int, month: int, rule: dict, like: datetime) -> list[datetime]:
    """The days a monthly or yearly event falls on in this month."""
    first = datetime(year, month, 1)
    last = ((first + 32 * DAY).replace(day=1) - DAY).day
    if "BYMONTHDAY" in rule:
        days = {d if d > 0 else last + 1 + d for d in map(int, rule["BYMONTHDAY"].split(","))}
    elif "BYDAY" in rule:
        days = set()
        for which in rule["BYDAY"].split(","):
            on = [d for d in range(1, last + 1) if (first + (d - 1) * DAY).weekday() == DAYS.index(which[-2:])]
            n = int(which[:-2] or 0)
            days |= set(on if not n else on[n - 1:n] if n > 0 else on[n:][:1])
    else:
        days = {like.day}  # the 31st of a short month doesn't come
    found = [first + (d - 1) * DAY for d in sorted(days) if 1 <= d <= last]
    if "BYSETPOS" in rule:
        found = [found[p - 1 if p > 0 else p] for p in map(int, rule["BYSETPOS"].split(",")) if -len(found) <= p <= len(found) and p]
    return found


def repeats(start: datetime, text: str, begin: datetime, until: datetime) -> list[datetime]:
    """When an event that repeats comes round between begin and until, by its own clock."""
    rule = dict(p.split("=", 1) for p in text.upper().split(";") if "=" in p)
    how, every, left = rule.get("FREQ", ""), max(1, int(rule.get("INTERVAL", 1))), int(rule.get("COUNT", 0))
    if "UNTIL" in rule:
        last = rule["UNTIL"]
        until = min(until, datetime.strptime(last[:15], "%Y%m%dT%H%M%S") + timedelta(seconds=1) if "T" in last else datetime.strptime(last[:8], "%Y%m%d") + DAY)
    day, at = start.replace(hour=0, minute=0, second=0), start - start.replace(hour=0, minute=0, second=0)
    week = day - ((day.weekday() - DAYS.index(rule.get("WKST", "MO"))) % 7) * DAY
    months = [int(m) for m in rule["BYMONTH"].split(",")] if "BYMONTH" in rule else []
    weekdays = [DAYS.index(d[-2:]) for d in rule["BYDAY"].split(",")] if "BYDAY" in rule else []
    n = max(0, (begin - start).days // (7 if how == "WEEKLY" else 1) // every - 1) * every if not left and how in ("DAILY", "WEEKLY") else 0
    found: list[datetime] = []
    while True:
        if how == "DAILY":
            opens = day + n * DAY
            days = [opens] if (not weekdays or opens.weekday() in weekdays) and (not months or opens.month in months) else []
        elif how == "WEEKLY":
            opens = week + 7 * n * DAY
            days = [d for d in (opens + i * DAY for i in range(7)) if d.weekday() in (weekdays or [day.weekday()]) and (not months or d.month in months)]
        elif how == "MONTHLY":
            opens = datetime(day.year + (day.month - 1 + n) // 12, (day.month - 1 + n) % 12 + 1, 1)
            days = _in_month(opens.year, opens.month, rule, day) if not months or opens.month in months else []
        elif how == "YEARLY":
            opens = datetime(day.year + n, 1, 1)
            days = [d for m in sorted(months or [day.month]) for d in _in_month(opens.year, m, rule, day)]
        else:
            return [start] if begin <= start < until else []
        for when in (d + at for d in days):
            if when < start:
                continue
            if when >= until:
                return found
            if when >= begin:
                found.append(when)
            if left == 1:
                return found
            left -= 1 if left else 0
        if opens > until or opens.year > 2200:
            return found
        n += every


class Reader:
    """One calendar file."""
    LINE = re.compile(r'^([A-Z-]+)((?:;[A-Za-z-]+=(?:"[^"]*"|[^;:"]*))*):(.*)$')
    MARKS = re.compile(r';([A-Za-z-]+)=("[^"]*"|[^;:"]*)')

    def __init__(self, text: str):
        self.events: list[dict] = []
        self.zones: dict[str, list[dict]] = {}
        self.shift: dict[tuple, timedelta] = {}
        stack: list[tuple[str, dict]] = []
        for line in re.sub(r"\r?\n[ \t]", "", text).splitlines():  # long lines are folded
            if not (m := self.LINE.match(line)):
                continue
            name, value = m[1], m[3]
            if name == "BEGIN":
                stack.append((value, {}))
            elif name == "END" and stack:
                kind, body = stack.pop()
                if kind == "VEVENT":
                    self.events.append(body)
                elif kind in ("STANDARD", "DAYLIGHT") and stack:
                    stack[-1][1].setdefault("PARTS", []).append(body)
                elif kind == "VTIMEZONE" and "TZID" in body:
                    self.zones[body["TZID"][0][1]] = body.get("PARTS", [])
            elif stack:
                stack[-1][1].setdefault(name, []).append(({k.upper(): v.strip('"') for k, v in self.MARKS.findall(m[2])}, value))

    def _offset(self, zone: str, when: datetime) -> timedelta | None:
        """How far that place's clock is ahead of world time at that moment. The file itself says so."""
        key = (zone, when.replace(minute=0, second=0))
        if key not in self.shift:
            best = None
            for part in self.zones.get(zone, []):
                began = datetime.strptime(part["DTSTART"][0][1][:15], "%Y%m%dT%H%M%S")
                times = repeats(began, part["RRULE"][0][1], when - 800 * DAY, when + timedelta(seconds=1)) if "RRULE" in part else [began]
                if times and (best is None or times[-1] > best[0]) and times[-1] <= when:
                    best = (times[-1], part["TZOFFSETTO"][0][1])
            if best is None:
                return None
            m = re.match(r"([+-])(\d\d)(\d\d)", best[1])
            self.shift[key] = (1 if m[1] == "+" else -1) * timedelta(hours=int(m[2]), minutes=int(m[3]))
        return self.shift[key]

    def _rule(self, text: str, zone: str) -> str:
        """Google gives the last time in world time. Turn it into the event's own time."""
        def own(m: re.Match) -> str:
            end = datetime.strptime(m[1], "%Y%m%dT%H%M%S")
            shift = timedelta(0) if zone == "UTC" else self._offset(zone, end) or timedelta(0)
            return f"UNTIL={end + shift:%Y%m%dT%H%M%S}"
        return re.sub(r"UNTIL=(\d{8}T\d{6})Z", own, text)

    def _here(self, when: datetime, zone: str) -> datetime:
        """By this laptop's clock. A time without a place is meant to be the same everywhere."""
        shift = timedelta(0) if zone == "UTC" else self._offset(zone, when) if zone else None
        return when if shift is None else when.replace(tzinfo=timezone(shift)).astimezone().replace(tzinfo=None)

    @staticmethod
    def _time(marks: dict, value: str) -> tuple[datetime, str, bool]:
        if "T" not in value:
            return datetime.strptime(value[:8], "%Y%m%d"), "", True
        return datetime.strptime(value[:15], "%Y%m%dT%H%M%S"), "UTC" if value.endswith("Z") else marks.get("TZID", ""), False

    def between(self, begin: datetime, until: datetime, owner: str = "") -> list[Event]:
        moved = {(e["UID"][0][1], self._here(*self._time(*e["RECURRENCE-ID"][0])[:2])) for e in self.events if "RECURRENCE-ID" in e and "UID" in e}
        found = []
        for e in self.events:
            try:
                found += self._one(e, begin, until, moved, owner)
            except (ValueError, KeyError, IndexError, OverflowError, TypeError):  # one odd entry must not hide the others
                continue
        return sorted(found, key=lambda e: (e.start, not e.all_day, e.title))

    def _one(self, e: dict, begin: datetime, until: datetime, moved: set, owner: str) -> list[Event]:
        word = lambda name: re.sub(r"\s+", " ", re.sub(r"\\(.)", lambda m: " " if m[1] in "nN" else m[1], e.get(name, [({}, "")])[0][1])).strip()
        if word("STATUS") == "CANCELLED" or any(marks.get("PARTSTAT") == "DECLINED" and owner and who.lower().endswith(owner.lower()) for marks, who in e.get("ATTENDEE", [])):
            return []
        start, zone, all_day = self._time(*e["DTSTART"][0])
        first = self._here(start, zone)
        if "DTEND" in e:
            long = self._here(*self._time(*e["DTEND"][0])[:2]) - first
        elif m := re.fullmatch(r"P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:\d+S)?)?", word("DURATION") or "-"):
            long = timedelta(weeks=int(m[1] or 0), days=int(m[2] or 0), hours=int(m[3] or 0), minutes=int(m[4] or 0))
        else:
            long = DAY if all_day else timedelta(0)
        times = [first]
        if "RRULE" in e and "RECURRENCE-ID" not in e:
            skip = {self._here(*self._time(marks, v)[:2]) for marks, vs in e.get("EXDATE", []) for v in vs.split(",")}
            times = [t for t in (self._here(w, zone) for w in repeats(start, self._rule(e["RRULE"][0][1], zone), begin - long - DAY, until + DAY)) if t not in skip and (e.get("UID", [({}, "")])[0][1], t) not in moved]
        where = re.sub(r"https?://\S+", "online", word("LOCATION"))
        return [Event(re.sub(r"https?://\S+", "", redact(word("SUMMARY")))[:80].strip() or "something without a title", t, t + long, all_day, where.split(",")[0][:50], word("TRANSP") != "TRANSPARENT")
                for t in times if t < until and (t + long > begin or t >= begin)]


# ---------------------------------------------------------------- her calendar
class Calendar:
    def __init__(self, store):
        self.store, self.reader, self.at, self.was = store, None, 0.0, ""
        self.again = 0.0  # after a failure she waits a moment before the next try

    @property
    def link(self) -> str:
        return self.store.kept("calendar_link")

    @staticmethod
    def fetch(link: str) -> str:
        if not LINK.fullmatch(link):
            raise Refused("That isn't a private Google Calendar address.")
        try:
            with httpx.Client(trust_env=False, timeout=15, verify=trust()) as http:
                reply = http.get(link)
        except (httpx.HTTPError, OSError):
            raise Refused("I couldn't reach your calendar.") from None  # the reason could quote the private address
        if reply.status_code in (400, 401, 403, 404):
            raise Refused("Google doesn't accept your calendar's private address any more. Run setup again to enter a new one.")
        if reply.status_code != 200 or not reply.text.lstrip().startswith("BEGIN:VCALENDAR") or len(reply.content) > BIGGEST:
            raise Refused("Google Calendar sent something I can't read.")
        return reply.text

    async def between(self, begin: datetime, until: datetime) -> list[Event]:
        link = self.link
        if not link:
            raise Refused(NOT_YET)
        if self.reader is None or link != self.was or time.time() - self.at > FRESH and time.time() > self.again:
            try:
                text = await asyncio.to_thread(self.fetch, link)
                self.reader, self.at, self.was = await asyncio.to_thread(Reader, text), time.time(), link
            except Refused:
                self.again = time.time() + 120
                if self.reader is None or link != self.was or time.time() - self.at > 24 * 3600:
                    raise
        return await asyncio.to_thread(self.reader.between, begin, until, unquote(LINK.fullmatch(link)[1]))


# ---------------------------------------------------------------- saying it
def clock(when: datetime) -> str:
    return when.strftime("%I:%M %p").lstrip("0").replace(":00", "")


def _line(e: Event) -> str:
    return f"{e.title} all day" if e.all_day else f"{e.title} at {clock(e.start)}{f' in {e.where}' if e.where and e.where != 'online' else ''}"


def overlaps(events: list[Event]) -> list[tuple[Event, Event]]:
    real = [e for e in events if e.busy and not e.all_day]
    return [(a, b) for i, a in enumerate(real) for b in real[i + 1:] if b.start < a.end and a.start < b.end]


def say_day(events: list[Event], day: str) -> str:
    """day: "today", "tomorrow" or "on Friday"."""
    if not events:
        return f"Nothing on your calendar {day}."
    more = f" and {len(events) - 5} more" if len(events) > 5 else ""
    text = f"You have {'one thing' if len(events) == 1 else f'{len(events)} things'} {day}: {join(list(map(_line, events[:5]))) if not more else ', '.join(map(_line, events[:5])) + more}."
    if both := overlaps(events):
        text += f" {both[0][0].title} and {both[0][1].title} overlap{f', and so do {len(both) - 1} others' if len(both) > 1 else ''}."
    return text


def say_days(events: list[Event], when: str) -> str:
    if not events:
        return f"Nothing on your calendar {when}."
    today, parts = datetime.now().date(), []
    for date in list(dict.fromkeys(max(e.start.date(), today) for e in events))[:5]:
        there = [e for e in events if max(e.start.date(), today) == date]
        name = {0: "Today", 1: "Tomorrow"}.get((date - today).days, f"{date:%A}" if (date - today).days < 7 else f"{date:%A} {date.day} {date:%B}")
        parts.append(f"{name}: {join(list(map(_line, there[:3])) + ([f'{len(there) - 3} more'] if len(there) > 3 else []))}.")
    left = len({max(e.start.date(), today) for e in events}) - len(parts)
    return " ".join(parts) + (f" And {left} more days with something on." if left > 0 else "")


TIMED = re.compile(r"\d\s*(?:am|pm|a\.m|p\.m|o'?clock|:\d\d)|\bat \w+|\bnoon\b", re.I)


@tool(Risk.READ, "Look at the user's Google Calendar: what is on, whether they are free, or when something is. The user hears the answer directly. To add an event, use draft_event.", looks="Look at your calendar",
      when="today, tomorrow, a weekday, a date, this week, next, or a day with a time to see if they are free?", about="Only events with these words, e.g. exam?")
async def read_calendar(ctx: Context, when: str = "today", about: str = "") -> Result:
    now, low = datetime.now(), (when or "today").lower().strip()
    today, about = now.replace(hour=0, minute=0, second=0, microsecond=0), about.strip()
    tell = lambda text: Result(True, text, private=True, told=TOLD)
    look = ctx.calendar.between  # type: ignore[attr-defined]
    fits = lambda e: all(w[:5] in e.title.lower() for w in re.findall(r"\w{3,}", about.lower()) if w not in ("the", "and"))
    if low == "next" or about and low in ("today", "any", "when"):
        found = [e for e in await look(now, today + 90 * DAY) if e.start > now and fits(e)]
        return tell(f"{'Your next' if about else 'Next is'} {'one is ' if about else ''}{found[0].title}, {spoken(found[0].start) if not found[0].all_day else say_date(found[0].start, today)}{f', in {found[0].where}' if found[0].where and found[0].where != 'online' else ''}."
                    if found else f"I see nothing {f'about {about} ' if about else ''}on your calendar in the next three months.")
    if "week" in low or "month" in low:
        begin = today + (7 - today.weekday()) * DAY if "next week" in low else now
        until = begin + (31 if "month" in low else 7) * DAY
        return tell(say_days([e for e in await look(begin, until) if fits(e)], "next week" if "next week" in low else "in the next month" if "month" in low else "in the next seven days"))
    at = now if low in ("today", "now", "tonight", "this evening", "this afternoon", "this morning") else parse_when(when)
    if not at:
        raise Refused(f"I couldn't work out which day \"{when}\" is.")
    day = at.replace(hour=0, minute=0, second=0, microsecond=0)
    events = [e for e in await look(day, day + DAY) if fits(e)]
    if low == "now" or TIMED.search(low) and at != day:
        then = [e for e in events if e.busy and not e.all_day and e.start < at + timedelta(minutes=5 if low == "now" else 60) and e.end > at]
        after = next((e for e in events if e.start > at and not e.all_day), None)
        return tell(f"No, you have {then[0].title} from {clock(then[0].start)} to {clock(then[0].end)}." if then else
                    f"You're free {'now' if low == 'now' else spoken(at)}." + (f" Next is {after.title} at {clock(after.start)}." if after else ""))
    if day == today:
        left = [e for e in events if e.end > now or e.start > now]
        return tell(say_day(left, "today") if left or not events else "Nothing more on your calendar today.")
    return tell(say_day(events, say_date(day, today)))


def say_date(day: datetime, today: datetime) -> str:
    ahead = (day.date() - today.date()).days
    return "today" if ahead == 0 else "tomorrow" if ahead == 1 else f"on {day:%A}" if 1 < ahead < 7 else f"on {day:%A} {day.day} {day:%B}"
