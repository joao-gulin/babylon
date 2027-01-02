"""Tests that need no service: python3 -m unittest discover tests"""
import contextlib, io, json, pathlib, sys, tempfile, unittest, wave
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'scripts'))
import listen as li

CONFIG = {'languages': ['pt-BR', 'pt', 'en'], 'not_for': ['pt'], 'downloads': 1000, 'done': {}}


def item(path='/m/Film.mkv', sound=('eng',), subs=()):
    return {'Id': 'a', 'Name': 'Film', 'Type': 'Movie', 'Path': path, 'MediaStreams': [{'Type': 'Audio', 'Language': l} for l in sound] +
            [{'Type': 'Subtitle', 'Language': l, 'IsExternal': True, 'Path': '/x'} for l in subs]}


def said(text, begin=0., step=.3, sure=.95):
    return [(w, begin + n * step, begin + (n + 1) * step, sure) for n, w in enumerate(text.split())]


def texts(heard):
    return ' '.join(w[0] for w in heard)


def whisper(*segments):
    """Its JSON; a segment is [(text, from, to, sure)]. The bytes of a letter can be in two tokens."""
    raw = json.dumps({'result': {'language': 'en'}, 'transcription': [{'tokens': [{'text': t, 'offsets': {'from': a, 'to': b}, 'p': p} for t, a, b, p in s]} for s in segments]}, ensure_ascii=False)
    return raw.encode('latin-1')


class Words(unittest.TestCase):
    def read(self, *segments):
        return li.words(whisper(*segments), lambda t, end=False: t + 10)

    def test_tokens_become_words(self):
        got = self.read([('[_BEG_]', 0, 0, 1), (' mon', 0, 200, 1), ('ologue', 200, 500, .8), ('.', 500, 600, .9), ('[_TT_5]', 600, 600, .1)])
        self.assertEqual(got, [('monologue.', 10, 10.6, .8)])

    def test_a_letter_in_two_tokens(self):
        a, b = (bytes([x]).decode('latin-1') for x in 'ã'.encode())
        self.assertEqual(texts(self.read([(' n' + a, 0, 1, 1), (b + 'o', 1, 2, 1)])), 'não')

    def test_no_sounds_and_no_noise(self):
        self.assertEqual(texts(self.read([(' [loud', 0, 1, 1), (' music]', 1, 2, 1), (' Hi', 2, 3, 1), (' ♪'.encode().decode('latin-1'), 3, 4, 1)], [(' Thanks', 5, 6, .2)])), 'Hi')

    def test_tidy(self):
        self.assertEqual(texts(li.tidy(said("Um, we we gonna smash it, y'all. No no no"), 'en')), "We gonna smash it, y'all. No no no")
        self.assertEqual(texts(li.tidy(said('Um homem'), 'pt')), 'Um homem')


class Merge(unittest.TestCase):
    OLD = [(0, 2, 'I am going to call Brock Samson now.'.split()), (3.5, 5, 'You are not serious about that.'.split())]

    def merged(self, heard, old=None):
        return li.merge(heard, old or self.OLD)

    def test_left_out_words_come_back(self):
        old = [(0, 2, 'Look at that thing.'.split()), (3, 5, 'You cannot be serious about that.'.split())]
        got = self.merged(said('Look at that damn thing.') + said("You gotta be fucking kidding, be serious about that.", 3), old)
        self.assertEqual(got[0], (0, 2, 'Look at that damn thing.'))
        self.assertEqual(len(got), 2)

    def test_slang_names_and_single_words_stay(self):
        old = [(0, 3, "I'm sittin' here with Brock Samson and a permit.".split())]
        self.assertEqual(self.merged(said("I'm sitting here with Brock Sampson and a payment."), old), [(0, 3, "I'm sittin' here with Brock Samson and a permit.")])

    def test_only_what_is_sure(self):
        old = [(0, 2, 'Look at that thing.'.split())]
        self.assertEqual(self.merged(said('Look at that damn thing.', sure=.7), old)[0][2], 'Look at that thing.')

    def test_a_left_out_line_comes_back_in_the_time_of_the_others(self):
        got = self.merged(said(' '.join(self.OLD[0][2]), 1, .2) + said('Get down right now!', 3.8, .1) + said(' '.join(self.OLD[1][2]), 4.5, .2))
        self.assertEqual([x[2] for x in got], [' '.join(self.OLD[0][2]), 'Get down right now!', ' '.join(self.OLD[1][2])])

    def test_a_stuck_whisper(self):
        got = self.merged(said(' '.join(self.OLD[0][2])) + said('no no no no no no no no', 2.1, .1) + said(' '.join(self.OLD[1][2]), 3))
        self.assertEqual(len(got), 2)

    def test_the_subtitle_of_something_else(self):
        self.assertIsNone(li.merge(said('completely different words are spoken here tonight folks'), self.OLD))
        self.assertIsNone(li.merge(said('hello'), []))

    def test_lines_without_descriptions(self):
        self.assertEqual(li.lines('1\n00:00:01,000 --> 00:00:02,000\n<i>HANK: Hi</i> [door slams]\n- Bye\n\n2\n00:00:03,000 --> 00:00:04,000\n(sighs)\n'), [(1, 2, ['Hi', 'Bye'])])


