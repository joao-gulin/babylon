#!/usr/bin/env python3
"""Approve the clips on the current contact sheets, except those rejected here, and publish them for Tunarr.
Usage: approve-ads.py [NUMBER:reason ...]"""
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.realpath(__file__)))
import json, os, shutil, sys
P=ROOT+'/commercials'; L='/srv/media/commercials'
load=lambda n,d: json.load(open(P+n)) if os.path.exists(P+n) else d
res=load('/results.json',[]); ap=load('/approved.json',{}); rj=load('/manual-rejects.json',{})
bad={int(a.split(':',1)[0]):a.split(':',1)[1] for a in sys.argv[1:]}
sheet={c['n']:c for c in res if 'n' in c and 'reject' not in c and c['id'] not in ap}
if set(bad)-set(sheet): sys.exit(f'Not on the current sheets: {sorted(set(bad)-set(sheet))}')
for n,c in sheet.items():
    if n in bad:
        rj[c['id']]=bad[n]; c['reject']='by eye: '+bad[n]
        if os.path.exists(c['out']): os.replace(c['out'],P+'/rejected/'+os.path.basename(c['out']))
    else:
        dst=f"{L}/{c['year']//10*10}s/{os.path.basename(c['out'])}"
        if not os.path.exists(dst): shutil.copyfile(c['out'],dst+'.part'); os.replace(dst+'.part',dst)
        ap[c['id']]={'file':dst,'year':c['year'],'source':c['url']}
for n,d in(('/results.json',res),('/approved.json',ap),('/manual-rejects.json',rj)): json.dump(d,open(P+n,'w'),indent=1)
for d in('2000s','2010s'): print(d,len(os.listdir(f'{L}/{d}')),'on air')
