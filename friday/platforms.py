"""The places where hackathons are announced, and how to read what each of them shows to everybody.

Every platform has one entry in SITES. On the ones with "hosts" she can register you herself (enrol.py). On the
others she only finds hackathons, and opens the page for you. To add one, write a function that returns its
hackathons and give it a line in SITES. Everything here was written by strangers: it is kept as plain, short text.
Devpost, HackBriven and Internshala are left out because their terms don't allow programs to read their pages."""
from __future__ import annotations

import html
import json
import re
import time
import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime

import httpx

from . import netguard
from .brains import trust
from .enrol import plain
from .notes import note
from .policy import Refused
from .wishes import CITIES

I = re.I


@dataclass
class Hackathon:
    site: str
    id: str
    title: str
    link: str                      # its page
    form: str                      # where you register
    host: str = ""                 # the college or company
    place: str = ""                # city
    where: str = ""                # everything that says where it is, to search in
    online: bool = False
    free: bool = True
    least: int = 1                 # people in a team
    most: int = 1                  # 0: it doesn't say
    opens: float = 0.0
    closes: float = 0.0
    held: list[float] = field(default_factory=list)   # first and last day, if it says so
    prize: int = 0                 # rupees
    going: int = 0                 # registered so far
    barred: str = ""               # why it isn't for you
    said: str = ""                 # its description, to see whether it offers what you want
    elsewhere: bool = False        # you register on another website, so she can't do it

    @property
    def key(self) -> str:
        return f"{self.site}:{self.id}"


def _when(text) -> float:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp() if text else 0.0
    except ValueError:
        return 0.0


def _text(markup) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(markup or "")))).strip()


def _lines(markup) -> str:
    """The text of a description, with its lines kept apart."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"</(?:p|li|h\d|div|tr)>|<br ?/?>", "\n", str(markup or ""))))
    return re.sub(r"\s*\n\s*", "\n", re.sub(r"[^\S\n]+", " ", text)).strip()[:9000]


def _title(text) -> str:
    """As it can be said in a room. It was written by a stranger, so it stays short and without anything odd."""
    text = unicodedata.normalize("NFKC", _text(text))  # some write their title in fancy letters that no voice can read
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s.,:&'’+/()-]+", " ", text))[:80].strip(" .,:;-|–") or "a hackathon"


def rupees(text: str) -> int:
    """The largest amount of money a text names."""
    return max((int(re.sub(r"\D", "", m)) for m in re.findall(r"(?:₹|\bRs\.?|\bINR)\s?(\d[\d,]{3,11})", text)), default=0)


def _team(text: str) -> tuple[int, int]:
    """Team sizes from a description: "teams of 2 to 4", "Team size: 2-5 members". (1, 0) if it doesn't say."""
    if m := re.search(r"\bteams?(?: size)?\b[^.\n\d]{0,25}(\d)\s*(?:-|–|to|and)\s*(\d)\b|\b(\d)\s*(?:-|–|to)\s*(\d) (?:members|people|participants|students|per team)", text, I):
        least, most = sorted(int(g) for g in m.groups() if g)
        return max(1, least), most
    return 1, 0


def _spot(text: str) -> tuple[str, str]:
    """(college or company, city) out of an address like "GLA University, Greater Noida"."""
    parts = [p.strip() for p in str(text or "").split(",") if p.strip()]
    host = next((p for p in parts if re.search(r"universit|institut|college|school|\b(?:IIT|NIT|IIIT|BITS|DTU|NSUT|JNU)\b", p, I)), "")
    return _title(host) if host else "", next((p for p in reversed(parts) if plain(p) in CITIES), "")