class Subtitle(unittest.TestCase):
    def test_lines_do_not_overlap_and_fit(self):
        text = li.subtitle(li.group(said('word ' * 120) + said('Hey.', 36.2) + said('You.', 40)))
        times = li.timing.spans(text)
        self.assertTrue(all(a < b for a, b in times) and all(x[1] <= y[0] for x, y in zip(times, times[1:])))
        self.assertTrue(all(len(l) <= li.WIDE for l in text.split('\n')))
        self.assertTrue(text.rstrip().endswith('00:00:40,000 --> 00:00:41,000\nYou.'))

    def test_clock(self):
        self.assertEqual(li.clock(3661.9996), '01:01:02,000')


class Listening(unittest.TestCase):
    def test_pieces_and_their_times(self):
        with tempfile.TemporaryDirectory() as d:
            with wave.open(d + '/a.wav', 'wb') as w:
                w.setparams((1, 2, li.RATE, 0, 'NONE', ''))
                w.writeframes(bytes(2 * li.RATE * 60))
            at = li.pack(d + '/a.wav', d + '/b.wav', [(10, 11), (11.2, 12), (50, 51)])
            with wave.open(d + '/b.wav') as w:
                self.assertAlmostEqual(w.getnframes() / li.RATE, 2.3 + 1.3 + 2 * li.GAP, 2)
        self.assertAlmostEqual(at(0), 9.85)
        self.assertAlmostEqual(at(2.5, True), 12.15)  # ends in the silence
        self.assertAlmostEqual(at(2.5), 49.85)        # begins in it
        self.assertAlmostEqual(at(3.7), 50.85)

    def test_the_best_chip(self):
        two = 'ggml_vulkan: 0 = AMD (RADV) | uma: 1 | x\nggml_vulkan: 1 = NVIDIA | uma: 0 | x\n'
        self.assertEqual(li.chip(two), {'GGML_VK_VISIBLE_DEVICES': '1'})
        self.assertEqual(li.chip('load_backend: loaded CUDA backend from x'), {})
        self.assertIsNone(li.chip('load_backend: loaded CPU backend from x'))


class Inside(unittest.TestCase):
    def video(self, *subs, **more):
        x = item(**more)
        x['MediaStreams'] += [{'Type': 'Subtitle', 'IsTextSubtitleStream': True, **s} for s in subs]
        return x

    def test_the_best_one(self):
        eng, por = {'Language': 'eng'}, {'Language': 'por'}
        self.assertEqual(li.inside(self.video(eng, por), CONFIG), (1, 'pt-BR'))
        self.assertEqual(li.inside(self.video({**eng, 'Title': 'English SDH'}, eng), CONFIG), (1, 'en'))
        self.assertEqual(li.inside(self.video({**eng, 'IsExternal': True}, {**eng, 'Title': 'SDH'}), CONFIG), (0, 'en'))
        for bad in ({'IsForced': True}, {'IsTextSubtitleStream': False}, {'Title': 'Signs & Songs'}, {'Title': 'English (Translation Only)'}, {'Language': 'fra'}):
            self.assertIsNone(li.inside(self.video({**eng, **bad}), CONFIG))

    def test_job(self):
        eng = {'Language': 'eng'}
        self.assertEqual(li.job(self.video(eng), CONFIG, {}), 'copy')
        self.assertIsNone(li.job(self.video(eng, sound=['por']), CONFIG, {}))
        self.assertIsNone(li.job(self.video(eng, subs=['eng']), CONFIG, {}))

    def test_copy_keeps_the_lines_but_no_descriptions(self):
        text = ''.join(f'{n}\n00:0{n}:00,000 --> 00:0{n}:02,000\n<i>HANK: Hi</i> [door\nslams]\n- Bye, dawg\n\n' for n in range(1, 7))
        with mock.patch.object(li, 'run', lambda *a: (text, '')):
            self.assertIn('00:01:00,000 --> 00:01:02,000\nHi\n- Bye, dawg\n', li.copy({**item(), 'RunTimeTicks': 7 * 6e8}, 0))
            self.assertIsNone(li.copy({**item(), 'RunTimeTicks': 90 * 6e8}, 0))

    def test_lines_that_are_there_together_keep_their_times(self):
        self.assertEqual(li.timing.spans(li.subtitle([(1, 5, 'a'), (1, 5, 'b'), (2, 2.5, 'c')], True)), [(1, 5), (1, 5), (2, 2.5)])

    def test_it_listens_when_the_one_inside_is_not_complete(self):
        with mock.patch.multiple(li, copy=lambda *a: None, hear=lambda *a: ('en', said('I had to make this from the sound.'))):
            self.assertEqual(li.one(self.video({'Language': 'eng'}), 'copy', CONFIG)[2], 'made from the sound')


