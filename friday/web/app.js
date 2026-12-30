"use strict";
// Text always goes in with textContent, so nothing from a file, a website or the model can become code on this page.
const $ = (id) => document.getElementById(id);
const make = (tag, cls, text) => { const el = document.createElement(tag); if (cls) el.className = cls; if (text !== undefined) el.textContent = text; return el; };
const calm = matchMedia("(prefers-reduced-motion: reduce)");

// The secret arrives in the link, moves to this tab's storage, and leaves the address bar.
let token = location.hash.slice(1);
try { if (token) sessionStorage.setItem("friday", token); else token = sessionStorage.getItem("friday") || ""; } catch { /* storage blocked: works until reload */ }
history.replaceState(null, "", "/");

let ws, leaving = 0, gone = true, state = "idle", awake = false, sleepAt = 0, sleepAfter = 60, micState = "starting", saying = 0, card = null, skew = 0;
let board = { tasks: [], timers: [] }, settings = {}, mic = 0, voice = 0, done = [];
const send = (m) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(m)); };
const now = () => Date.now() / 1000 - skew;

function connect() {
  ws = new WebSocket(`ws://${location.host}/live`);
  ws.onopen = () => { clearTimeout(leaving); leaving = 0; gone = false; done = []; send({ type: "hello", token }); };
  ws.onmessage = (e) => { const m = JSON.parse(e.data); if (on[m.type]) on[m.type](m); };
  ws.onclose = (e) => {
    gone = true; mode();
    $("her").textContent = e.code === 4401 ? "This window has expired. Start Friday again." : "Friday has stopped. Start her again to continue.";
    if (e.code !== 4401) setTimeout(connect, 2000);
    if (e.code === 4401) clearTimeout(leaving); else if (leaving) return;
    leaving = setTimeout(() => { if (gone) window.close(); }, e.code === 4401 ? 1500 : 8000);  // an old window doesn't stay behind
  };
}

function mode() {
  const m = gone ? "gone" : card ? "asking" : micState === "starting" ? "starting" : !awake ? "asleep" : saying > performance.now() || voice > .02 ? "speaking" : state === "thinking" ? "thinking" : "listening";
  document.body.dataset.mode = m;
  const word = { gone: "Stopped", asking: "", starting: "Starting", asleep: "Asleep", speaking: "Speaking", thinking: "Working", listening: "Listening" }[m];
  $("state").textContent = micState === "muted" && m !== "asking" ? "Muted" : word;
  $("number").hidden = !(card && card.number); if (card && card.number) $("number").textContent = card.number; else if (card) $("state").textContent = "Yes or no?";
  $("mic").textContent = micState === "muted" ? "Turn microphone on" : "Mute microphone"; $("mic").className = micState === "muted" ? "off" : "";
  return m;
}

