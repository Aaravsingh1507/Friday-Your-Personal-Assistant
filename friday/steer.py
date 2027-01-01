"""A browser she can use by herself, on the few sites where you have signed in for her.

It is your Edge, Chrome or Brave with a profile of its own, so it knows nothing of your other tabs, logins
or history. You sign in there yourself, in an ordinary window she has no hold of, and she never sees a
password. She steers it over a private pipe between the two programs. The usual way, an open port, would let
any program on this laptop use your logins. It is closed again as soon as she is done."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from queue import Empty, Queue
from urllib.parse import urlsplit

from .config import DATA_DIR
from .policy import Refused
from .window import Window, browser

PROFILE = DATA_DIR / "hackathon-browser"
PLAIN = ["--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-component-update", "--disk-cache-size=20000000", "--hide-crash-restore-bubble"]
QUIETLY = ["--disable-extensions", "--disable-background-networking", "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows",
           "--disable-features=CalculateNativeWinOcclusion", "--no-startup-window"]

# Reads the page the way you would: what is asked, what is filled in already, which buttons there are.
LOOK = r"""(() => {
  const shown = e => { if (!e || !e.getClientRects().length) return false; const s = getComputedStyle(e); return s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > 0.02; };
  const words = e => (e ? (e.innerText || e.textContent || '') : '').replace(/\s+/g, ' ').trim();
  const by = id => { try { return document.getElementById(id); } catch (_) { return null; } };
  const own = e => e.labels && e.labels.length ? words(e.labels[0]) : words(e.closest('label'));
  const INPUTS = 'input,select,textarea,[role=combobox],mat-select';
  const around = (e, skip) => {   // the nearest words in front of it that belong to no other question
    for (let box = e.parentElement, i = 0; box && i < 7; box = box.parentElement, i++) {
      if (box === document.body) break;
      const others = [...box.querySelectorAll(INPUTS)].filter(o => !skip.includes(o) && shown(o) && o.type !== 'hidden');
      if (others.length) break;
      const hit = [...box.querySelectorAll('label,legend,h1,h2,h3,h4,h5,h6,p,span,div,strong')].filter(l => !l.querySelector(INPUTS) && shown(l)
        && !skip.some(o => (o.labels && [...o.labels].some(x => x.contains(l))) || l.contains(o)) && (l.compareDocumentPosition(e) & 4)).map(words).find(t => t && t.length < 240 && /[a-z\u0900-\u097f]/i.test(t));
      if (hit) return hit;
    }
    return '';
  };
  const title = (e, skip) => {
    const l = e.getAttribute('aria-labelledby'), a = l && l.split(/\s+/).map(by).filter(x => x && !e.contains(x)).map(words).join(' ').trim();  // some lists name themselves after what is chosen in them
    return a || (skip.length < 2 && own(e)) || around(e, skip) || e.getAttribute('aria-label') || e.placeholder || e.name || e.id || '';
  };
  const chosen = e => { const t = words(e.querySelector('.mat-mdc-select-value-text,[class*=value]')) || (e.matches('button') ? words(e) : ''); return e.querySelector('[class*=placeholder]') || /^(select|choose|please|--)/i.test(t) ? '' : t; };
  let n = 0; const fields = [], groups = new Map();
  for (const e of document.querySelectorAll(INPUTS)) {
    const type = (e.type || '').toLowerCase(), tag = e.tagName;
    if (['hidden', 'submit', 'image', 'reset'].includes(type) || type === 'button' && tag === 'INPUT' || /captcha/i.test(e.name + e.id)) continue;
    const pick = type === 'radio' || type === 'checkbox';
    if (!shown(e) && !(pick && (shown(e.labels && e.labels[0]) || shown(e.parentElement))) && type !== 'file') continue;
    e.dataset.fri = ++n;
    if (pick && e.name && document.querySelectorAll(`input[name="${CSS.escape(e.name)}"]`).length > 1) {
      if (!groups.has(e.name)) groups.set(e.name, []);
      groups.get(e.name).push(e); continue;
    }
    const label = title(e, [e]);
    fields.push({n, kind: tag === 'SELECT' ? 'select' : tag === 'TEXTAREA' ? 'area' : type === 'checkbox' || type === 'radio' ? 'check' : type === 'file' ? 'file' : tag !== 'INPUT' || e.readOnly && type !== 'date' ? 'combo' : type || 'text',
      label: label.slice(0, 240), hint: (e.placeholder || '').slice(0, 80), name: (e.name || e.id || '').slice(0, 60), must: e.required || e.getAttribute('aria-required') === 'true' || /\*\s*$|\*\s*\(|^\s*\*/.test(label),
      value: pick ? (e.checked ? 'yes' : '') : tag === 'SELECT' ? (e.selectedIndex > 0 || (e.value && !/select|choose/i.test(words(e.options[e.selectedIndex]))) ? words(e.options[e.selectedIndex]) : '') : tag === 'INPUT' || tag === 'TEXTAREA' ? e.value : chosen(e),
      off: !!(e.disabled || e.getAttribute('aria-disabled') === 'true' || e.readOnly && e.value), options: tag === 'SELECT' ? [...e.options].map(words).filter(o => o && !/^(select|choose|--)/i.test(o)).slice(0, 80) : []});
  }
  for (const [name, all] of groups) {
    const label = title(all[0], all), on = all.filter(e => e.checked);
    fields.push({n: +all[0].dataset.fri, kind: all[0].type === 'radio' ? 'radio' : 'checks', label: label.slice(0, 240), hint: '', name: name.slice(0, 60), must: all.some(e => e.required) || /\*/.test(label),
      value: on.map(e => own(e) || words(e.parentElement)).join(', '), off: all.every(e => e.disabled), options: all.map(e => own(e) || words(e.parentElement) || e.value), ns: all.map(e => +e.dataset.fri)});
  }
  fields.sort((a, b) => a.n - b.n);
  const buttons = []; document.querySelectorAll('[data-frib]').forEach(e => { delete e.dataset.frib; delete e.dataset.door; });
  for (const e of document.querySelectorAll('button,[role=button],a,input[type=submit],input[type=button],[id*=register-btn]')) {
    const t = words(e) || e.value || e.getAttribute('aria-label') || '';
    if (!t || t.length > 60 || !shown(e)) continue;
    e.dataset.frib = buttons.length;
    buttons.push({n: buttons.length, text: t, off: !!e.disabled || e.getAttribute('aria-disabled') === 'true' || /\bdisabled\b/.test(e.className), link: e.tagName === 'A' && e.href ? e.href : '', main: e.id === 'un-register-btn'});
  }
  for (const e of document.querySelectorAll('div,span,p')) {  // "Invite Friends" on Unstop can be clicked, but isn't a button
    if ((e.textContent || '').length > 60 || !/^\W*(invite (friends?|members?|team ?mates?)|(add|invite) (team ?)?(members?|mates?))\W*$/i.test(words(e)) || e.closest('button,a,[role=button]') || e.parentElement.closest('[data-door]') || !shown(e) || getComputedStyle(e).cursor !== 'pointer') continue;
    e.dataset.door = 1; e.dataset.frib = buttons.length;
    buttons.push({n: buttons.length, text: words(e), off: /\bdisabled\b/.test(e.className), link: '', main: false});
  }
  const team = document.querySelector('input#team_name');  // Unstop fills in a name of its own, and hides the field until you click that name
  if (team && !shown(team) && !team.readOnly) {
    const e = [...document.querySelectorAll('.team_name_span, .team_name .edit')].find(shown);
    if (e) { e.dataset.frib = buttons.length; buttons.push({n: buttons.length, text: 'team name', off: false, link: '', main: false, team: team.value}); }
  }
  for (const f of fields) {  // the button that belongs to a field: a page can have many that say "Add"
    const e = ['text', 'email'].includes(f.kind) && document.querySelector(`[data-fri="${f.n}"]`);
    for (let p = e && e.parentElement, i = 0; p && i < 6; p = p.parentElement, i++) { const b = [...p.querySelectorAll('[data-frib]')].find(b => e.compareDocumentPosition(b) & 4); if (b) { f.near = +b.dataset.frib; break; } }
  }
  const robot = [...document.querySelectorAll('iframe')].some(f => /recaptcha\/api2\/bframe|hcaptcha.*challenge|challenges\.cloudflare|arkoselabs|recaptcha\/api2\/anchor(?!.*size=invisible)/.test(f.src) && shown(f) && f.getBoundingClientRect().width > 150 && f.getBoundingClientRect().height > 60 && f.getBoundingClientRect().top > -500);
  const wrong = [...document.querySelectorAll('[class*=error],[class*=invalid-feedback],[role=alert],.toast,[class*=toast],[class*=snack]')].filter(shown).map(words).filter(t => t && t.length < 200);
  return {url: location.href, ready: document.readyState, text: words(document.body).slice(0, 12000), fields, buttons, robot, wrong: [...new Set(wrong)].slice(0, 6)};
})()"""


LIST = "[...document.querySelectorAll('[role=option],mat-option,.pac-item,li,[class*=option],[class*=suggest] div,[class*=dropdown] div')].filter(e=>e.getClientRects().length&&e.innerText)"
WAIT = re.compile(r"please wait|loading|one moment|just a (?:moment|second)", re.I)

BUSY = re.compile(r"\W*(?:saving|submitting|processing|please wait|loading|registering|sending|verifying|updating)\b", re.I)


def beside() -> int:
    """Left of everything your screens show."""
    if sys.platform != "win32":
        return -3000
    import ctypes

    return ctypes.windll.user32.GetSystemMetrics(76) - 1600  # where the leftmost screen begins


class Busy(Refused):
    """Your own window with these logins is still open, and two programs can't use them at once."""


class Steered:
    """One tab she steers. Use it in a "with", so that it is always closed again."""

    def __init__(self, hosts: tuple[str, ...], show: bool = False, profile: Path | None = None, program: Path | None = None, local: bool = False):
        self.hosts, self.show, self.local = hosts, show, local  # local: only for tests, which bring their own small website
        self.profile = profile or PROFILE
        self.program = program or browser()
        self.session = ""
        self._next, self._answers, self._lock = 0, {}, threading.Lock()  # type: ignore[var-annotated]

    # ------------------------------------------------------------ the program
    def __enter__(self) -> "Steered":
        if not self.program:
            raise Refused("I need Edge, Chrome or Brave for that.")
        self.profile.mkdir(parents=True, exist_ok=True)
        Window("", self.profile)._tidy()
        orders_in, self._orders = os.pipe()
        self._news, news_out = os.pipe()
        args = [str(self.program), f"--user-data-dir={self.profile}", "--remote-debugging-pipe", *PLAIN, *QUIETLY]
        if sys.platform == "win32":
            import msvcrt

            handles = [msvcrt.get_osfhandle(orders_in), msvcrt.get_osfhandle(news_out)]
            for h in handles:
                os.set_handle_inheritable(h, True)
            info = subprocess.STARTUPINFO(lpAttributeList={"handle_list": handles})
            self.process = subprocess.Popen([*args, f"--remote-debugging-io-pipes={handles[0]},{handles[1]}"], startupinfo=info, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:  # there the browser expects them as numbers 3 and 4
            starter = "import os,sys; a,b=int(sys.argv[1]),int(sys.argv[2]); a2,b2=os.dup(a),os.dup(b); os.dup2(a2,3); os.dup2(b2,4); os.execv(sys.argv[3],sys.argv[3:])"
            self.process = subprocess.Popen([sys.executable, "-c", starter, str(orders_in), str(news_out), *args], pass_fds=(orders_in, news_out), start_new_session=True,
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(orders_in)
        os.close(news_out)
        threading.Thread(target=self._listen, daemon=True).start()
        try:
            place = {} if self.show else {"left": beside(), "top": 0}  # next to your screen, not minimized: a browser draws nothing in a minimized window, and then no list ever opens
            quiet = {} if self.show else {"background": True, "focus": False}  # or what you are typing would land in the form
            tab = self.call("Target.createTarget", {"url": "about:blank", "newWindow": True, "width": 1200, "height": 860, **place, **quiet}, alone=True, patience=30)["targetId"]
            self.session = self.call("Target.attachToTarget", {"targetId": tab, "flatten": True}, alone=True)["sessionId"]
            if not self.show:
                window = self.call("Browser.getWindowForTarget", {"targetId": tab}, alone=True)["windowId"]
                self.call("Browser.setWindowBounds", {"windowId": window, "bounds": {**place, "width": 1200, "height": 860}}, alone=True)
            self.call("Emulation.setFocusEmulationEnabled", {"enabled": True})  # lists close when a window isn't in front, and yours is
            self.call("Page.enable")
            self.call("Browser.setDownloadBehavior", {"behavior": "deny"}, alone=True)
        except BaseException as exc:
            self.__exit__()
            if isinstance(exc, Refused) and "closed" in str(exc):  # it handed over to the window that is open already
                raise Busy("The window where you signed in is still open. Close it, and then I can use it.") from None
            raise
        return self

    def __exit__(self, *_) -> None:
        try:
            self.call("Browser.close", alone=True, patience=4)
        except Refused:
            pass
        try:
            self.process.wait(8)
        except subprocess.TimeoutExpired:
            self.process.kill()
        for end in (self._orders,):
            try:
                os.close(end)
            except OSError:
                pass

    def _listen(self) -> None:
        rest = b""
        while True:
            try:
                piece = os.read(self._news, 1 << 16)
            except OSError:
                piece = b""
            if not piece:
                break
            *whole, rest = (rest + piece).split(b"\0")
            for raw in whole:
                message = json.loads(raw)
                if waiting := self._answers.pop(message.get("id"), None):
                    waiting.put(message)
                elif message.get("method") == "Page.javascriptDialogOpening":  # "Leave this page?" would hold everything up
                    threading.Thread(target=self._answer_dialog, args=(message["params"].get("type"),), daemon=True).start()
        for waiting in list(self._answers.values()):
            waiting.put({"error": {"message": "closed"}})
        os.close(self._news)

    def _answer_dialog(self, kind: str) -> None:
        try:
            self.call("Page.handleJavaScriptDialog", {"accept": kind in ("alert", "beforeunload")})
        except Refused:
            pass

    def call(self, method: str, params: dict | None = None, alone: bool = False, patience: float = 20) -> dict:
        answer: Queue = Queue()
        with self._lock:
            self._next += 1
            self._answers[self._next] = answer
            order = {"id": self._next, "method": method, "params": params or {}, **({} if alone else {"sessionId": self.session})}
            data = json.dumps(order).encode() + b"\0"
            try:
                while data:
                    data = data[os.write(self._orders, data):]
            except OSError:
                raise Refused("My browser window was closed.") from None
        try:
            message = answer.get(timeout=patience)
        except Empty:
            raise Refused("The website took too long.") from None
        if "error" in message:
            raise Refused("My browser window was closed." if message["error"]["message"] == "closed" else f"The browser didn't let me do that: {message['error']['message'][:100]}")
        return message["result"]

    # ------------------------------------------------------------ the page
    def allowed(self, url: str) -> bool:
        """Only the site she is meant to be on, and only over a secure connection."""
        at = urlsplit(url)
        host = (at.hostname or "").lower()
        return (at.scheme == "https" or self.local) and any(host == h or host.endswith("." + h) for h in self.hosts)

    def js(self, code: str, patience: float = 20):
        done = self.call("Runtime.evaluate", {"expression": code, "returnByValue": True, "awaitPromise": True, "userGesture": True}, patience=patience)
        if "exceptionDetails" in done:
            raise Refused("I couldn't read that page.")
        return done["result"].get("value")

    def go(self, url: str) -> dict:
        if not self.allowed(url):
            raise Refused("That link leads to another website, so I left it.")
        self.call("Page.navigate", {"url": url}, patience=40)
        return self.settled()

    def look(self) -> dict:
        for _ in range(8):  # a page that is just being replaced can't answer
            try:
                if page := self.js(LOOK):
                    return page
            except Refused as exc:
                if "closed" in str(exc):
                    raise
            time.sleep(0.4)
        raise Refused("I couldn't read that page.")

    def settled(self, least: float = 1.0, most: float = 20) -> dict:
        """Wait until the page has stopped changing, and look at it. "Please wait" and an empty page don't count: Unstop needs up to ten seconds.
        Nor does a button that says "Saving": who leaves then, loses everything."""
        began, before, since = time.monotonic(), None, time.monotonic()
        while True:
            page = self.look()
            now = (page["url"], len(page["fields"]), len(page["buttons"]), len(page["text"]) // 40)
            if now != before:
                before, since = now, time.monotonic()
            quiet = time.monotonic() - since
            there = page["fields"] or page["buttons"] or quiet > 4 and page["text"] and not WAIT.search(page["text"][:300])
            busy = any(BUSY.match(x["text"]) for x in page["buttons"])
            if page["ready"] == "complete" and quiet >= least and there and not busy or time.monotonic() - began > (60 if busy else most):
                return page
            time.sleep(0.3)

    def click(self, button: int) -> None:
        self.js(f"(()=>{{const e=document.querySelector('[data-frib=\"{int(button)}\"]'); e.scrollIntoView({{block:'center'}}); e.click()}})()")

    def pick(self, n: int) -> None:
        """A radio button or a box to tick. Many sites hide the real one and show a label."""
        self.js(f"(()=>{{const e=document.querySelector('[data-fri=\"{int(n)}\"]'); if(e.checked) return; (e.labels&&e.labels[0]||e).click(); if(!e.checked) e.click()}})()")

    def choose(self, n: int, option: str) -> None:
        self.js("((n,o)=>{const e=document.querySelector(`[data-fri=\"${n}\"]`), i=[...e.options].findIndex(x=>x.innerText.replace(/\\s+/g,' ').trim()===o); e.selectedIndex=i;"
                f"for(const t of ['input','change','blur']) e.dispatchEvent(new Event(t,{{bubbles:true}}))}})({int(n)},{json.dumps(option)})")

    def _offered(self) -> list[str]:
        return self.js(f"{LIST}.filter(e=>e.innerText.trim().length<160&&!e.querySelector('input')).map(e=>e.innerText.replace(/\\s+/g,' ').trim())") or []

    def _new(self, before: set[str], most: float) -> list[str]:
        """What a list shows that wasn't there before, as soon as it has stopped changing."""
        came, until = [], time.monotonic() + most  # type: ignore[var-annotated]
        while time.monotonic() < until:
            time.sleep(0.25)
            now = [t for t in self._offered() if t not in before]
            if now and now == came:
                break
            came = now
        return list(dict.fromkeys(came))[:200]

    def write(self, n: int, text: str) -> list[str]:
        """Types into a field like a person would, and returns the suggestions that came up below it."""
        before = set(self._offered())
        searches = self.js(f"(()=>{{const e=document.querySelector('[data-fri=\"{int(n)}\"]'); e.scrollIntoView({{block:'center',behavior:'instant'}}); e.focus(); if(e.select) e.select();"
                           "return /^(search|select|choose|start typing|type to)/i.test(e.placeholder||'')||!!e.getAttribute('aria-autocomplete')||e.getAttribute('role')==='combobox'})()")
        if searches and len(text) < 80:  # a field with a list below it often only notices real keys
            for c in text:
                key = {"key": c, "windowsVirtualKeyCode": ord(c.upper()) if c.isalnum() and c.isascii() else 0}
                self.call("Input.dispatchKeyEvent", {"type": "keyDown", "text": c, **key})
                self.call("Input.dispatchKeyEvent", {"type": "keyUp", **key})
        else:
            self.call("Input.insertText", {"text": text})
        return self._new(before, 6 if searches else 2)

    def _press(self, find: str) -> bool:
        """A real click on what this JavaScript finds. False if something else lies over it, such as a note about cookies."""
        x, y, free = self.js(f"(()=>{{const e={find}; if(!e) return [0,0,false]; e.scrollIntoView({{block:'center',behavior:'instant'}}); const r=e.getBoundingClientRect(), x=r.x+r.width/2, y=r.y+r.height/2, t=document.elementFromPoint(x,y); return [x,y,!!t&&(e.contains(t)||t.contains(e))]}})()")
        for kind in ("mousePressed", "mouseReleased") if free else ():
            self.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})
        return bool(free)

    def unfold(self, n: int) -> list[str]:
        """Opens a list that isn't a plain one, and returns what you can choose in it."""
        before, at = set(self._offered()), f"document.querySelector('[data-fri=\"{int(n)}\"]')"
        if self._press(at) and (came := self._new(before, 2.5)):
            return came
        self.js(f"{at}.click()")
        return self._new(before, 2.5)

    def take(self, suggestion: str) -> None:
        """Chooses from the open list. With a real click where that is possible: some sites empty the field again after any other."""
        at = f"{LIST}.filter(e=>e.innerText.replace(/\\s+/g,' ').trim()==={json.dumps(suggestion)}).pop()"
        if not self._press(at):
            self.js(f"(()=>{{const e={at}; if(e) for(const t of ['mousedown','mouseup','click']) e.dispatchEvent(new MouseEvent(t,{{bubbles:true,cancelable:true,view:window}}))}})()")
        time.sleep(0.3)

    def leave(self, n: int) -> None:
        self.js(f"(()=>{{const e=document.querySelector('[data-fri=\"{int(n)}\"]'); if(e) e.blur()}})()")

    def enter(self) -> None:
        for kind in ("keyDown", "keyUp"):
            self.call("Input.dispatchKeyEvent", {"type": kind, "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, **({"text": "\r"} if kind == "keyDown" else {})})


def for_you(url: str, profile: Path | None = None) -> None:
    """The same profile in an ordinary window, for you to sign in or to finish something. She has no hold of this one."""
    program = browser()
    if not program:
        raise Refused("I need Edge, Chrome or Brave for that.")
    from . import system

    (profile or PROFILE).mkdir(parents=True, exist_ok=True)
    system.start([str(program), f"--user-data-dir={profile or PROFILE}", "--new-window", *PLAIN, url])
