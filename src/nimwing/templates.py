"""Single-file Nimwing Studio creations. No templated user data enters executable code."""

from __future__ import annotations

from base64 import b64encode
from hashlib import sha256
from html import escape

_BASE_CSS = """
*{box-sizing:border-box}
:root{--ink:#090c14;--soft:#596580;--paper:#f5f7fc;--card:#fff;--edge:#d8e0f0;--accent:#316bff;--violet:#805cff;--on:#fff}
body{margin:0;color:var(--ink);background:var(--paper);font:16px/1.5 "Segoe UI",system-ui,sans-serif}
main{max-width:1190px;margin:auto;padding:0 clamp(18px,4vw,56px) 60px}
header,.row,.brand{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header,.between{justify-content:space-between}
header{padding:24px 0;border-bottom:1px solid var(--edge);margin-bottom:clamp(30px,6vw,70px)}
.brand,.eyebrow{font-weight:700;font-size:.77rem;letter-spacing:.11em;text-transform:uppercase}
.brand svg{width:32px;height:32px}
h1,h2,p{margin:0;overflow-wrap:anywhere}
h1{font-size:clamp(2.2rem,5.3vw,4.6rem);letter-spacing:-.052em;line-height:1.07}
h2{font-size:1.06rem;letter-spacing:-.02em}
#brief{white-space:pre-wrap;max-width:65ch;color:var(--soft);margin-top:16px;font-size:1.08rem}
#brief:empty{display:none}
small,#persistence{font-size:.86rem;color:var(--soft)}
button,input,textarea,select{color:inherit;font:inherit}
button{border:1px solid var(--edge);background:var(--card);cursor:pointer;transition:filter .15s;
 padding:.66rem 1.03rem;font-size:.94rem;font-weight:600;border-radius:12px;overflow-wrap:anywhere}
button:hover:not(:disabled){filter:brightness(.94)}
button:disabled{opacity:.46;cursor:default}
.primary{background:var(--accent);color:var(--on);border-color:transparent}
:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
input,textarea,select{background:var(--card);border:1px solid var(--edge);border-radius:10px;
 width:100%;min-width:0;padding:.7rem .8rem;display:block;margin:.4rem 0 1.1rem}
textarea{resize:vertical;min-height:105px}
label{font-weight:600}label>*{font-weight:400}
[hidden]{display:none!important}
"""

_COMMON = """
'use strict';
const $ = id => document.getElementById(id);
const storeKey = 'Nimwing/' + document.body.dataset.id + '/' + location.pathname;
const legacyKey = 'SkyDive/' + document.body.dataset.id + '/' + location.pathname;
function read() {
  try { return JSON.parse(localStorage.getItem(storeKey) || localStorage.getItem(legacyKey)); }
  catch { $('persistence').textContent = 'Temporary session only'; return null; }
}
function save(data) {
  try {
    localStorage.setItem(storeKey, JSON.stringify(data));
    $('persistence').textContent = 'Saved in this browser';
  } catch { $('persistence').textContent = 'Changes only last until you close the page'; }
}
function node(tag, text, cls = '') {
  const el = document.createElement(tag);
  el.className = cls; el.textContent = text;
  return el;
}
function download(name, text, type) {
  const a = document.createElement('a');
  const url = URL.createObjectURL(new Blob([text], {type}));
  a.href = url; a.download = name;
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
"""

