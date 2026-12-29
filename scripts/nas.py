#!/usr/bin/env python3
"""Optional: films and shows on a NAS or another computer at home, shown read-only in /srv/media/nas/NAME and in Jellyfin.
Usage: nas.py add       {"name", "address", "username", "password", "films", "shows"} as JSON on the input
       nas.py remove    {"name"}: disconnect it; nothing on the NAS changes
The address is //server/share for Windows sharing (SMB), or server:/path for NFS. "films" and "shows" are folders inside it.
Asks for your password, because connecting a drive needs administrator rights. When the NAS is off, it is tried again every 2 minutes."""
import json, os, re, subprocess, sys, urllib.error, urllib.parse, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
UNITS = '/etc/systemd/system'; SECRETS = '/etc/babylon'; BASE = '/srv/media/nas/'
JELLYFIN = os.environ.get('JELLYFIN_URL', 'http://localhost:8096')

def checked(g):
    """Only what is safe inside a unit file. Runs again with administrator rights, which must not trust the first check."""
    name, address = str(g.get('name', '')), str(g.get('address', '')).strip().replace('\\', '/').rstrip('/')
    if not re.fullmatch(r'[a-z0-9]{1,20}', name): sys.exit('The name may have only small letters and digits')
    smb = re.fullmatch(r'//[A-Za-z0-9.-]+/[\w .()&+-]+(/[\w .()&+-]+)*', address); nfs = re.fullmatch(r'[A-Za-z0-9.-]+:(/[\w .()&+-]+)+', address)
    if not smb and not nfs or '..' in address: sys.exit('Write the address like //nas/media or nas:/volume1/media')
    user, password = str(g.get('username', '')), str(g.get('password', ''))
    if re.search(r'[\r\n\0]', user + password): sys.exit('The user name or password has a line break')
    return name, address, bool(smb), user, password

def units(name, address, smb, uid, gid):
    where = BASE + name; secret = f'{SECRETS}/nas-{name}'
    options = f'ro,nosuid,nodev,noexec,soft,credentials={secret},uid={uid},gid={gid},iocharset=utf8' if smb else 'ro,nosuid,nodev,noexec,soft,timeo=100,retrans=2'
    what = address.replace(' ', '\\x20')
    return {f'srv-media-nas-{name}.mount': f'[Unit]\nDescription=Babylon: {name} on the home network\nWants=network-online.target\nAfter=network-online.target\n\n[Mount]\nWhat={what}\nWhere={where}\nType={"cifs" if smb else "nfs"}\nOptions={options}\nTimeoutSec=20\n',
            # Tries at start, and again 2 minutes after each failure
            f'babylon-nas-{name}.timer': f'[Unit]\nDescription=Babylon: connect {name}\n\n[Timer]\nOnBootSec=30\nOnUnitInactiveSec=120\nUnit=srv-media-nas-{name}.mount\n\n[Install]\nWantedBy=timers.target\n'}

def systemctl(*a): return subprocess.run(['systemctl', *a], capture_output=True, text=True)
def root_remove(name):
    systemctl('disable', '--now', f'babylon-nas-{name}.timer'); systemctl('stop', f'srv-media-nas-{name}.mount')
    for p in (f'{UNITS}/srv-media-nas-{name}.mount', f'{UNITS}/babylon-nas-{name}.timer', f'{SECRETS}/nas-{name}'):
        if os.path.exists(p): os.remove(p)
    systemctl('daemon-reload')
    try: os.rmdir(BASE + name)  # only when empty, so never files
    except OSError: pass

