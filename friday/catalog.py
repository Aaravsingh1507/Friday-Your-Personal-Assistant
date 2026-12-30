"""Apps she can connect to by name: "Connect to Notion".

Each of them runs its own official MCP address on the web. You sign in on the app's own page in your
browser, so she never sees a password, and you can take the access back there at any time. The hosts
listed here are the only ones her network gate opens for an app, and only once you have connected it."""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Web:
    label: str                      # how it is written and said
    url: str
    about: str                      # what it is good for, for her window
    hosts: tuple[str, ...]          # the app's own address and where it checks sign-ins
    also: tuple[str, ...] = ()      # other names for it, and how it may be heard
    words: str = ""                 # what points to it in a sentence, next to its names
    login: str = "browser"          # "github" uses the login of GitHub's own tool on this laptop
    scopes: tuple[str, ...] = ()    # what to ask for, where the app would otherwise suggest too much
    headers: tuple[tuple[str, str], ...] = ()

    def meant(self, text: str) -> bool:
        names = "|".join(re.escape(n) for n in (self.label.lower(), *self.also))
        return bool(re.search(rf"\b(?:{names}{'|' + self.words if self.words else ''})", text, re.I))


READY: dict[str, Web] = {
    "github": Web("GitHub", "https://api.githubcopilot.com/mcp/", "issues, pull requests, notifications and code in your repositories", ("api.githubcopilot.com",), ("git hub", "github"),
                  r"issues?\b|pull requests?|repos?\b|repositor|commits?\b|notifications?\b|workflow run", login="github",
                  headers=(("X-MCP-Toolsets", "context,repos,issues,pull_requests,notifications,actions,users"),)),
    "notion": Web("Notion", "https://mcp.notion.com/mcp", "pages, notes and databases", ("mcp.notion.com",), ("notions",)),
    "todoist": Web("Todoist", "https://ai.todoist.net/mcp", "tasks and projects", ("ai.todoist.net", "todoist.com"), ("to do ist", "todo ist", "to doist")),
    "ticktick": Web("TickTick", "https://mcp.ticktick.com", "tasks and habits", ("mcp.ticktick.com", "ticktick.com", "api.ticktick.com"), ("tick tick", "tiktik", "tick-tick")),
    "atlassian": Web("Atlassian", "https://mcp.atlassian.com/v2/mcp", "Trello boards, Jira tickets and Confluence pages", ("mcp.atlassian.com", "auth.atlassian.com"), ("trello", "jira", "confluence", "gira"),
                     scopes=("read:me", "read:account", "offline_access", *(f"{can}:{app}:agent-interface" for app in ("trello", "jira", "confluence") for can in ("read", "write")),
                             "search:jira:agent-interface", "search:confluence:agent-interface")),
    "evernote": Web("Evernote", "https://mcp.evernote.com/mcp", "notes and notebooks", ("mcp.evernote.com", "accounts.evernote.com"), ("ever note",), scopes=("read", "create", "write")),
    "gamma": Web("Gamma", "https://mcp.gamma.app/mcp", "makes presentations", ("mcp.gamma.app", "auth.gamma.app"), ("gama",), r"presentation|slides\b"),
    "clickup": Web("ClickUp", "https://mcp.clickup.com/mcp", "tasks and docs", ("mcp.clickup.com",), ("click up",)),
    "linear": Web("Linear", "https://mcp.linear.app/mcp", "issues and projects", ("mcp.linear.app",)),
    "airtable": Web("Airtable", "https://mcp.airtable.com/mcp", "tables and bases", ("mcp.airtable.com", "airtable.com"), ("air table",)),
    "monday": Web("monday.com", "https://mcp.monday.com/mcp", "boards and items", ("mcp.monday.com", "auth.monday.com"), ("monday com", "monday dot com", "monday app", "monday board")),
    "miro": Web("Miro", "https://mcp.miro.com/", "whiteboards", ("mcp.miro.com",), ("mirror board", "miro board")),
    "gitlab": Web("GitLab", "https://gitlab.com/api/v4/mcp", "projects, issues and merge requests", ("gitlab.com",), ("git lab",), r"merge requests?"),
    "supabase": Web("Supabase", "https://mcp.supabase.com/mcp", "databases of your projects", ("mcp.supabase.com", "api.supabase.com"), ("super base", "supa base")),
    "netlify": Web("Netlify", "https://netlify-mcp.netlify.app/mcp", "websites you publish there", ("netlify-mcp.netlify.app",), ("net lify", "netlifi")),
    "sentry": Web("Sentry", "https://mcp.sentry.dev/mcp", "errors in your apps", ("mcp.sentry.dev",)),
    "postman": Web("Postman", "https://mcp.postman.com/mcp", "API collections", ("mcp.postman.com",), ("post man",)),
}

# Apps people ask for that she can't get into by herself, and what works instead. (names, what she says)
ELSEWHERE: tuple[tuple[str, str], ...] = (
    (r"g-?mail|google mail|e-?mail", "Gmail is connected through setup. Run setup again and it will ask for your address and an app password."),
    (r"(?:google )?calendar", "Your calendar is connected through setup. Run setup again and it will ask for the calendar's secret address."),
    (r"google (?:drive|docs?|sheets?|slides?)|drive", "Google lets a program into Drive only through a developer project of your own, so I can't connect it by voice. I can open it, and I can read files that are on this laptop."),
    (r"whats ?app", "WhatsApp has no official way in for personal accounts. Tell me what to write and to whom, and I'll fill in the message for you to send."),
    (r"insta(?:gram)?|facebook|snap ?chat|linked ?in|twitter|x|telegram", "That app doesn't let personal assistants in. I can open it for you."),
    (r"spotify|you ?tube(?: music)?", "I don't need a connection for that. Just tell me what to play."),
    (r"slack|figma|dropbox|discord|asana|box|canva|vercel", "That app only lets in programs it has approved or that you register yourself as a developer, so I can't connect to it by voice yet. I can open it and type in it."),
)


def elsewhere(name: str) -> str:
    return next((say for names, say in ELSEWHERE if re.fullmatch(names, name.strip(), re.I)), "")
