"""The complete list of things FRIDAY can do. There is no "run a command" tool on purpose."""
from __future__ import annotations

import asyncio
import inspect
import os
import re
import shutil
import time
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable
from urllib.parse import quote_plus, urlsplit

import psutil

from . import system
from .config import TRASH, WORKSPACE, Settings
from .dates import duration_seconds, extract_when, parse_when, spoken
from .policy import RUNNABLE, PathGuard, Plan, Refused, Result, Risk
from .store import REPEATS, Store, Task


@dataclass
class Tool:
    name: str
    risk: Risk
    about: str
    params: dict
    required: list[str]
    make: Callable
    looks: str = ""         # what to ask before looking through files
    for_model: bool = True  # False: only the user's own words can start it
    always: str = ""        # what "yes, always" covers: "tool" for every use, "exact" for this same action, "" for never
    online: bool = False    # needs internet
    opens: bool = False     # starts an app, which is always asked

    def schema(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.about, "parameters": {
            "type": "object", "properties": self.params, "required": self.required}}}

    def clean(self, args) -> dict:
        """Check what the model sent. Unknown names are dropped, types are fixed or refused."""
        if not isinstance(args, dict):
            raise Refused(f"{self.name} got arguments it can't read.")
        out = {}
        for name, spec in self.params.items():
            value = args.get(name)
            if value is None or value == "":
                if name in self.required:
                    raise Refused(f"{self.name} needs {name}.")
                continue
            if spec["type"] == "integer":
                try:
                    value = int(str(value).strip().lstrip("#"))
                except ValueError:
                    raise Refused(f"{name} must be a number.") from None
            else:
                value = str(value)[:20000]
            if "enum" in spec:
                value = value.lower()
                if value not in spec["enum"]:
                    raise Refused(f"{name} must be one of: {', '.join(spec['enum'])}.")
            out[name] = value
        return out


TOOLS: dict[str, Tool] = {}


def tool(risk: Risk, about: str, /, *, looks: str = "", for_model: bool = True, always: str = "", online: bool = False, opens: bool = False, **params):
    """Parameters are given as name="description"; a trailing ? marks an optional one."""
    def wrap(fn):
        props, required = {}, []
        for name, spec in params.items():
            spec = {"type": "string", "description": spec} if isinstance(spec, str) else dict(spec)
            if spec["description"].endswith("?"):
                spec["description"] = spec["description"][:-1]
            else:
                required.append(name)
            props[name] = spec
        TOOLS[fn.__name__] = Tool(fn.__name__, risk, about, props, required, fn, looks, for_model, always, online, opens)
        return fn
    return wrap


def number(about: str) -> dict:
    return {"type": "integer", "description": about}


def choice(about: str, *options: str) -> dict:
    return {"type": "string", "description": about, "enum": list(options)}


@dataclass
class Expect:
    """A question of hers that what you say next may answer, without any brain. It only counts while that question is the last thing she said."""
    line: str
    reads: Callable[[str], tuple[str, dict] | None]  # your words: the action they stand for, or None when they are no answer
    choice: bool = False  # one of a few answers. Otherwise everything that isn't a command or a question counts
    at: float = field(default_factory=time.time)


@dataclass
class Context:
    store: Store
    settings: Settings
    guard: PathGuard
    brains: object = None   # for tools that need the online services
    apps: object = None     # connected apps
    last_file: Path | None = None  # what "this file" means
    mail: object = None     # the emails they were just told about
    tidied: Callable[[], Plan] | None = None  # takes back her last change in Gmail, if nothing was moved since
    calendar: object = None  # reads their Google Calendar
    world: object = None     # the news she collects by herself
    growth: object = None    # what went wrong lately, and what would help
    work: Callable | None = None  # starts a longer job that goes on while they do something else
    rules_at: float = 0.0           # when they last told her what they want from a hackathon
    hackathons: list | None = None  # the ones she just told them about, so "the second one" means something
    expect: Expect | None = None    # what she has just asked for a job she is on
    doing: tuple[str, str, float] | None = None  # what you two are in the middle of, the tools it needs, and since when
    typed: list[dict] = field(default_factory=list)  # who they have just typed in, while the action that asked for it is planned again
    open_form: Callable[[str], None] = lambda who: None  # shows the form in her window where names, addresses and numbers are typed
    out: Callable[[str], None] | None = None  # takes an answer piece by piece, so she can start speaking early


