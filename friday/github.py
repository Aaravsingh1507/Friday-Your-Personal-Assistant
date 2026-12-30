"""Your repositories on GitHub: finding, opening, searching and looking after them.

This runs GitHub's own tool (gh), which holds your login, so she never sees it. Everything here only
reads. Changes go through the connection in connect.py and need the number. Asked in plain words, none
of it costs a request to an online brain."""
from __future__ import annotations

import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher

from . import system
from .connect import github_tool
from .policy import Plan, Refused, Result, Risk
from .projects import squash
from .tools import TOOLS, Context, join, tool

FRESH = 120      # seconds a list of your repositories is good for
MOST = 12        # repositories whose builds she looks at, the ones you worked on last
PARTS = {"code": "", "issues": "/issues", "pull requests": "/pulls", "actions": "/actions", "commits": "/commits", "branches": "/branches", "settings": "/settings"}
BAD = ("failure", "timed_out", "startup_failure")
THIS = ("", "it", "this", "that", "this one", "that one", "the same", "last", "latest", "newest", "current", "repo", "repository")


@dataclass
class Repo:
    name: str
    full: str
    private: bool
    language: str
    pushed: float
    about: str


def ask(path: str, **fields: str):
    """One look at GitHub. It can only read: the method is fixed."""
    args = [github_tool(), "api", "--method", "GET", path]
    for name, value in fields.items():
        args += ["-f", f"{name}={value}"]
    try:
        return json.loads(system.run(args, timeout=25, env={"GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"}) or "null")
    except subprocess.TimeoutExpired:
        raise Refused("GitHub took too long to answer.") from None
    except ValueError:
        raise Refused("GitHub sent something I couldn't read.") from None
    except Refused as exc:
        low = str(exc).lower()
        if "401" in low or "auth login" in low or "bad credentials" in low:
            raise Refused("GitHub's own tool isn't signed in on this laptop. Open a terminal, type g h, auth, login, and then ask me again.") from None
        if "rate limit" in low:
            raise Refused("GitHub wants me to wait a minute before I look again.") from None
        if any(w in low for w in ("connect", "dial tcp", "no such host", "timeout")):
            raise Refused("I couldn't reach GitHub.") from None
        raise Refused("GitHub didn't let me look at that.") from None


def quietly(path: str, **fields: str):
    """For the parts a repository may not have, such as builds."""
    try:
        return ask(path, **fields)
    except Refused:
        return None


