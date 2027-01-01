"""Finds hackathons for you and your team, and registers you for the best ones.

You say where to look, and who is on the team. She reads the public lists of the sites in platforms.py, keeps what
fits (your cities and colleges, your team's size, free, still open, not on the same days as another one) and
puts the best first. That is worked out here, without a brain, so nobody can talk her into something.
When you ask her to register you, she does all of it. Doing that by herself, without being asked each time, is a
permission of its own. You give it once, and "stop registering" takes it back. She uses a browser in which you have signed in yourself (see steer.py and enrol.py)."""
from __future__ import annotations

import json
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime

import httpx
import psutil

from . import platforms, steer, system
from .addresses import WHOLE as ADDRESS
from .enrol import MEMBER, Outcome, Who, enrol, kind_of, plain, understood
from .notes import note
from .people import book, who as typed_in
from .platforms import ALONE, ODD, SITES, Hackathon
from .policy import Plan, Refused, Result, Risk
from .quick import YES
from .post import ASKED, Post, Unsure, connected, name_words, out_loud
from .tools import Context, Expect, choice, join, number, tool
from .wishes import CITIES, WISHES, offers

I = re.I
EVERY = 12 * 3600        # seconds between two searches of her own
WEEK = 7 * 86400
MOST = 5                 # registrations in a week at the very most, whatever anybody says
LOOK_AT = 12             # of the best ones she reads the details
SIGNED_OUT = "You're not signed in to {0} yet. Say sign in to {0}, and do it once in the window that opens."


# ---------------------------------------------------------------- what you told her
EMPTY = {"cities": [], "colleges": [], "mode": "offline", "must": [], "biggest": 0, "least_prize": 0, "told": [], "team": [], "team_name": "", "auto": False, "a_week": 2, "me": {}, "answers": {}, "done": [], "asks": [], "next": 0.0, "pause": 0.0, "proved": [], "known": {}}
_changing = threading.RLock()


def load(store) -> dict:
    text = store.kept("hackathons")
    return {**json.loads(json.dumps(EMPTY)), **(json.loads(text) if text else {})}


class change:
    """with change(store) as h: h["cities"] = [...]"""

    def __init__(self, store):
        self.store = store

    def __enter__(self) -> dict:
        _changing.acquire()
        self.h = load(self.store)
        return self.h

    def __exit__(self, kind, *_) -> None:
        try:
            if kind is None:
                self.store.keep("hackathons", json.dumps(self.h, ensure_ascii=False))
        finally:
            _changing.release()


def told_me(h: dict, kind: str, value: str) -> None:
    """Something about you that is right from now on, whatever you answered in a form before."""
    h["me"][kind] = value
    h["answers"] = {ask: said for ask, said in h["answers"].items() if kind_of(ask) != kind}


def lives(store, where: str) -> None:
    """Where you live, from the settings. Only once: after that, what you type into the form about yourself counts."""
    if where and store.get_meta("location") != where:
        with change(store) as h:
            told_me(h, "city", where)
        store.set_meta("location", where)


# ---------------------------------------------------------------- places
SAME = [{"gurgaon", "gurugram"}, {"bangalore", "bengaluru", "bengluru"}, {"mumbai", "bombay"}, {"kolkata", "calcutta"}, {"chennai", "madras"}, {"pune", "poona"}, {"mysore", "mysuru"}, {"kochi", "cochin"},
        {"prayagraj", "allahabad"}, {"varanasi", "banaras", "benares"}, {"trivandrum", "thiruvananthapuram"}, {"vizag", "visakhapatnam"}, {"vadodara", "baroda"}, {"mohali", "sas nagar"}]
AROUND = {"ncr", "delhi ncr"}
NCR = ("delhi", "noida", "gurgaon", "gurugram", "ghaziabad", "faridabad")
LITTLE = {"of", "the", "and", "at", "for", "in", "campus", "college", "s"}
COMMON = {"university", "institute", "technology", "engineering", "institution", "school", "management", "science", "sciences"}


def spoken_list(text: str) -> list[str]:
    parts = [re.sub(r"^(?:the|also|in|at|city of|cities?|colleges?)\s+", "", p.strip(" ."), flags=I) for p in re.split(r"\s*(?:[,;&\n]|\band\b|\bor\b)\s*", text)]
    return list(dict.fromkeys(p for p in parts if len(p) > 1))[:15]


def letters_joined(text: str) -> str:
    """"I I T Delhi" is IIT Delhi."""
    return re.sub(r"\b(?:[A-Za-z][ .]+){1,5}[A-Za-z]\b(?=\W|$)", lambda m: re.sub(r"[ .]", "", m[0]).upper(), text)


WHERE = re.compile(r"\b(?:venue|location|campus|address|held|at|in)\b.{0,90}", I)


def in_city(city: str, h: Hackathon) -> bool:
    city, place = plain(city), plain(h.place)
    if place in CITIES:  # it names its city, so an address like "Delhi Road" doesn't count
        text = place
    elif h.where:
        text = plain(h.where)
    else:  # only a description: the title, and the lines that say where something is
        title, *lines = h.said.split("\n")
        text = " ".join([plain(title), *(plain(m[0]) for line in lines for m in WHERE.finditer(line))])
    names = NCR if city in AROUND else next((same for same in SAME if city in same), {city})
    if city == "noida":
        text = text.replace("greater noida", " ")
    return any(f" {n} " in f" {text} " for n in names)


def at_college(college: str, h: Hackathon) -> bool:
    """IIT Delhi is "Indian Institute of Technology (IIT), Delhi", and Delhi University is not just any university in Delhi."""
    ours = [w for w in plain(letters_joined(college)).split() if w not in LITTLE]
    host = [w for w in plain(f"{h.host} {h.title}").split() if w not in LITTLE]
    head = [w for w in plain(re.split(r"[,(]", h.host)[0]).split() if w not in LITTLE]
    short = "".join(w[0] for w in head)
    if not ours:
        return False
    if len(ours) > 2 and "".join(w[0] for w in ours) in host:
        return True
    if not set(ours) <= {*host, *([short] if len(short) > 2 else [])}:
        return False
    cities = {w for same in SAME for w in same} | set(NCR) | {plain(h.place)}
    return bool(set(ours) - COMMON - cities) or set(head) <= set(ours)


