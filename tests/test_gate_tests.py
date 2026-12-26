"""Tests for gate-tests.py: `ran` (the test count rises when test files are added), `listed`
(every tracked test file is in test.suiteList or matched by test.suiteExclude) and `known`
(failing tests have valid, unexpired known-failure entries). Each test runs the script as a
subprocess in a temp git repository or directory."""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/sdd/scripts/gate-tests.py"


def utc_today():
    return datetime.datetime.now(datetime.timezone.utc).date()


def days_from_today(n):
    return (utc_today() + datetime.timedelta(days=n)).isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def run_script(self, *args, env=None):
        full_env = {**os.environ, **env} if env else None
        r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=str(self.dir),
                           env=full_env, capture_output=True, text=True, encoding="utf-8")
        return r.returncode, r.stdout + r.stderr

    def write(self, name, content):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    def snapshot(self, name, tests):
        return self.write(name, {"version": 1, "label": name, "tests": tests})

    def config(self, test_section):
        return self.write(".claude/sdd/config.json", {"test": test_section})

    def git_repo(self, *files):
        """A git repository with the given files tracked (added to the index, not committed)."""
        subprocess.run(["git", "init", "-q"], cwd=str(self.dir), check=True)
        for name in files:
            self.write(name, "")
        subprocess.run(["git", "add", "--", *files], cwd=str(self.dir), check=True)


class RanTests(Base):
    def setUp(self):
        super().setUp()
        self.write("tests/test_new.py", "")
        self.write("other/test_new.py", "")

    def before_after(self, before, after):
        return (self.snapshot("before.json", before), self.snapshot("after.json", after))

    def test_count_rising_with_an_added_file_passes(self):
        b, a = self.before_after({"passed": 10, "failed": 0}, {"passed": 12, "failed": 0})
        code, out = self.run_script("ran", "--before", b, "--after", a, "--added", "tests/test_new.py")
        self.assertEqual(code, 0, out)
        self.assertTrue(out.startswith("OK"), out)

    def test_count_not_rising_with_an_added_file_fails(self):
        b, a = self.before_after({"passed": 10, "failed": 0}, {"passed": 10, "failed": 0})
        code, out = self.run_script("ran", "--before", b, "--after", a, "--added", "other/test_new.py")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: 1 test file(s) added but the test count did not rise (10 -> 10)", out)
        self.assertIn("is the new file run by commands.test?", out)

    def test_failed_tests_count_toward_the_total(self):
        b, a = self.before_after({"passed": 10, "failed": 0}, {"passed": 9, "failed": 2})
        code, out = self.run_script("ran", "--before", b, "--after", a, "--added", "tests/test_new.py")
        self.assertEqual(code, 0, out)

    def test_a_falling_count_fails(self):
        b, a = self.before_after({"passed": 10, "failed": 0}, {"passed": 8, "failed": 0})
        code, out = self.run_script("ran", "--before", b, "--after", a, "--added", "tests/test_new.py")
        self.assertEqual(code, 1, out)
        self.assertIn("(10 -> 8)", out)

    def test_no_added_files_is_ok(self):
        b, a = self.before_after({"passed": 10, "failed": 0}, {"passed": 10, "failed": 0})
        code, out = self.run_script("ran", "--before", b, "--after", a, "--added")
        self.assertEqual(code, 0, out)
        self.assertIn("OK: no test files added", out)

    def test_unparsed_before_counts_are_unknown_not_ok(self):
        b, a = self.before_after(None, {"passed": 12, "failed": 0})
        code, out = self.run_script("ran", "--before", b, "--after", a, "--added", "tests/test_new.py")
        self.assertEqual(code, 0, out)
        self.assertIn("UNKNOWN: before snapshot has no parsed test counts", out)
        self.assertNotIn("OK", out)

    def test_unparsed_after_counts_are_unknown_not_ok(self):
        b, a = self.before_after({"passed": 10, "failed": 0}, None)
        code, out = self.run_script("ran", "--before", b, "--after", a, "--added", "tests/test_new.py")
        self.assertEqual(code, 0, out)
        self.assertIn("UNKNOWN: after snapshot has no parsed test counts", out)
        self.assertNotIn("OK", out)

    def test_added_file_that_does_not_exist_is_a_usage_error(self):
        b, a = self.before_after({"passed": 10, "failed": 0}, {"passed": 12, "failed": 0})
        code, out = self.run_script("ran", "--before", b, "--after", a, "--added", "tests/test_gone.py")
        self.assertEqual(code, 2, out)

    def test_missing_snapshot_is_a_usage_error(self):
        b = self.snapshot("before.json", {"passed": 10, "failed": 0})
        code, out = self.run_script("ran", "--before", b, "--after", self.dir / "nope.json",
                                    "--added", "tests/test_new.py")
        self.assertEqual(code, 2, out)

    def test_snapshot_that_is_not_json_is_a_usage_error(self):
        b = self.snapshot("before.json", {"passed": 10, "failed": 0})
        bad = self.write("after.json", "not json {")
        code, out = self.run_script("ran", "--before", b, "--after", bad, "--added", "tests/test_new.py")
        self.assertEqual(code, 2, out)


