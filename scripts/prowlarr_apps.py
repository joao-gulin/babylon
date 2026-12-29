"""Shared by setup-prowlarr.py and setup-radarr.py."""
import copy
def repair(call, kind, address, key):
    """Prowlarr's link to a transferred Sonarr or Radarr may still have its old address. Correct it when it no longer works."""
    for a in call('GET', '/applications'):
        if a['implementation'] != kind: continue
        try: call('POST', '/applications/test', a); return
        except SystemExit: pass
        new = copy.deepcopy(a)
        for f in new['fields']: f['value'] = {'prowlarrUrl': 'http://prowlarr:9696', 'baseUrl': address, 'apiKey': key}.get(f['name'], f.get('value'))
        try: call('POST', '/applications/test', new)
        except SystemExit: continue
        call('PUT', f"/applications/{a['id']}", new); print("Corrected Prowlarr's link to", kind)