# ---------------------------------------------------------------- the lists
_seen: tuple[float, list[Hackathon]] = (0.0, [])


def everything(store) -> tuple[list[Hackathon], list[str]]:
    """All that are open now, and the sites that didn't answer."""
    global _seen
    if time.time() - _seen[0] < 1800:
        return _seen[1], []
    h = load(store)
    found, silent = platforms.read_all(h)
    with change(store) as now:
        now["known"] = h["known"]
    if not set(silent) & set(ALONE):
        _seen = (time.time(), found)
    return found, silent


# ---------------------------------------------------------------- what fits, and what is best
def by_her(x: Hackathon) -> bool:
    """Whether she can register you there herself. For the others she opens the page."""
    return x.site in ALONE and not x.elsewhere


def fits(x: Hackathon, h: dict, where: list[str] | None = None) -> bool:
    if x.online:  # there the place doesn't matter, unless you named one just now
        return h["mode"] != "offline" and (not where or any(at_college(w, x) for w in where))
    return h["mode"] != "online" and (any(in_city(p, x) for p in where or h["cities"]) or any(at_college(p, x) for p in where or h["colleges"]))


def why_not(x: Hackathon, h: dict, now: float | None = None) -> str:
    """Why she wouldn't register you for this one, or nothing."""
    now, people = now or time.time(), len(h["team"]) + 1
    if any(d["key"] == x.key and d["state"] == "in" for d in h["done"]):
        return "you're registered for it already"
    if x.closes and x.closes < now + 3600 or x.opens > now:
        return "registration isn't open"
    if x.barred:
        return x.barred
    if not x.free:
        return "it costs money"
    if people < x.least or 0 < x.most < people:
        return f"teams there have {x.least if x.least == x.most else f'{x.least} to {x.most}'} people, and you are {people}"
    if len(x.held) == 2 and (clash := next((d for d in h["done"] if d["key"] != x.key and d["state"] in ("in", "maybe") and len(d.get("held") or []) == 2 and d["held"][0] < x.held[1] + 43200 and x.held[0] < d["held"][1] + 43200), None)):
        return f"it's on the same days as {clash['title']}"
    return ""


def misses(x: Hackathon, h: dict) -> tuple[str, str]:
    """(which of your wishes it doesn't meet, which ones it says nothing about)"""
    if h["biggest"] and x.most > h["biggest"]:
        return f"teams there can have {x.most} people", ""
    if x.prize < h["least_prize"]:
        return "the prize is too small", ""
    says = {w: offers(x.said, w) for w in h["must"]}
    return join([f"no {w}" for w, s in says.items() if s == "no"]), join([w for w, s in says.items() if not s] + (["how big a team may be"] if h["biggest"] and not x.most else []))


def score(x: Hackathon, h: dict) -> float:
    """Higher is better: your colleges first, then prizes, a well-known host, and how many others go."""
    known = re.search(r"\b(?:iit|nit|iiit|iisc|bits|iim|google|microsoft|amazon|ibm|nvidia|intel|samsung|adobe|government|ministry)\b", plain(f"{x.host} {x.title}"))
    return (40 * any(at_college(c, x) for c in h["colleges"]) + 6 * math.log10(x.prize / 1000 + 1) * 2 + 10 * bool(known) + 5 * math.log10(x.going + 1) + 4 * (not x.online)
            - (6 if x.closes and x.closes - time.time() < 86400 else 0))


def worth_it(x: Hackathon, h: dict) -> bool:
    """Good enough to go without asking: a prize, a college you named, or others who go too."""
    return x.prize >= 5000 or x.going >= 25 or any(at_college(c, x) for c in h["colleges"])


@dataclass
class Found:
    good: list[Hackathon]          # what you could go to, best first
    unsure: list[Hackathon]        # fits too, but doesn't say whether it has what you want, such as food
    here: int                      # how many there are in your places at all
    silent: list[str]              # sites that didn't answer (their short names)


def best(store, where: list[str] | None = None, sites: list[str] | None = None) -> Found:
    h = load(store)
    found, silent = everything(store)
    here = [x for x in found if fits(x, h, where) and (not sites or x.site in sites)]
    soon = {**h, "must": []}  # what can be told without its description
    good = sorted((x for x in here if not why_not(x, h) and not misses(x, soon)[0]), key=lambda x: -score(x, h))
    if good:
        with platforms.web() as web:
            def more(x: Hackathon) -> None:
                try:
                    if (read := SITES[x.site].more) and not x.said:
                        read(web, x)
                except (httpx.HTTPError, *ODD):
                    x.barred = "I couldn't read its details"
            with ThreadPoolExecutor(3) as some:
                list(some.map(more, good[:LOOK_AT * 4 if h["must"] else LOOK_AT]))
        good = [x for x in good if not why_not(x, h) and not misses(x, h)[0]]
    return Found([x for x in good if not misses(x, h)[1]], [x for x in good if x.said and misses(x, h)[1]], len(here), silent)


def day(at: float) -> str:
    d = datetime.fromtimestamp(at)
    return f"{d.day} {d:%B}"


def described(x: Hackathon) -> str:
    where = "online" if x.online else f"in {x.place}" if x.place else ""
    host = f"at {x.host}" if x.host and x.host != "a hackathon" else ""
    return ", ".join(p for p in (x.title, " ".join(p for p in (host, where) if p), f"{x.prize:,} rupees in prizes" if x.prize else "", f"closes on {day(x.closes)}" if x.closes else "", f"on {SITES[x.site].name}") if p)


def crew(h: dict) -> str:
    """You and your team, by first name. A last name you only typed isn't part of the conversation."""
    return join(["you", *(m["name"].split()[0] for m in h["team"] if m["name"])])


# ---------------------------------------------------------------- registering
def quiet(why: str, team: list[dict]) -> str:
    """A site's reason for her log, without your friends' names and addresses."""
    theirs = {w for m in team for w in re.findall(r"\w+", f"{m['name']} {m['email'].split('@')[0]}".lower())}
    return " ".join("..." if theirs & set(re.findall(r"\w+", w.lower())) else w for w in why.split())[:100] or "it didn't say"