class RanFilesTests(Base):
    """`ran --files SNAPSHOT`: each added file was run on its own (evidence.py --test-files)."""

    def setUp(self):
        super().setUp()
        self.write("tests/test_new.py", "")
        self.write("tests/test_two.py", "")

    def ran(self, files, *added):
        snap = self.write("after.json", {"version": 1, "label": "after", "test_files": files})
        return self.run_script("ran", "--files", snap, "--added", *added)

    def test_added_files_that_ran_and_passed_are_ok(self):
        ok = {"exit": 0, "tests": {"passed": 2, "failed": 0}}
        code, out = self.ran({"tests/test_new.py": ok, "tests/test_two.py": ok},
                             "tests/test_new.py", "./tests/test_two.py")
        self.assertEqual(code, 0, out)
        self.assertIn("OK: 2 added test file(s) ran and passed", out)

    def test_a_file_that_was_not_run_failed_or_holds_no_tests_fails(self):
        for files, why in (({}, "was not run"),
                           ({"tests/test_new.py": {"exit": 1, "tests": None}}, "exit 1"),
                           ({"tests/test_new.py": {"exit": 0, "tests": {"passed": 0, "failed": 0}}}, "no tests")):
            with self.subTest(why=why):
                code, out = self.ran(files, "tests/test_new.py")
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL: tests/test_new.py", out)
                self.assertIn(why, out)

    def test_an_unreadable_count_is_said(self):
        code, out = self.ran({"tests/test_new.py": {"exit": 0, "tests": None}}, "tests/test_new.py")
        self.assertEqual(code, 0, out)
        self.assertIn("NOTE: tests/test_new.py passed, but its test count could not be read", out)

    def test_it_says_when_nothing_shows_that_the_suite_runs_the_file(self):
        ok = {"tests/test_new.py": {"exit": 0, "tests": {"passed": 1, "failed": 0}}}
        note = "NOTE: test.suiteList is not set, so nothing shows that commands.test runs these files"
        self.assertIn(note, self.ran(ok, "tests/test_new.py")[1])
        self.config({"suiteList": "suites.txt"})
        self.assertNotIn(note, self.ran(ok, "tests/test_new.py")[1])

    def test_usage_errors(self):
        snap = self.snapshot("s.json", {"passed": 1, "failed": 0})
        for args in (["ran", "--files", snap, "--added", "tests/test_new.py"],   # no test_files in it
                     ["ran", "--files", snap, "--before", snap, "--after", snap],
                     ["ran", "--before", snap], ["ran"]):
            with self.subTest(args=args[1:2]):
                self.assertEqual(self.run_script(*args)[0], 2)

    def test_no_added_files_needs_no_snapshot(self):
        code, out = self.run_script("ran", "--added")
        self.assertEqual((code, out.strip()), (0, "OK: no test files added"))


class ListedTests(Base):
    SUITES = ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py"]

    def test_unlisted_test_file_fails_with_a_json_list(self):
        self.git_repo(*self.SUITES)
        self.write("suites.json", ["tests/test_a.py", "tests/test_b.py"])
        self.config({"suiteList": "suites.json"})
        code, out = self.run_script("listed")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_c.py", out)
        self.assertNotIn("FAIL: tests/test_a.py", out)
        self.assertNotIn("FAIL: tests/test_b.py", out)

    def test_unlisted_test_file_fails_with_a_line_list(self):
        self.git_repo(*self.SUITES)
        self.write("suites.txt", "# suites run by npm test\n\ntests/test_a.py\n./tests/test_b.py\n")
        self.config({"suiteList": "suites.txt"})
        code, out = self.run_script("listed")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_c.py", out)
        self.assertNotIn("FAIL: tests/test_b.py", out)

    def test_every_test_file_listed_passes(self):
        self.git_repo(*self.SUITES)
        self.write("suites.txt", "tests/test_a.py\ntests/test_b.py\ntests/test_c.py\n")
        self.config({"suiteList": "suites.txt"})
        code, out = self.run_script("listed")
        self.assertEqual(code, 0, out)
        self.assertIn("OK", out)

    def test_excluded_file_passes_without_being_listed(self):
        self.git_repo(*self.SUITES)
        self.write("suites.txt", "tests/test_a.py\ntests/test_b.py\n")
        self.config({"suiteList": "suites.txt", "suiteExclude": ["tests/test_c.py"]})
        code, out = self.run_script("listed")
        self.assertEqual(code, 0, out)

    def test_suite_exclude_wins_over_the_pattern(self):
        self.git_repo(*self.SUITES)
        self.write("suites.txt", "tests/test_a.py\n")
        self.config({"suiteList": "suites.txt", "suiteExclude": ["tests/test_[bc].py"]})
        code, out = self.run_script("listed")
        self.assertEqual(code, 0, out)

    def test_leading_double_star_matches_a_root_test_file(self):
        # The default filePattern '**/*.test.*' matches a.test.js at the root (the leading
        # '**/' also matches at the root), so it must be listed or excluded.
        self.git_repo(*self.SUITES, "a.test.js")
        self.write("suites.txt", "\n".join(self.SUITES) + "\n")
        self.config({"suiteList": "suites.txt"})
        code, out = self.run_script("listed")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: a.test.js", out)

    def test_leading_double_star_exclude_matches_a_root_test_file(self):
        self.git_repo(*self.SUITES, "a.test.js")
        self.write("suites.txt", "\n".join(self.SUITES) + "\n")
        self.config({"suiteList": "suites.txt", "suiteExclude": ["**/a.test.js"]})
        code, out = self.run_script("listed")
        self.assertEqual(code, 0, out)

    def test_glob_without_a_slash_matches_the_basename(self):
        self.git_repo("pkg/deep/x_test.py")
        self.write("suites.txt", "tests/test_a.py\n")
        self.config({"suiteList": "suites.txt", "filePattern": "x_test.py"})
        code, out = self.run_script("listed")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: pkg/deep/x_test.py", out)

    def test_untracked_test_file_is_not_reported(self):
        self.git_repo(*self.SUITES)
        self.write("suites.txt", "tests/test_a.py\ntests/test_b.py\ntests/test_c.py\n")
        self.write("tests/test_untracked.py", "")
        self.config({"suiteList": "suites.txt"})
        code, out = self.run_script("listed")
        self.assertEqual(code, 0, out)

    def test_unset_suite_list_skips(self):
        self.git_repo(*self.SUITES)
        self.config({"filePattern": "tests/**"})
        code, out = self.run_script("listed")
        self.assertEqual(code, 0, out)
        self.assertIn("SKIP: test.suiteList is not set", out)

    def test_no_config_file_skips(self):
        self.git_repo(*self.SUITES)
        code, out = self.run_script("listed")
        self.assertEqual(code, 0, out)
        self.assertIn("SKIP: test.suiteList is not set", out)

    def test_suite_list_pointing_at_a_missing_file_is_a_usage_error(self):
        self.git_repo(*self.SUITES)
        self.config({"suiteList": "nope.txt"})
        code, out = self.run_script("listed")
        self.assertEqual(code, 2, out)


