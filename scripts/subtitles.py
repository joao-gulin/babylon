#!/usr/bin/env python3
"""Subtitles for films and shows, from Jellyfin's "Open Subtitles" plugin. Log in there first: Jellyfin > Dashboard > Plugins.

  subtitles.py set LANGUAGE... [--not-for LANGUAGE...]   what to get, the best one first: subtitles.py set pt-BR pt en --not-for pt
                                                         --not-for: nothing for films and shows that only have sound in these languages
  subtitles.py list                                      how many are missing, and which come first; changes nothing
  subtitles.py try [N]                                   which subtitle the next N titles would get; downloads nothing
  subtitles.py time [N]                                  put the next N that Babylon got earlier in time with the video; --try changes nothing
  subtitles.py get [N]                                   get them for the next N titles, or for all; stops when the plugin gives no more today

For the app: status; connect with {"username", "password", "languages", "not_for"} as JSON on the input; check; disconnect.
connect asks OpenSubtitles.com whether it accepts the login, installs the plugin when it is not there, and turns the timer on.

What is on a channel soonest comes first. Each subtitle becomes a small file beside the video, so channels can show it without reading the whole film.
Files that were there already are never replaced. The plugin reads a part of each video to find the exact match, so this goes one by one with pauses.
A subtitle made for another release is put in time with the one inside the video, when there is one (timing.py). That reads an episode whole, and five minutes of a film."""
import fcntl, json, math, os, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
import timing

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
CONFIG = f'{ROOT}/config/subtitles.json'
DONE = f'{ROOT}/config/subtitles-done.json'  # what was looked up; only the one that runs writes it
PLUGIN = 'Open Subtitles'
UNIT = 'babylon-subtitles'
NAMES = {'en': 'English', 'pt-BR': 'Portuguese (Brazil)', 'pt': 'Portuguese (Portugal)', 'es': 'Spanish', 'fr': 'French', 'de': 'German', 'it': 'Italian', 'nl': 'Dutch', 'pl': 'Polish', 'sv': 'Swedish',
         'da': 'Danish', 'no': 'Norwegian', 'fi': 'Finnish', 'cs': 'Czech', 'hu': 'Hungarian', 'ro': 'Romanian', 'tr': 'Turkish', 'el': 'Greek', 'ru': 'Russian', 'uk': 'Ukrainian', 'ja': 'Japanese',
         'ko': 'Korean', 'zh-CN': 'Chinese (simplified)', 'ar': 'Arabic', 'he': 'Hebrew', 'hi': 'Hindi'}
CODES = {'pt': 'por', 'en': 'eng', 'es': 'spa', 'fr': 'fra', 'de': 'deu', 'it': 'ita', 'nl': 'nld', 'pl': 'pol', 'sv': 'swe', 'da': 'dan', 'no': 'nor', 'fi': 'fin', 'cs': 'ces', 'hu': 'hun', 'ro': 'ron',
         'tr': 'tur', 'el': 'ell', 'ru': 'rus', 'uk': 'ukr', 'ja': 'jpn', 'ko': 'kor', 'zh': 'zho', 'ar': 'ara', 'he': 'heb', 'hi': 'hin'}
OLD_CODES = {'pob': 'por', 'fre': 'fra', 'ger': 'deu', 'dut': 'nld', 'cze': 'ces', 'rum': 'ron', 'gre': 'ell', 'chi': 'zho'}
AGAIN = 14 * 86400  # a title without a subtitle, or with a second choice, is looked up again after this
PAUSE = 8
OLDER = 30  # so many that were there already are put in time in each run
KINDS = {'disc': r'blu-?ray|bdrip|brrip|bdremux|remux|\bbd\b', 'web': r'web-?dl|web-?rip|\bweb\b|amzn|\bnf\b|hmax|dsnp', 'tv': r'hdtv|pdtv|dsr', 'dvd': r'dvd'}
CUTS = r"extended|director'?s|unrated|theatrical|final[ .]cut|remastered"


class NoMore(Exception):
    pass


