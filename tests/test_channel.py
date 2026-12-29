"""Tests that need no Tunarr: python3 -m unittest discover tests"""
import datetime as dt, importlib.util, json, os, pathlib, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('channel', ROOT / 'scripts/channel.py')
ch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ch)


def config(**kw):
    c = {**ch.DEFAULTS, 'name': 'Test', 'number': 5, 'slug': 'test', 'groups': [{'shows': ['A']}], **kw}
    c['cards'] = {**ch.CARDS, **kw.get('cards', {})}
    return c


class Settings(unittest.TestCase):
    def test_good(self):
        self.assertEqual(ch.check(config()), [])

    def test_examples_are_valid(self):
        for f in (ROOT / 'channels/examples').glob('*.json'):
            c = {**config(), **json.loads(f.read_text())}
            self.assertEqual(ch.check(c), [], f.name)

    def test_bad(self):
        for wrong in ({'number': '5'}, {'number': True, 'name': ''}, {'kind': 'radio'}, {'groups': []}, {'start_every_minutes': 0},
                      {'clips': {'adds': '/x'}}, {'mix': {'ads': -1}}, {'groups': [{'share': 0, 'shows': ['A']}]}):
            self.assertTrue(ch.check(config(**wrong)), wrong)

    def test_names_cannot_leave_the_folder(self):
        for name in ('../x', '/etc/x', '', 'A b', '-x'):
            with self.assertRaises(SystemExit):
                ch.load(name)


class Adopting(unittest.TestCase):
    """Settings for a channel that somebody made in Tunarr."""
    def channel(self, **kw):
        return {'id': 'c1', 'name': 'Old', 'number': 7, 'guideFlexTitle': 'Pause', 'transcodeConfigId': 'e', 'streamSelectionProfileId': 'p', **kw}

    def read(self, lineup, programs, schedule=None, lists={}, weights={}, custom={}, profiles=[]):
        shown = {k: {'program': {'uuid': k, **v}} for k, v in programs.items()}
        c, notes = ch.settings_from(self.channel(), {'lineup': lineup, 'programs': shown, 'schedule': schedule}, lists, weights, custom, {'e': 'HD'}, profiles)
        self.assertEqual(ch.check({**ch.DEFAULTS, **c}), [])
        return c, notes

    def test_films_and_breaks(self):
        film = lambda i: {'type': 'content', 'id': i, 'duration': 100}
        filler = lambda i, at: {'type': 'filler', 'id': 'x', 'fillerListId': i, 'fillerType': at, 'duration': 5}
        slot = {'type': 'custom-show', 'customShowId': 's', 'order': 'shuffle', 'filler': [{'types': ['post'], 'fillerListId': 'o'}, {'types': ['pre'], 'fillerListId': 'i'}, {'types': ['mid'], 'fillerListId': 'a'}],
                'midRoll': {'maxBreaks': 1, 'breakDurationMs': 120000, 'minProgramDurationMs': 3600000}}
        lists = {'o': (['/m/start'], 1), 'i': (['/m/end'], 1), 't': (['/m/later'], 1), 'a': (['/m/adverts'], 9), 'p': (['/m/promos'], 4)}
        profile = {'uuid': 'p', 'rules': [{'condition': 'true', 'audioAction': {'type': 'by_language', 'languages': ['por']}, 'subtitleAction': {'type': 'by_language', 'languages': ['eng'], 'allowImageBased': False}}]}
        c, _ = self.read([film('a'), filler('o', 'post'), filler('t', 'post'), filler('i', 'pre'), film('b')], {'a': {'type': 'movie', 'title': 'A', 'year': 1999}, 'b': {'type': 'movie', 'title': 'B', 'year': None}},
                         {'type': 'random', 'padMs': 600000, 'slots': [slot]}, lists, {'a': 65, 'p': 27}, {'s': [{'uuid': 'c', 'type': 'movie', 'title': 'C', 'year': 2001}]}, [profile])
        self.assertEqual(c['movies'], {'only_listed': True, 'include': ['A (1999)', 'B', 'C (2001)']})
        self.assertEqual(c['clips'], {'break-out': ['/m/start'], 'break-in': ['/m/end'], 'tonight': ['/m/later'], 'ads': ['/m/adverts'], 'promos': ['/m/promos']})
        self.assertEqual((c['mix'], c['breaks'], c['start_every_minutes']), ({'ads': 65, 'promos': 27, 'bumps': 0}, {'per_program': 1, 'minutes': 2, 'only_over_minutes': 60}, 10))
        self.assertEqual((c['tunarr_id'], c['encoding'], c['audio'], c['subtitles'], c['break_title']), ('c1', 'HD', ['por'], ['eng'], 'Pause'))

    def test_shows_without_a_schedule(self):
        episode = lambda s: {'type': 'episode', 'show': {'uuid': s, 'title': s.upper()}}
        c, _ = self.read([{'type': 'content', 'id': 'e1', 'duration': 90}, {'type': 'content', 'id': 'e2', 'duration': 10}, {'type': 'flex', 'duration': 5}], {'e1': episode('x'), 'e2': episode('y')})
        self.assertEqual([(g['share'], g['shows']) for g in c['groups']], [(90, ['X']), (10, ['Y'])])
        self.assertEqual((c['kind'], c['breaks']['per_program'], c['start_every_minutes']), ('shows', 0, 30))

    def test_what_is_lost_is_said(self):
        _, notes = self.read([{'type': 'content', 'id': 'a', 'duration': 9}, {'type': 'content', 'id': 'e', 'duration': 5}],
                             {'a': {'type': 'movie', 'title': 'A', 'year': 1}, 'e': {'type': 'episode', 'show': {'uuid': 's', 'title': 'S'}}}, {'type': 'time', 'slots': []})
        self.assertEqual(len(notes), 2)

    def test_empty_channel_is_refused(self):
        with self.assertRaises(SystemExit):
            self.read([{'type': 'flex', 'duration': 5}], {})

    def test_groups_give_the_weights_back(self):
        # Weights as schedule() makes them, from groups of 75 and 25
        sizes = {'a': 60, 'b': 20, 'c': 10}
        weights = {'a': 225, 'b': 75, 'c': 100}
        self.assertEqual([(g['share'], g['shows']) for g in ch.group_shows(weights, sizes)], [(25, ['c']), (75, ['a', 'b'])])


