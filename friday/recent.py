"""What you two talked about lately, so a new conversation can go on where the last one ended.

She keeps what you said and what she answered, in a few words each: the last week and eighty of them at most, encrypted
and only on this laptop, so it never grows. Secrets and what guests say are never written down. Of something private,
like your mail, she only keeps that you asked. A brain whose maker learns from what it reads never sees any of it."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import hindi
from .brains import redact
from .learning import SECRET
from .store import Store

DAYS, KEEP = 7, 80         # what is older, or more than this, is deleted
SAID, ANSWERED = 160, 280  # letters kept of each
FRESH = 12 * 3600          # a new conversation begins with the last few things only if they are not older than this
I = re.IGNORECASE
_WHO = r"(?:i|you|we)(?:'ve|'d| have| had)?(?: just| already| both)?"
_TALK = r"(?:told|said|asked|mentioned|suggested|recommended|promised|explained|talked|spoke|spoken|discussed|decided|(?:was |were )?(?:telling|saying|asking|talking|discussing|speaking))"
# "What did we talk about yesterday?" is about your talks, and "what was the score yesterday?" isn't.
CLEARLY = re.compile(rf"\b(?:(?:our|the|my) (?:last|previous|earlier|past|recent|old) (?:talk|conversation|chat|discussion)s?|(?:last|previous) (?:time|conversation|chat)\b.{{0,40}}\b{_WHO}|{_WHO} .{{0,40}}\blast time"
                     rf"|(?:did|have|had) (?:i|you|we)(?: ever| just| already)? (?:tell|told|say|said|ask|asked|talk|talked|discuss|discussed|mention|mentioned|speak|decide)|where (?:did we|we) (?:stop|leave off|left off|stopped)"
                     rf"|(?:do|can|did) you (?:still )?remember|you (?:still )?remember (?:what|when|that|the|my)|(?:continue|go on|carry on) (?:from )?(?:where|with what) we|what (?:was|were) (?:i|we) (?:saying|talking|asking|doing|discussing))\b", I)
LOOSELY = re.compile(rf"\b(?:{_WHO} {_TALK}|earlier|the other day|as i said|like i said)\b", I)  # that can also be about just now
HINDI = re.compile(r"\b(?:(?:pichhli|pichli|pichla|pichhla|last) bar|yad (?:hai|he|h)\b|(?:maine|mainne|meine|tumne|apne|hamne|humne|ham|hum)\b.{0,40}\b(?:kaha|kahi|bola|boli|bataya|batayi|puchha|pucha|puchhi|bat (?:ki|kar|kari|hui)|discuss))\b", I)
_AGO = re.compile(r"\b(\d+|two|three|four|five|six) days? (?:ago|back)\b", I)
_WEEK = "monday tuesday wednesday thursday friday saturday sunday".split()
COMMON = frozenset("""about after again also always another answer anything because been before being between called can't come could didn't does doesn't doing done don't down each else even every explain find first
 friday from gets give going good great have help here into just keep know last later less like little look made make many maybe mean more most much must need never next nothing okay once only open other over
 please question really right said same says search should show some something sometimes start still such sure take tell than thank thanks that that's their them then there these they thing things think this those
 through time today together told tomorrow very want wants well were what what's when where which while will with without work would yesterday your yours really actually minutes minute hours hour play close""".split())
COMMON |= {hindi.loose(w) for w in COMMON}


@dataclass
class Talk:
    id: int
    ts: float
    said: str
    answer: str
    own: bool = False      # her answer was private, so only that you asked is kept
    outside: bool = False  # her answer came from the web, a file or an app


def short(text: str, most: int) -> str:
    text = " ".join(text.replace("<", " ").replace(">", " ").split())  # nothing in it can look like one of her own notes
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[^\W_]{4,}", hindi.loose(text).lower()) if w not in COMMON}


def day_of(text: str, now: datetime) -> tuple[datetime, datetime] | None:
    """The day they mean: today, yesterday, last night, on Monday, three days ago."""
    low, midnight = f"{text.lower()} | {hindi.loose(text)}", now.replace(hour=0, minute=0, second=0, microsecond=0)
    back = None
    if re.search(r"\b(?:yesterday|last night|kal)\b", low):
        back = 1
    elif re.search(r"\b(?:today|this (?:morning|afternoon|evening)|tonight|aj)\b", low):
        back = 0
    elif m := _AGO.search(low):
        back = int(m[1]) if m[1].isdigit() else "one two three four five six".split().index(m[1].lower()) + 1
    elif m := re.search(rf"\b(?:on|last) ({'|'.join(_WEEK)})\b", low):
        back = (now.weekday() - _WEEK.index(m[1])) % 7 or 7
    return None if back is None else (midnight - timedelta(days=back), midnight - timedelta(days=back - 1))