def three(code):
    code = code.lower().split('-')[0]
    return OLD_CODES.get(code) or CODES.get(code) or code


def ask(path, method='GET', raw=False, body=None):
    key = json.load(open(f'{ROOT}/config/logins.json'))['jellyfin_api_key']
    base = os.environ.get('JELLYFIN_URL', 'http://localhost:8096').rstrip('/')
    r = urllib.request.urlopen(urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                                      headers={'Authorization': f'MediaBrowser Token="{key}"', **({} if body is None else {'Content-Type': 'application/json'})}), timeout=90).read()
    return r if raw else json.loads(r or 'null')


def read(path):
    try:
        return json.load(open(path))
    except FileNotFoundError:
        return {}


def settings():
    c = read(CONFIG)
    if not c.get('languages'):
        sys.exit('Choose the languages first, for example: subtitles.py set pt-BR pt en')
    return {**c, 'done': read(DONE)}


def keep(path, value):
    with open(path + '.new', 'w') as f:
        json.dump(value, f, indent=1, ensure_ascii=False)
    os.replace(path + '.new', path)


def beside(video, code):
    return f'{os.path.splitext(video)[0]}.{three(code)}.srt'


def rank(item, c):
    """The place of the best separate subtitle it has in the list of languages; the length of the list when it has none."""
    path, mine = item['Path'], c['done'].get(item['Path'], {})
    places = [c['languages'].index(mine['language'])] if mine.get('language') in c['languages'] and os.path.exists(beside(path, mine['language'])) else []
    ours = beside(path, mine['language']) if mine.get('language') else None
    for s in item.get('MediaStreams') or []:
        if s['Type'] == 'Subtitle' and s.get('IsExternal') and s.get('Path') != ours:
            places += [i for i, l in enumerate(c['languages']) if three(l) == three(s.get('Language') or '')][:1]
    places += [i for i, l in enumerate(c['languages']) if beside(path, l) != ours and os.path.exists(beside(path, l))]
    return min(places, default=len(c['languages']))


def needs(item, c, now):
    if not item.get('Path') or not item.get('MediaStreams'):
        return False
    sound = {three(s.get('Language') or 'und') for s in item['MediaStreams'] if s['Type'] == 'Audio'}
    if sound and sound <= {three(l) for l in c.get('not_for', [])}:
        return False
    return rank(item, c) > 0 and now - c['done'].get(item['Path'], {}).get('time', 0) > AGAIN


def words(name):
    return set(re.findall(r'[a-z0-9]+', name.lower()))


def kinds(name):
    return {k for k, r in KINDS.items() if re.search(r, name, re.I)}


def score(r, item):
    """How well a subtitle fits this file; None when it does not."""
    if (r.get('Format') or 'srt').lower() != 'srt' or r.get('Forced') or r.get('AiTranslated') or r.get('MachineTranslated'):
        return None
    name, file = r.get('Name') or '', os.path.basename(item['Path'])
    if item['Type'] == 'Episode':
        said = re.search(r's(\d{1,2})[ ._-]?e(\d{1,3})(?!\d)', name, re.I)
        real = (item.get('ParentIndexNumber'), item.get('IndexNumber'))
        if said and None not in real and (int(said[1]), int(said[2])) != real:
            return None
    points = 100 if r.get('IsHashMatch') else 0
    rate = next((s.get('RealFrameRate') or s.get('AverageFrameRate') for s in item['MediaStreams'] if s['Type'] == 'Video'), None)
    if rate and r.get('FrameRate') and not r.get('IsHashMatch'):
        if abs(rate / r['FrameRate'] - 1) > .02 and r['FrameRate'] < 31 and rate < 31:
            return None  # it would run away from the picture
        points += 5
    a, b = kinds(name), kinds(file)
    points += 20 if a & b else -20 if a and b else 0
    points -= 15 * len({x.lower() for x in re.findall(CUTS, name, re.I)} ^ {x.lower() for x in re.findall(CUTS, file, re.I)})
    group = re.search(r'-([A-Za-z0-9]+)(?:\.\w{3})?$', file)
    points += 25 if group and group[1].lower() in words(name) else 0
    points += 20 * len(words(name) & words(file)) / max(len(words(file)), 1)
    return points + min(math.log10((r.get('DownloadCount') or 0) + 1), 5) - (8 if r.get('HearingImpaired') else 0)


