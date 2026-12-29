import importlib.util, os, socket, tempfile, threading, unittest, unittest.mock
def load(name):
    s = importlib.util.spec_from_file_location(name.replace('-', '_'), os.path.join(os.path.dirname(__file__), f'../scripts/{name}.py')); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
here = os.getcwd(); vpn, usenet, nas = load('setup-qbittorrent'), load('setup-usenet'), load('nas'); os.chdir(here); nvidia = load('setup-nvidia')

class Vpn(unittest.TestCase):
    def test_reads_mullvads_file(self):
        key = 'A' * 43 + '='
        self.assertEqual(vpn.read_file(f'[Interface]\nPrivateKey = {key}\nAddress = 10.64.1.2/32,fc00::1/128\nDNS = 10.64.0.1', 'Portugal'), {'MULLVAD_PRIVATE_KEY': key, 'MULLVAD_ADDRESS': '10.64.1.2/32', 'MULLVAD_COUNTRY': 'Portugal'})
        for bad in ('', 'PrivateKey = short\nAddress = 10.0.0.1/32', f'PrivateKey = {key}'):
            with self.assertRaises(SystemExit): vpn.read_file(bad)
        with self.assertRaises(SystemExit): vpn.read_file(f'PrivateKey = {key}\nAddress = 10.0.0.1/32', 'x\nEVIL=1')

class Usenet(unittest.TestCase):
    def server(self, *answers):
        s = socket.create_server(('127.0.0.1', 0)); self.heard = []
        def run():
            c, _ = s.accept()
            with c, c.makefile('rwb') as f:
                for a in answers:
                    f.write(a.encode() + b'\r\n'); f.flush(); self.heard.append(f.readline().decode().strip())
            s.close()
        threading.Thread(target=run, daemon=True).start(); return usenet.provider({'host': '127.0.0.1', 'port': s.getsockname()[1], 'ssl': False, 'username': 'me', 'password': 'pw'})
    def test_account_is_checked(self):
        self.assertIsNone(usenet.sign_in(self.server('200 hi', '381 more', '281 ok', '205 bye'))); self.assertEqual(self.heard[:2], ['AUTHINFO USER me', 'AUTHINFO PASS pw'])
        self.assertIn('refused', usenet.sign_in(self.server('200 hi', '381 more', '481 wrong', '205 bye')))
    def test_odd_input_is_refused(self):
        for bad in ({'host': 'a b'}, {'host': 'a', 'port': 99999}, {'host': 'a', 'password': 'x\r\nPOST'}):
            with self.assertRaises(SystemExit): usenet.provider(bad)

class Nas(unittest.TestCase):
    def test_addresses(self):
        self.assertEqual(nas.checked({'name': 'home', 'address': r'\\nas\My media'})[1:3], ('//nas/My media', True)); self.assertFalse(nas.checked({'name': 'home', 'address': '10.0.0.2:/volume1/media'})[2])
        for bad in ({'name': '../x', 'address': '//a/b'}, {'name': 'a', 'address': '//a/b\nOptions=suid'}, {'name': 'a', 'address': '//a/%h'}, {'name': 'a', 'address': '//a/../b'}, {'name': 'a', 'address': '/etc'}, {'name': 'a', 'address': '//a/b', 'password': 'x\ndomain=y'}):
            with self.assertRaises(SystemExit): nas.checked(bad)
    def test_folders_stay_inside(self):
        self.assertEqual((nas.inside('home', '/'), nas.inside('home', 'Films/HD')), ('/srv/media/nas/home', '/srv/media/nas/home/Films/HD'))
        with self.assertRaises(SystemExit): nas.inside('home', '../../shows')
    def test_drive_is_read_only(self):
        for smb in (True, False): self.assertIn('Options=ro,nosuid', ''.join(nas.units('home', '//a/b', smb, 1000, 1000).values()))

class Nvidia(unittest.TestCase):
    def test_finds_graphics_chips_only(self):
        with tempfile.TemporaryDirectory() as t:
            for name, kind, maker in (('a', '0x030200', '0x10de'), ('b', '0x040300', '0x10de'), ('c', '0x030000', '0x8086'), ('d', '0x020000', '0x1002')):
                os.mkdir(f'{t}/{name}')
                for f, v in (('class', kind), ('vendor', maker)):
                    with open(f'{t}/{name}/{f}', 'w') as o: o.write(v + '\n')
            self.assertEqual(nvidia.graphics(t), {'0x10de', '0x8086'})
    def test_reads_compose_files(self):
        with open(nvidia.ROOT + '/compose.nvidia.example.yaml') as f: self.assertTrue(nvidia.lent(f.read()))
        self.assertTrue(nvidia.lent('services:\n  tunarr:\n    deploy:\n      resources:\n        reservations:\n          devices:\n            - driver: nvidia\n'))
        for no in ('', 'services:\n  tunarr:\n    # devices: ["nvidia.com/gpu=all"]\n', 'services:\n  tunarr:\n    image: x\n  jellyfin:\n    devices: ["nvidia.com/gpu=all"]\n'): self.assertFalse(nvidia.lent(no))

