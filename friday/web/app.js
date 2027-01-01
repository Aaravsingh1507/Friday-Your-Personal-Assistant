"use strict";
// Text always goes in with textContent, so nothing from a file, a website or the model can become code on this page.
const $ = (id) => document.getElementById(id);
const make = (tag, cls, text) => { const el = document.createElement(tag); if (cls) el.className = cls; if (text !== undefined) el.textContent = text; return el; };
const calm = matchMedia("(prefers-reduced-motion: reduce)");
// Writing the same words again would still make the browser lay out and paint them again, and the sound level comes 20 times a second.
const put = (el, text) => { if (el.textContent !== text) el.textContent = text; };
const rise = (el, from = "translateY(.5rem)") => { if (!calm.matches) el.animate([{ opacity: 0, transform: from }, { opacity: 1, transform: "none" }], { duration: 280, easing: "cubic-bezier(.2, .8, .3, 1)" }); };

// The secret arrives in the link, moves to this tab's storage, and leaves the address bar.
let token = location.hash.slice(1);
try { if (token) sessionStorage.setItem("friday", token); else token = sessionStorage.getItem("friday") || ""; } catch { /* storage blocked: works until reload */ }
history.replaceState(null, "", "/");

let ws, leaving = 0, gone = true, state = "idle", awake = false, sleepAt = 0, sleepAfter = 60, micState = "starting", saying = 0, card = null, box = null, skew = 0, parted = false;
let blanks = [], sheet = null, touch = 0, opened = 0;
let board = { tasks: [], timers: [] }, settings = {}, mic = 0, voice = 0, done = [];
const gauges = {};
const send = (m) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(m)); };
const now = () => Date.now() / 1000 - skew;

function connect() {
  ws = new WebSocket(`ws://${location.host}/live`);
  ws.onopen = () => { clearTimeout(leaving); leaving = 0; gone = false; done = []; send({ type: "hello", token }); };
  ws.onmessage = (e) => { const m = JSON.parse(e.data); if (on[m.type]) on[m.type](m); };
  ws.onclose = (e) => {
    gone = true; if (parted) return;
    mode();
    $("her").textContent = e.code === 4401 ? "This window has expired. Start Friday again." : "Friday has stopped. Start her again to continue.";
    if (e.code !== 4401) setTimeout(connect, 2000);
    if (e.code === 4401) clearTimeout(leaving); else if (leaving) return;
    leaving = setTimeout(() => { if (gone) window.close(); }, e.code === 4401 ? 1500 : 8000);  // an old window doesn't stay behind
  };
}

function mode() {
  const m = gone ? "gone" : card || box ? "asking" : micState === "starting" ? "starting" : !awake ? "asleep" : saying > performance.now() || voice > .02 ? "speaking" : state === "thinking" ? "thinking" : "listening";
  if (document.body.dataset.mode !== m) { document.body.dataset.mode = m; pace(); hum(); count(); }
  const word = { gone: "Stopped", asking: "", starting: "Starting", asleep: "Asleep", speaking: "Speaking", thinking: "Working", listening: "Listening" }[m];
  put($("state"), card && !card.number ? "Yes or no?" : box ? "Type it" : micState === "muted" && m !== "asking" ? "Muted" : word);
  $("number").hidden = !(card && card.number); if (card && card.number) put($("number"), String(card.number));
  put($("mic").lastElementChild, micState === "muted" ? "Unmute mic" : "Mute mic"); $("mic").className = micState === "muted" ? "off" : "";
  return m;
}

