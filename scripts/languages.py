#!/usr/bin/env python3
"""Which languages Sonarr and Radarr may download.

  languages.py show                    the rule there is now; changes nothing
  languages.py set LANGUAGE...         only these, the best one first: languages.py set English Portuguese
  languages.py set LANGUAGE... --original LANGUAGE...   films and shows made in one of the last may also stay as they are,
                                       when there is nothing better: languages.py set English Portuguese --original Japanese Korean
  languages.py off                     no rule, as Sonarr and Radarr come

A release with none of them is refused. One with all of them comes first, then the first language, and other languages beside them count against it.
Quality still goes before language, and files you have already stay. The rule is made of custom formats called "Babylon: ..."."""
import json, os, re, sys, time, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
PORTS = {'sonarr': 8989, 'radarr': 7878}
MARK = 'Babylon: '
NEVER = -10000
VARIANTS = {'Portuguese': ['Portuguese (Brazil)'], 'Spanish': ['Spanish (Latino)']}
FOREIGN = {'Czech': 'czech|cz', 'Slovak': 'slovak|sk', 'Hungarian': 'hungarian|hun', 'Polish': 'polish|pl', 'Turkish': 'turkish', 'Greek': 'greek', 'Danish': 'danish', 'Swedish': 'swedish', 'Finnish': 'finnish',
           'Norwegian': 'norwegian', 'Dutch': 'dutch', 'Romanian': 'romanian', 'Bulgarian': 'bulgarian', 'Serbian': 'serbian', 'Croatian': 'croatian', 'Arabic': 'arabic', 'Hebrew': 'hebrew', 'Persian': 'persian',
           'Thai': 'thai', 'Vietnamese': 'vietnamese', 'Hindi': 'hindi|hin', 'Tamil': 'tamil', 'Telugu': 'telugu', 'Italian': 'ita|italian', 'French': 'french|vff?|vostfr', 'German': 'german', 'Spanish': 'spanish|latino|castellano',
           'Russian': 'rus|russian', 'Ukrainian': 'ukr', 'Korean': 'korean|kor', 'Japanese': 'japanese|jpn', 'Chinese': 'chinese'}
OTHERS = r'hindi|tamil|telugu|hin|ita|italian|french|vff?|vostfr|german|spanish|latino|castellano|rus|russian|ukr|korean|kor|japanese|jpn|chinese'
# Words that Sonarr and Radarr do not understand by themselves
WORDS = {'English': r'^(?!.*\b(' + OTHERS + r')\b).*\b(dual[ ._-]?audio|english[ ._-]?dub(bed)?)\b',
         'Portuguese': r'\b(dublado|dublagem|pt[ ._-]?br|portugu[eê]s)\b|^(?!.*\b(' + OTHERS + r')\b).*\bdual\b(?![ ._-]?audio)'}
BESIDE = {'English': r'eng?|english', 'Portuguese': r'pt|por|portugu[eê]s|dublado'}


def ask(app, path, method='GET', body=None):
    key = re.search(r'<ApiKey>(\w+)', open(f'{ROOT}/config/{app}/config.xml').read())[1]
    base = os.environ.get(app.upper() + '_URL', f'http://localhost:{PORTS[app]}').rstrip('/')
    request = urllib.request.Request(base + '/api/v3' + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={'X-Api-Key': key, 'Content-Type': 'application/json'})
    try:
        return json.loads(urllib.request.urlopen(request, timeout=60).read() or 'null')
    except urllib.error.HTTPError as e:
        sys.exit(f'{app} refused {method} {path}: {e.code} {e.read()[:300].decode(errors="replace")}')
    except OSError as e:
        sys.exit(f'{app} does not answer: {e}')


