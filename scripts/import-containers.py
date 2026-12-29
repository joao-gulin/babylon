#!/usr/bin/env python3
"""Brings Jellyfin, Sonarr, Radarr, Prowlarr and Seerr containers you already have into Babylon, with their settings and libraries.
Usage: import-containers.py find   what is there, as JSON; changes nothing
       import-containers.py take   {"names": [...], "username", "password"} as JSON on the input; the login is a Jellyfin administrator's
       import-containers.py undo   removes the copies and starts the old containers again
Settings are copied. The old containers are stopped and kept, and media folders are used where they are. If one step fails, everything goes back."""
import json, os, re, shutil, subprocess, sys, time, urllib.error, urllib.request
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import override
ROOT = override.ROOT; STATE = ROOT + '/config/imported.json'; LOGINS = ROOT + '/config/logins.json'
# service: words in the image name, folder with the settings, a file that must be there, oldest version that can be upgraded
KNOWN = {'jellyfin': (('jellyfin',), '/config', ('data/jellyfin.db', 'data/data/jellyfin.db'), '10.10.7'), 'sonarr': (('sonarr',), '/config', ('sonarr.db',), '4'),
         'radarr': (('radarr',), '/config', ('radarr.db',), '3'), 'prowlarr': (('prowlarr',), '/config', ('prowlarr.db',), '1'),
         'seerr': (('seerr', 'jellyseerr', 'overseerr'), '/app/config', ('settings.json',), '1')}
PORTS = {'sonarr': 8989, 'radarr': 7878, 'prowlarr': 9696}
# Folders inside a container that are not media
OWN = ('/config', '/cache', '/transcode', '/app', '/etc', '/run', '/var', '/dev', '/tmp', '/proc', '/sys', '/custom-', '/usr')

def docker(*a, **k): return subprocess.run(['docker', *a], cwd=ROOT, capture_output=True, text=True, check=True, **k).stdout
def numbers(v):
    m = re.search(r'\d+(\.\d+)*', v or ''); return [int(x) for x in m[0].split('.')] if m else []
def service_of(image):
    name = image.split('@')[0].rsplit('/', 1)[-1].split(':')[0].lower()
    return next((s for s, k in KNOWN.items() if name in k[0] or name.removeprefix('docker-') in k[0]), None)
def private(path, d):
    with os.fdopen(os.open(path + '.part', os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), 'w') as f: json.dump(d, f, indent=1)
    os.replace(path + '.part', path)
def saved(path):
    try: return json.load(open(path))
    except FileNotFoundError: return {}

def media(c):
    """The folders with films and shows, not the settings"""
    return [m for m in c['Mounts'] if m['Type'] in ('bind', 'volume') and not m['Destination'].startswith(OWN) and not (m['Type'] == 'bind' and os.path.isfile(m['Source']))]

def look(c, ours):
    """What is known about one container, and what stands in the way"""
    service = service_of(c['Config']['Image']); labels = c['Config'].get('Labels') or {}
    if not service or labels.get('com.docker.compose.project.working_dir') == ROOT: return None
    version = numbers(labels.get('org.opencontainers.image.version') or labels.get('build_version', '').split('version:-')[-1]); new = numbers(ours.get(service, '').rsplit(':', 1)[-1])
    env = dict(e.split('=', 1) for e in c['Config'].get('Env') or [] if '=' in e); problem = None; notes = []
    dotted = '.'.join(map(str, version[:3]))
    if new and version[:len(new)] > new: problem = f"It is version {dotted}, newer than Babylon's {'.'.join(map(str, new))}. Settings cannot go back to an older version"
    elif version and version < numbers(KNOWN[service][3]): problem = f'Version {dotted} is too old to upgrade in one step. Update it to {KNOWN[service][3]} or later first'
    elif any('POSTGRES' in k and v for k, v in env.items()): problem = 'It keeps its data in a separate Postgres database, which cannot be transferred'
    elif has_data(service): problem = f'Babylon already has its own {service.capitalize()} with settings'
    clash = [m for m in media(c) if (m['Destination'] + '/').startswith('/srv/media/') and m.get('Source') != m['Destination']]
    if clash and not problem: problem = f"It uses {clash[0]['Destination']} for another folder, and Babylon needs that name"
    if str(c['HostConfig']['NetworkMode']).startswith('container:'): notes.append('It goes online through another container, such as a VPN. After the transfer it uses your normal connection')
    if env.get('PUID') and env['PUID'] != str(os.getuid()): notes.append(f"It ran as user {env['PUID']} and will run as you ({os.getuid()}). It may not be able to change files it made before")
    if service == 'jellyfin' and version and version[0] < 12: notes.append('Added plugins are set aside, because the new version cannot use them. Add them again later')
    return {'service': service, 'name': c['Name'].lstrip('/'), 'version': dotted, 'running': c['State']['Running'], 'folders': [m['Destination'] for m in media(c)], 'problem': problem, 'notes': notes}

