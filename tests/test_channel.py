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


class WhatIsOnAir(unittest.TestCase):
    M = ch.MINUTE

    def measure(self, *parts, start=0, now=0, wanted=0, missing=()):
        """parts: (kind, minutes) or (kind, minutes, start in the film)"""
        lineup = []
        for kind, minutes, *at in parts:
            if kind in ('flex', 'pre', 'mid'):
                lineup.append({'type': 'flex' if kind == 'flex' else 'filler', 'fillerType': kind, 'duration': minutes * self.M})
            else:
                lineup.append({'type': 'custom', 'id': kind, 'duration': minutes * self.M, 'startOffsetMs': at[0] if at else 0})
        return ch.checkup.measure(lineup, {k: k.upper() for k in 'abc'}, start, now * self.M, 30 * self.M, wanted, missing)

    def test_good(self):
        m = self.measure(('a', 20), ('flex', 5), ('a', 30, 20), ('flex', 5), ('b', 60))
        self.assertEqual((m['programmes'], m['titles'], m['problems'], m['planned_until']), (2, 2, [], 120 * self.M))

    def test_a_film_too_soon(self):
        m = self.measure(('a', 60), ('b', 60), ('a', 60), wanted=3)
        self.assertEqual((m['shortest_gap']['hours'], m['shortest_gap']['title']), (2, 'A'))
        self.assertIn('1 titles come back before 3 hours', m['problems'][0])
        self.assertEqual(self.measure(('a', 60), ('b', 60), ('a', 60), wanted=2)['problems'], [])

    def test_what_was_shown_before_counts(self):
        m = self.measure(('a', 60), ('b', 60), ('a', 60), now=90, wanted=3)
        self.assertEqual((m['programmes'], len(m['problems'])), (1, 1))

    def test_the_schedule_plays_again(self):
        self.assertEqual(self.measure(('a', 60), ('b', 60), now=250)['planned_until'], 360 * self.M)

    def test_wrong_start_times(self):
        self.assertIn('2 of 2 programmes do not start on a round time, mostly 60 seconds too late', self.measure(('flex', 1), ('a', 60), ('b', 60))['problems'][0])
        # A clip that starts on the round time belongs to the programme after it, one in the middle does not
        self.assertEqual(self.measure(('pre', 1), ('a', 59), ('pre', 1), ('b', 59))['problems'], [])
        self.assertEqual(self.measure(('mid', 1), ('a', 59))['off_time'], 1)
        self.assertEqual(self.measure(('a', 45), ('b', 45))['off_time'], 0)  # a quarter is round too

    def test_breaks_and_missing_files(self):
        self.assertEqual(self.measure(('a', 60), ('flex', 60), ('b', 60))['problems'], ['A break of 60 minutes'])
        self.assertIn('1 titles are missing in Jellyfin', self.measure(('a', 60), ('b', 60), missing={'b'})['problems'][0])
        self.assertIn('no longer knows', self.measure(('x', 60))['problems'][0])
        self.assertEqual(ch.checkup.measure([], {}, 0, 0, 30)['problems'], ['Its schedule is empty'])

    def test_films_on_two_channels(self):
        self.assertEqual(ch.checkup.shared({'One': {1: 'A', 2: 'B'}, 'Two': {2: 'B'}}), [{'title': 'B', 'channels': ['One', 'Two']}])


