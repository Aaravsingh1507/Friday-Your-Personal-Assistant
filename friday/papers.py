"""Longer work she does alone: looks things up and writes a Word document while you do something else.

The brain that writes has no tools, so nothing it reads on the web can make her do anything. The
text goes into a new file in her workspace and nowhere else, and she never replaces an old one."""
from __future__ import annotations

import asyncio
import json
import re
import zipfile
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Callable
from xml.sax.saxutils import escape

from .brains import BrainError
from .config import WORKSPACE
from .policy import Plan, Result, Risk
from .tools import Context, choice, free_name, tool

ON_THE_WEB = {"report": 5, "essay": 4, "article": 4, "notes": 5}  # kind: how many parts at most. The others are written in one go
KINDS = (*ON_THE_WEB, "speech", "letter", "story")
LONG = {"letter": "80 to 200 words, laid out like a real letter with greeting and closing", "speech": "300 to 450 words, easy to say out loud", "story": "400 to 700 words"}
MADE_UP = {"letter": "Use only the reasons, people and facts they gave you, and add none, even if that makes it shorter. "}
PLAN = {"type": "object", "properties": {"title": {"type": "string"}, "parts": {"type": "array", "items": {"type": "string"}}}, "required": ["title", "parts"], "additionalProperties": False}
USUAL = {"report": ["Introduction", "How it works", "Where it is used", "Problems and limits", "Conclusion"], "notes": ["The basics", "Key ideas", "Examples", "What to remember"]}


async def _patiently(ask: Callable, tries: int = 4) -> str:
    """The free plans allow only so much in a minute. Nobody is waiting, so she does."""
    for left in reversed(range(tries)):
        try:
            return await ask()
        except BrainError as exc:
            if not left or exc.why != "limit" or exc.wait > 120:
                raise
            await asyncio.sleep(max(5, exc.wait + 1))
    return ""


async def _write(ctx: Context, prompt: str) -> str:
    reply = await ctx.brains.chat([{"role": "user", "content": prompt}], [], lambda piece: None)  # type: ignore[attr-defined]
    return reply["content"]


async def _look_up(ctx: Context, prompt: str) -> tuple[str, bool]:
    """(the text, does it come from the web)"""
    if ctx.brains.online:  # type: ignore[attr-defined]
        try:
            if text := (await _patiently(lambda: ctx.brains.search(prompt))).strip():  # type: ignore[attr-defined]
                return text, True
        except BrainError:
            pass
    return await _patiently(lambda: _write(ctx, prompt)), False


def tidy(text: str) -> tuple[str, list[str]]:
    """Plain paragraphs, and the names of the sources."""
    text = re.sub(r"【[^】]*】|\[\d+\]|\*\*|__|`", "", text)
    text = re.sub(r"\[([^\]]+)\]\(https?://[^)]*\)", r"\1", text)
    text, *rest = re.split(r"\n\s*(?:#+\s*)?Sources?\s*:", text, maxsplit=1, flags=re.I)
    names = [re.sub(r"^https?://(?:www\.)?|/.*$", "", s.strip(" -•.\t")) for s in re.split(r"[,;\n]", rest[0])] if rest else []
    lines = [re.sub(r"^#+\s*", "", line).strip() for line in text.splitlines()]
    return "\n".join(re.sub(r"^[*•–-]\s+", "- ", line) for line in lines if line), [n[:60] for n in names if 2 < len(n)]


async def compose(ctx: Context, topic: str, kind: str, tell: Callable[[str], None]) -> tuple[Path, str]:
    name, now = ctx.settings.user_name, datetime.now()
    title, parts = topic[:1].upper() + topic[1:80], []
    if kind in ON_THE_WEB:
        tell("planning it")
        try:
            plan = json.loads(await _patiently(lambda: ctx.brains.ask_json(  # type: ignore[attr-defined]
                f"Plan a clear {kind} for {name}. What they want: {topic[:600]}\nGive a short title, and three to {ON_THE_WEB[kind]} headings for its parts, in a sensible order, without numbers.", PLAN)))
            title, parts = str(plan["title"])[:100].strip() or title, [str(p)[:90].strip() for p in plan["parts"] if str(p).strip()][:ON_THE_WEB[kind]]
        except (BrainError, ValueError, KeyError, TypeError):
            pass
        parts = parts or USUAL.get(kind, ["Introduction", "The main points", "Conclusion"])
    written, sources, looked_up = [], [], True
    for i, part in enumerate(parts, 1):
        tell(f"on part {i} of {len(parts)}")
        text, found = await _look_up(ctx, f"Today is {now:%d %B %Y}. You are writing a {kind} called \"{title}\". What was asked for: {topic[:600]}\nIts parts: {'; '.join(parts)}.\n"
                                          f"Search the web, then write only the part \"{part}\", 150 to 250 words, in plain and correct English. Don't repeat what belongs in another part. "
                                          "Use paragraphs, or lines starting with \"- \" for a list. No heading, no tables, no links. Use only facts you found or are sure of, and never make up numbers, quotes or sources. "
                                          "End with one line \"Sources: \" and the names of the websites you used.")
        text, names = tidy(text)
        looked_up &= found
        written.append((part, text))
        sources += [n for n in names if found and n.lower() not in map(str.lower, sources)]
    if not parts:
        tell("writing it")
        text, _ = tidy(await _patiently(lambda: _write(ctx, f"Write a {kind} that {name} will use as their own, so it comes from them and is not addressed to them. What they want: {topic[:1500]}\n"
                                                            f"Begin with one line \"Title: \" and a title of two to six words. Below it, write the whole text, ready to use, {LONG[kind]}, "
                                                            f"in the language they asked for, or else in English. No markdown and no remarks of your own. {MADE_UP.get(kind, '')}Where something only they know is missing, like a name or a date, put what belongs there in square brackets.")))
        head, _, rest = text.partition("\n")
        if rest.strip() and re.match(r"title\s*:", head, re.I) or rest.strip() and len(head) <= 60 and not re.search(r"[,.!?:]$|^(?:dear|respected|to|hello|hi|date|subject)\b", head, re.I):
            title, text = re.sub(r"^title\s*:\s*", "", head, flags=re.I).strip(" .\"'"), rest.strip()
        else:
            title = f"{kind} {now:%d %B}".capitalize()
        written, looked_up = [("", text)], False
    if not any(text for _, text in written):
        raise BrainError("My brains didn't send me any text.")
    if sources:
        written.append(("Sources", "\n".join(f"- {s}" for s in sources[:20])))
    note = f"Written by FRIDAY on {now.day} {now:%B %Y}" + (" from what she found on the web. Check the facts before you rely on them." if looked_up else
                                                            " without looking anything up. Check every fact before you rely on it.")
    name = re.sub(r"[^\w ()-]+", "", title)[:70].strip() or kind
    path = free_name(WORKSPACE / f"{name}.docx")
    with path.open("xb") as fh:
        fh.write(word("" if kind == "letter" else title, note if parts else "", written))  # what you hand to someone says nothing about her
    words = sum(len(text.split()) for _, text in written)
    gaps = "Read it through before you use it. " + ("It has gaps in square brackets for you to fill in. " if not parts and "[" in written[0][1] else "")
    return path, f"Your {kind} is ready: {title}. It has about {round(words, -1 if words < 200 else -2)} words. " + ("I had to write it without the web, so check the facts well. " if parts and not looked_up else "Check the facts before you use it. " if parts else gaps) + "Shall I open it?"


