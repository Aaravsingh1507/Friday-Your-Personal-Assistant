"""Everyday commands, understood without the language model: instant, and they
work even when Ollama is not running. Anything unclear returns None and goes to the model."""
from __future__ import annotations

import re
from datetime import datetime

from . import hindi, system
from .dates import duration_seconds, extract_when
from .policy import PathGuard, Refused
from .tools import SITES

I = re.IGNORECASE
_CALL = r"(?:hey|hi|hello|ok|okay|hay|wake\W*up)"
WAKE = re.compile(rf"^\W*(?:{_CALL}\W+)?friday\s*[,.!?:-]+\s*|^\W*{_CALL}\W+friday\b\W*", I)
WAKE_UP = re.compile(r"^\W*(?:(?:hey|hello|hi)\W+)?(?:friday\W+wake\W*up|wake\W*up(?:\W+friday)?)\W*$", I)
CALLED = re.compile(rf"^\W*(?:{_CALL}\W+)?friday\W*$|^\W*(?:hey|hi|hello)(?:\W+there)?\W*$", I)
YES = hindi.Either(r"^\W*(?:(?:yes|yeah|yep|yup|ya|haan?|sure|ok|okay|alright|please|go ahead|do it|go for it|approved?|confirm(?:ed)?|you can|friday|that's fine|of course)\W*)+$", hindi.YES)
NO = hindi.Either(r"^\W*(?:no|nope|nah|nahi|don'?t|do not|cancel|stop|leave it|not now|never ?mind|skip)\b.{0,30}$", hindi.NO)
MEANT = re.compile(r"^\W*(?:no\W+|nope\W+|wrong\W+)?(?:i meant|i mean|i wanted you to)\s+(?:to\s+)?(.+)$", I)
WRONG = re.compile(r"^\W*(?:no\W+)?(?:that'?s|that is|that was)\s+(?:wrong|not (?:what i (?:meant|wanted|asked(?: for)?)|right))\W*$|^\W*wrong\W*$", I)
TEACH = re.compile(r"^(?:when(?:ever)?|if) i say\s+[\"“']?(.+?)[\"”']?\s*(?:,|\bthen\b|\byou should\b|:)\s*(?:then\s+|you should\s+|please\s+)?(.+)$", I)
NUDGE = re.compile(r"^\W*(?:(?:hey|hello|hi|ok(?:ay)?|so|well|and)\W+)*(?:friday\W*)?(?:(?:are )?you (?:still )?there|still there|are you (?:listening|awake|alive|working|done|ready)|can you hear me|did you (?:hear|get) (?:me|that)|do you hear me|hello|hey|hi|what happened|any update|hurry(?: up)?|come on|say something|"
                   r"(?:why (?:are|aren'?t|don'?t) you .{0,30}(?:answer|respond|reply|speak|talk|quiet|silent)\w*(?: me)?)|wake up|i'?m waiting|friday|what'?s taking so long|answer me|(?:please )?respond)?(?:\W+(?:friday|please|now))*\W*$", I)
HEARS = re.compile(r"^\W*(?:(?:hey|hello|hi|ok(?:ay)?|friday)\W+)*(?:can you hear me|do you hear me|did you hear me|are you (?:there|listening|awake|working)|you there)(?:\W+(?:friday|now))*\W*$", I)
ASKS = re.compile(r"^(?:what|when|where|who|why|how|which|is|are|can|could|do|does|did|will|would|should|tell|show|open|play|find|search|make|create|write|send|push|pull|set|add|remind|explain|give|help|start|close|check|connect|turn)\b", I)
SLEEP = hindi.Either(r"^\W*(?:(?:you can )?(?:go (?:back )?to )?sleep(?: now)?|good ?night|that'?s all(?: for now)?|that will be all|goodbye|bye(?: bye)?)(?:\W+friday)?\W*$", hindi.SLEEP)
POLITE = re.compile(r"^(?:please|can you|could you|would you|will you|i want you to|i need you to)\s+", I)
FILLER = re.compile(r"^(?:actually|so|well|um+|uh+|oh|okay|ok|alright|all right|now|also|and|then|hey)\b[,.\s]+(?=\S)", I)
SECOND = re.compile(r"\b(?:and|then)\s+(?:then\s+)?(?:also\s+)?(?:open|add|remind|set|start|delete|close|move|find|read|tell|search|play|make|create|lock|mark|push|pull|pause|take|connect|turn|check)\b", I)


