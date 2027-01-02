"""Saving data, against a pretend Tunarr. Nothing here reaches a real server."""
import contextlib, copy, importlib.util, io, os, sys, tempfile, unittest
from unittest import mock
SCRIPTS = os.path.join(os.path.dirname(os.path.realpath(__file__)), '../scripts'); sys.path.insert(0, SCRIPTS)
import savedata

def profile(i, height=1080, rate=10000): return {'id': i, 'name': i, 'resolution': {'widthPx': height * 16 // 9, 'heightPx': height}, 'videoBitRate': rate, 'videoBufferSize': rate * 2, 'audioBitRate': 192}

class SaveData(unittest.TestCase):
    def setUp(self):
        self.profiles = {p['id']: p for p in (profile('amd'), profile('nvidia', rate=6000), profile('small', 480, 1500))}; self.before, self.broken = copy.deepcopy(self.profiles), None
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        def tunarr(method, path, body=None):
            if method == 'GET': return copy.deepcopy(list(self.profiles.values()))
            if body['id'] == self.broken: raise OSError('refused')
            self.assertEqual(path, '/transcode_configs/' + body['id']); self.profiles[body['id']] = copy.deepcopy(body)
        for name, new in (('FILE', folder.name + '/savedata.json'), ('tunarr', tunarr)):
            p = mock.patch.object(savedata, name, new); p.start(); self.addCleanup(p.stop)
    def run_it(self, act):
        with contextlib.redirect_stdout(io.StringIO()) as said: act()
        return said.getvalue()
    def test_on_and_off_again(self):
        self.run_it(savedata.on)
        for i in ('amd', 'nvidia'): self.assertEqual(self.profiles[i], {**self.before[i], 'resolution': {'widthPx': 1280, 'heightPx': 720}, 'videoBitRate': 4000, 'videoBufferSize': 8000})
        self.assertEqual(self.profiles['small'], self.before['small'])
        self.run_it(savedata.on)  # a second time must not take the small values for the earlier ones
        self.run_it(savedata.off); self.assertEqual(self.profiles, self.before); self.assertIsNone(savedata.load())
        self.assertIn('already', self.run_it(savedata.off))
    def test_own_changes_stay(self):
        self.run_it(savedata.on); self.profiles['amd'].update(videoBitRate=5000, audioBitRate=128); del self.profiles['nvidia']
        self.run_it(savedata.off); self.assertEqual(self.profiles['amd'], {**self.before['amd'], 'videoBitRate': 5000, 'audioBitRate': 128})
    def test_a_start_or_end_that_fails_halfway_can_be_repaired(self):
        for act in (savedata.on, savedata.off):
            self.broken = 'nvidia'
            with self.assertRaises(OSError): act()
            self.assertIsNotNone(savedata.load()); self.broken = None; self.run_it(savedata.off); self.assertEqual(self.profiles, self.before); self.run_it(savedata.on)
    def test_setting_up_an_nvidia_card_meanwhile(self):
        s = importlib.util.spec_from_file_location('setup_nvidia', SCRIPTS + '/setup-nvidia.py'); nvidia = importlib.util.module_from_spec(s); s.loader.exec_module(nvidia)
        for p in self.profiles.values(): p.update(isDefault=p['id'] == 'amd', hardwareAccelerationMode='vaapi', vaapiDevice='/dev/x')
        self.run_it(savedata.on)
        for only_card, height in ((False, 1080), (True, 720)):  # a new profile is as before; the one that moves to the card stays small, and "off" still knows it
            sent = []
            with mock.patch.object(nvidia, 'tunarr', lambda method, path, body=None: sent.append(body) if body else list(self.profiles.values())): self.run_it(lambda: nvidia.profile(only_card))
            self.assertEqual((sent[0]['resolution']['heightPx'], sent[0]['hardwareAccelerationMode'], sent[0].get('id'), sent[0]['isDefault']), (height, 'cuda', 'amd' if only_card else None, only_card))

if __name__ == '__main__': unittest.main()
