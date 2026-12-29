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
      el('div', { className: 'row' }, edit, run('preview', 'Preview'), on && s.kind === 'movies' ? run('continue', 'Plan ahead') : run('build', on ? 'Rebuild' : 'Build'),
        menu(s.name, ...(on && s.kind === 'movies' ? [run('build', 'Rebuild')] : []), run('cards', 'Draw cards'), ...(on ? [run('look', 'Apply look'), run('clips', 'New clips'), ...(s.tunarr_id ? [run('restore', 'Put back')] : []), run('remove', 'Take off air')] : []))));
  });
  // Channels in Tunarr without a settings file, for example from before Babylon
  const known = new Set(list.map(({ settings: s }) => s && onAir(s)));
  cards.push(...(library?.on_air || []).filter(c => !known.has(c)).sort((a, b) => a.number - b.number).map(c => {
    const adopt = el('button', { textContent: 'Edit in Babylon', onclick: () => adoptChannel(c) }); adopt.dataset.key = c.id + 'adopt';
    return el('div', { className: 'card' }, el('h3', { textContent: `${c.number}  ${c.name}` }), el('p', { textContent: 'Made outside Babylon. Editing it writes a settings file from what Tunarr has now. The channel itself changes only when you apply or rebuild.' }),
      el('span', { className: 'dot good', textContent: 'On air' }), el('div', { className: 'row' }, adopt));
  }));
  refill($('#channellist'), ...(cards.length ? cards : [el('p', { className: 'empty', textContent: 'No channels yet. A channel plays your films or shows all day, like television. ' }, el('p', {}, el('button', { className: 'primary', textContent: 'New channel', onclick: () => openNewChannel() })))]));
}
$('#newchannel').onsubmit = async e => {
  e.preventDefault(); const f = e.target, title = f.elements.name.value.trim(), kind = f.elements.kind.value, problem = f.querySelector('.problem');
  // The file gets a simple name, with a number when that is taken or nothing is left of it; the channel keeps the one that was typed
  const plain = title.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, ''), have = await invoke('channels').catch(() => []);
  let name = plain || 'channel-1'; for (let n = 2; have.some(c => c.id === name); n++) name = `${plain || 'channel'}-${n}`;
  if (have.some(c => c.settings?.name === title)) { problem.textContent = 'You already have a channel with this name.'; return; }
  $('#newdialog').close(); if (!await runTask(channelTask('new'), { name, kind })) return;
  $('#output').close(); f.reset();
  const made = (await invoke('channels')).find(c => c.id === name);
  if (made?.settings) { made.settings.name = title; await attempt('channels', () => invoke('save_channel', { id: name, settings: made.settings })); if (kind === 'shows') made.settings.groups = [{ name: 'Shows', share: 100, shows: [] }]; editChannel(name, made.settings); }
};

function openNewChannel() { const d = $('#newdialog'); d.querySelector('.problem').textContent = ''; d.showModal(); d.querySelector('input').focus(); }
$('#channelopen').onclick = openNewChannel; $('#newcancel').onclick = () => $('#newdialog').close();

