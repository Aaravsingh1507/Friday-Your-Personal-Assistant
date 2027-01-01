"""How FRIDAY learns. Nothing leaves the laptop and the language model itself is not
retrained; she builds an encrypted memory of how you work:

  phrases   you say something in your own way, it works, and next time she knows it at once
  fixes     "no, I meant ..." replaces what she had learned for that phrase
  routines  "when I say study time, open VS Code and set a timer for 50 minutes"
  habits    apps you open around the same time on several days, which she may offer
  facts     things you mention about yourself, kept only after you say yes
  hearing   when you correct what she heard, she knows it the next time
  lessons   "from now on, keep it shorter": how you want her to be, in your own words

Two limits are fixed in code. She never learns from a chat that has read a file, so a
document cannot teach her anything. And nothing she learns can skip the permission step.
"""
from __future__ import annotations

import json
import math
import re
import time
from collections import defaultdict
from datetime import datetime
from difflib import SequenceMatcher

from .store import Store

PHRASE_TOOLS = {"open_app", "open_file", "open_website", "close_app", "volume", "lock_screen", "organize_folder", "list_folder", "list_tasks", "laptop_status"}
HABIT_DAYS = 3        # on how many different days before it counts as a habit
HABIT_WINDOW = 90     # minutes either side of the usual time
KEEP_DAYS = 90
VAGUE = re.compile(r"\b(it|that|this|them|those|these|one|again|same|first|last|next|other|here|there)\b")
LESSONS = 12          # and the oldest makes room
HOW = (r"(?:say|call|tell|speak|talk|answer|reply|respond|use|give|read|start|begin|end|finish|repeat|add|greet|address|explain|keep|be|make|put|round|show|mention|include|skip|leave out|"
       r"sum(?:marize)?|spell|shout|joke|interrupt|translate|describe|remember|check|look|wait|apologi[sz]e|thank|pronounce|sound|sing|laugh|write)")
LESSON = re.compile(rf"^(?:(?:from (?:now|today) on(?:wards)?|from today|whenever you (?:answer|talk|speak|reply)(?: to me)?|when you (?:answer|talk|speak|reply)(?: to me)?)\W+(?:please\W+)?(?!(?:i|i'll|i'm|we|he|she|they|it|there|the|my|this|that)\b)(.{{6,200}})"
                    rf"|(?:next time|in (?:the )?future)\W+((?:(?:please|just|only|you (?:should|must|can)|always|never|don'?t|do not)\W+)*{HOW}\b.{{3,200}})"
                    rf"|((?:(?:always|never|don'?t ever|do not ever|you should (?:always|never))\s+(?:please\s+)?{HOW}|(?:you should )?stop (?:saying|calling me|telling me|repeating|starting every|ending every|adding)|(?:don'?t|do not) call me"
                    rf"|(?:don'?t|do not) (?:start|begin|end|finish) (?:your|every|each|with|by)|(?:keep|make) your (?:answers|replies|sentences))\b.{{3,200}})"
                    r"|(?!(?:i|i'll|i'm|i've|we|we'll|he|she|they|it|it's|my|the|this|that|there)\b)(.{6,200}?),? from now on)$", re.I)
# Asking first, knowing your voice, and keeping secrets are not a matter of taste.
NOT_THIS = re.compile(r"\b(?:permissions?|approv\w+|confirm\w*|password|passcode|pin|without asking|(?:don'?t|do not|never|stop) (?:ever )?(?:ask|check)\w*|number on (?:the|your) screen|voice lock|security|safety|rules?)\b", re.I)
SECRET = re.compile(r"\b(password|passcode|pin|otp|cvv|aadhaar|pan number|card number|account number|api key|secret)\b", re.I)


def plain(text: str) -> str:
    return " ".join(re.findall(r"[\w'.\u0900-\u0963]+", text.lower())).strip(" .")


