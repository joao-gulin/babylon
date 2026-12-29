#!/usr/bin/env python3
"""Your own automations: when something happens, run some steps. See docs/automations.md.

  automation.py list             all automations and how they went, as JSON
  automation.py save             make or change one; its settings as JSON on the input
  automation.py switch           {"id": ..., "on": true or false} on the input
  automation.py delete           {"id": ...} on the input
  automation.py run ID           run the steps now
  automation.py check ID         what the timer does: look whether it is time, then run
  automation.py sync             write the systemd timers again, for example after moving this folder

Settings are in config/automations.json, the last result and output in cache/automations/. systemd runs them, also when the app is closed."""
import calendar, fcntl, json, os, re, subprocess, sys, time, unicodedata, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
FILE = os.environ.get('AUTOMATIONS_FILE', ROOT + '/config/automations.json')
CACHE = os.environ.get('AUTOMATIONS_CACHE', ROOT + '/cache/automations')
UNITS = os.environ.get('XDG_CONFIG_HOME', os.path.expanduser('~/.config')) + '/systemd/user'
UNIT = 'babylon-auto-'
DAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
HOURS = (1, 2, 3, 4, 6, 8, 12)  # they divide the day, so the times are the same every day
ARR = {'film': ('radarr', 'movie'), 'episode': ('sonarr', 'series')}
CHECK_MINUTES = {'new': 10, 'down': 5}
# Tasks hidden from "Run something once" that make sense here. The others need a person.
CHANNEL_TASKS = ('channel-build', 'channel-continue', 'channel-clips', 'channel-cards')
VIEWERS_HOURS = 6


def stop(message):
    raise SystemExit(message)


def read(path, empty):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return empty
    except ValueError as e:
        stop(f'{path}: {e}')