# ---------------------------------------------------------------- tasks
def _line(t: Task) -> dict:
    return {"id": t.id, "title": t.title, "due": spoken(datetime.fromtimestamp(t.due)) if t.due else None,
            "late": bool(t.due and t.due < time.time()), "priority": ("low", "normal", "high")[t.priority],
            **({"repeats": t.repeat} if t.repeat else {}), **({"notes": t.notes} if t.notes else {})}


def join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def find_task(store: Store, which: str) -> Task:
    which = str(which).strip()
    tasks = store.open_tasks()
    if re.fullmatch(r"#?\d+", which):
        for t in tasks:
            if t.id == int(which.lstrip("#")):
                return t
    words = [w for w in re.findall(r"\w+", which.lower()) if w not in ("the", "a", "an", "my", "task", "to", "of")]
    scored = [(sum(w in t.title.lower() for w in words) / len(words), t) for t in tasks] if words else []
    best = max((s for s, _ in scored), default=0)
    if best < 0.5:
        raise Refused(f"I don't see an open task like \"{which}\".")
    hits = [t for s, t in scored if s == best]
    if len(hits) > 1:
        raise Refused("That matches more than one task: " + join([f"{t.title} (number {t.id})" for t in hits[:4]]) + ". Which one?")
    return hits[0]


def _due(text: str) -> datetime:
    when = parse_when(text)
    if when is None:
        raise Refused(f"I couldn't work out when \"{text}\" is.")
    if when.timestamp() < time.time():
        raise Refused(f"{spoken(when).capitalize()} has already passed.")
    return when


@tool(Risk.WRITE, "Add a task or reminder. FRIDAY reminds the user when it is due.", always="tool",
      title="What to do, short", due="When, in the user's own words, e.g. 'tomorrow at 5 pm'. Do not calculate the date.?",
      priority=choice("How important?", "low", "normal", "high"), repeat=choice("Only if it repeats?", *REPEATS[1:]), notes="Extra details?")
def add_task(ctx: Context, title: str, due: str = "", priority: str = "normal", repeat: str = "", notes: str = "") -> Plan:
    if not due:  # models sometimes leave the date inside the title
        title, when = extract_when(title)
    else:
        when = _due(due)
    title = title.strip(" .")
    if not title:
        raise Refused("What should the task say?")
    if repeat and not when:
        when = _due("tomorrow at 9 am")
    title = title[0].upper() + title[1:]

    def go() -> Result:
        t = ctx.store.add_task(title, when, ("low", "normal", "high").index(priority), repeat, notes)
        tail = f", due {spoken(when)}" if when else ""
        return Result(True, f"Added: {title}{tail}{', ' + repeat if repeat else ''}.", _line(t))
    return Plan(f"Add the task \"{title}\"" + (f", due {spoken(when)}" if when else ""), go)


@tool(Risk.READ, "List the user's tasks.", when=choice("Which tasks?", "all", "today", "week", "late", "done"))
def list_tasks(ctx: Context, when: str = "all") -> Result:
    now = datetime.now()
    if when == "done":
        tasks = ctx.store.done_tasks((now - timedelta(days=7)).timestamp())
        say = f"In the last week you finished {len(tasks)}: {join([t.title for t in tasks[:6]])}." if tasks else "Nothing finished in the last week."
        return Result(True, say, [_line(t) for t in tasks])
    end = {"today": now.replace(hour=23, minute=59, second=59).timestamp(), "late": now.timestamp(),
           "week": (now + timedelta(days=7)).timestamp()}.get(when)
    tasks = [t for t in ctx.store.open_tasks() if end is None or (t.due and t.due <= end)]
    if not tasks:
        return Result(True, {"today": "Nothing due today.", "late": "Nothing is late.", "week": "Nothing due in the next seven days."}
                      .get(when, "Your task list is empty."), [])
    lines = [t.title + (f", {'was due ' if t.due < now.timestamp() else ''}{spoken(datetime.fromtimestamp(t.due))}" if t.due else "")
             for t in tasks[:6]]
    more = f" And {len(tasks) - 6} more on screen." if len(tasks) > 6 else ""
    count = "One task" if len(tasks) == 1 else f"{len(tasks)} tasks"
    return Result(True, f"{count}: {'; '.join(lines)}.{more}", [_line(t) for t in tasks])


@tool(Risk.WRITE, "Mark a task as done.", always="tool", task="Task number or words from its title")
def complete_task(ctx: Context, task: str) -> Plan:
    t = find_task(ctx.store, task)

    def go() -> Result:
        again = ctx.store.complete_task(t)
        return Result(True, f"Done: {t.title}." + (f" Next one is {spoken(datetime.fromtimestamp(again.due))}." if again else ""))
    return Plan(f"Mark \"{t.title}\" as done", go)


