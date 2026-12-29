#!/usr/bin/env python3
"""Before the first start: fills in what .env does not say yet (time zone, user, graphics chip) and checks that the ports are free.
Usage: prepare.py   Safe to rerun; it keeps what is in .env."""
import glob, json, os, re, socket, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

def read(p):
    try: return open(p).read().strip()
    except OSError: return ''
def vendor(device): return read(f'/sys/class/drm/{os.path.basename(device)}/device/vendor')
def chips():
    """Graphics devices, NVIDIA last: this is the one Jellyfin and Tunarr use through VA-API"""
    return sorted(glob.glob('/dev/dri/renderD*'), key=lambda d: (vendor(d) == '0x10de', d))
def try_encoding(device):
    """One second of a test picture in Tunarr's container, the way the channels will be encoded. An NVIDIA card does that in another way; setup-nvidia.py tries it."""
    if vendor(device) == '0x10de': return 'The NVIDIA card is set up in a later step'
    r = subprocess.run(['docker', 'exec', 'tv-tunarr', 'timeout', '-k', '5', '60', 'ffmpeg', '-v', 'error', '-vaapi_device', device, '-f', 'lavfi', '-i', 'testsrc2=s=1920x1080:d=1', '-vf', 'format=nv12,hwupload', '-c:v', 'h264_vaapi', '-f', 'null', '-'], capture_output=True, text=True)
    return f'Encoding on {device} works' if r.returncode == 0 else f'WARNING: {device} cannot encode video, so channels may not play. If this computer has another graphics device, choose it under Setup and run "Configure the services" again.\n{r.stderr[-400:]}'
def zone(link='/etc/localtime'):
    p = os.path.realpath(link); return p.split('/zoneinfo/', 1)[1] if '/zoneinfo/' in p else read('/etc/timezone') or 'UTC'

def fill(text, found):
    """.env with the missing settings added"""
    have = {k.strip(): v.strip() for k, v in (l.split('=', 1) for l in text.splitlines() if '=' in l and not l.startswith('#'))}
    new = {k: v for k, v in {'TZ': zone(), 'PUID': str(os.getuid()), 'PGID': str(os.getgid())}.items() if not have.get(k)}
    device = have.get('RENDER_DEVICE') if have.get('RENDER_DEVICE') in found else next(iter(found), None)
    if device: new.update(RENDER_DEVICE=device, RENDER_GID=str(os.stat(device).st_gid))
    lines = [l for l in text.splitlines() if l.split('=', 1)[0].strip() not in new]
    return '\n'.join(lines + [f'{k}={v}' for k, v in new.items()]) + '\n', device

def busy(port, udp=False):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
        if not udp: s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try: s.bind(('0.0.0.0', port)); return False
        except OSError: return True

def docker(*a): return subprocess.run(['docker', *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout
def ports():
    ours = set(docker('compose', 'ps', '--services').split()); problems = []
    for name, s in json.loads(docker('compose', 'config', '--format', 'json'))['services'].items():
        for p in s.get('ports', []) if name not in ours else []:
            port, udp = int(p['published']), p.get('protocol') == 'udp'
            if not busy(port, udp): continue
            who = docker('ps', '--filter', f'publish={port}', '--format', '{{.Names}}').split()
            problems.append(f"Port {port}, for {name}, is used by " + (f'the container {who[0]}. Transfer it, or stop it' if who else 'another program on this computer. Stop that first'))
    return problems

def main():
    os.chdir(ROOT); text, device = fill(read('.env'), chips())
    if not device: sys.exit('No graphics chip was found (/dev/dri/renderD...). Jellyfin and Tunarr need one to convert video')
    with os.fdopen(os.open('.env.part', os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), 'w') as f: f.write(text)
    os.replace('.env.part', '.env'); print('Graphics:', device, '| time zone:', re.search(r'(?m)^TZ=(.*)', text)[1])
    bad = ports()
    if bad: sys.exit('\n'.join(bad))
    print('Ports: free')
if __name__ == '__main__': main()
