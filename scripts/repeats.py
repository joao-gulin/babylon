"""Channels with shows: no episode comes back too soon. Tunarr picks episodes at random, so this changes which episode is on, never when something starts."""
import random

HOUR = 3600000


def is_programme(x):
    return x['type'] in ('content', 'custom')


def refit(block, episode, length):
    """This piece of the schedule (a programme with its breaks) with another episode. It stays as long as it was; the breaks take the difference.
    None when that would make the breaks much shorter or longer."""
    parts = [x for x in block if is_programme(x)]
    flex = sum(x['duration'] for x in block if x['type'] == 'flex')
    before = sum(x['duration'] for x in parts)
    room = flex - (length - before)
    if length != before and not max(60000, flex * .5) <= room <= flex + 240000:
        return None
    out, at, used, left = [], 0, 0, room
    flexes = [i for i, x in enumerate(block) if x['type'] == 'flex']
    for i, x in enumerate(block):
        x = dict(x)
        if is_programme(x):
            start = round(at / before * length)
            at += x['duration']
            x['id'], x['duration'] = episode, round(at / before * length) - start
            if 'startOffsetMs' in x or start:
                x['startOffsetMs'] = start
            if 'durationMs' in x:
                x['durationMs'] = x['duration']
        elif x['type'] == 'flex' and length != before:
            x['duration'] = left if i == flexes[-1] else round(x['duration'] / flex * room)
            left -= x['duration']
        out.append(x)
    return out


def spread(lineup, start, begin, shows, groups, gap, last, rng=random):
    """shows: show -> {episode id: length}. groups: lists of shows that can stand in for each other. last: episode id -> when it was on before.
    Every programme from begin on that comes back within gap gets another episode of its show, else another show of the group, else of the channel.
    Gives back the lineup and what happened."""
    show_of = {e: s for s, es in shows.items() for e in es}
    length = {e: d for es in shows.values() for e, d in es.items()}
    where = [i for i, x in enumerate(lineup) if is_programme(x) and not x.get('startOffsetMs')]
    times, at = [], start
    for x in lineup:
        times.append(at)
        at += x['duration']
    last, out = dict(last), lineup[:where[0]] if where else list(lineup)
    done = {'episodes': 0, 'shows': 0, 'too_soon': 0}
    on = [show_of.get(lineup[i]['id']) for i in where]
    for k, i in enumerate(where):
        block, t = lineup[i:where[k + 1] if k + 1 < len(where) else len(lineup)], times[i]
        now = block[0]['id']
        old = lambda e: t - last.get(e, float('-inf'))
        # Something else inside, or an episode nobody knows: leave it
        if t >= begin and old(now) < gap and on[k] and all(x['id'] == now for x in block if is_programme(x)):
            group = next((g for g in groups if on[k] in g), [])
            beside = {on[k - 1] if k else None, on[k + 1] if k + 1 < len(on) else None}
            others = lambda names: [e for s in names if s != on[k] and s not in beside for e in shows.get(s, {})]
            for names in (shows[on[k]], others(group), others([s for s in shows if s not in group])):
                fits = sorted((e for e in names if old(e) >= gap and refit(block, e, length[e])), key=lambda e: last.get(e, float('-inf')))
                if fits:
                    new = rng.choice(fits[:max(1, len(fits) // 3)])
                    break
            else:  # nothing is allowed: what was on longest ago
                new = min((e for e in shows[on[k]] if refit(block, e, length[e])), key=lambda e: last.get(e, float('-inf')), default=now)
                done['too_soon'] += 1
            if new != now:
                block, now = refit(block, new, length[new]), new
                done['episodes' if show_of[new] == on[k] else 'shows'] += 1
                on[k] = show_of[new]
        last[now] = t
        out += block
    return out, done