def _inside(page: str, name: str):
    """The data that a page built with Next.js carries along for itself."""
    text = "".join(json.loads(f'"{part}"') for part in re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', page))
    return json.JSONDecoder().raw_decode(text[text.index(f'"{name}":') + len(name) + 3:].lstrip())[0]


def _each(some, make: Callable) -> list[Hackathon]:
    """One odd entry is no reason to miss the others."""
    found = []
    for x in some:
        try:
            found.append(make(x))
        except ODD:
            pass
    return [x for x in found if x]


ODD = (ValueError, KeyError, TypeError, IndexError, AttributeError)  # an entry that isn't built like the others


# ---------------------------------------------------------------- Unstop and Hack2skill
def from_unstop(x: dict) -> Hackathon:
    r, spot = x.get("regnRequirements") or {}, x.get("address_with_country_logo") or {}
    host = _title((x.get("organisation") or {}).get("name"))
    fest = x.get("festival") or {}
    where = " ".join(str(v) for v in (spot.get("city"), spot.get("state"), spot.get("address"), host, *(p.get("city") if isinstance(p, dict) else p for p in x.get("locations") or [])) if v)
    prizes = [p for p in x.get("prizes") or [] if str(p.get("currencyCode") or "INR") == "INR"]
    held = [_when(str(fest.get(k)).replace(" ", "T")) for k in ("start_date", "end_date")] if fest else []
    try:
        sector = json.loads(r.get("eligibility") or "{}").get("sector") or []
    except (ValueError, AttributeError):
        sector = []
    return Hackathon("unstop", str(x["id"]), _title(x.get("title")), f"https://unstop.com/{x.get('public_url') or ''}", f"https://unstop.com/competitions/{int(x['id'])}/register", host, _title(spot.get("city")) if spot.get("city") else "", where,
                     x.get("region") == "online", not x.get("isPaid") and not x.get("payment_services"), int(r.get("min_team_size") or 1), int(r.get("max_team_size") or 1), _when(r.get("start_regn_dt")), _when(r.get("end_regn_dt")),
                     held if held and all(held) and held[1] - held[0] < 6 * 86400 else [], sum(int(p.get("cash") or 0) for p in prizes), int(x.get("registerCount") or 0),
                     "it's not for students" if sector and "students" not in sector else "" if x.get("regn_open", 1) else "it isn't open")


def details_unstop(web: httpx.Client, h: Hackathon) -> None:
    """What the list doesn't say: who it is for, and whether you register somewhere else."""
    x = web.get(f"https://unstop.com/api/public/competition/{h.id}").raise_for_status().json()["data"]["competition"]
    r = x.get("regnRequirements") or {}
    h.said = _lines(x.get("details")) or " "
    h.elsewhere = bool(x.get("regn_url") or int(x.get("regn_type") or 1) != 1)
    if r.get("gender") == ["F"]:
        h.barred = "it's only for women"
    elif r.get("allowed_organisations") or r.get("organisations"):
        h.barred = "it's only for certain colleges"
    elif r.get("isRegistrationFull"):
        h.barred = "it's full"
    elif r.get("verified_aadhaar") or r.get("verified_aadhaar_face"):
        h.barred = "it wants your Aadhaar"
    days = [d for part in x.get("rounds") or [] for d in part.get("details") or [] if d.get("start_date")]
    if not h.held and days:
        last = max(days, key=lambda d: _when(d["start_date"]))
        begins, ends = _when(last["start_date"]), _when(last.get("end_date")) or _when(last["start_date"])
        if begins and ends - begins < 6 * 86400:
            h.held = [begins, ends]


def from_hack2skill(slug: str, x: dict) -> Hackathon | None:
    tags = x.get("tags") or {}
    if x.get("type") != "HACKATHON" or x.get("status") != "APPROVED":
        return None
    value = lambda name: str((tags.get(name) or {}).get("value") or "")
    team = tags.get("teamSize") or {}
    said = "\n".join(_lines(f"{d.get('title') or ''} {d.get('description') or ''}") for s in x.get("sections") or [] if s.get("type") in ("OVERVIEW", "ABOUT", "TIMELINE", "FAQS") for c in s.get("category") or [] for d in c.get("data") or [])[:9000]
    return Hackathon("hack2skill", slug, _title(x.get("title")), f"https://hack2skill.com/event/{slug}", f"https://hack2skill.com/event/{slug}/registration", "", "", "", value("mode") == "VIRTUAL", value("ticket") != "PAID",
                     int(team.get("min") or 1), int(team.get("max") or 1), _when(x.get("registrationStart")), _when(x.get("registrationEnd")), [], rupees(said), int((tags.get("registrations") or {}).get("value") or 0), said=f"{x.get('title')}\n{said}"[:6000])


def unstop(web: httpx.Client, h: dict) -> list[Hackathon]:
    found, page = [], 1
    while page <= 6:
        data = web.get("https://unstop.com/api/public/opportunity/search-result", params={"opportunity": "hackathons", "oppstatus": "open", "per_page": 100, "page": page}).raise_for_status().json()["data"]
        found += _each(data["data"], from_unstop)
        if page >= int(data.get("last_page") or 1):
            break
        page += 1
    return found


def hack2skill(web: httpx.Client, h: dict) -> list[Hackathon]:
    """It has no list to ask for, but tells search engines which pages changed last. Unchanged ones she remembers."""
    pages = re.findall(r"<loc>https://hack2skill\.com/event/([\w-]{2,80})</loc>\s*<lastmod>(\d{4}-\d\d-\d\d)", web.get("https://hack2skill.com/sitemap.xml").raise_for_status().text)
    fresh = {slug: day for slug, day in pages if time.time() - _when(day) < 120 * 86400}
    fresh = dict(sorted(fresh.items(), key=lambda p: p[1], reverse=True)[:40])
    known = {slug: v for slug, v in h["known"].items() if fresh.get(slug) == v[0]}

    def one(slug: str):
        try:
            found = from_hack2skill(slug, web.get(f"https://hack2skill.com/api/v1/event/{slug}/event-details").raise_for_status().json()["data"])
            known[slug] = [fresh[slug], asdict(found) if found and found.closes > time.time() else None]
        except (httpx.HTTPError, *ODD):
            pass
    with ThreadPoolExecutor(3) as some:  # politely, three at a time
        list(some.map(one, [s for s in fresh if s not in known]))
    h["known"] = known
    return [Hackathon(**v[1]) for v in known.values() if v[1]]


# ---------------------------------------------------------------- the others
def from_devfolio(x: dict) -> Hackathon | None:
    s, name = x.get("hackathon_setting") or {}, str(x["name"])
    if x.get("private") or x.get("type") not in (None, "HACKATHON"):
        return None
    asked = "\n".join(re.sub(r"\s+", " ", f"{q.get('question') or ''} {q.get('answer') or ''}") for q in x.get("hackathon_faqs") or [])
    host, city = _spot(x.get("location") or "")
    held = [_when(x.get("starts_at")), _when(x.get("ends_at"))]
    slug = re.fullmatch(r"[\w-]{1,80}", str(s.get("subdomain") or x["slug"]))
    link = f"https://{slug[0]}.devfolio.co/" if slug else "https://devfolio.co/hackathons"
    return Hackathon("devfolio", str(x["slug"])[:80], _title(name), link, link, host, _title(x["city"]) if x.get("city") else city, " ".join(str(v) for v in (x.get("city"), x.get("state"), x.get("location")) if v), bool(x.get("is_online")), True,
                     int(x.get("team_min") or 1), int(x.get("team_size") or 0), _when(s.get("reg_starts_at")), _when(s.get("reg_ends_at")), held if all(held) and held[1] - held[0] < 6 * 86400 else [],
                     max(rupees(str(x.get("desc"))), sum(rupees(f"{p.get('name')} {p.get('desc')}") for p in x.get("prizes") or [])), int(x.get("participants_count") or 0), "it's only for women" if s.get("women_only") else "",
                     f"{_title(name)}\n{asked}\n{x.get('tagline') or ''}\n{_lines(x.get('desc'))}"[:9000])


def devfolio(web: httpx.Client, h: dict) -> list[Hackathon]:
    data = web.post("https://api.devfolio.co/api/search/hackathons", json={"type": "application_open", "from": 0, "size": 100}).raise_for_status().json()
    return _each([x["_source"] for x in data["hits"]["hits"]], from_devfolio)


def from_hackindia(x: dict) -> Hackathon | None:
    if x.get("status") != "registration_open" or x.get("event_type") != "hackathon" or x.get("is_cancelled") or x.get("is_draft"):
        return None
    host, city = _spot(x.get("location"))
    held, link = [_when(x.get("start_date")), _when(x.get("end_date"))], f"https://hackindia.org/hackathons/{int(x['id'])}"
    return Hackathon("hackindia", str(x["id"]), _title(x["title"]), link, link, host, city, str(x.get("location") or ""), bool(x.get("is_online")), not float(x.get("registration_fee") or 0), int(x.get("team_size_min") or 1), int(x.get("team_size_max") or 0),
                     _when(x.get("registration_start_date")), _when(x.get("registration_end_date")), held if all(held) and held[1] - held[0] < 6 * 86400 else [], int(re.sub(r"\D", "", x.get("prize_pool") or "") or 0) if "₹" in str(x.get("prize_pool")) else 0,
                     int(x.get("current_participants") or 0), said=f"{_title(x['title'])}\n{_lines(x.get('description'))}")


def hackindia(web: httpx.Client, h: dict) -> list[Hackathon]:
    return _each(_inside(web.get("https://hackindia.org/hackathons").raise_for_status().text, "initialEvents"), from_hackindia)


def from_whereuelevate(x: dict) -> Hackathon | None:
    r, team, slug = x["drillRegistration"], x.get("drillTeamConfig") or {}, re.fullmatch(r"[\w-]{1,120}", str(x["customUrl"]))
    if x.get("status") != "LIVE" or x.get("category") != "HACKATHON" or x.get("hidden") or not slug:
        return None
    spot = " ".join(str(v) for v in (x.get("venue") or {}).values() if isinstance(v, str)) if isinstance(x.get("venue"), dict) else str(x.get("venue") or "")
    link = f"https://whereuelevate.com/drills/{slug[0]}"
    return Hackathon("whereuelevate", slug[0], _title(x["drillName"]), link, link, _title((x.get("organizer") or {}).get("name")), _spot(spot)[1], spot, x.get("mode") == "ONLINE", not x.get("paid"), int(team.get("minTeamSize") or 1),
                     int(team.get("maxTeamSize") or (1 if x.get("participationType") == "INDIVIDUAL" else 0)), _when(r.get("registrationStartTs")), _when(r.get("registrationEndTs")), prize=int(float(x.get("totalPrizeValue") or 0)), said=_title(x["drillName"]))


def whereuelevate(web: httpx.Client, h: dict) -> list[Hackathon]:
    return _each(_inside(web.get("https://whereuelevate.com/drills").raise_for_status().text, "initialData"), from_whereuelevate)


def from_hackerearth(x: dict) -> Hackathon | None:
    link = str(x["url"])
    if not re.match(r"https://(?:[\w-]+\.)?hackerearth\.com/(?:[\w-]+/)*hackathon/", link):  # the others are tests that companies hire with
        return None
    said = f"{_title(x['title'])}\n{_lines(x.get('description'))}"
    least, most = _team(said)
    return Hackathon("hackerearth", link.rstrip("/").split("/")[-1][:80], _title(x["title"]), link, link, online=True, least=least, most=most, closes=_when(x.get("end_utc_tz")), prize=rupees(said), said=said)


def hackerearth(web: httpx.Client, h: dict) -> list[Hackathon]:
    return _each(web.get("https://www.hackerearth.com/chrome-extension/events/").raise_for_status().json()["response"], from_hackerearth)


def from_reskilll(card: str) -> Hackathon | None:
    link, name = re.search(r'<a class="allhackname[^"]*" href="([^"]+)"[^>]*>(.*?)</a>', card, re.S).groups()  # type: ignore[union-attr]
    first, last = re.findall(r'hackresgiterdate">\s*(\d{4}-\d\d-\d\d)', card)[:2]
    if _when(last) + 86400 < time.time():
        return None
    about = re.search(r'eventDescription">(.*?)</div>', card, re.S)
    said = f"{_title(name)}\n{_lines(about[1]) if about else ''}"
    if not re.match(r"https://reskilll\.com/", link):  # it leads to a website that nobody here has looked at
        link = "https://reskilll.com/allhacks"
    least, most = _team(said)
    return Hackathon("reskilll", plain(name).replace(" ", "-")[:80], _title(name), link, link, online=bool(re.search(r"\b(?:online|virtual)\b", said, I)), least=least, most=most, opens=_when(first), closes=_when(last) + 86400, prize=rupees(said), said=said)


def reskilll(web: httpx.Client, h: dict) -> list[Hackathon]:
    page = web.get("https://reskilll.com/allhacks").raise_for_status().text
    return _each(page.split('hackathonCard">')[1:], from_reskilll)


def from_knowafest(card: str) -> Hackathon | None:
    link, name = re.search(r'class="card-title" href="(https://www\.knowafest\.com/event/[\w-]+)"[^>]*>(.*?)</a>', card, re.S).groups()  # type: ignore[union-attr]
    kind, how = (_text(m) for m in re.search(r'event-type-badge[^>]*>(.*?)</span>.*?event-mode-badge[^>]*>(.*?)</span>', card, re.S).groups())  # type: ignore[union-attr]
    if kind != "Hackathons" and not re.search(r"hack|a-?thon\b", _title(name), I):
        return None
    host, dated, city = (re.search(p, card, re.S) for p in (r'class="college"[^>]*>(.*?)</a>', r'card-date-pill">.*?</svg>(.*?)</span>', r'card-date-pill">.*?</span>\s*<span>.*?</svg>(.*?)</span>'))
    begins = datetime.strptime(_text(dated[1]), "%d %b %Y").timestamp() if dated else 0.0
    return Hackathon("knowafest", link.split("/")[-1][:80], _title(name), link, link, _title(host[1]) if host else "", _title(city[1]) if city else "", _text(city[1]) if city else "", how == "Online", "is-free" in card, 1, 0, closes=begins, held=[begins, begins + 86400] if begins else [])


def knowafest(web: httpx.Client, h: dict) -> list[Hackathon]:
    found: list[Hackathon] = []
    for page in range(1, 6):
        r = web.get(f"https://www.knowafest.com/events{f'/page/{page}' if page > 1 else ''}", params={"category": "Hackathons", "country": "all", "event_status": "upcoming"})
        cards = re.findall(r'<article class="event-card".*?</article>', r.text, re.S) if page == 1 or r.status_code != 404 else []
        if page == 1:
            r.raise_for_status()
        found += _each(cards, from_knowafest)
        if len(cards) < 9:
            break
    return list({x.id: x for x in found}.values())


def details_knowafest(web: httpx.Client, x: Hackathon) -> None:
    page = web.get(x.link).raise_for_status().text
    about = re.sub(r"<(script|style|svg|form|nav|footer).*?</\1>", " ", page[max(0, page.find("About the event")):], flags=re.S)
    x.said = f"{x.title}\n{_lines(about)}"
    if m := re.search(r"eventCountdown\((\d{12,14})\)", page):
        x.closes = int(m[1]) / 1000
    x.least, x.most = _team(x.said)
    x.prize = rupees(x.said)


def from_mlh(x: dict) -> Hackathon | None:
    online = x.get("formatType") != "physical"
    spot, slug = x.get("venueAddress") or {}, re.fullmatch(r"[\w-]{1,120}", str(x["slug"]))
    if not slug or not online and spot.get("country") != "IN":
        return None
    held, link = [_when(x.get("startsAt")), _when(x.get("endsAt"))], f"https://www.mlh.com/events/{slug[0]}/prizes"
    return Hackathon("mlh", slug[0], _title(x["name"]), link, link, "", _title(spot["city"]) if spot.get("city") and not online else "", str(x.get("location") or ""), online, True, 1, 0, closes=held[0], held=held if all(held) and held[1] - held[0] < 6 * 86400 else [], said=_title(x["name"]))


def mlh(web: httpx.Client, h: dict) -> list[Hackathon]:
    """Their seasons are named after the year in which they end, and begin in July."""
    now = datetime.now()
    page = html.unescape(web.get(f"https://www.mlh.com/seasons/{now.year + (now.month > 6)}/events").raise_for_status().text)
    return _each(json.JSONDecoder().raw_decode(page[page.index('"upcomingEvents":') + 17:])[0], from_mlh)


# ---------------------------------------------------------------- all of them
@dataclass
class Site:
    name: str
    look: Callable[[httpx.Client, dict], list[Hackathon]]
    reads: tuple[str, ...]                       # where its public list is
    hosts: tuple[str, ...] = ()                  # where her browser may go to register you; empty if she can't do it there
    login: str = ""
    more: Callable[[httpx.Client, Hackathon], None] | None = None   # reads the details of one


SITES = {"unstop": Site("Unstop", unstop, ("unstop.com",), ("unstop.com",), "https://unstop.com/auth/login", details_unstop),
         "hack2skill": Site("Hack2skill", hack2skill, ("hack2skill.com",), ("hack2skill.com",), "https://hack2skill.com/login"),
         "devfolio": Site("Devfolio", devfolio, ("api.devfolio.co",), login="https://devfolio.co/signin"),
         "hackindia": Site("HackIndia", hackindia, ("hackindia.org",), login="https://hackindia.org/hackathons"),
         "hackerearth": Site("HackerEarth", hackerearth, ("www.hackerearth.com",), login="https://www.hackerearth.com/challenges/hackathon/"),
         "reskilll": Site("Reskilll", reskilll, ("reskilll.com",), login="https://reskilll.com/allhacks"),
         "whereuelevate": Site("Where U Elevate", whereuelevate, ("whereuelevate.com",), login="https://whereuelevate.com/drills"),
         "knowafest": Site("KnowAFest", knowafest, ("www.knowafest.com",), login="https://www.knowafest.com/categories/hackathons", more=details_knowafest),
         "mlh": Site("MLH", mlh, ("www.mlh.com",), login="https://www.mlh.com/events")}
ALONE = [s for s, site in SITES.items() if site.hosts]


def web() -> httpx.Client:
    netguard.allow_app("hackathons", tuple(h for s in SITES.values() for h in s.reads))
    return httpx.Client(verify=trust(), trust_env=False, timeout=25, headers={"User-Agent": "Mozilla/5.0 (FRIDAY, a personal assistant)"})


def _same(a: Hackathon, b: Hackathon) -> bool:
    """Many are announced in several places at once."""
    one, two = sorted((re.sub(r"\b(?:20\d\d|the)\b| ", "", plain(x.title)) for x in (a, b)), key=len)
    if a.place and b.place and plain(a.place) != plain(b.place) or a.held and b.held and abs(a.held[0] - b.held[0]) > 3 * 86400:
        return False
    return len(one) > 3 and (one == two or len(one) > 6 and two.startswith(one) and bool(a.place and b.place or a.held and b.held))


def once(found: list[Hackathon]) -> list[Hackathon]:
    """Each of them only once. The first one stays, so the sites where she can register come first."""
    kept: list[Hackathon] = []
    for x in found:
        twin = next((k for k in kept if k.site != x.site and _same(k, x)), None)
        if twin:
            twin.place, twin.held, twin.where = twin.place or x.place, twin.held or x.held, twin.where or x.where
        else:
            kept.append(x)
    return kept


def read_all(h: dict) -> tuple[list[Hackathon], list[str]]:
    """Everything that is open now, and the sites (their short names) that didn't answer."""
    silent: list[str] = []
    with web() as client, ThreadPoolExecutor(4) as some:
        def one(name: str) -> list[Hackathon]:
            try:
                return SITES[name].look(client, h)
            except (httpx.HTTPError, OSError, *ODD) as exc:
                note(f"hackathons on {name}: {type(exc).__name__}")
                silent.append(name)
                return []
        found = [x for part in some.map(one, SITES) for x in part]
    if not found:
        raise Refused("I couldn't reach any of the hackathon sites.")
    return once(found), silent
