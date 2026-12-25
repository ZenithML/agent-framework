# Harness review: measure the ship gates and propose what to change — Design

**Status:** Approved
**Last Updated:** 2026-12-25

## Architecture

```
ship run  → effort.py found / pause → sdd-cost line in the PR text
merged PRs → retro collect (one file per repository) → retro gates → gates.md + gates.json
session logs → retro skills → skills.json                              ↓
                         /bench:harness-review → report.md + actions.json (results folder)
```

### Recording (`plugins/sdd/scripts/effort.py`)

`found [--stage S] [--fixed N --fix SHA ...] [--open N] [--test-gaps N] [--doc-points N] [--false-alarms N] [--none]`
records one pass. The stage defaults to the open one and must be one of `spec`, `plan`, `critique`, `qa`,
`explore`, `review`. Counts are whole numbers from 0; `--fix` is repeatable and must name a commit in the repository. Refused with exit 2 and
nothing written: `--fixed` of 1 or more without `--fix`, `--fix` without `--fixed`, no count above 0 and no
`--none`, and `--none` with a count above 0.

State additions in `.review/effort.json`, all optional when read: `stops` (count) and `found`
(`{stage: {passes, fixed, open, test_gaps, doc_points, false_alarms, fixes: [sha]}}`). `pause` adds a stop unless the run
is already paused. `start --change` keeps both. `load` checks their shape when present.

The Cost table gains a last column `Found`, for example `2 fixed, 1 test gap (2 passes)`, `nothing (1 pass)`, or
`not recorded` for the six stages above; other stages show `-`. A stage with
findings gets a row even when it was never opened (0 minutes). The `sdd-cost:v1` payload gains `stops`,
`harness` (version or null), and `f` on each stage row: null, or `{"p","x","o","g","d","a","c"}` for passes, fixed,
open, test gaps, document points, false alarms, fix commits (7 characters). The harness version is read from
`sdd/.harness-version` beside the scripts folder of a flat install, else `.claude-plugin/plugin.json` beside
the scripts folder, else null.

The runbook says when to call it: once per pass, after the fixes of that pass are committed, at each of the six
stages; the ledger is untouched.

### Measuring (`plugins/bench/scripts/bench/`)

| Module | Does |
|---|---|
| `records.py` | decodes the ledger and cost lines of one body: a dict, `None` when absent, or unreadable |
| `gates.py` | windows, numbers, signals, Markdown and JSON (`sdd-bench/gates@1`) |
| `followups.py` | gains `escapes(clone, script, days, fix_window)`, which `followup_fixes` now uses |
| `skilluse.py` | counts skill uses in `*.jsonl` logs |

```
sdd-bench retro gates <prs file>... [--clone owner/name=path]... [--window 14] [--rolling 28] [--min-runs 20]
                      [--escapes <path>] [--fix-window 14] [--out <path>] [--json <path>]
sdd-bench retro skills --logs <folder>... --skills <folder> [--since 28] [--json <path>]
```

`gates` writes Markdown to `--out` (default `bench-results/gates.md`). Two files for one repository, a clone for a
repository in no file, or `--window` above `--rolling` is a usage error (exit 2). When a file's `since` is later than
the start of the rolling window, the report names the repository and the date its data starts.
A status `ran` with an exit code other than 0 counts as failed. The JSON holds, per window (`window`, `rolling`): `repos`, `totals`, `stages`; then `signals`, `later_fixes`,
`harness_versions` and `notes`. Each stage row keeps every skip and failure as `{repo, pr, status, reason}`.
The Markdown stays short: per window one table of ledger results (stage, ran, skipped, failed) and one of cost and findings
(only the stages that have either), then for the rolling window the reasons as a list per stage: the 3 most
common, each cut to 120 characters with its count, then how many more are in the JSON. A later fix that traces to
several pull requests is one line naming all of them.

`retro skills` matches a logged name to a skill folder like this: drop a leading `/` and everything up to a `:`; when
the rest is a skill in the folder, that is it; otherwise drop a leading `sdd-` or `render-` and look once more. Any
other name is ignored, so `/code-review` never counts for `review-diff`.

A cost row's minutes include the fix rounds made while its stage was open. Old records without `f` count as
runs, never as findings.

### Signals

