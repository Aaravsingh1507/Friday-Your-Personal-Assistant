"""Fills in a hackathon's registration form, the way you would.

What the site already knows from your profile stays as it is. What is missing she fills in from what you told
her or what another of your forms said, and nothing else: she never makes up a fact about you. Only why you want to
join she writes herself, and tells you so. After each step she looks whether the site really took it. She stops and hands over
to you when a site wants money, a password, a code, an identity number or a check that you are human, when it
leads to another website, or when it asks something she can't answer. "Registered" she only says when the site does."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Callable

from .notes import note
from .policy import Refused
from .steer import BUSY

I = re.I
FACTS = [(name, re.compile(p, I)) for name, p in (  # in this order: "college email" is an address, "name of your college" is no name
    ("abled", r"(?:different|special|physical)\w*.{0,3}(?:abled|challenged)|disabilit|disabled|\bpwd\b|handicap"),
    ("roll", r"(?:college|student|university|institute) id\b|roll n|enroll?ment n|registration n(?:o|umber)|\b(?:prn|usn)\b"), ("email", r"e-?mail"), ("mobile", r"mobile|phone|contact n|whats ?app n"),
    ("github", r"git ?hub"), ("linkedin", r"linked ?in"), ("portfolio", r"portfolio|personal website"), ("resume", r"resume|\bcv\b"),
    ("team_name", r"team'?s? name|name of (?:your |the )?team"), ("size", r"team size|size of (?:your |the )?team|(?:number|no\.?) of (?:team )?members|how many (?:team )?members"),
    ("born", r"date of birth|\bdob\b|birth ?da"), ("gender", r"gender"), ("graduation", r"graduat\w* year|year of (?:graduation|passing|completion)|pass(?:ing|ed)?[ -]?out|\bbatch\b"),
    ("branch", r"branch|speciali[sz]ation|stream|department|\bmajor\b"), ("domain", r"^\W*domain\W*$"), ("duration", r"course duration|duration of (?:the |your )?course"), ("course", r"course|degree|program(?:me)?\b|qualification"), ("year", r"(?:current |study |which )?year|semester"),
    ("college", r"college|universit|institut|organi[sz]ation|school name|campus"), ("kind", r"^\W*(?:user |participant )?type\W*$|occupation|(?:are you|you are) an?\b|current status"),
    ("state", r"\bstate\b"), ("country", r"\bcountry\b"), ("city", r"\bcity\b|location|where do you live|\baddress\b|residen"), ("first", r"first name|given name"), ("last", r"last name|surname|family name"),
    ("name", r"^\W*(?:(?:your|full|participant'?s?|candidate'?s?|(?:team )?leader'?s?)\s+)*name(?: of (?:the )?(?:participant|(?:team )?leader|candidate))?\W*$"))]
NEVER = re.compile(r"aa?dh?aa?r|\bpan (?:card|n)|passport|driving licen|voter|bank|account n|\bifsc\b|\bupi\b|card n|credit card|debit card|\bcvv\b|pass ?word|\bpin\b", I)
CODE = re.compile(r"\botp\b|one[- ]time (?:password|code)|verification code|enter (?:the )?code", I)
MONEY = re.compile(r"^(?:pay|proceed to pay|make payment|checkout|buy)\b|(?:₹|\brs\.?|\binr)\s*\d|pay (?:now|and register)", I)
TERMS = re.compile(r"terms|conditions|privacy|\brules\b|code of conduct|agree|consent|share the data|(?:information|details)\b.{0,60}\b(?:true|correct|accurate)", I)
ADVERTS = re.compile(r"newsletter|promotion|marketing|offers|updates (?:on|via|from)|partner", I)
MEMBER = re.compile(r"(?:member|teammate|team mate|participant|player)\s*[-#(]?\s*(\d)", I)
INVITE = re.compile(r"(?:member|teammate|team mate|friend|invit)\w*(?:'s)?\b.{0,20}\be-?mail|e-?mail.{0,25}\b(?:member|teammate|team mate|friend|invit)", I)
SEND = re.compile(r"^\W*(?:send(?: invit\w+| invite)?|invite(?: member| via email| now)?|add(?: member| teammate)?|\+)\W*$", I)
# Questions about you and the event that have no right answer. Those she may write herself. Anything that could be a fact about you isn't one of them.
WHY = re.compile(r"\bwhy\b.{0,60}\b(?:join|participat|attend|interest|apply|want|hackathon|event|part of|choose|select)|motivat|what (?:do you|are you) (?:expect|hop|look)|expectations?\b|what (?:excites|interests|inspires) you|reason (?:for|to) (?:join|participat|apply|attend)", I)
THERE = re.compile(r"already\b(?!.{0,40}\b(?:another|other|different)\b).{0,20}\b(?:invited|sent|exists?|added|pending|part|member|in (?:your|the|this) team)|(?:invitation|request) (?:is )?(?:already|pending)", I)  # a friend who has got one before
INVITED = re.compile(r"invit\w+ (?:has been |was |is )?sent|(?:sent|invited) successfully", I)
OPEN_TEAM = re.compile(r"^\W*(?:\+\s*)?(?:invite (?:friends|members?|teammates?|via e-?mail|by e-?mail)|(?:add|invite) (?:team ?)?(?:members?|mates?)|create (?:a |your )?team|via e-?mail)\W*$", I)
FORWARD = [re.compile(p, I) for p in (r"^(?:save (?:and|&) )?(?:next|continue|proceed)\b", r"^(?:complete|finish|confirm|submit|register|enroll?|apply|done|save)\b")]
AWAY = re.compile(r"google|linked ?in|git ?hub|facebook|microsoft|apple|later|log ?in|sign ?in|draft|cancel", I)
SIGN_IN = re.compile(r"^\W*(?:continue with google|google login|log ?in|sign ?in|log ?in ?/ ?register|login with google)\W*$", I)
DONE = re.compile(r"(?:successfully registered|registered successfully|already registered(?! ?\?)|registration (?:is |was |has been )?(?:successful|complete[d]?\b|confirmed)|you(?:'re|’re| are| have)(?: now| been| successfully| already)* registered\b(?! (?:only|when|after|if|once))|thank(?:s| you) for registering)", I)
IS_IN = re.compile(r"^\W*(?:registered|already registered|(?:view|edit|manage) (?:your |my )?(?:registration|team|application|submission)|go to (?:my )?dashboard|deregister)\W*$", I)


@dataclass
class Outcome:
    state: str                     # "in": the site says so. "you": it needs you. "maybe": the site didn't say. "no": it can't be done
    say: str = ""
    asks: list[str] = field(default_factory=list)      # questions she has no answer to
    invited: list[str] = field(default_factory=list)   # addresses
    refused: dict = field(default_factory=dict)        # addresses the site didn't take, and why
    choices: dict = field(default_factory=dict)        # question: what you can choose from, if it is a choice
    wrote: list[str] = field(default_factory=list)     # questions she answered in her own words
    again: bool = False                                # nothing stands in the way, so another try may do it
    name: str = ""                                     # why the site didn't take your team's name
    short: bool = False                                # you are in, but it only counts once enough of your team have accepted
    facts: dict = field(default_factory=dict)          # what your profile on that site filled in, for the next form


@dataclass
class Who:
    """Everything she may use to answer."""
    me: dict
    team: list[dict]               # name and email of each friend, and the mobile number if you typed it in
    team_name: str
    answers: dict                  # what you told her when a form asked
    think: Callable[[str, list[str]], str] = lambda label, names: ""   # which of these facts does the question ask for? "" for none
    write: Callable[[str], str] = lambda question: ""                  # two sentences on why you want to join
    named: bool = True             # you chose that team name. If not, the one the site came up with is as good as hers


class Stop(Exception):
    def __init__(self, outcome: Outcome):
        self.outcome = outcome


def plain(text: str) -> str:
    return re.sub(r"[^a-z0-9\u0900-\u097f]+", " ", text.lower()).strip()


def kind_of(label: str) -> str:
    return next((name for name, p in FACTS if p.search(label)), "")


SAME = [(re.compile(p), to) for p, to in ((r"\b(b|m) ?(tech|sc|com|ba|ca|arch|des|pharm|ed)\b", r"\1\2"), (r"\b(?:cse|c s e|comp(?:uter)? sci(?:ence)?)\b", "computer science"), (r"\bbachelors? of technology\b", "btech"), (r"\bmasters? of technology\b", "mtech"),
         (r"\b(?:ece|e c e)\b", "electronics and communication"), (r"\b(?:eee|e e e)\b", "electrical and electronics"), (r"\b(?:ai ?(?:and |& )?ml|aiml)\b", "artificial intelligence and machine learning"), (r"\bengg\b", "engineering"))]
DOMAINS = [(re.compile(p, I), to) for p, to in ((r"b ?\.? ?tech|m ?\.? ?tech|\bb\.?e\b|\bm\.?e\b|engineer|technology|\bbca\b|\bmca\b|polytechnic|computer", "Engineering"), (r"\bb\.?b\.?a|\bm\.?b\.?a|management|pgdm|\bbms\b", "Management"),
                                                 (r"\bb\.? ?sc|\bm\.? ?sc|\bb\.? ?com|\bm\.? ?com|\bb\.?a\b|\bm\.?a\b|arts|commerce|science", "Arts, Science & Commerce"))]


def meant(text: str) -> str:
    """The same in the words forms use: CSE is computer science, and B. Tech. is BTech."""
    text = plain(text)
    for short, long in SAME:
        text = short.sub(long, text)
    return text


def fitting(value: str, options: list[str]) -> str:
    """The option that means this, or nothing if none or several do. "Male" is not in "Female"."""
    want = plain(value)
    if same := [o for o in options if plain(o).replace(" ", "") == want.replace(" ", "")]:  # BTech, B.Tech
        return same[0]
    words = {w.rstrip("s") for w in want.split()}
    close = [o for o in options if words and (words <= (has := {w.rstrip("s") for w in plain(o).split()}) or has and has <= words)]
    return close[0] if len(close) == 1 else ""


def nearest(kind: str, value: str, options: list[str]) -> str:
    """The same for lists where many options share your words: of your course, your branch or your town it takes the one that adds the least."""
    if found := fitting(value, options) or fitting(meant(value), [meant(o) for o in options]):
        return found if found in options else next(o for o in options if meant(o) == found)
    if kind == "graduation" and (year := re.search(r"\b20\d\d\b", value)):
        return next((o for o in options if year[0] in o), "")
    if kind not in ("course", "branch", "college", "city", "kind"):
        return ""
    stem = lambda t: {w.rstrip("s") for w in meant(t).split() if w not in ("in", "of", "and", "the")}
    want = stem(value)
    close = sorted((o for o in options if want and want <= stem(o)), key=lambda o: (len(stem(o) - want - {"engineering", "india"}), len(o)))
    return close[0] if close else ""


def understood(said: str, options: list[str]) -> str:
    """What you said, the way the form wants it: "no, I'm not" is No, and "I live in Delhi" is Delhi. "" if it doesn't fit."""
    text = re.sub(r"^\W*(?:(?:it|that|this)(?:'s| is| will be)|my [\w ]{2,30}? (?:is|are|will be)|i(?:'m| am)(?: (?:from|in|at|doing))?|i (?:live|stay|study) (?:in|at)|(?:just |please )?(?:put|write|say|choose|select|pick|type)|the answer is|from|in)\s+(?:always )?", "", said.strip(), flags=I).strip(" .!")
    if not options:
        return text
    low = {plain(o): o for o in options}
    if "no" in low and "yes" in low:
        if re.search(r"\b(?:no|not|nope|nah|nahi|nahin|none)\b|n['’]t\b", said, I):
            return low["no"]
        return low["yes"] if re.search(r"\b(?:yes|yeah|yep|haan?|i am|i do|i have)\b", said, I) else ""
    return fitting(text, options) or fitting(said, options)


