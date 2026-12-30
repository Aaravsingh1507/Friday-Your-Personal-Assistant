"""Email addresses the way people say them: "rahul dot s 98 at the rate gmail dot com", "r for rose, a, h, u, l",
or in Hindi letters. One wrong letter sends a mail to a stranger, so what comes out of here is only ever a
suggestion: she shows it on her screen and asks, unless you have written to that address before."""
from __future__ import annotations

import re

from . import hindi

I = re.IGNORECASE
WHOLE = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", re.A)
DIGITS = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: str(i) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
SIGNS = {"dot": ".", "point": ".", "period": ".", "underscore": "_", "dash": "-", "hyphen": "-", "minus": "-", "plus": "+"}
HINDI = {"ए": "a", "बी": "b", "सी": "c", "डी": "d", "ई": "e", "एफ": "f", "जी": "g", "एच": "h", "आई": "i", "जे": "j", "के": "k", "एल": "l", "एम": "m", "एन": "n", "ओ": "o", "पी": "p",
         "क्यू": "q", "आर": "r", "एस": "s", "टी": "t", "यू": "u", "वी": "v", "डब्ल्यू": "w", "डबल्यू": "w", "एक्स": "x", "वाई": "y", "जेड": "z", "ज़ेड": "z", "डॉट": "dot", "डाट": "dot", "कॉम": "com", "काम": "com",
         "एट": "at", "ऐट": "at", "द": "the", "रेट": "rate", "जीमेल": "gmail", "याहू": "yahoo", "आउटलुक": "outlook", "हॉटमेल": "hotmail", "अंडरस्कोर": "underscore", "डैश": "dash", "डबल": "double", "फॉर": "for", "फोर": "for",
         "ज़ीरो": "zero", "जीरो": "zero", "वन": "one", "टू": "two", "थ्री": "three", "फाइव": "five", "सिक्स": "six", "सेवन": "seven", "एट्": "eight", "नाइन": "nine",
         "शून्य": "0", "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5", "पाँच": "5", "छह": "6", "सात": "7", "आठ": "8", "नौ": "9", "को": "to", "है": "is", "आईडी": "id", "पता": "address", "मेल": "mail", "ईमेल": "email"}
MAKERS = {"gmail": "gmail.com", "googlemail": "googlemail.com", "yahoo": "yahoo.com", "outlook": "outlook.com", "hotmail": "hotmail.com", "icloud": "icloud.com", "rediffmail": "rediffmail.com", "protonmail": "protonmail.com"}
END = r"(?:com|co|in|org|net|edu|ac|gov|io|me|dev|app|info|uk|us)"
DOT = r"(?:\s*\.\s*|\s+dot\s+)"
SITE = rf"(?:[a-z0-9][a-z0-9-]*{DOT}(?:[a-z0-9-]+{DOT}){{0,2}}{END}(?:{DOT}{END})?\b|(?:{'|'.join(MAKERS)})(?:\s+com)?\b)"
AT = re.compile(rf"(?:\s*@\s*|\s+(?P<rate>at\s+the\s+rate(?:\s+of)?)\s*|\s+at\s+)(?P<site>{SITE})", I)
MAIL = re.compile(r"\b(?:e-?mails?|mails?|address|id|write|send|gmail)\b", I)
STOPS = set("to is id address mail email e-mail emails mails send write friend his her their my our your on that and it's its it the for at of say this named called with by from no not wrong sorry actually i mean meant said "
            "hai ko ka ki ke pe par bhejo karo so please new correct right spelled spelling yes ok okay friday hey hello was be should use".split())
SOUNDS = {"and": "n", "an": "n", "en": "n", "are": "r", "our": "r", "see": "c", "sea": "c", "be": "b", "bee": "b", "you": "u", "why": "y", "tea": "t", "tee": "t", "pea": "p", "oh": "o", "eye": "i", "jay": "j", "kay": "k", "okay": "k",
          "el": "l", "em": "m", "am": "m", "ex": "x", "queue": "q", "cue": "q", "gee": "g", "hey": "a", "he": "e", "dee": "d", "the": "d", "as": "s", "yes": "s", "if": "f", "we": "v", "vee": "v"}  # "N for nose" is heard as "and for nose"
SPELL = re.compile(r"\b([a-z])\W{0,2}\s*(?:for|as in|like|se)\s+([a-z]+)\b[,.]?", I)


def _plain(text: str) -> str:
    """Every spoken sign, number and letter as the character it stands for, still apart from each other."""
    if hindi.has(text):
        text = " ".join(HINDI.get(w.strip(",.।?!"), w) for w in text.split())
    if len(SPELL.findall(text)) > 1:
        text = re.sub(rf"\b({'|'.join(SOUNDS)})(?=\s+for\s+([a-z]))", lambda m: SOUNDS[m[1].lower()] if SOUNDS[m[1].lower()] == m[2].lower() else m[0], text, flags=I)
    text = SPELL.sub(lambda m: f"{m[1]} " if m[2].lower().startswith(m[1].lower()) else m[0], text)
    text = re.sub(r"\b(?:capital|small|letter)\s+(?=[a-z]\b)", "", text, flags=I)
    text = re.sub(r"\bunder\s+score\b", "underscore", text, flags=I)
    text = re.sub(rf"\b({'|'.join(TENS)})[\s-]+({'|'.join(list(DIGITS)[1:10])})\b", lambda m: TENS[m[1].lower()] + DIGITS[m[2].lower()], text, flags=I)
    text = re.sub(rf"\b(?:{'|'.join([*DIGITS, *TENS])})\b", lambda m: DIGITS.get(m[0].lower()) or TENS[m[0].lower()] + "0", text, flags=I)
    text = re.sub(r"\b(double|triple)\s+([a-z0-9])(?=[\s,.]|\d|$)", lambda m: m[2] * (2 if m[1].lower() == "double" else 3), text, flags=I)
    return re.sub(rf"\b(?:{'|'.join(SIGNS)})\b", lambda m: SIGNS[m[0].lower()], text, flags=I)


