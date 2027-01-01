"""Tests for plugins/sdd/scripts/ledger.py: record, render and check of the per-commit run ledger.

Each test runs the script as a subprocess inside a temporary git repository (or in a second
repository, for the commit-not-in-clone case), so the commit, dirty and freshness rules are
exercised against real git state. Covers VI-3.1 to VI-3.8 of docs/specs/verification-integrity.
"""
import ast
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

try:
    import fcntl  # POSIX only; the lock-holder test needs it
except ImportError:  # pragma: no cover - Windows
    fcntl = None

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/sdd/scripts/ledger.py"
sys.dont_write_bytecode = True  # keep __pycache__ out of the plugin directory

STANDARD_EXTRA = ["design", "tests-ran", "tests-readonly", "critique", "qa", "explore", "proof"]
EMBED = re.compile(r"<!-- sdd-ledger:v1:([A-Za-z0-9+/=]+) -->")
FAKE_SHA = "0123456789abcdef0123456789abcdef01234567"


def run(args, cwd, timeout=120):
    """Run the CLI as a subprocess in cwd."""
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd,
                          capture_output=True, text=True, timeout=timeout)


def git(root, *args):
    r = subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c",
                        "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f"git {args} failed: {r.stderr}")
    return r.stdout.strip()


def make_repo(parent, message="init"):
    root = Path(parent)
    git(root, "init", "-q")
    (root / "README.md").write_text("hello\n", encoding="utf-8")
    git(root, "add", "README.md")
    git(root, "commit", "-q", "-m", message)
    return root


class RepoCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = make_repo(self._tmp.name)

    def write(self, rel, text="x\n", root=None):
        p = (root or self.root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def commit(self, rel, text="x\n", message="change"):
        self.write(rel, text)
        git(self.root, "add", rel)
        git(self.root, "commit", "-q", "-m", message)
        return git(self.root, "rev-parse", "HEAD")

    def head(self):
        return git(self.root, "rev-parse", "HEAD")

    def ledger_path(self):
        return self.root / ".review/ledger.json"

    def ledger(self):
        return json.loads(self.ledger_path().read_text(encoding="utf-8"))

    def record(self, stage, status="ran", exit_code="0", *extra):
        args = ["record", "--stage", stage, "--status", status]
        if exit_code is not None:
            args += ["--exit", exit_code]
        return run([*args, *extra], self.root)

    def record_ok(self, *stages, profile=None):
        for stage in stages:
            extra = ["--profile", profile] if profile else []
            r = self.record(stage, "ran", "0", *extra)
            self.assertEqual(r.returncode, 0, r.stderr)

    def check(self, *args, cwd=None):
        return run(["check", *args], cwd or self.root)

    def fail_lines(self, r):
        return [line for line in r.stdout.splitlines() if line.startswith("FAIL:")]

    def render(self, cwd=None):
        r = run(["render"], cwd or self.root)
        if r.returncode == 1:  # a ship run with an open check: read the section it would print
            r = run(["render", "--unverified", "a test"], cwd or self.root)
            r.stdout = r.stdout.replace("**Not fully verified:** a test\n\n", "")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout


class RecordTests(RepoCase):
    def test_records_head_and_clean_state(self):
        r = self.record("test", "ran", "0")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = self.ledger()
        self.assertEqual(data["version"], 1)
        e = data["entries"][0]
        self.assertEqual(e["stage"], "test")
        self.assertEqual(e["status"], "ran")
        self.assertEqual(e["exit"], 0)
        self.assertEqual(e["head"], self.head())
        self.assertIs(e["dirty"], False)
        self.assertTrue(e["created"].endswith("Z"))
        gitignore = (self.root / ".review/.gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("*", [line.strip() for line in gitignore])

    def test_dirty_tree_is_recorded_as_dirty(self):
        self.write("scratch.txt")  # untracked
        self.record("test", "ran", "0")
        self.assertIs(self.ledger()["entries"][0]["dirty"], True)

    def test_output_file_is_hashed(self):
        out = self.write("run.log", "all green\n")
        r = self.record("test", "ran", "0", "--output", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        expected = hashlib.sha256(out.read_bytes()).hexdigest()
        self.assertEqual(self.ledger()["entries"][0]["output_sha256"], expected)

    def test_profile_and_skip_reason_are_stored(self):
        r = self.record("review", "skipped", None, "--reason", "no changes", "--profile", "fast")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.ledger()["entries"][0]
        self.assertEqual((e["status"], e["reason"], e["profile"]), ("skipped", "no changes", "fast"))

    def test_rejects_incomplete_or_unknown_entries_and_writes_nothing(self):
        self.record_ok("test")
        before = self.ledger_path().read_bytes()
        cases = {
            "skipped without reason": ["--stage", "test", "--status", "skipped"],
            "ran without exit": ["--stage", "test", "--status", "ran"],
            "unknown stage": ["--stage", "deploy", "--status", "ran", "--exit", "0"],
            "unknown status": ["--stage", "test", "--status", "maybe", "--exit", "0"],
            "unknown profile": ["--stage", "test", "--status", "ran", "--exit", "0",
                                "--profile", "turbo"],
        }
        for name, args in cases.items():
            with self.subTest(case=name):
                r = run(["record", *args], self.root)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertEqual(self.ledger_path().read_bytes(), before)

    def test_outside_git_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as plain:
            r = run(["record", "--stage", "test", "--status", "ran", "--exit", "0"], plain)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertFalse((Path(plain) / ".review/ledger.json").exists())

    def test_concurrent_writers_keep_both_entries(self):
        stages = ["test", "lint", "design", "critique", "proof", "qa"]
        procs = [subprocess.Popen([sys.executable, str(SCRIPT), "record", "--stage", s,
                                   "--status", "ran", "--exit", "0"], cwd=self.root,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for s in stages]
        for p in procs:
            out, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err)
        entries = self.ledger()["entries"]  # valid JSON or this raises
        self.assertEqual(sorted(e["stage"] for e in entries), sorted(stages))


class RenderTests(RepoCase):
    def test_empty_ledger_renders_no_verification(self):
        out = self.render()
        self.assertIn("## Verification", out)
        self.assertIn("No verification recorded.", out)
        payload = json.loads(base64.b64decode(EMBED.findall(out)[-1], validate=True))
        self.assertEqual(payload, {"v": 1, "e": []})

    def test_table_shows_latest_entry_and_embedded_line_decodes(self):
        head = self.head()
        self.record("test", "ran", "1")
        self.record("test", "ran", "0")
        self.record("review", "skipped", None, "--reason", "no reviewer")
        out = self.render()
        lines = out.splitlines()
        self.assertIn("| Stage | Status | Commit | Note |", lines)
        self.assertIn(f"| test | ran (exit 0) | {head[:7]} |  |", lines)
        self.assertNotIn("ran (exit 1)", out)
        self.assertIn(f"| review | skipped | {head[:7]} | no reviewer |", lines)
        self.assertTrue(lines[-1].startswith("<!-- sdd-ledger:v1:"))
        payload = json.loads(base64.b64decode(EMBED.findall(out)[-1], validate=True))
        self.assertEqual(payload["v"], 1)
        by_stage = {e["s"]: e for e in payload["e"]}
        self.assertEqual(sorted(by_stage), ["review", "test"])
        self.assertEqual((by_stage["test"]["t"], by_stage["test"]["x"]), ("ran", 0))
        self.assertEqual((by_stage["review"]["t"], by_stage["review"]["r"]),
                         ("skipped", "no reviewer"))

    def summary(self):
        """The text a reader sees without opening the folded table."""
        return self.render().split("<details>")[0].strip().splitlines()[2:]

    def test_summary_says_in_one_line_what_was_checked(self):
        self.record_ok("readiness", profile="fast")
        self.record_ok("review", "test", "pre-pr", "lint")
        self.assertEqual(self.summary(), ["Checked: tests, linter, code review, pre-PR checks."])

    def test_summary_does_not_mention_optional_checks_that_are_off(self):
        self.record_ok("readiness", profile="fast")
        self.record_ok("review", "test", "pre-pr")
        self.record("known-failures", "skipped", None, "--reason", "none")
        self.assertEqual(self.summary(), ["Checked: tests, code review, pre-PR checks."])

    def test_summary_says_which_tests_ran(self):  # AT-19: the test stage shows its reason when it ran
        self.record("test", "ran", "0", "--reason", "affected: 4 test files; CI tests the pull request")
        self.assertEqual(self.summary(), ["Checked: tests (affected: 4 test files; CI tests the pull request)."])

    def test_summary_names_failed_missing_and_skipped_required_stages(self):
        self.record_ok("readiness", profile="standard")
        self.record("test", "ran", "1")
        self.record("review", "skipped", None, "--reason", "no reviewer")
        out = "\n".join(self.summary())
        self.assertIn("Checked: nothing passed.", out)
        self.assertIn("- **tests:** failed (exit 1)", out)
        self.assertIn("- **code review:** skipped, no reviewer", out)
        self.assertIn("- **design:** missing: no entry recorded", out)

    def test_summary_shows_a_linter_that_could_not_run(self):
        self.record_ok("readiness", profile="fast")
        self.record_ok("review", "test", "pre-pr")
        self.record("lint", "skipped", None, "--reason", "ruff is set up but not installed here")
        self.assertIn("- **linter:** skipped, ruff is set up but not installed here", self.summary())

    def test_summary_shows_a_stage_that_is_stale(self):
        self.record_ok("readiness", profile="fast")
        self.record_ok("review", "test", "pre-pr")
        self.commit("src/a.py")
        self.assertTrue(any(line.startswith("- **tests:** stale") for line in self.summary()), self.summary())

    def test_a_ship_run_with_an_open_check_gets_no_section(self):
        self.record_ok("readiness", profile="fast")
        self.record_ok("test")
        r = run(["render"], self.root)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("FAIL: review: missing: no entry recorded", r.stderr)
        self.assertIn("do not publish", r.stderr)
        self.record_ok("review")
        self.assertEqual(run(["render"], self.root).returncode, 0)

    def test_a_dirty_readiness_entry_gets_no_section(self):
        self.write("scratch.txt")
        self.record("readiness", "ran", "0", "--profile", "fast")
        r = run(["render"], self.root)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("FAIL: readiness: recorded on a dirty tree", r.stderr)

    def test_a_reason_publishes_and_is_shown_first(self):
        self.record_ok("readiness", profile="fast")
        r = run(["render", "--unverified", "Dana said to\npublish"], self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[2], "**Not fully verified:** Dana said to publish")
        self.assertIn("- **tests:** missing", r.stdout)
        self.assertEqual(run(["render", "--unverified", " "], self.root).returncode, 2)

    def test_a_reason_is_left_out_when_every_check_passed(self):
        self.record_ok("readiness", profile="fast")
        self.record_ok("test", "review")
        self.assertNotIn("Not fully verified", run(["render", "--unverified", "x"], self.root).stdout)

    def test_outside_a_ship_run_the_section_is_always_printed(self):
        self.record("test", "ran", "1")
        r = run(["render"], self.root)
        self.assertEqual(r.returncode, 0)
        self.assertIn("- **tests:** failed (exit 1)", r.stdout)

    def test_dirty_entry_is_marked_in_commit_column(self):
        self.write("scratch.txt")
        self.record("test", "ran", "0")
        self.assertIn(f"{self.head()[:7]} (dirty)", self.render())

    def test_pipes_in_reason_are_escaped(self):
        self.record("review", "skipped", None, "--reason", "a | b")
        self.assertIn("| a \\| b |", self.render())


class CheckRequiredTests(RepoCase):
    def test_missing_required_stage_fails(self):
        self.record_ok("test")
        r = self.check("--profile", "standard")
        self.assertEqual(r.returncode, 1, r.stdout)
        fails = self.fail_lines(r)
        for stage in ["review", "design", "tests-ran", "tests-readonly", "critique", "qa", "explore", "proof"]:
            with self.subTest(stage=stage):
                self.assertTrue(any(line.startswith(f"FAIL: {stage}:") for line in fails), fails)
        self.assertFalse(any(line.startswith("FAIL: test:") for line in fails), fails)

    def test_leaving_out_the_profile_does_not_weaken_the_check(self):
        self.record_ok("test", "review")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout)
        fails = self.fail_lines(r)
        self.assertTrue(any(line.startswith("FAIL: readiness:") for line in fails), fails)
        self.assertTrue(any(line.startswith("FAIL: design:") for line in fails), fails)

    def test_profile_defaults_to_latest_readiness_entry(self):
        self.record_ok("readiness", profile="fast")
        self.record_ok("test", "review")
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(r.stdout.startswith("OK: 3 stages at " + self.head()[:7]), r.stdout)

    def test_failed_and_nonzero_stages_fail(self):
        self.record("test", "ran", "1")
        self.record("review", "failed", None)
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)
        fails = self.fail_lines(r)
        self.assertTrue(any(line.startswith("FAIL: test:") for line in fails), fails)
        self.assertTrue(any(line.startswith("FAIL: review:") for line in fails), fails)

    def test_refused_readiness_can_never_pass(self):
        self.record("readiness", "ran", "1", "--profile", "standard")
        self.record_ok("test", "review")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertTrue(any(line.startswith("FAIL: readiness:") for line in self.fail_lines(r)))

    def test_skipped_with_reason_passes(self):
        self.record_ok("test")
        self.record("review", "skipped", None, "--reason", "reviewer unavailable")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_complete_standard_ledger_passes(self):
        self.record_ok("test", "review", *STANDARD_EXTRA)
        r = self.check("--profile", "standard")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(r.stdout.startswith("OK: 9 stages at " + self.head()[:7]), r.stdout)

    def test_complete_fast_ledger_passes(self):
        self.record_ok("test", "review")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(r.stdout.startswith("OK: 2 stages at " + self.head()[:7]), r.stdout)

    def test_missing_ledger_file_fails_every_required_stage(self):
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)
        fails = self.fail_lines(r)
        self.assertTrue(any(line.startswith("FAIL: test:") for line in fails), fails)
        self.assertTrue(any(line.startswith("FAIL: review:") for line in fails), fails)

    def test_corrupt_ledger_file_is_a_usage_error(self):
        self.ledger_path().parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path().write_text("{not json", encoding="utf-8")
        self.assertEqual(self.check("--profile", "fast").returncode, 2)
        self.assertEqual(self.record("test").returncode, 2)
        self.assertEqual(self.ledger_path().read_text(encoding="utf-8"), "{not json")

    def test_unknown_head_is_a_usage_error(self):
        self.record_ok("test", "review")
        for sha in (FAKE_SHA, "nope", "--all"):
            with self.subTest(head=sha):
                self.assertEqual(self.check("--profile", "fast", "--head", sha).returncode, 2)


