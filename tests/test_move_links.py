import importlib.util, os, tempfile, unittest
spec = importlib.util.spec_from_file_location('move', os.path.join(os.path.dirname(__file__), '../scripts/move-torbox-links.py'))
move = importlib.util.module_from_spec(spec); spec.loader.exec_module(move)

class Links(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.old, self.new, self.lib = (self.t.name + x for x in ('/old/', '/new/', '/lib/'))
        for p, text in {'old/Show/S1/a.mkv': 'same', 'new/[X] Show/S1/a.mkv': 'same', 'new/Other/a.mkv': 'same', 'new/Bad/a.mkv': 'longer text',
                        'old/Film/b.mkv': 'one', 'new/Film/b.mkv': 'other size'}.items():
            p = f'{self.t.name}/{p}'; os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'w').write(text)
        os.makedirs(self.lib)

    def test_same_name_and_size_with_the_nearest_folder(self):
        self.assertEqual(move.match(self.old + 'Show/S1/a.mkv', move.by_name(self.new), self.old, self.new), self.new + '[X] Show/S1/a.mkv')

    def test_another_size_or_a_missing_file_is_no_match(self):
        names = move.by_name(self.new)
        self.assertIsNone(move.match(self.old + 'Film/b.mkv', names, self.old, self.new))
        self.assertIsNone(move.match(self.old + 'gone.mkv', names, self.old, self.new))

    def test_a_missing_and_sign_is_still_the_same_file(self):
        open(self.old + 'Q  A.mkv', 'w').write('x'); open(self.new + 'Q & A.mkv', 'w').write('x')
        self.assertEqual(move.match(self.old + 'Q  A.mkv', move.by_name(self.new), self.old, self.new), self.new + 'Q & A.mkv')

    def test_only_old_links_are_listed_and_swapped(self):
        a, b = self.lib + 'a.mkv', self.lib + 'b.mkv'
        os.symlink(self.old + 'Show/S1/a.mkv', a); os.symlink(self.new + 'Film/b.mkv', b)
        self.assertEqual(list(move.links(self.old, (self.lib,))), [(a, self.old + 'Show/S1/a.mkv')])
        move.point(a, self.new + 'Other/a.mkv')
        self.assertEqual((os.readlink(a), sorted(os.listdir(self.lib))), (self.new + 'Other/a.mkv', ['a.mkv', 'b.mkv']))
