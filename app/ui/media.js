'use strict';
// Library: find and request films and shows through Seerr, and follow them in Sonarr and Radarr.
const HERE = { 2: 'Waiting for approval', 3: 'On its way', 4: 'Partly here', 5: 'In your library', 6: 'Blocked' };
let tab = 'discover', found = { list: 'trending', query: '', page: 0, pages: 1 }, wanted = { filter: 'all', skip: 0 };
const turn = { discover: 0, requests: 0, downloads: 0, titles: 0 }; // an answer to an older question is dropped

function art(item, extra) {
  const box = el('div', { className: 'art' }, item?.title || '');
  // Sonarr's and Radarr's own copy, read from this computer
  if (item?.cover) box.append(el('img', { src: `cover://localhost/${item.cover}`, alt: '', loading: 'lazy', onerror: e => e.target.remove() }));
  // The size is part of TMDB's address
  if (item?.poster) box.append(el('img', { src: `https://image.tmdb.org/t/p/w342${item.poster}`, alt: '', loading: 'lazy', onerror: e => e.target.remove() }));
  if (extra) box.append(badge(extra));
  return box;
}
// What was asked for is green
const ASKED = ['Requested', HERE[2], HERE[3]];
const badge = text => el('span', { className: 'badge' + (ASKED.includes(text) ? ' asked' : ''), textContent: text });
const press = (box, key, value) => { for (const b of $(box).children) b.setAttribute('aria-pressed', b.dataset[key] === value); };

function openMedia() { if (tab === 'discover') { if (!found.page) discover(); } else if (tab === 'requests') loadRequests(); else if (tab === 'downloads') loadDownloads(); else loadTitles(); }
for (const b of document.querySelectorAll('.tabs button')) b.onclick = () => {
  tab = b.dataset.tab;
  for (const x of document.querySelectorAll('.tabs button')) { x.setAttribute('aria-selected', x === b); $('#tab-' + x.dataset.tab).hidden = x !== b; }
  openMedia();
};

