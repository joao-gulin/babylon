"""Tests that need no service: python3 -m unittest discover tests"""
import contextlib, importlib.util, io, json, pathlib, subprocess, sys, tempfile, unittest, urllib.error
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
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
            return su.one(item(path=f'{folder}/Film.mkv'), c)[0]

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

    def timed(self, d, answers, tracks=([[(1, 2)]], 1)):
        """What is written when the subtitles inside the video say this of the first, the second..."""
        with mock.patch.object(su, 'tracks', side_effect=tracks if isinstance(tracks, OSError) else None, return_value=tracks), \
                mock.patch.object(su.timing, 'in_time', side_effect=answers) as asked:
            self.run_one(d, CONFIG, {'pt-BR': [sub('Film'), sub('Film 2'), sub('Film 3')]})
        return pathlib.Path(d, 'Film.por.srt').read_text(), asked.call_count

    def test_the_first_that_fits_the_video_is_taken(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.timed(d, [None, ('second', '+1.0 s'), ('third', '')]), ('second', 2))
        with tempfile.TemporaryDirectory() as d:  # better one that is a bit off than none
            self.assertEqual(self.timed(d, [None] * 3), (srt(95), 3))
        with tempfile.TemporaryDirectory() as d:  # nothing to compare with, so no more downloads either
            self.assertEqual(self.timed(d, [None] * 3, ([], 1)), (srt(95), 0))
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.timed(d, [None] * 3, OSError('away')), (srt(95), 0))

    def test_a_refused_second_download_keeps_the_first(self):
        def ask(path, method='GET', raw=False):
            if raw and 'n2' in path:
                raise urllib.error.HTTPError(path, 406, 'no', {}, None)
            return srt(95).encode() if raw else [{**sub('Film'), 'Id': 'n1'}, {**sub('Film'), 'Id': 'n2'}]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(su, 'ask', ask), mock.patch('builtins.print'), \
                mock.patch.object(su, 'tracks', return_value=([[(1, 2)]], 1)), mock.patch.object(su.timing, 'in_time', return_value=None):
            self.assertEqual(su.one(item(path=f'{d}/Film.mkv'), CONFIG), ('pt-BR', 'does not fit, so its times stay'))

    def test_older_ones_that_are_left_alone(self):
        with tempfile.TemporaryDirectory() as d:
            film, file = {**item(path=f'{d}/Film.mkv'), 'Id': 'a'}, pathlib.Path(d, 'Film.por.srt')
            file.write_text('old')
            done = {'language': 'pt-BR', 'time': int(file.stat().st_mtime)}
            with mock.patch.object(su, 'DONE', f'{d}/done.json'), mock.patch('builtins.print'), mock.patch('time.sleep'), mock.patch.object(su, 'tracks', side_effect=OSError('away')) as read:
                c = {**CONFIG, 'done': {film['Path']: dict(done, time=done['time'] - 9999)}}
                su.put_in_time([film], {}, c, 5)  # somebody changed it since
                self.assertEqual(read.call_count, 0)
                c['done'][film['Path']] = done
                su.put_in_time([film], {}, c, 5)
                su.put_in_time([film], {}, c, 5)
                self.assertEqual((read.call_count, done['timed'], file.read_text()), (1, 'could not be read: away', 'old'))

    def test_older_ones_are_put_in_time_once(self):
        with tempfile.TemporaryDirectory() as d:
            film, file = item(path=f'{d}/Film.mkv'), pathlib.Path(d, 'Film.por.srt')
            file.write_text('old')
            film['Id'], c = 'a', {**CONFIG, 'done': {f'{d}/Film.mkv': {'language': 'pt-BR', 'time': int(file.stat().st_mtime)}}}
            with mock.patch.object(su, 'tracks', return_value=([[(1, 2)]], 1)), mock.patch.object(su.timing, 'in_time', return_value=('new', '+1.0 s')) as asked, \
                    mock.patch.object(su, 'DONE', f'{d}/done.json'), mock.patch('builtins.print'), mock.patch('time.sleep'):
                su.put_in_time([film], {}, c, 5, trying=True)
                self.assertEqual((file.read_text(), c['done'][film['Path']].get('timed')), ('old', None))
                su.put_in_time([film], {}, c, 5)
                self.assertEqual((file.read_text(), c['done'][film['Path']]['timed']), ('new', '+1.0 s'))
                su.put_in_time([film], {}, c, 5)
                self.assertEqual(asked.call_count, 2)


class Login(unittest.TestCase):
    """A pretend Jellyfin. The settings files are in a folder of their own."""
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.saved, self.calls, self.answer = {'Username': '', 'Password': '', 'CustomApiKey': 'x', 'CredentialsInvalid': True}, [], {'Downloads': 20}
        for name, value in (('CONFIG', d.name + '/s.json'), ('DONE', d.name + '/d.json'), ('ask', self.ask), ('systemctl', self.systemctl)):
            p = mock.patch.object(su, name, value)
            p.start()
            self.addCleanup(p.stop)

    def systemctl(self, *args):
        self.calls.append(args[0])
        return subprocess.CompletedProcess(args, 0, 'active', '')

    def ask(self, path, method='GET', raw=False, body=None):
        if path == '/Plugins':
            return [{'Name': su.PLUGIN, 'Status': 'Active', 'Id': 'p'}]
        if path.endswith('ValidateLoginInfo'):
            if body['Password'] != 'right':
                raise urllib.error.HTTPError(path, 401, 'no', {}, None)
            return self.answer
        if path == '/Plugins/p/Configuration':
            if method == 'POST':
                self.saved = body
            return self.saved
        return {'Items': []}

    def say(self, f, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            f(*args)
        return out.getvalue()

    def test_connect(self):
        self.say(su.connect, {'username': ' me ', 'password': 'right', 'languages': ['pt-BR', 'en'], 'not_for': ['pt']})
        self.assertEqual(self.saved, {'Username': 'me', 'Password': 'right', 'CustomApiKey': 'x', 'CredentialsInvalid': False})
        self.assertIn('enable', self.calls)
        said = self.say(su.status)
        self.assertNotIn('right', said)
        self.assertEqual([json.loads(said)[k] for k in ('connected', 'downloads', 'languages')], [True, 20, ['pt-BR', 'en']])

    def test_wrong_login_is_not_saved(self):
        with self.assertRaisesRegex(SystemExit, 'did not accept'):
            su.connect({'username': 'me', 'password': 'wrong', 'languages': ['en']})
        self.assertEqual((self.saved['Username'], self.calls), ('', []))

    def test_languages_alone(self):
        self.assertRaises(SystemExit, su.connect, {'languages': ['en']})  # no login yet
        self.saved.update(Username='me', Password='right')
        self.say(su.connect, {'username': '', 'password': '', 'languages': ['en']})
        self.assertEqual((su.settings()['languages'], self.saved['Password']), (['en'], 'right'))

    def test_disconnect(self):
        self.saved.update(Username='me', Password='right')
        self.say(su.disconnect)
        self.assertEqual((self.saved['Username'], self.saved['Password'], self.saved['CustomApiKey']), ('', '', 'x'))


if __name__ == '__main__':
    unittest.main()
