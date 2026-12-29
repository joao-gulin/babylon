'use strict';
// Channels: the settings files in channels/, and a form to change them. The work is done by scripts/channel.py.
let library = null; // shows, genres and encoding profiles from Tunarr
let reading = null;
const loadLibrary = () => reading ||= attempt('library', () => invoke('library')).then(l => { library = l || library; reading = null; });
const channelTask = what => catalog.tasks.find(t => t.id === 'channel-' + what);

const onAir = s => library?.on_air.find(c => c.id === s.tunarr_id) || library?.on_air.find(c => c.number === s.number && c.name === s.name);
async function adoptChannel(c) {
  if (!await runTask(channelTask('adopt'), { number: String(c.number) })) return;
  const made = (await invoke('channels')).find(x => x.settings?.tunarr_id === c.id); if (!made) return;
  // Stay on the output when it has something to say
  if (!runs.get('channel-adopt').lines.some(l => l.startsWith('Note:'))) { $('#output').close(); editChannel(made.id, made.settings); }
}

async function loadChannels() {
  const list = await attempt('channels', () => invoke('channels')); if (!list) return;
  drawChannels(list);
  await loadLibrary();
  if (view === 'channels') drawChannels(list);
}
function drawChannels(list) {
  const cards = list.map(({ id, settings: s }) => {
    if (!s) return el('div', { className: 'card' }, el('h3', { textContent: id }), el('span', { className: 'dot bad', textContent: `channels/${id}.json is not valid JSON` }));
    // An adopted channel is known by its id, so a new name or number does not lose it
    const mine = onAir(s), there = library?.on_air.find(c => c.number === s.number), on = !!mine, taken = there && there !== mine;
    const changed = mine && (mine.number !== s.number || mine.name !== s.name);
    const what = s.kind === 'movies' ? 'Films' : (s.groups || []).flatMap(g => g.shows || []).join(', ') || 'No shows yet';
    const run = (key, text) => { const b = el('button', { textContent: text, title: channelTask(key).about, onclick: () => runTask(channelTask(key), { name: id }) }); b.dataset.key = id + key; return b; };
    const edit = el('button', { textContent: 'Edit', onclick: () => editChannel(id, s) }); edit.dataset.key = id + 'edit';
    return el('div', { className: 'card' }, el('h3', { textContent: `${s.number}  ${s.name}` }), el('p', { textContent: what.length > 140 ? what.slice(0, 139) + '…' : what }),
      el('span', { className: 'dot ' + (taken ? 'bad' : changed ? 'warn' : on ? 'good' : ''), textContent: !library ? 'Checking' : taken ? `Number ${s.number} is used by ${there.name}` : changed ? `On air as ${mine.number} ${mine.name}. Apply look to change it` : on ? 'On air' : 'Not built yet' }),
      el('div', { className: 'row' }, edit, run('preview', 'Preview'), run('cards', 'Draw cards'), run('build', on ? 'Rebuild' : 'Build'), ...(on ? [run('look', 'Apply look'), run('clips', 'New clips'), ...(s.tunarr_id ? [run('restore', 'Put back')] : []), run('remove', 'Take off air')] : [])));
  });
  // Channels in Tunarr without a settings file, for example from before Babylon
  const known = new Set(list.map(({ settings: s }) => s && onAir(s)));
  cards.push(...(library?.on_air || []).filter(c => !known.has(c)).sort((a, b) => a.number - b.number).map(c => {
    const adopt = el('button', { textContent: 'Edit in Babylon', onclick: () => adoptChannel(c) }); adopt.dataset.key = c.id + 'adopt';
    return el('div', { className: 'card' }, el('h3', { textContent: `${c.number}  ${c.name}` }), el('p', { textContent: 'Made outside Babylon. Editing it writes a settings file from what Tunarr has now. The channel itself changes only when you apply or rebuild.' }),
      el('span', { className: 'dot good', textContent: 'On air' }), el('div', { className: 'row' }, adopt));
  }));
  refill($('#channellist'), ...(cards.length ? cards : [el('p', { className: 'empty', textContent: 'No channels yet. Create the first one below.' })]));
}
$('#newchannel').onsubmit = async e => {
  e.preventDefault(); const f = e.target, name = f.elements.name.value, kind = f.elements.kind.value;
  if (!await runTask(channelTask('new'), { name, kind })) return;
  $('#output').close(); f.reset();
  const made = (await invoke('channels')).find(c => c.id === name);
  if (made?.settings) { if (kind === 'shows') made.settings.groups = [{ name: 'Shows', share: 100, shows: [] }]; editChannel(name, made.settings); }
};

