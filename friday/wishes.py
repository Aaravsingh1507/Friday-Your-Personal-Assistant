"""What you want from a hackathon, in your own words, and whether one offers it.

"The hackathon should be offline, there should be food, at most 5 members, only in Delhi and Noida" is understood
here, without a brain. If something in the sentence isn't clear, it goes to the brain instead, so that nothing you
said is dropped quietly. What a hackathon offers is read from its description, line by line: "Food will be provided"
counts, "Smart Food Chain" is a topic, and "arrange your own food" is a no."""
from __future__ import annotations

import re

I = re.I
MEAL = r"(?:lunch|dinner|breakfast|brunch|snacks?|refreshments?|beverages?|high tea)"
# name: (how you ask for it, how a description names it, must it also say that it is given?)
WISHES: dict[str, tuple[str, str, bool]] = {
    "food": (rf"food|meals?|{MEAL}|khana", rf"\b(?:food(?! (?:tech|deliver|chain|secur|wast|safe|industr|process|suppl|system|court|product|recommend|order))|meals?|{MEAL})\b", True),
    "a place to stay": (r"accomm?odation|hostel|(?:a )?place to stay|(?:somewhere|rooms?) to (?:stay|sleep)|stay arrangements?|lodging", r"\b(?:accomm?odation|lodging|hostel|overnight stay|stay on campus|place to stay)\b", True),
    "travel money": (r"travel(?:l?ing)? (?:money|allowance|reimburse\w*|expenses?|costs?|support)|reimburse\w* (?:for |of )?(?:the )?travel", r"\btravel(?:l?ing)?\b", True),
    "certificates": (r"certificates?", r"\bcertificates?\b", False),
    "goodies": (r"goodies|swags?|merch(?:andise)?|t-?\s?shirts?", r"\b(?:goodies|swags?|merch(?:andise)?|t-?shirts?)\b", False),
    "internships": (r"internships?|job offers?|placements?|\bppos?\b", r"\b(?:internships?|job offers?|placements?|ppos?|ppis?)\b", False),
    "mentors": (r"mentors?(?:hip)?", r"\bmentor(?:s|ship|ing)?\b", False),
    "beginners": (r"beginners?(?:[- ]friendly)?|first[- ]timers?|no (?:prior )?experience", r"\b(?:beginners?|first[- ]time(?:rs)?|no (?:prior |previous )?(?:coding )?experience)\b", False)}
GIVEN = re.compile(r"\bprovid\w*|\bfree\b|complimentary|\binclud\w*|\bcover(?:ed|age|s)?\b|\bserv(?:ed|e)\b|\barranged (?:by|for)|\bavailable\b|\boffer\w*|sponsored|\ball meals\b|\breimburse\w*|\ballowance|\bfor (?:all|every|the)?\s*(?:participants?|teams?|finalists?|day)", I)
DENIED = re.compile(r"\bnot?\b|n['’]t\b|\bown\b|\bif any\b|\bcharges?\b|\bcharged\b|\bpaid\b|\bpayable\b|(?:₹|\brs\.?|\binr)\s*\d|\bseparately\b|\bbring\b|\bwithout\b|\brecommended\b|\bnominal\b|\bextra cost\b", I)
OPEN = re.compile(r"\b(?:being|yet to be|to be) (?:planned|decided|announced|confirmed|finali[sz]ed)|\bwill be (?:shared|announced|informed|communicated|updated|confirmed)|\bsubject to\b|\bdepend\w*|\bmay (?:be|not)\b|\bmight\b|\btb[acd]\b", I)


