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

    def run_script(self, *args, env=None):
        r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=str(self.dir),
                           capture_output=True, text=True, encoding="utf-8", env=env)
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



def heading_lines(report):
    return [line for line in report.splitlines() if line.startswith("## ")]


class PathTests(Base):
    def test_non_ascii_and_quoted_paths_are_traced(self):
        self.init_repo()
        origin = self.commit("feat: add e (#6)", {
            "src/\u00e9.py": python_fn("e", 1),
            'src/q"x.py': python_fn("q", 1),
        }, ago(5))
        self.commit("fix(e): return two", {
            "src/\u00e9.py": python_fn("e", 2),
            'src/q"x.py': python_fn("q", 2),
        }, ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(len(data["escapes"]), 1)
        self.assertEqual([o["sha"] for o in data["escapes"][0]["origins"]], [origin])

    def test_rename_with_edit_blames_the_old_path(self):
        # A long body keeps git's rename similarity above 50% after the one-line edit.
        body = "".join(f"line_{i} = {i}\n" for i in range(12))
        self.init_repo()
        origin = self.commit("feat: add old (#8)", {"src/old.py": body}, ago(5))
        self.git("mv", "src/old.py", "src/new.py")
        self.commit("fix(old): rename and edit one line",
                    {"src/new.py": body.replace("= 3\n", "= 30\n")}, ago(2))
        # Precondition: git sees this as a rename, so only --no-renames shows the old path.
        self.assertTrue(self.git("diff", "-M", "--name-status", "HEAD~1", "HEAD").startswith("R"))

        data = self.run_json("--since", "30")

        self.assertEqual(len(data["escapes"]), 1)
        self.assertEqual([o["sha"] for o in data["escapes"][0]["origins"]], [origin])

    def test_deleted_file_blames_the_old_path_and_added_file_has_no_origin(self):
        self.init_repo()
        origin = self.commit("feat: add d (#2)", {"src/d2.py": python_fn("d", 1)}, ago(5))
        self.git("rm", "-q", "src/d2.py")
        self.git("commit", "-q", "-m", "fix(d): remove d2", when=ago(3))
        self.commit("fix(n): add brand new file", {"src/brand_new.py": python_fn("n", 1)},
                    ago(2))

        data = self.run_json("--since", "30")

        by_subject = {e["subject"]: e for e in data["escapes"]}
        self.assertEqual([o["sha"] for o in by_subject["fix(d): remove d2"]["origins"]],
                         [origin])
        self.assertEqual(by_subject["fix(n): add brand new file"]["origins"], [])


class SubjectTests(Base):
    def test_only_fix_subjects_with_scope_or_bang_are_traced(self):
        self.init_repo()
        files = {f"src/s{i}.py": python_fn("s", 1) for i in range(6)}
        self.commit("feat: add s (#1)", files, ago(6))
        subjects = ["fix!: one", "fix(x)!: two", "fixup: a", "fix:x", "Fix: a", "fix(x): three"]
        for i, subject in enumerate(subjects):
            self.commit(subject, {f"src/s{i}.py": python_fn("s", 2)}, ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(sorted(e["subject"] for e in data["escapes"]),
                         sorted(["fix!: one", "fix(x)!: two", "fix(x): three"]))


class ReportTests(Base):
    def setUp(self):
        super().setUp()
        self.init_repo()
        self.origin = self.commit("feat: a | b (#4)", {
            "src/p.py": python_fn("p", 1),
            "src/q.py": python_fn("q", 1),
        }, ago(5))
        self.commit("fix(p): two", {"src/p.py": python_fn("p", 2)}, ago(2))
        self.commit("fix(q): three", {"src/q.py": python_fn("q", 2)}, ago(2))

    def test_one_section_per_fix_with_tags_and_origin_rows(self):
        rc, _, err = self.run_script("--since", "30")

        self.assertEqual(rc, 0, err)
        report = self.report()
        # git log lists the newer fix first
        self.assertEqual(heading_lines(report), ["## fix(q): three", "## fix(p): two"])
        self.assertEqual(report.count("- Tags: no-check"), 2)
        self.assertIn("| Origin | Subject | PR | Days | Spec |", report)
        self.assertIn(f"| `{self.origin[:7]}` | feat: a \\| b (#4) | #4 | 3 | no |", report)

    def test_origin_without_pr_has_null_in_json_and_empty_cell_in_report(self):
        self.git("checkout", "-q", "--orphan", "nopr")
        self.git("rm", "-rfq", ".")
        origin = self.commit("feat: no pr", {"src/n.py": python_fn("n", 1)}, ago(5))
        self.commit("fix(n): two", {"src/n.py": python_fn("n", 2)}, ago(2))

        data = self.run_json("--since", "30", "--branch", "nopr")

        entry = [e for e in data["escapes"] if e["subject"] == "fix(n): two"][0]
        self.assertIsNone(entry["origins"][0]["pr"])
        self.assertEqual(entry["origins"][0]["sha"], origin)
        rc, _, err = self.run_script("--since", "30", "--branch", "nopr")
        self.assertEqual(rc, 0, err)
        self.assertIn(f"| `{origin[:7]}` | feat: no pr |  | 3 | no |", self.report())

    def test_unwritable_report_path_exits_2(self):
        self.write("blocker", "not a directory\n")

        rc, _, err = self.run_script("--out", "blocker/escapes.md")

        self.assertEqual(rc, 2)
        self.assertTrue(err.strip())


class ConfigTests(Base):
    def config(self, obj, path=".claude/sdd/config.json"):
        self.write(path, json.dumps(obj) if not isinstance(obj, str) else obj)

    def test_custom_docs_root_drives_exclusion_tags_and_spec(self):
        self.init_repo()
        self.config({"docs": {"root": "documentation"}})
        origin = self.commit("feat: add d (#2)", {
            "src/d.py": python_fn("d", 1),
            "documentation/specs/d/requirements.md": "# d\n",
            "docs/old.md": "old\n",
        }, ago(6))
        self.commit("fix(d): two", {
            "src/d.py": python_fn("d", 2),
            "documentation/specs/d/design.md": "# design\n",
        }, ago(4))
        self.commit("fix: touch docs dir", {"docs/old.md": "new\n"}, ago(2))

        data = self.run_json("--since", "30")

        by_subject = {e["subject"]: e for e in data["escapes"]}
        self.assertEqual(set(by_subject), {"fix(d): two", "fix: touch docs dir"})
        self.assertEqual(by_subject["fix(d): two"]["tags"], ["changes-spec"])
        self.assertEqual(by_subject["fix: touch docs dir"]["tags"], ["no-check"])
        self.assertEqual(by_subject["fix(d): two"]["origins"][0]["sha"], origin)
        self.assertTrue(by_subject["fix(d): two"]["origins"][0]["spec"])

    def test_main_branch_from_config_is_the_default(self):
        self.git("init", "-q", "-b", "trunk")
        self.config({"branching": {"mainBranch": "trunk"}})
        self.commit("feat: add x (#1)", {"src/x.py": python_fn("x", 1)}, ago(5))
        self.commit("fix(x): two", {"src/x.py": python_fn("x", 2)}, ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(data["branch"], "trunk")
        self.assertEqual(len(data["escapes"]), 1)

    def test_test_file_pattern_from_config(self):
        self.init_repo()
        self.config({"test": {"filePattern": "spec/**"}})
        self.commit("feat: add t (#1)", {
            "src/t.py": python_fn("t", 1),
            "tests/test_t.py": "x\n",
        }, ago(6))
        self.commit("fix(t): return two", {
            "src/t.py": python_fn("t", 2),
            "spec/t_spec.rb": "spec\n",
        }, ago(4))
        self.commit("fix: edit tests dir", {"tests/test_t.py": "y\n"}, ago(2))

        data = self.run_json("--since", "30")

        by_subject = {e["subject"]: e for e in data["escapes"]}
        self.assertEqual(by_subject["fix(t): return two"]["tags"], ["adds-test"])
        self.assertIn("fix: edit tests dir", by_subject)
        self.assertEqual(by_subject["fix: edit tests dir"]["tags"], ["no-check"])

    def test_readme_only_fix_is_left_out(self):
        self.init_repo()
        self.commit("feat: add r (#1)", {"src/r.py": python_fn("r", 1)}, ago(5))
        self.commit("fix: readme", {"README.md": "readme\n"}, ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(data["escapes"], [])

    def test_missing_config_file_means_defaults(self):
        self.init_repo()
        self.commit("feat: add x (#1)", {"src/x.py": python_fn("x", 1)}, ago(5))
        self.commit("fix(x): two", {"src/x.py": python_fn("x", 2)}, ago(2))

        rc, _, err = self.run_script("--config", "nope.json", "--since", "30")

        self.assertEqual(rc, 0, err)

    def test_invalid_config_exits_2(self):
        self.init_repo()
        cases = {"invalid": "{not json", "non-object": "[]", "unreadable": None}
        for name, text in cases.items():
            with self.subTest(name):
                if text is None:
                    (self.dir / ".claude/sdd/config.json").mkdir(parents=True, exist_ok=True)
                else:
                    self.config(text)
                rc, _, err = self.run_script("--since", "30")
                self.assertEqual(rc, 2, err)
                self.assertTrue(err.strip())
                if text is None:
                    (self.dir / ".claude/sdd/config.json").rmdir()
                else:
                    (self.dir / ".claude/sdd/config.json").unlink()


class EdgeTests(Base):
    def test_several_lines_and_files_from_one_origin_are_listed_once(self):
        self.init_repo()
        origin = self.commit("feat: add m (#9)", {
            "src/m.py": "a = 1\nb = 2\nc = 3\n",
            "src/n.py": "n = 1\n",
        }, ago(6))
        self.commit("fix(m): change lines", {
            "src/m.py": "a = 9\nb = 2\nc = 9\n",
            "src/n.py": "n = 9\n",
        }, ago(2))

        data = self.run_json("--since", "30")

        origins = data["escapes"][0]["origins"]
        self.assertEqual([o["sha"] for o in origins], [origin])

    def test_fix_with_adds_test_and_changes_spec_has_both_tags(self):
        self.init_repo()
        self.commit("feat: add m (#9)", {"src/m.py": python_fn("m", 1)}, ago(6))
        self.commit("fix(m): two", {
            "src/m.py": python_fn("m", 2),
            "tests/test_m.py": "def test_m():\n    pass\n",
            "docs/specs/m/design.md": "# design\n",
        }, ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(data["escapes"][0]["tags"], ["adds-test", "changes-spec"])

    def test_origin_exactly_at_max_age_is_kept(self):
        self.init_repo()
        origin = self.commit("feat: add x (#1)", {"src/x.py": python_fn("x", 1)}, ago(3))
        self.commit("fix(x): two", {"src/x.py": python_fn("x", 2)}, ago(2))

        data = self.run_json("--since", "30", "--max-age", "1")

        origin_entry = data["escapes"][0]["origins"][0]
        self.assertEqual(origin_entry["sha"], origin)
        self.assertEqual(origin_entry["days"], 1)


class GitErrorTests(Base):
    def test_missing_git_exits_2(self):
        empty = self.dir / "empty-bin"
        empty.mkdir()
        env = dict(os.environ, PATH=str(empty))

        rc, _, err = self.run_script("--since", "30", env=env)

        self.assertEqual(rc, 2)
        self.assertIn("git", err)



class WindowTests(Base):
    def test_old_commit_at_head_does_not_hide_recent_fixes(self):
        # git log --since stops at the first commit older than the window, so a fix inside the
        # window must still be found when an older fix sits at HEAD.
        self.init_repo()
        self.commit("feat: add xy (#1)", {
            "src/x.py": python_fn("x", 1),
            "src/y.py": python_fn("y", 1),
        }, ago(120))
        self.commit("fix(x): recent", {"src/x.py": python_fn("x", 2)}, ago(1))
        self.commit("fix(y): old", {"src/y.py": python_fn("y", 2)}, ago(40))

        data = self.run_json("--since", "30")

        self.assertEqual([e["subject"] for e in data["escapes"]], ["fix(x): recent"])
        self.assertEqual(data["summary"]["fixes"], 1)

    def test_fix_appending_to_an_existing_test_file_is_adds_test(self):
        self.init_repo()
        self.commit("feat: add t (#1)", {
            "src/t.py": python_fn("t", 1),
            "tests/test_t.py": "def test_t():\n    pass\n",
        }, ago(5))
        self.commit("fix(t): return two", {
            "src/t.py": python_fn("t", 2),
            "tests/test_t.py": "def test_t():\n    pass\n\ndef test_two():\n    pass\n",
        }, ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(data["escapes"][0]["tags"], ["adds-test"])

    def test_json_still_writes_the_markdown_report(self):
        self.init_repo()
        self.commit("feat: add x (#1)", {"src/x.py": python_fn("x", 1)}, ago(5))
        self.commit("fix(x): two", {"src/x.py": python_fn("x", 2)}, ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(data["summary"]["fixes"], 1)
        self.assertTrue(self.report().startswith("1 fixes;"))



class DefaultTestPatternTests(Base):
    def test_fix_touching_only_a_spec_file_is_not_an_escape(self):
        self.init_repo()
        self.commit("feat: add cart (#3)", {"src/cart.ts": "cart = 1\n"}, ago(5))
        self.commit("fix: correct the cart spec assertion", {"src/cart.spec.ts": "expect(1)\n"},
                    ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(data["escapes"], [])

    def test_spec_file_with_code_change_is_adds_test(self):
        self.init_repo()
        self.commit("feat: add cart (#3)", {"src/cart.ts": "cart = 1\n"}, ago(5))
        self.commit("fix(cart): total", {
            "src/cart.ts": "cart = 2\n",
            "src/cart.spec.ts": "expect(2)\n",
        }, ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(data["escapes"][0]["tags"], ["adds-test"])

    def test_pycache_test_named_file_is_not_a_test(self):
        self.init_repo()
        self.commit("feat: add cart (#3)", {"src/cart.py": "cart = 1\n"}, ago(5))
        self.commit("fix(cart): total", {
            "src/cart.py": "cart = 2\n",
            "src/__pycache__/test_cart.py": "cached\n",
        }, ago(2))

        data = self.run_json("--since", "30")

        self.assertEqual(data["escapes"][0]["tags"], ["no-check"])


if __name__ == "__main__":
    unittest.main()
