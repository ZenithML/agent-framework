"""Tests for bench retro's follow-up fixes and reverts (requirements Story 4): bench/followups.py."""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import followups  # noqa: E402
from bench.followups import RetroError  # noqa: E402

REAL_ESCAPES = ROOT / "plugins/sdd/scripts/escapes.py"


def make_repo(path):
    """An empty git repository whose HEAD is main."""
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
    return path


def commit(repo, subject, text=None, date=None):
    """Commit with the given subject; `text` (when given) becomes src/a.py's content."""
    if text is not None:
        target = Path(repo) / "src" / "a.py"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    env = dict(os.environ)
    if date is not None:
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.com",
         "commit", "-q", "--allow-empty", "-m", subject],
        check=True, env=env)


def make_stub(folder, *, stdout="", stderr="", code=0, record=None):
    """A stand-in escapes script: records its argv (as JSON) when `record` is given, prints canned
    output and exits with `code`."""
    script = folder / "stub_escapes.py"
    lines = ["import json, sys", "from pathlib import Path"]
    if record is not None:
        lines.append(f"Path({str(record)!r}).write_text(json.dumps(sys.argv[1:]), encoding='utf-8')")
    lines += [f"sys.stdout.write({stdout!r})", f"sys.stderr.write({stderr!r})", f"sys.exit({code})"]
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return script


class TempCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)


class ParseRevertTests(unittest.TestCase):
    def test_first_story_example_counts_against_12(self):
        self.assertEqual(followups.parse_revert('Revert "feat: x (#12)" (#15)'), 12)

    def test_nested_story_example_counts_against_15(self):
        subject = 'Revert "Revert "feat: x (#12)" (#15)" (#16)'
        self.assertEqual(followups.parse_revert(subject), 15)

    def test_quoted_part_without_pr_is_none(self):
        self.assertIsNone(followups.parse_revert('Revert "feat: x" (#15)'))

    def test_no_closing_quote_is_none(self):
        self.assertIsNone(followups.parse_revert('Revert "'))
        self.assertIsNone(followups.parse_revert('Revert "feat: x (#12)'))

    def test_not_a_revert_is_none(self):
        self.assertIsNone(followups.parse_revert("feat: x (#12)"))


class RevertCountTests(TempCase):
    def test_counts_only_numbers_in_the_file(self):
        repo = make_repo(self.tmp / "clone")
        commit(repo, "feat: a (#1)")
        commit(repo, 'Revert "feat: x (#12)" (#15)')
        commit(repo, 'Revert "Revert "feat: x (#12)" (#15)" (#16)')
        self.assertEqual(followups.reverts(str(repo), "main", {12, 15, 16}), {12: 1, 15: 1})

    def test_two_reverts_of_one_pr_count_two(self):
        repo = make_repo(self.tmp / "clone")
        commit(repo, 'Revert "feat: x (#12)" (#15)')
        commit(repo, 'Revert "feat: y (#12)" (#17)')
        self.assertEqual(followups.reverts(str(repo), "main", {12}), {12: 2})

    def test_unknown_branch_is_a_git_log_error(self):
        repo = make_repo(self.tmp / "clone")
        commit(repo, "feat: a (#1)")
        with self.assertRaises(RetroError) as ctx:
            followups.reverts(str(repo), "nosuch", {1})
        self.assertRegex(ctx.exception.args[0], r"^git log failed \(exit \d+\): fatal")