def _name(before: str) -> tuple[str, int]:
    """The part before the @, taken from the end of what came before it, and where in that it begins."""
    parts, start = [], len(before)
    for m in reversed(list(re.finditer(r"\S+", before))):
        word = m[0]
        bare = word.strip(",;\"'()").lower()
        if hindi.has(bare):
            bare = min((re.sub(r"\W", "", way).lower() for way in hindi.spellings(bare).split(" OR ")), key=len)
        if bare in STOPS and not (bare == "i" and parts and re.match(r"[a-z0-9]$|[._-]", parts[0])) or not re.fullmatch(r"[a-z0-9._+-]+", bare) or word[-1] in ":;?!":
            break
        if parts and (word[-1] == "," and len(parts[0]) > 1 and len(bare) > 1 or len(bare) > 2 and bare.isalpha() and parts[0].startswith(bare)):
            break  # "to Rahul, rahul98 at ..."
        parts.insert(0, bare)
        start = m.start()
    return "".join(parts).strip("."), start


def _site(said: str) -> str:
    site = re.sub(r"\s+", "", re.sub(DOT, ".", said.strip().lower()))
    return MAKERS.get(re.sub(r"com$", "", site), MAKERS.get(site, site))


def written(text: str) -> str:
    """The same sentence, with a spoken address written as an address. Anything else stays as it is."""
    if not (re.search(r"@|\bat\b", text, I) or "रेट" in text):
        return text
    plain = _plain(text)
    for m in AT.finditer(plain):
        if not (m["rate"] or "@" in m[0] or MAIL.search(text)):
            continue
        name, start = _name(plain[:m.start()])
        address = f"{name}@{_site(m['site'])}"
        if name and WHOLE.fullmatch(address):
            head, tail = plain[:start].strip(), plain[m.end():].strip()  # keep their own words around it, not the changed ones
            head = next((text[:i].strip() for i in range(len(text), -1, -1) if _plain(text[:i]).strip() == head), head)
            tail = next((text[i:].strip() for i in range(len(text) + 1) if _plain(text[i:]).strip() == tail), tail)
            return f"{head} {address}{'' if re.match(r'[,.!?;:]', tail) else ' '}{tail}".strip()
    return text


def spelled(text: str, now: str = "") -> str:
    """What they said while she asked for an address: all of it, or only the part before the @. Empty if it was neither."""
    if m := WHOLE.search(written(f"address is {text}")):
        return m[0].lower().strip(".")
    name_now, _, site_now = now.partition("@")
    plain = _plain(re.sub(r"[.?!]+\s*$", "", text)).strip()
    # "v e r m a, not varma", "change varma to verma", "remove the dot", "add 5 at the end"
    if name_now and (m := re.fullmatch(r"(?:.*?\b(?:change|replace)\s+(?P<was>.+?)\s+(?:to|with|by|into)\s+(?P<new>.+)|(?:no\W+)?(?P<new2>.+?)\W+(?:and\s+)?not\s+(?P<was2>.+)"
                                       r"|.*?\b(?:remove|delete|without)\s+(?:the\s+)?(?P<out>.+)|.*?\badd\s+(?:an?\s+(?=\S{2}))?(?P<more>.+?)\s+(?:at|to|in)\s+the\s+(?P<where>end|start|beginning))", plain, I)):
        if m["more"]:
            more = _name(m["more"])[0] or m["more"].strip()
            changed = f"{name_now}{more}" if m["where"].lower() == "end" else f"{more}{name_now}"
        else:
            was = _name(m["was"] or m["was2"] or m["out"])[0] or (m["was"] or m["was2"] or m["out"]).strip()
            new = "" if m["out"] else _name(m["new"] or m["new2"])[0]
            changed = name_now.replace(was, new) if name_now.count(was) == 1 and (new or m["out"]) else ""  # twice in it: which one?
        if changed != name_now and WHOLE.fullmatch(f"{changed}@{site_now}"):
            return f"{changed}@{site_now}"
        if m["was"] or m["was2"] or m["out"]:
            return ""
    if m := re.fullmatch(rf"(?:.*?\bat\s+(?:the\s+rate\s+)?)?({SITE})", plain, I):
        return f"{name_now}@{_site(m[1])}" if name_now else ""
    name, start = _name(plain)
    words = plain[start:].split()
    if any(w.strip(",.;:!'\"").lower() not in STOPS for w in plain[:start].split()):
        return ""  # more than "no, it's ..." comes before it
    if len(name) < 3 or not (len(words) == 1 or sum(len(w.strip(",")) == 1 for w in words) >= 2 or re.search(r"\d|[._]", name)):
        return ""  # an ordinary sentence
    address = f"{name}@{site_now or 'gmail.com'}"
    return address if WHOLE.fullmatch(address) else ""


def letters(address: str) -> str:
    """To be read out so that every letter can be checked."""
    name, _, site = address.partition("@")
    signs = {".": "dot", "_": "underscore", "-": "dash", "+": "plus"}
    return ", ".join(signs.get(c, c.upper()) for c in name) + ", at " + re.sub(r"\.", " dot ", site)