moving, prepare, h264 = load('import-containers'), load('prepare'), load('h264')
class Transfer(unittest.TestCase):
    def container(self, image='lscr.io/linuxserver/sonarr:latest', version='4.0.1.9-ls1', mounts=(), **host):
        return {'Name': '/mine', 'Config': {'Image': image, 'Labels': {'org.opencontainers.image.version': version}, 'Env': []}, 'State': {'Running': True}, 'HostConfig': {'NetworkMode': 'x_default', **host},
                'NetworkSettings': {'Networks': {'x_default': {}, 'bridge': {}}}, 'Mounts': [{'Type': 'bind', 'Source': s, 'Destination': d, 'RW': True} for s, d in mounts]}
    def test_images_are_recognised(self):
        for image, service in (('lscr.io/linuxserver/sonarr:4', 'sonarr'), ('jellyfin/jellyfin', 'jellyfin'), ('localhost:5000/hotio/radarr@sha256:abc', 'radarr'), ('fallenbagel/jellyseerr:latest', 'seerr'), ('x/sonarr-exporter', None), ('postgres', None)):
            self.assertEqual(moving.service_of(image), service)
    def test_what_stands_in_the_way(self):
        moving.has_data = lambda s: False; ours = {'sonarr': 'x/sonarr:4.0.20', 'jellyfin': 'jellyfin/jellyfin:12.4', 'seerr': 'x/seerr:v3.5.2'}
        look = lambda *a, **k: moving.look(self.container(*a, **k), ours)
        self.assertIsNone(look()['problem']); self.assertIsNone(look(version='4.0.20.77')['problem']); self.assertIn('newer', look(version='4.1.0')['problem']); self.assertIn('too old', look(version='3.0.10')['problem'])
        self.assertIn('too old', look('jellyfin/jellyfin', '10.8.13')['problem']); self.assertIsNone(look('jellyfin/jellyfin', '10.11.5')['problem']); self.assertTrue(look('jellyfin/jellyfin', '10.11.5')['notes'])
        self.assertIn('VPN', look(NetworkMode='container:abc')['notes'][0]); self.assertIn('/srv/media', look(mounts=[('/tank/tv', '/srv/media/shows')])['problem'])
        moving.has_data = lambda s: True; self.assertIn('already', look()['problem'])
    def test_folders_and_networks_come_and_go(self):
        c = self.container('jellyfin/jellyfin', '12.1', [('/tank/tv', '/tv'), ('/etc/x', '/config')]); d = {'services': {'tunarr': {'devices': ['nvidia.com/gpu=all']}}}
        moving.additions(d, c, 'jellyfin', {'A': 'b'}, {'x_default'}); s = d['services']
        self.assertEqual([v['target'] for v in s['jellyfin']['volumes']], ['/tv']); self.assertTrue(s['tunarr']['volumes'][0]['read_only']); self.assertFalse(s['jellyfin']['volumes'][0]['read_only'])
        self.assertEqual(s['jellyfin']['networks'], {'default': {}, 'x_default': {}}); self.assertEqual(d['networks'], {'x_default': {'external': True}})
        self.assertEqual(moving.remove(d, ['jellyfin']), {'services': {'tunarr': {'devices': ['nvidia.com/gpu=all']}}, 'volumes': {}, 'networks': {}})
    def test_settings_fit_the_new_containers(self):
        with tempfile.TemporaryDirectory() as t:
            def write(p, x):
                os.makedirs(os.path.dirname(f'{t}/{p}'), exist_ok=True)
                with open(f'{t}/{p}', 'w') as f: f.write(x)
            write('sonarr.db', ''); write('config.xml', '<Config><Port>1234</Port><UrlBase>/tv</UrlBase><ApiKey>k</ApiKey></Config>'); moving.adapt('sonarr', t, [4], [])
            with open(t + '/config.xml') as f: self.assertEqual(f.read(), '<Config><Port>8989</Port><UrlBase></UrlBase><ApiKey>k</ApiKey></Config>')
            write('config.xml', '<Config><PostgresHost>db</PostgresHost></Config>')
            with self.assertRaises(ValueError): moving.adapt('sonarr', t, [4], [])
            write('settings.json', '{"main":{"mediaServerType":2},"jellyfin":{"ip":"old"},"sonarr":[{"apiKey":"k","hostname":"a"},{"apiKey":"z","hostname":"b"}]}'); moving.adapt('seerr', t, [2], ['jellyfin'], lambda s: 'k')
            with open(t + '/settings.json') as f: x = f.read()
            self.assertIn('"hostname": "sonarr"', x); self.assertIn('"hostname": "b"', x)
            write('settings.json', '{"main":{"mediaServerType":1}}')
            with self.assertRaises(ValueError): moving.adapt('seerr', t, [1], ['jellyfin'])
    def test_own_compose_file_is_left_alone(self):
        o = moving.override
        with tempfile.TemporaryDirectory() as t:
            f = t + '/o.yaml'; self.assertEqual(o.load(f), {}); o.save(o.NVIDIA, f); self.assertEqual(o.load(f), o.NVIDIA)
            with open(f) as x: self.assertTrue(nvidia.lent(x.read()))
            with open(f, 'w') as x: x.write('services:\n  tunarr:\n    image: mine\n')
            self.assertIsNone(o.load(f))
    def test_env_is_filled_not_replaced(self):
        text, device = prepare.fill('TZ=Asia/Tokyo\nPUID=\nTORBOX_API_KEY=k\nRENDER_DEVICE=/gone\n', ['/dev/null'])
        self.assertEqual(device, '/dev/null'); self.assertIn('TZ=Asia/Tokyo', text); self.assertIn('TORBOX_API_KEY=k', text); self.assertIn(f'PUID={os.getuid()}', text); self.assertEqual(text.count('RENDER_DEVICE='), 1)