class FollowupCountTests(TempCase):
    def setUp(self):
        super().setUp()
        self.clone = make_repo(self.tmp / "clone")
        commit(self.clone, "feat: a (#1)")

    def test_counts_each_distinct_origin_pr_once_per_escape(self):
        report = {"version": 1, "escapes": [
            {"sha": "a", "origins": [{"pr": 1}, {"pr": 1}, {"pr": 9}]},
            {"sha": "b", "origins": [{"pr": 1}, {"pr": None}]},
        ]}
        stub = make_stub(self.tmp, stdout=json.dumps(report))
        self.assertEqual(followups.followup_fixes(str(self.clone), stub, 3, 14, {1, 2}), {1: 2})

    def test_escape_with_origins_one_one_nine_gives_one(self):
        report = {"version": 1, "escapes": [{"sha": "a", "origins": [{"pr": 1}, {"pr": 1}, {"pr": 9}]}]}
        stub = make_stub(self.tmp, stdout=json.dumps(report))
        self.assertEqual(followups.followup_fixes(str(self.clone), stub, 3, 14, {1}), {1: 1})

    def test_malformed_escapes_and_origins_are_skipped(self):
        report = {"version": 1, "escapes": [
            "not an escape",
            {"sha": "b"},
            {"sha": "c", "origins": "pr 1"},
            {"sha": "d", "origins": [5, "x"]},
            {"sha": "a", "origins": [{"pr": 1}]},
        ]}
        stub = make_stub(self.tmp, stdout=json.dumps(report))
        self.assertEqual(followups.followup_fixes(str(self.clone), stub, 3, 14, {1}), {1: 1})

    def test_boolean_pr_is_not_counted_as_pr_one(self):
        report = {"version": 1, "escapes": [{"sha": "a", "origins": [{"pr": True}]}]}
        stub = make_stub(self.tmp, stdout=json.dumps(report))
        self.assertEqual(followups.followup_fixes(str(self.clone), stub, 3, 14, {1}), {})

    def test_passes_json_since_max_age_and_an_out_path_outside_the_clone(self):
        record = self.tmp / "argv.json"
        stub = make_stub(self.tmp, stdout='{"escapes": []}', record=record)
        self.assertEqual(followups.followup_fixes(str(self.clone), stub, 3, 14, {1}), {})
        argv = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual(argv[:1], ["--json"])
        self.assertEqual(argv[1:3], ["--since", "3"])
        self.assertEqual(argv[3:5], ["--max-age", "14"])
        self.assertEqual(argv[5], "--out")
        out = Path(argv[6]).resolve()
        clone = self.clone.resolve()
        self.assertNotEqual(out, clone)
        self.assertNotIn(clone, out.parents)

    def test_missing_script_is_not_found(self):
        with self.assertRaises(RetroError) as ctx:
            followups.find_escapes_script("missing/escapes.py", cwd=str(self.tmp))
        self.assertEqual(str(ctx.exception), "escapes.py not found at missing/escapes.py")

    def test_default_script_is_the_sdd_plugin_escapes(self):
        self.assertEqual(followups.find_escapes_script(None), REAL_ESCAPES)

    def test_relative_escapes_resolves_from_the_caller_cwd(self):
        record = self.tmp / "argv.json"
        make_stub(self.tmp, stdout='{"escapes": []}', record=record)
        found = followups.find_escapes_script("stub_escapes.py", cwd=str(self.tmp))
        self.assertTrue(found.is_absolute())
        self.assertEqual(found.resolve(), (self.tmp / "stub_escapes.py").resolve())
        self.assertEqual(followups.followup_fixes(str(self.clone), found, 2, 14, {1}), {})
        self.assertTrue(record.exists())

    def test_nonzero_exit_reports_the_first_stderr_line(self):
        stub = make_stub(self.tmp, stderr="\n  \nboom: bad thing\nsecond line\n", code=3)
        with self.assertRaises(RetroError) as ctx:
            followups.followup_fixes(str(self.clone), stub, 3, 14, {1})
        self.assertEqual(str(ctx.exception), "escapes.py failed (exit 3): boom: bad thing")

    def test_nonzero_exit_with_blank_stderr(self):
        stub = make_stub(self.tmp, stderr="  \n", code=4)
        with self.assertRaises(RetroError) as ctx:
            followups.followup_fixes(str(self.clone), stub, 3, 14, {1})
        self.assertEqual(str(ctx.exception), "escapes.py failed (exit 4): no error output")

    def test_exit_zero_with_non_json_output(self):
        stub = make_stub(self.tmp, stdout="hello\n")
        with self.assertRaises(RetroError) as ctx:
            followups.followup_fixes(str(self.clone), stub, 3, 14, {1})
        self.assertEqual(str(ctx.exception), "escapes.py failed (exit 0): output is not its JSON report")

    def test_exit_zero_with_json_that_has_no_escapes_list(self):
        stub = make_stub(self.tmp, stdout='{"escapes": 3}')
        with self.assertRaises(RetroError) as ctx:
            followups.followup_fixes(str(self.clone), stub, 3, 14, {1})
        self.assertEqual(str(ctx.exception), "escapes.py failed (exit 0): output is not its JSON report")

    def test_real_escapes_script_leaves_the_clone_clean(self):
        clone = self.clone
        now = int(time.time())
        origin_text = "one\ntwo\nthree\n"
        commit(clone, "feat: add thing (#1)", text=origin_text, date=f"{now - 120} +0000")
        commit(clone, "fix: thing (#2)", text="one\nTWO\nthree\n", date=f"{now} +0000")
        self.assertEqual(
            subprocess.run(["git", "-C", str(clone), "status", "--porcelain"],
                           capture_output=True, text=True, check=True).stdout, "")
        result = followups.followup_fixes(str(clone), REAL_ESCAPES, 2, 14, {1, 2})
        self.assertEqual(result, {1: 1})
        status = subprocess.run(["git", "-C", str(clone), "status", "--porcelain"],
                                capture_output=True, text=True, check=True).stdout
        self.assertEqual(status, "")


