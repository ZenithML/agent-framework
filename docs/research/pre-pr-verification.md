# Pre-PR verification: what create-pr checks before it pushes

**Date:** 2026-12-02
**Feeds:** [`docs/specs/pre-pr-verification/`](../specs/pre-pr-verification/requirements.md),
`plugins/sdd/skills/create-pr/SKILL.md`, `plugins/sdd/scripts/evidence.py`

The question: what should an agent verify about its own change before it opens a pull request,
so that the Testing section of the PR is evidence and not a claim?

## Sources

- [Solving code review at Anthropic](https://claude.dev/blog/solving-code-review-at-anthropic/)
- [How the Claude Code team thinks about verification](https://claude.dev/blog/how-the-claude-code-team-thinks-about-verification/)
- [The work after you open a PR](https://claude.dev/blog/the-work-after-you-open-a-pr/)
- [Agentic verification](https://addyo.substack.com/p/agentic-verification)
- [Code review in the age of AI](https://addyo.substack.com/p/code-review-in-the-age-of-ai)

These were the starting points for the design. The decisions below are the harness's own; each
one is argued in the design's Alternatives considered table, not taken from the sources.

## What was adopted

- **Verify before push, not only in CI.** `create-pr` Step 2 runs the self-review, the checks and
  a run of the change before the branch is pushed.
- **Evidence over claims.** `evidence.py snapshot` records each check's command, exit code,
  duration and output tail. Testing lines are written from that record, `run.md` and
  `findings.json`, and a supplied claim that the record contradicts is replaced.
- **Run the change as a user would.** When the repository has no verify skill and no
  `commands.verify`, the agent runs the changed command, request or function once and writes
  down what it saw.
- **Reuse a review only while it is current.** Findings are reused at HEAD, or at an ancestor
  whose only later changes are documentation.
- **A bounded fix budget.** Three fix rounds are shared across the checks and the run. Then the
  agent stops before the push and asks.
- **An explicit opt-out.** `--no-verify <reason>` skips the step and is recorded in Testing. A
  missing reason is asked for.
- **Only infrastructure failures are re-run.** A failing test is fixed or reported and is never
  re-run to green. The publisher and the runbook use the same rule, with three CI fix rounds.
- **A Risk section.** Every PR states a tier, how to undo the change and who wrote it. Paths in
  `review.sensitivePaths` force tier `high`.

## Later work

- **A verification trailer on commits, or a commit gate.** Record the verify result on the commit
  so a later push can check it without running everything again.
- **REVIEW.md read from the base branch.** `review-diff` and `review-pr` should take the
  reviewer's rules from the target branch, not from the branch under review, so a PR cannot
  weaken its own review.
- **An `sdd-init` verify skill scaffold.** A new repository starts with
  `.claude/skills/verify/SKILL.md` as a stub for its own end-to-end steps.
- **Repeated review misses become rules.** A finding that keeps coming back across PRs is
  written into the standards or REVIEW.md, so the next review checks it by default.

## Not adopted

- **A separate `/sdd:verify` skill.** A repository's own verify skill is the project-specific
  part. A generic skill would add a name to learn and still defer to it.
- **Skipping verification for docs-only branches.** Skills and prompts are Markdown here, so an
  explicit opt-out with a reason is safer than a path-based skip.
- **Re-running a failing check once.** A test that passes on re-run hides nondeterminism.
