"""Hindi and Hinglish. "Chrome kholo", "क्रोम खोलो" and "open Chrome" are the same wish.

Everyday commands are turned into the English ones that quick.py knows, so they stay instant.
Whatever isn't recognised here goes to the brain exactly as you said it."""
from __future__ import annotations

import re
from typing import Callable

I = re.IGNORECASE
LETTER = re.compile(r"[\u0900-\u097F]")
_VOWELS = dict(zip("अआइईउऊऋएऐऑओऔ", "a aa i i u u ri e ai o o au".split()))
_SIGNS = dict(zip("ािीुूृेैॉोौॅ", "aa i i u u ri e ai o o au e".split()))
_CONSONANTS = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह", "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h".split()))
_DOTTED = {"क": "k", "ख": "kh", "ग": "g", "ज": "z", "फ": "f", "ड": "d", "ढ": "dh", "य": "y"}
_JOINED = {"\u0958": "क़", "\u0959": "ख़", "\u095a": "ग़", "\u095b": "ज़", "\u095c": "ड़", "\u095d": "ढ़", "\u095e": "फ़", "\u095f": "य़"}
# English words and names that a recogniser writes in Hindi letters.
ENGLISH = {
    "yutyub": "YouTube", "yutub": "YouTube", "krom": "Chrome", "gugal": "Google", "spotifai": "Spotify", "spotifay": "Spotify", "spatifai": "Spotify", "vatsaep": "WhatsApp", "vatsaip": "WhatsApp",
    "vhatsaep": "WhatsApp", "vhatsaip": "WhatsApp", "vatsap": "WhatsApp", "jimel": "Gmail", "jimeil": "Gmail", "klod": "Claude", "gitahab": "GitHub", "githab": "GitHub", "notapaid": "Notepad", "notpaid": "Notepad",
    "phraide": "Friday", "fraide": "Friday", "phraaide": "Friday", "fraidai": "Friday", "phraidai": "Friday", "fraidey": "Friday", "vek": "wake", "ap": "up", "helo": "hello", "hailo": "hello",
    "mel": "mail", "meil": "mail", "mels": "mails", "imel": "email", "imeil": "email", "imels": "emails", "inboks": "inbox", "volyum": "volume", "valyum": "volume", "taimar": "timer", "taim": "time",
    "minat": "minute", "minats": "minutes", "sekend": "second", "sekand": "second", "skrinshot": "screenshot", "skrin": "screen", "laiptop": "laptop", "laptop": "laptop", "kampyutar": "computer", "baitri": "battery", "baitari": "battery",
    "ple": "play", "opan": "open", "open": "open", "kloz": "close", "kloj": "close", "stop": "stop", "poz": "pause", "poj": "pause", "nekst": "next", "song": "song", "vidiyo": "video", "myuzik": "music", "myujik": "music",
    "dilit": "delete", "rid": "read", "anrid": "unread", "arkaiv": "archive", "riplai": "reply", "traish": "trash", "netaphliks": "Netflix", "zomaito": "Zomato", "jomaito": "Zomato", "svigi": "Swiggy", "emezan": "Amazon", "emezon": "Amazon",
    "amezan": "Amazon", "amezon": "Amazon", "flipkart": "Flipkart", "phlipkart": "Flipkart", "linkdin": "LinkedIn", "linkdain": "LinkedIn", "instagram": "Instagram", "petiem": "Paytm",
    "samari": "summary", "samaraiz": "summarize", "samaraij": "summarize", "chek": "check", "lok": "lock", "myut": "mute", "plij": "please", "pliz": "please", "oke": "okay", "yes": "yes", "no": "no", "vedar": "weather",
    "tenprechar": "temperature", "task": "task", "taask": "task", "taisk": "task", "aip": "app", "vaibasait": "website", "projekt": "project", "dilli": "Delhi", "munbi": "Mumbai", "bengluru": "Bengaluru", "kolkata": "Kolkata", "chenni": "Chennai", "jaypur": "Jaipur", "lakhnu": "Lucknow", "haidrabad": "Hyderabad", "pune": "Pune", "fail": "file", "foldar": "folder", "kod": "code", "set": "set"}
