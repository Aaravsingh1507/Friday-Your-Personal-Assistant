"""Your code: finding projects by how they sound, opening them in an editor or Claude, and git."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import quote

from . import system
from .policy import RUNNABLE, SECRET_NAMES, TOKENS, Plan, Refused, Result, Risk
from .tools import SKIP_DIRS, TOOLS, Context, join, locate, tool

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
SPOKEN_DOTS = re.compile(r"\s*\b(?:dot|dart|point)\s+(p\s?y|pi|pie|j\s?s\s?x|t\s?s\s?x|j\s?s|t\s?s|jason|json|html?|css|m\s?d|c\s?p\s?p|c|java|sql|txt|pdf|docx?|yaml|yml|env)\b", re.I)


def spoken_name(text: str) -> str:
    """"main dot pi" is how "main.py" sounds."""
    def fix(m: re.Match) -> str:
        end = re.sub(r"\s", "", m[1].lower())
        return "." + {"pi": "py", "pie": "py", "jason": "json"}.get(end, end)
    return SPOKEN_DOTS.sub(fix, text).strip()


def squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


class Projects:
    """A list of git folders, refreshed in the background so that looking one up is instant."""

    def __init__(self):
        self.found: dict[Path, float] = {}
        self.when = 0.0
        self.last: Path | None = None  # what "it" or "this project" means
        self._lock = threading.Lock()

    def scan(self, roots: list[str]) -> None:
        found: dict[Path, float] = {}
        stop = time.monotonic() + 8
        for root in roots:
            start = Path(root).expanduser()
            for base, dirs, _ in os.walk(start):
                here = Path(base)
                if ".git" in dirs:
                    try:
                        index = here / ".git" / "index"
                        found[here.resolve()] = (index if index.exists() else here).stat().st_mtime
                    except OSError:
                        pass
                    dirs[:] = []
                    continue
                deep = len(here.relative_to(start).parts) >= 3 or time.monotonic() > stop
                dirs[:] = [] if deep else [d for d in dirs if not d.startswith(".") and d.lower() not in SKIP_DIRS]
        with self._lock:
            self.found, self.when = found, time.time()

    def list(self, ctx: Context) -> dict[Path, float]:
        if time.time() - self.when > 600 or not self.found:
            self.scan(ctx.settings.project_folders)
        return self.found

    def find(self, ctx: Context, name: str) -> Path:
        projects = self.list(ctx)
        if not projects:
            raise Refused("I haven't found any git projects. Add their folder to project_folders in settings.json.")
        want = squash(re.sub(r"\b(my|the|project|repo|repository|folder|app|code base|codebase)\b", " ", name.lower())) or squash(name)
        if not name.strip() or want in ("this", "it", "that", "current", "last", "latest", "same", "project", "repo", "repository"):
            path = self.last if self.last in projects else max(projects, key=lambda p: projects[p])
        else:
            def close(p: Path) -> float:
                have = squash(p.name)
                part = 0.9 if len(want) > 3 and (want in have or have in want) else 0
                return max(part, SequenceMatcher(None, want, have).ratio())
            path = max(projects, key=lambda p: (close(p), projects[p]))
            if close(path) < 0.62:
                raise Refused(f"I can't find a project called {name}. I know {join([p.name for p in sorted(projects, key=lambda p: -projects[p])[:4]])}.")
        self.last = path
        return path


projects = Projects()


def git(path: Path, *args: str, timeout: float = 20, check: bool = True) -> str:
    """fsmonitor is switched off because a repo's own config could use it to run a program."""
    program = shutil.which("git")
    if not program:
        raise Refused("Git isn't installed on this laptop.")
    done = subprocess.run([program, "-c", "core.fsmonitor=false", "-c", "core.quotepath=false", "-C", str(path), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0" if args[0] in ("status", "diff") else "1"}, **system.QUIET)
    if done.returncode and check:
        raise Refused(git_problem(done.stderr or done.stdout))
    return done.stdout.rstrip("\n")


def git_problem(text: str) -> str:
    low = text.lower()
    if "non-fast-forward" in low or "fetch first" in low or "[rejected]" in low:
        return "The online copy has newer commits, so git refused. Say \"pull it\" first."
    if "could not read username" in low or "authentication failed" in low or "permission denied" in low or "403" in low:
        return "Git isn't signed in to that account. Sign in once with your usual git tool, then ask me again."
    if "could not resolve host" in low or "unable to access" in low:
        return "Git can't reach the server."
    if "user.email" in low or "tell me who you are" in low:
        return "Git doesn't know your name and email yet. Set them once with git config."
    line = next((x for x in reversed(text.strip().splitlines()) if x.strip()), "no reason given")
    return f"Git said: {TOKENS.sub('[removed]', line)[:160]}"


@dataclass
class State:
    branch: str
    upstream: str
    ahead: int
    behind: int
    changed: list[tuple[str, str]]
    remote: str


def state_of(path: Path) -> State:
    branch, upstream, ahead, behind, changed = "", "", 0, 0, []
    records = git(path, "status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all").split("\0")
    skip = False
    for r in records:
        if skip:
            skip = False
        elif r.startswith("# branch.head"):
            branch = r.split(" ", 2)[2]
        elif r.startswith("# branch.upstream"):
            upstream = r.split(" ", 2)[2]
        elif r.startswith("# branch.ab"):
            ahead, behind = int(r.split()[2]), -int(r.split()[3])
        elif r.startswith("1 "):
            changed.append((r.split(" ", 8)[1], r.split(" ", 8)[8]))
        elif r.startswith("2 "):
            changed.append((r.split(" ", 9)[1], r.split(" ", 9)[9]))
            skip = True  # the next record is the old name
        elif r.startswith("u "):
            raise Refused(f"{path.name} has a merge conflict. Fix that first.")
        elif r.startswith("? "):
            changed.append(("??", r[2:]))
    remote = git(path, "remote", "get-url", "origin", check=False).strip()
    return State(branch, upstream, ahead, behind, changed, remote)


def shown_remote(url: str) -> str:
    """github.com/aarav/codeboard, without any user name or token that may be inside the address."""
    return re.sub(r"\.git$", "", re.sub(r"^(?:https?://(?:[^@/]*@)?|ssh://(?:[^@/]*@)?|[^@/]+@)", "", url).replace(":", "/", 1) if "://" not in url
                  else re.sub(r"^\w+://(?:[^@/]*@)?", "", url))


def secrets_in(path: Path, state: State) -> str:
    """The name of a file that must not be uploaded, or an empty string. Looks at what is about to be
    committed and at commits that have not been pushed yet."""
    for code, name in state.changed:
        file = path / name
        if "D" in code or not file.is_file():
            continue
        if any(SECRET_NAMES.match(part) for part in Path(name).parts) and not re.search(r"\.(example|sample|template)$", name, re.I):
            return name
        if file.stat().st_size > 95 * 1024**2:
            raise Refused(f"{name} is over 95 megabytes, and GitHub won't take it. Leave it out first.")
        if file.stat().st_size < 3_000_000 and TOKENS.search(file.read_text("utf-8", "replace")):
            return name
    name = ""
    for line in git(path, "diff", "--no-color", "--no-ext-diff", "--no-textconv", state.upstream or EMPTY_TREE, "HEAD", check=False, timeout=40)[:8_000_000].splitlines():
        if line.startswith("+++ b/"):
            name = line[6:]
            if any(SECRET_NAMES.match(part) for part in Path(name).parts) and not re.search(r"\.(example|sample|template)$", name, re.I):
                return name
        elif line.startswith("+") and TOKENS.search(line):
            return name
    return ""


@tool(Risk.CRITICAL, "Save all changes in a code project and push it to GitHub (git add, commit, push).", online=True,
      project="Project name as spoken, or empty for the last one used?", message="Commit message, if the user gave one?")
def push_project(ctx: Context, project: str = "", message: str = "") -> Plan | Result:
    path = projects.find(ctx, project)
    s = state_of(path)
    if not s.branch or s.branch == "(detached)":
        raise Refused(f"{path.name} isn't on a branch, so there is nowhere to push.")
    if s.remote and not s.changed and s.upstream and not s.ahead:
        return Result(True, f"{path.name} is already up to date.")
    if s.behind:
        raise Refused(f"The online copy of {path.name} has {s.behind} newer commit{'s' if s.behind > 1 else ''}. Say \"pull it\" first.")
    if bad := secrets_in(path, s):
        raise Refused(f"I stopped. {bad} looks like it holds a password or key, and a push would publish it. Add it to gitignore first.")
    names = [Path(n).name for _, n in s.changed]
    message = message.strip()[:200] or (f"Update {join(names[:3])}" + (f" and {len(names) - 3} more" if len(names) > 3 else "") if names else "")
    details = []
    if s.changed:
        details += [f"Commit {len(names)} file{'s' if len(names) > 1 else ''}: {', '.join(n for _, n in s.changed[:6])}{' …' if len(names) > 6 else ''}", f"Message: {message}"]
    waiting = s.ahead + bool(s.changed)
    create = not s.remote
    if create and not shutil.which("gh"):
        raise Refused(f"{path.name} isn't linked to GitHub yet. Install the GitHub command line tool, or add a remote once.")
    details.append(f"Create a private GitHub repo called {path.name} and push {s.branch}" if create else f"Push {s.branch} to {shown_remote(s.remote)}")

    def go() -> Result:
        if s.changed:
            if state_of(path).changed != s.changed:
                return Result(False, "The files changed while you were deciding, so I stopped. Ask me again.")
            git(path, "add", "--all")
            git(path, "commit", "-m", message, timeout=120)
        if create:
            system.run([shutil.which("gh") or "gh", "repo", "create", re.sub(r"[^\w.-]", "-", path.name), "--private", "--source", str(path), "--remote", "origin", "--push"], timeout=180)
            return Result(True, f"{path.name} is on GitHub now, as a private repo.")
        git(path, "push", *([] if s.upstream else ["-u"]), "origin", s.branch, timeout=180)
        return Result(True, f"Pushed {path.name} to {'GitHub' if 'github.com' in s.remote else 'the server'}.")
    count = f"{waiting} commit{'s' if waiting != 1 else ''}" if s.upstream else s.branch
    return Plan(f"Push {path.name} to GitHub as a new private repo" if create else f"Push {count} of {path.name} to {'GitHub' if 'github.com' in s.remote else shown_remote(s.remote)}", go, details)


@tool(Risk.SENSITIVE, "Get the newest version of a code project from GitHub (git pull).", online=True, project="Project name, or empty for the last one used?")
def pull_project(ctx: Context, project: str = "") -> Plan:
    path = projects.find(ctx, project)

    def go() -> Result:
        out = git(path, "pull", "--ff-only", timeout=180)
        return Result(True, f"{path.name} was already up to date." if "up to date" in out.lower() else f"{path.name} now has the newest version.")
    return Plan(f"Pull the newest version of {path.name}", go)


@tool(Risk.READ, "Status of a code project: branch, changed files, commits not pushed.", project="Project name, or empty for the last one used?")
def project_status(ctx: Context, project: str = "") -> Result:
    path = projects.find(ctx, project)
    s = state_of(path)
    parts = [f"{len(s.changed)} changed file{'s' if len(s.changed) != 1 else ''}" if s.changed else "no changes"]
    if s.ahead:
        parts.append(f"{s.ahead} commit{'s' if s.ahead > 1 else ''} not pushed")
    if s.behind:
        parts.append(f"{s.behind} to pull")
    last = git(path, "log", "-1", "--format=%s", check=False)
    return Result(True, f"{path.name} is on {s.branch}, with {join(parts)}." + (f" The last commit was \"{last[:80]}\"." if last else ""), {"files": [n for _, n in s.changed[:30]]})


@tool(Risk.READ, "List the user's code projects, newest first.")
def list_projects(ctx: Context) -> Result:
    names = [p.name for p, _ in sorted(projects.list(ctx).items(), key=lambda x: -x[1])]
    return Result(True, f"You have {len(names)} projects. The latest are {join(names[:4])}." if names else "I haven't found any git projects yet.", names[:40])


def find_item(ctx: Context, item: str, project: str) -> tuple[Path, bool]:
    """(path, is it a whole project). Files are looked for in the project first, then in your folders."""
    item = spoken_name(item)
    if re.fullmatch(r"(?:this|that|the|it)?\s*file|this one|that one", item, re.I):
        if ctx.last_file and ctx.last_file.exists():
            return ctx.guard.resolve(str(ctx.last_file)), False
        raise Refused("Which file? Tell me its name.")
    if project or re.search(r"\b(project|repo|repository)\b", item, re.I) or not re.search(r"\.\w{1,5}$", item):
        try:
            home = projects.find(ctx, project or item)
            if not project:
                return home, True
        except Refused:
            if project or re.search(r"\b(project|repo|repository|this|it)\b", item, re.I):
                raise
            home = None
    else:
        home = projects.last
    if home and squash(item) not in ("", "it", "this", "project"):
        want, best, score = squash(item), None, 0.0
        for base, dirs, files in os.walk(home):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in SKIP_DIRS | {"dist", "build", ".next"}]
            for f in files:
                r = SequenceMatcher(None, want, squash(f)).ratio()
                if r > score:
                    best, score = Path(base, f), r
        if best and score >= 0.85:
            ctx.last_file = best
            return ctx.guard.resolve(str(best)), False
        if project:
            raise Refused(f"I can't find {item} in {home.name}.")
    path = None
    try:
        path = ctx.guard.resolve(item)
    except Refused as exc:
        if "can't find" not in str(exc):
            raise
    return path or locate(ctx, item), False


@tool(Risk.WRITE, "Open a file or code project in a chosen app, such as Antigravity, VS Code or Claude.", always="exact", opens=True,
      item="File name, folder or project name. Empty for the last project.?", app="The app to open it with", project="The project the file is in, if the user said it?",
      request="Only for Claude: what the user wants Claude to do with it?")
def open_with(ctx: Context, app: str, item: str = "", project: str = "", request: str = "") -> Plan:
    path, whole = find_item(ctx, item or "this", project)
    if re.search(r"\bcla(?:ude|wed|wd)\b|\bclod\b|\bcloud\b", app, re.I):
        return with_claude(path, whole or path.is_dir(), request)
    name, target = system.find_app(app)
    if system.SHELLS.search(name):
        raise Refused(f"I don't pass files to {system.nice(name)}, because it could run them.")
    if path.suffix.lower() in RUNNABLE and not system.EDITORS.search(name):
        raise Refused(f"{path.name} can run as a program, so I only open it in a code editor.")

    def go() -> Result:
        system.open_with(name, target, path)
        return Result(True, f"{path.name} is opening in {system.nice(name)}.")
    return Plan(f"Open {path.name} in {system.nice(name)}", go, [str(path)])


def with_claude(path: Path, folder: bool, request: str) -> Plan:
    """Claude's app takes links. It fills in the request but you press send, and it asks before using a folder."""
    ask = f"&q={quote(request[:2000])}" if request.strip() else ""
    try:
        has_app = "claude" in system.installed_apps()
    except Exception:
        has_app = False
    if has_app:
        link = f"claude://code/new?folder={quote(str(path), safe='')}{ask}" if folder else f"claude://cowork/new?file={quote(str(path), safe='')}{ask}"

        def go() -> Result:
            system.open_link(link)
            return Result(True, f"{path.name} is opening in Claude." + (" Your request is filled in. Check it and press send." if ask else ""))
    elif shutil.which("claude"):
        home = path if folder else path.parent

        def go() -> Result:
            open_terminal(home, "claude")
            return Result(True, f"Claude Code is opening in {home.name}.")
    else:
        raise Refused("I can't find Claude on this laptop. Install the Claude app and try again.")
    return Plan(f"Open {path.name} with Claude", go, [str(path), *([f"Request: {request[:200]}"] if ask else [])])


def open_terminal(folder: Path, program: str) -> None:
    """A new terminal window running one fixed program. The program name never comes from speech or the model."""
    assert program in ("claude",)
    if system.OS == "Windows":
        subprocess.Popen(["cmd.exe", "/k", program], cwd=folder, creationflags=0x00000010)  # a new console window
    elif system.OS == "Darwin":
        system.run(["osascript", "-e", "on run argv", "-e", 'tell application "Terminal" to do script "cd " & quoted form of (item 1 of argv) & " && claude"',
                    "-e", 'tell application "Terminal" to activate', "-e", "end run", str(folder)])
    else:
        term = next((t for t in ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm") if shutil.which(t)), None)
        if not term:
            raise Refused("I can't find a terminal app.")
        subprocess.Popen([term, *(["--"] if term == "gnome-terminal" else ["-e"]), program], cwd=folder, start_new_session=True)


assert "push_project" in TOOLS
