"""Everyday commands, understood without the language model: instant, and they
work even when Ollama is not running. Anything unclear returns None and goes to the model."""
from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Callable

from . import hindi, system
from .dates import duration_seconds, extract_when
from .policy import PathGuard, Refused
from .tools import SITES
from .wishes import understand

I = re.IGNORECASE
_CALL = r"(?:hey|hi|hello|ok|okay|hay|wake\W*up)"
WAKE = re.compile(rf"^\W*(?:{_CALL}\W+)?friday\s*[,.!?:-]+\s*|^\W*{_CALL}\W+friday\b\W*", I)
WAKE_UP = re.compile(r"^\W*(?:(?:hey|hello|hi)\W+)?(?:friday\W+wake\W*up|wake\W*up(?:\W+friday)?)\W*$", I)
CALLED = re.compile(rf"^\W*(?:{_CALL}\W+)?friday\W*$|^\W*(?:hey|hi|hello)(?:\W+there)?\W*$", I)
YES = hindi.Either(r"^\W*(?:(?:yes|yeah|yep|yup|ya|haan?|sure|ok|okay|alright|please|go ahead|do it|go for it|approved?|confirm(?:ed)?|you can|friday|that's fine|of course)\W*)+(?:(?:and|then|now|it|that|do|please|friday|go ahead|for me|for us|you can|why not|register (?:me|us|it))\W*)*$", hindi.YES)
NO = hindi.Either(r"^\W*(?:no|nope|nah|nahi|don'?t|do not|cancel|stop|leave it|not now|never ?mind|skip)\b.{0,30}$", hindi.NO)
MEANT = re.compile(r"^\W*(?:no\W+|nope\W+|wrong\W+)?(?:i meant|i mean|i wanted you to)\s+(?:to\s+)?(.+)$", I)
# While she waits for your OK to an email, these change it. "No, don't send it" is still a no.
CHANGE = hindi.Either(r"^\W*(?:(?:no|nope|wait|hold on|actually|but|and|also|ok|okay|yes|please)\W+)*(?:can you\s+)?(?:(?:change|make|add|remove|put|write|rewrite|rephrase|mention|replace|shorten|translate|use|include|correct|instead)\b|say (?!yes|no\b)|tell (?:him|her|them)\b|take out|leave out|don'?t (?:say|write|mention|call)|send it to\b|it should|the (?:subject|name|date|time|address) (?:is|should)|(?:start|end|sign) (?:it )?with)\s*\S.*$",
                      r"(?:(?:nahi|nahin|ruko|aur|usmen|usme|ismen|isme|isko|ise|use)\W+)*.*\b(?:badal|badl|likh|jod|hata|chhota|chota|lamba|add kar|change kar)(?:\w*)(?:\s+(?:do|de|dena|dijiye|kar\s*(?:do|de|o|na)|karo|na|bhi|ki\b.*))*")
AGAIN = re.compile(r"\b(?:(?:read|say|repeat|tell me|hear)\b.{0,20}\b(?:again|once more)|repeat (?:it|that)|(?:phir|fir)\s+se\s+(?:padh|sun|bol|bata)\w*|dobara\s+(?:padh|sun|bol|bata)\w*)\b", I)
WRONG = hindi.Either(r"^\W*(?:(?:no|nope|hey|oh|wait|stop|but|friday)\W+)*(?:(?:that|this|it|you)(?:'?s|'?re|\s+is|\s+are|\s+was)?(?:\s+(?:got|heard)\s+(?:it|that|me))?\s+)?(?:(?:all|completely|totally|still|going)\s+)?(?:wrong|incorrect|mistaken|not (?:what i (?:meant|wanted|said|asked(?: for)?)|right|correct))(?:\W+friday)?\W*$",
                     r"(?:(?:nahi|nahin|are|arre|yah|yeh|ye|voh|woh|wo|friday)\W+)*(?:bilkul\W+)?galat(?:\W+(?:hai|he|tha|bol|suna|samjha|samjhi|rahi|ho|friday))*")
# Said while she is talking. The first only asks for silence, and the second is just listening along.
WAIT = re.compile(r"^\W*(?:(?:hey|friday|no|please|wait|hold on|hang on|listen|pause|one (?:second|minute|moment|sec)|just a (?:second|minute|moment)|ek minute|ek second|suno)\W*)*(?:wait|hold on|hang on|listen(?: to me)?|pause|one (?:second|minute|moment|sec)|just a (?:second|minute|moment)|ek minute|ek second|suno)\W*(?:friday\W*)?$", I)
MHM = re.compile(r"^\W*(?:(?:ok(?:ay)?|yes|yeah|yep|hm+|mm+|mhm|uh[- ]?huh|ah|oh|right|good|nice|great|cool|wow|i see|got it|sure|haa?n?|ach?ch?ha|the?ek hai|thik hai)\W*)+$", I)
TEACH = re.compile(r"^(?:when(?:ever)?|if) i say\s+[\"“']?(.+?)[\"”']?\s*(?:,|\bthen\b|\byou should\b|:)\s*(?:then\s+|you should\s+|please\s+)?(.+)$", I)
NUDGE = re.compile(r"^\W*(?:(?:hey|hello|hi|ok(?:ay)?|so|well|and)\W+)*(?:friday\W*)?(?:(?:are )?you (?:still )?there|still there|are you (?:listening|awake|alive|working|done|ready)|can you hear me|did you (?:hear|get) (?:me|that)|do you hear me|hello|hey|hi|what happened|any update|hurry(?: up)?|come on|say something|"
                   r"(?:why (?:are|aren'?t|don'?t) you .{0,30}(?:answer|respond|reply|speak|talk|quiet|silent)\w*(?: me)?)|wake up|i'?m waiting|friday|what'?s taking so long|answer me|(?:please )?respond)?(?:\W+(?:friday|please|now))*\W*$", I)
