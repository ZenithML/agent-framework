"""Tests for `sdd-bench retro report` (requirements Story 5, with Stories 3 and 4): bench/retro.py and the
CLI. Every test runs the CLI through a subprocess with SDD_BENCH_NOW fixed and temporary folders."""
import base64
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
ENTRY = BENCH_SCRIPTS / "sdd-bench"
REAL_ESCAPES = ROOT / "plugins/sdd/scripts/escapes.py"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import clock  # noqa: E402

NOW = "2026-03-10T12:00:00Z"
OBSERVATIONAL = ("Observational: the groups did not get the same kind of work, so differences are not "
                 "caused by the workflow alone. Use the A/B runner for a fair comparison.")
CLONE_SENTENCE = ("Follow-up fixes and reverts count only pull requests whose squash commit subject "
                  "ends with (#N).")
NO_CLONE_SENTENCE = "Follow-up fixes and reverts need --clone."
NO_PRS = "No merged pull requests in the window."
GROUP_ORDER = ["sdd-strict", "sdd-standard", "sdd-fast", "sdd", "none", "ledger-unreadable"]


def pr(number, **overrides):
    """A valid prs@1 entry: created 10:00, merged 12:00 on 2026-03-01 (2 hours), 13 lines."""
    entry = {
        "number": number,
        "title": f"feat: change {number}",
        "body": "",
        "created_at": "2026-03-01T10:00:00Z",
        "merged_at": "2026-03-01T12:00:00Z",
        "commits": 3,
        "additions": 10,
        "deletions": 3,
        "ci_failed_commits": 1,
    }
    entry.update(overrides)
    return entry


def prs_file(folder, prs, repo="o/r", name="prs.json"):
    obj = {
        "schema": "sdd-bench/prs@1",
        "repo": repo,
        "since": "2026-01-01T00:00:00Z",
        "collected_at": "2026-03-02T00:00:00Z",
        "prs": prs,
    }
    path = folder / name
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


def ledger_body(obj):
    """A PR body carrying a sdd-ledger:v1 line whose payload is the JSON of `obj`."""
    payload = base64.b64encode(json.dumps(obj).encode("utf-8")).decode("ascii")
    return f"Some text.\n\n<!-- sdd-ledger:v1:{payload} -->\n"


def make_repo(path):
    """An empty git repository whose HEAD is main."""
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
    return path


def commit(repo, subject, text=None):
    """Commit with the given subject; `text` (when given) becomes src/a.py's content."""
    if text is not None:
        target = Path(repo) / "src" / "a.py"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.com",
         "commit", "-q", "--allow-empty", "-m", subject], check=True)


def stub_escapes(folder, stdout="", stderr="", code=0, name="stub_escapes.py", record=None):
    """A stand-in escapes.py: writes {argv, cwd} to `record` (when given), prints canned output and
    exits with `code`."""
    script = folder / name
    lines = ["import json, os, sys", "from pathlib import Path"]
    if record is not None:
        lines.append(f"Path({str(record)!r}).write_text(json.dumps("
                     f"{{'argv': sys.argv[1:], 'cwd': os.getcwd()}}), encoding='utf-8')")
    lines += [f"sys.stdout.write({stdout!r})", f"sys.stderr.write({stderr!r})", f"sys.exit({code})"]
    script.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return script


def split_row(line):
    """The cells of a Markdown table row; `\\|` inside a cell does not split it."""
    return [cell.strip() for cell in re.split(r"(?<!\\)\|", line)[1:-1]]


def table(md, heading):
    """The rows (header and separator included) of the table under `heading`."""
    lines = md.split("\n")
    index = lines.index(heading) + 1
    while not lines[index].startswith("|"):
        index += 1
    rows = []
    while index < len(lines) and lines[index].startswith("|"):
        rows.append(split_row(lines[index]))
        index += 1
    return rows


def inside(path, folder):
    try:
        Path(path).resolve().relative_to(Path(folder).resolve())
    except ValueError:
        return False
    return True


class ReportCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def run_report(self, *args, cwd=None, now=NOW):
        env = dict(os.environ)
        if now is None:
            env.pop("SDD_BENCH_NOW", None)
        else:
            env["SDD_BENCH_NOW"] = now
        return subprocess.run([sys.executable, str(ENTRY), "retro", "report", *args],
                              capture_output=True, text=True, cwd=cwd or self.dir, env=env)

    def read(self, path):
        return Path(path).read_text(encoding="utf-8")


class ReportWithoutCloneTests(ReportCase):
    def test_report_has_layout_and_unknown_columns(self):
        prs = prs_file(self.dir, [pr(1), pr(2, body=ledger_body({"v": 1, "e": [{"p": "standard"}]}))])
        out = self.dir / "out" / "retro.md"
        result = self.run_report(str(prs), "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, f"Wrote {out}\n")
        md = self.read(out)
        self.assertTrue(md.startswith("# Retro: o/r\n\nWindow: 2026-01-01T00:00:00Z to "
                                      "2026-03-02T00:00:00Z. Fix window: 14 days.\n"))
        self.assertIn(OBSERVATIONAL, md)
        self.assertIn(NO_CLONE_SENTENCE, md)
        self.assertLess(md.index(OBSERVATIONAL), md.index(NO_CLONE_SENTENCE))
        self.assertLess(md.index(NO_CLONE_SENTENCE), md.index("## By workflow"))
        self.assertLess(md.index("## By workflow"), md.index("## Pull requests"))
        groups = table(md, "## By workflow")
        self.assertEqual(groups[0], ["Workflow", "PRs", "Median hours to merge", "PRs with red CI",
                                     "Median red commits", "PRs with a follow-up fix", "Reverts",
                                     "Median lines changed"])
        self.assertEqual([row[0] for row in groups[2:]], ["sdd-standard", "none"])
        prs_rows = table(md, "## Pull requests")
        self.assertEqual(prs_rows[0], ["PR", "Workflow", "Hours to merge", "Red commits",
                                       "Follow-up fixes", "Reverts", "Lines changed", "Title"])
        self.assertEqual(prs_rows[2], ["#1", "none", "2.0", "1", "n/a", "n/a", "13", "feat: change 1"])
        self.assertEqual(prs_rows[3][:2], ["#2", "sdd-standard"])

    def test_title_pipes_and_newlines_are_escaped(self):
        prs = prs_file(self.dir, [pr(1, title="feat: a | b\nsecond line")])
        out = self.dir / "retro.md"
        self.assertEqual(self.run_report(str(prs), "--out", str(out)).returncode, 0)
        rows = table(self.read(out), "## Pull requests")
        self.assertEqual(rows[2][-1], r"feat: a \| b second line")

    def test_empty_window_gives_short_report_without_git_or_escapes(self):
        prs = prs_file(self.dir, [])
        not_a_repo = self.dir / "empty"
        not_a_repo.mkdir()
        out = self.dir / "retro.md"
        result = self.run_report(str(prs), "--clone", str(not_a_repo), "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        md = self.read(out)
        self.assertTrue(md.startswith("# Retro: o/r\n\nWindow: 2026-01-01T00:00:00Z to "))
        self.assertIn(OBSERVATIONAL, md)
        self.assertIn(NO_PRS, md)
        self.assertNotIn("## By workflow", md)
        self.assertNotIn("## Pull requests", md)


class ReportCloneTests(ReportCase):
    def make_clone(self):
        clone = make_repo(self.dir / "clone")
        commit(clone, "feat: a (#1)")
        commit(clone, "fix: b (#2)")
        commit(clone, 'Revert "feat: c (#3)" (#4)')
        return clone

    def test_counts_fixes_and_reverts_and_calls_escapes_as_documented(self):
        clone = self.make_clone()
        prs = prs_file(self.dir, [pr(n) for n in (1, 2, 3, 4)])
        record = self.dir / "call.json"
        stub = stub_escapes(self.dir, stdout=json.dumps({"escapes": [
            {"origins": [{"pr": 1}, {"pr": 1}, {"pr": 9}]}]}), record=record)
        out = self.dir / "out" / "retro.md"
        result = self.run_report(str(prs), "--clone", str(clone), "--escapes", str(stub),
                                 "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        md = self.read(out)
        self.assertIn(CLONE_SENTENCE, md)
        self.assertNotIn(NO_CLONE_SENTENCE, md)
        rows = {row[0]: row for row in table(md, "## Pull requests")[2:]}
        self.assertEqual(rows["#1"][4:6], ["1", "0"])
        self.assertEqual(rows["#3"][4:6], ["0", "1"])
        self.assertEqual(rows["#2"][4:6], ["0", "0"])

        call = json.loads(self.read(record))
        argv = call["argv"]
        self.assertEqual(argv[0], "--json")
        self.assertEqual(argv[argv.index("--since") + 1], "10")
        self.assertEqual(argv[argv.index("--max-age") + 1], "14")
        self.assertFalse(inside(argv[argv.index("--out") + 1], clone))
        self.assertEqual(Path(call["cwd"]).resolve(), clone.resolve())

    def test_fix_window_is_passed_to_escapes(self):
        clone = self.make_clone()
        prs = prs_file(self.dir, [pr(1)])
        record = self.dir / "call.json"
        stub = stub_escapes(self.dir, stdout='{"escapes": []}', record=record)
        result = self.run_report(str(prs), "--clone", str(clone), "--escapes", str(stub),
                                 "--fix-window", "7", "--out", str(self.dir / "r.md"))
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(self.read(record))["argv"]
        self.assertEqual(argv[argv.index("--max-age") + 1], "7")
        self.assertIn("Fix window: 7 days.", self.read(self.dir / "r.md"))

    def test_report_leaves_the_clone_clean(self):
        clone = make_repo(self.dir / "clone")
        commit(clone, "feat: a (#1)", text="x = 1\n")
        commit(clone, "fix: b (#2)", text="x = 2\n")
        prs = prs_file(self.dir, [pr(1), pr(2)])
        result = self.run_report(str(prs), "--clone", str(clone), "--out", str(self.dir / "r.md"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        status = subprocess.run(["git", "-C", str(clone), "status", "--porcelain"],
                                capture_output=True, text=True, check=True).stdout
        self.assertEqual(status, "")
        self.assertIn(CLONE_SENTENCE, self.read(self.dir / "r.md"))

    def test_missing_escapes_script_is_an_error(self):
        clone = self.make_clone()
        prs = prs_file(self.dir, [pr(1)])
        missing = self.dir / "missing.py"
        out = self.dir / "r.md"
        result = self.run_report(str(prs), "--clone", str(clone), "--escapes", str(missing),
                                 "--out", str(out))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, f"error: escapes.py not found at {missing}\n")
        self.assertFalse(out.exists())

    def test_failing_escapes_script_is_an_error(self):
        clone = self.make_clone()
        prs = prs_file(self.dir, [pr(1)])
        stub = stub_escapes(self.dir, stderr="\nboom line\nmore\n", code=3)
        out = self.dir / "r.md"
        result = self.run_report(str(prs), "--clone", str(clone), "--escapes", str(stub),
                                 "--out", str(out))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "error: escapes.py failed (exit 3): boom line\n")
        self.assertFalse(out.exists())

    def test_escapes_script_printing_non_json_is_an_error(self):
        clone = self.make_clone()
        prs = prs_file(self.dir, [pr(1)])
        stub = stub_escapes(self.dir, stdout="hello\n")
        out = self.dir / "r.md"
        result = self.run_report(str(prs), "--clone", str(clone), "--escapes", str(stub),
                                 "--out", str(out))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "error: escapes.py failed (exit 0): output is not its JSON "
                                        "report\n")
        self.assertFalse(out.exists())

    def test_relative_escapes_path_resolves_from_the_caller(self):
        clone = self.make_clone()
        caller = self.dir / "caller"
        caller.mkdir()
        stub_escapes(caller, stdout='{"escapes": []}', name="stub.py")
        prs = prs_file(self.dir, [pr(1)])
        out = self.dir / "r.md"
        result = self.run_report(str(prs), "--clone", str(clone), "--escapes", "stub.py",
                                 "--out", str(out), cwd=caller)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(out.exists())

    def test_clone_that_is_not_a_work_tree_is_an_error(self):
        empty = self.dir / "empty"
        empty.mkdir()
        prs = prs_file(self.dir, [pr(1)])
        out = self.dir / "r.md"
        result = self.run_report(str(prs), "--clone", str(empty), "--out", str(out))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, f"error: --clone {empty}: not a git work tree\n")
        self.assertFalse(out.exists())

    def test_clone_check_comes_before_the_escapes_check(self):
        empty = self.dir / "empty"
        empty.mkdir()
        prs = prs_file(self.dir, [pr(1)])
        out = self.dir / "r.md"
        result = self.run_report(str(prs), "--clone", str(empty),
                                 "--escapes", str(self.dir / "missing.py"), "--out", str(out))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, f"error: --clone {empty}: not a git work tree\n")
        self.assertFalse(out.exists())

    def test_share_cells_use_all_pull_requests_as_the_denominator(self):
        clone = make_repo(self.dir / "clone")
        commit(clone, "feat: a (#1)")
        commit(clone, "fix: b (#2)")
        commit(clone, 'Revert "feat: c (#3)" (#9)')
        prs = prs_file(self.dir, [pr(1, ci_failed_commits=None), pr(2, ci_failed_commits=1),
                                  pr(3, ci_failed_commits=0)])
        stub = stub_escapes(self.dir, stdout=json.dumps({"escapes": [{"origins": [{"pr": 2}]}]}))
        out = self.dir / "r.md"
        result = self.run_report(str(prs), "--clone", str(clone), "--escapes", str(stub),
                                 "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        group = table(self.read(out), "## By workflow")[2]
        self.assertEqual(group[0], "none")
        self.assertEqual(group[1], "3")
        self.assertEqual(group[3], "1 (50%)")
        self.assertEqual(group[5], "1 (33%)")
        self.assertEqual(group[6], "1")


class ReportArgumentAndDefaultTests(ReportCase):
    def test_bad_fix_window_exits_2_and_writes_nothing(self):
        prs = prs_file(self.dir, [pr(1)])
        for value in ("0", "x", "-3", "1.5"):
            out = self.dir / f"r-{value}.md"
            result = self.run_report(str(prs), "--fix-window", value, "--out", str(out))
            self.assertEqual(result.returncode, 2, value)
            self.assertFalse(out.exists(), value)

    def test_valid_fix_window_is_accepted(self):
        prs = prs_file(self.dir, [pr(1)])
        result = self.run_report(str(prs), "--fix-window", "3", "--out", str(self.dir / "r.md"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Fix window: 3 days.", self.read(self.dir / "r.md"))

    def test_invalid_now_is_reported_without_traceback(self):
        prs = prs_file(self.dir, [pr(1)])
        result = self.run_report(str(prs), "--out", str(self.dir / "r.md"), now="2026-03-10")
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stdout.startswith("error: SDD_BENCH_NOW: "), result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_default_out_and_json_folders_and_replacement(self):
        prs = prs_file(self.dir, [
            pr(1),
            pr(2, body=ledger_body({"v": 1, "e": [{"p": "fast"}]})),
            pr(3, body=ledger_body({"v": 1, "e": [{"p": "strict"}]})),
            pr(4, body=ledger_body({"v": 1, "e": [{}]})),
            pr(5, body="<!-- sdd-ledger:v1:!!!! -->"),
        ], repo="o/r")
        bench_results = self.dir / "bench-results"
        bench_results.mkdir()
        (bench_results / "retro-o-r.md").write_text("old report\n", encoding="utf-8")
        result = self.run_report(str(prs), "--json", "out/sub/r.json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "Wrote bench-results/retro-o-r.md\n")
        md = self.read(bench_results / "retro-o-r.md")
        self.assertTrue(md.startswith("# Retro: o/r\n\nWindow: 2026-01-01T00:00:00Z to "))
        self.assertNotIn("old report", md)
        groups = table(md, "## By workflow")
        self.assertEqual([row[0] for row in groups[2:]],
                         ["sdd-strict", "sdd-fast", "sdd", "none", "ledger-unreadable"])
        self.assertTrue((self.dir / "out/sub/r.json").is_file())

    def test_json_report_has_the_documented_keys(self):
        prs = prs_file(self.dir, [pr(1), pr(2, ci_failed_commits=None)])
        out_json = self.dir / "r.json"
        result = self.run_report(str(prs), "--out", str(self.dir / "r.md"), "--json", str(out_json))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(self.read(out_json))
        self.assertEqual(set(report), {"schema", "repo", "since", "collected_at", "fix_window",
                                       "clone", "groups", "prs"})
        self.assertEqual(report["schema"], "sdd-bench/retro@1")
        self.assertEqual(report["repo"], "o/r")
        self.assertEqual(report["since"], "2026-01-01T00:00:00Z")
        self.assertEqual(report["collected_at"], "2026-03-02T00:00:00Z")
        self.assertEqual(report["fix_window"], 14)
        self.assertIs(report["clone"], False)
        group = report["groups"][0]
        self.assertEqual(set(group), {"group", "prs", "median_hours_to_merge", "prs_with_red_ci",
                                      "prs_with_red_ci_known", "median_red_commits",
                                      "prs_with_followup_fix", "reverts", "median_lines_changed"})
        self.assertEqual(group["group"], "none")
        self.assertEqual(group["prs"], 2)
        self.assertEqual(group["median_hours_to_merge"], 2.0)
        self.assertEqual(group["prs_with_red_ci"], 1)
        self.assertEqual(group["prs_with_red_ci_known"], 1)
        self.assertEqual(group["median_red_commits"], 1.0)
        self.assertIsNone(group["prs_with_followup_fix"])
        self.assertIsNone(group["reverts"])
        self.assertEqual(group["median_lines_changed"], 13.0)
        self.assertEqual([p["number"] for p in report["prs"]], [1, 2])
        first = report["prs"][0]
        self.assertEqual(set(first), {"number", "group", "hours_to_merge", "red_commits",
                                      "followup_fixes", "reverts", "lines_changed", "title"})
        self.assertEqual(first["hours_to_merge"], 2.0)
        self.assertEqual(first["red_commits"], 1)
        self.assertIsNone(first["followup_fixes"])
        self.assertIsNone(first["reverts"])
        self.assertEqual(first["lines_changed"], 13)
        self.assertIsNone(report["prs"][1]["red_commits"])

    def test_json_counts_with_clone_are_integers(self):
        clone = make_repo(self.dir / "clone")
        commit(clone, "feat: a (#1)")
        commit(clone, 'Revert "feat: c (#3)" (#4)')
        prs = prs_file(self.dir, [pr(1), pr(3), pr(4)])
        stub = stub_escapes(self.dir, stdout='{"escapes": [{"origins": [{"pr": 1}]}]}')
        out_json = self.dir / "r.json"
        result = self.run_report(str(prs), "--clone", str(clone), "--escapes", str(stub),
                                 "--out", str(self.dir / "r.md"), "--json", str(out_json))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(self.read(out_json))
        self.assertIs(report["clone"], True)
        by_number = {p["number"]: p for p in report["prs"]}
        self.assertEqual(by_number[1]["followup_fixes"], 1)
        self.assertEqual(by_number[3]["reverts"], 1)
        self.assertEqual(by_number[4]["followup_fixes"], 0)
        self.assertEqual(report["groups"][0]["reverts"], 1)
        self.assertEqual(report["groups"][0]["prs_with_followup_fix"], 1)


    def test_empty_window_json_has_no_groups_or_prs(self):
        prs = prs_file(self.dir, [])
        out_json = self.dir / "plain.json"
        result = self.run_report(str(prs), "--out", str(self.dir / "plain.md"), "--json", str(out_json))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(self.read(out_json))
        self.assertEqual(report["groups"], [])
        self.assertEqual(report["prs"], [])
        self.assertIs(report["clone"], False)

        clone = make_repo(self.dir / "clone")
        out_clone = self.dir / "clone.json"
        result = self.run_report(str(prs), "--clone", str(clone), "--out", str(self.dir / "clone.md"),
                                 "--json", str(out_clone))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(self.read(out_clone))
        self.assertEqual(report["groups"], [])
        self.assertEqual(report["prs"], [])
        self.assertIs(report["clone"], True)


class GroupNumberTests(ReportCase):
    def test_one_decimal_values_round_half_up(self):
        prs = prs_file(self.dir, [pr(1, merged_at="2026-03-01T12:15:00Z")])
        out = self.dir / "r.md"
        out_json = self.dir / "r.json"
        result = self.run_report(str(prs), "--out", str(out), "--json", str(out_json))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        md = self.read(out)
        self.assertEqual(table(md, "## By workflow")[2][2], "2.3")
        self.assertEqual(table(md, "## Pull requests")[2][2], "2.3")
        report = json.loads(self.read(out_json))
        self.assertEqual(report["groups"][0]["median_hours_to_merge"], 2.3)
        self.assertEqual(report["prs"][0]["hours_to_merge"], 2.3)

    def test_group_without_known_red_ci_counts_is_unknown(self):
        prs = prs_file(self.dir, [pr(1, ci_failed_commits=None), pr(2, ci_failed_commits=None)])
        out = self.dir / "r.md"
        out_json = self.dir / "r.json"
        result = self.run_report(str(prs), "--out", str(out), "--json", str(out_json))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        row = table(self.read(out), "## By workflow")[2]
        self.assertEqual(row[3], "n/a")
        self.assertEqual(row[4], "n/a")
        group = json.loads(self.read(out_json))["groups"][0]
        self.assertIsNone(group["prs_with_red_ci"])
        self.assertEqual(group["prs_with_red_ci_known"], 0)
        self.assertIsNone(group["median_red_commits"])

    def test_group_row_follows_the_rounding_and_median_rules(self):
        hours = [1, 2, 3, 10]
        red = [0, 1, None, 3]
        lines = [10, 20, 30, 40]
        start = dt.datetime(2026, 3, 1, 10, tzinfo=dt.timezone.utc)
        prs = []
        for index in range(4):
            merged = start + dt.timedelta(hours=hours[index])
            prs.append(pr(index + 1, created_at=clock.format_utc(start),
                          merged_at=clock.format_utc(merged), commits=3,
                          additions=lines[index], deletions=0, ci_failed_commits=red[index]))
        path = prs_file(self.dir, prs)
        out = self.dir / "r.md"
        result = self.run_report(str(path), "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        rows = table(self.read(out), "## By workflow")
        self.assertEqual(rows[2], ["none", "4", "2.5", "2 (67%)", "1.0", "n/a", "n/a", "25.0"])


class RetroHelperUnitTests(unittest.TestCase):
    def setUp(self):
        from bench import retro  # the module is written with the report; imported here so the CLI tests run
        self.retro = retro

    def test_median_of_odd_count_is_the_middle_value(self):
        self.assertEqual(self.retro.median([Decimal(3), Decimal(1), Decimal(2)]), Decimal(2))

    def test_median_of_even_count_is_the_mean_of_the_middle_pair(self):
        self.assertEqual(self.retro.median([Decimal(1), Decimal(4), Decimal(2), Decimal(3)]), Decimal("2.5"))

    def test_median_of_no_values_is_unknown(self):
        self.assertIsNone(self.retro.median([]))

    def test_percent_rounds_half_up(self):
        self.assertEqual(self.retro.percent(1, 8), 13)
        self.assertEqual(self.retro.percent(2, 3), 67)
        self.assertEqual(self.retro.percent(1, 2), 50)


if __name__ == "__main__":
    unittest.main()