_NUMBERS = {w: n for n, words in {1: "ek", 2: "do", 3: "teen tin", 4: "char chaar", 5: "panch paanch", 6: "chhe chhah chah che", 7: "sat saat", 8: "ath aath", 9: "nau", 10: "das dus", 15: "pandrah pandra", 20: "bis bees",
                                  25: "pachchis pachis", 30: "tis tees", 40: "chalis chalees", 45: "paintalis", 50: "pachas pachaas", 60: "sath saath"}.items() for w in words.split()}


FOREIGN = re.compile(r"[^\u0000-\u024F\u0900-\u097F\u2000-\u206F₹€£]")  # neither English nor Hindi letters


# Hindi words the way an English recogniser writes them. None of these is an English word.
_HINTS = re.compile(r"\b(?:ka|ki|hai|hain|kya|kyu|kyun|\w*kar[ou]|\w*kardo|mer[ai]|muj[ei]|mujhe|gh?ana|ch[ae]la[uo]|nahi[an]?|tha|bohot|bahut|aur|laga[uo]|bata[uo]|suna[uo]|padh?[uo]|khol[uo]|a+j|kal|abhi|k[ae]is[aei]|kitn[aei]|agla)\b", I)


def sounds_like(text: str) -> bool:
    return bool(_HINTS.search(text))


def has(text: str) -> bool:
    return bool(LETTER.search(text))


def _spell(word: str) -> str:
    for one, two in _JOINED.items():
        word = word.replace(one, two)
    out: list[str] = []  # sounds; an "a" that nobody wrote is "@", since many of them are silent
    i = 0
    while i < len(word):
        c, after = word[i], word[i + 1:i + 2]
        if c in _CONSONANTS:
            dotted = after == "\u093c"
            i += dotted
            after = word[i + 1:i + 2]
            out.append(_DOTTED.get(c, _CONSONANTS[c]) if dotted else _CONSONANTS[c])
            if after in _SIGNS:
                out.append(_SIGNS[after])
                i += 1
            elif after == "\u094d":  # the mark that takes the vowel away
                i += 1
            else:
                out.append("@")
        elif c in _VOWELS:
            out.append(_VOWELS[c])
        elif c in "\u0901\u0902":
            out.append("n")
        elif c.isdigit():
            out.append(str(int(c)))
        elif c.isalnum() and not LETTER.match(c):
            out.append(c)
        i += 1
    if len(out) > 2 and out[-1] == "@":
        out.pop()
    vowel = lambda s: s == "@" or s[0] in "aeiou"
    for k in range(len(out) - 2, 1, -1):  # "agala" is said "agla"
        if out[k] == "@" and not vowel(out[k - 1]) and vowel(out[k - 2]) and k + 2 < len(out) and not vowel(out[k + 1]) and vowel(out[k + 2]):
            del out[k]
    return "".join(out).replace("@", "a")


def _loose(word: str) -> str:
    """People spell Hinglish in many ways: gaana and gana, theek and thik."""
    return re.sub("a{2,}", "a", re.sub("e{2,}", "i", re.sub("o{2,}", "u", word)))


def _in_english(word: str) -> str:
    return word if word == "आप" else ENGLISH.get(_loose(_spell(word)), word)  # "you", not "up"


def _roman(word: str) -> str:
    return re.sub(r"[\u0900-\u097F]+", lambda m: _spell(m[0]), word) if has(word) else word


def roman(text: str) -> str:
    """The text in English letters, near enough to compare. English text comes back as it was."""
    return " ".join(_roman(w) for w in text.replace("।", ".").split()) if has(text) else text


def tidy(text: str) -> str:
    """Puts English words back into English letters: "यूट्यूब खोलो" becomes "YouTube खोलो"."""
    if not has(text):
        return text
    text = re.sub(r"[\u0900-\u0963\u0966-\u097F]+", lambda m: _in_english(m[0]), text)
    return text[:1].upper() + text[1:]