Computed over the rolling window, per stage. `fix` can come with one of the others; for a judged stage the first
rule that matches of `watch`, `keep`, `scale`, `cut` applies, in that order.

| Signal | Rule |
|---|---|
| `fix` | any stage: 1 or more merged PRs whose last status is `failed`; or skipped in 3 or more ship runs and in at least 25% of the runs that list it, not counting reasons that start `profile ` or `effort ` or contain `not set`, `unset` or `not configured`; or, for a judged stage, 3 or more false alarms that outnumber its bugs |
| `watch` | judged stage with fewer than `--min-runs` runs with findings. |
| `keep` | judged stage with bugs in at least 50% of its runs, or at most 30 minutes per bug |
| `scale` | judged stage with bugs in at least 10% of its runs; for `review`, any share |
| `cut` | the judged stages left over: bugs in fewer than 10% of the runs |
| `read` | document stage with findings: document points are not bugs, so a person or the skill reads them |

Mechanical stages get `fix` or nothing. A signal is a candidate; the skill reads the reasons and decides.

### The skill (`plugins/bench/skills/harness-review/SKILL.md`)

`/bench:harness-review [--config <path>] [--report-only]`. Settings, default `harness-review/config.json` under the
current folder: `{"repos": ["owner/name"], "harness": "owner/name", "results": "<folder>", "skills": "<folder>", "logs": ["<folder>"]}`; relative paths
resolve against the settings file; `skills` and `logs` are optional.

1. Collect each repository (`retro collect --since 28 --no-ci`) and make fresh clones in a temporary folder. A
   repository that cannot be collected or cloned is reported as not measured, and the rest goes on.
2. Run `retro gates`, and `retro skills` when `logs` and `skills` are set. `--escapes` is the first that exists: the `sdd`
   plugin beside this one, `.claude/scripts/escapes.py` in a clone, `plugins/sdd/scripts/escapes.py` in the harness
   clone. With none, run without `--clone`.
3. Sort each later fix by reading its diff and the origin pull request: **missed bug**, **changed preference** or
   **environment gap**.
4. Read `actions.json`. For each approved or done action show its stored `before` numbers and the same numbers now.
5. Judge the signals: drop a `fix` whose reasons are legitimate skips, name the harness file, and rank `fix`, then
   `scale` and `cut`, then `watch`, then `keep`. Unused skills are `watch` actions. A rejected action comes back only
   when its stage's signal differs from the stored one. A `cut` is worded "compare first". At most one `scale` or
   `cut` is marked ready to approve; the others wait for the next review.
6. Write `<results>/<date>/report.md` (earlier actions, ranked actions, numbers, what the data cannot show) and
   `gates.json`, and update `<results>/actions.json`. With fewer than 5 ship runs in the window the report is one
   line of numbers plus `fix` actions. Without logs it says skill use was not measured.
7. Show the actions and ask which to approve, unless `--report-only`. An approved action becomes a change
   description for `/sdd:ship` in the harness repository; it holds totals only when that repository is public or its
   visibility is unknown. The skill stops there.

### Data Model

`actions.json`: `{"schema": "sdd-bench/actions@1", "actions": [{"id": "A1", "kind", "stage", "title", "evidence", "file",
"risk", "undo", "state": "proposed|approved|done|rejected|helped|no-effect", "proposed", "signal", "before", "change"}]}`. `before` holds the stage's
rolling numbers, set when proposed and again when approved, never after. Ids never repeat.

## Decisions

| # | Question | Options Considered | Decision | Rationale |
|---|----------|--------------------|----------|-----------|
| 1 | Where do findings live? | the ledger; the cost record | the cost record | It is per run, tied to the branch and versioned; ledger entries attest a commit and CI checks them |
| 2 | Who sorts signals from actions? | script only; skill only | the script applies fixed rules, the skill judges | Numbers stay repeatable, and a legitimate skip needs reading |
| 3 | Where is action state? | in PRs or issues; a results folder | a results folder the settings name | The harness repository can be public; the folder can sit in a private repository |
| 4 | Are old free-text findings parsed? | guess from text; leave out | leave out | A guess would look like a measurement. The reasons stay in the JSON for reading |

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | `gh` fails while the skill collects | `retro collect` exits 2; the skill reports the repository as not measured and goes on with the rest | A repository that cannot be read |
| Concurrency/State | State file from 0.30.0 without `stops` and `found` | Read as none recorded | Old state still works |
| Boundary & Payloads | Undecodable or wrongly shaped cost line in one PR | Counted as unreadable, others reported | One bad record |
| Boundary & Payloads | No ship runs at all | Tables say so, no signals, exit 0 | Nothing to measure |

