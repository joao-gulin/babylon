#!/usr/bin/env python3
"""Link a folder from your debrid files into the library. Previews unless --apply is given.
Usage: link-show.py "Show (Year)" "/srv/media/decypharr/__all__/Folder" [more folders] [--apply]"""
import argparse, os, re, sys
VID={'.mkv','.mp4','.avi','.m4v','.ts','.mov','.webm'}; SUB={'.srt','.ass','.vtt','.sub'}
EP=re.compile(r'[Ss](\d{1,2})[ ._-]*[Ee](\d{1,3})(?:-?[Ee](\d{1,3}))?|(?<!\d)(\d{1,2})x(\d{2,3})(?!\d)')
a=argparse.ArgumentParser(); a.add_argument('show'); a.add_argument('src',nargs='+')
a.add_argument('--library',default='/srv/media/shows'); a.add_argument('--apply',action='store_true'); a=a.parse_args()
if not re.fullmatch(r'[^/]+ \(\d{4}\)',a.show): sys.exit('Name the show like "Show (2004)"')
plan={}; skipped=[]
for src in a.src:
    if not os.path.isdir(src): sys.exit(f'Not a folder: {src}')
    for d,_,fs in os.walk(os.path.abspath(src)):
        for f in sorted(fs):
            stem,ext=os.path.splitext(f); ext=ext.lower()
            if ext not in VID|SUB: continue
            m=EP.search(f)
            if not m or re.search(r'\bsample\b',f,re.I): skipped.append(f); continue
            s,e=int(m[1] or m[4]),int(m[2] or m[5]); tag=f'S{s:02}E{e:02}'+(f'-E{int(m[3]):02}' if m[3] else '')
            lang=re.search(r'\.([a-z]{2,3})$',stem) if ext in SUB else None
            dst=os.path.join(a.library,a.show,f'Season {s:02}',f'{a.show} - {tag}'+(f'.{lang[1]}' if lang else '')+ext)
            if dst in plan: skipped.append(f+'  (duplicate episode)'); continue
            plan[dst]=os.path.join(d,f)
n=0
for dst,src in sorted(plan.items()):
    if os.path.lexists(dst): print('exists ',dst); continue
    print('link   ',dst,'->',src); n+=1
    if a.apply: os.makedirs(os.path.dirname(dst),exist_ok=True); os.symlink(src,dst)
for f in skipped: print('skipped',f)
print(f"{n} links {'created' if a.apply else 'planned (add --apply to create)'}, {len(skipped)} skipped")
