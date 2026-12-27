"""Later fixes of `sdd-bench retro gates` (AC-9) and followups.escapes. escapes.py filters commits on the
real clock, so these tests take SDD_BENCH_NOW from the real time."""
import datetime as dt
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

from bench_gates_support import BENCH_SCRIPTS, ROOT, GatesCase, body, lrow, pr
from bench_gates_support import cost, crow, signals, stage

sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import followups  # noqa: E402
from bench import gates  # noqa: E402

REAL_ESCAPES = ROOT / "plugins/sdd/scripts/escapes.py"


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@e.com", *args],
                   check=True, capture_output=True)


def commit(repo, subject, text):
    target = Path(repo) / "src" / "a.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", subject)


class FixesCase(GatesCase):
    def setUp(self):
        super().setUp()
        self.real_now = dt.datetime.now(dt.timezone.utc)
        self.now = self.real_now.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.clone = self.dir / "clone"
        self.clone.mkdir()
        git(self.clone, "init", "-q")
        git(self.clone, "symbolic-ref", "HEAD", "refs/heads/main")
        commit(self.clone, "feat: a (#1)", "x = 1\n")
        commit(self.clone, "fix(a): repair | it (#2)", "x = 2\n")

    def ago(self, days):
        return (self.real_now - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def ship(self, number, days=2):
        return pr(number, merged_at=self.ago(days), text=body([lrow("test")]))


class LaterFixTests(FixesCase):
    def test_a_fix_of_a_ship_pr_is_listed(self):
        md, data = self.gates(self.prs_file([self.ship(1)]), "--clone", f"o/r={self.clone}",
                              now=self.now)
        self.assertEqual(len(data["later_fixes"]), 1)
        fix = data["later_fixes"][0]
        self.assertEqual((fix["repo"], fix["pr"], fix["subject"]),
                         ("o/r", 1, "fix(a): repair | it (#2)"))
        head = subprocess.run(["git", "-C", str(self.clone), "rev-parse", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(fix["sha"], head)
        section = md[md.index("## Later fixes"):md.index("## Notes")]
        self.assertIn("o/r#1", section)
        self.assertIn(head[:7], section)

    def test_an_origin_that_is_no_ship_run_is_not_listed(self):
        plain = pr(1, merged_at=self.ago(2))
        _, data = self.gates(self.prs_file([plain, self.ship(3)]), "--clone", f"o/r={self.clone}",
                             now=self.now)
        self.assertEqual(data["later_fixes"], [])

    def test_an_origin_merged_before_the_rolling_window_is_not_listed(self):
        _, data = self.gates(self.prs_file([self.ship(1, days=40), self.ship(3)]),
                             "--clone", f"o/r={self.clone}", now=self.now)
        self.assertEqual(data["later_fixes"], [])

    def test_without_a_clone_the_report_says_so(self):
        md, data = self.gates(self.prs_file([self.ship(1)]), now=self.now)
        self.assertEqual(data["later_fixes"], [])
        note = [n for n in data["notes"] if "--clone" in n]
        self.assertEqual(len(note), 1)
        self.assertIn("o/r", note[0])
        self.assertIn(note[0], md)

    def test_a_failing_escapes_script_exits_2(self):
        stub = self.dir / "stub.py"
        stub.write_text("import sys\nsys.stderr.write('boom\\n')\nsys.exit(3)\n", encoding="utf-8")
        result = self.run_cli("gates", self.prs_file([self.ship(1)]), "--clone", f"o/r={self.clone}",
                              "--escapes", stub, now=self.now)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "error: --clone o/r: escapes.py failed (exit 3): boom\n")

    def test_the_error_names_the_repository_of_the_clone_that_fails(self):
        other = self.dir / "other"
        other.mkdir()
        git(other, "init", "-q")
        stub = self.dir / "stub.py"
        stub.write_text("import os, sys\nif os.path.basename(os.getcwd()) == 'other':\n"
                        "    sys.stderr.write('boom\\n')\n    sys.exit(3)\n"
                        "print('{\"escapes\": []}')\n", encoding="utf-8")
        second = self.prs_file([self.ship(1)], repo="o/s", name="second.json")
        result = self.run_cli("gates", self.prs_file([self.ship(1)]), second,
                              "--clone", f"o/r={self.clone}", "--clone", f"o/s={other}",
                              "--escapes", stub, now=self.now)
        self.assertEqual((result.returncode, result.stdout),
                         (2, "error: --clone o/s: escapes.py failed (exit 3): boom\n"))

    def test_a_clone_that_is_no_work_tree_names_its_repository(self):
        plain = self.dir / "plain"
        plain.mkdir()
        result = self.run_cli("gates", self.prs_file([self.ship(1)]), "--clone", f"o/r={plain}",
                              now=self.now)
        self.assertEqual((result.returncode, result.stdout),
                         (2, f"error: --clone o/r: {plain}: not a git work tree\n"))

    def test_fix_window_and_malformed_escapes(self):
        record = self.dir / "argv.json"
        report = {"escapes": [None, {"sha": 1, "subject": "s", "origins": [{"pr": 1}]},
                              {"sha": "abc", "subject": "fix: y", "origins": [
                                  {"pr": 1}, {"pr": 1}, {"pr": True}, "x", {"pr": 99}]}]}
        stub = self.dir / "stub.py"
        stub.write_text(
            "import json, sys\n"
            f"open({str(record)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
            f"print({json.dumps(report)!r})\n", encoding="utf-8")
        _, data = self.gates(self.prs_file([self.ship(1)]), "--clone", f"o/r={self.clone}",
                             "--escapes", stub, "--fix-window", "7", now=self.now)
        argv = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual(argv[argv.index("--max-age") + 1], "7")
        self.assertEqual(argv[argv.index("--since") + 1], "3")
        self.assertEqual([(f["sha"], f["pr"]) for f in data["later_fixes"]], [("abc", 1)])


    def test_a_fix_of_several_prs_is_one_line(self):
        report = {"escapes": [{"sha": "abcdef123", "subject": "fix: y",
                               "origins": [{"pr": 1}, {"pr": 3}]}]}
        stub = self.dir / "stub.py"
        stub.write_text(f"print({json.dumps(report)!r})\n", encoding="utf-8")
        md, data = self.gates(self.prs_file([self.ship(1), self.ship(3)]),
                              "--clone", f"o/r={self.clone}", "--escapes", stub, now=self.now)
        section = md[md.index("## Later fixes"):md.index("## Notes")].split()
        self.assertEqual(section, "## Later fixes - o/r#1, o/r#3: `abcdef1` fix: y".split())
        self.assertEqual([f["pr"] for f in data["later_fixes"]], [1, 3])


class EscapesFunctionTests(FixesCase):
    def test_returns_the_escape_list(self):
        found = followups.escapes(str(self.clone), REAL_ESCAPES, 3, 14)
        self.assertEqual([e["subject"] for e in found], ["fix(a): repair | it (#2)"])
        self.assertEqual([o["pr"] for o in found[0]["origins"]], [1])


class SharedNumberTests(FixesCase):
    def test_a_fix_is_attributed_only_to_the_repository_of_its_clone(self):
        other = self.dir / "other"
        other.mkdir()
        git(other, "init", "-q")
        git(other, "symbolic-ref", "HEAD", "refs/heads/main")
        commit(other, "feat: b (#1)", "x = 1\n")
        _, data = self.gates(self.prs_file([self.ship(1)]),
                             self.prs_file([self.ship(1)], repo="o/s"),
                             "--clone", f"o/r={self.clone}", "--clone", f"o/s={other}", now=self.now)
        self.assertEqual([(f["repo"], f["pr"]) for f in data["later_fixes"]], [("o/r", 1)])


class LedgerStageTests(GatesCase):
    def test_the_ledger_stages_are_those_of_the_ledger_script(self):
        spec = importlib.util.spec_from_file_location("ledger", ROOT / "plugins/sdd/scripts/ledger.py")
        ledger = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ledger)
        # Pull requests from before sdd 0.35.0 still carry the four stages that were removed there.
        removed = ("boundaries", "tests-listed", "mutation", "review-second")
        self.assertEqual(tuple(s for s in gates.LEDGER_STAGES if s not in removed), ledger.STAGES)
        self.assertLessEqual(set(removed), set(gates.LEDGER_STAGES))

    def test_readiness_has_ledger_counts_reasons_a_fix_signal_and_cost_minutes(self):
        def run(number, row):
            return pr(number, text=body([row], cost([crow("readiness", 4)])))

        prs = [run(1, lrow("readiness")),
               run(2, lrow("readiness", "failed", 1, "no test command")),
               run(3, lrow("readiness", "skipped", reason="no network"))]
        md, data = self.gates(self.prs_file(prs))
        row = stage(data, "rolling", "readiness")
        self.assertEqual([row["ledger"][key] for key in ("listed", "ran", "skipped", "failed")],
                         [3, 1, 1, 1])
        self.assertEqual(row["cost"]["median_minutes"], 4)
        self.assertEqual(signals(data, "readiness"), ["fix"])
        self.assertIn("no test command", md)
        self.assertIn("no network", md)


if __name__ == "__main__":
    unittest.main()