const on = {
  settings(m) { settings = m; sleepAfter = m.sleep_after_seconds; drawSettings(); },
  awake(m) { awake = m.on; if (m.on) sleepAt = now() + (m.left ?? m.seconds); else { $("you").textContent = ""; $("her").textContent = micState === "muted" ? "I can't hear you. Click “Unmute mic”." : "Say “Wake up Friday”."; if (settings.hide_when_asleep && !settings.can_hide && micState !== "muted") setTimeout(() => { if (!awake) window.close(); }, 700); } if (m.seconds) sleepAfter = m.seconds; mode(); },
  mic(m) { micState = m.state; $("ear").textContent = m.state === "on" ? `Listening through ${m.text}` : m.state === "muted" ? "Her microphone is off. Click “Unmute mic”." : m.state === "error" || m.state === "silent" ? m.text : ""; $("ear").className = m.state === "on" ? "" : "bad"; if (m.state === "muted") $("her").textContent = "I can't hear you. Click “Unmute mic”."; else if (m.state === "on" && !awake && (!$("her").textContent || /Unmute mic/.test($("her").textContent))) $("her").textContent = "Say “Wake up Friday”."; mode(); },
  state(m) { state = m.state; mode(); },
  heard(m) { $("you").textContent = m.text; $("her").textContent = ""; rise($("you")); },
  saying(m) { if ($("her").textContent !== m.text) { $("her").textContent = m.text; rise($("her")); } saying = performance.now() + 400; mode(); },
  bye() { parted = true; $("her").textContent = "Goodbye."; document.body.classList.add("leaving"); setTimeout(() => { window.close(); document.body.classList.remove("leaving"); }, 380); },
  working(m) { if (!card) $("her").textContent = `${m.text}…`; },
  level(m) {
    mic = m.mic; voice = m.voice; if (voice > .02) saying = performance.now() + 350;
    const now = mode(); sound.aim = voice > .02 ? voice : now === "listening" && mic > .05 ? mic : 0; if (sound.aim) hum();
  },
  link(m) {
    $("trouble").textContent = m.ok ? m.problem : ""; $("trouble").hidden = !$("trouble").textContent;
    $("link").className = !m.ok ? "bad" : m.online ? "on" : "";
    $("link").textContent = !m.ok ? m.brain : m.online ? (m.keys.length ? `Online with ${m.brain}` : `Online, thinking with ${m.brain}`) : `Offline${m.allowed ? "" : " by choice"}, thinking with ${m.brain || "the local model"}`;
  },
  body(m) {
    // The bars stay where they are and glide to the new value.
    const row = (name, value, text, high, label = name) => {
      if (!gauges[name]) {
        const d = make("div"), top = make("div"), bar = make("div", "scale"); top.append(make("dt"), make("dd")); bar.append(make("i")); d.append(top, bar); $("gauges").append(d); gauges[name] = d;
      }
      const d = gauges[name]; d.hidden = value === null; if (value === null) return;
      put(d.querySelector("dt"), label); put(d.querySelector("dd"), text); d.className = high ? "high" : ""; d.querySelector("i").style.setProperty("--w", `${Math.min(100, Math.round(value))}%`);
    };
    const speed = (b) => b > 1e6 ? `${(b / 1e6).toFixed(1)} MB/s` : `${Math.round(b / 1e3)} KB/s`, percent = (n) => `${Math.round(n)}%`;
    row("Processor", m.cpu, percent(m.cpu), m.cpu > 90); row("Memory", m.memory, percent(m.memory), m.memory > 90); row("Disk", m.disk, percent(m.disk), m.disk > 92);
    row("Battery", m.battery, `${m.battery}%`, m.battery < 16 && !m.charging, m.charging ? "Battery, charging" : "Battery");
    row("Network", Math.min(100, Math.log10(1 + (m.down + m.up) / 1000) * 25), speed(m.down + m.up));
  },
  action(m) { note(m.title, m.ok ? "" : "failed", m.ok ? "" : m.note); },
  reminder(m) { note(m.text); }, learned(m) { note(m.text); }, notice(m) { notice(m.text); },
  tasks(m) { board = m; skew = Date.now() / 1000 - m.now; drawTasks(); },
  caution(m) { $("caution").hidden = !m.on; },
  read_out(m) { $("read").textContent = m.text ? `“${m.text}”` : ""; $("read").hidden = !m.text; },
  approval(m) {
    card = m; $("ask-title").textContent = `${m.title}?`; $("ask-why").textContent = m.why; $("ask-list").replaceChildren(...m.details.map((d) => make("li", "", d)));
    $("always").hidden = !m.always; $("ask").hidden = false; $("talk").hidden = true; rise($("ask"));
    // A click in the first moments is probably meant for something else.
    $("yes").disabled = $("always").disabled = true; setTimeout(() => { $("yes").disabled = $("always").disabled = false; }, 500);
    tick(); mode();
  },
  approval_done(m) { if (card && card.id === m.id) { card = null; $("ask").hidden = true; $("talk").hidden = false; mode(); } },
  fill(m) {
    const fresh = !box || box.id !== m.id, more = !fresh && m.rows.length > blanks.length; box = m;
    put($("fill-title"), m.title); $("fill-more").hidden = !m.more || m.rows.length > 8;
    if (fresh || more) {
      blanks = m.rows.map((r, row) => Object.fromEntries(Object.keys(r).map((field) => { const e = entry(LABELS[field], r[field], field); e.input.addEventListener("input", () => send({ type: "typed", id: m.id, row, field, value: e.input.value })); return [field, e]; })));
      $("fill-rows").replaceChildren(...blanks.map((r) => { const d = make("div", r.name ? "person" : "person alone"); d.append(...Object.values(r)); return d; }));
    }
    blanks.forEach((r, i) => { for (const field in r) { if (r[field].input.value !== m.rows[i][field]) r[field].input.value = m.rows[i][field]; const w = m.wrong.find(([n, f]) => n === i && f === field); r[field].wrong(w ? w[2] : ""); } });
    if (fresh) {
      $("fill").hidden = false; $("talk").hidden = true; rise($("fill")); mode(); opened = performance.now();
      $("fill-ok").disabled = true; setTimeout(() => { $("fill-ok").disabled = false; }, 500);  // a click in the first moment was meant for something else
    }
    const all = blanks.flatMap((r) => Object.values(r)), bad = m.wrong[0];
    const next = more ? blanks.at(-1).name : bad ? blanks[bad[0]][bad[1]] : fresh ? all.find((e) => !e.input.value) || all.at(-1) : null; if (next) next.input.focus();
  },
  fill_done(m) { if (box && box.id === m.id) { box = null; blanks = []; $("fill-rows").replaceChildren(); $("fill").hidden = true; $("talk").hidden = false; mode(); } },
  panel(m) { if (m.name === "people" && sheet && $("panel").open) look(m.who); else drawPanel(m); },
  details(m) {
    if (!sheet) return; if (!m.wrong.length) { sheet = null; $("panel").close(); return notice("Saved."); }
    for (const e of Object.values(sheet.at)) e.wrong(""); for (const [key, why] of m.wrong) if (sheet.at[key]) sheet.at[key].wrong(why);
    const first = sheet.at[m.wrong[0][0]]; if (first) first.input.focus();
  },
  apps() { if ($("panel").open && shown === "apps") send({ type: "panel", name: "apps" }); },  // one was connected, or the sign-in ended
};

