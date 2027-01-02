#!/usr/bin/env python3
"""Subtitles from the video itself: the one inside it, or what Whisper hears in the sound, on this computer. It works beside subtitles.py, which gets the ones from OpenSubtitles.com.

  listen.py list        how many titles it would listen to, and which come first; changes nothing
  listen.py try [N]     listen to the next N titles and show some of the lines; changes no subtitle
  listen.py get [N]     do it for the next N titles, or go on for 40 minutes; the timer babylon-listen does this every hour

A title without a separate subtitle gets a copy of the one inside the video, when that is text in one of your languages. Channels do not show those inside.
Without one there, Whisper makes it: in the language that is spoken when you chose it in Setup > Subtitles, else translated to English. Whisper translates to nothing else.
A subtitle that Babylon got in the spoken language is often shortened. It gets the words and lines that were left out, where Whisper is sure of them. The rest, and all times, stay.
The subtitle as it was goes to backups/subtitles-before-listening/. Files that somebody else put there are never touched.

Copying needs only ffmpeg. Listening needs whisper.cpp (whisper-cli) with support for a graphics chip, and downloads a model of 1.1 GB the first time. It reads each video whole, one at a time, and waits while somebody watches."""
import bisect, difflib, hashlib, json, math, os, re, shutil, statistics, subprocess, sys, tempfile, time, urllib.request, wave
import automation, subtitles as su, timing

ROOT = su.ROOT
HEARD = f'{ROOT}/config/subtitles-heard.json'  # what was listened to
CACHE = f'{ROOT}/cache/listen'
BEFORE = f'{ROOT}/backups/subtitles-before-listening'
MODEL, VOICES = 'ggml-large-v3-q5_0.bin', 'ggml-silero-v5.1.2.bin'
FILES = {MODEL: ('https://huggingface.co/ggerganov/whisper.cpp/resolve/main/', 'd75795ecff3f83b5faa89d1900604ad8c780abd5739fae406de19f23ecd98ad1'),
         VOICES: ('https://huggingface.co/ggml-org/whisper-vad/resolve/main/', '29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf')}
RATE = 16000       # what Whisper takes
GAP = .4           # seconds of silence between the spoken pieces
LONGEST = 40 * 60  # no new title after this
TRIES = 3
SURE, ALIKE = .9, .5  # how sure Whisper must be to change a word, and from where two words are the same one written otherwise
SAME = .4          # so many words in common, or the subtitle is of something else
WIDE, LONG, PAUSE = 42, 6, .8  # a line in characters; a subtitle in seconds; a silence that ends one
SOUNDS = {'um', 'uh', 'uhm', 'umm', 'uhh', 'erm'}  # English only: "um" is a word in Portuguese
STUTTERS = {'i', 'a', 'the', 'we', 'you', 'he', 'she', 'it', 'they', 'my', 'your', 'to', 'and', 'of', 'in', "i'm", "it's"}


class NoWhisper(Exception):
    pass


# ---- the words
def plain(word):
    return re.sub(r"[^\w']", '', word.lower().replace('’', "'"))


def words(data, at):
    """[(word, start, end, how sure)] from Whisper's JSON. at() turns its seconds into those of the video."""
    # A letter can be split over two tokens, so the bytes are only read as text once they are together
    out = []
    for s in json.loads(data.decode('latin-1'), strict=False)['transcription']:
        tokens, line, inside = [t for t in s['tokens'] if not t['text'].startswith('[_')], [], False
        for t in tokens:
            begin, end = t['offsets']['from'] / 1000, t['offsets']['to'] / 1000
            if line and not t['text'].startswith(' '):
                line[-1] = [line[-1][0] + t['text'], line[-1][1], end, min(line[-1][3], t['p'])]
            else:
                line.append([t['text'], begin, end, t['p']])
        if not tokens or statistics.mean(t['p'] for t in tokens) < .35:
            continue  # noise that it took for words
        for w, a, b, p in line:
            w = w.encode('latin-1').decode('utf-8', 'replace').strip()
            inside = inside or w[:1] in ('[', '(')
            if w and not inside and re.search(r'\w', w):
                out.append((w, at(a), min(max(at(b, True), at(a)), at(a) + 2), p))
            inside = inside and w.rstrip('.,')[-1:] not in (']', ')')
    return out


def tidy(heard, language):
    """Easier to read: without um and uh, and without stutters. Slang stays."""
    if language != 'en':
        return heard
    out, capital = [], False
    for w, *rest in heard:
        if plain(w) in SOUNDS:
            capital = capital or w[0].isupper()
            continue
        if out and plain(w) in STUTTERS and plain(w) == plain(out[-1][0]) and not re.search(r'[.!?]$', out[-1][0]):
            continue
        out.append((w[0].upper() + w[1:] if capital else w, *rest))
        capital = False
    return out


