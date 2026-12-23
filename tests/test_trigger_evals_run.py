"""scripts/trigger_evals_run.py: the trigger-eval sets become a plugin-eval suite.

The run itself calls a model, so it is not exercised here; what is checked is
the suite it writes (one case per query, the right grader bound for each
label) and the command it would run, with a stub `claude` on PATH.
"""

import importlib.util
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("trigger_evals_run", ROOT / "scripts" / "trigger_evals_run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)


class TriggerEvalSuite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.plugin = Path(self.tmp.name) / "plug"
        ev = self.plugin / "skills" / "review-pr" / "evaluations"
        ev.mkdir(parents=True)
        (ev / "trigger-evals.json").write_text(json.dumps([
            {"query": "Review PR 12, it's 'urgent'", "should_trigger": True},
            {"query": "Review my local diff", "should_trigger": False, "routes_to": "review-diff"},
        ]))

    def tearDown(self):
        self.tmp.cleanup()

    def cases(self):
        return sorted(p.parent for p in (self.plugin / run.EVAL_DIR).rglob("prompt.md"))

    def test_one_case_per_query_with_the_right_bound(self):
        self.assertEqual(run.main(["--plugin", str(self.plugin)]), 0)
        pos, neg = self.cases()
        self.assertIn("-pos-", pos.name)
        self.assertIn("-neg-", neg.name)
        self.assertIn("Review PR 12, it's 'urgent'", (pos / "prompt.md").read_text())
        self.assertIn("tags: [trigger, skill-review-pr, positive]", (pos / "prompt.md").read_text())
        g_pos = (pos / "graders" / "triggers.md").read_text()
        g_neg = (neg / "graders" / "stays-quiet.md").read_text()
        self.assertIn("type: tool_used", g_pos)
        self.assertIn("min: 1", g_pos)
        self.assertNotIn("max:", g_pos)
        self.assertIn("max: 0", g_neg)

    def test_regex_matches_bare_and_namespaced_skill_only(self):
        import re
        rx = re.compile(run.skill_regex("review-pr"))
        self.assertTrue(rx.search('{"skill": "review-pr"}'))
        self.assertTrue(rx.search('{"skill":"sdd:review-pr"}'))
        self.assertFalse(rx.search('{"skill": "sdd:review-pr-extra"}'))
        self.assertFalse(rx.search('{"skill": "review-diff"}'))

    def test_rebuild_replaces_the_old_suite(self):
        stale = self.plugin / run.EVAL_DIR / "gone" / "old"
        stale.mkdir(parents=True)
        run.main(["--plugin", str(self.plugin)])
        self.assertFalse(stale.exists())

    def test_rebuild_preserves_previous_results(self):
        result = self.plugin / run.EVAL_DIR / "results" / "previous.json"
        result.parent.mkdir(parents=True)
        result.write_text("evidence")
        run.main(["--plugin", str(self.plugin)])
        self.assertEqual(result.read_text(), "evidence")

    def test_output_file_is_rejected_without_deletion(self):
        output = self.plugin / run.EVAL_DIR
        output.write_text("keep this file")
        self.assertEqual(run.main(["--plugin", str(self.plugin)]), 2)
        self.assertEqual(output.read_text(), "keep this file")

    def test_output_symlink_is_rejected_without_mutating_target(self):
        target = Path(self.tmp.name) / "other-directory"
        target.mkdir()
        sentinel = target / "keep.txt"
        sentinel.write_text("keep this file")
        (self.plugin / run.EVAL_DIR).symlink_to(target, target_is_directory=True)
        self.assertEqual(run.main(["--plugin", str(self.plugin)]), 2)
        self.assertEqual(sentinel.read_text(), "keep this file")

    def test_skill_filter_with_no_match_exits_2(self):
        self.assertEqual(run.main(["--plugin", str(self.plugin), "--skill", "nope"]), 2)

    def test_run_invokes_plugin_eval_with_no_baseline(self):
        bindir = Path(self.tmp.name) / "bin"
        bindir.mkdir()
        log = Path(self.tmp.name) / "args"
        stub = bindir / "claude"
        stub.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{log}'\n")
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
        old = os.environ["PATH"]
        os.environ["PATH"] = f"{bindir}{os.pathsep}{old}"
        try:
            rc = run.main(["--plugin", str(self.plugin), "--run", "--model", "sonnet", "--runs", "5"])
        finally:
            os.environ["PATH"] = old
        self.assertEqual(rc, 0)
        args = log.read_text().split("\n")
        self.assertEqual(args[:4], ["plugin", "eval", str(self.plugin), "--eval-dir"])
        for flag, value in (("--eval-dir", run.EVAL_DIR), ("--ablation", "none"), ("--runs", "5"),
                            ("--threshold", "0.5"), ("--model", "sonnet")):
            self.assertEqual(args[args.index(flag) + 1], value)
        self.assertIn("--no-publish", args)


if __name__ == "__main__":
    unittest.main()