class NoEpisodeTooSoon(unittest.TestCase):
    M = ch.MINUTE

    def one(self, name, length=20):
        half = length * self.M // 2
        return [{'type': 'content', 'id': name, 'duration': half, 'durationMs': half, 'startOffsetMs': 0}, {'type': 'flex', 'duration': 3 * self.M},
                {'type': 'content', 'id': name, 'duration': half, 'durationMs': half, 'startOffsetMs': half}, {'type': 'filler', 'fillerType': 'post', 'duration': self.M}, {'type': 'flex', 'duration': (26 - length) * self.M}]

    def run_it(self, names, shows, groups, gap, begin=0, last=()):
        lineup = [x for n in names for x in self.one(n)]
        shows = {s: {e: d * self.M for e, d in es.items()} for s, es in shows.items()}
        new, done = ch.repeats.spread(lineup, 0, begin * self.M, shows, groups, gap * self.M, dict(last))
        self.assertEqual([t for t, _ in ch.airings(new, 0)], [t for t, _ in ch.airings(lineup, 0)])
        self.assertEqual(sum(x['duration'] for x in new), sum(x['duration'] for x in lineup))
        return [e for _, e in ch.airings(new, 0)], done, new

    def test_another_episode_of_the_show(self):
        on, done, new = self.run_it('aab', {'S': {'a': 20, 'b': 20, 'c': 22}}, [['S']], 60)
        self.assertEqual((on[0], len(set(on)), done['too_soon'], done['shows']), ('a', 3, 0, 0))
        c = [x for x in new if x.get('id') == 'c']
        self.assertEqual([(x['startOffsetMs'], x['duration']) for x in c], [(0, 11 * self.M), (11 * self.M, 11 * self.M)])

    def test_what_is_fine_stays(self):
        self.assertEqual(self.run_it('abcab', {'S': {'a': 20, 'b': 20, 'c': 20}}, [['S']], 90)[1], {'episodes': 0, 'shows': 0, 'too_soon': 0})

    def test_another_show_of_the_group(self):
        on, done, _ = self.run_it('aa', {'S': {'a': 20}, 'T': {'t': 20}, 'U': {'u': 20}}, [['S', 'U'], ['T']], 60)
        self.assertEqual((on, done['shows']), (['a', 'u'], 1))

    def test_as_well_as_it_can(self):
        on, done, _ = self.run_it('aab', {'S': {'a': 20, 'b': 20}}, [['S']], 600)
        self.assertEqual((on, done['too_soon']), (['a', 'b', 'a'], 1))

    def test_not_what_is_on_now_and_it_knows_what_was(self):
        shows = {'S': {'a': 20, 'b': 20}}
        self.assertEqual(self.run_it('aa', shows, [['S']], 60, begin=30)[0], ['a', 'b'])
        self.assertEqual(self.run_it('aa', shows, [['S']], 60, begin=60)[0], ['a', 'a'])
        self.assertEqual(self.run_it('a', shows, [['S']], 60, last={'a': -self.M})[0], ['b'])

    def test_a_length_that_does_not_fit(self):
        self.assertIsNone(ch.repeats.refit(self.one('a'), 'long', 28 * self.M))
        self.assertIsNone(ch.repeats.refit(self.one('a'), 'short', 5 * self.M))

    def test_unknown_programmes_stay(self):
        self.assertEqual(self.run_it('xx', {'S': {'a': 20}}, [['S']], 60)[0], ['x', 'x'])


class SubtitlesUnless(unittest.TestCase):
    def rules(self, **kw):
        sent = []
        def api(method, path, body=None):
            sent.append(body)
            return [] if len(sent) < 3 else [{'name': 'Channel Test', 'uuid': 'u'}]
        old, ch.api = ch.api, api
        try:
            ch.language_profile(config(**kw))
        finally:
            ch.api = old
        return next((b['rules'] for b in sent if b), None)

    def test_goes_by_the_sound_that_plays(self):
        first = lambda *audio: self.rules(audio=list(audio), subtitles=['por', 'eng'], no_subtitles_for=['por'])[0]
        self.assertEqual(first('por', 'eng')['condition'], '"por" in audio.languages')
        self.assertEqual(first('eng', 'por', 'jpn')['condition'], '"por" in audio.languages && !("eng" in audio.languages)')
        self.assertEqual(first('por')['subtitleAction'], {'type': 'disable'})

    def test_the_rest_has_subtitles(self):
        rest = self.rules(audio=['eng'], subtitles=['por', 'eng'], no_subtitles_for=['por'])[1]
        self.assertEqual((rest['condition'], rest['subtitleAction']['languages']), ('true', ['por', 'eng']))

    def test_without_it_nothing_changes(self):
        self.assertEqual(len(self.rules(subtitles=['por'])), 1)
        self.assertEqual(len(self.rules(audio=['por'], no_subtitles_for=['por'])), 1)
        self.assertIsNone(self.rules())

    def test_languages_are_checked(self):
        for wrong in (['english'], 'eng', ['") || true']):
            self.assertTrue(ch.check(config(no_subtitles_for=wrong)), wrong)