def has_data(service):
    d = f'{ROOT}/config/{service}'; return os.path.isdir(d) and bool(os.listdir(d))
def ours():
    return {n: s['image'] for n, s in json.loads(docker('compose', 'config', '--format', 'json'))['services'].items()}
def everything():
    ids = docker('ps', '-aq').split(); return json.loads(docker('inspect', *ids)) if ids else []
def find():
    images = ours(); return sorted(filter(None, (look(c, images) for c in everything())), key=lambda x: (list(KNOWN).index(x['service']), x['name']))

def address(c, port):
    """Where a container's page answers from this computer"""
    for p in (c['NetworkSettings'].get('Ports') or {}).get(f'{port}/tcp') or []: return f"http://127.0.0.1:{p['HostPort']}"
    ip = next((n['IPAddress'] for n in c['NetworkSettings']['Networks'].values() if n.get('IPAddress')), None)
    return f'http://{ip or "127.0.0.1"}:{port}'
def check_login(c, user, password):
    if not c['State']['Running']: sys.exit(f"Start {c['Name'].lstrip('/')} first, so that the Jellyfin login can be checked")
    r = urllib.request.Request(address(c, 8096) + '/Users/AuthenticateByName', data=json.dumps({'Username': user, 'Pw': password}).encode(),
        headers={'Content-Type': 'application/json', 'Authorization': 'MediaBrowser Client="tv-setup", Device="babylon", DeviceId="tv-import", Version="1"'})
    try: u = json.loads(urllib.request.urlopen(r, timeout=30).read())['User']
    except urllib.error.HTTPError as e: sys.exit('Jellyfin did not accept this user name and password' if e.code in (400, 401, 403) else 'Jellyfin is still starting. Try again in a minute' if e.code == 503 else f'Jellyfin answered with error {e.code}. If it uses a base URL, remove that first')
    except (OSError, ValueError): sys.exit('Jellyfin does not answer, so the login could not be checked')
    if not u['Policy']['IsAdministrator']: sys.exit('This Jellyfin user is not an administrator')

def tag(text, name, value):
    """Set one value in an XML settings file, if it is there"""
    return re.sub(rf'<{name}\s*/>|<{name}>[^<]*</{name}>', f'<{name}>{value}</{name}>', text)
def edit(path, change):
    if os.path.exists(path):
        with open(path) as f: old = f.read()
        with open(path, 'w') as f: f.write(change(old))

def adapt(service, d, version, taken, key=lambda s: ''):
    """Make the copied settings fit Babylon's containers. Gives back environment settings for the container."""
    if not any(os.path.exists(f'{d}/{f}') for f in KNOWN[service][2]): raise ValueError(f'{service}: its settings were not where they usually are')
    if service in PORTS:
        with open(d + '/config.xml') as f: text = f.read()
        if re.search(r'<PostgresHost>[^<]+<', text): raise ValueError(f'{service}: it keeps its data in a separate Postgres database, which cannot be transferred')
        for k, v in (('Port', PORTS[service]), ('BindAddress', '*'), ('UrlBase', ''), ('EnableSsl', 'False')): text = tag(text, k, v)
        with open(d + '/config.xml', 'w') as f: f.write(text)
    if service == 'jellyfin':
        other = os.path.exists(d + '/data/data/jellyfin.db')  # the layout of linuxserver.io's image
        def network(t):
            for k, v in (('BaseUrl', ''), ('InternalHttpPort', 8096), ('HttpServerPortNumber', 8096), ('RequireHttps', 'false')): t = tag(t, k, v)
            return t
        edit(f"{d}/{'' if other else 'config/'}network.xml", network)
        plugins = f"{d}/{'data/' if other else ''}plugins"
        if version and version[0] < 12 and os.path.isdir(plugins): os.rename(plugins, plugins + '.before-babylon')
        if other: return {'JELLYFIN_DATA_DIR': '/config/data', 'JELLYFIN_CONFIG_DIR': '/config', 'JELLYFIN_LOG_DIR': '/config/log'}
    if service == 'seerr':
        with open(d + '/settings.json') as f: s = json.load(f)
        if s.get('main', {}).get('mediaServerType') != 2: raise ValueError('Seerr: it is connected to Plex or Emby. Babylon works with Jellyfin')
        if 'jellyfin' in taken: s['jellyfin'].update(ip='jellyfin', port=8096, useSsl=False, urlBase='')
        for app in ('sonarr', 'radarr'):
            for x in s.get(app) or []:
                if x.get('apiKey') and x['apiKey'] == key(app): x.update(hostname=app, port=PORTS[app], useSsl=False, baseUrl='')
        private(d + '/settings.json', s)
    return {}

