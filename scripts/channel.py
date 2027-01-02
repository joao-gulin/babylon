#!/usr/bin/env python3
"""Build TV channels in Tunarr from settings files: channels/NAME.json. See docs/channels.md.

  channel.py list                  the channels you have described, and whether they are in Tunarr
  channel.py library [--json]      shows, film genres and encoding profiles to choose from
  channel.py new NAME [shows|movies] [NUMBER]   write a first settings file and make the clip folders
  channel.py preview NAME          what would be on the channel; changes nothing
  channel.py cards NAME            draw "back soon" and "we're back" cards, when you have none of your own
  channel.py build NAME            create the channel, or rebuild it with a new schedule
  channel.py continue NAME         keep the coming three days and plan the rest again, with new films; for film channels
  channel.py clips NAME            give new clips to Tunarr; every programme keeps its time
  channel.py tonight NAME|all      redraw the "tonight" card from the guide
  channel.py look NAME             name, number, logo, sound and encoding only; the schedule stays
  channel.py adopt NUMBER          write a settings file for a channel that is in Tunarr already; changes nothing there
  channel.py check [NAME] [--json]   repeats, wrong start times and other faults in what is on now, on one or all channels; changes nothing
  channel.py spread NAME           apply "repeat_after_hours" to the schedule that is on, for a channel with shows; start times stay
  channel.py repair [try]          files that were replaced: put the new ones in the schedules of all channels; start times stay. try changes nothing
  channel.py restore NAME          put an adopted channel back as it was before its first rebuild
  channel.py try                   what other settings of a film channel would do: {id, settings} on its input, JSON back
  channel.py scan                  let Tunarr read new shows and films from the library
  channel.py remove NAME           take the channel out of Tunarr; your files stay

Needs only Python and, for the cards, ffmpeg. TUNARR_URL chooses another Tunarr (default http://localhost:8000)."""
import contextlib, datetime as dt, io, json, os, random, re, shutil, socket, subprocess, sys, tempfile, time, unicodedata, uuid
import urllib.error, urllib.request, xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import checkup, programme, repeats, seasons
from h264 import h264

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
CHANNELS = os.environ.get('CHANNELS_DIR', ROOT + '/channels')
TUNARR = os.environ.get('TUNARR_URL', 'http://localhost:8000').rstrip('/')
API = TUNARR + '/api'
BACKUPS = os.environ.get('CHANNEL_BACKUPS', ROOT + '/backups/channels')
MINUTE = 60000
DAY = 24 * 60 * MINUTE
PLAN_DAYS = 30
KEEP_DAYS = 3  # Tunarr's guide shows two days, and players keep their copy for a while
# ads, promos and bumps fill the breaks. The others have a fixed place in every break:
# break-out, tonight, (ads, promos, bumps), break-in
FILL = ('ads', 'promos', 'bumps')
FIXED = ('break-out', 'tonight', 'break-in')

DEFAULTS = {
    'kind': 'shows',
    'order': 'shuffle',
    'start_every_minutes': 30,
    'breaks': {'per_program': 2, 'minutes': 2.5, 'only_over_minutes': 15},
    'clips': {},
    'mix': {'ads': 60, 'promos': 20, 'bumps': 20},
    'break_title': 'Break',
    'cards': {},
}
CARDS = {
    'background': '', 'music': '', 'font': '', 'colors': ['#12305c', '#0b1220'], 'text_color': '#ffffff',
    'break_out': 'Back in a moment', 'break_in': "We're back", 'tonight': 'Tonight',
    'tonight_from': 19, 'tonight_hours': 8, 'tonight_items': 4, 'time_format': '%H:%M',
}


def stop(message):
    raise SystemExit(message)


# ---- settings files

def names():
    return sorted(f[:-5] for f in os.listdir(CHANNELS) if f.endswith('.json')) if os.path.isdir(CHANNELS) else []


def load(name):
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]*', name):
        stop(f'"{name}": use small letters, digits and dashes, for example saturday-cartoons')
    path = f'{CHANNELS}/{name}.json'
    if not os.path.exists(path):
        stop(f'{path} does not exist. You have: {", ".join(names()) or "none yet"}')
    try:
        user = json.load(open(path))
    except ValueError as e:
        stop(f'{path}: {e}')
    c = complete(name, user)
    problems = check(c)
    if problems:
        stop(f'{path}:\n' + '\n'.join('  ' + p for p in problems))
    return c


def complete(name, user):
    """The settings with the usual values for everything they leave out"""
    c = {**DEFAULTS, **user, 'slug': name}
    for key in ('breaks', 'mix'):
        c[key] = {**DEFAULTS[key], **user.get(key, {})}
    c['cards'] = {**CARDS, **user.get('cards', {})}
    return c


def check(c):
    bad = []
    number = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
    if not isinstance(c.get('name'), str) or not c['name'].strip():
        bad.append('"name" is missing')
    if not isinstance(c.get('number'), int) or c['number'] < 1:
        bad.append('"number" must be a whole number, 1 or higher')
    if c['kind'] not in ('shows', 'movies'):
        bad.append('"kind" must be "shows" or "movies"')
    if c['order'] not in ('shuffle', 'next'):
        bad.append('"order" must be "shuffle" or "next"')
    if not number(c['start_every_minutes']) or not 1 <= c['start_every_minutes'] <= 240:
        bad.append('"start_every_minutes" must be from 1 to 240')
    b = c['breaks']
    if not all(number(b[k]) for k in DEFAULTS['breaks']) or not 0 <= b['per_program'] <= 10 or b['minutes'] < 0:
        bad.append('"breaks" needs numbers: per_program (0 to 10), minutes, only_over_minutes')
    if b.get('fill', 'ads') not in FILL:
        bad.append('"breaks": fill must be ads, promos or bumps')
    if c['kind'] == 'shows' and not any(g.get('shows') for g in c.get('groups', [])):
        bad.append('"groups" needs at least one group with shows')
    if any(not number(g.get('share', 1)) or g.get('share', 1) <= 0 for g in c.get('groups', [])):
        bad.append('every "share" must be above 0')
    unknown = [k for k in c['clips'] if k not in FILL + FIXED]
    if unknown:
        bad.append(f'"clips" has unknown kinds: {", ".join(unknown)}. Use {", ".join(FILL + FIXED)}')
    if not number(c.get('repeat_after_hours', 0)) or not 0 <= c.get('repeat_after_hours', 0) <= 336:
        bad.append('"repeat_after_hours" must be from 0 to 336')
    for key in ('audio', 'subtitles', 'no_subtitles_for'):
        if not isinstance(c.get(key, []), list) or not all(isinstance(l, str) and re.fullmatch('[a-z]{3}', l) for l in c.get(key, [])):
            bad.append(f'"{key}" needs languages of three letters, like ["eng", "por"]')
    bad += check_rules(c['movies'].get('rules', []) if isinstance(c.get('movies'), dict) else [])
    if not isinstance(c.get('holidays', False), bool):
        bad.append('"holidays" must be true or false')
    if c.get('holidays') and (c['kind'] != 'movies' or c['order'] != 'shuffle'):
        bad.append('"holidays" is for film channels with "order": "shuffle"')
    if c.get('programme'):
        bad += programme.check(c['programme'], lambda words: check_rules([{**words, 'order': 0}]))
        if c['kind'] != 'movies':
            bad.append('"programme" is for film channels')
        if c['order'] != 'shuffle':
            bad.append('"programme" needs "order": "shuffle"')
    if any(not number(v) or v < 0 for v in c['mix'].values()):
        bad.append('"mix" needs numbers, 0 or higher')
    return bad


def check_rules(rules):
    lists = ('genres', 'all_genres', 'without_genres', 'languages', 'without_languages', 'audio', 'keywords')
    whole = lambda x: isinstance(x, int) and not isinstance(x, bool)
    if not isinstance(rules, list) or not all(isinstance(r, dict) for r in rules):
        return ['"rules" must be a list of rules']
    bad = []
    for r in rules:
        unknown = [k for k in r if k not in lists + ('order', 'years', 'votes', 'new_releases')]
        if unknown:
            bad.append(f'a rule has unknown words: {", ".join(unknown)}')
        if not whole(r.get('order')):
            bad.append('every rule needs "order", a whole number')
        if any(not isinstance(r[k], list) or not all(isinstance(x, str) for x in r[k]) for k in lists if k in r):
            bad.append(f'in a rule, {", ".join(lists)} are lists of words')
        if 'years' in r and not (isinstance(r['years'], list) and len(r['years']) == 2 and all(whole(y) for y in r['years'])):
            bad.append('"years" in a rule needs two years')
        if any(not whole(r[k]) or r[k] < 0 for k in ('votes', 'new_releases') if k in r):
            bad.append('"votes" and "new_releases" in a rule must be whole numbers')
    return bad


def folders(c, kind):
    """Folders with this kind of clip: from "clips", or the channel's own folder."""
    given = c['clips'].get(kind)
    if given is None:
        return [own_folder(c, kind)]
    return [os.path.expanduser(p).rstrip('/') for p in ([given] if isinstance(given, str) else given)]


def own_folder(c, kind):
    return f'/srv/media/channels/{c["slug"]}/{kind}'


def clip_files(folder):
    return sorted(f for f in os.listdir(folder) if f.endswith('.mp4')) if os.path.isdir(folder) else []


# ---- Tunarr

def api(method, path, body=None, raw=None, headers=None):
    data = raw if raw is not None else None if body is None else json.dumps(body).encode()
    headers = headers or ({'Content-Type': 'application/json'} if body is not None else {})
    try:
        answer = urllib.request.urlopen(urllib.request.Request(API + path, method=method, data=data, headers=headers), timeout=90).read()
    except urllib.error.HTTPError as e:
        stop(f'Tunarr refused {method} {path}: {e.code} {e.read()[:600].decode(errors="replace")}')
    except OSError as e:
        stop(f'Tunarr does not answer at {TUNARR}: {e}')
    return json.loads(answer) if answer else None


def search(source, **filters):
    """Every playable item of a media source. Pages can overlap during a scan, so doubles are dropped."""
    found, page = {}, 0
    while True:
        r = api('POST', '/programs/search', {'query': {'query': ''}, 'limit': 100, 'page': page, 'mediaSourceId': source, **filters})['results']
        found.update({p['uuid']: p for p in r})
        if len(r) < 100:
            return list(found.values())
        page += 1


