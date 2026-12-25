"use strict";
/* The demo on the page: sounds lying on the keys, played from recordings of a real QS7. DATA comes from data.js. */
const $ = id => document.getElementById(id), LOW = 28, HIGH = 103, MOST = 6;
const NOTES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const white = k => ![1, 3, 6, 8, 10].includes(k % 12), noteName = k => NOTES[k % 12] + (Math.floor(k / 12) - 2);   // middle C is C3, as on the QS7
const clamp = (x, a, b) => Math.min(b, Math.max(a, x)), escapeText = t => t.replace(/&/g, "&amp;").replace(/</g, "&lt;");
const span = p => p.low === LOW && p.high === HIGH ? "All keys" : `${noteName(p.low)} to ${noteName(p.high)}`;
const panName = v => v < 0 ? `<${-v}` : v ? `${v}>` : "center";          // as the QS7 writes it
const SOUNDS = DATA.sounds, find = name => SOUNDS.find(s => s.name === name);

/* the green display: the QS7's own lettering, 5 by 7 dots, 16 characters a line */
const FONT = {};
`  0000000000|!00005F0000|"0007000700|#147F147F14|&3649552250|'0005030000|(001C224100|)0041221C00|*082A1C2A08|+08083E0808|,0050300000|-0808080808|.0060600000|/2010080402|:0036360000
0 3E5149453E|100427F4000|24261514946|32141454B31|41814127F10|52745454539|63C4A494930|70171090503|83649494936|9064949291E
A 7E1111117E|B7F49494936|C3E41414122|D7F4141221C|E7F49494941|F7F09090901|G3E4149497A|H7F0808087F|I00417F4100|J2040413F01|K7F08142241|L7F40404040|M7F020C027F|N7F0408107F|O3E4141413E|P7F09090906|Q3E4151215E|R7F09192946|S4649494931|T01017F0101|U3F4040403F|V1F2040201F|W3F4038403F|X6314081463|Y0708700807|Z6151494543
a 2054545478|b7F48444438|c3844444420|d384444487F|e3854545418|f087E090102|g0C5252523E|h7F08040478|i00447D4000|j2040443D00|k7F10284400|l00417F4000|m7C04180478|n7C08040478|o3844444438|p7C14141408|q081414187C|r7C08040408|s4854545420|t043F444020|u3C4040207C|v1C2040201C|w3C4030403C|x4428102844|y0C5050503C|z4464544C44`
  .split("\n").forEach(line => line.split("|").forEach(item => { FONT[item[0]] = item.slice(1).trim().match(/../g).map(h => parseInt(h, 16)); }));
function lcd(lines) {
  let on = "", off = "";
  lines.forEach((text, r) => [...text.slice(0, 16).padEnd(16)].forEach((ch, c) => (FONT[ch] || FONT[" "]).forEach((column, x) => {
    for (let y = 0; y < 7; y++) { const d = `M${c * 6 + x} ${r * 9 + y}h.86v.86h-.86z`; if (column >> y & 1) on += d; else off += d; }
  })));
  return `<svg viewBox="-.5 -.5 95.86 16.86" role="img" aria-label="${escapeText(lines.map(t => t.trim()).join(", ")).replace(/"/g, "&quot;")}"><path class="lcd-off" d="${off}"/><path class="lcd-on" d="${on}"/></svg>`;
}
let shown = "";
function display(one, two) { if (shown !== (shown = one + "\n" + two)) $("lcd").innerHTML = lcd([one, two]); }
function rest() { display("MIX" + `${parts.length} part${parts.length === 1 ? "" : "s"}`.padStart(13), "Try me"); }