const on = {
  settings(m) { settings = m; sleepAfter = m.sleep_after_seconds; drawSettings(); },
  awake(m) { awake = m.on; if (m.on) sleepAt = now() + (m.left ?? m.seconds); else { $("you").textContent = ""; $("her").textContent = "Say “Wake up Friday”."; if (settings.hide_when_asleep && !settings.can_hide) setTimeout(() => { if (!awake) window.close(); }, 700); } if (m.seconds) sleepAfter = m.seconds; mode(); },
  mic(m) { micState = m.state; $("ear").textContent = m.state === "on" ? `Listening through ${m.text}` : m.state === "error" || m.state === "silent" ? m.text : ""; $("ear").className = m.state === "on" ? "" : "bad"; if (m.state === "on" && !awake && !$("her").textContent) $("her").textContent = "Say “Wake up Friday”."; mode(); },
  state(m) { state = m.state; mode(); },
  heard(m) { $("you").textContent = m.text; $("her").textContent = ""; },
  saying(m) { $("her").textContent = m.text; saying = performance.now() + 400; mode(); },
  working(m) { if (!card) $("her").textContent = `${m.text}…`; },
  level(m) { mic = m.mic; voice = m.voice; if (voice > .02) saying = performance.now() + 350; mode(); },
  link(m) {
    $("trouble").textContent = m.ok ? m.problem : ""; $("trouble").hidden = !$("trouble").textContent;
    $("link").className = !m.ok ? "bad" : m.online ? "on" : "";
    $("link").textContent = !m.ok ? m.brain : m.online ? (m.keys.length ? `Online with ${m.brain}` : `Online, thinking with ${m.brain}`) : `Offline${m.allowed ? "" : " by choice"}, thinking with ${m.brain || "the local model"}`;
  },
  body(m) {
    const row = (name, value, text, high) => { const d = make("div", high ? "high" : ""), top = make("div"), bar = make("div", "scale"), fill = make("i"); top.append(make("dt", "", name), make("dd", "", text)); fill.style.setProperty("--w", `${value}%`); bar.append(fill); d.append(top, bar); return d; };
    const speed = (b) => b > 1e6 ? `${(b / 1e6).toFixed(1)} MB/s` : `${Math.round(b / 1e3)} KB/s`;
    $("gauges").replaceChildren(row("Processor", m.cpu, `${Math.round(m.cpu)}%`, m.cpu > 90), row("Memory", m.memory, `${Math.round(m.memory)}%`, m.memory > 90), row("Disk", m.disk, `${Math.round(m.disk)}%`, m.disk > 92),
      ...(m.battery === null ? [] : [row(m.charging ? "Battery, charging" : "Battery", m.battery, `${m.battery}%`, m.battery < 16 && !m.charging)]),
      row("Network", Math.min(100, Math.log10(1 + (m.down + m.up) / 1000) * 25), speed(m.down + m.up)));
  },
  action(m) { note(m.ok ? m.title : `${m.title}. ${m.note}`, m.ok ? "" : "failed"); },
  reminder(m) { note(m.text, ""); }, learned(m) { note(m.text, ""); }, notice(m) { notice(m.text); },
  tasks(m) { board = m; skew = Date.now() / 1000 - m.now; drawTasks(); },
  caution(m) { $("caution").hidden = !m.on; },
  read_out(m) { $("read").textContent = m.text ? `“${m.text}”` : ""; $("read").hidden = !m.text; },
  approval(m) {
    card = m; $("ask-title").textContent = `${m.title}?`; $("ask-why").textContent = m.why; $("ask-list").replaceChildren(...m.details.map((d) => make("li", "", d)));
    $("always").hidden = !m.always; $("ask").hidden = false; $("talk").hidden = true;
    // A click in the first moments is probably meant for something else.
    $("yes").disabled = $("always").disabled = true; setTimeout(() => { $("yes").disabled = $("always").disabled = false; }, 500);
    tick(); mode();
  },
  approval_done(m) { if (card && card.id === m.id) { card = null; $("ask").hidden = true; $("talk").hidden = false; mode(); } },
  panel(m) { drawPanel(m); },
};

function note(text, cls) { done = [...done.slice(-4), [text, cls]]; $("done-title").hidden = false; $("done").replaceChildren(...done.map(([t, c]) => make("li", c, t))); }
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
  $("tasks").replaceChildren(...(list.length ? list : [make("li", "none", "Nothing on it. Say “remind me tomorrow at five to call home”.")]));
  tick();
}
function tick() {
  const d = new Date(), clock = (s) => { s = Math.max(0, Math.ceil(s)); const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60; return `${h ? `${h}:${String(m).padStart(2, "0")}` : m}:${String(s % 60).padStart(2, "0")}`; };
  $("clock").firstElementChild.textContent = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  $("clock").lastElementChild.textContent = d.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
  $("timers").replaceChildren(...board.timers.filter((t) => t.fires > now() - 3).map((t) => { const p = make("p", "timer", t.label[0].toUpperCase() + t.label.slice(1)); p.append(make("b", "", clock(t.fires - now()))); return p; }));
  if (card) $("ask-left").textContent = `Counts as no in ${clock(card.expires - now())}`;
}
setInterval(tick, 500); setInterval(drawTasks, 60000);

