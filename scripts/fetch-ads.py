#!/usr/bin/env python3
"""Pick and download already-cut US TV commercials from the Internet Archive.
Usage: fetch-ads.py PER_DECADE. Finished files are skipped, so it can be rerun."""
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.realpath(__file__)))
import json, os, re, sys, random, hashlib, urllib.request, urllib.parse, concurrent.futures as cf
P=ROOT+'/commercials'; N=int(sys.argv[1])
SRC=['2000VariousCommercials','2001VariousCommercials','2002variouscommercials','2003variouscomercials','2005variouscommercials','2007VariousCommercials','2009VariousCommercials',
     '2010VariousCommercials','2011VariousCommercials','2012VariousCommercials','2013_USA_TV_Commercials','2014VariousCommercials']
BAD=re.compile(r'bad (video|audio)|low audio|\bdup|promo|bumper|\bident|news|clip|intro|credits|incomplete|partial|cut off|japan',re.I)
VID=('.mp4','.mkv','.mpg','.avi','.mov')
def get(u,t=60): return urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'tv-filler-script/1.0'}),timeout=t)
def listing(i):
    out=[]; seen=set()
    for f in json.load(get(f'https://archive.org/metadata/{i}')).get('files',[]):
        n=f['name']; m=re.match(r'\s*((?:19|20)\d\d)',n)
        try: L=float(f.get('length',0))
        except ValueError: continue
        if f.get('source')!='original' or not n.lower().endswith(VID) or not m or not 2000<=int(m[1])<=2019: continue
        if 'commercial' not in n.lower() or BAD.search(n) or not 10<=L<=120 or int(f.get('size',0))>150e6: continue
        k=re.sub(r'[^a-z]','',n.lower())
        if k in seen: continue
        seen.add(k); out.append(dict(item=i,name=n,year=int(m[1]),length=L,size=int(f['size']),md5=f.get('md5')))
    return out
with cf.ThreadPoolExecutor(6) as ex: lists=list(ex.map(listing,SRC))
random.seed(7); pick=[]
for lo in (2000,2010):
    ls=[[c for c in l if lo<=c['year']<lo+10] for l in lists]
    for l in ls: random.shuffle(l)
    print(f'{lo}s available:',sum(map(len,ls)))
    got=[]
    while len(got)<N and any(ls):
        for l in ls:
            if l and len(got)<N: got.append(l.pop())
    pick+=got
def dl(c):
    ext=os.path.splitext(c['name'])[1].lower(); c['url']=f"https://archive.org/download/{c['item']}/{urllib.parse.quote(c['name'])}"
    c['id']=hashlib.sha1(c['url'].encode()).hexdigest()[:10]; c['raw']=f"{P}/raw/{c['id']}{ext}"
    if os.path.exists(c['raw']): return c
    for t in range(3):
        try:
            h=hashlib.md5()
            with get(c['url'],120) as r, open(c['raw']+'.part','wb') as o:
                while b:=r.read(1<<20): o.write(b); h.update(b)
            if c['md5'] and h.hexdigest()!=c['md5']: raise IOError('checksum mismatch')
            os.replace(c['raw']+'.part',c['raw']); return c
        except Exception as e: err=e
    print('FAILED',c['name'],err,flush=True)
pick.sort(key=lambda c:c['size'])   # small files first, so usable clips arrive early
print('downloading',len(pick),'clips,',round(sum(c['size'] for c in pick)/1e9,2),'GB',flush=True)
ok=[]
with cf.ThreadPoolExecutor(4) as ex:
    for f in cf.as_completed([ex.submit(dl,c) for c in pick]):
        if f.result():
            ok.append(f.result()); json.dump(ok,open(f'{P}/sources.json.tmp','w'),indent=1); os.replace(f'{P}/sources.json.tmp',f'{P}/sources.json')
            if len(ok)%25==0: print(len(ok),'ready',flush=True)
print('downloaded',len(ok))
