"""Turns "tomorrow at 5 pm" into a date. Small language models are poor at date
arithmetic, so the model passes the words through and this code does the maths."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
         "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "fifty": 50, "sixty": 60, "ninety": 90,
         "twenty five": 25, "twenty-five": 25, "thirty five": 35, "thirty-five": 35, "forty five": 45}
PARTS = {"morning": 9, "afternoon": 15, "evening": 18, "night": 21, "noon": 12, "midnight": 0}

_num = r"(\d+(?:\.\d+)?|" + "|".join(sorted(WORDS, key=len, reverse=True)) + r")"
_mon = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_day = r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
_day_short = r"(mon|tues?|wed|thu(?:rs)?|fri|sat|sun)"
I = re.IGNORECASE

R_IN = re.compile(rf"\b(?:in|after)\s+(half an hour|{_num}\s*(minutes?|mins?|hours?|hrs?|days?|weeks?))\b(?:\s+and\s+(a half))?", I)
R_ISO = re.compile(r"\b(?:on\s+|by\s+)?(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ](\d{1,2}):(\d{2})(?::\d{2})?)?\b", I)
R_DMY = re.compile(r"\b(?:on\s+|by\s+)?(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", I)
R_DM = re.compile(rf"\b(?:on\s+|by\s+)?(?:the\s+)?(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_mon}\b\.?(?:,?\s+(\d{{4}}))?", I)
R_MD = re.compile(rf"\b(?:on\s+|by\s+)?{_mon}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", I)
R_REL = re.compile(r"\b(?:by\s+|due\s+)?(day after tomorrow|tomorrow|tmrw|today|tonight)\b", I)
R_DAY = re.compile(rf"\b(?:(?:on|by|due)\s+)?(next\s+|this\s+|coming\s+)?{_day}\b", I)
# Short names need a lead-in word, so "register for SAT" is not a Saturday.
R_DAY_SHORT = re.compile(rf"\b(?:on|by|due|(next|this|coming))\s+{_day_short}\b", I)
R_TIME = re.compile(r"\b(?:at|by|around)?\s*\b(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\b\.?|p\.?m\b\.?)", I)
R_24 = re.compile(r"\b(?:at|by|around)?\s*\b([01]?\d|2[0-3]):([0-5]\d)\b", I)
R_BARE = re.compile(r"\b(?:at|by|around)\s+(\d{1,2})(?:\s*o'?clock)?\b(?!\s*(?:%|/|-))", I)
R_PART = re.compile(r"\b(in the |this |at |by )?(morning|afternoon|evening|night|noon|midnight)\b", I)


# The ears write numbers the way they were spoken: "at five", "half past six", "seven thirty in the evening".
_HOURS = "one two three four five six seven eight nine ten eleven twelve".split()
_MINUTES = {"oh five": 5, "o five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "twenty five": 25, "thirty": 30, "thirty five": 35, "forty": 40, "forty five": 45, "fifty": 50, "fifty five": 55}
_hour = rf"({'|'.join(sorted(_HOURS, key=len, reverse=True))})"
_minute = rf"({'|'.join(sorted(_MINUTES, key=len, reverse=True)).replace(' ', '[ -]')})"
_half = r"\s*(?:a\.?m\b|p\.?m\b|o'?\s?clock|in the (?:morning|afternoon|evening)|at night|tonight)"
R_PAST = re.compile(rf"(?<!from )(?<!between )\b(half|(?:a )?quarter|five|ten|twenty|twenty[ -]five)(?: minutes)? (past|to) (?:{_hour}|(\d{{1,2}}))\b", I)
R_SAID = re.compile(rf"\b(at|by|around|before|until|till)\s+{_hour}(?:[ -]{_minute})?(?={_half}|\s*$|\s*[,.!?;]|\s+(?:to|about|that|on|in|every|and|for|sharp|today|tomorrow|this|next|{'|'.join(DAYS)})\b)", I)
R_ALONE = re.compile(rf"\b{_hour}(?:[ -]{_minute})?(?={_half})", I)


def _digits(text: str) -> str:
    """Spoken times in figures, and nothing else: "two files" stays as it is."""
    def past(m: re.Match) -> str:
        hour, word = _HOURS.index(m[3].lower()) + 1 if m[3] else int(m[4]), m[1].lower().replace("-", " ")
        minutes = 30 if word == "half" else 15 if "quarter" in word else WORDS[word]
        if m[2].lower() == "to":
            hour, minutes = hour - 1 or 12, 60 - minutes
        return f"{hour}:{minutes:02d}"

    def clock(hour: str, minute: str | None) -> str:
        return str(_HOURS.index(hour.lower()) + 1) + (f":{_MINUTES[minute.lower().replace('-', ' ')]:02d}" if minute else "")
    text = R_PAST.sub(past, text)
    text = R_SAID.sub(lambda m: f"{m[1]} {clock(m[2], m[3])}", text)
    return R_ALONE.sub(lambda m: clock(m[1], m[2]), text)


def _n(text: str) -> float:
    return WORDS.get(text.lower(), 0) or float(text)


def extract_when(text: str, now: datetime | None = None) -> tuple[str, datetime | None]:
    """Return (text without the date words, the date). The date is None if there is none."""
    now, text = now or datetime.now(), _digits(text)
    cut: list[tuple[int, int]] = []

    def take(m: re.Match) -> re.Match:
        cut.append(m.span())
        return m

    def rest() -> str:
        # Blank out what is used, so "5 jan" is not read again as "5".
        chars = list(text)
        for a, b in cut:
            chars[a:b] = " " * (b - a)
        return "".join(chars)

    if m := R_IN.search(text):
        take(m)
        if m.group(1).lower() == "half an hour":
            when = now + timedelta(minutes=30)
        else:
            amount, unit = _n(m.group(2)) + (0.5 if m.group(4) else 0), m.group(3).lower()
            when = now + (timedelta(minutes=amount) if unit.startswith("min") else
                          timedelta(hours=amount) if unit.startswith("h") else
                          timedelta(days=amount) if unit.startswith("d") else timedelta(weeks=amount))
            if unit[0] in "dw":
                clock = _clock(rest(), take)
                if clock:
                    when = when.replace(hour=clock[0], minute=clock[1])
        return _clean(text, cut), when.replace(second=0, microsecond=0)

    date, clock, default = None, None, 9
    try:
        if m := R_ISO.search(text):
            date = datetime(int(m[1]), int(m[2]), int(m[3]))
            if m[4]:
                clock = (int(m[4]), int(m[5]))
        elif m := R_DM.search(text):
            date = _dated(int(m[1]), m[2], m[3], now)
        elif m := R_MD.search(text):
            date = _dated(int(m[2]), m[1], m[3], now)
        elif m := R_DMY.search(text):  # day first, as in India
            year = int(m[3]) + (2000 if len(m[3]) == 2 else 0) if m[3] else now.year
            date = datetime(year, int(m[2]), int(m[1]))
            if not m[3] and date.date() < now.date():
                date = date.replace(year=year + 1)
        elif m := R_REL.search(text):
            word = m[1].lower()
            ahead = 2 if word.startswith("day") else 1 if word in ("tomorrow", "tmrw") else 0
            date = datetime(now.year, now.month, now.day) + timedelta(days=ahead)
            default = 20 if word == "tonight" else 18 if ahead == 0 else 9
        elif m := (R_DAY.search(text) or R_DAY_SHORT.search(text)):
            target = next(i for i, d in enumerate(DAYS) if d.startswith(m[2].lower()[:3]))
            ahead = (target - now.weekday()) % 7
            if (m[1] or "").strip().lower() == "next":
                ahead = target - now.weekday() + 7  # that day in the next calendar week
            date = datetime(now.year, now.month, now.day) + timedelta(days=ahead)
    except ValueError:  # 31/02 and friends
        return text.strip(), None
    if m:
        take(m)
    evening = bool(re.search(r"\b(tonight|evening|night)\b", text, I))
    clock = clock or _clock(rest(), take, evening, dated=date is not None)
    if date is None and clock is None:
        return text.strip(), None
    if date is None:
        when = now.replace(hour=clock[0], minute=clock[1], second=0, microsecond=0)
        if when <= now:
            when += timedelta(hours=12) if clock[2] and clock[0] < 12 and when + timedelta(hours=12) > now else timedelta(days=1)
        return _clean(text, cut), when
    hour, minute = (clock[0], clock[1]) if clock else (default, 0)
    when = date.replace(hour=hour, minute=minute)
    if when <= now and when.date() == now.date():
        if (R_DAY.search(text) or R_DAY_SHORT.search(text)) and not R_REL.search(text):
            when += timedelta(days=7)
        elif clock is None:  # "today", said in the evening
            when = min(now + timedelta(hours=1), now.replace(hour=23, minute=59)).replace(second=0, microsecond=0)
        elif len(clock) > 2 and clock[2] and hour < 12:
            when += timedelta(hours=12)
    return _clean(text, cut), when


def _dated(day: int, month: str, year: str | None, now: datetime) -> datetime:
    date = datetime(int(year) if year else now.year, MONTHS.index(month.lower()[:3]) + 1, day)
    if not year and date.date() < now.date():
        date = date.replace(year=now.year + 1)
    return date


def _clock(text: str, take, evening: bool = False, dated: bool = True) -> tuple[int, int, bool] | None:
    """(hour, minute, ambiguous). Ambiguous means no am or pm was given."""
    if (m := R_TIME.search(text)) and 1 <= int(m[1]) <= 12 and int(m[2] or 0) < 60:
        take(m)
        return int(m[1]) % 12 + (12 if m[3].lower().startswith("p") else 0), int(m[2] or 0), False
    part = R_PART.search(text)
    if part and not dated and not part[1]:
        part = None  # "buy night cream" has no time in it
    if m := R_24.search(text):
        take(m)
        hour, minute = int(m[1]), int(m[2])
        vague = len(m[1]) == 1
    elif (m := R_BARE.search(text)) and 1 <= int(m[1]) <= 23:
        take(m)
        hour, minute, vague = int(m[1]), 0, int(m[1]) <= 12
    elif part:
        take(part)
        return PARTS[part[2].lower()], 0, False
    else:
        return None
    if part:
        take(part)
    word = part[2].lower() if part else ""
    if vague and hour < 12:
        if evening or word in ("afternoon", "evening", "night"):
            return hour + 12, minute, False
        if word == "morning":
            return hour, minute, False
        if hour <= 6:  # "at 5" nearly always means the afternoon
            return hour + 12, minute, False
        return hour, minute, True
    return hour, minute, False


def _clean(text: str, cut: list[tuple[int, int]]) -> str:
    for a, b in sorted(cut, reverse=True):
        text = text[:a] + " " + text[b:]
    text = re.sub(r"\s+", " ", text).strip(" ,.;:-")
    return re.sub(r"\s+(?:on|at|by|due|for|before)$", "", text, flags=I).strip(" ,.;:-")


def parse_when(text: str, now: datetime | None = None) -> datetime | None:
    return extract_when(text, now)[1]


def duration_seconds(text: str) -> float | None:
    if re.search(r"\bhalf an hour\b", text, I):
        return 1800
    total, found = 0.0, False
    for amount, unit in re.findall(rf"\b{_num}[\s-]*(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b", text, I):
        found = True
        total += _n(amount) * (1 if unit[0] in "sS" else 60 if unit[0] in "mM" else 3600)
    if found and re.search(r"\band a half\b", text, I):
        total += 1800 if re.search(r"\bhours?\b", text, I) else 30
    return total if found and total > 0 else None


def spoken(when: datetime, now: datetime | None = None) -> str:
    now = now or datetime.now()
    clock = when.strftime("%I:%M %p").lstrip("0").replace(":00", "")
    days = (when.date() - now.date()).days
    if days == 0:
        return f"today at {clock}"
    if days == 1:
        return f"tomorrow at {clock}"
    if days == -1:
        return f"yesterday at {clock}"
    if 1 < days < 7:
        return f"{when.strftime('%A')} at {clock}"
    year = f" {when.year}" if when.year != now.year else ""
    return f"{when.strftime('%A')} {when.day} {when.strftime('%B')}{year} at {clock}"