def offers(text: str, wish: str) -> str:
    """"yes", "no", or "" if the description doesn't say."""
    if wish not in WISHES:
        return "yes" if re.search(rf"\b{re.escape(wish)}\b", text, I) else ""
    _, named, given = WISHES[wish]
    denied = False
    lines = [line for line in re.split(r"[\n;•]|(?<=[.!?])\s|\bbut\b|\bhowever\b", text) if line.strip(" *-_")]
    for line, after in zip(lines, [*lines[1:], ""]):
        found = {m.lower().rstrip("s") for m in re.findall(named, line, I)}
        if not found or OPEN.search(line):
            continue
        if line.rstrip(" *_").endswith("?"):  # "Will there be food?" promises nothing, only the answer does
            if re.match(r"\W*(?:no|nope|unfortunately|sorry)\b", after, I):
                denied = True
            elif re.match(r"\W*(?:yes|yeah|yep|sure|of course|absolutely|definitely|certainly)\b", after, I) and not DENIED.search(after) and not OPEN.search(after):
                return "yes"
            continue
        if DENIED.search(line):
            denied = denied or bool(re.search(r"\bnot?\b|n['’]t\b|\bown\b|\bwithout\b|\bcharges?\b|(?:₹|\brs\.?)\s*\d", line, I))
        elif not given or len(found) > 2 or GIVEN.search(line):  # "Lunch, snacks, dinner" is a promise, "Early dinner" only a break
            return "yes"
    return "no" if denied else ""


# ---------------------------------------------------------------- understanding what you said
HACK = re.compile(r"\bhack(?:ers?)?[\s-]?a?[\s-]?thons?\b", I)
RULE = re.compile(r"\bkeep\b.{0,12}\bin (?:your )?mind\b|\bshould\b|\bmust\b|\bha(?:s|ve) to\b|\bonly\b|\bneeds?\b|\bmake sure\b|\bconditions?\b|\bprefer\w*\b|\bat (?:least|most)\b|\bmax(?:imum)?\b|\bmore than\b|\bup to\b|\bdo(?:es)?(?:n'?t| not) matter\b|\bdon'?t care\b|\bi (?:only )?want\b", I)
OTHER = re.compile(r"^\W*(?:which|what|when|where|who|why|how|is|are|do|does|did|can|could|will|find|search|look|show|open|play|add a|remind|tell|write|send)\b|\?\s*$|\bby yourself\b|\bautomatically\b|\bon your own\b", I)
NUMBERS = {w: str(n) for n, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}
WHO = r"(?:team ?)?(?:members?|people|persons?|participants?|teammates?|students?)"
TEAM = re.compile(rf"(?:\b(?:a |the )?(?:max(?:imum)?|at most|up ?to|not more than|no more than|limit)\s*(?:team size )?(?:of |is )?)?\b(\d{{1,2}})\s*(?:{WHO}\s*)?(?:(?:or|to|-|and)\s*(?:max(?:imum)?\s*)?(\d{{1,2}})\s*)?{WHO}(?:\s*(?:max(?:imum)?|at most))?|\bteams?(?: size)?\s*(?:should be |must be |is |of |to |with )*(?:max(?:imum)? |at most |up ?to |not more than |no more than )?(?:of )?(\d{{1,2}})(?:\s*(?:or|to|-)\s*(\d{{1,2}}))?(?: max(?:imum)?)?\b", I)
LEAST = re.compile(rf"\b(?:at least|min(?:imum)?(?: of)?|more than)\s*\d{{1,2}}\s*{WHO}", I)
_SUM = r"(?:₹|rs\.?|inr|rupees)?\s*(\d[\d,.]*)\s*(k\b|thousands?|lakhs?|lacs?|crores?)?\s*(?:rupees|rs\.?|₹|inr)?"
PRIZE = re.compile(rf"(?:\b(?:at least|min(?:imum)?(?: of)?|above|over|more than)\s*)?{_SUM}\s*(?:in |as |of |worth of )?(?:a )?(?:cash )?priz\w*(?: money| pool)?|\bpriz\w*(?: money| pool)?\s*(?:should be |must be |is |of |has to be )*(?:at least |min(?:imum)?(?: of)? |above |over |more than )?{_SUM}", I)
NO_MATTER = re.compile(r"\bno need (?:for|of)\b|\bdo(?:es)?(?:n'?t| not) matter\b|\bdon'?t (?:care|need)\b|\bnot (?:necessary|needed|important|required)\b|\bis optional\b|\bforget (?:about )?(?:the )?", I)
MODE = [("offline", re.compile(r"\b(?:not|no|never|don'?t want|do not want|without|nothing|instead of|rather than)\s*(?:any |the |an? )?online(?: ones?)?\b", I)),
        ("both", re.compile(r"\bonline(?: ones?| hackathons?)? (?:too|also|as well|(?:is|are) (?:also )?(?:fine|ok(?:ay)?|allowed|good))\b|\b(?:also|even) online\b|\b(?:both |either )?(?:offline (?:or|and) online|online (?:or|and) offline)\b", I)),
        ("offline", re.compile(r"\boff[- ]?line\b|\bin[- ]person\b|\bon[- ]?site\b|\bon campus\b|\bphysical(?:ly)?\b", I)), ("online", re.compile(r"\bonline\b", I))]