# ---------------------------------------------------------------- commands
# These are compared with loosely spelled words, so "gaana" is written "gana" and "theek" is "thik".
_GO = r"(?:o|u|na|iye|iyega|do|de|dena|dijiye|)(?:\s+(?:do|de|dena|dijiye|na|yar|bhai|please|jaldi))*"
DO = rf"kar{_GO}"
OPEN = rf"(?:khol{_GO}|(?:holl?ow?|[ck]olo)|open\s+{DO})"  # "Chrome hollow" is how the English model writes it
PLAY = rf"(?:(?:ch[ae]la|baja){_GO}|play\s+{DO})"
PUT_ON = rf"(?:laga|suna|dikha){_GO}"
SONG = r"(?:gh?an[aeo]|geet|git|songs?|music|video|bhajan)"
ON = r"(?:pe|par|per|pr|mein|men|me)"
IS = r"(?:\s+(?:hai|hain|he|h|hua|hue|ho|raha|rahi|rahe|hoga|hogi|rahega|rahegi|kya|na|abhi|aj))*"
MAILS = r"(?:e-?mails?|mails?|gmail|inbox)"
TIDY = rf"(?:(?:delete|archive)\s+{DO}|hata{_GO}|mita{_GO}|(?:bin|trash|archive)\s+(?:mein|men|me)\s+dal{_GO})"
READ = rf"(?:(?:padh|parh|pad){_GO}(?:\s+(?:kar|ke)\s+(?:suna|bata){_GO})?|(?:suna|bata|dikha){_GO}|dekh(?:o|na|lo|kar\s+bata{_GO})|(?:check|read|summari[sz]e)\s+{DO}(?:\s+(?:bata|suna){_GO})?|(?:ki\s+)?summary\s+(?:de|do|dena|dedo|de do|bana{_GO}|bata{_GO}|suna{_GO}))"
AMOUNT = r"(\d+|adhe|adha|" + "|".join(sorted({_loose(w) for w in _NUMBERS}, key=len, reverse=True)) + r")"
WHOSE = r"(?:mer[aei]|apn[aei]|hamar[aei]|sar[aei]|sab|sabhi|nay[aei]|nai|unread|kuch|koi|aj\s+k[aei]|is\s+hafte\s+k[aei]|jo|bhi)"
NOT_A_TITLE = re.compile(r"\b(?:aur|or|and|phir|fir|kholo|karo|chalao|kya|kyun|kaise|kaun|kab|kahan|nahi|nahin|mat)\b")
POINTING = re.compile(r"(?:ise|isse|yeh?|ye|use|usse|voh?|vah|woh?|vo|wahi|vahi|kuch.*|koi.*|sab)")
LEAD = re.compile(r"^(?:(?:friday|zara|jara|please|plz|yar|bhai|acha|achchha|achha|accha|arey?|are|suno|abhi|ab|to|toh|han|mujhe|mere\s+liye|hamare\s+liye|kya\s+(?:tum|ap|aap|tu))\s+)+")