// ---- the form
const field = (label, input) => el('label', {}, label, input);
const lines = text => text.split('\n').map(x => x.trim()).filter(Boolean);
const asLines = v => (Array.isArray(v) ? v : v ? [v] : []).join('\n');
function ruleText(r) {
  const t = [], say = (key, before) => { if (r[key]?.length) t.push(before + r[key].join(', ')); };
  if (r.new_releases != null) t.push(`new this year, and last year's until there are ${r.new_releases} new ones`);
  say('genres', 'one of '); say('all_genres', 'all of '); say('without_genres', 'not '); say('languages', 'made in '); say('without_languages', 'not made in '); say('audio', 'with sound in ');
  if (r.years) t.push(`${r.years[0]} to ${r.years[1]}`);
  if (r.votes) t.push(`at least ${r.votes} votes`);
  return `${r.order}. ` + (t.join('; ') || 'everything that is left');
}
async function editChannel(id, old) {
  if (!library) await loadLibrary(); // without it the form still works, but suggests no names
  const s = structuredClone(old), box = $('#editor .fields'), get = {};
  const text = (key, label, value, more = {}) => { const i = el('input', { value: value ?? '', ...more }); get[key] = () => i.value.trim(); return field(label, i); };
  const number = (key, label, value, min, max, step = 1) => { const i = el('input', { type: 'number', value, min, max, step, required: true }); get[key] = () => Number(i.value); return field(label, i); };
  const area = (key, label, value, placeholder = '') => { const i = el('textarea', { value: asLines(value), rows: Array.isArray(value) && value.length > 4 ? 10 : 2, placeholder }); get[key] = () => lines(i.value); return field(label, i); };
  const two = (...x) => el('div', { className: 'two' }, ...x), head = t => el('h3', { textContent: t });
  const b = { per_program: 2, minutes: 2.5, only_over_minutes: 15, ...s.breaks }, mix = { ads: 60, promos: 20, bumps: 20, ...s.mix }, clips = s.clips || {}, look = s.cards || {}, colors = look.colors || ['#12305c', '#0b1220'];
  const parts = [two(text('name', 'Name', s.name, { required: true }), number('number', 'Channel number', s.number, 1, 9999))];

  if (s.kind === 'movies') {
    const m = s.movies || {}, chosen = new Set(m.genres || []), without = new Set(m.without_genres || []);
    const genres = (title, set) => field(title, el('div', { className: 'chips' }, ...[...new Set([...(library?.genres || []), ...set])].sort().map(g => { const i = el('input', { type: 'checkbox', checked: set.has(g), onchange: () => { i.checked ? set.add(g) : set.delete(g); } }); return el('label', {}, i, g); })));
    const only = el('input', { type: 'checkbox', checked: !!m.only_listed });
    const rules = m.rules?.length ? m.rules : null; // made in the file or by an AI assistant; genres and years are in the rules then
    parts.push(head('Films'), ...(rules ? [el('p', { className: 'muted', textContent: 'This channel shares the films with your other channels: each film goes to the first rule that fits. "Always include" keeps a film here. Change the rules in the file.' }), el('ul', {}, ...rules.map(r => el('li', { textContent: ruleText(r) })))]
      : [el('label', { className: 'check' }, only, 'Only the films listed under "Always include"'), genres('Genres (none chosen means all)', chosen), genres('Leave out these genres', without)]),
      number('repeat', 'Hours before a film comes back, 0 for any time', s.repeat_after_hours ?? 0, 0, 336),
      ...(rules ? [] : [two(number('from', 'From year', m.years?.[0] ?? 1900, 0, 9999), number('to', 'To year', m.years?.[1] ?? 2100, 0, 9999))]),
      two(area('include', 'Always include, one title per line, with (year) if you like', m.include), area('exclude', 'Never include, one title per line', m.exclude)));
    get.content = () => ({ repeat_after_hours: get.repeat(), movies: { ...m, ...(rules ? {} : { only_listed: only.checked, genres: [...chosen], without_genres: [...without], years: [get.from(), get.to()] }), include: get.include(), exclude: get.exclude() } });
  } else {
    const groups = structuredClone(s.groups || []), holder = el('div');
    const names = el('datalist', { id: 'shownames' }, ...(library?.shows || []).map(n => el('option', { value: n })));
    const draw = () => holder.replaceChildren(...groups.map((g, i) => {
      const name = el('input', { value: g.name || '', oninput: () => { g.name = name.value; } }), share = el('input', { type: 'number', min: 1, max: 1000, value: g.share ?? 100, required: true, oninput: () => { g.share = Number(share.value); } });
      const add = el('input', { placeholder: 'Type a show and press Enter' }); add.setAttribute('list', 'shownames');
      const put = () => { const v = add.value.trim(); if (!v) return false; if (!g.shows.includes(v)) g.shows.push(v); draw(); holder.children[i].querySelector('[list]').focus(); return true; };
      g.shows ||= [];
      add.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); put(); } };
      add.onchange = () => { if (!library || library.shows.includes(add.value.trim())) put(); };
      return el('div', { className: 'group' }, two(field('Group', name), field('Share of the airtime', share)), field('Add a show', add),
        el('div', { className: 'chips' }, ...g.shows.map(x => el('button', { type: 'button', textContent: x + ' ✕', title: 'Remove', onclick: () => { g.shows = g.shows.filter(y => y !== x); draw(); } }))),
        el('div', {}, el('button', { type: 'button', textContent: 'Remove group', onclick: () => { groups.splice(i, 1); draw(); } })));
    }));
    draw();
    const order = el('select', {}, el('option', { value: 'shuffle', textContent: 'Random episodes' }), el('option', { value: 'next', textContent: 'In order' })); order.value = s.order || 'shuffle';
    parts.push(head('Shows'), names, holder, el('button', { type: 'button', textContent: 'Add group', onclick: () => { groups.push({ name: '', share: 50, shows: [] }); draw(); } }), field('Episode order', order));
    get.content = () => ({ groups, order: order.value });
  }

  const encoding = el('select', {}, el('option', { value: '', textContent: 'Default' }), ...[...new Set([...(library?.encodings || []), s.encoding].filter(Boolean))].map(n => el('option', { textContent: n, value: n }))); encoding.value = s.encoding || '';
  const color = i => { const x = el('input', { type: 'color', value: colors[i] }); get['color' + i] = () => x.value; return field(i ? 'Second colour' : 'First colour', x); };
  const place = '/srv/media/channels/' + id;
  parts.push(head('Breaks'), two(number('start', 'Start programmes every … minutes', s.start_every_minutes ?? 30, 1, 240), number('per', 'Breaks inside a programme', b.per_program, 0, 10), number('minutes', 'Minutes per break', b.minutes, 0, 30, 'any'), number('over', 'Only in programmes over … minutes', b.only_over_minutes, 0, 600, 'any')),
    head('What fills the breaks'), two(number('ads', 'Ads', mix.ads, 0, 1000), number('promos', 'Promos', mix.promos, 0, 1000), number('bumps', 'Bumps', mix.bumps, 0, 1000)),
    two(area('adsdir', 'Folders with ads', clips.ads, place + '/ads'), area('promosdir', 'Folders with promos', clips.promos, place + '/promos'), area('bumpsdir', 'Folders with bumps', clips.bumps, place + '/bumps')),
    head('Cards'), two(text('out', 'When a break starts', look.break_out ?? 'Back in a moment'), text('in', 'When it ends', look.break_in ?? "We're back"), text('tonight', "Above tonight's programmes", look.tonight ?? 'Tonight')),
    two(color(0), color(1), text('background', 'Background picture or video (optional)', look.background), text('music', 'Music (optional)', look.music)),
    head('Look and sound'), two(text('logo', 'Logo, a png file (optional)', s.logo, s.tunarr_id ? { placeholder: 'keeps the one it has' } : {}), field('Encoding', encoding), text('audio', 'Audio languages, first choice first', (s.audio || []).join(' '), { placeholder: 'eng jpn' }), text('subtitles', 'Subtitle languages', (s.subtitles || []).join(' '), { placeholder: 'none' })));
  box.replaceChildren(...parts); box.scrollTop = 0;
  $('#editor h2').textContent = `channels/${id}.json`; $('#editor .problem').textContent = '';

  $('#editor form').onsubmit = async e => {
    e.preventDefault();
    const words = v => v.split(/[\s,]+/).filter(Boolean), out = { ...s, name: get.name(), number: get.number(), ...get.content(), start_every_minutes: get.start(),
      breaks: { ...s.breaks, per_program: get.per(), minutes: get.minutes(), only_over_minutes: get.over() }, mix: { ads: get.ads(), promos: get.promos(), bumps: get.bumps() },
      cards: { ...look, break_out: get.out(), break_in: get.in(), tonight: get.tonight(), colors: [get.color0(), get.color1()] } };
    // Empty fields go back to the default, so they are left out of the file
    const put = (o, key, v) => { if (v == null || v.length === 0) delete o[key]; else o[key] = v; };
    put(out.cards, 'background', get.background()); put(out.cards, 'music', get.music());
    put(out, 'logo', get.logo()); put(out, 'encoding', encoding.value); put(out, 'audio', words(get.audio())); put(out, 'subtitles', words(get.subtitles()));
    out.clips = { ...clips }; for (const k of ['ads', 'promos', 'bumps']) put(out.clips, k, get[k + 'dir']());
    if (!Object.keys(out.clips).length) delete out.clips;
    if (out.groups && !out.groups.some(g => g.shows.length)) { $('#editor .problem').textContent = 'Add at least one show.'; return; }
    try { await invoke('save_channel', { id, settings: out }); $('#editor').close(); loadChannels(); } catch (x) { $('#editor .problem').textContent = x; }
  };
  $('#editor').showModal();
}
$('#editcancel').onclick = () => $('#editor').close();