// Newest on top. The same thing twice in a row is one line with a number.
function note(text, cls = "", why = "") {
  const same = done[0] && done[0].text === text && done[0].cls === cls; if (same) { done[0].times++; done[0].why = why; } else done = [{ text, cls, why, times: 1 }, ...done.slice(0, 4)];
  $("just").hidden = false;
  $("done").replaceChildren(...done.map((d) => { const li = make("li", d.cls), s = make("span", "", d.text); if (d === done[0] && !same) rise(li, "translateY(-.5rem)"); s.title = d.text; li.append(s); if (d.times > 1) li.append(make("b", "", `×${d.times}`)); if (d.why) li.append(make("small", "", d.why)); return li; }));
  $("done").scrollTop = 0;
}
function notice(text, ms = 6000) { const n = $("notice"); n.textContent = text; n.hidden = false; clearTimeout(n.timer); n.timer = setTimeout(() => { n.hidden = true; }, ms); }

function days() { const start = new Date(); start.setHours(0, 0, 0, 0); return Array.from({ length: 7 }, (_, i) => { const d = new Date(start); d.setDate(d.getDate() + i); return d; }); }
function dueOn(d, i) { const next = new Date(d); next.setDate(next.getDate() + 1); return board.tasks.filter((t) => t.due && t.due >= (i ? d / 1000 : 0) && t.due < next / 1000).length; }