_COMMANDS: list[tuple[re.Pattern, str | Callable]] = [(re.compile(p), out) for p, out in [
    # time and day
    (rf"(?:abhi\s+)?(?:time|samay|[vw]akt|[vw]aqt)\s+(?:kya|kitna)(?:\s+(?:hua|ho\s+raha))?{IS}|(?:abhi\s+)?kitne\s+baje?{IS}|(?:abhi\s+)?(?:time|samay)\s+bata{_GO}", "what time is it"),
    (rf"aj\s+(?:kya|kaun\s*s[ai]|kons[ai])\s+(?:din|date|tarikh|[vw]ar|day){IS}|aj\s+(?:ki\s+|ka\s+)?(?:date|tarikh|din)\s+(?:kya|kaun\s*s[ai]){IS}", "what is the date"),
    # timer
    (rf"{AMOUNT}\s+(second|minute|min|mint|ghant[ae]|hour)s?\s+(?:ka|ke\s+liye|k[ae])\s+(?:ek\s+)?(?:time\s+(?:algav|alagav|arlagao)|timer)(?:\s+(?:(?:laga|chala|bana){_GO}|(?:set|start|shuru)\s+{DO}))?", lambda m, say: _timer(m)),
    # mail
    (rf"(?:{WHOSE}\s+)*{MAILS}\s+(?:(?:ko|mein|men|me|ka|ki|ke)\s+)?(?:(?:kya|kya\s+kya|sab|sare)\s+)?(?:{READ}|kya(?:\s+(?:aya|ae|aye|likha|naya))?(?:\s+\w+)?{IS}|(?:aya|aye|ae|ai){IS})", lambda m, say: "read my mail" + (" from today" if re.search(r"\baj\b", m[0]) else " from this week" if "hafte" in m[0] else "")),
    (rf"(?!(?:mer|apn|hamar|sar)[aei]\b|(?:aj|kal|sab|sabhi)\b)(.+?)\s+(?:k[aei]|se)\s+(?:(?:aya|aye|ae)\s+(?:hua|hue)\s+)?(?:last\s+|akhri\s+|latest\s+|naya\s+)?{MAILS}\s+(?:(?:mein|men|me|ko)\s+)?(?:{READ}|kya(?:\s+(?:likha|kaha))?{IS})", lambda m, say: f"read the mail from {say(1)}"),
    (rf"(?:(?:is|us|in|un|ye|yeh|yah|[vw]oh?)\s+)?{MAILS}\s+(?:ko\s+)?{TIDY}", lambda m, say: f"{'archive' if 'archive' in m[0] else 'delete'} that mail"),
    (rf"(?!(?:mer|apn|hamar|sar)[aei]\b|(?:aj|kal|sab|sabhi)\b)(.+?)\s+(?:k[aei]|se)\s+(?:(?:aya|aye|ae)\s+(?:hua|hue)\s+)?(sar[aei]\s+|sab\s+|sabhi\s+)?{MAILS}\s+(?:ko\s+)?{TIDY}",
     lambda m, say: f"{'archive' if 'archive' in m[0] else 'delete'} {'all mails' if m[2] else 'the mail'} from {say(1)}"),
    (rf"(?:{WHOSE}\s+)+{MAILS}\s+(?:ko\s+)?(?:as\s+)?read\s+(?:mark\s+)?{DO}|(?:{WHOSE}\s+)+{MAILS}\s+(?:ko\s+)?mark\s+as\s+read\s+{DO}", "mark all my mails as read"),
    # weather
    (rf"(?:(aj|kal|abhi)\s+)?(?:ka\s+)?(?:(?!aj\b|kal\b)([a-z ]+?)\s+(?:mein|men|me|ka|ki)\s+)?(?:(aj|kal|abhi)\s+)?(?:ka\s+)?(?:mausam|weather|temperature)(?:\s+(?:aj|kal|abhi))?(?:\s+(?:kaisa|kesa|kya|kitna))?(?:\s+bata{_GO})?{IS}",
     lambda m, say: "weather" + (f" in {say(2)}" if m[2] else "") + (" tomorrow" if re.search(r"\bkal\b", m[0]) else " today" if re.search(r"\baj\b", m[0]) else "")),
    (rf"(?:kya\s+)?(?:(aj|kal)\s+)?(?:kya\s+)?barish{IS}", lambda m, say: "will it rain" + (" tomorrow" if m[1] == "kal" else " today")),
    # sound and music
    (rf"(?:volume|a[vw]a[jz]|sound)\s+(?:ko\s+)?(?:thod[aei]\s+|aur\s+)*(?:badha{_GO}|(?:tez|tej|up|zyada|jyada|unchi|full)(?:\s+{DO})?)", "volume up"),
    (rf"(?:volume|a[vw]a[jz]|sound)\s+(?:ko\s+)?(?:thod[aei]\s+|aur\s+)*(?:ghata{_GO}|(?:kam|dhim[aei]|dhire|down|nich[ei])(?:\s+{DO})?)", "volume down"),
    (rf"(?:(?:volume|a[vw]a[jz]|sound)\s+(?:ko\s+)?)?(?:mute\s+{DO})|(?:volume|a[vw]a[jz]|sound)\s+bandh?[ai]?\s*{DO}", "mute"),
    (rf"(?:agl[aei]|dusr[aei]|next)\s+(?:[vw]al[aei]\s+)?{SONG}?(?:\s*(?:{PLAY}|{PUT_ON}))?", "next song"),
    (rf"(?:pichhl[aei]|pichl[aei]|previous)\s+(?:[vw]al[aei]\s+)?{SONG}?(?:\s*(?:{PLAY}|{PUT_ON}))?", "previous song"),
    (rf"(?:{SONG}\s+(?:ko\s+)?)?(?:pause\s+{DO})|{SONG}\s+(?:ko\s+)?(?:rok{_GO}|bandh?[ai]?\s*{DO})", "pause"),
    (rf"{SONG}\s+(?:(?:phir|fir)\s+se\s+|[vw]apas\s+)?(?:{PLAY}|resume\s+{DO})", "play music"),
    (rf"(youtube|spotify)\s+(?:(?:khol(?:o|kar|\s+kar|\s+ke|ke)?|open\s+kar(?:o|ke)?)\s+(?:aur\s+|or\s+)?|{ON}\s+)(?:(?:us)?\s*{ON}\s+)?(?:ja\s*(?:kar|ke)\s+)?(.+?)\s+(?:{PLAY}|{PUT_ON}|search\s+{DO})", lambda m, say: _play(m, say, 2, m[1])),
    (rf"(.+?)\s+(youtube|spotify)\s+{ON}\s+(?:{PLAY}|{PUT_ON}|search\s+{DO})", lambda m, say: _play(m, say, 1, m[2])),
    (rf"(.+?)\s+(?:{PLAY})", lambda m, say: _play(m, say, 1, "")),
    (rf"(.+?\s+{SONG})\s+(?:{PUT_ON})", lambda m, say: _play(m, say, 1, "")),
    # the laptop
    (rf"(?:(?:laptop|computer|pc|scr(?:ee|i)n)\s+(?:ko\s+)?)?lock\s+{DO}", "lock my laptop"),
    (rf"(?:ek\s+)?scr(?:ee|i)nshot\s+(?:le{_GO}|lo|khi(?:n)?ch{_GO}|nikal{_GO})", "take a screenshot"),
    (rf"(?:laptop\s+(?:ki|ka)\s+)?battery\s+(?:kitni|kitna|kitne)(?:\s+(?:bachi|percent|charge|baki))*{IS}", "battery"),
    (rf"(?:mer[aei]\s+)?(?:aj\s+k[aei]\s+)?(?:tasks?|kam)\s+(?:(?:bata|dikha|suna){_GO}|kya(?:\s+kya)?{IS})|aj\s+(?:mujhe\s+)?kya(?:\s+kya)?\s+karna{IS}", lambda m, say: "what are my tasks" + (" for today" if re.search(r"\baj\b", m[0]) else "")),
    (rf"(?:naya|nayi|nai|new)\s+tab\s+{OPEN}", "new tab"),
    (rf"(?:ye|yah|yeh|is)?\s*tab\s+(?:ko\s+)?bandh?[ai]?\s*{DO}", "close tab"),
    (rf"(.+?)\s+(?:ko\s+)?(?:bandh?[ai]?\s*{DO}|close\s+{DO})", lambda m, say: _thing(m, say, "close")),
    (rf"(.+?)\s+(?:ko\s+)?{OPEN}", lambda m, say: _thing(m, say, "open")),
    # news
    (rf"(?:(?:mujhe|aj|kal|ki|ka|ke|taza|taja|nayi|nai|naya|kuchh?|koi|latest|(tech|technology|science|vigyan|space|duniya|world|india|desh|bharat))\s+)*(?:khabr?[aei]\w*|news|samachar|headlines?)\s*(?:(?:{PUT_ON}|bata{_GO}|padh{_GO})|kya(?:\s+kya)?{IS})?", lambda m, say: _news(m)),
    (rf"(?:aj(?:kal)?\s+)?(tech|technology|science|vigyan|space|duniya|world|india|desh|bharat)\s+(?:(?:ki|ke)\s+(?:duniya\s+)?)?(?:mein|men|me)\s+(?:aj(?:kal)?\s+)?(?:kya(?:\s+kya)?|naya)\s+(?:naya\s+)?(?:chal|ho|hua|kya|hai)\w*{IS}", lambda m, say: _news(m)),
    # about herself
    (rf"(?:mujhe\s+)?(?:tum|ap|tujh|khud|apne\s+ap)\s*(?:mein|men|me|ko)\s+(?:aur\s+)?(?:kya(?:\s+kya)?|kaun\s*s[aei]|kaise)\s+(?:kuchh?\s+)?(?:changes?|sudhar|improve(?:ment)?s?|badal\w*|behtar|better|update|fix|add)\s*(?:{DO}|kar\w*|bana\w*)?(?:\s+(?:sakta|sakti|sakte|chahiye|hun|hu|ho))*{IS}", "what should i improve in you"),
    # talking to her
    (rf"(?:(?:mujhse|mujh\s+se|mere\s+(?:sath|se)|hamesha|ab\s+se|se)\s+)*(hindi|hinglish|english|angre[jz]i)\s+(?:mein|men|me)\s+(?:hi\s+)?(?:bat\s+(?:{DO}|kiya\s+karo)|bol{_GO}|bola\s+karo|(?:jawab|reply|answer)\s+(?:do|de|dena|dijiye|diya\s+karo|{DO}))",
     lambda m, say: "speak in " + ("english" if m[1][0] in "ea" else "hindi")),
    (r"(?:(?:main|mai|me|mein|mujhe|khud|hi|nam|name|email|mail|number|nanbar|address|id|details?|contact|ka|ki|ko|ye|yeh|ise|isko|isse|uska|uski|mera|meri|mere|dost)\s+)*(?:type|taip)\s+(?:karunga|karungi|karta|karti|karna|karne\s+(?:do|de)|kar\s+(?:dunga|dungi|deta|deti|dun|leta|leti|lunga|lungi))(?:\s+(?:hai|hun|hu|hoon))?", "let me type it"),
    (rf"(?:phir|fir|dobara|[vw]apas)(?:\s+se)?\s+(?:bol|bata|kah){_GO}|kya\s+(?:bola|kaha)(?:\s+(?:tumne|apne))?", "say that again"),
    (rf"(?:thod[aei]\s+)?(?:dhire|aram\s+se)\s+(?:bol|bat\s+kar){_GO}", "speak slower"),
    (rf"(?:thod[aei]\s+)?(?:tez|tej|jaldi)\s+(?:bol|bat\s+kar){_GO}", "speak faster"),
    (r"(?:tum|ap)\s+kya(?:\s+kya)?\s+kar\s+sakt[ie]\s+(?:ho|hai|hain)", "what can you do"),
]]