class CheckFreshnessTests(RepoCase):
    def test_stale_stage_fails_after_a_code_change(self):
        self.record_ok("test", "review")
        self.commit("src/app.py", message="feat: change code")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)
        fails = self.fail_lines(r)
        self.assertTrue(any(line.startswith("FAIL: test:") and "stale" in line for line in fails),
                        fails)
        self.assertTrue(any(line.startswith("FAIL: review:") and "stale" in line for line in fails),
                        fails)

    def test_docs_only_change_keeps_a_stage_fresh(self):
        self.record_ok("test", "review")
        self.commit("docs/guide.md", message="docs: guide")
        self.commit("NOTES.md", message="docs: notes")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(r.stdout.startswith("OK: 2 stages at " + self.head()[:7]), r.stdout)

    def test_mixed_docs_and_code_change_is_stale(self):
        self.record_ok("test", "review")
        self.write("docs/guide.md", "new\n")
        self.write("src/app.py", "code\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "feat: docs and code")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_dirty_entries_fail(self):
        self.write("scratch.txt")
        self.record_ok("test", "review")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)
        fails = self.fail_lines(r)
        self.assertTrue(any(line.startswith("FAIL: test:") and "dirty" in line for line in fails),
                        fails)

    def test_commit_not_in_clone_fails_with_fetch_hint(self):
        self.record_ok("test", "review")
        body = self.render()
        body_file = Path(self._tmp.name) / "body.md"
        body_file.write_text(body, encoding="utf-8")
        other = make_repo(tempfile.mkdtemp(), message="unrelated history")
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        r = run(["check", "--profile", "fast", "--from-body", str(body_file),
                 "--head", git(other, "rev-parse", "HEAD")], other)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        original = self.head()
        self.assertTrue(any(
            line == f"FAIL: test: commit {original} not found; fetch full history (fetch-depth: 0)"
            for line in self.fail_lines(r)), r.stdout)


