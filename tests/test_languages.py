"""Tests that need no service: python3 -m unittest discover tests"""
import importlib.util, pathlib, re, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('languages', ROOT / 'scripts/languages.py')
la = importlib.util.module_from_spec(spec)
spec.loader.exec_module(la)
IDS = {'Original': -2, 'Unknown': 0, 'English': 1, 'French': 2, 'Japanese': 8, 'Portuguese': 18, 'Czech': 25, 'Portuguese (Brazil)': 30}


def score(title, *languages, wanted=('English', 'Portuguese'), original=()):
    """What Sonarr and Radarr do with the formats: one condition of a sort is enough, but required ones must all fit"""
    total = 0
    for _, points, specs in la.formats(list(wanted), IDS, original):
        ok = True
        for sort in {s['implementation'] for s in specs}:
            fits = [(s, (bool(re.search(s['fields'][0]['value'], title, re.I)) if sort.startswith('Release') else s['fields'][0]['value'] in [IDS[l] for l in languages]) != s['negate']) for s in specs if s['implementation'] == sort]
            ok = ok and any(f for _, f in fits) and all(f for s, f in fits if s['required'])
        total += points if ok else 0
    return total


class Rule(unittest.TestCase):
    def test_order(self):
        both, english, dub, mixed = score('Film 2009 1080p DUAL', 'English'), score('Film 2009 1080p', 'English'), score('Film 2009 Dublado', 'Portuguese (Brazil)'), score('Film 2009 FRENCH ENG', 'English', 'French')
        self.assertGreater(both, english)
        self.assertGreater(english, dub)
        self.assertGreaterEqual(min(dub, mixed), 0)
        self.assertGreater(english, mixed)

    def test_refused(self):
        for title, *languages in (('Film 2009 FRENCH', 'French'), ('Show S01 1080p', 'Japanese'), ('Show S11 CZECH 1080p', 'English'), ('Film 2009 Hindi Dual Audio', 'French')):
            self.assertLess(score(title, *languages), 0, title)

    def test_names_that_only_look_foreign(self):
        for title in ('The Italian Job 2003 1080p', 'The French Dispatch 2021 1080p WEB', 'The Danish Girl 2015 1080p'):
            self.assertEqual(score(title, 'English'), 100, title)

    def test_anime_with_an_english_dub(self):
        self.assertGreater(score('Show S01 1080p Dual Audio', 'Japanese'), 0)

    def test_asian_originals_may_stay(self):
        asian = lambda title, *languages: score(title, *languages, original=['Japanese'])
        own, dub = asian('Show S01 1080p', 'Japanese', 'Original'), asian('Show S01 1080p Dual Audio', 'Japanese', 'Original')
        self.assertGreaterEqual(own, 0)
        self.assertGreater(dub, own)
        self.assertGreater(asian('Show S01 1080p', 'English'), own)
        self.assertGreaterEqual(asian('Show S01 JAPANESE 1080p', 'Japanese', 'Original'), 0)
        self.assertLess(asian('Film 2009 JAPANESE', 'Japanese'), 0)  # an American film
        self.assertLess(asian('Film 2009', 'French', 'Original'), 0)

    def test_another_choice(self):
        self.assertGreater(score('Film 2009 FRENCH', 'French', wanted=['French']), 0)
        self.assertLess(score('Film 2009 1080p', 'English', wanted=['French']), 0)