HEARS = re.compile(r"^\W*(?:(?:hey|hello|hi|ok(?:ay)?|friday)\W+)*(?:can you hear me|do you hear me|did you hear me|are you (?:there|listening|awake|working)|you there)(?:\W+(?:friday|now))*\W*$", I)
ASKS = re.compile(r"^(?:what|when|where|who|why|how|which|is|are|can|could|do|does|did|will|would|should|tell|show|open|play|find|search|make|create|write|send|push|pull|set|add|remind|explain|give|help|start|close|check|connect|turn)\b", I)
SLEEP = hindi.Either(r"^\W*(?:(?:you can )?(?:go (?:back )?to )?sleep(?: now)?|good ?night|that'?s all(?: for now)?|that will be all)(?:\W+friday)?\W*$", hindi.SLEEP)
# Goodbye, in all the ways it is said and written down: "by Friday" and "buy buy Friday" are how "bye Friday" is often heard, and बाय फ्राइडे is the same in Hindi.
_NAME = r"(?:friday(?: ?s)?|fry ?days?|fri day|(?:ph|f|p)ra[aeiy]+(?:d(?:e[yd]?)?|ze))"
_CLEAR = r"(?:(?:good|gud) ?bye?|good ?baa?y|(?:bye ?)+|baa[yei]e?|alvidaa?|taa?taa?|ta ta)"
_VAGUE = r"(?:by|buy|bi|bai|bay|bae|baby)"
_OFF = r"(?:shut ?(?:yourself )?(?:down|off)|(?:turn|switch|power) (?:yourself )?(?:off|down)|close(?: down)?|quit|exit|go offline|(?:apne aap ko |khud ko )?bandh? ?(?:ho ?|kar ?(?:lo|do)? ?)(?:jaa?o?|jaaiye)?)"
_BEFORE = (rf"(?:(?:ok|okay|alright|all right|right|well|so|now|and|oh|hey|hi|hello|thanks|thank you|so much|very much|that s all|that is all|good ?night|please|i said|you can|can you|could you"
           rf"|see you|later|tomorrow|soon|(?:th?ii?k|th?eek) ?(?:hai|he|h|e)|t k|achchhaa?|achh?aa?|chalo|{_NAME}) )*")
_AFTER = (rf"(?: (?:{_NAME}|{_CLEAR}|{_VAGUE}|{_OFF}|yourself|now|then|for|today|tonight|see you|later|soon|tomorrow|again|good ?night|take care|have a (?:good|nice|great) (?:day|night|evening|one)"
          rf"|thanks|thank you|so much|very much|please|dear|my))*")
_BYE = re.compile(rf"{_BEFORE}(?P<said>{_CLEAR}|{_VAGUE}|{_OFF}){_AFTER}")


_DOWN = re.compile(r"\b(?:shut ?(?:yourself )?(?:down|off)|(?:turn|switch|power) (?:yourself )?(?:off|down)|quit|exit|bandh? ?(?:ho|kar)|completely|fully)\b")


def completely(text: str) -> bool:
    """After "bye" a small ear still waits for her name. After "shut down" nothing does, not even the microphone."""
    return bool(_DOWN.search(" ".join(re.findall(r"[a-z]+", hindi.roman(text).lower()))))


HELLO_OR_BYE = "Was that hello, or goodbye?"


def goodbye(text: str, asleep: bool = False) -> str:
    """"sure" when you say goodbye to her or tell her to shut down, "maybe" for a lone "by Friday", which can also be
    an answer, and "" for anything else. asleep: then it needs her name."""
    said = " ".join(re.findall(r"[a-z]+", hindi.roman(text).lower()))
    m = _BYE.fullmatch(said)
    if not m:
        return ""
    named, clear = re.search(rf"\b{_NAME}\b", said), re.search(rf"\b{_CLEAR}\b", said)
    if asleep and not named:
        return ""
    if clear or len(re.findall(rf"\b{_VAGUE}\b", said)) > 1:
        return "sure"
    if re.search(rf"\b{_OFF}\b", said):
        return "sure" if named or re.search(r"\byourself\b|\bband|^(?:(?:ok|okay|please|now) )*(?:shut ?down|quit|exit)$", said) else ""
    return "maybe" if named else ""


POLITE = re.compile(r"^(?:please|can you|could you|would you|will you|i want you to|i need you to)\s+", I)
FILLER = re.compile(r"^(?:actually|so|well|um+|uh+|oh|okay|ok|alright|all right|now|also|and|then|hey)\b[,.\s]+(?=\S)", I)
SECOND = re.compile(r"\b(?:and|then)\s+(?:then\s+)?(?:also\s+)?(?:open|add|remind|set|start|delete|close|move|find|read|tell|search|play|make|create|lock|mark|push|pull|pause|take|connect|turn|check|archive|bin|trash|reply)\b", I)


def clean(text: str) -> str:
    text = WAKE.sub("", text.strip(), count=1).strip()
    while (shorter := POLITE.sub("", FILLER.sub("", text, count=1), count=1)) != text:
        text = shorter
    return re.sub(r"[\s,]*(?:please)?[\s.!?।]*$", "", text, flags=I)


# What people say to anyone. Answered at once, and without spending a question of the free plan on it.
SMALL_TALK = [(re.compile(p, I), a) for p, a in (
    (r"(?:(?:hi|hello|hey|so)\W+)*how (?:are you|are you doing|have you been|is it going|do you feel)(?: doing)?(?: (?:today|now|this (?:morning|evening)))?(?:\W+friday)?", ("I'm doing well, thanks. How about you?", "In a good mood, actually. And you?", "Never better. How are you?", "Better now that you're here. How's your day going?")),
    (r"(?:ok(?:ay)?\W+|great\W+|good\W+)?(?:thanks?(?: you)?(?: so much| very much| a lot)?|thank u|well done|good (?:job|girl|work)|nice work)(?:\W+friday)?", ("Any time.", "You're welcome.", "My pleasure.", "Happy to.", "That's what I'm here for.")),
    (r"(?:who are you|what(?:'s| is) your name|introduce yourself|tell me about yourself)(?:\W+friday)?", ("I'm Friday, your assistant. I live on this laptop, and I do things on it when you ask.",)),
    (r"(?:(?:i think|wow|haha)\W+)?you(?:'re| are) (?:(?:so|really|very|just|simply) )?(?:amazing|awesome|great|the best|brilliant|smart|clever|funny|cool|cute|wonderful)(?:\W+friday)?", ("Stop it, you'll make me blush!", "That just made my day!", "Flattery works on me, you know. I'm glad you think so.")),
    (r"i(?:'m| am) (?:fine|good|okay|doing (?:well|good|fine)|great)(?:\W+(?:thanks|thank you|friday|too))*", ("Good to hear. What's next?", "Glad to hear it.")),
)]
_HUB = r"(?:git|get)\s?hub"
_REPOS = rf"(?:(?:my |the )?{_HUB}(?: account| repos| repositories| projects)?|(?:all )?(?:of )?my (?:{_HUB} )?(?:repos|repositories)(?: (?:on|in) {_HUB})?)"
_REPO = rf"(?:my |the )?(?P<name>.+?)(?: repo| repository)(?: (?:on|in|from) {_HUB})?|(?:my |the )?(?P<name2>.+?) (?:on|in|from) {_HUB}"
_ON_HUB = [(what, re.compile(p, I)) for what, p in (
    ("list", rf"(?:(?:what are|which are|list|show(?: me)?|tell me|see|find|read out|how many)(?: all)?(?: of)? )?(?:my |are my )?(?:{_HUB} )?(?:repos|repositories)(?: (?:do )?i have)?(?: (?:on|in|from) (?:my )?{_HUB})?"),
    ("page", rf"open (?:up )?(?:(?:all )?my (?:{_HUB} )?(?:repos|repositories|{_HUB})(?: (?:page|profile|account))?(?: (?:on|in) {_HUB})?)"),
    ("search", rf"(?:search|look|check)(?: (?:in|through))? {_REPOS} for (?P<words>.+)|(?:search|look|find|search for|look for) (?!my repo)(?P<words2>.+?) (?:in|on|across|through|inside) {_REPOS}"),
    ("part", rf"(?:open|show(?: me)?) (?:up )?(?:the )?(?P<part>issues|pull requests|actions|commits|branches|settings) (?:of|in|on|for|from) (?:{_REPO})"),
    ("check", rf"(?:check(?: on)?|look after|look at|watch|keep an eye on|how(?:'s| is| are)|status of|what(?:'s| is) (?:new|happening|going on) (?:on|in|with)|(?:is there )?any(?:thing)? ?(?:new|wrong|news)? (?:on|in|with|from)) {_REPOS}(?: doing| going)?"),
    ("check", rf"(?:check(?: on)?|look after|how(?:'s| is)|what(?:'s| is) (?:new|happening|going on) (?:on|in|with)|any(?: new)? (?:issues|pull requests|failed builds)(?: or \w+(?: \w+)?)? (?:on|in|with|for)) (?:{_REPO})(?: doing| going)?"),
    ("open", rf"(?:open|show(?: me)?|go to) (?:up )?(?:{_REPO})"),
    ("open", r"(?:open|go to) (?:up )?(?:my |the )?(?:repo|repository) (?:called |named )?(?P<name>.+)"),
)]


