"""The form in her window for everything that is easily misheard: your own details, the people you know, your team,
and what a hackathon's form still wants to know. It opens with a click on People, or when you say "let me type it".

What is typed lands in one of these fields and nowhere else. It is never read as a command, it can't say yes to
anything, there is no field for a password, and she doesn't pass addresses or numbers to an online brain."""
from __future__ import annotations

from . import hackathons as hacks
from . import people
from .policy import Plan, Refused, Result, Risk
from .tools import Context, tool

ME = [("call", "She calls you", "name"), ("first", "First name", "name"), ("last", "Last name", "name"), ("team_name", "Your team's name", "text"), ("email", "Email for sign-ups", "email"), ("mobile", "Mobile number", "mobile"),
      ("college", "College", "text"), ("course", "Course", "text"), ("branch", "Branch", "text"), ("year", "Year of study", "text"), ("graduation", "Finishing in (year)", "text"), ("city", "City and state", "text"),
      ("gender", "Gender", "text"), ("abled", "Differently abled?", "text"), ("github", "GitHub link", "text"), ("linkedin", "LinkedIn link", "text")]
ALSO = [("born", "Date of birth", "text"), ("roll", "Roll number", "text"), ("state", "State", "text"), ("country", "Country", "text"), ("kind", "You are a", "text"),
        ("portfolio", "Portfolio link", "text"), ("resume", "Resume link", "text")]  # only shown once a form of yours had them


def fields(h: dict) -> list[tuple[str, str, str]]:
    return [*ME, *(f for f in ALSO if h["me"].get(f[0]))]


def form(ctx: Context) -> dict:
    """Everything the form shows."""
    h = hacks.load(ctx.store)
    now = {"email": ctx.store.kept("gmail_address"), **h["me"], "call": ctx.settings.user_name, "team_name": h["team_name"]}
    team, everyone = {m["email"]: m["name"] for m in h["team"]}, people.book(ctx.store)
    everyone += [{"name": name, "email": email, "mobile": ""} for email, name in team.items() if email not in {p["email"] for p in everyone}]
    return {"me": [{"id": name, "label": label, "kind": kind, "value": str(now.get(name) or "")} for name, label, kind in fields(h)],
            "people": [{**p, "team": p["email"] in team} for p in everyone],
            "asks": [{"title": a["title"], "ask": a["ask"], "options": a.get("options") or []} for a in h["asks"]]}


def keep(ctx: Context, m: dict) -> tuple[list[list[str]], str, str]:
    """Keeps what was typed. Everything is checked first: if something is wrong nothing is kept, and each problem comes back with its field.
    Returns the problems, the name she should call you if that changed, and what she says."""
    store, h = ctx.store, hacks.load(ctx.store)
    typed, wrong = {str(k): str(v) for k, v in dict(m["me"]).items()}, []
    me: dict[str, str] = {}
    for name, _, kind in fields(h):
        if name in typed:
            me[name], problem = people.checked(kind, typed[name])
            if problem:
                wrong.append([f"me.{name}", problem])
    given = [{k: str(p[k]) for k in ("name", "email", "mobile")} | {"team": p["team"] is True, "was": (str(p["was"][0]), str(p["was"][1]))} for p in list(m["people"])[:300]]
    rows, bad = people.check([{k: p[k] for k in ("name", "email", "mobile")} for p in given], addressed=False)
    wrong += [[f"people.{n}.{kind}", why] for n, kind, why in bad]
    rows = [{**given[p["n"]], **p} for p in rows]
    team = [p for p in rows if p["team"]]
    wrong += [[f"people.{p['n']}.email", "She needs an address to invite them."] for p in team if not p["email"]]
    if len(team) > 9:
        wrong.append([f"people.{team[9]['n']}.email", "That's more people than any hackathon allows."])
    open_asks = {a["ask"] for a in h["asks"]}
    answers = {str(ask): people.checked("long", said)[0] for ask, said in dict(m["answers"]).items() if str(ask) in open_asks and str(said).strip()}
    if wrong:
        return wrong, "", ""

    for name, email in m["gone"]:
        people.remove(store, str(name), str(email))
    before = {(p["name"], p["email"]): p["mobile"] for p in people.book(store)}
    for p in rows:
        if before.get((p["name"], p["email"])) != p["mobile"]:
            people.save(store, p["name"], p["email"], p["mobile"], was=p["was"])
    with hacks.change(store) as now:
        for name, value in me.items():
            if name == "team_name":
                now["team_name"] = value[:40]
            elif name != "call":
                now["me"].pop(name, None)
                if value and not (name == "email" and value == store.kept("gmail_address").lower()):
                    hacks.told_me(now, name, value)
        if {"first", "last"} & set(me):
            now["me"].pop("name", None)  # then it is made of these two
        shown, old = {e for p in given for e in (p["was"][1], p["email"])} | {str(g[1]) for g in m["gone"]}, [t["email"] for t in now["team"]]
        team.sort(key=lambda p: old.index(p["was"][1]) if p["was"][1] in old else 99)
        mates = [t for t in now["team"] if t["email"] not in shown] + [{"name": p["name"] or p["email"].split("@")[0], "email": p["email"]} for p in team]  # who joined by voice in the meantime stays
        if mates != now["team"]:
            now["team"], now["next"] = mates, 0.0
    store.log(kind="action", tool="type_details", asked_by="you", title="Kept the details you typed", approved="clicked", ok=True)
    line = ""
    if answers:
        try:
            line = hacks.answered(ctx, answers).say
        except Refused as exc:  # another long job is running
            line = f"I've kept your answers. {exc}"
    return [], me.get("call", ""), line


@tool(Risk.WRITE, "Open the form in her window where the user types what is easily misheard or wants to correct it: names, email addresses, phone numbers, their team, their own details for sign-ups, and answers a form asked for.",
      who="The person it is about, if they named one?")
def type_details(ctx: Context, who: str = "") -> Plan:
    def go() -> Result:
        ctx.open_form(who[:60])
        return Result(True, "It's open. Type it in and press Save.")
    return Plan("Open the form for names and addresses", go)
