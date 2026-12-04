"""Tests for second-opinion.py: `run` runs the reviewer named by review.secondOpinion over the diff
and merges its findings into .review/findings.json, which gate-review.py then judges. Each test
runs the script as a subprocess in a temp git repository with a base commit and a head commit."""
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "plugins/sdd/scripts"
SCRIPT = SCRIPTS / "second-opinion.py"
GATE_REVIEW = SCRIPTS / "gate-review.py"


def finding(summary, severity="low", file="src/app.py", line=3):
    f = {"file": file, "line": line, "side": "new", "severity": severity,
         "category": "correctness" if severity == "high" else "maintainability",
         "summary": summary, "failure_scenario": f"{summary} breaks the caller."}
    if severity == "high":
        f["reproduction"] = "test('retries once', ...) // fails: 2 calls, expected 1"
    return f


def findings_doc(items, verdict=None):
    if verdict is None:
        verdict = "revise" if any(i["severity"] == "high" for i in items) else "pass"
    return {"version": 1, "head": "h1", "base": "b0", "pass_mode": "audit", "verdict": verdict,
            "summary": "One change.", "findings": items}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.git("init", "-q")
        self.write("README.md", "base\n")
        self.commit("chore: base")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.write("src/app.py", "VALUE = 1\nOTHER = 2\n")
        self.commit("feat: app")

    def git(self, *args):
        r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                           cwd=str(self.dir), capture_output=True, text=True, encoding="utf-8",
                           check=True)
        return r.stdout

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def write(self, name, content):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    def run_script(self, *args):
        r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=str(self.dir),
                           capture_output=True, text=True, encoding="utf-8")
        return r.returncode, r.stdout + r.stderr

    def run_review(self, *extra):
        return self.run_script("run", "--base", self.base, *extra)

    def set_review(self, command, **extra):
        self.write(".claude/sdd/config.json", {"review": {"secondOpinion": {"command": command, **extra}}})

    def reviewer(self, stdout, exit_code=0, **extra):
        """Configure a reviewer that prints `stdout` (from a fixture file) and exits `exit_code`."""
        self.write("reviewer-output.txt", stdout)
        self.set_review(f"cat reviewer-output.txt; exit {exit_code}", **extra)

    def findings(self, items, verdict=None):
        return self.write(".review/findings.json", findings_doc(items, verdict))

    def merged(self):
        return json.loads((self.dir / ".review/findings.json").read_text(encoding="utf-8"))

    def summaries(self):
        return [f["summary"] for f in self.merged()["findings"]]


class UnsetCommandTests(Base):
    def test_unset_command_is_skipped_and_findings_are_unchanged(self):
        path = self.findings([finding("Existing low.")])
        before = path.read_text(encoding="utf-8")
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertIn("SKIPPED: review.secondOpinion.command is not set", out)
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_config_with_no_second_opinion_section_is_skipped(self):
        self.write(".claude/sdd/config.json", {"review": {"sensitivePaths": []}})
        self.findings([finding("Existing low.")])
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertIn("SKIPPED: review.secondOpinion.command is not set", out)