def clean(text: str) -> str:
    text = WAKE.sub("", text.strip(), count=1).strip()
    while (shorter := POLITE.sub("", FILLER.sub("", text, count=1), count=1)) != text:
        text = shorter
    return re.sub(r"[\s,]*(?:please)?[\s.!?।]*$", "", text, flags=I)


def match(text: str, guard: PathGuard) -> tuple[str, dict] | str | None:
    """Return (tool, arguments), a ready answer, or None."""
    t = clean(text)
    low = t.lower().replace("’", "'")
    if not t:
        return "Yes?"
    if (same := hindi.english(t)) and same.lower() != low:  # "Chrome kholo"
        found = match(same, guard)
        return ("check_mail", {**found[1], "question": t}) if isinstance(found, tuple) and found[0] == "check_mail" else found
    if m := OPEN_AND_PLAY.fullmatch(t):  # one thing, not two: the video opens YouTube by itself
        return "play", {"what": m[2], "where": "spotify" if m[1].lower() == "spotify" else "youtube"}
    if m := MAIL_FROM.fullmatch(t):
        return "check_mail", {"question": t, "who": m[1]}
    if MAIL.fullmatch(low):
        return "check_mail", {"question": t, "which": "today" if "today" in low else "week" if "week" in low else "unread"}
    if SECOND.search(low) and not re.match(r"(?:commit|save) and push\b", low):
        if TEACH.match(t) or low.startswith(("remind", "type ", "remember")) or WITH_CLAUDE.match(t):
            pass
        else:
            parts = steps(t)
            if 2 <= len(parts) <= 5 and all(isinstance(match(p, guard), tuple) and match(p, guard)[0] not in ONE_AT_A_TIME for p in parts):  # type: ignore[index]
                return "do_steps", {"steps": "\n".join(parts)}
            return None
    if found := _agent(t, low, guard):
        return found
    now = datetime.now()
    if re.fullmatch(r"(?:what(?:'s| is) the time(?: now)?|what time is it(?: now)?|time)", low):
        return f"It's {now.strftime('%I:%M %p').lstrip('0')}."
    if re.fullmatch(r"(?:what(?:'s| is) (?:the date|today's date|today)(?: today)?|what (?:day|date) is it(?: today)?)", low):
        return f"It's {now.strftime('%A')}, {now.day} {now.strftime('%B %Y')}."
    if re.fullmatch(r"(?:good (?:morning|afternoon|evening)|brief me|(?:give me )?(?:my |the )?(?:morning |daily )?briefing|(?:what's|what is|how's|how is) my day(?: look(?:ing|s)?(?: like)?)?)", low):
        return "briefing", {}
    if m := re.fullmatch(r"(?:what (?:do i have|have i got)|what's|what is|show(?: me)?|list|what are)?\s*(?:all )?(?:my |the )?(?:open |pending )?(?:tasks?|to-?dos?|to-?do list|task list|due)(?: (?:for |due )?(today|this week|late|overdue))?", low):
        when = {"today": "today", "this week": "week", "late": "late", "overdue": "late"}.get(m[1] or "", "all")
        return "list_tasks", {"when": when}

    if m := (re.match(r"remind me\s+(.+)", t, I) or
             re.match(r"(?:add|create|make|new)\s+(?:an?\s+|new\s+|another\s+)*(?:task|to-?do|reminder)s?\s*(?:to\b|called\b|for\b|:|-)?\s*(.+)", t, I)):
        return _task(m[1])
    if m := re.fullmatch(r"(?:mark|set)\s+(?:task\s+)?(.+?)\s+(?:as\s+)?(?:done|complete|completed|finished)", t, I):
        return "complete_task", {"task": m[1]}
    if m := re.fullmatch(r"(?:complete|finish|i(?:'ve| have)? (?:finished|completed|done))\s+(?:task\s+)?(.+)", t, I):
        return "complete_task", {"task": m[1]}
    if m := re.fullmatch(r"(?:delete|remove)\s+(?:the\s+)?task\s+(.+)", t, I):
        return "delete_task", {"task": m[1]}

    if "timer" in low and re.match(r"(?:set|start|create|make|give|timer|an?\b|\d)", low) and duration_seconds(low):
        label = re.search(r"\btimer (?:for|to) (?!\d)(?!an?\b)(?!half)([a-z][\w ]+?)(?: for\b.*)?$", low)
        amount = re.search(r"(?:half an hour|(?:\d+(?:\.\d+)?|[a-z-]+)[\s-]*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?)(?:\s+(?:and\s+)?(?:a half|\d+\s*(?:seconds?|minutes?|mins?)))?)", low)
        if amount and duration_seconds(amount[0]):
            return "set_timer", {"length": amount[0], "label": label[1] if label and not duration_seconds(label[1]) else ""}

    if m := re.match(r"remember (?:that\s+)?(.{4,})", t, I):
        return "remember", {"fact": m[1]}
    if re.fullmatch(r"undo(?: that| it| the last (?:one|move|thing))?", low):
        return "undo_files", {}
    if m := re.fullmatch(r"(?:tidy|organi[sz]e|clean|sort)(?: up| out)?\s+(?:my\s+|the\s+)?(.+?)(?:\s+folder)?(?: up)?", low):
        return ("organize_folder", {"folder": m[1]}) if _is_root(m[1], guard) else None
    if m := re.fullmatch(r"(?:what(?:'s| is) in|list|show(?: me)?)\s+(?:my\s+|the\s+)?(.+?)(?:\s+folder)?", low):
        if _is_root(m[1], guard):
            return "list_folder", {"folder": m[1]}
    if m := re.fullmatch(r"(?:find|locate)\s+(?:my\s+|the\s+|a\s+)?(?:files?\s+(?:called|named)\s+)?([\w .-]{2,60}?)(?:\s+files?)?", t, I):
        if len(m[1].split()) <= 4 and not re.search(r"\b(?:in|on|about|for|out|me|from|way|who|what|how)\b", m[1], I):  # "find my page in Notion" is not a file
            return "find_files", {"name": m[1]}
    if re.fullmatch(r"(?:(?:laptop|system|computer|battery) (?:status|health|level|percentage)|(?:how's|how is) (?:my|the) (?:laptop|computer|system|battery)(?: doing)?|(?:what's|what is) (?:my|the) battery(?: at| level| percentage)?|battery|how much battery(?: is left| do i have)?(?: left)?)", low):
        return "laptop_status", {}
    if re.fullmatch(r"lock(?: my| the)?(?: laptop| screen| computer| pc| it)?", low):
        return "lock_screen", {}
    if m := re.fullmatch(r"(?:turn )?(?:the |my )?(?:volume|sound|it) (up|down)|turn (up|down) the (?:volume|sound)|(louder|quieter|mute|unmute)(?: it| the (?:volume|sound))?", low):
        word = next(g for g in m.groups() if g)
        return "volume", {"action": {"louder": "up", "quieter": "down", "unmute": "mute"}.get(word, word)}
    if m := re.fullmatch(r"(?:google|search (?:on )?google for|(?:show|open)(?: me)? (?:a )?(?:web|google) search (?:for|on|about))\s+(.+)", t, I):
        return "search_web", {"query": re.sub(r"^(?:for|(?:the )?(?:web|internet|google) for)\s+", "", m[1], flags=I)}
    if m := re.fullmatch(r"(?:close|quit|exit)\s+(?:the\s+)?(.+?)(?:\s+app)?", t, I):
        return "close_app", {"name": m[1]}
    if m := re.fullmatch(r"(?:open|launch|start|run)\s+(?:up\s+)?(?:my\s+|the\s+)?(.+)", t, I):
        return _open(m[1], guard)
    return None


