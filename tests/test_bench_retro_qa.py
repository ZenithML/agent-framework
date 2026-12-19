"""Regression tests for bugs an exploratory QA session found in `sdd-bench retro collect` and `report`.
Each test runs the CLI (or the one function that was wrong) with SDD_BENCH_NOW fixed."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
ENTRY = BENCH_SCRIPTS / "sdd-bench"
sys.path.insert(0, str(BENCH_SCRIPTS))
sys.path.insert(0, str(ROOT / "tests"))

import test_bench_retro_collect as collect_tests  # noqa: E402
import test_bench_retro_report as report_helpers  # noqa: E402
import test_bench_retro_followups as followup_helpers  # noqa: E402
from bench import followups, prsfmt  # noqa: E402

NOW = "2026-03-10T12:00:00Z"


class QaCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def run_cli(self, *argv, now=NOW):
        env = dict(os.environ, SDD_BENCH_NOW=now)
        return subprocess.run([sys.executable, str(ENTRY), "retro", *argv], env=env,
                              capture_output=True, text=True)

    def collect_with_gh(self, responses, *argv, now="2026-03-02T00:00:00Z"):
        """Run `retro collect` against the fake gh of the collect tests, answering `responses`."""
        c = collect_tests
        gh_dir = self.tmp / "bin"
        gh_dir.mkdir(exist_ok=True)
        gh = gh_dir / "gh"
        gh.write_text(c.FAKE_GH.replace("@PYTHON@", sys.executable), encoding="utf-8")
        gh.chmod(0o755)
        conf = self.tmp / "conf.json"
        conf.write_text(json.dumps({"log": str(self.tmp / "calls.log"), "responses": responses}),
                        encoding="utf-8")
        env = dict(os.environ, SDD_BENCH_NOW=now, FAKE_GH_CONF=str(conf),
                   PATH=f"{gh_dir}{os.pathsep}{os.environ.get('PATH', '')}")
        return subprocess.run([sys.executable, str(ENTRY), "retro", "collect", "--repo", "o/r",
                               "--out", str(self.tmp / "prs.json"), *argv],
                              env=env, capture_output=True, text=True)

    def report(self, prs, *extra):
        path = report_helpers.prs_file(self.tmp, prs)
        return self.run_cli("report", str(path), "--out", str(self.tmp / "r.md"), *extra)

    def assertCleanError(self, proc):
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertTrue(proc.stdout.startswith("error: "), proc.stdout)


class CollectWindowTests(QaCase):
    def test_huge_since_is_an_error_not_a_traceback(self):
        for days in ("1000000000", "99999999999999"):
            self.assertCleanError(self.collect_with_gh({}, "--since", days))

    def test_window_before_year_1_is_an_error_not_a_traceback(self):
        self.assertCleanError(self.collect_with_gh({}, now="0001-01-01T00:00:00Z"))

    def test_now_past_year_9999_in_utc_is_an_error_not_a_traceback(self):
        empty = {collect_tests.list_path(1): []}
        self.assertCleanError(self.collect_with_gh(empty, now="9999-12-31T23:59:59-23:59"))


class CollectConsistencyTests(QaCase):
    def test_more_listed_commits_than_the_pull_request_reports_still_loads(self):
        c = collect_tests
        responses = {
            c.list_path(1): [c.list_entry(7, merged_at="2026-02-20T11:00:00+02:00")],
            c.pull_path(7): c.pull(7, commits=1),  # a push landed after this call
            c.commits_path(7, 1): [{"sha": "aaa"}, {"sha": "bbb"}],
            c.runs_path("aaa", 1): c.runs("failure"),
            c.runs_path("bbb", 1): c.runs("failure"),
        }

        proc = self.collect_with_gh(responses)

        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        prsfmt.load(str(self.tmp / "prs.json"))  # collect must not write a file its own report rejects


class ReportQaTests(QaCase):
    def test_lone_surrogate_in_a_title_does_not_crash_the_report(self):
        proc = self.report([report_helpers.pr(1, title="bad \ud83d title")], "--json",
                           str(self.tmp / "r.json"))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("title", (self.tmp / "r.md").read_text(encoding="utf-8"))

    def test_absurdly_large_line_counts_do_not_crash_the_report(self):
        proc = self.report([report_helpers.pr(1, additions=10 ** 30)], "--json",
                           str(self.tmp / "r.json"))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads((self.tmp / "r.json").read_text(encoding="utf-8"))
        self.assertEqual(report["prs"][0]["lines_changed"], 10 ** 30 + 3)

    def test_out_path_with_dot_dot_through_a_new_folder_is_written(self):
        path = report_helpers.prs_file(self.tmp, [report_helpers.pr(1)])
        out = f"{self.tmp}/new/sub/../r.md"
        proc = self.run_cli("report", str(path), "--out", out)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue((self.tmp / "new" / "r.md").is_file())


class RevertSubjectTests(followup_helpers.TempCase):
    def test_a_unicode_line_separator_in_a_subject_does_not_split_it(self):
        repo = followup_helpers.make_repo(self.tmp / "clone")
        followup_helpers.commit(repo, "feat: a (#1)")
        followup_helpers.commit(repo, 'Revert "feat: a\u2028b (#1)"')
        self.assertEqual(followups.reverts(str(repo), "main", {1}), {1: 1})