def playable(items):
    return [p for p in items if p.get('state', 'ok') == 'ok' and p.get('duration')]


def sources():
    return api('GET', '/media-sources')


def jellyfin():
    s = next((s for s in sources() if s['type'] in ('jellyfin', 'emby', 'plex')), None)
    return s or stop('Tunarr has no Jellyfin source yet. Run the setup first.')


def content(programs):
    return [{'type': 'content', 'id': p['uuid'], 'duration': p['duration'], 'program': p} for p in programs]


def save_list(kind, name, programs):
    """Create or update a filler list or custom show; returns its id."""
    old = next((x['id'] for x in api('GET', '/' + kind) if x['name'] == name), None)
    items = content(programs)
    if kind == 'custom-shows':
        body = {'name': name, 'programs': [{k: x[k] for k in ('type', 'id', 'duration')} for x in items],
                'syncMediaSourceId': None, 'syncMediaSourceType': None, 'syncExternalPlaylistId': None}  # Tunarr insists on these
        if old:
            body['enableSync'] = False
    else:
        body = {'name': name, 'programs': items}
    if old:
        api('PUT', f'/{kind}/{old}', body)
        return old
    return api('POST', '/' + kind, body)['id']


def upload(path):
    path = os.path.join(ROOT, os.path.expanduser(path))
    if not os.path.isfile(path):
        stop(f'Picture not found: {path}')
    kind = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp'}.get(os.path.splitext(path)[1].lower())
    if not kind:
        stop(f'{path}: use a png, jpg or webp picture')
    mark, name = uuid.uuid4().hex, uuid.uuid4().hex + os.path.splitext(path)[1].lower()
    body = (f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: {kind}\r\n\r\n').encode()
    body += open(path, 'rb').read() + f'\r\n--{mark}--\r\n'.encode()
    return api('POST', '/upload/image', raw=body, headers={'Content-Type': 'multipart/form-data; boundary=' + mark})['fileUrl']


def lan_address():
    """This computer's address, so TVs can load the channel icon."""
    if os.environ.get('TV_LAN_IP'):
        return os.environ['TV_LAN_IP']
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(('192.0.2.1', 9))  # sends nothing; it only picks the network card
        return s.getsockname()[0]


# ---- clips

def source_name(c):
    return 'Channel ' + c['name']


def find_clips(c):
    """kind -> clips in Tunarr. Adds folders Tunarr does not know, and waits until it has read every file."""
    wanted = {k: [f for f in folders(c, k) if clip_files(f)] for k in FILL + FIXED}
    known = lambda: {l['name'].rstrip('/'): (s['id'], l['id']) for s in sources() if s['type'] == 'local' for l in s['libraries']}
    have = known()
    missing = sorted({f for fs in wanted.values() for f in fs if f not in have})
    if missing:
        name, taken = source_name(c), {s['name'] for s in sources()}
        while name in taken:
            name += ' +'
        api('POST', '/media-sources', {'type': 'local', 'name': name, 'mediaType': 'other_videos', 'paths': missing, 'pathReplacements': []})
        time.sleep(3)
        have = known()
    result = {}
    for kind, fs in wanted.items():
        result[kind] = [p for f in fs for p in read_folder(f, *have[f])]
        if result[kind]:
            print(f'  {kind}: {len(result[kind])} clips')
    return result


def read_folder(folder, source, library):
    # Tunarr can say it is idle while a scan still runs, so watch the clip count instead,
    # and ask again only after 45 quiet seconds.
    want, last, scans, quiet = len(clip_files(folder)), -1, 0, 0
    while True:
        clips = playable(search(source, libraryId=library))
        if len(clips) == want:
            return clips
        if len(clips) != last:
            last, quiet = len(clips), quiet and time.time()
        if time.time() - quiet > 45:
            if scans == 3:
                stop(f'Tunarr sees {last} of the {want} clips in {folder}. Try again later; a broken file can also cause this.')
            api('POST', f'/media-sources/{source}/libraries/{library}/scan?forceScan=false')
            scans, quiet = scans + 1, time.time()
        time.sleep(2)


def fill_lists(c, clips):
    return {k: save_list('filler-lists', f'{c["name"]}: {k}', v) for k, v in clips.items() if v}


def fill_mix(c, lists):
    return [{'id': lists[k], 'weight': c['mix'][k], 'cooldownSeconds': 0} for k in FILL if k in lists and c['mix'][k] > 0]


# ---- programmes

def pick_shows(c):
    """[(group, share, [(show, episodes)])]; shows without episodes are named and skipped."""
    source = jellyfin()['id']
    shows = {p['title'].casefold(): p for p in search(source) if p['type'] == 'show'}
    out = []
    for g in c['groups']:
        found = []
        for title in g.get('shows', []):
            show = shows.get(title.casefold())
            episodes = playable([e['program'] for e in api('GET', f'/programs/{show["uuid"]}/descendants') if e['type'] == 'content']) if show else []
            if episodes:
                found.append((show, episodes))
            else:
                print(f'  SKIPPED {title}: ' + ('no episodes yet' if show else 'not in the library'))
        out.append((g.get('name', 'Shows'), g.get('share', 1), found))
    return out


# ---- which channel gets a film

# Radarr writes languages as words, files as codes. A language that is not here counts as unknown
CODES = {'English': 'eng', 'Portuguese': 'por', 'Portuguese (Brazil)': 'por', 'Spanish': 'spa', 'French': 'fre fra', 'German': 'ger deu', 'Italian': 'ita', 'Japanese': 'jpn',
         'Korean': 'kor', 'Chinese': 'chi zho', 'Russian': 'rus', 'Hungarian': 'hun', 'Thai': 'tha', 'Hindi': 'hin', 'Polish': 'pol', 'Dutch': 'dut nld', 'Swedish': 'swe',
         'Danish': 'dan', 'Norwegian': 'nor', 'Finnish': 'fin', 'Turkish': 'tur', 'Greek': 'gre ell', 'Czech': 'cze ces', 'Ukrainian': 'ukr', 'Arabic': 'ara', 'Hebrew': 'heb'}


def radarr_films(needed):
    """TMDB id -> (original language, votes, keywords). Without Radarr it is empty, unless a rule needs it."""
    try:
        key = re.search(r'<ApiKey>(\w+)', open(f'{ROOT}/config/radarr/config.xml').read())[1]
        request = urllib.request.Request(os.environ.get('RADARR_URL', 'http://localhost:7878').rstrip('/') + '/api/v3/movie', headers={'X-Api-Key': key})
        films = json.loads(urllib.request.urlopen(request, timeout=60).read())
    except (OSError, ValueError, TypeError) as e:
        if not needed:
            return {}
        stop(f'The rules need Radarr for languages, votes and keywords, and it does not answer: {e}')  # guessing would move films to other channels
    return {x['tmdbId']: ((x.get('originalLanguage') or {}).get('name'), ((x.get('ratings') or {}).get('tmdb') or {}).get('votes') or 0, x.get('keywords') or []) for x in films}


def read_files(films):
    """Film id -> {audio, hdr4k}. Jellyfin knows this already; opening every file would pull gigabytes through the internet line."""
    if not films:
        return {}
    try:
        key = json.load(open(f'{ROOT}/config/logins.json'))['jellyfin_api_key']
        request = urllib.request.Request(os.environ.get('JELLYFIN_URL', 'http://localhost:8096').rstrip('/') + '/Items?Recursive=true&IncludeItemTypes=Movie&Fields=MediaStreams',
                                         headers={'Authorization': f'MediaBrowser Token="{key}"'})
        items = json.loads(urllib.request.urlopen(request, timeout=60).read())['Items']
    except (OSError, ValueError, KeyError) as e:
        stop(f'Jellyfin does not say what the films sound and look like: {e}. Nothing changed.')  # guessing would move films to other channels
    return stream_facts(films, items)


def stream_facts(films, items):
    plain = lambda x: (x or '').replace('-', '').lower()
    known, out = {plain(i['Id']): i.get('MediaStreams') or [] for i in items}, {}
    for p in films:
        streams = known.get(plain(p.get('externalId')), [])
        video = [s for s in streams if s.get('Type') == 'Video']
        if video:
            out[p['uuid']] = {'audio': sorted({s.get('Language') or 'und' for s in streams if s.get('Type') == 'Audio'} - {'und'}),
                              'hdr4k': any((s.get('Width') or 0) > 2000 and s.get('VideoRange') == 'HDR' for s in video)}
    return out


def film_facts(films, channels):
    needed = any(k in r for c in channels.values() for r in (c.get('movies') or {}).get('rules', []) + c.get('programme', []) for k in ('languages', 'without_languages', 'votes', 'keywords'))
    known, files, out = radarr_films(needed), read_files(films), {}
    for p in films:
        tmdb = next((int(i['id']) for i in p.get('identifiers') or [] if i.get('type') == 'tmdb' and str(i.get('id')).isdigit()), None)
        language, votes, keywords = known.get(tmdb, (None, 0, []))
        # Jellyfin has keywords too, but mixes in weaker ones, so they are only for films that Radarr does not know
        keywords = keywords or [t for t in p.get('tags') or [] if isinstance(t, str)]
        out[p['uuid']] = {'audio': [], 'hdr4k': False, **files.get(p['uuid'], {}), 'language': language, 'votes': votes, 'keywords': keywords, 'read': p['uuid'] in files}
    return out


def fits_rule(rule, p, fact, new_from):
    own, year = {g['name'].casefold() for g in p.get('genres') or []}, p.get('year') or 0
    low = lambda key: {x.casefold() for x in rule.get(key, [])}
    language = (fact['language'] or '').casefold()
    first, last = rule.get('years', [0, 9999])
    return ((not low('genres') or bool(low('genres') & own)) and low('all_genres') <= own and not low('without_genres') & own and first <= year <= last
            and (not low('languages') or language in low('languages')) and (not low('without_languages') or bool(language) and language not in low('without_languages'))
            and (not low('audio') or bool(low('audio') & set(fact['audio']))) and fact['votes'] >= rule.get('votes', 0)
            and (not low('keywords') or bool(low('keywords') & {k.casefold() for k in fact.get('keywords', [])}))
            and ('new_releases' not in rule or year >= new_from(rule['new_releases'])))


def place(films, channels, facts, year):
    """({film id: channel}, [(film, why it is on none)]). Every film gets one channel: the one that lists it, or else the first rule that fits."""
    names_of = lambda p: {p['title'].casefold(), f'{p["title"]} ({p.get("year")})'.casefold()}
    listed = lambda c, key: {str(x).casefold() for x in c['movies'].get(key, [])}
    order = sorted(channels, key=lambda n: (channels[n]['number'], n))
    include, exclude = {n: listed(channels[n], 'include') for n in order}, {n: listed(channels[n], 'exclude') for n in order}
    rules = sorted(((r['order'], i, n, r) for i, n in enumerate(order) for r in channels[n]['movies']['rules']), key=lambda x: x[:2])
    spoken = {c['audio'][0] for c in channels.values() if c.get('audio')}
    usable, out, left = [], {}, []
    for p in films:
        fact = facts[p['uuid']]
        original = set(CODES.get(fact['language'], '').split())
        if fact['audio'] and original and spoken and not set(fact['audio']) & (original | spoken):
            left.append((p, 'only has a foreign dub'))
        elif fact['hdr4k'] and all(c['movies'].get('without_4k_hdr') for c in channels.values()):
            left.append((p, '4K HDR'))
        else:
            usable.append(p)
    # Last year's films stay new until there are enough of this year
    fresh = sum((p.get('year') or 0) >= year for p in usable)
    new_from = lambda enough: year if fresh >= enough else year - 1
    for p in usable:
        fact, mine = facts[p['uuid']], names_of(p)
        may = lambda n: not mine & exclude[n] and not (fact['hdr4k'] and channels[n]['movies'].get('without_4k_hdr'))
        n = next((n for n in order if mine & include[n] and may(n)), None) or next((n for _, _, n, r in rules if may(n) and fits_rule(r, p, fact, new_from)), None)
        if n:
            out[p['uuid']] = n
        else:
            left.append((p, 'fits no rule'))
    return out, left


def film_channels():
    return {n: x for n, x in ((n, load(n)) for n in names()) if x['kind'] == 'movies'}


def holiday_films():
    """(films, facts, holiday -> its films), for the whole library"""
    films = library_films()
    facts = film_facts(films, {**rule_channels(), '': {'programme': [{'keywords': []}]}})
    return films, facts, seasons.belong(films, facts, lambda r, p, f: fits_rule(r, p, f, None), seasons.saved())


def rule_channels():
    """The film channels that share the films by rules"""
    return {n: x for n, x in ((n, load(n)) for n in names()) if x['kind'] == 'movies' and x.get('movies', {}).get('rules')}


def library_films():
    return [p for p in playable(search(jellyfin()['id'])) if p['type'] == 'movie']


def try_settings(slug, user):
    """What changed settings of a film channel would do: for the form in the app. Nothing is saved."""
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]*', slug or '') or not isinstance(user, dict):
        stop('Which channel?')
    if slug not in names():  # a new channel gets its number later
        user = {'name': slug, 'number': 1, **user}
    c = complete(slug, user)
    problems = check(c)
    if problems:
        return {'problems': problems}
    if c['kind'] != 'movies':
        with contextlib.redirect_stdout(io.StringIO()) as said:
            preview(c)
        return {'problems': [], 'preview': said.getvalue()}
    channels, films = rule_channels(), library_films()
    after = {**{n: x for n, x in channels.items() if n != slug}, **({slug: c} if c.get('movies', {}).get('rules') else {})}
    everyone = {**channels, slug: {**c, 'movies': {'rules': [], **c.get('movies', {})}}}
    facts, year, name = film_facts(films, everyone), dt.date.today().year, lambda p: f'{p["title"]} ({p.get("year")})'
    called = {n: x['name'] for n, x in everyone.items()}
    where, _ = place(films, channels, facts, year) if channels else ({}, [])
    if slug in after:
        now, left = place(films, after, facts, year)
        mine = [p for p in films if now.get(p['uuid']) == slug]
    else:
        now, left = {}, []
        mine = pick_movies(c)
    with contextlib.redirect_stdout(io.StringIO()):  # what it would say belongs to a build
        items, fits = whole_programme(c, mine)
    by_id, moved = {p['uuid']: name(p) for p in films}, slug in after
    return {'problems': [], 'films': sorted(name(p) for p in mine),
            'came': [{'title': name(p), 'from': called.get(where.get(p['uuid']))} for p in mine if where.get(p['uuid']) != slug] if moved else [],
            'left': [{'title': name(p), 'to': called.get(now.get(p['uuid']))} for p in films if where.get(p['uuid']) == slug and now.get(p['uuid']) != slug] if moved else [],
            'nowhere': [{'title': name(p), 'why': why} for p, why in left],
            'programme': [{'name': x['name'], 'films': [by_id[f] for f in fs]} for x, fs in zip(items, fits)]}