def part(mate: dict, kind: str) -> str:
    """What you typed in about a friend. Anything else is theirs to say."""
    first, _, last = mate.get("name", "").partition(" ")
    return {"first": first, "last": last}.get(kind) or (mate.get(kind, "") if kind in ("name", "email", "mobile") else "")


def answer(f: dict, who: Who) -> str:
    """What goes into this field, or "" if she doesn't know."""
    label = f["label"] or f["hint"]
    if m := MEMBER.search(f"{label} {f['name']}"):
        n = int(m[1])
        mate = who.team[n - 1] if 0 < n <= len(who.team) and not re.search(r"(?:member|participant|player)\W*1", label, I) else who.team[n - 2] if 1 < n <= len(who.team) + 1 else {}
        return "" if "member 1" in plain(label) and n == 1 and len(who.team) > 1 else part(mate, kind_of(MEMBER.sub("", label)) or "name")
    if told := who.answers.get(plain(label)):
        return told
    kind = kind_of(label) or who.think(label, [n for n, _ in FACTS if who.me.get(n)])
    if kind == "size":
        return str(len(who.team) + 1)
    if kind == "team_name":
        return who.team_name
    if kind == "name" and not who.me.get("name") and who.me.get("first"):
        return f"{who.me['first']} {who.me.get('last', '')}".strip()
    if kind == "domain" and not who.me.get("domain"):
        return next((to for p, to in DOMAINS if p.search(f"{who.me.get('course', '')}") or p.search(who.me.get("branch", ""))), "")
    if kind == "kind" and not who.me.get("kind") and who.me.get("college") and (who.me.get("course") or who.me.get("year")):
        return "College student"
    return str(who.me.get(kind, "")) if kind else ""