class Choice(unittest.TestCase):
    def test_sound(self):
        self.assertEqual(li.sound(item(sound=['fra', 'eng']), CONFIG), (1, 'en', False))
        self.assertEqual(li.sound(item(sound=['jpn']), CONFIG), (0, 'en', True))
        self.assertEqual(li.sound(item(sound=['und']), CONFIG), (0, None, False))
        self.assertIsNone(li.sound(item(sound=['por']), CONFIG))
        self.assertIsNone(li.sound(item(sound=['jpn']), {**CONFIG, 'languages': ['pt']}))

    def test_job(self):
        with tempfile.TemporaryDirectory() as d:
            path = d + '/Film.mkv'
            looked, ours = {**CONFIG, 'done': {path: {'language': None}}}, {**CONFIG, 'done': {path: {'language': 'en'}}}
            self.assertIsNone(li.job(item(path), CONFIG, {}))  # OpenSubtitles.com first
            self.assertEqual(li.job(item(path), looked, {}), 'new')
            self.assertIsNone(li.job(item(path), looked, {path: {'said': 'x'}}))
            self.assertIsNone(li.job(item(path), looked, {path: {'failed': li.TRIES}}))
            pathlib.Path(d + '/Film.eng.srt').write_text('x')
            self.assertEqual(li.job(item(path), ours, {}), 'better')
            self.assertIsNone(li.job(item(path), looked, {}))  # somebody else's file
            self.assertIsNone(li.job(item(path, sound=['jpn']), ours, {}))
            pathlib.Path(d + '/Film.por.srt').write_text('x')
            self.assertIsNone(li.job(item(path), ours, {}))  # the better language is there

    def test_the_old_file_is_kept(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(li, 'BEFORE', d + '/before'):
            file = pathlib.Path(d + '/Film.eng.srt')
            self.assertTrue(li.save(item(d + '/Film.mkv'), 'new', 'en', 'one'))
            self.assertFalse(li.save(item(d + '/Film.mkv'), 'new', 'en', 'two'))
            self.assertEqual(file.read_text(), 'one')
            self.assertTrue(li.save(item(d + '/Film.mkv'), 'better', 'en', 'three'))
            self.assertEqual((file.read_text(), pathlib.Path(d + '/before' + str(file)).read_text()), ('three', 'one'))


class Run(unittest.TestCase):
    def go(self, one, watched=False, trying=False):
        kept = {}
        with tempfile.TemporaryDirectory() as d, mock.patch.multiple(li, HEARD=d + '/heard.json', one=one, watched=lambda: watched, save=mock.DEFAULT, waiting=lambda c, h: [('better', item(f'/m/{n}.mkv')) for n in range(4)]) as m, \
                mock.patch.object(li.shutil, 'which', lambda p: p), mock.patch.object(li.su, 'settings', lambda: CONFIG), contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                li.get(None, trying)
            except SystemExit:
                pass
            kept = li.su.read(d + '/heard.json')
        return kept, m['save'].call_count, out.getvalue()

    def test_all_are_done_once(self):
        kept, saved, _ = self.go(lambda *a: ('en', 'text', 'good'))
        self.assertEqual((len(kept), saved), (4, 4))

    def test_nothing_changes_while_trying_or_when_somebody_watches(self):
        self.assertEqual(self.go(lambda *a: ('en', 'text', 'good'), trying=True)[:2], ({}, 0))
        self.assertEqual(self.go(None, watched=True)[:2], ({}, 0))

    def test_without_whisper_nothing_counts_as_failed(self):
        def missing(*a):
            raise li.NoWhisper('no')
        self.assertEqual(self.go(missing)[:2], ({}, 0))

    def test_three_failures_end_it(self):
        def broken(*a):
            raise OSError('no')
        kept, saved, _ = self.go(broken)
        self.assertEqual((kept, saved), ({f'/m/{n}.mkv': {'failed': 1} for n in range(3)}, 0))


if __name__ == '__main__':
    unittest.main()