ONE_AT_A_TIME = {"push_project", "weather", "connect_app", "do_steps", "check_mail"}
OPEN_AND_PLAY = re.compile(r"(?:open|go to|start)\s+(?:up\s+)?(youtube|you tube|spotify)(?:\s+app)?\s*(?:,\s*)?(?:(?:and|then|to)\s+)*(?:play|put on|(?:search|look)(?: for)?)\s+(?:me\s+)?(?:some\s+)?(.+?)(?:\s+(?:on|in) (?:it|there|youtube|spotify))?", I)
_MAILS = r"(?:e-?\s?mails?|mails?|(?:g-?mail |mail ?|email )?inbox|g-?mail)"
MAIL_FROM = re.compile(rf"(?:read|check|summari[sz]e|sum up|show|tell me about|what(?:'s| is| was| does| did)?)\s+(?:me\s+)?(?:in\s+)?(?:the\s+|my\s+|any\s+)?(?:last\s+|latest\s+|new\s+|recent\s+)?{_MAILS}\s+(?:from|by)\s+(?!(?:today|yesterday|this|last)\b)(.+?)(?:\s+(?:say|says|about))?", I)
MAIL = re.compile(rf"(?:(?:read(?: out)?|check|show|summari[sz]e|sum up|go through|look at|look through|tell me about)\s+(?:me\s+)?(?:(?:all|everything|anything new)\s+)?(?:(?:of|in|from)\s+)?|(?:what(?:'s| is)(?: new)? in|any(?:thing)?(?: new)?(?: in)?|do i have(?: any| a)?|have i got(?: any)?|(?:are|is) there(?: any| a)?)\s+)"
                  rf"(?:(?:my|the|all|today'?s|this week'?s)\s+)*(?:(?:new|unread|latest|recent|important)\s+)*{_MAILS}(?:\s+(?:for me|from today|today|(?:from |of )?this week|now|please))*(?:,?\s+and\s+(?:summari[sz]e|sum up|brief|tell|give me)\b.*)?", I)
