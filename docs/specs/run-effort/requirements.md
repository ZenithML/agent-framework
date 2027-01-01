# Run effort: one setting for how much a ship run does — Requirements

**Status:** Approved (the maintainer approved the proposal on 2026-12-25, before this spec was written)
**Last Updated:** 2026-12-25

> **Removed in 0.35.0:** the second-opinion review and the `strict` profile. See [fewer-checks](../fewer-checks/requirements.md).

Scope: `/sdd:ship`, its runbook, a new `effort.py`, the PR description, `plugins/sdd` 0.30.0. The one dial (G3, G6, G7, AC-4, AC-13 to AC-18): 0.33.0.

## Problem Statement

Ship runs feel long and nobody can say whether the time was worth it. In seven feature pull requests
of one consumer, fix commits outnumbered feature commits two to five times. Retry limits are prose, so
runs passed them: one had three review verification passes where one is allowed, another a third critic
cycle. Specs were about as long as the code. Nothing limits a run's time or records what a stage cost.

## Goals

- **G1 One setting.** `--effort light|standard|thorough`, or `pipeline.effort`, sets how much a run does.
- **G2 Picked for you.** With `pipeline.effort` at `auto` (the default) and no flag, the session picks a
  level, says why in one line, and the user can override it.
- **G3 Risk raises the level, nothing lowers it silently.** A change that touches `review.sensitivePaths` is
  raised to `thorough`. A repository that sets `pipeline.profile: strict` never gets less. Only a person's own
  flag goes below what the risk asks for, and the output then says so.
- **G4 Limits a script enforces.** Fix rounds and active minutes are counted by a script, not by the session.
- **G5 Cost on the pull request.** The description shows minutes and fix rounds per stage, and tokens
  when the host reports them.
- **G6 One dial.** A user needs only the three levels to move between a small fix, a feature and a risky
  change. The profile follows from the level. `--profile` keeps working for `strict` and for old commands.
- **G7 A light run that stops being light says so.** Measured over 702 merged pull requests (2026-12-25),
  12 to 29% of changes under 200 lines needed a later fix within a week, and 50 to 68% of those from 200 to
  1,000 lines. So `light` is for up to 200 changed lines, and a run that grows past that asks.

## User Stories

- **AC-1** Given no flag and no config, when a run starts without a pick, then it runs at `standard`.
- **AC-2** Given `--effort light`, then the profile is `fast`, with a 60-minute limit; `standard` is the
  `standard` profile with 180 minutes; `thorough` is the `standard` profile with 360 minutes.
- **AC-3** Given `--profile strict` or `pipeline.profile: strict`, then the default effort is `thorough`,
  `--effort standard` is accepted, and `light` is refused with exit 2.
- **AC-4** Given `pipeline.profile: standard`, which is also the default, and an automatic pick of `light`,
  then the run is at `light`. (Until 0.32 the setting raised the pick to `standard`, so a repository that only
  wrote the default down could never get a light run.) To fix the level, set `pipeline.effort`. With `strict` a
  lower pick is still raised to `thorough` and the output says so.
- **AC-5** Given a loop with a cap of one, when a second fix round is asked for, then the script exits 1.
  Rounds of different tasks count separately.
- **AC-6** Given the active minutes have reached the limit, when a stage or a fix round is asked for,
  then the script exits 3. A fix round refused this way is not counted.
- **AC-7** Given the run is paused while it waits for the user, then that time does not count.
- **AC-7a** Given more than an hour without an `effort.py` call, a commit on the branch or a ledger entry, and the run
  is not paused, then only the first hour of that silence counts as active time. The Cost section shows the rest, and
  the `sdd-cost:v1` line carries it as `idle` (0.38.0).
- **AC-8** Given the user agrees to go on, when `extend --minutes 60` runs, then the run has 60 more minutes
  from the limit, or from now when it is already past it.
- **AC-9** Given a finished run, when the Cost section is rendered, then it lists each stage's minutes,
  fix rounds and tokens, with a machine-readable line. With no run
  recorded on this branch it prints nothing.
