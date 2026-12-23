"""skill_size gate: the allowance ratchet, which needs git history.

The pass/fail fixtures under tests/fixtures/checks/skill_size cover what the
gate can see without history (ceiling, allowance exceeded, stale or orphan
allowance). These tests build a throwaway repo with an origin/main merge base
to cover the part that compares against it: allowances only shrink and no new
ones are added.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GATE = Path(__file__).resolve().parent.parent / "scripts" / "checks" / "skill_size.py"


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
                        "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"})


class SkillSizeRatchet(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        git(self.root, "init", "-q", "-b", "main")
        self.skill("legacy", 30)
        self.skill("other", 5)
        self.config({"legacy": 30})
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.root, "checkout", "-qb", "change")

    def tearDown(self):
        self.tmp.cleanup()

    def skill(self, name, body_lines):
        d = self.root / ".claude" / "skills" / name
        d.mkdir(parents=True, exist_ok=True)
        lines = ["---", f"name: {name}", "description: x. Does not trigger otherwise.", "---"]
        lines += [f"line {i}" for i in range(body_lines - len(lines))]
        (d / "SKILL.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def config(self, allowances):
        d = self.root / "scripts" / "checks"
        d.mkdir(parents=True, exist_ok=True)
        (d / "harness-config.json").write_text(json.dumps({
            "layout": {"skill_globs": [".claude/skills/**/SKILL.md"], "agent_globs": []},
            "skill_max_lines": 20,
            "skill_size_allowances": allowances,
        }), encoding="utf-8")

    def run_gate(self):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "change", "--allow-empty")
        return subprocess.run([sys.executable, str(GATE), str(self.root)],
                              capture_output=True, text=True)

    def test_unchanged_allowance_passes(self):
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_shrinking_allowance_passes(self):
        self.skill("legacy", 25)
        self.config({"legacy": 25})
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_raising_an_allowance_fails(self):
        self.skill("legacy", 40)
        self.config({"legacy": 40})
        r = self.run_gate()
        self.assertEqual(r.returncode, 1)
        self.assertIn("raised from 30 to 40", r.stdout)

    def test_adding_an_allowance_fails(self):
        self.skill("other", 35)
        self.config({"legacy": 30, "other": 35})
        r = self.run_gate()
        self.assertEqual(r.returncode, 1)
        self.assertIn("skill_size_allowances['other'] is new", r.stdout)

    def test_invalid_current_allowances_report_findings(self):
        for value in (None, [], "30", {"legacy": "30"}, {"legacy": True}, {"legacy": -1}):
            with self.subTest(value=value):
                self.config(value)
                r = self.run_gate()
                self.assertEqual(r.returncode, 1)
                self.assertIn("must be", r.stdout)
                self.assertNotIn("Traceback", r.stderr)

    def test_invalid_base_config_reports_findings(self):
        cfg = self.root / "scripts/checks/harness-config.json"
        cfg.write_text("null")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "invalid base")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.config({"legacy": 30})
        r = self.run_gate()
        self.assertEqual(r.returncode, 1)
        self.assertIn("merge base", r.stdout)
        self.assertNotIn("Traceback", r.stderr)

    def test_invalid_base_allowances_report_findings(self):
        self.config({"legacy": "30"})
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "invalid base allowance")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.config({"legacy": 30})
        r = self.run_gate()
        self.assertEqual(r.returncode, 1)
        self.assertIn("merge base", r.stdout)
        self.assertNotIn("Traceback", r.stderr)

    def test_first_introduction_of_allowances_is_accepted(self):
        # The merge base has no allowance list yet: the baseline is being recorded.
        cfg = self.root / "scripts" / "checks" / "harness-config.json"
        data = json.loads(cfg.read_text())
        del data["skill_size_allowances"]
        cfg.write_text(json.dumps(data))
        self.skill("legacy", 5)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "no allowances")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.skill("legacy", 30)
        self.config({"legacy": 30})
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout)


if __name__ == "__main__":
    unittest.main()