WITH_CLAUDE = re.compile(r"^open\s+(.+?)\s+(?:in|with|using)\s+(?:claude|clod|claud|cloud)(?: code| app)?(?:\s+and\s+(?:(?:ask|tell) (?:it|him|her|claude) to\s+)?(.+))?$", I)
_SITE = re.compile(r"(?:https?://)?[\w-]+(?:\.[\w-]+)*\.(?:com|in|org|net|io|dev|ai|co|edu|gov|app)(?:/\S*)?", I)
_BROWSER = re.compile(r"(?:google )?chrome|(?:microsoft )?edge|firefox|brave|safari|(?:my |the )?browser", I)
_KEYS = {"scroll down": "scroll down", "scroll up": "scroll up", "go back": "go back", "new tab": "new tab", "open a new tab": "new tab", "open new tab": "new tab",
         "close tab": "close tab", "close this tab": "close tab", "close the tab": "close tab", "reopen tab": "reopen tab", "reopen the tab": "reopen tab", "next tab": "next tab",
         "previous tab": "previous tab", "refresh": "refresh", "refresh the page": "refresh", "reload": "refresh", "save": "save", "save it": "save", "save this": "save", "copy": "copy",
         "copy that": "copy", "copy this": "copy", "paste": "paste", "paste it": "paste", "select all": "select all", "switch window": "switch window", "switch windows": "switch window"}