/* what lies on the keys, and every step back */
const START = [["House Bass", 28, 59, 88, 0], ["AntiquePno", 60, 103, 80, 0], ["Ana String", 60, 103, 62, -1]];
let parts, picked, count = 0, history = [];
function begin() {
  parts = START.filter(p => find(p[0])).map(([name, low, high, vol, pan]) => ({ id: ++count, name, low, high, vol, pan, was: { low, high, vol, pan } }));
  picked = parts.find(p => p.name === "AntiquePno")?.id ?? parts[0]?.id; history = [];
}
const copy = () => JSON.stringify({ parts, picked }), part = () => parts.find(p => p.id === picked);
function keep(before) { if (before !== copy()) { history.push(before); if (history.length > 60) history.shift(); } draw(); }
function change(work) { const before = copy(); work(); keep(before); }
const moved = p => !p.was || p.low !== p.was.low || p.high !== p.was.high, differs = p => moved(p) || p.vol !== p.was.vol || p.pan !== p.was.pan;

/* sound */
let context, master;
const buffers = new Map(), held = new Map(), decoder = new OfflineAudioContext(2, 1, 44100);
function wake() {
  if (!context) {
    if (navigator.audioSession) navigator.audioSession.type = "playback";       // an iPhone with its silent switch on plays too
    context = new (window.AudioContext || window.webkitAudioContext)({ latencyHint: "interactive" });
    const limit = context.createDynamicsCompressor(); limit.threshold.value = -12; limit.ratio.value = 6; limit.attack.value = .004;
    master = context.createGain(); master.gain.value = 1.8; master.connect(limit).connect(context.destination);
  }
  if (context.state !== "running") context.resume();
}
/* a phone lets sound start only when the finger leaves the glass. What is due then waits for it */
function awake(work) {
  if (context.state === "running") return work();
  context.addEventListener("statechange", () => awake(work), { once: true });
}
function load(name) {
  if (!buffers.has(name)) {
    const sound = find(name), all = {};
    buffers.set(name, Promise.all(Object.keys(sound.keys).map(async key => {
      const file = `sounds/${sound.id}-${key}.mp3`, answer = await fetch(window.FILES ? FILES[file] : file);
      if (!answer.ok) throw Error(file);
      all[key] = await decoder.decodeAudioData(await answer.arrayBuffer());
    })).then(() => { buffers.get(name).ready = all; $("trouble").hidden = true; return all; }).catch(() => {
      buffers.delete(name);
      $("trouble").textContent = `${name} could not be loaded. Check your connection, then play a key again.`; $("trouble").hidden = false; rest();
    }));
  }
  return buffers.get(name);
}
const loud = p => (p.vol / 99) ** 2 * .9;
function strike(p, key) {
  const sound = find(p.name), ready = load(p.name)?.ready;
  if (!ready) return null;
  const near = Object.keys(ready).map(Number).reduce((a, b) => Math.abs(b - key) < Math.abs(a - key) ? b : a), loop = sound.keys[near];
  if (sound.kit && near !== key) return null;
  const source = context.createBufferSource(), gain = context.createGain(), pan = context.createStereoPanner(), now = context.currentTime;
  source.buffer = ready[near]; source.playbackRate.value = 2 ** ((key - near) / 12);
  if (loop) { source.loop = true; source.loopStart = loop[0]; source.loopEnd = Math.min(loop[1], source.buffer.duration); }
  gain.gain.setValueAtTime(loud(p), now); pan.pan.value = p.pan / 3 * .8;
  source.connect(gain).connect(pan).connect(master); source.start(now);
  return { part: p.id, gain, pan, source, kit: sound.kit };
}
function down(key, who) {
  wake();
  if (held.has(key)) { held.get(key).who.add(who); return; }
  const mine = parts.filter(p => key >= p.low && key <= p.high), note = { who: new Set([who]), voices: [], over: 0 }; let waits = false;
  held.set(key, note);
  for (const p of mine) {
    const voice = strike(p, key);
    if (voice) note.voices.push(voice);
    else { waits = true; load(p.name).then(ready => ready && (held.get(key) === note || performance.now() - note.over < 4000) && late(note, p, key)); }
  }
  light(key, true); $("lamp").classList.add("on");
  if (waits) display("Loading the", "sounds"); else report(key);
}
function report(key) {
  const mine = parts.filter(p => key >= p.low && key <= p.high);
  display(noteName(key).padEnd(4) + (mine.length > 1 ? `${mine.length} sounds` : "").padStart(12), mine.length ? mine.map(p => p.name).reduce((line, name) => line.length + name.length < 16 ? `${line} ${name}` : line) : "No sound here");
}
/* a sound that arrives after the key went down, or even up again, is heard all the same */
function late(note, p, key) { const voice = strike(p, key); if (!voice) return; note.voices.push(voice); if (note.over) setTimeout(() => fade(voice), 450); report(key); }
function fade(v) { if (v.kit) return; const now = context.currentTime; v.gain.gain.cancelScheduledValues(now); v.gain.gain.setTargetAtTime(0, now, .07); v.source.stop(now + .6); }
function up(key, who) {
  const note = held.get(key);
  if (!note || !note.who.delete(who) || note.who.size) return;
  held.delete(key); light(key, false);
  note.over = performance.now();
  if (context.state === "running") note.voices.forEach(fade); else awake(() => setTimeout(() => note.voices.forEach(fade), 450));
  if (!held.size) $("lamp").classList.remove("on");
}
function quiet() { for (const [key, note] of [...held]) for (const who of [...note.who]) up(key, who); }
function hear(p) { for (const { voices } of held.values()) for (const v of voices) if (v.part === p.id) { v.gain.gain.setTargetAtTime(loud(p), context.currentTime, .02); v.pan.pan.setTargetAtTime(p.pan / 3 * .8, context.currentTime, .02); } }

