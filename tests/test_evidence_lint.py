"""evidence.py lint: the repository's own linter, only new problems, recorded in the ledger."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "plugins/sdd/scripts/evidence.py"

# A linter: each line with BAD is a problem. `python3 lint.py [mode]`.
LINTER = '''import pathlib, sys
mode = (pathlib.Path("mode").read_text().strip() if pathlib.Path("mode").exists() else "")
if mode == "crash":
    print("a.txt: config error"); sys.exit(2)
if mode == "silent":
    sys.exit(1)
if mode == "vague":
    print("something is wrong"); sys.exit(1)
if mode == "edit":
    pathlib.Path("a.txt").write_text("fixed\\n"); sys.exit(0)
bad = 0
for p in sorted(pathlib.Path(".").rglob("*.txt")):
    for n, line in enumerate(p.read_text().splitlines(), 1):
        if "BAD" in line:
            print(f"{p.resolve()}:{n}:1 {line.strip()} is not allowed"); bad += 1
print(f"{bad} problems")
sys.exit(1 if bad else 0)
'''


class LintCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "T")
        self.write(".gitignore", ".review/\n")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.dir, check=True, capture_output=True, text=True).stdout

    def write(self, name, text=""):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def base(self, **files):
        """main holds the linter and the files; the work happens on a branch."""
        self.write("lint.py", LINTER)
        self.write("Makefile", f"lint:\n\t@{sys.executable} lint.py\n")
        for name, text in files.items():
            self.write(name.replace("__", "/") + ".txt", text)
        self.commit()
        self.git("checkout", "-q", "-b", "feat")

    def lint(self, *args, path="/usr/bin:/bin"):
        env = {**{k: v for k, v in os.environ.items() if k != "SDD_CONFIG"}, "PATH": path}
        r = subprocess.run([sys.executable, str(SCRIPT), "lint", *args], cwd=self.dir, capture_output=True, text=True, env=env)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        return r.returncode, r.stdout + r.stderr

    def entry(self):
        path = self.dir / ".review/ledger.json"
        if not path.exists():
            return None
        e = json.loads(path.read_text())
        e = (e["entries"] if isinstance(e, dict) else e)[-1]
        self.assertEqual(e["stage"], "lint")
        return e["status"], e["exit"], e["reason"]


class LintTests(LintCase):
    def test_a_clean_change_passes_and_is_recorded(self):
        self.base(a="ok\n")
        self.write("a.txt", "still ok\n")
        code, out = self.lint()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.entry(), ("ran", 0, None))

    def test_no_linter_says_so_and_records_nothing(self):
        self.write("a.txt")
        self.commit()
        code, out = self.lint()
        self.assertEqual((code, out), (0, "lint: this repository has no linter\n"))
        self.assertIsNone(self.entry())

    def test_a_new_problem_fails(self):
        self.base(a="ok\n")
        self.write("a.txt", "BAD\n")
        code, out = self.lint()
        self.assertEqual(code, 1)
        self.assertIn("BAD is not allowed", out)
        self.assertEqual(self.entry()[:2], ("failed", 1))

    def test_old_problems_do_not_count_even_when_lines_move(self):
        self.base(a="BAD one\n", b="ok\n")
        self.write("a.txt", "new line\n\nBAD one\n")
        code, out = self.lint()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.entry(), ("skipped", None, "the linter already failed before this change; nothing new"))

    def test_only_the_new_problem_is_shown(self):
        self.base(a="BAD one\n")
        self.write("a.txt", "BAD one\nBAD two\n")
        code, out = self.lint()
        self.assertEqual(code, 1)
        self.assertIn("BAD two", out)
        self.assertNotIn("BAD one", out)

    def test_the_same_problem_moved_to_another_file_is_new(self):
        self.base(a="BAD\n", b="ok\n")
        self.write("a.txt", "ok\n")
        self.write("b.txt", "BAD\n")
        self.assertEqual(self.lint()[0], 1)

    def replay(self, before, after, change, source="a.js"):
        """A linter that prints `before` on main and `after` once the change is made."""
        self.write("Makefile", f"lint:\n\t@{sys.executable} replay.py\n")
        self.write("replay.py", "import pathlib, sys\nnew = pathlib.Path('changed').exists()\n"
                                f"print({after!r} if new else {before!r})\nsys.exit(1)\n")
        self.write("a.js")
        self.write("b.js")
        self.commit()
        self.git("checkout", "-q", "-b", "feat")
        self.write("changed")
        change()
        return self.lint()

    def test_fixing_an_old_problem_does_not_fail(self):
        ruff = "a.js:1:8: F401 `os` imported but unused\na.js:2:8: F401 `re` imported but unused\nFound 2 errors."
        eslint = ("{}/a.js\n   1:1   error  'x' is not defined         no-undef\n"
                  "  10:12  error  Something much longer than x  no-long-rule\n\n✖ 2 problems (2 errors)")
        for name, before, after in (
                ("singular total", ruff, "a.js:1:8: F401 `os` imported but unused\nFound 1 error."),
                ("total below another file", "a.js:1:1: E1 x\nb.js:1:1: E1 x\n2 problems", "a.js:1:1: E1 x\n1 problem"),
                ("columns get narrower", eslint.format("."), "./a.js\n  1:1  error  'x' is not defined  no-undef\n\n✖ 1 problem")):
            with self.subTest(name=name):
                self.setUp()
                code, out = self.replay(before, after, lambda: self.write("a.js", "1"))
                self.assertEqual(code, 0, out)

    def test_a_new_problem_is_printed_as_the_linter_wrote_it(self):
        old = "./a.js\n  1:1  error  'x' is not defined  no-undef\n\n✖ 1 problem"
        new = "./a.js\n  4:1  error  'x' is not defined  no-undef\n  7:3  error  E501 too long  max-len\n\n✖ 2 problems"
        code, out = self.replay(old, new, lambda: self.write("a.js", "1"))
        self.assertEqual(code, 1)
        self.assertIn("a.js: 7:3  error  E501 too long  max-len", out)
        self.assertNotIn("not defined", out)
        self.assertNotIn("problems\n", out.split("new problems:")[1])

    def test_moving_a_file_with_an_old_problem_does_not_fail(self):
        self.base(a="ok\nok\nok\nBAD one\n")
        self.git("mv", "a.txt", "c.txt")
        code, out = self.lint()
        self.assertEqual(code, 0, out)

    def test_a_fix_that_reverts_the_change_replaces_the_failed_result(self):
        self.write("web/.rubocop.yml")
        self.commit()
        self.git("checkout", "-q", "-b", "feat")
        self.write("other/a.rb")
        self.assertEqual(self.lint()[0], 0)
        self.assertIsNone(self.entry())
        subprocess.run([sys.executable, str(SCRIPT.with_name("ledger.py")), "record", "--stage", "lint", "--status",
                        "failed", "--exit", "1", "--reason", "x"], cwd=self.dir, check=True, capture_output=True)
        self.lint()
        self.assertEqual(self.entry()[0], "skipped")

    def test_a_script_that_lints_another_language_runs_for_it(self):
        self.write("package.json", json.dumps({"scripts": {"lint": "ruff check api"}}))
        self.write("api/a.py", "1")
        self.commit()
        self.git("checkout", "-q", "-b", "feat")
        self.write("api/a.py", "2")
        self.assertIn("npm run lint", self.lint()[1])

    def test_a_broken_package_json_is_named(self):
        self.write("package.json", "{")
        self.commit()
        self.assertIn("package.json is not valid JSON", self.lint()[1])

    def test_a_failure_that_cannot_be_compared_counts(self):
        for mode in ("crash", "silent", "vague"):
            with self.subTest(mode=mode):
                self.setUp()
                self.base(a="ok\n")
                self.git("checkout", "-q", "main")
                self.write("mode", mode)
                self.commit()
                self.git("checkout", "-q", "-B", "feat")
                self.write("a.txt", "changed\n")
                self.assertEqual(self.lint()[0], 1)
                self.assertEqual(self.entry()[0], "failed")

    def test_without_a_base_every_part_runs_and_failures_count(self):
        self.base(a="BAD\n")
        self.git("branch", "-D", "main")
        self.assertEqual(self.lint()[0], 1)
        self.assertEqual(self.lint("--base", "nope")[0], 2)

    def test_a_linter_that_edits_files_fails(self):
        self.base(a="ok\n", mode="")
        self.write("mode", "edit")
        self.commit()
        code, out = self.lint()
        self.assertEqual(code, 1)
        self.assertIn("a.txt", out)
        self.assertEqual(self.entry()[0], "failed")

    def test_only_the_touched_part_runs(self):
        self.write("ruff.toml")
        self.write("web/package.json", json.dumps({"scripts": {"lint": f"{sys.executable} -c 'print(1)'"}}))
        self.write("web/a.js", "1")
        self.write("api/a.py", "1")
        self.commit()
        self.git("checkout", "-q", "-b", "feat")
        self.write("web/a.js", "2")
        tools = tempfile.TemporaryDirectory()  # a stand-in for npm, which a machine may not have
        self.addCleanup(tools.cleanup)
        npm = Path(tools.name) / "npm"
        npm.write_text("#!/bin/sh\nexit 0\n")
        npm.chmod(0o755)
        code, out = self.lint(path=f"{tools.name}:/usr/bin:/bin")
        self.assertEqual(code, 0, out)
        self.assertIn("in web: pass", out)
        self.assertNotIn("ruff", out)

    def test_a_linter_that_is_not_installed_is_a_visible_skip(self):
        self.write(".rubocop.yml")
        self.commit()
        self.git("checkout", "-q", "-b", "feat")
        self.write("a.rb", "x")
        self.assertEqual(self.lint()[0], 0)
        self.assertEqual(self.entry(), ("skipped", None, "rubocop is set up but not installed here"))

    def test_a_declared_script_whose_program_is_missing(self):
        self.write("Makefile", "lint:\n\tno-such-linter .\n")
        self.commit()
        self.git("checkout", "-q", "-b", "feat")
        self.write("a.txt", "x")
        self.assertEqual(self.lint()[0], 0)
        self.assertEqual(self.entry()[0], "skipped")
        self.write(".claude/sdd/config.json", json.dumps({"commands": {"lint": "no-such-linter"}}))
        self.assertEqual(self.lint()[0], 1)

    def test_a_change_that_touches_no_part(self):
        self.write("api/ruff.toml")
        self.commit()
        self.git("checkout", "-q", "-b", "feat")
        self.write("README.md", "x")
        code, out = self.lint()
        self.assertEqual(code, 0)
        self.assertIn("touches no part", out)
        self.assertIsNone(self.entry())

    def test_installed_packages_are_there_on_the_base_and_stay(self):
        self.write(".gitignore", ".review/\nnode_modules/\n")
        self.write("node_modules/dep.py", "print('a.txt: old problem')\nraise SystemExit(1)\n")
        self.write("Makefile", f"lint:\n\t@{sys.executable} node_modules/dep.py\n")
        self.write("a.txt", "1")
        self.commit()
        self.git("checkout", "-q", "-b", "feat")
        self.write("a.txt", "2")
        code, out = self.lint()
        self.assertEqual(code, 0, out)
        self.assertIn("nothing new", out)
        self.assertTrue((self.dir / "node_modules/dep.py").exists())

    def old_problem_from_a_package(self, before=""):
        """A linter that lives in node_modules and prints a problem that main has too."""
        self.write("node_modules/dep.py", f"{before}print('a.txt: old problem')\nraise SystemExit(1)\n")
        self.write("Makefile", f"lint:\n\t@{sys.executable} node_modules/dep.py\n")

    def test_a_linter_that_changes_the_package_link_does_not_break_the_run(self):
        for change in ("", "    os.mkdir('node_modules')\n"):
            with self.subTest(change=change):
                self.setUp()
                self.write(".gitignore", ".review/\nnode_modules\n")
                self.old_problem_from_a_package(
                    "import os\nif os.path.islink('node_modules'):\n    os.unlink('node_modules')\n" + change)
                self.write("a.txt", "1")
                self.commit()
                self.git("checkout", "-q", "-b", "feat")
                self.write("a.txt", "2")
                code, out = self.lint()
                self.assertEqual(code, 0, out)
                self.assertIn("nothing new", out)

    def test_a_dead_link_on_the_base_is_left_alone(self):
        (self.dir / ".venv").symlink_to("/nowhere")
        self.old_problem_from_a_package()
        self.write("a.txt", "1")
        self.git("add", "-f", ".venv", "Makefile", "a.txt", ".gitignore")
        self.git("commit", "-q", "-m", "x")
        self.git("checkout", "-q", "-b", "feat")
        self.git("rm", "-q", ".venv")
        self.write(".venv/x", "")
        self.write(".gitignore", ".review/\nnode_modules\n.venv\n")
        self.write("a.txt", "2")
        code, out = self.lint()
        self.assertEqual(code, 0, out)
        self.assertIn("nothing new", out)


class SnapshotTests(LintCase):
    def test_a_snapshot_needs_no_config_and_never_watches(self):
        self.write("package.json", json.dumps({"scripts": {"test":
                   f"{sys.executable} -c \"import os,sys; sys.stdin.read(); sys.exit(os.environ.get('CI') != 'true')\""}}))
        self.commit()
        r = subprocess.run([sys.executable, str(SCRIPT), "snapshot", "--label", "x", "--only", "test,lint", "--timeout", "60"],
                           cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("test: pass", r.stdout)
        self.assertIn("lint: skipped, none in this repository", r.stdout)


if __name__ == "__main__":
    unittest.main()
