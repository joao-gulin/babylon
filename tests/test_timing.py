"""Subtitles for another release are put in time with those inside the video, and wrong ones are left alone."""
import os, random, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../scripts'))
import timing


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
        for n in range(3, 8):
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


if __name__ == '__main__':
    unittest.main()