def text(data):
    for code in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            return data.decode(code).replace('\r\n', '\n')
        except UnicodeDecodeError:
            pass


def fits(t, minutes, kind):
    """Its last words must come before the end of the video, but not long before it."""
    times = [int(h) * 60 + int(m) + int(s) / 60 for h, m, s in re.findall(r'--> *(\d+):(\d\d):(\d\d)', t or '')]
    if len(times) < 5:
        return 'almost empty'
    if minutes and max(times) > minutes + 1:
        return 'longer than the video'
    if minutes and max(times) < minutes * (.7 if kind == 'Movie' else .5):
        return 'ends too early'


def search(item, code):
    found = ask(f'/Items/{item["Id"]}/RemoteSearch/Subtitles/{code}') or []
    good = [(s, r) for r in found for s in [score(r, item)] if s is not None and s > -15]
    return [r for _, r in sorted(good, key=lambda x: -x[0])]


def title(item):
    return f'{item["SeriesName"]} S{item.get("ParentIndexNumber") or 0:02}E{item.get("IndexNumber") or 0:02}' if item.get('SeriesName') else item['Name']


def soonest():
    """{Jellyfin id: when it is on a channel next}"""
    out, now = {}, time.time() * 1000
    try:
        import channel as ch
        for x in ch.api('GET', '/channels'):
            p = ch.api('GET', f'/channels/{x["id"]}/programming')
            ids = {i: ((y.get('program') or {}).get('externalId') or '').replace('-', '') for i, y in (p.get('programs') or {}).items()}
            for t, i in ch.airings(p['lineup'], x['startTime']):
                if t > now and ids.get(i):
                    out[ids[i]] = min(t, out.get(ids[i], t))
    except (SystemExit, OSError, KeyError) as e:
        print(f'The channels do not answer, so the order is by name ({e})')
    return out


def missing(c):
    items = ask('/Items?Recursive=true&IncludeItemTypes=Movie,Episode&Fields=MediaStreams,Path')['Items']
    when, now = soonest(), time.time()
    left = [i for i in items if needs(i, c, now)]
    return items, sorted(left, key=lambda i: (when.get(i['Id'].replace('-', ''), math.inf), title(i))), when


def number(i):
    """The plugin takes its numbers apart at the dashes, and the one in pt-BR confuses it: srt-pt-BR-123 becomes srt-pt-123."""
    return re.sub(r'-([a-z]{2})-[A-Za-z]{2}-(\d+)$', r'-\1-\2', i)


def tracks(item):
    """The subtitles inside the video, and how much of it they are from"""
    if not any(s['Type'] == 'Subtitle' and not s.get('IsExternal') and not s.get('IsForced') for s in item['MediaStreams']):
        return [], 1
    minutes = (item.get('RunTimeTicks') or 0) / 6e8
    if minutes < 70:
        return timing.inside(item['Path']), 1
    windows = timing.pieces(minutes)
    return timing.inside(item['Path'], windows), sum(n for _, n in windows) / minutes / 60


def write(path, t):
    with open(path + '.new', 'w', encoding='utf-8') as f:
        f.write(t)
    os.replace(path + '.new', path)


def candidates(item, code):
    """The best ones there are, as (what the plugin says of it, text)"""
    for r in search(item, code)[:3]:
        try:
            t = text(ask('/Providers/Subtitles/Subtitles/' + urllib.parse.quote(number(r['Id']), safe=''), raw=True))
        except urllib.error.HTTPError as e:
            raise NoMore(f'the plugin gave no file ({e.code})')
        wrong = fits(t, (item.get('RunTimeTicks') or 0) / 6e8, item['Type'])
        if wrong:
            print(f'  Not "{r["Name"][:60]}": {wrong}', flush=True)
        else:
            yield r, t