/* the keys. Letters: two rows of the computer keyboard, the upper one from middle C */
const LETTERS = {};
[["KeyZ KeyS KeyX KeyD KeyC KeyV KeyG KeyB KeyH KeyN KeyJ KeyM", 48], ["KeyQ Digit2 KeyW Digit3 KeyE KeyR Digit5 KeyT Digit6 KeyY Digit7 KeyU KeyI Digit9 KeyO Digit0 KeyP", 60]]
  .forEach(([codes, first]) => codes.split(" ").forEach((code, i) => { LETTERS[code] = first + i; }));
const letterOf = {}; for (const [code, key] of Object.entries(LETTERS)) letterOf[key] = code.slice(-1);
class Keys {
  constructor(box, low, high, letters) { this.box = box; this.letters = letters; this.range(low, high); this.listen(); }
  range(low, high) {
    this.low = low; this.high = high; this.each = {};
    const whites = []; for (let k = low; k <= high; k++) if (white(k)) whites.push(k);
    this.wide = 100 / whites.length; this.whites = whites; let html = "";
    whites.forEach((k, i) => { html += `<i data-key="${k}" style="left:${i * this.wide}%;width:${this.wide}%">${this.letters ? letterOf[k] || "" : k % 12 ? "" : `<small>${noteName(k)}</small>`}</i>`; });
    whites.forEach((k, i) => { if (k < high && !white(k + 1)) html += `<b data-key="${k + 1}" style="left:${(i + 1) * this.wide - this.wide * .3}%;width:${this.wide * .6}%">${this.letters ? letterOf[k + 1] || "" : ""}</b>`; });
    this.box.innerHTML = html; for (const e of this.box.children) this.each[e.dataset.key] = e;
  }
  /* where a key begins and ends, in percent */
  edge(key, end) { const i = this.whites.findIndex(k => k >= key); return white(key) ? (i + end) * this.wide : i * this.wide + (end ? .3 : -.3) * this.wide; }
  at(x, y) {
    const r = this.box.getBoundingClientRect(), place = clamp((x - r.left) / r.width * 100, 0, 99.99) / this.wide, i = Math.floor(place), k = this.whites[i], f = place - i;
    if (y === undefined || y < r.top + r.height * .62) { if (f < .3 && k > this.low && !white(k - 1)) return k - 1; if (f > .7 && k < this.high && !white(k + 1)) return k + 1; }
    return k;
  }
  listen() {
    const on = new Map(), stop = e => { if (on.has(e.pointerId)) { up(on.get(e.pointerId), "p" + e.pointerId); on.delete(e.pointerId); } };
    this.box.addEventListener("pointerdown", e => {
      if (e.button) return;
      e.preventDefault(); this.box.setPointerCapture(e.pointerId);
      const key = this.at(e.clientX, e.clientY); on.set(e.pointerId, key); down(key, "p" + e.pointerId);
    });
    this.box.addEventListener("pointermove", e => {
      if (!on.has(e.pointerId)) return;
      const key = this.at(e.clientX, e.clientY), was = on.get(e.pointerId);
      if (key !== was) { up(was, "p" + e.pointerId); on.set(e.pointerId, key); down(key, "p" + e.pointerId); }
    });
    for (const kind of ["pointerup", "pointercancel", "lostpointercapture"]) this.box.addEventListener(kind, stop);
  }
}
const keys = new Keys($("keys"), LOW, HIGH, true); let from = 60; const near = new Keys($("near"), from, from + 16, false);
function light(key, on) { for (const k of [keys, near]) k.each[key]?.classList.toggle("down", on); }
function octave(step) { quiet(); from = clamp(from + step * 12, 36, 84); near.range(from, from + 16); $("lower").disabled = from === 36; $("higher").disabled = from === 84; tint(); }
$("lower").onclick = () => octave(-1); $("higher").onclick = () => octave(1);
const typing = e => e.target.matches?.("select") || e.ctrlKey || e.metaKey || e.altKey;
addEventListener("keydown", e => {
  if (typing(e) || !(e.code in LETTERS)) return;
  e.preventDefault(); if (!e.repeat) down(LETTERS[e.code], e.code);
});
addEventListener("keyup", e => { if (e.code in LETTERS) up(LETTERS[e.code], e.code); });
addEventListener("blur", quiet); document.addEventListener("visibilitychange", () => { if (document.hidden) { stopSong(); quiet(); } });
for (const kind of ["pointerup", "touchend", "click"]) addEventListener(kind, () => { if (context) wake(); }, true);