def _agent(t: str, low: str, guard: PathGuard) -> tuple[str, dict] | None:
    """Projects, apps, music, weather and the window in front."""
    if low in _KEYS:
        return "shortcut", {"action": _KEYS[low]}
    if m := WITH_CLAUDE.match(t):
        return "open_with", {"app": "Claude", "item": _item(m[1]), **({"request": m[2]} if m[2] else {})}
    if m := re.match(r"open\s+(.+)\s+(?:in|with|using|on)\s+(?:the\s+|my\s+)?(.+)$", t, I):
        what, app = m[1], m[2]
        if _BROWSER.fullmatch(app) and (what.lower() in SITES or _SITE.fullmatch(what)):
            return "open_website", {"address": what}
        try:
            system.find_app(app)
            inside = re.match(r"(.+?)\s+(?:in|from|of)\s+(?:the\s+|my\s+)?(.+)$", what, I)
            return "open_with", {"app": app, "item": _item(inside[1]), "project": inside[2]} if inside else {"app": app, "item": _item(what)}
        except (Refused, OSError, ValueError):
            return None
    if m := re.fullmatch(r"(?:(?:please\s+)?(?:commit and |save and )?push)(?:\s+(?:all\s+)?(?:my\s+|the\s+)?(?:changes(?: (?:in|of|for))?\s*)?(.*?))?(?:\s+(?:repo(?:sitory)?|project|code|changes))?(?:\s+(?:to|on)\s+(?:git\s?hub|get\s?hub|git|the server|origin))?(?:\s+with (?:the )?(?:commit )?message\s+(.+))?", t, I):
        return "push_project", {"project": _which(m[1]), **({"message": m[2]} if m[2] else {})}
    if m := re.fullmatch(r"(?:git )?pull(?:\s+(?:the )?(?:latest|newest)(?: version| changes)?(?: (?:of|for|from))?)?(?:\s+(?:my\s+|the\s+)?(.*?))?(?:\s+(?:repo(?:sitory)?|project))?(?:\s+from\s+git\s?hub)?", t, I):
        return "pull_project", {"project": _which(m[1])}
    if m := re.fullmatch(r"(?:git status|(?:what(?:'s| is) the )?(?:git )?status (?:of|for|on) (?:my |the )?(.+?)(?: repo(?:sitory)?| project)?)", low):
        return "project_status", {"project": _which(m[1])}
    if re.fullmatch(r"(?:what are|list|show(?: me)?)(?: all)? my (?:projects|repos|repositories)", low):
        return "list_projects", {}
    if m := re.fullmatch(r"(?:what(?:'s| is)|how(?:'s| is)|check|tell me)?\s*(?:the )?(?:weather|temperature|forecast)(?: like)?(?: (?:in|at|for) (?!the\b)([a-z .]+?))?(?: (now|right now|today|tomorrow|(?:on |this )?(?:mon|tues|wednes|thurs|fri|satur|sun)day))?(?: like)?", low):
        return "weather", {k: v for k, v in (("place", (m[1] or "").title()), ("day", re.sub(r"^(?:on|this|right) ", "", m[2] or ""))) if v}
    if m := re.fullmatch(r"(?:will|is) it (?:going to |gonna )?(?:rain|be (?:hot|cold|sunny))(?:ing)?(?: (today|tomorrow|(?:on )?(?:mon|tues|wednes|thurs|fri|satur|sun)day))?", low):
        return "weather", {"day": (m[1] or "today").removeprefix("on ")}
    if m := re.fullmatch(r"(?:(play|resume|continue|unpause|pause)(?: (?:the )?(?:music|song|video|it|that))?|(?:play |go to )?(?:the )?(next|previous|last)(?: (?:song|track|one|video))?|(skip)(?: (?:this|it|the song|this song|song|track))?)", low):
        return "media", {"action": "next" if m[2] == "next" or m[3] else "previous" if m[2] else "play"}
    if m := re.fullmatch(r"play\s+(?:me\s+)?(?:some\s+)?(.+?)(?:\s+(?:on|in|from)\s+(youtube|spotify|you tube))?", t, I):
        return "play", {"what": m[1], "where": "spotify" if (m[2] or "").lower() == "spotify" else "youtube"}
    if m := re.match(r"(?:type|type out|write down here|dictate)\s*[:,]?\s+(.+)$", t, I):
        return "type_for_me", {"text": m[1]}
    if re.fullmatch(r"(?:take|grab|capture)(?: a| me a)? (?:screen ?shot|picture of (?:the|my) screen)", low):
        return "take_screenshot", {}
    if re.fullmatch(r"(?:read|what is|what's)(?: me)? (?:what i(?: have|'ve)?(?: just)? copied|(?:on )?(?:my|the) clipboard)", low):
        return "read_clipboard", {}
    if re.fullmatch(r"what (?:apps )?can you connect(?: to)?|(?:what|which) (?:apps )?are (?:you )?connected(?: to)?|what are you connected to", low):
        return "list_connections", {}
    if m := re.fullmatch(r"connect(?: to| with)?\s+(?:my\s+)?(.+?)(?: app| account)?", t, I):
        return "connect_app", {"app": m[1]}
    if m := re.fullmatch(r"disconnect(?: from)?\s+(?:my\s+)?(.+?)(?: app)?", t, I):
        return "disconnect_app", {"app": m[1]}
    return None


def _item(what: str) -> str:
    return re.sub(r"^(?:my|the)\s+", "", what, flags=I)


