'use strict';
// Finding your way: a sentence about each page, the welcome, the tour, and "Find anything".
const ABOUT = {
  dashboard: 'Is everything running? And the quickest way to what you do most.',
  channels: 'Your own TV channels, made from the films and shows you have. See what is on, change a channel, or make a new one.',
  media: 'Find films and shows and ask for them, follow what is coming, and see what you have.',
  automation: 'Let Babylon do things by itself: at a time you choose, when a new film arrives, or when something stops working.',
  indexers: 'Indexers are the sites where Babylon looks for films and shows. Without one, nothing can be found.',
  logs: 'What the servers are writing right now. Only needed when something goes wrong: errors are red.',
  setup: 'Accounts, languages, passwords and other settings. Most people come here once.' };
function sayAbout(name) { const p = $('#about'); p.textContent = ABOUT[name] || ''; p.hidden = !ABOUT[name] || !folder; }

// ---- what people do most
const openPage = id => attempt('page', () => invoke('open_service', { service: id }));
const openTab = name => { go('media'); document.querySelector(`.tabs [data-tab=${name}]`).click(); };
const SHORTCUTS = [['search', 'Add a film or show', 'Search and request it', () => { openTab('discover'); $('#search input').focus(); }], ['download', 'What is coming?', 'Requests and downloads', () => openTab('downloads')],
  ['channels', "What's on TV?", 'The guide of your channels', () => go('channels')], ['play', 'Watch', 'Opens Jellyfin', () => openPage('jellyfin')]];
$('#shortcuts').append(...SHORTCUTS.map(([sign, name, note, act]) => el('button', { className: 'tile', onclick: act }, icon(sign), el('b', { textContent: name }), el('small', { textContent: note }))));

// ---- the welcome, once
function welcome() { if (localStorage.welcomed) return; $('#welcome').showModal(); }
$('#welcome button').onclick = () => $('#welcome').close();
$('#welcome').addEventListener('close', () => { localStorage.welcomed = 1; });

// ---- the tour: one page after the other, beside its name in the menu
// Only pages that are open already. Before the servers are there, the welcome says what there is to know.
let stops = [], tourAt = -1;
function startTour() {
  $('#touroffer').hidden = true; if ($('nav [data-view=dashboard]').hidden) return $('#welcome').showModal();
  stops = Object.keys(ABOUT).map(name => [$(`nav [data-view=${name}]`), ABOUT[name], name]).filter(([b]) => !b.hidden);
  stops.push([$('#findopen'), 'Lost? Press this button, or Ctrl K, and type what you want: "password", "subtitles", the name of a channel. "Show me around" starts this tour again.']); showTour(0);
}
function showTour(i) {
  document.querySelector('nav .here')?.classList.remove('here');
  const box = $('#tour'), was = tourAt; tourAt = i; box.hidden = i < 0 || i >= stops.length; if (box.hidden) { tourAt = -1; if (was >= 0) $('#helpopen').focus(); return; }
  const [b, text, name] = stops[i];
  if (name) go(name);
  b.classList.add('here'); b.scrollIntoView({ block: 'nearest' });
  box.querySelector('small').textContent = `${i + 1} of ${stops.length}`; box.querySelector('b').textContent = tabName(b); box.querySelector('p').textContent = text;
  box.querySelector('[data-do=back]').disabled = !i; relabel(box.querySelector('[data-do=next]'), i === stops.length - 1 ? 'Done' : 'Next');
  const r = b.getBoundingClientRect(); box.style.left = r.right + 14 + 'px'; box.style.top = Math.max(12, Math.min(r.top - 8, innerHeight - box.offsetHeight - 12)) + 'px';
  box.querySelector('[data-do=next]').focus();
}
$('#tour').onclick = e => { const what = e.target.closest('button')?.dataset.do; if (what) showTour(what === 'end' ? -1 : tourAt + (what === 'next' ? 1 : -1)); };
$('#helpopen').onclick = $('#touroffer button').onclick = startTour;
$('#helpopen').prepend(icon('first')); $('#findopen').prepend(icon('search'));

