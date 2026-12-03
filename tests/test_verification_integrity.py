"""Guard the verification-integrity pipeline text: readiness, test gates, ledger, second opinion, escapes.

Spec: docs/specs/verification-integrity/design.md (Pipeline text) and requirements.md (VI-1.8, VI-2.8,
VI-3.9, VI-4.4, VI-4.8, VI-5.7, and the VI-3.5 per-task freshness rule). Skills are executed by a
model, so these tests pin the contract text the way tests/test_pre_pr_verification.py does. Every
test reads a named section and checks anchored text inside it, not a substring of the whole file.
"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/sdd"
RUNBOOK = PLUGIN / "standards/ship-runbook.md"
PUBLISHER = PLUGIN / "agents/publisher.md"
PR_TEMPLATE = ROOT / ".github/pull_request_template.md"

# The one rule for the PR Verification section. create-pr and the publisher must both carry it.
SHARED_VERIFICATION_RULE = (
    "The Verification section is the readiness `--md` table, then the `ledger.py render` output, both pasted "
    "unchanged. The readiness table goes under the Verification heading, before the render output. Both are "
    "rebuilt on every push: run `gate-readiness.py --md`, then `ledger.py render`."
)

STAGES = ["readiness", "design", "boundaries", "tests-ran", "tests-listed", "tests-readonly", "mutation",
          "critique", "qa", "explore", "proof", "test", "lint", "review", "review-second",
          "known-failures", "pre-pr"]

VI_SCRIPTS = {
    "gate-readiness": set(),
    "gate-tests": {"ran", "listed", "known", "readonly"},
    "ledger": {"record", "render", "check"},
    "second-opinion": {"run"},
    "escapes": set(),
    "evidence": {"snapshot", "compare"},
}


def read(path):
    return path.read_text()


def flat(text):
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


def section(text, start, end):
    """Text from the heading `start` up to (not including) the heading or marker `end`."""
    i = text.index(start)
    return text[i:text.index(end, i + len(start))]


def template_section(text):
    """The Testing to Review notes span of a PR description template."""
    i = text.index("## Testing")
    return text[i:text.index("## Review notes", i)]


def ledger_record(stage):
    """A whole `ledger.py record ... --stage <stage>` command: `tests-ran` does not satisfy `test`."""
    return re.compile(r"ledger\.py record --stage " + re.escape(stage) + r"(?![\w-])")


class RunbookStageZeroAndLedgerTests(unittest.TestCase):
    def setUp(self):
        self.raw = read(RUNBOOK)

    def test_stage_zero_is_before_stage_one_with_its_commands(self):
        self.assertLess(self.raw.index("## Stage 0: Readiness"), self.raw.index("## Stage 1: Spec"))
        stage0 = flat(section(self.raw, "## Stage 0: Readiness", "## Stage 1: Spec"))
        for needle in [
            "python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-readiness.py --profile <profile>",
            "ledger.py record --stage readiness --status ran --exit <code> --profile <profile>",
            "On exit 1, strict refuses a required gate that is inert (`test` or `mutation`): stop and tell the user "
            "which key to set",
            "Exit 2 is a setup problem (unreadable config, unknown profile): stop and escalate",
            "`--status failed --exit 2 --reason \"<message>\"`",
            "gate-readiness.py --profile <profile> --md",
            "goes under the Verification heading of the PR description",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, stage0)

    def test_pipeline_diagram_names_readiness_test_gates_and_refresh(self):
        pipeline = flat(section(self.raw, "## Pipeline", "## Profiles"))
        for needle in ["Stage 0: Readiness → gate-readiness.py", "Test Gates → gate-tests.py ran, listed",
                       "Ledger Refresh → re-run at the final HEAD; ledger.py check"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, pipeline)

    def test_profiles_table_has_readiness_test_gate_readonly_and_refresh_rows(self):
        profiles = section(self.raw, "## Profiles", "## Stage 1: Spec")
        for row in ["| 0 Readiness | yes | yes | yes, refuses an inert test or mutation gate |",
                    "| Test gates (`ran`, `listed`) | after the executor | after each executor task | after each executor task |",
                    "| Readonly gate | - | - | after each Defender and kill-mutant commit |",
                    "| Ledger refresh and check | yes | yes | yes |"]:
            with self.subTest(row=row):
                self.assertIn(row, profiles)

    def test_ledger_section_records_each_stage_as_a_whole_command(self):
        ledger = flat(section(self.raw, "## Ledger", "## State Machine"))
        for stage in STAGES:
            with self.subTest(stage=stage):
                self.assertRegex(ledger, ledger_record(stage))
        self.assertIn("Every gate and stage is either ran (with its exit code) or skipped (with a reason)", ledger)

    def test_verdict_mapping_and_exit_two_rule_in_ledger_section(self):
        ledger = flat(section(self.raw, "## Ledger", "## State Machine"))
        for needle in [
            "A PASS (or an exit 0 gate) is `--status ran --exit 0`.",
            "A REVISE or FAIL that is still there after the retry budget, or an escalation, is "
            "`--status failed --reason \"<verdict and the open issue>\"`.",
            "Exit 2 from a gate script is a usage or setup problem",
            "never a red test",
            "never on a dirty tree",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, ledger)

    def test_rules_keep_existing_rules_and_add_exit_two(self):
        rules = flat(section(self.raw, "## Rules", "## Spec gate"))
        for needle in [
            "Specs always come first",
            "TDD is embedded in executor",
            "Tester is adversarial",
            "CI must pass before reporting DONE",
            "Gate scripts decide what a script can decide; a failing gate is fixed at its source, never skipped or edited",
            "A gate script's exit 2 is a setup problem: stop and escalate; it is never a red test",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, rules)

    def test_state_machine_rows_for_readiness_test_gates_readonly_and_refresh(self):
        machine = flat(section(self.raw, "## State Machine", "## Context Engineering Rules"))
        for needle in [
            "READINESS → exit 0 → SPEC (fast: IMPLEMENTATION)",
            "READINESS → exit 1 → ESCALATION (strict refusal; no Stage 1)",
            "READINESS → exit 2 → ESCALATION (setup problem)",
            "TEST_GATES → exit 1 (cycle < 2) → IMPLEMENTATION(task N, retry)",
            "TEST_GATES → exit 1 (cycle == 2) → ESCALATION",
            "TEST_GATES → exit 2 → ESCALATION (setup problem)",
            "READONLY (strict) → exit 1 (cycle < 2) → IMPLEMENTATION(task N, retry)",
            "READONLY (strict) → exit 2 → ESCALATION (setup problem)",
            "LEDGER_REFRESH → check exit 0 → PUBLISHING",
            "LEDGER_REFRESH → check exit 1 or 2 → ESCALATION (do not publish)",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, machine)


class RunbookTestGateTests(unittest.TestCase):
    def setUp(self):
        self.raw = read(RUNBOOK)

    def test_test_gates_run_on_every_task_and_record_tests_ran(self):
        gates = flat(section(self.raw, "**Test gates (after each executor task).**", "**Boundary gate (when"))
        for needle in [
            "evidence.py snapshot --label before-<task> --only test",
            "gate-tests.py ran --before .review/evidence/before-<task>.json",
            "Run it on every task, including one that adds no test files: with no `--added` it prints "
            "`OK: no test files added`.",
            "ledger.py record --stage tests-ran --status ran --exit 0",
            "Send it back to the executor like a red test (max 2 cycles)",
            "Exit 2 is a setup problem: escalate",
            "gate-tests.py listed",
            "ledger.py record --stage tests-listed --status ran --exit <code>",
            "`--reason \"test.suiteList is not set\"`",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, gates)

    def test_known_failures_rule_records_test_skipped_and_known_failures_ran(self):
        known = flat(section(self.raw, "**Known failures.**", "### 3a. Prosecutor"))
        for needle in [
            "A red `<TEST_CMD>` (in Stage 3, Stage 4c, the Ledger refresh or `create-pr`) lets the run continue "
            "only when every failing test is known.",
            "gate-tests.py known --failing <names>",
            "When it exits 0, the suite is red only on known failures",
            "ledger.py record --stage test --status skipped --reason \"red only on known failures; see known-failures\"",
            "ledger.py record --stage known-failures --status ran --exit 0",
            "names each tolerated failure with its owner and `expires`",
            "Exit 1 means at least one failure is unknown",
            "Exit 2 is a setup problem: stop and escalate",
            "Never edit the known-failures file to get green.",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, known)

    def test_readonly_gate_under_strict(self):
        readonly = flat(section(self.raw, "**Readonly gate (`strict`).**", "### 3c. Mutation"))
        for needle in [
            "Run it after each Defender and kill-mutant commit (3c), from the repo root",
            "gate-tests.py readonly --tests-commit <Prosecutor commit>",
            "ledger.py record --stage tests-readonly --status ran --exit 0",
            "exit 1 goes back to the executor once, then escalate",
            "Exit 2 means the commit is not an ancestor of HEAD or git failed: stop and escalate",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, readonly)

    def test_design_gate_records_after_its_commit(self):
        design = flat(section(self.raw, "### Design Gate", "## Stage 3: Implement"))
        self.assertIn("Commit design.md and tasks.md once the gate passes. Then record the design gate at that commit with "
                      "`ledger.py record --stage design --status ran --exit 0`", design)

    def test_stage_4c_second_opinion_and_review_records(self):
        stage4c = flat(section(self.raw, "## Stage 4c: Review", "## Ledger refresh"))
        for needle in [
            "Under `strict`, run `/sdd:review-diff --second-opinion` instead",
            "records `review-second` (`ledger.py record --stage review-second`) as ran or skipped with the printed reason, or as failed on exit 2",
            "`ledger.py record --stage review --status ran --exit <code>` on exit 0",
            "python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-review.py .review/findings.json --previous .review/pass1.json --final",
            "Record `review` again with this gate's exit code, so the latest `review` entry is the final verdict.",
            "go to the Ledger refresh, then Stage 5",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, stage4c)
        self.assertLess(stage4c.index("--second-opinion"), stage4c.index("gate-review.py .review/findings.json"))

    def test_ledger_refresh_runs_before_publish(self):
        refresh = flat(section(self.raw, "## Ledger refresh", "## Stage 5: Publish"))
        for needle in [
            "Runs after the last fix commit of Stage 4c, or straight after Stage 4c when there was none, and before Stage 5.",
            "The per-task stages (`tests-ran`, `critique`, `qa`, `explore`) stay as recorded",
            "1. `readiness`: run `gate-readiness.py --profile <profile>` and record it.",
            "2. `design`, `boundaries`, `mutation`, `proof` and `lint`",
            "3. `tests-listed` and `tests-readonly` (strict)",
            "4. `test`: run `<TEST_CMD>` at HEAD and record it",
            "5. `review`: if a code commit came after the last `review` record, the review is stale",
            "ledger.py check --profile <profile>",
            "Any other exit stops the run",
            "do not publish",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, refresh)

    def test_existing_stage_three_text_is_kept(self):
        stage3 = flat(section(self.raw, "## Stage 3: Implement", "### 3a. Prosecutor"))
        self.assertIn("**Boundary gate (when `boundaries` is set).** After each task's tests pass, run", stage3)
        self.assertIn("Under `fast`, after the executor commits, run `<TEST_CMD>` yourself.", stage3)


class ShipSkillTests(unittest.TestCase):
    def test_strict_stops_before_stage_one_on_readiness_refusal(self):
        text = flat(skill("ship"))
        self.assertIn("Under `strict`, a `gate-readiness.py` exit 1 (an inert test or mutation gate) stops the run "
                      "before Stage 1", text)


class CreatePrVerificationTests(unittest.TestCase):
    def setUp(self):
        self.raw = skill("create-pr")
        self.step2 = flat(section(self.raw, "## Step 2: Verify before push", "## Step 3: Push"))
        self.step5 = flat(section(self.raw, "## Step 5: Build PR body", "## Step 6: Create or update PR"))

    def test_step2_records_each_check_as_a_whole_command(self):
        for stage in ["review", "test", "lint", "pre-pr"]:
            with self.subTest(stage=stage):
                self.assertRegex(self.step2, ledger_record(stage))
        self.assertIn("`--no-verify <reason>` records `review`, `test`, `lint` and `pre-pr` as skipped with that reason",
                      self.step2)
        self.assertNotIn("—", self.step2)

    def test_2d_known_failures_records_test_skipped_and_known_failures_ran(self):
        self.assertIn("`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-tests.py known --failing <names>` exits 0", self.step2)
        self.assertIn("ledger.py record --stage test --status skipped --reason \"red only on known failures; see known-failures\"",
                      self.step2)
        self.assertIn("ledger.py record --stage known-failures --status ran --exit 0", self.step2)
        self.assertIn("with its owner and `expires`", self.step2)
        self.assertNotIn("with the exit code they had", self.step2)
        self.assertIn("A reused result is recorded as ran with exit 0 only when it passed at this HEAD", self.step2)

    def test_step5_has_the_shared_verification_rule(self):
        self.assertIn(SHARED_VERIFICATION_RULE, self.step5)
        self.assertIn("Always include the section, even when the render says `No verification recorded.`", self.step5)

    def test_default_template_has_verification_after_testing(self):
        self.assertIn("## Verification", template_section(self.raw))
        self.assertLess(self.raw.index("## Verification"), self.raw.index("## Review notes"))


class PublisherVerificationTests(unittest.TestCase):
    def setUp(self):
        self.raw = read(PUBLISHER)
        self.text = flat(self.raw)

    def test_description_template_has_verification_after_testing(self):
        self.assertIn("## Verification", template_section(self.raw))

    def test_publisher_carries_the_same_shared_rule(self):
        self.assertIn(SHARED_VERIFICATION_RULE, self.text)

    def test_fill_table_names_the_stage_zero_table_then_render(self):
        self.assertIn("| Verification | the readiness `--md` table from Stage 0, then the `ledger.py render` output; "
                      "the rule is below |", self.raw)


class ReviewDiffSecondOpinionTests(unittest.TestCase):
    def setUp(self):
        self.raw = skill("review-diff")
        self.text = flat(self.raw)

    def test_usage_has_second_opinion_flag(self):
        self.assertIn("**Usage:** `/sdd:review-diff [--base <ref>] [--verify] [--second-opinion]`", self.text)
        self.assertIn("The second opinion runs under `strict` or with `--second-opinion`", self.text)

    def test_step4b_second_opinion_records_each_outcome(self):
        step = flat(section(self.raw, "## Step 4b: Second opinion", "## Step 5: Report"))
        for needle in [
            "python3 ${CLAUDE_PLUGIN_ROOT}/scripts/second-opinion.py run --base <base>",
            "Record `review-second` as ran or skipped with the printed reason:",
            "ledger.py record --stage review-second --status ran --exit 0",
            "ledger.py record --stage review-second --status skipped --reason \"<reason>\"",
            "An unset command prints `SKIPPED: review.secondOpinion.command is not set`.",
            "Exit 2 is any usage or setup error (a missing or invalid findings file, bad config, a git failure): "
            "stop and report it, record `--status failed --exit 2 --reason \"<message>\"`, and do not go on to Step 5.",
            "`gate-review.py` runs as before.",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, step)


class CodifyEscapesTests(unittest.TestCase):
    def setUp(self):
        self.raw = skill("codify")
        self.text = flat(self.raw)

    def test_usage_line_has_escapes_mode(self):
        self.assertIn('/sdd:codify "<correction>" | --recall [--since N] [--report-only] [--autonomous] | '
                      '--escapes [--since N]', self.text)

    def test_escapes_mode_runs_script_and_shows_report(self):
        step = flat(section(self.raw, "## Step 10: Escapes", "## Constraints"))
        for needle in [
            "python3 ${CLAUDE_PLUGIN_ROOT}/scripts/escapes.py --since N",
            "`.review/codify/escapes.md`",
            "as with `--recall` (Step 9)",
            "`--report-only` stops after the report: nothing is codified.",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, step)
        self.assertIn("| `--escapes [--since N]` | Trace", self.text)

    def test_frontmatter_version_and_changelog_bumped(self):
        fm = frontmatter("codify")
        self.assertEqual(fm["version"], "1.1.0")
        self.assertEqual(fm["updated"], "2026-12-03")
        self.assertIn("1.1.0 — ", fm["changelog"])


class SddInitVerificationTests(unittest.TestCase):
    def setUp(self):
        self.raw = skill("sdd-init")

    def test_readiness_printed_as_the_last_step(self):
        step10 = flat(self.raw[self.raw.index("## Step 10: Readiness"):])
        self.assertIn("python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-readiness.py --profile <default>", step10)
        self.assertGreater(self.raw.index("## Step 10: Readiness"), self.raw.index("## Step 9: Commit"))

    def test_default_pr_template_has_verification_after_testing(self):
        section_text = template_section(self.raw)
        self.assertIn("## Verification", section_text)
        self.assertIn("`ledger.py render`", section_text)


class RepoTemplateTests(unittest.TestCase):
    def test_repo_pr_template_has_verification_after_testing(self):
        raw = read(PR_TEMPLATE)
        self.assertIn("## Verification", template_section(raw))
        self.assertIn("`ledger.py render`", template_section(raw))


class FlagDriftTests(unittest.TestCase):
    """Every `scripts/<name>.py` command quoted in the runbook or a skill must match the script's argparse."""

    CORPUS = [RUNBOOK, PUBLISHER] + sorted((PLUGIN / "skills").glob("*/SKILL.md"))
    PATTERN = re.compile(r"(?<![\w-])(" + "|".join(sorted(VI_SCRIPTS)) + r")\.py((?:[ \t]+[^\s`]+)*)")

    @classmethod
    def _help(cls, name, sub=None):
        args = [sys.executable, str(PLUGIN / "scripts" / f"{name}.py")] + ([sub] if sub else []) + ["--help"]
        done = subprocess.run(args, capture_output=True, text=True, cwd=str(ROOT))
        return done.returncode, done.stdout

    def _commands(self):
        found = []
        for path in self.CORPUS:
            for lineno, line in enumerate(read(path).splitlines(), 1):
                for m in self.PATTERN.finditer(line):
                    found.append((path.relative_to(ROOT).as_posix(), lineno, m.group(1), m.group(2).split()))
        return found

    def test_every_quoted_command_uses_a_real_subcommand_and_flags(self):
        commands = self._commands()
        self.assertGreater(len(commands), 20, "the corpus should quote the VI scripts; check the pattern")
        problems = []
        for path, lineno, name, tokens in commands:
            where = f"{path}:{lineno} {name}.py"
            subs = VI_SCRIPTS[name]
            sub = None
            if not tokens:
                continue  # a bare mention of the script names no command
            if subs:
                first = tokens[0].rstrip(",;:.")
                if first not in subs:
                    problems.append(f"{where}: subcommand {first!r} is not one of {sorted(subs)}")
                    continue
                sub, tokens = first, tokens[1:]
            code, out = self._help(name, sub)
            if code != 0:
                problems.append(f"{where}: `--help` for {sub or 'the script'} exits {code}")
                continue
            for tok in tokens:
                flag = re.sub(r"[.,;:)`\]]+$", "", tok.lstrip("[(").split("=")[0])
                if flag.startswith("--") and flag not in out:
                    problems.append(f"{where}: flag {flag} is not in its argparse help")
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
