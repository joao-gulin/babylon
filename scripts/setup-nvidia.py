#!/usr/bin/env python3
"""Lets Tunarr encode on an NVIDIA card: installs NVIDIA's container toolkit, lends the card to the container, adds an encoding profile.
Usage: setup-nvidia.py on      set up what is missing. Asks for your password when the toolkit must be installed
       setup-nvidia.py status  what was found, as JSON; changes nothing
Without an NVIDIA card it does nothing. It never installs the driver, and does not change which profile a channel uses."""
import glob, json, os, re, shutil, subprocess, sys, time, urllib.error, urllib.request
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import override, savedata
ROOT = override.ROOT
TUNARR = os.environ.get('TUNARR_URL', 'http://localhost:8000') + '/api'; PROFILE = 'TV 1080p NVIDIA'
OVERRIDE = override.FILE

def read(p):
    try: return open(p).read().strip()
    except OSError: return ''

def graphics(base='/sys/bus/pci/devices'):
    """The makers of the graphics chips in this computer"""
    return {read(d + '/vendor') for d in glob.glob(base + '/*') if read(d + '/class').startswith('0x03')}

def lent(text):
    """Does this compose file lend the card to Tunarr?"""
    if text.startswith(override.MARK): return 'nvidia.com/gpu=all' in json.loads(text.split('\n', 1)[1]).get('services', {}).get('tunarr', {}).get('devices', [])
    part = re.search(r'(?ms)^  tunarr:\s*$(.*?)(?=^ {0,2}\S|\Z)', text)
    return bool(part and re.search(r'(?m)^[^#\n]*(nvidia\.com/gpu|driver:\s*nvidia)', part[1]))

def tunarr(method, path, body=None, wait=20):
    r = urllib.request.Request(TUNARR + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    t = urllib.request.urlopen(r, timeout=wait).read(); return json.loads(t) if t else None

def status():
    s = {'card': None, 'ready': False, 'missing': []}
    if '0x10de' not in graphics(): return s
    s['card'] = next((m[1].strip() for f in glob.glob('/proc/driver/nvidia/gpus/*/information') if (m := re.search(r'Model:(.*)', read(f)))), 'NVIDIA card')
    miss = s['missing']
    if not os.path.exists('/proc/driver/nvidia/version'): miss.append('driver')
    if not any(os.path.exists(f'{d}/nvidia-ctk') for d in ('/usr/bin', '/usr/local/bin')) or not any(glob.glob(d + '/nvidia*') for d in ('/etc/cdi', '/var/run/cdi')): miss.append('toolkit')
    if not lent(read(OVERRIDE)): miss.append('container')
    try:
        if not any(c['hardwareAccelerationMode'] == 'cuda' for c in tunarr('GET', '/transcode_configs', wait=3)): miss.append('profile')
    except (OSError, ValueError): pass  # Tunarr is off: nothing to say about it
    s['ready'] = not miss; return s

def profile(only_card):
    """Adds a profile. With no other graphics chip, the standard profile moves to the card, because it cannot work otherwise."""
    have = tunarr('GET', '/transcode_configs')
    if any(c['hardwareAccelerationMode'] == 'cuda' for c in have): return
    c = next((c for c in have if c['isDefault']), have[0]); new = {**c, 'name': PROFILE, 'hardwareAccelerationMode': 'cuda', 'vaapiDevice': None}
    if only_card: tunarr('PUT', '/transcode_configs/' + c['id'], new); print('Tunarr now encodes every channel on the NVIDIA card')
    else: new = {**savedata.original(c), **{k: new[k] for k in ('name', 'hardwareAccelerationMode', 'vaapiDevice')}}; new.pop('id'); new['isDefault'] = False; tunarr('POST', '/transcode_configs', new); print(f'Added the profile "{PROFILE}" to Tunarr. Choose it for a channel under Channels')

def docker_ready():
    r = subprocess.run(['docker', 'info', '--format', '{{json .CDISpecDirs}}'], capture_output=True, text=True); return r.returncode == 0 and r.stdout.strip() not in ('[]', 'null', '')

def on():
    s = status()
    if not s['card']: return print('There is no NVIDIA card in this computer. Nothing to do')
    print('Found:', s['card'], flush=True)
    if 'driver' in s['missing']: sys.exit("NVIDIA's driver is not running. Install it with your system's own tools, restart the computer, then try again")
    if 'toolkit' in s['missing'] or not docker_ready():
        script = ROOT + '/scripts/setup-nvidia-root.sh'
        if os.getuid() and not shutil.which('pkexec'): sys.exit(f'Run this first, then try again: sudo bash {script}')
        if subprocess.run(['bash', script] if os.getuid() == 0 else ['pkexec', script]).returncode: sys.exit('The toolkit was not installed, so nothing else was changed')
    if 'container' in s['missing']:
        settings = override.load(); before = json.dumps(settings)
        if settings is None: sys.exit('You have your own compose.override.yaml, which is left alone. Add the lines of compose.nvidia.example.yaml to it, then press Start everything')
        settings.setdefault('services', {}).setdefault('tunarr', {}).setdefault('devices', []).append('nvidia.com/gpu=all'); override.save(settings)
        print('Lending the card to Tunarr, which restarts it...', flush=True)
        if subprocess.run(['docker', 'compose', 'up', '-d', 'tunarr'], cwd=ROOT).returncode:
            override.save(json.loads(before)); subprocess.run(['docker', 'compose', 'up', '-d', 'tunarr'], cwd=ROOT); sys.exit('Tunarr did not start with the card, so that was undone')
    for _ in range(45):
        try: tunarr('GET', '/version', wait=3); break
        except (OSError, ValueError): time.sleep(2)
    else: sys.exit('Tunarr does not answer: read its log')
    # Encode one second for real, before any profile uses the card
    r = subprocess.run(['docker', 'compose', 'exec', '-T', 'tunarr', 'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=1280x720:d=1', '-c:v', 'h264_nvenc', '-f', 'null', '-'], cwd=ROOT, capture_output=True, text=True)
    if r.returncode: sys.exit('Tunarr has the card, but encoding a test picture failed:\n' + r.stderr[-600:])
    print('Encoding a test picture on the card works', flush=True); profile(graphics() <= {'0x10de'}); print('Finished')

if __name__ == '__main__': {'on': on, 'status': lambda: print(json.dumps(status()))}.get(sys.argv[1] if len(sys.argv) == 2 else '', lambda: sys.exit(__doc__))()