class CheckBodyTests(RepoCase):
    def pr_body(self):
        self.record_ok("test", "review")
        return self.render()

    def test_from_body_accepts_event_json(self):
        body = self.pr_body()
        event = Path(self._tmp.name) / "event.json"
        event.write_text(json.dumps({"pull_request": {"body": body, "head": {"sha": self.head()}}}),
                         encoding="utf-8")
        r = self.check("--profile", "fast", "--from-body", str(event))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("OK: 2 stages at " + self.head()[:7]), r.stdout)

    def test_from_body_accepts_raw_text(self):
        body = Path(self._tmp.name) / "body.md"
        body.write_text("## Summary\n\nDone.\n\n" + self.pr_body(), encoding="utf-8")
        r = self.check("--profile", "fast", "--from-body", str(body))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_body_without_ledger_line_fails(self):
        for name, text in (("raw", "No ledger here.\n"),
                           ("event", json.dumps({"pull_request": {"body": "No ledger here."}}))):
            with self.subTest(form=name):
                f = Path(self._tmp.name) / f"{name}.txt"
                f.write_text(text, encoding="utf-8")
                r = self.check("--profile", "fast", "--from-body", str(f))
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("FAIL: no sdd-ledger line in the PR body", r.stdout)

    def test_corrupt_ledger_line_is_a_usage_error(self):
        not_json = base64.b64encode(b"not json").decode()
        for line in ("<!-- sdd-ledger:v1:!!!notbase64 -->", f"<!-- sdd-ledger:v1:{not_json} -->"):
            with self.subTest(line=line):
                f = Path(self._tmp.name) / "corrupt.md"
                f.write_text(line + "\n", encoding="utf-8")
                r = self.check("--profile", "fast", "--from-body", str(f))
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


