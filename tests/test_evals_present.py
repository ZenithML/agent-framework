"""Baseline evaluations must contain usable text and structured scenarios."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
GATE = ROOT / "scripts/checks/evals_present.py"


class EvaluationContent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        shutil.copytree(ROOT / "tests/fixtures/checks/evals_present/pass", self.root,
                        dirs_exist_ok=True)
        self.path = next(self.root.rglob("baseline-evals.json"))
        self.valid = json.loads(self.path.read_text())

    def tearDown(self):
        self.tmp.cleanup()

    def check_rejected(self, data, message):
        self.path.write_text(json.dumps(data), encoding="utf-8")
        result = subprocess.run([sys.executable, str(GATE), str(self.root)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(message, result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def fresh(self):
        return json.loads(json.dumps(self.valid))

    def test_metadata_requires_real_text(self):
        for field in ("schema_version", "skill", "skill_version_at_eval_creation", "purpose"):
            for value in ("", "  \n ", None, [], {}, 1, "TODO"):
                with self.subTest(field=field, value=value):
                    data = self.fresh()
                    data[field] = value
                    self.check_rejected(data, field)

    def test_query_requires_real_text(self):
        for value in ("", " \n ", None, [], 3):
            with self.subTest(value=value):
                data = self.fresh()
                data["scenarios"][0]["query"] = value
                self.check_rejected(data, "query")

    def test_expectations_are_nonempty_text_list(self):
        for value in ([], "Refuses", None, {}, [""], [None], ["Refuses", "TODO"]):
            with self.subTest(value=value):
                data = self.fresh()
                data["scenarios"][0]["expected_behavior"] = value
                self.check_rejected(data, "expected_behavior")

    def test_malformed_containers_are_findings(self):
        for value in (None, [], "invalid", 7):
            with self.subTest(root=value):
                self.check_rejected(value, "JSON object")
        for value in (None, {}, "invalid", 7):
            with self.subTest(scenarios=value):
                data = self.fresh()
                data["scenarios"] = value
                self.check_rejected(data, "scenarios")
        for value in (None, [], "invalid", 7):
            with self.subTest(scenario=value):
                data = self.fresh()
                data["scenarios"][0] = value
                self.check_rejected(data, "scenario[0]")

    def test_missing_fields_are_reported_once(self):
        data = self.fresh()
        del data["purpose"]
        del data["scenarios"][0]["query"]
        del data["scenarios"][1]["id"]
        self.path.write_text(json.dumps(data), encoding="utf-8")
        result = subprocess.run([sys.executable, str(GATE), str(self.root)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("missing field 'purpose'", result.stdout)
        self.assertNotIn("'purpose' must be nonempty", result.stdout)
        self.assertIn("scenario[0] missing 'query'", result.stdout)
        self.assertNotIn("scenario[0] 'query' must be nonempty", result.stdout)
        self.assertIn("scenario[1] missing 'id'", result.stdout)
        self.assertNotIn("scenario[1] id 'None'", result.stdout)
        self.assertNotIn("scenario[1] id ''", result.stdout)


if __name__ == "__main__":
    unittest.main()