// ---- find anything
// [name, where it is, other words people use, what it does]
function places() {
  const open = b => !b.hidden, all = [];
  for (const b of document.querySelectorAll('nav [data-view]')) if (open(b)) all.push([tabName(b), 'Page', ABOUT[b.dataset.view] || '', () => go(b.dataset.view)]);
  const can = name => open($(`nav [data-view=${name}]`));
  if (can('media')) for (const [t, n, more] of [['discover', 'Search and request films and shows', 'add download new movie series'], ['requests', 'Requests', 'asked approve decline'], ['downloads', 'Downloads', 'stuck progress coming'], ['titles', 'My library', 'missing calendar what I have']]) all.push([n, 'Library', more, () => openTab(t)]);
  if (can('channels')) all.push(['New channel', 'Channels', 'make create tv', () => { go('channels'); openNewChannel(); }], ['Holidays', 'Channels', 'christmas halloween', () => jump('channels', 'Holidays')], ...(library?.on_air || []).map(c => [`${c.number} ${c.name}`, 'Channel', '', () => jump('channels', `${c.number}  ${c.name}`)]));
  if (can('automation')) all.push(['New automation', 'Automation', 'schedule timer job', () => { go('automation'); editAutomation(); }], ...catalog.timers.map(t => [t.name, 'Automation, included', t.about, () => jump('automation', 'Included')]),
    ...catalog.tasks.filter(t => !t.hidden && t.group !== 'Setup').map(t => [t.name, `Automation, ${t.group}`, t.about, () => showTask(t)]));
  if (can('indexers')) all.push(['Add an indexer', 'Indexers', 'site torrent search tracker', () => jump('indexers', 'Add an indexer')]);
  if (can('setup')) all.push(...SETUP_PARTS.map(([title, more]) => [title, 'Setup', more, () => jump('setup', title)]));
  all.push(...(can('dashboard') ? catalog.services.filter(s => s.url).map(s => [`Open ${s.name}`, 'Server', s.about, () => openPage(s.id)]) : []), ['Show me around', 'Help', 'tour tutorial guide', startTour]);
  return all;
}
const SETUP_PARTS = [['Checks', 'what is missing problem'], ['Debrid services', 'torbox real-debrid api key account'], ['Subtitles', 'opensubtitles language'], ['Other sources', 'vpn mullvad qbittorrent usenet nas drive'], ['Experimental', 'save data wifi 720p bit rate disk'], ['Settings', 'time zone graphics device'], ['Installation', 'install again timers nvidia'], ['Passwords', 'login sign in user name jellyfin'], ['Project folder', 'where files path']];
function jump(name, title) {
  const show = () => {
    const h = [...document.querySelectorAll(`#${name} h2, #${name} h3`)].find(h => h.textContent === title); if (!h) return;
    h.scrollIntoView({ block: 'start' }); h.classList.remove('found'); void h.offsetWidth; h.classList.add('found');
  };
  const loaded = go(name), before = touched; show();
  // What is loaded meanwhile pushes it down again. Someone who moved on is left alone.
  loaded.then(() => { if (view === name && touched === before) show(); });
}
let touched = 0;
for (const what of ['wheel', 'pointerdown', 'keydown']) addEventListener(what, () => { touched++; }, { capture: true, passive: true });
// Only shows the job: starting it stays a choice
function showTask(t) {
  go('automation'); const d = [...document.querySelectorAll('#tasklist details')].find(d => d.firstChild.textContent === t.group); if (!d) return;
  d.open = true; const b = d.querySelector(`button[data-key="${CSS.escape(t.id)}"]`); b?.scrollIntoView({ block: 'center' }); b?.focus();
}
$('#setupjump').append(...SETUP_PARTS.map(([title]) => el('button', { type: 'button', textContent: title, onclick: () => jump('setup', title) })));

const simple = t => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
let results = [], chosen = 0;
function openFind() { if (!folder || document.querySelector('dialog[open]')) return; showTour(-1); const d = $('#find'), i = d.querySelector('input'); i.value = ''; d.showModal(); drawFind();
  if (!library && !$('nav [data-view=channels]').hidden) loadLibrary().then(() => { if (d.open) drawFind(); }); // for the names of the channels
}
function drawFind() {
  const words = simple($('#find input').value).split(/\s+/).filter(Boolean);
  // What starts with the word goes before what only mentions it
  const rank = ([name, where, more]) => { const n = simple(name), rest = simple(`${where} ${more}`); let r = 0; for (const w of words) { if (n.startsWith(w)) r += 0; else if (n.includes(' ' + w)) r += 1; else if (n.includes(w)) r += 2; else if (rest.includes(w)) r += 4; else return -1; } return r; };
  results = places().map(p => [rank(p), p]).filter(x => x[0] >= 0).sort((a, b) => a[0] - b[0]).slice(0, words.length ? 12 : 9).map(x => x[1]); chosen = 0;
  $('#findlist').replaceChildren(...(results.length ? results.map((p, i) => { const b = el('button', { type: 'button', id: 'found' + i, onclick: () => choose(i) }, el('b', { textContent: p[0] }), el('small', { textContent: p[1] })); b.setAttribute('role', 'option'); b.tabIndex = -1; return b; })
    : [el('p', { className: 'empty', textContent: 'Nothing by that name. To look for a film or show, open the Library.' })])); mark();
}
function mark() { [...$('#findlist').children].forEach((b, i) => { b.setAttribute('aria-selected', i === chosen); if (i === chosen) b.scrollIntoView({ block: 'nearest' }); }); $('#find input').setAttribute('aria-activedescendant', results.length ? 'found' + chosen : ''); }
function choose(i) { const p = results[i]; if (!p) return; $('#find').close(); p[3](); }
$('#findopen').onclick = openFind; $('#find input').oninput = drawFind;
$('#find').onclick = e => { if (e.target === $('#find')) $('#find').close(); };
$('#find').onkeydown = e => {
  if (e.key === 'Enter') { e.preventDefault(); choose(chosen); }
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (results.length) chosen = (chosen + (e.key === 'ArrowDown' ? 1 : results.length - 1)) % results.length; mark(); }
};
addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'k') { e.preventDefault(); openFind(); }
  if (e.key === 'Escape' && tourAt >= 0 && !document.querySelector('dialog[open]')) showTour(-1);
});
