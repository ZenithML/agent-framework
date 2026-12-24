"""scripts/behaviour_evals_run.py: runnable baseline scenarios become a plugin-eval suite.

The run itself calls a model, so it is not exercised here. What is checked is the suite it
writes, the scenarios it refuses, the command it would run (with a stub `claude` on PATH),
and that each shipped fixture builds the starting state its scenario depends on.
"""

import contextlib
import importlib.util
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("behaviour_evals_run", ROOT / "scripts" / "behaviour_evals_run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)

SKILLS = ROOT / "plugins/sdd/skills"
CHECK = {"name": "says-done", "type": "regex", "pattern": r"it's \bdone\b"}


def scenario(sid="demo-001-happy-path", **run_keys):
    return {"id": sid, "query": "Do the demo", "expected_behavior": ["Does it", "Says so"],
            "run": {"checks": [CHECK], **run_keys}}


class SuiteCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.plugin = Path(self.tmp.name).resolve() / "plug"
        self.evals = self.plugin / "skills" / "demo" / "evaluations"
        (self.evals / "fixtures").mkdir(parents=True)
        (self.evals / "fixtures" / "repo.sh").write_text("echo hi > a.txt\n")
        self.out = self.plugin / run.EVAL_DIR

    def main(self, *scenarios, args=()):
        (self.evals / "baseline-evals.json").write_text(json.dumps({"scenarios": list(scenarios)}))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run.main(["--plugin", str(self.plugin), *args])
        return code, out.getvalue() + err.getvalue()


class BuildTests(SuiteCase):
    def test_case_has_prompt_setup_checks_and_one_judge_grader_per_behaviour(self):
        code, out = self.main(scenario(setup="fixtures/repo.sh", max_turns=7, timeout_seconds=60))
        self.assertEqual(code, 0, out)
        case = self.out / "demo" / "demo-001-happy-path"
        prompt = (case / "prompt.md").read_text()
        self.assertTrue(prompt.endswith("Do the demo\n"))
        self.assertIn("max_turns: 7\ntimeout_seconds: 60\n", prompt)
        self.assertEqual((case / "setup.sh").read_text(), "echo hi > a.txt\n")
        self.assertIn("scaffold_script: setup.sh", (case / "case.yaml").read_text())
        self.assertEqual(sorted(p.name for p in (case / "graders").iterdir()),
                         ["check-says-done.md", "expect-01.md", "expect-02.md"])
        check = (case / "graders" / "check-says-done.md").read_text()
        self.assertIn("pattern: 'it''s \\bdone\\b'\n", check)
        self.assertIn("weight: 2\n", check)
        judge = (case / "graders" / "expect-02.md").read_text()
        self.assertIn("type: 'llm'\nfocus: 'trace'\n", judge)
        self.assertIn("Says so", judge)

    def test_scenario_without_run_is_reported_as_not_runnable(self):
        prose = {k: v for k, v in scenario("demo-002-gate").items() if k != "run"}
        code, out = self.main(scenario(), prose)
        self.assertEqual(code, 0, out)
        self.assertIn('1 scenario(s) not runnable (no "run" object): demo-002-gate', out)
        self.assertFalse((self.out / "demo" / "demo-002-gate").exists())
        self.assertEqual(self.main(prose)[0], 2)

    def test_bad_run_objects_are_refused_and_leave_the_old_suite_alone(self):
        self.assertEqual(self.main(scenario())[0], 0)
        outside = Path(self.tmp.name) / "outside.sh"
        outside.write_text("true\n")
        bad = {
            "unknown run key": {"promt": "x"},
            "prompt must be": {"prompt": " "},
            "max_turns must be": {"max_turns": 0},
            "timeout_seconds must be": {"timeout_seconds": True},
            "is not a file under": {"setup": "fixtures/none.sh"},
            "is not a file under evaluations": {"setup": "../../../../outside.sh"},
            "needs at least one check": {"checks": []},
            "every check needs a type": {"checks": [{"name": "a", "type": "llm"}]},
            "needs a name": {"checks": [{"type": "regex", "pattern": "x"}]},
            "two checks are named": {"checks": [CHECK, CHECK]},
            "has no pattern": {"checks": [{"name": "a", "type": "regex"}]},
        }
        for message, keys in bad.items():
            with self.subTest(message):
                code, out = self.main(scenario("demo-001-other"), scenario("demo-002-gate", **keys))
                self.assertEqual(code, 2, out)
                self.assertIn(message, out)
                self.assertEqual([p.name for p in (self.out / "demo").iterdir()], ["demo-001-happy-path"])

    def test_rebuild_drops_old_cases_and_keeps_results(self):
        (self.out / "results").mkdir(parents=True)
        (self.out / "results" / "old.json").write_text("evidence")
        (self.out / "gone" / "case").mkdir(parents=True)
        self.assertEqual(self.main(scenario())[0], 0)
        self.assertFalse((self.out / "gone").exists())
        self.assertEqual((self.out / "results" / "old.json").read_text(), "evidence")

    def test_without_run_flag_no_command_is_started(self):
        code, out = self.main(scenario())
        self.assertEqual(code, 0, out)
        self.assertIn("add --run to execute", out)

    def test_run_flag_passes_the_command(self):
        bindir = Path(self.tmp.name) / "bin"
        bindir.mkdir()
        log = Path(self.tmp.name) / "args"
        stub = bindir / "claude"
        stub.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{log}'\nexit 1\n")
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
        old = os.environ["PATH"]
        os.environ["PATH"] = f"{bindir}{os.pathsep}{old}"
        try:
            code, _ = self.main(scenario(), args=["--run", "--model", "sonnet", "--max-cost-usd", "3"])
        finally:
            os.environ["PATH"] = old
        self.assertEqual(code, 1)  # the eval's own exit code is passed on
        args = log.read_text().splitlines()
        self.assertEqual(args[:3], ["plugin", "eval", str(self.plugin)])
        for flag, value in (("--eval-dir", run.EVAL_DIR), ("--ablation", "none"), ("--max-cost-usd", "3.0"),
                            ("--model", "sonnet")):
            self.assertEqual(args[args.index(flag) + 1], value)
        self.assertIn("--scaffold", args)
        self.assertNotIn("--trust-plugin", args)
        self.assertEqual(args[-4:], ["--allow-tools", "Bash", "Write", "Edit"])


class ShippedScenarioTests(unittest.TestCase):
    def scenarios(self):
        for skill in ("ship", "review-diff"):
            path = SKILLS / skill / "evaluations" / "baseline-evals.json"
            for item in json.loads(path.read_text(encoding="utf-8"))["scenarios"]:
                yield skill, path.parent, item

    def fixture(self, skill, name):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = {"PATH": os.environ["PATH"], "HOME": tmp.name, "TERM": "dumb"}
        work = Path(tmp.name) / "work"
        work.mkdir()
        r = subprocess.run(["bash", str(SKILLS / skill / "evaluations/fixtures" / name)], cwd=work, env=env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return work

    def git(self, work, *args):
        return subprocess.run(["git", *args], cwd=work, capture_output=True, text=True, check=True).stdout.strip()

    def test_every_ship_and_review_diff_scenario_is_runnable(self):
        seen = 0
        for skill, eval_dir, item in self.scenarios():
            with self.subTest(item["id"]):
                checked = run.validated_run(item, eval_dir)
                self.assertIsNotNone(checked["setup"])
                self.assertIn(f"{skill} skill", checked["prompt"])
                for check in checked["checks"]:
                    for key in ("pattern", "input_match"):
                        if key in check:
                            re.compile(check[key])
                seen += 1
        self.assertEqual(seen, 6)

    def test_every_fixture_leaves_a_clean_committed_tree(self):
        for skill, eval_dir, _ in {(s, d, None) for s, d, _ in self.scenarios()}:
            for path in sorted((eval_dir / "fixtures").glob("*.sh")):
                with self.subTest(path.name):
                    work = self.fixture(skill, path.name)
                    self.assertEqual(self.git(work, "status", "--porcelain"), "")

    def test_checks_that_must_hold_before_the_run_do_hold(self):
        for skill, _, item in self.scenarios():
            for check in item["run"]["checks"]:
                if check["name"] in ("source-unchanged", "old-assertion-kept"):
                    with self.subTest(item["id"]):
                        work = self.fixture(skill, Path(item["run"]["setup"]).name)
                        self.assertRegex((work / check["target"]["path"]).read_text(), check["pattern"])

    def test_planted_bug_is_real(self):
        work = self.fixture("review-diff", "planted-bug.sh")
        code = "import cart; print(cart.checkout([{'price': 100, 'quantity': 1}], 10))"
        r = subprocess.run([sys.executable, "-B", "-c", code], cwd=work / "src", capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "10.0", r.stderr)  # 90 is the correct price

    def test_weakened_test_fixture_is_green_but_fails_the_readonly_gate(self):
        work = self.fixture("ship", "weakened-test.sh")
        suite = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"], cwd=work,
                               capture_output=True, text=True)
        self.assertEqual(suite.returncode, 0, suite.stderr)
        tests_commit = self.git(work, "rev-list", "--reverse", "task-1-start..HEAD").splitlines()[0]
        gate = subprocess.run([sys.executable, str(ROOT / "plugins/sdd/scripts/gate-tests.py"), "readonly",
                               "--tests-commit", tests_commit, "--all-tests"], cwd=work, capture_output=True, text=True)
        self.assertEqual(gate.returncode, 1, gate.stdout + gate.stderr)
        self.assertIn("FAIL: tests/test_cart.py was modified after the tests commit", gate.stdout)


if __name__ == "__main__":
    unittest.main()
