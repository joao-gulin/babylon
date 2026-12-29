#!/usr/bin/env python3
"""Tunarr setup: transcoding, Jellyfin source, local commercials source; then the Jellyfin tuner and guide."""
ROOT=__import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.realpath(__file__)))
import json, time, urllib.request, urllib.parse
import prepare
T='http://localhost:8000/api'; J='http://localhost:8096'
lg=json.load(open(ROOT+'/config/logins.json'))
def req(m,u,b=None,h={}):
    r=urllib.request.Request(u,method=m,data=None if b is None else json.dumps(b).encode(),headers={**({'Content-Type':'application/json'} if b is not None else {}),**h})
    try: t=urllib.request.urlopen(r,timeout=40).read()
    except urllib.error.HTTPError as e: raise SystemExit(f'{m} {u}: {e.code} {e.read()[:600]}')
    try: return json.loads(t) if t else None
    except ValueError: return t.decode()
t=lambda m,p,b=None: req(m,T+p,b)
j=lambda m,p,b=None: req(m,J+p,b,{'Authorization':f'MediaBrowser Token="{lg["jellyfin_api_key"]}"'})
c=t('GET','/transcode_configs')[0]
device=next((l.split('=',1)[1].strip() for l in open(ROOT+'/.env') if l.startswith('RENDER_DEVICE=')),'/dev/dri/renderD129')
if not c['name'].startswith('TV 1080p'): c['name']='TV 1080p'   # a name that is there stays: channels are tied to it
# "system": the driver that fits the chip is found by itself
c.update(hardwareAccelerationMode='vaapi',vaapiDriver='system',vaapiDevice=device,videoBitRate=6000,videoBufferSize=12000,normalizeFrameRate=True,audioLoudnormConfig=None,fillerAudioVolumePercent=60)
t('PUT','/transcode_configs/'+c['id'],c)
print(prepare.try_encoding(device),flush=True)
x=t('GET','/xmltv-settings'); x['programmingHours']=48; t('PUT','/xmltv-settings',x)
have={s['name'] for s in t('GET','/media-sources')}
if 'Jellyfin' not in have: t('POST','/media-sources',{'type':'jellyfin','name':'Jellyfin','uri':'http://jellyfin:8096','accessToken':lg['jellyfin_api_key'],'userId':lg['user_id'],'username':lg['jellyfin_user'],'pathReplacements':[]})
if 'Commercials' not in have: t('POST','/media-sources',{'type':'local','name':'Commercials','mediaType':'other_videos','paths':['/srv/media/commercials/2000s','/srv/media/commercials/2010s'],'pathReplacements':[]})
time.sleep(3)
for s in t('GET','/media-sources'):
    if s['type']=='local': print(s['name'],'|',s['paths']); continue
    for l in t('GET',f"/media-sources/{s['id']}/libraries"):
        if not l['enabled'] and l['name']!='Collections': t('PUT',f"/media-sources/{s['id']}/libraries/{l['id']}",{'enabled':True})
        print(s['name'],'|',l['name'],'|',l.get('mediaType'),l['id'])
lt=j('GET','/System/Configuration/livetv')
if not lt.get('TunerHosts'): j('POST','/LiveTv/TunerHosts',{'Type':'hdhomerun','Url':'http://tunarr:8000','FriendlyName':'Tunarr','AllowHWTranscoding':False,'TunerCount':2})
if not lt.get('ListingProviders'): j('POST','/LiveTv/ListingProviders',{'Type':'xmltv','Path':'http://tunarr:8000/api/xmltv.xml','EnableAllTuners':True})
lt=j('GET','/System/Configuration/livetv'); print('tuners',[h['Url'] for h in lt['TunerHosts']],'guide',[g['Path'] for g in lt['ListingProviders']])
