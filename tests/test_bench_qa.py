"""Regression tests for bugs found in an exploratory QA session of sdd-bench (B1 to B5)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
ENTRY = BENCH_SCRIPTS / "sdd-bench"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import cli, validate  # noqa: E402

BASE = "a = 1\nb = 2\n"
CHANGED = "a = 1\nb = 3\n"
TEST_CMD = "python3 -c 'import sys; sys.exit(0 if \"b = 3\" in open(\"m.py\").read() else 1)' {tests}"


def git(repo, *args):
    cmd = ["git", "-c", "user.name=qa", "-c", "user.email=qa@example.com",
           "-c", "commit.gpgsign=false", "-C", repo, *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def run_entry(*argv):
    return subprocess.run([sys.executable, str(ENTRY), *argv], capture_output=True, text=True,
                          timeout=120)


class QaTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def make_repo(self):
        repo = os.path.join(self.dir, "repo")
        os.mkdir(repo)
        git(repo, "init", "-q", ".")
        with open(os.path.join(repo, "m.py"), "w", encoding="utf-8") as handle:
            handle.write(BASE)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "base")
        commit = git(repo, "rev-parse", "HEAD").strip()
        with open(os.path.join(repo, "m.py"), "w", encoding="utf-8") as handle:
            handle.write(CHANGED)
        diff = git(repo, "diff", "--no-color")
        git(repo, "checkout", "--", "m.py")
        return repo, commit, diff

    def task(self, **overrides):
        task = {
            "schema": "sdd-bench/task@1", "id": "t1",
            "source": {"adapter": "jsonl", "dataset": "d"}, "repo": "x", "base_commit": "abc",
            "prompt": "p", "prompt_kind": "feature", "env": {"setup": "true"},
            "test_cmd": "true {tests}",
            "hidden_tests": "--- a/m.py\n+++ b/m.py\n@@ -1 +1 @@\n-a\n+b\n",
            "reference_patch": "--- a/m.py\n+++ b/m.py\n@@ -1 +1 @@\n-a\n+b\n",
            "fail_to_pass": ["t"], "pass_to_pass": [],
        }
        task.update(overrides)
        return task

    def write(self, name, *tasks):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as handle:
            for task in tasks:
                handle.write(json.dumps(task) + "\n")
        return path

    def test_b1_patch_without_a_trailing_newline_still_applies(self):
        repo, commit, diff = self.make_repo()
        marker = ("diff --git a/n.py b/n.py\nnew file mode 100644\n--- /dev/null\n+++ b/n.py\n"
                  "@@ -0,0 +1 @@\n+x\n")
        task = self.task(
            repo=repo, base_commit=commit,
            test_cmd=TEST_CMD,
            hidden_tests=marker.rstrip("\n"), reference_patch=diff.rstrip("\n"))
        path = self.write("t.jsonl", task)
        result = run_entry("validate", path)
        self.assertIn("VALID: t1", result.stdout, result.stdout)
        self.assertEqual(result.returncode, 0)

    def test_b2_lone_surrogate_does_not_crash_check_or_convert(self):
        bad = self.write("bad.jsonl", self.task(id="id\ud800", prompt=""))
        result = run_entry("check", bad)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode, 1)
        good = self.write("good.jsonl", self.task(prompt="x \ud800 y"))
        out = os.path.join(self.dir, "out.jsonl")
        result = run_entry("convert", "--adapter", "jsonl", "--input", good, "--output", out)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode, 0, result.stdout)
        with open(out, encoding="utf-8") as handle:
            self.assertEqual(json.loads(handle.read())["prompt"], "x \ud800 y")

    def test_b3_timeout_must_be_a_positive_finite_number(self):
        path = self.write("t.jsonl", self.task())
        for value in ("nan", "inf", "0", "-1"):
            result = run_entry("validate", path, "--timeout", value)
            self.assertNotIn("Traceback", result.stderr, value)
            self.assertEqual(result.returncode, 2, value)
            self.assertIn("--timeout", result.stderr, value)

    def test_b4_featbench_empty_patch_string_is_left_out_like_a_missing_patch(self):
        from adapters import featbench
        row = {"instance_id": "f", "repo": "o/r", "base_commit": "abc", "problem_statement": "p",
               "patch": [{"filename": "e.py", "status": "modified", "patch": ""},
                         {"filename": "m.py", "status": "modified",
                          "patch": "@@ -1 +1 @@\n-a\n+b\n"}],
               "test_patch": "--- a/t\n+++ b/t\n@@ -1 +1 @@\n-a\n+b\n",
               "FAIL_TO_PASS": ["a"], "PASS_TO_PASS": []}
        path = os.path.join(self.dir, "fb.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
        result = featbench.convert(Path(path), {})
        patch = result["tasks"][0]["reference_patch"]
        self.assertNotIn("e.py", patch)
        self.assertTrue(patch.startswith("diff --git a/m.py b/m.py\n"), patch)

    def test_b5_clone_cannot_take_the_repo_for_a_git_option(self):
        task = self.task(repo="-q@host:path")
        calls = []

        def fake(argv, **kwargs):
            calls.append(argv)
            return 1, "fatal"

        workspace = validate.LocalWorkspace(task, self.dir, 5, False)
        with mock.patch.object(validate, "run_process", fake):
            with self.assertRaises(validate.WorkspaceError):
                workspace.prepare()
        argv = calls[0]
        self.assertIn("--", argv)
        self.assertLess(argv.index("--"), argv.index("-q@host:path"))

    def test_b2_validate_report_is_written_when_task_id_has_a_lone_surrogate(self):
        repo, commit, diff = self.make_repo()
        task = self.task(id="t1\ud800", repo=repo, base_commit=commit,
                         reference_patch=diff.rstrip("\n"))
        path = self.write("sur.jsonl", task)
        report = os.path.join(self.dir, "r.json")
        result = run_entry("validate", path, "--report", report)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        self.assertTrue(os.path.exists(report))
        with open(report, encoding="utf-8") as handle:
            parsed = json.loads(handle.read())
        self.assertEqual(parsed["tasks"][0]["id"], "t1\ud800")

    def test_b2_git_stdin_patch_with_a_lone_surrogate_does_not_crash_apply(self):
        repo, commit, diff = self.make_repo()
        marker = ("diff --git a/n.py b/n.py\nnew file mode 100644\n--- /dev/null\n+++ b/n.py\n"
                  "@@ -0,0 +1 @@\n+# \ud800\n")
        task = self.task(repo=repo, base_commit=commit, hidden_tests=marker,
                         reference_patch=diff.rstrip("\n"))
        path = self.write("sur_patch.jsonl", task)
        result = run_entry("validate", path)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        self.assertRegex(result.stdout, r"(?m)^(VALID|INVALID|ERROR): t1")

    def test_b2_output_with_a_lone_surrogate_id_prints_under_strict_utf8_locale(self):
        path = self.write("out_sur.jsonl", self.task(id="id\ud800", prompt=""))
        env = dict(os.environ, LC_ALL="C.UTF-8")
        env.pop("PYTHONIOENCODING", None)
        result = subprocess.run([sys.executable, str(ENTRY), "check", path], env=env,
                                capture_output=True, text=True, timeout=120)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("FAIL: id\\ud800: prompt", result.stdout)


if __name__ == "__main__":
    unittest.main()