_BOARD_CSS = """
.toolbar{margin:36px 0 22px}
progress{width:126px;height:8px;accent-color:var(--accent)}
#board{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
.lane{background:#e9eef9;padding:15px;border-radius:20px;min-height:260px}
.lane h2{display:flex;gap:9px;align-items:center;margin:4px 4px 20px}
.lane h2:before{content:"";width:11px;height:11px;border-radius:50%;background:#316bff}
.lane:nth-child(2){background:#eee9fc}.lane:nth-child(2) h2:before{background:#805cff}
.lane:last-child{background:#e2f3ee}.lane:last-child h2:before{background:#19b88b}
.lane h2 span{margin-left:auto;font:600 .87rem/1.85 "Segoe UI",sans-serif;text-align:center;
 background:#ffffffaa;min-width:1.85em;border-radius:30px}
.empty{display:grid;min-height:132px;place-content:center;color:#596580;font-size:.94rem;
 border:1px dashed #9da8c4;border-radius:14px;text-align:center;padding:12px}
article{background:var(--card);padding:16px;border-radius:14px;box-shadow:0 2px 5px #090c140c;margin-top:12px}
article p{white-space:pre-wrap;color:var(--soft);font-size:.94rem;margin-top:9px}
article button{padding:5px 10px;font-size:.86rem;border-radius:9px}
article .row{margin-top:20px;gap:8px;justify-content:flex-end}
article .edit{font-size:1.02rem;text-align:left;font-weight:650;border:0;padding:0}
.edit:hover{text-decoration:underline}
dialog{color:inherit;border:0;border-radius:22px;width:min(94%,450px);padding:26px;box-shadow:0 16px 80px #090c1433}
dialog::backdrop{background:#090c1460}
dialog h2{font-size:1.55rem;margin-bottom:18px}
#remove{margin-right:auto;color:#b42e4b}
@media(max-width:790px){#board{grid-template-columns:1fr}.lane{min-height:0}.empty{min-height:75px}}
"""

_BOARD_BODY = """
<div class="toolbar row between">
  <div class="row"><progress id="progress" aria-label="Completion"></progress>
    <small id="count" role="status"></small></div>
  <div class="row"><button id="export">Export JSON</button><button class="primary" id="add">Add task</button></div>
</div>
<div id="board"></div>
<dialog id="editor" aria-labelledby="heading">
  <form id="form">
    <h2 id="heading"></h2>
    <label>Task<input id="task" required maxlength="180" autofocus autocomplete="off"></label>
    <label>Details<textarea id="notes" maxlength="2500"></textarea></label>
    <label>Stage<select id="stage"><option>To do</option><option>In progress</option><option>Done</option></select></label>
    <div class="row"><button type="button" id="remove">Delete</button>
      <button type="button" id="cancel">Cancel</button><button class="primary">Save task</button></div>
  </form>
</dialog>
"""

_BOARD_JS = """
const stages = Array.from($('stage').options, option => option.text);
const data = read();
const tasks = Array.isArray(data) ? data.filter(t => t && stages.includes(t.stage) &&
  typeof t.title === 'string' && typeof t.notes === 'string') : [];
let editing = -1;
function edit(index) {
  editing = index;
  const task = tasks[index];
  $('heading').textContent = task ? 'Edit task' : 'New task';
  $('task').value = task?.title ?? ''; $('notes').value = task?.notes ?? '';
  $('stage').value = task?.stage ?? stages[0];
  $('remove').hidden = !task;
  $('editor').showModal();
}
function render() {
  const done = tasks.filter(t => t.stage === stages[2]).length;
  $('count').textContent = done + ' of ' + tasks.length + ' done';
  $('progress').max = tasks.length || 1; $('progress').value = done;
  $('board').replaceChildren();
  stages.forEach((stage, position) => {
    const lane = node('section', '', 'lane');
    const heading = node('h2', stage);
    lane.append(heading);
    let count = 0;
    tasks.forEach((task, index) => {
      if (task.stage !== stage) return;
      count++;
      const card = node('article', '');
      const title = node('button', task.title, 'edit');
      title.title = 'Edit task'; title.addEventListener('click', () => edit(index));
      card.append(title);
      if (task.notes) card.append(node('p', task.notes));
      const moves = node('div', '', 'row');
      for (const delta of [-1, 1]) {
        const next = stages[position + delta];
        if (!next) continue;
        const move = node('button', delta < 0 ? '← Back' : position === 0 ? 'Start →' : 'Finish ✓');
        move.title = 'Move to ' + next;
        move.addEventListener('click', () => { task.stage = next; commit(index); });
        moves.append(move);
      }
      card.append(moves); lane.append(card);
      if (index === editing) title.id = 'selected';
    });
    heading.append(node('span', count));
    if (!count) lane.append(node('p', ['Add your first task here.', 'Start a task to move it here.',
      'Finished tasks appear here.'][position], 'empty'));
    $('board').append(lane);
  });
}
function commit(index) {
  editing = index; save(tasks); render(); ($('selected') || $('add')).focus();
}
$('add').onclick = () => edit(-1);
$('cancel').onclick = () => $('editor').close();
$('form').onsubmit = event => {
  event.preventDefault();
  const title = $('task').value.trim();
  if (!title) { $('task').focus(); return; }
  const index = editing < 0 ? tasks.length : editing;
  tasks[index] = {title, notes: $('notes').value.trim(), stage: $('stage').value};
  $('editor').close(); commit(index);
};
$('remove').onclick = () => {
  if (editing >= 0 && confirm('Delete this task?')) {
    tasks.splice(editing, 1); $('editor').close(); commit(-1);
  }
};
$('export').onclick = () => download('board.json', JSON.stringify({
  title: $('title').textContent, brief: $('brief').textContent, tasks
}, null, 2), 'application/json');
render();
"""

