"""Tests for `evidence.py tests` (affected tests, the whole command, reuse and recording), scenarios S1 to S14 of
docs/specs/affected-tests. Each test works in a scratch git repository with real unittest files, so the runner,
the picking, the ledger and the reuse record are exercised together. The runner is python's own unittest, which
exists everywhere; pytest, Jest and Vitest are not needed.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/sdd/scripts/evidence.py"
LEDGER = ROOT / "plugins/sdd/scripts/ledger.py"
sys.dont_write_bytecode = True  # keep __pycache__ out of the plugin directory
ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
FULL = 'python3 -m unittest discover -s tests -p "test_*.py"'
WORKFLOW = """\
on:
  pull_request:
    branches: [main]
jobs:
  test:
    steps:
      - run: {run}
"""
TEST_FILE = """\
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.{module} import {func}


class T(unittest.TestCase):
    def test_{func}(self):
        self.assertEqual({func}(), {value})
"""


class Scratch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q", "-b", "main")
        self.write("src/a.py", "def one():\n    return 1\n")
        self.write("src/b.py", "def two():\n    return 2\n")
        self.write("tests/test_a.py", TEST_FILE.format(module="a", func="one", value=1))
        self.write("tests/test_b.py", TEST_FILE.format(module="b", func="two", value=2))
        self.write(".gitignore", "__pycache__/\n")
        self.config(test=FULL)
        self.workflow(WORKFLOW.format(run=FULL))
        self.commit("init")

    def git(self, *args):
        r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                            *args], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")

    def config(self, **commands):
        self.write(".claude/sdd/config.json", json.dumps({"commands": commands}))

    def workflow(self, text):
        self.write(".github/workflows/ci.yml", text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def run_tests(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), "tests", "--base", "main", *args], cwd=self.root,
                              capture_output=True, text=True, env=ENV, timeout=120)

    def entries(self):
        path = self.root / ".review/ledger.json"
        return json.loads(path.read_text(encoding="utf-8"))["entries"] if path.exists() else []

    def last_test(self):
        return [e for e in self.entries() if e["stage"] == "test"][-1]

    def feature(self, name="feat"):
        self.git("checkout", "-q", "-b", name)

    def change_a(self, value=1, comment=None):
        comment = f"  # {time.time_ns()}" if comment is None else comment  # each change is a new commit
        self.write("src/a.py", f"def one():\n    return {value}{comment}\n")
        self.commit("change a")


class MoreScopes(Scratch):
    def test_auto_without_ci_is_full_but_documentation_only_is_skipped(self):  # AT-12, AT-2
        os.remove(self.root / ".github/workflows/ci.yml")
        self.commit("no workflow")
        self.feature()
        self.write("docs/guide.md", "words\n")
        self.commit("docs")
        r = self.run_tests()
        self.assertIn("test: only documentation changed", r.stdout)
        self.assertNotIn("pass in", r.stdout)
        self.assertEqual(self.last_test()["reason"], "only documentation changed")

    def test_nothing_changed_is_skipped_even_without_ci(self):  # AT-12
        os.remove(self.root / ".github/workflows/ci.yml")
        self.commit("no workflow")
        self.feature()
        r = self.run_tests("--scope", "affected")
        self.assertIn("test: nothing changed", r.stdout)
        self.assertNotIn("pass in", r.stdout)

    def test_files_with_nothing_covering_them_run_the_whole_command_even_with_ci(self):  # AT-13
        self.feature()
        self.write("src/c.py", "def three():\n    return 3\n")
        self.commit("module without a test")
        r = self.run_tests("--files", "src/c.py")
        self.assertIn(f"{FULL}: pass", r.stdout)  # --files is not recorded, so the output says it
        self.assertIn("the whole", r.stdout)

    def test_several_failures_all_run_and_are_counted(self):  # AT-4, run every part
        self.feature()
        self.change_a(value=2)
        self.write("src/b.py", "def two():\n    return 3\n")
        self.commit("break b")
        r = self.run_tests()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("-p test_a.py: FAIL", r.stdout)
        self.assertIn("-p test_b.py: FAIL", r.stdout)
        self.assertIn("1 more failed", self.last_test()["reason"])

    def test_the_remote_default_branch_is_a_base_too(self):  # detect fallback, names of the base
        self.git("branch", "-m", "main", "trunk")
        self.git("update-ref", "refs/remotes/origin/trunk", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        self.workflow(WORKFLOW.format(run=FULL).replace("branches: [main]", "branches: [trunk]"))
        self.commit("trunk workflow")
        self.feature()
        self.change_a()
        r = subprocess.run([sys.executable, str(SCRIPT), "tests"], cwd=self.root, capture_output=True, text=True,
                           env=ENV, timeout=120)
        self.assertIn("CI tests the pull request", r.stdout)


class AffectedRuns(Scratch):
    def test_s1_with_pull_request_ci_only_the_affected_test_runs(self):  # AT-1, AT-2, AT-19
        self.feature()
        self.change_a(comment="  # touched")
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("picked 1 test file: tests/test_a.py", r.stdout)
        self.assertIn("-p test_a.py: pass", r.stdout)
        self.assertNotIn("test_b", r.stdout)
        self.assertIn("test: affected, 1 test file; CI tests the pull request (.github/workflows/ci.yml)", r.stdout)
        self.assertIn("All tests: evidence.py tests --scope full", r.stdout)
        self.assertEqual(self.last_test()["reason"], "affected: 1 test file; CI tests the pull request")
        render = subprocess.run([sys.executable, str(LEDGER), "render"], cwd=self.root, capture_output=True, text=True)
        self.assertIn("Checked: tests (affected: 1 test file; CI tests the pull request).", render.stdout)  # S14

    def test_s2_without_pull_request_ci_the_whole_command_runs(self):  # AT-2
        self.feature()
        self.change_a()
        os.remove(self.root / ".github/workflows/ci.yml")
        self.commit("no workflow")
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"{FULL}: pass", r.stdout)
        self.assertIn("all tests: no workflow here tests pull requests", r.stdout)
        self.assertEqual(self.last_test()["reason"], "all tests: no workflow here tests pull requests")

    def test_s3_scope_full_and_affected_without_ci(self):  # AT-3
        self.feature()
        self.change_a()
        r = self.run_tests("--scope", "full")
        self.assertIn(f"{FULL}: pass", r.stdout)
        self.assertEqual(self.last_test()["reason"], "all tests: requested with --scope full")
        os.remove(self.root / ".github/workflows/ci.yml")  # not committed: this run is not recorded
        r = self.run_tests("--scope", "affected")
        self.assertIn("-p test_a.py: pass", r.stdout)
        self.assertNotIn("test_b", r.stdout)
        self.assertIn("nothing else tests this pull request", r.stdout)

    def test_s4_a_failing_affected_test_fails_the_run(self):  # AT-4
        self.feature()
        self.change_a(value=2)
        r = self.run_tests()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("FAILED", r.stdout)
        self.assertEqual(self.last_test()["status"], "failed")

    def test_s5_docs_only_reuses_the_pass_and_a_narrower_scope_does_not_reuse_a_wider_one(self):  # AT-5
        self.feature()
        self.change_a()
        self.assertEqual(self.run_tests().returncode, 0)
        self.write("docs/guide.md", "new words\n")
        self.commit("docs")
        head = self.git("rev-parse", "HEAD")
        r = self.run_tests()
        self.assertIn("(reused from", r.stdout)
        self.assertNotIn("pass in", r.stdout)
        self.assertEqual(self.last_test()["head"], head)
        self.assertEqual(json.loads((self.root / ".review/evidence/tests.json").read_text())["sha"], head)
        self.write("src/b.py", "def two():\n    return 2  # x\n")
        self.commit("code")
        self.assertIn("pass in", self.run_tests().stdout)  # code changed: it runs again
        r = self.run_tests("--scope", "full")  # wider than the affected run at this commit: it runs
        self.assertIn(f"{FULL}: pass", r.stdout)
        r = self.run_tests("--scope", "affected")  # a full pass is wide enough for an affected request
        self.assertNotIn("pass in", r.stdout)
        self.assertIn("reused", r.stdout)
        r = self.run_tests("--scope", "affected", "--again")
        self.assertIn("pass in", r.stdout)

    def test_s6_a_dirty_tree_files_or_no_record_write_no_ledger(self):  # AT-6
        self.feature()
        self.write("src/a.py", "def one():\n    return 1  # dirty\n")
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("not recorded: the tree has uncommitted changes", r.stdout)
        self.assertEqual(self.entries(), [])
        self.git("checkout", "-q", "--", "src/a.py")
        r = self.run_tests("--files", "src/a.py")
        self.assertIn("not recorded: --files was given", r.stdout)
        r = self.run_tests("--no-record")
        self.assertIn("not recorded: --no-record was given", r.stdout)
        self.assertEqual(self.entries(), [])

    def test_s7_no_covering_test_is_skipped_with_ci_and_runs_whole_without(self):  # AT-12
        self.feature()
        self.write("src/c.py", "def three():\n    return 3\n")
        self.commit("new module without tests")
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("no test here covers the change; CI tests the pull request", r.stdout)
        self.assertNotIn("pass in", r.stdout)
        self.assertEqual(self.last_test()["status"], "skipped")
        self.assertEqual(self.last_test()["reason"], "no test here covers the change; CI tests the pull request")
        os.remove(self.root / ".github/workflows/ci.yml")
        self.commit("no workflow")
        r = self.run_tests()
        self.assertIn(f"{FULL}: pass", r.stdout)
        self.assertEqual(self.last_test()["reason"], "all tests: no workflow here tests pull requests")

    def test_s7_a_test_file_the_runner_finds_no_test_in_is_skipped(self):  # AT-12, runner reports none
        self.feature()
        self.write("src/c.py", "def three():\n    return 3\n")
        self.write("tests/test_c.py", "import sys\nfrom pathlib import Path\n"
                   "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\nfrom src.c import three\n")
        self.commit("module and a test file with no test")
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("-p test_c.py: no test ran", r.stdout)
        self.assertEqual(self.last_test()["status"], "skipped")

    def graph_runner(self, lines):
        """A stand-in for Vitest that prints the given lines, as the configured test command."""
        self.write("bin/vitest", "#!/bin/sh\n" + lines)
        os.chmod(self.root / "bin/vitest", 0o755)
        self.config(test="bin/vitest run")
        self.write("web/orphan.js", "export const a = 1\n")

    def test_s7_a_graph_run_that_finds_nothing_is_not_a_pass(self):  # AT-12
        self.workflow(WORKFLOW.format(run="bin/vitest run"))
        self.graph_runner('echo "No affected test files found, exiting with code 0"\n')
        self.commit("runner")
        self.feature()
        self.write("web/orphan.js", "export const a = 2\n")
        self.commit("change")
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.last_test()["status"], "skipped")
        self.assertIn("no test here covers the change; CI tests the pull request", self.last_test()["reason"])

    def test_s7_without_ci_a_graph_run_that_finds_nothing_is_followed_by_the_whole_command(self):  # AT-12
        os.remove(self.root / ".github/workflows/ci.yml")
        self.graph_runner('case "$*" in *--changed*) echo "No affected test files found" ;; *) echo whole ran ;; esac\n')
        self.commit("runner")
        self.feature()
        self.write("web/orphan.js", "export const a = 2\n")
        self.commit("change")
        r = self.run_tests("--scope", "affected")
        self.assertIn("  bin/vitest run: pass", r.stdout)
        self.assertEqual(self.last_test()["status"], "ran")
        self.assertIn("the whole `bin/vitest run`", self.last_test()["reason"])

    def test_s7_documentation_only_is_skipped(self):  # AT-12
        self.feature()
        self.write("docs/guide.md", "words\n")
        self.commit("docs")
        r = self.run_tests()
        self.assertIn("test: only documentation changed", r.stdout)
        self.assertNotIn("pass in", r.stdout)

    def test_s7_a_lockfile_is_named_and_is_no_covering_test(self):  # AT-13
        self.feature()
        self.write("package-lock.json", "{}\n")
        self.commit("lockfile")
        r = self.run_tests()
        self.assertIn("files that can affect every test: package-lock.json", r.stdout)
        self.assertNotIn("pass in", r.stdout)
        self.assertEqual(self.last_test()["reason"], "no test here covers the change; CI tests the pull request")

    def test_s4_a_command_that_is_not_found_is_a_failure(self):
        self.write("run.sh", "my_helper\n")
        self.config(test="sh run.sh")
        self.workflow(WORKFLOW.format(run="sh run.sh"))
        self.commit("runner")
        self.feature()
        self.change_a()
        r = self.run_tests()
        self.assertEqual((r.returncode, self.last_test()["status"]), (1, "failed"))

    def test_s7_a_picked_file_in_which_the_runner_finds_nothing_is_named(self):
        self.feature()
        self.write("tests/test_b.py", "def test_plain():\n    assert False\n")
        self.write("src/a.py", "def one():\n    return 1  # changed\n")
        self.commit("change")
        self.run_tests()
        self.assertEqual(self.last_test()["reason"], "affected: 1 test file, the runner found no test in 1 test file; "
                                                     "CI tests the pull request")

    def test_the_branch_that_the_work_is_compared_with_decides_which_workflow_counts(self):
        self.write(".claude/sdd/config.json", json.dumps({"commands": {"test": FULL},
                                                          "branching": {"devBranch": "dev", "mainBranch": "main"}}))
        self.commit("config")
        self.git("checkout", "-q", "-b", "dev")
        self.feature()
        self.change_a()
        r = subprocess.run([sys.executable, str(SCRIPT), "tests"], cwd=self.root, capture_output=True, text=True, env=ENV)
        self.assertIn("all tests: no workflow here tests pull requests", r.stdout)  # the workflow is for main only

    def test_s8_without_a_base_the_whole_command_runs(self):  # S8, Transport/Network row
        self.git("branch", "-m", "main", "trunk")
        r = subprocess.run([sys.executable, str(SCRIPT), "tests"], cwd=self.root, capture_output=True, text=True,
                           env=ENV, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no branch to compare with", r.stdout)
        self.assertIn(f"{FULL}: pass", r.stdout)

    def test_s9_a_command_over_the_time_limit_is_recorded_as_failed(self):  # AT-4, S9
        self.write("scripts/hang.py", """\
            import subprocess
            import sys
            import time
            subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])  # holds the output pipe
            time.sleep(60)
            """)
        self.config(test="python3 scripts/hang.py")
        self.commit("hanging command")
        started = time.time()
        r = self.run_tests("--scope", "full", "--timeout", "2")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertLess(time.time() - started, 30)
        self.assertIn("timed out after 2s", r.stdout)
        self.assertEqual(self.last_test()["status"], "failed")

    def test_s10_no_test_command_is_skipped_and_recorded(self):  # AT-7
        shutil.rmtree(self.root / "tests")
        self.config()
        self.commit("no tests")
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("no test command in this repository", r.stdout)
        self.assertEqual(self.last_test()["status"], "skipped")

    def test_s11_a_command_that_picks_its_own_tests_runs_as_it_is(self):  # AT-10
        self.write("scripts/picks.py", "print('picked by itself')\n")
        self.config(test="python3 scripts/picks.py --affected")
        self.workflow(WORKFLOW.format(run="python3 scripts/picks.py --affected"))
        self.commit("own picking")
        self.feature()
        self.change_a()
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("picks.py --affected: pass", r.stdout)
        self.assertIn("affected: the test command picks its own tests; CI tests the pull request", self.last_test()["reason"])

    def test_s11_scope_full_says_that_the_command_picks(self):  # AT-10
        self.config(test="echo --affected")
        self.commit("runner")
        self.run_tests("--scope", "full")
        self.assertIn("affected: the test command picks its own tests", self.last_test()["reason"])

    def test_s12_an_unknown_runner_runs_its_whole_command_and_says_so(self):  # AT-11
        self.write("scripts/custom.py", "print('custom ran')\n")
        self.config(test="python3 scripts/custom.py")
        self.workflow(WORKFLOW.format(run="python3 scripts/custom.py"))
        self.commit("custom runner")
        self.feature()
        self.change_a()
        r = self.run_tests()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("python3 scripts/custom.py: pass", r.stdout)
        self.assertIn("the whole `python3 scripts/custom.py`", self.last_test()["reason"])

    def test_s13_test_files_run_with_the_runner_when_there_is_no_test_one(self):  # AT-15, S13
        r = subprocess.run([sys.executable, str(SCRIPT), "snapshot", "--label", "one", "--test-files",
                            "tests/test_a.py"], cwd=self.root, capture_output=True, text=True, env=ENV, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        snap = json.loads((self.root / ".review/evidence/one.json").read_text())
        self.assertEqual(snap["test_files"]["tests/test_a.py"]["tests"], {"passed": 1, "failed": 0})
        self.config(test="python3 scripts/custom.py")
        self.write("scripts/custom.py", "print('x')\n")
        self.commit("custom")
        r = subprocess.run([sys.executable, str(SCRIPT), "snapshot", "--label", "two", "--test-files",
                            "tests/test_a.py"], cwd=self.root, capture_output=True, text=True, env=ENV, timeout=120)
        self.assertEqual(r.returncode, 2)
        self.assertIn("commands.testOne", r.stderr)


if __name__ == "__main__":
    unittest.main()
