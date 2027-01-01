# Pre-PR Verification — Design

**Status:** Approved
**Last Updated:** 2026-12-02

## Decision

Add one step to `create-pr`, **Step 2: Verify before push**, between "Verify state" and "Push".
It runs, in order: self-review (the existing `/sdd:review-diff` plus `gate-review.py`), checks
(through the existing `evidence.py`), and running the change, with one shared fix budget. The PR body gains a **Risk**
section and fills Testing from the recorded evidence. Step 8 and the publisher get a three-round
cap and a no-rerun rule for failing tests. Two optional config keys: `commands.verify` and
`review.sensitivePaths`. `evidence.py` learns one more check name, `verify`.

The engine stays in the skill text plus two existing scripts; no new script, agent or skill.

### Alternatives considered

| Option | Why not |
|---|---|
| A new `/sdd:verify` skill that `create-pr` calls | A repository's own `verify` skill is the project-specific part; a generic one adds a name to learn and still has to defer to the repo. The three parts fit in one create-pr step |
| Run the raw commands and let the agent write the results | The Testing section would still be a claim; `evidence.py` already records command, exit, duration, counts and the output tail per check |
| Always re-run review-diff and checks, even inside `/sdd:ship` | Ship already ran them; the docs checkpoint commit from `/prepare-docs` moves HEAD without touching code. The ancestor-plus-docs-only rule reuses them safely |
| Auto-skip verification for docs-only branches | In this repository and others, skills and prompts are Markdown and are the product; an explicit `--no-verify` with a stated reason is safer |
| Keep "re-run once" for flaky CI | A test that passes on re-run hides nondeterminism and teaches the loop to retry rather than fix; only infrastructure failures (no test ran) are re-run |

## Architecture

### `plugins/sdd/skills/create-pr/SKILL.md`

- **Usage:** `/sdd:create-pr [title] [--no-verify <reason>] [--no-wait]`.
- **Step 1: Verify state** unchanged (it already aborts on uncommitted changes, so the tree is
  clean from here on).
- **Step 2: Verify before push** (new), in this order:
  - **2a Self-review.** Reuse `.review/findings.json` when its `head` is HEAD, or is an ancestor
    (`git merge-base --is-ancestor <head> HEAD`) with only documentation changed since
    (`git diff --name-only <head> HEAD` lists only files under `docs.root`, default `docs/`, or
    Markdown at the repository root; Markdown elsewhere is not documentation here, because skills
    and prompts are Markdown and are the product), and `gate-review.py .review/findings.json
    --final` passes. Otherwise run `/sdd:review-diff`, then `gate-review.py`. Verdict `revise`:
    `cp .review/findings.json .review/pass1.json`, fix each high test-first and commit, then
    `/sdd:review-diff --verify` and `gate-review.py .review/findings.json --previous
    .review/pass1.json --final`; still failing, stop and ask. Medium and low go to Review notes.
    The review is not repeated after later fix commits in this step; Review notes name them.
  - **2b Checks.** Reuse `.review/evidence/pre-pr.json` only when its `git.sha` is HEAD and
    `git.dirty` is false. Otherwise
    `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/evidence.py snapshot --label pre-pr --only typecheck,build,verify`, `evidence.py lint` and `evidence.py tests`.
    The snapshot exits 0 whenever the commands ran; read each check's `pass` / `FAIL (exit N)`
    line (a timeout is exit 124, a failure). Skipped checks are reported as skipped.
  - **2c Run the change.** First of: the repository verify skill (`.claude/skills/verify/SKILL.md`
    or `.agents/skills/verify/SKILL.md`); `verify.cli` from `/sdd:verify-kit` (`up`, the Drive
    invocation of each feature-map row whose Code the diff touches, `down`); the `verify` check from 2b when `commands.verify` is set;
    the screenshot step for a UI change; otherwise run the changed command, request or function
    once as a user would. Write the steps and what was seen to `.review/evidence/run.md`. Nothing
    runnable: say why. When a verify skill exists and `commands.verify` also fails in 2b, the
    failing check is handled as a failing check in 2d.
  - **2d Fix budget.** A failing check in 2b or a defect seen in 2c is fixed (test-first for a
    defect), committed, and followed by a new full `pre-pr` snapshot (2b) and, if the fix touched
    what 2c ran, a new run. At most three such rounds in total for the step. When they are used up
    and something is still red: do not push; tell the user the failing check or defect, the output
    tail and what was tried; open the PR only on the user's say-so, with that Testing line
    unticked and naming the failure. Never edit, skip or disable a test or check configuration to
    get green, and never re-run a failing check without a change in between.
  - **`--no-verify <reason>`** skips 2a to 2d; Testing says "Verification skipped: <reason>". With
    no reason, ask for one.