def register(ctx: Context, x: Hackathon, think=lambda label, names: "", tell=lambda step: None, write=lambda question: "") -> Outcome:
    """One hackathon, start to end. Takes about a minute."""
    h, site = load(ctx.store), SITES[x.site]
    mine = {"email": ctx.store.kept("gmail_address"), **h["me"]}
    name = ctx.settings.user_name
    phones = {p["email"]: p["mobile"] for p in book(ctx.store)}
    who = Who({k: v for k, v in mine.items() if v}, [m | {"mobile": phones.get(m["email"], "")} for m in h["team"]], h["team_name"] or f"Team {name if name != 'boss' else h['me'].get('first', 'Friday')}", h["answers"], think, write, named=bool(h["team_name"]))
    began = time.monotonic()
    with steer.Steered(site.hosts, show=x.site not in h["proved"]) as b:  # the first time on a site you can watch
        done = enrol(b, x.form, x.link, who, tell)
    if done.say == "signin":  # nothing was tried yet, so it stays on her list
        return done
    note(f"hackathon on {x.site}: {done.state} after {time.monotonic() - began:.0f} s, {len(done.invited)} of {len(h['team'])} invited, {len(done.asks)} open questions" + "".join(f", not invited because: {quiet(why, h['team'])}" for why in dict.fromkeys(done.refused.values())))
    with change(ctx.store) as now:
        old = next((d for d in now["done"] if d["key"] == x.key), {})
        tries = old.get("tries", 1 if old else 0) + 1
        if old.get("state") == "in" and not done.asks:  # she only went back for your team. The place is yours whatever came of that
            done.state = "in"
        now["me"].update({k: v for k, v in done.facts.items() if k not in ("team_name", "size", "city", "duration")})
        now["done"] = [d for d in now["done"] if d["key"] != x.key][-60:] + [{"key": x.key, "title": x.title, "link": x.link, "place": x.place or ("online" if x.online else ""), "closes": x.closes, "held": x.held, "at": time.time(), "state": done.state, "why": done.say, "again": done.again, "tries": tries, "short": done.short, "x": asdict(x) | {"where": x.where[:300], "said": ""}}]
        now["asks"] = [a for a in now["asks"] if a["key"] != x.key] + [{"key": x.key, "title": x.title, "ask": q, "options": done.choices.get(q, [])} for q in done.asks]
        if done.state == "in" and x.site not in now["proved"]:
            now["proved"].append(x.site)
    return done


def told(x: Hackathon, done: Outcome, h: dict) -> str:
    site = SITES[x.site].name
    more = h["auto"] and done.again and next((d.get("tries", 1) for d in h["done"] if d["key"] == x.key), 1) < TRIES
    then = "I'll try again by myself in an hour." if more else f"Please add them on {site} yourself."
    if done.state == "in":
        mates = [m["name"] for m in h["team"] if m["email"] in done.invited]
        rest = [m["name"] for m in h["team"] if m["email"] not in done.invited]
        return (f"You're registered for {x.title}{f' in {x.place}' if x.place else ''}." + (f" {join(mates)} got an invitation by email and must accept it{f' before {day(x.closes)}' if x.closes else ''}." if mates else "")
                + (f" It only counts once at least {x.least} of you are in." if done.short and x.least > 1 else "")
                + (f" It asked \"{done.wrote[0][:80].rstrip('?.')}\", and I answered that for you." if done.wrote else "")
                + (f" It didn't take your team's name, because it says: {done.name}." if done.name else "")
                + (f" I couldn't invite {join(rest)}{f', because the site says: {why}' if (why := next((w for w in done.refused.values() if w), '')) else ''}. {then}" if rest else ""))
    if done.say == "signin":
        return SIGNED_OUT.format(site)
    if done.asks:
        return question(x.title, done.asks, done.choices)
    if done.state == "maybe":
        return f"I sent the form for {x.title}, but {site} didn't confirm it. " + ("I'll look again by myself in an hour." if more else "Say, open that hackathon, and have a look.")
    if more:
        return f"I haven't finished {x.title} yet. {done.say} I'll try again by myself in an hour."
    return f"I couldn't finish {x.title}. {done.say} Say, open that hackathon, to do the rest yourself."


ASKING = {"abled": "Are you differently abled?", "city": "Which city do you live in?", "gender": "What's your gender?", "college": "What's the name of your college?", "course": "Which course are you doing?", "branch": "What's your branch?",
          "graduation": "In which year do you finish?", "kind": "Are you a student, or do you work?", "year": "Which year are you in?", "state": "Which state do you live in?"}
TYPED = ("email", "mobile", "roll", "github", "linkedin", "portfolio", "resume", "born", "name", "first", "last")  # one wrong letter spoils these, so they are typed


def question(title: str, asks: list[str], choices: dict) -> str:
    """What she asks you for a form, in plain words."""
    if len(asks) > 1 or kind_of(asks[0]) in TYPED:
        what = f"{len(asks)} things" if len(asks) > 1 else f"your {asks[0][:60].lower()}"
        return f"For {title} I need {what} I don't know yet. {'They are' if len(asks) > 1 else 'It is'} on the screen. Type {'them' if len(asks) > 1 else 'it'} in once and press Save. I do the rest, and I'll remember it for the next time."
    options = choices.get(asks[0]) or []
    return f"One question for {title}. " + (ASKING.get(kind_of(asks[0])) or f"It asks: {asks[0].rstrip('?.')}?") + (f" {', '.join(options[:-1])} or {options[-1]}?" if 1 < len(options) < 7 else "")


def expect(ctx: Context, title: str, asks: list[str], choices: dict) -> None:
    """What you say next can be the answer, without "the answer is". Several at once come up on the screen."""
    line = question(title, asks, choices)
    ctx.doing = (f"registering them for {title}. The form waits for an answer to: {'; '.join(asks)[:200]}. Their answer goes to hackathon_answer", "hackathons", time.time())
    if len(asks) > 1 or kind_of(asks[0]) in TYPED:
        ctx.open_form("")
    else:
        ctx.expect = Expect(line, lambda text: ("hackathon_answer", {"answer": said}) if (said := understood(text, choices.get(asks[0]) or [])) else None, bool(choices.get(asks[0])))


