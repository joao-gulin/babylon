'use strict';
// Indexers: the sites Prowlarr searches, and a form to add or change them.
const PRIVACY = { public: 'Public', semiPrivate: 'Semi-private', private: 'Private' };
let mine = [], known = null;
const tested = new Map(); // id: what the last test said, or null while it runs

async function openIndexers() {
  await loadIndexers();
  if (!known) { $('#knowncount').textContent = 'Reading the catalogue…'; known = await attempt('known', () => invoke('known_indexers')) || null; }
  drawKnown();
}
async function loadIndexers() { const l = await attempt('indexers', () => invoke('indexers')); if (l) { mine = l; drawIndexers(); drawKnown(); for (const i of l) if (i.enable && i.wants_helper && !tested.has(i.id)) testIndexer(i.id); } }
function condition(i) {
  if (tested.has(i.id)) { const t = tested.get(i.id); return t === null ? ['', i.wants_helper ? 'This site checks browsers. Finding a helper that gets through…' : 'Testing…'] : t ? ['bad', t] : ['good', 'Works']; }
  if (!i.enable) return ['', 'Off'];
  if (i.paused_until && new Date(i.paused_until) > new Date()) return ['bad', `Paused by Prowlarr after errors, until ${new Date(i.paused_until).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`];
  if (i.searches >= 20 && i.failed / i.searches > .3) return ['warn', `${Math.round(i.failed / i.searches * 100)}% of the searches failed`];
  return ['good', 'On'];
}
function drawIndexers() {
  refill($('#indexerlist'), ...(mine.length ? mine.map(i => {
    const [cls, text] = condition(i), row = el('div', { className: 'row' });
    const add = (label, key, onclick) => { const b = el('button', { textContent: label, onclick, disabled: tested.get(i.id) === null }); b.dataset.key = i.id + key; b.setAttribute('aria-label', `${label}: ${i.name}`); row.append(b); };
    const act = async action => { await attempt('indexer', () => invoke('indexer_action', { id: i.id, action })); tested.delete(i.id); loadIndexers(); };
    add('Test', 'test', () => testIndexer(i.id)); add('Edit', 'edit', () => editIndexer(i.id, '', i.name)); add(i.enable ? 'Turn off' : 'Turn on', 'switch', () => act(i.enable ? 'off' : 'on'));
    add('Delete', 'delete', async () => { if (await ask(`Delete ${i.name}? Sonarr and Radarr stop searching there. What you already have stays.`)) act('delete'); });
    const facts = [i.usenet ? 'Usenet' : 'Torrents', PRIVACY[i.privacy], i.helper && `through ${i.helper}`, `priority ${i.priority}`, i.searches && `${i.searches} searches, ${(i.speed / 1000).toFixed(1)} s on average`];
    return el('div', { className: 'request plain' }, el('div', {}, el('b', { textContent: i.name }), el('small', { textContent: facts.filter(Boolean).join(' · ') }), el('span', { className: 'dot ' + cls, textContent: text })), row);
  }) : [el('p', { className: 'empty', textContent: 'No indexers yet. Sonarr and Radarr cannot find anything until you add one below.' })]));
}
async function testIndexer(id) {
  tested.set(id, null); drawIndexers();
  try { await invoke('indexer_action', { id, action: 'test' }); tested.set(id, ''); } catch (e) { tested.set(id, String(e)); }
  loadIndexers(); // the test may have given it another helper
}
$('#testall').onclick = async e => { e.target.disabled = true; const ids = mine.filter(i => i.enable).map(i => i.id); for (const id of ids) tested.set(id, null); drawIndexers(); await Promise.all(ids.map(testIndexer)); e.target.disabled = false; };

// Which sites of the catalogue are here already, also under another name
function addedSites() {
  const site = k => k.key.split('|').slice(0, 2).join('|'), many = new Map(), have = new Set(mine.map(i => i.site)), names = new Set(mine.map(i => i.name));
  for (const k of known) many.set(site(k), (many.get(site(k)) || 0) + 1);
  // Several entries can share one site id: then only the name tells them apart. General ones can be added again and again
  return k => many.get(site(k)) === 1 ? have.has(site(k)) : have.has(site(k)) && names.has(k.name) && !/^Generic |^Torrent RSS Feed$/.test(k.name);
}
function drawKnown() {
  if (!known) { $('#knowncount').textContent = ''; return; }
  const words = $('#knownfilter').value.toLowerCase().split(/\s+/).filter(Boolean), kind = $('#knownkind').value;
  const added = addedSites(), list = known.filter(k => !added(k) && (!kind || (kind === 'usenet' ? k.usenet : !k.usenet && k.privacy === kind)) && words.every(w => `${k.name} ${k.about} ${k.language}`.toLowerCase().includes(w)));
  $('#knowncount').textContent = list.length > 40 ? `${list.length} found, the first 40 are shown. Search to see fewer.` : `${list.length} found`;
  refill($('#knownlist'), ...list.slice(0, 40).map(k => {
    const b = el('button', { textContent: 'Add', onclick: () => editIndexer(null, k.key, k.name) }); b.dataset.key = k.key; b.setAttribute('aria-label', `Add ${k.name}`);
    return el('div', { className: 'request plain' }, el('div', {}, el('b', { textContent: k.name }), el('small', { textContent: k.about }), el('small', { textContent: [k.usenet ? 'Usenet' : 'Torrents', PRIVACY[k.privacy], k.language].filter(Boolean).join(' · ') })), b);
  }));
}
$('#knownfilter').oninput = drawKnown; $('#knownkind').onchange = drawKnown;