class Breaks(unittest.TestCase):
    clips = {k: [{'uuid': k, 'duration': 5}] for k in ch.FIXED}
    lists = {k: 'list-' + k for k in ch.FIXED}

    def lay(self, *lineup):
        out, _ = ch.lay_out(list(lineup), self.clips, self.lists)
        return [(x.get('id', 'flex'), x['duration']) for x in out]

    def test_order_and_length(self):
        a, b = {'type': 'content', 'id': 'a', 'duration': 100}, {'type': 'content', 'id': 'b', 'duration': 100}
        gap = {'type': 'flex', 'duration': 60}
        self.assertEqual(self.lay(a, gap, b), [('a', 100), ('break-out', 5), ('tonight', 5), ('flex', 45), ('break-in', 5), ('b', 100)])

    def test_short_gap(self):
        a = {'type': 'content', 'id': 'a', 'duration': 100}
        self.assertEqual(self.lay(a, {'type': 'flex', 'duration': 7}, a), [('a', 100), ('flex', 2), ('break-in', 5), ('a', 100)])
        self.assertEqual(self.lay(a, {'type': 'flex', 'duration': 3}, a), [('a', 100), ('flex', 3), ('a', 100)])

    def test_twice_gives_the_same(self):
        a = {'type': 'content', 'id': 'a', 'duration': 100}
        once, _ = ch.lay_out([a, {'type': 'flex', 'duration': 60}, a], self.clips, self.lists)
        self.assertEqual(ch.lay_out(once, self.clips, self.lists)[0], once)


class Tonight(unittest.TestCase):
    guide = '<tv><channel id="c"><display-name>5 Test</display-name></channel><channel id="d"><display-name>6 Other</display-name></channel>' + ''.join(
        f'<programme channel="{c}" start="{s} +0000"><title>{t}</title></programme>' for c, s, t in (
            ('c', '20260110180000', 'Too early'), ('c', '20260110190000', 'First'), ('c', '20260110203000', 'Break'),
            ('d', '20260110210000', 'Elsewhere'), ('c', '20260111010000', 'Late'), ('c', '20260111040000', 'Too late'))) + '</tv>'

    def titles(self, *when):
        now = dt.datetime(*when, tzinfo=dt.timezone.utc)
        return [t for _, t in ch.tonight_programmes(config(), self.guide, now)]

    def test_evening(self):
        self.assertEqual(self.titles(2026, 1, 10, 12), ['First', 'Late'])

    def test_after_midnight_is_the_same_evening(self):
        self.assertEqual(self.titles(2026, 1, 11, 1), ['First', 'Late'])


if __name__ == '__main__':
    unittest.main()
