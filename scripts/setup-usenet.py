#!/usr/bin/env python3
"""Optional: Usenet through Decypharr, which streams it like debrid files. Needs a paid Usenet provider, and Usenet indexers in Prowlarr.
Usage: setup-usenet.py on     {"host", "port", "username", "password", "ssl", "connections"} as JSON on the input
       setup-usenet.py off    forget the provider and disconnect Sonarr and Radarr
Decypharr restarts for both. Not yet tested with a real provider."""
import json, os, re, ssl, socket, sys, time, urllib.error, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__))); os.chdir(ROOT)
DECYPHARR = os.environ.get('DECYPHARR_URL', 'http://localhost:8282'); NAME = 'Decypharr (Usenet)'

def request(method, url, body=None, headers={}):
    r = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(), headers={'Content-Type': 'application/json', **headers})
    try: t = urllib.request.urlopen(r, timeout=60).read()
    except urllib.error.HTTPError as e: sys.exit(f'{url.split("/api")[0]} said no: {e.code} {e.read()[:300]}')
    return json.loads(t) if t.strip() else None

def provider(g):
    host, port, n = str(g.get('host', '')).strip(), int(g.get('port') or 563), int(g.get('connections') or 10)
    if not re.fullmatch(r'[A-Za-z0-9.-]+', host) or not 0 < port < 65536 or not 0 < n <= 100: sys.exit('Check the server, port and number of connections')
    if any(c in str(g.get(k, '')) for k in ('username', 'password') for c in '\r\n'): sys.exit('The user name or password has a line break')
    return {'host': host, 'port': port, 'username': g.get('username', ''), 'password': g.get('password', ''), 'ssl': bool(g.get('ssl', True)), 'max_connections': n, 'priority': 0, 'backbone': '', 'backup': False}

def sign_in(p):
    """Ask the provider itself whether it accepts the account (NNTP, RFC 4643)"""
    try:
        s = socket.create_connection((p['host'], p['port']), timeout=15)
        if p['ssl']: s = ssl.create_default_context().wrap_socket(s, server_hostname=p['host'])
        with s, s.makefile('rwb') as f:
            def say(line):
                if line: f.write(line.encode() + b'\r\n'); f.flush()
                return f.readline().decode(errors='replace').strip()
            answer = say('')
            if not answer.startswith('20'): return f'The server refused the connection: {answer}'
            answer = say('AUTHINFO USER ' + p['username'])
            if answer.startswith('381'): answer = say('AUTHINFO PASS ' + p['password'])
            say('QUIT'); return None if answer.startswith('281') else f'The account was refused: {answer}'
    except (OSError, ssl.SSLError) as e: return f"No connection to {p['host']}:{p['port']} ({e})"

def token(): return json.load(open('config/decypharr/auth.json'))['api_token']
def decypharr(providers):
    request('POST', DECYPHARR + '/api/config', {'usenet': {'providers': providers}}, {'Authorization': 'Bearer ' + token()})
    time.sleep(4)
    for _ in range(40):
        try: urllib.request.urlopen(DECYPHARR + '/version', timeout=3); return
        except OSError: time.sleep(2)
    sys.exit('Decypharr did not come back after its restart: read its log')

def arrs():
    for app, port, category in (('sonarr', 8989, 'tvCategory'), ('radarr', 7878, 'movieCategory')):
        key = re.search(r'<ApiKey>(\w+)', open(f'config/{app}/config.xml').read())[1]
        yield app, category, lambda m, path, b=None, port=port, key=key: request(m, f'http://localhost:{port}/api/v3{path}', b, {'X-Api-Key': key})

def client(schema, category, app, key):
    values = {'host': 'decypharr', 'port': 8282, 'urlBase': 'sabnzbd', 'apiKey': key, category: app}
    for f in schema['fields']: f['value'] = values.get(f['name'], f.get('value'))
    schema.update(name=NAME, enable=True, priority=1, removeCompletedDownloads=True, removeFailedDownloads=True); schema.pop('presets', None)
    return schema

def on():
    p = provider(json.load(sys.stdin)); problem = sign_in(p)
    if problem: sys.exit(problem)
    decypharr([p])
    for app, category, ask in arrs():
        if not any(c['name'] == NAME for c in ask('GET', '/downloadclient')):
            ask('POST', '/downloadclient', client(next(x for x in ask('GET', '/downloadclient/schema') if x['implementation'] == 'Sabnzbd'), category, app, token()))
        print('Connected to', app)
    print('Finished. Add Usenet indexers under Indexers.')

def off():
    for app, _, ask in arrs():
        for c in ask('GET', '/downloadclient'):
            if c['name'] == NAME: ask('DELETE', f"/downloadclient/{c['id']}"); print('Disconnected from', app)
    decypharr([]); print('Usenet is off')

if __name__ == '__main__': {'on': on, 'off': off}.get(sys.argv[1] if len(sys.argv) == 2 else '', lambda: sys.exit(__doc__))()
