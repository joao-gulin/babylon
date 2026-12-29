#!/usr/bin/env python3
"""What needs attention: films no channel can show, missing dubs, wrong files and stuck downloads. For the app's page "Needs attention".

  attention.py list              everything, as JSON; changes nothing
  attention.py show              the same, to read
  attention.py fix ID [try]      repair one: ID comes from the list. With try it only says which file it would take
  attention.py fix-all KIND [try]   the same for all of one kind, dub or hdr, one after the other. What was not found is left alone for three days
  attention.py hide ID           do not mention it again; show-all brings the hidden ones back

A better file is downloaded and looked at first. The old one is replaced only when the new one is right."""
import collections, concurrent.futures, datetime as dt, json, os, re, signal, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import channel as ch

ROOT = ch.ROOT
SAVED = os.environ.get('ATTENTION_FILE', ROOT + '/config/attention.json')
MOVIES = os.environ.get('MOVIES_DIR', '/srv/media/movies')
TORBOX = os.environ.get('TORBOX_URL', 'https://api.torbox.app/v1/api')
PORTS = {'radarr': 7878, 'sonarr': 8989}
LONGER = r'\b(extended|uncut|unrated|redux|special edition|director\W?s|dc|ultimate|cut|remastered|version)\b'
PACK = r'\b(\d+\s*(films?|movies)|(film|movie)?\s*collection|franchise|trilogy|duology|quadrilogy|anthology|saga)\b'
WAIT = 300  # seconds for a download
ALL = ('dub', 'hdr')  # kinds that are certain enough to repair without looking at each
REST = 3  # days before fix-all searches again for what it did not find
LANGUAGES = {v: k for k, vs in ch.CODES.items() for v in vs.split() if k != 'Portuguese (Brazil)'}


def ask(url, method='GET', body=None, headers={}, wait=60):
    request = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(), headers={'Content-Type': 'application/json', 'User-Agent': 'babylon', **headers})
    return json.loads(urllib.request.urlopen(request, timeout=wait).read() or 'null')


def arr(app, path, method='GET', body=None, wait=60):
    key = re.search(r'<ApiKey>(\w+)', open(f'{ROOT}/config/{app}/config.xml').read())[1]
    base = os.environ.get(app.upper() + '_URL', f'http://localhost:{PORTS[app]}').rstrip('/')
    return ask(base + '/api/v3' + path, method, body, {'X-Api-Key': key}, wait)


def torbox(path, method='GET', body=None):
    config = json.load(open(ROOT + '/config/decypharr/config.json'))
    key = next((d.get('api_key') or (d.get('download_api_keys') or [''])[0] for d in config.get('debrids') or [] if 'torbox' in (d.get('provider') or d.get('name') or '')), None)
    return ask(TORBOX + path, method, body, {'Authorization': 'Bearer ' + key}) if key else None


def minutes(text):
    try:
        return sum(float(x) * 60 ** i for i, x in enumerate(reversed((text or '0').split(':')))) / 60
    except ValueError:
        return 0


def tmdb(p):
    return next((int(i['id']) for i in p.get('identifiers') or [] if i.get('type') == 'tmdb' and str(i.get('id')).isdigit()), None)


# ---- what is wrong

def item(kind, key, title, detail, fix=None, about=''):
    return {'id': f'{kind}:{key}', 'kind': kind, 'title': title, 'detail': detail, 'fix': fix, 'about': about}


