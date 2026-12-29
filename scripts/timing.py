"""Puts a downloaded subtitle in time with the video. It was often made for another release: some seconds off, and by another amount after each advertising break.

Many videos have a subtitle inside, perhaps in another language or as pictures. When its lines come and go shows when somebody speaks. Only that rhythm is compared, not the words."""
import json, os, re, subprocess

PROGRAM = os.path.join(os.path.dirname(os.path.realpath(__file__)), '../config/.program')  # the app writes where it is, and its size
TICK = .1       # seconds
REACH = 60      # how far off a line may be, in seconds
STEP = 10       # another shift from here on must bring this many more lines in time
FITS = .2       # measured: subtitles of another episode reach .13, the right ones .23 to 1
FITS_THERE = .34  # and of the lines in those pieces
FITS_FILM = .38  # with only pieces to compare, those of another film reach .30, the right ones mostly .43 to 1
SPEEDS = (1, 24 / 23.976, 23.976 / 24, 25 / 23.976, 23.976 / 25, 25 / 24, 24 / 25)  # made for a copy that runs faster or slower
CLOSE = (1, 1, .7, .4, .2)  # what a line counts that is so many ticks beside one inside the video
TIME = re.compile(r'(\d+):(\d\d):(\d\d)[,.](\d{3})')


def spans(text):
    """[(start, end)] of the lines, in seconds"""
    found = [[int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000 for h, m, s, ms in TIME.findall(l)] for l in text.split('\n') if '-->' in l]
    return [tuple(x) for x in found if len(x) == 2]


def pieces(minutes, count=5, length=60):
    """Where to look in a film, which is too large to read whole"""
    return [(minutes * 60 * (n + .5) / count, length) for n in range(count)]


