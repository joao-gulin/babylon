'use strict';
// What Sonarr and Radarr are doing: small popups in the top right corner, and a window with every season of one title.
const STAGE = { waiting: 'Waiting', searching: 'Searching', downloading: 'Downloading', adding: 'Adding to the library', done: 'In your library', problem: 'Problem' };
const stageClass = s => s === 'problem' ? 'problem-stage' : s;
const since = () => new Date(Date.now() - 86400000).toISOString();

// ---- one title. t: { app, id } or { app, tmdb }, and { title }; a film or show from Seerr has kind and a TMDB number
let following = null;
function followButton(t) {
  const x = t.kind ? { app: t.kind === 'tv' ? 'sonarr' : 'radarr', tmdb: t.id, title: t.title } : { app: t.app, id: t.id, title: t.title };
  const b = el('button', { type: 'button', textContent: 'Follow', onclick: () => { $('#title').close(); openActivity(x); } });
  b.setAttribute('aria-label', `Follow what happens with ${x.title}`); b.dataset.key = `follow${x.app}${x.id ?? 't' + x.tmdb}`; return b;
}
function openActivity(t) {
  following = { app: t.app, id: t.id ?? null, tmdb: t.tmdb ?? null, opened: Date.now() }; const d = $('#activity');
  d.querySelector('h2').textContent = t.title; d.querySelector('.now').textContent = 'Looking…'; d.querySelector('.problem').textContent = '';
  d.querySelector('.parts').replaceChildren(); d.querySelector('.log').replaceChildren(); if (!d.open) d.showModal(); readActivity(following);
}
async function readActivity(f) {
  const d = $('#activity'), name = f.app === 'sonarr' ? 'Sonarr' : 'Radarr'; let a, wrong = '';
  try { a = await invoke('activity', { service: f.app, id: f.id, tmdb: f.tmdb, since: since() }); } catch (e) { wrong = String(e); }
  if (following !== f) return;
  d.querySelector('.problem').textContent = wrong;
  if (a) { f.id = a.id; drawActivity(d, a); }
  else if (!wrong) d.querySelector('.now').textContent = Date.now() - f.opened < 60000 ? `Seerr is handing it over to ${name}…` : `${name} does not have it yet. The request may be waiting for approval: see Requests.`;
  setTimeout(() => { if (following === f) readActivity(f); }, a?.busy || !a ? 3000 : 8000);
}
const LEVEL = { good: 'done', bad: 'problem', warn: 'waiting', '': 'waiting' };
function partStage(p) {
  if (p.level === 'busy') return /^(Searching|Comparing)/.test(p.state) ? 'searching' : p.done !== null || p.state === 'Downloading' ? 'downloading' : 'waiting';
  return p.level === 'good' && p.state !== 'In your library' ? 'adding' : LEVEL[p.level];
}
function drawActivity(d, a) {
  d.querySelector('h2').textContent = a.title; d.querySelector('.now').textContent = a.now || 'Nothing is running now.';
  d.querySelector('.parts').replaceChildren(...a.parts.map(p => {
    const text = el('div', {}, el('span', { className: 'stage', textContent: p.state + (p.done !== null ? `, ${Math.floor(p.done * 100)}%` : '') }));
    if (p.done !== null) { const bar = el('i'); bar.style.width = p.done * 100 + '%'; text.append(el('div', { className: 'meter' }, bar)); }
    return el('div', { className: 'part ' + stageClass(partStage(p)) }, el('b', { textContent: p.season === null ? 'Film' : p.season ? `Season ${p.season}` : 'Specials' }), text, el('span', { textContent: p.season === null ? '' : `${p.have} of ${p.want} episodes` }));
  }));
  d.querySelector('.log').replaceChildren(...(a.log.length ? a.log.map(l => el('li', {}, el('time', { textContent: new Date(l.at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) }), el('span', { className: l.level, textContent: l.text }))) : [el('li', {}, '', el('span', { className: 'muted', textContent: 'Nothing in the last 24 hours.' }))]));
}
$('#activity footer button').onclick = () => $('#activity').close();
// The close event comes late, when the window may be open again
$('#activity').addEventListener('close', () => { if (!$('#activity').open) following = null; });