def placed_movies(c):
    channels, films = rule_channels(), library_films()
    facts = film_facts(films, channels)
    where, left = place(films, channels, facts, dt.date.today().year)
    unread = sum(not f['read'] for f in facts.values())
    if unread:
        print(f'  Jellyfin has not looked at the files of {unread} films yet, so their audio and 4K HDR are not checked')
    if left:
        print('  On no channel: ' + ', '.join(f'{p["title"]} ({why})' for p, why in left))
    return sorted((p for p in films if where.get(p['uuid']) == c['slug']), key=lambda p: p['title'])


def pick_movies(c):
    rule = c.get('movies', {})
    if rule.get('rules'):
        return placed_movies(c)
    low = lambda key: {str(x).casefold() for x in rule.get(key, [])}
    genres, without, include, exclude = low('genres'), low('without_genres'), low('include'), low('exclude')
    first, last = (rule.get('years') or [0, 9999])
    films = []
    for p in playable(search(jellyfin()['id'])):
        if p['type'] != 'movie':
            continue
        title, own = p['title'].casefold(), {g['name'].casefold() for g in p.get('genres') or []}
        titles = {title, f'{title} ({p.get("year")})'}
        fits = not rule.get('only_listed') and (not genres or genres & own) and not without & own and first <= (p.get('year') or 0) <= last
        if not titles & exclude and (titles & include or fits):
            films.append(p)
    return sorted(films, key=lambda p: p['title'])


def mid_breaks(c, kind):
    b = c['breaks']
    n = b['per_program']
    return {'breakRule': {'type': 'percentage', 'points': [round(100 * (i + 1) / (n + 1)) for i in range(n)]}, 'maxBreaks': n,
            'minProgramDurationMs': int(b['only_over_minutes'] * MINUTE), 'breakDurationMs': int(b['minutes'] * MINUTE),
            'programTypes': [kind], 'strategy': 'lazy'}


def slot_filler(lists, first='ads'):
    """Tunarr makes breaks inside a programme only when the slot has a "mid" list."""
    around = lists.get('bumps')
    inside = next((lists[k] for k in (first, *FILL) if k in lists), None)
    out = [{'types': ['pre', 'post'], 'fillerListId': around, 'fillerOrder': 'uniform'}] if around else []
    return out + ([{'types': ['mid'], 'fillerListId': inside, 'fillerOrder': 'uniform'}] if inside else [])


def schedule(c, lists):
    """(programme ids, slots)"""
    b, every = c['breaks'], c['start_every_minutes']
    filler = slot_filler(lists, b.get('fill', 'ads'))
    middle = b['per_program'] > 0 and b['minutes'] > 0 and any('mid' in f['types'] for f in filler)
    if b['per_program'] > 0 and not middle:
        print('  No ads, promos or bumps yet, so there are no breaks inside programmes.')
    slot = lambda **kw: {'id': str(uuid.uuid4()), 'direction': 'asc', 'order': c['order'], 'filler': filler, **kw}
    if c['kind'] == 'movies':
        films = c['films'] = pick_movies(c)
        if not films:
            stop('No film fits. Look at "movies" in the settings, or scan the library in Tunarr.')
        s = slot(type='custom-show', customShowId=save_list('custom-shows', c['name'] + ': films', films), weight=100, cooldownMs=0,
                 durationSpec={'type': 'dynamic', 'programCount': 1})
        if middle:
            s['midRoll'] = mid_breaks(c, 'movie')
        return [p['uuid'] for p in films], [s]
    ids, slots = [], []
    for group, share, shows in pick_shows(c):
        # Bigger shows air more often, within limits; the group's share decides how often the group does
        sizes = [min(max(len(e), 10), 60) for _, e in shows]
        for (show, episodes), size in zip(shows, sizes):
            average = sum(e['duration'] for e in episodes) / len(episodes) / MINUTE
            count = max(1, min(4, int(every / (average * 1.2))))  # short episodes share a slot
            s = slot(type='show', showId=show['uuid'], weight=max(1, round(share * 4 * size / sum(sizes))), cooldownMs=60 * MINUTE if len(shows) > 2 else 0,
                     durationSpec={'type': 'dynamic', 'programCount': count})
            if middle:
                s['midRoll'] = mid_breaks(c, 'episode')
            slots.append(s)
            ids += [e['uuid'] for e in episodes]
            print(f'  {group}: {show["title"]}, {len(episodes)} episodes of {average:.0f} min, {count} per slot')
    if not slots:
        stop('None of the shows has episodes in Tunarr. Scan the library there, or look at the names.')
    return ids, slots


# ---- time before a film repeats

def airings(lineup, start):
    """[(time, film id)]: when every programme starts."""
    out = []
    for x in lineup:
        if x['type'] in ('content', 'custom') and not x.get('startOffsetMs'):
            out.append((start, x['id']))
        start += x['duration']
    return out


