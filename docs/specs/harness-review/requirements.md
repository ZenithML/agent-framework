# Harness review: measure the ship gates and propose what to change — Requirements

**Status:** Approved (the maintainer approved the design proposal on 2026-12-25)
**Last Updated:** 2026-12-25

Scope: `effort.py` and the ship runbook (`sdd` 0.31.0); `sdd-bench retro gates`, `sdd-bench retro skills`
and a new skill `/bench:harness-review` (`bench` 0.4.0). Builds on [run-effort](../run-effort/requirements.md)
and [bench-retro](../bench-retro/requirements.md).

## Problem Statement

The harness has many gates and nobody can say which ones earn their time. Measuring 29 ship runs by hand
took a session: the run ledger says that a gate ran and passed, but findings are free text, stops are not
recorded, and nothing says which harness version ran. A maintainer who wants to prune the harness needs the
numbers regularly, and needs them turned into actions.

## Goals

- **G1 Record.** Each ship run records what its review passes found per stage, and per run how often it stopped
  for a person and the harness version, in the pull request text.
- **G2 Measure.** One command turns the merged pull requests of several repositories into numbers per stage,
  without running agents.
- **G3 Propose.** A skill turns the numbers into ranked actions, each with evidence. It changes nothing in the
  harness.
- **G4 Follow up.** The next review says whether an approved action helped.

## Definitions

- **Pass**: one review by a critic, tester, qa-engineer or diff reviewer.
- **Bug**: a confirmed defect in product code, **fixed** (with the commit) or **open** (left unfixed). "Bugs"
  without a word means both. A missing test is a **test gap**, an objection to a spec or design a **document
  point**, a finding that turned out wrong a **false alarm**.
- **Judged stages**: `critique`, `qa`, `explore`, `review`. **Document stages**: `spec`, `plan`. Both have cost and
  findings; judged stages also have a ledger status. **Mechanical stages**: every other ledger stage. They have
  a final status and reason only: the ledger keeps the last result, so a failure that was fixed before the merge
  is not visible, and the report says so. The cost stages `readiness`, `implement`, `proof`, `refresh` and
  `publish` show minutes and fix rounds only.
- **Ship run**: a merged pull request with a readable run ledger or cost record.
- **Now**: as in bench-retro (`SDD_BENCH_NOW`, else the clock). A pull request is in a window when its `merged_at`
  is. **Window**: 14 days before now. **Rolling window**: 28 days before now.
- **Actions**: **fix** repairs a gate that breaks or raises false alarms. **keep** leaves it as it is. **scale** makes
  it run less often, only for the changes where it finds bugs. **cut** removes it. **watch** waits for more runs.
  Scale and cut **loosen** a gate.

## User Stories

### Story 1: Record what a pass found

- **AC-1** Given an open run, when a pass is recorded with 2 fixed bugs and the commit that fixed them, then the
  stage has one pass and 2 fixed bugs. A second pass adds to the first. Open bugs need no commit.
- **AC-2** Given fixed bugs without a fix commit, or a fix commit that does not exist, when the pass is
  recorded, then it is refused with exit 2 and nothing is written.
- **AC-3** Given a pass that found nothing, when it is recorded with `--none`, then it counts as a pass. A call
  with no count and no `--none` is refused, as is `--none` with a count.
- **AC-4** Given a run that paused twice for a person, then the run has 2 stops. Pausing a paused run adds none.
- **AC-5** Given a finished run, when the Cost section is rendered, then its table shows what each stage found,
  and its machine-readable line holds the counts per stage, and the stops and harness version of the run. A stage
  with no recorded pass is marked not recorded, never zero.
- **AC-6** Given a state file written by 0.30.0, then every command still works. A level change keeps the
  findings and stops.

### Story 2: Numbers per stage

- **AC-7** Given one or more `sdd-bench/prs@1` files, when `sdd-bench retro gates` runs, then the report shows, for
  both windows: per repository the merged PRs and how many have a ledger, a cost record and findings; over all
  ship runs the median active minutes, stops and waiting; per ledger stage how many ran, were skipped and
  failed, with the reasons; per cost stage the median minutes and fix rounds; and per judged and document stage
  the passes, runs with a bug, bugs, test gaps, document points, false alarms and minutes per bug (the stage's
  minutes over its bugs in the runs with findings, `n/a` with no bugs).
- **AC-8** Given a pull request whose record has no findings for a stage, then it is left out of that stage's
  finding counts, never counted as zero.
- **AC-9** Given `--clone owner/name=path`, then the later fixes that `escapes.py` traces to a ship run merged in
  the rolling window are listed with the fix, its subject and the pull request. Without a clone for a
  repository the report says so.
- **AC-10** Given the numbers of the rolling window, then every stage with enough data gets signals by the
  fixed rules in design.md, *Signals*, with the numbers behind them. Fewer than `--min-runs` (default 20) runs
  with findings gives `watch`, never `scale` or `cut`. `review` is never given `cut`.
- **AC-11** Given a file or clone that cannot be read, then the command exits 2 with the reason. An undecodable
  record in one pull request is counted as unreadable and the rest is reported.

### Story 3: Skills nobody uses

- **AC-12** Given folders of Claude Code session logs and a folder of skills, when `sdd-bench retro skills` runs,
  then it lists each skill of that folder with its uses and sessions in the rolling window, zero included. A use
  is a Skill tool call or a typed slash command, with any plugin or flat prefix. It prints no other session text.

### Story 4: Actions

- **AC-13** Given a settings file that names the repositories and a results folder, when `/bench:harness-review`
  runs, then it collects, measures, sorts later fixes into missed bug, changed preference or environment gap,
  and writes a report with these parts in order: earlier actions (when there are any), ranked actions, numbers,
  what the data cannot show. Each action has an id, a kind, the stage, its evidence with counts, the harness
  file to change, the risk and how to undo it.
- **AC-14** Given session logs on this machine, then unused skills are listed as `watch` actions for the person;
  without logs the report says skill use was not measured.
- **AC-15** Given a results folder with earlier actions, then each approved or done action is shown with the
  numbers of its stage before and now, and a rejected action is proposed again only when its signal changed.
  The skill sets `proposed`, and sets the other states only when the person says so.
- **AC-16** Given fewer than 5 ship runs in the window over all repositories, then the report is one line of
  numbers plus `fix` actions, if any.
- **AC-17** Given any run of the skill, then no harness file changes, `cut` is worded as "compare first", and at
  most one loosening action is marked ready to approve.
- **AC-18** Given a harness repository that is public, when the person approves an action, then the change
  description the skill hands to `/sdd:ship` holds totals only: no private repository name, pull request title,
  link or code.

## Out of Scope

- Comparison runs with and without a gate (bench slice 4), and scheduling: the host does that.
- Session logs of other hosts than Claude Code; corrections made in chat.

## Constraints

- Python 3 standard library only, `git` and `gh`; runs in any host that has them. `ledger.py`, its line and its required stages do not change.
- `retro collect` and `retro report` keep their output.