class KnownTests(Base):
    def entry(self, **overrides):
        entry = {"test": "a", "reason": "flaky on CI", "owner": "ana", "expires": days_from_today(7)}
        entry.update(overrides)
        return entry

    def known_file(self, *entries):
        return self.write(".claude/sdd/known-failures.json", list(entries))

    def test_valid_entry_covers_the_failing_test(self):
        self.known_file(self.entry())
        code, out = self.run_script("known", "--failing", "a")
        self.assertEqual(code, 0, out)
        self.assertIn(f"KNOWN: a (owner ana, expires {days_from_today(7)})", out)

    def test_expired_yesterday_fails(self):
        yesterday = days_from_today(-1)
        self.known_file(self.entry(expires=yesterday))
        code, out = self.run_script("known", "--failing", "a")
        self.assertEqual(code, 1, out)
        self.assertIn(f"FAIL: known-failures entry 'a' expired {yesterday}", out)

    def test_expired_entry_fails_even_without_a_failing_test(self):
        self.known_file(self.entry(expires=days_from_today(-1)))
        code, out = self.run_script("known")
        self.assertEqual(code, 1, out)
        self.assertIn("expired", out)

    def test_expires_today_is_valid(self):
        self.known_file(self.entry(expires=days_from_today(0)))
        code, out = self.run_script("known", "--failing", "a")
        self.assertEqual(code, 0, out)
        self.assertIn("KNOWN: a", out)

    def test_bad_date_fails(self):
        for bad in ("12/31/2026", "2026-1-5", "tomorrow"):
            with self.subTest(expires=bad):
                self.known_file(self.entry(expires=bad))
                code, out = self.run_script("known")
                self.assertEqual(code, 1, out)
                self.assertIn("is not YYYY-MM-DD", out)

    def test_impossible_calendar_date_is_not_a_valid_date(self):
        self.write(".claude/sdd/known-failures.json", [{
            "test": "a", "reason": "flaky", "owner": "ana", "expires": "2027-02-30"}])
        code, out = self.run_script("known", "--failing", "a")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: known-failures entry 'a' expires '2027-02-30' is not a valid date", out)
        self.assertNotIn("YYYY-MM-DD", out)

    def test_missing_field_fails(self):
        for field in ("test", "reason", "owner", "expires"):
            with self.subTest(missing=field):
                entry = self.entry()
                del entry[field]
                self.known_file(entry)
                code, out = self.run_script("known")
                self.assertEqual(code, 1, out)
                self.assertIn(f"has no {field}", out)

    def test_failing_name_without_a_valid_entry_fails(self):
        self.known_file(self.entry())
        code, out = self.run_script("known", "--failing", "a", "b")
        self.assertEqual(code, 1, out)
        self.assertIn("KNOWN: a", out)
        self.assertIn("FAIL: b is failing and has no valid known-failures entry", out)
        self.assertNotIn("FAIL: a is failing", out)

    def test_failing_name_must_match_the_entry_exactly(self):
        self.known_file(self.entry(test="login"))
        code, out = self.run_script("known", "--failing", "login flow")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: login flow is failing", out)

    def test_failing_name_with_no_known_failures_file_fails(self):
        code, out = self.run_script("known", "--failing", "a")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: a is failing", out)

    def test_no_known_failures_file_and_no_failing_tests_is_ok(self):
        code, out = self.run_script("known")
        self.assertEqual(code, 0, out)
        self.assertIn("OK: no known failures", out)

    def test_known_failures_file_that_is_not_json_is_a_usage_error(self):
        self.write(".claude/sdd/known-failures.json", "[{")
        code, out = self.run_script("known")
        self.assertEqual(code, 2, out)


class ListedFormatTests(Base):
    SUITES = ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py"]

    def setUp(self):
        super().setUp()
        self.git_repo(*self.SUITES)

    def test_commented_out_test_path_is_still_unlisted(self):
        self.write("suites.txt", "tests/test_a.py\ntests/test_b.py\n# tests/test_c.py\n")
        self.config({"suiteList": "suites.txt"})
        code, out = self.run_script("listed")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_c.py is a test file", out)

    def test_hash_line_is_a_comment_even_when_it_names_a_tracked_file(self):
        # The list rule is "# lines are ignored", so the line "#test_odd_test.py" lists nothing and
        # the tracked file "#test_odd_test.py" is reported as unlisted.
        self.write("#odd_test.py", "")
        subprocess.run(["git", "add", "--", "#odd_test.py"], cwd=str(self.dir), check=True)
        self.write("suites.txt", "\n".join(self.SUITES) + "\n#odd_test.py\n")
        self.config({"suiteList": "suites.txt"})
        code, out = self.run_script("listed")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: #odd_test.py is a test file", out)

    def test_backslash_and_dot_slash_spellings_are_normalised_in_both_formats(self):
        for spelling in ("tests\\test_c.py", "./tests/test_c.py"):
            for fmt in ("json", "line"):
                with self.subTest(spelling=spelling, fmt=fmt):
                    listed = ["tests/test_a.py", "tests/test_b.py", spelling]
                    if fmt == "json":
                        self.write("suites.json", listed)
                        self.config({"suiteList": "suites.json"})
                    else:
                        self.write("suites.txt", "\n".join(listed) + "\n")
                        self.config({"suiteList": "suites.txt"})
                    code, out = self.run_script("listed")
                    self.assertEqual(code, 0, out)

    def test_exact_ok_line_when_every_file_is_listed(self):
        self.write("suites.txt", "\n".join(self.SUITES) + "\n")
        self.config({"suiteList": "suites.txt"})
        code, out = self.run_script("listed")
        self.assertEqual((code, out.strip()), (0, "OK: every test file is in test.suiteList"))

    def test_config_option_reads_the_given_file(self):
        self.write("suites.txt", "tests/test_a.py\n")
        self.write("cfg/custom.json", {"test": {"suiteList": "suites.txt"}})
        code, out = self.run_script("listed", "--config", "cfg/custom.json")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_b.py", out)
        self.assertNotIn("FAIL: tests/test_a.py", out)

    def test_config_option_ignores_the_default_config_file(self):
        # The default config points at a suite list that does not exist; reading it would exit 2.
        self.write(".claude/sdd/config.json", {"test": {"suiteList": "missing.txt"}})
        self.write("cfg/custom.json", {"test": {}})
        code, out = self.run_script("listed", "--config", "cfg/custom.json")
        self.assertEqual(code, 0, out)
        self.assertIn("SKIP: test.suiteList is not set", out)