def _writer(ctx: Context, loop, title: str):
    """Why you want to join. The brain gets the question and the name of the event, and nothing about you."""
    import asyncio

    def write(asked: str) -> str:
        wanted = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"], "additionalProperties": False}
        prompt = (f"A student fills in the registration form of the hackathon \"{title[:80]}\". It asks: \"{asked[:200]}\". Write their answer: two short, natural sentences in the first person, about wanting to build something useful with their team and to learn from others. "
                  "State no facts about them: no skills, experience, prizes, numbers, names or places.")
        try:
            return " ".join(json.loads(asyncio.run_coroutine_threadsafe(ctx.brains.ask_json(prompt, wanted), loop).result(40))["answer"].split())[:500]  # type: ignore[attr-defined]
        except Exception as exc:
            note(f"hackathon answer: {type(exc).__name__}")
            return ""
    return write


def _thinker(ctx: Context, loop):
    """A question she doesn't recognise goes to the brain, with only the names of what she knows. Your details stay here."""
    import asyncio

    def think(label: str, names: list[str]) -> str:
        if not names:
            return ""
        wanted = {"type": "object", "properties": {"asks_for": {"type": "string", "enum": [*names, "none"]}}, "required": ["asks_for"], "additionalProperties": False}
        prompt = f"A registration form has this question: \"{label[:200]}\". Which one of these pieces of information answers it exactly? {', '.join(names)}. If none does exactly, say none."
        try:
            found = json.loads(asyncio.run_coroutine_threadsafe(ctx.brains.ask_json(prompt, wanted), loop).result(40))["asks_for"]  # type: ignore[attr-defined]
            return found if found in names else ""
        except Exception as exc:
            note(f"hackathon question: {type(exc).__name__}")
            return ""
    return think


async def go_through(ctx: Context, some: list[Hackathon], most: int, tell, quiet: bool = False) -> str:
    """quiet: she has told you about these before, so only what is new is worth a word."""
    import asyncio

    loop = asyncio.get_running_loop()
    think, lines, count = _thinker(ctx, loop), [], 0
    for x in some:
        back = lacks_team(x, load(ctx.store))
        if count >= most and not back:
            break
        if not back and why_not(x, load(ctx.store)) or not by_her(x):  # the one before may be on the same days
            continue
        ctx.hackathons = [x]
        tell(f"registering you for {x.title}")
        ctx.doing = (f"registering them for {x.title}", "hackathons", time.time())
        done = await asyncio.to_thread(register, ctx, x, think, lambda step, x=x: tell(f"{x.title}: {step}"), _writer(ctx, loop, x.title))
        ctx.doing = (f"registering them for {x.title}. {'That is done' if done.state == 'in' else 'It is not finished: ' + done.say[:120]}", "hackathons", time.time())
        h = load(ctx.store)
        if not (quiet and done.again and any(d["key"] == x.key and d.get("tries", 1) < TRIES for d in h["done"])):
            lines.append(told(x, done, h))
        count += done.state in ("in", "maybe") and not back
        if done.asks:  # the next form would ask the same
            expect(ctx, x.title, done.asks, done.choices)
            break
        if done.say == "signin":
            some = [y for y in some if y.site != x.site]
            return " ".join(dict.fromkeys([*lines, *([await go_through(ctx, some, most - count, tell, quiet)] if some else [])])).strip()
    return " ".join(lines)


TRIES = 3  # for one hackathon


def room(h: dict) -> int:
    """How many more you can get into this week."""
    return min(h["a_week"], MOST) - sum(d["state"] == "in" and time.time() - d["at"] < WEEK for d in h["done"])


def lacks_team(x: Hackathon, h: dict) -> bool:
    """You are in, but friends of yours aren't invited yet, and the site didn't say why."""
    return any(d["key"] == x.key and d["state"] == "in" and d.get("again") and d.get("tries", 1) < TRIES for d in h["done"])


def unfinished(h: dict) -> list[dict]:
    """The ones she has begun, and where nothing but another try is needed: the site was slow, or she didn't know her way. Up to three times, a little later each time."""
    return [d for d in h["done"] if (d["state"] == "in" and d.get("again") or d["state"] in ("maybe", "you") and room(h) > 0 and not why_not(Hackathon(**d["x"]), h)) and d.get("x") and d.get("tries", 1) < TRIES and not any(a["key"] == d["key"] for a in h["asks"])
            and (d["again"] and time.time() > d["at"] + 3600 * d.get("tries", 1) if "again" in d else not YOURS.search(d.get("why", "")))]  # those without that note are from before she could finish


YOURS = re.compile(r"money|human|a code|another website|never fill|signin|didn't take", I)


def due(store) -> bool:
    h = load(store) if store.get_meta("sealed:hackathons") else EMPTY
    return bool(h["auto"] and (time.time() >= h["next"] or time.time() >= h["pause"] and unfinished(h)) and psutil.virtual_memory().percent < 82)


