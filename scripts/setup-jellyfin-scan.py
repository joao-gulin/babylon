#!/usr/bin/env python3
"""Have Sonarr tell Jellyfin to update the library when episodes are added, renamed or deleted. Safe to rerun."""
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.realpath(__file__)))
import json, re, urllib.request
C=ROOT+'/config'; lg=json.load(open(C+'/logins.json'))
key=re.search(r'<ApiKey>(\w+)',open(C+'/sonarr/config.xml').read())[1]
def so(m,p,b=None):
    r=urllib.request.Request('http://localhost:8989/api/v3'+p,method=m,data=None if b is None else json.dumps(b).encode(),headers={'Content-Type':'application/json','X-Api-Key':key})
    try: t=urllib.request.urlopen(r,timeout=40).read()
    except urllib.error.HTTPError as e: raise SystemExit(f'{m} {p}: {e.code} {e.read()[:500]}')
    return json.loads(t) if t else None
if not any(n['implementation']=='MediaBrowser' for n in so('GET','/notification')):
    n=next(x for x in so('GET','/notification/schema') if x['implementation']=='MediaBrowser')
    v={'host':'jellyfin','port':8096,'useSsl':False,'apiKey':lg['jellyfin_api_key'],'notify':False,'updateLibrary':True}
    missing=set(v)-{f['name'] for f in n['fields']}
    if missing: raise SystemExit(f'Sonarr no longer has these settings: {missing}')
    for f in n['fields']: f['value']=v.get(f['name'],f.get('value'))
    n['name']='Jellyfin'; n.pop('presets',None)
    for e in ('onDownload','onUpgrade','onImportComplete','onRename','onSeriesDelete','onEpisodeFileDelete','onEpisodeFileDeleteForUpgrade'):
        if n.get('supports'+e[0].upper()+e[1:]): n[e]=True
    so('POST','/notification/test',n); print('connection test passed'); so('POST','/notification',n)
for n in so('GET','/notification'):
    print(n['name'],'| on:',[k for k,x in n.items() if k.startswith('on') and x is True],'|',{f['name']:f.get('value') for f in n['fields'] if f['name'] in('host','port','notify','updateLibrary')})
