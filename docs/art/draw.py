"""Draws the moving pictures of the README: python docs/art/draw.py  (needs: pip install fonttools[woff])

Everything is plain SVG with CSS animation, so GitHub shows it without any script. The words are outlines of her window's
own font, because a picture on GitHub can't load one. With "reduce motion" switched on, each picture shows one still moment.
"""
from __future__ import annotations

import math
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

HERE = Path(__file__).parent
FONT = HERE.parent.parent / "friday" / "web" / "fonts" / "saira.woff2"
TURN, TOP = math.tau, -math.pi / 2
VOID, ICE, DIM, CYAN, AMBER, CORAL = "#020C15", "#E6FAFD", "#9DC4D1", "#5FE3F2", "#FFB547", "#FF7A86"
CLOSER = {"AY": -60, "DA": -18, "Yo": -45, "Wa": -25, "Fr": -12, "Ta": -45, "To": -40, "ay": -8, "y.": -30, "r.": -30, "47": -10}


# --- Words ---------------------------------------------------------------------------------------------------------
_fonts: dict[tuple[int, int], TTFont] = {}


def font(weight: int, width: int) -> TTFont:
    if (weight, width) not in _fonts:
        _fonts[weight, width] = instancer.instantiateVariableFont(TTFont(FONT), {"wght": weight, "wdth": width})
    return _fonts[weight, width]


def outline(text: str, size: float, weight: int = 400, width: int = 88, spread: float = 0) -> tuple[list[tuple[str, float]], float]:
    """Every word as one path starting at 0 0, with its place, and the width of it all."""
    f = font(weight, width)
    names, glyphs, unit = f.getBestCmap(), f.getGlyphSet(), size / f["head"].unitsPerEm
    words, x, pen, start = [], 0.0, None, 0.0
    for i, c in enumerate(text):
        glyph = glyphs[names[ord(c)]]
        if c == " ":
            if pen:
                words.append((pen.getCommands(), start))
            pen = None
        else:
            if pen is None:
                pen, start = SVGPathPen(glyphs, lambda v: f"{v:.1f}".rstrip("0").rstrip(".")), x
            glyph.draw(TransformPen(pen, (unit, 0, 0, -unit, x - start, 0)))
        x += (glyph.width + CLOSER.get(text[i:i + 2], 0)) * unit + spread
    if pen:
        words.append((pen.getCommands(), start))
    return words, x - spread


def write(text: str, x: float, y: float, size: float, fill: str = ICE, weight: int = 400, width: int = 88, anchor: str = "start", spread: float = 0, room: float = 0, extra: str = "", each=None) -> str:
    """A line of text. room: the most it may take, smaller letters if it needs more. each: attributes for word number i."""
    words, long = outline(text, size, weight, width, spread)
    if room and long > room:
        words, long = outline(text, size * room / long, weight, width, spread)
    x -= {"start": 0, "middle": long / 2, "end": long}[anchor]
    if each:
        body = "".join(f'<g transform="translate({x + at:.1f} {y:.1f})"><path d="{d}"{each(i)}/></g>' for i, (d, at) in enumerate(words))
    else:
        body = "".join(f'<path transform="translate({x + at:.1f} {y:.1f})" d="{d}"/>' for d, at in words)
    return f'<g fill="{fill}"{extra}>{body}</g>'


# --- Time ----------------------------------------------------------------------------------------------------------
class Film:
    """One loop. Everything that comes and goes gets its own short piece of CSS."""

    def __init__(self, seconds: float):
        self.long, self.css, self.n = seconds, [], 0

    def moves(self, points: list[tuple[float, str]], still: str = "", ease: str = "ease-in-out") -> str:
        """points: (second, css). still: what it looks like without motion."""
        self.n += 1
        frames = "".join(f"{max(0, min(100, t / self.long * 100)):.2f}%{{{css}}}" for t, css in points)
        self.css.append(f"@keyframes k{self.n}{{{frames}}}.k{self.n}{{{still + ';' if still else ''}animation:k{self.n} {self.long}s {ease} infinite}}")
        return f"k{self.n}"

    def seen(self, *spans: tuple[float, float], still: bool = False, fade: float = 0.3, low: float = 0, high: float = 1) -> str:
        points = [(0.0, f"opacity:{high if spans[0][0] <= 0 else low}")]
        for a, b in spans:
            if a > 0:
                points += [(a, f"opacity:{low}"), (a + fade, f"opacity:{high}")]
            points += [(b, f"opacity:{high}")] + ([(min(self.long, b + fade), f"opacity:{low}")] if b < self.long else [])
        points.append((self.long, f"opacity:{high if spans[-1][1] >= self.long else low}"))
        return self.moves(points, f"opacity:{high if still else low}")

    def turn(self, seconds: float) -> str:
        self.n += 1
        self.css.append(f".k{self.n}{{animation:turn {abs(seconds)}s linear infinite{' reverse' if seconds < 0 else ''}}}")
        return f"k{self.n}"

    def style(self) -> str:
        return ("<style>@keyframes turn{to{transform:rotate(360deg)}}@keyframes beat{0%,100%{transform:scale(.95)}22%{transform:scale(1.05)}41%{transform:scale(.98)}63%{transform:scale(1.07)}82%{transform:scale(.97)}}"
                ".beat{animation:beat 1.5s ease-in-out infinite}" + "".join(self.css) + "@media(prefers-reduced-motion:reduce){*{animation:none!important}}</style>")


