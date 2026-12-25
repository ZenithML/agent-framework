# Run effort: one setting for how much a ship run does — Design

**Status:** Approved
**Last Updated:** 2026-12-25

## Architecture

`plugins/sdd/scripts/effort.py` holds the levels, counts rounds and time, and renders the cost. The
runbook calls it; `ledger.py` is untouched.

### Commands

| Command | Does | Exit |
|---|---|---|
| `start [--effort E] [--profile P] [--pick E --reason R] [--change \| --new]` | resolves the level, writes the state, prints the settings | 0, 2 |
| `stage NAME` | closes the open stage and opens NAME | 0, 3 over time |
| `spend LOOP [--key TASK]` | counts one fix round; refused while paused; a key only for per-task loops | 0 go, 1 cap used, 3 over time |
| `pause`, `resume` | stops and restarts the clock while waiting for the user | 0 |
| `extend --minutes N` | raises the limit | 0 |
| `tokens N [--stage NAME]` | adds tokens to a stage | 0 |
| `finish`, `show`, `render` | closes the run, prints the settings, prints the Cost section | 0 |

Exit 2 is always a usage or setup problem, as in the other gate scripts.

### Levels

| | `light` | `standard` | `thorough` |
|---|---|---|---|
| Profile | `fast` | `standard` | `standard` (or `strict`) |
| Active minutes | 60 | 180 | 360 |
| Spec critic, design critic rounds | - | 1 each | 2 each |
| Critique and QA scope | - | whole change up to 3 tasks (`strict`: per task) | per task |
| QA fix rounds | - | 2 | 3 |
| Exploratory QA | off | when a UI or a command changed | on |
| Second opinion | off | off (`strict`: on) | on |
| Aim for each spec document | - | 120 lines | none |
| Suggested session reasoning | medium | high | high |

All levels: 2 rounds for the design, test, boundary and mutation gates, red tests and code critique, 1 for
the readonly gate and diff review, 3 for the checks before the PR and 3 for CI.

### Resolution

1. `--profile` and `--effort` both given: they must fit (`fast` with `light`; the others with `standard` or
   `thorough`), otherwise exit 2.
2. Only `--profile`: the profile's default level (`light`, `standard`, `thorough`), unless `pipeline.effort`
   fits it.
3. Only `--effort`, or else `pipeline.effort`: `light` is `fast`; the others are `strict` when
   `pipeline.profile` is `strict`, else `standard`. `light` with a `strict` repository is exit 2.
4. Otherwise `--pick`, kept within `pipeline.profile` when that is set: `fast` is always `light`, `standard` is
   at least `standard`, `strict` is `thorough`; with no pick, the default level of `pipeline.profile`, else `standard`.

### Data Model

`.review/effort.json`, replaced whole on each write, ignored by git: version, branch, effort, profile, source,
reason, limit in minutes, `started`, `finished`, `paused_at`, `active` seconds with `ticked_at`, the open
stage, per-stage `{seconds, tokens}`, and rounds keyed `loop` or `loop:task`.

The rendered line is `<!-- sdd-cost:v1:<base64 JSON> -->`.

## Decisions

| # | Question | Options Considered | Decision | Rationale |
|---|----------|--------------------|----------|-----------|
| 1 | Where does the cost live? | in the ledger; its own file | its own file | Ledger entries are attestations at a commit, checked by CI. Timing is neither |
| 2 | How is a stage timed? | begin and end calls; one `stage` call | one call, which closes the last stage | A forgotten `end` would lose a stage |
| 3 | What happens at the time limit? | stop; ask | ask; with `--autonomous`, finish the required stages with no more fix rounds or optional stages | Stopping would throw work away |
| 4 | What when the spec critic still objects at the cap? | escalate; apply and go on | apply the last feedback once, list it at the spec gate and in Review notes | The user reads the spec next; a stop there adds a wait, not a check |
| 5 | Are cycle numbers in the runbook replaced? | rewrite each; say the script decides | the script decides, the numbers are the `thorough` caps | One source for the caps |

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | Not applicable: the script makes no network calls | Nothing to degrade | Commands work without a network |
| Concurrency/State | A second `start` while a run is open | Exit 2, state unchanged | Second start is refused |
| Concurrency/State | The clock moves backwards between calls | That interval counts as zero | Clock moves backwards |
| Boundary & Payloads | State file missing, not JSON or wrong shape | Exit 2 naming the file; `render` with no file prints nothing | Broken state file |
| Boundary & Payloads | Unknown level in config, negative tokens or minutes | Exit 2, nothing written | Bad values are refused |

## Test Scenarios

### Unit Tests

- Each resolution rule, each level's settings, each cap.

### BDD Scenarios

- **Commands work without a network:** Given no network, when a run starts and renders, then both succeed.
- **Second start is refused:** Given an open run, when `start` runs without `--new`, then it exits 2 and the state is unchanged.
- **Clock moves backwards:** Given a last tick in the future, when a stage is opened, then active time does not fall.
- **Broken state file:** Given `effort.json` holds a list, when `spend qa` runs, then it exits 2 and names the file.
- **Bad values are refused:** Given `pipeline.effort: "max"`, when `start` runs, then it exits 2 and writes nothing.
- **Cap used:** Given `standard`, when `spend spec-critic` runs twice, then the second exits 1.
- **Over time:** Given 180 active minutes used, when `spend qa` runs, then it exits 3 and no round is counted.
- **Waiting is free:** Given a paused run, when an hour passes and it resumes, then active minutes are unchanged.

### BDD Traceability

| BDD Scenario | Component(s) / Module(s) | Notes |
|---|---|---|
| Cap used, Over time, Waiting is free | `effort.py` | AC-5, AC-6, AC-7 |
| Second start is refused | `effort.py` | AC-11 |
| Bad values are refused | `effort.py`, `config.schema.json` | AC-1 to AC-4 |

### QA Scenarios

- In a scratch repository: start at `standard`, open three stages, spend past a cap, pause, resume, extend, finish, render.

## Edge Cases & Error Handling

- A host that sleeps mid-run counts the gap as active time; the user is asked and can extend.
