'use strict';
// The first steps. Each part of the app appears when it can be used. A finished installation never sees this.
const OPENS = { servers: ['dashboard', 'indexers', 'logs', 'automation', 'setup'], indexer: ['media'], title: ['channels'] };
let stepsDone = localStorage.stepsDone === '1', asking = false, shownStep = null, noChannels = localStorage.noChannels === '1';
const task = id => catalog.tasks.find(t => t.id === id);
// A server that does not answer (null) counts as done: nothing may lock because of it
const some = n => n === null || n > 0;
const STEPS = [
  { id: 'computer', name: 'Prepare this computer', done: p => p.computer, body: () => [
    el('p', { textContent: 'Installs Docker and a few small programs if you do not have them, and makes the folder /srv/media for films and shows. It asks for your password. Your account gets access to Docker, which equals administrator access.' }),
    el('button', { className: 'primary', textContent: 'Prepare', onclick: () => runTask(task('root'), {}, true) })] },
  { id: 'debrid', name: 'Connect a debrid service', done: p => p.debrid, body: () => [$('#debridbox')], open: () => loadDebrids() },
  { id: 'servers', name: 'Install the servers', done: p => p.servers, body: () => [serversForm()] },
  { id: 'indexer', name: 'Add an indexer', done: p => some(p.indexers), body: () => [
    el('p', { textContent: 'Indexers are the sites where films and shows are found. Without one, nothing can be added. Start with a public one, which needs no account.' }),
    el('button', { className: 'primary', textContent: 'Choose an indexer', onclick: () => go('indexers') })] },
  { id: 'title', name: 'Add your first film or show', done: p => some(p.ready), body: p => [
    el('p', { textContent: p.titles ? 'On its way. This step finishes when the first film or episode has arrived. See Library, Downloads for how far it is.' : 'Search for something and press Request. TV channels are made from what is in your library.' }),
    el('button', { className: 'primary', textContent: 'Open the library', onclick: () => go('media') })] },
  { id: 'channel', name: 'Make a TV channel', done: p => noChannels || some(p.channels), body: () => [
    el('p', { textContent: 'A channel plays your films and shows all day, like television. This one is optional.' }),
    el('div', { className: 'row' }, el('button', { className: 'primary', textContent: 'Make a channel', onclick: () => go('channels') }), el('button', { textContent: 'Not now', onclick: () => { noChannels = true; localStorage.noChannels = 1; loadSteps(); } }))] },
];

function serversForm() {
  const list = el('fieldset', {}, el('p', { className: 'muted', textContent: 'Looking for servers you already have…' })), said = el('small', { className: 'said' }), send = el('button', { className: 'primary', textContent: 'Install', disabled: true });
  const user = el('input', { name: 'username', autocomplete: 'off' }), password = el('input', { name: 'password', type: 'password', autocomplete: 'off' });
  const login = el('fieldset', { hidden: true }, el('p', { textContent: 'Your Jellyfin administrator. The login is checked before anything changes.' }), el('label', {}, 'User name ', user), el('label', {}, 'Password ', password));
  const form = el('form', {}, el('p', { textContent: 'Babylon installs Jellyfin, Tunarr, Seerr, Sonarr, Radarr, Prowlarr and Decypharr, and connects them. The download is several GB, so this can take from 5 minutes to half an hour. If it stops halfway, press Install again.' }), list, login, send, said);
  const picked = () => [...list.querySelectorAll('input:checked')];
  const change = () => { const j = picked().some(i => i.dataset.service === 'jellyfin'); login.hidden = !j; user.required = j; };
  invoke('extra_action', { what: 'containers', action: 'find', values: {} }).then(t => {
    const found = JSON.parse(t); send.disabled = false; if (!found.length) return list.replaceChildren();
    list.replaceChildren(el('b', { textContent: 'You already have these. Choose what to bring into Babylon:' }), ...found.map(c => {
      const i = el('input', { type: 'checkbox', value: c.name, disabled: !!c.problem, onchange: change }); i.dataset.service = c.service;
      return el('label', { className: 'check' }, i, el('span', {}, `${c.name} (${c.service}${c.version ? ' ' + c.version : ''})`, ...(c.folders.length ? [el('small', { textContent: `Folders it keeps using: ${c.folders.join(', ')}` })] : []), ...[c.problem, ...c.notes].filter(Boolean).map(x => el('small', { className: 'why', textContent: x }))));
    }), el('p', { className: 'muted', textContent: 'Settings, users and libraries are copied. The old containers stop but are not deleted, and you can go back under Setup. Anyone watching now is interrupted.' }));
  }).catch(e => { said.className = 'said why'; said.textContent = e; list.replaceChildren(); });
  form.onsubmit = async e => {
    e.preventDefault(); const names = picked().map(i => i.value); send.disabled = true; said.className = 'said';
    try {
      if (names.length) { said.textContent = 'Transferring. A big Jellyfin library can take many minutes…'; said.textContent = await invoke('extra_action', { what: 'containers', action: 'take', values: { names, username: user.value, password: password.value } }); password.value = ''; for (const i of list.querySelectorAll('input')) { i.checked = false; i.disabled = true; } change(); }
      await runTask(task('setup'), {}, true);
    } catch (x) { said.className = 'said why'; said.textContent = x; }
    send.disabled = false;
  };
  return form;
}

