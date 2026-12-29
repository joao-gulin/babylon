#!/usr/bin/env python3
"""Check, trim and normalise downloaded clips, drop duplicates, and make contact sheets.
Usage: process-ads.py   (rerunnable: finished clips are skipped)"""
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.realpath(__file__)))
import json, os, re, subprocess as sp, sys, concurrent.futures as cf
P=ROOT+'/commercials'
def run(*a): return sp.run(a,capture_output=True,text=True,errors='replace',stdin=sp.DEVNULL)
def spans(log,name): # [(start,end)] from blackdetect / silencedetect / freezedetect
    s=[float(x) for x in re.findall(name+r'_start: ?(-?[\d.]+)',log)]; e=[float(x) for x in re.findall(name+r'_end: ?(-?[\d.]+)',log)]
    return list(zip(s,e+[1e9]*(len(s)-len(e))))
def work(c):
    c=dict(c); out=f"{P}/ready/{c['year']//10*10}s/{re.sub(r'[^A-Za-z0-9]+',' ',os.path.splitext(c['name'])[0]).strip()} [{c['id']}].mp4"; c['out']=out
    def bad(r): c['reject']=r; return c
    j=json.loads(run('ffprobe','-v','error','-show_streams','-show_format','-of','json',c['raw']).stdout or '{}')
    v=[s for s in j.get('streams',[]) if s['codec_type']=='video']; a=[s for s in j.get('streams',[]) if s['codec_type']=='audio']
    if not v: return bad('no video')
    if not a: return bad('no audio')
    if v[0]['height']<360: return bad('low resolution')
    D=float(j['format']['duration'])
    log=run('ffmpeg','-hide_banner','-nostats','-threads','2','-i',c['raw'],'-map','0:v:0','-map','0:a:0','-vf','scale=320:-2,blackdetect=d=0.1:pix_th=0.12,freezedetect=n=0.001:d=4',
            '-af','silencedetect=n=-50dB:d=3,loudnorm=I=-23:TP=-2:LRA=11:print_format=json','-f','null','-')
    if log.returncode: return bad('decode error')
    log=log.stderr
    if len(re.findall(r'(?i)error while decoding|corrupt|invalid data',log))>5: return bad('damaged file')
    bl=spans(log,'black'); st=0.; en=D
    for s,e in bl:
        if s<=0.3: st=max(st,min(e,D))
        if e>=D-0.3: en=min(en,s)
    c['duration']=round(en-st,2)
    if not 9.5<=en-st<=121: return bad(f'length {en-st:.1f}s after trimming')
    if any(min(e,en)-max(s,st)>0.5 for s,e in bl if s>st+2 and e<en-2): c['flag']='black gap inside: may hold several ads'
    if sum(max(0,min(e,D)-s) for s,e in spans(log,'silence'))>0.5*D: return bad('mostly silent')
    if sum(max(0,min(e,D)-s) for s,e in spans(log,'freeze'))>0.5*D: return bad('mostly frozen')
    n=json.loads(log[log.rindex('{'):log.rindex('}')+1])
    if n['input_i'] in('-inf','inf') or float(n['input_i'])<-45: return bad('too quiet')
    if not os.path.exists(out):
        ln=f"loudnorm=I=-23:TP=-2:LRA=11:measured_I={n['input_i']}:measured_TP={n['input_tp']}:measured_LRA={n['input_lra']}:measured_thresh={n['input_thresh']}:offset={n['target_offset']}"
        r=run('ffmpeg','-y','-v','error','-threads','3','-ss',f'{st:.3f}','-i',c['raw'],'-t',f'{en-st:.3f}','-map','0:v:0','-map','0:a:0',
          '-vf','yadif=deint=interlaced,scale=iw*sar:ih,setsar=1,scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,fps=30000/1001,format=yuv420p',
          '-af',ln+',aresample=48000','-ac','2','-c:v','libx264','-preset','veryfast','-crf','20','-g','60','-c:a','aac','-b:a','160k','-movflags','+faststart','-f','mp4',out+'.part')
        if r.returncode: return bad('encode failed: '+r.stderr[-150:])
        os.replace(out+'.part',out)
    # fingerprint: 6 frames, 9x8 grey difference hash
    h=[]
    for i in range(6):
        b=sp.run(['ffmpeg','-v','error','-ss',f"{c['duration']*(i+.5)/6:.2f}",'-i',out,'-frames:v','1','-vf','scale=9:8,format=gray','-f','rawvideo','-'],capture_output=True,stdin=sp.DEVNULL).stdout
        if len(b)==72: h.append(sum((b[r*9+k]>b[r*9+k+1])<<(r*8+k) for r in range(8) for k in range(8)))
    c['hash']=h; return c
