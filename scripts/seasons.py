#!/usr/bin/env python3
"""Holidays for film channels: their dates every year, and which films belong to them. Used by channel.py for channels with "holidays": true.

  seasons.py list      every holiday with its dates and films, as JSON; changes nothing
  seasons.py show      the same, to read
  seasons.py change    {holiday, title, belongs} or {holiday, on} on its input: correct a film, or switch a holiday

A holiday waits until the library has enough films for it. Corrections are kept in config/holidays.json."""
import datetime as dt, fcntl, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SAVED = os.environ.get('HOLIDAYS_FILE', ROOT + '/config/holidays.json')
ENOUGH = 5


def easter(year):
    """Easter Sunday of the western churches (Gregorian calendar)."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    l = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


def fixed(first, last=None):
    last = last or first
    return lambda year: (dt.date(year, *first), dt.date(year + (last < first), *last))


# any: a film belongs when one of these rules fits. only: its films are on at no other time. frees: may also show the films of an "only" holiday.
HOLIDAYS = {
    'new-year': {'name': 'New Year', 'dates': fixed((12, 31), (1, 1)), 'any': [{'keywords': ["new year's eve", 'new year', "new year's day"]}]},
    'valentine': {'name': "Valentine's Day", 'dates': fixed((2, 14)), 'any': [{'genres': ['Romance'], 'without_genres': ['Horror']}, {'keywords': ["valentine's day"]}], 'frees': True},
    'easter': {'name': 'Easter', 'dates': lambda y: (easter(y) - dt.timedelta(days=2), easter(y) + dt.timedelta(days=1)),
               'any': [{'keywords': ['easter', 'easter bunny', 'easter egg', 'jesus christ', 'resurrection of jesus', 'biblical epic']}]},
    'children': {'name': "Children's Day", 'dates': fixed((6, 1)), 'from': '06:00', 'to': '21:00',
                 'any': [{'genres': ['Family'], 'without_genres': ['Horror']}, {'genres': ['Animation'], 'without_genres': ['Action', 'Horror', 'Crime', 'Thriller']}]},
    'halloween': {'name': 'Halloween', 'dates': fixed((10, 25), (10, 31)), 'from': '18:00', 'to': '05:00', 'any': [{'genres': ['Horror']}, {'keywords': ['halloween']}], 'frees': True},
    'christmas': {'name': 'Christmas', 'dates': fixed((12, 1), (12, 31)), 'only': True, 'any': [{'keywords': ['christmas'], 'without_genres': ['Horror']}]},
}


def saved():
    try:
        value = json.load(open(SAVED))
        return value if isinstance(value, dict) else {}
    except FileNotFoundError:
        return {}
    except ValueError as e:
        raise SystemExit(f'{SAVED}: {e}')  # going on would forget the corrections


def change(edit):
    """Change the saved file; two runs at the same time wait for each other."""
    os.makedirs(os.path.dirname(SAVED), exist_ok=True)
    with open(SAVED + '.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        value = saved()
        result = edit(value)
        with open(SAVED + '.part', 'w') as f:
            json.dump(value, f, indent=1, ensure_ascii=False)
        os.replace(SAVED + '.part', SAVED)
        return result


def label(p):
    return f'{p["title"]} ({p.get("year")})'


def belong(films, facts, fits, keep):
    """Holiday -> its films. fits(rule, film, fact) is the check that the channel rules use; keep: the saved corrections."""
    out = {}
    for key, h in HOLIDAYS.items():
        corrected = keep.get('films', {}).get(key, {})
        out[key] = [p for p in films if corrected.get(label(p), any(fits(r, p, facts[p['uuid']]) for r in h['any']))]
    return out


def ready(found, keep):
    return [k for k in HOLIDAYS if k not in keep.get('off', []) and len(found[k]) >= keep.get('enough', ENOUGH)]


def items(found, keep, mine):
    """Parts of the programme for a channel with the films `mine` (ids), and the ids of their films."""
    parts, year = [], dt.date.today().year
    for k in ready(found, keep):
        h, films = HOLIDAYS[k], [p['uuid'] for p in found[k] if p['uuid'] in mine]
        if films:
            parts.append(({'name': h['name'], 'spans': [h['dates'](y) for y in range(year - 1, year + 3)], **{w: h[w] for w in ('from', 'to', 'only', 'frees') if w in h}}, films))
    # The shortest holiday first: New Year's Eve is also a day of Christmas
    return sorted(parts, key=lambda x: x[0]['spans'][0][1] - x[0]['spans'][0][0])


def announce(found, keep):
    """Say it once when a holiday gets enough films, or has too few again."""
    now = ready(found, keep)
    if keep.get('ready') == now:
        return
    def edit(value):
        before, value['ready'] = value.get('ready'), now
        return before
    before = change(edit)
    news = [k for k in now if before is not None and k not in before]
    if news:
        text = ', '.join(HOLIDAYS[k]['name'] for k in news) + ': enough films now, so the film channels will celebrate it.'
        print('  ' + text)
        try:
            subprocess.run(['notify-send', '--app-name=Babylon', '--', 'New holiday', text], capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass


def next_dates(key, today):
    return next(d for d in (HOLIDAYS[key]['dates'](y) for y in range(today.year - 1, today.year + 3)) if d[1] >= today)


def listing():
    import channel as ch
    channels, keep, today = ch.film_channels(), saved(), dt.date.today()
    films, facts, found = ch.holiday_films()
    where = ch.place(films, ch.rule_channels(), facts, today.year)[0]
    on, out = ready(found, keep), []
    for k, h in HOLIDAYS.items():
        first, last = next_dates(k, today)
        corrected = keep.get('films', {}).get(k, {})
        out.append({'id': k, 'name': h['name'], 'first': first.isoformat(), 'last': last.isoformat(), 'only': bool(h.get('only')), 'on': k not in keep.get('off', []), 'ready': k in on,
                    'films': [{'title': label(p), 'channel': channels[where[p['uuid']]]['name'] if where.get(p['uuid']) else None} for p in sorted(found[k], key=label)], 'not': sorted(t for t, yes in corrected.items() if not yes)})
    return {'enough': keep.get('enough', ENOUGH), 'channels': [c['name'] for c in channels.values() if c.get('holidays')], 'holidays': sorted(out, key=lambda x: x['first'])}


def correct(value):
    key, title = value.get('holiday'), value.get('title')
    if key not in HOLIDAYS:
        raise SystemExit(f'There is no holiday {key}. There are: {", ".join(HOLIDAYS)}')
    if isinstance(value.get('on'), bool):
        def edit(v):
            v['off'] = sorted(set(v.get('off', [])) - {key} | (set() if value['on'] else {key}))
        change(edit)
        return print(f'{HOLIDAYS[key]["name"]} is {"on" if value["on"] else "off"}. The channels follow at their next Plan ahead.')
    if not isinstance(title, str) or not title.strip() or not isinstance(value.get('belongs'), bool):
        raise SystemExit('Give a title, and whether it belongs')
    import channel as ch
    known = {label(p) for p in ch.library_films()}
    found = [t for t in known if title.strip().casefold() in (t.casefold(), t.rsplit(' (', 1)[0].casefold())]
    if len(found) != 1:
        raise SystemExit(f'There are several: {", ".join(sorted(found))}' if found else f'{title} is not in your library')
    change(lambda v: v.setdefault('films', {}).setdefault(key, {}).__setitem__(found[0], value['belongs']))
    print(f'{found[0]} {"belongs" if value["belongs"] else "does not belong"} to {HOLIDAYS[key]["name"]}. The channels follow at their next Plan ahead.')


def main(args):
    if args == ['list']:
        return print(json.dumps(listing()))
    if args == ['show']:
        d = listing()
        print('Channels: ' + (', '.join(d['channels']) or 'none follow the holidays yet'))
        for h in d['holidays']:
            state = 'off' if not h['on'] else 'on' if h['ready'] else f'waits for {d["enough"]} films'
            print(f'{h["first"]} to {h["last"]}  {h["name"]}: {state}; ' + (', '.join(x['title'] for x in h['films']) or 'no films'))
        return
    if args == ['change']:
        return correct(json.load(sys.stdin))
    raise SystemExit('Usage:\n' + __doc__.split('\n\n')[1])


if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    main(sys.argv[1:])
