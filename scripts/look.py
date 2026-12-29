#!/usr/bin/env python3
"""Look at what is really there, for people and for the assistant. Changes nothing.

  look.py files TITLE...        films and episodes with these words: the sound and subtitles in the file, when a channel has it next, and what that channel will play
  look.py channel NUMBER        play a channel for some seconds: how fast it starts, what arrives, and a sheet of six pictures

Both answer in JSON. files does not open the videos: it asks Jellyfin and Tunarr."""
import base64, json, os, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import channel as ch
import subtitles as su

MOST = 20
SECONDS = 9


def tracks(item):
    s = item.get('MediaStreams') or []
    video = next((x for x in s if x['Type'] == 'Video'), {})
    lang = lambda x: x.get('Language') or 'unknown'
    subs = [x for x in s if x['Type'] == 'Subtitle']
    return {'title': su.title(item), 'year': item.get('ProductionYear'), 'file': os.path.basename(item.get('Path') or ''),
            'video': ' '.join(str(x) for x in (video.get('Codec'), f'{video["Width"]}x{video["Height"]}' if video.get('Width') else None, video.get('VideoRangeType')) if x),
            'sound': [lang(x) for x in s if x['Type'] == 'Audio'],
            'subtitles_beside': [lang(x) for x in subs if x.get('IsExternal')],
            'subtitles_inside': [lang(x) + ('' if x.get('IsTextSubtitleStream') else ' (pictures)') for x in subs if not x.get('IsExternal')]}


def showings():
    """{Jellyfin id: (time, channel, id in Tunarr)} of the next time that each title is on"""
    out, now = {}, time.time() * 1000
    for c in ch.api('GET', '/channels'):
        p = ch.api('GET', f'/channels/{c["id"]}/programming')
        ids = {i: ((x.get('program') or {}).get('externalId') or '').replace('-', '') for i, x in (p.get('programs') or {}).items()}
        for t, i in ch.airings(p['lineup'], c['startTime']):
            if t > now and ids.get(i) and t < out.get(ids[i], (float('inf'),))[0]:
                out[ids[i]] = (t, c, i)
    return out


def plays(c, program, profiles, extraction):
    """What Tunarr picks for this title on this channel. Subtitles inside a file are picked too, but not drawn while the extraction is off."""
    rules = profiles.get(c.get('streamSelectionProfileId'))
    if not rules:
        return None
    r = ch.api('POST', '/stream-selection-profiles/preview', {'rules': rules, 'programId': program, 'channelId': c['id']})
    sound, sub = r.get('selectedAudioStream') or {}, r.get('selectedSubtitleStream')
    out = {'sound': sound.get('language'), 'subtitles': sub.get('language') if sub else None}
    if sub:
        out['subtitles_are_shown'] = sub.get('type') == 'external' or extraction
        if not out['subtitles_are_shown']:
            out['why_not'] = 'they are inside the file; a separate file is needed (scripts/subtitles.py gets them)'
    return out


def files(words):
    words = [w.lower() for w in ' '.join(words).split()]
    if not words:
        sys.exit('Give a part of the title')
    items = su.ask('/Items?Recursive=true&IncludeItemTypes=Movie,Episode&Fields=MediaStreams,Path')['Items']
    found = [i for i in items if all(w in f'{su.title(i)} {i["Name"]} {i.get("ProductionYear", "")}'.lower() for w in words)]
    found.sort(key=su.title)
    out, on = [], showings() if found else {}
    profiles = {p['uuid']: p['rules'] for p in ch.api('GET', '/stream-selection-profiles')} if found else {}
    extraction = bool(found) and ch.api('GET', '/ffmpeg-settings').get('enableSubtitleExtraction', False)
    for i in found[:MOST]:
        x, next_time = tracks(i), on.get(i['Id'].replace('-', ''))
        if next_time:
            t, c, program = next_time
            x['next'] = {'time': time.strftime('%Y-%m-%d %H:%M', time.localtime(t / 1000)), 'channel': c['number'], 'name': c['name'], 'plays': plays(c, program, profiles, extraction)}
        out.append(x)
    return {'found': len(found), 'files': out}


def sessions(c):
    return ch.api('GET', '/sessions').get(c['id']) or []


def watch(number):
    c = next((c for c in ch.api('GET', '/channels') if str(c['number']) == number), None) or sys.exit(f'There is no channel {number}')
    before = sessions(c)
    with tempfile.TemporaryDirectory() as d:
        clip, sheet, began, first, wrong = f'{d}/a.ts', f'{d}/s.jpg', time.time(), None, ''
        p = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', f'{ch.API.removesuffix("/api")}/stream/channels/{c["id"]}.m3u8', '-t', str(SECONDS), '-map', '0:v:0', '-map', '0:a:0?', '-c', 'copy', '-y', clip],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        try:
            while p.poll() is None and time.time() - began < 40:
                if first is None and os.path.exists(clip) and os.path.getsize(clip):
                    first = time.time() - began
                time.sleep(.1)
        finally:
            p.kill()
            wrong = p.communicate()[1]
            now = sessions(c)
            if not before and now and not sum(s.get('numConnections', 0) for s in now) > 1:
                try:
                    ch.api('DELETE', f'/channels/{c["id"]}/sessions')  # or it goes on encoding for nobody
                except SystemExit:
                    pass
        first = first or time.time() - began
        if not os.path.exists(clip) or not os.path.getsize(clip):
            sys.exit(f'{c["name"]} sent nothing in {time.time() - began:.0f} seconds. {wrong.strip()[-300:]}')
        streams = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_name,width,height,avg_frame_rate', '-of', 'json', clip], capture_output=True, text=True).stdout or '{}').get('streams', [])
        broken = subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-i', clip, '-vf', f'fps=6/{SECONDS},scale=480:-2,tile=3x2', '-frames:v', '1', '-q:v', '5', '-y', sheet], capture_output=True, text=True).stderr
        return {'channel': c['number'], 'name': c['name'], 'started_after_seconds': round(first, 1), 'was_running_already': bool(before),
                'streams': [' '.join(str(s[k]) for k in ('codec_name', 'width', 'height', 'avg_frame_rate') if s.get(k) not in (None, '0/0')) for s in streams],
                'errors': '\n'.join(filter(None, (wrong.strip()[-300:], broken.strip()[-300:]))) or None,
                'jpeg': base64.b64encode(open(sheet, 'rb').read()).decode() if os.path.exists(sheet) else None}


if __name__ == '__main__':
    if sys.argv[1:2] == ['files']:
        print(json.dumps(files(sys.argv[2:]), ensure_ascii=False))
    elif sys.argv[1:2] == ['channel'] and len(sys.argv) == 3:
        print(json.dumps(watch(sys.argv[2])))
    else:
        sys.exit(__doc__)