def _which(name: str | None) -> str:
    name = re.sub(r"\s*\b(?:again|now|please|once more)$", "", (name or "").strip(), flags=I)
    return "" if name.lower() in ("", "it", "this", "that", "this one", "code", "changes", "my code", "repo", "project") else name


# Things about FRIDAY herself, handled without a tool.
CONTROLS = [(name, re.compile(p, I)) for name, p in {
    "repeat": r"(?:say (?:that|it) again|repeat(?: that| it)?|what did you say|come again|pardon|sorry what)",
    "faster": r"(?:speak|talk|go)(?: a (?:bit|little))? (?:faster|quicker)|(?:faster|speed up)",
    "slower": r"(?:speak|talk|go)(?: a (?:bit|little))? slower|(?:slower|slow down)",
    "name": r"(?:call me|my name is) ([a-z][\w' .-]{1,30})",
    "city": r"(?:i live in|my city is|i'm in|i am in|i'm from) ([a-z][\w .-]{2,40})",
    "go_offline": r"(?:go|work|stay|switch to)(?: to)? offline(?: mode)?",
    "go_online": r"(?:go|work|get back|switch to|come back)(?: to)? online(?: mode)?",
    "learn_voice": r"(?:learn|remember|train|register|enroll?)(?: to recogni[sz]e)? my voice(?: again)?",
    "forget_voice": r"(?:forget|delete|remove) my voice",
    "voice": r"(?:use|switch to|change to|try)(?: the)?(?: voice(?: of)?)? (jenny|emma|heart)(?:'s voice)?",
    "learned": r"(?:what have you learned|show (?:me )?what you(?:'ve| have) learned)(?: about me)?",
    "permissions": r"(?:what (?:are you|have i) allowed(?: you)?(?: to do)?|show (?:me )?(?:my |the )?permissions)",
    "reset_permissions": r"(?:reset|remove|clear|forget|take back)(?: all)?(?: my| the| your)? permissions|(?:always )?ask me (?:for|before) everything(?: again)?",
    "snooze": r"snooze(?: (?:it|that|this))?(?: for)?(?: (.+))?|remind me (?:again )?(?:later|in (?:a bit|a while))",
    "new_topic": r"(?:new (?:topic|conversation|chat)|start over|forget (?:this|the) conversation)",
    "check": r"(?:check yourself|check your ?self|(?:run|do) (?:a |your )?(?:self[- ]?)?(?:check|test|check-?up|diagnostics?)|test yourself|what(?:'s| is) wrong(?: with you)?|are you (?:okay|ok|working properly))",
    "window": r"(?:show yourself|(?:show|open) (?:me )?(?:your|the) (?:window|interface|face)|open yourself|appear)",
    "help": r"(?:help|what can you do(?: for me)?)",
    "activity": r"show (?:me )?(?:the |your )?(?:activity|activity log|history)",
    "quit": r"(?:quit|shut (?:yourself )?down|turn (?:yourself )?off|exit) ?(?:friday|yourself)?",
}.items()]
ALWAYS = re.compile(r"\b(?:always|every time|(?:don'?t|do not|never) (?:ask|check)(?: me)?(?: again| next time| any ?more| every time|(?=\W*$))|no need to (?:ask|check)"
                    r"|you (?:needn'?t|need not|don'?t (?:need|have) to) (?:ask|check))\b", I)
STOP = hindi.Either(r"^\W*(?:(?:hey |ok(?:ay)? )?friday\W+)?(?:stop(?: it| that| talking| there)?|cancel(?: that| it)?|be quiet|quiet|shush|shut up|enough|never ?mind)(?:\W+friday)?\W*$", hindi.STOP)
NUMBERS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
NUMBERS |= {w: (i + 2) * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())} | {"oh": 0, "to": 2, "too": 2, "for": 4, "ate": 8, "won": 1, "tree": 3}


def control(text: str) -> tuple[str, str] | None:
    said = re.sub(r"^friday\W+", "", clean(text), flags=I)
    said = hindi.english(said) or said
    for name, pattern in CONTROLS:
        if m := pattern.fullmatch(said):
            return name, next((g for g in m.groups() if g), "") if m.groups() else ""
    return None