function drawTasks() {
  const list = board.tasks.slice(0, 7).map((t) => {
    const li = make("li"), box = make("button"); box.type = "button"; box.setAttribute("aria-label", `Mark ${t.title} as done`);
    box.onclick = () => { box.disabled = true; send({ type: "done", id: t.id }); };
    li.append(box, make("span", t.priority === 2 ? "high" : "", t.title));
    const late = t.due && t.due < now();
    if (t.due) li.append(make("small", late ? "late" : "", (late ? `Was due ${t.said}` : t.said[0].toUpperCase() + t.said.slice(1)) + (t.repeat ? `, ${t.repeat}` : "")));
    return li;
  });
  if (board.tasks.length > 7) list.push(make("li", "none", `And ${board.tasks.length - 7} more`));
  week();
  $("tasks").replaceChildren(...(list.length ? list : [make("li", "none", "Nothing on it. Say “remind me tomorrow at five to call home”.")]));
  tick();
}
function tick() {
  const d = new Date(), clock = (s) => { s = Math.max(0, Math.ceil(s)); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return `${h ? `${h}:${String(m).padStart(2, "0")}` : m}:${String(s % 60).padStart(2, "0")}`; };
  put($("clock").firstElementChild, d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }));
  put($("clock").lastElementChild, d.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" }));
  const running = board.timers.filter((t) => t.fires > now() - 3), box = $("timers");
  if (box.dataset.shown !== running.map((t) => t.label + t.fires).join()) {
    box.dataset.shown = running.map((t) => t.label + t.fires).join();
    box.replaceChildren(...running.map((t) => { const p = make("p", "timer glass", t.label[0].toUpperCase() + t.label.slice(1)); p.append(make("b")); return p; }));
  }
  running.forEach((t, i) => put(box.children[i].lastElementChild, clock(t.fires - now())));
  if (card) put($("ask-left"), `Counts as no in ${clock(card.expires - now())}`);
  count();
}
setInterval(tick, 500); setInterval(drawTasks, 60000);

// The dial. Outside in: 60 marks that run out as she gets ready to sleep; your next seven days, thicker with more to do; the sound of whoever is speaking.
// The turning parts are pictures the graphics chip turns by itself, at the full speed of the screen, while this page does nothing. Only sound is drawn picture by picture, and only while there is some.
const TURN = Math.PI * 2, TOP = -Math.PI / 2;
const shape = (tag, set, text) => { const el = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in set) el.setAttribute(k, set[k]); if (text) el.textContent = text; return el; };
const spot = (r, a) => `${(Math.cos(a) * r).toFixed(2)} ${(Math.sin(a) * r).toFixed(2)}`;
const arc = (r, from, long, cls, width) => shape("path", { d: `M${spot(r, from)}A${r} ${r} 0 ${long > Math.PI ? 1 : 0} 1 ${spot(r, from + long)}`, class: cls, "stroke-width": width });
const marks = Array.from({ length: 60 }, (_, i) => shape("path", { d: `M${spot(250, TOP + i / 60 * TURN)}L${spot(i % 5 ? 243 : 239, TOP + i / 60 * TURN)}` }));
$("marks").append(...marks);
$("scale").append(shape("circle", { r: 233, class: "dots" }), ...[0, 1, 2].map((i) => arc(233, i * TURN / 3, .34, "soft", 3)));
$("inner").append(arc(121, 1, .9, "main", 3), arc(121, 2.6, .5, "main", 3)); $("outer").append(arc(114, -1.5, 1.7, "main", 1.6), arc(114, .9, .35, "main", 1.6));

function count() {
  const left = !awake ? 0 : state !== "idle" || card || box || saying > performance.now() ? 60 : Math.max(0, Math.min(60, (sleepAt - now()) / sleepAfter * 60)), cls = left < 11 ? "low" : "lit";
  marks.forEach((mark, i) => { const want = i < left ? cls : ""; if ((mark.getAttribute("class") || "") !== want) mark.setAttribute("class", want); });
}
function week() {
  $("week").replaceChildren(...days().flatMap((d, i) => {
    const n = dueOn(d, i), size = TURN / 7, a = TOP + (i - .5) * size, [x, y] = spot(188, a + size / 2).split(" ");
    return [arc(214, a + .05, size - .1, `${n ? "busy" : "free"}${d.getDay() === 5 ? " friday" : ""}`, n ? Math.min(18, 4 + n * 4) : 1.6), shape("text", { x, y, class: i ? "" : "today" }, i ? d.toLocaleDateString([], { weekday: "short" }) : "Today")];
  }));
}