def blocks(text):
    """[(start, end, text)] of a subtitle, without descriptions of sounds and names of speakers"""
    out = []
    for block in re.split(r'\n\s*\n', text):
        times = timing.spans(block)
        said = block.partition('-->')[2].partition('\n')[2]
        said = re.sub(r'<[^>]*>|\{[^}]*\}|\[[^\]]*\]|\([^)]*\)', ' ', said)
        said = re.sub(r"^(\s*-?)\s*[A-Z][A-Z .'0-9]+:", r'\1 ', said, flags=re.M)
        said = '\n'.join(' '.join(l.split()) for l in said.split('\n') if plain(l))
        if times and said:
            out.append((*times[0], said))
    return out


def lines(text):
    """[(start, end, words)] of what is said in a subtitle"""
    found = [(a, b, [w for w in re.sub(r'♪[^♪]*♪?|^-', ' ', said, flags=re.M).split() if plain(w)]) for a, b, said in blocks(text)]
    return [l for l in found if l[2]]


def merge(heard, old):
    """The lines of the old subtitle, with their times, and in them what was clearly heard otherwise. None when it is of something else.
    The old words win when they sound alike: people write "sittin'" and names right, and Whisper makes them "sitting" and something common.
    One word for another is left alone too: measured on two episodes, Whisper was wrong there more often than the subtitle."""
    book = [(n, w) for n, (_, _, said) in enumerate(old) for w in said]
    a, b = [plain(w) for _, w in book], [plain(h[0]) for h in heard]
    steps = difflib.SequenceMatcher(None, a, b, False).get_opcodes()
    if not a or not b or sum(i2 - i1 for what, i1, i2, _, _ in steps if what == 'equal') < SAME * min(len(a), len(b)):
        return None
    new, extra = [[] for _ in old], []
    firsts = [(heard[j1 + k][1], old[book[i1 + k][0]][0]) for what, i1, i2, j1, _ in steps if what == 'equal' for k in range(i2 - i1) if i1 + k == 0 or book[i1 + k - 1][0] != book[i1 + k][0]]
    shift = statistics.median(x - y for x, y in firsts) if firsts else 0
    for what, i1, i2, j1, j2 in steps:
        mine, theirs = heard[j1:j2], book[i1:i2]
        sure = bool(mine) and min(h[3] for h in mine) >= SURE and len(mine) < 4 * len({plain(h[0]) for h in mine})  # Whisper can get stuck on a word
        if what == 'replace' and sure and theirs[0][0] == theirs[-1][0] and len(theirs) < len(mine) <= 2 * len(theirs) + 1 and not re.search(r'\d', ' '.join(a[i1:i2])) \
                and difflib.SequenceMatcher(None, ''.join(a[i1:i2]), ''.join(b[j1:j2])).ratio() < ALIKE:
            end = re.search(r"[^\w']*$", theirs[-1][1])[0]
            said = [h[0] for h in mine]
            new[theirs[0][0]] += said[:-1] + [re.sub(r"[^\w']+$", '', said[-1]) + end]
            continue
        for n, w in theirs:
            new[n].append(w)
        if what == 'insert' and sure:
            begin, end = mine[0][1] - shift, mine[-1][2] - shift
            near = [n for n in {book[max(i1 - 1, 0)][0], book[min(i1, len(book) - 1)][0]} if begin > old[n][0] - .5 and end < old[n][1] + .5]
            if near and i1 and book[i1 - 1][0] == near[0] and len(' '.join(new[near[0]] + [h[0] for h in mine])) <= 2 * WIDE - 4:
                new[near[0]] += [h[0] for h in mine]
            elif len(mine) > 1 and not any(x < end and begin < y for x, y, _ in old):
                extra += [(w, x - shift, y - shift, p) for w, x, y, p in mine]  # a line that the old one left out
    return sorted([(x, y, ' '.join(w)) for (x, y, _), w in zip(old, new) if w] + group(extra))


def fold(text):
    """Over two lines when it is too wide for one"""
    gaps = [m.start() for m in re.finditer(' ', text)]
    if len(text) <= WIDE or not gaps or '\n' in text:
        return text
    at = min(gaps, key=lambda g: abs(g - len(text) / 2))
    return text[:at] + '\n' + text[at + 1:]


