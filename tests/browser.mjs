// Opens the app's page in a real browser, with made-up answers in place of the app: node tests/browser.mjs
// Every tab must open without an error, the login for subtitles must work from start to end, and so must the first start and finding things.
// Needs Node 22 and Chrome or Chromium; CHROME says where it is when it is not found. PICTURE=file.png keeps a picture.
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { join } from 'node:path';

const ROOT = join(import.meta.dirname, '..'), UI = join(ROOT, 'app/ui'), cache = join(homedir(), '.cache/ms-playwright');
const CHROME = process.env.CHROME || ['/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
  ...(existsSync(cache) ? readdirSync(cache).filter(d => /^chromium-/.test(d)).map(d => join(cache, d, 'chrome-linux64/chrome')) : [])].find(existsSync);
if (!CHROME) { console.error('No Chrome or Chromium found. Set CHROME to its path.'); process.exit(1); }

// Runs in the page before its own scripts. Text that a script prints is given as text.
function pretend(catalog) {
  const fresh = location.search.includes('new'), nowhere = location.search.includes('nowhere');
  const names = { en: 'English', 'pt-BR': 'Portuguese (Brazil)', pt: 'Portuguese (Portugal)' };
  let subs = { names, languages: [], not_for: [], downloads: null, plugin: false, connected: false, refused: false, timer: false, running: false };
  const calls = window.calls = [], wrong = window.wrong = [];
  addEventListener('error', e => wrong.push(`${e.message} (${e.filename.split('/').pop()}:${e.lineno})`));
  addEventListener('unhandledrejection', e => wrong.push(`${e.reason?.stack || e.reason}`));
  if (fresh) localStorage.clear(); else localStorage.stepsDone = localStorage.welcomed = '1';
  const both = { items: [], problems: [] };
  const answers = {
    project_info: nowhere ? undefined : '/home/you/babylon', catalog, containers: catalog.services.map(s => ({ service: s.id, name: 'tv-' + s.id, image: s.id + ':1', state: 'running', status: 'Up 2 hours', health: 'healthy' })),
    stats: catalog.services.map(s => ({ name: 'tv-' + s.id, cpu: 1.5, memory: 2e8 })), health: Object.fromEntries(catalog.services.map(s => [s.id, true])),
    progress: fresh ? { computer: true, debrid: false, servers: false, indexers: 0, titles: 0, ready: 0, channels: 0 } : { computer: true, debrid: true, servers: true, indexers: 1, titles: 3, ready: 3, channels: 1 },
    timers: catalog.timers.map(t => ({ ...t, active: true, enabled: true, next: null, last: null })),
    setup_checks: { checks: [{ name: 'Docker', ok: true, help: '' }], values: { TZ: 'Europe/Lisbon' }, render_devices: ['/dev/dri/renderD128'], nvidia: null },
    debrids: [{ id: 'torbox', name: 'TorBox', page: 'torbox.app/settings', connected: false }], extras: { vpn_saved: false, vpn_on: false, usenet: [], drives: [] },
    channels: [], tv_guide: [], stop_task: true, library: both, titles: both, requests: both, downloads: both, coming: both, discover: { items: [], page: 1, pages: 1 }, activity: [], working: [],
    indexers: [], known_indexers: [], follow_logs: null, host: null };
  const scripts = {
    'subtitles status': () => subs,
    'subtitles connect': v => {
      if (v.username && v.password !== 'right') throw 'OpenSubtitles.com did not accept this login.';
      subs = { ...subs, plugin: true, connected: true, timer: true, running: true, downloads: 20, languages: v.languages, not_for: v.not_for, titles: 320, have: 12, left: 290 };
      return 'Saved.';
    },
    'subtitles check': () => 'The login works.',
    'subtitles disconnect': () => { subs = { ...subs, connected: false, timer: false }; return 'Disconnected.'; },
    'attention list': () => ({ items: [], notes: [] }), 'automations list': () => ({ automations: [], tasks: [], hours: [1] }), 'holidays list': () => ({ enough: 5, channels: [], holidays: [] }) };
  const invoke = async (command, a = {}) => {
    calls.push([command, a.what, a.action, a.values]);
    if (command === 'extra_action') {
      const f = scripts[`${a.what} ${a.action}`]; if (!f) throw `no made-up answer for ${a.what} ${a.action}`;
      const r = f(a.values); return typeof r === 'string' ? r : JSON.stringify(r);
    }
    if (command === 'run_task') { for (const value of ['== 1/2 Checks', '  0123456789ab Downloading 1.5MB', 'ready']) a.output.onmessage({ kind: 'line', value }); a.output.onmessage({ kind: 'end', value: 0 }); return; }
    if (!(command in answers)) throw `no made-up answer for ${command}`;
    if (answers[command] === null) throw 'not here';
    return structuredClone(answers[command]);
  };
  window.__TAURI__ = { core: { invoke, Channel: class {} } };
}

