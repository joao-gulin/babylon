"""The page's scripts share one space for names: a name used twice stops a whole script."""
import collections, pathlib, re, unittest

UI = pathlib.Path(__file__).resolve().parent.parent / 'app/ui'


class Names(unittest.TestCase):
    def test_no_name_is_used_twice(self):
        used = collections.defaultdict(set)
        for f in UI.glob('*.js'):
            for line in f.read_text().splitlines():
                if m := re.match(r'(?:async )?function (\w+)', line):
                    used[m[1]].add(f.name)
                elif m := re.match(r'(?:const|let) (.*)', line):
                    first = re.match(r'[{\[]([^}\]]*)[}\]]', m[1])
                    for name in re.findall(r'\w+', first[1]) if first else re.findall(r'(?:^|, )(\w+)(?= = )', m[1].split('=>')[0]):
                        used[name].add(f.name)
        self.assertGreater(len(used), 50)
        self.assertEqual({n: sorted(f) for n, f in used.items() if len(f) > 1}, {})

    def test_every_script_is_on_the_page(self):
        page = (UI / 'index.html').read_text()
        self.assertEqual([f.name for f in UI.glob('*.js') if f'src="{f.name}"' not in page], [])


class Places(unittest.TestCase):
    def test_find_leads_to_headings_that_are_there(self):
        page, script = (UI / 'index.html').read_text(), (UI / 'help.js').read_text()
        parts = re.findall(r"\['([^']+)', '[^']*'\]", re.search(r'const SETUP_PARTS = (.*)', script)[1])
        asked = [('setup', p) for p in parts] + re.findall(r"jump\('(\w+)', '([^']+)'\)", script)
        self.assertGreater(len(parts), 5)
        for section, title in asked:
            inside = re.search(rf'<section id="{section}".*?</section>', page, re.S)[0]
            self.assertRegex(inside, rf'<h2[^>]*>{re.escape(title)}</h2>')


if __name__ == '__main__':
    unittest.main()
