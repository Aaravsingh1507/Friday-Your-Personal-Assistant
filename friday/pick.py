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
    "calendar": (r"calendar|event|meeting|class\b|classes|lecture|exam|appointment|schedule|free\b|busy|today|tomorrow|this week|next week|my day|what'?s next|kal\b|parso", ("read_calendar",)),
    "writing": (r"research|report|essay|assignment|article|speech|letter|story|document|paper|notes|write|likh", ("write_document",)),
    "files": (r"file|folder|document|doc\b|pdf|note|download|desktop|read|write|summar|move|delete|trash|organi|tidy|clean|undo|assignment|report|resume|likh|padh",
              ("open_file", "read_file", "list_folder", "write_note", "move_file", "trash_file", "organize_folder", "undo_files")),
    "projects": (r"project|git\b(?! ?hub)|push|pull|commit|branch|code|antigravity|claude|cloud|bug|build|deploy|vs ?code",
                 ("push_project", "pull_project", "project_status", "list_projects")),
    "github": (r"(?:git|get) ?hub|repo|repositor|issue|pull request|build", ("github_repos", "check_repos", "search_repos", "open_repo")),
    "messages": (r"e?.?mail|inbox|whats.?app|message|text (?:him|her|them|to)|send|reply|calendar|event|meeting|invite|appointment|bhej|sandesh|jawab|javab|archive",
                 ("check_mail", "send_email", "reply_email", "tidy_mail", "draft_email", "draft_whatsapp", "draft_event")),
    "laptop": (r"close|quit|volume|sound|mute|loud|quiet|battery|laptop|computer|memory|ram|cpu|slow|disk|space|lock|running|status|safe\b|secur|virus|protect|hack(?:ed|ers?|ing)?\b|threat|band\b|a[vw]a[jz]\b",
               ("close_app", "laptop_status", "security_check", "volume", "lock_screen")),
    "media": (r"play|music|song|video|youtube|spotify|pause|next|previous|skip|weather|rain|temperature|hot|cold|umbrella|google|search|gan[aeo]\b|chala|baja|suna|mausam|barish|garmi|thand",
              ("play", "media", "weather", "search_web")),
    "typing": (r"type|write (?:this|that|it)|dictat|paste|copy|copied|clipboard|press|scroll|tab|window|screen ?shot|screen|shortcut|save|refresh|click",
               ("type_for_me", "shortcut", "read_clipboard", "take_screenshot")),
    "screen": (r"screen|error|this (?:page|article|site|website|code|picture|chart|message|window)|looking at|you see|wrong here|dikh|dekh", ("look_at_screen",)),
    "hackathons": (r"hack\W?a?\W?th|hackers? ?thon|unstop|un stop|hack ?(?:2|to|two) ?skill|dev ?folio|dev ?post|hacker ?earth|hack ?(?:india|briven)|know ?a ?fest|(?:my|our) team\b|team ?mate",
                   ("find_hackathons", "register_hackathon", "my_hackathons", "hackathon_rules", "hackathon_team", "hackathon_autopilot", "hackathon_window", "hackathon_answer")),
    "news": (r"news|headline|latest|happening|science|technolog|\btech\b|space\b|world|khab|samachar", ("world_news",)),
    "herself": (r"improv|upgrad|(?:make|making) you\b|(?:change|fix|update|add)\w* (?:\w+ )?(?:in|to|about|on) you\b|your (?:mistakes?|bugs?)|sudhar|badlav", ("improve_me", "write_ideas")),
    "people": (r"type\b|spell|contact|address|(?:phone|mobile) ?n|e?.?mail ?(?:id|address)|details|misheard|wrong (?:name|number|person)|not (?:his|her|their|the right) name", ("type_details",)),
    "memory": (r"remember|forget|know about me|recall|told you|my (?:name|birthday|favou?rite)", ("remember", "recall", "forget")),
    "apps": (r"connect|disconnect|sign (?:in|out)|log (?:in|out)|apps?\b", ("list_connections", "disconnect_app")),
}
# After she has read a web page, a list or a file, an action that your own words ask for needs no extra question. These are
# the words for each. Everything else the brain comes up with then needs a yes, because that text may have put it there.
_OPEN = r"open|start|launch|run\b|go to|visit|show|take me|khol|chala|dikha"
SAID = {"add_task": r"remind|task|list|\badd|note|to.?do|yad|yaad", "complete_task": r"done|finish|complet|tick|mark|check off", "change_task": r"chang|mov|renam|postpon|later|instead|make|updat|snooz|shift|badal|badl",
        "set_timer": r"timer|alarm|minute|hour|second|remind|wake me", "remember": r"remember|note|yad|yaad", "open_file": _OPEN, "write_note": r"note|writ|save|likh", "open_app": _OPEN, "open_website": _OPEN, "open_with": _OPEN, "open_repo": _OPEN,
        "search_web": r"search|google|look|find|show|dhund", "lock_screen": r"lock", "disconnect_app": r"disconnect|remov|sign out|log out", "draft_email": r"mail|writ|draft|send|likh|bhej", "draft_whatsapp": r"whats|messag|text|writ|send|likh|bhej",
        "draft_event": r"calend|event|meeting|schedul|\badd|invit|appoint", "type_for_me": r"type|writ|dictat|paste|likh", "shortcut": r"press|shortcut|save|copy|paste|refresh|clos|new|undo|redo|scroll|tab|switch|minimi|maximi|full ?screen|zoom|print|select",
        "take_screenshot": r"screen ?shot|captur|picture", "write_ideas": r"writ|sav|file|list", "type_details": r"type|correct|wrong|chang|edit|detail|address|number|add", "world_news": r".",
        "hackathon_rules": r"hack|offline|online|food|team|prize|cit|colleg|look|find|only|must|should", "hackathon_team": r"team|add|remov|friend|mate|invit", "hackathon_window": r"open|sign|log|show|page",
        "hackathon_answer": r".", "register_hackathon": r"regist|sign|enrol|appl(?:y|ied)|\bfill|form|particip|join|go ahead|do it|continue|finish|complet|try again|once more|bhar|kar do|karo|\bteam"}
