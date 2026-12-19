"""Tests for `sdd-bench retro collect`: paging, the merged filter, red CI, --no-ci, gh failures and the
arguments. There is no GitHub here, so a fake `gh` is put first on PATH. It answers `gh api <path>` from
a JSON map of path to response (a value of {"exit": n, "stderr": text} fails the call), and logs every
path it is asked for. A path with no canned response fails the call, so an unexpected request shows up."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
ENTRY = BENCH_SCRIPTS / "sdd-bench"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import prsfmt  # noqa: E402

NOW = "2026-03-02T00:00:00Z"
SINCE = "2025-12-02T00:00:00Z"  # NOW minus the default 90 days
RECENT = "2026-02-20T09:00:00Z"

FAKE_GH = '''#!@PYTHON@
"""Fake gh for the retro collect tests: serves canned responses for `gh api <path>` and logs each path."""
import json
import os
import sys

conf = json.load(open(os.environ["FAKE_GH_CONF"], encoding="utf-8"))
args = sys.argv[1:]
if len(args) != 2 or args[0] != "api":
    with open(conf["log"], "a", encoding="utf-8") as handle:
        handle.write("!" + " ".join(args) + "\\n")
    sys.stderr.write("fake gh: only gh api <path> is canned\\n")
    sys.exit(1)
path = args[1]
with open(conf["log"], "a", encoding="utf-8") as handle:
    handle.write(path + "\\n")
if path not in conf["responses"]:
    sys.stderr.write("fake gh: no canned response for " + path + "\\n")
    sys.exit(1)
spec = conf["responses"][path]
if isinstance(spec, dict) and set(spec) == {"exit", "stderr"}:
    sys.stderr.write(spec["stderr"])
    sys.exit(spec["exit"])
sys.stdout.write(json.dumps(spec))
'''


def list_path(page):
    return ("repos/o/r/pulls?state=closed&sort=updated&direction=desc"
            f"&per_page=100&page={page}")


def pull_path(number):
    return f"repos/o/r/pulls/{number}"


def commits_path(number, page):
    return f"repos/o/r/pulls/{number}/commits?per_page=100&page={page}"


def runs_path(sha, page):
    return f"repos/o/r/commits/{sha}/check-runs?per_page=100&page={page}"


def list_entry(number, merged_at=None, updated_at=RECENT):
    return {"number": number, "merged_at": merged_at, "updated_at": updated_at}


def pull(number, commits=2):
    """The pulls/<n> response; body is null on GitHub and merged_at has an offset."""
    return {"number": number, "title": f"feat: change {number}", "body": None,
            "created_at": "2026-02-19T10:00:00Z", "merged_at": "2026-02-20T11:00:00+02:00",
            "commits": commits, "additions": 10, "deletions": 3}


def runs(*conclusions):
    return {"total_count": len(conclusions),
            "check_runs": [{"conclusion": conclusion} for conclusion in conclusions]}


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bench-retro-collect-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(FAKE_GH.replace("@PYTHON@", sys.executable), encoding="utf-8")
        gh.chmod(0o755)
        self.conf = self.tmp / "conf.json"
        self.log = self.tmp / "calls.log"
        self.out = self.tmp / "prs.json"
        self.responses = {}
        self.env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                        FAKE_GH_CONF=str(self.conf), SDD_BENCH_NOW=NOW)

    def collect(self, *argv, env=None):
        self.conf.write_text(json.dumps({"log": str(self.log), "responses": self.responses}),
                             encoding="utf-8")
        return subprocess.run([sys.executable, str(ENTRY), "retro", "collect", *argv],
                              env=env or self.env, capture_output=True, text=True)

    def calls(self):
        if not self.log.exists():
            return []
        return self.log.read_text(encoding="utf-8").splitlines()

    def args_for(self, *extra, out=None):
        return ["--repo", "o/r", "--out", str(out or self.out), *extra]

    def assertRun(self, proc, code):
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)

    def test_writes_merged_pull_requests_in_the_window(self):
        self.responses[list_path(1)] = [
            list_entry(7, merged_at="2026-02-20T11:00:00+02:00"),
            list_entry(8, merged_at=None),
            list_entry(9, merged_at="2025-11-01T00:00:00Z", updated_at="2026-02-01T00:00:00Z"),
        ]
        self.responses[pull_path(7)] = pull(7)
        self.responses[commits_path(7, 1)] = [{"sha": "aaa"}, {"sha": "bbb"}]
        self.responses[runs_path("aaa", 1)] = runs("success")
        self.responses[runs_path("bbb", 1)] = runs("success")
        out = self.tmp / "new" / "deep" / "prs.json"

        proc = self.collect(*self.args_for(out=out))

        self.assertRun(proc, 0)
        self.assertEqual(proc.stdout, "Collected 1 merged pull requests from o/r\n")
        obj = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(obj, {
            "schema": "sdd-bench/prs@1",
            "repo": "o/r",
            "since": SINCE,
            "collected_at": NOW,
            "prs": [{
                "number": 7, "title": "feat: change 7", "body": "",
                "created_at": "2026-02-19T10:00:00Z", "merged_at": "2026-02-20T09:00:00Z",
                "commits": 2, "additions": 10, "deletions": 3, "ci_failed_commits": 0,
            }],
        })
        prsfmt.load(str(out))
        self.assertNotIn(pull_path(8), self.calls())
        self.assertNotIn(pull_path(9), self.calls())

    def test_merged_exactly_at_the_window_start_is_kept(self):
        self.responses[list_path(1)] = [
            list_entry(10, merged_at=SINCE, updated_at=RECENT)]
        self.responses[pull_path(10)] = {
            "number": 10, "title": "fix: edge", "body": "", "created_at": "2025-12-01T00:00:00Z",
            "merged_at": SINCE, "commits": 0, "additions": 1, "deletions": 1}

        proc = self.collect(*self.args_for("--no-ci"))

        self.assertRun(proc, 0)
        self.assertEqual(proc.stdout, "Collected 1 merged pull requests from o/r\n")

    def test_pages_past_100(self):
        page_one = [list_entry(n) for n in range(1, 101)]
        page_one[0] = list_entry(1, merged_at=RECENT)
        self.responses[list_path(1)] = page_one
        self.responses[list_path(2)] = [list_entry(101, merged_at=RECENT),
                                        list_entry(102), list_entry(103)]
        self.responses[pull_path(1)] = pull(1, commits=101)
        self.responses[commits_path(1, 1)] = [{"sha": f"c{n:03d}"} for n in range(100)]
        self.responses[commits_path(1, 2)] = [{"sha": "c100"}]
        for n in range(101):
            self.responses[runs_path(f"c{n:03d}", 1)] = runs("success")
        self.responses[pull_path(101)] = pull(101, commits=1)
        self.responses[commits_path(101, 1)] = [{"sha": "s101"}]
        self.responses[runs_path("s101", 1)] = runs("success")

        proc = self.collect(*self.args_for())

        self.assertRun(proc, 0)
        self.assertEqual(proc.stdout, "Collected 2 merged pull requests from o/r\n")
        calls = self.calls()
        self.assertIn(list_path(2), calls)
        self.assertIn(commits_path(1, 2), calls)
        obj = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual([pr["number"] for pr in obj["prs"]], [1, 101])
        self.assertEqual(obj["prs"][0]["commits"], 101)

    def test_a_full_page_with_one_recent_entry_is_not_the_last(self):
        # The stop rule is "every entry on a full page is older than the window", not "any is".
        old = "2025-06-01T00:00:00Z"
        page_one = [list_entry(n, merged_at=None, updated_at=(RECENT if n % 2 else old))
                    for n in range(1, 101)]
        self.responses[list_path(1)] = page_one
        self.responses[list_path(2)] = [list_entry(101, merged_at=RECENT)]
        self.responses[pull_path(101)] = pull(101, commits=1)

        proc = self.collect(*self.args_for("--no-ci"))

        self.assertRun(proc, 0)
        self.assertIn(list_path(2), self.calls())
        self.assertEqual(proc.stdout, "Collected 1 merged pull requests from o/r\n")

    def test_a_pull_request_on_two_pages_is_kept_once(self):
        # A pull request updated while paging can appear on page 1 and again on page 2.
        page_one = [list_entry(7, merged_at=RECENT)] + [list_entry(n, merged_at=None)
                                                        for n in range(8, 107)]
        self.responses[list_path(1)] = page_one
        self.responses[list_path(2)] = [list_entry(7, merged_at=RECENT),
                                        list_entry(107, merged_at=RECENT)]
        self.responses[pull_path(7)] = pull(7, commits=1)
        self.responses[pull_path(107)] = pull(107, commits=1)

        proc = self.collect(*self.args_for("--no-ci"))

        self.assertRun(proc, 0)
        self.assertEqual(proc.stdout, "Collected 2 merged pull requests from o/r\n")
        self.assertEqual(self.calls().count(pull_path(7)), 1)
        obj = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual([pr["number"] for pr in obj["prs"]], [7, 107])

    def test_check_runs_are_paged_until_a_short_page(self):
        self.responses[list_path(1)] = [list_entry(7, merged_at=RECENT)]
        self.responses[pull_path(7)] = pull(7, commits=1)
        self.responses[commits_path(7, 1)] = [{"sha": "deep"}]
        self.responses[runs_path("deep", 1)] = runs(*["success"] * 100)
        self.responses[runs_path("deep", 2)] = runs("failure")

        proc = self.collect(*self.args_for())

        self.assertRun(proc, 0)
        self.assertIn(runs_path("deep", 2), self.calls())
        obj = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(obj["prs"][0]["ci_failed_commits"], 1)

    def test_stops_at_an_old_page(self):
        old = "2025-06-01T00:00:00Z"
        self.responses[list_path(1)] = [list_entry(n, merged_at=old, updated_at=old)
                                        for n in range(1, 101)]
        self.responses[list_path(2)] = [list_entry(200, merged_at=RECENT)]

        proc = self.collect(*self.args_for())

        self.assertRun(proc, 0)
        self.assertEqual(proc.stdout, "Collected 0 merged pull requests from o/r\n")
        self.assertNotIn(list_path(2), self.calls())
        obj = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(obj["prs"], [])

    def test_red_commits_are_counted(self):
        self.responses[list_path(1)] = [list_entry(7, merged_at=RECENT)]
        self.responses[pull_path(7)] = pull(7, commits=3)
        self.responses[commits_path(7, 1)] = [{"sha": "a"}, {"sha": "b"}, {"sha": "c"}]
        self.responses[runs_path("a", 1)] = runs("success", None)
        self.responses[runs_path("b", 1)] = runs("failure", "success")
        self.responses[runs_path("c", 1)] = runs("timed_out")

        proc = self.collect(*self.args_for())

        self.assertRun(proc, 0)
        obj = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(obj["prs"][0]["ci_failed_commits"], 2)

    def test_no_ci_skips_commits_and_check_runs(self):
        self.responses[list_path(1)] = [list_entry(7, merged_at=RECENT)]
        self.responses[pull_path(7)] = pull(7)

        proc = self.collect(*self.args_for("--no-ci"))

        self.assertRun(proc, 0)
        self.assertFalse([c for c in self.calls() if "/commits" in c or "check-runs" in c])
        obj = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertIsNone(obj["prs"][0]["ci_failed_commits"])

    def test_gh_failure_leaves_the_old_file(self):
        self.out.write_bytes(b'{"old": true}\n')
        self.responses[list_path(1)] = [list_entry(7, merged_at=RECENT)]
        self.responses[pull_path(7)] = {
            "exit": 1, "stderr": "\n  \nHTTP 404: Not Found\nsecond line\n"}

        proc = self.collect(*self.args_for())

        self.assertRun(proc, 2)
        self.assertEqual(proc.stdout,
                         f"error: gh api {pull_path(7)}: HTTP 404: Not Found\n")
        self.assertEqual(self.out.read_bytes(), b'{"old": true}\n')
        self.assertEqual(sorted(os.listdir(self.tmp)), ["bin", "calls.log", "conf.json", "prs.json"])

    def test_gh_failure_with_blank_stderr_reports_the_exit_code(self):
        self.responses[list_path(1)] = {"exit": 3, "stderr": ""}

        proc = self.collect(*self.args_for())

        self.assertRun(proc, 2)
        self.assertEqual(proc.stdout, f"error: gh api {list_path(1)}: exit 3\n")
        self.assertFalse(self.out.exists())

    def test_missing_gh_is_an_error(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        env = dict(self.env, PATH=str(empty))

        proc = self.collect(*self.args_for(), env=env)

        self.assertRun(proc, 2)
        self.assertEqual(proc.stdout, "error: gh not found\n")
        self.assertFalse(self.out.exists())

    def test_bad_arguments_exit_2_before_any_request(self):
        bad = [
            ["--since", "0"],
            ["--since", "x"],
            ["--since", "-3"],
            ["--since", "1.5"],
            ["--repo", "nope"],
            ["--repo", "o/r/x"],
            ["--repo", "o/r\n"],
        ]
        for extra in bad:
            with self.subTest(args=extra):
                argv = ["--out", str(self.out)] + extra
                if extra[0] != "--repo":
                    argv = ["--repo", "o/r"] + argv
                proc = self.collect(*argv)
                self.assertRun(proc, 2)
                self.assertEqual(self.calls(), [])
                self.assertFalse(self.out.exists())

    def test_invalid_sdd_bench_now_is_an_error_before_any_request(self):
        self.responses[list_path(1)] = [list_entry(7, merged_at=RECENT)]
        env = dict(self.env, SDD_BENCH_NOW="2026-03-10")

        proc = self.collect(*self.args_for(), env=env)

        self.assertRun(proc, 2)
        self.assertTrue(proc.stdout.startswith("error: SDD_BENCH_NOW: "), proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.out.exists())

    def test_out_is_required(self):
        proc = self.collect("--repo", "o/r")

        self.assertRun(proc, 2)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
