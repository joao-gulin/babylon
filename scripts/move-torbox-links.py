#!/usr/bin/env python3
"""Move library links from the old TorBox folder (rclone) to Decypharr's folder, which has the files of every debrid service.
A link moves only when Decypharr has a file with the same name and the same size. Films listed in config/movies.json move too.
Usage: move-torbox-links.py            preview, changes nothing
       move-torbox-links.py --apply    move them; the old links are saved in backups/
       move-torbox-links.py --undo FILE"""
import collections, json, os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
OLD = '/srv/media/torbox/'; NEW = '/srv/media/decypharr/__all__/'; LIBRARY = ('/srv/media/shows', '/srv/media/movies')

def point(link, target):
    """Swap the link in one step, so a player never finds it missing"""
    part = link + '.part'
    if os.path.lexists(part): os.remove(part)
    os.symlink(target, part); os.replace(part, link)

def links(old=OLD, library=LIBRARY):
    for top in library:
        for folder, _, files in os.walk(top):
            for f in files:
                p = os.path.join(folder, f)
                if os.path.islink(p) and os.readlink(p).startswith(old): yield p, os.readlink(p)

def plain(name):
    """TorBox's own folder leaves out the & in names"""
    return name.replace('&', '')

def by_name(new=NEW):
    names = collections.defaultdict(list)
    for folder, _, files in os.walk(new):
        for f in files: names[plain(f)].append(os.path.join(folder, f))
    return names

def match(target, names, old=OLD, new=NEW):
    """The same file in Decypharr's folder, or None"""
    try: size = os.stat(target).st_size
    except OSError: return None
    words = set(target[len(old):].split('/'))
    same = [p for p in names.get(plain(os.path.basename(target)), []) if os.stat(p).st_size == size]
    # Of several copies, take the one with the most folders in common
    return max(same, key=lambda p: (p[len(new):] == target[len(old):], len(words & set(p[len(new):].split('/'))), p), default=None)

def main(args):
    if args[:1] == ['--undo'] and len(args) == 2:
        saved = json.load(open(args[1]))
        for link, target in saved['links'].items(): point(link, target)
        if saved.get('movies') is not None: json.dump(saved['movies'], open(ROOT + '/config/movies.json', 'w'), indent=1, ensure_ascii=False)
        return print(len(saved['links']), 'links put back')
    if args not in ([], ['--apply']): sys.exit(__doc__)
    names, found, lost = by_name(), {}, []
    old = dict(links())
    for link, target in sorted(old.items()):
        new = match(target, names)
        if new: found[link] = new
        else: lost.append(link)
    path = ROOT + '/config/movies.json'
    movies = json.load(open(path)) if os.path.exists(path) else None
    listed = {}
    for title, inside in (movies or {}).items():
        if os.path.isfile(NEW + inside): continue
        new = match(OLD + inside, names)
        if new: listed[title] = new[len(NEW):]
        else: lost.append(f'{title} (in config/movies.json)')
    for p in lost: print('NOT in Decypharr, left alone:', p)
    if args and (found or listed):
        os.makedirs(ROOT + '/backups', exist_ok=True)
        undo = f"{ROOT}/backups/torbox-links-{time.strftime('%Y-%m-%d-%H%M%S')}.json"
        with open(undo, 'x') as f: json.dump({'links': {k: old[k] for k in found}, 'movies': movies if listed else None}, f, indent=1, ensure_ascii=False)
        for link, new in found.items(): point(link, new)
        if listed:
            with open(path + '.part', 'w') as f: json.dump({**movies, **listed}, f, indent=1, ensure_ascii=False)
            os.replace(path + '.part', path)
        print('To undo: scripts/move-torbox-links.py --undo', undo)
    print(f"{len(found)} links and {len(listed)} listed films {'moved' if args else 'can move (add --apply)'}, {len(lost)} left alone")

if __name__ == '__main__': main(sys.argv[1:])
