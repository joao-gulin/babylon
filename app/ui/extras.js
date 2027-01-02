'use strict';
// Other sources: qBittorrent behind Mullvad, Usenet, and drives on the home network. And subtitles. All optional.
let working = false;
async function loadExtras() {
  if (working || $('#extras').contains(document.activeElement)) return;
  const x = await attempt('extras', () => invoke('extras')); if (x && !working) drawExtras(x);
}
// fields: [name, label, properties of the input]
function sourceForm(fields, button, send) {
  const f = el('form', { hidden: true }, ...fields.map(([name, label, props = {}]) => {
    const { area, options, value, ...rest } = props, i = el(area ? 'textarea' : options ? 'select' : 'input', { name, autocomplete: 'off', ...rest }, ...(options || []).map(([v, t]) => el('option', { value: v, textContent: t })));
    if (value !== undefined) i.value = value;
    return el('label', { className: rest.type === 'checkbox' ? 'check' : '' }, ...(rest.type === 'checkbox' ? [i, label] : [label, i]));
  }), el('button', { textContent: button }));
  f.onsubmit = e => { e.preventDefault(); send(Object.fromEntries([...f.elements].filter(i => i.name).map(i => [i.name, i.type === 'checkbox' ? i.checked : i.value])), f); };
  return f;
}
function source(name, about, [cls, text], form, buttons) {
  const said = el('small', { className: 'said' }), row = el('div', { className: 'row' }), box = el('div', { className: 'request plain' });
  const run = async (what, action, values = {}) => {
    working = true; said.className = 'said'; said.textContent = 'Working, this can take 2 minutes…'; for (const b of box.querySelectorAll('button')) b.disabled = true;
    let done = null;
    try { done = await invoke('extra_action', { what, action, values }); said.textContent = done; } catch (e) { said.className = 'said why'; said.textContent = e; }
    for (const b of box.querySelectorAll('button')) b.disabled = false;
    working = false; return done !== null;
  };
  // What happened stays readable; the page is drawn again after it
  const after = async ok => { if (!ok) return; const { textContent, className } = said; const home = box.parentElement; document.activeElement?.blur(); await ({ subtitles: loadSubtitles, experimental: loadSaveData }[home.id] || loadExtras)(); const again = [...home.querySelectorAll('.request')].find(r => r.dataset.name === name); if (again) Object.assign(again.querySelector('.said'), { textContent, className }); };
  for (const [label, act] of buttons(run, after)) { const b = el('button', { textContent: label, onclick: act }); b.setAttribute('aria-label', `${label}: ${name}`); row.append(b); }
  box.dataset.name = name;
  box.append(el('div', {}, el('b', { textContent: name }), el('small', { textContent: about }), el('span', { className: 'dot ' + cls, textContent: text }), form ? form(run, after) : '', said), row);
  return box;
}
// ---- save data. Drawn again after a failure too: what was done halfway can then be turned off
async function loadSaveData() {
  if (working) return;
  let x; try { x = JSON.parse(await invoke('extra_action', { what: 'savedata', action: 'status', values: {} })); } catch (e) { x = { problem: String(e) }; }
  if (!working) $('#experimental').replaceChildren(source('Save data', 'A less sharp picture and much less data: every channel at 720p and 4 Mbit/s at most. For weak Wi-Fi, and to spare your disk.',
    x.problem ? ['bad', x.problem] : x.on ? ['good', 'On'] : ['', 'Off'], null, (run, after) => x.problem ? [] : x.on ? [['Turn off', async () => { await run('savedata', 'off'); after(true); }]]
      : [['Turn on', async () => { if (await ask('Save data? The picture of every channel gets less sharp. Turning it off puts your settings back.')) { await run('savedata', 'on'); after(true); } }]]));
}
// ---- subtitles
async function loadSubtitles() {
  if (working || $('#subtitles').contains(document.activeElement)) return;
  let x; try { x = JSON.parse(await invoke('extra_action', { what: 'subtitles', action: 'status', values: {} })); } catch (e) { x = { problem: String(e) }; }
  if (!working) $('#subtitles').replaceChildren(subtitleCard(x));
}
function subtitleCard(x) {
  const about = 'A free account at opensubtitles.com allows a few downloads a day, a paid one many more.', name = 'OpenSubtitles.com';
  if (x.problem) return source(name, about, ['bad', x.problem], null, () => []);
  const names = Object.entries(x.names), lang = n => x.names[n] || n, none = [['', 'None']], known = names.concat(x.languages.filter(l => !x.names[l]).map(l => [l, l]));
  const many = x.downloads ? `, ${x.downloads} downloads a day` : '', say = n => n.toLocaleString();
  const state = !x.connected ? ['', 'Not connected'] : x.refused ? ['bad', 'The login is no longer accepted. Enter it again'] : !x.languages.length ? ['warn', 'Connected, but no language is chosen'] : !x.timer ? ['warn', `Connected${many}. The timer "Get subtitles" is off`]
    : ['good', `Connected${many}. ${x.languages.map(lang).join(', then ')}. ${say(x.have)} of ${say(x.titles)} films and episodes have subtitles${x.left ? `, ${say(x.left)} still to look up${x.running ? ', working on it now' : ''}` : ''}`];
  const form = (run, after) => sourceForm([
    ['username', x.connected ? 'User name, empty to keep the login' : 'User name, not the email address', { required: !x.connected }], ['password', 'Password', { type: 'password', required: !x.connected }],
    ['first', 'Language', { options: known, value: x.languages[0] || 'en' }], ['second', 'When there is none, this one', { options: none.concat(known), value: x.languages[1] || '' }], ['third', 'And then this one', { options: none.concat(known), value: x.languages[2] || '' }],
    ['skip', 'None for films and shows that only have sound in the first language', { type: 'checkbox', checked: !x.languages.length || x.not_for.length > 0 }]], x.connected ? 'Save' : 'Check and connect',
  async (v, f) => {
    if (!x.plugin && !await ask('Connect OpenSubtitles.com? Jellyfin gets its plugin "Open Subtitles" and restarts for it, so anything playing from Jellyfin stops for a moment.')) return;
    const languages = [v.first, v.second, v.third].filter((l, i, all) => l && all.indexOf(l) === i);
    if (await run('subtitles', 'connect', { username: v.username, password: v.password, languages, not_for: v.skip ? [v.first.split('-')[0]] : [] })) { f.reset(); after(true); }
  });
  return source(name, about, state, form, (run, after) => [[x.connected ? 'Change' : 'Connect', toggle], ...(x.connected ? [['Check the login', async () => after(await run('subtitles', 'check'))],
    ['Disconnect', async () => { if (await ask('Disconnect OpenSubtitles.com? No new subtitles come. Those you have stay.')) after(await run('subtitles', 'disconnect')); }]] : [])]);
}
const toggle = e => { const f = e.target.closest('.request').querySelector('form'); f.hidden = !f.hidden; if (!f.hidden) f.elements[0].focus(); };
function drawExtras(x) {
  const vpn = source('qBittorrent with Mullvad', 'Downloads to your own disk. It can only use the VPN: without it, it has no internet. Sonarr and Radarr use it when Decypharr is not available.',
    x.vpn_on ? ['good', 'On'] : x.vpn_saved ? ['', 'Off, Mullvad file saved'] : ['', 'Not set up'],
    (run, after) => sourceForm([['file', 'Your WireGuard file: on mullvad.net open Account, WireGuard configuration, Linux. Paste the whole text here', { area: true, rows: 7, required: true }], ['country', 'Country to appear in, or empty for any', { placeholder: 'Portugal' }]], 'Save and turn on',
      async (v, f) => { if (await run('vpn', 'save', v)) { f.reset(); f.hidden = true; after(await run('vpn', 'on')); } }),
    (run, after) => [[x.vpn_saved ? 'Change file' : 'Set up', toggle], ...(x.vpn_on ? [['Check the VPN', () => run('vpn', 'check')], ['Turn off', async () => { if (await ask('Turn qBittorrent and its VPN off? What it is downloading stops. Finished files stay.')) after(await run('vpn', 'off')); }]] : x.vpn_saved ? [['Turn on', async () => after(await run('vpn', 'on'))]] : [])]);
  const usenet = source('Usenet', 'Decypharr streams from it like from a debrid service. Needs a paid provider, and Usenet indexers. Not yet tested with a real provider.',
    x.usenet.length ? ['good', `On, ${x.usenet.join(', ')}`] : ['', 'Not set up'],
    (run, after) => sourceForm([['host', 'Server', { required: true, placeholder: 'news.example.com' }], ['port', 'Port', { type: 'number', value: 563, min: 1, max: 65535, required: true }], ['username', 'User name', { required: true }], ['password', 'Password', { type: 'password', required: true }], ['connections', 'Connections your plan allows', { type: 'number', value: 10, min: 1, max: 100, required: true }], ['ssl', 'Encrypted connection (SSL)', { type: 'checkbox', checked: true }]], 'Check and turn on',
      async (v, f) => { if (!await ask('Turn Usenet on? Decypharr restarts for this, so anything playing from it stops for a moment.')) return; if (await run('usenet', 'on', v)) { f.reset(); after(true); } }),
    (run, after) => [[x.usenet.length ? 'Change' : 'Set up', toggle], ...(x.usenet.length ? [['Turn off', async () => { if (await ask('Turn Usenet off? What came from it stops playing. Decypharr restarts for this.')) after(await run('usenet', 'off')); }]] : [])]);
  const drives = x.drives.map(d => source(d.name, d.address, d.connected ? ['good', 'Connected'] : ['bad', 'Not reachable now. It is tried again every 2 minutes'], null,
    (run, after) => [['Disconnect', async () => { if (await ask(`Disconnect ${d.name}? Its films and shows leave Jellyfin. Nothing on the drive changes. This asks for your password.`)) after(await run('nas', 'remove', { name: d.name })); }]]));
  const add = source('Drive on your home network', 'A NAS or another computer with your own films and shows. Read-only: Babylon never changes or deletes anything on it.', ['', x.drives.length ? 'Add another one' : 'Not set up'],
    (run, after) => sourceForm([['name', 'Short name, small letters and digits', { required: true, pattern: '[a-z0-9]{1,20}', placeholder: 'nas' }], ['address', 'Address: //server/share for Windows sharing (SMB), server:/path for NFS', { required: true, placeholder: '//nas/media' }], ['username', 'User name, empty for a guest or NFS'], ['password', 'Password', { type: 'password' }], ['films', 'Folder with films, or / for the whole drive', { placeholder: 'Movies' }], ['shows', 'Folder with shows', { placeholder: 'TV' }]], 'Connect',
      async (v, f) => { if (await run('nas', 'add', v)) { f.reset(); after(true); } }), () => [['Add', toggle]]);
  $('#extras').replaceChildren(vpn, usenet, ...drives, add);
}