function finishSteps() { stepsDone = true; localStorage.stepsDone = 1; drawSteps(null); if (view === 'first') go('dashboard'); }
$('#skipsteps').onclick = async () => { if (await ask('Show everything now? Parts whose servers are not ready yet will show errors.')) { finishSteps(); startTour(); } };
$('#next button').onclick = () => go('first');

function drawSteps(p) {
  const at = p ? STEPS.findIndex(s => !s.done(p)) : -1, open = new Set(['first']);
  for (const [i, s] of STEPS.entries()) if (!p || i < at) for (const v of OPENS[s.id] || []) open.add(v);
  for (const b of document.querySelectorAll('nav [data-view]')) if (b.dataset.view !== 'attention') b.hidden = b.dataset.view === 'first' ? !p : !open.has(b.dataset.view);
  $('#managetitle').hidden = $('#pages').hidden = $('#pagestitle').hidden = !!p && !open.has('dashboard');
  $('#next').hidden = !p || view === 'first'; if (!p) { $('#debridhome').after($('#debridbox')); return open; }
  $('#next span').textContent = `Step ${at + 1} of ${STEPS.length}: ${STEPS[at].name}`;
  // Draw a step again only when it changed, so that nothing typed is lost
  const key = STEPS[at].id + (STEPS[at].id === 'title' && !!p.titles);
  if (key !== shownStep) {
    shownStep = key; $('#debridhome').after($('#debridbox'));
    $('#steps').replaceChildren(...STEPS.map((s, i) => el('li', { className: i === at ? 'now' : i > at ? 'later' : '' }, el('h3', {}, el('span', { className: i < at ? 'dot good' : '', textContent: `${i + 1}. ${s.name}` })),
      ...(i === at ? [el('div', { className: 'body' }, ...s.body(p))] : []))));
    STEPS[at].open?.();
  }
  return open;
}
async function loadSteps(first) {
  if (stepsDone || asking || (document.hidden && !first)) return;
  asking = true; let p; try { p = await invoke('progress'); } catch (e) { report('steps', e); }
  asking = false; if (!p || stepsDone) return;
  report('steps');
  if (STEPS.every(s => s.done(p))) {
    // A server that is down hides nothing, but does not finish the guide either
    if ([p.indexers, p.ready, p.channels].includes(null)) { shownStep = null; drawSteps(null); if (view === 'first') go('dashboard'); return; }
    const was = shownStep; finishSteps(); if (was) startTour(); return; }
  const open = drawSteps(p); if (first) welcome(); if (first || !open.has(view)) { view = 'first'; if (!first) go('first'); }
}