def one(item, c):
    """Gets the best subtitle there is. Returns its language and what was done to its times, or None twice."""
    path, had, inside = item['Path'], rank(item, c), None
    for code in c['languages'][:had]:
        first = None
        found = candidates(item, code)
        while True:
            try:
                r, t = next(found)
            except StopIteration:
                break
            except (NoMore, OSError):
                if first:
                    break  # better the one that is here than none
                raise
            target, mine = beside(path, code), c['done'].get(path, {}).get('language')
            if os.path.exists(target) and not (mine and beside(path, mine) == target):
                return None, None  # somebody else's file
            if inside is None:
                try:
                    inside = tracks(item)
                except OSError as e:
                    print(f'  Its times are not checked: {e}', flush=True)
                    inside = None, 1
            timed = timing.in_time(t, *inside) if inside[0] else None
            first = first or (r, t, unsure(inside))
            if timed or not inside[0]:
                first = (r, *timed) if timed else first
                break
        if first:
            r, t, said = first
            write(target, t)
            print(f'{title(item)}: {code}{", made for this file" if r.get("IsHashMatch") else ""}, {said}', flush=True)
            return code, said
    return None, None


def unsure(inside):
    return 'does not fit, so its times stay' if inside[0] else 'the video could not be read' if inside[0] is None else 'nothing inside to compare with'


def put_in_time(items, when, c, count, trying=False):
    """Those that Babylon got before it looked at the times"""
    def ours(i):
        d = c['done'].get(i.get('Path'), {})
        return beside(i['Path'], d['language']) if d.get('language') and 'timed' not in d else None

    def theirs(i):  # changed by somebody since
        return os.path.getmtime(ours(i)) > c['done'][i['Path']]['time'] + 600
    left = sorted((i for i in items if i.get('MediaStreams') and ours(i) and os.path.exists(ours(i)) and not theirs(i)), key=lambda i: when.get(i['Id'].replace('-', ''), math.inf))
    for item in left[:count]:
        path, inside = ours(item), (None, 1)
        try:
            inside = tracks(item)
            said = unsure(inside)
            with open(path, encoding='utf-8') as f:
                old = f.read()
            new = timing.in_time(old, *inside)
            if new:
                said = new[1]
                if new[0] != old and not trying:
                    write(path, new[0])
        except (OSError, ValueError) as e:
            said = f'could not be read: {e}'  # not again each hour
        print(f'{title(item)}: {said}', flush=True)
        if not trying:
            c['done'][item['Path']]['timed'] = said
            keep(DONE, c['done'])
        if inside[0]:
            time.sleep(PAUSE)
    return max(len(left) - count, 0)