_FIRST = {"Normal": ' w:default="1"'}
STYLES = "".join(f'<w:style w:type="paragraph" w:styleId="{i}"{_FIRST.get(i, "")}><w:name w:val="{n}"/><w:pPr>{p}</w:pPr><w:rPr>{r}</w:rPr></w:style>' for i, n, p, r in (
    ("Normal", "Normal", '<w:spacing w:after="140" w:line="288" w:lineRule="auto"/>', '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Nirmala UI"/><w:sz w:val="23"/>'),
    ("Title", "Title", '<w:spacing w:after="60"/>', '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Nirmala UI"/><w:b/><w:sz w:val="44"/>'),
    ("Heading1", "heading 1", '<w:keepNext/><w:spacing w:before="320" w:after="100"/><w:outlineLvl w:val="0"/>', '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Nirmala UI"/><w:b/><w:color w:val="1F4E79"/><w:sz w:val="30"/>'),
    ("Small", "Small", '<w:spacing w:after="240"/>', '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Nirmala UI"/><w:i/><w:color w:val="666666"/><w:sz w:val="19"/>'),
    ("Point", "Point", '<w:spacing w:after="60"/><w:ind w:left="500" w:hanging="250"/>', '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Nirmala UI"/><w:sz w:val="23"/>')))


def word(title: str, note: str, parts: list[tuple[str, str]]) -> bytes:
    """A Word document. It is a zip file with a few pages of XML in it, so no extra program is needed."""
    def line(text: str, style: str) -> str:
        text = escape(re.sub(r"[^\t\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text))
        return f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'
    body = [line(text, style) for text, style in ((title, "Title"), (note, "Small")) if text]
    for head, text in parts:
        body += [line(head, "Heading1")] if head else []
        body += [line("•  " + t[2:], "Point") if t.startswith("- ") else line(t, "Normal") for t in text.splitlines() if t.strip()]
    space, top = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    kind, link = "application/vnd.openxmlformats-officedocument.wordprocessingml", "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", f'{top}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   f'<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="{kind}.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="{kind}.styles+xml"/></Types>')
        z.writestr("_rels/.rels", f'{top}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{link}/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels", f'{top}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{link}/styles" Target="styles.xml"/></Relationships>')
        z.writestr("word/styles.xml", f"{top}<w:styles {space}>{STYLES}</w:styles>")
        z.writestr("word/document.xml", f'{top}<w:document {space}><w:body>{"".join(body)}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1300" w:right="1300" w:bottom="1300" w:left="1300"/></w:sectPr></w:body></w:document>')
    return out.getvalue()


@tool(Risk.WRITE, "Do a longer piece of work alone while the user does other things: research a topic on the web, or write a report, essay, article, study notes, speech, letter or story, as a Word document. They are told when it is ready.",
      topic="What it is about, with everything they asked for", kind=choice("report for research. What to write", *KINDS))
def write_document(ctx: Context, topic: str, kind: str = "report") -> Plan:
    topic, kind = topic.strip(), kind if kind in KINDS else "report"
    title = f"your {kind} about {topic[:60].rstrip()}"

    async def go() -> Result:
        ctx.work(title, lambda tell: compose(ctx, topic, kind, tell))  # type: ignore[misc]
        return Result(True, f"I'm on it. {'This takes a few minutes' if kind in ON_THE_WEB else 'Give me a minute'}, so carry on with what you were doing. I'll tell you when it's ready.")
    return Plan(f"Write a {kind}: {topic[:80]}", go, [f"A new Word document in {WORKSPACE.name}."])