def additions(d, c, service, env, nets):
    """Write a container's media folders and networks into the compose settings"""
    services = d.setdefault('services', {})
    for target in (service, 'tunarr') if service == 'jellyfin' else (service,):
        s = services.setdefault(target, {}); have = {v['target'] for v in s.get('volumes', [])}
        for m in media(c):
            if m['Destination'] in have or m['Destination'].startswith('/srv/media'): continue
            v = {'type': m['Type'], 'source': m['Source'] if m['Type'] == 'bind' else m['Name'], 'target': m['Destination'], 'read_only': target == 'tunarr' or not m['RW']}
            if m['Type'] == 'bind': v['bind'] = {'propagation': 'rslave'}
            else: d.setdefault('volumes', {})[m['Name']] = {'external': True}
            s.setdefault('volumes', []).append(v)
    s = services[service]
    if env: s['environment'] = {**s.get('environment', {}), **env}
    # Its old networks too: it reaches your other containers by name, and they reach it
    for n in c['NetworkSettings']['Networks']:
        if n in nets: d.setdefault('networks', {})[n] = {'external': True}; s.setdefault('networks', {'default': {}})[n] = {}
    for name in [n for n, x in services.items() if not x]: del services[name]

def give_back(old):
    """Start the old containers as they were"""
    for x in old.values():
        subprocess.run(['docker', 'update', '--restart', x['restart'], x['name']], capture_output=True)
        if x['running']: subprocess.run(['docker', 'start', x['name']], capture_output=True)

