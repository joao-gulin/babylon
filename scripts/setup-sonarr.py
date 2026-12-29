#!/usr/bin/env python3
"""First-time Sonarr setup: login, shows folder, and the link to Seerr. Adds no indexers or download clients."""
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.realpath(__file__)))
import json, re, secrets, urllib.request, http.cookiejar
C=ROOT+'/config'; lg=json.load(open(C+'/logins.json'))
key=re.search(r'<ApiKey>(\w+)',open(C+'/sonarr/config.xml').read())[1]
op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def call(base,m,p,b=None,h={}):
    r=urllib.request.Request(base+p,method=m,data=None if b is None else json.dumps(b).encode(),headers={'Content-Type':'application/json',**h})
    try: t=op.open(r,timeout=60).read()
    except urllib.error.HTTPError as e: raise SystemExit(f'{m} {p}: {e.code} {e.read()[:300]}')
    return json.loads(t) if t else None
so=lambda m,p,b=None: call('http://localhost:8989/api/v3',m,p,b,{'X-Api-Key':key})
se=lambda m,p,b=None: call('http://localhost:5055/api/v1',m,p,b)
h=so('GET','/config/host')
# A Sonarr that was transferred keeps its own login
own='sonarr_password' not in lg and h['authenticationMethod']!='none' and h.get('username')
if own: print('Sonarr keeps its own login, user',h['username'])
elif 'sonarr_password' not in lg:
    lg.update(sonarr_user=__import__('getpass').getuser(),sonarr_password=secrets.token_urlsafe(12)); json.dump(lg,open(C+'/logins.json','w'),indent=1)
if not own: h.update(authenticationMethod='forms',authenticationRequired='enabled',username=lg['sonarr_user'],password=lg['sonarr_password'],passwordConfirmation=lg['sonarr_password'],analyticsEnabled=False)
if not own: so('PUT','/config/host',h)
R='/srv/media/shows'
if not any(r['path'].rstrip('/')==R for r in so('GET','/rootfolder')): so('POST','/rootfolder',{'path':R})
qs=so('GET','/qualityprofile'); q=next((p for p in qs if p['name']=='HD-1080p'),qs[0])
se('POST','/auth/jellyfin',{'username':lg['jellyfin_user'],'password':lg['jellyfin_password']})
known=se('GET','/settings/sonarr')
if not any(s['apiKey']==key for s in known):
    x={'name':'Sonarr','hostname':'sonarr','port':8989,'apiKey':key,'useSsl':False,'baseUrl':'','activeProfileId':q['id'],'activeProfileName':q['name'],'activeDirectory':R,
       'activeAnimeProfileId':q['id'],'activeAnimeProfileName':q['name'],'activeAnimeDirectory':R,'is4k':False,'enableSeasonFolders':True,'isDefault':not any(s['isDefault'] and not s['is4k'] for s in known),'syncEnabled':True,'preventSearch':False,'animeSeriesType':'standard'}
    t=se('POST','/settings/sonarr/test',{k:x[k] for k in('hostname','port','apiKey','useSsl','baseUrl')}); print('Seerr reaches Sonarr:',bool(t.get('profiles')))
    se('POST','/settings/sonarr',x)
# Seerr's own choice for anime makes Sonarr search every episode apart, after the season. find-episodes.py does that, but only for what is missing
for s in se('GET','/settings/sonarr'):
    if s['apiKey']==key and not s.get('animeSeriesType'): se('PUT',f"/settings/sonarr/{s['id']}",{**{k:v for k,v in s.items() if k!='id'},'animeSeriesType':'standard'}); print('Seerr asks for anime per season')
print('Sonarr',so('GET','/system/status')['version'],'| folder',[(r['path'],r['accessible']) for r in so('GET','/rootfolder')],'| login',so('GET','/config/host')['authenticationMethod'])
print('Seerr servers',[(s['name'],s['activeProfileName'],s['activeDirectory']) for s in se('GET','/settings/sonarr')])
print('indexers',len(so('GET','/indexer')),'download clients',len(so('GET','/downloadclient')))