class KnownFormatTests(Base):
    def entry(self, **overrides):
        entry = {"test": "a", "reason": "flaky on CI", "owner": "ana", "expires": days_from_today(7)}
        entry.update(overrides)
        return entry

    def test_exact_ok_line_when_failing_tests_are_known(self):
        self.write(".claude/sdd/known-failures.json", [self.entry()])
        code, out = self.run_script("known", "--failing", "a")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines()[-1], "OK: every failing test is known")

    def test_exact_ok_line_counts_valid_entries(self):
        self.write(".claude/sdd/known-failures.json", [self.entry()])
        code, out = self.run_script("known")
        self.assertEqual((code, out.strip()), (0, "OK: 1 valid known-failure entry"))
        self.write(".claude/sdd/known-failures.json", [self.entry(), self.entry(test="b")])
        code, out = self.run_script("known")
        self.assertEqual((code, out.strip()), (0, "OK: 2 valid known-failure entries"))

    def test_file_option_reads_the_given_path(self):
        self.write("custom/known.json", [self.entry()])
        code, out = self.run_script("known", "--failing", "a", "--file", "custom/known.json")
        self.assertEqual(code, 0, out)
        self.assertIn("KNOWN: a", out)

    def test_file_option_ignores_the_default_file(self):
        self.write(".claude/sdd/known-failures.json", [self.entry(expires=days_from_today(-1))])
        self.write("custom/known.json", [])
        code, out = self.run_script("known", "--file", "custom/known.json")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip(), "OK: no known failures")

    def test_non_object_entry_fails(self):
        self.write(".claude/sdd/known-failures.json", ["just a string", self.entry()])
        code, out = self.run_script("known")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: known-failures entry #1 is not an object", out)

    def test_known_failures_file_that_is_not_an_array_is_a_usage_error(self):
        self.write(".claude/sdd/known-failures.json", {"test": "a"})
        code, out = self.run_script("known")
        self.assertEqual(code, 2, out)

    def test_blank_field_fails(self):
        self.write(".claude/sdd/known-failures.json", [self.entry(owner="   ")])
        code, out = self.run_script("known")
        self.assertEqual(code, 1, out)
        self.assertIn("has no owner", out)


class ConfigTypeTests(Base):
    def setUp(self):
        super().setUp()
        self.git_repo("tests/test_a.py")

    def test_wrong_types_are_usage_errors(self):
        cases = {
            "suiteList is a list": {"test": {"suiteList": ["tests/test_a.py"]}},
            "suiteList is blank": {"test": {"suiteList": "   "}},
            "suiteList is a number": {"test": {"suiteList": 3}},
            "suiteExclude is a string": {"test": {"suiteExclude": "e2e/**"}},
            "suiteExclude has a non-string": {"test": {"suiteExclude": ["e2e/**", 4]}},
            "filePattern is a number": {"test": {"filePattern": 5}},
            "test is not an object": {"test": "tests/**"},
            "config is not an object": ["tests/**"],
        }
        for label, config in cases.items():
            with self.subTest(case=label):
                self.write(".claude/sdd/config.json", config)
                code, out = self.run_script("listed")
                self.assertEqual(code, 2, out)

    def test_invalid_config_json_is_a_usage_error(self):
        self.write(".claude/sdd/config.json", "{")
        code, out = self.run_script("listed")
        self.assertEqual(code, 2, out)


class SnapshotShapeTests(Base):
    def setUp(self):
        super().setUp()
        self.write("tests/test_new.py", "")

    def test_tests_without_both_counts_is_unknown(self):
        b = self.write("before.json", {"tests": {"passed": 10}})
        a = self.write("after.json", {"tests": {"passed": 12, "failed": 0}})
        code, out = self.run_script("ran", "--before", b, "--after", a, "--added", "tests/test_new.py")
        self.assertEqual(code, 0, out)
        self.assertIn("UNKNOWN: before snapshot has no parsed test counts", out)


class UtcExpiryTests(Base):
    # Pacific/Kiritimati (UTC+14) and Etc/GMT+12 (UTC-12) put the local date one day ahead of
    # and one day behind the UTC date for part of every day, so reading the local date fails.
    ZONES = ("Pacific/Kiritimati", "Etc/GMT+12")

    def test_expiry_is_judged_on_the_utc_date_in_any_timezone(self):
        today = utc_today()
        cases = {
            "expires on the UTC date is valid": (today.isoformat(), 0),
            "expired the UTC day before is expired": ((today - datetime.timedelta(days=1)).isoformat(), 1),
        }
        for tz in self.ZONES:
            for label, (expires, want) in cases.items():
                with self.subTest(tz=tz, case=label):
                    self.write(".claude/sdd/known-failures.json", [{
                        "test": "a", "reason": "flaky", "owner": "ana", "expires": expires}])
                    code, out = self.run_script("known", "--failing", "a", env={"TZ": tz})
                    self.assertEqual(code, want, out)


class ReadonlyBase(Base):
    def fresh_repo(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.git("init", "-q")
        # The fixtures name their test files tests/..., which the default filePattern no longer
        # matches for every file, so the repository declares its test files explicitly. The
        # config is excluded from git: readonly counts every file of the tests commit.
        self.write(".claude/sdd/config.json", {"test": {"filePattern": "tests/**"}})
        self.write(".git/info/exclude", ".claude/\n")

    def git(self, *args):
        r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                           cwd=str(self.dir), capture_output=True, text=True, encoding="utf-8")
        if r.returncode != 0:
            raise AssertionError(f"git {' '.join(args)} failed: {r.stderr}")
        return r.stdout

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD").strip()


