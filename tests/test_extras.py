import importlib.util, os, socket, threading, unittest
def load(name):
    s = importlib.util.spec_from_file_location(name.replace('-', '_'), os.path.join(os.path.dirname(__file__), f'../scripts/{name}.py')); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
here = os.getcwd(); vpn, usenet, nas = load('setup-qbittorrent'), load('setup-usenet'), load('nas'); os.chdir(here)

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