def _github(t: str) -> tuple[str, dict] | None:
    """Your repositories, by code alone: that is instant and spares the online brain."""
    for what, pattern in _ON_HUB:
        if not (m := pattern.fullmatch(t)):
            continue
        got = {k.rstrip("2"): v for k, v in m.groupdict().items() if v}
        if len(got.get("name", "").split()) > 6 or re.search(r"\b(?:and|then)\b", got.get("name", ""), I):
            return None
        name = {} if got.get("name", "").lower() in ("", "my", "the") else {"name": got["name"]}
        if what in ("open", "part", "check") and "name" in got and re.search(r"\b(?:issues?|pull requests?|commits?|push|pull)\b", got["name"], I):
            return None
        return {"list": ("github_repos", {}), "page": ("open_repo", {}), "search": ("search_repos", {"words": got.get("words", "")}), "check": ("check_repos", name),
                "open": ("open_repo", name), "part": ("open_repo", {**name, "part": got.get("part", "code").lower()})}[what]
    return None


# While you type in her box, and when you would rather type than spell.
READY = re.compile(r"^\W*(?:(?:okay|ok|yes|yeah|i'?m|it'?s|that'?s|all|friday)\W+)*(?:done|finished|ready|save(?: it| them| that)?|that'?s (?:it|all)|submit(?: it)?)(?:\W+friday)?\W*$", I)
_DETAIL = r"(?:e-?\s?mails?(?: ids?| address(?:es)?)?|(?:phone |mobile |contact |whats ?app )?numbers?|address(?:es)?|names?|ids?|contacts?(?: details?| info(?:rmation)?)?|(?:personal )?(?:details?|info(?:rmation)?)|spellings?|answers?)"
_OWN = r"(?:(?:the|this|that|my|our|your|his|her|their|its|some|a|an|new|right|correct|personal|own|hackathon|team(?:'s)?|friends?'?s?) )*"
TYPE_IT = [re.compile(p, I) for p in (
    rf"(?:.{{0,40}}?\b(?:wrong|no|not right|not correct|it|address|name|number|details)\W+)?(?:(?:please|just|can|could|let|may) )*(?:me|i|i'll|i will|i'd rather|i would rather|i want to|i'd like to|i would like to|i'm going to|i can)(?: just| better| rather)? (?:type|write|enter)"
    rf"(?: (?:it|that|them|this|those|{_OWN}{_DETAIL}(?:(?:,| and|,? and) {_OWN}{_DETAIL})*))?(?: (?:in|out|down|here|myself|instead|for you|by hand|please))*",
    rf"(?:open|show(?: me)?|bring up|edit|change|update|correct|fix|fill in|add|enter|type)(?: up| in)? {_OWN}(?:contacts?(?: list| book| details?| form)?|address book|(?:personal |contact |own )?details|people|phone book|form for (?:names|details|addresses).*)",
    r"add (?:a |an |another |some |my )?(?:new )?(?:contacts?|friends?|person|people)(?:'?s? (?:e-?mail(?: id| address)?|(?:phone |mobile )?number|address|details|contact))?")]
TYPE_FOR = re.compile(r"(?:save|add|store|change|update|correct|fix|enter) (?!my\b|the\b)(.{2,40}?)'s (?:new |right |correct )?(?:e-?mail(?: id| address)?|(?:phone |mobile |contact |whats ?app )?number|contact(?: details)?|address|details|name)", I)


_TOPIC = r"(?:tech(?:nology|nologies)?|science|scientific|space|world|global|international|india(?:n)?|national)"
_NEWS = r"(?:news|headlines?|updates?)"
_TODAY = r"(?: (?:today|now|right now|these days|this (?:morning|evening|week)|for (?:today|me)|of (?:today|the day)|lately|please))*"
_GIVE = r"(?:(?:so|and) )?(?:what(?:'s| is| are|s)?|tell me|give me|read(?: me| out)?|show me|i want|let me hear|do you have|have you got|(?:is|are) there|catch me up on|update me (?:on|about|with)|how about|get me)"
NEWS = re.compile(rf"(?:{_GIVE} )?(?:(?:the|any|some|all|today'?s|latest|new|newest|big(?:gest)?|top|main|current|recent|important|a bit of|about) )*(?:{_TOPIC}(?: (?:and|or) {_TOPIC})* )?{_NEWS}{_TODAY}(?: (?:in|about|on|from|of|around|across) (?:the )?(?:(?:world|field) of )?{_TOPIC}(?: (?:and|or) {_TOPIC})*{_TODAY})?"
                  rf"|what(?:'s| is| are|s| has been| have been)? (?:happening|going on|new|the latest|the news|(?:the )?(?:big(?:gest)?|latest|new|main|recent) (?:changes?|things?|developments?|discover(?:y|ies)|breakthroughs?|inventions?)|changing|changed)(?: \w+ly)?{_TODAY} (?:in|around|across|with|through|on) (?:the )?(?:(?:world|field) of )?{_TOPIC}(?: (?:and|or) {_TOPIC})*{_TODAY}"
                  rf"|what(?:'s| is|s)? (?:in|on) the {_NEWS}{_TODAY}"
                  rf"|(?:catch me up|update me|bring me up to date)(?: (?:on|about|with|in) (?:the )?(?:world of )?{_TOPIC}(?: (?:and|or) {_TOPIC})*)?{_TODAY}", I)