class ReadonlyTests(ReadonlyBase):
    """`readonly --tests-commit C`: the Prosecutor's test files are not changed after C, and no
    skip marker is added to a test file after C."""

    # (line added to a test file, marker the gate must name)
    MARKERS = [
        ("it.skip('works', () => {});", "it.skip("),
        ("xit('works', () => {});", "xit("),
        ("xdescribe('suite', () => {});", "xdescribe("),
        ("xtest('works', () => {});", "xtest("),
        ("@pytest.mark.skip(reason='later')", "@pytest.mark.skip"),
        ("pytest.skip('not yet')", "pytest.skip("),
        ("@unittest.skip('later')", "@unittest.skip"),
        ('t.Skip("not yet")', "t.Skip("),
        ("@Disabled", "@Disabled"),
        ("@Ignore", "@Ignore"),
        ("#[ignore]", "#[ignore]"),
        ("@unittest.skipIf(True, 'later')", "@unittest.skip"),
        ("@pytest.mark.skipif(True, reason='later')", "@pytest.mark.skip"),
        ('self.skipTest("not yet")', ".skipTest("),
    ]

    def prosecutor_commit(self):
        """A Prosecutor commit adding tests/test_a.py, and the sha of that commit."""
        self.fresh_repo()
        self.write("tests/test_a.py", "def test_a():\n    assert 1\n")
        return self.commit("test: add failing tests")

    def test_modified_test_file_after_the_tests_commit_fails(self):
        c = self.prosecutor_commit()
        self.write("tests/test_a.py", "def test_a():\n    assert True\n")
        self.commit("fix: weaken test")
        code, out = self.run_script("readonly", "--tests-commit", c)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_a.py was modified after the tests commit", out)

    def test_deleted_test_file_after_the_tests_commit_fails(self):
        c = self.prosecutor_commit()
        (self.dir / "tests/test_a.py").unlink()
        self.commit("fix: drop test")
        code, out = self.run_script("readonly", "--tests-commit", c)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_a.py was deleted after the tests commit", out)

    def test_renamed_test_file_fails_on_its_old_path(self):
        c = self.prosecutor_commit()
        self.git("mv", "tests/test_a.py", "tests/test_renamed.py")
        self.commit("fix: rename test")
        code, out = self.run_script("readonly", "--tests-commit", c)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_a.py was renamed", out)

    def test_each_skip_marker_added_to_a_test_file_fails(self):
        for line, marker in self.MARKERS:
            with self.subTest(marker=marker):
                self.fresh_repo()
                self.write("tests/base.txt", "// base\n")
                c = self.commit("test: add base")
                self.write("tests/new_suite.txt", line + "\n")
                self.commit("fix: skip")
                code, out = self.run_script("readonly", "--tests-commit", c)
                self.assertEqual(code, 1, out)
                self.assertIn("FAIL: tests/new_suite.txt:1 adds a skip marker", out)
                self.assertIn(marker, out)

    def test_marker_on_a_later_line_of_an_existing_test_file_reports_its_line(self):
        cases = [
            ("a\nxit('a', () => {});\nb\nc\n", 2),
            ("a\nb\nc\nok();\nit.skip('w', () => {});\n", 5),
        ]
        for content, want in cases:
            with self.subTest(line=want):
                self.fresh_repo()
                self.write("tests/test_a.py", "a\nb\nc\n")
                c = self.commit("test: add")
                self.write("tests/test_a.py", content)
                self.commit("fix: add a skip")
                code, out = self.run_script("readonly", "--tests-commit", c)
                self.assertEqual(code, 1, out)
                self.assertIn(f"FAIL: tests/test_a.py:{want} adds a skip marker", out)

    def test_mixed_diff_counts_a_marker_only_in_the_test_file(self):
        self.fresh_repo()
        self.write("tests/test_a.py", "a\n")
        c = self.commit("test: add")
        self.write("src/app.py", "it.skip('not a test', () => {});\nmore();\n")
        self.write("tests/new_suite.txt", "ok();\nxit('x', () => {});\n")
        self.commit("fix: add")
        code, out = self.run_script("readonly", "--tests-commit", c)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/new_suite.txt:2 adds a skip marker", out)
        self.assertNotIn("src/app.py", out)
        self.assertEqual(out.count("FAIL:"), 1, out)

    def test_deleted_test_file_is_not_scanned_for_markers(self):
        self.fresh_repo()
        self.write("tests/test_a.py", "a\n")
        self.write("tests/old.txt", "it.skip('gone', () => {});\n")
        c = self.commit("test: add")
        (self.dir / "tests/old.txt").unlink()
        self.commit("chore: drop the old suite")
        code, out = self.run_script("readonly", "--tests-commit", c)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/old.txt was deleted after the tests commit", out)
        self.assertNotIn("FAIL: tests/old.txt:1 adds a skip marker", out)

    def test_added_line_that_looks_like_a_file_header_is_scanned(self):
        cases = [
            ("++ b/other.py\nit.skip('x', () => {});\n", 2),
            ("++ it.skip('x', () => {});\n", 1),
        ]
        for content, want in cases:
            with self.subTest(content=content):
                self.fresh_repo()
                self.write("tests/test_a.py", "a\n")
                c = self.commit("test: add")
                self.write("tests/new_suite.txt", content)
                self.commit("fix: add")
                code, out = self.run_script("readonly", "--tests-commit", c)
                self.assertEqual(code, 1, out)
                self.assertIn(f"FAIL: tests/new_suite.txt:{want} adds a skip marker", out)

    def test_quoted_and_spaced_test_file_names_are_scanned(self):
        for name in ("tests/t\u00e9st_new.txt", "tests/my suite.txt", 'tests/q"x.txt'):
            with self.subTest(name=name):
                self.fresh_repo()
                self.write("tests/test_a.py", "a\n")
                c = self.commit("test: add")
                self.write(name, "it.skip('x', () => {});\n")
                self.commit("fix: skip")
                code, out = self.run_script("readonly", "--tests-commit", c)
                self.assertEqual(code, 1, out)
                self.assertIn(f"FAIL: {name}:1 adds a skip marker", out)

    def test_modified_and_marked_in_one_commit_gives_both_fail_lines(self):
        c = self.prosecutor_commit()
        self.write("tests/test_a.py", "def test_a():\n    assert True\nit.skip('x', () => {});\n")
        self.commit("fix: weaken and skip")
        code, out = self.run_script("readonly", "--tests-commit", c)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_a.py was modified after the tests commit", out)
        self.assertIn("FAIL: tests/test_a.py:3 adds a skip marker (.skip(): ", out)
        self.assertEqual(out.count("FAIL:"), 2, out)

    def test_appended_test_after_the_tests_commit_passes(self):
        # The kill-mutant case: a later commit only adds lines to a Prosecutor file.
        c = self.prosecutor_commit()
        self.write("tests/test_a.py", "def test_a():\n    assert 1\n\ndef test_mutant():\n    assert 2\n")
        self.commit("test: kill mutant")
        code, out = self.run_script("readonly", "--tests-commit", c)
        self.assertEqual(code, 0, out)
        short = self.git("rev-parse", "--short", c).strip()
        self.assertEqual(out.strip(), f"OK: 1 test files unchanged since {short}")

    def test_skip_added_to_an_existing_test_is_the_only_failure(self):
        # QA 4: the file is only appended to, so the marker is the sole violation.
        c = self.prosecutor_commit()
        self.write("tests/test_a.py", "def test_a():\n    assert 1\n@unittest.skip('later')\ndef test_b():\n    pass\n")
        self.commit("fix: skip")
        code, out = self.run_script("readonly", "--tests-commit", c)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_a.py:3 adds a skip marker", out)
        self.assertEqual(out.count("FAIL:"), 1, out)

    def test_a_file_with_two_removed_lines_is_reported_once(self):
        self.fresh_repo()
        self.write("tests/test_a.py", "a\nb\nc\n")
        c = self.commit("test: add")
        self.write("tests/test_a.py", "x\ny\nc\n")
        self.commit("fix: edit two lines")
        code, out = self.run_script("readonly", "--tests-commit", c)
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("was modified after"), 1, out)

    def test_every_tests_commit_is_checked_and_ok_names_them_all(self):
        self.fresh_repo()
        self.write("tests/test_a.py", "a\n")
        c1 = self.commit("test: add a")
        self.write("tests/test_b.py", "b\n")
        c2 = self.commit("test: add b")
        code, out = self.run_script("readonly", "--tests-commit", c1, "--tests-commit", c2)
        self.assertEqual(code, 0, out)
        s1 = self.git("rev-parse", "--short", c1).strip()
        s2 = self.git("rev-parse", "--short", c2).strip()
        self.assertEqual(out.strip(), f"OK: 2 test files unchanged since {s1}, {s2}")

    def test_a_violation_against_one_tests_commit_fails_the_run(self):
        self.fresh_repo()
        self.write("tests/test_a.py", "a\n")
        c1 = self.commit("test: add a")
        self.write("tests/test_b.py", "b\n")
        c2 = self.commit("test: add b")
        self.write("tests/test_a.py", "changed\n")
        self.commit("fix: edit a")
        code, out = self.run_script("readonly", "--tests-commit", c1, "--tests-commit", c2)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_a.py was modified after the tests commit", out)
        self.assertEqual(out.count("FAIL:"), 1, out)

    def test_one_foreign_commit_among_several_is_a_usage_error(self):
        c = self.prosecutor_commit()
        code, out = self.run_script("readonly", "--tests-commit", c, "--tests-commit", "deadbeef")
        self.assertEqual(code, 2, out)

    def test_explicit_missing_config_is_a_usage_error(self):
        c = self.prosecutor_commit()
        code, out = self.run_script("readonly", "--tests-commit", c, "--config", "nope.json")
        self.assertEqual(code, 2, out)

    def test_skip_marker_lookalikes_are_not_flagged(self):
        lookalikes = ["sys.exit(1)", "process.exit(0)", "@IgnoreRest", "reexit(3)"]
        for line in lookalikes:
            with self.subTest(line=line):
                self.fresh_repo()
                self.write("tests/base.txt", "// base\n")
                c = self.commit("test: add base")
                self.write("tests/new_suite.txt", line + "\n")
                self.commit("fix: add check")
                code, out = self.run_script("readonly", "--tests-commit", c)
                self.assertEqual(code, 0, out)

    def test_skip_marker_in_a_non_test_file_is_not_flagged(self):
        c = self.prosecutor_commit()
        self.write("src/app.js", "it.skip(() => {});\n")
        self.commit("feat: app")
        code, out = self.run_script("readonly", "--tests-commit", c)
        self.assertEqual(code, 0, out)

    def test_markers_in_the_tests_commit_itself_are_not_flagged(self):
        self.fresh_repo()
        self.write("tests/test_a.py", "@pytest.mark.skip\ndef test_a():\n    pass\n")
        c = self.commit("test: add skipped test")
        self.write("tests/test_b.py", "def test_b():\n    assert 1\n")
        self.commit("feat: unrelated")
        code, out = self.run_script("readonly", "--tests-commit", c)
        self.assertEqual(code, 0, out)

    def test_untouched_tests_pass_with_the_ok_line(self):
        c = self.prosecutor_commit()
        self.write("src/app.py", "VALUE = 1\n")
        self.commit("feat: app")
        code, out = self.run_script("readonly", "--tests-commit", c)
        self.assertEqual(code, 0, out)
        self.assertIn(f"OK: 1 test files unchanged since {c[:7]}", out)

    def test_foreign_commit_is_a_usage_error(self):
        self.fresh_repo()
        self.write("README.md", "base\n")
        self.commit("chore: base")
        self.git("checkout", "-q", "-b", "side")
        self.write("tests/test_side.py", "def test_side():\n    pass\n")
        side = self.commit("test: on another branch")
        self.git("checkout", "-q", "-")
        self.write("src/app.py", "VALUE = 1\n")
        self.commit("feat: main")
        code, out = self.run_script("readonly", "--tests-commit", side)
        self.assertEqual(code, 2, out)
        self.assertIn("is not an ancestor of HEAD", out)

    def test_unknown_commit_is_a_usage_error(self):
        self.fresh_repo()
        self.write("README.md", "base\n")
        self.commit("chore: base")
        code, out = self.run_script("readonly", "--tests-commit", "0123456789abcdef0123456789abcdef01234567")
        self.assertEqual(code, 2, out)
        self.assertIn("gate-tests:", out)