class SkippedEntryTests(RepoCase):
    """VI-3.5: skipped entries go through the same freshness and cleanliness checks."""

    def test_skipped_on_dirty_tree_fails_as_dirty(self):
        self.write("scratch.txt")
        self.record("test", "ran", "0")
        self.record("review", "skipped", None, "--reason", "no reviewer")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("FAIL: review: recorded on a dirty tree", self.fail_lines(r))

    def test_skipped_before_code_commit_fails_as_stale(self):
        self.record("test", "ran", "0")
        self.record("review", "skipped", None, "--reason", "no reviewer")
        self.commit("src/app.py", message="feat: code")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertTrue(any(line.startswith("FAIL: review:") and "stale" in line
                            for line in self.fail_lines(r)), r.stdout)

    def test_dirty_and_stale_reports_the_dirty_reason_only(self):
        self.write("scratch.txt")
        self.record_ok("test", "review")
        self.commit("src/app.py", message="feat: code")  # scratch.txt stays untracked
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)
        test_lines = [line for line in self.fail_lines(r) if line.startswith("FAIL: test:")]
        self.assertEqual(test_lines, ["FAIL: test: recorded on a dirty tree"])


class DocsRootTests(RepoCase):
    """VI-3.5: docs.root comes from --config; documentation is under it or Markdown at the root."""

    def setUp(self):
        super().setUp()
        self.commit("docs/a.md", "a\n", message="docs: seed")
        self.cfg_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.cfg_dir, ignore_errors=True)
        self.cfg = Path(self.cfg_dir) / "config.json"

    def set_docs_root(self, root):
        self.cfg.write_text(json.dumps({"docs": {"root": root}}), encoding="utf-8")

    def check_with_config(self):
        return self.check("--profile", "fast", "--config", str(self.cfg))

    def test_custom_docs_root_keeps_its_files_fresh(self):
        self.set_docs_root("handbook")
        self.record_ok("test", "review")
        self.commit("handbook/x.md", message="docs: handbook")
        r = self.check_with_config()
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_custom_docs_root_does_not_cover_docs_folder(self):
        self.set_docs_root("handbook")
        self.record_ok("test", "review")
        self.commit("docs/x.md", message="docs: docs folder")
        r = self.check_with_config()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertTrue(any("stale" in line for line in self.fail_lines(r)), r.stdout)

    def test_missing_config_means_docs(self):
        self.record_ok("test", "review")
        self.commit("docs/x.md", message="docs: x")
        self.assertEqual(self.check_with_config().returncode, 0)  # cfg file does not exist yet
        self.commit("handbook/y.md", message="docs: y")
        self.assertEqual(self.check_with_config().returncode, 1)

    def test_invalid_config_is_a_usage_error(self):
        self.cfg.write_text("{nope", encoding="utf-8")
        self.record_ok("test", "review")
        self.assertEqual(self.check_with_config().returncode, 2)

    def test_lookalike_paths_are_code(self):
        self.record_ok("test", "review")
        self.commit("docs2/x.py", message="feat: docs2")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.record_ok("test", "review")
        self.commit("src/README.md", message="feat: nested readme")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_rename_out_of_docs_is_a_code_change(self):
        self.record_ok("test", "review")
        (self.root / "src").mkdir()
        git(self.root, "mv", "docs/a.md", "src/a.md")
        git(self.root, "commit", "-q", "-m", "refactor: move doc into src")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertTrue(any("stale" in line for line in self.fail_lines(r)), r.stdout)