CITIES = set("""agra ahmedabad ajmer aligarh allahabad alwar amravati amritsar anand aurangabad bangalore baroda bareilly belgaum belagavi bengaluru bengluru bhopal bhubaneswar bhubaneshwar bikaner bilaspur bombay calcutta calicut chandigarh
    chennai cochin coimbatore cuttack davangere dehradun delhi dhanbad dharwad durgapur erode faridabad gandhinagar ghaziabad goa gorakhpur greater_noida guntur gurgaon gurugram guwahati gwalior haldwani hubli hyderabad imphal indore jabalpur
    jaipur jalandhar jalgaon jammu jamshedpur jhansi jodhpur kakinada kanpur karnal kharagpur kochi kolhapur kolkata kota kozhikode kurukshetra lucknow ludhiana madras madurai mangalore mangaluru manipal mathura meerut mohali moradabad mumbai
    mysore mysuru nagpur nashik navi_mumbai new_delhi noida panipat panaji patiala patna pilani pondicherry poona prayagraj puducherry pune raipur rajkot ranchi rohtak roorkee rourkela salem sangli secunderabad shillong shimla silchar siliguri
    solapur sonipat srinagar surat thane thanjavur tirupati tiruchirappalli trichy trivandrum thiruvananthapuram udaipur ujjain vadodara varanasi vellore vijayawada visakhapatnam vizag warangal ncr delhi_ncr""".replace("_", "~").split())
CITIES = {c.replace("~", " ") for c in CITIES}
COLLEGE = re.compile(r"\b(?:college|university|institute|campus|school|iits?|nits?|iiits?|bits|iims?)\b", I)
FILLER = set("""a about all along also always am an and any are area areas as at basically be because being but can cities city college colleges condition conditions could do example following for from friday gonna have having has he her here hey hi i if in into is it its
    just keep kind large least like limit limited looking me mean mind must my near need needs of okay on one ones only or our please places place point prefer preferably region regions register registered registering remember rule rules she should size so some such sure take
    team teams than that the their them there these they thing things this those to too up us want we which will with within would you your make maximum max minimum around hackathon hackathons event events held happening number says say everything options
    suggestions based given give provided available included free matter doesn't don't care no not longer now new best good really very least most new them those apart etc offline mode both either members member people proper uh um hmm well actually yeah yes also must'nt what whatever whichever find choose pick go going goes attend join
    decide search looking criteria preference preferences requirement requirements suggestion option choice choices myself tell told telling there's it's that's them she's""".split())