def last_shown(lineup, start, now):
    """Film id -> when it was last on. Tunarr plays the schedule again when it ends."""
    total = sum(x['duration'] for x in lineup)
    if not total or now < start:
        return {}
    turn = int((now - start) // total)
    return {film: at for t in (turn - 1, turn) if t >= 0 for at, film in airings(lineup, start + t * total) if at <= now}


def closest(times, before):
    """The shortest time between two showings of the same film."""
    last, best = dict(before), None
    for at, film in times:
        if film in last:
            best = at - last[film] if best is None else min(best, at - last[film])
        last[film] = at
    return best


def whole_programme(c, films, tell=False):
    """(items, the ids of the films of every item): the holidays first, then the channel's own programme."""
    items, fits = c.get('programme', []), programme_films(c, films)
    if not c.get('holidays') or not films:
        return items, fits
    found, keep = holiday_films()[2], seasons.saved()
    if tell:
        seasons.announce(found, keep)
    parts = seasons.items(found, keep, {p['uuid'] for p in films})
    # A marathon is a plan for one day, so it goes before a holiday
    first = [i for i, x in enumerate(items) if x.get('in_order')]
    order = first + [i for i in range(len(items)) if i not in first]
    own = [(items[i], fits[i]) for i in order]
    every = own[:len(first)] + parts + own[len(first):]
    return [x for x, _ in every], [f for _, f in every]


def programme_films(c, films):
    """For every item of the channel's own programme: the ids of its films."""
    items = c.get('programme', [])
    if not items:
        return []
    facts, year = film_facts(films, {c['slug']: c}), dt.date.today().year
    new_from = lambda enough: year if sum((p.get('year') or 0) >= year for p in films) >= enough else year - 1
    out = []
    for x in items:
        titles = [t.casefold() for t in x.get('titles', [])]
        own = lambda p: (p['title'].casefold(), f'{p["title"]} ({p.get("year")})'.casefold())
        found = [p['uuid'] for t in titles for p in films if t in own(p)]
        missing = [t for t in x.get('titles', []) if not any(t.casefold() in own(p) for p in films)]
        if missing:
            print(f'  {x["name"]}: not on this channel: {", ".join(missing)}')
        words = {k: v for k, v in x.items() if k not in programme.WORDS}
        if words:
            found += [p['uuid'] for p in films if p['uuid'] not in found and fits_rule(words, p, facts[p['uuid']], new_from)]
        out.append(found)
    return out


def plan_films(c, films, list_id, lineup, old, keep, now):
    """(start, lineup): the calendar for the next weeks. lineup: Tunarr's own mix, for the shape of every film with its breaks."""
    grid = int(c['start_every_minutes'] * MINUTE)
    shapes = programme.pieces(lineup, grid)
    lost = [p['title'] for p in films if p['uuid'] not in shapes]
    if lost:
        print('  Tunarr left out: ' + ', '.join(lost))
    if not shapes:
        stop('Tunarr made an empty schedule; nothing changed.')
    before, start, first = {}, now - now % grid, []
    if old:
        lineup, began = old
        before = last_shown(lineup, began, now)
        if keep:
            at, first = programme.kept(lineup, began, now, now + KEEP_DAYS * DAY, set(shapes), grid)
            start = at or start
    items, fits = whole_programme(c, films, tell=True)
    end_kept = start + sum(x['duration'] for p in first for x in p)
    times = airings([x for p in first for x in p], start)
    before.update({film: at for at, film in times})
    length = {f: sum(x['duration'] for x in p) for f, p in shapes.items()}
    gap = int((c.get('repeat_after_hours') or 0) * 60 * MINUTE)
    end, best = max(now + PLAN_DAYS * DAY, end_kept), None
    for _ in range(6):  # there is chance in it, so some tries are better
        new = programme.plan(length, items, fits, end_kept, end, gap or 3 * 60 * MINUTE, before)
        shortest = closest(new, before)
        shortest = float('inf') if shortest is None else shortest
        if best is None or shortest > best[1]:
            best = new, shortest
        if shortest >= gap:
            break
    new, shortest = best
    if first:
        print(f'  Kept until {dt.datetime.fromtimestamp(end_kept / 1000):%a %d %b %H:%M}: {len(first)} films')
    print(f'  Planned until {dt.datetime.fromtimestamp((new[-1][0] + length[new[-1][1]]) / 1000):%a %d %b %H:%M}: {len(new)} showings of {len({f for _, f in new})} films')
    for name, n, hit, total in programme.report(items, fits, new, set(shapes)):
        print(f'  {name}: {n} films, ' + (f'{hit} of the {total} that start in its time' if total else 'not in these weeks'))
    hours = shortest / 60 / MINUTE
    if hours == float('inf'):
        print('  No film repeats')
    elif gap:
        print(f'  A film comes back after {hours:.0f} hours at the earliest' + ('' if shortest >= gap else f'; {c["repeat_after_hours"]} needs more films, or a marathon brought one back'))
    place_in_list = {p['uuid']: i for i, p in enumerate(films)}
    out = [x for p in first for x in p] + [x for _, film in new for x in shapes[film]]
    return start, [{**x, 'customShowId': list_id, 'index': place_in_list[x['id']]} if x['type'] == 'custom' else dict(x) for x in out]


# ---- breaks with a fixed order

def lay_out(lineup, clips, lists):
    """Give every break the same order: break-out, tonight, filler, break-in. Programmes keep their times."""
    shown = lambda x: x is not None and x['type'] in ('content', 'custom')
    def bump(kind, place):
        p = clips[kind][0]
        return [{'type': 'filler', 'id': p['uuid'], 'duration': p['duration'], 'fillerListId': lists[kind], 'fillerType': place}]
    total = lambda items: sum(x['duration'] for x in items)
    out, i, count = [], 0, 0
    while i < len(lineup):
        if shown(lineup[i]):
            out.append(lineup[i])
            i += 1
            continue
        j = i
        while j < len(lineup) and not shown(lineup[j]):
            j += 1
        gap, before, after = total(lineup[i:j]), lineup[i - 1] if i else None, lineup[j] if j < len(lineup) else None
        inside = shown(before) and shown(after) and before['id'] == after['id'] and after.get('startOffsetMs', 0) > 0
        head = [b for k in ('break-out', 'tonight') if before and clips.get(k) for b in bump(k, 'mid' if inside else 'post')]
        tail = bump('break-in', 'mid' if inside else 'pre') if after and clips.get('break-in') else []
        while head + tail and total(head + tail) > gap:  # a very short gap: leave out what does not fit
            (head or tail).pop()
        rest = gap - total(head + tail)
        flex = next((x for x in lineup[i:j] if x['type'] == 'flex'), {'type': 'flex'})
        out += head + ([{**flex, 'duration': rest}] if rest else []) + tail
        i, count = j, count + 1
    if total(out) != total(lineup) or [x for x in out if shown(x)] != [x for x in lineup if shown(x)]:
        stop('The breaks could not be laid out without moving programmes; nothing changed.')  # should never happen
    return out, count


def arrange_breaks(channel, clips, lists):
    if not any(clips.get(k) for k in FIXED):
        return
    lineup, count = lay_out(api('GET', f'/channels/{channel}/programming')['lineup'], clips, lists)
    api('POST', f'/channels/{channel}/programming', {'type': 'manual', 'append': False, 'lineup': lineup})
    print(f'  {count} breaks laid out')


# ---- commands

def find_channel(c):
    every = api('GET', '/channels')
    # An adopted channel is known by its id, so its name and number can change
    mine = next((x for x in every if x['id'] == c.get('tunarr_id')), None)
    ch = next((x for x in every if x['number'] == c['number']), None)
    if mine and (not ch or ch['id'] == mine['id']):
        ch = mine
    elif ch and (mine or ch['name'] != c['name']):
        stop(f'Channel {c["number"]} is already "{ch["name"]}". Choose another number; nothing changed.')
    return api('GET', '/channels/' + ch['id']) if ch else None


def language_profile(c):
    """Audio and subtitle languages, first choice first."""
    if not c.get('audio') and not c.get('subtitles'):
        return None
    name = 'Channel ' + c['name']
    subs = {'type': 'by_language', 'languages': c['subtitles'], 'filterType': 'any', 'allowImageBased': bool(c.get('picture_subtitles')),
            'allowExternal': True, 'preferTextBased': True} if c.get('subtitles') else {'type': 'disable'}
    wanted = c.get('audio') or ['eng']
    sound = {'type': 'by_language', 'languages': wanted}
    rule = {'name': name, 'rules': [{'label': name, 'condition': 'true', 'subtitleAction': subs, 'audioAction': sound}]}
    for l in reversed(c.get('no_subtitles_for') or [] if c.get('subtitles') else []):
        # Tunarr takes the first rule that fits. This one is for a programme that will play in l: it has it, and nothing that the channel likes better
        better = wanted[:wanted.index(l)] if l in wanted else wanted
        test = ' && '.join([f'"{l}" in audio.languages'] + [f'!("{b}" in audio.languages)' for b in better])
        rule['rules'].insert(0, {'label': 'Plays in ' + l, 'condition': test, 'subtitleAction': {'type': 'disable'}, 'audioAction': sound})
    find = lambda: next((p['uuid'] for p in api('GET', '/stream-selection-profiles') if p['name'] == name), None)
    old = find()
    api('PUT' if old else 'POST', '/stream-selection-profiles' + (f'/{old}' if old else ''), rule)
    return old or find()


def encoding(c):
    profiles = api('GET', '/transcode_configs')
    profile = next((p for p in profiles if p['name'] == c.get('encoding')), None)
    if c.get('encoding') and not profile:
        stop(f'No encoding profile "{c["encoding"]}" in Tunarr. There are: {", ".join(p["name"] for p in profiles)}')
    return profile, profiles[0]


def apply_look(c, ch, profile):
    """Everything about a channel except its programmes and clips."""
    ch.update(name=c['name'], number=c['number'], guideFlexTitle=c['break_title'])
    if c.get('subtitles') or c.get('audio') or not c.get('tunarr_id'):  # an adopted channel keeps what the file does not mention
        ch['subtitlesEnabled'] = bool(c.get('subtitles'))
    if profile:
        ch['transcodeConfigId'] = profile['id']
    if c.get('icon') or c.get('logo'):
        url = upload(c.get('icon') or c['logo'])
        ch['icon'] = {'path': re.sub(r'//(localhost|127\.0\.0\.1)', '//' + lan_address(), url), 'width': 0, 'duration': 0, 'position': 'bottom-right'}
    if c.get('logo'):
        ch['watermark'] = {'url': upload(c['logo']), 'enabled': True, 'position': c.get('logo_position', 'bottom-right'), 'width': c.get('logo_width', 10),
                           'verticalMargin': 5, 'horizontalMargin': 4, 'duration': 0, 'fixedSize': False, 'animated': False, 'opacity': c.get('logo_opacity', 60)}
    if c.get('standby'):
        ch['offline'] = {'mode': 'pic', 'picture': upload(c['standby'])}
    languages = language_profile(c)
    if languages:
        ch['streamSelectionProfileId'] = languages


def build(c, keep=False):
    old = find_channel(c)  # first, so a taken number changes nothing
    planned = c['kind'] == 'movies' and c['order'] == 'shuffle'
    if keep and not planned:
        stop('Only film channels with "order": "shuffle" can keep their coming days. Use build.')
    if keep and not old:
        stop(f'{c["name"]} is not in Tunarr yet. Build it first.')
    profile, standard = encoding(c)
    print(c['name'])
    before = (api('GET', f'/channels/{old["id"]}/programming')['lineup'], old['startTime']) if old else None
    if old:
        keep_original(c, old)
    clips = find_clips(c)
    lists = fill_lists(c, clips)
    ids, slots = schedule(c, lists)
    every, now = int(c['start_every_minutes'] * MINUTE), int(time.time() * 1000)
    ch = old or {'id': str(uuid.uuid4()), 'number': c['number'], 'name': c['name'], 'groupTitle': 'Babylon', 'duration': 0, 'startTime': now - now % every,
                 'stealth': False, 'disableFillerOverlay': True, 'guideMinimumDuration': 30000, 'streamMode': 'hls', 'fillerRepeatCooldown': 1800,
                 'transcodeConfigId': standard['id'], 'icon': {'path': '', 'width': 0, 'duration': 0, 'position': 'bottom-right'}, 'offline': {'mode': 'pic'}}
    apply_look(c, ch, profile)
    ch['fillerCollections'] = fill_mix(c, lists)
    if not old:
        ch = api('POST', '/channels', {'type': 'new', 'channel': ch}) or ch
    slots_plan = {'type': 'random', 'flexPreference': 'end' if c['kind'] == 'movies' else 'distribute', 'maxDays': PLAN_DAYS, 'padMs': every, 'padStyle': 'slot', 'slots': slots,
                  'timeZoneOffset': 0, 'randomDistribution': 'weighted' if len(slots) > 1 else 'uniform'}
    if planned:  # Tunarr only works it out; the channel changes once, when everything is ready
        mix = api('POST', f'/channels/{ch["id"]}/schedule-slots', {'schedule': slots_plan})['lineup']
        start, lineup = plan_films(c, c['films'], slots[0]['customShowId'], mix, before, keep, now)
        if any(clips.get(k) for k in FIXED):
            lineup, count = lay_out(lineup, clips, lists)
            print(f'  {count} breaks laid out')
        api('PUT', '/channels/' + ch['id'], {**ch, 'startTime': start})
        api('POST', f'/channels/{ch["id"]}/programming', {'type': 'manual', 'append': False, 'lineup': lineup})
    else:
        if old:
            api('PUT', '/channels/' + ch['id'], ch)
        api('POST', f'/channels/{ch["id"]}/programming', {'type': 'random', 'programs': ids, 'schedule': slots_plan})
        arrange_breaks(ch['id'], clips, lists)
        if c.get('repeat_after_hours') and c['order'] == 'shuffle':
            keep_apart(c, ch, now, before)
    api('POST', '/xmltv/refresh')
    print(f'Channel {c["number"]} {c["name"]} is ready: {TUNARR}/web/channels/{ch["id"]}/watch')


def measured(ch, c=None):
    p = api('GET', f'/channels/{ch["id"]}/programming')
    titles, missing = {}, set()
    for i, x in (p.get('programs') or {}).items():
        x = x.get('program') or {}
        show = (x.get('show') or {}).get('title')
        titles[i] = f'{show}: {x.get("title")}' if show else x.get('title') or i
        if x.get('state', 'ok') != 'ok':
            missing.add(i)
    m = checkup.measure(p['lineup'], titles, ch['startTime'], int(time.time() * 1000), int((c or DEFAULTS)['start_every_minutes'] * MINUTE), (c or {}).get('repeat_after_hours') or 0 if c and c['order'] == 'shuffle' else 0, missing)
    return m, {x['id']: titles[x['id']] for x in p['lineup'] if x.get('id') in titles}


def with_checks(work):
    """Say what a new schedule changed, and what is wrong with it"""
    def run(c):
        old = find_channel(c)
        before = old and measured(old, c)[0]
        work(c)
        after = measured(find_channel(c), c)[0]
        if before:
            print('  Before: ' + checkup.line(before))
        print('  Now: ' + checkup.line(after))
        for x in after['problems']:
            print('  Look at this: ' + x)
    return run


def check_air(only=None):
    """What is on now, for one channel (name or number) or all: faults first."""
    files, problems = {}, []
    for n in names():
        try:
            files[n] = load(n)
        except SystemExit as e:
            problems.append({'channel': n, 'problem': str(e)})
    local = lambda ms: time.strftime('%Y-%m-%d %H:%M', time.localtime(ms / 1000))
    out, films, one_each = [], {}, rule_channels()
    for ch in sorted(api('GET', '/channels'), key=lambda x: x['number']):
        c = next((c for c in files.values() if c.get('tunarr_id') == ch['id']), None) or next((c for c in files.values() if (c['number'], c['name']) == (ch['number'], ch['name'])), None)
        if only and only not in (str(ch['number']), c and c['slug']) and not (c and c['slug'] in one_each):
            continue
        m, titles = measured(ch, c)
        if c and c['slug'] in one_each:
            films[ch['name']] = titles
        if only and only not in (str(ch['number']), c and c['slug']):
            continue  # read only to compare its films
        problems += [{'channel': ch['name'], 'problem': x} for x in m.pop('problems')]
        for x in (m, m.get('shortest_gap', {})):
            for key in ('planned_until', 'at'):
                if key in x:
                    x[key] = local(x[key])
        out.append({'number': ch['number'], 'name': ch['name'], 'id': c and c['slug'], **m})
    if only and not out:
        stop(f'There is no channel {only} on air')
    mine = {x['name'] for x in out}
    problems += [{'channel': ' and '.join(x['channels']), 'problem': f'{x["title"]} is on both'} for x in checkup.shared(films) if mine & set(x['channels'])]
    return {'problems': problems, 'channels': out}


def show_check(rest):
    only = [x for x in rest if x != '--json']
    r = check_air(*only)
    if '--json' in rest:
        return print(json.dumps(r, ensure_ascii=False))
    for x in r['channels']:
        print(f'{x["number"]} {x["name"]}: {checkup.line(x)}' + (f', planned until {x["planned_until"]}' if x['programmes'] else ''))
    for x in r['problems']:
        print(f'Look at this: {x["channel"]}: {x["problem"]}')
    if not r['problems']:
        print('No problems found.')


def keep_apart(c, ch, begin, before=None):
    """Give programmes that come back too soon another episode. before: the schedule that was on until now, when this is a new one."""
    with contextlib.redirect_stdout(io.StringIO()):  # what it skips was said already
        picked = pick_shows(c)
    shows = {show['uuid']: {e['uuid']: e['duration'] for e in episodes} for _, _, found in picked for show, episodes in found}
    ch = api('GET', '/channels/' + ch['id'])
    lineup = api('GET', f'/channels/{ch["id"]}/programming')['lineup']
    old, start = before or (lineup, ch['startTime'])
    new, done = repeats.spread(lineup, ch['startTime'], begin, shows, [[s['uuid'] for s, _ in found] for _, _, found in picked],
                               int(c['repeat_after_hours'] * 60 * MINUTE), last_shown(old, start, ch['startTime']))
    if [t for t, _ in airings(new, 0)] != [t for t, _ in airings(lineup, 0)] or sum(x['duration'] for x in new) != sum(x['duration'] for x in lineup):
        stop('The new order would move start times, so nothing changed. Please report this.')
    print(f'  So that nothing comes back within {c["repeat_after_hours"]:g} hours: {done["episodes"]} other episodes, {done["shows"]} times another show'
          + (f'. {done["too_soon"]} times nothing else fitted' if done['too_soon'] else ''))
    if new != lineup:
        api('POST', f'/channels/{ch["id"]}/programming', {'type': 'manual', 'append': False, 'lineup': new})


def spread(c):
    if c['kind'] != 'shows' or c['order'] != 'shuffle' or not c.get('repeat_after_hours'):
        stop('This is for channels with shows, "order": "shuffle" and "repeat_after_hours". For films use continue.')
    ch = find_channel(c) or stop(f'{c["name"]} is not in Tunarr yet. Build it first.')
    keep_apart(c, ch, int(time.time() * 1000) + 60 * MINUTE)  # what is on now, and next, stays
    api('POST', '/xmltv/refresh')


IDS = ('tmdb', 'imdb', 'tvdb')


def replaced(old, library):
    """The film or episode in the library that is the same as old, which lost its file. None when there is none, or when it is not certain."""
    known = lambda p: {(i['type'], str(i['id'])) for i in p.get('identifiers') or [] if i.get('type') in IDS and i.get('id')}
    mine = known(old)
    same = [p for p in library if p['type'] == old.get('type') and p['uuid'] != old['uuid'] and mine & known(p)
            and (p['type'] != 'episode' or p.get('episodeNumber') == old.get('episodeNumber'))]
    return min(same, key=lambda p: abs(p['duration'] - (old.get('duration') or 0)), default=None)


def jellyfin_ids():
    """{id: its TMDB, IMDb and TVDB numbers} of every film and episode Jellyfin has now, or None when it does not say. Tunarr hears of a new file only at its next scan."""
    try:
        key = json.load(open(f'{ROOT}/config/logins.json'))['jellyfin_api_key']
        request = urllib.request.Request(os.environ.get('JELLYFIN_URL', 'http://localhost:8096').rstrip('/') + '/Items?Recursive=true&IncludeItemTypes=Movie,Episode&Fields=ProviderIds',
                                         headers={'Authorization': f'MediaBrowser Token="{key}"'})
        items = json.loads(urllib.request.urlopen(request, timeout=60).read())['Items']
    except (OSError, ValueError, KeyError):
        return None
    return {i['Id'].replace('-', '').lower(): {(k.lower(), str(v)) for k, v in (i.get('ProviderIds') or {}).items() if k.lower() in IDS} for i in items} or None


def lost_programmes(jellyfin, only=None):
    """[(channel, lineup, {id: programme without its file})] for the channels that have some. only: the id of one channel"""
    out = []
    for ch in sorted(api('GET', '/channels'), key=lambda x: x['number']):
        if only and ch['id'] != only:
            continue
        p = api('GET', f'/channels/{ch["id"]}/programming')
        used = {x['id'] for x in p['lineup'] if repeats.is_programme(x)}
        gone = lambda x: x.get('state', 'ok') != 'ok' or jellyfin is not None and x.get('sourceType') == 'jellyfin' and (x.get('externalId') or '').replace('-', '').lower() not in jellyfin
        lost = {i: x['program'] for i, x in (p.get('programs') or {}).items() if i in used and x.get('program') and gone(x['program'])}
        if lost:
            out.append((ch, p['lineup'], lost))
    return out


def swap_in_list(show, swaps, used):
    """A film channel plays from a list in Tunarr: the new files take the places of the old ones there. used: what the schedule still plays. Returns {id: place}."""
    now = [{'uuid': x['id'], 'duration': x['duration']} for x in api('GET', f'/custom-shows/{show}/programs')]
    have = {p['uuid'] for p in now}
    new = [swaps[p['uuid']] if p['uuid'] in swaps and swaps[p['uuid']]['uuid'] not in have else p for p in now]
    new += [p for p in now if p['uuid'] in swaps and p['uuid'] in used and p not in new]  # too long for some places, so the old one stays there
    if new != now:
        name = next(x['name'] for x in api('GET', '/custom-shows') if x['id'] == show)
        save_list('custom-shows', name, new)
    return {p['uuid']: i for i, p in enumerate(new)}


def repair(dry=False, only=None):
    """A better file for a film or an episode is a new title to Jellyfin and Tunarr, and the schedules still have the old one, which shows an error screen."""
    there = jellyfin_ids()
    channels = lost_programmes(there, only)
    if not channels:
        return print('Every programme has its file.')
    source = jellyfin()['id']
    library = lambda: [p for p in playable(search(source)) if p['type'] in ('movie', 'episode') and (there is None or p['externalId'].replace('-', '').lower() in there)]
    everything = library()
    waiting = [x for _, _, lost in channels for x in lost.values() if not replaced(x, everything)]
    known = {p['externalId'].replace('-', '').lower() for p in everything}
    numbers = {n for i, ids in (there or {}).items() if i not in known for n in ids}
    if not dry and any((i['type'], str(i.get('id'))) in numbers for x in waiting for i in x.get('identifiers') or []):
        scan()  # Jellyfin has the new file, and Tunarr does not know it yet
        channels, everything = lost_programmes(there, only), library()
    changed = False
    for ch, lineup, lost in channels:
        found = {i: replaced(x, everything) for i, x in lost.items()}
        swaps = {i: p for i, p in found.items() if p}
        new, count, left = repeats.replace(lineup, {i: (p['uuid'], p['duration']) for i, p in swaps.items()})
        for i, x in lost.items():
            print(f'{ch["name"]}: {x.get("title")}: ' + ('its file is gone, and there is no other' if i not in swaps else 'the new version is too long for some of its places, plan this channel again' if i in left
                                                         else 'would get its new file' if dry else 'has its new file'))
        if dry or not count:
            continue
        if [t for t, _ in airings(new, 0)] != [t for t, _ in airings(lineup, 0)] or sum(x['duration'] for x in new) != sum(x['duration'] for x in lineup):
            stop('The new files would move start times, so nothing changed. Please report this.')
        if api('GET', f'/channels/{ch["id"]}/programming')['lineup'] != lineup:
            print(f'{ch["name"]} was changed at this moment, so it is left for the next time')
            continue
        os.makedirs(BACKUPS, exist_ok=True)
        with open(f'{BACKUPS}/before-repair-{ch["id"]}.json', 'w') as f:
            json.dump({'startTime': ch['startTime'], 'lineup': lineup}, f)
        used = {x['id'] for x in new if repeats.is_programme(x)}
        swaps = {i: p for i, p in swaps.items() if p['uuid'] in used}
        ours = {p['uuid'] for p in swaps.values()}
        places = {show: swap_in_list(show, swaps, used) for show in {x['customShowId'] for x in new if x['type'] == 'custom' and x['id'] in ours}}
        new = [{**x, 'index': places[x['customShowId']].get(x['id'], x.get('index'))} if x['type'] == 'custom' and x['customShowId'] in places else x for x in new]
        api('POST', f'/channels/{ch["id"]}/programming', {'type': 'manual', 'append': False, 'lineup': new})
        print(f'  {count} showings changed; every start time stayed')
        changed = True
    if changed:
        api('POST', '/xmltv/refresh')


def carry_on(c):
    ch = find_channel(c)
    if ch:
        repair(only=ch['id'])  # the coming days are kept, so they need their new files first
    build(c, keep=True)


def look(c):
    ch = find_channel(c) or stop(f'{c["name"]} is not in Tunarr yet. Build it first.')
    profile, _ = encoding(c)
    keep_original(c, ch)
    apply_look(c, ch, profile)
    api('PUT', '/channels/' + ch['id'], ch)
    api('POST', '/xmltv/refresh')
    print(f'Channel {c["number"]} {c["name"]} has its new look. The schedule did not change.')


def refresh_clips(c):
    ch = find_channel(c) or stop(f'{c["name"]} is not in Tunarr yet. Build it first.')
    print(c['name'])
    keep_original(c, ch)
    clips = find_clips(c)
    lists = fill_lists(c, clips)
    ch['fillerCollections'] = fill_mix(c, lists)
    api('PUT', '/channels/' + ch['id'], ch)
    arrange_breaks(ch['id'], clips, lists)
    api('POST', '/xmltv/refresh')


def preview(c):
    print(f'{c["number"]} {c["name"]} ({c["kind"]})')
    if c['kind'] == 'movies':
        films = pick_movies(c)
        for p in films:
            print(f'  {p["title"]} ({p.get("year")}), {p["duration"] / MINUTE:.0f} min, {", ".join(g["name"] for g in p.get("genres") or [])}')
        print(f'{len(films)} films')
    else:
        groups = pick_shows(c)
        total = sum(share for _, share, shows in groups if shows) or 1
        for group, share, shows in groups:
            print(f'  {group}: ' + (f'{100 * share / total:.0f}% of the time' if shows else 'nothing to show'))
            for show, episodes in shows:
                print(f'    {show["title"]}, {len(episodes)} episodes')
    for kind in FILL + FIXED:
        n = sum(len(clip_files(f)) for f in folders(c, kind))
        print(f'  {kind}: {n or "no"} clips in {", ".join(folders(c, kind))}')


def remove(c):
    ch = find_channel(c)
    if ch:
        api('DELETE', '/channels/' + ch['id'])
    for kind, names_ in (('filler-lists', {f'{c["name"]}: {k}' for k in FILL + FIXED}), ('custom-shows', {c['name'] + ': films'})):
        for x in api('GET', '/' + kind):
            if x['name'] in names_:
                api('DELETE', f'/{kind}/{x["id"]}')
    for p in api('GET', '/stream-selection-profiles'):
        if p['name'] == 'Channel ' + c['name']:
            api('DELETE', '/stream-selection-profiles/' + p['uuid'])
    for s in sources():
        if s['type'] == 'local' and s['name'].rstrip(' +') == source_name(c):
            api('DELETE', '/media-sources/' + s['id'])
    api('POST', '/xmltv/refresh')
    print(f'{c["name"]} is out of Tunarr. Its settings file and clips are still here.')


# ---- channels that were in Tunarr before Babylon

def original(c):
    return f'{BACKUPS}/{c["slug"]}-before-babylon.json'


def keep_original(c, ch):
    """Save an adopted channel once, before Babylon first changes it."""
    if c.get('tunarr_id') != ch['id'] or os.path.exists(original(c)):
        return
    saved = {'channel': ch, 'lineup': api('GET', f'/channels/{ch["id"]}/programming')['lineup']}
    os.makedirs(BACKUPS, exist_ok=True)
    with open(original(c) + '.part', 'w') as f:
        json.dump(saved, f)
    os.replace(original(c) + '.part', original(c))
    print(f'  The channel as it was is kept in {original(c)}')


def restore(c):
    if not os.path.exists(original(c)):
        stop(f'Nothing to put back: Babylon has not changed {c["name"]}.')
    saved = json.load(open(original(c)))
    ch = saved['channel']
    every = api('GET', '/channels')
    if not any(x['id'] == ch['id'] for x in every):
        stop(f'{ch["name"]} is no longer in Tunarr, so it cannot be put back.')
    if any(x['number'] == ch['number'] and x['id'] != ch['id'] for x in every):
        stop(f'Number {ch["number"]} is used by another channel now. Nothing changed.')
    api('PUT', '/channels/' + ch['id'], ch)
    api('POST', f'/channels/{ch["id"]}/programming', {'type': 'manual', 'append': False, 'lineup': saved['lineup']})
    api('POST', '/xmltv/refresh')
    print(f'Channel {ch["number"]} {ch["name"]} is as it was before Babylon changed it. Your settings file stays.')


def group_shows(weights, sizes):
    """Turn Tunarr's weights into groups. Inside a group airtime follows the number of episodes, as pick_shows does,
    so shows whose weight fits their size equally well belong together."""
    size = lambda s: min(max(sizes.get(s, 0), 10), 60)
    groups = []
    for show in sorted(weights, key=lambda s: (-weights[s] / size(s), s)):
        rate = weights[show] / size(show)
        if groups and groups[-1][0] <= rate * 1.3:
            groups[-1][1].append(show)
        else:
            groups.append((rate, [show]))
    total = sum(weights.values())
    return [{'name': f'Shows {i + 1}' if len(groups) > 1 else 'Shows', 'share': max(1, round(100 * sum(weights[s] for s in shows) / total)), 'shows': sorted(shows)}
            for i, (_, shows) in enumerate(groups)]


def clip_kinds(lists, slots, lineup, mix):
    """filler list id -> kind. lists: id -> (folders, number of clips). The folder's name decides, otherwise where the list is shown."""
    shown, places = {}, {}
    for s in slots:
        for f in s.get('filler') or []:
            places.setdefault(f['fillerListId'], set()).update(f['types'])
    for x in lineup:
        if x['type'] == 'filler':
            shown.setdefault(x['fillerListId'], set()).add(x.get('fillerType'))
    out = {}
    for i, (folders_, count) in lists.items():
        names_ = {os.path.basename(f) for f in folders_}
        at = places.get(i, set())
        if len(names_) == 1 and names_ <= set(FILL + FIXED):
            out[i] = names_.pop()
        elif count == 1 and i not in mix and i in shown:
            out[i] = 'break-out' if at == {'post'} else 'break-in' if at == {'pre'} else 'tonight'
        else:
            out[i] = 'bumps' if at & {'pre', 'post'} else 'ads'
    return out


def settings_from(channel, programming, lists, weights, custom, encodings, profiles):
    """(settings, notes) for a channel as Tunarr describes it. weights: filler list id -> weight; lists: id -> (folders, count)."""
    notes, lineup = [], programming['lineup']
    schedule_ = programming.get('schedule') or {}
    slots = schedule_.get('slots') or []
    programs = {k: v.get('program') or {} for k, v in programming['programs'].items()}
    c = {'name': channel['name'], 'number': channel['number'], 'tunarr_id': channel['id']}
    # What takes most of the time decides the kind
    time_, films, sizes, titles, all_custom = {'movie': 0, 'episode': 0}, {}, {}, {}, [p for ps in custom.values() for p in ps]
    airtime = {}
    for x in lineup:
        p = programs.get(x.get('id'), {}) if x['type'] in ('content', 'custom') else {}
        if p.get('type') in time_:
            time_[p['type']] += x['duration']
        if p.get('type') == 'episode' and p.get('show'):
            airtime[p['show']['title']] = airtime.get(p['show']['title'], 0) + x['duration']
    for p in [*programs.values(), *all_custom]:
        if p.get('type') == 'movie':
            films[p['uuid']] = f'{p["title"]} ({p["year"]})' if p.get('year') else p['title']
        elif p.get('type') == 'episode' and p.get('show'):
            titles[p['show']['uuid']] = p['show']['title']
            sizes.setdefault(p['show']['title'], set()).add(p['uuid'])
    c['kind'] = 'movies' if time_['movie'] >= time_['episode'] else 'shows'
    if not any(time_.values()):
        stop(f'{channel["name"]} has no shows or films in its schedule, so there is nothing to bring in.')
    if all(time_.values()):
        notes.append(f'It mixes shows and films. Babylon channels have one of them, so a rebuild keeps only the {"films" if c["kind"] == "movies" else "shows"}.')
    if c['kind'] == 'movies':
        c['movies'] = {'only_listed': True, 'include': sorted(set(films.values()), key=str.casefold)}
    else:
        wanted = {}
        for s in slots:
            if s['type'] == 'show' and s['showId'] in titles:
                wanted[titles[s['showId']]] = wanted.get(titles[s['showId']], 0) + s.get('weight', 1)
        if schedule_.get('type') != 'random' or set(wanted) != set(airtime):
            wanted = airtime  # no weights to read, so go by what is on
        c['groups'] = group_shows(wanted, {k: len(v) for k, v in sizes.items()})
        orders = {s.get('order') for s in slots} - {None}
        c['order'] = 'next' if orders == {'next'} else 'shuffle'
        if orders - {'next', 'shuffle'}:
            notes.append('Its episode order does not exist in Babylon, so a rebuild plays random episodes.')
    if schedule_.get('type') == 'time':
        notes.append('Shows have fixed hours in Tunarr. Babylon has no fixed hours, so a rebuild spreads them over the day.')
    every = (schedule_.get('padMs') or 0) / MINUTE
    c['start_every_minutes'] = int(every) if every == int(every) and 1 <= every <= 240 else 10 if c['kind'] == 'movies' else 30
    middle = next((s['midRoll'] for s in slots if s.get('midRoll')), None)
    c['breaks'] = {'per_program': min(10, middle.get('maxBreaks') or 1), 'minutes': round(middle.get('breakDurationMs', 0) / MINUTE, 2),
                   'only_over_minutes': round(middle.get('minProgramDurationMs', 0) / MINUTE, 1)} if middle else {**DEFAULTS['breaks'], 'per_program': 0}
    kinds = clip_kinds(lists, slots, lineup, weights)
    clips, mix = {}, dict.fromkeys(FILL, 0)
    for i, kind in kinds.items():
        folders_, count = lists[i]
        if not folders_:
            notes.append(f'A clip list with {count} clips is not from folders on this computer, so a rebuild leaves it out.')
            continue
        clips[kind] = sorted({*clips.get(kind, []), *folders_})
        if kind in mix:
            mix[kind] += weights.get(i, 0)
        there = sum(len(clip_files(f)) for f in folders_)
        if there != count:
            notes.append(f'{", ".join(folders_)}: Tunarr uses {count} clips, the folder has {there}. A rebuild uses the whole folder.')
    c.update(clips=clips, mix=mix, break_title=channel.get('guideFlexTitle') or DEFAULTS['break_title'])
    inside = next((kinds.get(f['fillerListId']) for s in slots for f in s.get('filler') or [] if 'mid' in f['types']), None)
    if inside in FILL and inside != next((k for k in FILL if k in clips), None):
        c['breaks']['fill'] = inside
    if channel.get('transcodeConfigId') in encodings:
        c['encoding'] = encodings[channel['transcodeConfigId']]
    rules = next((p['rules'] for p in profiles if p['uuid'] == channel.get('streamSelectionProfileId')), [])
    if len(rules) == 1 and rules[0].get('condition') == 'true' and rules[0]['audioAction']['type'] == 'by_language':
        c['audio'], subs = rules[0]['audioAction']['languages'], rules[0]['subtitleAction']
        if subs['type'] == 'by_language':
            c['subtitles'], c['picture_subtitles'] = subs['languages'], bool(subs.get('allowImageBased'))
    return c, notes


def adopted():
    """Tunarr ids and (number, name) that a settings file has already."""
    out = set()
    for n in names():
        try:
            c = json.load(open(f'{CHANNELS}/{n}.json'))
            out |= {c.get('tunarr_id'), (c.get('number'), c.get('name'))}
        except (ValueError, AttributeError):
            pass
    return out


def adopt(number):
    ch = next((x for x in api('GET', '/channels') if str(x['number']) == str(number)), None) or stop(f'There is no channel {number} in Tunarr.')
    if {ch['id'], (ch['number'], ch['name'])} & adopted():
        stop(f'{ch["name"]} has a settings file already.')
    ch = api('GET', '/channels/' + ch['id'])
    programming = api('GET', f'/channels/{ch["id"]}/programming')
    slots = (programming.get('schedule') or {}).get('slots') or []
    weights = {f['id']: f['weight'] for f in ch.get('fillerCollections') or []}
    used = {*weights, *(f['fillerListId'] for s in slots for f in s.get('filler') or []), *(x['fillerListId'] for x in programming['lineup'] if x['type'] == 'filler')}
    lists = {}
    for i in sorted(used & {x['id'] for x in api('GET', '/filler-lists')}):
        items = [x.get('program') or {} for x in api('GET', f'/filler-lists/{i}/programs')]
        lists[i] = (sorted({os.path.dirname(p['externalId']) for p in items if p.get('sourceType') == 'local'}), len(items))
    custom = {i: [x.get('program') or {} for x in api('GET', f'/custom-shows/{i}/programs')] for i in {s['customShowId'] for s in slots if s.get('customShowId')}}
    c, notes = settings_from(ch, programming, lists, weights, custom, {p['id']: p['name'] for p in api('GET', '/transcode_configs')}, api('GET', '/stream-selection-profiles'))
    plain = unicodedata.normalize('NFKD', c['name']).encode('ascii', 'ignore').decode().lower()
    slug = base = re.sub(r'[^a-z0-9]+', '-', plain).strip('-') or f'channel-{number}'
    while slug in names():
        slug = f'{base}-{number}' if slug == base else slug + '-2'
    problems = check({**DEFAULTS, **c})
    if problems:
        stop(f'{c["name"]} cannot be brought in:\n' + '\n'.join('  ' + p for p in problems))
    os.makedirs(CHANNELS, exist_ok=True)
    with open(f'{CHANNELS}/{slug}.json', 'x') as f:
        json.dump(c, f, indent=2, ensure_ascii=False)
        f.write('\n')
    what = f'{len(c["movies"]["include"])} films' if c['kind'] == 'movies' else f'{sum(len(g["shows"]) for g in c["groups"])} shows'
    print(f'Made channels/{slug}.json from channel {c["number"]} {c["name"]}: {what}. Nothing changed in Tunarr.')
    for n in notes:
        print('Note: ' + n)


def scan():
    """Tunarr notes the time when it has read a whole library. Its "idle" state can come too early."""
    source, before = jellyfin(), len(search(jellyfin()['id']))
    libraries = [l for l in source['libraries'] if l.get('enabled', True)]
    for l in libraries:
        if not l.get('isLocked'):  # locked: it is being read already
            api('POST', f'/media-sources/{source["id"]}/libraries/{l["id"]}/scan?forceScan=false')
    print(f'Tunarr knows {before} shows, films and episodes. Reading the library…', flush=True)
    old, end = {l['id']: l.get('lastScannedAt') for l in libraries}, time.time() + 3600
    while old:
        if time.time() > end:
            stop('Tunarr is still not finished after an hour. Look at its log.')
        time.sleep(2)
        now = next((s for s in sources() if s['id'] == source['id']), source)
        for l in now['libraries']:
            if l['id'] in old and l.get('lastScannedAt') != old[l['id']]:
                del old[l['id']]
                print(f'  {l["name"]} is ready', flush=True)
    after = len(search(source['id']))
    print(f'Done: {after - before:+d}, now {after}.')


def new(name, kind='shows', number=None):
    path = f'{CHANNELS}/{name}.json'
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]*', name):
        stop('Use small letters, digits and dashes, for example saturday-cartoons')
    if os.path.exists(path):
        stop(f'{path} already exists')
    if kind not in ('shows', 'movies'):
        stop('The kind is shows or movies')
    c = json.load(open(f'{ROOT}/channels/examples/{"cartoons" if kind == "shows" else "movie-night"}.json'))
    taken = {x['number'] for x in api('GET', '/channels')} | {json.load(open(f'{CHANNELS}/{n}.json')).get('number') for n in names()}
    c.update(name=name.replace('-', ' ').title(), number=int(number) if number else next(n for n in range(1, 9999) if n not in taken))
    os.makedirs(CHANNELS, exist_ok=True)
    with open(path, 'x') as f:
        json.dump(c, f, indent=2, ensure_ascii=False)
        f.write('\n')
    make_folders(name)
    print(f'Made {path}. Change the {kind} in it, then run: channel.py preview {name}')


