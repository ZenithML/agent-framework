"""Malformed routing labels must produce findings, never a gate crash."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent


class TriggerGate(unittest.TestCase):
    def test_non_string_routes_are_findings(self):
        for value in ([], {}, 7, True):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / 'fixture'
                shutil.copytree(ROOT / 'tests/fixtures/checks/trigger_evals/pass', root)
                path = root / '.claude/skills/alpha-skill/evaluations/trigger-evals.json'
                items = json.loads(path.read_text())
                next(item for item in items if not item['should_trigger'])['routes_to'] = value
                path.write_text(json.dumps(items))
                proc = subprocess.run([sys.executable, str(ROOT / 'scripts/checks/trigger_evals.py'), str(root)], capture_output=True, text=True)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn('routes_to must be a string', proc.stdout)
                self.assertNotIn('Traceback', proc.stderr)


if __name__ == '__main__':
    unittest.main()
