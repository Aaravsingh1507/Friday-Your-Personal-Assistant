"""Things that need the internet or another program: weather, web answers, drafts, typing for you."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta
from urllib.parse import quote, urlencode

import httpx

from . import system
from .brains import trust
from .config import WORKSPACE
from .dates import parse_when, spoken
from .models import speaks_hindi
from .people import who
from .policy import Plan, Refused, Result, Risk
from .tools import Context, choice, tool

SKY = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "foggy", 48: "foggy", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
       61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow",
       80: "light showers", 81: "showers", 82: "heavy showers", 85: "snow showers", 86: "snow showers", 95: "thunderstorms", 96: "thunderstorms with hail", 99: "thunderstorms with hail"}
_places: dict[str, dict] = {}


async def _get(url: str, **params) -> dict:
    async with httpx.AsyncClient(trust_env=False, timeout=6) as http:
        reply = await http.get(url, params=params)
        reply.raise_for_status()
        return reply.json()


@tool(Risk.READ, "Weather now, today or on another day.", online=True, place="City. Empty for the user's own city.?", day="'now', 'today', 'tomorrow' or a weekday?")
async def weather(ctx: Context, place: str = "", day: str = "now") -> Result:
    place = place or ctx.settings.city
    if not place:
        raise Refused("Which city are you in? Say \"I live in\" and the city, and I'll remember.")
    try:
        spot = _places.get(place.lower())
        if not spot:
            found = (await _get("https://geocoding-api.open-meteo.com/v1/search", name=place, count=1)).get("results")
            if not found:
                raise Refused(f"I can't find a place called {place}.")
            spot = _places[place.lower()] = found[0]
        w = await _get("https://api.open-meteo.com/v1/forecast", latitude=spot["latitude"], longitude=spot["longitude"], timezone="auto", forecast_days=8,
                       current="temperature_2m,apparent_temperature,weather_code", daily="weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max")
    except httpx.HTTPError as exc:
        raise Refused("I couldn't reach the weather service.") from exc
    ahead = 0
    if day not in ("now", "today", ""):
        when = parse_when(day)
        ahead = max(0, min(7, (when.date() - datetime.now().date()).days)) if when else 0
    d = w["daily"]
    rain = d["precipitation_probability_max"][ahead] or 0
    day_text = f"{SKY.get(d['weather_code'][ahead], 'mixed')}, {round(d['temperature_2m_min'][ahead])} to {round(d['temperature_2m_max'][ahead])} degrees" + (f", {rain} percent chance of rain" if rain >= 20 else "")
    if ahead:
        name = "Tomorrow" if ahead == 1 else (datetime.now() + timedelta(days=ahead)).strftime("%A")
        return Result(True, f"{name} in {spot['name']}: {day_text}.")
    c = w["current"]
    feels = f", feels like {round(c['apparent_temperature'])}" if abs(c["apparent_temperature"] - c["temperature_2m"]) >= 3 else ""
    return Result(True, f"It's {round(c['temperature_2m'])} degrees in {spot['name']}{feels}, and {SKY.get(c['weather_code'], 'mixed')}. Today: {day_text}.")


@tool(Risk.READ, "Look something up on the web and get the answer: news, scores, prices, people, events, anything recent.", online=True, question="A complete question")
async def ask_web(ctx: Context, question: str) -> Result:
    today = datetime.now().strftime("%A %d %B %Y")
    text = await ctx.brains.search(f"Today is {today}. The user is in {ctx.settings.city or 'India'}. Search the web and answer in at most three short spoken sentences, "  # type: ignore[attr-defined]
                                   f"in {'Hindi, written in Devanagari' if ctx.settings.answer_in == 'hindi' and speaks_hindi() else 'English'}, plain text, no links or markdown. If sources disagree or you are not sure, say so.\n\nQuestion: {question}")
    text = re.sub(r"【[^】]*】|\[\d+\]|\*+", "", text).strip()
    if not text:
        raise Refused("I couldn't find an answer to that.")
    return Result(True, text, untrusted=True)


# Drafts: she fills them in, you press send.
@tool(Risk.WRITE, "Open an email draft in Gmail on the screen: when they ask for a draft, or want to add a file. The user checks it and presses send.", online=True, to="Email address, only if the user gave one?", subject="Subject", body="The full email text")
def draft_email(ctx: Context, subject: str, body: str, to: str = "") -> Plan:
    if to and not re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", to):
        to = ""
    url = "https://mail.google.com/mail/?" + urlencode({"view": "cm", "fs": 1, "to": to, "su": subject, "body": body[:6000]}, quote_via=quote)

    def go() -> Result:
        system.open_url(url)
        return Result(True, "The draft is open in Gmail. Check it and press send.")
    return Plan(f"Open an email draft called \"{subject}\"", go, [*([f"To: {to}"] if to else []), body[:400]])


@tool(Risk.WRITE, "Open a WhatsApp message draft. The user presses send.", online=True, text="The message", to="The person's name, if the user said one?")
def draft_whatsapp(ctx: Context, text: str, to: str = "") -> Plan:
    found = [p for p in who(ctx.store, to) if p["mobile"]] if to else []
    person = found[0] if len(found) == 1 else None
    number = (f"91{person['mobile']}" if len(person["mobile"]) == 10 else person["mobile"].lstrip("+")) if person else ""

    def go() -> Result:
        system.open_url(f"https://wa.me/{number}?text=" + quote(text[:2000]))
        return Result(True, f"It's ready for {to}. Press send in WhatsApp." if person else "Pick who it's for in WhatsApp and press send.")
    return Plan(f"Open a WhatsApp draft{' to ' + (person['name'] or to) if person else ''}", go, [text[:400]])


@tool(Risk.WRITE, "Open a filled-in Google Calendar event. The user checks it and presses save.", online=True, title="Event title", when="When, in the user's words",
      minutes={"type": "integer", "description": "Length in minutes?"})
def draft_event(ctx: Context, title: str, when: str, minutes: int = 60) -> Plan:
    start = parse_when(when)
    if not start:
        raise Refused(f"I couldn't work out when \"{when}\" is.")
    end = start + timedelta(minutes=max(5, min(minutes, 1440)))
    url = "https://calendar.google.com/calendar/render?" + urlencode({"action": "TEMPLATE", "text": title, "dates": f"{start:%Y%m%dT%H%M%S}/{end:%Y%m%dT%H%M%S}"})

    def go() -> Result:
        system.open_url(url)
        return Result(True, "The event is filled in. Check it and press save.")
    return Plan(f"Open a calendar event: {title}, {spoken(start)}", go)


YOUTUBE = "https://www.youtube.com"


def first_video(page: str) -> str:
    """The id of the first real video on a page of YouTube results: not an advert, a channel or a playlist. Empty if there is none."""
    start = re.search(r"ytInitialData\s*=\s*(?={)", page)
    if not start:
        return ""
    look = [json.JSONDecoder().raw_decode(page, start.end())[0]]
    while look:  # top to bottom, as on the page
        part = look.pop()
        if isinstance(part, dict):
            video = part.get("videoRenderer")
            if isinstance(video, dict) and re.fullmatch(r"[\w-]{11}", str(video.get("videoId"))):
                return video["videoId"]
            look += reversed(list(part.values()))
        elif isinstance(part, list):
            look += reversed(part)
    return ""


def find_video(what: str) -> str:
    try:
        with httpx.Client(trust_env=False, timeout=6, verify=trust()) as http:
            reply = http.get(f"{YOUTUBE}/results", params={"search_query": what, "hl": "en"}, headers={"User-Agent": "Mozilla/5.0"})
        return first_video(reply.text) if reply.status_code == 200 else ""
    except (httpx.HTTPError, OSError, ValueError, RecursionError):
        return ""


@tool(Risk.WRITE, "Play a song, artist or video on YouTube: this starts the video itself. On Spotify it opens the search.", always="tool", online=True, what="Song, artist or video", where=choice("Which app?", "youtube", "spotify"))
def play(ctx: Context, what: str, where: str = "youtube") -> Plan:
    what = what.strip()[:150]

    def go() -> Result:
        if where == "spotify":
            system.open_link("spotify:search:" + quote(what))
            return Result(True, f"Here is {what} on Spotify.")
        if video := find_video(what):
            system.open_url(f"{YOUTUBE}/watch?v={video}")
            return Result(True, f"Playing {what} on YouTube.")
        system.open_url(f"{YOUTUBE}/results?" + urlencode({"search_query": what}))
        return Result(True, f"I couldn't pick the video myself, so here is what YouTube found for {what}.")
    return Plan(f"Play {what} on {'Spotify' if where == 'spotify' else 'YouTube'}", go)


@tool(Risk.WRITE, "Control music or video that is already open.", always="tool", action=choice("play also pauses", "play", "next", "previous"))
def media(ctx: Context, action: str) -> Plan:
    def go() -> Result:
        system.media(action)
        return Result(True, {"play": "Done.", "next": "Next one.", "previous": "Going back."}[action])
    return Plan({"play": "Play or pause what's on", "next": "Skip to the next one", "previous": "Go back one"}[action], go)


@tool(Risk.WRITE, "Type text into the window the user is working in. Never presses Enter.", text="Exactly what to type")
def type_for_me(ctx: Context, text: str) -> Plan:
    text = re.sub(r"[\r\n\t]+", " ", text)  # Enter could send a message or run something

    def go() -> Result:
        system.type_text(text)
        return Result(True, "Typed.")
    return Plan("Type this for you", go, [text[:400]])


@tool(Risk.WRITE, "Press a keyboard shortcut in the window the user is working in.", always="tool", action=choice("Which one", *system.SHORTCUTS))
def shortcut(ctx: Context, action: str) -> Plan:
    def go() -> Result:
        system.shortcut(action)
        return Result(True, "Done.")
    return Plan(action.capitalize(), go)


@tool(Risk.READ, "Read the text the user has copied.", looks="Read what you copied")
def read_clipboard(ctx: Context) -> Result:
    text = system.clipboard().strip()
    if not text:
        raise Refused("There's no text on your clipboard.")
    return Result(True, "I've read what you copied." if len(text) > 300 else f"You copied: {text}", {"text": text[:9000]}, untrusted=True)


@tool(Risk.WRITE, "Save a picture of the screen in FRIDAY's workspace folder.", always="tool")
def take_screenshot(ctx: Context) -> Plan:
    def go() -> Result:
        path = WORKSPACE / f"screenshot {datetime.now():%Y-%m-%d %H.%M.%S}.png"
        time.sleep(0.4)
        try:
            system.screenshot(path)
        except Exception as exc:
            raise Refused("I couldn't take a picture of the screen here.") from exc
        return Result(True, "Screenshot saved in my workspace.", {"path": str(path)})
    return Plan("Take a screenshot", go)