_TIMER_CSS = """
:root{--ink:#f5f7fc;--soft:#a9b5d1;--paper:#090c14;--card:#121829;--edge:#2b3654;--accent:#316bff;--on:#fff}
body{min-height:100vh;background:radial-gradient(ellipse at 25% 75%,#316bff29,transparent 55%),radial-gradient(ellipse at 80% 20%,#805cff26,transparent 55%),var(--paper)}
main{max-width:1030px}header{margin-bottom:38px}h1{font-size:clamp(2.1rem,4vw,3.6rem)}
.workspace{display:grid;grid-template-columns:minmax(260px,1fr) minmax(260px,.87fr);gap:clamp(26px,5vw,80px);margin-top:40px}
.dial{position:relative;max-width:365px;text-align:center;margin:auto}
.dial svg{display:block;width:100%;transform:rotate(-90deg);stroke:var(--edge);fill:none}
#arc{stroke:var(--accent);stroke-linecap:round}
.face{position:absolute;inset:0;display:grid;place-content:center;gap:8px}
#time{font-size:clamp(3.3rem,8vw,5.4rem);font-weight:550;letter-spacing:-.06em;line-height:1;font-variant-numeric:tabular-nums}
#phase{color:#9dbbff;font-size:.79rem;text-transform:uppercase;letter-spacing:.19em}
.controls{margin-top:22px;justify-content:center}.controls button{min-width:110px;padding:.78rem 1.5rem}
.settings{padding-top:14px}.presets{margin:12px 0 20px}
.presets button[aria-pressed=true]{color:#9dbbff;border-color:var(--accent)}
#duration{width:98px;margin:0}#custom label{font-weight:400}
.logs{margin-top:30px;padding-top:22px;border-top:1px solid var(--edge)}
ol{list-style:none;padding:0;margin:14px 0}
li{padding:10px 0;border-bottom:1px solid var(--edge);font-variant-numeric:tabular-nums}
li span{font-size:.93rem;color:var(--soft)}
@media(max-width:710px){.workspace{grid-template-columns:1fr}.dial{max-width:300px}.settings{padding-top:0}}
"""

_TIMER_BODY = """
<div class="workspace">
  <section aria-label="Countdown">
    <div class="dial">
      <svg viewBox="0 0 300 300" aria-hidden="true">
        <circle cx="150" cy="150" r="141" stroke-width="8"/>
        <circle cx="150" cy="150" r="121" stroke-width="9" stroke-dasharray="1 11.67"/>
        <circle id="arc" cx="150" cy="150" r="141" stroke-width="8" pathLength="100" stroke-dasharray="100"/>
      </svg>
      <div class="face"><span id="phase" role="status"></span><div id="time" role="timer"></div></div>
    </div>
    <div class="row controls"><button id="toggle" class="primary">Start</button><button id="reset">Reset</button></div>
  </section>
  <section class="settings" aria-label="Timer settings and history">
    <h2>Session length</h2>
    <div class="row presets"><button>15 min</button><button>25 min</button><button>50 min</button></div>
    <div class="row" id="custom"><label for="duration">Custom minutes</label>
      <input type="number" id="duration" min="1" max="180" step="1" required></div>
    <div class="logs">
      <div class="row between"><h2>Session log</h2><small id="total"></small></div>
      <ol id="history"></ol>
    </div>
  </section>
</div>
"""