def _news(m: re.Match) -> str:
    kind = {"vigyan": "science", "duniya": "world", "desh": "india", "bharat": "india"}.get(m[1] or "", m[1] or "")
    return f"{kind} news".strip()


def _timer(m: re.Match) -> str:
    unit = {"s": "second", "m": "minute", "g": "hour", "h": "hour"}[m[2][0]]
    if m[1].startswith("adh"):
        return f"set a timer for {'half an hour' if unit == 'hour' else f'30 {unit}s'}"
    amount = m[1] if m[1].isdigit() else next(n for w, n in _NUMBERS.items() if _loose(w) == m[1])
    return f"set a timer for {amount} {unit}s"


def _play(m: re.Match, say: Callable, group: int, where: str) -> str | None:
    if NOT_A_TITLE.search(m[group]) or POINTING.fullmatch(m[group]) or re.fullmatch(rf"(?:accha\s+|achha\s+|achchha\s+|naya\s+|naye\s+)?{SONG}", m[group]):
        return None  # "play something nice" is for the brain to choose
    return f"play {say(group)}" + (f" on {where}" if where else "")


def _thing(m: re.Match, say: Callable, what: str) -> str | None:
    if NOT_A_TITLE.search(m[1]) or POINTING.fullmatch(m[1]) or len(m[1].split()) > 4 or re.fullmatch(r"laptop|computer|pc|system", m[1]):
        return None
    name = re.sub(r"^(?:mer[aei]|apn[aei]|[vw]o|ye|yeh)\s+", "", _roman(say(1)), flags=I)
    return f"{what} {name}"


