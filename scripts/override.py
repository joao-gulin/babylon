"""Babylon's own part of compose.override.yaml, shared by setup-nvidia.py and import-containers.py. JSON is valid YAML, so Python can read it back.
A file that somebody wrote themselves is never changed."""
import json, os
ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
FILE = ROOT + '/compose.override.yaml'; MARK = '# Written by Babylon. To add your own settings, delete this line: Babylon then leaves this file alone.'
NVIDIA = {'services': {'tunarr': {'devices': ['nvidia.com/gpu=all']}}}

def bare(text): return [l.rstrip() for l in text.splitlines() if l.strip() and not l.lstrip().startswith('#')]
def load(file=None):
    """The settings, {} when there is no file, or None when it is somebody's own"""
    try: text = open(file or FILE).read()
    except FileNotFoundError: return {}
    if not bare(text): return {}
    if text.startswith(MARK): return json.loads(text.split('\n', 1)[1])
    # What earlier versions copied from compose.nvidia.example.yaml
    return json.loads(json.dumps(NVIDIA)) if bare(text) == bare(open(ROOT + '/compose.nvidia.example.yaml').read()) else None
def save(d, file=None):
    file = file or FILE; d = {k: v for k, v in d.items() if v}
    if not d:
        if os.path.exists(file): os.remove(file)
        return
    with open(file + '.part', 'w') as f: f.write(MARK + '\n' + json.dumps(d, indent=1) + '\n')
    os.replace(file + '.part', file)
