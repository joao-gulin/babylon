#!/usr/bin/env python3
"""Optional: a real qBittorrent that can only reach the internet through Mullvad (WireGuard).
Usage: setup-qbittorrent.py save   keep the Mullvad settings: {"file": the WireGuard file, "country": ...} as JSON on the input
       setup-qbittorrent.py on     start it, check the VPN, connect Sonarr and Radarr
       setup-qbittorrent.py off    disconnect and stop it; downloaded files stay
       setup-qbittorrent.py check  is the VPN up, and is qBittorrent behind it?
MULLVAD_PRIVATE_KEY and MULLVAD_ADDRESS must be in .env first (Setup in the app writes them).
Decypharr keeps priority 1. qBittorrent has priority 2: Sonarr and Radarr use it when Decypharr is not available."""
import http.cookiejar, json, os, re, secrets, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__))); os.chdir(ROOT)
WEB = 'http://localhost:8112'; SAVE = '/srv/media/downloads/qbittorrent'; NAME = 'qBittorrent (VPN)'

def compose(*a): subprocess.run(['docker', 'compose', '--profile', 'vpn', *a], check=True)
def inside(container, url):
    """Read an address from inside a container, or None"""
    r = subprocess.run(['docker', 'exec', container, 'wget', '-q', '-T', '8', '-O', '-', url], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None

def env(changes={}):
    """The lines of .env; a change of None takes a line out"""
    lines = open('.env').read().splitlines(); now = dict(l.split('=', 1) for l in lines if '=' in l and not l.startswith('#'))
    if changes:
        keep = [l for l in lines if l.split('=', 1)[0] not in changes] + [f'{k}={v}' for k, v in changes.items() if v is not None]
        with os.fdopen(os.open('.env.part', os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), 'w') as f: f.write('\n'.join(keep) + '\n')
        os.replace('.env.part', '.env')
    return now

def profiles(text, on):
    """COMPOSE_PROFILES with or without vpn, keeping others"""
    p = [x for x in (text or '').split(',') if x and x != 'vpn'] + (['vpn'] if on else [])
    return ','.join(p) or None

def arr(app, port):
    key = re.search(r'<ApiKey>(\w+)', open(f'config/{app}/config.xml').read())[1]
    def call(method, path, body=None):
        r = urllib.request.Request(f'http://localhost:{port}/api/v3{path}', method=method, data=None if body is None else json.dumps(body).encode(), headers={'X-Api-Key': key, 'Content-Type': 'application/json'})
        try: t = urllib.request.urlopen(r, timeout=60).read()
        except urllib.error.HTTPError as e: sys.exit(f'{app} said no: {e.code} {e.read()[:300]}')
        return json.loads(t) if t else None
    return call
ARRS = (('sonarr', 8989, 'tvCategory'), ('radarr', 7878, 'movieCategory'))

def read_file(text, country=''):
    """The key and address from Mullvad's WireGuard file"""
    key = re.search(r'(?m)^\s*PrivateKey\s*=\s*([A-Za-z0-9+/]{43}=)\s*$', text); address = re.search(r'(?m)^\s*Address\s*=.*?(\d+\.\d+\.\d+\.\d+/\d+)', text)
    if not key or not address: sys.exit('This is not a WireGuard file from Mullvad: it needs the lines PrivateKey and Address')
    if not re.fullmatch(r'[A-Za-z ]{0,40}', country): sys.exit('Write the country in English letters, or leave it empty')
    return {'MULLVAD_PRIVATE_KEY': key[1], 'MULLVAD_ADDRESS': address[1], 'MULLVAD_COUNTRY': country.strip() or None}

def save():
    given = json.load(sys.stdin); env(read_file(given.get('file', ''), given.get('country', ''))); print('Saved')

def check():
    mine = json.loads(urllib.request.urlopen('https://am.i.mullvad.net/json', timeout=15).read())['ip']
    seen = json.loads(inside('tv-qbittorrent', 'https://am.i.mullvad.net/json') or '{}')
    if not seen: sys.exit('qBittorrent has no internet: the VPN is down. Nothing can leak. Check the Mullvad settings and: docker logs tv-gluetun')
    if not seen.get('mullvad_exit_ip') or seen['ip'] == mine: compose('stop', 'qbittorrent'); sys.exit('STOPPED: qBittorrent was not behind Mullvad')
    print(f"VPN: OK, qBittorrent appears in {seen.get('city')}, {seen.get('country')}, not at your home address")

def sign_in(user, password):
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def call(path, **form): return op.open(urllib.request.Request(WEB + '/api/v2' + path, data=urllib.parse.urlencode(form).encode() if form else None, headers={'Referer': WEB}), timeout=20)
    try: call('/auth/login', username=user, password=password); call('/app/version')
    except urllib.error.HTTPError: return None
    return call

def configure():
    logins = json.load(open('config/logins.json')); new = logins.get('qbittorrent_password') or secrets.token_urlsafe(16); call = None
    for _ in range(30):
        try: call = sign_in('admin', new)
        except OSError: time.sleep(2); continue
        # A new installation tells a temporary password in its log
        log = subprocess.run(['docker', 'logs', 'tv-qbittorrent'], capture_output=True, text=True); first = re.findall(r'temporary password[^:]*: (\S+)', log.stdout + log.stderr)
        if not call and first: call = sign_in('admin', first[-1])
        if call: break
        time.sleep(2)
    if not call: sys.exit('Could not sign in to qBittorrent. If you changed its password, put it in config/logins.json as qbittorrent_password')
    logins['qbittorrent_password'] = new
    with os.fdopen(os.open('config/logins.json', os.O_WRONLY | os.O_TRUNC), 'w') as f: json.dump(logins, f, indent=1)
    # tun0 is the VPN: a second lock beside the VPN container's own firewall. Stop sharing at ratio 1 or after 2 days.
    call('/app/setPreferences', json=json.dumps({'web_ui_password': new, 'save_path': SAVE, 'temp_path_enabled': False, 'current_network_interface': 'tun0', 'upnp': False,
        'max_ratio_enabled': True, 'max_ratio': 1, 'max_seeding_time_enabled': True, 'max_seeding_time': 2880, 'max_ratio_act': 0}))
    for app, port, category in ARRS:
        ask = arr(app, port); have = next((c for c in ask('GET', '/downloadclient') if c['name'] == NAME), None)
        c = have or next(x for x in ask('GET', '/downloadclient/schema') if x['implementation'] == 'QBittorrent')
        values = {'host': 'gluetun', 'port': 8112, 'username': 'admin', 'password': new, category: app}
        for f in c['fields']: f['value'] = values.get(f['name'], f.get('value'))
        c.update(name=NAME, enable=True, priority=2, removeCompletedDownloads=True, removeFailedDownloads=True); c.pop('presets', None)
        ask('PUT' if have else 'POST', f"/downloadclient/{have['id']}" if have else '/downloadclient', c); print('Connected to', app)

def on():
    e = env()
    if not e.get('MULLVAD_PRIVATE_KEY') or not e.get('MULLVAD_ADDRESS'): sys.exit('Paste your Mullvad WireGuard file under Setup first')
    os.makedirs('config/qbittorrent', exist_ok=True); os.makedirs(SAVE, exist_ok=True)
    env({'COMPOSE_PROFILES': profiles(e.get('COMPOSE_PROFILES'), True)})
    print('Starting the VPN...', flush=True)
    try: compose('up', '-d', '--wait', '--wait-timeout', '120', 'gluetun')
    except subprocess.CalledProcessError: sys.exit('The VPN did not connect, so qBittorrent was not started. Check the Mullvad file, or read: docker logs tv-gluetun')
    compose('up', '-d', 'qbittorrent'); time.sleep(5); check(); configure()
    print('Finished. Its page is', WEB, '; user admin, the password is under Setup.')

def off():
    for app, port, _ in ARRS:
        ask = arr(app, port)
        for c in ask('GET', '/downloadclient'):
            if c['name'] == NAME: ask('DELETE', f"/downloadclient/{c['id']}"); print('Disconnected from', app)
    compose('rm', '-sf', 'qbittorrent', 'gluetun'); env({'COMPOSE_PROFILES': profiles(env().get('COMPOSE_PROFILES'), False)})
    print('Stopped. Your files stay in', SAVE)

if __name__ == '__main__': {'save': save, 'on': on, 'off': off, 'check': check}.get(sys.argv[1] if len(sys.argv) == 2 else '', lambda: sys.exit(__doc__))()
