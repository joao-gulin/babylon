"""Do the parts of the project fit together? Looks only at files that git has, so something that exists only on your computer is found here."""
import ast, json, os, pathlib, re, subprocess, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
FILES = subprocess.run(['git', 'ls-files', '-co', '--exclude-standard'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split('\n')[:-1]
read = lambda f: (ROOT / f).read_text()
CATALOG = json.loads(read('catalog.json'))


class Catalogue(unittest.TestCase):
    def test_every_button_has_its_script(self):
        for t in CATALOG['tasks']:
            for word in t['command']:
                word = word.removeprefix('{root}/')
                if word.startswith('scripts/'):
                    self.assertIn(word, FILES, t['id'])
                    if word == t['command'][0]:
                        self.assertTrue(os.access(ROOT / word, os.X_OK), f'{word} cannot be run: chmod +x')

    def test_fields(self):
        for t in CATALOG['tasks']:
            asked = {f['id'] for f in t.get('fields', [])}
            used = set(re.findall(r'\{(\w+)\}', ' '.join(t['command']))) - {'root'}
            self.assertEqual(used - asked, set(), t['id'])

    def test_no_id_twice(self):
        for part in ('services', 'tasks', 'timers'):
            ids = [x['id'] for x in CATALOG[part]]
            self.assertEqual(len(ids), len(set(ids)), part)

    def test_services_are_in_compose(self):
        there = set(re.findall(r'^  ([\w-]+):\s*$', read('compose.yaml'), re.M))
        self.assertEqual({s['id'] for s in CATALOG['services']} - there, set())


class Timers(unittest.TestCase):
    def test_every_timer_has_its_files(self):
        for t in CATALOG['timers']:
            for end in ('timer', 'service'):
                self.assertIn(f'systemd/{t["id"]}.{end}', FILES)

    def test_every_service_has_its_script(self):
        units = [f for f in FILES if f.startswith('systemd/') and f.endswith('.service')]
        self.assertGreater(len(units), 3)
        for f in units:
            for script in re.findall(r'@ROOT@/(scripts/[\w.-]+)', read(f)):
                self.assertIn(script, FILES, f)


class Scripts(unittest.TestCase):
    def test_python_can_be_read_and_explains_itself(self):
        for f in FILES:
            if f.startswith('scripts/') and f.endswith('.py'):
                self.assertTrue(ast.get_docstring(ast.parse(read(f), f)), f'{f} does not say what it does')

    def test_shell_can_be_read(self):
        for f in FILES:
            if f.endswith('.sh'):
                r = subprocess.run(['bash', '-n', ROOT / f], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)


class Setup(unittest.TestCase):
    def test_it_counts_its_steps_from_any_folder(self):
        """Runs only the lines about the steps, started from its own folder as people do"""
        text = read('scripts/setup-all.sh'); lines = [l for l in text.splitlines() if l.startswith(('cd ', 'n=0', 'step()'))]
        r = subprocess.run(['bash', '-euc', 'eval "$1"; step Tunarr', 'setup-all.sh', '\n'.join(lines)], cwd=ROOT / 'scripts', capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), f"== 1/{len(re.findall('^step ', text, re.M))} Tunarr", r.stderr)


class App(unittest.TestCase):
    page = '\n'.join(read(f) for f in FILES if f.startswith('app/ui/') and f.endswith('.js'))

    def test_the_app_knows_what_the_page_asks(self):
        known = set(re.findall(r'\w+', re.search(r'generate_handler!\[(.*?)\]', read('app/src-tauri/src/main.rs'), re.S)[1]))
        asked = set(re.findall(r"invoke\('(\w+)'", self.page))
        self.assertGreater(len(asked), 30)
        self.assertEqual(asked - known, set())

    def test_the_app_allows_the_extra_actions(self):
        rust = read('app/src-tauri/src/extras.rs')
        allowed = {(what, a) for what, actions in re.findall(r'\("(\w+)", ((?:"[\w-]+"(?: \| )?)+)\) => "', rust) for a in re.findall(r'"([\w-]+)"', actions)}
        asked = set(re.findall(r"what: '(\w+)', action: '([\w-]+)'", self.page))
        self.assertGreater(len(asked), 3)
        self.assertEqual(asked - allowed, set())

    def test_the_steps_are_the_same_for_people_and_assistants(self):
        there = re.findall(r'^    \("(\w+)", "([^"]+)"', read('app/src-tauri/src/progress.rs').split('pub const STEPS')[1].split('];')[0], re.M)
        here = re.findall(r"^  \{ id: '(\w+)', name: '([^']+)'", read('app/ui/first.js'), re.M)
        self.assertEqual(len(here), 6)
        self.assertEqual([(i, n.removesuffix(' (optional)')) for i, n in there], here)

    def test_one_version_everywhere(self):
        cargo = re.search(r'^version = "(.*)"', read('app/src-tauri/Cargo.toml'), re.M)[1]
        lock = re.search(r'name = "babylon"\nversion = "(.*)"', read('app/src-tauri/Cargo.lock'))[1]
        self.assertEqual({cargo, lock, json.loads(read('app/src-tauri/tauri.conf.json'))['version']}, {cargo})

    def test_packages_can_be_made(self):
        """Tauri looks at these only at the very end of a release"""
        b = json.loads(read('app/src-tauri/tauri.conf.json'))['bundle']
        self.assertIn(b['category'], ('Entertainment', 'Music', 'Photography', 'Utility', 'Video'))
        for f in b['icon']:
            self.assertIn('app/src-tauri/' + f, FILES)


if __name__ == '__main__':
    unittest.main()