# In these, a word that isn't yours could do harm, so what she puts in has to come from you too.
FROM_YOU = {"open_file", "open_app", "open_website", "open_with", "remember", "disconnect_app", "draft_email", "draft_whatsapp", "type_for_me", "hackathon_rules", "hackathon_team", "hackathon_answer"}
IN_YOUR_NAME = {"register_hackathon"}  # never on the brain's own idea, outside text or not
_LITTLE = frozenset("the and for you com www http https org net add only offline online both remove clear friday app file".split())


def asked(name: str, args: dict, said: str) -> bool:
    """Do their own words ask for just this?"""
    if name not in SAID or not re.search(rf"\b(?:{SAID[name]})", said, re.I):
        return False
    if name not in FROM_YOU:
        return True
    mine = re.sub(r"[\W_]+", "", said.lower())
    words = [w for v in args.values() if isinstance(v, str) for w in re.findall(r"[^\W_]{3,}", v.lower()) if w not in _LITTLE]
    return sum(w in mine or w[:5] in mine for w in words) >= 0.7 * len(words)


FROM_ONE_APP = 5  # tools at most from each connected app
MORE = "more_tools"
CHANGES = re.compile(r"\b(?:create|make|add|write|new|clos|merg|delet|remov|updat|edit|chang|comment|repl|assign|renam|fork|push|upload|complet|finish|mov|archiv|mark|bana|likh|jod|hata)", re.I)
ALSO = {"readme": "file contents", "code": "file contents", "build": "actions", "builds": "actions", "page": "page", "ticket": "issue", "pr": "pull request"}  # what people say, and what apps call it
MAKES = re.compile(r"create|write|add|new|update|edit")
_FIND = {name: re.compile(rf"\b(?:{words})", re.I) for name, (words, _) in GROUPS.items()}


def groups_for(text: str) -> set[str]:
    found = {name for name, words in _FIND.items() if words.search(text)}
    if "hackathons" in found and not re.search(r"\b(?:task|remind|to.?do|list|calendar|event|meeting|schedule|timer|alarm)", text, re.I):
        found -= {"tasks", "calendar"}  # "this week" and "today" are about when it takes place
    return found


def names(groups: set[str], everything: dict, text: str = "", used: set[str] = frozenset()) -> list[str]:  # type: ignore[assignment]
    """In a fixed order, so brains can reuse what they have already read. Connected apps bring their
    own tools, sometimes dozens. They come along only when you mean that app, and of those the ones closest to your words, and any that was just used."""
    known = {n for _, tools in GROUPS.values() for n in tools}
    extra = [n for n in everything if n not in known and n not in ALWAYS and "__" not in n]
    words = re.findall(r"[a-z]{2,}", text.lower())
    said = {w[:5] for w in " ".join([*words, *(ALSO[w] for w in words if w in ALSO)]).split() if len(w) > 2}
    for group in sorted(g for g in groups if g.startswith("app:")):
        own = [n for n in everything if n.startswith(group[4:] + "__")]
        score = {n: sum(3 if w in n.lower() else 1 for w in said if w in n.lower() or w in everything[n].about.lower())
                 + (0.9 if re.search(r"search|find|list|query", n.split("__", 1)[1]) else 0.5 if re.search(r"get|read|fetch|me$", n.split("__", 1)[1]) else 0) for n in own}
        change = bool(CHANGES.search(text))
        for n in own:  # "create an issue" needs issue_write, and "show my issues" doesn't
            reads = getattr(everything[n], "reads", False)
            score[n] += 0 if score[n] < 1 else 2.5 if change and not reads and MAKES.search(n) else 2 if reads and not change else 0
        best = set(sorted(own, key=lambda n: -score[n])[:FROM_ONE_APP])
        extra += [n for n in own if n in best or n in used]
    return [n for n in (*ALWAYS, *(t for g in GROUPS if g in groups for t in GROUPS[g][1]), *extra) if n in everything]


def more_schema(groups: set[str], apps: list[str] = []) -> list[dict]:
    """apps: the connected ones, as "app:notion"."""
    left = [g for g in (*GROUPS, *apps) if g not in groups]
    if not left:
        return []
    return [{"type": "function", "function": {"name": MORE, "description": "Get more of your tools when none of these fit. After this, call the one you need.",
             "parameters": {"type": "object", "properties": {"kind": {"type": "string", "enum": left}, "need": {"type": "string", "description": "What it should do, in a few words, like: create an issue"}}, "required": ["kind"]}}}]
