"""Required evaluation coverage must not disappear through a stale skill name."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
GATE = ROOT / "scripts/checks/evals_present.py"
NAME = "example-evaluated-skill"


class EvaluationCoverage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        shutil.copytree(ROOT / "tests/fixtures/checks/evals_present/pass", self.root,
                        dirs_exist_ok=True)
        self.path = self.root / "scripts/checks/harness-config.json"
        self.cfg = json.loads(self.path.read_text())

    def tearDown(self):
        self.tmp.cleanup()

    def run_gate(self, required):
        self.cfg["evals_required"] = required
        self.path.write_text(json.dumps(self.cfg))
        return subprocess.run([sys.executable, str(GATE), str(self.root)],
                              capture_output=True, text=True)

    def test_unknown_required_skill_fails(self):
        for required in (["missing-skill"], [NAME, "missing-skill"]):
            with self.subTest(required=required):
                result = self.run_gate(required)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("missing-skill", result.stdout)

    def test_deleted_last_required_skill_fails(self):
        shutil.rmtree(self.root / ".claude/skills")
        result = self.run_gate([NAME])
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(NAME, result.stdout)

    def test_malformed_coverage_is_a_finding(self):
        for value in (None, NAME, {}, [None], [1], [[NAME]], [""]):
            with self.subTest(value=value):
                result = self.run_gate(value)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("evals_required", result.stdout)
                self.assertNotIn("Traceback", result.stderr)

    def test_explicit_empty_coverage_still_passes(self):
        result = self.run_gate([])
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_discovered_default_and_valid_coverage_pass(self):
        self.cfg.pop("evals_required", None)
        self.path.write_text(json.dumps(self.cfg))
        result = subprocess.run([sys.executable, str(GATE), str(self.root)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.run_gate([NAME]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