// ---- popups
const RECENT = 30 * 60000, SHOWN = 5, ORDER = ['problem', 'searching', 'adding', 'downloading', 'waiting', 'done'];
let before = new Map(), finished = new Map(), closed = new Set(), looking = false;
const popupKey = w => `${w.app}/${w.id}/${w.stage}`;
async function lookForWork() {
  if (looking || document.hidden || $('nav [data-view=media]').hidden) return;
  looking = true;
  try {
    const r = await invoke('working');
    // An old download that is stuck is under Downloads. A popup is for what happens now.
    const now = r.items.filter(w => !w.added || Date.now() - new Date(w.added) < RECENT), titles = new Map(now.map(w => [`${w.app}/${w.id}`, w]));
    if (!r.problems.length) {
      for (const [k, w] of before) if (!titles.has(k)) finish(k, w);
      before = titles;
    }
    for (const k of titles.keys()) finished.delete(k);
    const all = now.map(popupKey); for (const k of closed) if (!all.includes(k) && !k.endsWith('/done')) closed.delete(k); // new work may show again
    drawPopups([...now, ...finished.values()]);
  } catch { /* the Dashboard already says when a server is down */ }
  looking = false;
}
// Work that ended: say how, for a short time
async function finish(key, w) {
  let a; try { a = await invoke('activity', { service: w.app, id: w.id, tmdb: null, since: new Date(Date.now() - RECENT).toISOString() }); } catch { return; }
  const last = a?.log[0]; if (!last || a.busy || before.has(key)) return;
  const lost = a.parts.find(p => p.state.includes('not added')), none = a.parts.find(p => p.level === 'warn');
  const stage = lost ? 'problem' : last.level === 'good' ? 'done' : last.level === 'bad' ? 'problem' : none ? 'waiting' : null; if (!stage) return;
  finished.set(key, { app: w.app, id: w.id, title: a.title, stage, text: lost ? (lost.season === null ? '' : `Season ${lost.season}: `) + lost.state : stage === 'waiting' ? none.state : last.text, done: null }); closed.delete(`${key}/${stage}`);
  setTimeout(() => { finished.delete(key); lookForWork(); }, 20000); lookForWork();
}
function drawPopups(list) {
  // Several downloads of one title are one popup
  const groups = new Map();
  for (const w of list) { const k = popupKey(w), g = groups.get(k); if (g) { g.text += '\n' + w.text; g.done = null; } else groups.set(k, { ...w }); }
  const show = [...groups].filter(([k]) => !closed.has(k)).sort(([, a], [, b]) => ORDER.indexOf(a.stage) - ORDER.indexOf(b.stage)), rest = show.length - SHOWN;
  refill($('#popups'), ...show.slice(0, SHOWN).map(([k, w]) => {
    const lines = w.text.split('\n'), text = lines.slice(0, 4).join('\n') + (lines.length > 4 ? `\nand ${lines.length - 4} more` : '');
    const open = el('button', { onclick: () => openActivity(w) }, el('span', { className: 'stage', textContent: STAGE[w.stage] }), el('b', { textContent: w.title }), el('small', { textContent: text }));
    if (w.done !== null) { const bar = el('i'); bar.style.width = w.done * 100 + '%'; open.append(el('div', { className: 'meter' }, bar)); }
    const x = el('button', { textContent: '×', onclick: () => { closed.add(k); drawPopups(list); } }); x.setAttribute('aria-label', `Hide: ${w.title}`); open.dataset.key = k; x.dataset.key = k + 'x';
    return el('div', { className: 'popup ' + stageClass(w.stage) }, open, x);
  }), ...(rest > 0 ? [el('div', { className: 'popup waiting' }, el('button', { textContent: `${rest} more under Downloads`, onclick: () => { go('media'); document.querySelector('.tabs [data-tab=downloads]').click(); } }))] : []));
}
setInterval(lookForWork, 5000);