async def hunt(ctx: Context, tell) -> tuple[None, str]:
    """Her own search, twice a day, once you have allowed it. She only speaks up if something came of it."""
    import asyncio

    def again(seconds: float) -> None:
        with change(ctx.store) as h:
            h["next"] = time.time() + seconds
    with change(ctx.store) as h:
        h["pause"] = time.time() + 900
        search, begun = time.time() >= h["next"], unfinished(h)
        if search:  # if this goes wrong, she tries again in an hour
            h["next"] = time.time() + 3600
    first = ""
    if begun:  # what she has begun comes first
        try:
            first = await go_through(ctx, [Hackathon(**d["x"]) for d in sorted(begun, key=lambda d: d["state"] != "in")], room(h), tell, quiet=True)
        except steer.Busy:  # you are signing in just now
            if search:
                again(900)
            return None, ""
        if "not signed in" in first:  # once a day is enough to be told
            with change(ctx.store) as h:
                h["pause"] = time.time() + 86400
                h["next"] = max(h["next"], h["pause"]) if search else h["next"]
    if not search or ctx.expect or "not signed in" in first:
        return None, first
    try:
        found = await asyncio.to_thread(best, ctx.store)
    except Refused as exc:
        note(f"hackathons: {exc}")
        return None, first
    h = load(ctx.store)
    tried = {d["key"] for d in h["done"]}
    left = min(h["a_week"], MOST) - sum(d["state"] in ("in", "maybe") and time.time() - d["at"] < WEEK for d in h["done"])
    some = [x for x in found.good if by_her(x) and x.key not in tried and worth_it(x, h)]
    line = ""
    if left > 0 and some:
        try:
            line = await go_through(ctx, some[:left + 3], left, tell)
        except steer.Busy:
            again(900)
            return None, first
    others = [*(x for x in found.good if not by_her(x)), *found.unsure]
    if not line and left > 0 and (x := next((x for x in others if x.key not in {*tried, *h["told"]} and worth_it(x, h)), None)):
        lacks = misses(x, h)[1]
        line = f"I found {described(x)}. " + (f"It fits, but doesn't say anything about {lacks}" if lacks else "It has everything you want") + (
            ", so I didn't register you yet. Shall I?" if by_her(x) else ". I can't register you there by myself. Say, open that hackathon, and you get its page.")
        ctx.hackathons = [x]
        if by_her(x):
            ctx.expect = Expect(line, lambda text, x=x: ("register_hackathon", {"which": x.title}) if YES.match(text) else None, True)
        with change(ctx.store) as h:
            h["told"] = [*h["told"], x.key][-60:]
    again(3600 if set(found.silent) & set(ALONE) else 86400 if "not signed in" in line else EVERY)
    return None, f"{first} {line}".strip()


# ---------------------------------------------------------------- what you can ask for
def _places_needed(h: dict) -> None:
    if not (h["cities"] or h["colleges"] or h["mode"] != "offline"):
        raise Refused("Tell me first where to look. Say for example: my hackathon cities are Delhi and Noida. Colleges work the same way.")


def _site(said: str) -> str:
    """The short name of a platform, however it was heard."""
    name = re.sub(r"com$|\W", "", plain(said).replace(" ", ""))
    return {"hacktoskill": "hack2skill", "hacktwoskill": "hack2skill", "hackskill": "hack2skill", "reskill": "reskilll", "whereyouelevate": "whereuelevate"}.get(name, name)


@tool(Risk.READ, "Find open hackathons that suit the user and their team, best first. Searches Unstop, Hack2skill, Devfolio, HackIndia, HackerEarth, Reskilll, Where U Elevate, KnowAFest and MLH. (Devpost, HackBriven and Internshala don't allow programs to read them: offer to open those.)", looks="Look for hackathons", online=True, where="Cities, colleges or platforms, only if they named some now?")
def find_hackathons(ctx: Context, where: str = "") -> Result:
    h, named = load(ctx.store), spoken_list(letters_joined(where))
    only, places = [_site(n) for n in named if _site(n) in SITES], [n for n in named if _site(n) not in SITES]
    if not places:
        _places_needed(h)
    found = best(ctx.store, places, only)
    good, unsure = found.good, found.unsure
    shown = ctx.hackathons = [*good, *unsure][:10]
    missing = f" I couldn't reach {join([SITES[s].name for s in found.silent])} this time." if found.silent else ""
    if not shown:
        return Result(True, (f"There are {found.here} there now, but none fits: open, free, for a team of {len(h['team']) + 1}{', ' + extras(h) if extras(h) else ''}." if found.here else "I found none there right now.") + missing, untrusted=True)
    names = [f"{w}: {described(x)}" for w, x in zip(("First", "Second", "Third"), good or unsure)]
    count, wants = len(good or unsure), join(h["must"]) or "a team of your size"
    lead = f"{count} fit{'s' if count == 1 else ''}." if good else f"None of them promises {wants}. {count} would fit, but {'does' if count == 1 else 'do'}n't say."
    more = f" {len(unsure)} more would fit, but {'does' if len(unsure) == 1 else 'do'}n't say anything about {wants}." if good and unsure else ""
    ask = "Which one shall I register you for?" if any(by_her(x) for x in shown[:3]) else "Which one shall I open for you? There you register yourself."
    ctx.doing = ("choosing a hackathon from the list you read out to them", "hackathons", time.time())
    if any(by_her(x) for x in shown[:3]):
        ctx.expect = Expect("?", lambda text: ("register_hackathon", {"which": m[1] or "first"}) if (m := PICKED.match(text)) else None, True)
    return Result(True, f"{lead} {'. '.join(names)}.{more}{missing} {ask}", data=[described(x) + ("" if by_her(x) else " (the user registers there themselves)") for x in shown], untrusted=True)


PICKED = re.compile(r"^\W*(?:(?:yes|ok|okay|register|sign|us|me|up|for|the|number|option|please|take|i want|let's do|go with|maybe)\W+)*(first|second|third|fourth|fifth|best|one|two|three|1|2|3|4|5)(?:\W+(?:one|option|hackathon|please))*\W*$", I)
ORDER = {w: i for i, words in enumerate(("first one 1 1st best it that this form registration", "second two 2 2nd", "third three 3 3rd", "fourth four 4 4th", "fifth five 5 5th")) for w in words.split()}


def _which(ctx: Context, said: str) -> Hackathon:
    shown = ctx.hackathons or [Hackathon(**d["x"]) for d in reversed(load(ctx.store)["done"]) if d.get("x")]  # type: ignore[attr-defined]
    words = [w for w in plain(re.sub(r"hack[\s-]?a?[\s-]?thons?", " ", said, flags=I)).split() if w not in ("the", "for", "my", "our", "me", "us", "one") or said.strip().lower() == "one"]
    if not words or all(w in ORDER for w in words):
        n = ORDER[words[0]] if words else 0
        if n < len(shown):
            return shown[n]
        raise Refused("I haven't found one to go with that. Ask me to find hackathons first.")
    everyone = [*shown, *(Hackathon(**d["x"]) for d in load(ctx.store)["done"] if d.get("x")), *_seen[1]]
    if hit := next((x for x in everyone if set(words) <= set(plain(x.title).split())), None) or next((x for x in everyone if "".join(words) in plain(x.title).replace(" ", "")), None):
        return hit
    raise Refused(f"I don't know a hackathon called {said}. Ask me to find hackathons first.")


