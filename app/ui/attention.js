'use strict';
// Needs attention: what scripts/attention.py finds, with a button to repair it.
const KINDS = [['hdr', 'Films too heavy for a channel'], ['norule', 'Films on no channel'], ['dub', 'Films without the right sound'], ['file', 'Files that look wrong'], ['queue', 'Downloads that stopped'], ['torbox', 'Stuck in TorBox']];
let attention = null, checking = false;
async function loadAttention() {
  $('#attentionnote').textContent = 'Checking…'; if (checking) return; // the quiet check fills the page too
  checking = true; $('#attentionagain').disabled = true;
  const text = await attempt('attention', () => invoke('extra_action', { what: 'attention', action: 'list', values: {} }));
  checking = false; $('#attentionagain').disabled = false;
  if (text) { attention = JSON.parse(text); drawAttention(); } else $('#attentionnote').textContent = '';
}
function drawAttention() {
  const { items, notes, hidden } = attention, task = catalog.tasks.find(t => t.id === 'attention-fix'), all = catalog.tasks.find(t => t.id === 'attention-fix-all'), open = new Set([...document.querySelectorAll('#attentionlist details[open]')].map(d => d.dataset.kind));
  $('#attentionnote').textContent = [items.length ? `${items.length} things` : 'Nothing needs attention.', ...notes].join('\n');
  $('#attentionhidden').hidden = !hidden; $('#attentionhidden').textContent = `Show ${hidden} hidden again`;
  refill($('#attentionlist'), ...KINDS.flatMap(([kind, title]) => {
    const list = items.filter(x => x.kind === kind); if (!list.length) return [];
    const box = el('details', { open: attention.drawn ? open.has(kind) : list.length <= 10 }, el('summary', { textContent: `${title}: ${list.length}` }), ...fixAll(all, kind, list), ...list.map(attentionRow(task))); box.dataset.kind = kind; return [box];
  }));
  attention.drawn = true; showAttention();
}
// The tab is there only for something new, and goes away once that was looked at. The Dashboard keeps a way to what is known.
let looked = new Set(JSON.parse(localStorage.attentionKnown || '[]'));
function showAttention() {
  if (!attention) return;
  const { items, notes } = attention, tab = $('nav [data-view=attention]'), fresh = items.filter(x => !looked.has(x.id)).length;
  tab.hidden = !fresh && view !== 'attention';
  tab.querySelector('.count')?.remove(); if (fresh) tab.append(el('span', { className: 'count', textContent: fresh, title: `${fresh} new` }));
  $('#attentionknown').hidden = !!fresh || !items.length;
  $('#attentionknown span').textContent = `${items.length} known ${items.length === 1 ? 'thing' : 'things'} could be better.`;
  if (view !== 'attention') return;
  // What went away may come back as new. Not when a server did not answer: then it only looks as if it went away
  looked = new Set([...(notes.length ? looked : []), ...items.map(x => x.id)]); localStorage.attentionKnown = JSON.stringify([...looked]);
}
// Now and then, without a word when it does not work: the page itself says why
async function lookQuietly() {
  if (checking || view === 'attention' || document.hidden || $('nav [data-view=dashboard]').hidden) return;
  checking = true;
  try { attention = JSON.parse(await invoke('extra_action', { what: 'attention', action: 'list', values: {} })); drawAttention(); } catch { /* next time */ }
  checking = false; if (view === 'attention' && !attention) loadAttention();
}
setInterval(lookQuietly, 30 * 60000);
$('#attentionknown button').onclick = () => go('attention');
// One after the other, for the kinds the script is sure about
const fixAll = (task, kind, list) => {
  const n = list.filter(x => x.fix).length;
  if (!task || n < 2 || !task.fields[0].choices.includes(kind)) return [];
  const b = el('button', { textContent: `Fix all ${n}`, onclick: async () => {
    if (!await ask(`Look for a better file for ${n} films, one after the other? This can take hours. A file is replaced only when the new one is right, also in Jellyfin. You can stop at any time and go on later.`)) return;
    await runTask(task, { kind }, true); loadAttention();
  } });
  b.dataset.key = 'all' + kind; return [el('div', { className: 'row' }, b)];
};
const attentionRow = task => x => {
  const buttons = el('div', { className: 'row' }), button = (label, act) => { const b = el('button', { textContent: label, onclick: act }); b.dataset.key = x.id + label; b.setAttribute('aria-label', `${label}: ${x.title}`); buttons.append(b); };
  const gone = () => { attention.items = attention.items.filter(y => y.id !== x.id); drawAttention(); };
  if (x.fix && task) button(x.fix, async () => { if (await ask(`${x.title}: ${x.fix.toLowerCase()}? ${x.about}`) && await runTask(task, { id: x.id }, true)) gone(); });
  if (x.kind === 'norule') button('Open Channels', () => go('channels'));
  button('Hide', async () => { if (await attempt('attention', async () => { await invoke('extra_action', { what: 'attention', action: 'hide', values: { id: x.id } }); return true; })) { attention.hidden++; gone(); } });
  return el('div', { className: 'request plain' }, el('div', {}, el('b', { textContent: x.title }), el('small', { textContent: x.detail })), buttons);
};
$('#attentionagain').onclick = loadAttention;
$('#attentionhidden').onclick = async () => { if (await attempt('attention', async () => { await invoke('extra_action', { what: 'attention', action: 'show-all', values: {} }); return true; })) loadAttention(); };