def spellings(name: str) -> str:
    """A name in Hindi letters the way it may be written in English: नीरज is Neeraj or Niraj."""
    if not has(name):
        return name
    short = loose(name).lower()
    return " OR ".join(dict.fromkeys((short, short.replace("i", "ee").replace("u", "oo"))))


def english(text: str) -> str | None:
    """The same command in English, or None if it isn't one of these."""
    words = [w for w in (re.sub(r"^[^\w\u0900-\u097F]+|[^\w\u0900-\u097F]+$", "", w) for w in text.replace("।", " ").split()) if w]
    if not words or len(words) > 16:
        return None
    line = " ".join(_loose(_roman(_in_english(w)).lower()) for w in words)
    if m := LEAD.match(line):
        line, words = line[m.end():], words[m[0].count(" "):]
    if len(line.split()) != len(words):  # a word that fell apart: no safe way back to what was said
        return None
    for pattern, out in _COMMANDS:
        if m := pattern.fullmatch(line):
            def say(group: int, m: re.Match = m) -> str:
                first = line[:m.start(group)].count(" ")
                return tidy(" ".join(words[first:first + m[group].count(" ") + 1]))
            found = out if isinstance(out, str) else out(m, say)
            if found:
                return found
    return None


class Either:
    """A pattern that also reads Hindi letters, for the short words: yes, no, stop."""

    def __init__(self, pattern: str, hindi: str):
        self.pattern = re.compile(pattern, I)
        self.hindi = re.compile(rf"^\W*(?:{hindi})\W*$", I)

    def match(self, text: str) -> re.Match | None:
        return self.pattern.match(text) or self.hindi.match(re.sub(r"\w+", lambda m: _loose(m[0]), roman(text)).lower())