class MergeTests(Base):
    def test_new_findings_are_added_with_the_reviewer_name_and_duplicates_dropped(self):
        self.findings([finding("Existing low.", line=9)])
        new = [finding("Existing low.", line=9), finding("New low.", line=4)]
        self.reviewer(json.dumps({"findings": new}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.summaries(), ["Existing low.", "New low."])
        merged = self.merged()
        self.assertEqual(merged["findings"][1]["reviewer"], "second-opinion")
        self.assertNotIn("reviewer", merged["findings"][0])

    def test_reviewer_name_comes_from_config(self):
        self.findings([])
        self.reviewer(json.dumps({"findings": [finding("New low.")]}), name="gemini")
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.merged()["findings"][0]["reviewer"], "gemini")

    def test_same_file_line_and_summary_in_new_findings_is_kept_once(self):
        self.findings([])
        twice = [finding("Repeated low."), finding("Repeated low.")]
        self.reviewer(json.dumps({"findings": twice}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.summaries(), ["Repeated low."])


class VerdictTests(Base):
    def test_a_new_high_finding_sets_the_verdict_to_revise(self):
        self.findings([], verdict="pass")
        self.reviewer(json.dumps({"findings": [finding("New high.", "high")]}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.merged()["verdict"], "revise")
        self.assertEqual(self.summaries(), ["New high."])

    def test_an_existing_high_sets_revise_even_when_the_file_said_pass(self):
        self.findings([finding("Existing high.", "high")], verdict="pass")
        self.reviewer(json.dumps({"findings": [finding("New low.")]}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.merged()["verdict"], "revise")
        self.assertEqual(self.summaries(), ["Existing high.", "New low."])

    def test_only_non_high_new_findings_keep_the_verdict_pass(self):
        self.findings([], verdict="pass")
        self.reviewer(json.dumps({"findings": [finding("New medium.", "medium"), finding("New low.")]}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.merged()["verdict"], "pass")
        self.assertEqual(len(self.merged()["findings"]), 2)


class AtomicWriteTests(Base):
    def test_merge_leaves_no_tmp_file_and_the_findings_file_is_valid_json(self):
        self.findings([finding("Existing low.")])
        self.reviewer(json.dumps({"findings": [finding("New high.", "high")]}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(list((self.dir / ".review").glob("findings.json*")),
                         [self.dir / ".review/findings.json"])
        self.assertEqual(self.merged()["verdict"], "revise")


class CapTests(Base):
    def test_merged_findings_are_capped_at_fifteen_highs_first(self):
        existing = [finding("Existing high 1.", "high"), finding("Existing high 2.", "high")]
        existing += [finding(f"Existing low {i}.", line=i) for i in range(1, 11)]
        new = [finding(f"New high {i}.", "high", line=i) for i in range(1, 6)]
        new += [finding(f"New low {i}.", line=i) for i in range(1, 4)]
        self.findings(existing)
        self.reviewer(json.dumps({"findings": new}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        expected = (["Existing high 1.", "Existing high 2."]
                    + [f"New high {i}." for i in range(1, 6)]
                    + [f"Existing low {i}." for i in range(1, 9)])
        self.assertEqual(self.summaries(), expected)
        self.assertEqual(self.merged()["verdict"], "revise")

    def test_the_output_line_reports_kept_and_cap_dropped_counts(self):
        existing = [finding("Existing high 1.", "high"), finding("Existing high 2.", "high")]
        existing += [finding(f"Existing low {i}.", line=i) for i in range(1, 11)]
        new = [finding(f"New high {i}.", "high", line=i) for i in range(1, 6)]
        new += [finding(f"New low {i}.", line=i) for i in range(1, 4)]
        self.findings(existing)
        self.reviewer(json.dumps({"findings": new}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertIn("merged 5 new finding(s)", out)
        self.assertIn("dropped 5 by the 15-finding cap (2 existing, 3 new)", out)
        self.assertIn("15 finding(s)", out)

    def test_kept_findings_are_emitted_in_priority_order_not_file_order(self):
        # The existing lows come first in the file, but the kept list must still put the existing
        # high before the new high, then the existing lows.
        existing = [finding(f"Existing low {i}.", line=i) for i in range(1, 11)]
        existing += [finding("Existing high.", "high")]
        new = [finding("New high.", "high", line=7), finding("New low.", line=8)]
        self.findings(existing)
        self.reviewer(json.dumps({"findings": new}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.summaries(), ["Existing high.", "New high."]
                         + [f"Existing low {i}." for i in range(1, 11)] + ["New low."])

    def test_more_than_fifteen_highs_keep_existing_highs_before_new_highs(self):
        existing = [finding(f"Existing high {i}.", "high", line=i) for i in range(1, 13)]
        existing += [finding("Existing low.", line=20)]
        new = [finding(f"New high {i}.", "high", line=i) for i in range(1, 6)]
        self.findings(existing)
        self.reviewer(json.dumps({"findings": new}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.summaries(), [f"Existing high {i}." for i in range(1, 13)]
                         + [f"New high {i}." for i in range(1, 4)])
        self.assertEqual(self.merged()["verdict"], "revise")


class ValidationTests(Base):
    def gate(self):
        return subprocess.run([sys.executable, str(GATE_REVIEW), str(self.dir / ".review/findings.json")],
                              capture_output=True, text=True, encoding="utf-8")

    def test_invalid_new_findings_are_dropped_with_reasons_and_the_merged_file_passes_the_gate(self):
        self.findings([finding("Existing low.")])
        incomplete = {"file": "src/app.py", "line": 3, "severity": "low", "summary": "Missing fields."}
        bad_high = {**finding("High without proof.", "high"), "reproduction": "too short"}
        self.reviewer(json.dumps({"findings": [incomplete, bad_high, finding("New low.", line=4)]}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.summaries(), ["Existing low.", "New low."])
        self.assertIn("dropped 2 invalid", out)
        self.assertIn("'side' must be", out)
        self.assertIn("no proof of bug", out)
        gate = self.gate()
        self.assertEqual(gate.returncode, 0, gate.stdout + gate.stderr)

    def test_a_non_object_new_finding_is_dropped_and_counted(self):
        self.findings([])
        self.reviewer(json.dumps({"findings": ["junk", finding("New low.")]}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.summaries(), ["New low."])
        self.assertIn("dropped 1 invalid", out)

    def test_a_verification_pass_is_skipped_and_the_command_does_not_run(self):
        doc = findings_doc([finding("Unresolved high.", "high")])
        doc["pass_mode"] = "verification"
        path = self.write(".review/findings.json", doc)
        before = path.read_text(encoding="utf-8")
        self.set_review("touch ran.marker")
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertIn("SKIPPED: second opinion runs on the audit pass only", out)
        self.assertFalse((self.dir / "ran.marker").exists())
        self.assertEqual(path.read_text(encoding="utf-8"), before)


class OutputParsingTests(Base):
    def test_the_first_findings_object_is_used_when_prose_surrounds_it(self):
        self.findings([])
        stdout = ("Reviewing {the diff} now.\nSome {not json\n```json\n"
                  + json.dumps({"findings": [finding("New low.")]})
                  + "\n```\nAnd a later one: " + json.dumps({"findings": [finding("Later high.", "high")]}))
        self.reviewer(stdout)
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.summaries(), ["New low."])
        self.assertEqual(self.merged()["verdict"], "pass")

    def test_output_with_no_json_object_is_skipped(self):
        path = self.findings([finding("Existing low.")])
        before = path.read_text(encoding="utf-8")
        self.reviewer("No issues found.\n")
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertIn("SKIPPED:", out)
        self.assertEqual(path.read_text(encoding="utf-8"), before)
        saved = (self.dir / ".review/second-opinion/output.txt").read_text(encoding="utf-8")
        self.assertIn("No issues found.", saved)

    def test_a_json_object_without_a_findings_list_is_not_used(self):
        path = self.findings([])
        before = path.read_text(encoding="utf-8")
        self.reviewer('{"verdict": "revise", "findings": "none"}')
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertIn("SKIPPED:", out)
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_non_zero_exit_is_skipped_with_the_status_and_findings_unchanged(self):
        path = self.findings([finding("Existing low.")])
        before = path.read_text(encoding="utf-8")
        self.reviewer(json.dumps({"findings": [finding("New high.", "high")]}), exit_code=3)
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        self.assertIn("SKIPPED:", out)
        self.assertIn("3", out)
        self.assertEqual(path.read_text(encoding="utf-8"), before)


    def test_the_reviewers_stderr_is_saved_beside_its_output(self):
        self.findings([finding("Existing low.")])
        self.write("reviewer-output.txt", "not json")
        self.set_review("cat reviewer-output.txt; echo 'auth failed: token expired' >&2; exit 4")
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        saved = (self.dir / ".review/second-opinion/stderr.txt").read_text(encoding="utf-8")
        self.assertIn("auth failed: token expired", saved)
        self.assertIn("stderr.txt", out)
        stdout_saved = (self.dir / ".review/second-opinion/output.txt").read_text(encoding="utf-8")
        self.assertNotIn("auth failed", stdout_saved)


class TimeoutTests(Base):
    def test_timeout_kills_the_command_group_and_never_parses_its_output(self):
        path = self.findings([finding("Existing low.")])
        before = path.read_text(encoding="utf-8")
        # The reviewer prints a valid high finding, then a background `sleep` keeps the pipe open.
        # Only killing the whole process group lets the run finish within the timeout.
        high = json.dumps({"findings": [finding("Timed out high.", "high")]})
        self.set_review(f"echo '{high}'; sleep 30 & wait", timeout=1)
        started = time.monotonic()
        code, out = self.run_review()
        elapsed = time.monotonic() - started
        self.assertEqual(code, 0, out)
        self.assertIn("SKIPPED:", out)
        self.assertIn("timed out", out)
        self.assertLess(elapsed, 20, f"run took {elapsed:.1f}s; the process group was not killed")
        self.assertEqual(path.read_text(encoding="utf-8"), before)
        saved = (self.dir / ".review/second-opinion/output.txt").read_text(encoding="utf-8")
        self.assertIn("Timed out high.", saved)


class InputTests(Base):
    def test_prompt_is_written_with_the_diff_and_given_to_the_command_on_stdin(self):
        self.findings([])
        self.set_review("cat > .review/second-opinion/seen.txt")
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        prompt = (self.dir / ".review/second-opinion/prompt.md").read_text(encoding="utf-8")
        self.assertIn("print only one JSON object", prompt)
        self.assertIn("+VALUE = 1", prompt)
        seen = (self.dir / ".review/second-opinion/seen.txt").read_text(encoding="utf-8")
        self.assertEqual(seen, prompt)

    def test_timeout_must_be_an_integer(self):
        self.findings([])
        self.set_review("true", timeout="600")
        code, out = self.run_review()
        self.assertEqual(code, 2, out)


class FindingsFileTests(Base):
    def test_missing_findings_file_is_a_usage_error_before_the_command_runs(self):
        self.set_review("touch ran.marker")
        code, out = self.run_review()
        self.assertEqual(code, 2, out)
        self.assertIn("findings", out)
        self.assertFalse((self.dir / "ran.marker").exists())

    def test_findings_file_that_is_not_json_is_a_usage_error_before_the_command_runs(self):
        self.write(".review/findings.json", "not json {")
        self.set_review("touch ran.marker")
        code, out = self.run_review()
        self.assertEqual(code, 2, out)
        self.assertIn("findings", out)
        self.assertFalse((self.dir / "ran.marker").exists())

    def test_missing_findings_file_with_no_command_is_still_a_usage_error(self):
        code, out = self.run_review()
        self.assertEqual(code, 2, out)
        self.assertIn("findings", out)
        self.assertNotIn("SKIPPED", out)

    def test_invalid_findings_json_with_no_command_is_still_a_usage_error(self):
        self.write(".review/findings.json", "not json {")
        code, out = self.run_review()
        self.assertEqual(code, 2, out)
        self.assertIn("findings", out)
        self.assertNotIn("SKIPPED", out)

    def test_a_findings_entry_that_is_not_an_object_is_a_usage_error(self):
        doc = {"version": 1, "verdict": "pass", "findings": ["not an object", finding("Existing low.")]}
        path = self.write(".review/findings.json", doc)
        before = path.read_text(encoding="utf-8")
        self.set_review("touch ran.marker")
        code, out = self.run_review()
        self.assertEqual(code, 2, out)
        self.assertIn("entry 0 is not a JSON object", out)
        self.assertNotIn("Traceback", out)
        self.assertFalse((self.dir / "ran.marker").exists())
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_findings_path_option_is_used(self):
        self.write("out/review.json", findings_doc([finding("Existing low.")]))
        self.reviewer(json.dumps({"findings": [finding("New low.")]}))
        code, out = self.run_review("--findings", "out/review.json")
        self.assertEqual(code, 0, out)
        merged = json.loads((self.dir / "out/review.json").read_text(encoding="utf-8"))
        self.assertEqual([f["summary"] for f in merged["findings"]], ["Existing low.", "New low."])


class GateReviewTests(Base):
    def test_gate_review_accepts_the_merged_file(self):
        self.findings([finding("Existing low.")])
        self.reviewer(json.dumps({"findings": [finding("New high.", "high"), finding("New medium.", "medium")]}))
        code, out = self.run_review()
        self.assertEqual(code, 0, out)
        r = subprocess.run([sys.executable, str(GATE_REVIEW), str(self.dir / ".review/findings.json")],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("gate-review: PASS", r.stdout)


if __name__ == "__main__":
    unittest.main()
