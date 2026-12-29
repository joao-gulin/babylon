'use strict';
// Automations: when something happens, run some steps. scripts/automation.py keeps them and systemd runs them.
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
let automations = null; // from automation.py list: { automations, tasks, hours }
const automation = async (action, values = {}) => { automations = JSON.parse(await invoke('extra_action', { what: 'automations', action, values })); drawAutomations(); };
const serviceName = id => catalog.services.find(s => s.id === id)?.name || id;
const taskName = t => t.id.startsWith('channel-') ? `${t.name} (channel)` : t.name;

function whenText(w) {
  if (w.type === 'time') return `${w.days.length === 7 ? 'Every day' : w.days.join(', ')} at ${w.at}`;
  if (w.type === 'hours') return w.every === 1 ? 'Every hour' : `Every ${w.every} hours`;
  if (w.type === 'new') return w.what === 'film' ? 'When a new film arrives' : 'When new episodes arrive';
  if (w.type === 'down') return `When ${serviceName(w.service)} stops answering`;
  return 'When you sign in to this computer';
}
function stepText(s) {
  if (s.type === 'wait') return `wait ${s.minutes} min`;
  if (s.type === 'notify') return `message "${s.text}"`;
  if (s.type === 'service') return `${s.action} ${serviceName(s.id)}`;
  const t = catalog.tasks.find(t => t.id === s.id), v = Object.values(s.values || {}).filter(Boolean).join(', ');
  return (t?.name || s.id) + (v ? `: ${v}` : '');
}

let loadingAutomations = false;
async function loadAutomations() {
  if (loadingAutomations) return;
  loadingAutomations = true; await attempt('automations', () => automation('list')); loadingAutomations = false;
}
function drawAutomations() {
  const cards = automations.automations.map(a => {
    const b = (text, fn, off) => { const x = el('button', { textContent: text, disabled: !!off, onclick: fn }); x.dataset.key = a.id + text; x.setAttribute('aria-label', `${text}: ${a.name}`); return x; };
    const act = (action, value) => attempt('automation', () => automation(action, { id: a.id, ...value }));
    const run = catalog.tasks.find(t => t.id === 'automation-run'), last = a.last;
    const [cls, text] = a.running ? ['warn', last?.text || 'Running'] : last?.ok === false ? ['bad', `The last run failed: ${last.text}`] : a.on ? ['good', 'On'] : ['', 'Off'];
    return el('div', { className: 'card' }, el('h3', { textContent: a.name }), el('p', { textContent: `${whenText(a.when)}: ${a.steps.map(stepText).join(', then ')}.` }), el('span', { className: 'dot ' + cls, textContent: text }),
      el('small', { className: 'muted', textContent: [!a.on && cls && 'Off', a.next && `Next: ${a.next}`, last && `Last: ${new Date(last.at * 1000).toLocaleString()}`].filter(Boolean).join(' · ') }),
      el('div', { className: 'row' }, b('Edit', () => editAutomation(a)), b('Run now', async () => { if (await ask(`Run "${a.name}" now?${questions(a.steps)}`)) runTask({ ...run, name: a.name }, { id: a.id }); }, a.running), b(a.on ? 'Turn off' : 'Turn on', () => act('switch', { on: !a.on })),
        ...(a.log ? [b('Last output', () => { openOutput(a.name); $('#stop').hidden = true; const p = $('#output pre'); p.textContent = a.log; p.scrollTop = p.scrollHeight; })] : []),
        b('Delete', async () => { if (await ask(`Delete the automation "${a.name}"?`)) act('delete'); })));
  });
  refill($('#automations'), ...(cards.length ? cards : [el('p', { className: 'empty', textContent: 'None yet. For example: when a new film arrives, show it to Tunarr and rebuild your film channel.' })]));
}
// What the tasks would ask when started by hand. Nobody is there to answer when a timer runs them.
const questions = steps => [...new Set(steps.filter(s => s.type === 'task').map(s => catalog.tasks.find(t => t.id === s.id)?.confirm).filter(Boolean))].map(q => '\n\n' + q.replace(/ Continue\?$/, '')).join('');

