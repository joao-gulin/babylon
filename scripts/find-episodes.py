#!/usr/bin/env python3
"""Search single episodes in Sonarr, but only those that the search for the whole season did not bring.

  find-episodes.py          one round: at most 10 episodes. The timer babylon-episodes runs it every 15 minutes
  find-episodes.py --list   what the next round would do; changes nothing

A season pack is one search and one download, so it goes first: a request, or "Search again", makes Sonarr search per season.
When that found nothing, or not everything, this script asks for the missing episodes one by one.
Sonarr searches a show of the type "anime" by season and then always by episode as well, which can take an hour. So requests
come in as the type "standard" (setup-sonarr.py), and anime gets its own type only while its episodes are searched here."""
import datetime as dt, json, os, re, sys, time, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
STATE = os.environ.get('EPISODES_STATE', ROOT + '/cache/find-episodes.json')
SONARR = os.environ.get('SONARR_URL', 'http://localhost:8989').rstrip('/')
ROUND = 10          # episodes in one round, so a new request does not wait long
PATIENCE = 20 * 60  # seconds a season pack gets to arrive after its search
SEARCHES = ('SeasonSearch', 'SeriesSearch', 'MissingEpisodeSearch', 'EpisodeSearch', 'CutoffUnmetEpisodeSearch')


def call(method, path, body=None):
    try:
        key = re.search(r'<ApiKey>(\w+)', open(ROOT + '/config/sonarr/config.xml').read())[1]
        request = urllib.request.Request(SONARR + '/api/v3' + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                         headers={'X-Api-Key': key, 'Content-Type': 'application/json'})
        answer = urllib.request.urlopen(request, timeout=60).read()
        return json.loads(answer) if answer else None
    except urllib.error.HTTPError as e:
        raise SystemExit(f'Sonarr refused {method} {path}: {e.code}')
    except (OSError, ValueError, TypeError) as e:
        raise SystemExit(f'Sonarr does not answer: {e}')


def seconds(time_):
    return dt.datetime.fromisoformat(time_[:19] + '+00:00').timestamp() if time_ else 0


def left_over(episodes, loading, done, since, now):
    """Episodes to search one by one: aired, wanted, not here, and not brought by a search for their season.
    loading: seasons with a download. done: episode id -> when this script searched it. since: older searches do not count."""
    out = []
    for e in episodes:
        searched = seconds(e.get('lastSearchTime'))
        aired = seconds(e.get('airDateUtc'))
        if not e['monitored'] or e['hasFile'] or not aired or aired > now or e['seasonNumber'] in loading:
            continue
        # A search from this script counts as a search too; only a later one, asked for by somebody, starts it again
        if searched > max(since, done.get(str(e['id']), 0) + 3600) and now - searched > PATIENCE:
            out.append(e)
    return sorted(out, key=lambda e: (e['seasonNumber'], e['episodeNumber']))


def is_anime(series):
    return 'anime' in {g.casefold() for g in series.get('genres') or []}


def set_type(series, kind):
    fresh = call('GET', f'/series/{series["id"]}')
    fresh['seriesType'] = kind
    call('PUT', f'/series/{series["id"]}', fresh)


def main(args):
    if args not in ([], ['--list']):
        raise SystemExit(__doc__)
    look, now = bool(args), time.time()
    try:
        state = json.load(open(STATE))
    except (OSError, ValueError):
        state = {'since': now, 'done': {}, 'anime': []}  # searches from before the first round are left alone
    def save():
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE + '.part', 'w') as f:
            json.dump(state, f)
        os.replace(STATE + '.part', STATE)
    if any(c['name'] in SEARCHES and c['status'] in ('queued', 'started') for c in call('GET', '/command')):
        return print('Sonarr is searching; the next round looks again')
    loading = {}
    for r in call('GET', '/queue?pageSize=1000')['records']:
        loading.setdefault(r.get('seriesId'), set()).add(r.get('seasonNumber'))
    work = []
    for s in call('GET', '/series'):
        count = s.get('statistics') or {}
        ours = s['id'] in state['anime']
        if not ours and (not s['monitored'] or count.get('episodeFileCount', 0) >= count.get('episodeCount', 0)):
            continue
        wanted = {x['seasonNumber'] for x in s['seasons'] if x['monitored']}
        episodes = [e for e in call('GET', f'/episode?seriesId={s["id"]}') if e['seasonNumber'] in wanted]
        missing = left_over(episodes, loading.get(s['id'], set()), state['done'], state['since'], now) if s['monitored'] else []
        if missing:
            work.append((max(seconds(e['lastSearchTime']) for e in missing), s, missing))
        elif ours and s['id'] not in loading:
            print(f'{s["title"]}: all episodes were searched, so it is searched per season again')
            if not look:
                set_type(s, 'standard')
                state['anime'].remove(s['id'])
    if work:
        _, s, missing = max(work, key=lambda w: w[0])  # the newest request first
        turn = missing[:ROUND]
        print(f'{s["title"]}: searching {", ".join("S%02dE%02d" % (e["seasonNumber"], e["episodeNumber"]) for e in turn)}; {len(missing) - len(turn)} more to do')
        if not look:
            if is_anime(s) and s['seriesType'] == 'standard':
                state['anime'].append(s['id'])
                save()  # before the change, so it is always put back
                set_type(s, 'anime')
            call('POST', '/command', {'name': 'EpisodeSearch', 'episodeIds': [e['id'] for e in turn]})
            state['done'].update({str(e['id']): now for e in turn})
    else:
        print('Nothing to search one by one')
    if not look:
        state['done'] = {k: t for k, t in state['done'].items() if now - t < 90 * 86400}
        state['since'] = max(state['since'], now - 90 * 86400)
        save()


if __name__ == '__main__':
    main(sys.argv[1:])