# --- Shapes of her window ------------------------------------------------------------------------------------------
def spot(r: float, a: float) -> str:
    return f"{math.cos(a) * r:.1f} {math.sin(a) * r:.1f}"


def arc(r: float, start: float, long: float, colour: str, width: float, extra: str = "") -> str:
    return f'<path d="M{spot(r, start)}A{r} {r} 0 {int(long > math.pi)} 1 {spot(r, start + long)}" fill="none" stroke="{colour}" stroke-width="{width}"{extra}/>'


def light(name: str, colour: str, strength: float, inner: float = 0) -> str:
    return f'<radialGradient id="{name}"><stop offset="{inner}" stop-color="{colour}" stop-opacity="{strength}"/><stop offset="1" stop-color="{colour}" stop-opacity="0"/></radialGradient>'


DEFS = (light("teal", "#1AA4C2", .7) + light("blue", "#405CD6", .66) + light("deep", "#0E4660", .85) + light("warm", "#FFB547", .4) + light("rose", "#FF7A86", .42) + light("cool", "#5FE3F2", .36)
        + '<linearGradient id="pane" x1="0" y1="0" x2=".7" y2="1"><stop offset="0" stop-color="#EBFAFF" stop-opacity=".15"/><stop offset=".45" stop-color="#EBFAFF" stop-opacity=".025"/><stop offset="1" stop-color="#EBFAFF" stop-opacity=".06"/></linearGradient>'
        '<linearGradient id="rim" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#EBFAFF" stop-opacity=".55"/><stop offset=".3" stop-color="#D7F3FF" stop-opacity=".2"/><stop offset="1" stop-color="#D7F3FF" stop-opacity=".16"/></linearGradient>'
        '<radialGradient id="shine" cx=".42" cy=".04" r=".9"><stop offset="0" stop-color="#fff" stop-opacity=".42"/><stop offset=".26" stop-color="#D7F4FF" stop-opacity=".13"/><stop offset=".6" stop-color="#C8F0FF" stop-opacity=".02"/></radialGradient>'
        '<pattern id="dots" width="28" height="28" patternUnits="userSpaceOnUse"><circle cx="14" cy="14" r="1" fill="#AAE6FF" fill-opacity=".15"/></pattern>')


def glass(x: float, y: float, w: float, h: float, r: float = 22, extra: str = "") -> str:
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="url(#pane)" stroke="url(#rim)" stroke-width="1.3"{extra}/>'


def sheet(w: int, h: int, title: str, story: str, film: Film, body: str, lights: list[tuple[str, float, float, float, float]], centre: tuple[float, float] | None = None) -> str:
    """The dark sheet with her lights, the dots and, around the middle, the wide circles."""
    glow = "".join(f'<ellipse cx="{x}" cy="{y}" rx="{rx}" ry="{ry}" fill="url(#{name})"/>' for name, x, y, rx, ry in lights)
    rings = "".join(f'<circle cx="{centre[0]}" cy="{centre[1]}" r="{r}" fill="none" stroke="#AAE6FF" stroke-opacity=".07"/>' for r in range(330, 1100, 145)) if centre else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-labelledby="t d"><title id="t">{title}</title><desc id="d">{story}</desc>{film.style()}'
            f'<defs>{DEFS}<clipPath id="sheet"><rect width="{w}" height="{h}" rx="26"/></clipPath></defs><g clip-path="url(#sheet)"><rect width="{w}" height="{h}" fill="{VOID}"/>{glow}{rings}<rect width="{w}" height="{h}" fill="url(#dots)"/>{body}</g></svg>\n')


def wave(lobes: int, push: float) -> str:
    points = [spot(124 + push * (.5 + .5 * math.sin(lobes * i / 96 * TURN)), i / 96 * TURN) for i in range(96)]
    return "M" + "L".join(points) + "Z"


