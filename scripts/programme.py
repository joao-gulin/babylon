"""Decides which film is on when. Used by channel.py; it talks to no service, so it can be tested alone.

A film channel's "programme" is a list of items: {"name", when, which films, how}.
  when:  "from" and "to" ("21:00"), "days" (["sat"]), "dates" (["12-01", "12-31"], or with a year for once). None of them: always.
  which: the words of a rule (genres, years, votes, keywords, ...) and "titles".
  how:   "only": these films are on at no other time. "in_order": the titles one after the other, as a marathon.
The first item in the list that fits the moment and has a film ready wins. Otherwise any film can come."""
import datetime as dt, random, re

MINUTE = 60000
STEP = 10 * MINUTE  # how finely the calendar looks at time
DAY = 24 * 60 * MINUTE
DAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
WHEN = ('from', 'to', 'days', 'dates')
WORDS = ('name', 'titles', 'only', 'in_order') + WHEN


def check(items, check_words):
    """check_words(rule) gives the problems of the words that say which films."""
    if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
        return ['"programme" must be a list']
    bad = []
    for x in items:
        name = f'"{x.get("name") or "?"}" in the programme'
        say = lambda text: bad.append(f'{name}: {text}')
        if not isinstance(x.get('name'), str) or not x['name'].strip():
            say('needs a "name"')
        if ('from' in x) != ('to' in x) or any(not isinstance(x[k], str) or not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', x[k]) for k in ('from', 'to') if k in x):
            say('"from" and "to" are two times, like 21:00')
        elif 'from' in x and x['from'] == x['to']:
            say('"from" and "to" are the same time')
        if 'days' in x and (not isinstance(x['days'], list) or not x['days'] or any(d not in DAYS for d in x['days'])):
            say(f'"days" are {", ".join(DAYS)}')
        if 'dates' in x and not good_dates(x['dates']):
            say('"dates" are two dates, like 12-01 and 12-31, or 2027-01-16 and 2027-01-17')
        if 'titles' in x and (not isinstance(x['titles'], list) or not all(isinstance(t, str) for t in x['titles'])):
            say('"titles" is a list of titles')
        if any(not isinstance(x.get(k, False), bool) for k in ('only', 'in_order')):
            say('"only" and "in_order" are true or false')
        words = {k: v for k, v in x.items() if k not in WORDS}
        if not words and not x.get('titles'):
            say('says no films: give titles, genres or other words of a rule')
        if x.get('in_order') and (not x.get('titles') or words or not any(k in x for k in WHEN)):
            say('a marathon needs "titles" and a time, and no other words')
        bad += [f'{name}: {p}' for p in check_words(words)]
    return bad


def good_dates(dates):
    if not isinstance(dates, list) or len(dates) != 2 or not all(isinstance(d, str) for d in dates) or len(dates[0]) != len(dates[1]):
        return False
    try:
        for d in dates:
            dt.date.fromisoformat(d if len(d) == 10 else '2000-' + d)
    except ValueError:
        return False
    return len(dates[0]) in (5, 10) and (len(dates[0]) == 5 or dates[0] <= dates[1])


def active(item, at):
    """Is the item on at this moment? The night after a day still belongs to that day."""
    now = dt.datetime.fromtimestamp(at / 1000)
    clock, day = now.strftime('%H:%M'), now.date()
    if 'from' in item:
        first, last = item['from'], item['to']
        if first < last:
            if not first <= clock < last:
                return False
        elif clock < last:
            day -= dt.timedelta(days=1)
        elif clock < first:
            return False
    if 'spans' in item and not any(first <= day <= last for first, last in item['spans']):  # a holiday, see seasons.py
        return False
    if 'days' in item and DAYS[day.weekday()] not in item['days']:
        return False
    if 'dates' in item:
        first, last = item['dates']
        text = day.isoformat() if len(first) == 10 else day.strftime('%m-%d')
        return first <= text <= last if first <= last else text >= first or text <= last
    return True


def shown(x):
    return x['type'] in ('content', 'custom')


def pieces(lineup, grid):
    """Film id -> the film with the breaks inside it, and a last break until the next round start time."""
    out, i = {}, 0
    while i < len(lineup):
        if not shown(lineup[i]) or lineup[i].get('startOffsetMs'):
            i += 1
            continue
        film, end, j = lineup[i]['id'], i, i + 1
        while j < len(lineup) and (not shown(lineup[j]) or lineup[j]['id'] == film and lineup[j].get('startOffsetMs')):
            if shown(lineup[j]):
                end = j
            j += 1
        piece = lineup[i:end + 1]
        rest = -sum(x['duration'] for x in piece) % grid
        out.setdefault(film, piece + ([{'type': 'flex', 'duration': rest}] if rest else []))
        i = j
    return out


def kept(lineup, start, now, until, films, grid):
    """(when it starts, the pieces) of the old schedule, from the film that is on now to the last one that starts before `until`.
    It ends sooner at a film the channel no longer has. Tunarr plays a schedule again when it ends, so this does too."""
    total = sum(x['duration'] for x in lineup)
    first = next((i for i, x in enumerate(lineup) if shown(x) and not x.get('startOffsetMs')), None)
    if not total or first is None or now < start:
        return None, []
    at = start + (now - start) // total * total - total + sum(x['duration'] for x in lineup[:first])
    turned, found, piece, begin = lineup[first:] + lineup[:first], [], [], at
    for x in turned * (3 + max(0, until - now) // total):
        if piece and shown(x) and not x.get('startOffsetMs'):
            if at > now:  # else it is over already
                found.append((begin, piece))
            piece, begin = [], at
            if at >= until:
                break
        piece.append(x)
        at += x['duration']
    out = []
    for begin, piece in found:
        if any(shown(x) and x['id'] not in films for x in piece):
            break
        out.append((begin, piece))
    if not out:
        return None, []
    # A film can follow the one before without a break, a few seconds off the round time. Tunarr drops the seconds of a channel's start,
    # which would move everything, so the schedule begins and ends on a round time and the seconds between are filled.
    (begin, first), (at, last) = out[0], out[-1]
    early, rest = begin % grid, -(at + sum(x['duration'] for x in last)) % grid
    found = [p for _, p in out]
    if rest:
        found[-1] = found[-1] + [{'type': 'flex', 'duration': rest}]
    if early:
        found[0] = [{'type': 'flex', 'duration': early}] + found[0]
    return begin - early, found


def plan(films, items, fits, start, end, gap, before, rng=random):
    """[(time, film)] from start to end. films: film -> length. fits: for every item, its films (in order for a marathon).
    gap: the shortest time before a film comes back. before: film -> when it was last on."""
    ahead = max(max(films.values()) + STEP, 8 * 60 * MINUTE)
    steps = range(start - start % STEP - DAY, end + max(gap, ahead) + 2 * STEP, STEP)
    table = [[active(x, t) for t in steps] for x in items]
    on = lambda i, at: table[i][(at - steps[0]) // STEP] if at < steps[-1] else False
    fits = [[f for f in fs if f in films] for fs in fits]
    sets = [set(fs) for fs in fits]
    only = {f: [i for i, x in enumerate(items) if x.get('only') and f in sets[i]] for f in films}
    frees = {f: [i for i, x in enumerate(items) if (x.get('only') or x.get('frees')) and f in sets[i]] for f in films}
    wanted = {f: [i for i, x in enumerate(items) if f in sets[i]] for f in films}
    # When every item begins, so films can end there; and marathons keep their films free before they begin
    begins = [[t for n, t in enumerate(steps) if n and table[i][n] and not table[i][n - 1]] for i in range(len(items))]
    changes = sorted({t for i, ts in enumerate(begins) if fits[i] for t in ts})
    soon = {f: sorted(t for i, x in enumerate(items) if x.get('in_order') and f in sets[i] for t in begins[i]) for f in films}
    # late[n]: how late, in steps, the best row of films ends that has n steps to fill
    sizes, late = {-(-d // STEP) for d in films.values()}, [0]
    for n in range(1, ahead // STEP + 2):
        late.append(min(late[n - d] if d <= n else d - n for d in sizes))
    last, count, out, now = dict(before), dict.fromkeys(films, 0), [], start
    marathon, played = [], set()
    # The days that were kept can end in the middle of a marathon
    newest = max((f for f in films if f in before and start - DAY < before[f]), key=lambda f: before[f], default=None)
    for i, x in enumerate(items):
        begun = max((t for t in begins[i] if t <= start), default=None)
        if x.get('in_order') and newest in sets[i] and begun is not None and begun - ahead <= before[newest]:
            played.add((i, begun))
            marathon = fits[i][fits[i].index(newest) + 1:]

    def put(film):
        nonlocal now
        out.append((now, film))
        last[film] = now
        count[film] += 1
        now += films[film]

    while now < end:
        if marathon:
            put(marathon.pop(0))
            continue
        live = [i for i in range(len(items)) if fits[i] and on(i, now)]
        for i in live:
            begun = max((t for t in begins[i] if t <= now), default=steps[0])
            if items[i].get('in_order') and (i, begun) not in played:
                played.add((i, begun))
                marathon = list(fits[i])
                break
        if marathon:
            continue
        allowed = [f for f in films if (not only[f] or any(on(i, now) for i in frees[f])) and not any(now < t <= now + gap for t in soon[f])]
        allowed = allowed or [f for f in films if not only[f]] or list(films)
        room = lambda f: now - last.get(f, float('-inf'))
        ready = [f for f in allowed if room(f) >= gap]
        change = next((t for t in changes if now < t <= now + ahead), None)

        def cost(f):
            """Lower is better: films seen least, ending when the next item begins, and not wanted for another time."""
            waste = 0
            if change:
                left = change - now - films[f]
                waste = -left if left < 0 else late[left // STEP] * STEP
            other = bool(wanted[f]) and not any(on(i, now) for i in wanted[f])
            return count[f] + max(0, waste - STEP) / (40 * MINUTE) + other + rng.random() / 2

        choice = next((c for c in ([f for f in ready if f in sets[i]] for i in live if not items[i].get('in_order')) if c), ready)
        put(min(choice, key=cost) if choice else max(allowed, key=room))
    return out


def report(items, fits, shows, films):
    """For every item: how many films it has, and how much of its time they fill."""
    out = []
    for x, fs in zip(items, fits):
        inside = [f for at, f in shows if active(x, at)]
        hit = sum(f in set(fs) for f in inside)
        out.append((x['name'], len([f for f in fs if f in films]), hit, len(inside)))
    return out
