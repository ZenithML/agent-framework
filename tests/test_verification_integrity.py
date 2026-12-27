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
    "The Verification section is the `ledger.py render` output, pasted unchanged and rebuilt on every push. It "
    "says in one line what was checked and names only what a reader should know; the full table is folded."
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
    "evidence": {"snapshot", "compare", "lint"},
    "detect": {"show", "sensitive"},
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
            "a WARN is something to tell the user now, a SKIP needs nothing. It does not go into the PR.",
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
                    "| Readonly gate | - | after each code commit of a task | after each Defender and kill-mutant commit |",
                    "| Ledger refresh and check | yes | yes | yes |"]:
            with self.subTest(row=row):
                self.assertIn(row, profiles)

    def test_ledger_section_records_each_stage_as_a_whole_command(self):
        ledger = flat(section(self.raw, "## Ledger", "## State Machine"))
        for stage in STAGES:
            with self.subTest(stage=stage):
                if stage == "lint":  # the linter's own command records it
                    self.assertIn("scripts/evidence.py lint", ledger)
                    continue
                self.assertRegex(ledger, ledger_record(stage))
        self.assertIn("ran (with its exit code) or skipped (with a reason)", ledger)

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
            "READONLY (standard, strict) → exit 1 (cycle < 2) → IMPLEMENTATION(task N, retry)",
            "READONLY (standard, strict) → exit 2 → ESCALATION (setup problem)",
            "LEDGER_REFRESH → check exit 0 → PUBLISHING",
            "→ CI_FAIL (code, round < 3) fix committed → LEDGER_REFRESH → PUBLISHING",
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
            "evidence.py snapshot --label after-<task> --test-files <test files>",
            "gate-tests.py ran --files .review/evidence/after-<task>.json --added <test files>",
            "evidence.py snapshot --label before-<task> --only test",
            "gate-tests.py ran --before .review/evidence/before-<task>.json",
            "Run the `ran` check on every task. For one that adds no test files, "
            "`gate-tests.py ran --added` prints `OK: no test files added`.",
            "ledger.py record --stage tests-ran --status ran --exit 0",
            "Send it back to the executor like a red test (max 2 cycles)",
            "Exit 2 is a setup problem: escalate",
            "gate-tests.py listed",
            "ledger.py record --stage tests-listed --status ran --exit <code>",
            "When it is not set, record nothing.",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, gates)

    def test_a_suite_left_to_ci_is_recorded_as_such_and_waits_for_ci(self):
        rule = flat(section(self.raw, "**CI decides.**", "### 3a. Prosecutor"))
        create_pr = flat((ROOT / "plugins/sdd/skills/create-pr/SKILL.md").read_text(encoding="utf-8"))
        record = ('ledger.py record --stage test --status skipped --reason '
                  '"CI decides: <why>; passed here: <what ran>"')
        for text in (rule, create_pr):
            self.assertIn(record, text)
            self.assertIn("finished only when CI's full suite is green", text)
        self.assertIn("Where CI does not run the whole suite this rule does not apply.", rule)

    def test_optional_checks_that_are_off_get_no_ledger_entry(self):
        ledger = flat(section(self.raw, "## Ledger\n", "| Step | Record |"))
        self.assertIn("gets no entry: `lint`, `boundaries`, `tests-listed`, `mutation` (except under `strict`) "
                      "and `review-second`", ledger)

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

    def test_readonly_gate_under_standard_and_strict(self):
        readonly = flat(section(self.raw, "**Readonly gate (`standard` and `strict`).**", "**Boundary gate (when"))
        for needle in [
            "Under `standard` one executor writes the tests and the code, so take it from git, not from the handoff",
            "use `START` itself: the tests that existed before the task are still protected",
            "after each executor commit that follows the tests commit (code, Defender, kill-mutant and fix-cycle commits)",
            "gate-tests.py readonly --tests-commit <tests commit of this task> --all-tests",
            "Never add a commit the implementing executor made to get past the gate.",
            "pass them to the Code Critique",
            "A modification that only adds lines passes, so a kill-mutant test or a regression test appended later passes",
            "Record it as `ledger.py record --stage tests-readonly --status ran --exit 0` on exit 0",
            "send the `FAIL:` lines back to the executor once, to restore the tests and fix the code, then escalate",
            "Exit 2 means a commit is not an ancestor of HEAD or git failed: stop and escalate",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, readonly)

    def test_design_gate_records_after_its_commit(self):
        design = flat(section(self.raw, "### Design Gate", "## Stage 3: Implement"))
        self.assertIn("Commit design.md once the gate passes; tasks.md is not committed (it stays a local, ignored working file). "
                      "Then record the design gate at that commit with "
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
            "The second opinion runs on the audit pass only, never on pass 2.",
            "Run `/sdd:review-diff --verify` (no `--second-opinion`: the second opinion runs on the audit pass only)",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, stage4c)
        self.assertLess(stage4c.index("--second-opinion"), stage4c.index("gate-review.py .review/findings.json"))

    def test_ledger_refresh_runs_before_publish(self):
        refresh = flat(section(self.raw, "## Ledger refresh", "## Stage 5: Publish"))
        for needle in [
            "Runs after the last fix commit of Stage 4c, or straight after Stage 4c when there was none, and before Stage 5.",
            "It runs again after any later code commit: a create-pr 2d fix or a CI_FAIL fix",
            "The per-task stages (`tests-ran`, `critique`, `qa`, `explore`) stay as recorded",
            "1. `readiness`: run `gate-readiness.py --profile <profile>` and record it.",
            "2. `lint`: run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/evidence.py lint`",
            "`design`, `boundaries`, `mutation` and `proof`",
            "3. `tests-listed` and `tests-readonly` (standard, strict)",
            "`gate-tests.py readonly --tests-commit C1 --tests-commit C2 ... --all-tests` with the first task's `START` and every tests commit of the run",
            "Appended regression tests pass this check.",
            "4. `test`: run `<TEST_CMD>` at HEAD and record it",
            "5. `review`: if a code commit came after the last `review` record, the review is stale.",
            "`gate-review.py` accepts only an audit pass as `--previous`",
            "Run `/sdd:review-diff --verify` (no `--second-opinion`)",
            "and record `review` at the new HEAD with that gate's exit code",
            "6. Run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py check --profile <profile>` from the repo root.",
            "Any other exit stops the run",
            "and do not publish.",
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
        for stage in ["review", "test", "pre-pr"]:
            with self.subTest(stage=stage):
                self.assertRegex(self.step2, ledger_record(stage))
        self.assertIn("(`evidence.py lint` records `lint` itself)", self.step2)
        self.assertIn("`--no-verify <reason>` records `review`, `test` and `pre-pr` as skipped with that reason",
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

    def test_fill_table_names_the_render_output(self):
        self.assertIn("| Verification | the `ledger.py render` output; "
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
            "`SKIPPED: review.secondOpinion.command is not set` is the exception: record nothing.",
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


class StageFiveCiFailTests(unittest.TestCase):
    def test_code_fix_after_refresh_reruns_the_refresh_before_push(self):
        publish = flat(section(read(RUNBOOK), "## Stage 5: Publish", "## Ledger\n"))
        for needle in [
            "**If CI_FAIL (code issue):** route to executor for fixes. A fix is a code commit after the Ledger refresh, "
            "so before the push the Ledger refresh runs again",
            "its step 5 runs the verification pass on the fix and re-records `review` at the new HEAD",
            "then `ledger.py check --profile <profile>`, and only then the publish stage is re-run and pushes",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, publish)


class ReviewDiffAuditOnlyTests(unittest.TestCase):
    def test_second_opinion_is_audit_pass_only(self):
        raw = skill("review-diff")
        text = flat(raw)
        self.assertIn("It runs on the audit pass only: a `--verify` pass does not run it, and the script prints "
                      "`SKIPPED: second opinion runs on the audit pass only` for a verification file.", text)
        step = flat(section(raw, "## Step 4b: Second opinion", "## Step 5: Report"))
        self.assertIn("when the second opinion is on and the pass is `audit`. A `--verify` pass skips it", step)


class CreatePrPushAndFixTests(unittest.TestCase):
    def setUp(self):
        self.raw = skill("create-pr")

    def test_step3_rewrites_body_before_push_on_update(self):
        step3 = flat(section(self.raw, "## Step 3: Push", "## Step 4: Infer title"))
        for needle in [
            "On an update (a PR already exists for the branch), rewrite the PR body before `git push`, not after",
            "Then push, so the `synchronize` event carries the current ledger.",
            "A new PR gets its body in Step 6, and its `opened` event carries that body.",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, step3)

    def test_2d_fix_redoes_records_and_keeps_the_pinned_review_sentence(self):
        step2 = flat(section(self.raw, "## Step 2: Verify before push", "## Step 3: Push"))
        for needle in [
            "The review is not repeated after later fix commits in this step; Review notes name them.",
            "**After a fix.** A fix commit from 2a to 2d is a code commit after the records above",
            "Run `/sdd:review-diff --verify` on the fix, then `gate-review.py .review/findings.json --previous .review/pass1.json --final`",
            "This verification pass does not repeat the review.",
            "Run the 2b snapshot and `evidence.py lint` again and record `test` and `pre-pr` at the new HEAD.",
            "ends with `ledger.py check --profile <profile>`",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, step2)

    def test_step5_rebuilds_on_update_before_push(self):
        step5 = flat(section(self.raw, "## Step 5: Build PR body", "## Step 6: Create or update PR"))
        self.assertIn("On an update, Step 3 rebuilds it before the push, and the Step 6 update carries them.", step5)


class PublisherFixRoundTests(unittest.TestCase):
    def test_publisher_rewrites_before_push_and_reruns_refresh_after_fix(self):
        raw = read(PUBLISHER)
        step4 = flat(section(raw, "### 4. Run `/create-pr` with the description", "### 5. Monitor CI"))
        self.assertIn("On an update it rewrites the Verification section before the push (its Step 3), so the "
                      "`synchronize` event carries the current ledger.", step4)
        step6 = flat(section(raw, "### 6. Handle CI result", "## Handoff"))
        self.assertIn("After the fix, the ship runbook's Ledger refresh runs again before the push, so CI's ledger "
                      "check sees the new HEAD.", step6)


class DocsCiTests(unittest.TestCase):
    """docs/advanced-configuration.md must name the trigger types and the failure messages ledger.py prints."""

    DOCS = ROOT / "docs/advanced-configuration.md"
    LEDGER = PLUGIN / "scripts/ledger.py"
    MESSAGES = [
        "no sdd-ledger line in the PR body",
        "missing: no entry recorded",
        "failed (exit",
        "ran with no exit code",
        "skipped without a reason",
        "recorded on a dirty tree",
        "no commit recorded",
        "not found; fetch full history (fetch-depth: 0)",
        "stale: recorded at",
        "not an ancestor of",
        "stale: review is not fresh at",
        "is not documentation-only",
        "unknown status",
    ]

    def test_ci_trigger_lists_all_four_types_with_the_reason(self):
        ci = flat(section(read(self.DOCS), "### Consumer CI: the ledger check", "A plugin install has no"))
        for needle in [
            "types: [opened, synchronize, reopened, edited]",
            "The job runs on `pull_request` with these four types, not the defaults.",
            "`create-pr` rewrites the body before an update push",
            "A body rewrite that is not a push fires `edited`.",
            "The default types (`opened`, `synchronize`, `reopened`) leave out `edited`",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, ci)
        self.assertNotIn("default types are enough", flat(read(self.DOCS)))

    def test_failure_table_matches_the_messages_ledger_prints(self):
        table = flat(section(read(self.DOCS), "| Message (printed as", "Required stages come from the profile."))
        source = read(self.LEDGER)
        for message in self.MESSAGES:
            with self.subTest(message=message):
                self.assertIn(message, source)
                self.assertIn(message, table)


if __name__ == "__main__":
    unittest.main()