## Test Scenarios

### BDD Scenarios

- **Scenario:** Two passes add up. Given an open run in `critique`, when a pass with 2 fixed bugs and a commit and a pass with `--none` are recorded, then the payload has 2 passes and 2 fixed. (AC-1, AC-5)
- **Scenario:** Fixed needs a commit. Given `--fixed 1` with no `--fix` or an unknown commit, then exit 2 and the state is unchanged. (AC-2)
- **Scenario:** Empty and contradictory calls. Given `found` with no count, or `--none --open 1`, then exit 2 and the state is unchanged; `--none` alone counts a pass. (AC-3)
- **Scenario:** Stops. Given pause, pause, resume, pause, then 2 stops. (AC-4)
- **Scenario:** Old state still works. Given a 0.30.0 state file, when a stage opens and the cost renders, then both succeed and findings read not recorded; `start --change` keeps recorded findings and stops. (AC-6)
- **Scenario:** Gates reports on the files it is given. Given files for two repositories with PRs inside and outside the windows, then counts, medians and minutes per bug match hand-computed values for both windows. (AC-7)
- **Scenario:** Missing findings are not zero. Given 3 cost records, one without `f`, then the stage's runs with findings is 2. (AC-8)
- **Scenario:** Later fixes. Given a clone where a `fix(...)` changes lines of a ship PR, then it is listed; with no clone, the report says so. (AC-9)
- **Scenario:** Signals. Given stages at each threshold and one below it, then each gets the signal in the table; at 19 runs `watch`; `review` with no bugs in 20 runs is `scale`, never `cut`; 1 run in 20 with a cheap bug is `keep` only. (AC-10)
- **Scenario:** One bad record. Given one undecodable cost line, then it is counted unreadable and the rest reported; an unreadable file or a clone that is no work tree exits 2. (AC-11)
- **Scenario:** Skill use. Given logs with a Skill call `sdd:ship`, a typed `/sdd-ship` and an old session, then `ship` has 2 uses, unused skills show 0, and no message text is printed. (AC-12)
- **Scenario:** Nothing to measure. Given only PRs without records, then the report says there are no ship runs and exits 0. (AC-7)

The skill's scenarios below are its `evaluations/baseline-evals.json`, and the QA run follows the first one:

- **Scenario:** First review. Given a settings file, two repositories with ship runs and no earlier actions, when the skill runs, then the report has its parts in order, every action has all its fields, each later fix has one of the three categories, skill use reads not measured without logs, and no harness file changed. (AC-13, AC-14, AC-17)
- **Scenario:** Second review. Given an approved, a done and a rejected action, when the skill runs, then the report opens with the `before` numbers and the numbers now, and the rejected action is absent while its signal is the same. (AC-15)
- **Scenario:** Two loosening signals and a public harness. Given `scale` for `qa` and `cut` for `critique`, when the person approves the ready one, then only one was marked ready, the cut says compare first, and the change description names no private repository, title, link or code. (AC-17, AC-18)
- **Scenario:** A repository that cannot be read. Given three ship runs in the window and one repository `gh` cannot read, when the skill runs, then the report is one line plus `fix` actions and names the repository as not measured. (AC-16)

## QA Scenarios

### S1: effort lifecycle in a scratch repo

In a scratch repository, run `start`, `stage critique`, two `found` calls, `pause`, `resume`, `finish`, `render`: the table shows the findings and the line decodes to them.

### S2: retro gates on real files and clones

Run `retro collect` on a real repository, then `retro gates` with its clone: the coverage, the skipped gates and the later fixes match the pull requests on GitHub.

### S3: retro skills on real logs

Run `retro skills` on a folder of real logs: counts are plausible and no message text appears.

### S4: the skill with --report-only on real repositories

Follow the skill with `--report-only` on real repositories: the report has its parts in order, each action has evidence that matches `gates.json`, and no harness file changed.

## Edge Cases & Error Handling

- The same skill name in two plugins counts once, under the bare name.
- A stage name the bench plugin does not know is ignored, so a newer harness does not break it.