def group(said):
    """Words as lines: [(start, end, text)]"""
    groups = []
    for w in said:
        g = groups[-1] if groups else None
        size = len(' '.join(x[0] for x in g)) if g else 0
        if not g or w[1] - g[-1][2] > PAUSE or w[2] - g[0][1] > LONG or size + 1 + len(w[0]) > 2 * WIDE - 4 or (re.search(r'[.!?…]["\']?$', g[-1][0]) and size > 20):
            groups.append([])
        groups[-1].append(w)
    return [(g[0][1], g[-1][2], ' '.join(w[0] for w in g)) for g in groups]


def subtitle(found, exact=False):
    """Lines as the text of an .srt file. exact: the times are right already, also of lines that are there together"""
    out = []
    for n, (begin, end, text) in enumerate(found):
        after = found[n + 1][0] if n + 1 < len(found) else math.inf
        if not exact:
            end = min(max(end, begin + max(1, len(text) / 17)), max(after - .05, begin + .2))  # time to read it
        out.append(f'{n + 1}\n{clock(begin)} --> {clock(end)}\n{fold(text)}\n')
    return '\n'.join(out)


def clock(seconds):
    ms = round(seconds * 1000)
    return f'{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}'


# ---- the one inside the video
def inside(item, c):
    """(number among the subtitles inside, language) of the best text one, or None"""
    there = [s for s in item['MediaStreams'] if s['Type'] == 'Subtitle' and not s.get('IsExternal')]
    good = [(n, s) for n, s in enumerate(there) if s.get('IsTextSubtitleStream') and not s.get('IsForced') and not re.search('sign|song|forced|comment|translation only', s.get('Title') or '', re.I)]
    for l in c['languages']:
        fit = [(bool(s.get('IsHearingImpaired') or re.search(r'\bsdh\b|\bcc\b', s.get('Title') or '', re.I)), n) for n, s in good if su.three(s.get('Language') or '') == su.three(l)]
        if fit:
            return min(fit)[1], l
    return None


def copy(item, number):
    """Its text, or None when it is not of the whole video"""
    out, _ = run('timeout', '1800', 'ffmpeg', '-v', 'error', '-i', item['Path'], '-map', f'0:s:{number}', '-c:s', 'srt', '-f', 'srt', '-')
    text = subtitle(sorted(blocks(out)), True)
    return None if su.fits(text, (item.get('RunTimeTicks') or 0) / 6e8, item['Type']) else text


# ---- listening
def fetch():
    """The models, the first time"""
    for p in ('whisper-cli', 'whisper-vad-speech-segments'):
        if not shutil.which(p):
            raise NoWhisper(f'{p} is not installed. Babylon needs whisper.cpp to listen.')
    os.makedirs(CACHE, exist_ok=True)
    for name, (url, right) in FILES.items():
        path = f'{CACHE}/{name}'
        if os.path.exists(path):
            continue
        print(f'Downloading {name}…', flush=True)
        seen = hashlib.sha256()
        with urllib.request.urlopen(url + name, timeout=60) as r, open(path + '.part', 'wb') as f:
            while part := r.read(1 << 20):
                seen.update(part)
                f.write(part)
        if seen.hexdigest() != right:
            os.remove(path + '.part')
            sys.exit(f'{name} did not arrive as it should be. The next run tries again.')
        os.replace(path + '.part', path)


def run(*args, env=None):
    r = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, env=env)
    out, err = r.stdout.decode('utf-8', 'replace'), r.stderr.decode('utf-8', 'replace')
    if r.returncode:
        raise OSError(f'{args[args.index("timeout") + 2]} failed ({r.returncode}): {err.strip()[-200:]}')
    return out, err


def chip(log):
    """The settings that make Whisper use the best graphics chip, from what it says when it starts; None without one"""
    vulkan = re.findall(r'^ggml_vulkan: (\d+) = .*?uma: (\d)', log, re.M)
    if vulkan and not re.search('loaded CUDA backend|ggml_cuda', log):
        return {'GGML_VK_VISIBLE_DEVICES': min(vulkan, key=lambda v: v[1])[0]}  # uma 0: a card with its own memory
    return {} if vulkan or re.search(r'loaded (?!CPU|BLAS|RPC)\w+ backend|ggml_cuda', log) else None