def inside(path, windows=None):
    """The subtitles inside the video, each as [(start, end)]. Reads the whole video, or only the windows [(start, length)]."""
    where = ['-read_intervals', ','.join(f'{a:.0f}%{a + n:.0f}' for a, n in windows)] if windows else []
    r = subprocess.run(['timeout', '300', 'ffprobe', '-v', 'error', '-select_streams', 's', *where, '-show_entries', 'packet=stream_index,pts_time,duration_time,size:format=start_time', '-of', 'json', path],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise OSError(f'the video could not be read ({r.returncode})')
    try:
        found = json.loads(r.stdout)
    except ValueError:
        raise OSError('the video could not be read') from None
    tracks, zero = {}, float(found.get('format', {}).get('start_time') or 0)
    for p in found.get('packets', []):
        if 'pts_time' in p:
            tracks.setdefault(p['stream_index'], set()).add((float(p['pts_time']) - zero, float(p.get('duration_time') or 0), int(p['size'])))
    out = []
    for packets in map(sorted, tracks.values()):
        # Pictures have no length: a small packet takes them away again
        ends = [b[0] for b in packets[1:]] + [packets[-1][0] + 3]
        out.append([(a, a + long if long else end) for (a, long, size), end in zip(packets, ends) if long or size > 100])
    return out


def near(times, size):
    """How close each moment is to one of the times, from 0 to 1"""
    out = [0.] * size
    for t in times:
        at = round(t / TICK)
        for d in range(1 - len(CLOSE), len(CLOSE)):
            if 0 <= at + d < size:
                out[at + d] = max(out[at + d], CLOSE[abs(d)])
    return out


def follow(lines, track, part=1):
    """(how well it fits, the shift of each line in ticks). 0 is what any subtitle reaches by chance, 1 is perfect.
    part: how much of the video the track is from. Only with all of it can the shift change on the way."""
    reach = round(REACH / TICK)
    pad, size = reach + 10, round(max(max(b for _, b in lines), track[-1][1]) / TICK) + 2 * reach + 20
    begin, end = near([a + pad * TICK for a, _ in track], size), near([b + pad * TICK for _, b in track], size)
    best, back = [0.] * (2 * reach + 1), []
    for a, b in lines:
        i, j = round(a / TICK) + pad - reach, round(b / TICK) + pad - reach
        if part < 1 and not any(begin[i:i + 2 * reach + 1]) and not any(end[j:j + 2 * reach + 1]):
            back.append((0, [False] * len(best)))  # between the pieces of a film
            continue
        top = max(best)
        least = top - STEP if part == 1 else -1
        back.append((best.index(top), [x < least for x in best]))
        best = [max(x, least) + (s + e) / 2 for x, s, e in zip(best, begin[i:i + 2 * reach + 1], end[j:j + 2 * reach + 1])]
    at, shifts = best.index(max(best)), []
    for jump, jumped in reversed(back):
        shifts.insert(0, at - reach)
        at = jump if jumped[at] else at
    chance = (sum(begin) + sum(end)) / 2 / (size - 2 * pad) / part
    return (max(best) / len(lines) / part - chance) / max(1 - chance, .01), shifts


def split(track):
    """The pieces of a film that were read"""
    out = [[track[0]]]
    for l in track[1:]:
        if l[0] - out[-1][-1][0] > 120:
            out.append([])
        out[-1].append(l)
    return out


def share(lines, track, shift):
    """follow() over a film thinks that its lines are spread evenly. The same measure, for only those in the pieces: (fit, how many there are)"""
    size = round(max(max(b for _, b in lines) + REACH, track[-1][1]) / TICK) + 50
    begin, end, parts = near([a for a, _ in track], size), near([b for _, b in track], size), split(track)
    chance = (sum(begin) + sum(end)) / 2 / (sum(p[-1][0] + 3 - p[0][0] for p in parts) / TICK)
    there = [(a + shift * TICK, b + shift * TICK) for a, b in lines]
    there = [l for l in there if any(p[0][0] - .5 <= l[0] <= p[-1][0] + 3 for p in parts)]
    got = sum(begin[max(round(a / TICK), 0)] + end[max(round(b / TICK), 0)] for a, b in there) / 2
    return (got / max(len(there), 1) - chance) / max(1 - chance, .01), len(there)


def steady(lines, track, shift):
    """Whether every piece of a film agrees with the shift, and there are enough of them. In another cut, only some agree."""
    compared, moved = 0, [(a + shift * TICK, b + shift * TICK) for a, b in lines]
    for piece in split(track):
        there = [l for l in moved if piece[0][0] - 10 < l[0] < piece[-1][1] + 10]
        if len(piece) < 6 or len(there) < 6:
            continue
        begin = near([a - piece[0][0] + 30 for a, _ in piece], round((piece[-1][1] - piece[0][0] + 60) / TICK))
        got = {d: sum(begin[at] for a, _ in there for at in [round((a - piece[0][0] + 30) / TICK) + d] if 0 <= at < len(begin)) for d in range(-100, 101)}
        if max(got.values()) > 1.5 * max(got[d] for d in range(-4, 5)) + 1:
            return False
        compared += 1
    return compared >= 3


def in_a_pause(lines, shifts):
    """The shift changes in a pause that has room for it, not one line beside it"""
    n = 1
    while n < len(shifts):
        back = (shifts[n - 1] - shifts[n]) * TICK
        if back > 0 and 0 <= lines[n][0] - lines[n - 1][0] <= back:
            room = [m for m in range(max(n - 15, 1), min(n + 15, len(shifts))) if lines[m][0] - lines[m - 1][0] > back]
            if room:
                m, old, new = min(room, key=lambda m: abs(m - n)), shifts[n - 1], shifts[n]
                shifts[min(m, n):max(m, n)] = [new if m < n else old] * abs(m - n)
                n = max(m, n)
        n += 1


def in_time(text, tracks, part=1):
    """(the text with its lines in time, what was done) or None when it fits to none of the tracks.
    The app does the same steps (app/src-tauri/src/timing.rs) with much less work. Without it they are done here."""
    try:
        with open(PROGRAM) as f:
            size, path = f.read().split(' ', 1)
        if os.path.getsize(path) == int(size):  # an older one would open a window
            r = subprocess.run([path, '--timing'], input=json.dumps({'text': text, 'tracks': tracks, 'part': part}), capture_output=True, text=True, timeout=60)
            if r.returncode == 0:
                found = json.loads(r.stdout)
                return tuple(found) if found else None
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return steps(text, tracks, part)


def steps(text, tracks, part=1):
    lines = spans(text)
    # Some videos have a track with the lines of a whole season
    tracks = [t for t in tracks if len(t) >= 20 * part and len(t) < 4 * len(lines)][:12]
    if len(lines) < 5 or not tracks:
        return None
    fit, shifts, track = max((*follow(lines, t, part), t) for t in tracks)
    speed, least = 1, FITS if part == 1 else FITS_FILM
    if fit < least or part < 1:  # a small difference in speed only shows over a whole film
        fit, shifts, speed = max((*follow([(a * s, b * s) for a, b in lines], track, part), s) for s in SPEEDS)
    if fit < least:
        return None
    faster = [(a * speed, b * speed) for a, b in lines]
    if part < 1:
        fit, there = share(faster, track, shifts[0])
        if fit < FITS_THERE or there < 20 or not steady(faster, track, shifts[0]):
            return None
    elif fit < .5 and fit - max(follow([(a + d, b + d) for a, b in faster], track)[0] for d in (130, 260)) < .08:
        return None  # times in whole seconds fit almost as well at a place where they cannot be right
    in_a_pause(faster, shifts)
    changes = [(n, s) for n, s in enumerate(shifts) if not n or s != shifts[n - 1]]
    said = ', then '.join(f'{s * TICK:+.1f} s' for _, s in changes) + (f', speed {speed:.3f}' if speed != 1 else '')
    if speed == 1 and all(abs(s) < 2 for s in shifts):
        return text, 'was in time'
    new = [[max(x * speed + s * TICK, 0) for x in l] for l, s in zip(lines, shifts)]
    for n, (a, b) in enumerate(zip(new, new[1:])):
        if shifts[n] != shifts[n + 1] and a[1] > b[0] > a[0]:
            a[1] = b[0]  # where the shift changes, two lines could be there at once
    new, out = iter(new), []
    for l in text.split('\n'):
        if '-->' in l and len(TIME.findall(l)) == 2:
            l = ' --> '.join(f'{x // 3600000:02}:{x // 60000 % 60:02}:{x // 1000 % 60:02},{x % 1000:03}' for x in (round(x * 1000) for x in next(new)))
        out.append(l)
    return '\n'.join(out), said