src=json.load(open(P+'/sources.json')); done=[]
def load(n,d): return json.load(open(P+n)) if os.path.exists(P+n) else d
manual=load('/manual-rejects.json',{})   # {id: reason}, from looking at the stills
old={c['id']:c for c in load('/results.json',[]) if 'hash' in c or 'reject' in c}
def step(c):
    o=old.get(c['id'])
    if c['id'] in manual: o=dict(o or c,reject='by eye: '+manual[c['id']]); o.setdefault('out',''); return o
    if o and o.get('reject','').startswith('duplicate'): return o
    if o and ('reject' in o or os.path.exists(o['out'])): return o
    return work(c)
with cf.ThreadPoolExecutor(4) as ex:
    for i,c in enumerate(ex.map(step,src),1):
        done.append(c)
        json.dump(done+[o for k,o in old.items() if k not in {d['id'] for d in done}],open(P+'/results.json.tmp','w'),indent=1); os.replace(P+'/results.json.tmp',P+'/results.json')
        if i%15==0: print(i,'/',len(src),flush=True)
ok=[]
for c in done:
    if 'reject' in c: continue
    for o in ok:
        if abs(o['duration']-c['duration'])<1.5 and len(o['hash'])==len(c['hash'])==6 and sum((x^y).bit_count() for x,y in zip(o['hash'],c['hash']))/6<9:
            c['reject']='duplicate of '+o['name']; break
    else: ok.append(c)
for c in done:
    if 'reject' in c and c.get('out') and os.path.exists(c['out']): os.replace(c['out'],P+'/rejected/'+os.path.basename(c['out']))
ok.sort(key=lambda c:(c['year'],c['name']))
ap=load('/approved.json',{}); new=[c for c in ok if c['id'] not in ap]   # sheets only show clips not reviewed yet
for c in done: c.pop('n',None)
for i,c in enumerate(new,1): c['n']=i
json.dump(done,open(P+'/results.json','w'),indent=1)
# contact sheets: one row per clip, 8 frames, 10 clips a sheet
for f in os.listdir(P+'/sheets'): os.remove(f'{P}/sheets/{f}')
def strip(c):
    run('ffmpeg','-y','-v','error','-i',c['out'],'-vf',f"fps=8/{c['duration']},scale=232:-2,tile=8x1:padding=2,drawtext=text='{c['n']}':x=4:y=4:fontsize=26:fontcolor=yellow:box=1:boxcolor=black",'-frames:v','1',f"{P}/sheets/row{c['n']:03}.png")
with cf.ThreadPoolExecutor(6) as ex: list(ex.map(strip,new))
for k in range(0,len(new),10):
    rows=[f"{P}/sheets/row{c['n']:03}.png" for c in new[k:k+10]]; rows=[r for r in rows if os.path.exists(r)]
    args=[x for r in rows for x in('-i',r)]
    run('ffmpeg','-y','-v','error',*args,*(['-filter_complex',f'vstack=inputs={len(rows)}'] if len(rows)>1 else []),'-q:v','4',f'{P}/sheets/sheet{k//10+1:02}.jpg')
for c in done:
    if 'reject' in c and c['id'] not in old and c['id'] not in manual: print('REJECT',c['name'],'|',c['reject'])
for c in new: print(c['n'],c['year'],c['name'],c['duration'],c.get('flag',''))