OPTIONAL = re.compile(r"optional|if any|if applicable", I)


def put(b, f: dict, who: Who, insist: bool, facts: dict, wrote: list[str], again: bool = False) -> str:
    """One field. "did": she put something in. "ask": it has to be answered, and she can't. "": nothing to do here.
    insist: the site didn't let her go on, so it wants more than it marked. again: the site didn't take her first try."""
    label = f["label"] or f["hint"]
    if f["off"] or INVITE.search(f"{label} {f['hint']}") and f["kind"] in ("text", "email"):
        return ""
    kind = "" if MEMBER.search(label) or NEVER.search(label) else kind_of(label)
    if f["value"] and f["kind"] != "check":
        here = {w for w in plain(f["value"]).split()}
        if kind != "city":  # a site guesses your town from your internet connection, and that is often the wrong one
            if kind and len(f["value"]) < 120:
                facts[kind] = f["value"]
            return ""
        if not who.me.get("city") or set(plain(who.me["city"].split(",")[0]).split()) <= here:
            return ""
    must = f["must"] or kind == "team_name" or insist and f["kind"] not in ("check", "checks", "file") and not OPTIONAL.search(label)
    if f["kind"] == "check":
        if not f["value"] and TERMS.search(label) and not ADVERTS.search(label):
            b.pick(f["n"])
            return "did"
        return "ask" if must and not f["value"] else ""
    if not must:
        return ""
    if NEVER.search(label):
        raise Stop(Outcome("you", f"It asks for \"{label[:60].strip(' *')}\". I never fill that in."))
    if CODE.search(label):
        raise Stop(Outcome("you", "It sent you a code to check that it's really you."))
    value = answer(f, who) if f["kind"] != "file" else ""
    if not value and f["kind"] in ("text", "area") and WHY.search(label) and (value := who.write(label)):
        wrote.append(tidy(label))
    if f["kind"] == "combo":
        f["options"] = [o for o in b.unfold(f["n"]) if not re.match(r"(?:select|choose|search)\b", o, I)]
    if f["kind"] in ("radio", "select", "checks", "combo"):
        chosen = nearest(kind, value, f["options"]) or kind in ("course", "branch", "college") and next((o for o in f["options"] if re.fullmatch(r"\W*others?\W*", o, I)), "") if value else f["options"][0] if len(f["options"]) == 1 and f["kind"] != "checks" else ""
        if not chosen:
            if f["kind"] == "combo":
                b.leave(f["n"])
            return "ask"
        if f["kind"] == "combo":
            b.take(chosen)
        elif f["kind"] == "select":
            b.choose(f["n"], chosen)
        else:
            b.pick(f["ns"][f["options"].index(chosen)])
        return "did"
    if not value:
        return "ask"
    if f["kind"] == "tel":
        value = re.sub(r"^(?:\+?91|0)(?=\d{10}$)", "", re.sub(r"[^\d+]", "", value))
    typed = value.split(",")[0].strip() if kind in ("city", "college") else value
    came = b.write(f["n"], typed[:-1] if again and kind in ("city", "college") and len(typed) > 4 else typed)  # the same words again don't bring up the list again
    if came and (chosen := nearest(kind, value, came) or nearest(kind, value.split(",")[0], came) or next((c for c in came if plain(c).startswith(plain(value))), "")):
        b.take(chosen)
    else:
        b.leave(f["n"])
    return "did"