def dial(film: Film, x: float, y: float, size: float, friday: float, moods: dict[str, list[tuple[float, float]]], words: list[tuple[str, list[tuple[float, float]]]], still: str) -> str:
    """Her dial. friday: where on the ring that day sits. moods: when she is awake, listening, working, asking and speaking."""
    ticks = "".join(f"M{spot(250, TOP + i / 60 * TURN)}L{spot(243 if i % 5 else 238, TOP + i / 60 * TURN)}" for i in range(60))
    out = [f'<path d="{ticks}" stroke="#BEEBFA" stroke-opacity=".25" stroke-width="1.6"/>', f'<path class="{film.seen(*moods["awake"], still=True, fade=.7)}" d="{ticks}" stroke="{CYAN}" stroke-width="2.6"/>',
           f'<g class="{film.turn(-48)}"><circle r="233" fill="none" stroke="#B2E2F4" stroke-opacity=".26" stroke-width="3" stroke-dasharray="2 5"/>' + "".join(arc(233, i * TURN / 3, .34, "#96D6EA", 3, ' stroke-opacity=".5"') for i in range(3)) + "</g>"]
    part = TURN / 7
    for i, day in enumerate(("Fri", "Sat", "Sun", "Mon", "Tue", "Wed", "Thu")):
        a, own = friday + i * part, i == 0
        if own:
            out.append(arc(214, a - part / 2 + .05, part - .1, AMBER, 30, ' stroke-opacity=".13"'))
        out.append(arc(214, a - part / 2 + .05, part - .1, AMBER if own else "#96D6EA", 15 if own else 1.7, "" if own else ' stroke-opacity=".5"'))
        px, py = math.cos(a) * 186, math.sin(a) * 186
        out.append(write(day, px, py + 6, 18, AMBER if own else DIM, 600 if own else 500, anchor="middle"))
    for name, colour in (("listening", CYAN), ("working", AMBER), ("asking", CORAL)):
        c = film.seen(*moods[name], still=still == name)
        out.append(f'<g class="{c}"><circle r="135" fill="{colour}" fill-opacity=".07" stroke="{colour}" stroke-width="2.4"/><circle r="135" fill="none" stroke="{colour}" stroke-opacity=".16" stroke-width="10"/></g>')
    out.append(f'<g class="{film.seen(*moods["speaking"], still=still == "speaking")}"><g class="beat">' + "".join(
        f'<g class="{film.turn(t)}"><path d="{wave(n, p)}" fill="#CDF7FF" fill-opacity="{f}" stroke="#CDF7FF" stroke-opacity="{o}" stroke-width="{w}"/></g>' for n, p, t, f, o, w in ((8, 18, -17, 0, .35, 1.5), (6, 25, 13, 0, .55, 1.5), (5, 31, -9, .08, 1, 2.6))) + "</g></g>")
    out.append(f'<g class="{film.turn(30)}">{arc(121, 1, .9, CYAN, 3)}{arc(121, 2.6, .5, CYAN, 3)}</g><g class="{film.turn(-42)}">{arc(114, -1.5, 1.7, CYAN, 1.6)}{arc(114, .9, .35, CYAN, 1.6)}</g>')
    out.append(f'<g class="{film.seen(*moods["working"])}"><g class="{film.turn(2.6)}">{arc(125, 0, 1.5, AMBER, 5)}{arc(125, math.pi, .7, AMBER, 5)}</g></g>')
    out.append('<circle r="107" fill="#041825" fill-opacity=".5"/><clipPath id="ball"><circle r="107"/></clipPath><g clip-path="url(#ball)">')
    for name, glow in (("listening", "cool"), ("speaking", "cool"), ("working", "warm"), ("asking", "rose")):
        out.append(f'<circle class="{film.seen(*moods[name], still=still == name)}" cy="107" r="135" fill="url(#{glow})"/>')
    out.append('</g><circle r="107" fill="url(#shine)" stroke="#E8FAFF" stroke-opacity=".42" stroke-width="1.2"/>')
    for i, (word, spans) in enumerate(words):
        number = word.isdigit()
        out.append(write(word, 0, 34 if number else 10, 94 if number else 31, CORAL if number else ICE, 600 if number else 500, 80 if number else 96, "middle", extra=f' class="{film.seen(*spans, still=word.lower() == still)}"'))
    return f'<g transform="translate({x} {y}) scale({size})"><g class="{film.seen(*moods["awake"], still=True, fade=.7, low=.5)}">{"".join(out)}</g></g>'


# --- 1. The top of the page: a conversation with her ---------------------------------------------------------------
STORY = "Someone says: Wake up Friday. She answers: I'm up, Boss. They ask her in Hinglish to play Kesariya on YouTube, and she plays it. They ask her to email Ravi, she shows the number 47, they read it out and she sends it. They say: Bye bye Friday, and she goes dark."