def make_folders(slug):
    for kind in FILL + FIXED:
        os.makedirs(own_folder({'slug': slug}, kind), exist_ok=True)


def library(as_json):
    items = search(jellyfin()['id'])
    out = {'shows': sorted({p['title'] for p in items if p['type'] == 'show'}, key=str.casefold),
           'genres': sorted({g['name'] for p in items if p['type'] == 'movie' for g in p.get('genres') or []}),
           'movies': sum(p['type'] == 'movie' for p in items),
           'encodings': [p['name'] for p in api('GET', '/transcode_configs')],
           'on_air': [{k: x[k] for k in ('id', 'number', 'name')} for x in api('GET', '/channels')]}
    if as_json:
        return print(json.dumps(out, ensure_ascii=False))
    print('Shows: ' + ', '.join(out['shows']))
    print(f'{out["movies"]} films, with the genres: ' + ', '.join(out['genres']))
    print('Encoding profiles: ' + ', '.join(out['encodings']))


def list_channels():
    on = {x['number']: x['name'] for x in api('GET', '/channels')}
    for n in names():
        c = load(n)
        print(f'{n}: {c["number"]} {c["name"]}, ' + ('on air' if on.get(c['number']) == c['name'] else 'not in Tunarr'))
    known = adopted()
    for x in api('GET', '/channels'):
        if not {x['id'], (x['number'], x['name'])} & known:
            print(f'(no file) {x["number"]} {x["name"]}: channel.py adopt {x["number"]}')
    if not names():
        print('No channels yet. Make one: channel.py new NAME')