def when(text: str | None) -> float:
    try:
        return datetime.strptime(text or "", "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return 0.0


def ago(moment: float) -> str:
    days = (datetime.now().date() - datetime.fromtimestamp(moment).date()).days
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago" if days < 14 else f"{days // 7} weeks ago" if days < 60 else f"{days // 30} months ago"


def said(name: str) -> str:
    """"Friday-Your-Personal-Assistant" as a person would say it."""
    return re.sub(r"\s+", " ", re.sub(r"[-_.]+", " ", name)).strip()


def title(text: str) -> str:
    """Other people write these, so only plain words are read out."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s.,'&+#-]+", " ", text or "")).strip()[:80] or "no title"


def some(n: int, what: str) -> str:
    return f"{'one' if n == 1 else n} {what}{'' if n == 1 else 's'}"


class GitHub:
    def __init__(self):
        self.repos: list[Repo] = []
        self.looked = 0.0
        self.last = ""  # what "it" means

    def named(self, text: str) -> bool:
        """Is one of them mentioned? Only from what she has seen already, so this costs nothing."""
        flat = squash(text)
        return any(len(squash(r.name)) > 4 and squash(r.name) in flat for r in self.repos)

    def mine(self) -> list[Repo]:
        if not self.repos or time.monotonic() - self.looked > FRESH:
            rows = ask("user/repos", per_page="100", sort="pushed", affiliation="owner") or []
            self.repos = [Repo(r["name"], r["full_name"], bool(r.get("private")), r.get("language") or "", when(r.get("pushed_at")), (r.get("description") or "")[:160]) for r in rows]
            self.looked = time.monotonic()
        if not self.repos:
            raise Refused("You don't have any repositories on GitHub yet.")
        return self.repos

    def find(self, name: str) -> Repo:
        repos = self.mine()
        want = re.sub(r"\b(?:my|the|repo|repository|project|(?:git|get) ?hub)\b", " ", name.lower()).strip()
        if want in THIS:
            repo = next((r for r in repos if r.full == self.last), repos[0])
        else:
            word = squash(want)

            def close(r: Repo) -> float:
                have = squash(r.name)
                return max(0.9 if len(word) > 3 and (word in have or have in word) else 0, SequenceMatcher(None, word, have).ratio())
            repo = max(repos, key=close)
            if close(repo) < 0.62:
                raise Refused(f"You have no repository called {name} on GitHub. I see {join([said(r.name) for r in repos[:5]])}.")
        self.last = repo.full
        return repo

    # ------------------------------------------------------------ how they are doing
    def state(self, repos: list[Repo], everything: bool) -> dict:
        """Open issues and pull requests, the last build of each, and what GitHub wants to tell you."""
        whose = f"user:{repos[0].full.split('/')[0]}" if everything else f"repo:{repos[0].full}"
        with ThreadPoolExecutor(8) as pool:
            issues = pool.submit(ask, "search/issues", q=f"{whose} is:issue is:open", per_page="50", sort="updated")
            pulls = pool.submit(ask, "search/issues", q=f"{whose} is:pr is:open", per_page="50", sort="updated")
            news = pool.submit(quietly, "notifications", per_page="30")
            runs = [pool.submit(quietly, f"repos/{r.full}/actions/runs", per_page="1") for r in repos[:MOST]]
            names = {r.full for r in repos}

            def line(i: dict) -> dict:
                return {"repo": i["repository_url"].split("/repos/", 1)[-1], "number": i["number"], "title": title(i["title"]), "by": (i.get("user") or {}).get("login", "")}
            builds = []
            for repo, run in zip(repos, runs):
                for last in ((run.result() or {}).get("workflow_runs") or [])[:1]:
                    builds.append({"repo": repo.full, "id": last["id"], "name": title(last.get("name") or "build"), "result": last.get("conclusion") or last.get("status") or ""})
            told = [{"id": n["id"], "repo": n["repository"]["full_name"], "title": title(n["subject"]["title"]), "why": n.get("reason", ""), "at": n.get("updated_at", "")}
                    for n in news.result() or [] if everything or n["repository"]["full_name"] in names]
            return {"issues": [line(i) for i in (issues.result() or {}).get("items", [])], "pulls": [line(i) for i in (pulls.result() or {}).get("items", [])], "builds": builds, "notifications": told}

    def news(self, seen: list[str]) -> tuple[list[str], list[str]]:
        """What is new since last time, as sentences, and what to remember as seen."""
        repos = self.mine()
        now, me = self.state(repos, True), repos[0].full.split("/")[0]
        keys: dict[str, str] = {}
        for kind, rows in (("issue", now["issues"]), ("pull request", now["pulls"])):
            for i in rows:
                keys[f"{i['repo']}#{i['number']}"] = f"{said(i['repo'].split('/')[-1])} has a new {kind}: {i['title']}." if i["by"] != me else ""
        for b in now["builds"]:
            if b["result"] in BAD:
                keys[f"run{b['id']}"] = f"The last build of {said(b['repo'].split('/')[-1])} failed."
        return [line for key, line in keys.items() if line and key not in seen], [*keys]


github = GitHub()


def _connected(ctx: Context) -> None:
    if "github" not in ctx.apps.open:  # type: ignore[attr-defined]
        raise Refused("GitHub isn't connected yet. Say: connect to GitHub.")


@tool(Risk.READ, "The user's own repositories on GitHub: names, languages, when they were last changed. Give words to find some of them.", looks="Look at your repositories on GitHub", online=True, words="Part of a name or topic?")
def github_repos(ctx: Context, words: str = "") -> Result:
    _connected(ctx)
    repos = github.mine()
    if words:
        want = squash(words)
        repos = [r for r in repos if want in squash(r.name + r.about + r.language)]
        if not repos:
            return Result(True, f"None of your repositories has to do with {words}.", [])
    names = [said(r.name) for r in repos[:6]]
    more = f" and {len(repos) - 6} more" if len(repos) > 6 else ""
    say = (f"You have {'one repository' if len(repos) == 1 else f'{len(repos)} repositories'}{' about ' + words if words else ' on GitHub'}: {', '.join(names) + more if more else join(names)}. "
           f"You last worked on {said(repos[0].name)}, {ago(repos[0].pushed)}.")
    return Result(True, say, [{"name": r.full, "language": r.language, "changed": ago(r.pushed), "private": r.private, "about": r.about} for r in repos[:30]])


@tool(Risk.READ, "How the user's GitHub repositories are doing: open issues, pull requests, failed builds, notifications. One of them, or all.", looks="Check your repositories on GitHub", online=True, name="Which one, empty for all?")
def check_repos(ctx: Context, name: str = "") -> Result:
    _connected(ctx)
    one = github.find(name) if name else None
    repos = [one] if one else github.mine()
    now = github.state(repos, not one)
    bad = [b for b in now["builds"] if b["result"] in BAD]
    parts = []
    for kind, rows in (("open issue", now["issues"]), ("open pull request", now["pulls"])):
        if rows:
            where = "" if one else f" in {join(list(dict.fromkeys(said(i['repo'].split('/')[-1]) for i in rows))[:4])}"
            parts.append(f"{some(len(rows), kind)}{where}, the newest is {rows[0]['title']}")
    if bad:
        parts.append("the last build failed" if one else f"a failed build in {join([said(b['repo'].split('/')[-1]) for b in bad][:4])}")
    if now["notifications"]:
        parts.append(f"{some(len(now['notifications']), 'notification')}, the newest about {now['notifications'][0]['title']}")
    who = said(one.name) if one else "Your repositories"
    if parts:
        say = f"{who}: {'. '.join(p[0].upper() + p[1:] for p in parts)}."
    else:
        say = f"{who + ' is' if one else f'All {len(repos)} of your repositories are'} fine: no open issues or pull requests, no failed builds."
    if one:
        say += f" It was last changed {ago(one.pushed)}."
    return Result(True, say, now, untrusted=bool(now["issues"] or now["pulls"] or now["notifications"]))


@tool(Risk.READ, "Search inside all of the user's GitHub repositories: code, issues and pull requests.", looks="Search your repositories on GitHub for {words}", online=True, words="What to look for")
def search_repos(ctx: Context, words: str) -> Result:
    _connected(ctx)
    repos = github.mine()
    whose = f"user:{repos[0].full.split('/')[0]}"
    with ThreadPoolExecutor(2) as pool:
        code = pool.submit(ask, "search/code", q=f"{words[:120]} {whose}", per_page="20")
        talk = pool.submit(quietly, "search/issues", q=f"{words[:120]} {whose} is:issue", per_page="10")
        files = [{"repo": f["repository"]["full_name"], "file": f["path"]} for f in (code.result() or {}).get("items", [])]
        issues = [{"repo": i["repository_url"].split("/repos/", 1)[-1], "number": i["number"], "title": title(i["title"])} for i in (talk.result() or {}).get("items", [])]
    named = [r for r in repos if squash(words) in squash(r.name + r.about)]
    if not (files or issues or named):
        return Result(True, f"I found nothing about {words} in your repositories.", {"files": [], "issues": []})
    parts = []
    if named:
        parts.append(f"{join([said(r.name) for r in named[:3]])} {'is' if len(named) == 1 else 'are'} about it")
    if files:
        first = files[0]
        parts.append(f"it's in {some(len(files), 'file')}, first in {said(first['repo'].split('/')[-1])}, {first['file'].rsplit('/', 1)[-1]}")
        github.last = first["repo"]
    if issues:
        parts.append(f"{some(len(issues), 'issue')} {'mentions' if len(issues) == 1 else 'mention'} it")
    text = ". ".join(p[0].upper() + p[1:] for p in parts)
    return Result(True, text + ".", {"repositories": [r.full for r in named], "files": files, "issues": issues}, untrusted=bool(issues))


@tool(Risk.WRITE, "Open one of the user's GitHub repositories in their browser.", always="tool", online=True, name="Which one, empty for the list of all?",
      part={"type": "string", "description": "Which page?", "enum": list(PARTS)})
def open_repo(ctx: Context, name: str = "", part: str = "code") -> Plan:
    _connected(ctx)
    if name:
        repo = github.find(name)
        url, what = f"https://github.com/{repo.full}{PARTS.get(part, '')}", f"{said(repo.name)}{'' if part == 'code' else ', ' + part}"
    else:
        url, what = f"https://github.com/{github.mine()[0].full.split('/')[0]}?tab=repositories", "your repositories"

    def go() -> Result:
        system.open_url(url)
        return Result(True, f"Opening {what}.")
    return Plan(f"Open {what} on GitHub", go, [url])


for _name in ("github_repos", "check_repos", "search_repos", "open_repo"):  # they belong to that app, so after reading in it she may go on looking there
    TOOLS[_name].app, TOOLS[_name].reads = "github", True  # type: ignore[attr-defined]