def alone():
    """One at a time, so that two never write the same files."""
    lock = open(CONFIG + '.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return lock
    except OSError:
        print('It is running already')
        sys.exit(0)


def tell_tunarr():
    """Tunarr shows a subtitle on a channel only after it has read the library again."""
    time.sleep(10)
    import channel as ch
    ch.scan()


def get(count):
    lock = alone()  # noqa: F841, open until the end
    c = settings()
    items, left, when = missing(c)
    left = left[:count]
    new, none, failed, told = 0, 0, 0, True
    for n, item in enumerate(left):
        if n:
            time.sleep(PAUSE)
        try:
            code, said = one(item, c)
            failed = 0
        except (NoMore, OSError) as e:
            failed += 1
            print(f'{title(item)}: {e}', flush=True)
            if failed == 3:
                print('Three times in a row: today\'s downloads are probably used up. The next run goes on from here.')
                break
            continue
        old = c['done'].get(item['Path'], {})
        c['done'][item['Path']] = {**old, 'time': int(time.time())} if not code else {'language': code, 'time': int(time.time()), 'timed': said}
        keep(DONE, c['done'])
        if code:
            new += 1
            told = False
            try:
                ask(f'/Items/{item["Id"]}/Refresh?metadataRefreshMode=Default&imageRefreshMode=None', 'POST')
            except OSError:
                pass  # Jellyfin finds it at its next scan
            if new % 50 == 0:
                tell_tunarr()
                told = True
        else:
            none += 1
            print(f'{title(item)}: nothing that fits', flush=True)
    print(f'{new} new subtitles, {none} titles without one')
    if not told:
        tell_tunarr()
    put_in_time(items, when, c, OLDER)


def choose(langs, no):
    if not isinstance(langs, list) or not isinstance(no, list) or not langs or not all(isinstance(l, str) and re.fullmatch(r'[a-z]{2}(-[A-Za-z]{2})?', l) for l in langs + no):
        sys.exit('Use codes of two letters: pt-BR pt en')
    keep(CONFIG, {**read(CONFIG), 'languages': list(dict.fromkeys(langs)), 'not_for': no})


# ---- the login, for the app
def plugin():
    return next((p for p in ask('/Plugins') if p['Name'] == PLUGIN), None)


def install():
    """Jellyfin loads a new plugin only when it starts."""
    offer = next((p for p in ask('/Packages') if p['name'] == PLUGIN), None)
    if not offer:
        sys.exit('Jellyfin does not offer the plugin "Open Subtitles". Look at Dashboard > Plugins > Repositories.')
    ask(f'/Packages/Installed/{urllib.parse.quote(PLUGIN)}?assemblyGuid={offer["guid"]}&version={offer["versions"][0]["version"]}', 'POST')
    for _ in range(60):
        time.sleep(1)
        if plugin():
            break
    else:
        sys.exit('Jellyfin did not install the plugin. Look at its log.')
    ask('/System/Restart', 'POST')
    time.sleep(4)
    for _ in range(90):
        try:
            p = plugin()
            if p and p['Status'] == 'Active':
                return p
        except (OSError, ValueError):
            pass
        time.sleep(1)
    sys.exit('Jellyfin did not start the plugin. Look at its log.')


def allowed(name, password):
    """Asks OpenSubtitles.com, through the plugin, and says how many downloads a day the account has."""
    try:
        return ask('/Jellyfin.Plugin.OpenSubtitles/ValidateLoginInfo', 'POST', body={'Username': name, 'Password': password}).get('Downloads')
    except urllib.error.HTTPError as e:
        if e.code in (400, 401):
            sys.exit('OpenSubtitles.com did not accept this login. Use the user name, not the email address, of an account at opensubtitles.com (not .org).')
        sys.exit(f'OpenSubtitles.com could not check the login now ({e.code}). Try again later.')


def systemctl(*args):
    return subprocess.run(['systemctl', '--user', *args], capture_output=True, text=True)


def connect(v):
    name, password = str(v.get('username') or '').strip(), str(v.get('password') or '').strip()
    p = plugin()
    if bool(name) != bool(password):
        sys.exit('Fill in both the user name and the password')
    old = ask(f'/Plugins/{p["Id"]}/Configuration') if p and p['Status'] == 'Active' else {}
    if not name and not old.get('Username'):
        sys.exit('Fill in the user name and the password')
    choose(v.get('languages'), v.get('not_for') or [])
    if name:
        if not p or p['Status'] != 'Active':
            p = install()
            old = ask(f'/Plugins/{p["Id"]}/Configuration')
        n = allowed(name, password)
        ask(f'/Plugins/{p["Id"]}/Configuration', 'POST', body={**old, 'Username': name, 'Password': password, 'CredentialsInvalid': False})
        keep(CONFIG, {**read(CONFIG), 'downloads': n})
    if systemctl('cat', UNIT + '.timer').returncode:
        subprocess.run([f'{ROOT}/scripts/install-timers.sh'], capture_output=True)
        systemctl('daemon-reload')
    systemctl('try-restart', UNIT + '.service')  # a run that is going on has the old languages
    on = systemctl('enable', '--now', UNIT + '.timer')
    print('Saved. ' + ('Subtitles come by themselves now, what is on a channel soonest first.' if not on.returncode else 'The timer "Get subtitles" did not start: ' + on.stderr.strip()[-200:]))


def check():
    p = plugin()
    old = ask(f'/Plugins/{p["Id"]}/Configuration') if p and p['Status'] == 'Active' else {}
    if not old.get('Username'):
        sys.exit('There is no login yet')
    n = allowed(old['Username'], old['Password'])
    keep(CONFIG, {**read(CONFIG), 'downloads': n})
    print(f'The login works. This account can download {n} subtitles a day.')


def disconnect():
    systemctl('disable', '--now', UNIT + '.timer')
    systemctl('stop', UNIT + '.service')
    p = plugin()
    if p and p['Status'] == 'Active':
        ask(f'/Plugins/{p["Id"]}/Configuration', 'POST', body={**ask(f'/Plugins/{p["Id"]}/Configuration'), 'Username': '', 'Password': '', 'CredentialsInvalid': False})
    keep(CONFIG, {k: x for k, x in read(CONFIG).items() if k != 'downloads'})
    print('Disconnected. The subtitles you have stay.')


def status():
    """Never the password."""
    c, p = {'languages': [], 'not_for': [], **read(CONFIG), 'done': read(DONE)}, plugin()
    login = ask(f'/Plugins/{p["Id"]}/Configuration') if p and p['Status'] == 'Active' else {}
    out = {'names': NAMES, 'languages': c['languages'], 'not_for': c['not_for'], 'downloads': c.get('downloads'), 'plugin': bool(login), 'connected': bool(login.get('Username')),
           'refused': bool(login.get('CredentialsInvalid')), 'timer': systemctl('is-active', UNIT + '.timer').stdout.strip() == 'active', 'running': systemctl('is-active', UNIT + '.service').stdout.strip() == 'activating'}
    if out['connected'] and c['languages']:
        items, now = ask('/Items?Recursive=true&IncludeItemTypes=Movie,Episode&Fields=MediaStreams,Path')['Items'], time.time()
        out.update(titles=len(items), have=sum(rank(i, c) < len(c['languages']) for i in items if i.get('Path')), left=sum(needs(i, c, now) for i in items))
    print(json.dumps(out))


def main(args):
    if args[:1] == ['set'] and len(args) > 1:
        i = args.index('--not-for') if '--not-for' in args else len(args)
        langs, no = args[1:i], args[i + 1:]
        choose(langs, no)
        print('Subtitles: ' + ', then '.join(langs) + (f'. None for films and shows that only have {", ".join(no)}' if no else ''))
    elif args in (['status'], ['check'], ['disconnect'], ['connect']):
        try:
            connect(json.load(sys.stdin)) if args == ['connect'] else globals()[args[0]]()
        except OSError as e:
            sys.exit(f'Jellyfin does not answer: {e}')
    elif args == ['list']:
        c = settings()
        items, left, when = missing(c)
        have = [rank(i, c) for i in items if i.get('Path')]
        print(f'{len(items)} films and episodes, {len(left)} to look up now')
        for n, l in enumerate(c['languages']):
            print(f'  {l}: {have.count(n)}')
        for i in left[:10]:
            t = when.get(i['Id'].replace('-', ''))
            print(f'  {time.strftime("%a %d %b %H:%M", time.localtime(t / 1000)) if t else "not planned":18} {title(i)}')
    elif args[:1] == ['time'] and all(a.isdigit() or a == '--try' for a in args[1:]):
        lock = '--try' in args or alone()  # noqa: F841, open until the end
        c = settings()
        items, _, when = missing(c)
        count = next((int(a) for a in args[1:] if a.isdigit()), OLDER)
        print(f'{put_in_time(items, when, c, count, "--try" in args)} left to look at')
    elif args[:1] in (['try'], ['get']) and len(args) < 3 and all(a.isdigit() for a in args[1:]):
        if args[0] == 'get':
            return get(int(args[1]) if args[1:] else None)
        c = settings()
        for item in missing(c)[1][:int(args[1]) if args[1:] else 5]:
            r, code = next(((x[0], l) for l in c['languages'][:rank(item, c)] for x in [search(item, l)] if x), (None, None))
            print(f'{title(item)}: ' + (f'{code}, {"made for this file, " if r.get("IsHashMatch") else ""}{r["Name"][:80]}' if r else 'nothing that fits'), flush=True)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