def film_problems(films, channels, facts, year):
    """From the film channels: films on none, and films without the dub their channel is for."""
    where, left = ch.place(films, channels, facts, year)
    out, name = [], lambda p: f'{p["title"]} ({p.get("year")})'
    for p, why in left:
        key, fact = tmdb(p), facts[p['uuid']]
        if why == '4K HDR':
            out.append(item('hdr', key or p['uuid'], name(p), 'On no channel: it is 4K HDR, too heavy to convert beside other channels.', key and 'Find a 1080p file',
                            'This replaces the 4K file, also in Jellyfin.'))
        elif 'foreign dub' in why:
            original = ch.CODES.get(fact['language'], 'eng').split()[0]
            spoken = ', '.join(LANGUAGES.get(a, a) for a in fact['audio'])
            out.append(item('dub', f'{key or p["uuid"]}:{original}', name(p), f'On no channel: its only sound is {spoken}.', key and f'Find it in {LANGUAGES.get(original, original)}', 'This replaces the file, also in Jellyfin.'))
        else:
            out.append(item('norule', p['uuid'], name(p), 'On no channel: it fits no rule. Add it to a channel under "Always include", or change a rule.'))
    for slug, c in channels.items():
        wanted = {a for r in c['movies']['rules'] for a in r.get('audio', [])}
        for p in films:
            heard = set(facts[p['uuid']]['audio'])
            if wanted and where.get(p['uuid']) == slug and heard and not heard & wanted and tmdb(p):
                a = sorted(wanted)[0]
                out.append(item('dub', f'{tmdb(p)}:{a}', name(p), f'{c["name"]} is for films in {LANGUAGES.get(a, a)}, and this file is not.', f'Find it in {LANGUAGES.get(a, a)}', 'This replaces the file, also in Jellyfin.'))
    return out


def file_problems(movies):
    """Files that are probably another film, or a pack of several."""
    out = []
    for m in movies:
        f = m.get('movieFile')
        if not f:
            continue
        name, real, said = os.path.basename(f.get('relativePath') or ''), minutes((f.get('mediaInfo') or {}).get('runTime')), m.get('runtime') or 0
        why = None
        if re.search(PACK, re.sub(r'[._]', ' ', name), re.I) and not re.search(PACK, m['title'], re.I) and not (said and abs(real - said) <= said * .05):
            why = 'The file has the name of a pack of several films.'
        elif said > 40 and 0 < real < said * .75:
            why = 'The file is much shorter than the film.'
        elif said > 40 and real > said * 1.35 and not re.search(LONGER, re.sub(r'[._]', ' ', name), re.I):
            why = 'The file is much longer than the film.'
        if why:
            out.append(item('file', m['tmdbId'], f'{m["title"]} ({m.get("year")})', f'{why} It takes {real:.0f} minutes, and the film {said}.' + (' It can also be a longer version, so look at it first.' if real > said else ''), 'Find another file',
                            'This replaces the file, also in Jellyfin.'))
    return out


def queue_problems(app, records):
    out, seen = [], set()
    for r in records:
        bad = r.get('trackedDownloadStatus') in ('warning', 'error') or r.get('status') in ('failed', 'warning')
        key = r.get('downloadId') or r['id']
        if not bad or key in seen:
            continue
        seen.add(key)
        why = [r.get('errorMessage')] + [m for s in r.get('statusMessages') or [] for m in s.get('messages') or []]
        out.append(item('queue', f'{app}:{r["id"]}', r.get('title') or 'Unknown', ' '.join(dict.fromkeys(w for w in why if w)) or 'It does not go on.', 'Look for another', 'This download is removed and not taken again.'))
    return out


def torbox_problems(torrents, now, using=()):
    """Downloads that TorBox has had for over 12 hours without finishing. using: hashes Sonarr or Radarr still wait for."""
    out = []
    for t in torrents:
        try:
            days = (now - dt.datetime.fromisoformat(t['created_at'].replace('Z', '+00:00'))).total_seconds() / 86400
        except (ValueError, KeyError, AttributeError):
            continue
        if t.get('download_present') or days < .5 or (t.get('hash') or '').lower() in using:
            continue
        age = f'{days:.0f} days' if days >= 2 else f'{days * 24:.0f} hours'
        out.append(item('torbox', t['id'], t.get('name') or 'Unknown', f'In TorBox for {age} without a finished file: {t.get("download_state") or "no state"}.', 'Remove it', 'It is deleted from your TorBox account.'))
    return out


def saved():
    try:
        return json.load(open(SAVED))
    except (OSError, ValueError):
        return {'hidden': []}