@tool(Risk.WRITE, "Change a task's title, date, importance or notes.", task="Task number or words from its title", title="New title?",
      due="New date in plain words, or 'none'?", priority=choice("New importance?", "low", "normal", "high"), notes="New notes?")
def change_task(ctx: Context, task: str, title: str = "", due: str = "", priority: str = "", notes: str = "") -> Plan:
    t = find_task(ctx.store, task)
    changes: dict = {}
    said = []
    if title:
        changes["title"] = title
        said.append(f"title is now \"{title}\"")
    if due.lower() in ("none", "no date"):
        changes.update(due=None, reminded=None, snoozed=None)
        said.append("no due date")
    elif due:
        when = _due(due)
        changes.update(due=when.timestamp(), reminded=None, snoozed=None)
        said.append(f"due {spoken(when)}")
    if priority:
        changes["priority"] = ("low", "normal", "high").index(priority)
        said.append(f"{priority} priority")
    if notes:
        changes["notes"] = notes
        said.append("notes updated")
    if not changes:
        raise Refused("What should I change about it?")

    def go() -> Result:
        ctx.store.update_task(t.id, **changes)
        return Result(True, f"Updated {t.title}: {join(said)}.")
    return Plan(f"Change \"{t.title}\": {join(said)}", go)


@tool(Risk.SENSITIVE, "Delete a task for good. To finish a task, use complete_task.", task="Task number or words from its title")
def delete_task(ctx: Context, task: str) -> Plan:
    t = find_task(ctx.store, task)

    def go() -> Result:
        ctx.store.delete_task(t.id)
        return Result(True, f"Deleted {t.title}.")
    return Plan(f"Delete the task \"{t.title}\"", go, ["This can't be undone."])


@tool(Risk.WRITE, "Start a countdown timer.", always="tool", length="For example '10 minutes'", label="What it is for?")
def set_timer(ctx: Context, length: str, label: str = "") -> Plan:
    seconds = duration_seconds(length)
    if not seconds or seconds > 86400:
        raise Refused("Give me a length up to 24 hours, like 10 minutes.")
    label = label or length.strip() + " timer"

    def go() -> Result:
        ctx.store.add_timer(label, time.time() + seconds)
        return Result(True, f"Timer set for {length.strip()}.")
    return Plan(f"Start a timer for {length.strip()}", go)


# ---------------------------------------------------------------- memory
@tool(Risk.WRITE, "Remember a fact the user asks you to keep. Never store passwords.", always="tool", fact="The fact, in one sentence")
def remember(ctx: Context, fact: str) -> Plan:
    if re.search(r"\b(password|passcode|pin|otp|cvv)\b\s*(is|:|=)", fact, re.I):
        raise Refused("I don't store passwords or PINs. A password manager is the right place for that.")

    def go() -> Result:
        ctx.store.remember(fact)
        return Result(True, "Noted.")
    return Plan(f"Remember: {fact}", go)


@tool(Risk.READ, "Look up facts the user asked you to remember.", about="Words to look for, or empty for all?")
def recall(ctx: Context, about: str = "") -> Result:
    words = [w for w in re.findall(r"\w+", about.lower()) if len(w) > 2]
    hits = [m for m in ctx.store.memories() if not words or any(w in m["text"].lower() for w in words)][-20:]
    return Result(True, " ".join(m["text"].rstrip(".") + "." for m in hits[-5:]) if hits else "I have nothing noted about that.", hits)


@tool(Risk.SENSITIVE, "Forget one remembered fact.", id=number("The fact's id, from recall"))
def forget(ctx: Context, id: int) -> Plan:
    fact = next((m for m in ctx.store.memories() if m["id"] == id), None)
    if not fact:
        raise Refused("I don't have a note with that number.")

    def go() -> Result:
        ctx.store.forget(id)
        return Result(True, "Forgotten.")
    return Plan(f"Forget: {fact['text']}", go)