// Runs in the page afterwards
async function test() {
  const wait = ms => new Promise(r => setTimeout(r, ms)), out = [];
  const until = async (what, f) => { for (let i = 0; i < 60; i++) { if (f()) return; await wait(50); } throw Error('This did not happen: ' + what); };
  const same = (what, is, should) => { if (JSON.stringify(is) !== JSON.stringify(should)) throw Error(`${what}: ${JSON.stringify(is)}, not ${JSON.stringify(should)}`); };
  const box = document.querySelector('#subtitles'), dialog = document.querySelector('#ask');
  const press = t => { const b = [...box.querySelectorAll('button')].find(b => b.textContent.trim() === t); if (!b) throw Error(`No button "${t}"`); b.click(); };
  const says = t => box.textContent.includes(t), agree = async () => { await until('a question', () => dialog.open); dialog.querySelector('button.primary').click(); };
  await until('the page starts', () => document.querySelectorAll('#pages button').length > 3);
  for (const b of document.querySelectorAll('nav [data-view]')) {
    if (b.hidden) continue;
    const id = b.dataset.view; b.click(); await wait(150);
    same(`tab ${id} is open`, [...document.querySelectorAll('main > section')].filter(s => !s.hidden).map(s => s.id), [id]); out.push(id);
  }
  if (out.length < 7) throw Error('Only these tabs were there: ' + out);

  // Find anything: typing and Enter lead to the place
  const find = document.querySelector('#find'), field = find.querySelector('input'), key = k => field.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true }));
  dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true })); same('Ctrl K opens the search', find.open, true);
  field.value = 'password'; field.oninput(); key('Enter');
  same('it leads to Setup', [find.open, document.querySelector('#setup').hidden, !!document.querySelector('h2.found')?.textContent.match('Passwords')], [false, false, true]);

  document.querySelector('#helpopen').click(); const tour = document.querySelector('#tour'); let stops = 0;
  while (!tour.hidden && stops < 20) { stops++; tour.querySelector('[data-do=next]').click(); await wait(20); }
  same('the tour ends by itself', [tour.hidden, stops], [true, 8]);

  // A channel may have any name; Docker's lines become one number
  document.querySelector('nav [data-view=channels]').click(); document.querySelector('#channelopen').click();
  const made = document.querySelector('#newchannel'); made.elements.name.value = ' Sábado: Cartoons! '; made.requestSubmit();
  await until('the channel is made', () => window.calls.some(c => c[0] === 'run_task'));
  same('its file has a simple name', window.calls.find(c => c[0] === 'run_task')[3], { name: 'sabado-cartoons', kind: 'shows' });
  await wait(50); same('what the output showed', runs.get('channel-new').lines, ['== 1/2 Checks', 'ready']); same('what was downloaded', [...runs.get('channel-new').got.values()], [1.5e6]);

  document.querySelector('nav [data-view=setup]').click();
  await until('the card for subtitles', () => says('Not connected')); press('Connect');
  let f = box.querySelector('form'); same('the form is open', f.hidden, false);
  f.username.value = 'someone'; f.password.value = 'wrong'; f.first.value = 'pt-BR'; f.second.value = 'pt'; f.third.value = 'en'; f.requestSubmit(); await agree();
  await until('a wrong login is refused', () => says('did not accept')); same('what was typed stays', f.username.value, 'someone');
  f.password.value = 'right'; f.requestSubmit(); await agree();
  await until('it is connected', () => says('Connected, 20 downloads a day. Portuguese (Brazil), then Portuguese (Portugal), then English'));
  same('what was sent', window.calls.findLast(c => c[2] === 'connect')[3], { username: 'someone', password: 'right', languages: ['pt-BR', 'pt', 'en'], not_for: ['pt'] });
  press('Change'); f = box.querySelector('form'); same('the login may stay', [f.username.required, f.first.value, f.third.value], [false, 'pt-BR', 'en']);
  f.third.value = ''; f.requestSubmit(); await until('new languages', () => window.calls.findLast(c => c[2] === 'connect')[3].languages.length === 2);
  await until('the card is drawn again', () => box.querySelector('form').hidden && !says('Working')); press('Disconnect'); await agree(); await until('it is disconnected', () => says('Not connected'));
  same('errors on the page', window.wrong, []);
  const missing = [...document.querySelectorAll('body *')].filter(e => !e.children.length && /no made-up answer/.test(e.textContent)).map(e => e.textContent);
  same('commands this test does not know yet: give them an answer in pretend()', missing, []);
  return `${out.length} tabs opened, and subtitles connected, changed and disconnected`;
}