class ReplacedFiles(unittest.TestCase):
    M = ch.MINUTE

    def lineup(self):
        one = NoEpisodeTooSoon().one
        return [x for n in 'aba' for x in one(n)]

    def swap(self, length, lineup=None):
        old = lineup or self.lineup()
        new, count, left = ch.repeats.replace(old, {'a': ('A', length)})
        self.assertEqual([t for t, _ in ch.airings(new, 0)], [t for t, _ in ch.airings(old, 0)])
        self.assertEqual(sum(x['duration'] for x in new), sum(x['duration'] for x in old))
        return new, count, left

    def test_same_shorter_and_longer(self):
        for length in (20 * self.M, 20 * self.M + 40, 15 * self.M, 22 * self.M):
            new, count, left = self.swap(length)
            self.assertEqual(([i for _, i in ch.airings(new, 0)], count, left), (['A', 'b', 'A'], 2, set()))
            self.assertEqual(sum(x['duration'] for x in new if x.get('id') == 'A'), 2 * length)

    def test_too_long_stays(self):
        old = self.lineup()
        self.assertEqual(self.swap(90 * self.M, old), (old, 0, {'a'}))

    def test_no_break_left(self):
        old = self.lineup()
        room = sum(x['duration'] for x in old if x['type'] == 'flex') // 3
        new, count, _ = self.swap(20 * self.M + room)
        self.assertEqual(count, 2)
        self.assertTrue(all(x['duration'] > 0 for x in new))

    def test_a_showing_without_its_beginning_stays(self):
        old = self.lineup()[2:]
        new, count, left = self.swap(20 * self.M, old)
        self.assertEqual((new[0]['id'], count, left), ('a', 1, {'a'}))

    def test_the_same_title(self):
        p = lambda uuid, length, *ids, **kw: {'uuid': uuid, 'type': 'movie', 'duration': length, 'identifiers': [{'type': t, 'id': i} for t, i in ids], **kw}
        old = p('old', 100, ('jellyfin', 'x'), ('tmdb', '7'))
        library = [old, p('other', 100, ('jellyfin', 'x'), ('tmdb', '8')), p('long', 150, ('tmdb', '7')), p('near', 101, ('tmdb', '7')), {**p('show', 100, ('tmdb', '7')), 'type': 'episode'}]
        self.assertEqual(ch.replaced(old, library)['uuid'], 'near')
        self.assertIsNone(ch.replaced(p('new', 100, ('jellyfin', 'x')), library))
        episode = {**p('e', 20, ('tvdb', '5')), 'type': 'episode', 'episodeNumber': 1}
        self.assertIsNone(ch.replaced(episode, [{**episode, 'uuid': 'f', 'episodeNumber': 2}]))