def formats(wanted, ids, original=()):
    """[(name, score, specifications)]. ids: language -> its number. Conditions of one sort count when one fits, or all when they are required."""
    language = lambda name, no=False: {'name': ('not ' if no else '') + name, 'implementation': 'LanguageSpecification', 'negate': no, 'required': no, 'fields': [{'name': 'value', 'value': ids[name]}]}
    title = lambda text, no=False: {'name': ('not ' if no else '') + 'in the title', 'implementation': 'ReleaseTitleSpecification', 'negate': no, 'required': True, 'fields': [{'name': 'value', 'value': text}]}
    family = {w: [n for n in [w, *VARIANTS.get(w, [])] if n in ids] for w in wanted}
    mine = [n for names in family.values() for n in names]
    out = []
    for i, w in enumerate(wanted):
        score = 100 if i == 0 else 60 if i == 1 else 30
        out.append((w, score, [language(n) for n in family[w]]))
        if w in WORDS:
            out.append((w + ' by its title', score, [title(WORDS[w])] + [language(n, True) for n in family[w]]))
    out.append(('other languages too', -40, [language(n) for n, i in ids.items() if i > 0 and n not in mine]))
    out.append(('many languages', -30, [title(r'\bmulti\b')]))
    words = [title(WORDS[w], True) for w in wanted if w in WORDS]
    out.append(('none of the languages', NEVER, [language(n, True) for n in [*mine, *original]] + ([] if original else words)))
    if original:  # Only in the language it was made in: an American film in Korean gets no points for that, and is refused by the points it loses
        out.append(('its own language', 45, [language('Original')]))
    # A language named after the year or the season, so that a title like The Italian Job is no problem
    named, beside = '|'.join(words for l, words in FOREIGN.items() if l not in [*mine, *original]), '|'.join(['dual', 'multi'] + [BESIDE[w] for w in wanted if w in BESIDE])
    out.append(('another language in its title', NEVER, [title(rf'^(?!.*\b({beside})\b).*\b((19|20)\d\d|s\d\d(e\d+)?)\b.*\b({named})\b')]))
    return out


def clear(app):
    """Take the scores of the old rule away, and then the formats"""
    for f in ask(app, '/customformat'):
        if f['name'].startswith(MARK):
            ask(app, f'/customformat/{f["id"]}', 'DELETE')


def put(app, wanted, original=()):
    ids = {l['name']: l['id'] for l in ask(app, '/language')}
    unknown = [w for w in wanted if ids.get(w, 0) <= 0]
    if unknown:
        sys.exit(f'{app} does not know: {", ".join(unknown)}. Nothing changed there. It knows: {", ".join(sorted(n for n, i in ids.items() if i > 0))}')
    profiles = ask(app, '/qualityprofile')
    folder = ROOT + '/backups/languages'
    os.makedirs(folder, exist_ok=True)
    with open(f'{folder}/{app}-{time.strftime("%Y-%m-%d-%H%M%S")}.json', 'w') as f:
        json.dump({'profiles': profiles, 'formats': ask(app, '/customformat')}, f, indent=1)
    clear(app)
    scores = {}
    for name, score, specifications in formats(wanted, ids, [o for o in original if ids.get(o, 0) > 0]) if wanted else []:
        scores[ask(app, '/customformat', 'POST', {'name': MARK + name, 'includeCustomFormatWhenRenaming': False, 'specifications': specifications})['id']] = score
    for p in ask(app, '/qualityprofile'):
        for i in p['formatItems']:
            i['score'] = scores.get(i['format'], i['score'])
        if 'language' in p:  # Radarr wants the original language by itself, which would refuse the dub of a foreign film
            p['language'] = {'id': -1, 'name': 'Any'} if wanted else {'id': -2, 'name': 'Original'}
        ask(app, f'/qualityprofile/{p["id"]}', 'PUT', p)
    print(f'{app}: ' + (f'only {" and ".join(wanted)}, in all {len(profiles)} quality profiles' + (f'. What was made in {", ".join(o for o in original if ids.get(o, 0) > 0)} may stay so' if original else '') if wanted else 'no rule any more'))


def show():
    for app in PORTS:
        names = {f['id']: f['name'] for f in ask(app, '/customformat') if f['name'].startswith(MARK)}
        if not names:
            print(f'{app}: no rule, any language')
            continue
        p = ask(app, '/qualityprofile')[0]
        print(f'{app}: ' + ', '.join(f'{names[i["format"]][len(MARK):]} {i["score"] if i["score"] != NEVER else "refused"}' for i in sorted(p['formatItems'], key=lambda i: -i['score']) if i['format'] in names))


def main(args):
    if args == ['show']:
        return show()
    if args == ['off'] or args[:1] == ['set'] and len(args) > 1 and args[1] != '--original':
        cut = args.index('--original') if '--original' in args else len(args)
        known = {l['name'] for app in PORTS for l in ask(app, '/language')}
        unknown = [l for l in args[1:cut] + args[cut + 1:] if l not in known]  # one of the two may know fewer
        if unknown:
            sys.exit(f'Not known: {", ".join(unknown)}. Nothing changed.')
        for app in PORTS:
            put(app, list(dict.fromkeys(args[1:cut])), list(dict.fromkeys(args[cut + 1:])))
        return
    sys.exit(__doc__)


if __name__ == '__main__':
    main(sys.argv[1:])