// ---- the form
// Settings that already have a good value, folded until they are needed
const folded = (title, about, ...kids) => el('details', { className: 'folded' }, el('summary', {}, el('b', { textContent: title }), el('small', { textContent: about })), ...kids);
// A mistake in a folded part must be seen, or Save seems to do nothing
$('#editor').addEventListener('invalid', e => { const d = e.target.closest('details'); if (d) d.open = true; }, true);
const field = (label, input) => el('label', {}, label, input);
const lines = text => text.split('\n').map(x => x.trim()).filter(Boolean);
const asLines = v => (Array.isArray(v) ? v : v ? [v] : []).join('\n');
async function editChannel(id, old) {
  if (!library) await loadLibrary(); // without it the form still works, but suggests no names
  const s = structuredClone(old), box = $('#editor .fields'), get = {};
  const text = (key, label, value, more = {}) => { const i = el('input', { value: value ?? '', ...more }); get[key] = () => i.value.trim(); return field(label, i); };
  const number = (key, label, value, min, max, step = 1) => { const i = el('input', { type: 'number', value, min, max, step, required: true }); get[key] = () => Number(i.value); return field(label, i); };
  const area = (key, label, value, placeholder = '') => { const i = el('textarea', { value: asLines(value), rows: Array.isArray(value) && value.length > 4 ? 10 : 2, placeholder }); get[key] = () => lines(i.value); return field(label, i); };
  const two = (...x) => el('div', { className: 'two' }, ...x), head = t => el('h3', { textContent: t });
  const b = { per_program: 2, minutes: 2.5, only_over_minutes: 15, ...s.breaks }, mix = { ads: 60, promos: 20, bumps: 20, ...s.mix }, clips = s.clips || {}, look = s.cards || {}, colors = look.colors || ['#12305c', '#0b1220'];
  const parts = [two(text('name', 'Name', s.name, { required: true }), number('number', 'Channel number', s.number, 1, 9999))];

  box.oninput = box.onchange = null;
  if (s.kind === 'movies') {
    const m = s.movies || {}, chosen = new Set(m.genres || []), without = new Set(m.without_genres || []);
    const genres = (title, set) => field(title, el('div', { className: 'chips' }, ...[...new Set([...(library?.genres || []), ...set])].sort().map(g => { const i = el('input', { type: 'checkbox', checked: set.has(g), onchange: () => { i.checked ? set.add(g) : set.delete(g); } }); return el('label', {}, i, g); })));
    const only = el('input', { type: 'checkbox', checked: !!m.only_listed });
    const rules = structuredClone(m.rules || []), items = structuredClone(s.programme || []), shared = rules.length > 0;
    const feasts = el('input', { type: 'checkbox', checked: !!s.holidays });
    const [preview, again] = filmPreview(id, () => collect());
    // Rules start from the simple choices, so nothing is lost
    const share = el('button', { type: 'button', textContent: 'Share films with your other channels by rules', onclick: () => {
      const now = collect(), { genres: g, without_genres: w, years: y, only_listed, ...kept } = now.movies;
      editChannel(id, { ...now, movies: { ...kept, rules: [{ order: 1, ...(g?.length ? { genres: g } : {}), ...(w?.length ? { without_genres: w } : {}), ...(y && (y[0] > 1900 || y[1] < 2100) ? { years: y } : {}) }] } });
    } });
    parts.push(el('datalist', { id: 'genrenames' }, ...(library?.genres || []).map(n => el('option', { value: n }))), el('datalist', { id: 'languagenames' }, ...LANGUAGE_NAMES.map(n => el('option', { value: n }))), head('Films'),
      ...(shared ? [el('p', { className: 'muted', textContent: 'Every film is on one channel only: the one that always includes it, or else the one with the first rule that fits. Changing a rule can move films to and from your other channels, so build those too.' }), ruleEditor(rules, again)]
        : [el('label', { className: 'check' }, only, 'Only the films listed under "Always include"'), genres('Genres (none chosen means all)', chosen), genres('Leave out these genres', without),
          two(number('from', 'From year', m.years?.[0] ?? 1900, 0, 9999), number('to', 'To year', m.years?.[1] ?? 2100, 0, 9999)), share]),
      two(area('include', 'Always include, one title per line, with (year) if you like', m.include), area('exclude', 'Never include, one title per line', m.exclude)),
      number('repeat', 'Hours before a film comes back, 0 for any time', s.repeat_after_hours ?? 0, 0, 336),
      head('Programme'), el('p', { className: 'muted', textContent: 'What is on when: cartoons in the morning, a big film at nine, Christmas films in December, a marathon. The first one in the list that fits the moment goes first; the rest of the time any film can come.' }), el('label', { className: 'check' }, feasts, 'Follow the holidays: Christmas, Halloween, Easter and others, when there are films for them'), programmeEditor(items, again),
      head('What this gives'), preview);
    box.oninput = again; box.onchange = again;
    get.content = () => { const { rules: _, ...rest } = m;
      return { repeat_after_hours: get.repeat(), programme: items, holidays: feasts.checked, movies: { ...rest, ...(shared ? (rules.length ? { rules } : {}) : { only_listed: only.checked, genres: [...chosen], without_genres: [...without], years: [get.from(), get.to()] }), include: get.include(), exclude: get.exclude() } }; };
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
    parts.push(head('Shows'), names, holder, el('button', { type: 'button', textContent: 'Add group', onclick: () => { groups.push({ name: '', share: 50, shows: [] }); draw(); } }), two(field('Episode order', order), number('repeat', 'Hours before a random episode comes back, 0 for any time', s.repeat_after_hours ?? 0, 0, 336)));
    get.content = () => ({ groups, order: order.value, repeat_after_hours: get.repeat() });
  }

  const encoding = el('select', {}, el('option', { value: '', textContent: 'Default' }), ...[...new Set([...(library?.encodings || []), s.encoding].filter(Boolean))].map(n => el('option', { textContent: n, value: n }))); encoding.value = s.encoding || '';
  const color = i => { const x = el('input', { type: 'color', value: colors[i] }); get['color' + i] = () => x.value; return field(i ? 'Second colour' : 'First colour', x); };
  const place = '/srv/media/channels/' + id;
  parts.push(folded('Breaks and ads', 'When programmes stop, for how long, and what fills it', two(number('start', 'Start programmes every … minutes', s.start_every_minutes ?? 30, 1, 240), number('per', 'Breaks inside a programme', b.per_program, 0, 10), number('minutes', 'Minutes per break', b.minutes, 0, 30, 'any'), number('over', 'Only in programmes over … minutes', b.only_over_minutes, 0, 600, 'any')),
    head('What fills the breaks: how often each kind comes'), two(number('ads', 'Ads', mix.ads, 0, 1000), number('promos', 'Promos', mix.promos, 0, 1000), number('bumps', 'Bumps', mix.bumps, 0, 1000)),
    two(area('adsdir', 'Folders with ads', clips.ads, place + '/ads'), area('promosdir', 'Folders with promos', clips.promos, place + '/promos'), area('bumpsdir', 'Folders with bumps', clips.bumps, place + '/bumps'))),
    folded('Cards between programmes', 'Texts, colours, picture and music', two(text('out', 'When a break starts', look.break_out ?? 'Back in a moment'), text('in', 'When it ends', look.break_in ?? "We're back"), text('tonight', "Above tonight's programmes", look.tonight ?? 'Tonight')),
    two(color(0), color(1), text('background', 'Background picture or video (optional)', look.background), text('music', 'Music (optional)', look.music))),
    folded('Logo, sound and subtitles', 'Also the languages, and which graphics chip encodes it', two(text('logo', 'Logo, a png file (optional)', s.logo, s.tunarr_id ? { placeholder: 'keeps the one it has' } : {}), field('Encoding', encoding), text('audio', 'Audio languages, first choice first', (s.audio || []).join(' '), { placeholder: 'eng jpn' }), text('subtitles', 'Subtitle languages', (s.subtitles || []).join(' '), { placeholder: 'none' }))));
  box.replaceChildren(...parts); box.scrollTop = 0;
  $('#editor h2').textContent = `Edit ${s.name}`; $('#editor h2').title = `Saved in channels/${id}.json`; $('#editor .problem').textContent = '';

  function collect() {
    const words = v => v.split(/[\s,]+/).filter(Boolean), out = { ...s, name: get.name(), number: get.number(), ...get.content(), start_every_minutes: get.start(),
      breaks: { ...s.breaks, per_program: get.per(), minutes: get.minutes(), only_over_minutes: get.over() }, mix: { ads: get.ads(), promos: get.promos(), bumps: get.bumps() },
      cards: { ...look, break_out: get.out(), break_in: get.in(), tonight: get.tonight(), colors: [get.color0(), get.color1()] } };
    // Empty fields go back to the default, so they are left out of the file
    const put = (o, key, v) => { if (v == null || v.length === 0) delete o[key]; else o[key] = v; };
    put(out.cards, 'background', get.background()); put(out.cards, 'music', get.music());
    put(out, 'logo', get.logo()); put(out, 'encoding', encoding.value); put(out, 'audio', words(get.audio())); put(out, 'subtitles', words(get.subtitles()));
    out.clips = { ...clips }; for (const k of ['ads', 'promos', 'bumps']) put(out.clips, k, get[k + 'dir']());
    if (!Object.keys(out.clips).length) delete out.clips;
    if (!out.programme?.length) delete out.programme;
    if (!out.holidays) delete out.holidays;
    return out;
  }
  $('#editor form').onsubmit = async e => {
    e.preventDefault(); const out = collect();
    if (out.groups && !out.groups.some(g => g.shows.length)) { $('#editor .problem').textContent = 'Add at least one show.'; return; }
    try { await invoke('save_channel', { id, settings: out }); $('#editor').close(); loadChannels(); } catch (x) { $('#editor .problem').textContent = x; }
  };
  if (!$('#editor').open) $('#editor').showModal();
}
$('#editcancel').onclick = () => $('#editor').close();