// How fast it turns: quicker while she works, still while she sleeps or a menu is open.
const turning = [["scale", -48], ["inner", 30], ["outer", -42]].map(([id, s]) => { const a = $(id).animate([{ transform: "rotate(0deg)" }, { transform: `rotate(${s < 0 ? -360 : 360}deg)` }], { duration: Math.abs(s) * 1000, iterations: Infinity }); a.pause(); return a; });
let speed = 0, ramp = 0;
function pace() {
  const m = document.body.dataset.mode, goal = calm.matches || m === "asleep" || m === "gone" || m === "starting" || document.querySelector("dialog[open]") ? 0 : m === "thinking" ? 7 : m === "speaking" ? 1.7 : 1;
  clearInterval(ramp);
  ramp = setInterval(() => {
    speed = Math.abs(goal - speed) < .06 ? goal : speed + (goal - speed) * .3;
    for (const a of turning) { if (!speed) a.pause(); else { a.updatePlaybackRate(speed); if (a.playState !== "running") a.play(); } }
    if (speed === goal) clearInterval(ramp);
  }, 50);
}

// When the room for the dial changes, it glides to its new place and size instead of jumping there.
let seat = null, pane = "";
new ResizeObserver(() => {
  const b = $("stage").getBoundingClientRect(), size = Math.min(b.width, b.height), here = { x: b.left + b.width / 2, y: b.top + b.height / 2, size }, same = pane === `${innerWidth}x${innerHeight}`; pane = `${innerWidth}x${innerHeight}`;
  if (seat && same && !calm.matches && size > 0) {
    const move = [{ transform: `translate(${seat.x - here.x}px, ${seat.y - here.y}px) scale(${seat.size / size})` }, { transform: "none" }], how = { duration: 420, easing: "cubic-bezier(.22, .85, .3, 1)" };
    $("dial").animate(move, how); $("core").animate(move, how); $("ties").animate([{ opacity: 0 }, { opacity: 1 }], how);
  }
  seat = here; const px = Math.round(size * .68 * Math.min(2, devicePixelRatio || 1)); if ($("voice").width !== px) { $("voice").width = $("voice").height = px; hum(); }
  // The lines that tie the dial to the panes beside it
  const wide = b.width + 40, x = wide / 2, y = b.height / 2, r = size / 552 * 250 + 10;
  $("ties").replaceChildren(...(x < r + 60 ? [] : [-1, 1].flatMap((side) => { const from = x + side * r, up = side < 0 ? 34 : -34; return [shape("path", { d: `M${from} ${y}h${side * 26}l${side * 34} ${up}H${side < 0 ? 0 : wide}` }), shape("path", { d: `M${from + 5} ${y}l-5 5l-5-5l5-5z`, class: "knot" })]; })));
}).observe($("stage"));

const TINT = { asking: [255, 122, 134], thinking: [255, 181, 71], speaking: [205, 247, 255] }, ink = $("voice").getContext("2d");
const sound = { level: 0, aim: 0, phase: 0, was: 0, on: false, tint: [95, 227, 242] };
function hum() { if (!sound.on) { sound.on = true; sound.was = performance.now(); requestAnimationFrame(wave); } }
function wave(t) {
  const dt = Math.max(.001, Math.min(.05, (t - sound.was) / 1000)), near = (from, to, quick) => from + (to - from) * (1 - Math.exp(-dt * quick)), want = TINT[document.body.dataset.mode] || [95, 227, 242]; sound.was = t;
  sound.level = near(sound.level, sound.aim, sound.aim > sound.level ? 18 : 7); sound.tint = sound.tint.map((c, i) => near(c, want[i], 9)); if (!calm.matches) sound.phase += dt * (1.3 + sound.level * 4);
  const settled = !sound.aim && sound.level < .004 && sound.tint.every((c, i) => Math.abs(c - want[i]) < 1.5); if (settled) { sound.level = 0; sound.tint = want; }
  const k = $("voice").width / 375.4, p = sound.phase, rgb = sound.tint.map(Math.round).join(", "), push = Math.min(1, sound.level) ** .75 * 44;
  ink.setTransform(k, 0, 0, k, k * 187.7, k * 187.7); ink.clearRect(-188, -188, 376, 376);
  for (const [j, size, alpha, width] of sound.level ? [[2, .55, .3, 1.5], [1, .8, .5, 1.5], [0, 1, 1, 2.2]] : [[0, 0, 1, 2.2]]) {
    ink.beginPath();
    for (let i = 0; i <= 160; i++) {
      const a = i / 160 * TURN, r = 135 + push * size * (.5 + .25 * Math.sin(5 * a + p * 1.3 + j * 1.1) + .15 * Math.sin(8 * a - p * 1.9 + j * 2.3) + .1 * Math.sin(13 * a + p * 2.7 + j));
      if (i) ink.lineTo(Math.cos(a) * r, Math.sin(a) * r); else ink.moveTo(r, 0);
    }
    ink.closePath(); if (!j) { ink.fillStyle = `rgba(${rgb}, .09)`; ink.fill(); ink.lineWidth = 9; ink.strokeStyle = `rgba(${rgb}, .13)`; ink.stroke(); }
    ink.lineWidth = width; ink.strokeStyle = `rgba(${rgb}, ${alpha})`; ink.stroke();
  }
  if (settled) sound.on = false; else requestAnimationFrame(wave);
}