$("names").innerHTML = [LOW, 36, 48, 60, 72, 84, 96, HIGH].map(k => `<span style="left:${keys.edge(k, k === HIGH ? 1 : 0)}%">${noteName(k)}${k === 60 ? " middle C" : ""}</span>`).join("");

/* drawing */
function lanes() {
  const rows = []; const place = new Map();
  for (const p of parts) { let r = rows.findIndex(row => row.every(q => q.high < p.low || q.low > p.high)); if (r < 0) r = rows.push([]) - 1; rows[r].push(p); place.set(p.id, r); }
  return [place, Math.max(1, rows.length)];
}
function tint() { const p = part(); for (const k of [keys, near]) for (const [key, e] of Object.entries(k.each)) e.classList.toggle("in", !!p && key >= p.low && key <= p.high); }
function draw() {
  const zone = $("zone"), [place, rows] = lanes(), focus = document.activeElement?.dataset?.part, width = zone.clientWidth;
  zone.innerHTML = parts.map(p => {
    const left = keys.edge(p.low, 0), right = keys.edge(p.high, 1), tight = (right - left) / 100 * width < 11 * parseFloat(getComputedStyle(document.documentElement).fontSize);
    return `<div class="block${p.id === picked ? " on" : ""}${rows > 3 ? " short" : ""}${tight ? " tight" : ""}" tabindex="0" role="button" aria-pressed="${p.id === picked}" data-part="${p.id}" aria-label="${escapeText(p.name)}, ${span(p)}, volume ${p.vol}${differs(p) ? ", changed" : ""}. Arrow keys move it, Delete takes it out." style="left:calc(${left}% + 1px);width:calc(${right - left}% - 2px);top:calc(${100 - (place.get(p.id) + 1) * 100 / rows}% + 1px);height:calc(${100 / rows}% - 3px)"><b>${escapeText(p.name)}</b><p>${differs(p) ? '<span class="dot"></span>' : ""}<span>Volume ${p.vol}</span><span>${span(p)}</span></p><span class="end l"></span><span class="end r"></span></div>`;
  }).join("") || '<p class="empty">${narrow() ? "Tap a sound below to add it" : "Drag a sound in here, or click one"}</p>';
  if (focus) zone.querySelector(`[data-part="${focus}"]`)?.focus({ preventScroll: true });
  drawPart(); tint();
  $("undo").disabled = !history.length; $("over").disabled = copyOf(parts) === copyOf(null);
  for (const b of $("tray").querySelectorAll("button")) b.disabled = parts.length >= MOST;
  $("room").textContent = parts.length >= MOST ? `This demo is full with ${MOST} sounds. Take one out to add another.` : `${narrow() ? "It goes on all the keys." : "A click puts one on all the keys."} The program has all 640 sounds and room for 16 at once, this demo has ${SOUNDS.length}.`;
  if (!held.size) rest();
}
function copyOf(list) { return JSON.stringify((list || START.filter(p => find(p[0])).map(([name, low, high, vol, pan]) => ({ name, low, high, vol, pan }))).map(p => [p.name, p.low, p.high, p.vol, p.pan])); }
function chip(id, text) { $(id).hidden = !text; if (text) $(id).textContent = text; }
function drawPart() {
  const p = part(); $("part").classList.toggle("none", !p);
  $("who").textContent = p ? p.name : parts.length ? "Click a sound to change it" : "Nothing on the keys yet";
  if (!p) return;
  $("volume").value = p.vol; $("volume").parentNode.style.setProperty("--p", p.vol / 99); $("volume-now").textContent = p.vol;
  $("pan").value = p.pan; $("pan").parentNode.style.setProperty("--p", (p.pan + 3) / 6); $("pan-now").textContent = panName(p.pan); $("pan").setAttribute("aria-valuetext", p.pan ? `${p.pan < 0 ? "left" : "right"} ${Math.abs(p.pan)}` : "center");
  $("low").value = p.low; $("high").value = p.high;
  const w = p.was;
  chip("volume-was", w && w.vol !== p.vol && `was ${w.vol}`); chip("pan-was", w && w.pan !== p.pan && `was ${panName(w.pan)}`);
  chip("keys-was", w ? moved(p) && `was ${span(w)}` : "new"); $("keys-was").disabled = !w;
}
for (const id of ["low", "high"]) {
  for (let k = LOW; k <= HIGH; k++) $(id).add(new Option(noteName(k), k));
  $(id).onchange = () => change(() => { const p = part(), k = +$(id).value; if (id === "low") { p.low = k; p.high = Math.max(k, p.high); } else { p.high = k; p.low = Math.min(k, p.low); } });
}
for (const [id, field] of [["volume", "vol"], ["pan", "pan"]]) {
  let before = null;
  $(id).oninput = () => { before ??= copy(); const p = part(); p[field] = +$(id).value; hear(p); drawPart(); };
  $(id).onchange = () => { if (before) keep(before); before = null; };
}
$("volume-was").onclick = () => change(() => { part().vol = part().was.vol; hear(part()); });
$("pan-was").onclick = () => change(() => { part().pan = part().was.pan; hear(part()); });
$("keys-was").onclick = () => change(() => { Object.assign(part(), { low: part().was.low, high: part().was.high }); });
function takeOut() { if (!part()) return; change(() => { parts = parts.filter(p => p.id !== picked); picked = parts.at(-1)?.id; }); }
$("out").onclick = takeOut; $("part").onsubmit = e => e.preventDefault();
$("undo").onclick = () => { quiet(); ({ parts, picked } = JSON.parse(history.pop())); draw(); };
$("over").onclick = () => { const before = copy(); stopSong(); quiet(); const steps = history; begin(); history = steps; keep(before); };

