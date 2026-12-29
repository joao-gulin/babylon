'use strict';
// On air: Tunarr's channels as a TV guide.
const HALF = 1800000, SPAN = 6 * HALF; // three hours are shown
let guideStart = null, guideTurn = 0; // null: follow the clock
const clock = t => new Date(t).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const thisHalf = () => Math.floor(Date.now() / HALF) * HALF;

async function loadGuide() {
  const mine = ++guideTurn, from = guideStart ?? thisHalf();
  const list = await attempt('guide', () => invoke('tv_guide', { from: new Date(from).toISOString(), to: new Date(from + SPAN).toISOString() }));
  if (mine !== guideTurn) return;
  $('#guideearlier').disabled = from <= thisHalf(); // Tunarr does not keep the past
  if (list) drawGuide(list, from);
}
function drawGuide(list, from) {
  const now = Date.now(), at = t => (t - from) / SPAN * 100;
  const line = () => { if (now < from || now > from + SPAN) return []; const i = el('i', { className: 'nowline' }); i.style.left = at(now) + '%'; return [i]; };
  const day = new Date(from).toDateString() === new Date().toDateString() ? 'Today' : new Date(from).toLocaleDateString(undefined, { weekday: 'long' });
  const times = el('div', { className: 'shows times' }, ...[0, 1, 2, 3, 4, 5].map(n => { const s = el('span', { textContent: clock(from + n * HALF) }); s.style.left = at(from + n * HALF) + '%'; return s; }));
  const lanes = list.map(c => el('div', { className: 'lane' }, station(c), el('div', { className: 'shows' }, ...c.programs.filter(p => p.stop > from && p.start < from + SPAN).map(p => {
    const on = p.start <= now && now < p.stop, a = Math.max(0, at(p.start)), b = Math.min(100, at(p.stop));
    const x = el('button', { className: 'show' + (on ? ' on' : ''), title: `${p.title}, ${clock(p.start)} to ${clock(p.stop)}`, onclick: () => openProgram(c, p) }, el('b', { textContent: p.title }), el('small', { textContent: [clock(p.start), p.part].filter(Boolean).join(' · ') }));
    x.style.left = a + '%'; x.style.width = `calc(${b - a}% - 3px)`; x.dataset.key = c.id + p.start; return x;
  }), ...line())));
  refill($('#guide'), ...(lanes.length ? [el('div', { className: 'lane' }, el('div', { className: 'station' }, day), times), ...lanes] : [el('p', { className: 'empty', textContent: 'Tunarr has no channels yet. Press New channel to make one.' })]));
}
function watch(c) { return attempt('watch', () => invoke('watch_channel', { id: c.id, name: c.name })); }
function station(c) {
  const logo = el('div', { className: 'logo' }, String(c.number));
  if (c.logo) { const i = el('img', { src: `cover://localhost/tunarr/${c.logo}`, alt: '', onerror: () => logo.replaceChildren(String(c.number)) }); logo.replaceChildren(i); }
  const play = el('button', { textContent: 'Watch', onclick: () => watch(c) }); play.dataset.key = c.id + 'watch'; play.setAttribute('aria-label', `Watch ${c.name}`);
  const row = el('div', { className: 'row' }, play);
  if (c.running) {
    const stop = el('button', { textContent: 'Stop', title: 'End the encoding of this channel', onclick: async () => {
      if (c.watching && !await ask(`${c.watching === 1 ? 'Someone is' : c.watching + ' people are'} watching ${c.name}. Stop it for them too?`)) return;
      stop.disabled = true; await attempt('stop', () => invoke('stop_channel', { id: c.id })); loadGuide();
    } });
    stop.dataset.key = c.id + 'stop'; stop.setAttribute('aria-label', `Stop ${c.name}`);
    row.append(stop, el('span', { className: 'dot ' + (c.watching ? 'good' : 'warn'), textContent: c.watching ? `${c.watching} watching` : 'Running for nobody' }));
  }
  return el('div', { className: 'station' }, logo, el('b', { textContent: `${c.number}  ${c.name}`, title: c.name }), row);
}
function openProgram(c, p) {
  const d = $('#program'), [close, play] = d.querySelectorAll('button');
  d.querySelector('h2').textContent = p.title;
  d.querySelector('.muted').textContent = [p.part, c.name, `${clock(p.start)} to ${clock(p.stop)}`].filter(Boolean).join(' · ');
  d.querySelector('.about').textContent = p.about;
  close.onclick = () => d.close(); play.onclick = () => { d.close(); watch(c); };
  d.showModal();
}
$('#guidenow').onclick = () => { guideStart = null; loadGuide(); };
$('#guidelater').onclick = () => { guideStart = (guideStart ?? thisHalf()) + SPAN; loadGuide(); };
$('#guideearlier').onclick = () => { guideStart = (guideStart ?? thisHalf()) - SPAN; if (guideStart <= thisHalf()) guideStart = null; loadGuide(); };
setInterval(() => { if (view === 'channels' && !document.hidden && !document.querySelector('dialog[open]')) loadGuide(); }, 20000);
