"""Tests for escapes.py: each fix commit on the main line is traced to the commits whose lines it
changed (origins), tagged (adds-test, changes-spec, no-check), and reported as
.review/codify/escapes.md and, with --json, as JSON. Every test builds a temp git repository with
explicit GIT_AUTHOR_DATE and GIT_COMMITTER_DATE so ages are deterministic, and runs the script
as a subprocess from that repository."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/sdd/scripts/escapes.py"

DAY = 86400
NOW = int(time.time())
SUMMARY_FMT = "{fixes} fixes; {with_origin} traced to an origin; {spec} traced to a change that had a spec"


def ago(days):
    return NOW - days * DAY


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def git(self, *args, when=None):
        env = dict(os.environ)
        env.update({
            "GIT_AUTHOR_NAME": "Tester", "GIT_AUTHOR_EMAIL": "tester@example.invalid",
            "GIT_COMMITTER_NAME": "Tester", "GIT_COMMITTER_EMAIL": "tester@example.invalid",
        })
        if when is not None:
            env["GIT_AUTHOR_DATE"] = f"{when} +0000"
            env["GIT_COMMITTER_DATE"] = f"{when} +0000"
        r = subprocess.run(["git", *args], cwd=str(self.dir), env=env, capture_output=True,
                           text=True, encoding="utf-8")
        if r.returncode != 0:
            raise AssertionError(f"git {' '.join(args)} failed: {r.stderr}")
        return r.stdout.strip()

    def init_repo(self):
        self.git("init", "-q", "-b", "main")

    def write(self, name, text):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, subject, files, when):
        """Write the files (path -> text), commit them with the subject at epoch `when`, and
        return the new commit's full sha."""
        for name, text in files.items():
            self.write(name, text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", subject, when=when)
        return self.git("rev-parse", "HEAD")

    def run_script(self, *args):
        r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=str(self.dir),
                           capture_output=True, text=True, encoding="utf-8")
        return r.returncode, r.stdout, r.stderr

    def run_json(self, *args):
        rc, out, err = self.run_script("--json", *args)
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    def report(self):
        return (self.dir / ".review/codify/escapes.md").read_text(encoding="utf-8")


def python_fn(name, value):
    return f"def {name}():\n    return {value}\n"


