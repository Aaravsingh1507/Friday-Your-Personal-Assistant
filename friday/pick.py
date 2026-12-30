"""Chooses which tools a brain gets to see for each sentence.

She has over forty. Sending them all with every question cost about 3,500 tokens each time, which
used up a free plan's minute after one or two questions. So a brain gets the everyday ones, the
groups your words point to, and more_tools to ask for the rest."""
from __future__ import annotations

import re

ALWAYS = ("open_app", "open_website", "ask_web", "add_task", "set_timer", "open_with", "find_files", "connect_app")
GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "tasks": (r"task|to.?do|remind|my list|the list|due|deadline|schedule|my day|today|tomorrow|this week|brief|done|finish|complete|timer|alarm|minute|hour|yad\b|kam\b|kal\b|aj\b",
              ("list_tasks", "complete_task", "change_task", "delete_task", "briefing")),
    "files": (r"file|folder|document|doc\b|pdf|note|download|desktop|read|write|summar|move|delete|trash|organi|tidy|clean|undo|assignment|report|resume|likh|padh",
              ("open_file", "read_file", "list_folder", "write_note", "move_file", "trash_file", "organize_folder", "undo_files")),
    "projects": (r"project|repo|git|push|pull|commit|branch|code|antigravity|claude|cloud|bug|build|deploy|vs ?code",
                 ("push_project", "pull_project", "project_status", "list_projects")),
    "messages": (r"e?.?mail|inbox|whats.?app|message|text (?:him|her|them|to)|send|reply|calendar|event|meeting|invite|appointment|bhej|sandesh",
                 ("check_mail", "draft_email", "draft_whatsapp", "draft_event")),
    "laptop": (r"close|quit|volume|sound|mute|loud|quiet|battery|laptop|computer|memory|ram|cpu|slow|disk|space|lock|running|status|band\b|a[vw]a[jz]\b",
               ("close_app", "laptop_status", "volume", "lock_screen")),
    "media": (r"play|music|song|video|youtube|spotify|pause|next|previous|skip|weather|rain|temperature|hot|cold|umbrella|google|search|gan[aeo]\b|chala|baja|suna|mausam|barish|garmi|thand",
              ("play", "media", "weather", "search_web")),
    "typing": (r"type|write (?:this|that|it)|dictat|paste|copy|copied|clipboard|press|scroll|tab|window|screen ?shot|screen|shortcut|save|refresh|click",
               ("type_for_me", "shortcut", "read_clipboard", "take_screenshot")),
    "memory": (r"remember|forget|know about me|recall|told you|my (?:name|birthday|favou?rite)", ("remember", "recall", "forget")),
    "apps": (r"connect|disconnect|notion|slack|gmail|drive|linear|figma|jira|trello|app", ("list_connections", "disconnect_app")),
}
MORE = "more_tools"
_FIND = {name: re.compile(rf"\b(?:{words})", re.I) for name, (words, _) in GROUPS.items()}


def groups_for(text: str) -> set[str]:
    return {name for name, words in _FIND.items() if words.search(text)}


def names(groups: set[str], everything: dict, text: str = "") -> list[str]:
    """In a fixed order, so brains can reuse what they have already read. Connected apps bring their
    own tools, sometimes dozens, so of those only the ones closest to your words come along."""
    known = {n for _, tools in GROUPS.values() for n in tools}
    extra = [n for n in everything if n not in known and n not in ALWAYS]
    if len(extra) > 8:
        said = {w[:5] for w in re.findall(r"[a-z]{3,}", text.lower())}
        score = {n: sum(3 if w[:5] in n.lower() else 1 for w in said if w in n.lower() or w in everything[n].about.lower()) for n in extra}
        best = set(sorted(extra, key=lambda n: -score[n])[:8])
        extra = [n for n in extra if n in best]
    return [n for n in (*ALWAYS, *(t for g in GROUPS if g in groups for t in GROUPS[g][1]), *extra) if n in everything]


def more_schema(groups: set[str]) -> list[dict]:
    left = [g for g in GROUPS if g not in groups]
    if not left:
        return []
    return [{"type": "function", "function": {"name": MORE, "description": "Get more of your tools when none of these fit. After this, call the one you need.",
             "parameters": {"type": "object", "properties": {"kind": {"type": "string", "enum": left}}, "required": ["kind"]}}}]