def collect():
    """({part: problems}, [what could not be checked])"""
    def films():
        channels = ch.rule_channels()
        if not channels:
            return []
        movies = ch.library_films()
        return film_problems(movies, channels, ch.film_facts(movies, channels), dt.date.today().year)
    def queues():
        return [x for app in PORTS for x in queue_problems(app, arr(app, '/queue?pageSize=1000')['records'])]
    def debrid():
        answer = torbox('/torrents/mylist?bypass_cache=true')
        using = {(r.get('downloadId') or '').lower() for app in PORTS for r in arr(app, '/queue?pageSize=1000')['records']}
        return torbox_problems((answer or {}).get('data') or [], dt.datetime.now(dt.timezone.utc), using)
    parts, out, notes = {'The film channels': films, 'Radarr': lambda: file_problems(arr('radarr', '/movie')), 'The downloads': queues, 'TorBox': debrid}, [], []
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for name, work in [(n, pool.submit(f)) for n, f in parts.items()]:
            try:
                out += work.result()
            except (Exception, SystemExit) as e:
                notes.append(f'{name} could not be checked: {str(e)[:200]}')
    return out, notes


def listing(everything=False):
    hidden = set(saved().get('hidden', []))
    found, notes = collect()
    unique = {x['id']: x for x in found}
    return {'items': [x for x in unique.values() if everything or x['id'] not in hidden], 'hidden': len(hidden & set(unique)), 'notes': notes}


# ---- a better file for a film

def usable(release, want):
    """Can this release be the better file? want: language (code) or None, single: no packs."""
    quality, title = release['quality']['quality'], re.sub(r'[._]', ' ', release['title'])
    if quality.get('resolution') != 1080 or quality.get('source') not in ('webdl', 'webrip', 'bluray') or quality.get('modifier') == 'remux':
        return False
    if re.search(r'\b(2160p|4k)\b', title, re.I) or re.search(r'\b(dv|dovi)\b', title, re.I) and not re.search(r'\bhdr', title, re.I):
        return False
    if re.search(PACK, title, re.I) or release.get('size', 0) > 25e9 or not release.get('downloadAllowed', True):
        return False
    said = {l['name'] for l in release.get('languages') or []}
    if want == 'por':
        # "Dual" alone means Portuguese and English on Brazilian sites, and Hindi and English on Indian ones
        other = r'hindi|tamil|telugu|\b(hin|ita|italian|french|vff?|german|spanish|latino|castellano|rus|russian|ukr|kor|jpn|japanese|chinese)\b'
        return bool(said & {'Portuguese', 'Portuguese (Brazil)'} or re.search(r'\b(dublado|pt ?br|portugu\w+)\b', title, re.I)
                    or re.search(r'\b(dual|multi)\b', title, re.I) and not re.search(other, title, re.I) and not said - {'English', 'Unknown', 'Original'})
    # A rejection for something else than "you have a better one" is a real one
    fine = r'cutoff|upgrade|not wanted in profile|existing file|custom format'
    if any(not re.search(fine, str(r), re.I) for r in release.get('rejections') or []):
        return False
    return want is None or LANGUAGES.get(want) in said or 'Unknown' in said


