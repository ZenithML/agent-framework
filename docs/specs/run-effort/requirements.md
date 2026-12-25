# Run effort: one setting for how much a ship run does — Requirements

**Status:** Approved (the maintainer approved the proposal on 2026-12-25, before this spec was written)
**Last Updated:** 2026-12-25

Scope: `/sdd:ship`, its runbook, a new `effort.py`, the PR description, `plugins/sdd` 0.30.0.

## Problem Statement

Ship runs feel long and nobody can say whether the time was worth it. In seven feature pull requests
of one consumer, fix commits outnumbered feature commits two to five times. Retry limits are prose, so
runs passed them: one had three review verification passes where one is allowed, another a third critic
cycle. Specs were about as long as the code. Nothing limits a run's time or records what a stage cost.

## Goals

- **G1 One setting.** `--effort light|standard|thorough`, or `pipeline.effort`, sets how much a run does.
- **G2 Picked for you.** With `pipeline.effort` at `auto` (the default) and no flag, the session picks a
  level, says why in one line, and the user can override it.
- **G3 Effort never lowers risk controls.** `strict` stays the risk switch. An automatic pick stays
  within the repository's `pipeline.profile`.
- **G4 Limits a script enforces.** Fix rounds and active minutes are counted by a script, not by the session.
- **G5 Cost on the pull request.** The description shows minutes and fix rounds per stage, and tokens
  when the host reports them.

## User Stories

- **AC-1** Given no flag and no config, when a run starts without a pick, then it runs at `standard`.
- **AC-2** Given `--effort light`, then the profile is `fast`, with a 60-minute limit; `standard` is the
  `standard` profile with 180 minutes; `thorough` is the `standard` profile with 360 minutes.
- **AC-3** Given `--profile strict` or `pipeline.profile: strict`, then the default effort is `thorough`,
  `--effort standard` is accepted, and `light` is refused with exit 2.
- **AC-4** Given `pipeline.profile: standard` and an automatic pick of `light`, then the run is at
  `standard` and the output says the repository's profile changed it. An explicit `--effort light` wins.
- **AC-5** Given a loop with a cap of one, when a second fix round is asked for, then the script exits 1.
  Rounds of different tasks count separately.
- **AC-6** Given the active minutes have reached the limit, when a stage or a fix round is asked for,
  then the script exits 3. A fix round refused this way is not counted.
- **AC-7** Given the run is paused while it waits for the user, then that time does not count.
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

## Out of Scope

- An effort picker, project default and cost view in agent-anywhere (that repository).
- Changing the calling session's reasoning effort: a session cannot. The script prints the suggested level.
- Reading token counts out of a host's transcripts.

## Constraints

- Python 3 standard library only; works the same in Claude Code, Codex and agy.
- `ledger.py`'s file format, embedded line and required stages do not change, so CI in consumers keeps working.
- `--profile` and `pipeline.profile` keep their values and precedence.

## References

- [Ship runbook](../../../plugins/sdd/standards/ship-runbook.md)
- [Release standard](../../standards/release/design.md)