// ---- discover
async function discover(next = {}) {
  const more = next.more, mine = ++turn.discover;
  if (!more) found = { ...found, ...next, page: 0 };
  press('#lists', 'list', found.query ? '' : found.list);
  const button = $('#moreposters'); button.disabled = true;
  if (!more) $('#posters').replaceChildren(el('p', { className: 'empty', textContent: 'Looking…' }));
  const r = await attempt('discover', () => invoke('discover', { list: found.list, query: found.query, page: found.page + 1 }));
  if (mine !== turn.discover) return;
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

async function openTitle(i, extra) {
  const d = $('#title'), box = d.querySelector('.titlebox'), problem = d.querySelector('.problem'), ask = $('#titlerequest');
  const key = i.kind + i.id; d.dataset.key = key;
  const draw = (x, more = []) => box.replaceChildren(art(x), el('div', {}, el('h2', { textContent: x.title }), ...more, el('p', { textContent: x.overview || 'No description.' })));
  draw(i); problem.textContent = ''; ask.hidden = true; $('#titleextra').replaceChildren(...(extra ? [extra] : [])); d.showModal();
  if (!i.id) return; // not known to TMDB, so Seerr has nothing to add
  let r;
  try { r = await invoke('media_details', { kind: i.kind, id: i.id }); } catch (e) { if (d.dataset.key === key) problem.textContent = e; return; }
  if (d.dataset.key !== key) return;
  const x = r.item, facts = [x.kind === 'tv' ? 'Show' : 'Film', x.year, r.runtime && `${r.runtime} min`, x.rating && `${x.rating.toFixed(1)} of 10`, r.genres.join(', ')].filter(Boolean).join(' · ');
  draw(x, [el('div', { className: 'muted', textContent: facts }), // Seerr looks only once a night, so what Sonarr and Radarr say goes first
    ...(HERE[x.status] && !extra ? [el('p', {}, badge(HERE[x.status]))] : [])]);
  if (HERE[x.status] && x.status !== 2 && !extra) box.lastChild.append(followButton(x));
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
  let quality = null;
  ask.onclick = async () => {
    ask.disabled = true; problem.textContent = '';
    try {
      await invoke('request_media', { kind: x.kind, id: x.id, seasons: boxes.filter(b => b.checked).map(b => Number(b.value)), quality: quality?.value() ?? null });
      const old = document.querySelector(`#posters [data-key="${key}"] .art`);
      if (old) { old.querySelector('.badge')?.remove(); old.append(badge('Requested')); }
      if (d.dataset.key === key) { d.close(); openActivity({ app: x.kind === 'tv' ? 'sonarr' : 'radarr', tmdb: x.id, title: x.title }); }
    } catch (e) { if (d.dataset.key === key) { problem.textContent = e; ask.disabled = false; } }
  };
  if (ask.hidden) return;
  quality = await qualityChoice(x);
  if (quality && d.dataset.key === key) box.lastChild.append(quality.box);
}
// The quality profiles of Sonarr and Radarr. Without an answer the request works as before.
const MEANS = { Any: 'whatever is found first', SD: 'DVD quality', 'HD-720p': 'small files', 'HD-1080p': 'Full HD', 'Ultra-HD': '4K, very large files', 'HD - 720p/1080p': 'the best HD that is found' };
async function qualityChoice(x) {
  let q; try { q = await invoke('qualities', { kind: x.kind, id: x.id }); } catch { return null; }
  if (!q.list.length) return null;
  const name = id => q.list.find(p => p[0] === id)?.[1], now = q.current ?? q.standard, note = el('small', { className: 'muted' });
  const s = el('select', {}, el('option', { value: '', textContent: `${q.current == null ? 'Standard' : 'As it is now'}${name(now) ? ` (${name(now)})` : ''}` }), ...q.list.filter(p => p[0] !== now).map(([id, n]) => el('option', { value: id, textContent: MEANS[n] ? `${n}: ${MEANS[n]}` : n })));
  s.onchange = () => { note.textContent = s.value && q.current != null ? `${x.kind === 'tv' ? 'Sonarr' : 'Radarr'} already has this title. The new quality counts for ${x.kind === 'tv' ? 'the whole show, and seasons you have may be downloaded again' : 'the film'}.` : ''; };
  return { box: el('label', { className: 'quality' }, el('span', { textContent: 'Video quality' }), s, note), value: () => s.value ? Number(s.value) : null };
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
  return ['good', 'Requested, on its way'];
}
async function loadRequests(next = {}) {
  const more = next.more, mine = ++turn.requests;
  wanted = more ? { ...wanted, skip: wanted.skip + 20 } : { ...wanted, ...next, skip: 0 };
  press('#filters', 'filter', wanted.filter);
  const button = $('#morerequests'); button.disabled = true;
  const r = await attempt('requests', () => invoke('requests', { filter: wanted.filter, skip: wanted.skip }));
  if (mine !== turn.requests) return;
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
  if (r.item && r.status === 2) row.append(followButton(r.item));
  act('Delete', 'delete', `Delete the request for ${name}? This removes only the request. Files, and the title in Sonarr or Radarr, stay.`);
  const when = r.created ? new Date(r.created).toLocaleDateString() : '';
  return el('div', { className: 'request' }, art(r.item), el('div', {}, el('b', { textContent: name }), r.item?.year ? ` (${r.item.year})` : '',
    el('small', { textContent: [r.seasons.length && `Season ${r.seasons.join(', ')}`, r.by && `by ${r.by}`, when].filter(Boolean).join(' · ') }), el('span', { className: 'dot ' + cls, textContent: text })), row);
}
for (const b of $('#filters').children) b.onclick = () => loadRequests({ filter: b.dataset.filter });
$('#morerequests').onclick = () => loadRequests({ more: true });

// ---- downloads
// Shows what one service said, and tells which one did not answer
async function fromBoth(source, command, args) {
  const r = await attempt(source, () => invoke(command, args));
  if (r) report(source, r.problems.join('\n'));
  return r;
}
const left = t => { const m = /^(?:(\d+)\.)?(\d+):(\d+):/.exec(t); if (!m) return ''; const h = (m[1] || 0) * 24 + Number(m[2]), n = Number(m[3]); return h ? `${h} h ${n} min left` : n ? `${n} min left` : ''; };
async function loadDownloads() {
  const mine = ++turn.downloads, r = await fromBoth('downloads', 'downloads');
  if (mine !== turn.downloads || !r) return;
  const bad = r.items.filter(d => d.level === 'bad').length, n = r.items.length;
  $('#downloadcount').textContent = [n === 1 ? '1 download' : `${n} downloads`, bad && `${bad} with a problem`].filter(Boolean).join(', ');
  const rows = r.items.map(d => [d, downloadRow(d)]);
  const order = ['bad', 'warn', '', 'good'];
  refill($('#downloadlist'), ...(n ? rows.sort(([a], [b]) => order.indexOf(a.level) - order.indexOf(b.level)).map(x => x[1])
    : r.problems.length ? [] : [el('p', { className: 'empty', textContent: 'Nothing is downloading.' })]));
}
function downloadRow(d) {
  // Sonarr and Radarr say "downloading" even when nobody shares the files
  const hours = (Date.now() - new Date(d.added)) / 3600000;
  if (d.state === 'Downloading' && hours > .25 && (!d.size || d.left === d.size)) {
    d.level = 'warn'; d.state = 'Nothing received yet';
    d.why.push(`Waiting for ${hours < 1 ? Math.round(hours * 60) + ' minutes' : Math.round(hours) === 1 ? 'an hour' : Math.round(hours) + ' hours'}. Perhaps nobody is sharing this release. Try another one.`);
  }
  const row = el('div', { className: 'row' }), name = d.part ? `${d.title}, ${d.part}` : d.title;
  const act = (label, action, question) => {
    const b = el('button', { textContent: label, onclick: async () => {
      if (!await ask(question)) return;
      for (const x of row.children) x.disabled = true;
      const behind = await attempt('download', () => invoke('download_action', { service: d.app, id: d.id, action }));
      $('#downloadnote').textContent = behind ? `Done for ${name}. The download app could not delete its own part, so that stays there and at the debrid service. It does no harm.` : '';
      loadDownloads();
    } });
    b.setAttribute('aria-label', `${label}: ${name}`); b.dataset.key = d.app + d.id + action; row.append(b);
  };
  if (d.media) row.append(followButton({ app: d.app, id: d.media, title: d.title }));
  act('Try another', 'replace', `Delete this download of ${name}, never use this release again, and look for another one?`);
  act('Remove', 'remove', `Stop and delete this download of ${name}? What is already in your library stays. The title stays wanted, so it can be found again later.`);
  const done = d.size && d.left != null ? 1 - d.left / d.size : null, text = el('div', {}, el('b', { textContent: d.title }), el('small', { textContent: [d.part, d.release !== d.title && d.release].filter(Boolean).join(' · ') }));
  if (done != null) { const bar = el('i'); bar.style.width = done * 100 + '%'; text.append(el('div', { className: 'meter' }, bar)); }
  text.append(el('span', { className: 'dot ' + d.level, textContent: [d.state, done != null && `${Math.floor(done * 100)}% of ${size(d.size)}`, left(d.time_left)].filter(Boolean).join(' · ') }),
    ...d.why.map(w => el('small', { className: 'why', textContent: w })));
  return el('div', { className: 'request' }, art({ title: d.title, cover: d.media && `${d.app}/${d.media}` }), text, row);
}
setInterval(() => { if (view === 'media' && tab === 'downloads' && !document.hidden && !document.querySelector('dialog[open]')) loadDownloads(); }, 10000);

// ---- my library
const OWN = { partly: 'Partly here', missing: 'Missing', waiting: 'Not out yet', ignored: 'Not looked for' };
let owned = [], ownState = 'all';
async function loadTitles() {
  press('#states', 'state', ownState);
  const calendar = ownState === 'coming', mine = ++turn.titles;
  $('#owned').hidden = calendar; $('#cominglist').hidden = !calendar; $('#titlecount').textContent = 'Looking…';
  let r;
  if (calendar) {
    const day = n => { const d = new Date(); d.setDate(d.getDate() + n); return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map(x => String(x).padStart(2, '0')).join('-'); };
    r = await fromBoth('titles', 'coming', { from: day(0), to: day(90) });
  } else r = await fromBoth('titles', 'titles');
  if (mine !== turn.titles) return;
  if (!r) { $('#titlecount').textContent = ''; return; }
  if (calendar) coming = r.items; else owned = r.items;
  drawTitles();
}
let coming = [];
function drawTitles() {
  const words = $('#titlefilter').value.trim().toLowerCase(), kind = $('#titlekind').value;
  const fits = t => (!kind || t.app === kind) && t.title.toLowerCase().includes(words);
  if (ownState === 'coming') {
    // A film has only a day, so it must not move with the time zone
    const at = c => new Date(c.when.length === 10 ? c.when + 'T00:00' : c.when), list = coming.filter(fits).sort((a, b) => at(a) - at(b));
    $('#titlecount').textContent = list.length ? 'The next 90 days, for what you asked for and do not have yet.' : 'Nothing comes out in the next 90 days.';
    return $('#cominglist').replaceChildren(...list.map(c => el('div', { className: 'request' }, art({ title: c.title, cover: `${c.app}/${c.media}` }),
      el('div', {}, el('b', { textContent: c.title }), el('small', { textContent: c.about })), el('span', { textContent: at(c).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' }) }))));
  }
  const list = owned.filter(t => fits(t) && (ownState === 'all' || t.state === ownState || (ownState === 'missing' && t.state === 'partly'))).sort((a, b) => a.sort.localeCompare(b.sort));
  const bytes = list.reduce((n, t) => n + t.size, 0), films = list.filter(t => t.app === 'radarr').length, shows = list.length - films, count = (n, one) => n && `${n} ${one}${n > 1 ? 's' : ''}`;
  $('#titlecount').textContent = list.length ? [count(films, 'film'), count(shows, 'show'), bytes > 0 && size(bytes)].filter(Boolean).join(', ') : 'Nothing here.';
  refill($('#owned'), ...list.map(t => {
    const show = t.app === 'sonarr', item = { kind: show ? 'tv' : 'movie', id: t.tmdb, title: t.title, year: t.year || '', cover: `${t.app}/${t.id}` };
    const b = el('button', { className: 'poster', title: t.title, onclick: () => openTitle(item, ownedPart(t)) }, art(item, OWN[t.state]), el('b', { textContent: t.title }),
      el('small', { textContent: [show ? `${t.have} of ${t.want} episodes` : 'Film', t.year].filter(Boolean).join(', ') }));
    b.dataset.key = item.cover; return b;
  }));
}
// What Sonarr or Radarr know, under the description
function ownedPart(t) {
  const lost = t.want - t.have, box = el('p', { className: 'row' }, [OWN[t.state] || 'In your library', t.app === 'sonarr' && `${t.have} of ${t.want} episodes`, t.size > 0 && size(t.size)].filter(Boolean).join(' · ') + ' ');
  if (t.state === 'missing' || t.state === 'partly') {
    const said = el('span', { className: 'muted' });
    const b = el('button', { textContent: t.app === 'sonarr' ? `Search for ${lost} missing episode${lost > 1 ? 's' : ''}` : 'Search again', onclick: async () => {
      b.disabled = true; said.textContent = '';
      try { await invoke('search_missing', { service: t.app, id: t.id }); said.textContent = ' Searching.'; $('#title').close(); openActivity(t); } catch (e) { said.textContent = ' ' + e; b.disabled = false; }
    } });
    box.append(b, said);
  }
  box.append(followButton(t));
  return box;
}
$('#titlefilter').oninput = drawTitles; $('#titlekind').onchange = drawTitles;
for (const b of $('#states').children) b.onclick = () => { ownState = b.dataset.state; loadTitles(); };