def talk(film: Film, x: float, y: float, w: float, size: float) -> str:
    """What you say appears word by word, as she hears it. Her answer comes whole."""
    out = [glass(x, y, w, size * 5.4, 24)]
    lines = [("“Wake up Friday”", 0.7, 4.4, 1), ("I'm up, Boss.", 2.3, 4.4, 2), ("“YouTube pe Kesariya chalao”", 5.1, 10.3, 1), ("Playing Kesariya on YouTube.", 8.1, 10.3, 2),
             ("“Email Ravi that I'll be late”", 11.0, 14.8, 1), ("Read me the number and it goes out.", 12.9, 17.6, 2), ("“Forty-seven”", 15.2, 18.6, 1), ("Sent.", 17.9, 18.6, 2), ("“Bye bye Friday”", 19.3, 23.2, 1), ("Goodbye, Boss. Take care!", 20.8, 23.2, 2)]
    for text, start, end, row in lines:
        first = start < 4
        if row == 1:
            words = lambda i, start=start, end=end, first=first: f' class="{film.seen((start + i * .24, end), still=first, fade=.16)}"'
            out.append(write(text, x + size * 1.1, y + size * 2.05, size, DIM, 400, room=w - size * 2.2, each=words))
        else:
            out.append(write(text, x + size * 1.1, y + size * 3.9, size * 1.2, ICE, 500, room=w - size * 2.2, extra=f' class="{film.seen((start, end), still=first, fade=.25)}"'))
    return "".join(out)


def hero(tall: bool) -> str:
    film = Film(24)
    moods = {"awake": [(1.4, 22.6)], "listening": [(1.5, 2.2), (4.3, 6.5), (10.2, 12.6), (18.5, 20.6)], "working": [(6.5, 8.0), (16.3, 17.7)], "asking": [(12.7, 16.2)], "speaking": [(2.3, 4.2), (8.1, 10.1), (17.8, 18.4), (20.7, 22.4)]}
    words = [("Asleep", [(0, 1.3), (22.7, 24)]), ("Listening", moods["listening"]), ("Working", moods["working"]), ("47", moods["asking"]), ("Speaking", moods["speaking"])]
    tag = "The one day of the week that answers back."
    if tall:
        name, long = outline("FRIDAY", 168, 200, 112, 6)
        size = 168 * 590 / long
        body = (write("FRIDAY", 360, 176, size, ICE, 200, 112, "middle", 6 * size / 168) + f'<path d="M65 216H346l14 14l14-14H655M360 230V262" fill="none" stroke="{AMBER}" stroke-opacity=".75" stroke-width="1.8"/><path d="M360 256l7 7l-7 7l-7-7z" fill="{AMBER}"/>'
                + dial(film, 360, 522, .99, TOP, moods, words, "speaking") + write(tag, 360, 836, 33, DIM, 400, anchor="middle", room=600) + talk(film, 48, 872, 624, 34))
        return sheet(720, 1096, "FRIDAY, a voice assistant that lives on your laptop", STORY, film, body, [("teal", 20, 250, 420, 420), ("blue", 720, 980, 480, 420), ("deep", 360, 520, 520, 520)], (360, 522))
    name, long = outline("FRIDAY", 168, 200, 112, 6)
    size = 168 * 572 / long
    body = (write("FRIDAY", 51, 226, size, ICE, 200, 112, spread=6 * size / 168) + f'<path d="M66 266H640l34 34H694" fill="none" stroke="{AMBER}" stroke-opacity=".75" stroke-width="1.8"/><path d="M696 293l7 7l-7 7l-7-7z" fill="{AMBER}"/>'
            + dial(film, 966, 300, 1.02, math.pi, moods, words, "speaking") + write(tag, 66, 322, 30, DIM, 400, room=560) + talk(film, 64, 374, 560, 29))
    return sheet(1280, 600, "FRIDAY, a voice assistant that lives on your laptop", STORY, film, body, [("teal", 30, 60, 470, 380), ("blue", 1270, 560, 470, 380), ("deep", 966, 300, 560, 460)], (966, 300))


