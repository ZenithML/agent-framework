"""Tests for bench curate (requirements Story 5; design scenarios "Curate keeps approved valid tasks",
"Curate drop reasons", "Curate refuses broken inputs", "Curate with no candidates"): bench/curate.py and
the curate subcommand."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "plugins/bench/scripts/sdd-bench"
REPORT = "sdd-bench/validate-report@1"
DIFF = "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n"


def task(ident, prompt="Do it.", **extra):
    obj = {"schema": "sdd-bench/task@1", "id": ident, "source": {"adapter": "mine", "dataset": "o/r"},
           "repo": "o/r", "base_commit": "abc", "prompt": prompt, "prompt_kind": "feature",
           "env": {"setup": "true"}, "test_cmd": "pytest {tests}", "hidden_tests": DIFF,
           "reference_patch": DIFF, "fail_to_pass": ["tests/test_x.py"], "pass_to_pass": [],
           "review": "pending"}
    obj.update(extra)
    return obj


def section(ident, status, prompt):
    return f"## {ident}\nStatus: {status}\nSource: #1 t\n<!-- prompt -->\n{prompt}\n<!-- /prompt -->\n"


def report(*entries):
    return {"schema": REPORT, "tasks": [{"id": i, "verdict": v} for i, v in entries]}


def cli(*args):
    result = subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True)
    return result.returncode, result.stdout, result.stderr


class CurateCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.out = self.tmp / "out.jsonl"

    def tearDown(self):
        self._tmp.cleanup()

    def run_curate(self, tasks, sheet, rep, raw_tasks=None):
        cand = self.tmp / "c.jsonl"
        cand.write_text(raw_tasks if raw_tasks is not None
                        else "".join(json.dumps(t) + "\n" for t in tasks), encoding="utf-8")
        (self.tmp / "s.md").write_text(sheet, encoding="utf-8")
        text = rep if isinstance(rep, str) else json.dumps(rep)
        (self.tmp / "r.json").write_text(text, encoding="utf-8")
        return cli("curate", str(cand), "--review", str(self.tmp / "s.md"),
                   "--report", str(self.tmp / "r.json"), "--out", str(self.out))

    def written(self):
        return [json.loads(line) for line in self.out.read_text(encoding="utf-8").split("\n") if line]


class KeepTests(CurateCase):
    def test_keeps_approved_valid_with_sheet_prompt_and_no_review(self):
        tasks = [task("a"), task("b"), task("c")]
        sheet = ("# Review: o/r\n\n" + section("a", "Approved", "  Edited prompt.  ")
                 + section("b", "approved", "B") + section("c", "rejected", "C"))
        code, out, _ = self.run_curate(tasks, sheet, report(("a", "valid"), ("b", "invalid"),
                                                            ("c", "valid")))
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["KEPT: a", "DROPPED: b: verdict invalid",
                                            "DROPPED: c: status rejected",
                                            "Curated 1 of 3 candidates"])
        rows = self.written()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["prompt"], "Edited prompt.")
        self.assertNotIn("review", rows[0])
        self.assertNotIn("_line", rows[0])
        self.assertEqual({k: v for k, v in rows[0].items() if k != "prompt"},
                         {k: v for k, v in task("a").items() if k not in ("prompt", "review")})
        code, out, _ = cli("check", str(self.out))
        self.assertEqual((code, out), (0, "OK: 1 tasks\n"))

    def test_kept_follow_candidate_order(self):
        tasks = [task("z"), task("a")]
        sheet = section("a", "approved", "A") + section("z", "approved", "Z")
        code, out, _ = self.run_curate(tasks, sheet, report(("a", "valid"), ("z", "valid")))
        self.assertEqual(code, 0)
        self.assertEqual([t["id"] for t in self.written()], ["z", "a"])

    def test_drop_reasons_in_order(self):
        ids = "abcdef"
        sheet = ("# Review\n\n" + section("b", "pending", "B") + section("c", "approved", "C")
                 + section("d", "approved", "D") + section("e", "approved", "")
                 + section("f", "approved", "F")
                 + "## stranger\nno markers here\n")
        rep = report(("d", "error"), ("e", "valid"), ("f", "valid"), ("b", "invalid"),
                     ("x", "valid"))
        code, out, _ = self.run_curate([task(i) for i in ids], sheet, rep)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [
            "DROPPED: a: not in the review sheet", "DROPPED: b: status pending",
            "DROPPED: c: not in the report", "DROPPED: d: verdict error",
            "DROPPED: e: empty prompt", "KEPT: f", "Curated 1 of 6 candidates"])

    def test_status_comes_before_report_and_report_before_verdict_and_prompt(self):
        # b: pending, absent from report -> status; c: approved, invalid verdict, empty prompt -> verdict
        sheet = section("b", "pending", "B") + section("c", "approved", "")
        code, out, _ = self.run_curate([task("b"), task("c")], sheet, report(("c", "invalid")))
        self.assertEqual(out.splitlines()[:2], ["DROPPED: b: status pending",
                                                "DROPPED: c: verdict invalid"])

    def test_report_lookup_comes_before_empty_prompt(self):
        code, out, _ = self.run_curate([task("a")], section("a", "approved", ""), report())
        self.assertEqual(out.splitlines()[0], "DROPPED: a: not in the report")

    def test_unclosed_marker_in_non_candidate_section_hides_later_candidates(self):
        # Inside the markers no line is a heading (requirements Story 4), so the later section is text.
        sheet = "## stranger\nStatus: approved\n<!-- prompt -->\nno close\n" + section("a", "approved", "A")
        code, out, _ = self.run_curate([task("a")], sheet, report(("a", "valid")))
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines(), ["DROPPED: a: not in the review sheet",
                                            "Curated 0 of 1 candidates"])


class MarkerLikeLineTests(CurateCase):
    def test_prompt_with_marker_lines_survives_sheet_and_curate(self):
        sys.path.insert(0, str(ROOT / "plugins/bench/scripts"))
        from bench import review
        prompt = ("Intro\n<!-- /prompt -->\n  <!-- prompt -->\n\\<!-- /prompt -->\n"
                  "<!-- /prompt -->  \nmid <!-- /prompt --> line\n\n## Goals\nEnd")
        sheet_path = self.tmp / "made.md"
        review.write_sheet(str(sheet_path), "o/r", [{"id": "a", "prompt": prompt}], {"a": (1, "t")})
        sheet = sheet_path.read_text(encoding="utf-8").replace("Status: pending", "Status: approved")
        code, out, _ = self.run_curate([task("a")], sheet, report(("a", "valid")))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written()[0]["prompt"], prompt)


    def test_carriage_return_marker_line_survives_sheet_and_curate(self):
        sys.path.insert(0, str(ROOT / "plugins/bench/scripts"))
        from bench import review
        prompt = "x\r\n<!-- /prompt -->\r\ny"
        sheet_path = self.tmp / "made.md"
        review.write_sheet(str(sheet_path), "o/r", [{"id": "a", "prompt": prompt}], {"a": (1, "t")})
        sheet = sheet_path.read_text(encoding="utf-8").replace("Status: pending", "Status: approved")
        code, out, _ = self.run_curate([task("a")], sheet, report(("a", "valid")))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.written()[0]["prompt"], prompt.replace("\r\n", "\n"))


class RefuseTests(CurateCase):
    GOOD_SHEET = section("a", "approved", "A")

    def refuse(self, expected, tasks=None, sheet=None, rep=None, raw_tasks=None):
        sheet = self.GOOD_SHEET if sheet is None else sheet
        rep = report(("a", "valid")) if rep is None else rep
        code, out, _ = self.run_curate(tasks if tasks is not None else [task("a")], sheet, rep,
                                       raw_tasks)
        self.assertEqual(code, 2, out)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertRegex(out, expected)
        self.assertFalse(self.out.exists())

    def test_candidate_missing_prompt(self):
        broken = task("a")
        del broken["prompt"]
        self.refuse(r"^error: .*c\.jsonl: .*a.*prompt", tasks=[broken])

    def test_section_without_markers(self):
        self.refuse(r"^error: .*s\.md: a: missing prompt markers",
                    sheet="## a\nStatus: approved\n")

    def test_section_without_status(self):
        self.refuse(r"^error: .*s\.md: a: missing Status line",
                    sheet="## a\n<!-- prompt -->\nA\n<!-- /prompt -->\n")

    def test_two_sections_for_one_id(self):
        self.refuse(r"^error: .*s\.md: a: more than one section",
                    sheet=self.GOOD_SHEET + self.GOOD_SHEET)

    def test_report_is_a_list(self):
        self.refuse(r"^error: .*r\.json: ", rep=[])

    def test_report_wrong_schema(self):
        self.refuse(r"^error: .*r\.json: .*schema", rep={"schema": "x", "tasks": []})

    def test_report_entry_without_verdict(self):
        self.refuse(r"^error: .*r\.json: .*a.*verdict",
                    rep={"schema": REPORT, "tasks": [{"id": "a"}]})

    def test_report_entry_without_id(self):
        self.refuse(r"^error: .*r\.json: .*id",
                    rep={"schema": REPORT, "tasks": [{"verdict": "valid"}]})

    def test_two_report_entries_for_one_id(self):
        self.refuse(r"^error: .*r\.json: a: ", rep=report(("a", "valid"), ("a", "valid")))

    def test_unclosed_prompt_marker_in_candidate_section(self):
        self.refuse(r"^error: .*s\.md: a: .*not closed",
                    sheet="## a\nStatus: approved\n<!-- prompt -->\nA\n")

    def test_report_invalid_shapes_leave_existing_output(self):
        bad = {
            "tasks missing": {"schema": REPORT},
            "tasks not a list": {"schema": REPORT, "tasks": {}},
            "entry a bare string": {"schema": REPORT, "tasks": ["a"]},
            "id an int": {"schema": REPORT, "tasks": [{"id": 5, "verdict": "valid"}]},
            "verdict null": {"schema": REPORT, "tasks": [{"id": "a", "verdict": None}]},
            "verdict an int": {"schema": REPORT, "tasks": [{"id": "a", "verdict": 1}]},
        }
        for name, rep in bad.items():
            with self.subTest(name):
                self.out.write_text("keep\n", encoding="utf-8")
                code, out, _ = self.run_curate([task("a")], self.GOOD_SHEET, rep)
                self.assertEqual(code, 2, out)
                self.assertRegex(out, r"^error: .*r\.json: ")
                self.assertEqual(len(out.splitlines()), 1, out)
                self.assertEqual(self.out.read_text(encoding="utf-8"), "keep\n")

    def test_candidate_line_not_json(self):
        self.refuse(r"^error: .*c\.jsonl: line 2: not a JSON object$",
                    raw_tasks=json.dumps(task("a")) + "\n{nope\n")

    def test_candidate_line_json_non_object(self):
        self.refuse(r"^error: .*c\.jsonl: line 1: not a JSON object$", raw_tasks="[1]\n")

    def test_duplicate_candidate_ids(self):
        self.refuse(r"^error: .*c\.jsonl: .*a", tasks=[task("a"), task("a")])

    def test_report_not_json(self):
        self.refuse(r"^error: .*r\.json: ", rep="{nope")

    def test_missing_files_exit_2_and_leave_existing_output(self):
        self.out.write_text("keep\n", encoding="utf-8")
        code, out, _ = cli("curate", str(self.tmp / "nope.jsonl"), "--review", str(self.tmp / "s"),
                           "--report", str(self.tmp / "r"), "--out", str(self.out))
        self.assertEqual(code, 2)
        self.assertTrue(out.startswith("error: "))
        self.assertEqual(self.out.read_text(encoding="utf-8"), "keep\n")


class EmptyTests(CurateCase):
    def test_no_candidates(self):
        code, out, _ = self.run_curate([], "# Review\n", report(), raw_tasks="")
        self.assertEqual((code, out), (0, "Curated 0 of 0 candidates\n"))
        self.assertEqual(self.out.read_text(encoding="utf-8"), "")


if __name__ == "__main__":
    unittest.main()
