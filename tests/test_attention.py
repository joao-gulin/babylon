"""Tests that need no service: python3 -m unittest discover tests"""
import datetime as dt, importlib.util, pathlib, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('attention', ROOT / 'scripts/attention.py')
at = importlib.util.module_from_spec(spec)
spec.loader.exec_module(at)


def release(title='Film 2020 1080p WEB-DL', resolution=1080, source='webdl', **kw):
    return {'title': title, 'quality': {'quality': {'resolution': resolution, 'source': source, 'modifier': 'none'}}, 'size': 6e9, 'languages': [{'name': 'English'}], 'rejections': [], 'downloadAllowed': True, **kw}


class Problems(unittest.TestCase):
    def film(self, name, number):
        return {'uuid': name, 'title': name, 'year': 2020, 'genres': [], 'identifiers': [{'type': 'tmdb', 'id': str(number)}]}

    def test_films(self):
        fact = {'audio': ['eng'], 'hdr4k': False, 'language': 'English', 'votes': 0, 'keywords': []}
        channels = {'dubs': {'slug': 'dubs', 'name': 'Dubs', 'number': 1, 'audio': ['por', 'eng'], 'movies': {'rules': [{'order': 1, 'audio': ['por']}], 'include': ['Pinned'], 'without_4k_hdr': True}}}
        films = [self.film(n, i) for i, n in enumerate(('Heavy', 'Russian', 'Pinned', 'Good', 'Other'), 1)]
        facts = {'Heavy': {**fact, 'hdr4k': True}, 'Russian': {**fact, 'audio': ['rus']}, 'Pinned': fact, 'Good': {**fact, 'audio': ['por']}, 'Other': fact}
        found = at.film_problems(films, channels, facts, 2026)
        self.assertEqual([x['id'] for x in found], ['hdr:1', 'dub:2:eng', 'norule:Other', 'dub:3:por'])
        self.assertIn('Russian', found[1]['detail'])

    def test_files(self):
        movie = lambda name, real, said=112: {'tmdbId': 1, 'title': 'Scream', 'year': 1996, 'runtime': said, 'movieFile': {'relativePath': name, 'mediaInfo': {'runTime': real}}}
        bad = lambda *a: len(at.file_problems([movie(*a)]))
        self.assertEqual(bad('Scream Franchise 6 Films 1996-2023 1080p.mkv', '2:03:00'), 1)
        self.assertEqual(bad('Scream.Collection.1080p.mkv', '1:52:00'), 0)  # one film of a collection, with the right length
        self.assertEqual(bad('Scream.1996.mkv', '0:45:00'), 1)
        self.assertEqual((bad('Scream.1996.mkv', '3:00:00'), bad('Scream.1996.Extended.mkv', '3:00:00')), (1, 0))
        self.assertEqual((bad('Scream.1996.mkv', '0:00:00'), bad('Scream.1996.mkv', '1:51:00'), len(at.file_problems([{'title': 'x'}]))), (0, 0, 0))

    def test_downloads(self):
        q = [{'id': 1, 'downloadId': 'A', 'title': 'x', 'trackedDownloadStatus': 'warning', 'statusMessages': [{'messages': ['No files']}]}, {'id': 2, 'downloadId': 'A', 'trackedDownloadStatus': 'warning'}, {'id': 3, 'trackedDownloadStatus': 'ok', 'status': 'downloading'}]
        self.assertEqual([(x['id'], x['detail']) for x in at.queue_problems('sonarr', q)], [('queue:sonarr:1', 'No files')])
        now = dt.datetime(2026, 12, 29, tzinfo=dt.timezone.utc)
        t = lambda n, made, **kw: {'id': n, 'name': 'x', 'hash': f'H{n}', 'created_at': made, 'download_present': False, 'download_state': 'stalled', **kw}
        found = at.torbox_problems([t(1, '2026-12-01T00:00:00Z'), t(2, '2026-12-28T20:00:00Z'), t(3, '2026-12-01T00:00:00Z', download_present=True), t(4, None), t(5, '2026-12-01T00:00:00Z')], now, {'h5'})
        self.assertEqual([x['id'] for x in found], ['torbox:1'])


class BetterFile(unittest.TestCase):
    def test_which_releases(self):
        self.assertTrue(at.usable(release(rejections=['Existing file meets cutoff: Remux-2160p']), None))
        for wrong in (release(resolution=2160), release(source='cam'), release('Film 2020.UHD.2160p.HDR'), release('Film Trilogy 1080p'), release('Film 2020 1080p DV'), release(size=40e9), release(rejections=['Wrong movie']), release(downloadAllowed=False)):
            self.assertFalse(at.usable(wrong, None), wrong)

    def test_portuguese(self):
        for title, yes in (('Filme 2020 1080p Dublado', True), ('Film 2020 1080p BluRay DUAL 5.1', True), ('Film 2020 1080p Dual Audio [Hindi + English]', False), ('Film 2020 MULTi VFF 1080p', False), ('Film 2020 1080p', False)):
            self.assertEqual(at.usable(release(title), 'por'), yes, title)
        self.assertFalse(at.usable(release('Film 2020 1080p DUAL', languages=[{'name': 'Hindi'}, {'name': 'English'}]), 'por'))

    def test_the_file_is_judged(self):
        facts = {'width': 1920, 'minutes': 100, 'audio': {'eng', 'por'}}
        self.assertIsNone(at.wrong_with(facts, 'por', 101))
        self.assertIsNone(at.wrong_with(facts, None, 0))
        for f, want in ((None, None), ({**facts, 'width': 3840}, None), ({**facts, 'audio': {'eng'}}, 'por'), ({**facts, 'minutes': 40}, None)):
            self.assertTrue(at.wrong_with(f, want, 101))


if __name__ == '__main__':
    unittest.main()