- **Step 3 Push** and **Step 4 Infer title** are the old Steps 2 and 3. A rejected push (the
  remote branch moved) stops and asks; never force-push.
- **Step 5 Build PR body**: the default template gains `## Risk`; Testing gains lines for the run
  and the self-review. Testing lines come from the final `pre-pr.json`, `run.md` and
  `findings.json` even when a description was supplied; a supplied claim the evidence contradicts
  is replaced.
- **Steps 6 to 9** are the old Steps 5 to 8. Step 9 (watch CI and feedback): at most three fix
  rounds for the PR (a round is one push answering what is open), then stop and report; a failing
  test is fixed or reported, never re-run to green; an infrastructure failure (no test ran) may
  be re-run once.
- **Rules** gain: no push with a red check unless the user said so; never report the change as
  working without the steps run and what was seen.

How these skills are tested: a skill is executed by a model, so `tests/test_pre_pr_verification.py`
guards the contract text (order of steps, caps, rules, template sections, the shared Risk block)
the way `tests/test_refactoring.py` does for its skills, and the QA Scenarios exercise behaviour
in a scratch repository. `evidence.py` and the schema are tested as code.

Risk tier rule (one place, the Build PR body step; the publisher and `sdd-init` template carry
the same section):

| Tier | When |
|---|---|
| `high` | a file changed since the merge base matches a `review.sensitivePaths` glob (`fnmatch`, `**` crosses directories), or the change touches auth, payments, secrets, data migrations, CI or release config, or deletes data |
| `medium` | any other change to behaviour |
| `low` | docs, tests only, copy, or an additive change behind a flag that is off by default |

The section:

```markdown
## Risk

**Tier:** <low | medium | high>: <one-line reason>
**How to undo:** <revert this PR | turn off <flag> | <migration down step>>
**Written by:** <agent (prompted by <person>) | person | both>
```

### `plugins/sdd/agents/publisher.md`

- Default template and its fill table gain Risk (source: design.md decisions plus the diff and
  `review.sensitivePaths`).
- Testing: "filled by `/create-pr` from the pre-PR evidence"; the publisher still supplies the QA
  scenarios exercised and the exploratory QA report.
- Step 6: "infra/flake" becomes "infrastructure failure (no test ran: runner or job lost, stuck
  or cancelled, registry unreachable; GitHub Actions or GitLab CI)" re-run once; a failing test is
  a code issue. At most three CI_FAIL fix rounds per PR, then escalate (same definition of a round
  as create-pr Step 9).

### `plugins/sdd/standards/ship-runbook.md`

- State machine: `CI_FAIL (code, round < 3) → IMPLEMENTATION(fix) → PUBLISHING`,
  `CI_FAIL (code, round = 3) → ESCALATION`, `CI_FAIL (infrastructure) → re-run once → DONE | ESCALATION`.
- Stage 5 notes that create-pr reuses the Stage 4c findings (the `/prepare-docs` checkpoint
  commit only touches documentation) and runs the checks once at the final HEAD.

### `plugins/sdd/skills/sdd-init/SKILL.md`

- Default template gains the same Risk section.

### Config and script

- `config.schema.json`: `commands.verify` (string, `<VERIFY_CMD>`, runs the change end to end:
  an e2e suite or a smoke script) and top-level `review` object with `sensitivePaths` (array of
  glob strings), `additionalProperties: false`.
- `evidence.py`: `verify` appended to `CHECKS`; nothing else changes.

### Repository files

- `.github/pull_request_template.md`: Risk section.
- `docs/configuration.md`: the two keys; `docs/plugins.md` one line on create-pr;
  `docs/research/pre-pr-verification.md`: sources and later work; `docs/INDEX.md` rows.