def places(text: str) -> tuple[list[str], list[str], str]:
    """(cities, colleges, what is left of the text). Only names that are known as places count."""
    cities: list[str] = []
    colleges: list[str] = []
    for m in re.finditer(r"\b(?:[A-Z][\w.&'-]*\s+){0,5}(?:College|University|Institute)(?:\s+of(?:\s+(?:and\s+)?[A-Z]\w+){1,4})?(?:,?\s+(?:Delhi|[A-Z]\w+))?|\b(?:IIT|NIT|IIIT|BITS|IIM)s?\s+[A-Z]\w+|\b(?!AI\b|ML\b|IT\b|CSE\b|UI\b|UX\b|OK\b|NCR\b|IIT\b|NIT\b)[A-Z]{3,7}\b", text):
        colleges.append(m[0].strip())
    for c in colleges:
        text = text.replace(c, " ", 1)
    for name in sorted(CITIES, key=lambda c: -len(c)):  # "Greater Noida" before "Noida"
        if m := re.search(rf"\b{name.replace(' ', r'[ -]')}\b", text, I):
            cities.append((m.start(), name.title().replace("Ncr", "NCR")))  # type: ignore[arg-type]
            text = re.sub(rf"\b{name.replace(' ', r'[ -]')}\b", lambda m: "·" * len(m[0]), text, flags=I)
    return [c for _, c in sorted(cities)], colleges, text.replace("·", " ")  # type: ignore[misc]


def _money(number: str, unit: str | None) -> int:
    u = (unit or "").lower()
    return int(float(number.replace(",", "").rstrip(".") or 0) * (1000 if u[:1] in ("k", "t") else 100000 if u.startswith("la") else 10000000 if u.startswith("cr") else 1))


def understand(text: str, about_hackathons: bool = False) -> dict | None:
    """The arguments for hackathon_rules, or None if this is something else, or not clear enough.
    about_hackathons: you were just talking about these rules, so "there should be food" is enough."""
    if OTHER.search(text) or not RULE.search(text) or not (HACK.search(text) or about_hackathons):
        return None
    out: dict = {}
    t = re.sub(r"\bkeep\b.{0,12}\bin (?:your )?mind\b", " ", HACK.sub(" ", text), flags=I)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(rf"\b({'|'.join(NUMBERS)})\b", lambda m: NUMBERS[m[1].lower()], t, flags=I)
    if LEAST.search(t):
        return None
    if m := PRIZE.search(t):
        out["least_prize"] = _money(m[1] or m[3], m[2] or m[4])
        t = t.replace(m[0], " ", 1)
    if m := TEAM.search(t):
        out["biggest_team"] = max(int(n) for n in m.groups() if n)
        t = t.replace(m[0], " ", 1)
    for mode, pattern in MODE:
        if pattern.search(t):
            out.setdefault("mode", mode)
            t = pattern.sub(" ", t)
    wanted, unwanted = [], []
    clauses = re.split(r"([,.;]|\band\b|\bbut\b)", t)
    for i, clause in enumerate(clauses):
        for name, (asked, _, _) in WISHES.items():
            if re.search(rf"\b(?:{asked})\b", clause, I):
                (unwanted if NO_MATTER.search(clause) else wanted).append(name)
                clause = clauses[i] = re.sub(rf"\b(?:{asked})\b", " ", clause, flags=I)
    t = NO_MATTER.sub(" ", "".join(clauses))
    cities, colleges, t = places(t)
    if wanted and unwanted:
        return None
    if wanted or unwanted:
        out["must"] = ", ".join(dict.fromkeys(wanted or unwanted))
    if cities:
        out["cities"] = ", ".join(cities)
    if colleges:
        out["colleges"] = ", ".join(colleges)
    rest = [w for w in re.findall(r"[a-z0-9']+", t.lower().replace("’", "'")) if w not in FILLER]
    if not out or rest:  # there was more to it
        return None
    if unwanted:
        return {"must": out["must"], "how": "remove"} if set(out) == {"must"} else None
    if cities or colleges:
        out["how"] = "add" if re.search(r"\b(?:also|too|as well|add)\b", text, I) and not re.search(r"\bonly\b", text, I) else "only"
    return out