_TIMER_JS = """
const data = read();
const valid = n => Number.isInteger(n) && n >= 1 && n <= 180;
const historyList = Array.isArray(data?.sessions) ? data.sessions.filter(s =>
  s && valid(s.minutes) && Number.isFinite(s.end) && !isNaN(new Date(s.end))).slice(0, 20) : [];
const presets = document.querySelectorAll('.presets button');
let minutes = valid(data?.minutes) ? data.minutes : 25;
let remaining = minutes * 60000, deadline = 0, handle = 0;
function draw() {
  const seconds = Math.ceil(remaining / 1000);
  const two = n => String(n).padStart(2, '0');
  const text = two(Math.floor(seconds / 60)) + ':' + two(seconds % 60);
  if ($('time').textContent !== text) $('time').textContent = text;
  $('arc').setAttribute('stroke-dashoffset', 100 * (1 - remaining / (minutes * 60000)));
}
function state() {
  const paused = !deadline && remaining > 0 && remaining < minutes * 60000;
  $('toggle').textContent = deadline ? 'Pause' : paused ? 'Resume' : 'Start';
  $('phase').textContent = deadline ? 'Focus' : paused ? 'Paused' : remaining ? 'Ready' : 'Complete';
  $('duration').value = minutes;
  $('duration').disabled = !!deadline || paused;
  presets.forEach(button => {
    button.disabled = $('duration').disabled;
    button.setAttribute('aria-pressed', String(parseInt(button.textContent, 10) === minutes));
  });
  draw();
}
function log() {
  $('history').replaceChildren();
  for (const item of historyList) {
    const stamp = new Date(item.end).toLocaleString(undefined, {dateStyle:'medium',timeStyle:'short'});
    const li = node('li', '', 'row between');
    li.append(node('span', stamp), node('strong', item.minutes + ' min'));
    $('history').append(li);
  }
  if (!historyList.length) $('history').append(node('li', 'Your finished sessions will appear here.'));
  $('total').textContent = historyList.length ? 'Last ' + historyList.length : '';
}
function persist() { save({minutes, sessions:historyList}); }
function tick() {
  if (!deadline) return;
  remaining = Math.max(0, Math.min(minutes * 60000, deadline - Date.now()));
  if (remaining > 0) { draw(); return; }
  historyList.unshift({minutes, end:deadline});
  historyList.splice(20);
  clearInterval(handle); deadline = 0; persist(); log(); state();
}
function reset() { clearInterval(handle); deadline = 0; remaining = minutes * 60000; state(); }
function setDuration(n) {
  if (!valid(n)) { $('duration').value = minutes; return; }
  minutes = n; reset(); persist();
}
presets.forEach(button => button.onclick = () => setDuration(parseInt(button.textContent, 10)));
$('duration').onchange = () => setDuration($('duration').valueAsNumber);
$('toggle').onclick = () => {
  if (deadline) { tick(); clearInterval(handle); deadline = 0; }
  else {
    remaining ||= minutes * 60000;
    deadline = Date.now() + remaining; handle = setInterval(tick, 250);
  }
  state();
};
$('reset').onclick = reset;
document.addEventListener('visibilitychange', tick);
log(); state();
"""