// The only places where something can be typed: names, addresses, numbers and your own details. It is kept as just that, and never read as a command.
const LABELS = { name: "Name", email: "Email address", mobile: "Mobile number" };
let lists = 0;
function entry(label, value, kind, options = []) {
  const el = make("label", "entry"), input = make("input"), why = make("small");
  input.type = "text"; input.value = value; input.autocomplete = "off"; input.spellcheck = false; input.maxLength = kind === "long" ? 600 : 120; if (kind === "email") input.inputMode = "email"; if (kind === "mobile") input.inputMode = "tel";
  if (options.length) { const few = make("datalist"); few.id = "few" + ++lists; few.append(...options.map((o) => { const x = make("option"); x.value = o; return x; })); input.setAttribute("list", few.id); input.placeholder = options.length < 7 ? options.join(" / ") : "Choose one"; el.append(few); }
  el.append(make("span", "", label), input, why); el.input = input; el.wrong = (text) => { put(why, text); input.setAttribute("aria-invalid", String(!!text)); };
  input.addEventListener("input", () => { touch = performance.now(); el.wrong(""); }); return el;
}
// Enter goes on to the next empty field. In the last one, or in one left empty, it means: that's all.
$("fill-rows").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.isComposing || !box) return; e.preventDefault();
  if (performance.now() - opened < 800) return;  // it was meant for the window you were typing in when this one came up
  const all = [...$("fill-rows").querySelectorAll("input")], next = e.target.value ? all.slice(all.indexOf(e.target) + 1).find((i) => !i.value) : null;
  if (next) next.focus(); else send({ type: "fill", id: box.id, ok: true });
});
function drawForm(m) {
  sheet = { me: {}, asks: [], rows: [], gone: [], at: {}, was: {}, list: make("div", "book") }; touch = performance.now();
  const part = (name, ...what) => [make("h3", "", name), ...what], grid = make("div", "own"), add = make("button", "add", "Add a person"); add.type = "button"; add.onclick = () => person().parts.name.input.focus();
  for (const f of m.me) { const e = entry(f.label, f.value, f.kind); sheet.me[f.id] = e; sheet.was[f.id] = f.value; grid.append(e); }
  sheet.asks = m.asks.map((a) => ({ ask: a.ask, el: entry(`${a.title}: ${a.ask}`, "", "long", a.options) }));
  m.people.forEach((p) => person(p)); person();
  $("panel-body").replaceChildren(...(sheet.asks.length ? part("A form wants to know", ...sheet.asks.map((a) => a.el)) : []), ...part("Your people", sheet.list, add), ...part("You", make("p", "", "She fills this in when she signs you up for something. Leave out what you don't want to give."), grid));
}
function person(p = null) {
  const row = make("div", "person"), team = make("label", "mate"), tick = make("input"), out = make("button", "", "Remove"), parts = Object.fromEntries(Object.keys(LABELS).map((k) => [k, entry(LABELS[k], p ? p[k] : "", k)]));
  tick.type = "checkbox"; tick.checked = !!(p && p.team); team.append(make("span", "", "On my team"), tick); out.type = "button";
  const r = { row, parts, tick, was: p ? [p.name, p.email] : ["", ""] }; sheet.rows.push(r);
  out.onclick = () => { if (p) sheet.gone.push(r.was); sheet.rows = sheet.rows.filter((x) => x !== r); row.remove(); if (!sheet.rows.length) person(); };
  out.setAttribute("aria-label", `Remove ${p ? p.name || p.email : "this row"}`); row.append(...Object.values(parts), team, out); sheet.list.append(row); return r;
}
function look(who) {  // whom you named is in front of you
  const said = (who || "").toLowerCase(), empty = () => sheet.rows.find((r) => !Object.values(r.parts).some((e) => e.input.value)) || person();
  let r = said && sheet.rows.find((x) => x.parts.name.input.value.toLowerCase().includes(said)); if (!r) { r = empty(); if (who) r.parts.name.input.value = who; }
  const at = said ? r.parts.email : sheet.asks.length ? sheet.asks[0].el : r.parts.name; at.input.focus(); at.input.select(); at.scrollIntoView({ block: "center" });
}
function saveForm() {
  if (!sheet) return; const value = (e) => e.input.value.trim(), { me, was, rows, asks, gone } = sheet;
  sheet.at = Object.fromEntries([...Object.keys(me).map((k) => [`me.${k}`, me[k]]), ...rows.flatMap((r, n) => Object.keys(r.parts).map((k) => [`people.${n}.${k}`, r.parts[k]]))]);
  send({ type: "details", me: Object.fromEntries(Object.keys(me).filter((k) => value(me[k]) !== was[k]).map((k) => [k, value(me[k])])), gone, answers: Object.fromEntries(asks.map((a) => [a.ask, value(a.el)])),
    people: rows.map((r) => ({ name: value(r.parts.name), email: value(r.parts.email), mobile: value(r.parts.mobile), team: r.tick.checked, was: r.was })) });
}
$("panel-save").onclick = saveForm; $("panel").addEventListener("close", () => { sheet = null; });
$("panel-body").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.isComposing || !sheet || e.target.type !== "text") return; e.preventDefault();
  const all = [...$("panel-body").querySelectorAll("input[type=text]")], next = all[all.indexOf(e.target) + 1]; if (next && !e.ctrlKey) next.focus(); else saveForm();
});
setInterval(() => { if ((sheet || box) && awake && performance.now() - touch < 6e5) send({ type: "busy" }); }, 10000);  // you may be looking up a number, and she shouldn't put the window away meanwhile