def _news(m: re.Match) -> dict:
    # "the world of tech" is about tech
    said = re.findall(r"tech|scien|space|india|national|world|global", re.sub(r"(?:world|field) of", "", re.sub("international", "world", m[0].lower())))
    kinds = list(dict.fromkeys({"scien": "science", "national": "india", "global": "world"}.get(w, w) for w in said))
    return {"topic": kinds[0]} if len(kinds) == 1 else {}


_YOU = r"(?:you|yourself|friday|your ?self|your code)"
IMPROVE = re.compile(rf"(?:(?:so|and) )?(?:(?:what|which|anything|is there anything|are there any)(?: (?:things?|changes?|improvements?|updates?|features?|bugs?|all|else))*(?: that)? (?:should|can|could|do|must|shall|would) (?:i|we)(?: need to| have to| want to)? (?:improve|change|fix|add|upgrade|update|make|do)(?: (?:in|about|on|to|for|with|inside|better))* {_YOU}(?: better| next| now)?"
                     rf"|how (?:can|could|should|do) (?:i|we) (?:improve|upgrade|update|fix|make) {_YOU}(?: (?:better|smarter|faster|more (?:useful|helpful|like jarvis)|even|much|to be))*"
                     rf"|what (?:do you need|are you missing|is missing in you|would make you (?:better|smarter|faster)|can you improve|would you (?:change|improve)(?: (?:in|about))?)(?: (?:in|about) yourself| yourself)?(?: to (?:be|get|become) better)?"
                     rf"|how (?:can|could) you (?:improve|get better|become better)(?: yourself)?"
                     rf"|(?:do you have |have you got |give me |tell me |any |some |your |suggest |recommend |me )*(?:ideas?|suggestions?|improvements?|recommendations?|changes|updates)(?: (?:for|to|on|about|in|of|how))*(?: (?:improving|improve|making|make|changing|change|upgrading|upgrade|update|updating|i can make (?:in|to)))? {_YOU}(?: better)?"
                     rf"|(?:suggest|recommend) (?:me )?(?:some |any )?(?:improvements|changes|updates|upgrades)(?: (?:in|to|for) {_YOU})?"
                     rf"|what (?:went wrong|didn't work|mistakes (?:did you make|have you made))(?: (?:with you|lately|recently|this week|so far|today))*|what (?:have you|did you) learn(?:ed)? from your mistakes)", I)


def match(text: str, guard: PathGuard) -> tuple[str, dict] | str | None:
    """Return (tool, arguments), a ready answer, or None."""
    t = clean(text)
    low = t.lower().replace("’", "'")
    if not t:
        return "Yes?"
    if (same := hindi.english(t)) and same.lower() != low:  # "Chrome kholo"
        found = match(same, guard)
        return (found[0], {**found[1], "question": t}) if isinstance(found, tuple) and found[0] in ("check_mail", "look_at_screen") else found
    for pattern, answers in SMALL_TALK:
        if pattern.fullmatch(low):
            return answers[int(time.time()) % len(answers)]
    if m := OPEN_AND_PLAY.fullmatch(t):  # one thing, not two: the video opens YouTube by itself
        return "play", {"what": m[2], "where": "spotify" if m[1].lower() == "spotify" else "youtube"}
    if m := MAIL_FROM.fullmatch(t):
        return "check_mail", {"question": t, "who": m[1]}
    if MAIL.fullmatch(low):
        return "check_mail", {"question": t, "which": "today" if "today" in low else "week" if "week" in low else "unread"}
    if any(p.fullmatch(low) for p in TYPE_IT):
        return "type_details", {}
    if m := TYPE_FOR.fullmatch(t.replace("’", "'")):
        return "type_details", {"who": m[1]}
    if (m := NEWS.fullmatch(low)) and not re.fullmatch(r"(?:any|the|some|new|latest|is there|are there|do you have| )*updates?", low):
        return "world_news", _news(m)
    if IMPROVE.fullmatch(low):
        return "improve_me", {}
    if found := _hackathon(t):
        return found
    if found := _github(t):
        return found
    if m := RESEARCH.fullmatch(t):
        return "write_document", {"topic": m[1], "kind": "report"}
    if m := WRITE.fullmatch(t):
        return "write_document", {"topic": m[2], "kind": m[1].lower() if m[1].lower() in ("report", "essay", "article", "speech", "story", "notes") else "report"}
    if m := CALENDAR.fullmatch(low):
        return "read_calendar", {"when": "next" if m["next"] else re.sub(r"^(?:for|on) ", "", m["day"] or m["day2"] or m["day3"] or "") or "today"}
    if SAFE.fullmatch(low):
        return "security_check", {}
    if SCREEN.fullmatch(low):
        return "look_at_screen", {"question": t}
    if SECOND.search(low) and not re.match(r"(?:commit|save) and push\b", low):
        if TEACH.match(t) or low.startswith(("remind", "type ", "remember")) or WITH_CLAUDE.match(t):
            pass
        else:
            parts = steps(t)
            if 2 <= len(parts) <= 5 and all(isinstance(match(p, guard), tuple) and match(p, guard)[0] not in ONE_AT_A_TIME for p in parts):  # type: ignore[index]
                return "do_steps", {"steps": "\n".join(parts)}
            return None
    if (m := TIDY.fullmatch(t)) and (tidy := _tidy(m)):
        return "tidy_mail", tidy
    if found := _agent(t, low, guard):
        return found
    now = datetime.now()
    if re.fullmatch(r"(?:what(?:'s| is) the time(?: now)?|what time is it(?: now)?|time)", low):
        return f"It's {now.strftime('%I:%M %p').lstrip('0')}."
    if re.fullmatch(r"(?:what(?:'s| is) (?:the date|today's date|today)(?: today)?|what (?:day|date) is it(?: today)?)", low):
        return f"It's {now.strftime('%A')}, {now.day} {now.strftime('%B %Y')}."
    if re.fullmatch(r"(?:good (?:morning|afternoon|evening)|brief me|(?:give me )?(?:my |the )?(?:morning |daily )?briefing|(?:what's|what is|how's|how is) my day(?: look(?:ing|s)?(?: like)?)?)", low):
        return "briefing", {}
    if m := re.fullmatch(r"(?:what (?:do i have|have i got)(?: on)?|what(?:'s| is)(?: left)?(?: on)?|show(?: me)?|list|what are|read(?: me| out)?|tell me|check)?\s*(?:all )?(?:(?:of )?my |the )?(?:open |pending )?(?:tasks?|to[ -]?dos?|(?:(?:to[ -]?do|task) )?list|due|(?<=have )to do)(?: (?:for |due )?(today|this week|late|overdue))?", low):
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


