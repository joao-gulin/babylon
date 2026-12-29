#!/usr/bin/env python3
"""First-time Seerr setup: sign in with the Jellyfin admin, enable the libraries, finish the wizard."""
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.realpath(__file__)))
import json, time, urllib.request, http.cookiejar
S='http://localhost:5055/api/v1'; lg=json.load(open(ROOT+'/config/logins.json'))
op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
def s(m,p,b=None):
    r=urllib.request.Request(S+p,method=m,data=None if b is None else json.dumps(b).encode(),headers={'Content-Type':'application/json'})
    try: t=op.open(r,timeout=60).read()
    except urllib.error.HTTPError as e: raise SystemExit(f'{m} {p}: {e.code} {e.read()[:300]}')
    return json.loads(t) if t else None
new=not s('GET','/settings/public')['initialized']
b={'username':lg['jellyfin_user'],'password':lg['jellyfin_password']}
if s('GET','/settings/public')['mediaServerType']==4: b.update(hostname='jellyfin',port=8096,useSsl=False,urlBase='',serverType=2,email=lg['jellyfin_user'])
u=s('POST','/auth/jellyfin',b)
if not u.get('permissions',0)&2: raise SystemExit('This Jellyfin user is not an administrator in Seerr')
print('signed in as',u.get('displayName'),'admin:',True)
for l in s('POST','/settings/jellyfin/library/sync'):
    if new or l['name'] in ('Shows','Movies'): s('PUT','/settings/jellyfin/library/'+l['id'],{'enabled':True})
if new: s('POST','/settings/initialize')
s('POST','/settings/jellyfin/sync',{'start':True}); time.sleep(8)
print('libraries',[(l['name'],l['enabled']) for l in s('GET','/settings/jellyfin/library')])
r=s('GET','/search?query=family%20guy')['results'][0]; print('search test:',r.get('name'),'| status in library:',(r.get('mediaInfo') or {}).get('status'))
print('initialized',s('GET','/settings/public')['initialized'],'| sonarr servers',len(s('GET','/settings/sonarr')))