def tidy(label: str) -> str:
    return re.sub(r"\s+", " ", label).strip(" *:")[:200]


def fill(b, page: dict, who: Who, insist: bool, facts: dict, wrote: list[str] | None = None) -> tuple[dict, dict[str, list[str]], list[str]]:
    """Fills in one page, and looks after each step: an answer can bring up new questions, and a site doesn't take every one.
    Returns the page as it is now, the questions she can't answer with what there is to choose from, and the ones the site didn't take."""
    tried: dict[tuple, int] = {}
    asks: dict[str, list[str]] = {}
    wrote = [] if wrote is None else wrote
    for _ in range(25):
        did = False
        for f in sorted(page["fields"], key=lambda f: kind_of(f["label"]) != "kind"):  # whether you are a student comes first: it changes what else is asked, and empties your college
            key = (f["label"] or f["hint"], f["name"] or f["kind"])
            if tried.get(key, 0) > 1 or tidy(key[0]) in asks:
                continue
            done = put(b, f, who, insist, facts, wrote, tried.get(key, 0) > 0)
            if done == "ask":
                asks[tidy(key[0])] = f["options"][:60]
            if done == "did":
                tried[key], did = tried.get(key, 0) + 1, True
                if f["kind"] in ("radio", "combo", "select"):
                    break  # what comes next may depend on it
        if not did:
            break
        page = b.settled(0.5, 8)
    needed = lambda f: (f["must"] or insist and f["kind"] not in ("check", "checks", "file")) and not f["value"] and not f["off"]
    return page, asks, list(dict.fromkeys(tidy(f["label"] or f["hint"]) for f in page["fields"] if needed(f) and tried.get((f["label"] or f["hint"], f["name"] or f["kind"]), 0) > 1))


