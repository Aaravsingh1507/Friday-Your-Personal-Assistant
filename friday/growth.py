"""What went wrong lately, and what would make her better.

She keeps count of what she couldn't do, what failed, when a brain ran out and where her own code broke: fifty short lines
at most, encrypted, and gone after two months. "What should I improve in you?" is answered from that and nothing else, so
every idea has a reason you can check. She never changes her own code or her safety rules. That stays with you: she writes
the ideas into one file that you can hand to whoever works on her."""
from __future__ import annotations

import json
import re
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from .brains import redact
from .config import WORKSPACE
from .learning import SECRET
from .policy import Plan, Result, Risk
from .recent import short, words
from .store import Store
from .tools import Context, tool

KEEP, DAYS = 50, 60
SLOW = 20              # seconds
HINT_EVERY = 7 * 86400
FILE = "Make Friday better.md"
CANT = re.compile(r"\bi(?:'m| am)?\s+(?:can(?:'t|not| not)|not able to|unable to)\s+(?!find|see|tell|say|remember|hear|wait|believe|help but|think|answer|be sure|promise|imagine|reach)"
                  r"|\bi (?:don't|do not) (?:currently |yet )?have (?:a |an |any |the )?(?:tool|way|ability|option|feature|function|access|means)\b|\bnot something i can\b|\bbeyond what i can\b", re.I)
NOT_HERS = re.compile(r"\?\s*$|offline|said no|which one|say it|didn't get|not connected|isn't connected|connect(?:ing)? to|sign(?:ed)? in|left it|one at a time|already", re.I)  # she only needed something from you


@dataclass
class Idea:
    title: str              # what she says
    why: str                # the evidence
    how: str                # for whoever changes her
    weight: float
    seen: list[str] = field(default_factory=list)
    earned: bool = True     # it comes from something that happened, not from a list


def times(n: int) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