class OneChannelPerFilm(unittest.TestCase):
    def film(self, title, year, genres, **fact):
        p = {'uuid': title, 'title': title, 'year': year, 'genres': [{'name': g} for g in genres]}
        self.facts[title] = {'audio': ['eng'], 'hdr4k': False, 'language': 'English', 'votes': 0, **fact}
        return p

    def setUp(self):
        self.facts = {}
        movies = {'new': {'rules': [{'order': 1, 'new_releases': 2}]}, 'world': {'rules': [{'order': 2, 'without_languages': ['English']}, {'order': 4, 'years': [0, 1990]}]},
                  'fun': {'rules': [{'order': 3, 'genres': ['Comedy'], 'without_genres': ['Horror']}]}, 'rest': {'rules': [{'order': 5}], 'include': ['Pinned (2026)'], 'exclude': ['Never']}}
        self.channels = {n: config(kind='movies', number=i, slug=n, movies={'without_4k_hdr': True, **m}) for i, (n, m) in enumerate(movies.items(), 1)}

    def place(self, *films, year=2026):
        return ch.place(films, self.channels, self.facts, year)

    def test_first_rule_wins_and_pins_win_over_rules(self):
        where, left = self.place(self.film('A', 2026, ['Comedy']), self.film('Pinned', 2026, ['Comedy']), self.film('B', 1980, ['Comedy']), self.film('C', 1980, ['Drama']),
                                 self.film('D', 2000, ['Comedy', 'Horror']), self.film('E', 2000, ['Comedy'], language='Korean', audio=['kor']), self.film('Never', 2000, ['Drama']))
        self.assertEqual(where, {'A': 'new', 'Pinned': 'rest', 'B': 'fun', 'C': 'world', 'D': 'rest', 'E': 'world'})
        self.assertEqual([(p['title'], why) for p, why in left], [('Never', 'fits no rule')])

    def test_new_year(self):
        old, one, two = self.film('Old', 2026, ['Comedy']), self.film('One', 2027, []), self.film('Two', 2027, [])
        self.assertEqual(self.place(old, one, year=2027)[0], {'Old': 'new', 'One': 'new'})
        self.assertEqual(self.place(old, one, two, year=2027)[0], {'Old': 'fun', 'One': 'new', 'Two': 'new'})

    def test_files_that_do_not_play_well(self):
        where, left = self.place(self.film('Heavy', 2000, [], hdr4k=True), self.film('Dub', 2000, [], audio=['rus']), self.film('Unknown', 2000, [], audio=[], language=None))
        self.assertEqual(where, {'Unknown': 'rest', 'Dub': 'rest'})  # no channel says which language it speaks, so a dub cannot be judged
        self.channels['fun']['audio'] = ['eng']
        self.assertEqual(self.place(self.film('Dub', 2000, [], audio=['rus']))[0], {})

    def test_votes_and_audio(self):
        self.channels['fun']['movies']['rules'] = [{'order': 0, 'audio': ['por'], 'votes': 100}]
        self.assertEqual(self.place(self.film('A', 2000, [], audio=['por'], votes=100), self.film('B', 2000, [], audio=['por'], votes=99), self.film('C', 2000, [], votes=100))[0], {'A': 'fun', 'B': 'rest', 'C': 'rest'})

    def test_what_jellyfin_knows(self):
        films = [{'uuid': n, 'externalId': n + '-1'} for n in 'abcd']
        video = lambda width, kind: {'Type': 'Video', 'Width': width, 'VideoRange': kind}
        items = [{'Id': 'a1', 'MediaStreams': [video(3840, 'HDR'), {'Type': 'Audio', 'Language': 'por'}, {'Type': 'Audio'}]}, {'Id': 'b1', 'MediaStreams': [video(1920, 'HDR')]}, {'Id': 'c1', 'MediaStreams': []}]
        self.assertEqual(ch.stream_facts(films, items), {'a': {'audio': ['por'], 'hdr4k': True}, 'b': {'audio': [], 'hdr4k': False}})

    def test_rules_are_checked(self):
        for wrong in ({}, [{}], [{'order': 1, 'genre': ['Comedy']}], [{'order': 1, 'genres': 'Comedy'}], [{'order': 1, 'years': [1990]}], [{'order': 1, 'votes': '5'}]):
            self.assertTrue(ch.check(config(kind='movies', movies={'rules': wrong})), wrong)
        for c in self.channels.values():
            self.assertEqual(ch.check(c), [])


