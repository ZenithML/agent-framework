# Run effort: one setting for how much a ship run does — Design

**Status:** Approved
**Last Updated:** 2026-12-25

> **Removed in 0.35.0:** the second-opinion review and the `strict` profile. See [fewer-checks](../fewer-checks/requirements.md).

## Architecture

`plugins/sdd/scripts/effort.py` holds the levels, counts rounds and time, and renders the cost. The
runbook calls it; `ledger.py` is untouched.

### Commands

| Command | Does | Exit |
|---|---|---|
| `start [--effort E] [--profile P] [--pick E --reason R] [--change \| --new]` | resolves the level, writes the state, prints the settings | 0, 2 |
| `start ... --paths P...` | also raises the level when an expected file is sensitive | 0, 2 |
| `fit [--base REF] [--raise \| --keep]` | says whether the change still fits the level; raises the run, or keeps it as the user said | 0, 2, 4 raise |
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
4. Otherwise `--pick`. `pipeline.profile` changes it only when it is `fast` (always `light`) or `strict` (always
   `thorough`). With no pick, the default level of `pipeline.profile`, else `standard`.
5. With `--paths`, a sensitive file raises a level that no flag set (`pipeline.effort` in 3, and 4) to `thorough`.

### Risk and size

`sensitive(files, globs)` returns the first file and glob that match, in file order. The glob rule is the one
`gate-tests.py` uses: `fnmatch`, a leading `**/` also matches at the root, a glob without `/` also matches the
file name. `fit` reads `git diff --numstat -z --find-renames <merge base>`, with both names of a moved file; a binary file counts 0 lines. Untracked files come from `git ls-files --others --exclude-standard`. The branch
is the one a pull request goes to: `branching.devBranch` first, then `mainBranch` (default `main`). The state gets
one key, `kept` (`{"size": bool, "paths": [...]}`), for what the user chose to keep; states without it still load.

The runbook asks `fit` at two points: after the last implement task, before Code Critique or (under `light`)
before Stage 4c, and at the start of the Ledger refresh.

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
| 6 | How does risk raise a run? | the `strict` profile; `thorough` | `thorough` | `strict` refuses to start without a mutation command, which no repository we measured has set |
| 7 | What does `pipeline.profile: standard` mean for a pick? | a floor; nothing | nothing | It is the default, and the floor turned `light` off for a repository that only wrote it down |
| 8 | What counts as size? | product code; everything in the diff | everything in the diff | The 200 comes from whole pull requests, so the script counts the same way |
| 9 | Who decides when a light run grows? | the script; the user | the user, or the higher level when autonomous | The limit is a measured guess, not a rule |

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | Not applicable: the script makes no network calls | Nothing to degrade | Commands work without a network |
| Concurrency/State | A second `start` while a run is open | Exit 2, state unchanged | Second start is refused |
| Concurrency/State | The clock moves backwards between calls | That interval counts as zero | Clock moves backwards |
| Boundary & Payloads | State file missing, not JSON or wrong shape | Exit 2 naming the file; `render` with no file prints nothing | Broken state file |
| Boundary & Payloads | Unknown level in config, negative tokens or minutes | Exit 2, nothing written | Bad values are refused |
| Boundary & Payloads | `sensitivePaths` is a string, or `lightMaxLines` is 0 | Exit 2 naming the key | Bad risk settings are refused |
| Boundary & Payloads | No main branch, or no common commit | Exit 2 that says to pass `--base` | No base to compare with |

## Test Scenarios

### Unit Tests

- Each resolution rule, each level's settings, each cap.

### BDD Scenarios

