"""Your day and your laptop at a glance: the briefing, and the security check.

Both are put together here from facts, without a brain, so they are quick and nothing of them leaves
this laptop. The checks only look. What needs changing, you change in Windows yourself."""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta

import httpx
import psutil

from . import system
from .dates import spoken
from .events import say_day
from .mail import HEAD, Mailbox, matters
from .online import weather
from .people import known
from .policy import Refused, Result, Risk
from .tools import Context, join, tool

HEARD = "(They have just heard their briefing: weather, calendar, tasks, mail and the news you collected. It is private and stays on this laptop. For more, use read_calendar, list_tasks or check_mail.)"


async def _or_nothing(job):
    """One slow or broken part must not hold up the rest."""
    try:
        return await asyncio.wait_for(job, 8)
    except (Refused, asyncio.TimeoutError, httpx.HTTPError, OSError, ValueError, KeyError, IndexError):
        return None


def hello(name: str, now: datetime) -> str:
    return f"{'Good morning' if 4 <= now.hour < 12 else 'Good afternoon' if 12 <= now.hour < 17 else 'Good evening'}, {name}. It's {now:%A}, {now.day} {now:%B}."


def opening(ctx: Context) -> str:
    """How the first talk of a day begins: the day, the date, and your tasks if there are any."""
    now, parts = datetime.now(), []
    tasks = [t for t in ctx.store.open_tasks() if t.due and datetime.fromtimestamp(t.due).date() <= now.date()]
    late = [t for t in tasks if t.due < now.timestamp()]
    due = [t for t in tasks if t.due >= now.timestamp()]
    if due:
        parts.append(f"You have {'one task' if len(due) == 1 else f'{len(due)} tasks'} today: {join([t.title + spoken(datetime.fromtimestamp(t.due)).removeprefix('today') for t in due[:4]])}{f', and {len(due) - 4} more' if len(due) > 4 else ''}.")
    if late:
        parts.append(f"{join([t.title for t in late[:3]])}{f' and {len(late) - 3} more' if len(late) > 3 else ''} {'is' if len(late) == 1 else 'are'} late.")
    return " ".join([hello(ctx.settings.user_name, now), *parts])


async def planned(ctx: Context) -> str:
    """What is still on your calendar today, if you have connected one."""
    if not (ctx.calendar and ctx.calendar.link):
        return ""
    now = datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    left = [e for e in await _or_nothing(ctx.calendar.between(today, today + timedelta(days=1))) or [] if e.end > now or e.start > now]
    return say_day(left, "today") if left else ""


@tool(Risk.READ, "Short overview of the day: weather, calendar, tasks, important new mail and battery. The user hears it directly.")
async def briefing(ctx: Context) -> Result:
    now = datetime.now()
    if now.hour >= 5:
        ctx.store.set_meta("greeted", f"{now:%Y-%m-%d}")  # so she doesn't start it again by herself
    today, online = now.replace(hour=0, minute=0, second=0, microsecond=0), bool(getattr(ctx.brains, "online", False))
    address, password = ctx.store.kept("gmail_address"), ctx.store.kept("gmail_password")
    nothing = lambda: asyncio.sleep(0)
    people = list(known(ctx.store).values())
    sky, events, mails = await asyncio.gather(
        _or_nothing(weather(ctx, day="now") if online and ctx.settings.city else nothing()),
        _or_nothing(ctx.calendar.between(today, today + timedelta(days=1)) if ctx.calendar and ctx.calendar.link else nothing()),
        _or_nothing(asyncio.to_thread(Mailbox(address, password).find, matters(people), 5, HEAD) if online and password else nothing()))

    parts = [hello(ctx.settings.user_name, now)]
    if sky:
        parts.append(sky.say)
    if events is not None:
        left = [e for e in events if e.end > now or e.start > now]
        parts.append(say_day(left, "today") if left or not events else "Nothing more on your calendar today.")
    tasks = ctx.store.open_tasks()
    late = [t for t in tasks if t.due and t.due < now.timestamp()]
    due = [t for t in tasks if t.due and t.due >= now.timestamp() and datetime.fromtimestamp(t.due).date() == now.date()]
    if late:
        parts.append(f"{len(late)} task{' is' if len(late) == 1 else 's are'} late: {join([t.title for t in late[:3]])}.")
    if due:
        parts.append(f"{'Still due' if late else 'Due'} today: {join([t.title + spoken(datetime.fromtimestamp(t.due)).removeprefix('today') for t in due[:4]])}.")
    if not late and not due:
        soon = next((t for t in tasks if t.due), None)
        parts.append("No tasks due today." + (f" The next one is {soon.title}, {spoken(datetime.fromtimestamp(soon.due))}." if soon else ""))
    if mails is not None:
        found, total = mails
        who = list(dict.fromkeys(re.sub(r"[^\w\s.&'-]+", " ", m.who)[:40].strip() for m in found))[:3]
        parts.append(f"{total} new email{' looks' if total == 1 else 's look'} important, from {join(who)}." if total else "No important new mail.")
    battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    if battery and battery.percent < 30 and not battery.power_plugged:
        parts.append(f"Your battery is at {battery.percent:.0f} percent, so plug in soon.")
    if ctx.world and ctx.settings.news and (new := ctx.world.short()):
        parts.append(new)
    return Result(True, " ".join(parts), private=True, told=HEARD)