def _show(ctx: Context, x: Hackathon, say: str) -> Plan:
    """Its page in the user's own browser, where they are signed in already."""
    def go() -> Result:
        system.open_url(x.link)
        return Result(True, say)
    return Plan(f"Open {x.title}", go, [x.link], risk=Risk.WRITE)


ANY = re.compile(r"\W*(?:(?:the|a|an|any|some|one|good|suitable|next|new|best|hack\W?a?\W?thons?|for|us|me|that|it|form|registration|fits?|you find|in the list)\W*)*", I)


def _waiting(ctx: Context, which: str, h: dict) -> Hackathon | None:
    """Which one "the best" or "the form" means: one she has begun, or the first from the list you two were just talking about. None: she has to look for one."""
    if not ANY.fullmatch(which):
        return _which(ctx, which)
    begun = [Hackathon(**d["x"]) for d in reversed(h["done"]) if (d["state"] in ("you", "maybe") or d.get("again")) and d.get("x")]
    shown = ctx.hackathons or []  # type: ignore[attr-defined]
    some = [*begun, *shown] if re.search(r"form|registration", which, I) else shown if re.search(r"\b(?:best|any|a|an|some)\b", which, I) else shown or begun
    return next((x for x in some if by_her(x) and (lacks_team(x, h) or not why_not(x, h))), None) or (shown[0] if shown and re.search(r"\b(?:it|that|one)\b", which, I) else None)


@tool(Risk.WRITE, "Register the user and their team for a hackathon: the whole form, the terms and the invitations. Call it as soon as they want to be registered, or want the form filled in or finished.", online=True, which="Its name, or first, second, third. best: search now and take the best one")
def register_hackathon(ctx: Context, which: str) -> Plan:
    h = load(ctx.store)
    if not (x := _waiting(ctx, which, h)):
        _places_needed(h)

        async def search() -> Result:
            async def job(tell):
                import asyncio

                tell("looking for the best one")
                found = await asyncio.to_thread(best, ctx.store)
                if some := [x for x in found.good if by_her(x)][:5]:
                    return None, await go_through(ctx, some, 1, tell)
                if x := next((x for x in found.unsure if by_her(x)), None):
                    ctx.hackathons = [x]
                    line = f"The best I found is {described(x)}. It doesn't say anything about {misses(x, h)[1]}. Shall I register you?"
                    ctx.expect = Expect(line, lambda text: ("register_hackathon", {"which": x.title}) if YES.match(text) else None, True)
                    return None, line
                return None, f"I found none that fits and where I can register you: {looked_for(h)}, for a team of {len(h['team']) + 1}."
            ctx.work("your registration", job)  # type: ignore[misc]
            return Result(True, "I'm on it. I look for the best one and register you, and then I tell you how it went.")
        return Plan(f"Find the best hackathon and register {crew(h)}", search, [f"I look {looked_for(h)}. The site gets your details, your team's name, and your friends' names, email addresses and, if it asks, mobile numbers.", "I accept its terms for registering in your name."])
    if (reason := why_not(x, h)) and not lacks_team(x, h):
        raise Refused(f"I can't register you for {x.title}: {reason}.")
    if not by_her(x):
        return _show(ctx, x, f"I can't register you {'there' if x.elsewhere else 'on ' + SITES[x.site].name} by myself, so I'm opening the page of {x.title} for you.")

    async def go() -> Result:
        async def job(tell):
            return None, await go_through(ctx, [x], 1, tell)
        ctx.work(f"your registration for {x.title}", job)  # type: ignore[misc]
        return Result(True, "I'm on it. That takes a minute or two, and I'll tell you how it went.")
    return Plan(f"Register {crew(h)} for {x.title}", go, [described(x), f"On {SITES[x.site].name}. It gets your details, your team's name, and your friends' names, email addresses and, if it asks, mobile numbers: {', '.join(m['email'] for m in h['team']) or 'none'}.", "I accept its terms for registering in your name."])


@tool(Risk.WRITE, "Set where to look for hackathons, and the limits. Only what the user said.", cities="Cities, with commas?", colleges="Colleges, with commas?",
      how=choice("For places: add to the ones before, only these, or remove these? remove also ends conditions, clear ends all of them?", "add", "only", "remove", "clear"),
      mode=choice("offline: only in person. online: nothing but online?", "offline", "online", "both"), must="What it must offer, with commas, such as food, a place to stay, certificates, or a word its description must have?",
      biggest_team=number("Most members a team there may have?"), least_prize=number("Least prize money in rupees?"), a_week=number("Most registrations in a week?"), team_name="The team's name?")
def hackathon_rules(ctx: Context, cities: str = "", colleges: str = "", how: str = "add", mode: str = "", must: str = "", biggest_team: int = 0, least_prize: int = 0, a_week: int = 0, team_name: str = "") -> Plan:
    if not any((cities, colleges, mode, must, biggest_team, least_prize, a_week, team_name, how == "clear")):
        raise Refused("What should I look for? For example: offline, with food, at most 5 members, only in Delhi.")
    wanted = []
    for w in (p for p in re.split(r"\s*(?:[,;&]|\band\b)\s*", must) if p):
        name = next((n for n, (asked, _, _) in WISHES.items() if re.search(rf"\b(?:{asked})\b", w, I)), "") or plain(w)
        if len(name.split()) > 4 or len(name) < 2:
            raise Refused(f"I can't tell from a description whether there's {w[:60]}. I can check the place, online or not, team size, prizes, food, a place to stay, travel money, certificates, goodies, internships, mentors, beginners, or a single word.")
        wanted.append(name)

    def go() -> Result:
        with change(ctx.store) as h:
            for name, said in (("cities", cities), ("colleges", colleges)):
                if new := spoken_list(letters_joined(said)):
                    gone = {plain(n) for n in new}
                    kept = [] if how == "only" else [c for c in h[name] if plain(c) not in gone]
                    h[name] = kept if how == "remove" else [*kept, *(n if n.isupper() or re.search(r"[A-Z]{2}", n) else n.title() for n in new)]
            if how == "clear":
                h.update({k: EMPTY[k] for k in ("mode", "biggest", "least_prize")}, must=[], told=[])
            if mode:
                h["mode"] = mode
            if wanted:
                h["must"] = [w for w in h["must"] if w not in wanted] + ([] if how == "remove" else wanted)
                h["must"] = h["must"][-8:]
                h["told"] = []
            if biggest_team:
                h["biggest"] = max(1, biggest_team)
            if least_prize:
                h["least_prize"] = max(0, least_prize)
            if a_week:
                h["a_week"] = max(1, min(MOST, a_week))
            if team_name:
                h["team_name"] = team_name.strip()[:40]
            h["next"] = 0.0
        ctx.rules_at = time.time()
        return Result(True, summary(h))
    return Plan("Change what I look for in hackathons", go)