/* moving sounds on the keys, and changing where they end */
$("zone").addEventListener("pointerdown", e => {
  const box = e.target.closest(".block");
  if (!box || e.button) return;
  const zone = $("zone"), before = copy(), p = parts.find(q => q.id === +box.dataset.part), end = e.target.classList.contains("l") ? "low" : e.target.classList.contains("r") ? "high" : "";
  const start = keys.at(e.clientX), { low, high } = p; let last = start;
  if (picked !== p.id) { picked = p.id; draw(); }
  zone.setPointerCapture(e.pointerId); zone.querySelector(`[data-part="${p.id}"]`)?.focus({ preventScroll: true });
  const move = m => {
    const key = keys.at(m.clientX); if (key === last) return; last = key;
    if (end === "low") p.low = Math.min(key, p.high); else if (end === "high") p.high = Math.max(key, p.low);
    else { const by = clamp(key - start, LOW - low, HIGH - high); p.low = low + by; p.high = high + by; }
    draw(); display(p.name.padEnd(16), span(p));
  };
  const stop = () => { zone.removeEventListener("pointermove", move); for (const kind of ["pointerup", "pointercancel"]) zone.removeEventListener(kind, stop); const then = JSON.parse(before); then.picked = picked; keep(JSON.stringify(then)); };
  zone.addEventListener("pointermove", move); for (const kind of ["pointerup", "pointercancel"]) zone.addEventListener(kind, stop);
});
$("zone").addEventListener("keydown", e => {
  const box = e.target.closest(".block"); if (!box) return;
  const p = parts.find(q => q.id === +box.dataset.part), by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
  if (by) { e.preventDefault(); change(() => { picked = p.id; const go = clamp(by, LOW - p.low, HIGH - p.high); p.low += go; p.high += go; }); display(p.name.padEnd(16), span(p)); }
  else if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); picked = p.id; takeOut(); }
  else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); picked = p.id; draw(); }
});

