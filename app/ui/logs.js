'use strict';
// Live terminals: one per container, following "docker compose logs".
const terminals = new Map(); // service id -> { box, pre, lines, bad, end, run }
const KEEP = 3000;
let paused = false;
let followed = JSON.parse(localStorage.getItem('logs') || '["tunarr","jellyfin"]');

const plain = text => text.replace(/\x1b\[[0-9;?]*[A-Za-z]/g, '').replace(/[\x00-\x08\x0b-\x1f\x7f]/g, '');
// The level stands near the start of a line; later words are often file names or arguments
function level(line) {
  const start = line.slice(0, 140);
  if (/\b(error|err|fatal|critical|crit|panic|exception|traceback)\b|^\s*at \S+\(|"level":"?(error|fatal|[56]0)/i.test(start)) return 'bad';
  if (/\b(warn|warning|wrn)\b|"level":"?(warn|40)/i.test(start)) return 'warn';
  return '';
}
function visible(line) {
  const text = $('#logfilter').value.toLowerCase();
  return line.level === 'note' || ((!$('#logbad').checked || line.level) && (!text || line.text.toLowerCase().includes(text)));
}
const row = line => el('div', { className: line.level, textContent: line.text || ' ' });
function atEnd(pre) { return pre.scrollHeight - pre.scrollTop - pre.clientHeight < 40; }
function redraw(t) { t.pre.replaceChildren(...t.lines.filter(visible).map(row)); t.pre.scrollTop = t.pre.scrollHeight; t.waiting = []; }

// Lines are drawn together, once per frame, so a busy log does not slow the window down
function add(t, text, kind) {
  const line = { text: plain(text), level: kind || level(plain(text)) };
  t.lines.push(line); if (t.lines.length > KEEP) t.lines.splice(0, 500);
  if (line.level === 'bad') { t.bad++; drawCount(t); }
  t.waiting.push(line);
  if (paused || t.waiting.length > 1) return;
  requestAnimationFrame(() => flush(t));
}
function flush(t) {
  if (paused) return;
  const end = atEnd(t.pre);
  t.pre.append(...t.waiting.filter(visible).map(row)); t.waiting = [];
  while (t.pre.childElementCount > KEEP) t.pre.firstChild.remove();
  if (end) t.pre.scrollTop = t.pre.scrollHeight;
}
function drawCount(t) {
  const b = document.querySelector(`#logpick [data-key="${t.id}"]`); if (!b) return;
  b.querySelector('.count')?.remove();
  if (t.bad) b.append(el('span', { className: 'count', textContent: t.bad > 99 ? '99+' : t.bad, title: 'Lines with errors' }));
}

function openTerminal(service) {
  const status = el('span', { textContent: 'connecting' }), pre = el('pre', { tabIndex: 0 }), t = { id: service.id, pre, status, lines: [], waiting: [], bad: 0, open: true, pane: `${service.id}-${Date.now()}` };
  const button = (text, title, onclick) => el('button', { textContent: text, title, onclick });
  t.box = el('div', { className: 'term' }, el('header', {}, el('b', { textContent: service.name }), status,
    button('Copy', 'Copy the lines that are shown', async e => { const b = e.target; try { await navigator.clipboard.writeText(t.lines.filter(visible).map(l => l.text).join('\n')); b.textContent = 'Copied'; } catch { b.textContent = 'Could not copy'; } setTimeout(() => { b.textContent = 'Copy'; }, 1500); }),
    button('Restart', `Restart ${service.name}`, () => action(service, 'restart')), button('✕', 'Close this terminal', () => pick(service.id))), pre);
  terminals.set(service.id, t); $('#terminals').append(t.box);
  follow(t);
}
async function follow(t) {
  let since = null;
  while (t.open) {
    const output = new Channel();
    let live = false;
    const ended = new Promise(done => { output.onmessage = m => { if (!t.open) return; if (m.kind === 'line') { if (!live) { live = true; t.status.textContent = 'live'; } add(t, m.value); } else done(); }; });
    const started = Date.now();
    t.status.textContent = 'live';
    try { await invoke('follow_logs', { service: t.id, pane: t.pane, since, output }); await ended; } catch (e) { if (t.open) add(t, String(e), 'bad'); }
    if (!t.open) return;
    // The container stopped. Try again quietly; say so once.
    if (Date.now() - started > 2000 || since === null) add(t, `The log ended at ${new Date().toLocaleTimeString()}: the container is not running. Waiting for it to start.`, 'note');
    since = Math.floor(Date.now() / 1000); t.status.textContent = 'waiting';
    await new Promise(r => setTimeout(r, 4000));
  }
}
function closeTerminal(id) {
  const t = terminals.get(id); if (!t) return;
  t.open = false; terminals.delete(id); t.box.remove(); t.bad = 0; drawCount(t);
  invoke('stop_task', { id: 'log:' + t.pane });
}
function showEmpty() {
  $('#terminals .empty')?.remove();
  if (!terminals.size) $('#terminals').append(el('p', { className: 'empty', textContent: 'Choose one or more containers above to follow their logs.' }));
}
function pick(id) {
  followed = followed.includes(id) ? followed.filter(x => x !== id) : [...followed, id];
  localStorage.setItem('logs', JSON.stringify(followed));
  if (followed.includes(id)) openTerminal(catalog.services.find(s => s.id === id)); else closeTerminal(id);
  for (const b of document.querySelectorAll('#logpick button')) b.setAttribute('aria-pressed', followed.includes(b.dataset.key));
  showEmpty();
}
function drawLogPicker() {
  $('#logpick').replaceChildren(...catalog.services.map(s => {
    const b = el('button', { textContent: s.name, onclick: () => pick(s.id) }); b.dataset.key = s.id; b.setAttribute('aria-pressed', followed.includes(s.id)); return b;
  }));
}
function startLogs() {
  for (const s of catalog.services) if (followed.includes(s.id) && !terminals.has(s.id)) openTerminal(s);
  showEmpty();
}
function stopLogs() { for (const id of [...terminals.keys()]) closeTerminal(id); }
function openLogs(id) { // from the dashboard: only this one
  followed = [id]; localStorage.setItem('logs', JSON.stringify(followed)); drawLogPicker(); go('logs');
}
$('#logfilter').oninput = $('#logbad').onchange = () => { for (const t of terminals.values()) redraw(t); };
$('#logclear').onclick = () => { for (const t of terminals.values()) { t.lines = []; t.bad = 0; redraw(t); drawCount(t); } };
$('#logpause').onclick = e => { paused = !paused; e.target.textContent = paused ? 'Continue' : 'Pause'; if (!paused) for (const t of terminals.values()) flush(t); };