class Encoding(unittest.TestCase):
    def run_with(self, program, answer, work):
        """Runs work() with a made-up program in front of the real one"""
        with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict(os.environ, PATH=d + os.pathsep + os.environ['PATH']):
            with open(f'{d}/{program}', 'w') as f: f.write('#!/bin/sh\n' + answer)
            os.chmod(f'{d}/{program}', 0o755); return work()

    def test_the_test_picture(self):
        with unittest.mock.patch.object(prepare, 'vendor', lambda d: '0x8086'):
            self.assertIn('works', self.run_with('docker', 'exit 0', lambda: prepare.try_encoding('/dev/x')))
            said = self.run_with('docker', 'echo no such profile >&2; exit 1', lambda: prepare.try_encoding('/dev/x')); self.assertIn('WARNING', said); self.assertIn('no such profile', said)
        # An NVIDIA card cannot do it this way, and that is no fault
        with unittest.mock.patch.object(prepare, 'vendor', lambda d: '0x10de'):
            self.assertNotIn('WARNING', self.run_with('docker', 'exit 1', lambda: prepare.try_encoding('/dev/x')))

    def test_an_ffmpeg_without_x264_is_enough(self):
        self.addCleanup(h264.has_x264.cache_clear)
        for listed, wanted in ((' V....D libx264   x', ['libx264', '-preset', 'veryfast', '-crf', '19']), (' V....D libopenh264   x', ['libopenh264', '-b:v', '8M'])):
            h264.has_x264.cache_clear()
            self.assertEqual(self.run_with('ffmpeg', f'echo "{listed}"', lambda: h264.h264(19, '8M')), ['-c:v', *wanted])

    def test_the_profile_keeps_its_name(self):
        """Channels are tied to the name. Only the lines about the profile run here."""
        with open(os.path.join(os.path.dirname(__file__), '../scripts/setup-tunarr.py')) as f: text = f.read()
        part = text[text.index("c=t('GET','/transcode_configs')"):text.index('print(prepare')]
        with tempfile.TemporaryDirectory() as root:
            with open(root + '/.env', 'w') as f: f.write('RENDER_DEVICE=/dev/dri/renderD7\n')
            for old, new in (('Default Config', 'TV 1080p'), ('TV 1080p AMD', 'TV 1080p AMD')):
                sent = []; exec(part, {'ROOT': root, 't': lambda method, path, body=None: sent.append(body) if body else [{'id': 'a', 'name': old, 'vaapiDriver': 'radeonsi'}]})
                self.assertEqual([(c['name'], c['vaapiDriver'], c['vaapiDevice']) for c in sent], [(new, 'system', '/dev/dri/renderD7')])
