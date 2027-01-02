#!/usr/bin/env python3
"""Save data: channels at 720p at most and 4 Mbit/s at most, for weak Wi-Fi and to spare the disk. Experimental, and off until you turn it on.
It hardly helps the processor: a graphics chip encodes 1080p with about the same work.
Usage: savedata.py on      makes every encoding profile in Tunarr smaller
       savedata.py off     puts back what "on" changed. What you changed yourself since then stays
       savedata.py status  as JSON; changes nothing"""
import http.client, json, os, sys, urllib.request
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
FILE = ROOT + '/config/savedata.json'  # there while it is on: what was before, and what it became
TUNARR = os.environ.get('TUNARR_URL', 'http://localhost:8000') + '/api'

def tunarr(method, path, body=None):
    r = urllib.request.Request(TUNARR + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    t = urllib.request.urlopen(r, timeout=20).read(); return json.loads(t) if t else None

def load():
    """For each profile, what was changed: {id: {setting: [before, during]}}. None when it is off"""
    try:
        with open(FILE) as f: return json.load(f)
    except FileNotFoundError: return None

def smaller(c):
    """What changes in an encoding profile. One that is small already stays as it is"""
    new = {'videoBitRate': min(c['videoBitRate'], 4000), 'videoBufferSize': min(c['videoBufferSize'], 8000)}
    if c['resolution']['heightPx'] > 720: new['resolution'] = {'widthPx': 1280, 'heightPx': 720}
    return {k: v for k, v in new.items() if v != c[k]}
def original(c):
    """The profile as it was before"""
    return {**c, **{k: before for k, (before, during) in (load() or {}).get(c['id'], {}).items() if c[k] == during}}

def on():
    saved = load() or {}; profiles = tunarr('GET', '/transcode_configs')
    for c in profiles:
        was = saved.setdefault(c['id'], {})
        for k, v in smaller(c).items(): was[k] = [was.get(k, [c[k]])[0], v]
    # Saved first, so that "off" can undo a start that failed halfway
    with open(FILE + '.part', 'w') as f: json.dump(saved, f, indent=1)
    os.replace(FILE + '.part', FILE)
    for c in profiles:
        if new := smaller(c): tunarr('PUT', '/transcode_configs/' + c['id'], {**c, **new})
    print('On. A channel that plays now changes the next time it starts.')

def off():
    if load() is None: return print('It is off already')
    for c in tunarr('GET', '/transcode_configs'):
        if (old := original(c)) != c: tunarr('PUT', '/transcode_configs/' + c['id'], old)
    os.remove(FILE); print('Off, and your earlier settings are back. A channel that plays now changes the next time it starts.')

if __name__ == '__main__':
    act = {'on': on, 'off': off, 'status': lambda: print(json.dumps({'on': os.path.exists(FILE)}))}.get(sys.argv[1] if len(sys.argv) == 2 else '')
    if not act: sys.exit(__doc__)
    try: act()
    except (OSError, ValueError, http.client.HTTPException) as e: sys.exit(f'It did not finish: {e}. See that Tunarr runs, then try again')