class StandardProfileReadonlyTests(ReadonlyBase):
    """The default profile: one executor commits failing tests, then the code. `--all-tests`
    protects every test file that exists at the tests commit, not only the files of that commit."""

    def red_then(self, change, message="feat: total"):
        """An old test, a red commit with a new test, then `change` in the code commit."""
        self.fresh_repo()
        self.write("tests/test_old.py", "def test_old():\n    assert total([1]) == 1\n")
        self.start = self.commit("chore: base")
        self.write("tests/test_new.py", "def test_new():\n    assert total([1, 2]) == 3\n")
        red = self.commit("test: add failing tests for total")
        self.write("src/total.py", "def total(items):\n    return sum(items)\n")
        change()
        self.commit(message)
        return red

    def readonly(self, *commits, all_tests=True):
        args = [a for c in commits for a in ("--tests-commit", c)]
        return self.run_script("readonly", *args, *(["--all-tests"] if all_tests else []))

    def test_weakening_the_tasks_own_red_test_in_the_code_commit_fails(self):
        red = self.red_then(lambda: self.write(
            "tests/test_new.py", "def test_new():\n    assert total([1, 2]) is not None\n"))
        code, out = self.readonly(red)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_new.py was modified after the tests commit", out)

    def test_weakening_deleting_or_skipping_an_older_test_fails_only_with_all_tests(self):
        old = "def test_old():\n    assert total([1]) == 1\n"
        cases = {
            "modified": lambda: self.write("tests/test_old.py", old.replace("== 1", "is not None")),
            "deleted": lambda: (self.dir / "tests/test_old.py").unlink(),
        }
        for word, change in cases.items():
            with self.subTest(word):
                red = self.red_then(change)
                code, out = self.readonly(red)
                self.assertEqual(code, 1, out)
                self.assertIn(f"FAIL: tests/test_old.py was {word} after the tests commit", out)
                self.assertEqual(self.readonly(red, all_tests=False)[0], 0)
        red = self.red_then(lambda: self.write("tests/test_old.py", "@unittest.skip('x')\n" + old))
        code, out = self.readonly(red)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_old.py:1 adds a skip marker", out)

    def test_added_tests_pass(self):
        def add():
            self.write("tests/test_new.py", "def test_new():\n    assert total([1, 2]) == 3\n\n"
                                            "def test_empty():\n    assert total([]) == 0\n")
            self.write("tests/test_third.py", "def test_third():\n    assert total([3]) == 3\n")
        code, out = self.readonly(self.red_then(add))
        self.assertEqual(code, 0, out)
        self.assertNotIn("NOTE", out)

    def test_start_commit_protects_old_tests_when_the_task_has_no_tests_commit(self):
        self.red_then(lambda: (self.dir / "tests/test_old.py").unlink())
        code, out = self.readonly(self.start)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: tests/test_old.py was deleted", out)
        self.assertNotIn("test_new.py", out)

    def second_task(self, new_text):
        """A second task whose own red commit rewrites tests/test_new.py, then its code."""
        red1 = self.red_then(lambda: None)
        self.write("tests/test_new.py", new_text)
        red2 = self.commit("test: add failing tests for discount")
        self.write("src/discount.py", "RATE = 1\n")
        self.commit("feat: discount")
        return red1, red2

    def test_a_later_tests_commit_may_edit_a_file_and_is_noted(self):
        red1, red2 = self.second_task("from x import y\ndef test_new():\n    assert total([1, 2]) == 4\n")
        code, out = self.readonly(self.start, red1, red2)
        self.assertEqual(code, 0, out)
        short = self.git("rev-parse", "--short", red2).strip()
        self.assertIn(f"NOTE: the tests commit {short} itself removed or changed lines in tests/test_new.py", out)
        self.assertEqual(self.readonly(red1)[0], 1)  # not listed as a tests commit: a violation

    def test_order_of_the_commits_does_not_matter_and_later_weakening_still_fails(self):
        red1, red2 = self.second_task("def test_new():\n    assert total([1, 2]) == 4\n")
        self.assertEqual(self.readonly(red2, red1)[0], 0)
        self.write("tests/test_new.py", "def test_new():\n    pass\n")
        self.commit("fix: weaken")
        code, out = self.readonly(red2, red1)
        self.assertEqual(code, 1, out)
        short = self.git("rev-parse", "--short", red2).strip()
        self.assertIn(f"FAIL: tests/test_new.py was modified after the tests commit {short}", out)
        self.assertEqual(out.count("FAIL:"), 1, out)

    def test_a_skip_marker_inside_the_tests_commit_is_noted(self):
        red1, red2 = self.second_task("@pytest.mark.skip\ndef test_new():\n    assert total([1, 2]) == 3\n")
        code, out = self.readonly(red1, red2)
        self.assertEqual(code, 0, out)
        self.assertIn("itself adds a skip marker (@pytest.mark.skip) at tests/test_new.py:1", out)

    def test_naming_one_commit_twice_changes_nothing(self):
        red = self.red_then(lambda: self.write("tests/test_new.py", "pass\n"))
        code, out = self.readonly(red, red[:12])
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("FAIL:"), 1, out)