class HeadArgumentTests(RepoCase):
    """VI-3.5: --head checks the ledger against that commit, not HEAD."""

    def test_earlier_head_passes_where_later_head_fails(self):
        self.record_ok("test", "review")
        earlier = self.head()
        self.commit("src/app.py", message="feat: code")
        self.assertEqual(self.check("--profile", "fast").returncode, 1)
        r = self.check("--profile", "fast", "--head", earlier)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(r.stdout.startswith("OK: 2 stages at " + earlier[:7]), r.stdout)


class RenderFormTests(RepoCase):
    """VI-3.4: the table and the embedded payload list the latest entry per stage, in stage order."""

    def decode(self, out):
        return json.loads(base64.b64decode(EMBED.findall(out)[-1], validate=True))

    def test_payload_keys_and_order_follow_the_stage_list(self):
        self.record("review", "ran", "0")
        self.record("design", "failed", None)
        self.record("test", "ran", "0")
        out = self.render()
        payload = self.decode(out)
        self.assertEqual(set(payload), {"v", "e"})
        self.assertEqual(payload["v"], 1)
        self.assertEqual([row["s"] for row in payload["e"]], ["test", "design", "review"])
        for row in payload["e"]:
            self.assertEqual(set(row), {"s", "t", "x", "h", "d", "r", "p"})
        self.assertEqual(payload["e"][0], {"s": "test", "t": "ran", "x": 0, "h": self.head(),
                                           "d": False, "r": None, "p": None})
        self.assertEqual(payload["e"][1]["t"], "failed")

    def test_table_rows_follow_the_stage_list_and_show_failed(self):
        self.record("review", "ran", "0")
        self.record("design", "failed", None)
        self.record("test", "ran", "0")
        out = self.render()
        rows = [line for line in out.splitlines() if line.startswith("| ") and not line.startswith("| Stage")]
        self.assertEqual([row.split("|")[1].strip() for row in rows], ["test", "design", "review"])
        self.assertIn("| design | failed |", out)


class StoreAndLockTests(RepoCase):
    def test_store_appends_star_to_existing_gitignore(self):
        gi = self.root / ".review/.gitignore"
        gi.parent.mkdir(parents=True)
        gi.write_text("build/", encoding="utf-8")  # no trailing newline
        r = self.record("test", "ran", "0")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([line.strip() for line in gi.read_text(encoding="utf-8").splitlines()],
                         ["build/", "*"])

    def test_no_temporary_file_left_after_writes(self):
        self.record_ok("test", "review")
        leftovers = [p.name for p in (self.root / ".review").iterdir() if p.name.startswith(".ledger-")]
        self.assertEqual(leftovers, [])

    @unittest.skipIf(fcntl is None, "fcntl lock is POSIX only")
    def test_record_waits_for_the_lock_holder(self):
        review = self.root / ".review"
        review.mkdir(exist_ok=True)
        with open(review / "ledger.lock", "a+b") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            p = subprocess.Popen([sys.executable, str(SCRIPT), "record", "--stage", "test",
                                  "--status", "ran", "--exit", "0"], cwd=self.root,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            time.sleep(1.0)  # an unlocked writer would have finished by now
            self.assertIsNone(p.poll())
            self.assertFalse((review / "ledger.json").exists())
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        out, err = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 0, err)
        self.assertEqual([e["stage"] for e in self.ledger()["entries"]], ["test"])

    def test_twenty_concurrent_writers_keep_every_entry(self):
        procs = [subprocess.Popen([sys.executable, str(SCRIPT), "record", "--stage", "test",
                                   "--status", "ran", "--exit", str(i)], cwd=self.root,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for i in range(20)]
        for p in procs:
            _, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err)
        self.assertEqual(sorted(e["exit"] for e in self.ledger()["entries"]), list(range(20)))


