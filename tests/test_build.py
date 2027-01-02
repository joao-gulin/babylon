"""Building, planning and repairing a channel, against a pretend Tunarr. Nothing here reaches a real server."""
import contextlib, copy, importlib.util, io, json, os, pathlib, tempfile, types, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('channel', ROOT / 'scripts/channel.py')
ch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ch)

MINUTE, HOUR, DAY = ch.MINUTE, 60 * ch.MINUTE, ch.DAY
NOW = 1_800_000_000_000  # on a half hour


def film(i, **kw):
    return {'uuid': f'f{i}', 'type': 'movie', 'title': f'Film {i}', 'year': 2000, 'duration': 80 * MINUTE, 'state': 'ok',
            'sourceType': 'jellyfin', 'externalId': f'j-{i}', 'identifiers': [{'type': 'tmdb', 'id': str(i)}], **kw}


class Tunarr:
    """Answers like Tunarr, from memory. changes: every request that could change something."""
    def __init__(self):
        self.library, self.gone, self.episodes = [film(i) for i in range(12)], [], {}
        self.channels, self.lineups, self.shows, self.changes = {}, {}, {}, []
        self.empty_mix, self.after_reading = False, None

    def __call__(self, method, path, body=None, **_):
        body, parts = copy.deepcopy(body), path.strip('/').split('/')
        if method != 'GET' and path != '/programs/search' and parts[-1] != 'schedule-slots':
            self.changes.append((method, path, body))
        return copy.deepcopy(self.answer(method, path, parts, body))

    def answer(self, method, path, parts, body):
        match method, *parts:
            case 'GET', 'media-sources':
                return [{'id': 'jf', 'type': 'jellyfin', 'name': 'Jellyfin', 'libraries': []}]
            case 'GET', 'transcode_configs':
                return [{'id': 'standard', 'name': 'Standard'}]
            case 'POST', 'programs', 'search':
                return {'results': self.library}
            case 'GET', 'programs', show, 'descendants':
                return [{'type': 'content', 'program': e} for e in self.episodes[show]]
            case 'GET', 'custom-shows':
                return [{'id': i, 'name': s['name']} for i, s in self.shows.items()]
            case 'GET', 'custom-shows', i, 'programs':
                return self.shows[i]['programs']
            case ('POST', 'custom-shows') | ('PUT', 'custom-shows', _):
                i = parts[1] if len(parts) > 1 else f'list{len(self.shows)}'
                self.shows[i] = body
                return {'id': i}
            case 'GET', 'channels':
                return list(self.channels.values())
            case 'GET', 'channels', i:
                return self.channels[i]
            case 'POST', 'channels':
                self.channels[body['channel']['id']] = body['channel']
                return body['channel']
            case 'PUT', 'channels', i:
                self.channels[i] = body
                return body
            case 'POST', 'channels', _, 'schedule-slots':
                show = body['schedule']['slots'][0]['customShowId']
                return {'lineup': [] if self.empty_mix else self.mix(self.shows[show]['programs'], show)}
            case 'GET', 'channels', i, 'programming':
                known = {p['uuid']: {'program': p} for p in self.library + self.gone}
                now = {'lineup': self.lineups.get(i, []), 'programs': known}
                if self.after_reading:
                    now, todo, self.after_reading = copy.deepcopy(now), self.after_reading, None
                    todo()
                return now
            case 'POST', 'channels', i, 'programming':
                if body['type'] == 'manual':
                    self.lineups[i] = body['lineup']
                else:
                    length = {e['uuid']: e['duration'] for es in self.episodes.values() for e in es}
                    self.lineups[i] = [x for e in body['programs'] for _ in range(2) for x in ({'type': 'content', 'id': e, 'duration': length[e]}, {'type': 'flex', 'duration': -length[e] % (30 * MINUTE)})]
                return None
            case 'POST', 'xmltv', 'refresh':
                return None
        raise AssertionError(f'The pretend Tunarr does not know {method} {path}')

    def mix(self, programs, show):
        """Every film once, in two halves with a break between"""
        out = []
        for n, p in enumerate(programs):
            half = {'type': 'custom', 'id': p['id'], 'customShowId': show, 'index': n, 'duration': p['duration'] // 2}
            out += [{**half, 'startOffsetMs': 0}, {'type': 'flex', 'duration': 3 * MINUTE}, {**half, 'startOffsetMs': p['duration'] // 2}, {'type': 'flex', 'duration': 7 * MINUTE}]
        return out


class WithTunarr(unittest.TestCase):
    def setUp(self):
        self.tunarr, self.now = Tunarr(), NOW
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.backups = pathlib.Path(folder.name) / 'backups'
        clock = types.SimpleNamespace(time=lambda: self.now / 1000, sleep=mock.Mock(side_effect=AssertionError('It waits')))
        for name, value in {'api': self.tunarr, 'time': clock, 'BACKUPS': str(self.backups), 'CHANNELS': folder.name, 'radarr_films': lambda needed: {}, 'read_files': lambda films: {},
                            'jellyfin_ids': lambda: self.in_jellyfin(), 'clip_files': lambda folder: []}.items():
            p = mock.patch.object(ch, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch('urllib.request.urlopen', side_effect=AssertionError('A test reached for the network'))
        p.start()
        self.addCleanup(p.stop)

    def in_jellyfin(self):
        return {p['externalId'].replace('-', ''): {(i['type'], i['id']) for i in p['identifiers']} for p in self.tunarr.library}

    def config(self, **kw):
        return ch.complete('test', {'name': 'Test', 'number': 5, 'kind': 'movies', 'repeat_after_hours': 12, **kw})

    def run_it(self, work, *args, **kw):
        """What it said. Forgets the changes from before."""
        self.tunarr.changes.clear()
        with contextlib.redirect_stdout(io.StringIO()) as said:
            work(*args, **kw)
        return said.getvalue()

    def build_shows(self):
        episodes = [film(f'e{i}', uuid=f'e{i}', type='episode', episodeNumber=i, duration=22 * MINUTE) for i in range(20)]
        self.tunarr.library += [{'uuid': 's', 'type': 'show', 'title': 'A Show', 'externalId': 'j-s', 'identifiers': []}] + episodes
        self.tunarr.episodes['s'] = episodes
        return self.run_it(ch.build, self.config(kind='shows', repeat_after_hours=5, groups=[{'name': 'All', 'shows': ['a show', 'Nowhere']}]))

    def refused(self, work, *args, **kw):
        with self.assertRaises(SystemExit) as e:
            self.run_it(work, *args, **kw)
        return str(e.exception)

    @property
    def channel(self):
        (one,) = self.tunarr.channels.values()
        return one

    @property
    def lineup(self):
        return self.tunarr.lineups[self.channel['id']]

    def airings(self):
        return ch.airings(self.lineup, self.channel['startTime'])

    def assert_good_schedule(self):
        """Round start times, and every programme at its own place in the channel's list"""
        self.assertEqual([t for t, _ in self.airings() if t % (30 * MINUTE)], [])
        for x in self.lineup:
            if x['type'] == 'custom':
                self.assertEqual(self.tunarr.shows[x['customShowId']]['programs'][x['index']]['id'], x['id'])


class Build(WithTunarr):
    def test_a_new_channel(self):
        self.run_it(ch.build, self.config())
        self.assertEqual((self.channel['name'], self.channel['number'], self.channel['startTime']), ('Test', 5, NOW))
        self.assert_good_schedule()
        self.assertEqual({f for _, f in self.airings()}, {f'f{i}' for i in range(12)})
        self.assertGreaterEqual(self.channel['startTime'] + sum(x['duration'] for x in self.lineup), NOW + ch.PLAN_DAYS * DAY)
        self.assertGreaterEqual(ch.closest(self.airings(), {}), 12 * HOUR)
        self.assertEqual(self.tunarr.changes[-1][1], '/xmltv/refresh')

    def test_again_keeps_the_channel_and_knows_what_was_on(self):
        self.run_it(ch.build, self.config())
        first = self.channel['id']
        for _ in range(8):  # there is chance in the plan, so one good day proves little
            self.now += DAY + 10 * MINUTE
            start = self.now - self.now % (30 * MINUTE)
            shown = ch.last_shown(self.lineup, self.channel['startTime'], self.now)
            self.run_it(ch.build, self.config(break_title='Pause'))
            self.assertEqual((self.channel['id'], self.channel['guideFlexTitle'], self.channel['startTime']), (first, 'Pause', start))
            self.assertGreaterEqual(ch.closest(self.airings(), {f: t for f, t in shown.items() if t < start}), 12 * HOUR)
        self.assertEqual(len(self.tunarr.shows), 1)

    def test_breaks_keep_the_start_times(self):
        clips = {k: [{'uuid': k, 'duration': 5000}] for k in ch.FIXED}
        with mock.patch.object(ch, 'find_clips', return_value=clips), mock.patch.object(ch, 'fill_lists', return_value={k: 'list-' + k for k in clips}):
            self.run_it(ch.build, self.config())
        self.assert_good_schedule()
        self.assertEqual([x.get('id', 'flex') for x in self.lineup[1:5]], ['break-out', 'tonight', 'flex', 'break-in'])

    def test_a_film_with_its_own_hours(self):
        self.run_it(ch.build, self.config(programme=[{'name': 'Late', 'from': '20:00', 'to': '23:00', 'titles': ['Film 3'], 'only': True}]))
        hours = {ch.dt.datetime.fromtimestamp(t / 1000).hour for t, f in self.airings() if f == 'f3'}
        self.assertTrue(hours and hours <= {20, 21, 22}, hours)

    def test_a_refusal_changes_nothing(self):
        self.run_it(ch.build, self.config())
        for said, work, c in (('already "Test"', ch.build, self.config(name='Other')), ('No film fits', ch.build, self.config(movies={'genres': ['Western']})),
                              ('No encoding profile', ch.build, self.config(encoding='Nope')), ('not in Tunarr yet', ch.carry_on, self.config(number=6)),
                              ('Only film channels', ch.carry_on, self.config(kind='shows'))):
            self.assertIn(said, self.refused(work, c))
            self.assertEqual(self.tunarr.changes, [], said)

    def test_an_empty_answer_leaves_the_schedule(self):
        self.run_it(ch.build, self.config())
        channel, lineup, self.tunarr.empty_mix = copy.deepcopy(self.channel), copy.deepcopy(self.lineup), True
        self.assertIn('empty schedule', self.refused(ch.build, self.config()))
        self.assertEqual((self.channel, self.lineup), (channel, lineup))

    def test_an_adopted_channel_is_saved_once(self):
        self.run_it(ch.build, self.config())
        mine, before = self.config(tunarr_id=self.channel['id']), copy.deepcopy(self.lineup)
        self.run_it(ch.build, mine)
        self.assertNotEqual(self.lineup, before)
        self.run_it(ch.build, mine)
        self.assertEqual(json.loads(pathlib.Path(ch.original(mine)).read_text())['lineup'], before)

    def test_a_channel_with_shows(self):
        said = self.build_shows()
        self.assertIn('SKIPPED Nowhere: not in the library', said)
        sent = next(b for _, p, b in self.tunarr.changes if p.endswith('/programming'))
        self.assertEqual((sent['programs'], [s['showId'] for s in sent['schedule']['slots']]), ([f'e{i}' for i in range(20)], ['s']))
        # The pretend Tunarr gives every episode twice in a row
        self.assertGreaterEqual(ch.closest(self.airings(), {}), 5 * HOUR)
        self.assertEqual([t for t, _ in self.airings()], [NOW + i * 30 * MINUTE for i in range(40)])


class PlanAhead(WithTunarr):
    def setUp(self):
        super().setUp()
        self.run_it(ch.build, self.config())
        self.now += 5 * DAY + 20 * MINUTE

    def coming(self):
        return [(t, f) for t, f in self.airings() if self.now <= t < self.now + ch.KEEP_DAYS * DAY]

    def test_the_coming_days_stay_and_new_films_join_after(self):
        before = self.coming()
        self.tunarr.library.append(film(12))
        self.run_it(ch.carry_on, self.config())
        self.assertEqual(self.coming(), before)
        self.assertGreaterEqual(min(t for t, f in self.airings() if f == 'f12'), self.now + ch.KEEP_DAYS * DAY)
        self.assertGreaterEqual(self.channel['startTime'] + sum(x['duration'] for x in self.lineup), self.now + ch.PLAN_DAYS * DAY)
        self.assertLessEqual(self.channel['startTime'], self.now)
        self.assertGreaterEqual(ch.closest(self.airings(), {}), 12 * HOUR)  # also between the days that stay and the new ones
        self.assert_good_schedule()

    def test_a_replaced_file_keeps_its_places(self):
        before = self.coming()
        self.tunarr.gone = [self.tunarr.library.pop(4)]
        self.tunarr.library.append(film(4, uuid='new', externalId='j-new'))
        self.run_it(ch.carry_on, self.config())
        self.assertEqual(self.coming(), [(t, 'new' if f == 'f4' else f) for t, f in before])
        self.assert_good_schedule()


class Repair(WithTunarr):
    def setUp(self):
        super().setUp()
        self.run_it(ch.build, self.config())
        self.before, self.times = copy.deepcopy(self.lineup), self.airings()

    def lose(self, i, **new):
        """Film i loses its file. new: how the better one differs"""
        old = next(p for p in self.tunarr.library if p['uuid'] == f'f{i}')
        self.tunarr.library.remove(old)
        self.tunarr.gone.append(old)
        if new:
            self.tunarr.library.append({**old, 'externalId': 'j-' + new['uuid'], **new})

    def test_the_new_file_takes_every_place(self):
        self.lose(4, uuid='new', duration=81 * MINUTE)
        self.assertIn('Film 4: has its new file', self.run_it(ch.repair))
        self.assertEqual(self.airings(), [(t, 'new' if f == 'f4' else f) for t, f in self.times])
        self.assert_good_schedule()
        (saved,) = self.backups.iterdir()
        self.assertEqual(json.loads(saved.read_text()), {'startTime': NOW, 'lineup': self.before})
        self.assertEqual(self.tunarr.changes[-1][1], '/xmltv/refresh')

    def test_an_episode(self):
        self.tunarr.channels.clear()
        self.build_shows()
        times = self.airings()
        old = next(p for p in self.tunarr.library if p['uuid'] == 'e3')
        self.tunarr.library.remove(old)
        self.tunarr.gone.append(old)
        self.tunarr.library.append({**old, 'uuid': 'new', 'externalId': 'j-new', 'duration': 23 * MINUTE})
        self.assertIn('has its new file', self.run_it(ch.repair))
        self.assertEqual(self.airings(), [(t, 'new' if e == 'e3' else e) for t, e in times])

    def assert_untouched(self):
        self.assertEqual((self.tunarr.changes, self.lineup, self.backups.exists()), ([], self.before, False))

    def test_nothing_to_do(self):
        self.assertIn('Every programme has its file', self.run_it(ch.repair))
        self.assert_untouched()

    def test_try_changes_nothing(self):
        self.lose(4, uuid='new')
        self.assertIn('would get its new file', self.run_it(ch.repair, dry=True))
        self.assert_untouched()

    def test_no_other_file(self):
        self.lose(4)
        self.assertIn('there is no other', self.run_it(ch.repair))
        self.assert_untouched()

    def test_too_long_for_its_places(self):
        self.lose(4, uuid='new', duration=200 * MINUTE)
        self.assertIn('too long', self.run_it(ch.repair))
        self.assert_untouched()

    def test_one_fits_and_the_other_is_too_long(self):
        self.lose(4, uuid='new4', duration=81 * MINUTE)
        self.lose(5, uuid='new5', duration=200 * MINUTE)
        self.run_it(ch.repair)
        self.assertEqual(self.airings(), [(t, 'new4' if f == 'f4' else f) for t, f in self.times])
        self.assert_good_schedule()

    def test_it_fits_in_one_place_only(self):
        lineup = self.lineup  # the first showing of film 4 gets a long break after it
        last = next(i for i, x in enumerate(lineup) if x.get('id') == 'f4' and x['startOffsetMs'])
        lineup[last + 1]['duration'] += 30 * MINUTE
        self.lose(4, uuid='new', duration=100 * MINUTE)
        self.run_it(ch.repair)
        ids = [f for _, f in self.airings()]
        self.assertEqual((ids.count('new'), ids.count('f4') > 0), (1, True))
        self.assert_good_schedule()

    def test_only_one_channel(self):
        self.lose(4, uuid='new')
        self.run_it(ch.repair, only='another')
        self.assert_untouched()

    def test_somebody_else_changes_the_channel(self):
        self.lose(4, uuid='new')
        theirs = self.before[4:]
        self.tunarr.after_reading = lambda: self.tunarr.lineups.update({self.channel['id']: theirs})
        self.assertIn('left for the next time', self.run_it(ch.repair))
        self.assertEqual((self.tunarr.changes, self.lineup), ([], theirs))

    def test_tunarr_has_not_read_the_new_file(self):
        self.lose(4, uuid='new')
        new = self.tunarr.library.pop()
        known = {**self.in_jellyfin(), 'jnew': {('tmdb', '4')}}
        with mock.patch.object(ch, 'jellyfin_ids', return_value=known), mock.patch.object(ch, 'scan', side_effect=lambda: self.tunarr.library.append(new)) as scan:
            self.run_it(ch.repair, dry=True)
            scan.assert_not_called()
            self.run_it(ch.repair)
        scan.assert_called_once()
        self.assertIn('new', {f for _, f in self.airings()})

    def test_when_jellyfin_is_silent_only_tunarr_counts(self):
        self.lose(4, uuid='new')
        with mock.patch.object(ch, 'jellyfin_ids', return_value=None):
            self.run_it(ch.repair)
            self.assert_untouched()
            self.tunarr.gone[0]['state'] = 'missing'
            self.assertIn('has its new file', self.run_it(ch.repair))


if __name__ == '__main__':
    unittest.main()