def invite(b, page: dict, who: Who, done: list[str], refused: dict) -> bool:
    """Your friends, one by one, where the site asks for their addresses. True if something was done.
    One the site won't take is no reason to give up the place of the others."""
    todo = [m for m in who.team if m["email"] not in done and m["email"] not in refused]
    box = next((f for f in page["fields"] if f["kind"] in ("text", "email") and not f["off"] and INVITE.search(f"{f['label']} {f['hint']}") and not MEMBER.search(f["label"])), None)
    if not todo or not box:
        return False
    before = page["text"].count(todo[0]["email"])
    if before and not any(todo[0]["email"] in f["value"] for f in page["fields"]):  # on the list of the team already: you may have done it yourself
        done.append(todo[0]["email"])
        return True
    b.write(box["n"], todo[0]["email"])
    page = b.look()
    near = next((f.get("near") for f in page["fields"] if f["n"] == box["n"]), None)  # only the button next to the address: others add people the site suggests, and those are strangers
    some = [x for x in page["buttons"] if near in (None, x["n"]) and SEND.search(x["text"]) and not x["off"]]
    if len(some) == 1:
        b.click(some[0]["n"])
    else:
        b.enter()
    for _ in range(6):  # the answer can take a few seconds
        after = b.settled(0.8, 10)
        box = next((f for f in after["fields"] if INVITE.search(f"{f['label']} {f['hint']}")), {"value": ""})
        heard = after["text"] + " " + " ".join(after["wrong"])
        sent = after["text"].count(todo[0]["email"]) > before or INVITED.search(heard) and not box["value"] or any(THERE.search(w) for w in after["wrong"])
        if sent or said(after["wrong"]):
            break
    if sent:
        done.append(todo[0]["email"])
    else:
        refused[todo[0]["email"]] = said(after["wrong"])
        if box.get("value"):
            b.write(box["n"], "")
    return True


# What the big button on a hackathon's page says on Unstop. It knows better than any other text there.
STANDING = [(name, re.compile(p, I)) for name, p in (("in", r"you.?ve (?:registered|applied)|view details|enrolled"), ("team", r"(?:complete|incomplete) team"), ("pay", r"payment|\bpay\b"), ("begun", r"(?:complete|incomplete) registration|extended form"), ("open", r"\bregister\b|\bapply\b"))]
UPDATE = re.compile(r"^\W*update details\W*$", I)  # in the form itself it says this only to those who are registered. The others read "Next" or "Complete Registration"
GOOD = re.compile(r"success|\bsaved\b|\bsent\b", I)