// The rings. Outside in: 60 marks that run out as she gets ready to sleep; your next seven days, thicker with more to do; the sound of whoever is speaking.
const canvas = $("rings"), g = canvas.getContext("2d"), C = { line: "#15465A", dim: "#2C6B80", cyan: "#5FE3F2", ice: "#DDF8FC", amber: "#FFB547", coral: "#FF6B78" };
const trail = new Array(96).fill(0); let spin = 0, drawn = 0, last = 0, wakeness = 0;
function ring(r, from, to, width, color, glow = 0) { g.beginPath(); g.arc(0, 0, r, from, to); g.lineWidth = width; g.strokeStyle = color; g.shadowBlur = glow; g.shadowColor = color; g.stroke(); g.shadowBlur = 0; }
function frame(t) {
  requestAnimationFrame(frame);
  const m = document.body.dataset.mode, still = calm.matches, gap = m === "asleep" || m === "gone" ? 80 : 24;
  if (t - last < gap || document.hidden) return;
  const dt = Math.min(.1, (t - last) / 1000); last = t; drawn = Math.min(1, drawn + dt * (still ? 99 : 1.1)); wakeness += ((m === "asleep" || m === "gone" ? 0 : 1) - wakeness) * Math.min(1, dt * 9);
  const box = canvas.getBoundingClientRect(), ratio = Math.min(2, devicePixelRatio || 1), w = Math.round(box.width * ratio), h = Math.round(box.height * ratio);
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  g.setTransform(ratio, 0, 0, ratio, w / 2, h / 2); g.clearRect(-w, -h, w * 2, h * 2);
  const R = Math.min(box.width, box.height) / 2 - 26, top = -Math.PI / 2, ease = 1 - (1 - drawn) ** 3, main = m === "asking" ? C.coral : m === "thinking" ? C.amber : C.cyan;
  if (R < 60) return;
  if (!still) spin += dt * (m === "thinking" ? 2.4 : m === "asleep" ? .05 : .22);
  g.globalAlpha = .4 + .6 * wakeness;

  // 60 marks
  const left = !awake ? 0 : state !== "idle" || card || voice > .02 ? 60 : Math.max(0, Math.min(60, (sleepAt - now()) / sleepAfter * 60));
  for (let i = 0; i < 60 * ease; i++) {
    const a = top + i / 60 * Math.PI * 2, lit = i < left, long = i % 5 === 0 ? 11 : 7;
    g.beginPath(); g.moveTo(Math.cos(a) * R, Math.sin(a) * R); g.lineTo(Math.cos(a) * (R - long), Math.sin(a) * (R - long));
    g.lineWidth = lit ? 2.2 : 1.2; g.strokeStyle = lit ? (left < 11 ? C.amber : C.cyan) : C.line; g.stroke();
  }
  // A slow scale that speeds up while she works, and lines that tie the side panels to the rings
  g.save(); g.rotate(-spin * .6); g.setLineDash([2, 5]); ring(R - 17, 0, Math.PI * 2 * ease, 3, C.line); g.setLineDash([]);
  for (let i = 0; i < 3; i++) ring(R - 17, i * 2.094, i * 2.094 + .34 * ease, 3, C.dim); g.restore();
  if (box.width / 2 > R + 40) for (const side of [-1, 1]) {
    const from = side * (R + 10), to = side * (from * side + (box.width / 2 - R - 10) * ease), y = side < 0 ? 34 : -34;
    g.beginPath(); g.moveTo(from, 0); g.lineTo(from + side * 26, 0); g.lineTo(from + side * (26 + Math.abs(y)), y); g.lineTo(to, y); g.lineWidth = 1; g.strokeStyle = C.line; g.stroke();
    g.beginPath(); g.moveTo(from + side * 5, 0); g.lineTo(from, 5); g.lineTo(from - side * 5, 0); g.lineTo(from, -5); g.fillStyle = main; g.fill();
  }
  // Seven days
  g.font = "500 13px Saira, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle";
  days().forEach((d, i) => {
    const n = dueOn(d, i), size = Math.PI * 2 / 7, a = top + i * size - size / 2, color = d.getDay() === 5 ? C.amber : C.cyan, thick = n ? Math.min(18, 4 + n * 4) : 1.5, r = R - 36;
    ring(r, a + .05, a + .05 + (size - .1) * ease, thick, n ? color : C.dim, n && wakeness > .5 ? 9 : 0);
    const mid = a + size / 2, lr = R - 60; if (R < 190) return; g.fillStyle = i ? "#7FAEBE" : C.ice; g.fillText(i ? d.toLocaleDateString([], { weekday: "short" }) : "Today", Math.cos(mid) * lr, Math.sin(mid) * lr);
  });
  // Voice
  const level = Math.max(mic * (m === "listening" ? 1 : .25), voice); trail.unshift(level); trail.pop();
  const base = Math.max(82, R * .54), reach = Math.max(12, R - 76 - base);
  g.beginPath();
  for (let i = 0; i <= 192; i++) {
    const k = i <= 96 ? i : 192 - i, v = trail[Math.min(95, Math.floor(k * .55))] * (.55 + .45 * Math.sin(k * 1.9 + spin * 5)), r = base + Math.min(1, v) * reach, a = Math.PI / 2 + i / 192 * Math.PI * 2;
    if (i) g.lineTo(Math.cos(a) * r, Math.sin(a) * r); else g.moveTo(Math.cos(a) * r, Math.sin(a) * r);
  }
  g.closePath(); g.lineWidth = 2; g.strokeStyle = voice > .02 ? C.ice : main; g.shadowBlur = 14 * wakeness; g.shadowColor = main; g.stroke(); g.shadowBlur = 0; g.globalAlpha *= .1; g.fillStyle = main; g.fill(); g.globalAlpha = .4 + .6 * wakeness;
  // Core
  const c = Math.max(72, base - 14);
  [[c, .9, 1], [c, .5, 2.6], [c - 7, 1.7, -1.5], [c - 7, .35, .9]].forEach(([r, long, at], i) => ring(r, spin * (i < 2 ? 1 : -.7) + at, spin * (i < 2 ? 1 : -.7) + at + long * ease, i < 2 ? 3 : 1.5, main, 6 * wakeness));
}
requestAnimationFrame(frame);