def extras(h: dict) -> str:
    """Your conditions apart from the place, in words."""
    return ", ".join([*([f"with {join(h['must'])}"] if h["must"] else []), *([f"teams of at most {h['biggest']}"] if h["biggest"] else []), *([f"at least {h['least_prize']:,} rupees in prizes"] if h["least_prize"] else [])])


def looked_for(h: dict) -> str:
    there = join([*([f"in {join(h['cities'])}"] if h["cities"] else []), *([f"at {join(h['colleges'])}"] if h["colleges"] else [])])
    how = {"offline": "in person" if there else "", "both": f"{'or ' if there else ''}online", "online": "online"}[h["mode"]]
    return ", ".join(p for p in ("" if h["mode"] == "online" else there, how, extras(h)) if p)


def summary(h: dict) -> str:
    people, where = len(h["team"]) + 1, bool(h["cities"] or h["colleges"] or h["mode"] != "offline")
    line = f"I look for hackathons {looked_for(h)}." if where else f"I have no place to look yet{', but I keep in mind: ' + extras(h) if extras(h) else ''}. Tell me the cities or colleges."
    if h["biggest"] and people > h["biggest"]:
        line += f" But you are {people}, so none can fit."
    return line + (f" Your team is {crew(h)}." if h["team"] else " There's nobody on your team yet.") + (f" I register you by myself, at most {h['a_week']} a week." if h["auto"] else "")


SOMEBODY = re.compile(r"(?:(?:my|our|the|some|all|a|an|another|new|more|other|two|three|four|five|of) )*(?:friends?|people|persons?|someone|somebody|(?:team ?)?mates?|(?:team ?)?members?|them|guys|everyone|others)", I)


def _mate(ctx: Context, post: Post | None, said: str) -> dict:
    """The name and address of a friend, as far as she knows them. sure: it was typed or confirmed before, or she found it in your mail."""
    mine = typed_in(ctx.store, said)
    if mine and mine[0]["email"]:
        return {"name": mine[0]["name"] or mine[0]["email"].split("@")[0], "email": mine[0]["email"], "sure": True}
    guess = said.lower() if ADDRESS.fullmatch(said) else ""
    try:
        found = post.whom(said) if post else None
        if found and not isinstance(found, Result):
            return {"name": said.split("@")[0], "email": found[0][0].address.lower(), "sure": True}
    except Unsure as unsure:
        guess = unsure.guess
    return {"name": "" if "@" in said else said, "email": guess, "sure": False}


@tool(Risk.WRITE, "Add friends to the user's hackathon team, or take them off it. A box comes up to type the addresses she doesn't know, so never ask for them.", who="Their names or email addresses, or just: friends", action=choice("What to do", "add", "remove"))
def hackathon_team(ctx: Context, who: str, action: str = "add") -> Plan:
    said, h = spoken_list(who), load(ctx.store)
    if not said:
        raise Refused("Who do you mean?")
    if action == "remove":
        gone = [m for m in h["team"] if any(set(name_words(s)) <= set(plain(f"{m['name']} {m['email']}").split()) or s.lower() == m["email"] for s in said)]
        if not gone:
            raise Refused(f"{join(said)} isn't on your team.")
    else:
        new = [{"name": t["name"] or t["email"].split("@")[0], "email": t["email"]} for t in ctx.typed if t["team"]]
        if not new:
            for s in said:
                if len(mine := typed_in(ctx.store, s)) > 1:
                    return Result(False, f"Which {s} do you mean? {join([p['name'] for p in mine])}.", private=True, told=ASKED)
            post = None if all(SOMEBODY.fullmatch(s) for s in said) else connected(ctx)
            mates = [m for s in said for m in ([{"name": "", "email": "", "sure": False}] * (3 if s.lower().endswith(("s", "people", "them", "everyone")) else 1) if SOMEBODY.fullmatch(s) else [_mate(ctx, post, s)])]
            if not all(m["sure"] for m in mates):
                raise Unsure("", team=mates)
            new = [{"name": m["name"], "email": m["email"]} for m in mates]
        if len(h["team"]) + len(new) > 9:
            raise Refused("That's more people than any hackathon allows.")

    def go() -> Result:
        with change(ctx.store) as h:
            out = {m["email"] for m in (gone if action == "remove" else new)}
            h["team"] = [m for m in h["team"] if m["email"] not in out] + ([] if action == "remove" else new)
            h["next"] = 0.0
        if action == "remove":
            return Result(True, f"{join([m['name'] for m in gone])} is off the team." if len(gone) == 1 else "They're off the team.", private=True, told="Done.")
        return Result(True, f"Added {join([m['name'] + ', ' + out_loud(m['email']) for m in new])}. Your team is now {crew(h)}. For each hackathon they get an invitation by email, and they have to accept it themselves.", private=True, told="(They were added to the hackathon team.)")
    return Plan(f"{'Take' if action == 'remove' else 'Add'} {join([m['name'] for m in (gone if action == 'remove' else new)])} {'off' if action == 'remove' else 'to'} your hackathon team", go)