class MergedFromMainTests(ReadonlyBase):
    """Changes that arrived with a merge of the main branch are not this branch's edits."""

    OLD = "def test_old():\n    assert total([1]) == 1\n"
    MAIN = "def test_old():\n    assert total([1]) == 2\n"

    def setUp(self):
        super().setUp()
        self.fresh_repo()
        self.git("checkout", "-q", "-b", "main")
        self.write("tests/test_old.py", self.OLD)
        self.write("tests/test_gone.py", self.OLD)
        self.start = self.commit("start")
        self.git("checkout", "-q", "-b", "feature")
        self.write("tests/test_new.py", "def test_new():\n    assert 1\n")
        self.red = self.commit("test: red")
        self.write("app.py", "x = 1\n")
        self.commit("feat: code")

    def main_changes(self):
        self.git("checkout", "-q", "main")
        self.write("tests/test_old.py", self.MAIN)
        self.write("tests/test_other.py", "@pytest.mark.skip\ndef test_x():\n    pass\n")
        (self.dir / "tests/test_gone.py").unlink()
        self.commit("fix: main moves on")
        self.git("checkout", "-q", "feature")

    def merge(self):
        self.git("merge", "-q", "--no-edit", "main")

    def readonly(self):
        return self.run_script("readonly", "--tests-commit", self.red, "--all-tests")

    def test_changed_deleted_and_skipped_on_main_passes(self):
        self.main_changes()
        self.merge()
        for commit in (self.red, self.start):  # the start commit is on main itself
            self.red = commit
            code, out = self.readonly()
            self.assertEqual(code, 0, out)

    def test_the_branch_named_in_the_config_is_used(self):
        self.main_changes()
        self.git("branch", "-m", "main", "trunk")
        self.git("merge", "-q", "--no-edit", "trunk")
        self.assertEqual(self.readonly()[0], 1)
        self.write(".claude/sdd/config.json",
                   {"test": {"filePattern": "tests/**"}, "branching": {"mainBranch": "trunk"}})
        self.assertEqual(self.readonly()[0], 0)

    def test_a_remote_main_counts_when_the_local_one_is_behind(self):
        self.main_changes()
        self.merge()
        self.git("update-ref", "refs/remotes/origin/main", "main")
        self.git("branch", "-f", "main", self.start)
        self.assertEqual(self.readonly()[0], 0)

    def test_the_branchs_own_weakening_still_fails_beside_a_merge(self):
        self.main_changes()
        self.write("tests/test_new.py", "def test_new():\n    pass\n")
        self.commit("feat: weaken")
        self.merge()
        code, out = self.readonly()
        self.assertEqual(code, 1, out)
        self.assertIn("tests/test_new.py was modified", out)
        self.assertNotIn("test_old", out)

    def test_an_append_here_and_a_change_on_main_in_one_file_passes(self):
        long = "import x\n" + self.OLD + "\n" * 8
        self.git("checkout", "-q", "main")
        self.write("tests/test_old.py", long)
        self.commit("longer")
        self.git("checkout", "-q", "feature")
        self.merge()
        self.red = self.git("rev-parse", "HEAD").strip()
        self.git("checkout", "-q", "main")
        self.write("tests/test_old.py", long.replace("== 1", "== 2"))
        self.commit("main edits")
        self.git("checkout", "-q", "feature")
        self.write("tests/test_old.py", long + "def test_more():\n    assert 3\n")
        self.commit("test: append")
        self.merge()
        code, out = self.readonly()
        self.assertEqual(code, 0, out)

    def test_a_weakening_hidden_in_the_merge_commit_fails(self):
        self.main_changes()
        self.git("merge", "-q", "--no-commit", "--no-ff", "main")
        self.write("tests/test_new.py", "def test_new():\n    pass\n")
        self.write("tests/test_old.py", "def test_old():\n    pass\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "merge main")
        code, out = self.readonly()
        self.assertEqual(code, 1, out)
        self.assertIn("tests/test_new.py was modified", out)
        self.assertIn("tests/test_old.py was modified", out)

    def test_a_deletion_hidden_in_the_merge_commit_fails(self):
        self.main_changes()
        self.git("merge", "-q", "--no-commit", "--no-ff", "main")
        (self.dir / "tests/test_new.py").unlink()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "merge main")
        code, out = self.readonly()
        self.assertEqual(code, 1, out)
        self.assertIn("tests/test_new.py was deleted", out)

    def test_a_merge_of_another_branch_is_still_checked(self):
        self.git("checkout", "-q", "-b", "helper")
        self.write("tests/test_new.py", "def test_new():\n    pass\n")
        self.commit("weaken elsewhere")
        self.git("checkout", "-q", "feature")
        self.git("merge", "-q", "--no-ff", "--no-edit", "helper")
        self.assertEqual(self.readonly()[0], 1)

    def test_working_on_main_itself_is_still_checked(self):
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "feature")
        self.write("tests/test_new.py", "def test_new():\n    pass\n")
        self.commit("weaken on main")
        self.assertEqual(self.readonly()[0], 1)


