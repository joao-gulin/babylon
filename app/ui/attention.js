'use strict';
// Needs attention: what scripts/attention.py finds, with a button to repair it.
const KINDS = [['hdr', 'Films too heavy for a channel'], ['norule', 'Films on no channel'], ['dub', 'Films without the right sound'], ['file', 'Files that look wrong'], ['queue', 'Downloads that stopped'], ['torbox', 'Stuck in TorBox']];
let attention = null, checking = false;
async function loadAttention() {
  if (checking) return; checking = true;
  $('#attentionnote').textContent = 'Checking…'; $('#attentionagain').disabled = true;
  const text = await attempt('attention', () => invoke('extra_action', { what: 'attention', action: 'list', values: {} }));
  checking = false; $('#attentionagain').disabled = false;
  if (text) { attention = JSON.parse(text); drawAttention(); } else $('#attentionnote').textContent = '';
}
function drawAttention() {
  const { items, notes, hidden } = attention, task = catalog.tasks.find(t => t.id === 'attention-fix'), open = new Set([...document.querySelectorAll('#attentionlist details[open]')].map(d => d.dataset.kind));
  $('#attentionnote').textContent = [items.length ? `${items.length} things` : 'Nothing needs attention.', ...notes].join('\n');
  $('#attentionhidden').hidden = !hidden; $('#attentionhidden').textContent = `Show ${hidden} hidden again`;
  refill($('#attentionlist'), ...KINDS.flatMap(([kind, title]) => {
    const list = items.filter(x => x.kind === kind); if (!list.length) return [];
    const box = el('details', { open: attention.drawn ? open.has(kind) : list.length <= 10 }, el('summary', { textContent: `${title}: ${list.length}` }), ...list.map(attentionRow(task))); box.dataset.kind = kind; return [box];
  }));
  attention.drawn = true;
}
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