_HACK = r"(?:hack(?:ers?)?[\s-]?a?[\s-]?thons?)"
_ASK = r"(?:(?:can|could|will) you(?: please)?|please|i want you to|now|go and)"
_US = r"(?:me|us|my team|our team|me and my (?:team|friends))"
_SITE_OF_HACKS = r"(un ?stop|hack ?(?:2|to|two) ?skills?|dev ?folio|hacker ?earth|hack ?india|re ?skilll?|where (?:you|u) elevate|know ?a ?fest|m ?l ?h)(?: ?(?:dot|\.) ?com)?"
HACKATHONS: list[tuple[re.Pattern, Callable[[re.Match], tuple[str, dict]]]] = [(re.compile(p, I), f) for p, f in (
    (rf"(?:(?:can you |please )?(?:find|search(?: for)?|look for|show|get|check(?: for)?|are there|any|what|which)(?: me| us)?(?: (?:some|any|the|all|new|best|good|open|upcoming|latest|hackathons? for))* {_HACK}(?: (?:are )?(?:there|open|coming up))?(?: for {_US})?(?: (?:happening |coming up )?(?:in|at|near|around) (.+?))?(?: for {_US})?(?: right now| now| please)?)",
     lambda m: ("find_hackathons", {"where": m[1]} if m[1] else {})),
    (rf"(?:(?:can you |please )?(?:find|search|look for|look up|show|browse|check|get)(?: me| us)? (?:(?:some|any|the|all|good|new|best) )*{_HACK} (?:on|from) (?:all|every|each)(?: of)?(?: the| them)?(?: \w+)?(?: platforms?| websites?| sites?)?"
     rf"|(?:search|browse|check|look (?:on|at|through)) (?:on )?(?:all|every)(?: of)?(?: the)? (?:\w+ )?(?:platforms?|websites?|sites?) for (?:\w+ )?{_HACK})", lambda m: ("find_hackathons", {})),
    (rf"open (?:the page of |the website of |up )?(?:the |that |this )?(first|second|third|fourth|fifth)?(?: one)? ?{_HACK}(?:'?s)?(?: page| website| site)?", lambda m: ("hackathon_window", {"what": m[1] or "it"})),
    (r"open (?:up )?(?:the )?(hack ?(?:br[ei]+v[ei]n|driven|raven))(?: website| site)?", lambda m: ("open_website", {"address": "hackbriven"})),
    (rf"(?:my|our|the) {_HACK} (cit(?:y|ies)|colleges?|places?) (?:is|are|should be) (?:now |only )?(.+)", lambda m: ("hackathon_rules", {"colleges" if m[1].lower().startswith("col") else "cities": m[2], "how": "only"})),
    (rf"add (.+?) to (?:my|our|the) {_HACK} (cit(?:y|ies)|colleges?|places?)", lambda m: ("hackathon_rules", {"colleges" if m[2].lower().startswith("col") else "cities": m[1], "how": "add"})),
    (rf"(?:my|our) (?:{_HACK} )?team(?:'s name)? is (?:called|named) (.+)", lambda m: ("hackathon_rules", {"team_name": m[1]})),
    (rf"(?:add|put|include) (.+?) (?:to|in|into|on) (?:my|our|the) (?:{_HACK} )?team", lambda m: ("hackathon_team", {"who": m[1], "action": "add"})),
    (rf"(?:add|type(?: in)?|enter|choose|set up|create|make) (?:(?:new|some|my|our|the|more|a) )*(?:{_HACK} )?(?:team ?(?:members?|mates?)?)(?:'?s? (?:names?|e-?mails?|address(?:es)?|details))?", lambda m: ("hackathon_team", {"who": "friends", "action": "add"})),
    (rf"(?:remove|take|drop|kick) (.+?) (?:from|off|out of) (?:my|our|the) (?:{_HACK} )?team", lambda m: ("hackathon_team", {"who": m[1], "action": "remove"})),
    (rf"(?:from now on )?(?:start |always )?(?:register|registering|sign|signing) {_US}(?: up)? for (?:the |all |good |best |every )*{_HACK} (?:by yourself|yourself|automatically|on your own|without asking(?: me)?)(?: from now on)?", lambda m: ("hackathon_autopilot", {"switch": "on"})),
    (rf"(?:stop|don't|do not) (?:registering|register|signing|sign|looking|look|searching|search)(?: {_US})?(?: up)?(?: for)?(?: any| the)?(?: {_HACK})(?: by yourself| yourself| automatically)?", lambda m: ("hackathon_autopilot", {"switch": "off"})),
    (rf"(?:forget|clear|delete|reset) (?:all )?(?:my|our|the) {_HACK} (?:rules|conditions)", lambda m: ("hackathon_rules", {"how": "clear"})),
    (rf"(?:{_ASK} )?(?:register|sign|enrol+) {_US}(?: up)? (?:for|in|on) (?:(?:a|an|any|some|the)? ?(?:(?:good|best|next|suitable|new|nearby|offline|one) )*){_HACK}(?: (?:that fits|you find|please|now))*"
     rf"|(?:{_ASK} )?(?:find|search(?: for)?|look for|get) (?:{_US} )?(?:(?:a|an|any|some|the|good|best|new|next|suitable) )*{_HACK} (?:and|then|and then) (?:(?:register|sign|enrol+) {_US}(?: up)?|apply)(?: (?:for|in|on|to) (?:it|them|one|that|(?:the )?best(?: one)?))?(?: for (?:me|us))?(?: please)?"
     rf"|(?:{_ASK} )?(?:do|handle|take care of) (?:(?:all|the|my|our|whole) )*{_HACK} (?:registration|form)s?(?: (?:for (?:me|us)|yourself|completely|please))*", lambda m: ("register_hackathon", {"which": "the best"})),
    (rf"(?:{_ASK} )?(?:fill(?: in| up| out)?|finish|complete|continue(?: with)?|submit|go on with|keep filling(?: in)?) (?:(?:the|my|our|that|this|whole|rest of) )*(?:{_HACK} )?(?:registration(?: form)?|form)(?: (?:for (?:me|us|the {_HACK}|that {_HACK})|yourself|completely|now|please))*", lambda m: ("register_hackathon", {"which": "the form"})),
    (rf"(?:{_ASK} )?(?:add|invite|put|enter|write|use|correct|fix|change) (?:(?:my|our|the) )?(?:whole )?team(?:'?s)?(?: ?(?:name|members?|mates|details|and|their|my|our|team))* (?:to|in|into|on|for|with) (?:(?:the|that|my|our|this) )*(?:{_HACK} )?(?:registrations?|forms?|{_HACK})(?: (?:now|please|too))*", lambda m: ("register_hackathon", {"which": "the registration"})),
    (rf"(?:{_ASK} )?(?:register|sign) {_US}(?: up)? for (?:the )?(it|that one|this one|(?:first|second|third|fourth|fifth)(?: one| {_HACK})?|.*{_HACK}.*)", lambda m: ("register_hackathon", {"which": m[1]})),
    (rf"(?:which|what) {_HACK} (?:am i|are we|have (?:you|i|we)|did (?:you|i|we))\b.*|(?:show(?: me)? |what about |what are |list )?(?:my|our) {_HACK}(?: status| list| team)?", lambda m: ("my_hackathons", {})),
    (rf"(?:sign|log)(?: me)? ?in ?(?:to|on|into) {_SITE_OF_HACKS}|open {_SITE_OF_HACKS} (?:to|and|so i can) (?:sign|log) ?in", lambda m: ("hackathon_window", {"what": m[1] or m[2]})),
    (rf"(?:the |my )?answer (?:for|to|on|in) the (?:form|{_HACK})(?: question)? is,? (.+)", lambda m: ("hackathon_answer", {"answer": m[1]})))]