_WEB_CSS = """
:root{--ink:#090c14;--soft:#4f5a75;--paper:#f5f7fc;--edge:#d8e0f0;--accent:#316bff;
 --sky:#d8e4ff;--sun:#ffffff;--ridge:#805cff;--slope:#5563ff;--hill:#2c49c9}
body[data-theme="bay"]{--paper:#eef5fc;--accent:#174d7d;--sky:#b5d6fa;--sun:#fffbe5;
 --ridge:#80b8bc;--slope:#3c8c92;--hill:#38628c}
body[data-theme="dusk"]{--paper:#f6f1fc;--accent:#5b3fd6;--sky:#dfd1fa;--sun:#fff3e6;
 --ridge:#9e78e6;--slope:#805cff;--hill:#3c2d7a}
main{max-width:1350px}header{margin-bottom:48px}
.hero{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:6vw;align-items:center}
h1{font:700 clamp(3.2rem,7.2vw,6.8rem)/.99 "Segoe UI",system-ui,sans-serif;letter-spacing:-.05em;color:var(--ink)}
#brief{margin-top:24px;font-size:clamp(1.05rem,1.65vw,1.25rem)}
#actions{margin-top:32px}button{border-radius:48px;padding:.82rem 1.3rem}
figure{margin:0}figure svg{display:block;width:100%;border-radius:48% 48% 18px 18px}
figcaption{margin-top:14px;justify-content:center}
figcaption button{background:transparent;border:1px solid transparent;padding:.45rem .68rem;font-size:.85rem}
figcaption button[aria-pressed=true]{border-color:var(--accent)}
figcaption button:before{content:"";display:inline-block;margin-right:6px;height:10px;width:10px;border-radius:50%;background:#316bff}
[data-color=bay]:before{background:#13858a}[data-color=dusk]:before{background:#805cff}
#ideas{margin-top:24px}textarea{background:#ffffffa0}
@media(max-width:760px){header{margin-bottom:36px}.hero{grid-template-columns:1fr;gap:38px}
 figure{max-width:395px;margin:auto}h1{font-size:clamp(2.7rem,11vw,5.2rem)}}
"""

_WEB_BODY = """
<div class="row" id="actions">
  <button class="primary" id="download">Download brief</button>
  <button id="toggle-note" aria-controls="ideas" aria-expanded="false">Add a note</button>
</div>
<div id="ideas" hidden>
  <label>Your note<textarea id="note" maxlength="4000" placeholder="One detail worth exploring…"></textarea></label>
  <small>Notes stay in this browser and appear in your downloaded brief.</small>
</div>
</section>
<figure>
  <svg viewBox="0 0 460 466" role="img" aria-label="Sun above layered mountains and a winding river">
    <path fill="var(--sky)" d="M0 0h460v466H0z"/>
    <circle cx="247" cy="171" r="89" fill="var(--sun)"/>
    <g fill="none" stroke="var(--sun)" stroke-width="1.4">
      <circle cx="247" cy="171" r="104"/><circle cx="247" cy="171" r="122"/>
    </g>
    <path fill="var(--ridge)" d="M0 205L70 179 190 242 320 175 460 222V466H0Z"/>
    <path fill="var(--slope)" d="M0 254Q110 204 213 256T460 192V466H0Z"/>
    <path fill="var(--hill)" d="M0 215C145 197 152 319 305 292Q390 268 460 271V466H0Z"/>
    <path fill="var(--accent)" d="M0 374C183 413 252 232 460 291V466H0Z"/>
    <path fill="var(--sun)" d="M298 289C105 330 365 313 348 359S159 413 279 466H156C53 385 295 388 315 353S97 335 298 289Z"/>
    <g stroke="var(--accent)" stroke-width="3" fill="none" stroke-linecap="round">
      <path d="M117 122q11 0 16 8q5-8 16-9M163 95q8 1 12 7q6-8 12-7M157 150q6 0 9 4q4-5 9-5"/>
    </g>
  </svg>
  <figcaption class="row" aria-label="Color theme">
    <button data-color="sunrise">Electric</button><button data-color="bay">Bay</button><button data-color="dusk">Violet</button>
  </figcaption>
</figure>
"""