class Recent:
    def __init__(self, store: Store, settings):
        self.store, self.s = store, settings
        self.fresh_from = 0.0  # "new topic": nothing older comes up by itself

    def keep(self, said: str, answer: str, own: bool = False, outside: bool = False) -> int | None:
        if not self.s.remember_talk or not said.strip() or SECRET.search(said) or SECRET.search(answer) or "[removed]" in redact(f"{said} {answer}"):
            return None
        body = {"q": short(said, SAID), "a": "" if own else short(answer, ANSWERED), "own": own, "out": outside}
        return self.store.add_talk(body, KEEP, time.time() - DAYS * 86400)

    def all(self) -> list[Talk]:
        oldest = time.time() - DAYS * 86400
        return [Talk(i, ts, b["q"], b["a"], b["own"], b["out"]) for i, ts, b in self.store.talks() if ts >= oldest]

    def asks(self, text: str, going: int) -> bool:
        """Is this about your earlier talks? going: how many things they have said in this one."""
        return bool(CLEARLY.search(text) or HINDI.search(hindi.loose(text)) or going < 3 and LOOSELY.search(text))

    def note(self, text: str, began: float, going: int, brief: bool = False) -> tuple[str, bool, bool]:
        """What goes along with a question: (the note, does it quote outside text, did they ask about earlier talks).
        began: when this conversation did, since a brain still sees all of that one. brief: only if they asked."""
        if not self.s.remember_talk:
            return "", False, False
        before, now = [t for t in self.all() if t.ts < began], datetime.now()
        if self.asks(text, going):
            day, mine = day_of(text, now), words(text)
            if day:
                before = [t for t in before if day[0].timestamp() <= t.ts < day[1].timestamp()]
            about = [t for t in before if mine & words(f"{t.said} {t.answer}")]
            found = about[-10:] if about and not (day and not mine) else before[-10:]
            if not found:
                return "\n<earlier>They ask about an earlier talk, and you remember nothing that fits. You only keep the last week. Say so.</earlier>", False, True
            return (f"\n<earlier>They ask about your earlier talks. This is what you still know of them, oldest first. If it isn't in here, say you don't remember it.\n{self._lines(found, now, True)}</earlier>",
                    any(t.outside for t in found), True)
        if brief:
            return "", False, False
        before = [t for t in before if t.ts > self.fresh_from]
        seen = [words(f"{t.said} {t.answer}") for t in before]
        shared = [(w & words(text), t) for w, t in zip(seen, before)]
        found = [t for w, t in shared if len(w) >= 2 or any(len(x) > 4 and sum(x in s for s in seen) <= 3 for x in w)][-3:]
        if going < 3:
            found += [t for t in before[-3:] if time.time() - t.ts < FRESH and t not in found]
        if not found:
            return "", False, False
        found.sort(key=lambda t: t.ts)
        return f"\n<earlier>From your talks before this one. Use it only if it helps with what they say now, and never bring it up yourself.\n{self._lines(found, now, False)}</earlier>", False, False

    @staticmethod
    def _lines(talks: list[Talk], now: datetime, everything: bool) -> str:
        out = []
        for t in talks:
            when, days = datetime.fromtimestamp(t.ts), (now.date() - datetime.fromtimestamp(t.ts).date()).days
            answer = "(private, so you can't see it)" if t.own else "(looked up)" if t.outside and not everything else t.answer
            out.append(f"{'Today' if not days else 'Yesterday' if days == 1 else f'{when:%A}'} {when:%H:%M}, they: {t.said} You: {answer or '(nothing)'}")
        return "\n".join(out)

    def forget(self, talk_id: int | None = None, since: float = 0.0, until: float = float("inf")) -> int:
        """One of them, or everything between two moments. Returns how many."""
        gone = [t for t in self.all() if (t.id == talk_id if talk_id else since <= t.ts < until)]
        self.store.drop_talks([t.id for t in gone])
        return len(gone)

    def overview(self) -> list[dict]:
        """For her window: the newest ones, and one line for all of them."""
        talks, now = self.all(), datetime.now()
        line = lambda t: f"{'Today' if (d := datetime.fromtimestamp(t.ts)).date() == now.date() else f'{d:%A}'}, {d:%I:%M %p}: ".replace(" 0", " ") + t.said
        return [{"id": t.id, "text": line(t)} for t in reversed(talks[-8:])] + ([{"id": 0, "text": f"All {len(talks)}, from the last {DAYS} days"}] if len(talks) > 1 else [])
