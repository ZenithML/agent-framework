"""Guard the pre-PR verification contract: config schema, create-pr Step 2 and the shared Risk block.

Spec: docs/specs/pre-pr-verification/design.md. Skills are executed by a model, so these tests
pin the contract text (order, caps, rules, template sections) the way tests/test_refactoring.py does.
"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/sdd"
SCHEMA = PLUGIN / "config/config.schema.json"


def raw(name):
    return (PLUGIN / f"skills/{name}/SKILL.md").read_text()


def collapsed(text):
    return " ".join(text.split())


def section(text, heading):
    """From one heading to the next Step or Rules heading (template code blocks may hold "## " lines)."""
    start = text.index(heading)
    ends = [i for i in (text.find("\n## Step ", start + 1), text.find("\n## Rules", start + 1)) if i != -1]
    return text[start:min(ends) if ends else len(text)]


class CreatePrTests(unittest.TestCase):
    def setUp(self):
        self.raw = raw("create-pr")
        self.text = collapsed(self.raw)

    def test_usage_line_has_no_verify_and_no_wait(self):
        self.assertIn("/sdd:create-pr [title] [--no-verify <reason>] [--no-wait]", self.text)

    def test_steps_are_in_order_and_renumbered(self):
        heads = ["## Step 1: Verify state", "## Step 2: Verify before push", "## Step 3: Push",
                 "## Step 4: Infer title", "## Step 5: Build PR body", "## Step 6: Create or update PR",
                 "## Step 7: Screenshots", "## Step 8: Finalize the PR before stopping",
                 "## Step 9: Watch CI and review feedback"]
        positions = [self.raw.index(h) for h in heads]
        self.assertEqual(positions, sorted(positions))
        for old in ["Steps 3–4", "Unless Step 8 says"]:
            self.assertNotIn(old, self.text)
        self.assertIn("Steps 4–5", self.text)
        self.assertIn("Unless Step 9 says to skip it", self.text)
        self.assertIn("screenshot requirement in Step 7", self.text)

    def test_verify_runs_before_push_in_order_2a_to_2d(self):
        step2 = section(self.raw, "## Step 2: Verify before push")
        self.assertNotIn("—", step2)
        order = [step2.index(f"**2{x}") for x in "abcd"]
        self.assertEqual(order, sorted(order))
        self.assertLess(order[0], self.raw.index("## Step 3: Push"))

    def test_self_review_reuse_rules(self):
        t = collapsed(section(self.raw, "## Step 2: Verify before push"))
        for needle in [
            "`.review/findings.json` when its `head` is HEAD",
            "git merge-base --is-ancestor <head> HEAD",
            "git diff --name-only <head> HEAD",
            "under `docs.root`, default `docs/`",
            "gate-review.py .review/findings.json --final",
            "Verdict `revise`",
            "cp .review/findings.json .review/pass1.json",
            "/sdd:review-diff --verify",
            "gate-review.py .review/findings.json --previous .review/pass1.json --final",
            "stop and ask",
            "Medium and low findings go to Review notes",
            "The review is not repeated after later fix commits",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, t)

    def test_checks_reuse_evidence_only_at_head_on_a_clean_tree(self):
        t = collapsed(section(self.raw, "## Step 2: Verify before push"))
        for needle in [
            "Reuse `.review/evidence/pre-pr.json` only when its `git.sha` is HEAD and `git.dirty` is false",
            "python3 ${CLAUDE_PLUGIN_ROOT}/scripts/evidence.py snapshot --label pre-pr --only typecheck,lint,test,build,verify",
            "a timeout is exit 124, a failure",
            "Skipped checks are reported as skipped.",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, t)

    def test_run_the_change_names_verify_skill_then_command_then_screenshot(self):
        t = collapsed(section(self.raw, "## Step 2: Verify before push"))
        for needle in [".claude/skills/verify/SKILL.md", ".agents/skills/verify/SKILL.md",
                       "`commands.verify` is set", "screenshot step for a UI change",
                       ".review/evidence/run.md", "Nothing runnable: say why."]:
            with self.subTest(needle=needle):
                self.assertIn(needle, t)
        first = [t.index(x) for x in [".claude/skills/verify/SKILL.md", "`commands.verify` is set",
                                      "screenshot step for a UI change"]]
        self.assertEqual(first, sorted(first))

    def test_fix_budget_is_three_rounds_shared_and_red_never_pushed(self):
        t = collapsed(section(self.raw, "## Step 2: Verify before push"))
        for needle in [
            "At most three such rounds in total for the step",
            "new full `pre-pr` snapshot",
            "do not push",
            "Verification skipped",
            "Never edit, skip or disable a test or check configuration",
            "never re-run a failing check without a change in between",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, t)

    def test_opting_out_needs_a_reason(self):
        t = collapsed(section(self.raw, "## Step 2: Verify before push"))
        self.assertIn("`--no-verify <reason>` skips 2a to 2d", t)
        self.assertIn("Testing says \"Verification skipped: <reason>\"", t)
        self.assertIn("With no reason, ask for one.", t)

    def test_push_never_forces_and_stops_on_rejection(self):
        push = collapsed(section(self.raw, "## Step 3: Push"))
        self.assertIn("A rejected push", push)
        self.assertIn("Never force-push", push)

    def test_testing_comes_from_evidence(self):
        body = collapsed(section(self.raw, "## Step 5: Build PR body"))
        for needle in ["pre-pr.json", "run.md", "findings.json", "even when a description was supplied",
                       "is replaced"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_risk_section_and_tier_rule(self):
        body = collapsed(section(self.raw, "## Step 5: Build PR body"))
        self.assertIn("## Risk", self.raw)
        for needle in ["`high`", "`medium`", "`low`", "`review.sensitivePaths`", "fnmatch",
                       "**How to undo:**", "**Written by:**"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_watch_ci_caps_rounds_and_never_reruns_to_green(self):
        t = collapsed(section(self.raw, "## Step 9: Watch CI and review feedback"))
        for needle in ["at most three fix rounds", "A failing test is fixed or reported",
                       "never re-run to green", "infrastructure failure (no test ran)", "re-run once"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, t)

    def test_rules_gain_verify_rules(self):
        rules = collapsed(section(self.raw, "## Rules"))
        self.assertIn("Never push with a red check unless the user said so.", rules)
        self.assertIn("Never report the change as working without the steps run and what was seen.", rules)


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.schema = json.loads(SCHEMA.read_text())
        self.props = self.schema["properties"]

    def test_commands_verify_is_a_string_described_as_verify_cmd(self):
        verify = self.props["commands"]["properties"]["verify"]
        self.assertEqual(verify["type"], "string")
        self.assertIn("<VERIFY_CMD>", verify["description"])

    def test_review_sensitive_paths_is_an_array_of_strings(self):
        review = self.props["review"]
        self.assertEqual(review["type"], "object")
        paths = review["properties"]["sensitivePaths"]
        self.assertEqual(paths["type"], "array")
        self.assertEqual(paths["items"], {"type": "string"})

    def test_unknown_review_keys_are_refused(self):
        self.assertIs(self.props["review"]["additionalProperties"], False)
        self.assertIs(self.schema["additionalProperties"], False)


if __name__ == "__main__":
    unittest.main()