def _hackathon(t: str) -> tuple[str, dict] | None:
    if found := next((f(m) for p, f in HACKATHONS if (m := p.fullmatch(t))), None):
        return found
    return ("hackathon_rules", rules) if (rules := understand(t)) else None


ONE_AT_A_TIME = {"type_details", "find_hackathons", "register_hackathon", "hackathon_rules", "hackathon_team", "hackathon_autopilot", "hackathon_window", "hackathon_answer", "push_project", "weather", "connect_app", "do_steps", "check_mail", "tidy_mail", "look_at_screen", "read_calendar", "write_document"}
OPEN_AND_PLAY = re.compile(r"(?:open|go to|start)\s+(?:up\s+)?(youtube|you tube|spotify)(?:\s+app)?\s*(?:,\s*)?(?:(?:and|then|to)\s+)*(?:play|put on|(?:search|look)(?: for)?)\s+(?:me\s+)?(?:some\s+)?(.+?)(?:\s+(?:on|in) (?:it|there|youtube|spotify))?", I)
_MAILS = r"(?:e-?\s?mails?|mails?|(?:g-?mail |mail ?|email )?inbox|g-?mail)"
_DAY = r"(?:for |on )?(?:today|tomorrow|tonight|(?:this|next) (?:week|month)|(?:on |this |next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
CALENDAR = re.compile(rf"(?:what(?:'s| is)(?: there)? on|what do i have on|is there anything on|do i have anything on|anything on|show(?: me)?|check|read|open|tell me|what(?:'s| is))(?: me)? (?:my|the) (?:calendar|schedule|agenda|timetable)(?: (?P<day>{_DAY}))?"
                      rf"|(?:(?:what|which) (?:classes|meetings|events|lectures|appointments) (?:do i have|are there)|do i have (?:any |an? )?(?:class(?:es)?|meetings?|events?|lectures?|appointments?))(?: (?P<day2>{_DAY}))?"
                      rf"|(?P<next>(?:what(?:'s| is)|when(?:'s| is)) my next (?:class|meeting|event|lecture|appointment|thing)|what(?:'s| is) next on my calendar)|am i (?:free|busy)(?: (?P<day3>.{{3,40}}))?")
SAFE = re.compile(r"(?:is|are) (?:my laptop|this laptop|my computer|we|everything)(?: all)? (?:safe|secure|protected)|(?:run |do )?(?:a |my )?security (?:check|scan)|check (?:my |the )?(?:laptop'?s? |computer'?s? )?(?:security|(?:my laptop )?for (?:viruses|threats))|am i (?:safe|protected)")
RESEARCH = re.compile(r"(?:do (?:some |a )?research (?:on|about|into)|research(?: about| on| into)?) (.{3,300}?)(?: for me)?(?:,? and (?:write|make|give|prepare|create|get)(?: me)?(?: an?| the)? (?:report|document|summary)(?: (?:on|about) it)?)?", I)
WRITE = re.compile(r"(?:write|make|prepare|create)(?: me)?(?: an?| some| my)? (report|essay|article|speech|story|notes|study notes|research paper|assignment|document|paper)(?: for me)? (?:on|about) (.{3,300})", I)
_THIS = r"(?:(?:my|the|this) (?:screen|display|window|error(?: message)?|pop-?up|dialog(?: box)?)|this (?:web ?page|page|article|website|site|chart|graph|diagram|picture|photo|image|code|message|form|slide))"
SCREEN = re.compile(rf"(?:can you |could you )?(?:look at|see|check|read|describe|explain|summari[sz]e|sum up|tell me about|help me with|translate)(?: me)?(?: out)?(?: what(?:'s| is) on)? {_THIS}(?:(?:,| and| to| for| on| in| so) .{{1,120}})?"
                    rf"|what(?:'s| is)(?: there)?(?: written| wrong| happening| going on| open)? (?:on|in|with) {_THIS}|what (?:does|do) {_THIS} (?:mean|say|show|want)(?:,? and .{{1,120}})?|what am i looking at|what (?:do|can) you see(?: here| on my screen)?"
                    rf"|(?:what(?:'s| is) wrong|what (?:happened|went wrong)) here|how (?:do|can) i (?:fix|solve) this(?: error| problem| bug)?|why (?:am i getting|do i get|is there) this error"
                    r"|(?:meri |mere )?screen (?:pe|par|pr|mein|me) kya (?:hai|dikh raha hai|likha hai)(?: batao)?|(?:meri )?screen (?:dekho|dekh lo|dekhiye|padho)|(?:ye|yeh|is) error (?:kya hai|ka (?:kya )?matlab(?: kya hai)?|ko samjhao|samjhao)")