def rank(release, want):
    title = release['title']
    sure = want == 'por' and bool(re.search(r'dublado|pt.?br|portugu', title, re.I))
    return (sure, min(release.get('seeders') or 0, 50) // 10, release.get('customFormatScore') or 0, -abs(release.get('size', 0) - 6e9))


def look_at(path):
    """{height, audio, minutes, hdr} of a file, or None"""
    try:
        out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration:stream=codec_type,height,width,color_transfer:stream_tags=language', '-of', 'json', path], capture_output=True, text=True, timeout=90)
        v = json.loads(out.stdout)
        video = next(s for s in v['streams'] if s['codec_type'] == 'video')
        return {'width': video['width'], 'minutes': float(v['format']['duration']) / 60, 'audio': {(s.get('tags') or {}).get('language', 'und') for s in v['streams'] if s['codec_type'] == 'audio'}}
    except (OSError, ValueError, KeyError, StopIteration, subprocess.TimeoutExpired):
        return None


def wrong_with(facts, want, runtime):
    """Why a downloaded file is not good enough, or None"""
    if not facts:
        return 'it cannot be read'
    if facts['width'] > 2000:
        return 'it is 4K too'
    if want and not facts['audio'] & set(next((v for v in ch.CODES.values() if want in v.split()), want).split()):
        return f'its sound is {", ".join(sorted(facts["audio"])) or "unknown"}'
    if runtime > 40 and not .75 < facts['minutes'] / runtime < 1.6:
        return f'it takes {facts["minutes"]:.0f} minutes, and the film {runtime}'
    return None


def radarr_film(number, dry):
    """The film in Radarr. Films that came straight from a debrid library are added first, with the file they have."""
    found = next((m for m in arr('radarr', '/movie') if m['tmdbId'] == number), None)
    if found or dry:
        return found or arr('radarr', f'/movie/lookup/tmdb?tmdbId={number}')
    new = arr('radarr', f'/movie/lookup/tmdb?tmdbId={number}')
    folder = f'{MOVIES}/{next((d for d in os.listdir(MOVIES) if d.casefold() == "%s (%s)" % (new["title"].casefold().replace(":", ""), new["year"])), "")}'
    if folder == MOVIES + '/':
        ids = {tmdb(p): p for p in ch.library_films()}
        p = ids.get(number)
        folder = f'{MOVIES}/{p["title"]} ({p["year"]})' if p and os.path.isdir(f'{MOVIES}/{p["title"]} ({p["year"]})') else ch.stop('Its folder was not found, so nothing was changed.')
    used = collections.Counter(m['qualityProfileId'] for m in arr('radarr', '/movie'))
    print('Radarr does not know this film yet; adding it with the file it has')
    m = arr('radarr', '/movie', 'POST', {**new, 'qualityProfileId': used.most_common(1)[0][0] if used else arr('radarr', '/qualityprofile')[0]['id'], 'path': folder, 'monitored': False,
                                         'minimumAvailability': 'released', 'addOptions': {'searchForMovie': False}})
    for _ in range(30):
        time.sleep(2)
        m = arr('radarr', f'/movie/{m["id"]}')
        if m.get('hasFile'):
            return m
    ch.stop('Radarr did not find the file this film has, so it cannot replace it. Nothing else was changed.')


class NoAnswer(SystemExit):
    """A service did not answer, so this says nothing about the film"""


def replace(number, want, dry):
    m = radarr_film(number, dry)
    print(f'{m["title"]} ({m["year"]}): asking the indexers, this takes up to 2 minutes')
    if not m.get('id'):
        return print('It would be added to Radarr first, and then searched. Nothing was changed.')
    try:
        releases = arr('radarr', f'/release?movieId={m["id"]}', wait=180)
    except (OSError, ValueError) as e:
        raise NoAnswer(f'The search failed: {e}')
    good = list({r['title'].casefold(): r for r in sorted((r for r in releases if usable(r, want)), key=lambda r: rank(r, want))}.values())[::-1]  # the best of equal names
    print(f'{len(releases)} found, {len(good)} could be right')
    if not good:
        ch.stop('No suitable file now. New ones appear with time, so try again in some days. Nothing was changed.')
    if dry:
        return print('\n'.join(f'  {r["title"]}, {r["size"] / 1e9:.1f} GB, {r.get("seeders") or 0} seeders' for r in good[:5]) + '\nNothing was changed.')
    before = (arr('radarr', f'/movie/{m["id"]}').get('movieFile') or {}).get('id')
    for r in good[:3]:
        print(f'Getting {r["title"]}, {r["size"] / 1e9:.1f} GB')
        try:
            arr('radarr', '/release', 'POST', {'guid': r['guid'], 'indexerId': r['indexerId']}, wait=120)
        except (OSError, ValueError) as e:
            print(f'  Could not be added: {e}')
            continue
        if finish(m, before, want):
            return
    ch.stop('None of them was right. The file you had is still there.')


def finish(m, before, want):
    """Wait for the download, look at it, and put it in the place of the old file."""
    try:
        return wait_for(m, before, want)
    except KeyboardInterrupt:  # Stop was pressed: Radarr would take the file later, without anybody looking at it
        for q in arr('radarr', '/queue?pageSize=1000')['records']:
            if q.get('movieId') == m['id']:
                arr('radarr', f'/queue/{q["id"]}?removeFromClient=true&blocklist=false&skipRedownload=true', 'DELETE')
                print('  The download was taken out again')
        raise


def wait_for(m, before, want):
    end, entry = time.time() + WAIT, None
    while time.time() < end:
        time.sleep(4)
        now = arr('radarr', f'/movie/{m["id"]}').get('movieFile') or {}
        if now.get('id') not in (None, before):  # Radarr took it by itself
            facts = look_at(f'{m["path"]}/{now["relativePath"]}')
            wrong = wrong_with(facts, want, m.get('runtime') or 0)
            print(f'  Radarr put it in place, but {wrong}. Look at it in Radarr.' if wrong else 'Done. The channels take it at their next build.')
            return True
        entry = next((q for q in arr('radarr', f'/queue?pageSize=1000')['records'] if q.get('movieId') == m['id']), entry)
        if not entry or entry.get('status') != 'completed' or not entry.get('downloadId'):
            continue
        files = [f for f in arr('radarr', '/manualimport?' + urllib.parse.urlencode({'downloadId': entry['downloadId'], 'filterExistingFiles': 'false'}), wait=120) if f.get('size', 0) > 2e8]
        if not files:
            continue
        f = max(files, key=lambda f: f['size'])
        wrong = wrong_with(look_at(f['path']), want, m.get('runtime') or 0)
        if wrong:
            print(f'  Not this one: {wrong}')
            arr('radarr', f'/queue/{entry["id"]}?removeFromClient=true&blocklist=true&skipRedownload=true', 'DELETE')
            return False
        arr('radarr', '/command', 'POST', {'name': 'ManualImport', 'importMode': 'auto', 'files': [{'path': f['path'], 'folderName': f.get('folderName'), 'movieId': m['id'], 'quality': f['quality'],
                                           'languages': f['languages'], 'releaseGroup': f.get('releaseGroup'), 'downloadId': entry['downloadId'], 'indexerFlags': f.get('indexerFlags', 0)}]})
        for _ in range(30):
            time.sleep(2)
            if (arr('radarr', f'/movie/{m["id"]}').get('movieFile') or {}).get('id') not in (None, before):
                print('Done. The channels take it at their next build.')
                return True
        ch.stop('The file is right, but Radarr did not put it in place. It waits in Downloads.')
    if entry:
        arr('radarr', f'/queue/{entry["id"]}?removeFromClient=true&blocklist=true&skipRedownload=true', 'DELETE')
    print(f'  Not ready after {WAIT // 60} minutes; taking it out again')
    return False


def fix(name, dry=False):
    kind, _, key = name.partition(':')
    if kind == 'hdr' and key.isdigit():
        return replace(int(key), None, dry)
    if kind == 'file' and key.isdigit():
        return replace(int(key), None, dry)
    if kind == 'dub' and re.fullmatch(r'\d+:[a-z]{3}', key):
        return replace(int(key.split(':')[0]), key.split(':')[1], dry)
    if kind == 'queue' and re.fullmatch(r'(radarr|sonarr):\d+', key):
        app, number = key.split(':')
        if not dry:
            arr(app, f'/queue/{number}?removeFromClient=true&blocklist=true&skipRedownload=false', 'DELETE')
        return print('It would be removed.' if dry else 'Removed. Another one is being searched.')
    if kind == 'torbox' and key.isdigit():
        one = next((t for t in torbox('/torrents/mylist?bypass_cache=true')['data'] if t['id'] == int(key)), None) or ch.stop('It is not in TorBox any more.')
        if one.get('download_present'):  # it finished since the page was drawn
            ch.stop('It has finished in the meantime, so it stays.')
        if not dry:
            torbox('/torrents/controltorrent', 'POST', {'torrent_id': int(key), 'operation': 'delete'})
        return print(f'{one["name"]}: ' + ('would be removed.' if dry else 'removed from TorBox.'))
    ch.stop(f'There is nothing to repair for {name}')


def fix_all(kind, dry=False, now=None):
    """Repair everything of one kind, one after the other: the indexers and the debrid service do not like many questions at once."""
    now = now or dt.datetime.now()
    found = listing()
    print('\n'.join(found['notes']), end='\n' if found['notes'] else '')
    old = lambda day: (now - dt.datetime.fromisoformat(day)).total_seconds() >= REST * 86400
    tried, every = saved().get('tried', {}), [x for x in found['items'] if x['kind'] == kind and x['fix']]
    todo = [x for x in every if x['id'] not in tried or old(tried[x['id']])]
    print(f'{len(todo)} to do' + (f'; {len(every) - len(todo)} were not found in the last {REST} days and wait' if len(todo) < len(every) else ''))
    good, bad, silent = [], [], 0
    try:
        for n, x in enumerate(todo, 1):
            print(f'\n[{n} of {len(todo)}] {x["title"]}')
            try:
                fix(x['id'], dry)
                good.append(x['title'])
                silent = 0
            except (NoAnswer, OSError, ValueError, KeyError) as e:  # a service, not the film: it may be tried again at once
                print(f'  It did not work: {e}')
                bad.append(x['title'])
                silent += 1
                if silent == 3:
                    print('\nThree in a row did not work, so this stops here. Is Radarr running?')
                    break
            except SystemExit as e:
                print(f'  {e}')
                bad.append(x['title'])
                silent = 0
                if not dry:
                    keep(lambda s: s.update(tried={**{k: d for k, d in s.get('tried', {}).items() if not old(d)}, x['id']: now.isoformat(timespec='seconds')}))
    except KeyboardInterrupt:
        print('\nStopped. Press the button again to go on with the rest.')
    print(f'\n{len(good)} ' + ('could be repaired' if dry else 'repaired') + (f', {len(bad)} not: ' + ', '.join(bad) if bad else ''))
    if good and not dry:
        print('The channels take the new files by themselves when the timer "Put replaced files on the channels" is on.')


def keep(change):
    old = saved()
    change(old)
    part = f'{SAVED}.{os.getpid()}.part'
    with open(part, 'w') as f:
        json.dump(old, f, indent=1)
    os.replace(part, SAVED)


def hide(name):
    keep(lambda s: s.update(hidden=[] if name is None else sorted({*s.get('hidden', []), name})))
    print('They are back.' if name is None else 'Hidden.')


def main(args):
    if args == ['list']:
        return print(json.dumps(listing()))
    if args == ['show']:
        found = listing()
        for x in found['items']:
            print(f'{x["id"]}  {x["title"]}: {x["detail"]}' + (f' [{x["fix"]}]' if x['fix'] else ''))
        return print('\n'.join(found['notes'] + [f'{len(found["items"])} things, {found["hidden"]} hidden']))
    if args and args[0] == 'fix' and len(args) in (2, 3) and args[2:] in ([], ['try']):
        return fix(args[1], bool(args[2:]))
    if args and args[0] == 'fix-all' and len(args) in (2, 3) and args[1] in ALL and args[2:] in ([], ['try']):
        return fix_all(args[1], bool(args[2:]))
    if args and args[0] == 'hide':  # the app sends the id through the input
        name = args[1] if len(args) == 2 else json.load(sys.stdin).get('id')
        return hide(name) if isinstance(name, str) and name else ch.stop('Which one?')
    if args == ['show-all']:
        return hide(None)
    ch.stop('Usage:\n' + __doc__.split('\n\n')[1])


def stopped(*_):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)  # once is enough: the cleaning up must finish
    raise KeyboardInterrupt


if __name__ == '__main__':
    sys.stdout.reconfigure(line_buffering=True)
    signal.signal(signal.SIGTERM, stopped)
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        sys.exit('Stopped.')