const STEP_KINDS = { task: 'Run a task', service: 'Start, stop or restart a server', notify: 'Show a message on this computer', wait: 'Wait' };
async function editAutomation(old) {
  if (!automations) await loadAutomations(); if (!automations) return;
  const channels = (await attempt('channels', () => invoke('channels')) || []).map(c => c.id);
  const a = structuredClone(old || { name: '', on: true, when: { type: 'time', at: '04:30', days: [...DAYS] }, steps: [], wait_for_viewers: false });
  const label = (text, input) => el('label', {}, text, input);
  const check = (text, checked, set) => { const i = el('input', { type: 'checkbox', checked, onchange: () => set(i.checked) }); return el('label', { className: 'check' }, i, text); };
  const input = (o, key, more = {}) => { const i = el('input', { value: o[key] ?? '', required: true, ...more, oninput: () => { o[key] = more.type === 'number' ? Number(i.value) : i.value; } }); return i; };
  // An empty value picks the first choice, so what is shown is also what is saved
  const pick = (o, key, choices, then) => { const s = el('select', {}, ...choices.map(([v, t]) => el('option', { value: v, textContent: t }))); if (!choices.some(([v]) => v === o[key])) o[key] = choices[0]?.[0]; s.value = o[key]; s.onchange = () => { o[key] = choices[s.selectedIndex][0]; then?.(); }; return s; };
  const box = el('div'), list = el('div'), tasks = catalog.tasks.filter(t => automations.tasks.includes(t.id));

  const drawWhen = () => {
    const w = a.when, to = type => { a.when = { type, ...{ time: { at: '04:30', days: [...DAYS] }, hours: { every: 6 }, new: { what: 'film' }, down: {}, start: {} }[type] }; drawWhen(); };
    const kind = pick({ type: w.type }, 'type', [['time', 'At a time'], ['hours', 'Every few hours'], ['new', 'When something new arrives in the library'], ['down', 'When a server stops answering'], ['start', 'When I sign in to this computer']]);
    kind.onchange = () => to(kind.value);
    const more = { time: () => [label('Time', input(w, 'at', { type: 'time' })), el('div', { className: 'chips' }, ...DAYS.map(d => { const c = check(d, w.days.includes(d), on => { w.days = DAYS.filter(x => x === d ? on : w.days.includes(x)); }); c.className = ''; return c; }))],
      hours: () => { const s = el('select', {}, ...automations.hours.map(h => el('option', { value: h, textContent: h }))); s.value = w.every; s.onchange = () => { w.every = Number(s.value); }; return [label('Hours between two runs', s)]; },
      new: () => [label('What', pick(w, 'what', [['film', 'A film, in Radarr'], ['episode', 'Episodes, in Sonarr']])), el('small', { className: 'muted', textContent: 'Looked at every 10 minutes, and once for everything that arrives together.' })],
      down: () => [label('Server', pick(w, 'service', catalog.services.filter(s => s.health).map(s => [s.id, s.name]))), el('small', { className: 'muted', textContent: 'After two checks without an answer, 5 minutes apart. Also when you stopped it yourself.' })],
      start: () => [el('small', { className: 'muted', textContent: 'Two minutes after you sign in, so the servers have time to start.' })] }[w.type]();
    box.replaceChildren(el('div', { className: 'group' }, label('When', kind), ...more));
  };
  const drawSteps_ = () => list.replaceChildren(...a.steps.map((s, i) => {
    const move = (text, title, to) => { const b = el('button', { type: 'button', textContent: text, title, disabled: to < 0 || to >= a.steps.length, onclick: () => { a.steps.splice(to, 0, ...a.steps.splice(i, 1)); drawSteps_(); } }); b.setAttribute('aria-label', `${title}: step ${i + 1}`); return b; };
    const remove = el('button', { type: 'button', textContent: '✕', title: 'Remove', onclick: () => { a.steps.splice(i, 1); drawSteps_(); } }); remove.setAttribute('aria-label', `Remove step ${i + 1}`);
    const body = [];
    if (s.type === 'task') {
      body.push(label('Task', pick(s, 'id', tasks.map(t => [t.id, `${t.group}: ${taskName(t)}`]), () => { s.values = {}; drawSteps_(); })));
      const t = tasks.find(t => t.id === s.id); s.values ||= {};
      if (t) body.push(el('small', { className: 'muted', textContent: t.about }), ...t.fields.map(f => {
        s.values[f.id] ??= f.default || ''; const choices = t.id.startsWith('channel-') && f.id === 'name' ? channels : f.choices;
        return label(f.label + (f.optional ? ' (optional)' : ''), choices.length ? pick(s.values, f.id, choices.map(c => [c, c])) : input(s.values, f.id, { required: !f.optional }));
      }));
    } else if (s.type === 'service') body.push(label('Server', pick(s, 'id', catalog.services.map(x => [x.id, x.name]))), label('What', pick(s, 'action', [['restart', 'Restart'], ['start', 'Start'], ['stop', 'Stop']])));
    else if (s.type === 'notify') body.push(label('Message. {new} becomes the titles that arrived', input(s, 'text', { maxLength: 200 })));
    else body.push(label('Minutes', input(s, 'minutes', { type: 'number', min: 1, max: 720 })));
    return el('div', { className: 'group' }, el('div', { className: 'stephead' }, el('b', { textContent: `${i + 1}. ${STEP_KINDS[s.type]}` }), move('↑', 'Earlier', i - 1), move('↓', 'Later', i + 1), remove), ...body);
  }));
  const adders = Object.entries(STEP_KINDS).map(([type, text]) => el('button', { type: 'button', textContent: text, onclick: () => { a.steps.push({ type, ...(type === 'wait' ? { minutes: 5 } : {}) }); drawSteps_(); list.lastChild.querySelector('select,input').focus(); } }));
  drawWhen(); drawSteps_();
  const d = $('#automation-editor'), problem = d.querySelector('.problem');
  d.querySelector('h2').textContent = old ? 'Change automation' : 'New automation'; problem.textContent = '';
  d.querySelector('.fields').replaceChildren(label('Name', input(a, 'name', { maxLength: 80 })), el('h3', { textContent: 'When' }), box, check('Wait until nobody watches a channel (6 hours at most)', a.wait_for_viewers, on => { a.wait_for_viewers = on; }),
    el('h3', { textContent: 'Steps, one after the other' }), list, el('div', { className: 'row' }, ...adders), el('p', { className: 'muted', textContent: 'When a step fails, the rest is skipped and a message says why.' }));
  d.querySelector('form').onsubmit = async e => {
    e.preventDefault(); problem.textContent = '';
    const q = questions(a.steps); if (q && !await ask(`These steps will run without asking:${q}\n\nSave the automation?`)) return;
    try { await automation('save', a); d.close(); } catch (x) { problem.textContent = x; }
  };
  d.showModal();
}
$('#newautomation').onclick = () => editAutomation();
$('#automationcancel').onclick = () => $('#automation-editor').close();