def pack(source, target, spoken):
    """Only the spoken pieces, with short silences between them. Returns at(seconds there, is it an end) = seconds in the video.
    Whisper makes things up in long silences, and its own way to skip them gives times that are far off."""
    pieces = []
    for a, b in spoken:
        a, b = max(a - .15, 0), b + .15
        if pieces and a - pieces[-1][1] < GAP:
            pieces[-1][1] = b
        else:
            pieces.append([a, b])
    starts, now = [], 0.
    with wave.open(source) as i, wave.open(target, 'wb') as o:
        o.setparams(i.getparams())
        for p in pieces:
            i.setpos(min(round(p[0] * RATE), i.getnframes()))
            data = i.readframes(round((p[1] - p[0]) * RATE))
            p[1] = p[0] + len(data) / 2 / RATE
            starts.append(now)
            o.writeframes(data + bytes(2 * round(GAP * RATE)))
            now += p[1] - p[0] + GAP

    def at(t, end=False):
        n = max(bisect.bisect(starts, t) - 1, 0)
        a, b = pieces[n]
        if not end and t - starts[n] > b - a and n + 1 < len(pieces):
            return pieces[n + 1][0]  # a word that begins in the silence belongs to what follows
        return min(a + max(t - starts[n], 0), b)
    return at


def hear(item, track, language, translate):
    """(the language, the words). language None: Whisper finds out."""
    fetch()
    with tempfile.TemporaryDirectory(dir=CACHE) as d:
        run('timeout', '1800', 'ffmpeg', '-v', 'error', '-i', item['Path'], '-map', f'0:a:{track}', '-ac', '1', '-ar', str(RATE), '-c:a', 'pcm_s16le', f'{d}/all.wav')
        out, log = run('timeout', '600', 'whisper-vad-speech-segments', '-vm', f'{CACHE}/{VOICES}', '-f', f'{d}/all.wav')
        graphics = chip(log)
        if graphics is None:
            raise NoWhisper('Whisper finds no graphics chip, and the processor alone is too slow. Install whisper.cpp with support for Vulkan or CUDA (on Arch: the package ggml-vulkan).')
        spoken = [(float(a) / 100, float(b) / 100) for a, b in re.findall(r'start = ([\d.]+), end = ([\d.]+)', out)]
        if not spoken:
            return language, []
        at = pack(f'{d}/all.wav', f'{d}/spoken.wav', spoken)
        # the limit comes after cool-run.sh, which can wait long for another heavy job
        run(f'{ROOT}/scripts/cool-run.sh', 'timeout', '1800', 'whisper-cli', '-m', f'{CACHE}/{MODEL}', '-f', f'{d}/spoken.wav', '-l', language or 'auto', *(['-tr'] if translate else []), '-mc', '0', '-sns', '-np', '-ojf', '-of', f'{d}/out',
            env={**graphics, **os.environ})
        with open(f'{d}/out.json', 'rb') as f:
            data = f.read()
        return json.loads(data.decode('latin-1'), strict=False)['result']['language'], words(data, at)


# ---- which titles
def sound(item, c):
    """(number of the sound track, language from the settings or None when unknown, whether to translate it to English), or None when it cannot help"""
    tracks = [su.three(s.get('Language') or 'und') for s in item['MediaStreams'] if s['Type'] == 'Audio']
    no = {su.three(l) for l in c.get('not_for', [])}
    for l in c['languages']:
        if su.three(l) in tracks and su.three(l) not in no:
            return tracks.index(su.three(l)), l, False
    if 'und' in tracks:
        return tracks.index('und'), None, False
    return (0, 'en', True) if tracks and not set(tracks) <= no and 'en' in c['languages'] else None


def job(item, c, heard):
    """'copy', 'new', 'better' or None"""
    path = item.get('Path')
    if not path or not item.get('MediaStreams') or 'said' in heard.get(path, {}) or heard.get(path, {}).get('failed', 0) >= TRIES:
        return None
    what, has, mine = sound(item, c), su.rank(item, c), c['done'].get(path, {})
    tongues = {su.three(s.get('Language') or 'und') for s in item['MediaStreams'] if s['Type'] == 'Audio'}
    if has == len(c['languages']) and inside(item, c) and not (tongues and tongues <= {su.three(l) for l in c.get('not_for', [])}):
        return 'copy'
    if not what:
        return None
    if has == len(c['languages']):
        return 'new' if path in c['done'] or 'downloads' not in c else None  # OpenSubtitles.com first
    ours = mine.get('language') == c['languages'][has] and os.path.exists(su.beside(path, mine['language']))
    return 'better' if ours and mine['language'] == what[1] and not what[2] else None


def waiting(c, heard):
    items = su.ask('/Items?Recursive=true&IncludeItemTypes=Movie,Episode&Fields=MediaStreams,Path')['Items']
    left, when = [(j, i) for i in items for j in [job(i, c, heard)] if j], su.soonest()
    return sorted(left, key=lambda x: (('copy', 'new', 'better').index(x[0]), when.get(x[1]['Id'].replace('-', ''), math.inf), su.title(x[1])))