def write(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.part', 'w') as f:
        json.dump(value, f, indent=1, ensure_ascii=False)
    os.replace(path + '.part', path)


def everything():
    return read(FILE, [])


def find(id_):
    return next((a for a in everything() if a['id'] == id_), None) or stop(f'There is no automation {id_}')


# ---- what the steps can be

def catalog():
    out = {'services': {}, 'tasks': {}}
    for name in ('catalog.json', 'catalog.local.json'):  # the second replaces entries of the first
        for kind, all_ in read(f'{ROOT}/{name}', {}).items():
            if kind in out:
                out[kind].update({x['id']: x for x in all_})
    return out


def usable(task):
    """Setup asks for a password or is for new installations; those tasks need a person."""
    return task['group'] != 'Setup' and task['command'][0] != 'pkexec' and (not task.get('hidden') or task['id'] in CHANNEL_TASKS)


def arguments(task, values):
    """The same rules as the app (catalog.rs). There is no shell, so typed text can never become a command."""
    out, fields = [], {f['id']: f for f in task.get('fields', [])}
    for part in task['command']:
        field = fields.get(part[1:-1]) if part.startswith('{') and part.endswith('}') else None
        if not field:
            out.append(part.replace('{root}', ROOT, 1) if part.startswith('{root}/') else part)
            continue
        value = str(values.get(field['id'], '')).strip()
        if not value:
            if field.get('optional'):
                continue
            stop(f'"{task["name"]}": fill in "{field["label"]}"')
        if field.get('choices') and value not in field['choices']:
            stop(f'"{task["name"]}": "{value}" is not a choice for "{field["label"]}"')
        words = value.split() if field.get('words') else [value]
        if any(w.startswith('-') for w in words):
            stop(f'"{task["name"]}": "{field["label"]}" cannot start with a dash')
        out += words
    return out


def check_settings(a, cat):
    """Stops with the first thing that is wrong. Returns only the known settings."""
    line = lambda x, most: isinstance(x, str) and 0 < len(x.strip()) <= most and x.isprintable()
    whole = lambda x, low, high: type(x) is int and low <= x <= high
    if not line(a.get('name'), 80):
        stop('Give it a name of one line')
    w = a.get('when') or {}
    kind = w.get('type')
    if kind == 'time':
        if not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', str(w.get('at'))):
            stop('Choose a time, like 04:30')
        if not isinstance(w.get('days'), list) or not w['days'] or set(w['days']) - set(DAYS):
            stop('Choose at least one day')
        when = {'type': kind, 'at': w['at'], 'days': [d for d in DAYS if d in w['days']]}
    elif kind == 'hours':
        if w.get('every') not in HOURS:
            stop(f'Hours can be {", ".join(map(str, HOURS))}')
        when = {'type': kind, 'every': w['every']}
    elif kind == 'new':
        if w.get('what') not in ARR:
            stop('Choose films or episodes')
        when = {'type': kind, 'what': w['what']}
    elif kind == 'down':
        if not cat['services'].get(w.get('service'), {}).get('health'):
            stop('Choose a service that has a page')
        when = {'type': kind, 'service': w['service']}
    elif kind == 'start':
        when = {'type': kind}
    else:
        stop('Choose when it runs')
    steps = []
    for s in a.get('steps') or []:
        if s.get('type') == 'task':
            task = cat['tasks'].get(s.get('id'))
            if not task or not usable(task):
                stop(f'The task {s.get("id")} cannot be automated')
            values = {f['id']: str((s.get('values') or {}).get(f['id'], '')) for f in task.get('fields', [])}
            arguments(task, values)
            steps.append({'type': 'task', 'id': task['id'], 'values': values})
        elif s.get('type') == 'service':
            if s.get('id') not in cat['services'] or s.get('action') not in ('start', 'stop', 'restart'):
                stop('Choose a service, and start, stop or restart')
            steps.append({k: s[k] for k in ('type', 'id', 'action')})
        elif s.get('type') == 'wait':
            if not whole(s.get('minutes'), 1, 720):
                stop('Waiting takes 1 to 720 minutes')
            steps.append({'type': 'wait', 'minutes': s['minutes']})
        elif s.get('type') == 'notify':
            if not line(s.get('text'), 200):
                stop('Write a message of one line')
            steps.append({'type': 'notify', 'text': s['text'].strip()})
        else:
            stop('This step is unknown')
    if not steps:
        stop('Add at least one step')
    return {'name': a['name'].strip(), 'on': a.get('on') is not False, 'when': when, 'wait_for_viewers': a.get('wait_for_viewers') is True, 'steps': steps}


# ---- systemd

def systemctl(*args, check=True):
    r = subprocess.run(['systemctl', '--user', *args], capture_output=True, text=True)
    if check and r.returncode:
        stop(f'systemctl {" ".join(args)}: {r.stderr.strip()}')
    return r


def timing(when):
    """The lines of [Timer]"""
    if when['type'] == 'time':
        days = '' if len(when['days']) == 7 else ','.join(when['days']) + ' '
        return f'OnCalendar={days}*-*-* {when["at"]}\nPersistent=true'  # catches up when the computer was off
    if when['type'] == 'hours':
        return f'OnCalendar=*-*-* 00/{when["every"]}:00'
    if when['type'] == 'start':
        return 'OnStartupSec=2min'
    return f'OnCalendar=*:0/{CHECK_MINUTES[when["type"]]}'


def units(a):
    """file name -> text. The user's words stay out of them; systemd would read a % or a quote."""
    path = ROOT.replace('%', '%%').replace('\\', '\\\\').replace('"', '\\"')
    name = UNIT + a['id']
    return {name + '.service': f'[Unit]\nDescription=Babylon automation {a["id"]}\n[Service]\nType=oneshot\nNice=10\nExecStart="{path}/scripts/automation.py" check {a["id"]}\n',
            name + '.timer': f'[Unit]\nDescription=Babylon automation {a["id"]}\n[Timer]\n{timing(a["when"])}\n[Install]\nWantedBy=timers.target\n'}


def sync():
    """Make systemd match the settings file."""
    want, old = {}, {}
    for a in everything():
        if a['on']:
            want.update(units(a))
    os.makedirs(UNITS, exist_ok=True)
    for f in os.listdir(UNITS):
        if re.fullmatch(re.escape(UNIT) + r'[a-z0-9-]+\.(service|timer)', f):
            with open(f'{UNITS}/{f}') as unit:
                old[f] = unit.read()
    changed = {f for f in want.keys() | old.keys() if want.get(f) != old.get(f)}
    timers = sorted(f for f in changed if f.endswith('.timer'))
    for t in timers:
        if t in old:
            systemctl('disable', '--now', t, check=False)
            # Forget the last run, or a new time that has passed today would run at once
            systemctl('clean', '--what=state', t, check=False)
    for f in changed:
        if f in want:
            with open(f'{UNITS}/{f}.part', 'w') as out:
                out.write(want[f])
            os.replace(f'{UNITS}/{f}.part', f'{UNITS}/{f}')
        else:
            os.remove(f'{UNITS}/{f}')
    if changed:
        systemctl('daemon-reload')
    for t in timers:
        if t in want:
            # "At sign-in" must wait for the next one, not run now
            systemctl('enable', *([] if 'OnStartupSec' in want[t] else ['--now']), t)


# ---- the commands of the app

def slug(name, taken):
    plain = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower()
    base = re.sub(r'[^a-z0-9]+', '-', plain).strip('-')[:40].strip('-') or 'automation'
    return next(s for s in [base, *(f'{base}-{i}' for i in range(2, 999))] if s not in taken)


def save(value):
    all_, clean = everything(), check_settings(value, catalog())
    id_ = value.get('id')
    old = next((a for a in all_ if a['id'] == id_), None)
    if id_ and not old:
        stop(f'There is no automation {id_}')
    new = {'id': id_ or slug(clean['name'], {a['id'] for a in all_}), **clean}
    if not old or old['when'] != new['when'] or not old['on']:
        remember(new)
    change([new if a is old else a for a in all_] if old else [*all_, new], all_)


def switch(value):
    all_, a = everything(), find(value.get('id'))
    if value.get('on') is True and not a['on']:
        remember(a)
    change([{**x, 'on': value.get('on') is True} if x['id'] == a['id'] else x for x in all_], all_)


def delete(value):
    all_, a = everything(), find(value.get('id'))
    change([x for x in all_ if x['id'] != a['id']], all_)
    for end in ('json', 'log', 'lock'):
        if os.path.exists(f'{CACHE}/{a["id"]}.{end}'):
            os.remove(f'{CACHE}/{a["id"]}.{end}')


def change(new, old):
    write(FILE, new)
    try:
        sync()
    except SystemExit:
        write(FILE, old)  # the file must not promise a timer that is not there
        raise


def remember(a):
    """Start from now: films that are here already are not new."""
    s = {k: v for k, v in state(a['id']).items() if k not in ('seen', 'down')}
    if a['when']['type'] == 'new':
        items = imports(a['when']['what'])
        s['seen'] = items[0]['id'] if items else 0
    write(f'{CACHE}/{a["id"]}.json', s)


def state(id_):
    return read(f'{CACHE}/{id_}.json', {})


def listing():
    cat, out = catalog(), []
    for a in everything():
        s, held = state(a['id']), lock(a['id'])
        if held:
            held.close()
            if s.get('running'):
                s.update(running=False, ok=False, text='It was stopped before the end')
        t = dict(l.split('=', 1) for l in systemctl('show', f'{UNIT}{a["id"]}.timer', '-p', 'NextElapseUSecRealtime', check=False).stdout.splitlines() if '=' in l) if a['on'] else {}
        try:
            with open(f'{CACHE}/{a["id"]}.log', errors='replace') as f:
                log = f.read()[-60000:]
        except FileNotFoundError:
            log = ''
        out.append({**a, 'next': t.get('NextElapseUSecRealtime', '') if a['when']['type'] in ('time', 'hours') else '', 'running': not held,
                    'last': {k: s.get(k) for k in ('at', 'ok', 'text')} if s.get('at') else None, 'log': log})
    return {'automations': out, 'tasks': [t['id'] for t in cat['tasks'].values() if usable(t)], 'hours': HOURS}


# ---- is it time?

def get(url, key=None, seconds=15):
    return urllib.request.urlopen(urllib.request.Request(url, headers={'X-Api-Key': key} if key else {}), timeout=seconds).read()


def imports(what):
    """The last films or episodes that arrived, newest first."""
    app, _ = ARR[what]
    url = (catalog()['services'].get(app) or {}).get('url') or stop(f'{app} has no address in catalog.json')
    try:
        key = re.search(r'<ApiKey>(\w+)', open(f'{ROOT}/config/{app}/config.xml').read())[1]
        path = '/api/v3/history?page=1&pageSize=100&sortKey=date&sortDirection=descending&eventType=3&includeMovie=true&includeSeries=true&includeEpisode=true'
        records = json.loads(get(url.rstrip('/') + path, key))['records']
    except (OSError, ValueError, KeyError, TypeError) as e:
        stop(f'{app.title()} does not answer: {e}')
    return sorted(records, key=lambda r: -r['id'])


def names(records, what):
    """Titles without doubles; a show once, however many episodes came."""
    return list(dict.fromkeys((r.get(ARR[what][1]) or {}).get('title') or 'Unknown title' for r in reversed(records)))


def new_since(records, seen, now):
    """Records after `seen`. Nothing while a batch is still arriving: a season comes in as many episodes."""
    fresh = [r for r in records if r['id'] > seen]
    if fresh:
        newest = time.strptime(fresh[0]['date'][:19], '%Y-%m-%dT%H:%M:%S')
        if now - calendar.timegm(newest) < 300:
            return []
    return fresh


def answers(service):
    try:
        get(service['url'].rstrip('/') + service['health'], seconds=10)
        return True
    except OSError:
        return False


def due(a, s):
    """(is it time, the titles that arrived). Keeps in s what the next look needs."""
    when = a['when']
    if when['type'] == 'new':
        records = imports(when['what'])
        if 'seen' not in s:
            s['seen'] = records[0]['id'] if records else 0
            return False, []
        fresh = new_since(records, s['seen'], time.time())
        s['next_seen'] = fresh[0]['id'] if fresh else s['seen']
        return bool(fresh), names(fresh, when['what'])
    if when['type'] == 'down':
        # Twice in a row, so a restart does not count; then once until it has answered again
        s['down'] = 0 if answers(catalog()['services'][when['service']]) else s.get('down', 0) + 1
        return s['down'] == 2, []
    return True, []


# ---- running

def lock(id_, seconds=0):
    """The open lock file, or None when the automation is running. The list holds the lock for a moment
    to see whether one runs, so a run must try for longer than that."""
    os.makedirs(CACHE, exist_ok=True)
    f, end = open(f'{CACHE}/{id_}.lock', 'w'), time.time() + seconds
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError:
            if time.time() >= end:
                f.close()
                return None
            time.sleep(0.05)


def viewers():
    try:
        url = catalog()['services']['tunarr']['url'].rstrip('/')
        return sum(x.get('numConnections', 0) for ss in json.loads(get(url + '/api/sessions')).values() for x in ss)
    except (OSError, ValueError, KeyError, AttributeError):
        return 0  # nobody can watch a Tunarr that does not answer


def notify(title, text):
    """A message on the desktop. No desktop, no message."""
    try:
        subprocess.run(['notify-send', '--app-name=Babylon', '--', title, text], capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def command(args, say):
    p = subprocess.Popen(args, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace', env={**os.environ, 'PYTHONUNBUFFERED': '1'})
    for l in p.stdout:
        say('  ' + l.rstrip().split('\r')[-1])
    return p.wait()


def step(s, cat, arrived, a, say):
    """Returns what went wrong, or None."""
    if s['type'] == 'wait':
        say(f'Wait {s["minutes"]} minutes')
        time.sleep(s['minutes'] * 60)
    elif s['type'] == 'notify':
        text = s['text'].replace('{new}', ', '.join(arrived[:5]) + (f' and {len(arrived) - 5} more' if len(arrived) > 5 else '') or 'nothing new')
        say('Message: ' + text)
        notify(a['name'], text)
    elif s['type'] == 'service':
        name = cat['services'].get(s['id'], {}).get('name') or stop(f'{s["id"]} is not in the catalog any more')
        say(f'{s["action"].title()} {name}')
        args = {'start': ['up', '-d', '--no-recreate'], 'stop': ['stop'], 'restart': ['restart']}[s['action']]
        if command(['docker', 'compose', *args, s['id']], say):
            return f'{name}: {s["action"]} did not work'
    else:
        task = cat['tasks'].get(s['id'])
        if not task or not usable(task):
            stop(f'The task {s["id"]} is not in the catalog any more')
        say(task['name'] + (': ' + ', '.join(v for v in s['values'].values() if v) if s['values'] else ''))
        code = command(arguments(task, s['values']), say)
        if code:
            return f'{task["name"]} failed (exit code {code})'


def run(a, s, arrived=(), by_hand=False):
    """Run the steps; the first failure ends it. Returns whether all went well."""
    result = f'{CACHE}/{a["id"]}.json'
    with open(f'{CACHE}/{a["id"]}.log', 'w') as log:
        def say(text):
            print(text, flush=True)
            log.write(text + '\n')
            log.flush()
        s.update(at=int(time.time()), running=True, ok=None, text='Running')
        write(result, s)
        say(time.strftime('%Y-%m-%d %H:%M ') + a['name'] + (': ' + ', '.join(arrived) if arrived else ''))
        wrong = None
        try:
            if a['wait_for_viewers'] and not by_hand and viewers():
                say('Somebody is watching a channel: waiting until nobody is')
                write(result, {**s, 'text': 'Waiting until nobody watches'})
                end = time.time() + VIEWERS_HOURS * 3600
                while viewers():
                    if time.time() > end:
                        stop(f'Somebody was watching for {VIEWERS_HOURS} hours')
                    time.sleep(60)
            cat = catalog()
            for x in a['steps']:
                wrong = step(x, cat, list(arrived), a, say)
                if wrong:
                    break
        except SystemExit as e:
            wrong = str(e)
        except OSError as e:
            wrong = f'{e.filename or "A step"}: {e.strerror or e}'
        say(wrong or 'Done')
        # These films had their turn, also when a step failed: the message says so, and "Run now" tries again
        s['seen'] = s.pop('next_seen', s.get('seen'))
        if s['seen'] is None:
            del s['seen']
        s.update(running=False, ok=not wrong, text=wrong or 'Done')
        write(result, s)
    if wrong and not by_hand:
        notify(a['name'], wrong)
    return not wrong


def main(args):
    if args in (['save'], ['switch'], ['delete']):
        {'save': save, 'switch': switch, 'delete': delete}[args[0]](json.load(sys.stdin))
        return print(json.dumps(listing(), ensure_ascii=False))
    if args == ['list']:
        return print(json.dumps(listing(), ensure_ascii=False))
    if args == ['sync']:
        return sync()
    if len(args) != 2 or args[0] not in ('run', 'check'):
        return print(__doc__)
    a, by_hand = find(args[1]), args[0] == 'run'
    held = lock(a['id'], 2)
    if not held:
        stop('This automation is already running')
    s, arrived = state(a['id']), []
    if not by_hand:
        now, arrived = due(a, s)
        if not now:
            s.pop('next_seen', None)
            return write(f'{CACHE}/{a["id"]}.json', s)
    if not run(a, s, arrived, by_hand):
        sys.exit(1)


if __name__ == '__main__':
    main(sys.argv[1:])