def standing(page: dict) -> str:
    """"in", "team" (registered, but too few have accepted yet), "begun", "pay", "open" (not registered), or "" where the page doesn't say."""
    if text := next((x["text"] for x in page["buttons"] if x.get("main")), ""):
        return next((name for name, p in STANDING if p.search(text)), "")
    return "in" if "unstop.com/" in page["url"] and any(UPDATE.search(x["text"]) for x in page["buttons"]) else ""


def said(wrong: list[str]) -> str:
    """What the site complained about. A stranger wrote it, so it stays short and plain."""
    wrong = [w for w in wrong if not GOOD.search(w) and re.search(r"\w{3}", w)]
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s.,'’-]+", " ", wrong[0]))[:120].strip(" .") if wrong else ""


def enrol(b, link: str, about: str, who: Who, tell: Callable[[str], None] = lambda step: None) -> Outcome:
    """b: the browser. link: the form. about: the hackathon's own page, where she looks whether it worked."""
    facts: dict = {}
    invited: list[str] = []
    refused: dict = {}
    opened: dict[str, int] = {}  # a door to the team, and how many friends were through with it then: Unstop closes it after each one
    wrote: list[str] = []
    was = None
    insist = sent = sure = False  # sure: the form itself has said that you are registered
    named, renamed, typed, refusal = who.named, False, False, ""  # your team's name: still wanted, tried, put in but not saved yet, why not

    def end(state: str, say: str = "", asks: list[str] = [], choices: dict = {}, again: bool = False, short: bool = False) -> Outcome:
        return Outcome(state, say, asks, invited, refused, facts=facts, choices=choices, wrote=wrote, again=again, short=short, name=refusal)

    def waiting() -> list[dict]:
        return [m for m in who.team if m["email"] not in invited and m["email"] not in refused]

    def other(name: str) -> bool:
        """Is this another name than the one the team should have?"""
        return (named or not name.strip()) and plain(name) != plain(who.team_name)

    def is_in(page: dict) -> bool:
        if now := standing(page):
            return now in ("in", "team")
        return bool(DONE.search(page["text"])) or any(DONE.search(t) for t in page["wrong"]) or any(IS_IN.search(x["text"]) for x in page["buttons"])

    def see() -> dict:
        """The hackathon's own page, once it knows who you are: until then its button says "Register" to everybody."""
        page = b.go(about)
        for _ in range(4):
            if standing(page) not in ("", "open") or is_in(page):
                break
            page = b.settled(1.5, 8)
        return page

    def blocked(page: dict) -> bool:
        return any(SIGN_IN.search(x["text"]) for x in page["buttons"]) and not any(f["value"] and f["kind"] == "email" for f in page["fields"])
    try:
        page = b.go(link)
        for _ in range(6):  # the frame of a page is often there long before the form
            if page["fields"] or page["robot"] or "/login" in page["url"] or blocked(page) or is_in(page):
                break
            time.sleep(1.5)
            page = b.look()
        for visit in (1, 2):
            for step in range(30):
                if not b.allowed(page["url"]):
                    return end("you", "It goes on on another website, and there I stop.")
                if page["robot"]:
                    return end("you", "It wants to check that you're human, and that's for you to do.")
                if "/login" in page["url"] or blocked(page):
                    return end("you", "signin")
                if any(MONEY.search(x["text"]) for x in page["buttons"]):
                    return end("you", "It wants money, and I never pay.")
                if CODE.search(" ".join(f["label"] + f["hint"] for f in page["fields"])):
                    return end("you", "It sent you a code to check that it's really you.")
                sure = sure or standing(page) in ("in", "team")
                tell("inviting your team" if sent else "filling in the form")
                if (hidden := next((x for x in page["buttons"] if "team" in x and other(x["team"])), None)) and not renamed:
                    renamed = True
                    b.click(hidden["n"])
                    page = b.settled(0.5, 8)
                if box := next((f for f in page["fields"] if f["kind"] == "text" and not f["off"] and not MEMBER.search(f["label"]) and kind_of(f["label"] or f["hint"]) == "team_name" and other(f["value"])), None):
                    b.write(box["n"], who.team_name)
                    b.leave(box["n"])
                    renamed = typed = True
                    page = b.settled(0.5, 8)
                if not typed and invite(b, page, who, invited, refused):  # the name is saved first: what comes back from the site with an invitation could undo it
                    page = b.settled()
                    continue
                missing = waiting()
                door = next((x for x in page["buttons"] if OPEN_TEAM.search(x["text"]) and not x["off"] and opened.get(x["text"]) != len(invited) + len(refused) and (not x["link"] or b.allowed(x["link"]))), None) if missing and not typed else None
                on = next((x for x in page["buttons"] if UPDATE.search(x["text"]) and not x["off"]), None) if typed or missing and not opened and page["fields"] else None
                if is_in(page) and not door and not on:
                    break
                page, asks, stuck = fill(b, page, who, insist, facts, wrote)
                if asks:
                    some = dict(list(asks.items())[:12])
                    raise Stop(Outcome("you", "ask", list(some), choices=some))
                if stuck:
                    note(f"hackathon form: the site didn't take {[x[:40] for x in stuck[:6]]}, it says {[w[:60] for w in page['wrong'][:3]]}")
                    raise Stop(Outcome("you", f"The site didn't take what I put in for {stuck[0][:60]}."))
                if door and (is_in(page) or not page["fields"] or re.match(r"\W*invite", door["text"], I)):
                    opened[door["text"]] = len(invited) + len(refused)
                    b.click(door["n"])
                    page = b.settled()
                    continue
                page = b.look()
                now = (page["url"], [(f["label"], f["value"]) for f in page["fields"]], len(page["text"]) // 30)
                if any(BUSY.match(x["text"]) for x in page["buttons"]):
                    note("hackathon form: the site never finished saving")
                    break
                go = next((x for p in FORWARD for x in reversed(page["buttons"]) if p.search(x["text"]) and not x["off"] and not AWAY.search(x["text"]) and (not x["link"] or b.allowed(x["link"]))), None)
                go = go or on
                if go is None or now == was:
                    if insist or not page["fields"]:
                        break
                    insist = True  # it wants more than it marked
                    was = None
                    continue
                was = now
                sent = True
                b.click(go["n"])
                page = b.settled()
                if typed:
                    for _ in range(4):
                        if said(page["wrong"]) or not any("team" in x for x in page["buttons"]):
                            break
                        page = b.settled(0.8, 8)
                    typed = False
                    if (why := said(page["wrong"])) and re.search(r"name|taken|exist|available", why, I):  # better a place under another name than none
                        named, refusal, was = False, why, None
                        page = b.go(link)
            else:
                note("hackathon form: it never ended")
            why, here = said(page["wrong"]), standing(page)
            if waiting() and (here or sure):
                note(f"hackathon form: {len(waiting())} not invited, visit {visit}, buttons {[x['text'][:25] for x in page['buttons']][-8:]}, it says {[w[:60] for w in page['wrong'][:3]]}")
            if not sure and not is_in(page):
                note(f"hackathon form: stopped at questions {[f['label'][:40] for f in page['fields']][:12]}, buttons {[x['text'][:25] for x in page['buttons']][-8:]}, it says {[w[:60] for w in page['wrong'][:3]]}")
                page = see()
                if standing(page) == "pay":
                    return end("you", "It wants money, and I never pay.")
                if not is_in(page) or not standing(page) and any(re.fullmatch(r"\W*register(?: now)?\W*", x["text"], I) for x in page["buttons"]):
                    return end("you", f"The site says: {why}.", again=True) if why else end("maybe", again=True) if sent else end("you", "I couldn't find my way through the form.", again=True)
            elif who.team and here != "team":  # the form says it is done. Whether enough of you are in, only its page tells
                page = see()
                if standing(page) in ("begun", "pay"):
                    return end("you", "It wants money, and I never pay.") if standing(page) == "pay" else end("you", "The site says that it isn't complete yet.", again=True)
            if visit == 2 or not sent or not waiting() or not (sure or standing(page) in ("in", "team")):
                break
            note("hackathon form: back again for the team")  # some let you invite only once you are in, and under your team's name
            page, was, insist = b.go(link), None, False
            opened.clear()
        return end("in", again=bool(waiting()), short=standing(page) == "team")
    except (Stop, Refused) as stop:
        o = stop.outcome if isinstance(stop, Stop) else Outcome("maybe" if sent else "you", str(stop))
        inside = False
        try:  # the place may be yours already, and only something after that went wrong
            inside = sent and is_in(see())
        except Refused:
            pass
        return end("in" if inside else o.state, o.say, o.asks, o.choices, again=not isinstance(stop, Stop))
