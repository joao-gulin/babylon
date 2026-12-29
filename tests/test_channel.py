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
