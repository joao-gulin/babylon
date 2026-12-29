#!/usr/bin/env python3
"""Link the chosen films from your debrid files into the Movies library. Safe to rerun; existing links are kept.
The list is config/movies.json: {"Title (Year)": "path inside /srv/media/decypharr/__all__"}. Films Radarr adds need no line here."""
import json, os
LIST=os.path.dirname(os.path.dirname(os.path.realpath(__file__)))+'/config/movies.json'
S='/srv/media/decypharr/__all__/'; D='/srv/media/movies/'
FILMS=json.load(open(LIST)) if os.path.exists(LIST) else {}
for name,rel in FILMS.items():
    src=S+rel; dst=f'{D}{name}/{name}{os.path.splitext(rel)[1]}'
    if os.path.lexists(dst): print('exists ',name); continue
    if not os.path.isfile(src): print('MISSING in Decypharr:',name); continue
    os.makedirs(os.path.dirname(dst),exist_ok=True); os.symlink(src,dst); print('linked ',name)