# --- 2. A day, as the sound of it ----------------------------------------------------------------------------------
def day() -> str:
    film = Film(16)
    left, right, middle = 70, 1210, 214
    at = lambda hour: left + (hour - 6) / 18 * (right - left)
    passes = lambda hour: 1 + (hour - 6) / 18 * 13
    out = [f'<path d="M{left} {middle}H{right}" stroke="#BEEBFA" stroke-opacity=".22"/>']
    for i in range(73):
        x = left + i / 72 * (right - left)
        out.append(f'<path d="M{x:.1f} 362v{16 if i % 12 == 0 else 7}" stroke="#BEEBFA" stroke-opacity="{.6 if i % 12 == 0 else .25}" stroke-width="1.6"/>')
    for hour, word in ((6, "6 am"), (9, "9 am"), (12, "noon"), (15, "3 pm"), (18, "6 pm"), (21, "9 pm"), (24, "midnight")):
        out.append(write(word, at(hour), 411, 23, DIM, 400, anchor={6: "start", 24: "end"}.get(hour, "middle")))
    # who speaks: y = you, f = Friday, s = Friday, by herself
    for hour, label, up, who in ((7.6, "Good morning", True, "yffffff"), (10.4, "Class in 10 minutes", False, "sss"), (13.1, "Read my mails", True, "yyfffff"), (16.3, "Write my essay", False, "yyyf"), (18.6, "Push it to GitHub", True, "yyfyf"), (22.7, "Bye bye Friday", False, "yf")):
        t, x = passes(hour), at(hour) - len(who) * 3 * 4
        lit = film.moves([(0, "transform:scaleY(.45);opacity:.5"), (t - .35, "transform:scaleY(.45);opacity:.5"), (t, "transform:scaleY(1.12);opacity:1"), (t + .3, "transform:scaleY(.86);opacity:1"), (t + .6, "transform:scaleY(1);opacity:1"), (14.6, "transform:scaleY(1);opacity:1"), (15.6, "transform:scaleY(.45);opacity:.5"), (16, "transform:scaleY(.45);opacity:.5")])
        bars = []
        for i in range(len(who) * 3):
            tall = 24 + 62 * abs(math.sin(i * 1.9 + hour * 3)) * math.sin((i + .8) / (len(who) * 3 + .6) * math.pi) ** .5
            bars.append(f'<rect x="{x + i * 8:.1f}" y="{-tall:.1f}" width="4.4" height="{2 * tall:.1f}" rx="2.2" fill="{dict(y=DIM, f=CYAN, s=AMBER)[who[i // 3]]}"/>')
        out.append(f'<g transform="translate(0 {middle})"><g class="{lit}">{"".join(bars)}</g></g>')
        ly = 78 if up else 338
        out.append(write(f"“{label}”" if who[0] == "y" else label, min(max(at(hour), 160), 1100), ly, 28, AMBER if who[0] == "s" else ICE, 500, anchor="middle", extra=f' class="{film.seen((t - .1, 14.6), still=True, low=.45)}"'))
    go = film.moves([(0, "transform:translateX(0);opacity:0"), (.9, "transform:translateX(0);opacity:0"), (1.2, "transform:translateX(17px);opacity:1"), (13.8, "transform:translateX(1122px);opacity:1"), (14.2, f"transform:translateX({right - left}px);opacity:0"), (16, f"transform:translateX({right - left}px);opacity:0")], "opacity:0", "linear")
    out.append(f'<g class="{go}"><ellipse cx="{left}" cy="{middle}" rx="70" ry="130" fill="url(#cool)"/><path d="M{left} 104V354" stroke="{ICE}" stroke-opacity=".8" stroke-width="1.6"/><path d="M{left} 346l7 8l-7 8l-7-8z" fill="{ICE}"/></g>')
    x = 70
    for colour, word in ((DIM, "you speak"), (CYAN, "she answers"), (AMBER, "she speaks up by herself")):
        out.append(f'<rect x="{x}" y="458" width="4.4" height="22" rx="2.2" fill="{colour}"/><rect x="{x + 8}" y="452" width="4.4" height="34" rx="2.2" fill="{colour}"/>' + write(word, x + 24, 477, 25, DIM))
        x += 24 + outline(word, 25)[1] + 44
    out.append(write("The rest of the day she is silent.", 1210, 477, 25, ICE, 400, anchor="end"))
    return sheet(1280, 520, "A day with Friday, drawn as sound", "A line from six in the morning to midnight. It is flat, except for six short bursts: Good morning, Class in 10 minutes, Read my mails, Write my essay, Push it to GitHub, and Bye bye Friday.", film, "".join(out), [("deep", 380, 210, 560, 300), ("teal", 30, 20, 360, 260), ("blue", 1270, 480, 460, 300)])


