"""The MCP server and the scripts it speaks for must agree. Nothing is run."""
import ast, os, re, unittest

ROOT = os.path.join(os.path.dirname(__file__), '..')


def read(path):
    with open(os.path.join(ROOT, path), encoding='utf8') as f: return f.read()


class Attention(unittest.TestCase):
    def test_the_tool_offers_the_kinds_the_script_makes(self):
        calls = [n for n in ast.walk(ast.parse(read('scripts/attention.py'))) if isinstance(n, ast.Call) and getattr(n.func, 'id', '') == 'item']
        made = {ast.literal_eval(n.args[0]) for n in calls}
        self.assertEqual(made, set(re.findall(r'"(\w+)"', re.search(r'const KINDS: .*?= \[(.*?)\];', read('app/src-tauri/src/mcp.rs'), re.S)[1])))


if __name__ == '__main__':
    unittest.main()
