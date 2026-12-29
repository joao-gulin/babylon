#!/usr/bin/env python3
"""Set up Radarr (movies) and link it to the rest. Safe to rerun; keeps existing settings.
Usage: setup-radarr.py config   (before starting the container; restart Decypharr afterwards)
       setup-radarr.py link     (after starting it)"""
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.realpath(__file__)))
import http.cookiejar, json, os, re, secrets, sys, time, urllib.error, urllib.request
P=ROOT; C=P+'/config'; M='/srv/media'; R=M+'/movies'; URL='http://localhost:7878'
apikey=lambda n: re.search(r'<ApiKey>(\w+)',open(f'{C}/{n}/config.xml').read())[1]
logins=lambda: json.load(open(C+'/logins.json'))
def private(path,text):
    with os.fdopen(os.open(path+'.new',os.O_CREAT|os.O_WRONLY|os.O_TRUNC,0o600),'w') as f: f.write(text)
    os.replace(path+'.new',path)
op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def call(m,u,b=None,h={}):
    r=urllib.request.Request(u,method=m,data=None if b is None else json.dumps(b).encode(),headers={**({'Content-Type':'application/json'} if b is not None else {}),**h})
    try: t=op.open(r,timeout=90).read()
    except urllib.error.HTTPError as e: raise SystemExit(f'{m} {u}: {e.code} {e.read()[:500]}')
    try: return json.loads(t) if t else None
    except ValueError: return t.decode()
ra=lambda m,p,b=None: call(m,URL+'/api/v3'+p,b,{'X-Api-Key':apikey('radarr')})
def fill(x,v,name):
    missing=set(v)-{f['name'] for f in x['fields']}
    if missing: raise SystemExit(f'{name}: these settings no longer exist: {missing}')
    for f in x['fields']: f['value']=v.get(f['name'],f.get('value'))
    x['name']=name; x.pop('presets',None); return x

def config():
    for d in (C+'/radarr',R,M+'/downloads/radarr'): os.makedirs(d,exist_ok=True)
    if not os.path.exists(C+'/radarr/config.xml'):   # login is on from the first start
        private(C+'/radarr/config.xml',f'''<Config>
  <BindAddress>*</BindAddress>
  <Port>7878</Port>
  <ApiKey>{secrets.token_hex(16)}</ApiKey>
  <AuthenticationMethod>Forms</AuthenticationMethod>
  <AuthenticationRequired>Enabled</AuthenticationRequired>
  <Branch>master</Branch>
  <LogLevel>info</LogLevel>
  <InstanceName>Radarr</InstanceName>
  <UpdateMechanism>Docker</UpdateMechanism>
  <AnalyticsEnabled>False</AnalyticsEnabled>
</Config>
'''); print('Radarr config written')
    f=C+'/decypharr/config.json'; old=open(f).read(); d=json.loads(old)
    if not any(a['name']=='radarr' for a in d['arrs']): d['arrs'].append({'name':'radarr','host':'http://radarr:7878','token':apikey('radarr'),'download_uncached':True})
    if 'radarr' not in d['categories']: d['categories'].append('radarr')
    if d!=json.loads(old):
        private(f+'.before-radarr',old); private(f,json.dumps(d,indent=1)); print('Radarr added to Decypharr (restart it to apply)')

def base():
    """Radarr's own settings: login, folder, download client, Jellyfin updates."""
    lg=logins()
    for i in range(60):
        try: urllib.request.urlopen(URL+'/ping',timeout=5); break
        except OSError: time.sleep(2)
    else: raise SystemExit('Radarr is not answering on port 7878')
    h=ra('GET','/config/host')
    # A Radarr that was transferred keeps its own login
    own='radarr_password' not in lg and h['authenticationMethod']!='none' and h.get('username')
    if own: print('Radarr keeps its own login, user',h['username'])
    elif 'radarr_password' not in lg: lg.update(radarr_user=__import__('getpass').getuser(),radarr_password=secrets.token_urlsafe(12)); private(C+'/logins.json',json.dumps(lg,indent=1))
    if not own: h.update(authenticationMethod='forms',authenticationRequired='enabled',username=lg['radarr_user'],password=lg['radarr_password'],passwordConfirmation=lg['radarr_password'],analyticsEnabled=False)
    if not own: ra('PUT','/config/host',h)
    if not any(r['path'].rstrip('/')==R for r in ra('GET','/rootfolder')): ra('POST','/rootfolder',{'path':R})
    return lg
def client(lg):
    c=fill(next(x for x in ra('GET','/downloadclient/schema') if x['implementation']=='QBittorrent'),{'host':'decypharr','port':8282,'username':'decypharr','password':lg['decypharr_token'],'movieCategory':'radarr'},'Decypharr')
    c.update(enable=True,removeCompletedDownloads=True,removeFailedDownloads=True); return c
def notifier(lg):
    n=fill(next(x for x in ra('GET','/notification/schema') if x['implementation']=='MediaBrowser'),{'host':'jellyfin','port':8096,'useSsl':False,'apiKey':lg['jellyfin_api_key'],'notify':False,'updateLibrary':True},'Jellyfin')
    for e in ('onDownload','onUpgrade','onRename','onMovieDelete','onMovieFileDelete','onMovieFileDeleteForUpgrade'):
        if n.get('supports'+e[0].upper()+e[1:]): n[e]=True
    return n