# ---------------------------------------------------------------- is the laptop safe?
FACTS = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8; $o = @{}
try { $d = Get-MpComputerStatus -ErrorAction Stop; $o.defender = [bool]$d.RealTimeProtectionEnabled; $o.age = [double]$d.AntivirusSignatureAge } catch {}
try { $o.guards = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction Stop | ForEach-Object { @{ name = $_.displayName; state = [int]$_.productState } }) } catch {}
try { $o.open = @(Get-NetFirewallProfile -ErrorAction Stop | Where-Object { "$($_.Enabled)" -ne 'True' } | ForEach-Object { "$($_.Name)" }) } catch {}
try { $u = Get-CimInstance Win32_QuickFixEngineering -ErrorAction Stop | ForEach-Object { $_.InstalledOn } | Where-Object { $_ } | Sort-Object | Select-Object -Last 1; if ($u) { $o.updated = $u.ToString('yyyy-MM-dd') } } catch {}
try { $o.starts = @(Get-CimInstance Win32_StartupCommand -ErrorAction Stop | ForEach-Object { "$($_.Name)" }) } catch {}
$o | ConvertTo-Json -Depth 4 -Compress
"""


def safety(store) -> tuple[list[str], list[str]]:
    """(what is wrong, what is fine). Reads what Windows tells every program."""
    if system.OS != "Windows":
        raise Refused("I can only check that on Windows.")
    try:
        facts = json.loads(system.powershell(FACTS, timeout=40))
    except (Refused, OSError, ValueError, TimeoutError) as exc:
        raise Refused("Windows didn't tell me about its security.") from exc
    wrong, fine = [], []
    on = [g["name"] for g in facts.get("guards") or [] if g["state"] >> 8 & 0xF0 == 0x10]
    if facts.get("defender") or on:
        fine.append(f"{on[0] if on else 'Windows Defender'} is watching for viruses")
        if facts.get("defender") and facts.get("age", 0) > 7:
            wrong.append(f"your virus protection hasn't been updated for {facts['age']:.0f} days")
    elif "guards" in facts or "defender" in facts:
        wrong.append("no virus protection is switched on")
    if facts.get("open"):
        wrong.append(f"the Windows firewall is off for {join([n.lower() for n in facts['open']])} networks")
    elif "open" in facts:
        fine.append("the firewall is on")
    if facts.get("updated"):
        days = (datetime.now() - datetime.strptime(facts["updated"], "%Y-%m-%d")).days
        (wrong if days > 60 else fine).append(f"Windows was last updated {'today' if days < 1 else 'yesterday' if days == 1 else f'{days} days ago'}")
    names = sorted({" ".join(re.sub(r"[^\w\s.&()-]+", " ", n).split())[:40] for n in facts.get("starts") or []} - {""})
    known = json.loads(store.kept("starts_with_windows") or "null")
    if names:
        store.keep("starts_with_windows", json.dumps(sorted({*names, *(known or [])})))
        if known is not None and (new := [n for n in names if n not in known]):
            wrong.append(f"{join(new[:3])} now start{'s' if len(new) == 1 else ''} together with your laptop, which is new. If you didn't install {'that' if len(new) == 1 else 'those'}, have a look at Startup apps in Task Manager")
    return wrong, fine


def say_safety(wrong: list[str], fine: list[str]) -> str:
    first = lambda text: text[0].upper() + text[1:]
    good = f"{first(join(fine))}." if fine else ""
    if not wrong:
        return f"Your laptop looks safe. {good}".strip()
    return f"{'One thing needs' if len(wrong) == 1 else f'{len(wrong)} things need'} you. {' '.join(first(w) + '.' for w in wrong)} {good}".strip()


@tool(Risk.READ, "Check whether this laptop is safe: virus protection, firewall, Windows updates, and new programs that start by themselves.", looks="Check your laptop's security")
async def security_check(ctx: Context) -> Result:
    return Result(True, say_safety(*await asyncio.to_thread(safety, ctx.store)), private=True, told="(They have heard the result of the security check.)")