_WEB_JS = """
const data = read();
const palettes = document.querySelectorAll('[data-color]');
$('note').value = typeof data?.note === 'string' ? data.note : '';
function persist() { save({note:$('note').value, theme:document.body.dataset.theme}); }
function theme(color) {
  const selected = ['bay','dusk'].includes(color) ? color : 'sunrise';
  document.body.dataset.theme = selected;
  palettes.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.color === selected)));
}
function label() {
  $('toggle-note').textContent = $('ideas').hidden ? ($('note').value ? 'Edit note' : 'Add a note') : 'Hide note';
}
palettes.forEach(b => b.onclick = () => { theme(b.dataset.color); persist(); });
$('toggle-note').onclick = () => {
  $('ideas').hidden = !$('ideas').hidden;
  $('toggle-note').setAttribute('aria-expanded', String(!$('ideas').hidden));
  if (!$('ideas').hidden) $('note').focus();
  label();
};
$('note').oninput = persist;
$('download').onclick = () => {
  const lines = [$('title').textContent, $('brief').textContent];
  if ($('note').value.trim()) lines.push('My note', $('note').value.trim());
  download('brief.txt', lines.join('\\n\\n'), 'text/plain;charset=utf-8');
};
theme(data?.theme); label();
"""

_TEMPLATES = {
    "board": ("Project board", _BOARD_CSS, _BOARD_BODY, _BOARD_JS),
    "timer": ("Focus timer", _TIMER_CSS, _TIMER_BODY, _TIMER_JS),
    "web": ("Project brief", _WEB_CSS, _WEB_BODY, _WEB_JS),
}


def _csp_digest(text: str) -> str:
    return "'sha256-" + b64encode(sha256(text.encode()).digest()).decode("ascii") + "'"


def render_app(template: str, title: str, brief: str) -> str:
    """Render a standalone HTML document. User-provided values are plain text only."""
    if template not in _TEMPLATES:
        raise ValueError("Choose board, timer or web.")
    label, css, body, js = _TEMPLATES[template]
    script = _COMMON + js
    style = _BASE_CSS + css
    title = title.strip() or label
    key = sha256((template + "\0" + title).encode()).hexdigest()[:20]
    title, brief = escape(title), escape(brief.strip())
    intro = f'<h1 id="title">{title}</h1><p id="brief">{brief}</p>'
    if template == "web":
        intro = '<div class="hero"><section>' + intro
        body += "</div>"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none';
  style-src {_csp_digest(style)}; script-src {_csp_digest(script)}">
<title>{title}</title>
<style>{style}</style>
</head>
<body data-id="{key}">
<main>
<header>
  <div class="brand">
    <svg viewBox="0 0 512 512" aria-hidden="true">
      <defs><linearGradient id="nw" x1="8%" y1="32%" x2="92%" y2="68%"><stop offset="0%" stop-color="#316BFF"/><stop offset="100%" stop-color="#805CFF"/></linearGradient></defs>
      <rect width="512" height="512" rx="116" fill="#090C14"/>
      <path d="M 256 308 C 196 212 118 134 48 178 C 22 214 44 344 124 372 C 184 392 226 352 256 308 C 316 212 394 134 464 178 C 490 214 468 344 388 372 C 328 392 286 352 256 308 Z" fill="none" stroke="url(#nw)" stroke-width="38" stroke-linecap="round" stroke-linejoin="round"/>
      <polygon points="228,114 228,294 265,258 294,318 320,306 291,246 342,238" fill="#090C14" stroke="#090C14" stroke-width="22" stroke-linejoin="round"/>
      <polygon points="228,114 228,294 265,258 294,318 320,306 291,246 342,238" fill="#FFFFFF" stroke="#FFFFFF" stroke-width="5" stroke-linejoin="round"/>
    </svg>
    {label}
  </div>
  <span id="persistence" role="status">Local to this browser</span>
</header>
{intro}
{body}
</main>
<script>{script}</script>
</body>
</html>
"""
