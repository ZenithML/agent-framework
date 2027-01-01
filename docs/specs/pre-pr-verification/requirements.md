# Pre-PR Verification — Requirements

**Status:** Approved
**Last Updated:** 2026-12-02

## Problem Statement

`/sdd:create-pr` pushes the branch and opens the pull request without running anything itself.
Its Testing section asks for each command and its result, but no step produces them, so outside
a `/sdd:ship` run the section is filled from memory. A direct `create-pr` (the path most small
fixes take) also skips the diff review that `/sdd:ship` runs in Stage 4c, and nothing runs the
change the way a user would unless it touches UI. The description has no risk tier and no way to
undo, so a reviewer cannot tell how closely to read it. After the PR opens, the fix loop with
`/sdd:fix-pr` has no limit, and the publisher re-runs a failing check once as a "flake".

The Claude Code team's published practice (Osmani et al., see
[the research note](../../research/pre-pr-verification.md)) is that the agent runs tests, build
and lint, runs the change end to end, has its diff reviewed in fresh context, and shows the
evidence before the PR opens; after three failing rounds it stops and brings in a person; flaky
tests are never re-run to green; the change, not the author, sets the risk tier.

## Goals

1. `create-pr` verifies the change before it pushes: the diff is reviewed, the configured checks
   run through `evidence.py`, and the change is run once as a user would run it.
2. The Testing section of the description is filled from recorded evidence, never from memory.
3. Fixing during verification is bounded: review has its two passes, and checks plus the run
   share a budget of three fix rounds; then the agent stops and asks the user.
4. The description states a risk tier with its reason, how to undo the change, and who wrote it.
5. After the PR opens, fixes are capped at three rounds per PR, and a failing test is never
   re-run unchanged to get green.
6. A review already done in a `/sdd:ship` run (Stage 4c) is reused, not repeated.

The cost is intended: a direct `create-pr` now runs what CI runs, plus a review, before the push.
A typo-sized change can opt out with `--no-verify <reason>`, and the reason is shown in the PR.

## Out of Scope

- A commit gate or hook that blocks commits without verification (later work).
- `REVIEW.md` support in review-diff and review-pr (later work).
- Seeding a `verify` skill from `sdd-init` (later work).
- Risk-tiered merge or approval rules on the code host.
- Changes to agent-anywhere or consumer repositories (follow-up PRs).

## User Stories & Acceptance Criteria

### Story 1: Self-review

As the author, I want the diff reviewed before anyone else sees it.

- Given `.review/findings.json` whose `head` is HEAD, or an ancestor of HEAD
  (`git merge-base --is-ancestor`) with only documentation changed since (files under
  `docs.root`, default `docs/`, or Markdown at the repository root), and which passes
  `gate-review.py --final`, When `create-pr` runs, Then the review is reused.
- Otherwise, When `create-pr` runs, Then it runs `/sdd:review-diff` and `gate-review.py`.
- Given a reproducible `high` finding, Then the agent fixes it test-first, runs
  `/sdd:review-diff --verify` and `gate-review.py --previous .review/pass1.json --final`; still
  failing, it stops and asks the user. There is no third pass.
- Given `medium` and `low` findings, Then they go to Review notes and do not block.
- The review is not re-run after later fix commits in this step; those commits are named in
  Review notes as made after the self-review.

### Story 2: Checks before push

As a reviewer, I want every PR opened by `create-pr` to carry the results of the project's
checks, so that I never review a change that is red locally.

- Given `.review/evidence/pre-pr.json` recorded at exactly HEAD on a clean tree, When
  `create-pr` runs, Then it is reused. Otherwise, Then the agent runs
  `evidence.py snapshot --label pre-pr --only typecheck,build,verify`, `evidence.py lint` and, since 0.38.0,
  `evidence.py tests` ([affected-tests](../affected-tests/requirements.md)).
- Given an unconfigured check, Then it is reported as skipped with its reason, not as passed.
- Given a failing check (a timeout counts as failing), Then the agent fixes the cause, commits,
  and takes the `pre-pr` snapshot again over all checks. Each such round uses one of three
  fix rounds shared with Story 3.
- Given a check still failing when the rounds are used up, Then the agent does not push; it tells
  the user which check fails, its output tail and what it tried, and opens the PR only if the
  user says to, with that Testing line unticked and naming the failure.
- The Testing section reads only the final `pre-pr` snapshot.
- Before the push, the agent never edits, skips or disables a test or check configuration to
  make a check pass, and never re-runs a failing check without a change in between.

### Story 3: Run the change

As a reviewer, I want proof that the change works when used, not only that tests pass.

- Given a repository verify skill (`.claude/skills/verify/SKILL.md` or
  `.agents/skills/verify/SKILL.md`), When `create-pr` runs, Then the agent follows it.
- Given no such skill but `verify.cli` (from `/sdd:verify-kit`), Then the agent starts the app with
  it, drives each feature-map row whose Code the diff touches, and stops it.
- Given neither but `commands.verify`, Then its result in the `pre-pr` snapshot is the
  run-the-change evidence.
- Given neither, Then for a UI change the screenshot step is the evidence, and for a CLI, API or
  library change the agent runs the changed command, request or function once and records the
  exact steps and what it saw.
- Given nothing that can be run (for example a pure refactor or a config change), Then the
  Testing section says so with the reason.
- The steps and what was seen are written to `.review/evidence/run.md` and summarised in Testing.
  The agent never reports the change as working without them.
- Given the run shows a defect, Then the agent fixes it test-first, which uses one of the three
  fix rounds and is followed by a new `pre-pr` snapshot.

### Story 4: Opting out

- Given `--no-verify <reason>`, Then Stories 1 to 3 are skipped and Testing says
  "Verification skipped: <reason>". Given `--no-verify` without a reason, Then the agent asks for
  one and does not skip.

### Story 5: Risk, undo and authorship in the description

- Given any PR, Then the description carries a Risk section with a tier (`low`, `medium` or
  `high`) and a one-line reason, how to undo the change, and who wrote it.
- Given a file changed since the merge base that matches a glob in `review.sensitivePaths`
  (`fnmatch` style, `**` crosses directories), Then the tier is `high` and the reason names it.
- The default template in `create-pr`, the publisher and `sdd-init` carry the same Risk section,
  and this repository's own template gains it too.

### Story 6: After the PR opens

- Given failing checks or unanswered review threads in `create-pr` Step 8 or the publisher, Then
  the agent makes at most three fix rounds for the PR (a round is one push answering what is
  open), then stops and reports what it tried.
- Given a failing test in CI, Then it is a code issue even when it looks flaky: the agent fixes
  its nondeterminism or reports it, and never re-runs the job to get green. An infrastructure
  failure (no test ran: the runner or job was lost, stuck or cancelled, or a package registry was
  unreachable, on GitHub Actions or GitLab CI) may be re-run once.
- Given the ship runbook, Then `CI_FAIL (code)` after three rounds escalates.