# --- 3. The way of one sentence ------------------------------------------------------------------------------------
def journey() -> str:
    film = Film(12)
    out = [glass(48, 48, 836, 404, 26), '<path d="M14 470H918l-26 26H40z" fill="url(#pane)" stroke="url(#rim)" stroke-width="1.3"/>', write("Your laptop", 82, 100, 27, DIM, 500)]
    stops = [(150, "You speak"), (376, "It becomes text"), (602, "Allowed?"), (796, "Done")]
    y = 218
    out.append(f'<path d="M150 {y}H796" stroke="#BEEBFA" stroke-opacity=".3" stroke-width="1.6" stroke-dasharray="3 7"/><path d="M376 {y}C376 128 480 118 620 118H1010" fill="none" stroke="{AMBER}" stroke-opacity=".5" stroke-width="1.6" stroke-dasharray="3 7"/><path d="M1010 336H700C620 336 602 310 602 {y}" fill="none" stroke="{AMBER}" stroke-opacity=".5" stroke-width="1.6" stroke-dasharray="3 7"/>')
    lit = lambda a, b: film.seen((a, b), still=True, low=0, fade=.25)
    icons = {"You speak": "".join(f'<rect x="{-22 + i * 9}" y="{-h}" width="5" height="{2 * h}" rx="2.5" fill="{ICE}"/>' for i, h in enumerate((8, 18, 26, 14, 20))),
             "It becomes text": f'<path d="M-20 -13H20M-20 0H12M-20 13H18" stroke="{ICE}" stroke-width="4" stroke-linecap="round"/>',
             "Allowed?": f'<path d="M0 -23L20 -15V1C20 14 10 21 0 25C-10 21 -20 14 -20 1V-15Z" fill="none" stroke="{ICE}" stroke-width="3.4" stroke-linejoin="round"/><path d="M-8 1l6 6l11 -12" fill="none" stroke="{ICE}" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"/>',
             "Done": f'<path d="M-15 1l10 11l20 -23" fill="none" stroke="{ICE}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>'}
    times = {"You speak": (.4, 2.2), "It becomes text": (1.8, 4.4), "Allowed?": (7.6, 9.6), "Done": (9.6, 11.4)}
    for x, word in stops:
        a, b = times[word]
        out.append(f'<g transform="translate({x} {y})"><circle r="50" fill="#06202F"/><circle r="50" fill="url(#shine)" stroke="#E8FAFF" stroke-opacity=".35" stroke-width="1.2"/><circle class="{lit(a, b)}" r="56" fill="url(#cool)" stroke="{CYAN}" stroke-width="2.6"/>{icons[word]}</g>' + write(word, x, y + 92, 27, ICE, 500, anchor="middle"))
    # what never leaves
    x = 82
    for word in ("your voice", "your inbox", "your calendar", "your screen"):
        long = outline(word, 26)[1]
        out.append(f'<rect x="{x}" y="376" width="{long + 44:.0f}" height="46" rx="23" fill="#EBFAFF" fill-opacity=".05" stroke="{CYAN}" stroke-opacity=".45" stroke-width="1.3"/>' + write(word, x + 22, 408, 26, ICE))
        x += long + 44 + 14
    out.append(write("These stay inside", 82, 360, 24, CYAN, 500))
    # the online brain
    out.append(f'<g transform="translate(1100 226)"><circle r="150" fill="url(#warm)"/><circle r="104" fill="#1B1609" fill-opacity=".55"/><circle r="104" fill="url(#shine)" stroke="#FFE9C4" stroke-opacity=".5" stroke-width="1.2"/><g class="{film.turn(24)}">{arc(118, 0, 1.4, AMBER, 3)}{arc(118, 2.6, .6, AMBER, 3)}</g><g class="{film.seen((4.6, 7.0), still=False)}"><g class="{film.turn(1.8)}">{arc(118, 0, 1.9, AMBER, 6)}</g></g>'
               + write("Online brain", 0, -4, 28, ICE, 500, 94, "middle") + write("thinks, can't act", 0, 28, 22, DIM, anchor="middle") + "</g>" + write("Groq, Nvidia or Claude", 1100, 412, 25, AMBER, 500, anchor="middle") + write("Offline, a brain inside does this.", 1090, 452, 22, DIM, anchor="middle"))
    # the text that travels, with the secret part blanked out
    slip = f'<rect x="-66" y="-19" width="132" height="38" rx="10" fill="#0B2B3B" stroke="{AMBER}" stroke-width="1.6"/><path d="M-50 0H-22M34 0H50" stroke="{ICE}" stroke-width="5" stroke-linecap="round"/><rect x="-12" y="-9" width="36" height="18" rx="3" fill="{CORAL}"/>'
    out.append(f'<g class="{film.moves([(0, "transform:translate(400px,118px);opacity:0"), (2.6, "transform:translate(400px,150px);opacity:0"), (3.0, "transform:translate(470px,122px);opacity:1"), (3.3, "transform:translate(560px,118px);opacity:1"), (4.4, "transform:translate(900px,118px);opacity:1"), (4.9, "transform:translate(1010px,150px);opacity:0"), (12, "transform:translate(1010px,150px);opacity:0")], "transform:translate(690px,118px)", "linear")}">{slip}</g>')
    plan = f'<circle r="13" fill="{AMBER}"/><circle r="22" fill="{AMBER}" fill-opacity=".2"/>'
    out.append(f'<g class="{film.moves([(0, "transform:translate(1010px,336px);opacity:0"), (6.7, "transform:translate(1010px,336px);opacity:0"), (7.0, "transform:translate(930px,336px);opacity:1"), (7.7, "transform:translate(700px,336px);opacity:1"), (8.0, "transform:translate(622px,300px);opacity:1"), (8.2, "transform:translate(602px,250px);opacity:0"), (12, "transform:translate(602px,250px);opacity:0")], "opacity:0", "linear")}">{plan}</g>')
    own = f'<circle r="11" fill="{CYAN}"/><circle r="20" fill="{CYAN}" fill-opacity=".2"/>'
    out.append(f'<g class="{film.moves([(0, f"transform:translate(206px,{y}px);opacity:0"), (1.0, f"transform:translate(206px,{y}px);opacity:0"), (1.2, f"transform:translate(230px,{y}px);opacity:1"), (1.7, f"transform:translate(305px,{y}px);opacity:1"), (1.9, f"transform:translate(322px,{y}px);opacity:0"), (9.1, f"transform:translate(658px,{y}px);opacity:0"), (9.3, f"transform:translate(676px,{y}px);opacity:1"), (9.7, f"transform:translate(722px,{y}px);opacity:1"), (9.9, f"transform:translate(738px,{y}px);opacity:0"), (12, f"transform:translate(738px,{y}px);opacity:0")], "opacity:0", "linear")}">{own}</g>')
    return sheet(1280, 520, "The way of one sentence", "You speak. On your laptop it becomes text. Only that text, with anything secret blanked out, goes to an online brain, which can think but not act. Its plan comes back, your laptop checks whether it is allowed, and then it is done. Your voice, inbox, calendar and screen stay on the laptop.", film, "".join(out), [("deep", 440, 240, 600, 340), ("teal", 20, 20, 380, 300), ("blue", 640, 540, 520, 200)])