let editTurn = 0;
async function editIndexer(id, key, name) {
  const turn = ++editTurn, d = $('#indexer'), f = d.querySelector('form'), box = d.querySelector('.fields'), problem = d.querySelector('.problem'), [, force, save] = d.querySelectorAll('footer button');
  d.querySelector('h2').textContent = id ? name : `Add ${name}`; d.querySelector('.muted').textContent = 'Reading…'; box.replaceChildren(); problem.textContent = ''; force.hidden = true; force.disabled = false; save.disabled = true; save.textContent = 'Test and save'; d.showModal();
  let r; try { r = await invoke('indexer_form', { id, key }); } catch (e) { if (turn === editTurn) { d.querySelector('.muted').textContent = ''; problem.textContent = e; } return; }
  if (turn !== editTurn) return;
  d.querySelector('.muted').textContent = r.about; save.disabled = false;
  const label = (text, input, help) => el('label', {}, text, input, ...(help ? [el('span', { textContent: help })] : []));
  const choice = (options, value) => { const s = el('select', {}, ...options.map(([n], i) => el('option', { value: i, textContent: n }))); s.value = Math.max(0, options.findIndex(o => o[1] === value)); return s; };
  const title = el('input', { value: r.name, required: true }), priority = el('input', { type: 'number', min: 1, max: 50, value: r.priority, required: true });
  const using = r.helpers.find(h => h.tag === r.helper), helpers = [[using ? `Automatic (now ${using.name})` : 'Automatic', 'auto'], ['None', null], ...r.helpers.map(h => [`Always ${h.name}`, h.tag])], helper = choice(helpers, 'auto'), read = {};
  const draw = x => {
    if (x.kind === 'info') return x.value ? el('p', { className: 'muted', textContent: [x.label, x.value].filter(Boolean).join(': ') }) : '';
    if (x.kind === 'cardigannCaptcha') return el('p', { className: 'problem', textContent: 'This site asks for a captcha. Add it on the Prowlarr page instead.' });
    if (x.kind === 'checkbox') { const i = el('input', { type: 'checkbox', checked: x.value === true }); read[x.name] = () => i.checked; return el('label', { className: 'check' }, i, x.label); }
    if (x.kind === 'select') { const s = choice(x.options, x.value); read[x.name] = () => x.options[s.value]?.[1] ?? x.value; return label(x.label, s, x.help); }
    const i = el('input', { type: x.kind === 'password' || x.saved ? 'password' : x.kind === 'number' ? 'number' : 'text', autocomplete: 'off', value: x.value ?? '', placeholder: x.saved ? 'Saved. Type to replace it' : '' });
    if (x.kind === 'number') i.step = 'any';
    read[x.name] = () => x.kind === 'number' ? (i.value === '' ? null : Number(i.value)) : i.value; return label(x.label, i, x.help);
  };
  const hard = r.fields.filter(x => x.advanced).map(draw);
  box.append(label('Name', title), ...r.fields.filter(x => !x.advanced).map(draw),
    el('details', {}, el('summary', { textContent: 'More settings' }), label('Priority', priority, '1 is asked first, 50 last'),
      ...(r.helpers.length ? [label('Cloudflare helper', helper, 'For sites that first check your browser. Automatic tests the site and uses one only when it is needed.')] : []), ...hard));
  const send = async forced => {
    problem.textContent = ''; force.hidden = true; save.disabled = force.disabled = true; save.textContent = forced ? 'Saving…' : 'Testing, up to 3 minutes…';
    try {
      await invoke('save_indexer', { id, key, force: forced, filled: { name: title.value, enable: r.enable, priority: Number(priority.value), auto: helpers[helper.value][1] === 'auto', helper: helpers[helper.value][1] === 'auto' ? null : helpers[helper.value][1], values: Object.fromEntries(Object.entries(read).map(([n, get]) => [n, get()])) } });
      if (turn === editTurn) d.close(); if (id) tested.delete(id); await loadIndexers();
    } catch (e) { if (turn === editTurn) { problem.textContent = e; force.hidden = false; } }
    if (turn === editTurn) { save.disabled = force.disabled = false; save.textContent = 'Test and save'; }
  };
  f.onsubmit = e => { e.preventDefault(); send(false); }; force.onclick = () => { if (f.reportValidity()) send(true); };
}
$('#indexercancel').onclick = () => $('#indexer').close();
// This event comes late: the window may be open again for another indexer
$('#indexer').addEventListener('close', () => { if (!$('#indexer').open) editTurn++; });