// The first start: with the project folder, and without it
async function first() {
  const until = async (what, f) => { for (let i = 0; i < 60; i++) { if (f()) return; await new Promise(r => setTimeout(r, 50)); } throw Error('This did not happen: ' + what); };
  const $ = s => document.querySelector(s), nowhere = location.search.includes('nowhere');
  await until('the welcome', () => $('#welcome').open); $('#welcome button').click();
  if (nowhere) { if ($('#nofolder').hidden || $('#folder').hidden) throw Error('It does not say how to get the folder'); }
  else {
    await until('the step for debrid services', () => $('#steps .now input[type=password]'));
    const f = $('#steps .now form'); if (!f.textContent.includes('Find it at torbox.app')) throw Error('It does not say where the key is');
    f.querySelector('input').value = 'x'; f.requestSubmit(); await new Promise(r => setTimeout(r, 100)); if ($('#ask').open) throw Error('It asks about restarting a server that is not there yet');
  }
  if (!nowhere && $('#steps li').textContent.length < 5) throw Error('No steps');
  if (nowhere && !$('#error').hidden) throw Error('A new user sees an error: ' + $('#error').textContent);
  if (window.wrong.length) throw Error(window.wrong.join());
  return nowhere ? 'the first start without the folder says what to do' : 'the first start shows the welcome and the steps';
}

const TYPES = { html: 'text/html', js: 'text/javascript', css: 'text/css', svg: 'image/svg+xml' };
const server = createServer((q, a) => {
  const name = /^\/(\?|$)/.test(q.url) ? 'index.html' : q.url.slice(1).split('?')[0];
  if (!readdirSync(UI).includes(name)) { a.writeHead(404); return a.end(); }
  a.writeHead(200, { 'Content-Type': (TYPES[name.split('.').pop()] || 'application/octet-stream') + '; charset=utf-8' }); a.end(readFileSync(join(UI, name)));
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
const folder = mkdtempSync(join(tmpdir(), 'babylon-page-'));
const chrome = spawn(CHROME, ['--headless=new', '--no-sandbox', '--disable-gpu', '--no-first-run', '--window-size=1180,900', `--user-data-dir=${folder}`, '--remote-debugging-port=0', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
let failed = null;
const late = setTimeout(() => { console.error('FAILED: not finished after 60 seconds'); chrome.kill('SIGKILL'); process.exit(1); }, 60000);
try {
  const port = await new Promise((done, no) => { let t = ''; chrome.stderr.on('data', d => { t += d; const m = t.match(/127\.0\.0\.1:(\d+)\/devtools/); if (m) done(m[1]); }); chrome.on('exit', () => no(Error('The browser did not start: ' + t.slice(-400)))); });
  const tab = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page');
  const ws = new WebSocket(tab.webSocketDebuggerUrl); await new Promise(r => { ws.onopen = r; });
  let id = 0; const open = new Map(); ws.onmessage = e => { const d = JSON.parse(e.data); open.get(d.id)?.(d.result ?? { error: d.error }); open.delete(d.id); };
  const send = (method, params = {}) => new Promise(r => { open.set(++id, r); ws.send(JSON.stringify({ id, method, params })); });
  await send('Page.enable');
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `(${pretend})(${readFileSync(join(ROOT, 'catalog.json'), 'utf8')})` });
  await send('Page.navigate', { url: `http://127.0.0.1:${server.address().port}/` });
  await new Promise(r => setTimeout(r, 500));
  const r = await send('Runtime.evaluate', { expression: `(${test})()`, awaitPromise: true, returnByValue: true });
  const says = async r => { if (!r.exceptionDetails) return console.log('OK: ' + r.result.value); const seen = await send('Runtime.evaluate', { expression: 'JSON.stringify(window.wrong)' });
    failed = `${failed ? failed + '\n' : ''}${r.exceptionDetails.exception?.description || r.exceptionDetails.text}\nErrors on the page: ${seen.result?.value}`; };
  if (process.env.PICTURE) writeFileSync(process.env.PICTURE, Buffer.from((await send('Page.captureScreenshot')).data, 'base64'));
  await says(r);
  for (const how of ['new', 'new-nowhere']) {
    await send('Page.navigate', { url: `http://127.0.0.1:${server.address().port}/?${how}` }); await new Promise(r => setTimeout(r, 500));
    await says(await send('Runtime.evaluate', { expression: `(${first})()`, awaitPromise: true, returnByValue: true }));
  }
} catch (e) { failed = e.stack; }
clearTimeout(late); chrome.removeAllListeners('exit'); const gone = new Promise(r => chrome.on('exit', r)); chrome.kill(); await gone; server.close(); server.closeAllConnections();
rmSync(folder, { recursive: true, force: true, maxRetries: 5 });
if (failed) { console.error('FAILED: ' + failed); process.exit(1); }
