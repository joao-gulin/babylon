"""Is what is on a channel right? Looks at the schedule Tunarr will really play, and changes nothing. Used by channel.py check, build and continue."""
import collections

HOUR = 3600000
LATE = 15000  # a film may follow the one before without a break, a few seconds off the round time
QUARTER = HOUR // 4
LONG_BREAK = 30


def measure(lineup, titles, start, now, every, wanted=0, missing=()):
    """What comes on one channel from now until its schedule ends. titles: id -> title. missing: the ids that cannot be played. wanted: hours before a film may come back, 0 when that does not matter."""
    total = sum(x['duration'] for x in lineup)
    if not total:
        return {'programmes': 0, 'problems': ['Its schedule is empty']}
    begin = start + max(0, (now - start) // total) * total  # Tunarr plays the schedule again when it ends
    at, rest, breaks, shown, clips, lead = begin, 0, [], [], None, {}  # lead: when the clip straight before a programme began
    for x in lineup:
        if x['type'] in ('content', 'custom'):
            breaks.append((rest, at))
            rest = 0
            if not x.get('startOffsetMs'):
                shown.append((at, x['id']))
                lead[at] = clips
            clips = None
        else:
            rest += x['duration']
            clips = (at if clips is None else clips) if x['type'] == 'filler' and x.get('fillerType') == 'pre' else None
        at += x['duration']
    breaks.append((rest, at))
    title = lambda i: titles.get(i) or 'A programme Tunarr no longer knows'
    last, gaps, coming = {}, [], [(t, i) for t, i in shown if t >= now]
    for t, i in shown:
        if t >= now and i in last:
            gaps.append((t - last[i], t, i))
        last[i] = t
    round_time = lambda t: t is not None and any(not LATE < t % e < e - LATE for e in (every, QUARTER))
    off = [t for t, _ in coming if not round_time(t) and not round_time(lead[t])]
    longest = max((b for b, end in breaks if end > now), default=0) / 60000
    gone = {i for _, i in coming if i not in titles or i in missing}
    out = {'planned_until': at, 'programmes': len(coming), 'titles': len({i for _, i in coming}), 'off_time': len(off), 'longest_break_minutes': round(longest), 'problems': []}
    if gaps:
        gap, when, i = min(gaps)
        out['shortest_gap'] = {'hours': round(gap / HOUR, 1), 'title': title(i), 'at': when}
        early = {i for g, _, i in gaps if g < (wanted - .5) * HOUR}
        if early:
            out['problems'].append(f'{len(early)} titles come back before {wanted:g} hours. The first: {title(i)}, after {gap / HOUR:.0f}')
    if len(off) > len(coming) / 10:
        seconds = collections.Counter(round(min((r for e in (every, QUARTER) for r in (t % e, t % e - e)), key=abs) / 1000) for t in off).most_common(1)[0][0]
        out['problems'].append(f'{len(off)} of {len(coming)} programmes do not start on a round time, mostly {abs(seconds)} seconds too {"late" if seconds > 0 else "early"}')
    if longest > LONG_BREAK:
        out['problems'].append(f'A break of {longest:.0f} minutes')
    if gone:
        out['problems'].append(f'{len(gone)} titles are missing in Jellyfin, so they will probably show an error screen. The first: {title(next(i for _, i in coming if i in gone))}')
    return out


def shared(films):
    """films: channel name -> {film id: title}. The films that are on more than one of these channels."""
    where = collections.defaultdict(list)
    for channel, mine in films.items():
        for i, title in mine.items():
            where[i].append((channel, title))
    return [{'title': on[0][1], 'channels': [c for c, _ in on]} for on in where.values() if len(on) > 1]


def line(m):
    """One measurement in words"""
    gap = m.get('shortest_gap')
    return ', '.join([f'{m["programmes"]} programmes of {m["titles"]} titles' if m['programmes'] else 'nothing planned', *([f'shortest time to a repeat {gap["hours"]:g} hours'] if gap else []),
                      *([f'{m["off_time"]} not on a round time'] if m.get('off_time') else [])])