def watched():
    return bool(automation.viewers()) or any(s.get('NowPlayingItem') for s in su.ask('/Sessions'))


def one(item, kind, c):
    """(the language, the subtitle or None, what was done)"""
    if kind == 'copy':
        number, language = inside(item, c)
        text = copy(item, number)
        if text or not sound(item, c):
            return language, text, 'copied from inside the video' if text else 'the one inside the video is not complete'
    track, language, translate = sound(item, c)
    spoken, said = hear(item, track, language and language.split('-')[0], translate)
    if not language:
        language = next((l for l in c['languages'] if l.split('-')[0] == spoken), None)
        if spoken in {l.split('-')[0] for l in c.get('not_for', [])}:
            return None, None, f'is in {su.NAMES.get(spoken, spoken)}, which needs none'
        if not language:
            if 'en' not in c['languages']:
                return None, None, f'is in {su.NAMES.get(spoken, spoken)}, which is not one of your languages'
            language, translate = 'en', True
            said = hear(item, track, spoken, True)[1]
    said = tidy(said, language.split('-')[0])
    if len(said) < 5:
        return language, None, 'hardly anything is said'
    if kind != 'better':
        return language, subtitle(group(said)), 'translated to English' if translate else 'made from the sound'
    with open(su.beside(item['Path'], language), encoding='utf-8') as f:
        both = merge(said, [(a, b, [w for w in l if plain(w) not in SOUNDS or language != 'en']) for a, b, l in lines(f.read())])
    return language, subtitle(both or group(said)), 'now has the words that were left out' if both else 'had the subtitle of something else, so it was made from the sound'


def save(item, kind, language, text):
    path = su.beside(item['Path'], language)
    if kind == 'better':
        old = BEFORE + path
        os.makedirs(os.path.dirname(old), exist_ok=True)
        shutil.copy2(path, old)
    elif os.path.exists(path):
        return False  # it came while this was listening
    su.write(path, text)
    return True


def get(count, trying=False):
    lock = open(HEARD + '.lock', 'w')
    try:
        su.fcntl.flock(lock, su.fcntl.LOCK_EX | su.fcntl.LOCK_NB)
    except OSError:
        return print('It is running already')
    if not shutil.which('ffmpeg'):
        sys.exit('ffmpeg is not installed')
    c, heard, end, new, failed = su.settings(), su.read(HEARD), time.time() + LONGEST, 0, 0
    problem = None
    for kind, item in waiting(c, heard)[:count]:
        if time.time() > end:
            break
        if watched():
            print('Somebody is watching, so the rest waits for the next run')
            break
        path, began = item['Path'], time.time()
        try:
            language, text, said = one(item, kind, c)
            if text and not trying and not save(item, kind, language, text):
                said = 'got a subtitle in the meantime'
        except NoWhisper as e:
            problem = str(e)
            break
        except (OSError, ValueError, KeyError) as e:
            print(f'{su.title(item)}: {e}', flush=True)
            if not trying:
                heard[path] = {'failed': heard.get(path, {}).get('failed', 0) + 1}
                su.keep(HEARD, heard)
            failed += 1
            if failed == 3:
                problem = 'Three times in a row. The next run goes on from here.'
                break
            continue
        failed = 0
        print(f'{su.title(item)}: {language or ""} {said} ({time.time() - began:.0f} s)', flush=True)
        if trying:
            print('\n'.join((text or '').split('\n')[:60]))
            continue
        heard[path] = {'said': said, 'time': int(time.time())}
        su.keep(HEARD, heard)
        if text and kind != 'better':
            new += 1
            try:
                su.ask(f'/Items/{item["Id"]}/Refresh?metadataRefreshMode=Default&imageRefreshMode=None', 'POST')
            except OSError:
                pass  # Jellyfin finds it at its next scan
    if new:
        su.tell_tunarr()
    if problem:
        sys.exit(problem)


def main(args):
    if args == ['list']:
        left = waiting(su.settings(), su.read(HEARD))
        print(f'{sum(k == "copy" for k, _ in left)} to copy from inside the video, {sum(k == "new" for k, _ in left)} to make from the sound, and {sum(k == "better" for k, _ in left)} to make more exact')
        for kind, i in left[:10]:
            print(f'  {kind:7} {su.title(i)}')
    elif args[:1] in (['try'], ['get']) and len(args) < 3 and all(a.isdigit() for a in args[1:]):
        get(int(args[1]) if args[1:] else 1 if args[0] == 'try' else None, args[0] == 'try')
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