class TraceTests(Base):
    def test_fix_traced_to_origin_with_pr_tag_and_report(self):
        self.init_repo()
        origin = self.commit("feat: add x (#5)", {"src/x.py": python_fn("x", 1)}, ago(5))
        self.commit("fix(x): return two (#7)",
                    {"src/x.py": python_fn("x", 2), "tests/test_x.py": "def test_x():\n    pass\n"},
                    ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(len(data["escapes"]), 1)
        escape = data["escapes"][0]
        self.assertEqual(escape["subject"], "fix(x): return two (#7)")
        self.assertIn("adds-test", escape["tags"])
        self.assertEqual(len(escape["origins"]), 1)
        origin_entry = escape["origins"][0]
        self.assertEqual(origin_entry["sha"], origin)
        self.assertEqual(origin_entry["subject"], "feat: add x (#5)")
        self.assertEqual(origin_entry["pr"], 5)
        self.assertEqual(origin_entry["days"], 3)
        self.assertFalse(origin_entry["spec"])
        self.assertTrue(self.report().startswith(SUMMARY_FMT.format(
            fixes=1, with_origin=1, spec=0)))
        self.assertTrue((self.dir / ".review/codify/escapes.md").is_file())

    def test_out_option_writes_the_report_to_the_given_path(self):
        self.init_repo()
        self.commit("feat: add x (#5)", {"src/x.py": python_fn("x", 1)}, ago(5))
        self.commit("fix(x): return two", {"src/x.py": python_fn("x", 2)}, ago(2))

        rc, _, err = self.run_script("--out", "reports/escapes.md")

        self.assertEqual(rc, 0, err)
        self.assertTrue((self.dir / "reports/escapes.md").is_file())


class TagTests(Base):
    def setUp(self):
        super().setUp()
        self.init_repo()
        self.origin_b = self.commit("feat: b (#3)", {
            "src/b.py": python_fn("b", 1),
            "docs/specs/b/requirements.md": "# b\n",
        }, ago(6))
        self.origin_c = self.commit("feat: c (#4)", {"src/c.py": python_fn("c", 1)}, ago(5))
        self.commit("fix(b): return two (#8)", {
            "src/b.py": python_fn("b", 2),
            "docs/specs/b/design.md": "# design\n",
        }, ago(2))
        self.commit("fix(c): return two (#9)", {"src/c.py": python_fn("c", 2)}, ago(1))

    def test_spec_origin_and_tags(self):
        data = self.run_json("--since", "30")

        by_subject = {e["subject"]: e for e in data["escapes"]}
        spec_fix = by_subject["fix(b): return two (#8)"]
        self.assertEqual(spec_fix["tags"], ["changes-spec"])
        self.assertEqual(spec_fix["origins"][0]["sha"], self.origin_b)
        self.assertTrue(spec_fix["origins"][0]["spec"])
        plain_fix = by_subject["fix(c): return two (#9)"]
        self.assertEqual(plain_fix["tags"], ["no-check"])
        self.assertEqual(plain_fix["origins"][0]["sha"], self.origin_c)
        self.assertFalse(plain_fix["origins"][0]["spec"])

    def test_summary_line_is_exact_in_output_and_report(self):
        expected = SUMMARY_FMT.format(fixes=2, with_origin=2, spec=1)
        rc, out, err = self.run_script("--since", "30")

        self.assertEqual(rc, 0, err)
        self.assertIn(expected, out.splitlines())
        self.assertEqual(self.report().splitlines()[0], expected)

    def test_summary_counts_in_json(self):
        data = self.run_json("--since", "30")

        self.assertEqual(data["summary"], {"fixes": 2, "with_origin": 2, "spec_origins": 1})


class MaxAgeTests(Base):
    def test_origin_older_than_max_age_is_dropped(self):
        self.init_repo()
        self.commit("feat: old (#2)", {"src/old.py": python_fn("old", 1)}, ago(12))
        self.commit("fix(old): return two", {"src/old.py": python_fn("old", 2)}, ago(2))

        data = self.run_json("--since", "30", "--max-age", "1")

        self.assertEqual(len(data["escapes"]), 1)
        self.assertEqual(data["escapes"][0]["origins"], [])
        self.assertEqual(data["summary"], {"fixes": 1, "with_origin": 0, "spec_origins": 0})

    def test_fix_that_only_adds_lines_has_no_origins(self):
        self.init_repo()
        self.commit("feat: add a (#1)", {"src/a.py": "a = 1\n"}, ago(5))
        self.commit("fix(a): add b", {"src/a.py": "a = 1\nb = 2\n"}, ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(len(data["escapes"]), 1)
        self.assertEqual(data["escapes"][0]["origins"], [])
        self.assertEqual(data["escapes"][0]["tags"], ["no-check"])
        self.assertEqual(data["summary"]["with_origin"], 0)


class ExclusionTests(Base):
    def test_test_only_and_docs_only_fixes_are_not_escapes(self):
        self.init_repo()
        self.commit("feat: add t (#1)", {
            "src/t.py": python_fn("t", 1),
            "tests/test_t.py": "def test_t():\n    pass\n",
            "docs/guide.md": "guide\n",
        }, ago(5))
        self.commit("fix: test for t", {"tests/test_t.py": "def test_t():\n    assert True\n"}, ago(3))
        self.commit("fix: docs typo", {"docs/guide.md": "guide.\n"}, ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(data["escapes"], [])
        self.assertEqual(data["summary"], {"fixes": 0, "with_origin": 0, "spec_origins": 0})

    def test_fixes_outside_the_since_window_are_left_out(self):
        self.init_repo()
        self.commit("feat: add w (#1)", {"src/w.py": python_fn("w", 1)}, ago(50))
        self.commit("fix(w): return two", {"src/w.py": python_fn("w", 2)}, ago(40))

        data = self.run_json("--since", "30")

        self.assertEqual(data["escapes"], [])

    def test_root_commit_fix_is_skipped(self):
        self.init_repo()
        self.commit("fix: start", {"src/s.py": python_fn("s", 1)}, ago(3))

        data = self.run_json("--since", "30")

        self.assertEqual(data["escapes"], [])


class ErrorTests(Base):
    def test_missing_branch_exits_2(self):
        self.init_repo()
        self.commit("feat: add x (#1)", {"src/x.py": python_fn("x", 1)}, ago(2))

        rc, _, err = self.run_script("--branch", "nope")

        self.assertEqual(rc, 2)
        self.assertTrue(err.strip())

    def test_non_git_directory_exits_2(self):
        rc, _, err = self.run_script("--since", "30")

        self.assertEqual(rc, 2)
        self.assertTrue(err.strip())

    def test_no_fixes_exits_0_with_zero_counts(self):
        self.init_repo()
        self.commit("feat: add x (#1)", {"src/x.py": python_fn("x", 1)}, ago(2))

        rc, out, err = self.run_script("--since", "30")

        self.assertEqual(rc, 0, err)
        self.assertIn(SUMMARY_FMT.format(fixes=0, with_origin=0, spec=0), out.splitlines())
        data = self.run_json("--since", "30")
        self.assertEqual(data["escapes"], [])
        self.assertEqual(data["summary"], {"fixes": 0, "with_origin": 0, "spec_origins": 0})


class MergeTests(Base):
    def test_merge_fix_is_diffed_against_first_parent(self):
        self.init_repo()
        origin = self.commit("feat: add m (#11)", {"src/m.py": python_fn("m", 1)}, ago(6))
        self.git("checkout", "-q", "-b", "side")
        self.commit("fix(m): return two", {"src/m.py": python_fn("m", 2)}, ago(4))
        self.git("checkout", "-q", "main")
        self.git("merge", "--no-ff", "-q", "-m", "fix(m): merge return two (#12)", "side",
                 when=ago(2))
        merge = self.git("rev-parse", "HEAD")

        data = self.run_json("--since", "30")

        self.assertEqual(len(data["escapes"]), 1)
        escape = data["escapes"][0]
        self.assertEqual(escape["sha"], merge)
        self.assertEqual(escape["origins"][0]["sha"], origin)
        self.assertEqual(escape["origins"][0]["pr"], 11)


class JsonTests(Base):
    def test_json_shape(self):
        self.init_repo()
        self.commit("feat: add x (#5)", {"src/x.py": python_fn("x", 1)}, ago(5))
        self.commit("fix(x): return two (#7)", {"src/x.py": python_fn("x", 2)}, ago(2))

        data = self.run_json("--since", "30", "--branch", "main")

        self.assertEqual(set(data), {"version", "branch", "since", "escapes", "summary"})
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["branch"], "main")
        self.assertEqual(data["since"], 30)
        self.assertEqual(set(data["summary"]), {"fixes", "with_origin", "spec_origins"})
        escape = data["escapes"][0]
        self.assertEqual(set(escape), {"sha", "subject", "tags", "origins"})
        self.assertEqual(set(escape["origins"][0]),
                         {"sha", "subject", "pr", "days", "spec"})


if __name__ == "__main__":
    unittest.main()
