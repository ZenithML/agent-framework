"""Tests for gate-tests.py: `ran` (the test count rises when test files are added), `listed`
(every tracked test file is in test.suiteList or matched by test.suiteExclude) and `known`
(failing tests have valid, unexpired known-failure entries). Each test runs the script as a
subprocess in a temp git repository or directory."""
import datetime
import json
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

    def run_script(self, *args):
        r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=str(self.dir),
                           capture_output=True, text=True, encoding="utf-8")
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
        for bad in ("2026-02-30", "12/31/2026", "2026-1-5", "tomorrow"):
            with self.subTest(expires=bad):
                self.known_file(self.entry(expires=bad))
                code, out = self.run_script("known")
                self.assertEqual(code, 1, out)
                self.assertIn("is not YYYY-MM-DD", out)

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


if __name__ == "__main__":
    unittest.main()