# ---- cards, drawn with ffmpeg

def font_file(c):
    given = c['cards']['font']
    path = os.path.join(ROOT, os.path.expanduser(given)) if given else subprocess.run(
        ['fc-match', '-f', '%{file}', 'sans:bold'], capture_output=True, text=True).stdout
    return path if path and os.path.isfile(path) else stop(f'Font not found: {path or "install fontconfig, or set cards.font"}')


def draw(c, kind, seconds, lines):
    """One clip of fixed length. lines: (text, size, x, y, second it appears). The same length every time,
    so replacing a clip needs no new scan in Tunarr."""
    look, out = c['cards'], f'{own_folder(c, kind)}/{kind}.mp4'
    colors = look['colors']
    if not all(re.fullmatch(r'#[0-9a-fA-F]{6}', x) for x in [*colors, look['text_color']]) or len(colors) != 2:
        stop('"cards": colors needs two colours like #12305c, and text_color one')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='babylon-') as tmp:
        shutil.copy(font_file(c), tmp + '/font')
        chain = 'scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1,fps=30,format=yuv420p'
        for i, (text, size, x, y, at) in enumerate(lines):
            open(f'{tmp}/{i}', 'w').write(text)  # a file, so no character needs escaping
            chain += (f",drawtext=fontfile=font:textfile={i}:expansion=none:fontsize={size}:fontcolor={look['text_color']}:x={x}:y={y}"
                      f":shadowcolor=black@0.5:shadowx=3:shadowy=3:alpha='clip((t-{at})/0.5,0,1)'")
        chain += f",fade=t=in:d=0.4,fade=t=out:st={seconds - 0.4}:d=0.4"
        file = lambda key: os.path.join(ROOT, os.path.expanduser(look[key]))
        for key in ('background', 'music'):
            if look[key] and not os.path.isfile(file(key)):
                stop(f'"cards": {key} not found: {file(key)}')
        if not look['background']:
            picture = ['-f', 'lavfi', '-i', f'gradients=s=1920x1080:r=30:c0={colors[0]}:c1={colors[1]}:x0=0:y0=0:x1=1920:y1=1080:speed=0.01']
        elif look['background'].lower().endswith(('.png', '.jpg', '.jpeg', '.webp')):
            picture = ['-loop', '1', '-framerate', '30', '-i', file('background')]
        else:
            picture = ['-stream_loop', '-1', '-i', file('background')]
        sound = ['-stream_loop', '-1', '-i', file('music')] if look['music'] else ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo']
        part = f'{out}.part'
        r = subprocess.run(['ffmpeg', '-v', 'error', '-y', *picture, *sound, '-map', '0:v', '-map', '1:a', '-vf', chain,
                            '-af', f'afade=t=in:d=0.3,afade=t=out:st={seconds - 0.8}:d=0.8', '-t', str(seconds), *h264(19, '8M'),
                            '-threads', '2', '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-b:a', '192k', '-movflags', '+faststart', '-f', 'mp4', part],
                           cwd=tmp, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode:
            if os.path.exists(part):
                os.remove(part)
            stop('ffmpeg could not draw the card: ' + r.stderr[-600:])
        os.replace(part, out)
    print(f'  {out}')


def own_cards(c, kind):
    """May this script draw this kind? Not when the settings point elsewhere, or when there are other clips."""
    if c['clips'].get(kind) is not None:
        return False
    return not [f for f in clip_files(own_folder(c, kind)) if f != kind + '.mp4']


def cards(c):
    print(c['name'])
    middle = '(w-text_w)/2', '(h-text_h)/2'
    for kind, key, seconds in (('break-out', 'break_out', 5), ('break-in', 'break_in', 4)):
        if own_cards(c, kind):
            draw(c, kind, seconds, [(c['cards'][key], 120, *middle, 0.4), (c['name'], 52, '(w-text_w)/2', 'h*0.80', 0.8)])
        else:
            print(f'  {kind}: you have your own clips, so none is drawn')
    tonight(c)


def tonight_programmes(c, guide, now):
    """[(time, title)] for this evening. After midnight it is still the same evening."""
    look, root = c['cards'], ET.fromstring(guide)
    cid = next((x.get('id') for x in root.iter('channel') if x.findtext('display-name') == f'{c["number"]} {c["name"]}'), None)
    evening = (now - dt.timedelta(hours=max(0, look['tonight_from'] + look['tonight_hours'] - 24))).replace(hour=look['tonight_from'], minute=0, second=0, microsecond=0)
    end, out = evening + dt.timedelta(hours=look['tonight_hours']), []
    for p in root.iter('programme'):
        start = dt.datetime.strptime(p.get('start'), '%Y%m%d%H%M%S %z').astimezone(now.tzinfo)
        title = p.findtext('title') or ''
        if p.get('channel') == cid and evening <= start < end and title not in (c['break_title'], c['name']):
            out.append((start, title))
    return sorted(out)[:look['tonight_items']]


def tonight(c):
    if not own_cards(c, 'tonight'):
        return print(f'  {c["name"]}: tonight uses your own clips, so none is drawn')
    guide = urllib.request.urlopen(API + '/xmltv.xml', timeout=60).read()
    items = tonight_programmes(c, guide, dt.datetime.now().astimezone())
    if not items:
        return print(f'  {c["name"]}: the guide has nothing for tonight yet, so no card is drawn')
    short = lambda t: t if len(t) <= 42 else t[:41].rstrip() + '…'
    lines = [(c['cards']['tonight'], 110, 160, 150, 0.4)]
    for i, (start, title) in enumerate(items):
        y, at = 380 + i * min(130, 560 // len(items)), 0.9 + i * 0.3
        lines += [(start.strftime(c['cards']['time_format']), 64, 160, y, at), (short(title), 64, 440, y, at)]
        print(f'  {start:%H:%M} {title}')
    draw(c, 'tonight', 10, lines)


def main(args):
    if not args or args[0] in ('-h', '--help', 'help'):
        return print(__doc__)
    command, rest = args[0], args[1:]
    if command == 'list':
        return list_channels()
    if command == 'scan' and not rest:
        return scan()
    if command == 'adopt' and len(rest) == 1:
        return adopt(rest[0])
    if command == 'try' and not rest:  # {id, settings} comes through the input
        sent = json.load(sys.stdin)
        return print(json.dumps(try_settings(sent.get('id'), sent.get('settings'))))
    if command == 'repair' and rest in ([], ['try']):
        return repair(bool(rest))
    if command == 'check' and len([x for x in rest if x != '--json']) < 2:
        return show_check(rest)
    if command == 'library':
        return library('--json' in rest)
    if command == 'new' and 1 <= len(rest) <= 3:
        return new(*rest)
    commands = {'preview': preview, 'build': with_checks(build), 'continue': with_checks(carry_on), 'spread': with_checks(spread), 'clips': refresh_clips, 'cards': cards, 'tonight': tonight, 'remove': remove, 'look': look, 'restore': restore}
    if command not in commands or len(rest) != 1:
        stop('Usage:\n' + __doc__.split('\n\n')[1])
    if rest == ['all'] and command == 'tonight':
        failed = []
        for n in names():  # one failure does not stop the others
            try:
                c = load(n)
                if c.get('tunarr_id') and not os.path.exists(own_folder(c, 'tonight') + '/tonight.mp4'):
                    continue  # an adopted channel without a drawn card did not ask for one
                tonight(c)
            except SystemExit as e:
                print(e, file=sys.stderr)
                failed.append(n)
        return stop('Failed: ' + ', '.join(failed)) if failed else None
    commands[command](load(rest[0]))


if __name__ == '__main__':
    main(sys.argv[1:])