/* bringing sounds in: a click puts one on all keys, a drag puts it where it is dropped, an octave to each side */
$("tray").innerHTML = SOUNDS.map(s => `<li><button type="button" data-name="${escapeText(s.name).replace(/"/g, "&quot;")}">${escapeText(s.name)}<span>${s.kind}</span></button></li>`).join("");
const narrow = () => matchMedia("(max-width:760px)").matches;
function add(name, low, high) {
  change(() => { const p = { id: ++count, name, low, high, vol: 80, pan: 0, was: null }; parts.push(p); picked = p.id; });
  if (narrow()) $("map").scrollIntoView({ block: "start" });
  load(name); if (find(name).kit) return;
  const key = clamp(60, low, high); down(key, "try"); setTimeout(() => up(key, "try"), 700);
}
const around = x => { const key = clamp(keys.at(x), LOW + 12, HIGH - 12); return [key - 12, key + 12]; };
for (const button of $("tray").querySelectorAll("button")) {
  let ghost, land, startAt, dragged = false; const name = button.dataset.name;
  const over = e => { const r = $("zone").parentNode.getBoundingClientRect(); return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top - 10 && e.clientY <= r.bottom; };
  const clear = () => { ghost?.remove(); land?.remove(); ghost = land = startAt = null; };
  button.addEventListener("pointerenter", () => load(name));
  button.addEventListener("pointerdown", e => { if (e.button || button.disabled) return; dragged = false; startAt = [e.clientX, e.clientY]; button.setPointerCapture(e.pointerId); });
  button.addEventListener("pointermove", e => {
    if (!startAt) return;
    if (!ghost) {
      if (Math.hypot(e.clientX - startAt[0], e.clientY - startAt[1]) < 7) return;
      dragged = true; ghost = document.body.appendChild(Object.assign(document.createElement("div"), { className: "ghost", textContent: name }));
      land = $("zone").appendChild(Object.assign(document.createElement("div"), { className: "land", hidden: true }));
    }
    ghost.style.left = e.clientX + "px"; ghost.style.top = e.clientY + "px"; land.hidden = !over(e);
    const [low, high] = around(e.clientX); land.style.left = keys.edge(low, 0) + "%"; land.style.width = keys.edge(high, 1) - keys.edge(low, 0) + "%";
  });
  button.addEventListener("pointerup", e => { const drop = ghost && over(e); clear(); if (drop) add(name, ...around(e.clientX)); });
  button.addEventListener("pointercancel", clear);
  button.addEventListener("click", () => { if (dragged) { dragged = false; return; } add(name, LOW, HIGH); });
}