def says_always(text: str) -> bool:
    """Do they mean "don't ask me about this again"? "No, don't ask again" and "always ask me" are not that."""
    rest, found = ALWAYS.subn(" ", text)
    rest, again = re.subn(hindi.ALWAYS, " ", hindi.loose(rest))
    return found + again > 0 and not re.search(r"\b(?:puch\w*|mat|nahin|no|nope|nah|nahi|not|never|don'?t|do not|cancel|stop|skip|leave it|ask|check|unless|until|except)\b", rest, I)


def says_number(text: str, number: int) -> bool:
    """Did they read out this two-digit number? Accepts "47", "forty seven", "forty-seven" and "four seven"."""
    words = re.findall(r"\d+|[a-z]+", text.lower())
    values = [int(w) if w.isdigit() else NUMBERS[w] for w in words if w.isdigit() or w in NUMBERS]
    heard = set(values)
    for a, b in zip(values, values[1:]):
        heard.add(a + b if a >= 20 and a % 10 == 0 and b < 10 else a * 10 + b if a < 10 and b < 10 else -1)
    if len(values) >= 2 and number in heard and number in values and len(values) > 2:
        return False  # several numbers: not a clear answer
    return number in heard


def is_complete(text: str, guard: PathGuard) -> bool:
    """A sentence that needs nothing more, so she can act without waiting to see if you go on."""
    if any(p.match(text) for p in (YES, NO, STOP, WAKE_UP, CALLED, SLEEP, WRONG)) or control(text) or re.fullmatch(r"\W*confirm\W+\w+(?:\W+\w+)?\W*", text, I):
        return True
    found = match(text, guard)
    return found is not None and not (isinstance(found, tuple) and found[0] in ("type_for_me", "remember", "add_task", "play", "search_web", "find_files"))


def _is_root(name: str, guard: PathGuard) -> bool:
    return any(r.name.lower() == name.lower() for r in guard.roots)


def _task(text: str) -> tuple[str, dict] | None:
    repeat = ""
    for pattern, value, swap in ((r"\bevery ?day\b|\bdaily\b", "daily", ""), (r"\b(?:every|on) weekdays?\b", "weekdays", ""),
                                 (r"\bevery (?=(?:mon|tues|wednes|thurs|fri|satur|sun)day\b)", "weekly", "on "),
                                 (r"\bevery week\b|\bweekly\b", "weekly", ""), (r"\bevery month\b|\bmonthly\b", "monthly", "")):
        if re.search(pattern, text, I):
            text, repeat = re.sub(pattern, swap, text, flags=I), value
            break
    title, when = extract_when(text)
    title = re.sub(r"^(?:to|about|that|for)\s+", "", title, flags=I).strip(" ,.")
    title = re.sub(r"\s+(?:to|about)$", "", title, flags=I)
    if not title:
        return None
    args = {"title": title}
    if when:
        args["due"] = when.strftime("%Y-%m-%d %H:%M")
    if repeat:
        args["repeat"] = repeat
    return "add_task", args


def _open(what: str, guard: PathGuard) -> tuple[str, dict] | None:
    name = re.sub(r"\s+(?:app|folder|website|site)$", "", what, flags=I)
    if _is_root(name, guard):
        return "open_file", {"file": name}
    if what.lower().endswith((" website", " site")) or re.fullmatch(r"(?:https?://)?[\w-]+(?:\.[\w-]+)*\.(?:com|in|org|net|io|dev|ai|co|edu|gov|app)(?:/\S*)?", name, I):
        return "open_website", {"address": name}
    try:
        system.find_app(name)
        return "open_app", {"name": name}
    except (Refused, OSError, ValueError):
        pass
    if name.lower() in SITES:
        return "open_website", {"address": name}
    if re.search(r"\.\w{2,5}$", name):
        return "open_file", {"file": name}
    return None


def steps(text: str) -> list[str]:
    """"open Chrome and set a timer for 5 minutes" as separate steps."""
    return [p.strip(" ,.") for p in re.split(r"\s*(?:,|;|\band then\b|\bthen\b|\band\b)\s*(?:also\s+)?(?=(?:open|set|start|add|remind|turn|volume|lock|close|search|show|find|tidy|organi[sz]e|brief|mute|play|pause|launch|take|pull)\b)", text, flags=I) if p.strip(" ,.")]