def add(kind,x): ra('POST',f'/{kind}/test',x); print(x['name'],'connection test passed'); ra('POST','/'+kind,x)

def link():
    lg=base()
    if not any(c['name']=='Decypharr' for c in ra('GET','/downloadclient')): add('downloadclient',client(lg))
    # Jellyfin: a Movies library with the same light settings as Shows
    j=lambda m,p,b=None: call(m,'http://localhost:8096'+p,b,{'Authorization':f'MediaBrowser Token="{lg["jellyfin_api_key"]}"'})
    libs=j('GET','/Library/VirtualFolders')
    if any(R in v['Locations'] for v in libs): pass
    elif any(v['Name']=='Movies' for v in libs): j('POST','/Library/VirtualFolders/Paths?refreshLibrary=true',{'Name':'Movies','PathInfo':{'Path':R}}); print('Folder added to your Movies library')
    else:
        j('POST','/Library/VirtualFolders?name=Movies&collectionType=movies&refreshLibrary=true',{'LibraryOptions':{'Enabled':True,'EnableRealtimeMonitor':False,'EnableChapterImageExtraction':False,'ExtractChapterImagesDuringLibraryScan':False,
            'EnableTrickplayImageExtraction':False,'ExtractTrickplayImagesDuringLibraryScan':False,'EnableInternetProviders':True,'PreferredMetadataLanguage':'en','MetadataCountryCode':'US','PathInfos':[{'Path':R}]}}); print('Jellyfin Movies library added')
    if not any(n['implementation']=='MediaBrowser' for n in ra('GET','/notification')): add('notification',notifier(lg))
    # Prowlarr: sends its indexers to Radarr
    pr=lambda m,p,b=None: call(m,'http://localhost:9696/api/v1'+p,b,{'X-Api-Key':apikey('prowlarr')})
    import importlib; importlib.import_module('prowlarr_apps').repair(pr,'Radarr','http://radarr:7878',apikey('radarr'))
    if not any(a['implementation']=='Radarr' for a in pr('GET','/applications')):
        a=fill(next(x for x in pr('GET','/applications/schema') if x['implementation']=='Radarr'),{'prowlarrUrl':'http://prowlarr:9696','baseUrl':'http://radarr:7878','apiKey':apikey('radarr')},'Radarr')
        a['syncLevel']='fullSync'; pr('POST','/applications/test',a); print('Prowlarr connection test passed'); pr('POST','/applications',a)
    # Seerr: movie requests go to Radarr
    se=lambda m,p,b=None: call(m,'http://localhost:5055/api/v1'+p,b)
    se('POST','/auth/jellyfin',{'username':lg['jellyfin_user'],'password':lg['jellyfin_password']})
    known=se('GET','/settings/radarr')
    if not any(s['apiKey']==apikey('radarr') for s in known):
        qs=ra('GET','/qualityprofile'); q=next((p for p in qs if p['name']=='HD-1080p'),qs[0])
        x={'name':'Radarr','hostname':'radarr','port':7878,'apiKey':apikey('radarr'),'useSsl':False,'baseUrl':'','activeProfileId':q['id'],'activeProfileName':q['name'],'activeDirectory':R,
           'is4k':False,'minimumAvailability':'released','isDefault':not any(s['isDefault'] and not s['is4k'] for s in known),'syncEnabled':True,'preventSearch':False}
        t=se('POST','/settings/radarr/test',{k:x[k] for k in('hostname','port','apiKey','useSsl','baseUrl')}); print('Seerr reaches Radarr:',bool(t.get('profiles')))
        se('POST','/settings/radarr',x)
    for l in se('POST','/settings/jellyfin/library/sync'):
        if l['name']=='Movies' and not l['enabled']: se('PUT','/settings/jellyfin/library/'+l['id'],{'enabled':True})
    # Tunarr: use the Movies library
    tu=lambda m,p,b=None: call(m,'http://localhost:8000/api'+p,b)
    s=next(s for s in tu('GET','/media-sources') if s['type']=='jellyfin')
    tu('POST',f"/media-sources/{s['id']}/libraries/refresh")
    for _ in range(15):
        l=next((l for l in tu('GET',f"/media-sources/{s['id']}/libraries") if l['name']=='Movies'),None)
        if l: break
        time.sleep(2)
    if not l: print('warning: Tunarr does not list the Movies library yet; run this again later')
    elif not l['enabled']: tu('PUT',f"/media-sources/{s['id']}/libraries/{l['id']}",{'enabled':True})
    for i in range(15):
        ix=ra('GET','/indexer')
        if ix: break
        time.sleep(2)
    print('Radarr',ra('GET','/system/status')['version'],'| folder',[(r['path'],r['accessible']) for r in ra('GET','/rootfolder')],'| indexers',[i['name'] for i in ix])
    print('download clients',[(c['name'],c['enable']) for c in ra('GET','/downloadclient')],'| Seerr',[(x['name'],x['activeProfileName'],x['activeDirectory']) for x in se('GET','/settings/radarr')],'| Tunarr Movies',bool(l))
    print('health',[h['message'] for h in ra('GET','/health')])
if __name__=='__main__': {'config':config,'link':link}.get(sys.argv[1] if len(sys.argv)>1 else '',lambda: sys.exit(__doc__))()