def take():
    g = json.load(sys.stdin); names = g.get('names') or []; settings = override.load()
    if not names: return print('Nothing to transfer')
    if settings is None: sys.exit('You have your own compose.override.yaml, which Babylon does not change. Set it aside first')
    found = {x['name']: x for x in find()}; full = {c['Name'].lstrip('/'): c for c in everything()}
    if [n for n in names if n not in found]: sys.exit('One of these containers is no longer there')
    chosen = [found[n] for n in names]; services = [x['service'] for x in chosen]
    for x in chosen:
        if x['problem']: sys.exit(f"{x['name']}: {x['problem']}")
    if len(set(services)) < len(services): sys.exit('Choose one container of each kind')
    if 'seerr' in services and 'jellyfin' not in services: sys.exit("Seerr's users come from Jellyfin, so transfer both or neither")
    if 'jellyfin' in services: check_login(full[next(x['name'] for x in chosen if x['service'] == 'jellyfin')], g.get('username', ''), g.get('password', ''))
    nets = {n['Name'] for n in json.loads(docker('network', 'inspect', *docker('network', 'ls', '-q').split())) if n['Name'] not in ('bridge', 'host', 'none') and n['Scope'] == 'local'}
    chosen.sort(key=lambda x: list(KNOWN).index(x['service'])); old, moved = {}, []
    before = [json.dumps(x) for x in (saved(STATE), saved(LOGINS), settings)]
    os.makedirs(ROOT + '/config', mode=0o700, exist_ok=True)
    try:
        for x in chosen:
            c, service = full[x['name']], x['service']; policy = c['HostConfig']['RestartPolicy']
            restart = policy['Name'] or 'no'
            if policy.get('MaximumRetryCount'): restart += f":{policy['MaximumRetryCount']}"
            old[service] = {'name': x['name'], 'restart': restart, 'running': x['running']}
            print(f"Stopping {x['name']}...", flush=True); docker('update', '--restart', 'no', x['name']); docker('stop', '-t', '60', x['name'])
        for x in chosen:
            c, service = full[x['name']], x['service']; part, final = f'{ROOT}/config/{service}.part', f'{ROOT}/config/{service}'
            print(f"Copying the settings of {x['name']}...", flush=True); shutil.rmtree(part, ignore_errors=True); os.mkdir(part, 0o700)
            source = '/config' if service == 'seerr' and any(m['Destination'] == '/config' for m in c['Mounts']) else KNOWN[service][1]
            moved.append(part); docker('cp', f"{x['name']}:{source}/.", part)
            key = lambda s: (re.search(r'<ApiKey>(\w+)', open(f'{ROOT}/config/{s}/config.xml').read()) or ['', ''])[1] if os.path.exists(f'{ROOT}/config/{s}/config.xml') else ''
            env = adapt(service, part, numbers(x['version']), services, key)
            if os.path.isdir(final): os.rmdir(final)  # only when empty
            os.rename(part, final); moved[-1] = final; additions(settings, c, service, env, nets)
        if 'jellyfin' in services: private(LOGINS, {**saved(LOGINS), 'jellyfin_user': g['username'], 'jellyfin_password': g['password']})
        private(STATE, {**json.loads(before[0]), **old}); override.save(settings); docker('compose', 'config', '-q')
    except BaseException as e:
        print('Something went wrong. Putting everything back...', flush=True)
        for d in moved: shutil.rmtree(d, ignore_errors=True)
        for path, was in ((STATE, before[0]), (LOGINS, before[1])):
            if os.path.exists(path): private(path, json.loads(was)) if was != '{}' else os.remove(path)
        override.save(json.loads(before[2])); give_back(old)
        sys.exit(f'Nothing was transferred: {(getattr(e, "stderr", "") or str(e)).strip()[:500]}')
    print('Transferred: ' + ', '.join(x['name'] for x in chosen) + '. The old containers are stopped, not deleted.')

def remove(d, services):
    """Take out of the compose settings what additions() wrote"""
    every = d.get('services', {})
    for s in services:
        for k in ('volumes', 'environment', 'networks'): every.get(s, {}).pop(k, None)
    if 'jellyfin' in services: every.get('tunarr', {}).pop('volumes', None)
    d['services'] = {n: x for n, x in every.items() if x}
    used = {v['source'] for x in every.values() for v in x.get('volumes', []) if v['type'] == 'volume'}; nets = {n for x in every.values() for n in x.get('networks', {})}
    d['volumes'] = {k: v for k, v in d.get('volumes', {}).items() if k in used}; d['networks'] = {k: v for k, v in d.get('networks', {}).items() if k in nets}
    return d

def undo():
    old = saved(STATE)
    if not old: return print('Nothing was transferred, so there is nothing to undo')
    settings = override.load()
    if settings is None: sys.exit('compose.override.yaml is your own now. Take the transferred folders out of it first')
    gone = [x['name'] for x in old.values() if subprocess.run(['docker', 'inspect', x['name']], capture_output=True).returncode]
    if gone: sys.exit(f"The old containers no longer exist: {', '.join(gone)}. Nothing was changed")
    print("Stopping Babylon's copies...", flush=True); docker('compose', 'rm', '-sf', *old)
    away = f"{ROOT}/backups/transferred-{time.strftime('%Y-%m-%d-%H%M%S')}"; os.makedirs(away, mode=0o700)
    for s in old:
        if os.path.isdir(f'{ROOT}/config/{s}'): os.rename(f'{ROOT}/config/{s}', f'{away}/{s}')
    private(LOGINS, {k: v for k, v in saved(LOGINS).items() if not any(k.startswith(s + '_') for s in old) and not ('jellyfin' in old and k == 'user_id')})
    override.save(remove(settings, old)); os.remove(STATE); give_back(old)
    print('Your old containers run again:', ', '.join(x['name'] for x in old.values())); print('The copies are in', away)

if __name__ == '__main__': {'find': lambda: print(json.dumps(find())), 'take': take, 'undo': undo}.get(sys.argv[1] if len(sys.argv) == 2 else '', lambda: sys.exit(__doc__))()