# ---------------------------------------------------------------- files
KINDS = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".svg", ".tiff"},
    "Videos": {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v"},
    "Audio": {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"},
    "PDFs": {".pdf"},
    "Documents": {".doc", ".docx", ".odt", ".txt", ".md", ".rtf", ".epub"},
    "Slides": {".ppt", ".pptx", ".odp"},
    "Spreadsheets": {".xls", ".xlsx", ".csv", ".ods"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"},
    "Installers": {".exe", ".msi", ".dmg", ".pkg", ".deb", ".rpm", ".appimage", ".iso"},
    "Code": {".py", ".js", ".ts", ".tsx", ".jsx", ".c", ".cpp", ".h", ".java", ".go", ".rs", ".html", ".css", ".json", ".ipynb", ".sql"},
}
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "$recycle.bin"}


def size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def kind_of(path: Path) -> str:
    return next((k for k, exts in KINDS.items() if path.suffix.lower() in exts), "Other")


def free_name(path: Path, taken: set[Path] = frozenset()) -> Path:  # type: ignore[assignment]
    """A name that overwrites nothing: 'notes (2).txt'."""
    option, n = path, 2
    while option.exists() or option in taken:
        option = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return option


@tool(Risk.READ, "List what is in a folder.", looks="Look in {folder}", folder="Folder, e.g. 'Downloads' or 'Documents/college'")
def list_folder(ctx: Context, folder: str) -> Result:
    path = ctx.guard.resolve(folder)
    if not path.is_dir():
        raise Refused(f"{path.name} is a file, not a folder.")
    items = [p for p in path.iterdir() if not p.name.startswith(".") and not ctx.guard.is_secret(p)]
    items.sort(key=lambda p: p.stat(follow_symlinks=False).st_mtime, reverse=True)
    folders = sum(p.is_dir() for p in items)
    rows = [{"name": p.name, "type": "folder" if p.is_dir() else kind_of(p),
             "size": None if p.is_dir() else size(p.stat(follow_symlinks=False).st_size)} for p in items[:40]]
    newest = join([p.name for p in items[:3]])
    return Result(True, f"{path.name} has {len(items) - folders} files and {folders} folders."
                  + (f" Newest: {newest}." if items else ""), rows, untrusted=True)


@tool(Risk.READ, "Find files by name in the user's folders. Newest first.", looks="Search your folders for \"{name}\"", name="Words in the file name, or an ending like '.pdf'",
      folder="Only look in this folder?")
def find_files(ctx: Context, name: str, folder: str = "") -> Result:
    roots = [ctx.guard.resolve(folder)] if folder else ctx.guard.roots
    words = name.lower().replace("*", " ").split()
    hits: list[tuple[float, Path]] = []
    stop = time.monotonic() + 6
    for root in roots:
        for base, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in SKIP_DIRS and not ctx.guard.is_secret(Path(base, d))]
            for f in files:
                path = Path(base, f)
                if all(w in f.lower() for w in words) and not f.startswith(".") and not ctx.guard.is_secret(path) and not path.is_symlink():
                    try:
                        hits.append((path.stat().st_mtime, path))
                    except OSError:
                        pass
            if time.monotonic() > stop:
                break
    hits.sort(reverse=True)
    if hits:
        ctx.last_file = hits[0][1]
    if not hits:
        return Result(True, f"I found no files matching {name}.", [])
    rows = [{"name": p.name, "path": str(p), "changed": spoken(datetime.fromtimestamp(m)), "size": size(p.stat().st_size)} for m, p in hits[:15]]
    say = f"Found {p.name} in {p.parent.name}." if len(hits) == 1 and (p := hits[0][1]) else \
        f"Found {len(hits)} files. The newest is {hits[0][1].name}, in {hits[0][1].parent.name}."
    return Result(True, say, rows, untrusted=True)


def extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if path.stat().st_size > 50 * 1024**2:
        raise Refused("That file is too big for me to read.")
    if suffix == ".pdf":
        from pypdf import PdfReader

        out = ""
        for page in PdfReader(path).pages:
            out += (page.extract_text() or "") + "\n"
            if len(out) > 40000:
                break
        return out
    if suffix in (".docx", ".pptx"):
        with zipfile.ZipFile(path) as z:
            names = ["word/document.xml"] if suffix == ".docx" else sorted(
                (n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.findall(r"\d+", n)[0]))
            xml = ""
            for n in names:
                with z.open(n) as fh:  # read a limited amount, whatever size the file claims
                    xml += fh.read(4_000_000).decode("utf-8", "replace") + "</w:p>"
        text = re.sub(r"<[^>]+>", "", re.sub(r"</(w|a):p>", "\n", xml))
        return re.sub(r"&(amp|lt|gt|quot|apos);", lambda m: {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}[m[1]], text)
    raw = path.open("rb").read(200_000)
    if b"\x00" in raw[:4000]:
        raise Refused(f"I can't read {path.suffix or 'that'} files as text.")
    return raw.decode("utf-8", "replace")


