"""Subtitles for another release are put in time with those inside the video, and wrong ones are left alone."""
import json, os, random, subprocess, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../scripts'))
import timing

timing.PROGRAM = os.devnull  # the steps in Python; the app's own tests compare its steps with these


def speech(seed, seconds):
    """Lines as people speak: with pauses that are never the same"""
    r, at, out = random.Random(seed), 5., []
    while at < seconds:
        long = r.uniform(.8, 4)
        out.append((at, at + long))
        at += long + r.choice((.1, .3, r.uniform(.5, 9)))
    return out


def srt(lines):
    f = lambda x: f'{int(x // 3600):02}:{int(x % 3600 // 60):02}:{int(x % 60):02},{int(x * 1000 % 1000):03}'
    return '\n\n'.join(f'{n}\n{f(a)} --> {f(b)}\nLine {n}' for n, (a, b) in enumerate(lines, 1))


class Timing(unittest.TestCase):
    def off(self, text, real):
        self.assertEqual(text.count('Line'), len(real))
        return max(abs(a - b) for (a, _), (b, _) in zip(timing.spans(text), real))

    def test_the_shift_changes_after_the_advertising(self):
        real = speech(1, 1300)
        late = [(a + d, b + d) for a, b in real for d in [1.5 if a < 700 else 3]]
        self.assertGreater(self.off(srt(late), real), 2.9)
        # One track has the lines of many episodes mixed
        text, said = timing.in_time(srt(late), [sorted(x for n in range(9) for x in speech(n + 50, 1300)), real])
        self.assertLess(self.off(text, real), .3)
        self.assertEqual(said, '-1.5 s, then -3.0 s')

    def test_what_is_in_time_stays_as_it_is(self):
        real = speech(2, 1300)
        self.assertEqual(timing.in_time(srt(real), [real]), (srt(real), 'was in time'))

    def test_another_episode_is_refused(self):
        for n in (3, 4):
            self.assertIsNone(timing.in_time(srt(speech(n, 1300)), [speech(n + 20, 1300)]))

    def test_nothing_to_compare_with(self):
        self.assertIsNone(timing.in_time(srt(speech(1, 1300)), []))
        self.assertIsNone(timing.in_time('', [speech(1, 1300)]))

    def test_a_film_is_compared_in_pieces(self):
        real, windows = speech(9, 6000), timing.pieces(100)
        part = sum(n for _, n in windows) / 6000
        pieces = [l for l in real if any(a <= l[0] < a + n for a, n in windows)]
        slow = [((a + 20) / 1.001, (b + 20) / 1.001) for a, b in real]
        text, said = timing.in_time(srt(slow), [pieces], part)
        self.assertLess(self.off(text, real), .5)
        self.assertIn('speed 1.001', said)
        # Another cut: from the middle on, a scene more
        cut = [(a + d, b + d) for a, b in real for d in [0 if a < 3000 else 6]]
        self.assertIsNone(timing.in_time(srt(cut), [pieces], part))
        self.assertIsNone(timing.in_time(srt(speech(10, 6000)), [pieces], part))
        # Many lines just where the pieces are, and a subtitle with only a few lines
        crowd = sorted(speech(10, 6000) + [(a + d, a + d + .8) for a, n in windows for d in range(0, n, 2)])
        self.assertIsNone(timing.in_time(srt(crowd), [pieces], part))
        self.assertIsNone(timing.in_time(srt(real[::12]), [pieces], part))

    def test_the_app_does_the_work_when_it_is_there(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(timing, 'PROGRAM', d + '/at'), mock.patch.object(timing, 'steps', return_value='python'):
            def app(does, size=0):
                with open(d + '/a b', 'w') as f:
                    f.write('#!/bin/sh\n' + does)
                os.chmod(d + '/a b', 0o755)
                with open(d + '/at', 'w') as f:
                    f.write(f'{os.path.getsize(d + "/a b") + size} {d}/a b')
                return timing.in_time('', [])
            self.assertEqual(timing.in_time('', []), 'python')
            self.assertEqual(app('echo \'["new", "+1.0 s"]\''), ('new', '+1.0 s'))
            self.assertIsNone(app('echo null'))
            self.assertEqual(app('exit 2'), 'python')
            self.assertEqual(app('echo null', size=1), 'python')

    def test_too_few_pieces_say_nothing(self):
        real = speech(9, 6000)
        self.assertFalse(timing.steady(real, [l for l in real if l[0] < 60 or 3000 < l[0] < 3060], 0))
        self.assertTrue(timing.steady(real, [l for l in real if l[0] % 1500 < 60], 0))

    def test_whole_seconds(self):
        coarse = lambda seed: [(round(a), max(round(b), round(a) + 1)) for a, b in speech(seed, 1300)]
        self.assertIsNone(timing.in_time(srt(coarse(1)), [coarse(2)]))
        self.assertEqual(timing.in_time(srt(coarse(1)), [coarse(1)])[1], 'was in time')

    def test_the_last_line_is_not_the_latest(self):
        real = speech(1, 1300)
        lines = [(a + 2, b + 2) for a, b in real] + [(0, 0)]
        text, said = timing.in_time(srt(lines), [real[:-40]])
        self.assertTrue(said.startswith('-2.0 s'), said)
        self.assertEqual(timing.spans(text)[-1], (0, 0))

    def test_the_step_is_in_a_pause(self):
        lines = [(0, 2), (3, 5), (20, 22), (23, 25)]
        for shifts, want in (([0, 0, 0, -60], [0, 0, -60, -60]), ([0, -60, -60, -60], [0, 0, -60, -60]), ([0, 0, -60, -60], [0, 0, -60, -60]), ([0, 0, 0, 60], [0, 0, 0, 60])):
            timing.in_a_pause(lines, shifts)
            self.assertEqual(shifts, want)

    def decide(self, fit, away=0, part=1, there=(.9, 30), agree=True, tracks=None, shifts=None):
        """What is done when the measuring says this"""
        lines = [(n * 10, n * 10 + 5) for n in range(30)]
        def follow(moved, track, part=1):
            self.assertLess(len(track), 4 * len(lines), 'the lines of a whole season')
            return away if moved[0][0] >= 130 else fit, list(shifts or [-10] * 30)
        with mock.patch.object(timing, 'follow', follow), mock.patch.object(timing, 'share', return_value=there), mock.patch.object(timing, 'steady', return_value=agree):
            return timing.in_time(srt(lines), tracks or [lines], part)

    def test_the_limits(self):
        self.assertTrue(self.decide(.23))
        self.assertIsNone(self.decide(.19))
        self.assertIsNone(self.decide(.3, away=.25))
        self.assertTrue(self.decide(.3, away=.2))
        film = dict(part=.05)
        self.assertTrue(self.decide(.4, **film))
        self.assertIsNone(self.decide(.37, **film))
        self.assertIsNone(self.decide(.9, there=(.33, 30), **film))
        self.assertTrue(self.decide(.9, there=(.35, 20), **film))
        self.assertIsNone(self.decide(.9, there=(.9, 19), **film))
        self.assertIsNone(self.decide(.9, agree=False, **film))
        self.assertIsNone(self.decide(.9, tracks=[[(n, n + 1) for n in range(120)]]))

    def test_where_the_shift_changes(self):
        lines = timing.spans(self.decide(.9, shifts=[0] * 15 + [-60] * 15)[0])
        self.assertEqual(lines[14:16], [(140, 144), (144, 149)])  # not two lines at once
        # No room for 12 seconds in any pause: it stays. With room beside it, it goes there
        self.assertEqual(self.decide(.9, shifts=[0] * 15 + [-120] * 15)[1], '+0.0 s, then -12.0 s')
        with mock.patch.object(timing, 'in_a_pause') as asked:
            self.decide(.9)
            self.assertEqual(asked.call_count, 1)

    def ffprobe(self, packets, start='0', windows=None):
        out = json.dumps({'packets': [dict(zip(('stream_index', 'pts_time', 'size', 'duration_time'), p)) for p in packets], 'format': {'start_time': start}})
        with mock.patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0, out if packets else 'cut o')) as run:
            return timing.inside('/a.mkv', windows), run.call_args[0][0]

    def test_what_is_inside(self):
        found, _ = self.ffprobe([(2, '1.5', '30', '2'), (2, '8', '30', '1'), (3, '4', '5000'), (3, '6', '40'), (3, '9', '5000')])
        self.assertEqual(found, [[(1.5, 3.5), (8, 9)], [(4, 6), (9, 12)]])  # the second one is pictures
        self.assertEqual(self.ffprobe([(2, '3.5', '30', '2')], start='1.5')[0], [[(2, 4)]])
        self.assertIn('600%660,1800%1860', self.ffprobe([(2, '1', '30', '2')], windows=[(600, 60), (1800, 60)])[1])
        self.assertRaises(OSError, self.ffprobe, [])


if __name__ == '__main__':
    unittest.main()
