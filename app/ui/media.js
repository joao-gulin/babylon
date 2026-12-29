'use strict';
// Library: find films and shows, and follow requests. Everything goes through Seerr.
const HERE = { 2: 'Waiting for approval', 3: 'On its way', 4: 'Partly here', 5: 'In your library', 6: 'Blocked' };
let tab = 'discover', found = { list: 'trending', query: '', page: 0, pages: 1 }, wanted = { filter: 'all', skip: 0 };
let turn = 0; // an answer to an older question is dropped

function art(item, extra) {
  const box = el('div', { className: 'art' }, item?.title || '');
  // The size is part of TMDB's address
  if (item?.poster) box.append(el('img', { src: `https://image.tmdb.org/t/p/w342${item.poster}`, alt: '', loading: 'lazy', onerror: e => e.target.remove() }));
  if (extra) box.append(el('span', { className: 'badge', textContent: extra }));
  return box;
}
const press = (box, key, value) => { for (const b of $(box).children) b.setAttribute('aria-pressed', b.dataset[key] === value); };

function openMedia() { if (tab === 'discover') { if (!found.page) discover(); } else loadRequests(); }
for (const b of document.querySelectorAll('.tabs button')) b.onclick = () => {
  tab = b.dataset.tab;
  for (const x of document.querySelectorAll('.tabs button')) { x.setAttribute('aria-selected', x === b); $('#tab-' + x.dataset.tab).hidden = x !== b; }
  openMedia();
};

// ---- discover
async function discover(next = {}) {
  const more = next.more, mine = ++turn;
  if (!more) found = { ...found, ...next, page: 0 };
  press('#lists', 'list', found.query ? '' : found.list);
  const button = $('#moreposters'); button.disabled = true;
  if (!more) $('#posters').replaceChildren(el('p', { className: 'empty', textContent: 'Looking…' }));
  const r = await attempt('discover', () => invoke('discover', { list: found.list, query: found.query, page: found.page + 1 }));
  if (mine !== turn) return;
  button.disabled = false;
  if (!r) { if (!more) $('#posters').replaceChildren(); button.hidden = !more; return; }
  found.page = r.page; found.pages = r.pages; button.hidden = r.page >= r.pages;
  const cards = r.items.map(i => {
    const b = el('button', { className: 'poster', title: i.title, onclick: () => openTitle(i) }, art(i, HERE[i.status]), el('b', { textContent: i.title }), el('small', { textContent: [i.kind === 'tv' ? 'Show' : 'Film', i.year].filter(Boolean).join(', ') }));
    b.dataset.key = i.kind + i.id; return b;
  });
  if (!more) $('#posters').replaceChildren();
  // Lists change while you page through them, so a title can come twice
  const seen = new Set([...$('#posters').children].map(x => x.dataset.key));
  $('#posters').append(...cards.filter(x => !seen.has(x.dataset.key) && seen.add(x.dataset.key)));
  if (!$('#posters').children.length) $('#posters').append(el('p', { className: 'empty', textContent: `Nothing found for "${found.query}".` }));
}
$('#search').onsubmit = e => { e.preventDefault(); discover({ query: e.target.elements.q.value.trim() }); };
for (const b of $('#lists').children) b.onclick = () => { $('#search').elements.q.value = ''; discover({ list: b.dataset.list, query: '' }); };
$('#moreposters').onclick = () => discover({ more: true });