class Growth:
    def __init__(self, store: Store, settings):
        self.store, self.s = store, settings
        try:
            self.d = json.loads(store.kept("growth") or "{}")
        except ValueError:
            self.d = {}
        self.about = lambda: SimpleNamespace(setup=[], broken=[])  # what is and isn't set up, filled in by core

    # ------------------------------------------------------------ taking note
    def miss(self, kind: str, what: str, example: str = "") -> None:
        """One more time that something didn't work."""
        if not self.s.learn or SECRET.search(f"{what} {example}"):
            return
        what, example, now = short(redact(what), 140), short(redact(example), 120), time.time()
        misses = [m for m in self.d.get("miss", []) if now - m["last"] < DAYS * 86400]
        mine = words(what)
        same = next((m for m in misses if m["kind"] == kind and (m["what"].lower() == what.lower() or kind == "cant" and mine and len(mine & words(m["what"])) >= max(1, len(mine) * 0.6))), None)
        if same is None:
            same = {"kind": kind, "what": what, "n": 0, "first": now, "days": 0, "last": 0, "ex": []}
            misses.append(same)
        if datetime.fromtimestamp(same["last"]).date() != datetime.fromtimestamp(now).date():
            same["days"] += 1
        same.update(n=same["n"] + 1, last=now, ex=[*[e for e in same["ex"] if e != example], example][-3:] if example else same["ex"])
        self.d["miss"] = sorted(misses, key=lambda m: m["last"])[-KEEP:]
        self._save()

    def failed(self, name: str, reason: str) -> None:
        """A tool that didn't do it. What she only needed from you doesn't count."""
        if not NOT_HERS.search(reason):
            reason = re.sub(r"\"[^\"]*\"|“[^”]*”|(?<!\w)'[^']*'(?!\w)|\S+@\S+|\S+\.[a-z]\w{1,4}\b|\d+|(?<=\bcalled )[^.,;]+|(?<=\bnamed )[^.,;]+", "…", reason)  # names of your files and people are nobody's business
            self.miss("fail", f"{name.replace('_', ' ')}: {reason}")

    def broke(self, exc: BaseException) -> None:
        """An error in her own code: which kind and where, never what was in it."""
        here = [f for f in traceback.extract_tb(exc.__traceback__) if Path(f.filename).parent.name in ("friday", "tests")]
        where = f" in {Path(here[-1].filename).name}, line {here[-1].lineno}, {here[-1].name}" if here else ""
        self.miss("error", f"{type(exc).__name__}{where}")

    def _save(self) -> None:
        self.store.keep("growth", json.dumps(self.d, ensure_ascii=False, separators=(",", ":")))

    def forget(self) -> None:
        self.d = {}
        self.store.drop("growth")

    # ------------------------------------------------------------ what would help
    def ideas(self) -> list[Idea]:
        now, out = time.time(), []
        misses = [m for m in self.d.get("miss", []) if now - m["last"] < DAYS * 86400]
        for m in misses:
            n, what, fresh = m["n"], m["what"], 1.0 if now - m["last"] < 14 * 86400 else 0.5
            if m["kind"] == "error":
                out.append(Idea(f"Something in me broke {times(n)}. It needs a look at my code.", f"{what}, {times(n)}, last on {datetime.fromtimestamp(m['last']):%d %B}.", "Find the cause at that place, fix it, and add a test for it.", (6 + n) * fresh))
            elif m["kind"] == "fail" and n >= 2:
                name, _, reason = what.partition(": ")
                out.append(Idea(f"{name[:1].upper() + name[1:]} didn't work {times(n)}. {reason.rstrip('.')}.", f"The tool {name.replace(' ', '_')} failed {times(n)} with: {reason}", "Check why it fails, and make it work or explain better what is missing.", (3 + n) * fresh))
            elif m["kind"] == "cant":
                out.append(Idea(f"You asked me {times(n) if n > 1 else 'for this'}: {what.rstrip('.?! ')}. I can't do that yet.", f"Asked {times(n)}, and there was no tool for it.", "Add a tool for this, with the permission it needs, and the sentences that call it.", (3 + 2 * n) * fresh, m["ex"]))
            elif m["kind"] == "limit" and m["days"] >= 3:
                out.append(Idea(f"{what} ran into its free limit on {m['days']} days. A second key, or a paid plan, would keep me quick.", f"{times(n).capitalize()} on {m['days']} days, a question had to wait or failed because of it.", "Send less with each question, or add another brain.", 3 + m["days"] / 2))
            elif m["kind"] == "slow" and n >= 5:
                out.append(Idea(f"I was slow {times(n)}, more than {SLOW} seconds for one answer.", f"{times(n).capitalize()} since {datetime.fromtimestamp(m['first']):%d %B}.", "Look in friday.log for the long turns, and at what they waited for.", 2 + n / 5, m["ex"]))
            elif m["kind"] == "wrong" and n >= 4:
                out.append(Idea(f"You had to correct me {times(n)}. Reading me the voice lines again, or a better microphone, could help.", f"Corrected {times(n)} since {datetime.fromtimestamp(m['first']):%d %B}.", "Look at what was misheard and teach her those words.", 2 + n / 4, m["ex"]))
            elif m["kind"] == "promise" and n >= 2:
                out.append(Idea(f"{times(n).capitalize()} I couldn't work out how to do what you asked.", f"{times(n).capitalize()} no tool was called for an order.", "Check whether these sentences reach the right tool.", 2 + n, m["ex"]))
        about = self.about()
        out += [Idea(title, why, how, weight, earned=True) for title, why, how, weight in about.broken]
        out += [Idea(title, why, "Nothing to change in the code. It only has to be set up.", 1.0, earned=False) for title, why in about.setup]
        return sorted(out, key=lambda i: -i.weight)

    def hint(self) -> str:
        """At most once a week she brings it up herself, and only if something really happened."""
        found = [i for i in self.ideas() if i.earned]
        if not found or time.time() - self.d.get("hinted", 0) < HINT_EVERY:
            return ""
        self.d["hinted"] = time.time()
        self._save()
        return f"I also have {'an idea' if len(found) == 1 else f'{len(found)} ideas'} for making me better. Ask me when you like."

    def write(self, ideas: list[Idea]) -> Path:
        """One file, written over each time, so it doesn't pile up."""
        lines = [f"# How to make Friday better, {datetime.now():%d %B %Y}", "",
                 "She wrote this from what went wrong lately. You can give it to Claude Code, opened in her project folder, and say: do number one.",
                 "It can quote things you said to her, so read it before you share it with anyone.", ""]
        for n, i in enumerate(ideas, 1):
            lines += [f"## {n}. {i.title}", "", f"Why: {i.why}", "", f"What to do: {i.how}", ""]
            lines += [*(f"- She heard: {s}" for s in i.seen), ""] if i.seen else []
        path = WORKSPACE / FILE
        path.write_text("\n".join(lines), encoding="utf-8")
        return path


@tool(Risk.READ, "Say what went wrong with you lately and what the user could improve, change or add in you. The user hears it directly.")
def improve_me(ctx: Context) -> Result:
    ideas = ctx.growth.ideas()  # type: ignore[attr-defined]
    if not ideas:
        return Result(True, "Nothing went wrong lately, and everything is set up. Use me for a few more days, and I'll notice what's missing.", private=True, told="(They heard that nothing needs improving.)")
    most = ideas[:3]
    count = ("There's one thing", "There are two things", "There are three things")[len(most) - 1] if len(ideas) <= 3 else f"I found {len(ideas)} things. Here are the top three"
    said = f"{count}. " + " ".join((f"{('First', 'Second', 'Third')[n]}: " if len(most) > 1 else "") + i.title for n, i in enumerate(most))
    return Result(True, f"{said} Shall I write {'it' if len(ideas) == 1 else 'them'} down for you?", {"offer": "write_ideas"}, private=True, told="(They heard what could be improved in you. To write it into a file, use write_ideas.)")


@tool(Risk.WRITE, "Write everything that could be improved in you into one file for the user.")
def write_ideas(ctx: Context) -> Plan:
    def go() -> Result:
        ctx.last_file = path = ctx.growth.write(ctx.growth.ideas())  # type: ignore[attr-defined]
        return Result(True, f"It's in a file called {path.stem}, in my workspace. You can give it to Claude. Say open it, and I'll show you.")
    return Plan("Write down what could be improved", go, [f"{FILE} in her workspace folder. An older one is written over."])