let shown = "";
function drawPanel(m) {
  const form = m.name === "people"; $("panel").classList.toggle("wide", form); $("panel-save").hidden = !form; $("panel-close").textContent = form ? "Cancel" : "Done";
  const body = $("panel-body"), title = { people: "You and your people", apps: "Your apps", learned: "What she has learned", permissions: "Allowed without asking", activity: "Activity" }[m.name]; $("panel-title").textContent = title;
  const item = (text, small, buttons) => { const li = make("li"), s = make("span", "", text); if (small) s.append(make("small", "", small)); li.append(s, ...buttons.map(([label, message]) => { const b = make("button", "", label); b.type = "button"; b.setAttribute("aria-label", `${label}: ${text}`); b.onclick = () => send(message); return b; })); return li; };
  const list = (items) => { const ul = make("ul", "items"); ul.append(...items); return ul; };
  shown = m.name;
  if (form) {
    $("panel-note").textContent = "Type here what is easily misheard. It is kept encrypted on this laptop.";
    drawForm(m);
  } else if (m.name === "apps") {
    $("panel-note").textContent = "You sign in on the app's own page in your browser, and she never sees your password. Then ask her about it. What she looks up there goes to her online brain. Changes need the number on her screen, every time.";
    const row = (a) => item(a.text, a.state === "waiting" ? "Sign in on the page in your browser" : a.about, [[a.state ? (a.state === "on" ? "Disconnect" : "Cancel") : "Connect", { type: "app", name: a.id, on: !a.state }]]);
    const all = [...m.own, ...m.apps], on = all.filter((a) => a.state), off = all.filter((a) => !a.state);
    body.replaceChildren(...(on.length ? [make("h3", "", "Connected"), list(on.map(row))] : []), make("h3", "", "You can connect"), list(off.map(row)));
  } else if (m.name === "learned") {
    $("panel-note").textContent = "Kept encrypted on this laptop. It never lets her skip asking you.";
    const parts = [["ask", "May she remember this?"], ["lessons", "How you want her to be"], ["facts", "Facts"], ["talk", "What you talked about lately"], ["heard", "What she had misheard"], ["phrases", "Your phrases"], ["routines", "Routines"], ["habits", "Habits"]].filter(([k]) => m[k].length).flatMap(([k, name]) => [make("h3", "", name),
      list(m[k].map((x) => item(x.text, "", k === "ask" ? [["Yes", { type: "fact", id: x.id, keep: true }], ["No", { type: "fact", id: x.id, keep: false }]] : [["Forget", { type: "remove", group: k, id: x.id }]])))]);
    body.replaceChildren(...(parts.length ? parts : [make("p", "", "Nothing yet. Say “When I say study time, open Antigravity and set a timer for 50 minutes”.")]));
  } else if (m.name === "permissions") {
    $("panel-note").textContent = "You gave these by saying “Yes, always”. Pushing code, moving files and changing things in connected apps can never be on this list.";
    body.replaceChildren(m.allowed.length ? list(m.allowed.map((x) => item(x.text, "", [["Take back", { type: "remove", group: "allowed", id: x.id }]]))) : make("p", "", "Nothing yet. Say “yes, always” when she asks, and it is listed here."));
  } else {
    $("panel-note").textContent = m.text;
    body.replaceChildren(list(m.entries.map((e) => {
      const bits = [new Date(e.ts * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })];
      if (e.asked_by) bits.push(e.asked_by === "you" ? "you asked" : "she chose this step");
      if (["yes", "always", "clicked"].includes(e.approved)) bits.push(e.approved === "always" ? "always allowed" : "you agreed"); if (e.approved === "no") bits.push("you said no");
      if (e.refused || e.error) bits.push(e.refused || e.error);
      return item(e.title || { start: "She started", error: "Error" }[e.kind] || e.kind, bits.join(", "), []);
    })));
  }
  if (!$("panel").open) { $("panel").showModal(); pace(); }
  if (form) look(m.who);
}