- Version `0.23.0` (0.22.0 went to proof-and-checks, #38) (existing skill behaviour changed: MINOR) in `plugin.json` and `marketplace.json`.

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Boundary & Payloads | No check is configured in `.claude/sdd/config.json` | Every check is recorded as skipped; Testing lists them as skipped, not passed | Unconfigured checks are skipped, never passed |
| Boundary & Payloads | `commands.verify` is configured | `evidence.py` runs it and records pass or fail like the other checks | The verify command is a recorded check |
| Boundary & Payloads | `--no-verify` is given without a reason | The agent asks for a reason and does not skip | Opting out needs a reason |
| Concurrency/State | Findings were recorded at an earlier commit and code changed since | The review runs again | Stale findings are not reused |
| Concurrency/State | Evidence was recorded at another commit or on a dirty tree | The checks run again | Stale findings are not reused |
| Concurrency/State | A check keeps failing | Three fix rounds in total, then the agent stops before the push and asks | A red check stops the push after three rounds |
| Concurrency/State | The remote branch moved and the push is rejected | Stop and ask; never force-push | A red check stops the push after three rounds |
| Transport/Network | A check hangs | `evidence.py --timeout` stops it; exit 124 is a failing check and uses a fix round | A hung check is a failing check |
| Transport/Network | A CI job fails because the runner was lost before tests ran | Re-run once; a second failure escalates | Only infrastructure failures are re-run |

## Test Scenarios

- **Scenario:** Unconfigured checks are skipped, never passed. Given a config with no commands, When `evidence.py snapshot --only typecheck,lint,test,build,verify` runs, Then every name is in `skipped` and none in `commands`.
- **Scenario:** The verify command is a recorded check. Given `commands.verify` that exits 0, When snapshotted, Then `commands.verify.ok` is true; Given one that exits 3, Then it is false with exit 3.
- **Scenario:** A hung check is a failing check. Given `commands.verify` that sleeps past `--timeout 1`, When snapshotted, Then its exit is 124 and it is not ok.
- **Scenario:** Stale findings are not reused. Given the create-pr skill, When its reuse rules are read, Then findings need HEAD or an ancestor with only documentation changed and a passing final gate, and evidence needs exactly HEAD on a clean tree.
- **Scenario:** A red check stops the push after three rounds. Given the create-pr skill, When Step 2 is read, Then it comes before the push, shares three fix rounds across checks and the run, re-snapshots all checks after each fix, forbids pushing red unless the user says so, and never force-pushes.
- **Scenario:** Opting out needs a reason. Given the create-pr skill, Then `--no-verify <reason>` is in its usage line and a missing reason is asked for.
- **Scenario:** Only infrastructure failures are re-run. Given create-pr Step 9, the publisher and the runbook, Then a failing test is never re-run to green, an infrastructure failure is re-run at most once, and each caps fixes at three rounds per PR.
- **Scenario:** The Risk section is the same everywhere. Given create-pr, publisher, sdd-init and the repo template, Then each carries `## Risk` with Tier, How to undo and Written by, and create-pr states the tier rule with `review.sensitivePaths`.
- **Scenario:** The schema accepts the new keys. Given `config.schema.json`, Then `commands.verify` is a string and `review.sensitivePaths` is an array of strings, and unknown `review` keys are refused.

## QA Scenarios

1. In a repo whose config sets `commands.test` to a failing command, run `/sdd:create-pr`: the agent fixes or, after three rounds, stops before pushing and names the failing check and its output tail.
2. In a repo with a passing `commands.test` and no `lint`, run `/sdd:create-pr`: the PR's Testing section shows the test command and result from `.review/evidence/pre-pr.json` and lint as skipped.
3. With `.claude/skills/verify/SKILL.md` present, run `/sdd:create-pr`: the Testing section lists the steps from that skill and what was seen.
4. Change a file under `review.sensitivePaths` and run `/sdd:create-pr`: the Risk section says `high` and names the path.
5. Run `/sdd:create-pr --no-verify "docs typo"`: no checks run and Testing says "Verification skipped: docs typo".
6. On a branch where `/sdd:review-diff` already wrote a passing `findings.json` and only `docs/` changed since, run `/sdd:create-pr`: the review is reused and Review notes say so.
7. After the PR opens with a failing test in CI, the agent pushes at most three fix rounds and never re-runs the job unchanged.