- **Scenario:** Commands work without a network. Given no network, when a run starts and renders, then both succeed.
- **Scenario:** Second start is refused. Given an open run, when `start` runs without `--new`, then it exits 2 and the state is unchanged.
- **Scenario:** Clock moves backwards. Given a last tick in the future, when a stage is opened, then active time does not fall.
- **Scenario:** Broken state file. Given `effort.json` holds a list, when `spend qa` runs, then it exits 2 and names the file.
- **Scenario:** Bad values are refused. Given `pipeline.effort: "max"`, when `start` runs, then it exits 2 and writes nothing.
- **Scenario:** Cap used. Given `standard`, when `spend spec-critic` runs twice, then the second exits 1.
- **Scenario:** Over time. Given 180 active minutes used, when `spend qa` runs, then it exits 3 and no round is counted.
- **Scenario:** Waiting is free. Given a paused run, when an hour passes and it resumes, then active minutes are unchanged.
- **Scenario:** Bad risk settings are refused. Given `review.sensitivePaths: "src/**"`, when `fit` runs, then it exits 2 and names the key.
- **Scenario:** No base to compare with. Given a repository without `main`, when `fit` runs, then it exits 2 and names `--base`.
- **Scenario:** A light run grows. Given a `light` pick and 201 changed lines, when `fit` runs, then it exits 4 and names `standard`; at 200 it fits.
- **Scenario:** A sensitive file raises. Given `src/auth/**` is sensitive and a `light` pick, when the change touches `src/auth/a.ts`, then `fit` exits 4 and names `thorough`.
- **Scenario:** The user's own choice stands. Given `--effort light`, when either holds, then `fit` prints a `NOTE:` and exits 0.
- **Scenario:** The default profile written down is no floor. Given `pipeline.profile: standard`, when a run picks `light`, then it is `light`.
- **Scenario:** Staying light covers only the size. Given a `light` pick that grew and `fit --keep`, when `fit` runs again, then it fits; when a sensitive file is added, then it exits 4.
- **Scenario:** A raise keeps granted time. Given a `light` run extended to 260 minutes, when `fit --raise` goes to `standard`, then the limit is still 260.
- **Scenario:** A change without a flag does not lower. Given a raised run, when `start --change --pick light` runs, then the level stays.
- **Scenario:** New files count. Given an untracked file under a sensitive glob, when `fit` runs, then it exits 4.
- **Scenario:** The branch it merges into. Given `devBranch: develop` ahead of `main`, when `fit` runs on a feature branch, then only the feature's own lines count.
- **Scenario:** A raised run needs the missing stages. Given a ledger with only `test` and `review`, when readiness is recorded as `standard`, then `ledger.py check` fails for `critique` and `qa`.

### BDD Traceability

| BDD Scenario | Component(s) / Module(s) | Notes |
|---|---|---|
| Cap used, Over time, Waiting is free | `effort.py` | AC-5, AC-6, AC-7 |
| Second start is refused | `effort.py` | AC-11 |
| A light run grows, A sensitive file raises, The user's own choice stands | `effort.py` | AC-13 to AC-15 |
| The default profile written down is no floor | `effort.py` | AC-4 |
| Staying light covers only the size, A raise keeps granted time, A change without a flag does not lower | `effort.py` | AC-15 to AC-15b |
| New files count, The branch it merges into | `effort.py` | AC-14, AC-18 |
| A raised run needs the missing stages | runbook, `ledger.py` | AC-16, AC-16a |
| Bad risk settings are refused, No base to compare with | `effort.py` | AC-17, AC-18 |
| Bad values are refused | `effort.py`, `config.schema.json` | AC-1 to AC-4 |

### QA Scenarios

#### Scenario 1: Limits and cost

In a scratch repository: start at `standard`, open three stages, spend past a cap, pause, resume, extend, finish, render.

#### Scenario 2: A light run that grows

In a scratch repository with `pipeline.profile: standard`, start with `--pick light`: it is `light`. Commit 50 lines on a
branch: `fit` fits. Commit 200 more: it exits 4 and names `standard`. Run `fit --raise`: the run is `standard`, the used
minutes are kept, and `fit` fits.

#### Scenario 3: A sensitive file

Set `review.sensitivePaths` to `["src/auth/**"]`. `start --pick light --paths src/auth/a.ts` runs at `thorough` and says why.
`start --new --effort light --paths src/auth/a.ts` stays `light` with a `NOTE:`.

## Edge Cases & Error Handling

- A host that sleeps mid-run counts the gap as active time; the user is asked and can extend.