- **AC-10** Given `standard` effort and three tasks or fewer, then critique and QA each run once over the
  whole change; exploratory QA runs only when the change affects a UI or a command a person runs.
- **AC-11** Given an open run, when another `start` is asked for, then it is refused unless `--new` is given,
  so a session that lost its context cannot reset its own limits by accident.
- **AC-12** Given an open run, when the user changes the level, then the used minutes and rounds are kept.

- **AC-13** Given `start --paths P...` with the files the change is expected to touch, when one of them matches
  a `review.sensitivePaths` glob and the level comes from a pick, `pipeline.effort` or the default, then the run
  is at `thorough` (`fast` becomes `standard`, `strict` stays) and the reason names the path and the glob. When
  the level comes from `--effort` or `--profile`, it stays and one `NOTE:` line names the path.
- **AC-14** Given an open run, when `fit` is asked for, then it looks at the change since the merge base with the
  branch it will merge into, with uncommitted edits and untracked files that git does not ignore. It exits 4
  with one `RAISE to <level>: <why>` line, naming everything that holds, when a changed file matches `review.sensitivePaths` and the level is
  below `thorough` (to `thorough`), or when a `light` run has more changed lines than `pipeline.lightMaxLines`
  (default 200; added plus removed, every text file counts, a moved file only its edits) (to `standard`). When both hold, `thorough` wins.
  Otherwise it exits 0 and prints `FITS <level>: <n> changed lines`.
- **AC-15** Given `fit` would exit 4, when it is run with `--keep` because the user said to stay, then the level
  stays, exactly what held is remembered (the size, or those sensitive files), and later calls do not ask about it
  again. Another sensitive file still exits 4. Given the level came from a flag, then `fit` prints the reason as a
  `NOTE:` line and exits 0.
- **AC-15a** Given `fit` would exit 4, when it is run with `--raise`, then it changes the open run to that level,
  keeps the used minutes, rounds and findings, and a time limit that was already higher, prints the
  `[Ship] Effort:` line with `(raised)` and exits 0. A raised run is still checked by a later `fit`.
- **AC-15b** Given an open run, when `start --change` has no `--effort` or `--profile`, then the level never goes
  below the open one. When a flag lowers it, one `NOTE:` line says so. Only `--profile` takes `strict`
  away from an open run.
- **AC-16 (pipeline)** The runbook passes `--paths` at the start and asks `fit` before the review stages and after
  later fixes. Given it exits 4, then an interactive run pauses and asks the user, naming both levels and the
  reason: "go on higher" is `fit --raise`, "stay" is `fit --keep`. An autonomous run takes the higher level.
- **AC-16a (pipeline)** Given a run was raised after its code was written, then it writes no spec for it. Before
  anything else it records readiness again with the new profile. `design` is skipped with the reason. The other
  stages the new level needs and that have not run do run, with the change description and the diff as their
  input; not having a design is no reason to skip one. After a raise to `thorough` a new audit pass runs with
  the second opinion.
- **AC-17** Given `review.sensitivePaths` or `pipeline.lightMaxLines` has the wrong type (the limit must be a
  whole number above 0), then `start --paths` and `fit` exit 2 and name the key.
- **AC-18** The branch to compare with is `--base`, else the first that exists of `origin/<devBranch>`,
  `<devBranch>`, `origin/<mainBranch>`, `<mainBranch>`. Given none or no common commit, then `fit` exits 2 and says to
  pass `--base`.

## Out of Scope

- An effort picker, project default and cost view in agent-anywhere (that repository).
- Changing the calling session's reasoning effort: a session cannot. The script prints the suggested level.
- Reading token counts out of a host's transcripts.

## Constraints

- Python 3 standard library only; works the same in Claude Code, Codex and agy.
- `ledger.py`'s file format, embedded line and required stages do not change, so CI in consumers keeps working.
- `--profile` and `pipeline.profile` keep their values and precedence, except as AC-4 says for `standard`.
- `effort.py` starts nothing but git, so a host can allow it without asking.

## References

- [Ship runbook](../../../plugins/sdd/standards/ship-runbook.md)
- [Release standard](../../standards/release/design.md)
