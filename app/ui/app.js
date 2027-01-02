'use strict';
const { invoke, Channel } = window.__TAURI__.core;
const $ = s => document.querySelector(s);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); if (tag === 'button' && props.textContent) e.prepend(...buttonIcon(props.textContent)); e.append(...kids); return e; };
const size = b => b >= 1e12 ? (b / 1099511627776).toFixed(1) + ' TB' : b >= 1e9 ? (b / 1073741824).toFixed(1) + ' GB' : Math.round(b / 1048576) + ' MB';

let catalog = { services: [], tasks: [], timers: [] };
let view = 'dashboard', watching = 0, folder = null;
const history = new Map(), busy = new Set(), problems = new Map();
const POINTS = 60, EVERY = 5000;

// One message per source, so a success in one place does not hide a failure in another
function report(source, error) {
  if (error) problems.set(source, String(error)); else problems.delete(source);
  $('#error').hidden = !problems.size;
  $('#error').textContent = [...new Set(problems.values())].join('\n');
}
async function attempt(source, work) {
  try { const r = await work(); report(source); return r; } catch (e) { report(source, e); }
}
function ask(question) {
  const d = $('#ask'); d.querySelector('p').textContent = question; d.returnValue = ''; d.showModal();
  // The close event comes late: one from the question before must not answer this one
  return new Promise(done => { const closed = () => { if (d.open) return; d.removeEventListener('close', closed); done(d.returnValue === 'yes'); }; d.addEventListener('close', closed); });
}
// Buttons that are seldom needed, behind one button
function menu(name, ...buttons) {
  const head = el('summary', { title: 'More' }, icon('more')); head.setAttribute('aria-label', `More for ${name}`);
  const box = el('details', { className: 'menu' }, head, el('div', {}, ...buttons));
  box.onclick = e => { if (e.target.closest('button')) box.open = false; };
  box.onkeydown = e => { if (e.key === 'Escape') { box.open = false; head.focus(); } };
  return box;
}
document.addEventListener('click', e => { for (const m of document.querySelectorAll('.menu[open]')) if (!m.contains(e.target)) m.open = false; });
// Refreshing must not move the keyboard focus off a button
function refill(box, ...kids) {
  const key = box.contains(document.activeElement) && document.activeElement.dataset.key;
  box.replaceChildren(...kids);
  if (key) box.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus();
}