/* "Play it for me": eight bars that fit whatever lies on the keys */
let song = null;
const CHORDS = [[45, 60, 64, 69], [41, 60, 65, 69], [48, 60, 64, 67], [43, 59, 62, 67]];
function stopSong() { if (!song) return; clearInterval(song.timer); song = null; for (const [key] of [...held]) up(key, "song"); $("song").setAttribute("aria-pressed", "false"); $("song").textContent = "Play it for me"; rest(); }
async function playSong() {
  wake(); $("song").setAttribute("aria-pressed", "true"); $("song").textContent = "Stop";
  const mine = song = { timer: 0 }; await Promise.all(parts.map(p => load(p.name)));
  if (song !== mine) return;
  let step = 0; const off = keysOff => keysOff.forEach(k => up(k, "song"));
  const tick = () => {
    if (step === 64) { stopSong(); return; }
    const [bass, ...hand] = CHORDS[step >> 3 & 3], beat = step & 7;
    if (beat === 0) { off([...held.keys()]); hand.forEach(k => down(k + 12, "song")); }
    if ([0, 3, 4, 6].includes(beat)) { off([bass, bass + 12]); down(beat === 6 ? bass + 12 > 59 ? bass : bass + 12 : bass, "song"); }
    if (step >= 32 && [2, 5, 7].includes(beat)) { const k = hand[(beat + (step >> 3)) % 3] + 24; off([k]); down(k, "song"); setTimeout(() => up(k, "song"), 230); }
    step++;
  };
  tick(); mine.timer = setInterval(tick, 290);
}
$("song").onclick = () => song ? stopSong() : playSong();

/* five pages */
const PAGES = {
  "key-map": "Key map page: eight sounds of a project, three of them lying on the 76 keys", mixer: "Mixer page: a white fader, pan and effect send for each part",
  sound: "Sound page: the layers of one sound with filter and envelope curves", library: "Library page: the list of all 640 sounds with kinds and search", backup: "Backup page: a full copy of the QS7, and the kept versions of a project" };
const tabs = [...document.querySelectorAll("[data-page]")];
function open(tab) {
  const name = tab.dataset.page, one = s => window.FILES ? FILES[`img/${name}${s}.webp`] || "" : `img/${name}${s}.webp`;
  tabs.forEach(t => { t.setAttribute("aria-selected", t === tab); t.tabIndex = t === tab ? 0 : -1; });
  const picture = $("picture"); picture.alt = PAGES[name];
  if (window.FILES) { picture.removeAttribute("srcset"); picture.src = one(""); } else { picture.srcset = `${one("-small")} 960w,${one("")} 1920w`; picture.src = one(""); }
  $("crop").srcset = one("-phone"); $("shot").href = one("");
}
tabs.forEach((tab, i) => {
  tab.tabIndex = i ? -1 : 0; tab.onclick = () => open(tab);
  tab.onkeydown = e => { const by = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key]; if (by) { e.preventDefault(); const next = tabs[(i + by + tabs.length) % tabs.length]; open(next); next.focus(); } };
});
$("glass").innerHTML = lcd(["MIX  User     00", "HouseSktch"]);

/* every sound */
const GROUPS = ["Steady", "Slow pad", "Moves by itself", "Fades away", "Short hit", "Drum kit"], BANK = ["User", "Preset 1", "Preset 2", "Preset 3", "GenMIDI"];
const SHAPES = DATA.shapes, howMany = {}; for (const s of SHAPES) howMany[s[4]] = (howMany[s[4]] || 0) + 1;
let group = "All", tile = -1;
$("count").textContent = `${SHAPES.length === 640 ? "All 640" : SHAPES.length} sounds, by how they behave.`;
$("chips").innerHTML = ["All", ...GROUPS.filter(g => howMany[g]), ...Object.keys(howMany).filter(g => !GROUPS.includes(g))]
  .map(g => `<button class="btn" type="button" data-group="${g}" aria-pressed="${g === "All"}">${g}<span>${g === "All" ? SHAPES.length : howMany[g]}</span></button>`).join("");