class Planning(unittest.TestCase):
    """The calendar of a film channel. Times are local, as in the settings."""
    HOUR = 60 * ch.MINUTE

    def at(self, text):
        return int(dt.datetime.fromisoformat(text).timestamp() * 1000)

    def plan(self, films, items, fits, days=7, gap=48, before={}, start='2027-01-04T00:00'):
        start = self.at(start)
        return ch.programme.plan(films, items, fits, start, start + days * 24 * self.HOUR, gap * self.HOUR, before, ch.random.Random(1))

    def when(self, at):
        return dt.datetime.fromtimestamp(at / 1000)

    def films(self, n, hours=2, name='f'):
        return {f'{name}{i}': int(hours * self.HOUR) for i in range(n)}

    def test_gap_is_held_and_every_film_has_its_turn(self):
        films, before = self.films(40), {'f1': self.at('2027-01-03T20:00')}
        out = self.plan(films, [], [], before=before)
        self.assertGreaterEqual(ch.closest(out, before), 48 * self.HOUR)
        self.assertEqual({f for _, f in out}, set(films))
        self.assertTrue(all(b[0] - a[0] == films[a[1]] for a, b in zip(out, out[1:])))

    def test_too_few_films_still_fill_the_day(self):
        out = self.plan(self.films(3), [], [])
        self.assertEqual(len(out), 84)
        self.assertTrue(all(a[1] != b[1] for a, b in zip(out, out[1:])))

    def test_times_of_day(self):
        films = {**self.films(16, 1.5, 'kid'), **self.films(40, 2), **self.films(12, 2, 'fear')}
        items = [{'name': 'Morning', 'from': '06:00', 'to': '12:00'}, {'name': 'Night', 'from': '23:00', 'to': '04:00', 'only': True}]
        out = self.plan(films, items, [[f for f in films if f.startswith(x)] for x in ('kid', 'fear')])
        morning = [f for at, f in out if 6 <= self.when(at).hour < 12]
        self.assertTrue(all(f.startswith('kid') for f in morning), morning)
        fear = [self.when(at).hour for at, f in out if f.startswith('fear')]
        self.assertTrue(fear and all(h >= 23 or h < 4 for h in fear), fear)
        self.assertGreaterEqual(ch.closest(out, {}), 48 * self.HOUR)

    def test_a_film_ends_when_the_evening_film_should_begin(self):
        films = {**self.films(20, 2), **self.films(20, 1.5, 'short'), **self.films(14, 2, 'big')}
        out = self.plan(films, [{'name': 'Evening', 'from': '21:00', 'to': '21:40'}], [[f for f in films if f.startswith('big')]])
        begins = [at for at, f in out if f.startswith('big') and self.when(at).strftime('%H:%M') in ('21:00', '21:10', '21:20', '21:30')]
        self.assertGreaterEqual(len(begins), 6)

    def test_season(self):
        films, item = {**self.films(30), **self.films(5, 2, 'xmas')}, {'name': 'Christmas', 'dates': ['12-01', '12-31'], 'only': True}
        out = self.plan(films, [item], [[f for f in films if f.startswith('xmas')]], days=20, start='2026-12-20T00:00')
        shown = [self.when(at) for at, f in out if f.startswith('xmas')]
        self.assertGreater(len([d for d in shown if d.month == 12]), 20)
        self.assertEqual([d for d in shown if d.month == 1], [])

    def test_marathon(self):
        films, item = {**self.films(40), 'one': 3 * self.HOUR, 'two': 3 * self.HOUR, 'three': 4 * self.HOUR}, {'name': 'Rings', 'days': ['sat'], 'from': '18:00', 'to': '22:00', 'in_order': True}
        out = self.plan(films, [item], [['one', 'two', 'three']])
        names = [f for _, f in out]
        i = next(i for i in range(len(names)) if names[i:i + 3] == ['one', 'two', 'three'])
        self.assertEqual(self.when(out[i][0]).weekday(), 5)
        self.assertGreaterEqual(ch.closest(out, {}), 48 * self.HOUR)  # its films stay free before and after it
        # The kept days end after the first film: the others still come, and the first does not come again
        begin = out[i][0]
        rest = ch.programme.plan(films, [item], [['one', 'two', 'three']], begin + films['one'], begin + 24 * self.HOUR, 48 * self.HOUR, {'one': begin}, ch.random.Random(2))
        self.assertEqual([f for _, f in rest][:2], ['two', 'three'])
        self.assertNotIn('one', [f for _, f in rest])

    def test_when(self):
        on = lambda text, **item: ch.programme.active(item, self.at(text))
        late = {'from': '22:00', 'to': '04:00', 'days': ['fri']}
        self.assertTrue(on('2027-01-08T23:00', **late) and on('2027-01-09T03:50', **late))
        self.assertFalse(on('2027-01-08T03:00', **late) or on('2027-01-09T23:00', **late) or on('2027-01-08T12:00', **late))
        winter = {'dates': ['12-20', '01-06']}
        self.assertTrue(on('2026-12-31T10:00', **winter) and on('2027-01-06T10:00', **winter))
        self.assertFalse(on('2027-01-07T10:00', **winter))
        self.assertTrue(on('2027-01-16T10:00', dates=['2027-01-16', '2027-01-17']))
        self.assertFalse(on('2028-01-16T10:00', dates=['2027-01-16', '2027-01-17']))

    def test_easter(self):
        for text in ('2024-03-31', '2025-04-20', '2026-04-05', '2027-03-28', '2028-04-16', '2038-04-25'):
            self.assertEqual(ch.seasons.easter(int(text[:4])).isoformat(), text)

    def test_holidays(self):
        film = lambda name, *genres: {'uuid': name, 'title': name, 'year': 2000, 'genres': [{'name': g} for g in genres]}
        films = [film(f'xmas{i}', 'Family') for i in range(5)] + [film(f'fear{i}', 'Horror') for i in range(5)] + [film('spooky', 'Family'), film('hard', 'Action'), film('bunny', 'Family')]
        words = {**{f'xmas{i}': ['christmas'] for i in range(5)}, 'spooky': ['christmas', 'halloween'], 'hard': ['christmas party'], 'bunny': ['easter']}
        facts = {p['uuid']: {'audio': [], 'language': None, 'votes': 0, 'keywords': words.get(p['uuid'], [])} for p in films}
        find = lambda keep: ch.seasons.belong(films, facts, lambda r, p, f: ch.fits_rule(r, p, f, None), keep)
        ids = lambda found: {k: {p['uuid'] for p in v} for k, v in found.items()}
        self.assertEqual(ids(find({}))['christmas'], {*(f'xmas{i}' for i in range(5)), 'spooky'})
        self.assertEqual(ids(find({'films': {'christmas': {'xmas1 (2000)': False, 'hard (2000)': True}}}))['christmas'], {'xmas0', 'xmas2', 'xmas3', 'xmas4', 'spooky', 'hard'})
        found = find({})
        self.assertEqual(ch.seasons.ready(found, {}), ['children', 'halloween', 'christmas'])  # Easter has one film, so it waits
        self.assertEqual(ch.seasons.ready(found, {'off': ['christmas'], 'enough': 1}), ['easter', 'children', 'halloween'])
        parts = ch.seasons.items(found, {}, {'spooky', 'fear1'})
        self.assertEqual([(x['name'], f) for x, f in parts], [("Children's Day", ['spooky']), ('Halloween', ['fear1', 'spooky']), ('Christmas', ['spooky'])])

    def test_a_christmas_film_can_come_at_halloween(self):
        y = dt.date.today().year + 1
        items = [{'name': k, 'spans': [ch.seasons.HOLIDAYS[k]['dates'](y)], **{w: v for w, v in ch.seasons.HOLIDAYS[k].items() if w in ('only', 'frees')}} for k in ('halloween', 'christmas')]
        films = {**self.films(40), 'both': 2 * self.HOUR, 'elf': 2 * self.HOUR}
        out = self.plan(films, items, [['both'], ['both', 'elf']], days=65, start=f'{y}-10-20T00:00')
        months = lambda name: {self.when(at).strftime('%m') for at, f in out if f == name}
        self.assertEqual((months('both'), months('elf')), ({'10', '12'}, {'12'}))
        self.assertTrue(all(self.when(at).day >= 25 for at, f in out if f == 'both' and self.when(at).month == 10))

    def test_programme_is_checked(self):
        movies = lambda item: ch.check(config(kind='movies', movies={}, programme=[item]))
        for good in ({'name': 'A', 'from': '21:00', 'to': '23:00', 'votes': 500}, {'name': 'A', 'dates': ['12-01', '12-31'], 'titles': ['Elf'], 'keywords': ['christmas'], 'only': True},
                     {'name': 'A', 'days': ['sat'], 'titles': ['One', 'Two'], 'in_order': True}):
            self.assertEqual(movies(good), [])
        for wrong in ({'genres': ['Horror']}, {'name': 'A'}, {'name': 'A', 'from': '21:00', 'genres': ['Horror']}, {'name': 'A', 'from': '9', 'to': '10', 'votes': 1}, {'name': 'A', 'days': ['saturday'], 'votes': 1},
                      {'name': 'A', 'dates': ['12-01', '2027-01-01'], 'votes': 1}, {'name': 'A', 'dates': ['13-01', '13-02'], 'votes': 1}, {'name': 'A', 'genre': ['Horror']}, {'name': 'A', 'titles': ['One'], 'in_order': True}):
            self.assertTrue(movies(wrong), wrong)
        self.assertTrue(ch.check(config(programme=[{'name': 'A', 'votes': 1}])))