async function openTitle(i) {
  const d = $('#title'), box = d.querySelector('.titlebox'), problem = d.querySelector('.problem'), ask = $('#titlerequest');
  const key = i.kind + i.id; d.dataset.key = key;
  const draw = (x, more = []) => box.replaceChildren(art(x), el('div', {}, el('h2', { textContent: x.title }), ...more, el('p', { textContent: x.overview || 'No description.' })));
  draw(i); problem.textContent = ''; ask.hidden = true; d.showModal();
  let r;
  try { r = await invoke('media_details', { kind: i.kind, id: i.id }); } catch (e) { if (d.dataset.key === key) problem.textContent = e; return; }
  if (d.dataset.key !== key) return;
  const x = r.item, facts = [x.kind === 'tv' ? 'Show' : 'Film', x.year, r.runtime && `${r.runtime} min`, x.rating && `${x.rating.toFixed(1)} of 10`, r.genres.join(', ')].filter(Boolean).join(' · ');
  draw(x, [el('div', { className: 'muted', textContent: facts }), ...(HERE[x.status] ? [el('p', {}, el('span', { className: 'badge', textContent: HERE[x.status] }))] : [])]);
  const free = s => s.status === 1 || s.status === 7, boxes = [];
  if (x.kind === 'tv') {
    const count = () => { const n = boxes.filter(b => b.checked).length; ask.disabled = !n; ask.textContent = n ? `Request ${n} season${n > 1 ? 's' : ''}` : 'Choose seasons'; };
    box.lastChild.append(el('div', { className: 'seasons' }, ...r.seasons.map(s => {
      // Specials are rarely wanted, so they start unchecked
      const b = el('input', { type: 'checkbox', value: s.number, checked: free(s) && s.number > 0, disabled: !free(s), onchange: count }); if (free(s)) boxes.push(b);
      return el('label', {}, b, el('span', { textContent: s.name || `Season ${s.number}` }), el('span', { textContent: free(s) ? `${s.episodes} episodes` : HERE[s.status] }));
    })));
    ask.hidden = !boxes.length; count();
  } else { ask.hidden = !free(x); ask.disabled = false; ask.textContent = 'Request film'; }
  ask.onclick = async () => {
    ask.disabled = true; problem.textContent = '';
    try {
      await invoke('request_media', { kind: x.kind, id: x.id, seasons: boxes.filter(b => b.checked).map(b => Number(b.value)) });
      const old = document.querySelector(`#posters [data-key="${key}"] .art`);
      if (old && !old.querySelector('.badge')) old.append(el('span', { className: 'badge', textContent: 'Requested' }));
      if (d.dataset.key === key) { ask.hidden = true; box.lastChild.append(el('p', {}, el('span', { className: 'dot good', textContent: 'Requested. Follow it under Requests.' }))); }
    } catch (e) { if (d.dataset.key === key) { problem.textContent = e; ask.disabled = false; } }
  };
}
$('#titleclose').onclick = () => $('#title').close();
$('#title').addEventListener('close', () => { $('#title').dataset.key = ''; });

// ---- requests
function progress(r) {
  if (r.status === 1) return ['warn', 'Waiting for approval'];
  if (r.status === 3) return ['bad', 'Declined'];
  if (r.status === 4) return ['bad', 'Failed'];
  if (r.media_status === 7) return ['', 'Deleted from the library'];
  if (r.media_status === 5) return ['good', 'In your library'];
  if (r.media_status === 4) return ['warn', 'Partly here'];
  return ['', 'Approved, on its way'];
}
async function loadRequests(next = {}) {
  const more = next.more, mine = ++turn;
  wanted = more ? { ...wanted, skip: wanted.skip + 20 } : { ...wanted, ...next, skip: 0 };
  press('#filters', 'filter', wanted.filter);
  const button = $('#morerequests'); button.disabled = true;
  const r = await attempt('requests', () => invoke('requests', { filter: wanted.filter, skip: wanted.skip }));
  if (mine !== turn) return;
  button.disabled = false;
  if (!r) { if (more) wanted.skip -= 20; return; }
  button.hidden = wanted.skip + 20 >= r.total;
  $('#requestcount').textContent = r.total === 1 ? '1 request' : `${r.total} requests`;
  const rows = r.items.map(requestRow);
  if (more) $('#requestlist').append(...rows); else refill($('#requestlist'), ...rows);
}
function requestRow(r) {
  const name = r.item?.title || `Request ${r.id}`, [cls, text] = progress(r), row = el('div', { className: 'row' });
  const act = (label, action, question) => {
    const b = el('button', { textContent: label, onclick: async () => {
      if (question && !await ask(question)) return;
      for (const x of row.children) x.disabled = true;
      await attempt('request', () => invoke('request_action', { id: r.id, action })); loadRequests();
    } });
    b.setAttribute('aria-label', `${label} ${name}`); b.dataset.key = r.id + action; row.append(b);
  };
  if (r.status === 1) { act('Approve', 'approve'); act('Decline', 'decline', `Decline the request for ${name}?`); }
  if (r.status === 4) act('Try again', 'retry');
  act('Delete', 'delete', `Delete the request for ${name}? This removes only the request. Files, and the title in Sonarr or Radarr, stay.`);
  const when = r.created ? new Date(r.created).toLocaleDateString() : '';
  return el('div', { className: 'request' }, art(r.item), el('div', {}, el('b', { textContent: name }), r.item?.year ? ` (${r.item.year})` : '',
    el('small', { textContent: [r.seasons.length && `Season ${r.seasons.join(', ')}`, r.by && `by ${r.by}`, when].filter(Boolean).join(' · ') }), el('span', { className: 'dot ' + cls, textContent: text })), row);
}
for (const b of $('#filters').children) b.onclick = () => loadRequests({ filter: b.dataset.filter });
$('#morerequests').onclick = () => loadRequests({ more: true });