class EffectiveProfileTests(RepoCase):
    """VI-3.5: the check uses the stronger of --profile and the latest readiness profile."""

    def record_readiness(self, profile):
        r = self.record("readiness", "ran", "0", "--profile", profile)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_explicit_fast_does_not_weaken_a_recorded_standard_run(self):
        self.record_readiness("standard")
        self.record_ok("test", "review", *STANDARD_EXTRA[1:])
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertTrue(any(line.startswith("FAIL: design:") for line in self.fail_lines(r)),
                        r.stdout)

    def test_recorded_fast_does_not_weaken_an_explicit_standard_check(self):
        self.record_readiness("fast")
        self.record_ok("test", "review", *STANDARD_EXTRA[1:])
        r = self.check("--profile", "standard")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertTrue(any(line.startswith("FAIL: design:") for line in self.fail_lines(r)),
                        r.stdout)

    def test_a_strict_body_from_before_0_35_0_is_checked_as_standard(self):
        self.record_readiness("standard")
        self.record_ok("test", "review", *STANDARD_EXTRA)
        payload = json.loads(base64.b64decode(EMBED.findall(self.render())[-1]))
        for row in payload["e"]:
            row["p"] = "strict" if row["s"] == "readiness" else None
        payload["e"].append(dict(payload["e"][1], s="mutation"))
        for rows, code in ((payload["e"], 0), ([r for r in payload["e"] if r["s"] != "design"], 1)):
            line = base64.b64encode(json.dumps({"v": 1, "e": rows}).encode()).decode()
            body = self.root / ".review/body.md"
            body.write_text(f"<!-- sdd-ledger:v1:{line} -->")
            r = self.check("--from-body", str(body), "--profile", "fast")
            self.assertEqual(r.returncode, code, r.stdout + r.stderr)

    def test_recorded_standard_with_explicit_standard_passes_when_complete(self):
        self.record_readiness("standard")
        self.record_ok("test", "review", *STANDARD_EXTRA)
        r = self.check("--profile", "standard")
        self.assertEqual(r.returncode, 0, r.stdout)


class PerTaskStageTests(RepoCase):
    """VI-3.5: tests-ran, critique, qa and explore run per task, so they are stale only when their
    commit is not an ancestor of the check's head, or when review is not fresh at that head."""

    ALL = ["test", "review", "design", "tests-ran", "tests-readonly", "critique", "qa", "explore", "proof"]

    def record_all_at_base(self, stages):
        self.record_ok(*stages)

    def test_per_task_stage_on_an_ancestor_passes_with_fresh_review(self):
        self.record_ok(*self.ALL)                  # every stage at the base commit
        self.commit("src/app.py", message="feat: code")
        self.record_ok("test", "review", "design", "tests-readonly", "proof")  # final stages at the new head
        r = self.check("--profile", "standard")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertTrue(r.stdout.startswith("OK: 9 stages at " + self.head()[:7]), r.stdout)

    def test_per_task_stage_on_a_non_ancestor_fails_as_stale(self):
        base_branch = git(self.root, "rev-parse", "--abbrev-ref", "HEAD")
        self.record_ok("test", "review", "design", "proof")
        git(self.root, "checkout", "-q", "-b", "side")
        side = self.commit("side.py", message="feat: side branch")
        self.record("critique", "ran", "0")          # recorded on the side branch
        git(self.root, "checkout", "-q", base_branch)
        self.commit("src/app.py", message="feat: main code")
        self.record_ok("test", "review", "design", "proof", "tests-ran", "qa", "explore")
        r = self.check("--profile", "standard")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertTrue(any(line.startswith("FAIL: critique: stale") and side[:7] in line
                            for line in self.fail_lines(r)), r.stdout)

    def test_stale_review_makes_a_per_task_stage_stale(self):
        self.record_ok(*self.ALL)
        self.commit("src/app.py", message="feat: code")
        self.record_ok("test", "design", "proof")  # review left at the base commit
        r = self.check("--profile", "standard")
        self.assertEqual(r.returncode, 1, r.stdout)
        head7 = self.head()[:7]
        self.assertIn(f"FAIL: critique: stale: review is not fresh at {head7}", self.fail_lines(r))
        self.assertTrue(any(line.startswith("FAIL: review: stale") for line in self.fail_lines(r)),
                        r.stdout)

    def test_fast_profile_keeps_the_normal_rule(self):
        self.record_ok("test")                       # test at the base commit
        self.commit("src/app.py", message="feat: code")
        self.record("review", "ran", "0")            # review fresh at HEAD
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual([l for l in self.fail_lines(r) if l.startswith("FAIL: test:")],
                         [l for l in self.fail_lines(r) if l.startswith("FAIL: test: stale")])
        self.assertFalse(any(l.startswith("FAIL: review:") for l in self.fail_lines(r)), r.stdout)

    def test_fast_profile_passes_docs_only_change(self):
        self.record_ok("test")
        self.commit("docs/guide.md", message="docs: guide")
        self.record("review", "ran", "0")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 0, r.stdout)


