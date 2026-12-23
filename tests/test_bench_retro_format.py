"""Tests for the retro clock and the sdd-bench/prs@1 file: parsing, first-problem reporting, dump, CLI."""
import datetime as dt
import json
import os
import stat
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

from bench import clock, prsfmt  # noqa: E402

UTC = dt.timezone.utc
DATE_REASON = "must be a date-time with seconds and an offset"
INT_REASON = "must be a non-negative integer"
REPO_REASON = "must be owner/name with letters, digits, '.', '_' or '-' on each side"


def valid_pr(number=1, **overrides):
    pr = {
        "number": number,
        "title": "feat: add a widget",
        "body": "",
        "created_at": "2026-03-01T10:00:00Z",
        "merged_at": "2026-03-01T12:00:00Z",
        "commits": 2,
        "additions": 10,
        "deletions": 3,
        "ci_failed_commits": 1,
    }
    pr.update(overrides)
    return pr


def valid_file(prs=None, **overrides):
    obj = {
        "schema": "sdd-bench/prs@1",
        "repo": "o/r",
        "since": "2026-01-01T00:00:00Z",
        "collected_at": "2026-03-02T00:00:00Z",
        "prs": [valid_pr()] if prs is None else prs,
    }
    obj.update(overrides)
    return obj


class ParseDatetimeTests(unittest.TestCase):
    def test_accepts_z_suffix(self):
        self.assertEqual(clock.parse_datetime("2026-03-01T10:00:00Z"),
                         dt.datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC))

    def test_accepts_positive_and_negative_offsets(self):
        expected = dt.datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
        self.assertEqual(clock.parse_datetime("2026-03-01T12:30:00+02:30"), expected)
        self.assertEqual(clock.parse_datetime("2026-03-01T05:00:00-05:00"), expected)

    def test_rejects_date_only(self):
        self.assertIsNone(clock.parse_datetime("2026-03-01"))

    def test_rejects_missing_offset(self):
        self.assertIsNone(clock.parse_datetime("2026-03-01T10:00:00"))

    def test_rejects_missing_seconds(self):
        self.assertIsNone(clock.parse_datetime("2026-03-01T10:00Z"))

    def test_rejects_garbage_and_impossible_dates(self):
        self.assertIsNone(clock.parse_datetime("not a date"))
        self.assertIsNone(clock.parse_datetime("2026-13-01T10:00:00Z"))

    def test_rejects_non_strings(self):
        self.assertIsNone(clock.parse_datetime(None))
        self.assertIsNone(clock.parse_datetime(5))

    def test_rejects_out_of_range_offsets(self):
        self.assertIsNone(clock.parse_datetime("2026-03-01T10:00:00+24:00"))
        self.assertIsNone(clock.parse_datetime("2026-03-01T10:00:00+01:60"))

    def test_rejects_out_of_range_clock_fields(self):
        self.assertIsNone(clock.parse_datetime("2026-03-01T24:00:00Z"))
        self.assertIsNone(clock.parse_datetime("2026-03-01T10:60:00Z"))
        self.assertIsNone(clock.parse_datetime("2026-03-01T10:00:60Z"))

    def test_rejects_fractional_seconds(self):
        self.assertIsNone(clock.parse_datetime("2026-03-01T10:00:00.5Z"))