@tool(Risk.READ, "Read the text of a file: txt, md, code, csv, pdf, docx or pptx.", looks="Read {file}", file="File name or path")
def read_file(ctx: Context, file: str) -> Result:
    path = ctx.last_file = locate(ctx, file)
    text = re.sub(r"\n{3,}", "\n\n", extract_text(path)).strip()
    if not text:
        raise Refused(f"{path.name} has no text I can read. It may be a scan.")
    shown = text[:9000]
    note = f" I read the first {len(shown) * 100 // len(text)} percent." if len(text) > len(shown) else ""
    return Result(True, f"I've read {path.name}.{note}", {"file": path.name, "text": shown}, untrusted=True)


def locate(ctx: Context, file: str) -> Path:
    """An exact path, or the newest file whose name matches."""
    try:
        path = ctx.guard.resolve(file)
        if path.is_file():
            return path
    except Refused as exc:
        if "can't find" not in str(exc):
            raise
    hits = find_files(ctx, name=file).data
    if not hits:
        raise Refused(f"I can't find a file called {file}.")
    return ctx.guard.resolve(hits[0]["path"])


@tool(Risk.WRITE, "Open a file or folder on screen in its usual app.", always="exact", file="File or folder name")
def open_file(ctx: Context, file: str) -> Plan:
    try:
        path = ctx.guard.resolve(file)
    except Refused as exc:
        if "can't find" not in str(exc):
            raise
        path = locate(ctx, file)
    if path.suffix.lower() in RUNNABLE:
        raise Refused(f"{path.name} is a program or script. Open that one yourself if you trust it.")

    def go() -> Result:
        system.open_path(path)
        return Result(True, f"Opening {path.name}.")
    return Plan(f"Open {path.name}", go, [str(path)])


@tool(Risk.WRITE, "Save text as a new file in FRIDAY's workspace folder. Never overwrites.", name="File name, e.g. 'viva-notes.md'",
      text="The full text")
def write_note(ctx: Context, name: str, text: str) -> Plan:
    safe = re.sub(r"[^\w .()-]", "", Path(name.replace("\\", "/")).name).strip(" .") or "note"
    path = WORKSPACE / safe
    if path.suffix.lower() not in (".txt", ".md", ".csv"):
        path = path.with_name(path.name + ".md")
    path = free_name(path)

    def go() -> Result:
        with path.open("x", encoding="utf-8") as fh:
            fh.write(text)
        return Result(True, f"Saved {path.name} in your FRIDAY workspace.", {"path": str(path)})
    return Plan(f"Save {path.name}", go, [text[:300]])


def move_all(ctx: Context, title: str, pairs: list[tuple[Path, Path]]) -> int:
    """Do the moves and record the ones that worked, so undo is always right."""
    done: list[tuple[str, str]] = []
    try:
        for src, dst in pairs:
            if not src.exists() or dst.exists():
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            done.append((str(src), str(dst)))
    finally:
        if done:
            ctx.store.record_moves(title, done)
            ctx.tidied = None  # undo is always about the last thing
    return len(done)


@tool(Risk.SENSITIVE, "Move or rename one file or folder.", item="The file or folder", to="New folder, or new name")
def move_file(ctx: Context, item: str, to: str) -> Plan:
    src = ctx.guard.resolve(item)
    if src in ctx.guard.roots:
        raise Refused(f"I won't move your whole {src.name} folder.")
    if re.search(r"[\\/]", to) or any(r.name.lower() == to.lower() for r in ctx.guard.roots):
        dst = ctx.guard.resolve(to, must_exist=False)
    else:
        dst = src.parent / to
    if dst.is_dir() and dst != src:
        dst = dst / src.name
    elif not dst.suffix and src.suffix and not dst.exists():
        dst = dst.with_name(dst.name + src.suffix)
    dst = ctx.guard.resolve(str(dst), must_exist=False)
    if dst.suffix.lower() in RUNNABLE and dst.suffix.lower() != src.suffix.lower():
        raise Refused("I don't turn files into programs or scripts.")
    if dst.is_relative_to(src):
        raise Refused("A folder can't go inside itself.")
    dst = free_name(dst)
    title = f"Move {src.name}"

    def go() -> Result:
        ok = move_all(ctx, title, [(src, dst)])
        return Result(bool(ok), f"Moved {src.name} to {dst.parent.name} as {dst.name}." if ok else "The file changed before I could move it.")
    return Plan(title, go, [f"From {src}", f"To {dst}"])