function shape(curve) {
  const points = [...curve].map((ch, i) => `${(i / (curve.length - 1) * 100).toFixed(1)},${(2 + (ch.charCodeAt() - 65) / 50 * 36).toFixed(1)}`).join(" ");
  return `<svg viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true"><polygon points="0,40 ${points} 100,40"/><polyline points="${points}"/></svg>`;
}
const PLAY = '<svg viewBox="0 0 10 11" role="img" aria-label="Plays"><path d="M1 .5v10l8.5-5z"/></svg>', plays = s => SOUNDS.some(x => x.id === `${s[1]}-${String(s[2]).padStart(3, "0")}`);
function wall() {
  const some = SHAPES.map((s, i) => [s, i]).filter(([s]) => group === "All" || s[4] === group);
  $("wall").innerHTML = some.map(([s, i]) => `<button type="button" data-i="${i}" aria-pressed="${i === tile}">${shape(s[5])}<p>${plays(s) ? PLAY : ""}${escapeText(s[0])}</p></button>`).join("");
  const box = $("wall"); $("more").hidden = !box.classList.contains("all") && box.scrollHeight <= box.clientHeight + 2;
}
function tell() {
  const s = SHAPES[tile];
  if (!s) { $("picked").innerHTML = `<span>${narrow() ? "Tap" : "Click"} a shape to see where the sound is in the QS7. The ${SOUNDS.length} marked ${PLAY} also play.</span>`; return; }
  const [name, bank, number, kind, behaves] = s;
  $("picked").innerHTML = `<b>${escapeText(name)}</b><span>${BANK[bank]} ${String(number).padStart(3, "0")}</span><span>${escapeText(kind)}</span><span>${behaves}</span>${plays(s) ? "<span>You hear it now. It is in the demo above.</span>" : ""}`;
}
let last = 0;
$("wall").onclick = e => {
  const b = e.target.closest("button"); if (!b) return;
  $("wall").querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false"); b.setAttribute("aria-pressed", "true"); tile = +b.dataset.i; tell();
  const name = SHAPES[tile][0], sound = plays(SHAPES[tile]) && find(name), turn = ++last;
  if (!sound) return;
  wake(); load(name).then(() => { if (turn !== last) return; const voice = strike({ id: 0, name, vol: 80, pan: 0 }, sound.kit ? +Object.keys(sound.keys)[0] : 60); if (voice) { const now = context.currentTime; voice.gain.gain.setTargetAtTime(0, now + 1.6, .12); voice.source.stop(now + 2.6); } });
};
$("chips").onclick = e => { const b = e.target.closest("button"); if (!b) return; group = b.dataset.group; tile = -1; for (const c of $("chips").children) c.setAttribute("aria-pressed", c === b); wall(); tell(); };
$("more").onclick = () => { const all = $("wall").classList.toggle("all"); $("more").textContent = all ? "Show fewer" : "Show them all"; if (!all) $("sounds").scrollIntoView(); };

/* from a phone to the PC it installs on */
$("send").onclick = async () => {
  const url = location.href.split("#")[0], done = text => { $("send").textContent = text; setTimeout(() => { $("send").textContent = "Send this page to my computer"; }, 4000); };
  try { if (navigator.share) await navigator.share({ title: document.title, url }); else { await navigator.clipboard.writeText(url); done("Link copied"); } }
  catch (e) { if (e.name !== "AbortError") done("Copy the address of this page"); }
};

begin(); octave(0); draw(); wall(); tell();
addEventListener("resize", draw);
if (document.fonts) document.fonts.ready.then(draw);
(window.requestIdleCallback || setTimeout)(() => parts.forEach(p => load(p.name)));
