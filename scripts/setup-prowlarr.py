#!/usr/bin/env python3
"""Link Prowlarr to Sonarr (indexers sync over) and to FlareSolverr and Trawl
(used by indexers tagged "flaresolverr" or "trawl"; the app sets those tags).
Safe to rerun. Adds no indexers."""
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.realpath(__file__)))
import json, re, urllib.request
C=ROOT+'/config'
key=lambda n: re.search(r'<ApiKey>(\w+)',open(f'{C}/{n}/config.xml').read())[1]
def p(m,path,b=None):
    r=urllib.request.Request('http://localhost:9696/api/v1'+path,method=m,data=None if b is None else json.dumps(b).encode(),headers={'Content-Type':'application/json','X-Api-Key':key('prowlarr')})
    try: t=urllib.request.urlopen(r,timeout=60).read()
    except urllib.error.HTTPError as e: raise SystemExit(f'{m} {path}: {e.code} {e.read()[:500]}')
    return json.loads(t) if t else None
import prowlarr_apps; prowlarr_apps.repair(p,'Sonarr','http://sonarr:8989',key('sonarr'))
if not any(a['implementation']=='Sonarr' for a in p('GET','/applications')):
    a=next(x for x in p('GET','/applications/schema') if x['implementation']=='Sonarr')
    v={'prowlarrUrl':'http://prowlarr:9696','baseUrl':'http://sonarr:8989','apiKey':key('sonarr')}
    for f in a['fields']: f['value']=v.get(f['name'],f.get('value'))
    a.update(name='Sonarr',syncLevel='fullSync'); a.pop('presets',None)
    p('POST','/applications/test',a); print('connection test passed'); p('POST','/applications',a)
# Trawl speaks FlareSolverr's API, so Prowlarr adds it as a second proxy of that type.
for name,label in (('FlareSolverr','flaresolverr'),('Trawl','trawl')):
    if any(x['name']==name for x in p('GET','/indexerproxy')): continue
    tag=next((t for t in p('GET','/tag') if t['label']==label),None) or p('POST','/tag',{'label':label})
    x=next(x for x in p('GET','/indexerproxy/schema') if x['implementation']=='FlareSolverr')
    for f in x['fields']:
        if f['name']=='host': f['value']=f'http://{label}:8191/'
    x.update(name=name,tags=[tag['id']]); x.pop('presets',None)
    p('POST','/indexerproxy/test',x); print(name,'test passed'); p('POST','/indexerproxy',x)
print('proxies',[(x['name'],x['tags']) for x in p('GET','/indexerproxy')])
print('linked apps',[(a['name'],a['syncLevel']) for a in p('GET','/applications')],'| indexers',len(p('GET','/indexer')))