@tool(Risk.SENSITIVE, "Move a file or folder to FRIDAY's trash. It can be undone.", item="The file or folder")
def trash_file(ctx: Context, item: str) -> Plan:
    src = ctx.guard.resolve(item)
    if src in ctx.guard.roots:
        raise Refused(f"I won't remove your whole {src.name} folder.")
    title = f"Move {src.name} to FRIDAY's trash"

    def go() -> Result:
        ok = move_all(ctx, title, [(src, free_name(TRASH / f"{time.time_ns()}" / src.name))])
        return Result(bool(ok), f"{src.name} is in my trash. Say undo to bring it back." if ok else "It was already gone.")
    return Plan(title, go, [str(src)])


@tool(Risk.SENSITIVE, "Tidy a folder: sort its loose files into subfolders by type. It can be undone.", folder="Folder, e.g. 'Downloads'")
def organize_folder(ctx: Context, folder: str) -> Plan:
    root = ctx.guard.resolve(folder)
    if not root.is_dir():
        raise Refused(f"{root.name} is not a folder.")
    pairs, taken = [], set()
    for path in sorted(root.iterdir()):
        if (not path.is_file() or path.is_symlink() or path.name.startswith((".", "~$")) or ctx.guard.is_secret(path)
                or path.suffix.lower() in (".crdownload", ".part", ".tmp", ".download", ".ini")):
            continue
        dst = free_name(root / kind_of(path) / path.name, taken)
        taken.add(dst)
        pairs.append((path, dst))
    if not pairs:
        raise Refused(f"{root.name} is already tidy.")
    counts = Counter(dst.parent.name for _, dst in pairs)
    groups: dict[str, list[str]] = defaultdict(list)
    for src, dst in pairs:
        groups[dst.parent.name].append(src.name)
    title = f"Sort {len(pairs)} files in {root.name} into {len(counts)} folders"

    def go() -> Result:
        done = move_all(ctx, title, pairs)
        return Result(True, f"Sorted {done} files in {root.name}. Say undo to put them back.")
    return Plan(title, go, [f"{k} ({n}): {', '.join(groups[k][:4])}{' …' if n > 4 else ''}" for k, n in counts.most_common()])


@tool(Risk.SENSITIVE, "Undo FRIDAY's most recent file move, tidy-up or trash, or her last change to emails.")
def undo_files(ctx: Context) -> Plan:
    if ctx.tidied:
        return ctx.tidied()
    last = ctx.store.last_moves()
    if not last:
        raise Refused("There's nothing to undo.")

    def go() -> Result:
        back = 0
        for src, dst in reversed(last["pairs"]):
            if Path(dst).exists():
                Path(src).parent.mkdir(parents=True, exist_ok=True)
                shutil.move(dst, str(free_name(Path(src))))
                back += 1
                try:
                    Path(dst).parent.rmdir()  # only succeeds when the folder is empty
                except OSError:
                    pass
        ctx.store.mark_undone(last["id"])
        return Result(True, f"Undone. {back} {'item is' if back == 1 else 'items are'} back where {'it was' if back == 1 else 'they were'}.")
    return Plan(f"Undo: {last['title']}", go, [f"{len(last['pairs'])} items go back to where they were."])


# ---------------------------------------------------------------- laptop
@tool(Risk.READ, "Battery, memory, processor and disk of this laptop, and what uses the most memory.")
def laptop_status(ctx: Context) -> Result:
    mem, disk = psutil.virtual_memory(), psutil.disk_usage(str(Path.home()))
    cpu = psutil.cpu_percent(interval=0.4)
    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    use: Counter = Counter()
    for p in psutil.process_iter(["name", "memory_info"]):
        if p.info["memory_info"]:
            use[p.info["name"]] += p.info["memory_info"].rss
    top = [{"app": n, "memory": size(b)} for n, b in use.most_common(5)]
    say = (f"Battery {battery.percent:.0f} percent{', charging' if battery.power_plugged else ''}. " if battery else "") + \
        f"Memory {mem.percent:.0f} percent used, processor {cpu:.0f} percent, {size(disk.free)} of disk free."
    return Result(True, say, {"memory_total": size(mem.total), "top_memory": top})


@tool(Risk.WRITE, "Open an app that is installed on this laptop.", always="exact", opens=True, name="App name")
def open_app(ctx: Context, name: str) -> Plan:
    found, target = system.find_app(name)

    def go() -> Result:
        system.open_app(target)
        return Result(True, f"Opening {system.nice(found)}.")
    return Plan(f"Open {system.nice(found)}", go)


