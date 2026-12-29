'use strict';
// Holidays on the film channels: what scripts/seasons.py found, and corrections to it.
let holidays = null;
async function loadHolidays() {
  const text = await attempt('holidays', () => invoke('extra_action', { what: 'holidays', action: 'list', values: {} }));
  if (text) { holidays = JSON.parse(text); drawHolidays(); }
}
async function changeHoliday(values) {
  if (await attempt('holidays', async () => { await invoke('extra_action', { what: 'holidays', action: 'change', values }); return true; })) await loadHolidays();
}
function holidayDates(h) {
  const day = d => new Date(d + 'T12:00').toLocaleDateString(undefined, { day: 'numeric', month: 'long' });
  return `${h.first === h.last ? day(h.first) : `${day(h.first)} to ${day(h.last)}`} ${h.last.slice(0, 4)}`;
}
function drawHolidays() {
  const box = $('#holidaylist'), open = new Set([...box.querySelectorAll('details[open]')].map(d => d.dataset.holiday));
  $('#holidaynote').textContent = holidays.channels.length ? `On ${holidays.channels.join(', ')}.` : 'No channel follows them yet. Turn it on under Edit, for a film channel.';
  refill(box, ...holidays.holidays.map(h => {
    const [cls, text] = !h.on ? ['', 'Off'] : h.ready ? ['good', `${h.films.length} films`] : ['warn', `Waits: ${h.films.length} of ${holidays.enough} films`];
    const flip = el('button', { textContent: h.on ? 'Turn off' : 'Turn on', onclick: () => changeHoliday({ holiday: h.id, on: !h.on }) }); flip.dataset.key = h.id + 'on'; flip.setAttribute('aria-label', `${flip.textContent}: ${h.name}`);
    const chip = (title, belongs, hint) => el('button', { type: 'button', textContent: title + (belongs ? ' +' : ' ✕'), title: hint, onclick: () => changeHoliday({ holiday: h.id, title, belongs }) });
    const add = el('input', { placeholder: 'Add a film: type its title and press Enter' }); add.setAttribute('aria-label', `Add a film to ${h.name}`);
    add.onkeydown = e => { if (e.key === 'Enter' && add.value.trim()) changeHoliday({ holiday: h.id, title: add.value.trim(), belongs: true }); };
    const films = el('details', { open: open.has(h.id) }, el('summary', { textContent: 'Films' }), el('div', { className: 'chips' }, ...h.films.map(f => chip(f.title, false, `${f.channel || 'On no channel'}. Press if it does not belong to ${h.name}`))),
      ...(h.not.length ? [el('p', { textContent: 'You said these do not belong:' }), el('div', { className: 'chips' }, ...h.not.map(t => chip(t, true, 'Press to put it back')))] : []), add); films.dataset.holiday = h.id;
    return el('div', { className: 'request plain' }, el('div', {}, el('b', { textContent: h.name }), el('small', { textContent: holidayDates(h) + (h.only ? '. Its films are on at no other time' : '') }), el('span', { className: 'dot ' + cls, textContent: text }), films), el('div', { className: 'row' }, flip));
  }));
}