READ_IT = hindi.Either(r"^\W*(?:(?:yes|yeah|ok|okay|sure|please|friday)\W+)*(?:(?:read|tell|show)(?: me)?(?: it| them| that| this| the (?:e-?)?mails?)?(?: out)?(?: loud)?(?: to me)?|what (?:does|do|did) (?:it|they|he|she) (?:say|want|write)|what(?:'s| is) it about)(?:\W+(?:please|friday))*\W*$",
                       r"(?:han\s+)?(?:padho|padh\s*(?:do|ke\s+sunao|kar\s+sunao)|sunao|suna\s*do|kya\s+likha\s+hai)")
MAIL_FROM = re.compile(rf"(?:read|check|summari[sz]e|sum up|show|tell me about|what(?:'s| is| was| does| did)?)\s+(?:me\s+)?(?:in\s+)?(?:the\s+|my\s+|any\s+)?(?:last\s+|latest\s+|new\s+|recent\s+)?{_MAILS}\s+(?:from|by)\s+(?!(?:today|yesterday|this|last)\b)(.+?)(?:\s+(?:say|says|about))?", I)
MAIL = re.compile(rf"(?:(?:read(?: out)?|check|show|summari[sz]e|sum up|go through|look at|look through|tell me about)\s+(?:me\s+)?(?:(?:all|everything|anything new)\s+)?(?:(?:of|in|from)\s+)?|(?:what(?:'s| is)(?: new)? in|any(?:thing)?(?: new)?(?: in)?|do i have(?: any| a)?|have i got(?: any)?|(?:are|is) there(?: any| a)?)\s+)"
                  rf"(?:(?:my|the|all|today'?s|this week'?s)\s+)*(?:(?:new|unread|latest|recent|important)\s+)*{_MAILS}(?:\s+(?:for me|from today|today|(?:from |of )?this week|now|please))*(?:,?\s+and\s+(?:summari[sz]e|sum up|brief|tell|give me)\b.*)?", I)
TIDY = re.compile(rf"(archive|delete|bin|trash|remove|throw away|get rid of|mark)\s+((?:(?:all|every|of|the|that|this|those|these|my|last|latest|newest|new|recent|unread)\s+)*){_MAILS}"
                  rf"(?:\s+(?:from|by)\s+(?!(?:today|yesterday|this|last)\b)(.+?))?(?:\s+(?:about|regarding)\s+(.+?))?(?:\s+as\s+(read|unread|seen))?", I)
WITH_CLAUDE = re.compile(r"^open\s+(.+?)\s+(?:in|with|using)\s+(?:claude|clod|claud|cloud)(?: code| app)?(?:\s+and\s+(?:(?:ask|tell) (?:it|him|her|claude) to\s+)?(.+))?$", I)
_SITE = re.compile(r"(?:https?://)?[\w-]+(?:\.[\w-]+)*\.(?:com|in|org|net|io|dev|ai|co|edu|gov|app)(?:/\S*)?", I)
_BROWSER = re.compile(r"(?:google )?chrome|(?:microsoft )?edge|firefox|brave|safari|(?:my |the )?browser", I)
_KEYS = {"scroll down": "scroll down", "scroll up": "scroll up", "go back": "go back", "new tab": "new tab", "open a new tab": "new tab", "open new tab": "new tab",
         "close tab": "close tab", "close this tab": "close tab", "close the tab": "close tab", "reopen tab": "reopen tab", "reopen the tab": "reopen tab", "next tab": "next tab",
         "previous tab": "previous tab", "refresh": "refresh", "refresh the page": "refresh", "reload": "refresh", "save": "save", "save it": "save", "save this": "save", "copy": "copy",
         "copy that": "copy", "copy this": "copy", "paste": "paste", "paste it": "paste", "select all": "select all", "switch window": "switch window", "switch windows": "switch window"}