# --- 4. Three doors ------------------------------------------------------------------------------------------------
def doors() -> str:
    film = Film(10)
    out = []
    for i, (ask, key, then, colour, opens) in enumerate((("“Play Kesariya”", "", "She just does it", CYAN, .9), ("“Open Chrome”", "Yes", "She needs your yes", AMBER, 3.0), ("“Email Ravi”", "47", "She needs the number", CORAL, 5.6))):
        y, start = 92 + i * 128, opens - .7
        out.append(glass(48, y - 52, 1184, 104, 26) + write(ask, 86, y + 11, 33, ICE, 500) + f'<path d="M400 {y}H760" stroke="{colour}" stroke-opacity=".4" stroke-width="1.6" stroke-dasharray="3 7"/>' + write(then, 1194, y + 11, 31, colour, 500, anchor="end"))
        wait = 0 if not key else 1.5
        if key:
            up = film.moves([(0, "transform:translateY(0)"), (opens + wait, "transform:translateY(0)"), (opens + wait + .35, "transform:translateY(-34px)"), (9.0, "transform:translateY(-34px)"), (9.4, "transform:translateY(0)"), (10, "transform:translateY(0)")])
            down = film.moves([(0, "transform:translateY(0)"), (opens + wait, "transform:translateY(0)"), (opens + wait + .35, "transform:translateY(34px)"), (9.0, "transform:translateY(34px)"), (9.4, "transform:translateY(0)"), (10, "transform:translateY(0)")])
            out.append(f'<clipPath id="way{i}"><rect x="560" y="{y - 51}" width="60" height="102"/></clipPath><g clip-path="url(#way{i})"><rect class="{up}" x="584" y="{y - 46}" width="12" height="45" rx="5" fill="{colour}"/><rect class="{down}" x="584" y="{y + 1}" width="12" height="45" rx="5" fill="{colour}"/></g>')
            out.append(f'<g class="{film.seen((opens + .35, opens + wait + 1.0), still=True, fade=.2)}"><rect x="478" y="{y - 27}" width="88" height="54" rx="27" fill="#06202F" stroke="{colour}" stroke-width="1.8"/>' + write(key, 522, y + 11, 31, colour, 600, anchor="middle") + "</g>")
        path = [(0, "transform:translateX(0);opacity:0"), (start, "transform:translateX(0);opacity:0"), (start + .2, "transform:translateX(12px);opacity:1")]
        if key:
            path += [(opens, "transform:translateX(42px);opacity:1"), (opens + wait + .3, "transform:translateX(42px);opacity:1")]
        path += [(opens + wait + 1.2, "transform:translateX(346px);opacity:1"), (9.0, "transform:translateX(346px);opacity:1"), (9.4, "transform:translateX(346px);opacity:0"), (10, "transform:translateX(346px);opacity:0")]
        done = film.seen((opens + wait + 1.15, 9.0), still=True, fade=.2)
        out.append(f'<g transform="translate(414 {y})"><g class="{film.moves(path, "transform:translateX(346px)")}"><circle r="22" fill="{colour}" fill-opacity=".2"/><circle r="13" fill="{colour}"/></g></g><g class="{done}"><circle cx="760" cy="{y}" r="22" fill="{colour}"/><path d="M750 {y + 1}l7 8l14 -16" fill="none" stroke="{VOID}" stroke-width="4.4" stroke-linecap="round" stroke-linejoin="round"/></g>')
    return sheet(1280, 440, "Three doors", "Play Kesariya goes straight through. Open Chrome waits at a door until you say yes. Email Ravi waits until you read out the number on the screen, 47.", film, "".join(out), [("teal", 0, 0, 480, 300), ("blue", 1280, 440, 480, 320), ("deep", 600, 230, 620, 300)])