class ExplicitConfigTests(Base):
    def setUp(self):
        super().setUp()
        self.git_repo("tests/test_a.py")

    def test_explicit_missing_config_is_a_usage_error_for_listed(self):
        code, out = self.run_script("listed", "--config", "nope.json")
        self.assertEqual(code, 2, out)

    def test_absent_default_config_is_not_an_error(self):
        code, out = self.run_script("listed")
        self.assertEqual(code, 0, out)
        self.assertIn("SKIP: test.suiteList is not set", out)


class DefaultPatternTests(Base):
    SUITES = ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py"]

    def listed_with(self, tracked, pattern=None):
        self.git_repo(*self.SUITES, *tracked)
        self.write("suites.txt", "\n".join(self.SUITES) + "\n")
        section = {"suiteList": "suites.txt"}
        if pattern is not None:
            section["filePattern"] = pattern
        self.config(section)
        return self.run_script("listed")

    def test_helper_under_tests_is_not_a_test_file_by_default(self):
        code, out = self.listed_with(["tests/helper.py"])
        self.assertEqual(code, 0, out)

    def test_spec_files_are_test_files_by_default(self):
        code, out = self.listed_with(["src/app.spec.ts"])
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: src/app.spec.ts is a test file", out)

    def test_pycache_test_file_is_never_a_test_file_under_the_default_pattern(self):
        code, out = self.listed_with(["tests/__pycache__/test_x.py"])
        self.assertEqual(code, 0, out)

    def test_pycache_is_skipped_even_when_a_configured_pattern_matches_it(self):
        code, out = self.listed_with(["pkg/__pycache__/helper.py", "pkg/helper.py"], pattern="**/*.py")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL: pkg/helper.py is a test file", out)
        self.assertNotIn("__pycache__", out)


if __name__ == "__main__":
    unittest.main()