# Apps whose program has another name than the one you'd say. A fixed list on purpose: Start menu shortcuts can point at a shared program.
PROGRAMS = {"vscode": ("code",), "visualstudiocode": ("code",), "visualstudio": ("devenv",), "edge": ("msedge", "microsoftedge"), "microsoftedge": ("msedge", "microsoftedge"),
            "googlechrome": ("chrome", "googlechrome"), "word": ("winword", "microsoftword"), "microsoftword": ("winword", "microsoftword"),
            "powerpoint": ("powerpnt", "microsoftpowerpoint"), "microsoftpowerpoint": ("powerpnt", "microsoftpowerpoint"),
            "excel": ("excel", "microsoftexcel"), "microsoftexcel": ("excel", "microsoftexcel"), "microsoftoutlook": ("outlook", "olk", "microsoftoutlook"),
            "outlook": ("outlook", "olk", "microsoftoutlook"), "microsoftteams": ("msteams", "teams", "microsoftteams"), "teams": ("msteams", "teams", "microsoftteams"),
            "vlcmediaplayer": ("vlc",), "utorrentweb": ("utweb",), "windowsmediaplayer": ("wmplayer",), "remotedesktop": ("mstsc",)}


@tool(Risk.SENSITIVE, "Close a running app.", name="App name")
def close_app(ctx: Context, name: str) -> Plan:
    want = re.sub(r"\W", "", name.lower())
    known = PROGRAMS.get(want)
    me = psutil.Process()
    family = {me.pid, *(p.pid for p in me.parents())}
    hits = []
    for p in psutil.process_iter(["name", "username", "pid"]):
        try:
            program = re.sub(r"\W", "", (p.info["name"] or "").lower().removesuffix(".exe"))
            if p.info["pid"] not in family and p.info["username"] == me.username() and (program in known if known else len(want) > 2 and program.startswith(want)):
                hits.append(p)
        except psutil.Error:
            pass
    if not hits:
        raise Refused(f"{name} doesn't seem to be running.")

    def go() -> Result:
        for p in hits:
            try:
                p.terminate()  # psutil checks that the number still belongs to the same process
            except psutil.Error:
                pass
        _, alive = psutil.wait_procs(hits, timeout=4)
        return Result(not alive, f"Closed {name}." if not alive else f"{name} didn't close. It may be asking you to save.")
    names = sorted({p.info["name"] for p in hits})
    return Plan(f"Close {name}", go, [f"{len(hits)} running: {', '.join(names)}", "Unsaved work in it may be lost."])


SITES = {"youtube": "https://www.youtube.com", "gmail": "https://mail.google.com", "google": "https://www.google.com",
         "github": "https://github.com", "whatsapp web": "https://web.whatsapp.com", "linkedin": "https://www.linkedin.com",
         "leetcode": "https://leetcode.com", "chatgpt": "https://chatgpt.com", 
         "unstop": "https://unstop.com", "devfolio": "https://devfolio.co", "stack overflow": "https://stackoverflow.com",
         "hack2skill": "https://hack2skill.com", "hackerearth": "https://www.hackerearth.com/challenges/hackathon/", "hackindia": "https://hackindia.org/hackathons", "knowafest": "https://www.knowafest.com/categories/hackathons",
         "devpost": "https://devpost.com/hackathons", "hackbriven": "https://hackbriven.com/events", "internshala competitions": "https://internshala.com/competitions/hackathons/"}


NAMES = {"youtube": "YouTube", "github": "GitHub", "linkedin": "LinkedIn", "leetcode": "LeetCode", "chatgpt": "ChatGPT", "whatsapp web": "WhatsApp", "hackerearth": "HackerEarth", "hackindia": "HackIndia", "knowafest": "KnowAFest"}


def site_name(url: str) -> str:
    """What to call it out loud: "YouTube", not "www.youtube.com"."""
    known = next((k for k, v in SITES.items() if v == url), "")
    return NAMES.get(known, known.title()) or (urlsplit(url).hostname or "").removeprefix("www.")


def web_address(text: str) -> str:
    text = SITES.get(text.lower().strip(), text.strip())
    url = text if "://" in text else "https://" + text
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", parts.hostname or "", re.I) or parts.username:
        raise Refused(f"{text} isn't a web address I can open.")
    return url


@tool(Risk.WRITE, "Open a website in the user's browser.", always="exact", online=True, address="Site name or address")
def open_website(ctx: Context, address: str) -> Plan:
    url = web_address(address)

    def go() -> Result:
        system.open_url(url)
        return Result(True, f"Opening {site_name(url)}.")
    return Plan(f"Open {site_name(url)}", go, [url])


