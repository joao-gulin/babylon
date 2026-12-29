#!/usr/bin/env python3
"""First-time Jellyfin setup: admin user, Shows library, graphics, API key for Tunarr."""
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.realpath(__file__)))
import json, os, secrets, urllib.request, urllib.parse
B='http://localhost:8096'; L=ROOT+'/config/logins.json'
AUTH='MediaBrowser Client="tv-setup", Device="laptop", DeviceId="tv-setup", Version="1"'; tok=''
def api(m,p,b=None,**q):
    r=urllib.request.Request(B+p+('?'+urllib.parse.urlencode(q) if q else ''),method=m,data=None if b is None else json.dumps(b).encode(),
        headers={'Authorization':AUTH+(f', Token="{tok}"' if tok else ''),'Content-Type':'application/json'})
    t=urllib.request.urlopen(r,timeout=40).read(); return json.loads(t) if t else None
if os.path.exists(L): login=json.load(open(L))
else: login={}
if 'jellyfin_password' not in login:
    login.update({'jellyfin_user':__import__('getpass').getuser(),'jellyfin_password':secrets.token_urlsafe(12)})
    with os.fdopen(os.open(L,os.O_CREAT|os.O_WRONLY|os.O_TRUNC,0o600),'w') as f: json.dump(login,f,indent=1)
if not api('GET','/System/Info/Public')['StartupWizardCompleted']:
    api('POST','/Startup/Configuration',{'ServerName':'Home TV','UICulture':'en-US','MetadataCountryCode':'US','PreferredMetadataLanguage':'en'})
    api('GET','/Startup/User')
    api('POST','/Startup/User',{'Name':login['jellyfin_user'],'Password':login['jellyfin_password']})
    api('POST','/Startup/RemoteAccess',{'EnableRemoteAccess':True})
    api('POST','/Startup/Complete')
a=api('POST','/Users/AuthenticateByName',{'Username':login['jellyfin_user'],'Pw':login['jellyfin_password']}); tok=a['AccessToken']; login['user_id']=a['User']['Id']
if not any(k['AppName']=='Tunarr' for k in api('GET','/Auth/Keys')['Items']): api('POST','/Auth/Keys',app='Tunarr')
login['jellyfin_api_key']=next(k['AccessToken'] for k in api('GET','/Auth/Keys')['Items'] if k['AppName']=='Tunarr')
json.dump(login,open(L,'w'),indent=1)
e=api('GET','/System/Configuration/encoding')
e.update(HardwareAccelerationType='vaapi',VaapiDevice=(lambda d:next((l.split('=',1)[1].strip() for l in open(ROOT+'/.env') if l.startswith('RENDER_DEVICE=')),d))('/dev/dri/renderD129'),EnableHardwareEncoding=True,EnableTonemapping=True,HardwareDecodingCodecs=['h264','hevc','mpeg2video','vc1','vp9'],EnableDecodingColorDepth10Hevc=True,
    EnableThrottling=True)   # a conversion pauses when it is a few minutes ahead of the viewer, instead of running at full speed to the end
api('POST','/System/Configuration/encoding',e)
libs=api('GET','/Library/VirtualFolders')
if any('/srv/media/shows' in v['Locations'] for v in libs): pass
elif any(v['Name']=='Shows' for v in libs):   # a library of your own with this name: add the folder to it
    api('POST','/Library/VirtualFolders/Paths',{'Name':'Shows','PathInfo':{'Path':'/srv/media/shows'}},refreshLibrary='true')
else:
    api('POST','/Library/VirtualFolders',{'LibraryOptions':{'Enabled':True,'EnableRealtimeMonitor':False,'EnableChapterImageExtraction':False,'ExtractChapterImagesDuringLibraryScan':False,
        'EnableTrickplayImageExtraction':False,'ExtractTrickplayImagesDuringLibraryScan':False,'EnableInternetProviders':True,'PreferredMetadataLanguage':'en','MetadataCountryCode':'US',
        'PathInfos':[{'Path':'/srv/media/shows'}]}},name='Shows',collectionType='tvshows',refreshLibrary='true')
print('encoding',{k:v for k,v in api('GET','/System/Configuration/encoding').items() if k in('HardwareAccelerationType','VaapiDevice','EnableThrottling')})
for v in api('GET','/Library/VirtualFolders'): print(v['Name'],v['Locations'])