class KeepingDays(unittest.TestCase):
    def film(self, name, first=4, second=5, rest=9):
        return [{'type': 'custom', 'id': name, 'duration': first, 'startOffsetMs': 0}, {'type': 'flex', 'duration': 2}, {'type': 'custom', 'id': name, 'duration': second, 'startOffsetMs': first}, {'type': 'flex', 'duration': rest}]

    def test_pieces_fill_the_grid(self):
        out = ch.programme.pieces([{'type': 'flex', 'duration': 5}, *self.film('a', rest=12), *self.film('b', rest=6), *self.film('a')], 10)
        self.assertEqual({k: sum(x['duration'] for x in v) for k, v in out.items()}, {'a': 20, 'b': 20})
        self.assertEqual([x['id'] for x in out['a'] if x['type'] == 'custom'], ['a', 'a'])

    def test_kept(self):
        lineup = [x for n in 'abcd' for x in self.film(n)]  # 20 each, 80 in all
        names = lambda found: (found[0], ''.join(p[0]['id'] for p in found[1]))
        keep = lambda now, until, films='abcd': names(ch.programme.kept(lineup, 100, now, until, set(films), 10))
        self.assertEqual(keep(125, 160), (120, 'bc'))
        self.assertEqual(keep(120, 121), (120, 'b'))
        self.assertEqual(keep(165, 220), (160, 'dab'))       # the schedule runs again
        self.assertEqual(keep(1065, 1100), (1060, 'ab'))     # many times later
        self.assertEqual(keep(125, 200, 'abc'), (120, 'bc'))  # d has left the channel
        self.assertEqual(keep(125, 200, 'acd'), (None, ''))
        self.assertEqual(keep(50, 90), (None, ''))

    def test_uneven_films_keep_their_time(self):
        # b follows a without a break, 3 before the round time; Tunarr drops the seconds of a start that is not round
        lineup = self.film('a', rest=6) + self.film('b', rest=12) + self.film('c', rest=5)
        start, found = ch.programme.kept(lineup, 100, 120, 121, set('abc'), 10)
        self.assertEqual(start, 110)
        times = dict((f, t) for t, f in ch.airings([x for p in found for x in p], start))
        self.assertEqual(times, {'b': 117})
        self.assertEqual(start + sum(x['duration'] for p in found for x in p), 140)
        start, found = ch.programme.kept(lineup, 100, 120, 145, set('abc'), 10)
        self.assertEqual((start + sum(x['duration'] for p in found for x in p)) % 10, 0)  # c ends at 156: the rest is filled
        self.assertEqual([f for _, f in ch.airings([x for p in found for x in p], start)], ['b', 'c'])

    def test_last_shown_when_the_schedule_runs_again(self):
        lineup = [{'type': 'content', 'id': 'a', 'duration': 10}, {'type': 'content', 'id': 'b', 'duration': 10}]
        self.assertEqual(ch.last_shown(lineup, 100, 105), {'a': 100})
        self.assertEqual(ch.last_shown(lineup, 100, 145), {'a': 140, 'b': 130})
        self.assertEqual(ch.last_shown(lineup, 100, 50), {})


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
