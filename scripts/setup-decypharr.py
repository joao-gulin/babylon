#!/usr/bin/env python3
"""Set up Decypharr as Sonarr's download client. Safe to rerun; keeps an existing Decypharr config.
Usage: setup-decypharr.py config   (before starting the container)
       setup-decypharr.py link     (after starting it)"""
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.realpath(__file__)))
import json, os, re, secrets, sys, urllib.request
P=ROOT; C=P+'/config'; M='/srv/media'
key=re.search(r'<ApiKey>(\w+)',open(C+'/sonarr/config.xml').read())[1]
lg=json.load(open(C+'/logins.json'))
def private(path,d):
    with os.fdopen(os.open(path,os.O_CREAT|os.O_WRONLY|os.O_TRUNC,0o600),'w') as f: json.dump(d,f,indent=1)
def so(m,p,b=None):
    r=urllib.request.Request('http://localhost:8989/api/v3'+p,method=m,data=None if b is None else json.dumps(b).encode(),headers={'Content-Type':'application/json','X-Api-Key':key})
    try: t=urllib.request.urlopen(r,timeout=60).read()
    except urllib.error.HTTPError as e: raise SystemExit(f'{m} {p}: {e.code} {e.read()[:500]}')
    return json.loads(t) if t else None
def config():
    for d in (C+'/decypharr',P+'/cache/decypharr',M+'/decypharr',M+'/downloads/sonarr'): os.makedirs(d,exist_ok=True)
    os.chmod(C+'/decypharr',0o700)
    if os.path.exists(C+'/decypharr/config.json'): print('config exists, left alone'); return
    env=dict(re.findall(r'^([A-Z]+)_API_KEY=["\']?([^"\'\s]+)',open(P+'/.env').read(),re.M))
    debrids=[{'provider':s,'name':s,'api_key':env[s.upper()],'download_uncached':True} for s in ('torbox','realdebrid','alldebrid','premiumize','debridlink') if s.upper() in env]
    if not debrids: raise SystemExit('Connect a debrid service first: Setup in the app, or a key in .env')
    if 'decypharr_token' not in lg: lg['decypharr_token']=secrets.token_hex(32); private(C+'/logins.json',lg)
    private(C+'/decypharr/auth.json',{'api_token':lg['decypharr_token'],'token_only':True})
    private(C+'/decypharr/config.json',{'use_auth':True,'hearsay':{'disabled':True,'participate':False,'publish':False},  # no public peer network
        'enable_webdav_auth':True,'log_level':'info',
        'debrids':debrids,
        'arrs':[{'name':'sonarr','host':'http://sonarr:8989','token':key,'download_uncached':True}],
        'download_folder':M+'/downloads','categories':['sonarr'],'default_download_action':'symlink',
        'mount':{'type':'dfs','mount_path':M+'/decypharr','dfs':{'cache_dir':'/cache/dfs','disk_cache_size':'40GB','cache_expiry':'72h','uid':os.getuid(),'gid':os.getgid(),'umask':'022'}}})
    print('config written')
def link():
    if not any(c['name']=='Decypharr' for c in so('GET','/downloadclient')):
        c=next(x for x in so('GET','/downloadclient/schema') if x['implementation']=='QBittorrent')
        v={'host':'decypharr','port':8282,'username':'decypharr','password':lg['decypharr_token'],'tvCategory':'sonarr'}
        for f in c['fields']: f['value']=v.get(f['name'],f.get('value'))
        c.update(name='Decypharr',enable=True,removeCompletedDownloads=True,removeFailedDownloads=True); c.pop('presets',None)
        so('POST','/downloadclient/test',c); print('connection test passed'); so('POST','/downloadclient',c)
    print('download clients',[(c['name'],c['enable']) for c in so('GET','/downloadclient')])
    print('health',[h['message'] for h in so('GET','/health')])
{'config':config,'link':link}.get(sys.argv[1] if len(sys.argv)>1 else '',lambda: sys.exit(__doc__))()