def _tidy(m: re.Match) -> dict | None:
    """"Archive that mail", "delete all emails from Zomato", "mark my mails as read"."""
    verb, which, who, about = m[1].lower(), m[2].lower().split(), m[3] or "", m[4] or ""
    if (verb == "mark") != bool(m[5]) or re.search(r"\b(?:and|then|but|except|or)\b", f"{who} {about}", I) or len(f"{who} {about}".split()) > 6:
        return None
    action = ("unread" if m[5].lower() == "unread" else "read") if verb == "mark" else "archive" if verb == "archive" else "bin"
    many = re.search(r"mails$", re.split(r"\s+(?:from|by|about|regarding|as)\s", m[0], maxsplit=1)[0].lower()) is not None
    if "unread" in which or (action == "read" and not who and not about and {"all", "my", "every"} & set(which)):
        kind = "unread"
    elif {"that", "this", "those", "these"} & set(which) or not (who or about):
        if {"all", "every", "my"} & set(which) or re.search(r"inbox$|g-?mail$", m[0], I):
            return None  # a whole inbox is not for a quick command
        kind = "newest" if {"last", "latest", "newest"} & set(which) else "same" if many or {"those", "these"} & set(which) else "one"
    else:
        kind = "newest" if {"last", "latest", "newest"} & set(which) else "all" if many or {"all", "every"} & set(which) else "one"
    return {"action": action, "which": kind, **({"who": who} if who else {}), **({"about": about} if about else {})}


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
    if re.fullmatch(r"(?:what are|list|show(?: me)?)(?: all)? my projects", low):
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
    if re.fullmatch(r"what (?:apps )?can you connect(?: to)?|(?:what|which) (?:apps )?are (?:you )?connected(?: to)?|what are you connected to|(?:what|which) (?:other )?apps (?:do you support|work with you|can i connect)|(?:show|list)(?: me)? (?:my |the |all )?(?:connected apps|connections)", low):
        return "list_connections", {}
    if m := re.fullmatch(r"(?:(?:connect|link)(?: yourself)?(?: up)?(?: to| with)?|(?:sign|log) ?in ?to)\s+(?:my\s+)?(.+?)(?: apps?| accounts?)?", t, I):
        return "connect_app", {"app": m[1]}
    if m := re.fullmatch(r"(?:disconnect(?: from)?|(?:sign|log) ?out of)\s+(?:my\s+)?(.+?)(?: app)?", t, I):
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
    "language": r"(?:(?:from now on|now|always|only|please)\W+)*(?:(?:speak|talk|answer|reply|respond)(?: to me| with me| me)?(?: back)?(?: only| always)?(?: in)?|(?:switch|change)(?: back)?(?: the| your)?(?: language)? to)"
                r" (hindi|hinglish|english|punjabi|urdu|bengali|marathi|gujarati|tamil|telugu|kannada|malayalam|french|spanish|german|italian|japanese|chinese|korean|russian|arabic)"
                r"(?: language)?(?: to me| with me)?(?: only| again| always| now| please| instead| from now on)*",
    "name": r"(?:call me|my name is) ([a-z][\w' .-]{1,30})",
    "city": r"(?:i live in|my city is|i'm in|i am in|i'm from) ([a-z][\w .-]{2,40})",
    "go_offline": r"(?:go|work|stay|switch to)(?: to)? offline(?: mode)?",
    "go_online": r"(?:go|work|get back|switch to|come back)(?: to)? online(?: mode)?",
    "quiet": r"(?:do not|don't) (?:disturb|interrupt|bother)(?: me)?(?: for (.+))?|(?:stop|don't|do not) (?:tell(?:ing)?|warn(?:ing)?|notify(?:ing)?|inform(?:ing)?) me (?:about|when)(?: \w+){0,4} (?:e-?mails?|mails?)(?: comes?| arrives?)?"
             r"|(?:only|just) (?:speak|talk)(?: to me)? when i (?:ask|call|talk to|speak to)(?: you)?|(?:keep|stay|be) quiet for (.+)",
    "speak_up": r"you (?:can|may) (?:disturb|interrupt|bother) me(?: again| now)*|(?:let me know|(?:tell|warn|notify|inform) me) (?:when|if) (?:i get |there(?:'s| is) |i have )?(?:an? |any |my )?(?:(?:new|important) )*(?:e-?mails?|mails?)(?: comes?(?: in)?| arrives?)?(?: again)?"
                r"|speak up(?: again| by yourself)*|(?:turn|switch) off do not disturb|do not disturb off",
    "job_status": r"(?:how(?:'s| is| are)|what about) (?:the|my|that|your) (?:report|research|essay|document|article|notes|speech|letter|story|work)(?: going| coming along| doing)?|(?:is|are) (?:the|my|that) (?:report|research|essay|document|article|notes|speech|letter|story) (?:ready|done|finished)(?: yet)?|what are you (?:working on|doing)",
    "job_stop": r"(?:stop|cancel|forget|drop)(?: (?:writing|working on|doing))? (?:the|my|that) (?:report|research|essay|document|article|notes|speech|letter|story)",
    "learn_voice": r"(?:learn|remember|train|register|enroll?)(?: to recogni[sz]e)? my voice(?: again)?",
    "forget_voice": r"(?:forget|delete|remove) my voice",
    "voice": r"(?:use|switch to|change to|try)(?: the)?(?: voice(?: of)?)? (jenny|emma|heart)(?:'s voice)?",
    "learned": r"(?:what have you learned|show (?:me )?what you(?:'ve| have) learned)(?: about me)?",
    "permissions": r"(?:what (?:are you|have i) allowed(?: you)?(?: to do)?|show (?:me )?(?:my |the )?permissions)",
    "reset_permissions": r"(?:reset|remove|clear|forget|take back)(?: all)?(?: my| the| your)? permissions|(?:always )?ask me (?:for|before) everything(?: again)?",
    "snooze": r"snooze(?: (?:it|that|this))?(?: for)?(?: (.+))?|remind me (?:again )?(?:later|in (?:a bit|a while))",
    "forget_talk": r"((?:forget|delete|erase|clear|remove)(?: about)?(?: all| everything)?(?: (?:of|about|from))?(?: (?:our|the|my|this|that|your|these|those))?(?: (?:last|past|previous|recent|old|earlier|entire|whole))? (?:conversations?|chats?|talks?|discussions?)(?: history)?(?: with (?:you|me))?(?: (?:from |of )?(?:today|yesterday))?"
                   r"|(?:forget|delete|erase)(?: about)?(?: all| everything| all that| whatever)?(?: what| that)? (?:we(?:'ve)?|i(?:'ve)?|you(?:'ve)?)(?: have)?(?: just)? (?:talked about|discussed|said|spoken about|told you)(?: (?:from )?(?:today|yesterday|just now|so far))?)",
    "new_topic": r"(?:new (?:topic|conversation|chat)|start over)",
    "check": r"(?:check yourself|check your ?self|(?:run|do) (?:a |your )?(?:self[- ]?)?(?:check|test|check-?up|diagnostics?)|test yourself|what(?:'s| is) wrong(?: with you)?|are you (?:okay|ok|working properly))",
    "window": r"(?:show yourself|(?:show|open) (?:me )?(?:your|the) (?:window|interface|face)|open yourself|appear)",
    "help": r"(?:help|what can you do(?: for me)?)",
    "activity": r"show (?:me )?(?:the |your )?(?:activity|activity log|history)",
    "quit": r"see you(?: later)? friday",  # and everything goodbye() knows
}.items()]
ALWAYS = re.compile(r"\b(?:always|every time|(?:don'?t|do not|never) (?:ask|check)(?: me)?(?: again| next time| any ?more| every time|(?=\W*$))|no need to (?:ask|check)"
                    r"|you (?:needn'?t|need not|don'?t (?:need|have) to) (?:ask|check))\b", I)
STOP = hindi.Either(r"^\W*(?:(?:hey |ok(?:ay)? )?friday\W+)?(?:(?:no|please)\W+)*(?:stop\W+)*(?:stop(?: it| that| talking| there| now| speaking| please)?|cancel(?: that| it)?|be quiet|quiet|shush|shut up|enough|never ?mind)(?:\W+friday)?\W*$", hindi.STOP)
NUMBERS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
NUMBERS |= {w: (i + 2) * 10 for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())} | {"oh": 0, "to": 2, "too": 2, "for": 4, "ate": 8, "won": 1, "tree": 3}


def control(text: str) -> tuple[str, str] | None:
    if goodbye(text):
        return "quit", ""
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


def _values(text: str) -> list[int]:
    return [int(w) if w.isdigit() else NUMBERS[w] for w in re.findall(r"\d+|[a-z]+", text.lower()) if w.isdecimal() or w in NUMBERS]


def numbers_in(text: str) -> set[int]:
    """Every number this could be heard as. Accepts "47", "forty seven", "forty-seven" and "four seven"."""
    values = _values(text)
    heard = set(values)
    for a, b in zip(values, values[1:]):
        heard.add(a + b if a >= 20 and a % 10 == 0 and b < 10 else a * 10 + b if a < 10 and b < 10 else -1)
    return heard


def says_number(text: str, number: int) -> bool:
    """Did they read out this two-digit number?"""
    if len(values := _values(text)) > 2 and number in values:
        return False  # several numbers: not a clear answer
    return number in numbers_in(text)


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