class CheckWorkTreeTests(TempCase):
    def test_git_repository_passes(self):
        repo = make_repo(self.tmp / "clone")
        followups.check_work_tree(str(repo))

    def test_plain_folder_is_not_a_work_tree(self):
        folder = self.tmp / "plain"
        folder.mkdir()
        with self.assertRaises(RetroError) as ctx:
            followups.check_work_tree(str(folder))
        self.assertEqual(str(ctx.exception), f"--clone {folder}: not a git work tree")


class BranchOfTests(TempCase):
    def test_reads_main_branch_from_config(self):
        clone = self.tmp / "clone"
        (clone / ".claude" / "sdd").mkdir(parents=True)
        (clone / ".claude" / "sdd" / "config.json").write_text(
            json.dumps({"branching": {"mainBranch": "trunk"}}), encoding="utf-8")
        self.assertEqual(followups.branch_of(str(clone)), "trunk")

    def test_defaults_to_main_without_config(self):
        self.assertEqual(followups.branch_of(str(self.tmp)), "main")

    def test_defaults_to_main_when_config_is_not_json(self):
        clone = self.tmp / "clone"
        (clone / ".claude" / "sdd").mkdir(parents=True)
        (clone / ".claude" / "sdd" / "config.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(followups.branch_of(str(clone)), "main")

    def test_malformed_config_defaults_to_main(self):
        cases = {
            "config is a JSON list": "[]",
            "branching is not an object": json.dumps({"branching": "trunk"}),
            "mainBranch is empty": json.dumps({"branching": {"mainBranch": ""}}),
            "mainBranch is not a string": json.dumps({"branching": {"mainBranch": 5}}),
        }
        for label, text in cases.items():
            with self.subTest(label):
                clone = self.tmp / label.replace(" ", "-")
                (clone / ".claude" / "sdd").mkdir(parents=True)
                (clone / ".claude" / "sdd" / "config.json").write_text(text, encoding="utf-8")
                self.assertEqual(followups.branch_of(str(clone)), "main")


class EscapeDaysTests(unittest.TestCase):
    def test_rounds_up_and_adds_one(self):
        now = dt.datetime(2026, 12, 19, 12, 0, 0, tzinfo=dt.timezone.utc)
        day = dt.timedelta(days=1)
        self.assertEqual(followups.escape_days(now, now), 1)
        self.assertEqual(followups.escape_days(now - day, now), 2)
        self.assertEqual(followups.escape_days(now - day - dt.timedelta(seconds=1), now), 3)
        self.assertEqual(followups.escape_days(now - 2.5 * day, now), 4)


if __name__ == "__main__":
    unittest.main()