@tool(Risk.SENSITIVE, "Let FRIDAY search and register the user's team for hackathons by herself from now on, or stop that.", switch=choice("On or off", "on", "off"))
def hackathon_autopilot(ctx: Context, switch: str) -> Plan:
    h = load(ctx.store)
    if switch == "off":
        def stop() -> Result:
            with change(ctx.store) as now:
                now["auto"] = False
            return Result(True, "Okay, from now on I register you for nothing by myself.")
        return Plan("Stop registering for hackathons by myself", stop, risk=Risk.WRITE)
    _places_needed(h)

    def go() -> Result:
        with change(ctx.store) as now:
            now["auto"], now["next"], now["pause"] = True, time.time() + 120, 0.0
        rest = [SITES[s].name for s in ALONE if s not in now["proved"]]
        return Result(True, "Done. I look twice a day while your laptop is on, and tell you each time I've registered you." + (f" For that you have to be signed in once to {join(rest)}. Say, sign in to {rest[0]}." if rest else ""))
    places = looked_for(h)
    return Plan("Search and register by myself from now on", go, [f"Free hackathons {places}, at most {h['a_week']} a week, on {join([SITES[s].name for s in ALONE])}. What I find elsewhere, I only tell you about.", f"For {crew(h)}. The site gets your details, your team's name, and your friends' names, email addresses and, if it asks, mobile numbers.",
                                                               "I accept the sites' terms for registering in your name, and use a browser window of my own. I never pay, and I never make up an answer."],
                aloud=f"I'd register {crew(h)} for free hackathons {places}, at most {'one' if h['a_week'] == 1 else h['a_week']} a week, without asking each time. The sites get your details and your friends' addresses, and I accept their terms for you.")


@tool(Risk.READ, "Which hackathons the user is registered for, what waits for them, and the current rules and team.", looks="Look at your hackathons")
def my_hackathons(ctx: Context) -> Result:
    h = load(ctx.store)
    now = [d for d in h["done"] if max([d["closes"], *(d.get("held") or [])]) > time.time() - 86400]
    into, wait = [d for d in now if d["state"] == "in"], [d for d in now if d["state"] != "in"]
    line = f"You're registered for {join([d['title'] + (', ' + d['place'] if d['place'] else '') for d in into])}. " if into else "You're not registered for any right now. "
    if short := [d["title"] for d in into if d.get("short")]:
        line += f"{join(short)} only counts once enough of your team have accepted the invitation. "
    if h["auto"] and room(h) > 0 and (mine := [d for d in wait if d.get("again") and d.get("tries", 1) < TRIES]):
        line += f"I'm trying {join([d['title'] for d in mine[:4]])} once more by myself. "
        wait = [d for d in wait if d not in mine]
    if wait:
        line += f"{join([d['title'] for d in wait[:4]])} {'waits' if len(wait) == 1 else 'wait'} for you. "
    return Result(True, line + summary(h), untrusted=bool(now))


@tool(Risk.WRITE, "Open a hackathon site, for the user to sign in, or the page of one hackathon.", online=True, what="A site such as Unstop or Devfolio, or the hackathon's name")
def hackathon_window(ctx: Context, what: str) -> Plan:
    name = _site(what)
    site = SITES.get(name)
    if site and name not in ALONE:
        def visit() -> Result:
            system.open_url(site.login)
            return Result(True, f"Here is {site.name}. I look for hackathons there, but registering is up to you.")
        return Plan(f"Open {site.name}", visit, [site.login])
    x = None if site else _which(ctx, what)
    if x and not by_her(x):
        return _show(ctx, x, f"Here is {x.title}. You register there yourself.")
    link = site.login if site else x.link  # type: ignore[union-attr]

    def go() -> Result:
        steer.for_you(link)
        with change(ctx.store) as now:
            now["next"], now["pause"] = (min(t, time.time() + 900) for t in (now["next"], now["pause"]))
        return Result(True, f"Sign in to {site.name} in this window, with your Google account if you like, and fill in your profile there: mobile, college and course. Then close the window. I never see your password." if site
                      else "Here it is. Close the window when you're done, so that I can use it again.")
    return Plan(f"Open {site.name if site else what}", go)


@tool(Risk.WRITE, "Keep the user's answer to a question a hackathon form asked, and go on with that form.", answer="Their answer, word for word")
def hackathon_answer(ctx: Context, answer: str) -> Plan:
    h = load(ctx.store)
    if not h["asks"]:
        raise Refused("No form is waiting for an answer.")

    async def go() -> Result:
        return answered(ctx, {h["asks"][0]["ask"]: answer})
    return Plan("Answer the form", go)


def answered(ctx: Context, said: dict[str, str]) -> Result:
    """Keeps your answers to what forms asked, and goes on with each form that now has everything."""
    options = {a["ask"]: a.get("options") or [] for a in load(ctx.store)["asks"]}
    said = {ask: understood(text, options.get(ask, [])) or text for ask, text in said.items()}
    given = {plain(ask): text.strip()[:600] for ask, text in said.items()}
    with change(ctx.store) as now:
        keys = {a["key"] for a in now["asks"] if plain(a["ask"]) in given}
        now["answers"].update(given)
        for ask, text in said.items():
            if (kind := kind_of(ask)) and kind not in ("team_name", "size") and not MEMBER.search(ask):
                now["me"][kind] = text.strip()[:120]
        now["asks"] = [a for a in now["asks"] if plain(a["ask"]) not in given]
        waits = {a["key"] for a in now["asks"]}
        more = next((a for a in now["asks"] if a["key"] in keys), None)
        ready = [Hackathon(**d["x"]) for d in now["done"] if d["key"] in keys - waits and d.get("x")]
    if ready := [x for x in ready if not why_not(x, now)]:
        async def job(tell):
            return None, await go_through(ctx, ready, len(ready), tell)
        ctx.work(f"your registration for {join([x.title for x in ready])}", job)  # type: ignore[misc]
        return Result(True, f"Got it. I'm finishing the form{'s' if len(ready) > 1 else ''} now.")
    if more:
        left = [a for a in now["asks"] if a["key"] == more["key"]]
        expect(ctx, more["title"], [a["ask"] for a in left], {a["ask"]: a.get("options") or [] for a in left})
        return Result(True, "Got it. " + question(more["title"], [a["ask"] for a in left], {a["ask"]: a.get("options") or [] for a in left}), untrusted=True)
    return Result(True, "Got it. I'll use that from now on.")