YES = rf"(?:(?:han|ha|ji|han\s*ji|ji\s+han|thik\s+hai|thik\s+he|bilkul|zarur|jarur|chalo|friday|please|yes|ok|okay|kar\s*(?:do|de|dijiye)|karo|haan|khol\s*(?:do|de)|kholo|chala\s*(?:do|de)|chalao)\W*)+"
NO = r"(?:nahi|nahin|na|mat|nai)\b.{0,30}|(?:rahne|rehne|rahane)\s+(?:do|de)|abhi\s+(?:nahi|nahin|nai|mat).{0,20}|chhod\s*(?:do|o)|chhodo|chodo"
STOP = r"(?:friday\W+)?(?:(?:bas|ruko|ruk\s+ja(?:o)?|chup(?:\s+(?:raho|ho\s+ja(?:o)?|karo|kar))?|band\s+kar(?:o|\s*do)|rahne\s+do|rehne\s+do|rahane\s+do|shant(?:\s+ho\s+jao)?)\W*)+(?:friday)?"
SLEEP = r"(?:friday\W+)?(?:(?:ab\s+)?(?:so\s+ja(?:o)?|sone\s+ja(?:o)?)|shubh\s+ratri|al[vw]ida|bas\s+itna\s+hi|abhi\s+ke\s+liye\s+(?:bas|itna\s+hi))(?:\W+friday)?"
ALWAYS = r"\bhamesha\b|\b(?:dobara|age\s+se|phir\s+se|fir\s+se|agli\s+bar|bar\s+bar|har\s+bar)\s+(?:mat|na)\s+pu(?:ch|chh)\w*|\bpu(?:ch|chh)ne\s+ki\s+(?:zarurat|jarurat|zarorat)\s+(?:nahi|nahin)\b"
ENDS_OPEN = re.compile(r"\b(?:aur|ki|ke|ka|ko|se|mein|men|lekin|toh|agar|phir|ya|jo|mera|meri|mere)\W*$", I)


def loose(text: str) -> str:
    """For comparing: English letters, one spelling."""
    return re.sub(r"[A-Za-z]+", lambda m: _loose(m[0].lower()), roman(text))
