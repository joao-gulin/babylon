"""Tests that need no Sonarr: a pretend one answers."""
import datetime as dt, importlib.util, os, pathlib, tempfile, time, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('find_episodes', ROOT / 'scripts/find-episodes.py')
fe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fe)
stamp = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


class FindEpisodes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now, self.sent, self.queue, self.commands = time.time(), [], [], []
        self.show = {'id': 1, 'title': 'Show', 'monitored': True, 'genres': ['Anime'], 'seriesType': 'standard', 'statistics': {'episodeFileCount': 0, 'episodeCount': 12},
                     'seasons': [{'seasonNumber': 1, 'monitored': True}, {'seasonNumber': 2, 'monitored': False}]}
        self.episodes = [self.episode(n) for n in range(1, 13)]
        for p in (mock.patch.object(fe, 'STATE', folder.name + '/state.json'), mock.patch.object(fe, 'call', self.call), mock.patch('builtins.print')):
            p.start()
            self.addCleanup(p.stop)
        (pathlib.Path(folder.name) / 'state.json').write_text('{"since": %f, "done": {}, "anime": []}' % (self.now - 86400))

    def episode(self, n, season=1, searched=3600, **kw):
        return {'id': season * 100 + n, 'seasonNumber': season, 'episodeNumber': n, 'monitored': True, 'hasFile': False, 'airDateUtc': '2001-01-01T00:00:00Z', 'lastSearchTime': stamp(self.now - searched), **kw}

    def call(self, method, path, body=None):
        if method != 'GET':
            self.sent.append((method, path, body))
            if method == 'PUT':
                self.show = body
            return None
        if path == '/command': return self.commands
        if path.startswith('/queue'): return {'records': self.queue}
        if path == '/series': return [dict(self.show)]
        if path == '/series/1': return dict(self.show)
        return self.episodes

    def searched(self):
        return [b['episodeIds'] for m, p, b in self.sent if p == '/command']

    def test_rounds_and_the_type_of_anime(self):
        fe.main([])
        self.assertEqual((self.searched(), self.show['seriesType']), ([list(range(101, 111))], 'anime'))
        fe.main([])
        self.assertEqual(self.searched()[1:], [[111, 112]])
        fe.main([])  # nothing left: back to one search per season
        self.assertEqual((len(self.searched()), self.show['seriesType']), (2, 'standard'))
        fe.main([])
        self.assertEqual(len(self.sent), 4)

    def test_a_show_that_is_no_anime_keeps_its_type(self):
        self.show['genres'] = ['Drama']
        fe.main([])
        self.assertEqual([p for _, p, _ in self.sent], ['/command'])

    def test_what_is_not_searched(self):
        self.episodes = [self.episode(1, hasFile=True), self.episode(2, monitored=False), self.episode(3, airDateUtc='2999-01-01T00:00:00Z'), self.episode(4, lastSearchTime=None),
                         self.episode(5, searched=60), self.episode(6, searched=2 * 86400), self.episode(7, season=2)]
        fe.main([])
        self.assertEqual(self.sent, [])

    def test_waits_for_downloads_and_other_searches(self):
        self.queue = [{'seriesId': 1, 'seasonNumber': 1}]
        fe.main([])
        self.queue, self.commands = [], [{'name': 'SeasonSearch', 'status': 'started'}]
        fe.main([])
        self.assertEqual(self.sent, [])

    def test_a_new_search_starts_it_again(self):
        done = {'101': self.now - 86400}
        self.assertEqual(len(fe.left_over([self.episode(1)], set(), done, 0, self.now)), 1)
        self.assertEqual(fe.left_over([self.episode(1, searched=86000)], set(), done, 0, self.now), [])

    def test_list_changes_nothing(self):
        before = pathlib.Path(fe.STATE).read_text()
        fe.main(['--list'])
        self.assertEqual((self.sent, pathlib.Path(fe.STATE).read_text()), ([], before))

    def test_first_round_leaves_old_searches_alone(self):
        os.remove(fe.STATE)
        fe.main([])
        self.assertEqual(self.sent, [])


if __name__ == '__main__':
    unittest.main()
