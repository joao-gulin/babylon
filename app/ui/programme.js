'use strict';
// Parts of the channel form: the rules that share films between channels, and the programme that says when they are on.
const LISTS = [['genres', 'Has one of these genres', 'genrenames'], ['all_genres', 'Has all of these genres', 'genrenames'], ['without_genres', 'Has none of these genres', 'genrenames'],
  ['languages', 'Made in one of these languages', 'languagenames'], ['without_languages', 'Not made in these languages', 'languagenames'], ['audio', 'With sound in one of these (three letters, like por)', ''], ['keywords', 'With one of these keywords, like christmas', '']];
const LANGUAGE_NAMES = 'Arabic Chinese Czech Danish Dutch English Finnish French German Greek Hebrew Hindi Hungarian Italian Japanese Korean Norwegian Polish Portuguese Russian Spanish Swedish Thai Turkish Ukrainian'.split(' ');
const WEEKDAYS = [['mon', 'Mon'], ['tue', 'Tue'], ['wed', 'Wed'], ['thu', 'Thu'], ['fri', 'Fri'], ['sat', 'Sat'], ['sun', 'Sun']];

function wordsText(r) {
  const t = [], say = (key, before) => { if (r[key]?.length) t.push(before + r[key].join(', ')); };
  if (r.new_releases != null) t.push(`new this year, and last year's until there are ${r.new_releases} new ones`);
  say('genres', 'one of '); say('all_genres', 'all of '); say('without_genres', 'not '); say('languages', 'made in '); say('without_languages', 'not made in '); say('audio', 'with sound in '); say('keywords', 'about ');
  if (r.years) t.push(`${r.years[0]} to ${r.years[1]}`);
  if (r.votes) t.push(`at least ${r.votes} votes`);
  return t.join('; ');
}
const ruleText = r => `${r.order}. ` + (wordsText(r) || 'everything that is left');
function programmeTime(x) {
  const t = [];
  if (x.dates) t.push(`${x.dates[0]} to ${x.dates[1]}`);
  if (x.days) t.push(x.days.map(d => WEEKDAYS.find(y => y[0] === d)?.[1] || d).join(', '));
  if (x.from) t.push(`${x.from} to ${x.to}`);
  return t.join(', ') || 'always';
}
const itemText = x => `${x.name || 'New'}: ${programmeTime(x)}. ` + [x.titles?.length ? (x.in_order ? 'Marathon: ' : '') + x.titles.join(', ') : '', wordsText(x)].filter(Boolean).join('; ') + (x.only ? '. At no other time' : '');

