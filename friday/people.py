"""The names, email addresses and numbers of the people you know, as you typed them into her window.

They are too easily misheard to be spoken: one wrong letter and a stranger gets your mail. Each person is kept once,
encrypted with the rest of what she has learned. What she misheard for a name stays with that person, so the next
time it sounds the same she knows who is meant."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from . import hindi
from .addresses import WHOLE as ADDRESS

TITLES = {"dr", "mr", "mrs", "ms", "miss", "prof", "professor", "sir", "madam", "ma'am", "maam", "my", "the", "ji", "sahab"}
SLIP = re.compile(r"\.(?:con|cmo|ocm|comm|vom|xom)$|@(?:gmial|gamil|gmal|gmai|gmil|gnail|gmaill|gmaul)\.com$|@gmail\.(?:co|cm|om|in)$")  # these don't exist, or belong to nobody you know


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


# ---------------------------------------------------------------- what may be typed
def checked(kind: str, text: str) -> tuple[str, str]:
    """What was typed, tidied up, and what is wrong with it, or nothing."""
    text = " ".join(re.sub(r"[^\S ]|[\x00-\x1f\x7f<>{}\[\]\\`]", " ", str(text)).split())
    if not text:
        return "", ""
    if kind == "email":
        text = re.sub(r"^mailto:", "", text.replace(" ", ""), flags=re.I).strip(".,;").lower()
        if not ADDRESS.fullmatch(text) or ".." in text or len(text) > 120:
            return text, "That isn't a whole address. It needs an @ and an ending like gmail.com."
        return text, "Please check the part after the @." if SLIP.search(text) else ""
    if kind == "mobile":
        digits = re.sub(r"[\s().-]", "", text)
        digits = re.sub(r"^0(?=[6-9]\d{9}$)|^\+?91(?=[6-9]\d{9}$)", "", digits)
        return digits, "" if re.fullmatch(r"[6-9]\d{9}|\+[1-9]\d{7,14}", digits) else "That needs 10 digits, or a + and the country's number in front."
    if kind == "name":
        return text[:60], "" if re.search(r"[^\W\d_]", text) else "That isn't a name."
    return text[:600 if kind == "long" else 120], ""


def check(rows: list[dict], *, addressed: bool = True) -> tuple[list[dict], list[tuple[int, str, str]]]:
    """People as they were typed. Returns them tidied up, each with its row as "n", and what is wrong: (row, field, why).
    Empty rows don't count. addressed: everyone needs an address, not only a number."""
    good, wrong = [], []
    for n, row in enumerate(rows):
        person = {"name": "", "email": "", "n": n}
        for kind in ("name", "email", "mobile"):
            if kind in row:
                person[kind], problem = checked(kind, row[kind])
                if problem:
                    wrong.append((n, kind, problem))
        if not any(person.get(k) for k in ("name", "email", "mobile")):
            continue
        if not person["email"] and addressed:
            wrong.append((n, "email", "The address is missing."))
        elif not person["email"] and not person.get("mobile"):
            wrong.append((n, "email", "Add an address or a number."))
        elif not person["email"] and not person["name"]:
            wrong.append((n, "name", "Whose number is this?"))
        if person["email"] and any(p["email"] == person["email"] for p in good):
            wrong.append((n, "email", "This address is in here twice."))
        elif person["name"] and any(_key(p["name"]) == _key(person["name"]) for p in good if p["name"]):
            wrong.append((n, "name", "Two people have this name. Add a last name."))
        good.append(person)
    return good, wrong


# ---------------------------------------------------------------- the people
def _key(name: str) -> str:
    return " ".join(name_words(name)) or name.lower().strip()


def _whose(row: dict) -> str:
    """Rows with the same address, or without one the same name, are about the same person."""
    return row["body"].get("address") or _key(row["body"].get("name") or row["key"])


def _everyone(rows: list[dict]) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for c in rows:
        body = c["body"]
        p = found.setdefault(_whose(c), {"name": "", "email": body.get("address", ""), "mobile": ""})
        p["name"] = p["name"] or body.get("name") or ("" if "@" in c["key"] else c["key"].title())
        p["mobile"] = p["mobile"] or body.get("mobile", "")
    return found


def book(store) -> list[dict]:
    """Everyone once, by name."""
    return sorted(_everyone(store.learned("contact")).values(), key=lambda p: (p["name"] or p["email"]).lower())


def known(store) -> dict[str, str]:
    """What you say for someone, and the address that goes with it."""
    return {c["key"]: c["body"]["address"] for c in store.learned("contact") if c["body"].get("address")}


def _about(rows: list[dict], name: str, email: str) -> list[dict]:
    people = _everyone(rows)
    return [c for c in rows if _whose(c) == email or name and _key(people[_whose(c)]["name"]) == _key(name)]


def save(store, name: str, email: str, mobile: str | None = None, *, was: tuple[str, str] = ("", ""), heard: str = "") -> None:
    """mobile: None leaves the number as it is. was: the name and address before this change. heard: what she had understood instead."""
    rows = store.learned("contact")
    old = _about(rows, *was) if any(was) else []
    keys = {_key(name), email, _key(heard)}
    if name == was[0] or email == was[1] or not any(was):  # with another name and another address it is someone else, and no longer called what this one was
        old += [c for c in _about(rows, name, email) if c not in old]
        keys |= {c["key"] for c in old if c["key"] != was[1]}
    if mobile is None:
        mobile = next((c["body"]["mobile"] for c in old if c["body"].get("mobile")), "")
    for key in sorted(keys - {""}):
        store.learn("contact", key, {"address": email, "name": name, "mobile": mobile})
    for c in rows:
        if c in old or c["key"] in keys:
            store.unlearn(c["id"])


def remove(store, name: str, email: str) -> None:
    for c in _about(store.learned("contact"), name, email):
        store.unlearn(c["id"])


def who(store, said: str) -> list[dict]:
    """Which of them is meant. Several, if that name fits more than one."""
    rows = store.learned("contact")
    people = _everyone(rows)
    if hit := next((c for c in rows if c["key"] == _key(said)), None):
        return [people[_whose(hit)]]
    return [p for p in people.values() if p["name"] and "@" not in said and fits(p["name"], said) == 2]


FAMILY = re.compile(r"(?:(?:mom|mum|mummy|mother|dad|papa|father|sister|didi|brother|bro|bhai|bhaiya|uncle|aunt|aunty|cousin|wife|husband|girlfriend|boyfriend|teacher|boss|mentor|guide|hod|principal|roommate|class|best)\b\s*)+")


def _sounds(heard: str, name: str) -> float:
    """How near a heard name comes to a written one, or to its first word: 1 is the same."""
    heard, name = _key(hindi.spellings(heard).split(" OR ")[0]), _key(name)
    return max(SequenceMatcher(None, heard, n).ratio() for n in (name, *name.split()[:1]))


def alike(heard: str, typed: str) -> bool:
    """Is it worth remembering that she heard this when that was meant? "My sister" is, and so is Raul for Rahul. "My friend" isn't: next time it is another one."""
    return bool(FAMILY.fullmatch(_key(heard))) or _sounds(heard, typed) >= 0.6


def like(store, said: str) -> dict | None:
    """Someone whose name sounds nearly the same: she hears Raul where you said Rahul. Only ever a question."""
    best = max((p for p in book(store) if p["name"]), key=lambda p: _sounds(said, p["name"]), default=None)
    return best if best and _sounds(said, best["name"]) >= 0.75 else None