# --- 5. The end of the page ----------------------------------------------------------------------------------------
def goodbye() -> str:
    film = Film(9)
    ticks = "".join(f"M{spot(250, TOP + i / 60 * TURN)}L{spot(243 if i % 5 else 238, TOP + i / 60 * TURN)}" for i in range(60))
    down = film.moves([(0, "transform:translateY(34px)"), (3.4, "transform:translateY(34px)"), (7.4, "transform:translateY(300px)"), (8.3, "transform:translateY(300px)"), (8.31, "transform:translateY(300px)"), (9, "transform:translateY(34px)")], "transform:translateY(34px)")
    sun = (f'<circle r="330" fill="url(#warm)"/><path d="{ticks}" stroke="{AMBER}" stroke-width="2.4"/><g class="{film.turn(-60)}"><circle r="226" fill="none" stroke="#FFDCA8" stroke-opacity=".4" stroke-width="3" stroke-dasharray="2 5"/></g>{arc(204, TOP - .45, .9, AMBER, 14)}'
           f'<circle r="150" fill="#1B1609" fill-opacity=".6"/><circle r="150" fill="url(#shine)" stroke="#FFE9C4" stroke-opacity=".55" stroke-width="1.4"/>')
    lines = "".join(f'<path d="M{640 - w} {236 + i * 13}H{640 + w}" stroke="{AMBER}" stroke-opacity="{.5 - i * .07:.2f}" stroke-width="2" stroke-linecap="round"/>' for i, w in enumerate((300, 214, 246, 150, 92, 40)))
    body = (f'<clipPath id="sky"><rect width="1280" height="222"/></clipPath><g clip-path="url(#sky)"><g transform="translate(640 222) scale(.8)"><g class="{down}">{sun}</g></g></g><path d="M0 222H1280" stroke="#FFE9C4" stroke-opacity=".5" stroke-width="1.4"/><g class="{film.seen((0, 5.2), still=True, fade=1.6, low=.12)}">{lines}</g>'
            + write("“Bye bye Friday”", 76, 124, 34, DIM, each=lambda i: f' class="{film.seen((.8 + i * .3, 8.2), still=True, fade=.2)}"') + write("Goodbye, Boss. Take care!", 1204, 124, 34, ICE, 500, anchor="end", extra=f' class="{film.seen((2.4, 8.2), still=True)}"'))
    return sheet(1280, 316, "Bye bye Friday", "Someone says: Bye bye Friday. She answers: Goodbye, Boss. Take care! Her dial goes down behind the horizon like the sun.", film, body, [("deep", 640, 200, 700, 260), ("blue", 1280, 316, 420, 220), ("teal", 0, 0, 400, 240)])


# --- 6. The button to her voice ------------------------------------------------------------------------------------
def button() -> str:
    film = Film(2)
    bars = []
    for i, h in enumerate((9, 17, 24, 13, 20, 10)):
        c = film.moves([(0, "transform:scaleY(1)"), (.5 + i % 3 * .2, "transform:scaleY(.4)"), (1.2 + i % 2 * .2, "transform:scaleY(1.15)"), (2, "transform:scaleY(1)")])
        bars.append(f'<g transform="translate({34 + i * 9} 38)"><rect class="{c}" y="{-h}" width="5" height="{2 * h}" rx="2.5" fill="{AMBER}"/></g>')
    word = write("Hear her voice", 104, 48, 30, ICE, 500)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 76" width="320" height="76" role="img" aria-label="Hear her voice">{film.style()}<defs>{DEFS}</defs><rect x="1" y="1" width="318" height="74" rx="37" fill="#06202F"/>{glass(1, 1, 318, 74, 37)}{"".join(bars)}{word}</svg>\n')


if __name__ == "__main__":
    for name, picture in (("wake-up", hero(False)), ("wake-up-tall", hero(True)), ("day", day()), ("journey", journey()), ("doors", doors()), ("goodbye", goodbye()), ("voice", button())):
        (HERE / f"{name}.svg").write_bytes(picture.encode())
        print(f"{name}.svg  {len(picture) / 1024:.0f} KB")