def root_add(g):
    name, address, smb, user, password = checked(g); tool = 'mount.cifs' if smb else 'mount.nfs'
    if not any(os.path.exists(f'{d}/{tool}') for d in ('/usr/bin', '/sbin', '/usr/sbin')): sys.exit(f"Install {'cifs-utils' if smb else 'nfs-utils (nfs-common on Debian and Ubuntu)'} first")
    if os.path.exists(f'{UNITS}/srv-media-nas-{name}.mount'): sys.exit(f'{name} exists already. Remove it first')
    uid = int(os.environ['PKEXEC_UID']); gid = __import__('pwd').getpwuid(uid).pw_gid
    os.makedirs(SECRETS, mode=0o700, exist_ok=True); os.makedirs(BASE + name, exist_ok=True)
    if smb:
        with os.fdopen(os.open(f'{SECRETS}/nas-{name}', os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), 'w') as f: f.write(f'username={user}\npassword={password}\n' if user else 'username=guest\npassword=\n')
    for file, text in units(name, address, smb, uid, gid).items():
        with open(f'{UNITS}/{file}', 'w') as f: f.write(text)
    systemctl('daemon-reload'); r = systemctl('start', f'srv-media-nas-{name}.mount')
    if r.returncode:
        why = subprocess.run(['journalctl', '-u', f'srv-media-nas-{name}.mount', '-n', '6', '-o', 'cat', '--no-pager'], capture_output=True, text=True).stdout
        root_remove(name); sys.exit('The drive could not be connected, so nothing was kept.\n' + why)
    systemctl('enable', '--now', f'babylon-nas-{name}.timer')

def jellyfin(method, path, body=None):
    key = json.load(open(ROOT + '/config/logins.json'))['jellyfin_api_key']
    r = urllib.request.Request(JELLYFIN + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={'Authorization': f'MediaBrowser Token="{key}"', 'Content-Type': 'application/json'})
    t = urllib.request.urlopen(r, timeout=60).read(); return json.loads(t) if t else None

def inside(name, folder):
    """A folder in the drive, never outside it"""
    p = os.path.normpath(os.path.join(BASE + name, folder.strip().replace('\\', '/').lstrip('/')))
    if p != BASE + name and not p.startswith(BASE + name + '/'): sys.exit(f'{folder} is not inside the drive')
    return p

def forget(name):
    for library in jellyfin('GET', '/Library/VirtualFolders'):
        for p in library['Locations']:
            if (p + '/').startswith(f'{BASE}{name}/'): jellyfin('DELETE', '/Library/VirtualFolders/Paths?' + urllib.parse.urlencode({'name': library['Name'], 'path': p, 'refreshLibrary': 'true'})); print('Removed from', library['Name'])

def link(name, films, shows):
    have = {l['Name']: l['Locations'] for l in jellyfin('GET', '/Library/VirtualFolders')}
    for library, p in (('Movies', films), ('Shows', shows)):
        if not p or p in have.get(library, []): continue
        if library not in have: sys.exit(f'Jellyfin has no library called {library}')
        jellyfin('POST', '/Library/VirtualFolders/Paths?refreshLibrary=true', {'Name': library, 'PathInfo': {'Path': p}}); print('Added to', library)

def admin(what, g):
    r = subprocess.run(['pkexec', os.path.realpath(__file__), what], input=json.dumps(g), text=True)
    if r.returncode: sys.exit('Not connected' if what == 'root-add' else 'Not removed')

def add():
    g = json.load(sys.stdin); name = checked(g)[0]
    films, shows = (inside(name, g[k]) if str(g.get(k) or '').strip() else None for k in ('films', 'shows'))
    if not films and not shows: sys.exit('Say which folder has films, or which has shows. Write / for the whole drive')
    admin('root-add', g)
    missing = [p for p in (films, shows) if p and not os.path.isdir(p)]
    if missing: there = ', '.join(sorted(os.listdir(BASE + name))[:12]); admin('root-remove', {'name': name}); sys.exit(f'Not on the drive: {", ".join(missing)}. It has: {there}')
    link(name, films, shows); print('Finished. Jellyfin is reading the new folders.')

def remove():
    name = str(json.load(sys.stdin).get('name', ''))
    if not re.fullmatch(r'[a-z0-9]{1,20}', name): sys.exit('Unknown drive')
    forget(name); admin('root-remove', {'name': name}); print('Disconnected. Nothing on the NAS was changed.')

def as_root(work):
    if os.getuid() or 'PKEXEC_UID' not in os.environ: sys.exit(__doc__)
    g = json.load(sys.stdin)
    if not re.fullmatch(r'[a-z0-9]{1,20}', str(g.get('name', ''))): sys.exit('Unknown drive')
    work(g)

if __name__ == '__main__':
    {'add': add, 'remove': remove, 'root-add': lambda: as_root(root_add), 'root-remove': lambda: as_root(lambda g: root_remove(g['name']))}.get(sys.argv[1] if len(sys.argv) == 2 else '', lambda: sys.exit(__doc__))()
