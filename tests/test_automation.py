"""Automations, with a pretend systemctl: python3 -m unittest discover tests"""
import contextlib, importlib.util, io, json, os, pathlib, tempfile, threading, unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('automation', ROOT / 'scripts/automation.py')
au = importlib.util.module_from_spec(spec)
spec.loader.exec_module(au)
CAT = {'services': {'tunarr': {'id': 'tunarr', 'name': 'Tunarr', 'url': 'http://localhost:1', 'health': '/x'}, 'trawl': {'id': 'trawl', 'name': 'Trawl', 'url': None, 'health': None}},
       'tasks': {t['id']: t for t in (
           {'id': 'say', 'group': 'G', 'name': 'Say', 'command': ['echo', '{x}'], 'fields': [{'id': 'x', 'label': 'X'}]}, {'id': 'bad', 'group': 'G', 'name': 'Bad', 'command': ['false']},
           {'id': 'gone', 'group': 'G', 'name': 'Gone', 'command': ['/no/such/program']}, {'id': 'root', 'group': 'Setup', 'name': 'R', 'command': ['pkexec', 'x']}, {'id': 'hid', 'group': 'G', 'name': 'H', 'command': ['true'], 'hidden': True})}}


def settings(**kw):
    return {'name': 'Night job', 'when': {'type': 'time', 'at': '04:30', 'days': ['Sun', 'Mon']}, 'steps': [{'type': 'task', 'id': 'say', 'values': {'x': 'a b; $(x)'}}], **kw}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.calls, d = [], self.dir.name
        def systemctl(*args, check=True):
            self.calls.append(args)
            return mock.Mock(stdout='', returncode=0)
        for name, value in {'FILE': d + '/a.json', 'CACHE': d + '/cache', 'UNITS': d + '/units', 'systemctl': systemctl, 'catalog': lambda: CAT, 'viewers': lambda: 0, 'notify': mock.Mock()}.items():
            p = mock.patch.object(au, name, value)
            p.start()
            self.addCleanup(p.stop)

    def units(self):
        return sorted(os.listdir(self.dir.name + '/units'))

    def go(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                au.main(list(args))
                return 0, out.getvalue()
            except SystemExit as e:
                return e.code, out.getvalue()


class Settings(Base):
    def test_good(self):
        a = au.check_settings(settings(extra=1), CAT)
        self.assertEqual((a['when']['days'], a['on'], 'extra' in a), (['Mon', 'Sun'], True, False))

    def test_bad(self):
        one = lambda **s: settings(steps=[s])
        for wrong in (settings(name=''), settings(name='a\nb'), settings(when={'type': 'time', 'at': '24:00', 'days': ['Mon']}), settings(when={'type': 'time', 'at': '04:00', 'days': []}),
                      settings(when={'type': 'time', 'at': '04:00\nX=1', 'days': ['Mon']}), settings(when={'type': 'hours', 'every': 5}), settings(when={'type': 'new', 'what': 'song'}), settings(when={'type': 'down', 'service': 'trawl'}), settings(when=None),
                      settings(steps=[]), one(type='task', id='root'), one(type='task', id='hid'), one(type='task', id='none'), one(type='task', id='say', values={'x': ''}), one(type='task', id='say', values={'x': '--all'}),
                      one(type='service', id='tunarr', action='rm'), one(type='wait', minutes=0), one(type='wait', minutes=True), one(type='notify', text=''), one(type='shell')):
            with self.assertRaises(SystemExit, msg=wrong):
                au.check_settings(wrong, CAT)

    def test_shipped_channel_tasks_exist(self):
        tasks = {t['id'] for t in json.loads((ROOT / 'catalog.json').read_text())['tasks']}
        self.assertLessEqual(set(au.CHANNEL_TASKS) | {'automation-run'}, tasks)


class Timers(Base):
    def test_life_of_one(self):
        au.save(settings())
        self.assertEqual(self.units(), ['babylon-auto-night-job.service', 'babylon-auto-night-job.timer'])
        self.assertIn('OnCalendar=Mon,Sun *-*-* 04:30\nPersistent=true', pathlib.Path(self.dir.name + '/units/babylon-auto-night-job.timer').read_text())
        self.assertIn(('enable', '--now', 'babylon-auto-night-job.timer'), self.calls)
        self.calls.clear()
        au.save({**settings(name='Other name'), 'id': 'night-job'})  # the time is the same, so the timer is left alone
        self.assertEqual(self.calls, [])
        au.save({**settings(when={'type': 'hours', 'every': 6}), 'id': 'night-job'})
        self.assertIn(('clean', '--what=state', 'babylon-auto-night-job.timer'), self.calls)
        au.switch({'id': 'night-job', 'on': False})
        self.assertEqual((self.units(), au.everything()[0]['on']), ([], False))
        au.switch({'id': 'night-job', 'on': True})
        au.delete({'id': 'night-job'})
        self.assertEqual((self.units(), au.everything()), ([], []))

    def test_sign_in_does_not_run_now(self):
        au.save(settings(when={'type': 'start'}))
        self.assertIn(('enable', 'babylon-auto-night-job.timer'), self.calls)

    def test_other_units_are_left_alone(self):
        os.makedirs(self.dir.name + '/units')
        open(self.dir.name + '/units/tv-backup.timer', 'w').close()
        au.save(settings()); au.delete({'id': 'night-job'})
        self.assertEqual(self.units(), ['tv-backup.timer'])

    def test_failed_timer_changes_nothing(self):
        with mock.patch.object(au, 'sync', side_effect=SystemExit('no')), self.assertRaises(SystemExit):
            au.save(settings())
        self.assertEqual(au.everything(), [])

    def test_same_name_twice(self):
        au.save(settings()); au.save(settings())
        self.assertEqual([a['id'] for a in au.everything()], ['night-job', 'night-job-2'])


class Running(Base):
    def last(self):
        return au.listing()['automations'][0]

    def test_steps_in_order(self):
        au.save(settings(steps=[*settings()['steps'], {'type': 'notify', 'text': 'Got {new}'}]))
        code, out = self.go('run', 'night-job')
        self.assertEqual((code, self.last()['last']['ok'], self.last()['running']), (0, True, False))
        self.assertIn('  a b; $(x)\n', out)
        au.notify.assert_called_once_with('Night job', 'Got nothing new')

    def test_failure_ends_it(self):
        for id_, text in (('bad', 'Bad failed (exit code 1)'), ('gone', '/no/such/program: No such file or directory')):
            au.notify.reset_mock()
            au.save({**settings(steps=[{'type': 'task', 'id': id_}, {'type': 'notify', 'text': 'never'}]), **({'id': 'night-job'} if au.everything() else {})})
            self.assertEqual(self.go('check', 'night-job')[0], 1)
            self.assertEqual((self.last()['last']['ok'], self.last()['last']['text']), (False, text))
            au.notify.assert_called_once_with('Night job', text)

    def test_only_one_at_a_time(self):
        au.save(settings())
        with au.lock('night-job'):
            self.assertIn('already running', self.go('run', 'night-job')[0])
            self.assertTrue(self.last()['running'])

    def test_looking_does_not_stop_a_run(self):
        au.save(settings())
        held = au.lock('night-job')
        t = threading.Timer(0.2, held.close)
        t.start()
        self.assertEqual(self.go('check', 'night-job')[0], 0)
        t.join()

    def test_viewers(self):
        au.save(settings(wait_for_viewers=True))
        with mock.patch.object(au, 'viewers', side_effect=[1, 1, 0]), mock.patch.object(au.time, 'sleep') as sleep:
            self.assertEqual(self.go('check', 'night-job')[0], 0)
            sleep.assert_called_once()
        with mock.patch.object(au, 'viewers', return_value=1), mock.patch.object(au, 'VIEWERS_HOURS', -1):
            self.assertEqual(self.go('check', 'night-job')[0], 1)
            self.assertEqual(self.go('run', 'night-job')[0], 0)  # by hand it does not wait

    def test_new_films(self):
        film = lambda i, date='2020-01-01T00:00:00Z': {'id': i, 'date': date, 'movie': {'title': f'Film {i}'}}
        have = [film(1)]
        with mock.patch.object(au, 'imports', lambda what: sorted(have, key=lambda r: -r['id'])):
            au.save(settings(when={'type': 'new', 'what': 'film'}, steps=[{'type': 'notify', 'text': '{new}'}]))
            self.go('check', 'night-job')
            au.notify.assert_not_called()  # it was there before
            have.append(film(2)); have.append(film(3))
            self.go('check', 'night-job'); self.go('check', 'night-job')
            au.notify.assert_called_once_with('Night job', 'Film 2, Film 3')
            au.notify.reset_mock()
            have.append(film(4, au.time.strftime('%Y-%m-%dT%H:%M:%SZ', au.time.gmtime())))
            self.go('check', 'night-job')
            au.notify.assert_not_called()  # more may be coming
            au.switch({'id': 'night-job', 'on': False}); au.switch({'id': 'night-job', 'on': True})
            have[-1]['date'] = '2020-01-01T00:00:00Z'
            self.go('check', 'night-job')
            au.notify.assert_not_called()  # it came while this was off

    def test_a_season_is_named_once(self):
        self.assertEqual(au.names([{'series': {'title': 'S'}}, {'series': {'title': 'S'}}, {'series': {'title': 'R'}}], 'episode'), ['R', 'S'])

    def test_down_runs_once_per_time(self):
        au.save(settings(when={'type': 'down', 'service': 'tunarr'}, steps=[{'type': 'notify', 'text': 'x'}]))
        with mock.patch.object(au, 'answers', side_effect=[False, True, False, False, False, True, False, False]):
            seen = []
            for _ in range(8):
                self.go('check', 'night-job'); seen.append(au.notify.call_count)
        self.assertEqual(seen, [0, 0, 0, 1, 1, 1, 1, 2])


if __name__ == '__main__':
    unittest.main()
