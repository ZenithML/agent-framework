"""Guard the pre-PR verification contract: config schema, create-pr Step 2 and the shared Risk block.

Spec: docs/specs/pre-pr-verification/design.md. Skills are executed by a model, so these tests
pin the contract text (order, caps, rules, template sections) the way tests/test_refactoring.py does.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/sdd"
SCHEMA = PLUGIN / "config/config.schema.json"
RUNBOOK = PLUGIN / "standards/ship-runbook.md"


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
        self.assertIn("/sdd:create-pr [title] [--tests affected|full] [--no-verify <reason>] [--no-wait]", self.text)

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
            "then `gate-review.py .review/findings.json` and read its verdict",
            "goes to the orchestrator, which routes it to the executor",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, t)

    def test_checks_reuse_evidence_only_at_head_on_a_clean_tree(self):
        t = collapsed(section(self.raw, "## Step 2: Verify before push"))
        for needle in [
            "Reuse `.review/evidence/pre-pr.json` only when its `git.sha` is HEAD and `git.dirty` is false",
            "python3 ${CLAUDE_PLUGIN_ROOT}/scripts/evidence.py snapshot --label pre-pr --only typecheck,build,verify --touched origin/<base-branch>",
            "scripts/evidence.py lint --base origin/<base-branch>` once",
            "scripts/evidence.py tests --base origin/<base-branch>`",
            "reuses a run that passed at this code",
            "`--scope full` or `--scope affected` when the user asked for it",
            "Never ask which",
            "Never judge style yourself and never install a linter or a git hook.",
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
        first = [t.index(x) for x in [".claude/skills/verify/SKILL.md", "`<verify.cli> up`",
                                      "`commands.verify` is set", "screenshot step for a UI change"]]
        self.assertEqual(first, sorted(first))

    def test_fix_budget_is_three_rounds_shared_and_red_never_pushed(self):
        t = collapsed(section(self.raw, "## Step 2: Verify before push"))
        for needle in [
            "At most three such rounds in total for the step",
            "run the checks of 2b again",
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
        for needle in ["`high`", "`medium`", "`low`", "`review.sensitivePaths`", "detect.py sensitive",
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


class RiskBlockAndCiTests(unittest.TestCase):
    RISK = re.compile(r"## Risk\n\n\*\*Tier:\*\*[^\n]*\n\*\*How to undo:\*\*[^\n]*\n\*\*Written by:\*\*[^\n]*")
    FILES = {
        "create-pr": PLUGIN / "skills/create-pr/SKILL.md",
        "publisher": PLUGIN / "agents/publisher.md",
        "sdd-init": PLUGIN / "skills/sdd-init/SKILL.md",
        "repo template": ROOT / ".github/pull_request_template.md",
    }

    def test_risk_block_is_identical_in_all_four_places(self):
        blocks = {}
        for name, path in self.FILES.items():
            with self.subTest(file=name):
                m = self.RISK.search(path.read_text())
                self.assertIsNotNone(m, f"no Risk block in {path}")
                blocks[name] = m.group(0)
        self.assertEqual(len(set(blocks.values())), 1, blocks)

    def test_publisher_testing_is_filled_by_create_pr(self):
        t = collapsed(self.FILES["publisher"].read_text())
        self.assertIn("filled by `/create-pr` from the pre-PR evidence", t)
        self.assertIn("the publisher supplies the QA Scenarios in `design.md` that were exercised and the exploratory QA report", t)

    def test_publisher_fill_table_has_risk(self):
        self.assertIn("| Risk |", self.FILES["publisher"].read_text())

    def test_publisher_ci_failures_are_code_or_infrastructure(self):
        t = collapsed(self.FILES["publisher"].read_text())
        for needle in ["infrastructure failure (no test ran", "re-run once", "A failing test, build error or lint error is a code issue",
                       "At most three CI_FAIL fix rounds per PR", "same definition of a round as create-pr Step 9",
                       "never re-run to green"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, t)
        self.assertNotIn("infra/flake", t)

    def test_runbook_state_machine_caps_code_rounds_and_reruns_infrastructure_once(self):
        t = collapsed(RUNBOOK.read_text())
        for needle in ["CI_FAIL (code, round < 3) → IMPLEMENTATION(fix) → PUBLISHING",
                       "CI_FAIL (code, round = 3) → ESCALATION",
                       "CI_FAIL (infrastructure) → re-run once → DONE | ESCALATION"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, t)

    def test_runbook_stage5_reuses_findings_and_checks_final_head(self):
        t = collapsed(RUNBOOK.read_text())
        self.assertIn("create-pr reuses the Stage 4c findings", t)
        self.assertIn("runs the checks once at the final HEAD", t)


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