// Words as buttons that go away when pressed, and a field that adds one
function picker(o, key, label, source, changed) {
  const box = el('div', { className: 'chips' }), add = el('input', { placeholder: 'Type and press Enter' }); if (source) add.setAttribute('list', source);
  const draw = () => box.replaceChildren(...(o[key] || []).map(w => el('button', { type: 'button', textContent: w + ' ✕', title: 'Remove', onclick: () => { o[key] = o[key].filter(x => x !== w); if (!o[key].length) delete o[key]; draw(); changed(); } })));
  const put = () => { const v = add.value.trim(); if (!v) return; o[key] = [...new Set([...(o[key] || []), v])]; add.value = ''; draw(); changed(); };
  add.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); put(); } }; add.onchange = put; draw();
  return el('div', { className: 'pick' }, field(label, add), box);
}
function numberField(o, key, label, changed, props = {}) {
  const i = el('input', { type: 'number', min: 0, value: o[key] ?? '', ...props, oninput: () => { if (i.value === '') delete o[key]; else o[key] = Number(i.value); changed(); } });
  return field(label, i);
}
// The words that say which films, for a rule and for a part of the programme
function filmWords(o, changed) {
  const years = [0, 1].map(n => { const i = el('input', { type: 'number', min: 0, max: 9999, value: o.years?.[n] ?? '', placeholder: n ? '9999' : '0' }); return i; });
  for (const i of years) i.oninput = () => { if (years.every(y => y.value === '')) delete o.years; else o.years = [Number(years[0].value || 0), Number(years[1].value || 9999)]; changed(); };
  return [el('div', { className: 'two' }, ...LISTS.map(([key, label, source]) => picker(o, key, label, source, changed))),
    el('div', { className: 'two' }, field('From year', years[0]), field('To year', years[1]), numberField(o, 'votes', 'At least this many votes on TMDB', changed),
      numberField(o, 'new_releases', "New this year. Last year's count too until there are this many new ones", changed))];
}
function foldable(list, i, open, text, body, redraw, remove) {
  const line = el('summary', { textContent: text() }), box = el('details', { className: 'group', open }, line);
  const changed = () => { line.textContent = text(); };
  box.append(...body(changed), el('div', { className: 'row' }, el('button', { type: 'button', textContent: remove, onclick: () => { list.splice(i, 1); redraw(); } })));
  return box;
}
function ruleEditor(rules, changed) {
  const holder = el('div');
  const draw = (open = -1) => {
    holder.replaceChildren(...rules.map((r, i) => foldable(rules, i, i === open, () => ruleText(r), said => {
      const both = () => { said(); changed(); };
      return [numberField(r, 'order', 'Order: of all rules on all channels, the lowest that fits a film gets it', both, { required: true, step: 1 }), ...filmWords(r, both)];
    }, () => { draw(); changed(); }, 'Remove rule')),
    el('button', { type: 'button', textContent: 'Add rule', onclick: () => { rules.push({ order: Math.max(0, ...rules.map(r => r.order || 0)) + 1 }); draw(rules.length - 1); changed(); } }));
  };
  draw(); return holder;
}
function programmeEditor(items, changed) {
  const holder = el('div');
  const draw = (open = -1) => {
    holder.replaceChildren(...items.map((x, i) => foldable(items, i, i === open, () => itemText(x), said => {
      const both = () => { said(); changed(); };
      const name = el('input', { value: x.name || '', required: true, placeholder: 'Horror after midnight', oninput: () => { x.name = name.value; both(); } });
      const pair = (type, get, set, props) => { const a = [0, 1].map(n => el('input', { type, value: get()?.[n] || '', ...props })); for (const y of a) y.oninput = () => { set(a.some(z => z.value) ? a.map(z => z.value.trim()) : null); both(); }; return a; };
      const times = pair('time', () => x.from && [x.from, x.to], v => { if (v) [x.from, x.to] = v; else { delete x.from; delete x.to; } });
      const dates = pair('text', () => x.dates, v => { if (v) x.dates = v; else delete x.dates; }, { placeholder: '12-01', pattern: '(\\d{4}-)?\\d{2}-\\d{2}', title: 'Month-day like 12-01 for every year, or 2027-01-16 for once' });
      const days = el('div', { className: 'chips' }, ...WEEKDAYS.map(([d, label]) => { const c = el('input', { type: 'checkbox', checked: !!x.days?.includes(d), onchange: () => { const on = new Set(x.days || []); if (c.checked) on.add(d); else on.delete(d); x.days = WEEKDAYS.map(y => y[0]).filter(y => on.has(y)); if (!x.days.length) delete x.days; both(); } }); return el('label', {}, c, label); }));
      const titles = el('textarea', { rows: 3, value: (x.titles || []).join('\n'), oninput: () => { x.titles = lines(titles.value); if (!x.titles.length) delete x.titles; both(); } });
      const tick = (key, label) => { const c = el('input', { type: 'checkbox', checked: !!x[key], onchange: () => { if (c.checked) x[key] = true; else delete x[key]; both(); } }); return el('label', { className: 'check' }, c, label); };
      const move = by => () => { const j = i + by; if (j < 0 || j >= items.length) return; [items[i], items[j]] = [items[j], items[i]]; draw(j); changed(); };
      return [field('Name', name), el('div', { className: 'two' }, field('Films start from', times[0]), field('until', times[1]), field('First date (optional)', dates[0]), field('Last date', dates[1])), field('Days, none means every day', days),
        field('Titles, one per line', titles), tick('in_order', 'A marathon: these titles one after the other, in this order'), tick('only', 'These films are on at no other time'),
        el('details', {}, el('summary', { textContent: 'Or choose films by genre, year, votes…' }), ...filmWords(x, both)),
        el('div', { className: 'row' }, el('button', { type: 'button', textContent: 'Move up', disabled: !i, onclick: move(-1) }), el('button', { type: 'button', textContent: 'Move down', disabled: i === items.length - 1, onclick: move(1) }))];
    }, () => { draw(); changed(); }, 'Remove')),
    el('button', { type: 'button', textContent: 'Add to the programme', onclick: () => { items.push({ name: '' }); draw(items.length - 1); changed(); } }));
  };
  draw(); return holder;
}
// What the settings in the form would do. Asked a moment after the last change; an older answer never replaces a newer one.
function filmPreview(id, collect) {
  const box = el('div', { className: 'group preview' }); let wait = 0, turn = 0;
  const list = (title, names) => names.length ? [el('details', {}, el('summary', { textContent: `${title}: ${names.length}` }), el('p', { textContent: names.join(', ') }))] : [];
  const ask = async () => {
    const mine = ++turn; box.classList.add('old');
    try {
      const p = JSON.parse(await invoke('extra_action', { what: 'channel', action: 'try', values: { id, settings: collect() } })); if (mine !== turn) return;
      box.replaceChildren(...(p.problems.length ? [el('b', { textContent: 'Not right yet' }), ...p.problems.map(x => el('p', { className: 'problem', textContent: x }))]
        : [el('b', { textContent: `${p.films.length} films with these settings` }), ...list('All of them', p.films), ...list('New here', p.came.map(x => x.title + (x.from ? ` (from ${x.from})` : ''))), ...list('Leave this channel', p.left.map(x => `${x.title} (${x.to ? 'to ' + x.to : 'to no channel'})`)),
          ...list('On no channel', p.nowhere.map(x => `${x.title} (${x.why})`)), ...p.programme.flatMap(x => x.films.length ? list(x.name, x.films) : [el('p', { className: 'problem', textContent: `${x.name}: no film on this channel fits` })])]));
    } catch (e) { if (mine === turn) box.replaceChildren(el('p', { className: 'problem', textContent: String(e) })); }
    if (mine === turn) box.classList.remove('old');
  };
  box.append(el('p', { className: 'muted', textContent: 'Looking at your films…' })); setTimeout(ask);
  return [box, () => { clearTimeout(wait); box.classList.add('old'); wait = setTimeout(ask, 700); }];
}