class NonAsciiPathTests(RepoCase):
    """VI-3.5: documentation is matched on the real path, not git's C-quoted form."""

    def test_non_ascii_docs_file_is_documentation(self):
        self.commit("docs/r\u00e9sum\u00e9.md", "a\n", message="docs: seed")
        self.record_ok("test", "review")
        self.commit("docs/r\u00e9sum\u00e9.md", "b\n", message="docs: edit")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_non_ascii_code_file_is_still_code(self):
        self.record_ok("test", "review")
        self.commit("src/caf\u00e9.py", message="feat: code")
        r = self.check("--profile", "fast")
        self.assertEqual(r.returncode, 1, r.stdout)


class MalformedPayloadTests(RepoCase):
    """A decoded PR-body payload with a wrong-typed or unknown field is a usage error (exit 2),
    never a traceback."""

    def payload_body(self, **override):
        row = {"s": "test", "t": "ran", "x": 0, "h": self.head(), "d": False, "r": None, "p": None}
        row.update(override)
        review = {"s": "review", "t": "ran", "x": 0, "h": self.head(), "d": False, "r": None,
                  "p": None}
        encoded = base64.b64encode(json.dumps({"v": 1, "e": [row, review]},
                                              separators=(",", ":")).encode("utf-8")).decode()
        return f"## Verification\n\n<!-- sdd-ledger:v1:{encoded} -->\n"

    def run_body(self, body):
        f = Path(self._tmp.name) / "payload.md"
        f.write_text(body, encoding="utf-8")
        return self.check("--profile", "fast", "--from-body", str(f))

    def test_well_formed_payload_passes(self):
        r = self.run_body(self.payload_body())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_wrong_or_unknown_fields_are_usage_errors(self):
        bad = {
            "profile list": {"p": ["fast"]},
            "profile object": {"p": {"name": "fast"}},
            "profile unknown": {"p": "turbo"},
            "status list": {"t": ["ran"]},
            "status unknown": {"t": "maybe"},
            "exit string": {"x": "0"},
            "exit bool": {"x": True},
            "head list": {"h": ["abc"]},
            "dirty string": {"d": "no"},
            "reason list": {"r": ["why"]},
            "stage number": {"s": 3},
        }
        for name, override in bad.items():
            with self.subTest(case=name):
                r = self.run_body(self.payload_body(**override))
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertNotIn("Traceback", r.stderr)


class ScriptTests(RepoCase):
    def test_script_has_python_shebang_and_docstring_with_exit_codes(self):
        self.assertTrue(SCRIPT.read_text(encoding="utf-8").startswith("#!/usr/bin/env python3"))
        doc = ast.get_docstring(ast.parse(SCRIPT.read_text(encoding="utf-8"))) or ""
        for word in ("record", "render", "check", "Usage", "Exit"):
            self.assertIn(word, doc)

    def test_imports_only_standard_library(self):
        names = getattr(sys, "stdlib_module_names", None)
        if names is None:
            self.skipTest("sys.stdlib_module_names needs Python 3.10+")
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                modules.add(node.module.split(".")[0])
        for m in modules:
            with self.subTest(module=m):
                self.assertIn(m, names)


if __name__ == "__main__":
    unittest.main()