function drawSettings() {
  $("set-voice").replaceChildren(...Object.entries(settings.voices).map(([k, about]) => { const o = make("option", "", about); o.value = k; return o; }));
  const nap = $("set-sleep_after_seconds"); if (![...nap.options].some((o) => +o.value === settings.sleep_after_seconds)) { const o = make("option", "", `${settings.sleep_after_seconds} seconds`); o.value = settings.sleep_after_seconds; nap.append(o); }
  for (const k of ["voice", "speech_speed", "sleep_after_seconds", "hide_when_asleep", "learn", "speak_up", "remember_talk", "news"]) {
    const el = $(`set-${k}`); if (el.type === "checkbox") el.checked = settings[k]; else el.value = settings[k];
    el.onchange = () => send({ type: "setting", name: k, value: el.type === "checkbox" ? el.checked : k === "voice" ? el.value : Number(el.value) });
  }
  $("safety").textContent = `${settings.ask_all ? "She asks before every action." : "She asks before opening an app, changing files, closing apps and anything that leaves this laptop."} ${settings.voice_known && settings.voice_lock ? "She knows your voice and ignores others." : "She doesn't know your voice yet, so say “learn my voice”."} Your data is encrypted, with the key in a ${settings.key_place}.`;
  $("folders").replaceChildren(...settings.folders.map((f) => make("li", "", f)));
}

$("core").onclick = () => send({ type: "core" });
$("yes").onclick = () => card && send({ type: "decide", id: card.id, answer: "yes" });
$("always").onclick = () => card && send({ type: "decide", id: card.id, answer: "always" });
$("no").onclick = () => card && send({ type: "decide", id: card.id, answer: "no" });
$("fill-ok").onclick = () => box && send({ type: "fill", id: box.id, ok: true });
$("fill-no").onclick = () => box && send({ type: "fill", id: box.id, ok: false });
$("fill-more").onclick = () => box && send({ type: "typed", id: box.id, row: box.rows.length, field: "name", value: "" });
$("mic").onclick = () => send({ type: "mic", on: micState === "muted" });
$("check").onclick = () => { $("settings").close(); send({ type: "check" }); };
// Using the window counts as company, so she doesn't put it away under your hands.
let touched = 0; for (const kind of ["pointermove", "pointerdown", "keydown", "wheel"]) addEventListener(kind, () => { if (awake && performance.now() - touched > 5000) { touched = performance.now(); send({ type: "busy" }); } }, { passive: true });
$("open-settings").onclick = () => { $("settings").showModal(); pace(); };
for (const d of document.querySelectorAll("dialog")) d.addEventListener("close", pace);
document.querySelectorAll("[data-panel]").forEach((b) => { b.onclick = () => send({ type: "panel", name: b.dataset.panel }); });
document.querySelectorAll(".close").forEach((b) => { b.onclick = () => b.closest("dialog").close(); });
$("quit").onclick = () => { if (confirm("Stop Friday? She won't hear you or remind you until you start her again.")) send({ type: "quit" }); };
drawTasks(); connect();
