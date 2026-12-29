"""Tests that need no service: python3 -m unittest discover tests"""
import importlib.util, pathlib, tempfile, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('subtitles', ROOT / 'scripts/subtitles.py')
su = importlib.util.module_from_spec(spec)
spec.loader.exec_module(su)


def item(path='/m/Film.2003.1080p.BluRay.x264-GRP.mkv', sound=('eng',), subs=(), kind='Movie', **more):
    return {'Id': 'a', 'Name': 'Film', 'Type': kind, 'Path': path, 'RunTimeTicks': 100 * 600000000, **more, 'MediaStreams':
            [{'Type': 'Video', 'RealFrameRate': 23.976}] + [{'Type': 'Audio', 'Language': l} for l in sound] + [{'Type': 'Subtitle', 'Language': l, 'IsExternal': e, 'Path': '/x'} for l, e in subs]}


def sub(name, **more):
    return {'Id': name, 'Name': name, 'Format': 'srt', 'DownloadCount': 10, **more}


def srt(last, lines=400):
    return '\n'.join(f'{n}\n00:00:01,000 --> {int(last * n / lines) // 60:02}:{int(last * n / lines) % 60:02}:00,000\nHi\n' for n in range(1, lines + 1))


CONFIG = {'languages': ['pt-BR', 'pt', 'en'], 'not_for': ['pt'], 'done': {}}


class Needs(unittest.TestCase):
    def test_sound(self):
        self.assertTrue(su.needs(item(), CONFIG, 1e9))
        self.assertTrue(su.needs(item(sound=['eng', 'por']), CONFIG, 1e9))
        self.assertFalse(su.needs(item(sound=['por']), CONFIG, 1e9))

    def test_only_separate_files_count(self):
        self.assertTrue(su.needs(item(subs=[('por', False)]), CONFIG, 1e9))
        self.assertFalse(su.needs(item(subs=[('por', True)]), CONFIG, 1e9))
        self.assertTrue(su.needs(item(subs=[('eng', True)]), CONFIG, 1e9))

    def test_waits_before_it_looks_again(self):
        c = {**CONFIG, 'done': {item()['Path']: {'language': None, 'time': 1e9}}}
        self.assertFalse(su.needs(item(), c, 1e9 + 86400))
        self.assertTrue(su.needs(item(), c, 1e9 + su.AGAIN + 1))


class Choice(unittest.TestCase):
    def order(self, *subs, **more):
        with mock.patch.object(su, 'ask', return_value=list(subs)):
            return [r['Name'] for r in su.search(item(**more), 'pt-BR')]

    def test_best_first(self):
        self.assertEqual(self.order(sub('Film.2003.WEB-DL', DownloadCount=90000), sub('Film.2003.BluRay-GRP'), sub('x', IsHashMatch=True)), ['x', 'Film.2003.BluRay-GRP', 'Film.2003.WEB-DL'])

    def test_refused(self):
        self.assertEqual(self.order(sub('a', AiTranslated=True), sub('b', MachineTranslated=True), sub('c', Forced=True), sub('d', Format='ass'), sub('e', FrameRate=25.0)), [])

    def test_right_episode(self):
        self.assertEqual(self.order(sub('Show S01E02'), sub('Show S01E03'), kind='Episode', ParentIndexNumber=1, IndexNumber=3), ['Show S01E03'])

    def test_length(self):
        self.assertIsNone(su.fits(srt(95), 100, 'Movie'))
        self.assertEqual(su.fits(srt(110), 100, 'Movie'), 'longer than the video')
        self.assertEqual(su.fits(srt(50), 100, 'Movie'), 'ends too early')
        self.assertEqual(su.fits('no more downloads today', 100, 'Movie'), 'almost empty')

    def test_number_for_the_plugin(self):
        self.assertEqual(su.number('a1_srt-pt-BR-123'), 'a1_srt-pt-123')
        self.assertEqual(su.number('a1_srt-en-123'), 'a1_srt-en-123')

    def test_letters(self):
        self.assertEqual(su.text('não'.encode('cp1252')), 'não')
        self.assertEqual(su.text('\ufeffnão'.encode()), 'não')


class Files(unittest.TestCase):
    def run_one(self, folder, c, found):
        def ask(path, method='GET', raw=False):
            return srt(95).encode() if raw else found.get(path.rsplit('/', 1)[1], [])
        with mock.patch.object(su, 'ask', ask), mock.patch('builtins.print'):
            return su.one(item(path=f'{folder}/Film.mkv'), c)

    def test_next_language(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.run_one(d, CONFIG, {'en': [sub('Film')]}), 'en')
            self.assertEqual([p.name for p in pathlib.Path(d).iterdir()], ['Film.eng.srt'])

    def test_only_its_own_file_is_replaced(self):
        with tempfile.TemporaryDirectory() as d:
            mine = pathlib.Path(d, 'Film.por.srt')
            mine.write_text('old')
            self.assertIsNone(self.run_one(d, CONFIG, {'pt-BR': [sub('Film')]}))
            self.assertEqual(mine.read_text(), 'old')
            c = {**CONFIG, 'done': {f'{d}/Film.mkv': {'language': 'pt', 'time': 0}}}
            self.assertEqual(self.run_one(d, c, {'pt-BR': [sub('Film')]}), 'pt-BR')
            self.assertNotEqual(mine.read_text(), 'old')


if __name__ == '__main__':
    unittest.main()
