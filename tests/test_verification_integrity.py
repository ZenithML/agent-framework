"""Guard the verification-integrity pipeline text: readiness, test gates, ledger, second opinion, escapes.

Spec: docs/specs/verification-integrity/design.md (Pipeline text) and requirements.md (VI-1.8, VI-2.8,
VI-3.9, VI-4.4, VI-4.8, VI-5.7). Skills are executed by a model, so these tests pin the contract text
the way tests/test_pre_pr_verification.py does.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/sdd"
RUNBOOK = PLUGIN / "standards/ship-runbook.md"
PR_TEMPLATE = ROOT / ".github/pull_request_template.md"


def read(path):
    return path.read_text()


def collapsed(text):
    return " ".join(text.split())


def skill(name):
    return read(PLUGIN / f"skills/{name}/SKILL.md")


def frontmatter(name):
    lines = skill(name).splitlines()
    end = lines.index("---", 1)
    keys, current = {}, None
    for line in lines[1:end]:
        m = re.match(r"^([a-z_]+):\s*(.*)$", line)
        if m:
            current = m.group(1)
            value = m.group(2).strip()
            keys[current] = "" if value in (">", "|", ">-", "|-") else value
        elif current and line.startswith(" "):
            keys[current] = (keys[current] + " " + line.strip()).strip()
    return keys


def block(text, start, end=None):
    """From the heading `start` to the heading `end` (or the next '## ' heading)."""
    i = text.index(start)
    if end is not None:
        return text[i:text.index(end, i + 1)]
    nxt = re.search(r"\n## ", text[i + 1:])
    return text[i:i + 1 + nxt.start()] if nxt else text[i:]


def template_block(text):
    """The Testing to Review notes span of a PR description template."""
    i = text.index("## Testing")
    return text[i:text.index("## Review notes", i)]


class RunbookReadinessTests(unittest.TestCase):
    def setUp(self):
        self.raw = read(RUNBOOK)
        self.text = collapsed(self.raw)

    def test_stage_zero_readiness_runs_before_stage_one(self):
        self.assertLess(self.raw.index("## Stage 0: Readiness"), self.raw.index("## Stage 1: Spec"))
        stage0 = collapsed(block(self.raw, "## Stage 0: Readiness", "## Stage 1: Spec"))
        for needle in [
            "python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-readiness.py --profile <profile>",
            "ledger.py record --stage readiness --status ran --exit <code> --profile <profile>",
            "exit 1",
            "stop and tell the user",
            "`--md` table",
            "publisher",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, stage0)

    def test_pipeline_diagram_names_readiness_and_test_gates(self):
        pipeline = collapsed(block(self.raw, "## Pipeline", "## Profiles"))
        self.assertIn("Stage 0: Readiness → gate-readiness.py", pipeline)
        self.assertIn("gate-tests.py ran, listed", pipeline)
        self.assertIn("gate-tests.py readonly", pipeline)

    def test_profiles_table_has_readiness_and_gate_rows(self):
        profiles = block(self.raw, "## Profiles", "## Stage 1: Spec")
        self.assertIn("| 0 Readiness | yes | yes | yes, refuses an inert test or mutation gate |", profiles)
        self.assertIn("| Test gates (`ran`, `listed`) | after the executor | after each executor task | after each executor task |", profiles)
        self.assertIn("| Readonly gate | - | - | after each Defender and kill-mutant commit |", profiles)

    def test_ledger_section_lists_the_stage_each_step_records(self):
        self.assertIn("## Ledger", self.raw)
        ledger = collapsed(block(self.raw, "## Ledger", "## State Machine"))
        for stage in ["readiness", "design", "boundaries", "tests-ran", "tests-listed", "tests-readonly",
                      "mutation", "critique", "qa", "explore", "proof", "test", "lint", "review",
                      "review-second", "known-failures", "pre-pr"]:
            with self.subTest(stage=stage):
                self.assertIn(f"--stage {stage}", ledger)
        self.assertIn("ran or skipped with a reason", ledger)


class RunbookTestGateTests(unittest.TestCase):
    def setUp(self):
        self.raw = read(RUNBOOK)
        self.text = collapsed(self.raw)

    def test_test_gates_follow_each_executor_task(self):
        stage3 = collapsed(block(self.raw, "## Stage 3: Implement", "### 3a."))
        for needle in [
            "evidence.py snapshot --label before-<task> --only test",
            "evidence.py snapshot --label after-<task> --only test",
            "gate-tests.py ran --before .review/evidence/before-<task>.json "
            "--after .review/evidence/after-<task>.json --added <test files>",
            "when `test.suiteList` is set",
            "gate-tests.py listed",
            "exit 1 goes back to the executor",
            "max 2 cycles",
            "--stage tests-ran",
            "--stage tests-listed",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, stage3)

    def test_readonly_gate_under_strict_after_defender_and_kill_mutant(self):
        self.assertIn("gate-tests.py readonly --tests-commit <Prosecutor commit>", self.text)
        self.assertIn("after each Defender and kill-mutant commit", self.text)
        self.assertIn("--stage tests-readonly", self.text)
        self.assertIn("exit 1 goes back to the executor once, then escalate", self.text)

    def test_known_failures_rule(self):
        self.assertIn("gate-tests.py known --failing <names>", self.text)
        self.assertIn("continues only when", self.text)
        self.assertIn("exits 0", self.text)
        self.assertIn("--stage known-failures", self.text)
        self.assertIn("names each tolerated failure with its owner and `expires`", self.text)

    def test_review_second_opinion_under_strict(self):
        stage4c = collapsed(block(self.raw, "## Stage 4c: Review", "## Stage 5: Publish"))
        self.assertIn("Under `strict`, run `/sdd:review-diff --second-opinion`", stage4c)
        self.assertIn("--stage review-second", stage4c)
        self.assertLess(stage4c.index("--second-opinion"), stage4c.index("gate-review.py .review/findings.json"))

    def test_state_machine_has_readiness_test_and_readonly_rows(self):
        machine = collapsed(block(self.raw, "## State Machine", "## Context Engineering Rules"))
        for needle in [
            "READINESS → exit 0",
            "READINESS → exit 1 → ESCALATION",
            "TEST_GATES → exit 1 (cycle < 2)",
            "TEST_GATES → exit 1 (cycle == 2) → ESCALATION",
            "READONLY (strict) → exit 1 (cycle < 2)",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, machine)

    def test_context_rules_name_the_gate_retry_receiver(self):
        context = collapsed(block(self.raw, "## Context Engineering Rules", "## Rules"))
        self.assertIn("| executor (gate retry) | the failing gate's `FAIL:` lines", context)
        self.assertIn("Prosecutor reasoning", context)

    def test_existing_rules_are_kept(self):
        for needle in [
            "Specs always come first",
            "TDD is embedded in executor",
            "Tester is adversarial",
            "CI must pass before reporting DONE",
            "Gate scripts decide what a script can decide; a failing gate is fixed at its source, never skipped or edited",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, self.text)


class ShipSkillTests(unittest.TestCase):
    def test_strict_stops_before_stage_one_on_readiness_refusal(self):
        text = collapsed(skill("ship"))
        self.assertIn("a `gate-readiness.py` exit 1 (an inert test or mutation gate) stops the run before Stage 1", text)
        self.assertIn("`strict`", text)


class CreatePrVerificationTests(unittest.TestCase):
    def setUp(self):
        self.raw = skill("create-pr")
        self.text = collapsed(self.raw)
        self.step2 = collapsed(block(self.raw, "## Step 2: Verify before push", "## Step 3: Push"))

    def test_step2_records_review_test_lint_and_pre_pr(self):
        self.assertIn("ledger.py record --stage review --status ran --exit <code>", self.step2)
        for stage in ["review", "test", "lint", "pre-pr"]:
            with self.subTest(stage=stage):
                self.assertIn(f"--stage {stage}", self.step2)
        self.assertIn("--status skipped --reason", self.step2)
        self.assertNotIn("—", self.step2)

    def test_2d_applies_known_failures_rule(self):
        self.assertIn("gate-tests.py known --failing <names>", self.step2)
        self.assertIn("continues only on exit 0", self.step2)
        self.assertIn("owner and `expires`", self.step2)

    def test_no_verify_records_skipped_stages_with_reason(self):
        self.assertIn("`--no-verify <reason>` records `review`, `test`, `lint` and `pre-pr` as skipped", self.step2)

    def test_step5_adds_verification_section_from_render(self):
        step5 = collapsed(block(self.raw, "## Step 5: Build PR body", "## Step 6: Create or update PR"))
        self.assertIn("## Verification", step5)
        self.assertIn("python3 ${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py render", step5)
        self.assertIn("replace the Verification section on every later push", step5)

    def test_default_template_has_verification_after_testing(self):
        self.assertIn("## Verification", template_block(self.raw))
        self.assertLess(self.raw.index("## Verification"), self.raw.index("## Review notes"))


class PublisherVerificationTests(unittest.TestCase):
    def setUp(self):
        self.raw = read(PLUGIN / "agents/publisher.md")
        self.text = collapsed(self.raw)

    def test_description_has_verification_from_render_refreshed_on_push(self):
        self.assertIn("## Verification", template_block(self.raw))
        self.assertIn("python3 ${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py render", self.text)
        self.assertIn("refreshed on every push", self.text)

    def test_readiness_table_from_stage_zero_sits_under_verification(self):
        self.assertIn("the readiness `--md` table from Stage 0 goes under the Verification heading", self.text)


class ReviewDiffSecondOpinionTests(unittest.TestCase):
    def setUp(self):
        self.raw = skill("review-diff")
        self.text = collapsed(self.raw)

    def test_usage_has_second_opinion_flag(self):
        self.assertIn("**Usage:** `/sdd:review-diff [--base <ref>] [--verify] [--second-opinion]`", self.text)

    def test_second_opinion_runs_after_own_pass_then_gate_review(self):
        self.assertIn("`--second-opinion`", self.text)
        self.assertIn("under `strict` or with `--second-opinion`", self.text)
        self.assertIn("python3 ${CLAUDE_PLUGIN_ROOT}/scripts/second-opinion.py run --base <base>", self.text)
        self.assertIn("--stage review-second", self.text)
        self.assertIn("ran or skipped with the printed reason", self.text)
        self.assertIn("gate-review.py", self.text)


class CodifyEscapesTests(unittest.TestCase):
    def setUp(self):
        self.text = collapsed(skill("codify"))
        self.raw = skill("codify")

    def test_usage_line_has_escapes_mode(self):
        self.assertIn('/sdd:codify "<correction>" | --recall [--since N] [--report-only] [--autonomous] | --escapes [--since N]', self.text)

    def test_escapes_mode_runs_script_and_shows_report(self):
        step = collapsed(block(self.raw, "## Step 10: Escapes", "## Constraints"))
        self.assertIn("python3 ${CLAUDE_PLUGIN_ROOT}/scripts/escapes.py --since N", step)
        self.assertIn(".review/codify/escapes.md", step)
        self.assertIn("as with `--recall`", step)
        self.assertIn("`--report-only` stops after the report", step)
        self.assertIn("| `--escapes [--since N]` |", self.text)
        self.assertIn("| `--escapes [--since N]` | Trace", self.text)

    def test_frontmatter_version_and_changelog_bumped(self):
        fm = frontmatter("codify")
        self.assertEqual(fm["version"], "1.1.0")
        self.assertEqual(fm["updated"], "2026-12-03")
        self.assertIn("1.1.0 — ", fm["changelog"])


class SddInitVerificationTests(unittest.TestCase):
    def setUp(self):
        self.raw = skill("sdd-init")
        self.text = collapsed(self.raw)

    def test_readiness_printed_at_the_end(self):
        step10 = collapsed(block(self.raw, "## Step 10: Readiness"))
        self.assertIn("python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-readiness.py --profile <default>", step10)
        self.assertGreater(self.raw.index("## Step 10: Readiness"), self.raw.index("## Step 9: Commit"))

    def test_default_pr_template_has_verification_after_testing(self):
        self.assertIn("## Verification", template_block(self.raw))
        self.assertIn("ledger.py render", self.text)


class RepoTemplateTests(unittest.TestCase):
    def test_repo_pr_template_has_verification_after_testing(self):
        raw = read(PR_TEMPLATE)
        self.assertIn("## Verification", template_block(raw))
        self.assertIn("ledger.py render", collapsed(raw))


if __name__ == "__main__":
    unittest.main()