class ClockTests(unittest.TestCase):
    def test_now_honours_sdd_bench_now(self):
        with mock.patch.dict(os.environ, {"SDD_BENCH_NOW": "2026-03-02T08:00:00+01:00"}):
            self.assertEqual(clock.now(), dt.datetime(2026, 3, 2, 7, 0, 0, tzinfo=UTC))

    def test_now_without_override_is_current_utc(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("SDD_BENCH_NOW", None)
            before = dt.datetime.now(UTC)
            current = clock.now()
            after = dt.datetime.now(UTC)
        self.assertEqual(current.utcoffset(), dt.timedelta(0))
        self.assertLessEqual(before, current)
        self.assertLessEqual(current, after)

    def test_format_utc_writes_z_suffix(self):
        local = dt.datetime(2026, 3, 1, 12, 30, 5, tzinfo=dt.timezone(dt.timedelta(hours=2, minutes=30)))
        self.assertEqual(clock.format_utc(local), "2026-03-01T10:00:05Z")


class LoadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, content, name="prs.json"):
        path = self.dir / name
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            text = content if isinstance(content, str) else json.dumps(content)
            path.write_text(text, encoding="utf-8")
        return path

    def assert_problem(self, content, reason):
        path = self.write(content)
        with self.assertRaises(prsfmt.PrsError) as ctx:
            prsfmt.load(str(path))
        self.assertEqual(str(ctx.exception), f"{path}: {reason}")

    def assert_entry_problem(self, pr_overrides, field, reason):
        pr = valid_pr(**pr_overrides)
        self.assert_problem(valid_file(prs=[pr]), f"prs[0].{field}: {reason}")

    def test_valid_file_loads_and_is_returned(self):
        obj = valid_file()
        path = self.write(obj)
        self.assertEqual(prsfmt.load(str(path)), obj)

    def test_empty_prs_list_is_valid(self):
        path = self.write(valid_file(prs=[]))
        self.assertEqual(prsfmt.load(str(path))["prs"], [])

    def test_unknown_extra_fields_are_kept(self):
        obj = valid_file(notes="kept")
        obj["prs"][0]["labels"] = ["x"]
        path = self.write(obj)
        loaded = prsfmt.load(str(path))
        self.assertEqual(loaded["notes"], "kept")
        self.assertEqual(loaded["prs"][0]["labels"], ["x"])

    def test_missing_file_is_unreadable(self):
        path = self.dir / "missing.json"
        with self.assertRaises(prsfmt.PrsError) as ctx:
            prsfmt.load(str(path))
        self.assertEqual(str(ctx.exception), f"{path}: cannot be read: No such file or directory")

    def test_non_utf8_file_is_unreadable(self):
        self.assert_problem(b"\xff\xfe\x00", "is not valid UTF-8")

    def test_non_json_file_is_refused(self):
        path = self.write("{not json")
        with self.assertRaises(prsfmt.PrsError) as ctx:
            prsfmt.load(str(path))
        self.assertTrue(str(ctx.exception).startswith(f"{path}: is not valid JSON: "))

    def test_oversized_integer_literal_is_refused_as_invalid_json(self):
        path = self.write('{"prs":[{"number":1' + "0" * 4400 + "}]}")
        with self.assertRaises(prsfmt.PrsError) as ctx:
            prsfmt.load(str(path))
        self.assertTrue(str(ctx.exception).startswith(f"{path}: is not valid JSON: "),
                        str(ctx.exception))

    def test_json_list_top_level_is_refused(self):
        self.assert_problem([valid_file()], "top level must be a JSON object")

    def test_wrong_schema_is_refused(self):
        self.assert_problem(valid_file(schema="sdd-bench/prs@2"),
                            "schema: must be exactly sdd-bench/prs@1")

    def test_missing_top_level_field_is_required(self):
        obj = valid_file()
        del obj["since"]
        self.assert_problem(obj, "since: is required")

    def test_repo_must_be_owner_and_name(self):
        self.assert_problem(valid_file(repo="nope"),
                            "repo: must be owner/name with letters, digits, '.', '_' or '-' on each side")

    def test_since_and_collected_at_must_be_date_times(self):
        self.assert_problem(valid_file(since="2026-01-01"), f"since: {DATE_REASON}")
        self.assert_problem(valid_file(collected_at=5), f"collected_at: {DATE_REASON}")

    def test_prs_must_be_a_list(self):
        self.assert_problem(valid_file(prs={}), "prs: must be a list")

    def test_entry_must_be_an_object(self):
        self.assert_problem(valid_file(prs=["x"]), "prs[0]: must be an object")

    def test_boolean_number_is_not_an_integer(self):
        self.assert_entry_problem({"number": True}, "number", "must be a positive integer")

    def test_number_must_be_positive(self):
        self.assert_entry_problem({"number": 0}, "number", "must be a positive integer")

    def test_duplicate_number_is_refused(self):
        path = self.write(valid_file(prs=[valid_pr(4), valid_pr(4, title="other")]))
        with self.assertRaises(prsfmt.PrsError) as ctx:
            prsfmt.load(str(path))
        self.assertEqual(str(ctx.exception), f"{path}: prs[1].number: duplicates prs[0].number")

    def test_title_and_body_must_be_strings(self):
        self.assert_entry_problem({"title": 5}, "title", "must be a string")
        self.assert_entry_problem({"body": None}, "body", "must be a string")

    def test_created_at_must_be_a_date_time(self):
        self.assert_entry_problem({"created_at": "2026-03-01"}, "created_at", DATE_REASON)

    def test_merged_before_created_is_refused(self):
        self.assert_entry_problem({"merged_at": "2026-03-01T09:59:59Z"}, "merged_at",
                                  "must not be before created_at")

    def test_merged_equal_to_created_is_allowed(self):
        path = self.write(valid_file(prs=[valid_pr(merged_at="2026-03-01T10:00:00Z")]))
        prsfmt.load(str(path))

    def test_counts_must_be_non_negative_integers(self):
        self.assert_entry_problem({"commits": -1}, "commits", INT_REASON)
        self.assert_entry_problem({"commits": True}, "commits", INT_REASON)
        self.assert_entry_problem({"additions": "3"}, "additions", INT_REASON)
        self.assert_entry_problem({"deletions": 1.5}, "deletions", INT_REASON)

    def test_ci_failed_commits_may_be_null(self):
        path = self.write(valid_file(prs=[valid_pr(ci_failed_commits=None)]))
        prsfmt.load(str(path))

    def test_ci_failed_commits_cannot_exceed_commits(self):
        self.assert_entry_problem({"commits": 2, "ci_failed_commits": 3}, "ci_failed_commits",
                                  "must be null or an integer from 0 to commits")

    def test_ci_failed_commits_cannot_be_a_boolean(self):
        self.assert_entry_problem({"ci_failed_commits": False}, "ci_failed_commits",
                                  "must be null or an integer from 0 to commits")

    def test_missing_entry_field_is_required(self):
        pr = valid_pr()
        del pr["deletions"]
        self.assert_problem(valid_file(prs=[pr]), "prs[0].deletions: is required")

    def test_first_problem_is_in_entry_order(self):
        path = self.write(valid_file(prs=[
            valid_pr(1),
            valid_pr(2, merged_at="2026-03-01T09:00:00Z"),
            valid_pr(True),
        ]))
        with self.assertRaises(prsfmt.PrsError) as ctx:
            prsfmt.load(str(path))
        self.assertEqual(str(ctx.exception), f"{path}: prs[1].merged_at: must not be before created_at")

    def test_top_level_problem_comes_before_entry_problems(self):
        self.assert_problem(valid_file(schema="x", prs=[valid_pr(True)]),
                            "schema: must be exactly sdd-bench/prs@1")

    def test_number_is_checked_before_later_fields_of_the_same_entry(self):
        self.assert_entry_problem({"number": True, "title": 5}, "number", "must be a positive integer")

    def test_repo_rejects_empty_owner_or_name_and_extra_parts(self):
        for repo in ("/r", "o/", "o/r/extra", "o/r x"):
            with self.subTest(repo=repo):
                self.assert_problem(valid_file(repo=repo), f"repo: {REPO_REASON}")

    def test_repo_rejects_non_string(self):
        self.assert_problem(valid_file(repo=5), f"repo: {REPO_REASON}")

    def test_repo_accepts_dots_underscores_and_dashes(self):
        path = self.write(valid_file(repo="a.b_c-d/e.f"))
        self.assertEqual(prsfmt.load(str(path))["repo"], "a.b_c-d/e.f")

    def test_merged_at_is_compared_as_an_instant_across_offsets(self):
        # 10:00+02:00 is 08:00Z, so 09:30Z is later and valid.
        path = self.write(valid_file(prs=[valid_pr(created_at="2026-01-01T10:00:00+02:00",
                                                   merged_at="2026-01-01T09:30:00Z")]))
        prsfmt.load(str(path))

    def test_merged_before_created_across_offsets_is_refused(self):
        # 09:30+02:00 is 07:30Z, which is before 10:00Z.
        self.assert_entry_problem({"created_at": "2026-01-01T10:00:00Z",
                                   "merged_at": "2026-01-01T09:30:00+02:00"},
                                  "merged_at", "must not be before created_at")

    def test_ci_failed_commits_may_equal_commits(self):
        path = self.write(valid_file(prs=[valid_pr(commits=2, ci_failed_commits=2)]))
        prsfmt.load(str(path))

    def test_ci_failed_commits_cannot_be_negative(self):
        self.assert_entry_problem({"ci_failed_commits": -1}, "ci_failed_commits",
                                  "must be null or an integer from 0 to commits")

    def test_additions_and_deletions_cannot_be_booleans_or_floats(self):
        self.assert_entry_problem({"additions": True}, "additions", INT_REASON)
        self.assert_entry_problem({"deletions": True}, "deletions", INT_REASON)
        self.assert_entry_problem({"additions": 1.0}, "additions", INT_REASON)

    def test_top_level_order_reports_repo_before_since(self):
        self.assert_problem(valid_file(repo="nope", since="2026-01-01"), f"repo: {REPO_REASON}")

    def test_top_level_order_reports_collected_at_before_prs(self):
        self.assert_problem(valid_file(collected_at=5, prs={}), f"collected_at: {DATE_REASON}")

    def test_entry_order_reports_title_before_created_at(self):
        self.assert_problem(valid_file(prs=[valid_pr(title=5, created_at="2026-03-01")]),
                            "prs[0].title: must be a string")

    def test_entry_order_reports_commits_before_ci_failed_commits(self):
        self.assert_problem(valid_file(prs=[valid_pr(commits=-1, ci_failed_commits=5)]),
                            f"prs[0].commits: {INT_REASON}")

    def test_entry_order_reports_merged_at_before_commits(self):
        self.assert_problem(valid_file(prs=[valid_pr(merged_at="2026-03-01", commits=-1)]),
                            f"prs[0].merged_at: {DATE_REASON}")

    def test_deeply_nested_json_is_refused_as_invalid_json(self):
        path = self.write("[" * 100000 + "]" * 100000)
        with self.assertRaises(prsfmt.PrsError) as ctx:
            prsfmt.load(str(path))
        self.assertTrue(str(ctx.exception).startswith(f"{path}: is not valid JSON: "))


class DumpTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_writes_json_with_final_newline_creating_parents(self):
        path = self.dir / "sub" / "deeper" / "prs.json"
        obj = valid_file()
        prsfmt.dump(str(path), obj)
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n"))
        self.assertEqual(json.loads(text), obj)

    def test_failed_dump_leaves_existing_file_unchanged(self):
        path = self.dir / "prs.json"
        path.write_text("old\n", encoding="utf-8")
        with self.assertRaises(TypeError):
            prsfmt.dump(str(path), {"prs": [object()]})
        self.assertEqual(path.read_text(encoding="utf-8"), "old\n")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["prs.json"])

    def test_replaces_existing_file(self):
        path = self.dir / "prs.json"
        path.write_text("old\n", encoding="utf-8")
        prsfmt.dump(str(path), valid_file(prs=[]))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["prs"], [])
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["prs.json"])


    def test_failed_replace_leaves_existing_file_and_no_temp_file(self):
        path = self.dir / "prs.json"
        path.write_text("old\n", encoding="utf-8")
        with mock.patch("os.replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                prsfmt.dump(str(path), valid_file())
        self.assertEqual(path.read_text(encoding="utf-8"), "old\n")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["prs.json"])

    def test_replaced_file_gets_umask_mode_not_0600(self):
        path = self.dir / "prs.json"
        path.write_text("old\n", encoding="utf-8")
        previous = os.umask(0o022)
        try:
            prsfmt.dump(str(path), valid_file())
        finally:
            os.umask(previous)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o644)


class RetroReportCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def run_cli(self, *args):
        # cwd is the temp folder: a report with no --out writes bench-results/ under the cwd
        return subprocess.run([sys.executable, str(ENTRY), "retro", "report", *args],
                              capture_output=True, text=True, cwd=self.dir)

    def test_broken_file_names_the_first_problem(self):
        path = self.dir / "prs.json"
        path.write_text(json.dumps(valid_file(prs=[
            valid_pr(1),
            valid_pr(2, merged_at="2026-03-01T09:00:00Z"),
            valid_pr(True),
        ])), encoding="utf-8")
        result = self.run_cli(str(path))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout,
                         f"error: {path}: prs[1].merged_at: must not be before created_at\n")

    def test_missing_file_exits_2(self):
        path = self.dir / "missing.json"
        result = self.run_cli(str(path))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout,
                         f"error: {path}: cannot be read: No such file or directory\n")

    def test_valid_file_exits_0(self):
        path = self.dir / "prs.json"
        path.write_text(json.dumps(valid_file()), encoding="utf-8")
        result = self.run_cli(str(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("error", result.stdout)

    def test_deeply_nested_json_exits_2(self):
        path = self.dir / "prs.json"
        path.write_text("[" * 100000 + "]" * 100000, encoding="utf-8")
        result = self.run_cli(str(path))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(result.stdout.startswith(f"error: {path}: is not valid JSON: "))

    def test_oversized_integer_exits_2_without_traceback(self):
        path = self.dir / "prs.json"
        path.write_text('{"prs":[{"number":1' + "0" * 4400 + "}]}", encoding="utf-8")
        result = self.run_cli(str(path))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(result.stdout.startswith(f"error: {path}: is not valid JSON: "),
                        result.stdout)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