class Learner:
    def __init__(self, store: Store):
        self.store = store

    # Phrases and fixes
    def learn_phrase(self, said: str, tool: str, args: dict, title: str) -> int | None:
        key = plain(said)
        if tool not in PHRASE_TOOLS or not key or len(key.split()) > 10 or VAGUE.search(key):
            return None
        for old in self.store.learned("phrase"):
            if old["key"] == key:
                self.store.unlearn(old["id"])
        return self.store.learn("phrase", key, {"tool": tool, "args": args, "title": title})

    def phrase(self, said: str) -> dict | None:
        key = plain(said)
        return next((p for p in self.store.learned("phrase") if p["key"] == key), None)

    # What she hears wrong again and again
    def learn_hearing(self, heard: str, meant: str, worked: bool) -> bool:
        """worked: what she heard was a good command of its own. Then once could be a change of mind, and she waits for the second time."""
        a, b = plain(heard), plain(meant)
        old = next((h for h in self.store.learned("heard") if h["key"] == a), None)
        one, two = a.split(), b.split()
        changed = [(one[i:j], two[k:n]) for what, i, j, k, n in SequenceMatcher(None, one, two).get_opcodes() if what != "equal"]
        # Cats and dogs don't sound alike, so that was a change of mind.
        alike = all(x and y and SequenceMatcher(None, "".join(x), "".join(y)).ratio() >= 0.58 for x, y in changed)
        if not a or a == b or not alike or len(two) > 12 or SECRET.search(meant):
            if old and a == b:
                self.store.unlearn(old["id"])
            return False
        sure = not worked or bool(old and plain(old["body"]["means"]) == b)
        if old:
            self.store.unlearn(old["id"])
        pairs = [[" ".join(x), " ".join(y)] for x, y in changed if len(x) < 4 and len(y) < 4]
        self.store.learn("heard", a, {"means": meant.strip(" ."), "sure": sure, "pairs": pairs[:2]})
        for extra in self.store.learned("heard")[:-40]:
            self.store.unlearn(extra["id"])
        return sure

    def unhear(self, said: str) -> None:
        """You said it was wrong, so what she thought it meant goes."""
        for h in self.store.learned("heard"):
            if h["key"] == plain(said) and h["body"]["sure"]:
                self.store.unlearn(h["id"])

    def heard(self, said: str) -> str:
        """What this means, if she has heard it wrong before."""
        key = plain(said)
        return next((h["body"]["means"] for h in self.store.learned("heard") if h["key"] == key and h["body"]["sure"]), "")

    def misheard(self) -> list[str]:
        """Words for the brain to watch out for."""
        return [f"\"{a}\" was {b}" for h in self.store.learned("heard")[-8:] for a, b in h["body"]["pairs"]][-8:]

    # How you want her to be
    def add_lesson(self, text: str) -> None:
        text = " ".join(text.split()).strip(" .")
        text = text[:1].upper() + text[1:]
        for old in self.store.learned("lesson"):
            if SequenceMatcher(None, old["key"].lower(), text.lower()).ratio() > 0.8:
                self.store.unlearn(old["id"])
        self.store.learn("lesson", text, {})
        for extra in self.store.learned("lesson")[:-LESSONS]:
            self.store.unlearn(extra["id"])

    def lessons(self) -> list[str]:
        return [x["key"] for x in self.store.learned("lesson")]

    # Routines
    def add_routine(self, name: str, steps: list[str]) -> int:
        key = plain(name)
        for old in self.store.learned("routine"):
            if old["key"] == key:
                self.store.unlearn(old["id"])
        return self.store.learn("routine", key, {"steps": steps})

    def routine(self, said: str) -> dict | None:
        key = plain(said)
        best = max(self.store.learned("routine"), key=lambda r: SequenceMatcher(None, r["key"], key).ratio(), default=None)
        return best if best and SequenceMatcher(None, best["key"], key).ratio() >= 0.88 else None

    # Habits
    def saw(self, tool: str, args: dict, title: str) -> None:
        if tool == "open_app":
            self.store.add_habit({"tool": tool, "args": args, "title": title}, time.time() - KEEP_DAYS * 86400)

    def habits(self) -> list[dict]:
        groups: dict[str, list[tuple[datetime, dict]]] = defaultdict(list)
        for ts, body in self.store.habits():
            groups[body["title"]].append((datetime.fromtimestamp(ts), body))
        out = []
        for title, seen in groups.items():
            angles = [(w.hour * 60 + w.minute) / 1440 * 2 * math.pi for w, _ in seen]  # times go round a clock, so 23:50 and 00:10 are close
            usual = math.atan2(sum(map(math.sin, angles)), sum(map(math.cos, angles))) / (2 * math.pi) * 1440 % 1440
            near = {w.date() for w, _ in seen if _apart(w.hour * 60 + w.minute, usual) <= HABIT_WINDOW}
            if len(near) >= HABIT_DAYS:
                out.append({"title": title, "minute": round(usual), "days": len(near), "last": max(w for w, _ in seen), **seen[-1][1]})
        return sorted(out, key=lambda h: -h["days"])

    def offer(self, now: datetime | None = None) -> dict | None:
        """Something you usually do about now and haven't done today. Two refusals in two weeks end the offers."""
        now = now or datetime.now()
        no = [d["key"] for d in self.store.learned("refused") if d["created"] > now.timestamp() - 14 * 86400]
        for h in self.habits():
            if _apart(now.hour * 60 + now.minute, h["minute"]) <= HABIT_WINDOW and h["last"].date() != now.date() and no.count(h["title"]) < 2:
                return h
        return None

    def refused_offer(self, title: str) -> None:
        self.store.learn("refused", title, {})

    # Facts, held until you approve them
    def suggest_facts(self, facts: list) -> int:
        known = [m["text"] for m in self.store.memories()] + [p["key"] for p in self.store.learned("fact?")] + [p["key"] for p in self.store.learned("fact-no")]
        added = 0
        for fact in facts[:3]:
            fact = " ".join(str(fact).split())
            if not 8 <= len(fact) <= 160 or SECRET.search(fact) or any(SequenceMatcher(None, fact.lower(), k.lower()).ratio() > 0.75 for k in known):
                continue
            self.store.learn("fact?", fact, {})
            known.append(fact)
            added += 1
        return added

    def decide_fact(self, item_id: int, keep: bool) -> None:
        item = next((p for p in self.store.learned("fact?") if p["id"] == item_id), None)
        if item:
            self.store.unlearn(item_id)
            if keep:
                self.store.remember(item["key"])
            else:
                self.store.learn("fact-no", item["key"], {})  # so the same thing isn't suggested again

    def forget_habit(self, title: str) -> None:
        self.store.drop_habits(title)

    def overview(self) -> dict:
        def clock(minute: int) -> str:
            return datetime(2000, 1, 1, minute // 60 % 24, minute % 60).strftime("%I:%M %p").lstrip("0")
        return {"ask": [{"id": p["id"], "text": p["key"]} for p in self.store.learned("fact?")],
                "lessons": [{"id": x["id"], "text": x["key"]} for x in self.store.learned("lesson")],
                "heard": [{"id": h["id"], "text": f"“{h['key']}” means “{h['body']['means']}”"} for h in self.store.learned("heard") if h["body"]["sure"]],
                "facts": [{"id": m["id"], "text": m["text"]} for m in self.store.memories()],
                "phrases": [{"id": p["id"], "text": f"“{p['key']}”: {p['body']['title']}"} for p in self.store.learned("phrase")],
                "routines": [{"id": r["id"], "text": f"“{r['key']}”: {', then '.join(r['body']['steps'])}"} for r in self.store.learned("routine")],
                "habits": [{"id": h["title"], "text": f"{h['title']} around {clock(h['minute'] // 15 * 15)}, on {h['days']} days"} for h in self.habits()]}


def _apart(a: float, b: float) -> float:
    gap = abs(a - b) % 1440
    return min(gap, 1440 - gap)


FACT_PROMPT = """Below are messages the user wrote to their assistant. List lasting facts the user states about themselves that would help the assistant later: their studies, projects, people, preferences, routines.
Write each fact as one short sentence starting with "{name}". Only use what is written. Skip one-off requests, tasks, questions, guesses, health, money, religion, politics and anything secret.
If there is nothing lasting, return an empty list. Most of the time the list is empty.

Already known:
{known}

Messages:
{messages}"""
FACT_FORMAT = {"type": "object", "properties": {"facts": {"type": "array", "items": {"type": "string"}, "maxItems": 3}}, "required": ["facts"]}


def read_facts(reply: str) -> list:
    try:
        facts = json.loads(reply).get("facts", [])
        return facts if isinstance(facts, list) else []
    except (ValueError, AttributeError):
        return []