@tool(Risk.WRITE, "Show a web search in the user's browser. You will not see the results; to answer a question yourself use ask_web.", always="tool", online=True,
      query="What to search for")
def search_web(ctx: Context, query: str) -> Plan:
    url = "https://duckduckgo.com/?q=" + quote_plus(query[:300])

    def go() -> Result:
        system.open_url(url)
        return Result(True, "The search is open in your browser.")
    return Plan(f"Search the web for \"{query[:300]}\"", go, ["This sends the search words to duckduckgo.com."])


@tool(Risk.WRITE, "Change the speaker volume.", always="tool", action=choice("Which way", "up", "down", "mute"))
def volume(ctx: Context, action: str) -> Plan:
    def go() -> Result:
        system.volume(action)
        return Result(True, {"up": "Louder.", "down": "Quieter.", "mute": "Mute switched."}[action])
    return Plan(f"Turn the volume {action}" if action != "mute" else "Mute or unmute the speakers", go)


@tool(Risk.WRITE, "Lock the laptop's screen.", always="tool")
def lock_screen(ctx: Context) -> Plan:
    def go() -> Result:
        system.lock_screen()
        return Result(True, "Locked.")
    return Plan("Lock the screen", go)




# ---------------------------------------------------------------- routines the user teaches
def step_plans(ctx: Context, steps: list[str]) -> list[Plan]:
    from . import quick

    plans = []
    for step in steps:
        found = quick.match(step, ctx.guard)
        if not isinstance(found, tuple) or TOOLS[found[0]].name in ("save_routine", "do_routine", "type_details", "do_steps", "tidy_mail", "look_at_screen", "write_document"):
            raise Refused(f"I don't know how to do \"{step}\" as one of several steps. Use steps like \"open Chrome\" or \"set a timer for 50 minutes\".")
        t = TOOLS[found[0]]
        values = t.clean(found[1])
        if t.risk == Risk.READ:
            if t.online:
                raise Refused("I can't put a web question inside a routine yet.")
            title = t.looks.format(**values) if t.looks else "Give a briefing" if t.name == "briefing" else t.name.replace("_", " ").capitalize()
            plans.append(Plan(title, lambda t=t, v=values: t.make(ctx, **v), risk=t.risk))
        else:
            plan = t.make(ctx, **values)
            plan.risk, plan.opens = t.risk, t.opens
            plans.append(plan)
    return plans


def _do(plan: Plan) -> Result:
    done = plan.run()
    return asyncio.run(done) if inspect.iscoroutine(done) else done  # steps run in a thread of their own


SEVERAL = "(They heard how each step went. Part of it is private, so you can't see it.)"


@tool(Risk.WRITE, "Save a routine.", for_model=False, name="The phrase", steps="Steps, one per line")
def save_routine(ctx: Context, name: str, steps: str) -> Plan:
    from .learning import Learner

    lines = steps.splitlines()
    plans = step_plans(ctx, lines)

    def go() -> Result:
        Learner(ctx.store).add_routine(name, lines)
        return Result(True, f"Learned. When you say \"{name}\", I'll offer to do that.")
    return Plan(f"Learn the routine \"{name}\"", go, [p.title for p in plans])


@tool(Risk.WRITE, "Run a routine.", for_model=False, always="exact", name="The phrase", steps="Steps, one per line")
def do_routine(ctx: Context, name: str, steps: str) -> Plan:
    plans = step_plans(ctx, steps.splitlines())

    def go() -> Result:
        done = []
        for p in plans:
            done.append(result := _do(p))
            if not result.ok:
                return Result(False, f"I stopped at \"{p.title}\". {result.say}")
        return Result(True, " ".join(r.say for r in done), private=any(r.private for r in done), told=SEVERAL)
    return Plan(f"Run \"{name}\"", go, [p.title for p in plans], risk=max(p.risk for p in plans), opens=any(p.opens for p in plans))


@tool(Risk.WRITE, "Do several things at once.", for_model=False, always="exact", steps="Steps, one per line")
def do_steps(ctx: Context, steps: str) -> Plan:
    plans = step_plans(ctx, steps.splitlines())
    titles = [p.title[0].lower() + p.title[1:] for p in plans]

    def go() -> Result:
        said = [_do(p) for p in plans]
        return Result(all(r.ok for r in said), " ".join(r.say for r in said), private=any(r.private for r in said), told=SEVERAL)
    return Plan((lambda t: t[0].upper() + t[1:])(join(titles)), go, [p.title for p in plans], risk=max(p.risk for p in plans), opens=any(p.opens for p in plans))