// ---- dashboard
function tile(label, value, note, part, warn) {
  const t = el('div', { className: 'tile' }, el('span', { className: 'muted' }, ...(TILE_ICONS[label] ? [icon(TILE_ICONS[label])] : []), label), el('b', { textContent: value }),
    el('small', { className: warn ? 'dot warn' : '', textContent: note || '' }));
  if (part != null) { const bar = el('i'); bar.style.width = Math.min(100, Math.max(0, part * 100)) + '%'; t.append(el('div', { className: 'meter' }, bar)); }
  return t;
}
function drawHost(h) {
  watching = h.watching ?? 0;
  const list = [
    tile('Watching now', h.watching ?? '–', h.watching == null ? 'Tunarr does not answer' : 'on Tunarr channels'),
    tile('Processor', h.cpu == null ? '–' : Math.round(h.cpu) + '%', h.temperature == null ? '' : `${Math.round(h.temperature)} °C${h.temperature >= 92 ? ', hot' : ''}`, (h.cpu ?? 0) / 100, h.temperature >= 92),
    tile('Memory', size(h.memory_used), `of ${size(h.memory_total)}`, h.memory_used / h.memory_total)];
  if (h.gpu) list.push(tile('NVIDIA card', Math.round(h.gpu.load) + '%', `${Math.round(h.gpu.temperature)} °C, ${size(h.gpu.memory_used)} of ${size(h.gpu.memory_total)}`, h.gpu.load / 100));
  const low = h.disk_free < h.disk_total * .05;
  list.push(tile('Free disk space', size(h.disk_free), low ? 'almost full' : `of ${size(h.disk_total)}`, 1 - h.disk_free / h.disk_total, low));
  if (h.battery != null) list.push(tile('Battery', h.battery + '%', h.charger === false ? 'charger unplugged' : 'on charger', h.battery / 100, h.charger === false));
  $('#tiles').replaceChildren(...list);
}
function spark(name, values) {
  const NS = 'http://www.w3.org/2000/svg', W = 140, H = 30, top = Math.max(10, ...values.map(p => p.cpu));
  const svg = document.createElementNS(NS, 'svg'), x = i => W - (values.length - 1 - i) * W / (POINTS - 1), y = v => H - 2 - v / top * (H - 5);
  svg.setAttribute('class', 'spark'); svg.setAttribute('viewBox', `0 0 ${W} ${H}`); svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', `${name} processor use, highest ${Math.max(0, ...values.map(p => p.cpu)).toFixed(0)}%`);
  const base = document.createElementNS(NS, 'line'); for (const [k, v] of Object.entries({ x1: 0, x2: W, y1: H - 1, y2: H - 1 })) base.setAttribute(k, v);
  const path = document.createElementNS(NS, 'path'); path.setAttribute('d', values.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(p.cpu).toFixed(1)}`).join(''));
  svg.append(base, path);
  svg.onpointermove = e => {
    const r = svg.getBoundingClientRect(), i = Math.round(values.length - 1 - (r.right - e.clientX) / r.width * (POINTS - 1)), p = values[i], t = $('#tip');
    t.hidden = !p; if (!p) return;
    t.textContent = `${p.at.toLocaleTimeString()}: ${p.cpu.toFixed(1)}%`; t.style.left = Math.min(e.clientX + 12, innerWidth - 140) + 'px'; t.style.top = e.clientY - 32 + 'px';
  };
  svg.onpointerleave = () => { $('#tip').hidden = true; };
  return svg;
}
function state(c, code, hasPage) {
  if (!c) return ['', 'Not created'];
  if (c.state !== 'running') return ['bad', c.status || c.state];
  if (c.status.includes('unhealthy')) return ['bad', 'Unhealthy'];
  if (c.status.includes('starting')) return ['warn', 'Starting'];
  if (hasPage && !(code >= 200 && code < 400)) return ['warn', code ? `Page error ${code}` : 'Page does not answer'];
  return ['good', c.status.replace(/ \(healthy\)/, '')];
}
async function action(s, what) {
  if (what !== 'start') {
    const who = watching && ['tunarr', 'jellyfin', 'decypharr'].includes(s.id) ? ` ${watching === 1 ? '1 person is' : watching + ' people are'} watching a channel now.` : '';
    if (!await ask(`${what === 'stop' ? 'Stop' : 'Restart'} ${s.name}?${who}`)) return;
  }
  busy.add(s.id); drawContainers();
  await attempt('action', () => invoke('container_action', { service: s.id, action: what }));
  busy.delete(s.id); refresh();
}
let last = { containers: [], stats: [], health: {} };
function drawContainers() {
  refill($('#containers'), ...catalog.services.map(s => {
    const c = last.containers.find(c => c.service === s.id), st = c && last.stats.find(x => x.name === c.name), up = c?.state === 'running';
    const [cls, text] = busy.has(s.id) ? ['warn', 'Working…'] : state(c, last.health[s.id], s.health);
    const b = (label, fn) => { const x = el('button', { className: 'only', textContent: label, title: label, disabled: busy.has(s.id), onclick: fn }); x.dataset.key = s.id + label; x.setAttribute('aria-label', `${label} ${s.name}`); return x; };
    const buttons = el('td', {}, b('Logs', () => openLogs(s.id)));
    if (up) buttons.append(b('Restart', () => action(s, 'restart')), b('Stop', () => action(s, 'stop'))); else buttons.append(b('Start', () => action(s, 'start')));
    return el('tr', {}, el('td', { title: c?.image || '' }, s.name, el('small', { textContent: s.about })), el('td', {}, el('span', { className: 'dot ' + cls, textContent: text })),
      el('td', { className: 'num', textContent: st ? st.cpu.toFixed(1) + '%' : '–' }), el('td', {}, spark(s.name, history.get(s.id) || [])),
      el('td', { className: 'num', textContent: st ? size(st.memory) : '–' }), buttons);
  }));
  for (const b of document.querySelectorAll('#pages button')) {
    const s = catalog.services.find(s => s.id === b.dataset.key);
    b.className = 'dot ' + state(last.containers.find(c => c.service === s.id), last.health[s.id], s.health)[0];
  }
}
let refreshing = false;
async function refresh() {
  if (refreshing || document.hidden || $('nav [data-view=dashboard]').hidden) return; // in the first steps there is nothing to ask yet
  refreshing = true;
  await Promise.all([
    attempt('host', async () => drawHost(await invoke('host'))),
    attempt('containers', async () => {
      const [[containers, stats], health] = await Promise.all([invoke('containers', { measure: view === 'dashboard' }), invoke('health')]);
      last = { containers, stats, health };
      for (const x of stats) {
        const id = containers.find(c => c.name === x.name)?.service, h = history.get(id) || [];
        h.push({ at: new Date(), cpu: x.cpu }); history.set(id, h.slice(-POINTS));
      }
      drawContainers();
    })]);
  refreshing = false;
}

// ---- output window
let current = null; // the task it shows
function openOutput(title) {
  const d = $('#output'); d.querySelector('h2').textContent = title; d.querySelector('header span').textContent = ''; d.querySelector('.meter').hidden = true; d.querySelector('pre').textContent = '';
  if (!d.open) d.showModal();
}
const runs = new Map(); // task id -> { lines, status }
function show(task) {
  const r = runs.get(task.id); current = task.id; openOutput(task.name);
  const pre = $('#output pre'); pre.textContent = r.lines.join('\n'); pre.scrollTop = pre.scrollHeight; showStatus(r);
}
// "== 3/11 Jellyfin" says how far it is. Docker writes a line for every piece it downloads: those become one number.
const UNITS = { B: 1, kB: 1e3, MB: 1e6, GB: 1e9 };
function follows(r, line) { // true for a line that is not shown
  const step = line.match(/^== (\d+)\/(\d+) (.+)/), piece = line.match(/^\s*([0-9a-f]{12}) (Downloading|Extracting|Waiting|Pulling fs layer|Verifying Checksum|Download complete|Pull complete|Already exists)\s*(?:\[[^\]]*\]\s*)?(?:([\d.]+)([kMG]?B))?/);
  if (step) { r.part = [Number(step[1]), Number(step[2]), step[3]]; r.got = new Map(); return false; }
  if (!piece) return false;
  if (piece[2] === 'Downloading' && piece[3]) (r.got ||= new Map()).set(piece[1], Number(piece[3]) * UNITS[piece[4]]);
  return true;
}
function showStatus(r) {
  const got = r.running && r.got?.size ? [...r.got.values()].reduce((a, b) => a + b) : 0, bar = $('#output .meter');
  bar.hidden = !r.part; if (r.part) bar.firstChild.style.width = (r.status === 'Finished' ? 100 : (r.part[0] - 1) / r.part[1] * 100) + '%';
  $('#output header span').textContent = r.status + (r.part && r.status !== 'Finished' ? `, step ${r.part[0]} of ${r.part[1]}: ${r.part[2]}` : '') + (got ? `. Downloaded ${size(got)}` : ''); $('#stop').hidden = !r.running; $('#stop').disabled = false; }
async function runTask(task, values, sure) { // true when it finished well
  if (runs.get(task.id)?.running) return show(task);
  if (task.confirm && !sure && !await ask(task.confirm)) return;
  const r = { lines: [], status: 'Running', running: true }; runs.set(task.id, r); show(task); drawTasks();
  const output = new Channel();
  output.onmessage = ({ kind, value }) => {
    if (kind === 'line') {
      const hidden = follows(r, value); if (current === task.id) showStatus(r); if (hidden) return;
      r.lines.push(value); if (r.lines.length > 5000) r.lines.splice(0, 1000);
      if (current === task.id) { const p = $('#output pre'), end = p.scrollHeight - p.scrollTop - p.clientHeight < 30; p.append((p.textContent ? '\n' : '') + value); if (end) p.scrollTop = p.scrollHeight; }
    } else finish(value === 0 ? 'Finished' : value == null ? 'Stopped' : `Failed (exit code ${value})`);
  };
  const finish = text => { r.running = false; r.status = text; if (current === task.id) showStatus(r); drawTasks(); if (view === 'setup') loadSetup(); if (view === 'channels') loadChannels(); if (view === 'automation') loadAutomations(); loadSteps(); };
  try { await invoke('run_task', { id: task.id, values, output }); } catch (e) { r.lines.push(String(e)); finish('Failed'); if (current === task.id) $('#output pre').append('\n' + e); }
  return r.status === 'Finished';
}
$('#close').onclick = () => $('#output').close();
$('#output').addEventListener('close', () => { current = null; });
$('#stop').onclick = () => { $('#stop').disabled = true; invoke('stop_task', { id: current }); };

// ---- tasks
const typed = new Map(); // keeps what was typed when the list is drawn again
function card(task) {
  const r = runs.get(task.id), values = typed.get(task.id) || Object.fromEntries((task.fields || []).map(f => [f.id, f.default || ''])); typed.set(task.id, values);
  const form = el('form', { className: 'card' }, el('h3', { textContent: task.name }), el('p', { textContent: task.about }));
  for (const f of task.fields || []) {
    const input = f.choices?.length ? el('select', {}, ...f.choices.map(c => el('option', { textContent: c }))) : el('input', { required: !f.optional });
    input.value = values[f.id]; input.oninput = () => { values[f.id] = input.value; }; input.dataset.key = task.id + f.id;
    form.append(el('label', {}, f.label + (f.optional ? ' (optional)' : ''), input));
  }
  const run = el('button', { textContent: r?.running ? 'Show progress' : 'Run' }); run.dataset.key = task.id;
  const row = el('div', { className: 'row' }, run);
  if (r && !r.running) row.append(el('button', { type: 'button', textContent: r.status + ': show output', onclick: () => show(task) }));
  form.append(row); form.onsubmit = e => { e.preventDefault(); runTask(task, { ...values }); };
  return form;
}
function drawTasks() {
  const groups = Map.groupBy(catalog.tasks.filter(t => !t.hidden), t => t.group), setup = groups.get('Setup') || []; groups.delete('Setup');
  const open = new Set([...document.querySelectorAll('#tasklist details[open]')].map(d => d.firstChild.textContent));
  refill($('#tasklist'), ...[...groups].map(([g, list]) => el('details', { open: open.has(g) }, el('summary', { textContent: g }), el('div', { className: 'cards' }, ...list.map(card)))));
  refill($('#setuptasks'), ...setup.map(card));
}

// ---- automation
async function loadTimers() {
  const list = await attempt('timers', () => invoke('timers')); if (!list) return;
  const act = (id, action) => async () => { await attempt('timers', () => invoke('timer_action', { id, action })); setTimeout(loadTimers, 500); };
  refill($('#timers'), ...catalog.timers.map(t => {
    const s = list.find(x => x.id === t.id), row = el('div', { className: 'row' });
    if (s.installed) {
      const toggle = el('button', { textContent: s.enabled ? 'Turn off' : 'Turn on', onclick: act(t.id, s.enabled ? 'disable' : 'enable') }), run = el('button', { textContent: 'Run now', disabled: s.running });
      run.onclick = async () => { if (await ask(`${t.about} Run it now?`)) act(t.id, 'run')(); };
      toggle.dataset.key = t.id + 'toggle'; run.dataset.key = t.id + 'run'; row.append(toggle, run);
    } else row.append(el('button', { textContent: 'Install', onclick: () => runTask(task('timers'), {}) }));
    const [cls, text] = !s.installed ? ['', 'Not installed yet'] : s.running ? ['warn', 'Running'] : s.failed ? ['bad', 'The last run failed'] : s.enabled ? ['good', 'On'] : ['', 'Off'];
    return el('div', { className: 'card' }, el('h3', { textContent: t.name }), el('p', { textContent: t.about }), el('span', { className: 'dot ' + cls, textContent: text }),
      el('small', { className: 'muted', textContent: [s.next && `Next: ${s.next}`, s.last && s.last !== 'n/a' && `Last: ${s.last}`].filter(Boolean).join(' · ') }), row);
  }));
}

// ---- debrid services
async function loadDebrids() {
  if ($('#debrids').contains(document.activeElement) && document.activeElement.value) return; // someone is typing a key
  const list = await attempt('debrids', () => invoke('debrids')); if (list) $('#debrids').replaceChildren(...list.map(debridRow));
}
function debridRow(s) {
  const input = el('input', { type: 'password', name: 'key', autocomplete: 'off', required: true, placeholder: 'Paste your API key' }); input.setAttribute('aria-label', `${s.name} API key`);
  const problem = el('small', { className: 'why' }), send = el('button', { textContent: 'Connect' }), form = el('form', { className: 'row', hidden: s.connected }, input, send, el('small', { className: 'muted', textContent: `Find it at ${s.page}` }));
  // Asked when a button is pressed, not when this is drawn. Before the installation there is nothing to restart.
  const running = () => stepsDone || last.containers.some(c => c.service === 'decypharr'), restart = () => `Decypharr restarts for this, so anything playing from it stops for a moment.${watching ? ` ${watching === 1 ? 'Someone is' : watching + ' people are'} watching a channel now.` : ''}`;
  form.onsubmit = async e => {
    e.preventDefault(); if (running() && !await ask(`Connect ${s.name}? ${restart()}`)) return;
    send.disabled = true; send.textContent = 'Checking…'; problem.textContent = '';
    try { await invoke('connect_debrid', { id: s.id, key: input.value }); input.value = ''; input.blur(); await loadDebrids(); loadSteps(); } catch (x) { problem.textContent = x; }
    send.disabled = false; relabel(send, 'Connect');
  };
  const row = el('div', { className: 'row' });
  if (s.connected) row.append(el('button', { textContent: 'Change key', onclick: () => { form.hidden = !form.hidden; if (!form.hidden) input.focus(); } }), el('button', { textContent: 'Disconnect', onclick: async () => {
    if (!await ask(`Disconnect ${s.name}? Films and shows that only it has stop playing until you connect it again. ${restart()}`)) return;
    await attempt('debrid', () => invoke('disconnect_debrid', { id: s.id })); loadDebrids();
  } }));
  const until = s.account?.until && new Date(s.account.until), days = until && (until - Date.now()) / 86400000;
  const [cls, text] = !s.connected ? ['', 'Not connected'] : s.problem ? ['bad', s.problem] : !s.account.paid ? ['bad', 'Connected, but the account has no paid plan'] : [days != null && days < 7 ? 'warn' : 'good', 'Connected' + (until ? `, paid until ${until.toLocaleDateString()}` : '')];
  return el('div', { className: 'request plain' }, el('div', {}, el('b', { textContent: s.name }), el('div', {}, el('span', { className: 'dot ' + cls, textContent: text })), form, problem), row);
}

// ---- setup
const NVIDIA = { driver: 'its driver is not running. Install it with your system\'s own tools and restart', toolkit: 'NVIDIA\'s container toolkit is not installed', container: 'Tunarr does not have the card yet', profile: 'Tunarr has no encoding profile for it' };
function setUpNvidia() { const t = catalog?.tasks.find(t => t.id === 'nvidia'); return t && runTask(t, {}); }
function nvidiaCheck(n) {
  if (!n?.card) return [];
  const li = el('li', {}, el('span', { className: 'dot ' + (n.ready ? 'good' : 'warn'), textContent: `${n.card}: ${n.ready ? 'OK, Tunarr can encode on it' : n.missing.map(m => NVIDIA[m]).join('; ')}` }));
  if (!n.ready && !n.missing.includes('driver')) li.append(' ', el('button', { textContent: 'Set up the card', onclick: setUpNvidia }));
  return [li];
}
// Offered once by itself. Later it is under Setup.
async function offerNvidia() {
  if (localStorage.nvidiaOffered) return;
  const s = await invoke('setup_checks').catch(() => null), n = s?.nvidia;
  if (!s?.checks.find(c => c.name === 'Services are configured')?.ok) return; // a new installation does it in its own steps
  if (!n?.card || n.ready || n.missing.includes('driver')) return;
  localStorage.nvidiaOffered = 1; setUpNvidia();
}
async function loadSetup() { await Promise.all([loadDebrids(), loadSubtitles(), loadExtras(), loadSaveData(), loadChecks()]); }
async function loadChecks() {
  const s = await attempt('setup', () => invoke('setup_checks')); if (!s) return;
  $('#checks').replaceChildren(...s.checks.map(c => el('li', {}, el('span', { className: 'dot ' + (c.ok ? 'good' : 'bad'), textContent: c.ok ? `${c.name}: OK` : `${c.name}: ${c.help}` }))), ...nvidiaCheck(s.nvidia));
  const f = $('#settings'); if (f.contains(document.activeElement)) return;
  f.TZ.value = s.values.TZ || '';
  f.RENDER_DEVICE.replaceChildren(el('option', { value: '', textContent: 'Default (/dev/dri/renderD129)' }), ...s.render_devices.map(d => el('option', { value: d, textContent: d })));
  f.RENDER_DEVICE.value = s.values.RENDER_DEVICE || '';
}
$('#settings').onsubmit = async e => {
  e.preventDefault(); const f = e.target, ok = await attempt('setup', async () => { await invoke('save_settings', { values: Object.fromEntries(new FormData(f)) }); return true; });
  if (ok) { document.activeElement?.blur(); loadSetup(); }
};
$('#folder').onsubmit = async e => { e.preventDefault(); if (await attempt('folder', async () => { await invoke('set_project_dir', { dir: e.target.dir.value }); return true; })) start(); };
$('#showlogins').onclick = async e => {
  const box = $('#logins'); if (box.children.length) { box.replaceChildren(); relabel(e.target, 'Show passwords'); return; }
  const l = await attempt('logins', () => invoke('logins')); if (!l) return;
  box.append(...Object.keys(l).sort().flatMap(k => [el('dt', { textContent: k.replaceAll('_', ' ') }), el('dd', { textContent: l[k] })])); relabel(e.target, 'Hide passwords');
};

// ---- start
const tabName = b => [...b.childNodes].find(n => n.nodeType === 3).data;
function go(name) { // the promise ends when the page has its contents
  if (view === 'logs' && name !== 'logs') stopLogs();
  view = name; $('#pagetitle').textContent = name === 'first' ? '' : tabName($(`nav [data-view=${name}]`)); $('main').scrollTop = 0;
  for (const s of document.querySelectorAll('main section')) s.hidden = s.id !== name;
  for (const b of document.querySelectorAll('nav [data-view]')) b.dataset.view === name ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current');
  sayAbout(name); if (!folder) return Promise.resolve(); // nothing can be asked yet
  const ready = name === 'automation' ? [loadTimers(), loadAutomations()] : name === 'setup' ? [loadSetup()] : name === 'channels' ? [loadChannels(), loadGuide(), loadHolidays()] : name === 'indexers' ? [openIndexers()] : [];
  if (name === 'dashboard') refresh(); if (name === 'attention' && !attention) loadAttention(); showAttention(); if (name === 'logs') startLogs(); if (name === 'media') openMedia(); loadSteps(); return Promise.all(ready);
}
for (const b of document.querySelectorAll('nav [data-view]')) b.onclick = () => go(b.dataset.view);
let timer;
async function start() {
  const root = folder = await invoke('project_info'); $('#setupbody').hidden = !root; $('#nofolder').hidden = !!root;
  document.body.classList.toggle('nofolder', !root);
  if (!root) { go('setup'); return welcome(); }
  $('#folderhead').hidden = false; $('#setupbody').append($('#folderhead'), $('#folder')); // chosen, so it is no longer the first thing here
  problems.clear(); report('folder'); $('#project').textContent = root; $('#folder').dir.value = root;
  const c = await attempt('catalog', () => invoke('catalog')); if (!c) return;
  catalog = c;
  $('#pages').replaceChildren(...c.services.filter(s => s.url).map(s => { const b = el('button', { textContent: s.name, title: s.about, onclick: () => attempt('page', () => invoke('open_service', { service: s.id })) }); b.dataset.key = s.id; b.append(icon('external')); return b; }));
  drawTasks(); drawContainers(); drawLogPicker(); await loadSteps(true); go(view); offerNvidia(); lookQuietly();
  clearInterval(timer); timer = setInterval(() => { refresh(); loadSteps(); if (view === 'automation') { loadTimers(); loadAutomations(); } }, EVERY);
}