function drawPanel(m) {
  const body = $("panel-body"), title = { learned: "What she has learned", permissions: "Allowed without asking", activity: "Activity" }[m.name]; $("panel-title").textContent = title;
  const item = (text, small, buttons) => { const li = make("li"), s = make("span", "", text); if (small) s.append(make("small", "", small)); li.append(s, ...buttons.map(([label, message]) => { const b = make("button", "", label); b.type = "button"; b.setAttribute("aria-label", `${label}: ${text}`); b.onclick = () => send(message); return b; })); return li; };
  const list = (items) => { const ul = make("ul", "items"); ul.append(...items); return ul; };
  if (m.name === "learned") {
    $("panel-note").textContent = "Kept encrypted on this laptop. It never lets her skip asking you.";
    const parts = [["ask", "May she remember this?"], ["facts", "Facts"], ["phrases", "Your phrases"], ["routines", "Routines"], ["habits", "Habits"]].filter(([k]) => m[k].length).flatMap(([k, name]) => [make("h3", "", name),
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
  if (!$("panel").open) $("panel").showModal();
}

function drawSettings() {
  $("set-voice").replaceChildren(...Object.entries(settings.voices).map(([k, about]) => { const o = make("option", "", about); o.value = k; return o; }));
  const nap = $("set-sleep_after_seconds"); if (![...nap.options].some((o) => +o.value === settings.sleep_after_seconds)) { const o = make("option", "", `${settings.sleep_after_seconds} seconds`); o.value = settings.sleep_after_seconds; nap.append(o); }
  for (const k of ["voice", "speech_speed", "sleep_after_seconds", "hide_when_asleep", "learn"]) {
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
$("mic").onclick = () => send({ type: "mic", on: micState === "muted" });
$("check").onclick = () => { $("settings").close(); send({ type: "check" }); };
// Using the window counts as company, so she doesn't put it away under your hands.
let touched = 0; for (const kind of ["pointermove", "pointerdown", "keydown", "wheel"]) addEventListener(kind, () => { if (awake && performance.now() - touched > 5000) { touched = performance.now(); send({ type: "busy" }); } }, { passive: true });
$("open-settings").onclick = () => $("settings").showModal();
document.querySelectorAll("[data-panel]").forEach((b) => { b.onclick = () => send({ type: "panel", name: b.dataset.panel }); });
document.querySelectorAll(".close").forEach((b) => { b.onclick = () => b.closest("dialog").close(); });
$("quit").onclick = () => { if (confirm("Stop Friday? She won't hear you or remind you until you start her again.")) send({ type: "quit" }); };
drawTasks(); connect();
