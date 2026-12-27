# bench

Benchmark coding agents on tasks you choose.

You can compare a plain agent with an agent that runs `/sdd:ship`. You can run both on your
organization's own tasks, and on public datasets so the results can be compared with other
projects. Every dataset goes into one task format, `sdd-bench/task@1`.

This release covers the task format, the converters, `validate`, a retro report over the
merged pull requests of a GitHub repository, and `mine` and `curate`, which turn your organization's
merged pull requests into candidate tasks, reviewed and curated. Running agents and scoring them come
in later releases.

## Install

```
/plugin install bench --marketplace ZenithML/agent-framework
```

Or from a checkout: `/plugin marketplace add /path/to/agent-framework`, then
`/plugin install bench@sdd-harness`.

The plugin needs only python3 and git. `validate` needs docker too, for tasks that name an image.
`retro collect` needs `gh`, installed and signed in.

The flat installer (`scripts/install-skills.sh`) does not copy this plugin. It is opt-in.

## Task format: sdd-bench/task@1

A task file is JSONL: one JSON object per line. Blank lines are ignored.

| Field | Type | Required | Rule |
|---|---|---|---|
| `schema` | string | yes | exactly `sdd-bench/task@1` |
| `id` | string | yes | non-empty, unique in the file |
| `source` | object | yes | `{"adapter": string, "dataset": string}`, both non-empty |
| `repo` | string | yes | non-empty; a value containing `://` or starting `git@` is a URL, anything else is a local path, relative paths resolved against the task file's directory |
| `base_commit` | string | yes | non-empty |
| `prompt` | string | yes | non-empty |
| `prompt_kind` | string | yes | one of `feature`, `issue`, `doc-diff` |
| `env` | object | yes | exactly one form, with no other keys: `{"image": string, "workdir": string}` (both non-empty) or `{"setup": string}` (non-empty) |
| `test_cmd` | string | yes | contains the placeholder `{tests}` |
| `hidden_tests` | string | yes | a unified diff: contains a line starting `--- `, a line starting `+++ ` and a line starting `@@` |
| `reference_patch` | string | yes | a unified diff, by the same rule |
| `fail_to_pass` | list of strings | yes | at least one entry, entries non-empty |
| `pass_to_pass` | list of strings | yes | may be empty, entries non-empty |
| `language` | string | no | |
| `tags` | list of strings | no | |
| `size` | string | no | one of `small`, `medium`, `large` |
| `created_at` | string | no | ISO 8601 date or date-time |

Unknown extra fields are kept and not reported, so later releases can add fields.

`{tests}` is replaced with the test ids. Each id is shell-quoted and the ids are separated by
spaces. The result runs with `sh -c` in the checkout, or in the image's `workdir`. Exit code 0
means every test in that run passed. Any other code means at least one did not.
Do not put quotes around `{tests}` in `test_cmd`: the ids are already quoted, and extra quotes turn several ids into one argument.

Here is one valid task, shortened:

```json
{"schema": "sdd-bench/task@1", "id": "widgets-1", "source": {"adapter": "jsonl", "dataset": "demo"}, "repo": "https://example.com/acme/widgets.git", "base_commit": "abc123", "prompt": "Add a widget counter.", "prompt_kind": "feature", "env": {"setup": "pip install -e ."}, "test_cmd": "python -m pytest -q {tests}", "hidden_tests": "--- a/t.py\n+++ b/t.py\n@@ -1 +1 @@\n-old\n+new\n", "reference_patch": "--- a/w.py\n+++ b/w.py\n@@ -1 +1 @@\n-old\n+new\n", "fail_to_pass": ["tests/test_widgets.py::test_count"], "pass_to_pass": []}
```

## Commands

The examples call the command as `sdd-bench`. From a checkout, run
`python3 plugins/bench/scripts/sdd-bench <command>` instead.

Every command exits 2 with `error: <reason>` when an input file does not exist or cannot be
read.

### sdd-bench check

```
sdd-bench check <file>
```

Checks a task file against the table above. It does not run any test.

- One `FAIL: <id>: <field>: <reason>` line per problem. A line that is not a JSON object is
  reported as `FAIL: line N: line: ...`. A duplicate id uses the field `id`.
- Then `<k> problems in <n> lines`, where `n` counts non-blank lines.
- With no problems: `OK: <n> tasks`.
- With no task at all: `FAIL: no tasks`.

An empty file prints `FAIL: no tasks`, then `1 problems in 0 lines`.

Exit codes: 0 when the file is clean, 1 when there are problems, 2 when the file cannot be read.

### sdd-bench adapters

```
sdd-bench adapters
```

Lists the dataset adapters, one per line: `<name>  <description>`. A module in
`scripts/adapters/` that cannot be used is listed as `<file>: broken: <reason>`.

Exit code: 0.

### sdd-bench convert

```
sdd-bench convert --adapter <name> --input <file> --output <file> [--env-map <file>] [--dataset <name>] [--test-cmd <template>] [--workdir <dir>]
```

| Option | Does |
|---|---|
| `--adapter` | the adapter to use, from `sdd-bench adapters` (required) |
| `--input` | the dataset file (required) |
| `--output` | the task file to write (required). It is overwritten, but only after the whole input is read |
| `--env-map` | a JSON file that gives `test_cmd` and `env` per repository (see below) |
| `--dataset` | the name for `source.dataset`, in place of the adapter's default |
| `--test-cmd` | a dataset-wide `test_cmd` fallback, used when the env map has none |
| `--workdir` | a dataset-wide workdir fallback for image tasks, used when the env map has none |

Output, in this order:

- `SKIPPED: <instance id or line N>: <reason>` for each instance that was left out.
- `INCOMPLETE: <id>: <field>: <reason>` for each task that still breaks a rule, for example
  `INCOMPLETE: acme__widgets-7: test_cmd: missing`. Adapters that read JSONL print `FAIL:`
  instead.
- `Converted <n> tasks`, with ` (<s> skipped)` added when some instances were skipped.

Incomplete tasks are still written, so you can fix them by hand. They fail `check` until fixed.

Exit codes: 0 when nothing was skipped or incomplete, 1 when a skip (that counts) or an
incomplete task was reported, 2 for an unknown adapter, an unreadable input, or an unreadable
env map. On exit 2 nothing is written.

A skip with `counts: false` (a FeatBench instance marked `processed: false`) does not change the
exit code.

### sdd-bench validate

```
sdd-bench validate <file> [--task <id>]... [--workdir <dir>] [--keep] [--timeout <seconds>] [--report <file>]
```

| Option | Does |
|---|---|
| `--task <id>` | validate only this task. Repeat it for more tasks. A repeated id runs once |
| `--workdir <dir>` | the directory where each task's checkout is made. It must exist and be writable. Each task's folder is removed after its verdict. Without it, a temporary directory is made and removed at the end unless `--keep` is given. |
| `--keep` | keep each task's checkout (or container) and print `KEPT: <id>: <path>` |
| `--timeout <seconds>` | the limit for each command, setup, pull and test run. Default 1800 |
| `--report <file>` | write a JSON report (below) at the end of the run |

`--workdir` here is the run directory. In `convert` the same flag is a workdir for image
tasks. The two meanings are different.

`validate` first runs the same checks as `check`. If the file has any problem, it prints the
`FAIL:` lines and runs no test. Then, for each task, it runs four conditions:

| Condition | What runs | Passes when |
|---|---|---|
| C1 | `test_cmd` once for each `fail_to_pass` id, on the base commit with `hidden_tests` applied | every id fails (exit non-zero) |
| C2 | `test_cmd` for the `pass_to_pass` ids, in chunks, on the same checkout | every chunk exits 0 (an empty list passes) |
| C3 | as C1, after `reference_patch` is applied | every id passes |
| C4 | as C2, after `reference_patch` is applied | every chunk exits 0 |

A task is `valid` when C1 to C4 all pass. It is `invalid` when one fails. It is an `ERROR`
when the task cannot run, for example when a repository cannot be cloned, a base commit is not
found, setup fails, a patch does not apply, or a command times out. The conditions after an
error are `not-run`.

Output per task:

- `VALID: <id>`
- `INVALID: <id>: C1` (or C2, C3, C4). For C1 and C3 the line also lists the test ids that
  broke the rule, comma-separated: the ids that passed under C1, or the ids that failed under
  C3. For each failed condition the last 20 lines of output of the first failing run follow the
  line.
- `ERROR: <id>: <reason>`, for example `ERROR: <id>: timed out` or
  `ERROR: <id>: setup failed (exit 3)`.
- `KEPT: <id>: <path>` with `--keep`.

Then the summary: `<v> valid, <i> invalid, <e> errors`.

A file with no tasks is refused by the checks first: `FAIL: no tasks`, exit 1. A selection that
ends up empty prints `0 valid, 0 invalid, 0 errors` and exits 1. An empty benchmark never
passes.

Exit codes: 0 when every selected task is valid. 1 when a task is invalid or an error, when the
file has problems, or when the selection is empty. 2 for a usage problem: an unknown `--task`,
a missing `--workdir`, or an unreadable file. 130 when the run was interrupted with Ctrl-C.
Ctrl-C stops the running command, removes that task's checkout or container, and prints
`ERROR: <id>: interrupted`. An unwritable `--report` file exits 2 after the verdicts and the
summary are printed.

The report (`--report`) has this shape:

```json
{"schema": "sdd-bench/validate-report@1",
 "tasks": [{"id": "x", "verdict": "valid|invalid|error",
            "conditions": {"C1": "pass|fail|not-run", "C2": "...", "C3": "...", "C4": "..."},
            "failing_fail_to_pass": {"C1": ["id"], "C3": ["id"]},
            "error": null, "seconds": 12.3}]}
```

Image tasks (`env.image`) run in a container. Local tasks (`env.setup`) clone `repo` into a new
directory. The local repository is only read by `git clone`, so it is not changed.

## Retro: merged pull requests

A retro looks at the pull requests a repository has already merged, before you spend agent runs on
a benchmark. It groups them by the workflow their body records: the run-ledger line that `/sdd:ship`
writes (`<!-- sdd-ledger:v1:... -->`) names the profile that ran. For each group it reports the
median time to merge, how many pull requests had red CI, and how many follow-up fixes and reverts
came after them.

It is observational. The groups did not get the same kind of work, so a difference between them is
not caused by the workflow alone. Use the A/B runner for a fair comparison. Two commands do the work:
`collect` reads GitHub into a file, and `report` reads that file. Only `collect` talks to the
network, and only through `gh api`. Two more commands measure the gates and the skills of the
workflow itself: [`gates`](#sdd-bench-retro-gates) and [`skills`](#sdd-bench-retro-skills).

### sdd-bench retro collect

```
sdd-bench retro collect --repo <owner/name> --out <file> [--since <days>] [--no-ci]
```

| Option | Does |
|---|---|
| `--repo` | the GitHub repository, as `owner/name` (required). Each part has letters, digits, `.`, `_` or `-` |
| `--out` | the `sdd-bench/prs@1` file to write (required). Parent folders are created. An existing file is replaced |
| `--since` | the window, in whole days. Default 90. It is a positive number. The window starts at now minus that many days |
| `--no-ci` | make no commit or check-run requests. Every `ci_failed_commits` is written as `null` |

Collect needs `gh` installed and signed in to GitHub. It lists the closed pull requests updated in
the window, keeps the ones merged in the window, and reads each one's title, body, dates and sizes.
Unless `--no-ci` is given, it also reads the commits of each pull request and their check runs. A
commit counts as red when any of its check runs has the conclusion `failure` or `timed_out`.

When it works, it prints `Collected <n> merged pull requests from <owner/name>`. Pull requests
are written sorted by number.

Errors:

- `error: gh not found` when `gh` is not installed.
- `error: gh api <path>: <first line of its error output>` when a `gh api` call fails. When it
  printed nothing, the text is `error: gh api <path>: exit <code>` instead.
- `error: gh api <path>: output is not JSON` when a `gh api` call succeeds but its output is not JSON.
- `error: gh api <path>: unexpected response` when the JSON lacks a field the report needs, or a field
  has the wrong type, for example a `merged_at` that is not a date-time.
- `error: SDD_BENCH_NOW: must be an ISO 8601 date-time with seconds and an offset: <value>` when
  `SDD_BENCH_NOW` is set to a value that is not one (see [The clock](#the-clock-sdd_bench_now)).
- A `--since` that is not a positive whole number, or a `--repo` not of the form above, is a usage
  error. It is reported before any request is made.

On any error, an existing `--out` file is left unchanged.

Exit codes: 0 when the file is written. 2 for a usage error, a missing `gh`, a failing or unreadable
`gh api` call, or an invalid `SDD_BENCH_NOW`.

### sdd-bench retro report

```
sdd-bench retro report <file> [--clone <path>] [--escapes <path>] [--fix-window <days>] [--out <path>] [--json <path>]
```

| Option | Does |
|---|---|
| `<file>` | the `sdd-bench/prs@1` file that `collect` wrote (required) |
| `--clone` | a local clone of the repository. It must be a git work tree. It adds the follow-up fixes and reverts (see below) |
| `--escapes` | the path to the sdd plugin's `escapes.py`. Default: `sdd/scripts/escapes.py` in the same plugins folder as the bench plugin. Used only with `--clone` |
| `--fix-window` | how many days after a merge a fix commit still counts as a follow-up. A positive whole number. Default 14 |
| `--out` | the Markdown report to write. Default `bench-results/retro-<owner>-<name>.md`, in the current directory. Parent folders are created. An existing file is replaced |
| `--json` | also write the JSON report, `sdd-bench/retro@1` (see below). Parent folders are created |

It prints `Wrote <path>` when the report is written. It makes no network request.

Follow-up fixes and reverts need `--clone`. The clone's `escapes.py` runs in the clone and traces each
later `fix(...)` commit back to the pull request whose lines it changed. Then the first-parent subjects
of the branch `branching.mainBranch` from the clone's `.claude/sdd/config.json` are read, or `main` when
that file or key is missing. That is the same branch `escapes.py` uses. A subject that starts `Revert "` counts against the pull request
whose `(#N)` ends its quoted part, for example `Revert "feat: x (#12)" (#15)` counts against 12. Reverts
are not limited to the fix window. `escapes.py` must be found beside the
bench plugin, that is at `sdd/scripts/escapes.py` in the same plugins folder, or be given with
`--escapes`. The `sdd` plugin's copy is used as it is; the bench plugin does not copy its logic.

Without `--clone`, the follow-up and revert columns show `n/a` and the report says "Follow-up fixes
and reverts need --clone."

Follow-up fixes and reverts count only pull requests whose squash commit subject ends with `(#N)`.
A repository that merges some other way shows 0 there, and the report says so.

The Markdown report has, in order: the title `# Retro: <owner/name>`, a line `Window: <since> to
<collected_at>. Fix window: <days> days.`, the sentence "Observational: the groups did not get the same
kind of work, so differences are not caused by the workflow alone. Use the A/B runner for a fair
comparison.", then either "Follow-up fixes and reverts count only pull requests whose squash commit
subject ends with (#N)." (with `--clone`) or the sentence "Follow-up fixes and reverts need --clone."
(without it), and then two tables.

`## By workflow` has one row per group that has pull requests. The groups come in this order:
`sdd-strict`, `sdd-standard`, `sdd-fast`, `sdd`, `none`, `ledger-unreadable`. The columns are:

- `Workflow`: the group. `sdd` is a ledger with no profile or an unknown one. `none` has no ledger
  line. `ledger-unreadable` has a ledger line that does not decode.
- `PRs`: how many pull requests are in the group.
- `Median hours to merge`: the median of the hours from creation to merge, one decimal.
- `PRs with red CI`: the percent of the group's pull requests whose red-commit count is known. `n/a`
  when no count is known, for example when `collect` used `--no-ci`.
- `Median red commits`: the median number of commits with a red check run.
- `PRs with a follow-up fix`: the percent of all the group's pull requests that a later fix commit
  touched. `n/a` without `--clone`.
- `Reverts`: the total number of reverts in the group. `n/a` without `--clone`.
- `Median lines changed`: the median of additions plus deletions.

Percents are whole numbers, rounded half up, written as `<count> (<p>%)` in the table. A median leaves
out unknown values. With no known value the median is `n/a`.

`## Pull requests` has one row per pull request, sorted by number, with the columns `PR` (`#N`),
`Workflow`, `Hours to merge`, `Red commits`, `Follow-up fixes`, `Reverts`, `Lines changed` and `Title`.
A `|` in a title is escaped.

A file with no pull requests gives the title, the window and the observational sentence, then
`No merged pull requests in the window.` It does not run `escapes.py` or git.

Errors: a file that cannot be read, is not valid JSON, or whose top level is not an object is
`error: <file>: <reason>`. A file that breaks a rule of `sdd-bench/prs@1` is `error: <file>: <field
path>: <reason>`, for the first problem found. A `--clone` that is not a git work tree is
`error: --clone <path>: not a git work tree`. A missing `escapes.py` is `error: escapes.py not found at
<path>`. An `escapes.py` that fails is `error: escapes.py failed (exit <code>): <first line of its error
output>`. A `git log` on the clone that fails is `error: git log failed (exit <code>): <first line of its
error output>`; it runs after `escapes.py`. The checks run in that order, and an error writes no report.
A `--fix-window` that is not a positive whole number is a usage error.
`error: SDD_BENCH_NOW: ...` is also possible, before anything else is read (see the clock below).

Exit codes: 0 when the report is written. 2 for a usage error, an unreadable or invalid file, an invalid
`SDD_BENCH_NOW`, or a clone, `escapes.py` or `git log` that fails.

### sdd-bench retro gates

```
sdd-bench retro gates <prs file>... [--clone <owner/name>=<path>]... [--window <days>] [--rolling <days>] [--min-runs <n>]
                      [--escapes <path>] [--fix-window <days>] [--out <path>] [--json <path>]
```

`gates` reads one `sdd-bench/prs@1` file per repository and reports what each gate of `/sdd:ship`
cost and found: the run-ledger line says which stages ran, were skipped or failed, and the cost line
(`<!-- sdd-cost:v1:... -->`) says what each stage took and what its review passes found. It runs no
agents and makes no network request.

| Option | Does |
|---|---|
| `<prs file>...` | one or more files that `collect` wrote, one per repository (required) |
| `--clone` | a local clone of one of those repositories, as `owner/name=path`. Repeatable. It adds the later fixes |
| `--window` | the short window in days. Default 14. Not above `--rolling` |
| `--rolling` | the long window in days. Default 28. The signals are computed over it |
| `--min-runs` | runs with findings a judged stage needs before it gets another signal than `watch`. Default 20 |
| `--escapes` | the path to the sdd plugin's `escapes.py`, as for `report`. Used only with `--clone` |
| `--fix-window` | how many days after a merge a fix commit still counts. Default 14 |
| `--out` | the Markdown report to write. Default `bench-results/gates.md`, in the current directory. Parent folders are created. An existing file is replaced |
| `--json` | also write the JSON report, `sdd-bench/gates@1` (see below) |

It prints `Wrote <path>` when the report is written.

A pull request is in a window when its `merged_at` is between now minus the window and now (see
[The clock](#the-clock-sdd_bench_now)). A **ship run** is a merged pull request with a readable ledger
or cost line; the last line of each kind in the body counts. A line that does not decode, or that has
a field of the wrong type, is counted in the `Unreadable` column and the rest of the report is made.

The report has, in order: a coverage table per window and repository (merged pull requests, ship runs,
ledgers, cost records, records with findings, unreadable); totals (ship runs, median active minutes,
stops and waiting minutes); two stage tables per window; the skip and failure reasons of the rolling
window; the signals; the later fixes; and notes. With no ship runs in either window it says
`No ship runs in either window.` and has no signals.

The first stage table of a window holds the ledger results, the second cost and findings. Each lists
only the stages that have them, and is one line saying so when none has.

- `Ran`, `Skipped` and `Failed` come from the ledger. A stage recorded as ran with an exit code other
  than 0 counts as failed. The ledger keeps only the last result of a stage, so a failure fixed before
  the merge is not visible.
- `Median minutes` and `Median fix rounds` come from the cost lines.
- The columns from `Runs with findings` on are for the judged stages (`critique`, `qa`, `explore`,
  `review`) and the document stages (`spec`, `plan`); for other stages they are `-`. A record with no
  findings for a stage is left out of them, not counted as zero; with no run with findings they are
  `n/a`. `Bugs` are fixed plus open. `Minutes per bug` is the stage's minutes in the runs with findings
  over its bugs, `n/a` with no bugs.

The reasons are listed per stage: the 3 most common, with their counts, each cut to 120 characters
(ending in `...` when cut), then how many more there are. `--json` keeps every one in full.

A stage name this version does not know is ignored.

Later fixes are the `fix(...)` commits that `escapes.py` traces to a ship run of that repository merged
in the rolling window. A fix that traces to several pull requests is one line naming all of them. A repository without `--clone` is named in the notes, and so is a file whose
`since` is later than the start of the rolling window.

The signals are candidates for a person to read, not decisions. `fix` can come with one of the others.
For a judged stage the first rule that matches of `watch`, `keep`, `scale`, `cut` applies.

| Signal | Rule |
|---|---|
| `fix` | any stage: a merged pull request whose last status is `failed`; or skipped in at least 3 ship runs and at least 25% of the runs that list it, not counting reasons that start `profile ` or `effort ` or contain `not set`, `unset` or `not configured` (in any case); or, for a judged stage, at least 3 false alarms that outnumber its bugs |
| `watch` | a judged stage with fewer than `--min-runs` runs with findings |
| `keep` | a judged stage with bugs in at least 50% of its runs, or at most 30 minutes per bug |
| `scale` | a judged stage with bugs in at least 10% of its runs; `review` with any share |
| `cut` | the judged stages left over |
| `read` | a document stage with findings: document points are not bugs, so someone reads them |

With no ship runs in the rolling window there are no signals.

Errors, all `error: ...` with exit 2 and no report written: a file that cannot be read or is not valid
`sdd-bench/prs@1` (the texts of `report`); `two files for the repository <owner/name>`;
`--clone <owner/name>: no file is for this repository`; `--clone <owner/name>: given twice`;
`--clone <owner/name>: <path>: not a git work tree`; `--window <n> must not be above --rolling <m>`; a missing or
`escapes.py` (as for `report`); a failing `escapes.py` or `git` in one clone,
as `--clone <owner/name>: <reason>`, where the reason is the text `report` prints; an invalid `SDD_BENCH_NOW`; and an output that cannot be
written. A `--clone` value without `=` is a usage error.

Exit codes: 0 when the report is written, also when there is nothing to measure. 2 otherwise.

#### The sdd-bench/gates@1 JSON

`--json` writes one object with `schema: "sdd-bench/gates@1"` and these keys:

- `now`, `window_days`, `rolling_days`, `min_runs`, `fix_window`.
- `window` and `rolling`, each with:
  - `repos`: `repo`, `merged_prs`, `ship_runs`, `ledger`, `cost`, `findings`, `unreadable`.
  - `totals`: `ship_runs`, `cost_records`, `stops_recorded`, `median_active_minutes`, `median_stops`,
    `median_waited_minutes`.
  - `stages`: `stage` and three objects, each `null` when it does not apply:
    `ledger` (`listed`, `ran`, `skipped`, `failed`, and `rows`, every skip and failure as `repo`, `pr`,
    `status`, `reason`), `cost` (`runs`, `median_minutes`, `median_fix_rounds`) and `findings`
    (`runs`, `passes`, `runs_with_bug`, `bugs`, `fixed`, `open`, `test_gaps`, `doc_points`,
    `false_alarms`, `minutes`, `minutes_per_bug`; all but `runs` are `null` when `runs` is 0).
- `signals`: `stage`, `signal`, `why` (the text of the table) and `numbers`, the stage's rolling
  numbers: `listed`, `failed`, `skipped`, `counted_skips` for a ledger stage, and `runs`,
  `runs_with_bug`, `bugs`, `false_alarms`, `doc_points`, `minutes`, `minutes_per_bug` for a judged or
  document stage.
- `later_fixes`: `repo`, `pr`, `sha`, `subject`.
- `harness_versions`: `version` (`null` when not recorded) and `runs`, the cost records of the rolling
  window.
- `notes`: a list of strings.

### sdd-bench retro skills

```
sdd-bench retro skills --logs <folder>... --skills <folder> [--since <days>] [--json <path>]
```

| Option | Does |
|---|---|
| `--logs` | folders of Claude Code session logs (required). Every `*.jsonl` file under them is read |
| `--skills` | the folder that holds the skills, each as `<name>/SKILL.md` (required) |
| `--since` | the window in whole days. Default 28 |
| `--json` | also write `sdd-bench/skills@1`. Parent folders are created |

It prints a table of every skill in the folder with its uses and sessions in the window, zero
included, then `Read <n> log files.` A use is a `Skill` tool call or a typed slash command. A typed
command counts when the log holds it in the `<command-name>` form, which is how Claude Code stores it;
plain text that starts with a slash does not count. A logged name matches a skill after
a leading `/` and everything up to a `:` are dropped, or after a further `sdd-`, `game-art-` or
`render-` is dropped; the former `render-init` counts for `game-art-init`; any other name is ignored. A line that is not valid, or has no timestamp, is skipped. Only
skill names and counts are printed or written, never other session text.

The JSON has `schema`, `since`, `now`, `log_files` (the number of log files read) and `skills`, a list
of `name`, `uses` and `sessions`.

Errors: `error: --logs <folder>: not a folder`, `error: --skills <folder>: not a folder`,
`error: --skills <folder>: no <name>/SKILL.md folders`,
`error: no session logs (*.jsonl) under <folders>` when no log file can be read under the `--logs`
folders (nothing is written, since zeros would read as unused skills), an invalid `SDD_BENCH_NOW`, or
an output that cannot be written. Exit codes: 0 when the counts are printed, 2 otherwise.

### The sdd-bench/prs@1 file

`sdd-bench/prs@1` is one JSON object. `collect` writes it, and another code host can write the same
file to feed the report. The top level has these fields:

| Field | Type | Rule |
|---|---|---|
| `schema` | string | exactly `sdd-bench/prs@1` |
| `repo` | string | `owner/name`: two non-empty parts of letters, digits, `.`, `_` or `-` |
| `since` | string | date-time: the start of the window |
| `collected_at` | string | date-time |
| `prs` | list of objects | may be empty |

Each entry of `prs` has these fields:

| Field | Type | Rule |
|---|---|---|
| `number` | integer | positive, unique in the file |
| `title` | string | |
| `body` | string | empty string when the pull request has no body |
| `created_at` | string | date-time |
| `merged_at` | string | date-time, not before `created_at` |
| `commits` | integer | 0 or more |
| `additions`, `deletions` | integer | 0 or more |
| `ci_failed_commits` | integer or null | 0 to `commits`; null when not collected |

A date-time is an ISO 8601 date-time with seconds and an offset, `Z` or `±HH:MM`, as GitHub returns
them. All fields are required. A JSON boolean is not an integer. Unknown extra fields are kept and
ignored, so a later version can add fields.

The first problem found is reported as `error: <file>: <field path>: <reason>`, with paths such as
`prs[3].merged_at`, counted from 0. The top-level fields are checked in table order, then each entry
in list order, with its fields in table order.

### The sdd-bench/retro@1 JSON

`--json` writes one JSON object with `schema: "sdd-bench/retro@1"`. It has these keys:

- `repo`, `since`, `collected_at`: strings, as in the `prs@1` file.
- `fix_window`: an integer, the fix window in days.
- `clone`: a boolean, true when `--clone` was given.
- `groups`: a list, in table order, of objects with `group`, `prs`, `median_hours_to_merge`,
  `prs_with_red_ci`, `prs_with_red_ci_known`, `median_red_commits`, `prs_with_followup_fix`, `reverts`
  and `median_lines_changed`.
- `prs`: a list, sorted by number, of objects with `number`, `group`, `hours_to_merge`, `red_commits`,
  `followup_fixes`, `reverts`, `lines_changed` and `title`.

Counts are integers. Medians and hours are numbers rounded to one decimal. An unknown value is `null`,
for example the follow-up counts without `--clone`.

### The clock: SDD_BENCH_NOW

"Now" is the current UTC time. Set `SDD_BENCH_NOW` to an ISO 8601 date-time with seconds and an offset,
such as `2026-12-19T12:00:00Z`, to use that time instead. `collect` uses it for the start of the
window and for `collected_at`. `report` uses it to work out the days it passes to `escapes.py`, and
`gates` and `skills` use it for their windows. A value that is not such a date-time is refused by all
four commands, before any file is read or request made: it prints
`error: SDD_BENCH_NOW: must be an ISO 8601 date-time with seconds and an offset: <value>` and exits 2.
Set it in tests to make the output the same every run.

## The harness-review skill

`/bench:harness-review [--config <path>] [--report-only]` runs `retro collect`, `gates` and `skills` over the
repositories named in `harness-review/config.json`, sorts the later fixes, and writes a report with
ranked actions into a results folder, for example every two weeks. Each action has its evidence, the
harness file, the risk and how to undo it. The next review shows whether an approved action helped.
It never changes the harness: an approved action becomes a change description for `/sdd:ship`.
The settings file and the steps are in [the skill](skills/harness-review/SKILL.md).

## Org dataset: mine and curate

`mine` turns your organization's merged pull requests into candidate tasks, so the benchmark has
tasks from your own work next to the public datasets. A merged pull request that changed test files
already holds most of a task: the commit before its squash commit is the base, its test changes are
the hidden tests, the rest of the change is the reference solution, and its description says what
was wanted. `mine` writes these as `sdd-bench/task@1` candidates with a drafted prompt, and a review
sheet that a person edits. `curate` keeps the candidates that were approved and that `validate`
found valid.

Neither command makes a network request. `mine` reads the `sdd-bench/prs@1` file from `retro collect`
and a local clone, and runs only read-only git commands on the clone. `curate` reads files only.

### sdd-bench mine

```
sdd-bench mine <file> --clone <path> --out <candidates.jsonl> [--review <sheet.md>] [--test-cmd <cmd>] [--env-map <file>] [--setup <cmd> | --image <img> --workdir <dir>] [--branch <b>] [--test-pattern <glob>]... [--p2p others|none]
```

| Option | Does |
|---|---|
| `<file>` | the `sdd-bench/prs@1` file that `retro collect` wrote (required) |
| `--clone` | a local clone of the repository (required). A folder inside the work tree also works |
| `--out` | the candidates file to write, `sdd-bench/task@1` JSON Lines (required). Parent folders are created. An existing file is replaced |
| `--review` | also write the review sheet (see [The review sheet](#the-review-sheet)) |
| `--test-cmd` | the test command. It must contain `{tests}`, which is replaced by the test file paths. It wins over the env map |
| `--env-map` | an env map file (see [Environment and the env map](#environment-and-the-env-map)). The entry for the file's repository is used |
| `--setup` | the environment as `{"setup": <cmd>}`. It cannot be combined with `--image` |
| `--image`, `--workdir` | the environment as `{"image": ..., "workdir": ...}`. Give both or neither |
| `--branch` | the branch whose history is read. Default: `branching.mainBranch` from the clone's `.claude/sdd/config.json`, else `main` |
| `--test-pattern` | a test file glob. Repeat it for more than one. It wins over `test.filePattern` in the clone's config |
| `--p2p` | `others` (default): the other test files in the base tree are the pass-to-pass tests. `none`: `pass_to_pass` is empty |

A test file is a path that matches `--test-pattern` when given, else `test.filePattern` from the
clone's config (comma-separated), else `**/*.test.*`, `**/*.spec.*`, `**/*_test.*` and `**/test_*.py`.
A path under a `__pycache__` folder is never a test file.

For a pull request N, the squash commit is the newest commit on the branch's first-parent history
whose subject ends `(#N)`. The candidate's fields come from it:

- `id` is `org/<name>#<N>`. `source` is `{"adapter": "org", "dataset": "<owner>/<name>"}`, and `repo`
  is `https://github.com/<owner>/<name>.git`.
- `base_commit` is the first parent of the squash commit, as a full sha. A merge commit uses its first parent.
- `prompt` is drafted as described below. `prompt_kind` is `feature` when the title starts with
  `feat:`, `feat(scope):` or `feat!:` (case-sensitive), else `issue`.
- `hidden_tests` is the diff of the changed test files. `reference_patch` is the diff of every other changed file.
- `fail_to_pass` is the changed test files that exist in the squash commit (added or modified), sorted.
  Deleted files are left out.
- `pass_to_pass` follows `--p2p` (see the table).
- `tags` is `["org"]`, plus the workflow group from the run-ledger line in the body when there is one:
  `sdd-strict`, `sdd-standard`, `sdd-fast`, `sdd`, or `ledger-unreadable` for a line that does not decode.
  These are the groups `retro report` uses.
- `size` is the lines added plus removed in the reference patch: `small` below 50, `medium` below 300, else `large`.
- `created_at` is the pull request's `merged_at`, and `review` is `pending`.

**The prompt.** It comes from one of two sources:

- When exactly one changed file is added or modified and is named `requirements.md`, the prompt is that
  file's text at the squash commit, without its `**Status:**` and `**Last Updated:**` lines.
- Otherwise it is drafted from the pull request. The title loses its Conventional Commits prefix, then a
  blank line, then the body with these removed: HTML comments (the run-ledger line too), fenced code blocks,
  everything from a `## Verification` line to the end, attribution and "Generated with" lines, bare URLs
  and table lines. Inline code spans are removed, and so is each word that has a `/` and a `.` (a file
  path or a URL). Runs of blank lines become one.

The drafted text is a fixed transformation, not a model's writing, so it can read awkwardly. The review
sheet is where a person fixes it. An empty result falls back to the title without its prefix, and then
to the full title.

**Skipped pull requests.** A pull request that is not eligible is skipped with the first reason that
applies, checked in this order:

1. `no squash commit`: no commit on the branch's first-parent history ends `(#N)`.
2. `revert`: the squash commit's subject starts `Revert "`.
3. `root commit`: the squash commit has no parent.
4. `no test change`: no changed file is a test file.
5. `tests only`: every changed file is a test file or a Markdown file.
6. `no test file left`: every changed test file was deleted.
7. `test patch has no text diff`: the hidden tests have no text diff, for example only binary files.
8. `reference patch has no text diff`: the reference patch has no text diff, for example only a mode change.

**Environment.** Flags win over the env map, and the env map wins over the default:

- `env`: `--setup` gives `{"setup": <cmd>}`. Otherwise `--image` and `--workdir` give
  `{"image": ..., "workdir": ...}`. Otherwise the map entry's `env` for the file's repository. Otherwise
  `{"setup": "true"}`.
- `test_cmd`: `--test-cmd`, else the map entry's `test_cmd`. With neither, mine stops.

An empty `--setup`, `--image` or `--workdir` value is refused.

**Output.** Candidates are written in number order, one line each, and every line passes
`sdd-bench check`. For each skipped pull request mine prints `SKIPPED: #<N>: <reason>`, in number order,
then `Mined <k> candidate tasks (<s> skipped)`. With no candidates the file is empty.

**Errors.** These are checked in this order, before anything is written. Each prints its message and exits 2.

1. A usage error: a missing `--clone` or `--out`, a `--p2p` that is not `others` or `none`, `--setup`
   with `--image`, or `--image` without `--workdir` (or the reverse).
2. The prs file is not valid: `error: <file>: ...`, the same texts as `retro report`.
3. The env map cannot be read or is not valid: `error: <file>: ...`.
4. `error: no test command: give --test-cmd or an --env-map entry with test_cmd`
5. `error: test command must contain {tests}`
6. An env that is not one of the two forms. From the map: `error: env map entry for <owner/name>: env must be {"setup"} or {"image", "workdir"}`. From a flag: `error: env setup must be a non-empty string` or `error: env image and workdir must be non-empty strings`.
7. `error: --clone <path>: not a git work tree`
8. `error: branch <branch> not found`
9. A git command fails while mining, for example a commit missing from a shallow clone:
   `error: git <subcommand> failed (exit <code>): <first line of its error output>`

On any error the output file and the review sheet are left unchanged.

Exit codes: 0 when the candidates are written. 2 for a usage error, an unreadable or invalid input, or a
git command that fails.

### The review sheet

`mine --review <sheet.md>` writes one section per candidate, in file order:

```markdown
# Review: <owner>/<name>

Set Status to approved or rejected and edit the prompt between the markers; curate uses the edited prompt.

## <id>
Status: pending
Source: #<N> <title>
<!-- prompt -->
<prompt text>
<!-- /prompt -->
```

`<id>` is the candidate's id, `org/<name>#<N>`. To review a candidate:

- Change the `Status:` line to `Status: approved` or `Status: rejected`. The value is not case-sensitive,
  so `Approved` works. Only the first `Status:` line of a section counts.
- Edit the prompt between the two markers. Curate writes the edited text, with surrounding whitespace
  removed. Inside the markers a line that looks like a heading is prompt text, so a spec
  prompt can keep its own `## Goals` headings. The two marker lines are matched with surrounding
  spaces and tabs removed, so a trailing space after `<!-- /prompt -->` does not matter. To let a prompt
  quote the markers, mine writes a prompt line that is a marker (optionally already backslashed) with one
  extra backslash before its first non-blank character, and curate removes one; leave those backslashes
  in place when you edit.
- Keep one section for each candidate, with both markers and a `Status:` line. Sections for ids that are
  not candidates are ignored, whatever they contain. Text before the first section is ignored.
- An opening `<!-- prompt -->` with no closing marker hides every later section, so those candidates
  are dropped as `not in the review sheet`.

### sdd-bench curate

```
sdd-bench curate <candidates.jsonl> --review <sheet.md> --report <report.json> --out <tasks.jsonl>
```

| Option | Does |
|---|---|
| `<candidates.jsonl>` | the candidates file that `mine` wrote (required) |
| `--review` | the edited review sheet (required) |
| `--report` | the `sdd-bench/validate-report@1` file from `sdd-bench validate --report` (required) |
| `--out` | the final task file to write (required). Parent folders are created. An existing file is replaced |

For each candidate, in file order, curate keeps it when its sheet status is `approved` and its validate
verdict is `valid`. A kept task gets the sheet's prompt and loses its `review` field. Each candidate prints
one line, `KEPT: <id>` or `DROPPED: <id>: <reason>`. The reason is the first of these that applies:

1. `not in the review sheet`
2. `status <status>` for any status other than `approved`, for example `status pending`
3. `not in the report`
4. `verdict <verdict>` for any verdict other than `valid`, for example `verdict invalid`
5. `empty prompt`

Then it prints `Curated <k> of <n> candidates`. A candidates file with no tasks gives
`Curated 0 of 0 candidates` and an empty output file.

Errors, each printed as `error: <file>: <reason>` (naming the id where there is one), with nothing written
and exit 2:

- a candidates line that breaks the `sdd-bench/task@1` rules;
- a sheet section for a candidate that has no prompt markers, no `Status:` line, or a second section for
  the same id;
- a report that is not a JSON object with the schema `sdd-bench/validate-report@1` and a `tasks` list, an
  entry without a string `id` and `verdict`, or two entries for one id.

Exit codes: 0 when the file is written. 2 for any error above.

### The org workflow

1. Collect the merged pull requests with `sdd-bench retro collect --repo <owner/name> --out prs.json` (needs `gh`).
2. Mine the candidates: `sdd-bench mine prs.json --clone <path> --out candidates.jsonl --review review.md --test-cmd '<command with {tests}>'`.
   This also writes the review sheet.
3. Edit the review sheet: approve or reject each candidate, and fix its prompt.
4. Validate: `sdd-bench validate candidates.jsonl --report report.json`. Validate clones each task's
   `repo` and runs its tests, so it needs git access to the repository.
5. Curate: `sdd-bench curate candidates.jsonl --review review.md --report report.json --out tasks.jsonl`,
   then `sdd-bench check tasks.jsonl`.

A worked example, with placeholder names. `example-org/example-repo` is cloned at `~/src/example-repo`.
Its pull request #1, `feat: add x`, changes `src/x.py` and adds `tests/test_x.py`. Pull request #2
changes only `README.md`, and #3 has no squash commit.

```sh
sdd-bench mine prs.json --clone ~/src/example-repo --out candidates.jsonl --review review.md --test-cmd 'python3 -B -m pytest -q {tests}'
# edit review.md: approve #1 and fix its prompt (see below)
sdd-bench validate candidates.jsonl --report report.json
sdd-bench curate candidates.jsonl --review review.md --report report.json --out tasks.jsonl
sdd-bench check tasks.jsonl
```

```text
SKIPPED: #2: no test change
SKIPPED: #3: no squash commit
Mined 1 candidate tasks (2 skipped)
VALID: org/example-repo#1
1 valid, 0 invalid, 0 errors
KEPT: org/example-repo#1
Curated 1 of 1 candidates
OK: 1 tasks
```

`-B` stops pytest from writing bytecode, so an edit made within a second of an earlier run is not
missed by `validate`.

The drafted section for #1 leaves out `` `x()` `` and `src/x.py`:

```markdown
## org/example-repo#1
Status: pending
Source: #1 feat: add x
<!-- prompt -->
add x

Adds so callers get 2.

The old code returned 1, see
<!-- /prompt -->
```

The reviewer adds the missing words and approves it:

```markdown
## org/example-repo#1
Status: approved
Source: #1 feat: add x
<!-- prompt -->
add x

Adds x so callers get 2.

The old code returned 1.
<!-- /prompt -->
```

## Environment and the env map

Every task needs a way to run its tests. That is `env` and `test_cmd`. `convert` fills them
in from three places. The first one that gives a value wins.

For `env`:

1. the instance's own image (`image_name` or `docker_image` in the dataset). It replaces the
   map's image.
2. the env map entry's `env`.
3. `--workdir`, then `/testbed`, for the workdir of an image task.

For `env.setup` (only when no image was found): the env map entry's `env.setup`.

For `test_cmd`:

1. the env map entry's `test_cmd`
2. `--test-cmd`
3. the adapter default. `featbench` uses `python -m pytest -q {tests}`. `swebench` has none,
   so an instance with no map entry is `INCOMPLETE`.

The flags `--test-cmd` and `--workdir` are dataset-wide fallbacks. They apply to every instance
that the env map does not cover.

The env map is a JSON object. Its keys are `owner/name` or `owner/name@<version>`. An instance
uses the versioned key when it has a `version` and that key exists. Otherwise it uses the plain
`owner/name` key. Each value is an object with optional `test_cmd` and `env`:

```json
{
  "acme/widgets": {
    "test_cmd": "python -m pytest -q {tests}",
    "env": {"setup": "pip install -e ."}
  },
  "acme/widgets@1.2": {
    "test_cmd": "python -m pytest -q -x {tests}",
    "env": {"image": "registry.example.com/widgets:1.2", "workdir": "/app"}
  }
}
```

An entry that is not an object makes the map unreadable (exit 2). An `env` must use one form,
image or setup. A `test_cmd` without `{tests}` is not rejected at load time. The task fails
`check` and is reported `INCOMPLETE`.

## Adapters

An adapter converts one dataset format to `task@1`. The CLI finds adapters on its own, so a new
one needs no other change.

To add one, create a module in `scripts/adapters/`. The file name must not start with `_`
(those are helpers). The module defines:

- `NAME`: a string, unique across adapters, used with `--adapter`
- `DESCRIPTION`: a string, one line, shown by `sdd-bench adapters`
- `convert(path, options)`: reads the file at `path` and returns a dict:

```python
{"tasks": [task, ...],
 "skipped": [{"ref": "instance-id", "reason": "why", "counts": True}, ...],
 "problems": [...]}
```

`options` always has the keys `env_map` (a dict, empty when `--env-map` was not given),
`dataset`, `test_cmd` and `workdir` (each a string or None). An adapter ignores the keys it does
not use.

- `tasks` are dicts in the task@1 form. A task may carry a private key `_line` (its line in
  JSONL input) or `_task` (its position in a JSON array). The CLI uses it as the reference in
  problem lines, and removes both keys before writing.
- `skipped` lists instances left out. `counts: false` marks a deliberate skip that does not
  change the exit code.
- `problems` is optional. It holds file-level problems, such as a non-object JSONL line.
  Each problem is a `taskfmt.Problem` (position, reference, field, reason). An adapter may set
  `PROBLEM_PREFIX` (default `INCOMPLETE`). The `jsonl` adapter sets `FAIL`.

An adapter raises `adapters._common.InputError(message)` for an unreadable or unparseable input.
The CLI turns that into exit 2 with nothing written.

The CLI, not the adapter, checks the tasks with the same rules as `check`. So every adapter
gets the same rules, and a duplicate id from any adapter is reported.

## Worked examples

Both examples run from the repository root. Here `sdd-bench` stands for
`python3 plugins/bench/scripts/sdd-bench`.

### SWE-bench-schema data (`swebench`)

A JSONL file, or a JSON array, with one instance per line. The test lists may be JSON arrays
or JSON-encoded strings, as Hugging Face exports write them.

```json
{"instance_id": "acme__widgets-7", "repo": "acme/widgets", "version": "1.2", "base_commit": "9f1c2d3", "problem_statement": "The counter drops the last widget.", "patch": "diff --git a/w.py b/w.py\n--- a/w.py\n+++ b/w.py\n@@ -1,2 +1,2 @@\n def count(items):\n-    return len(items) - 1\n+    return len(items)\n", "test_patch": "diff --git a/tests/test_w.py b/tests/test_w.py\n--- a/tests/test_w.py\n+++ b/tests/test_w.py\n@@ -1,3 +1,6 @@\n from w import count\n+\n+def test_last():\n+    assert count([1, 2]) == 2\n", "FAIL_TO_PASS": "[\"tests/test_w.py::test_last\"]", "PASS_TO_PASS": "[\"tests/test_w.py::test_first\"]", "created_at": "2026-01-05T10:00:00Z"}
```

An env map for the repository (the key `acme/widgets` also covers every version):

```json
{"acme/widgets": {"test_cmd": "python -m pytest -q {tests}", "env": {"setup": "pip install -e ."}}}
```

Convert it:

```sh
sdd-bench convert --adapter swebench --input swe.jsonl --output widgets.jsonl --env-map env-map.json --dataset swe-widgets
sdd-bench check widgets.jsonl
sdd-bench validate widgets.jsonl --report report.json
```

The first two commands print this (the `validate` run needs git and network access to clone the repository):

```text
Converted 1 tasks
OK: 1 tasks
```

The task has `id` `acme__widgets-7`, `prompt_kind` `issue`, `repo`
`https://github.com/acme/widgets.git`, and `source` `{"adapter": "swebench", "dataset": "swe-widgets"}`.
`hidden_tests` comes from `test_patch`, and `reference_patch` from `patch`. The
`fail_to_pass` and `pass_to_pass` strings are parsed as lists.

If an instance's repository has no map entry, the output has `INCOMPLETE: acme__widgets-7: env: missing`
and `INCOMPLETE: acme__widgets-7: test_cmd: missing`, and the command exits 1. The task is still
written, so you can add the entry and convert again.

### FeatBench (`featbench`)

FeatBench instances carry per-file diffs, as the GitHub files API returns them, and usually a
`docker_image`:

```json
{"instance_id": "feat-42", "repo": "acme/widgets", "version": "2", "base_commit": "5e6f7a8", "problem_statement": "Add a reset method to the counter.", "patch": [{"filename": "widgets/counter.py", "status": "modified", "patch": "@@ -1 +1,4 @@\n..."}], "test_patch": [{"filename": "tests/test_reset.py", "status": "added", "patch": "@@ -0,0 +1,3 @@\n+..."}], "FAIL_TO_PASS": ["tests/test_reset.py::test_reset"], "PASS_TO_PASS": ["tests/test_counter.py::test_add"], "created_at": "2026-02-01T09:30:00Z", "docker_image": "registry.example.com/featbench/widgets:2"}
```

Convert it. The workdir is `/testbed` unless the env map or `--workdir` says otherwise:

```
sdd-bench convert --adapter featbench --input feat.json --output feat.jsonl --workdir /testbed
sdd-bench validate feat.jsonl --task feat-42 --timeout 900 --keep
```

The per-file diffs are joined in order into one unified diff for `reference_patch` and one for
`hidden_tests`. A file marked `added` gets a `new file mode` header. A file marked `renamed`
uses its `previous_filename` in the header. The `test_cmd` is `python -m pytest -q {tests}`
unless the env map or `--test-cmd` gives another. An instance with `processed: false` is
skipped and does not change the exit code. An instance without a `docker_image` needs an env
map entry for its `env`.

### A task file that is already in task@1 form (`jsonl`)

```
sdd-bench convert --adapter jsonl --input mine.jsonl --output mine-checked.jsonl
```

Each task is written unchanged. Each problem is printed as `FAIL: <id>: <field>: <reason>`, and
the command exits 1 when there was a problem.

## Trust

**Read a task file from an untrusted source before you validate it.**

`validate` runs `env.setup`, `test_cmd` and the `sh -c` commands the task names. These are shell
commands, and they run on your machine with your permissions. For an image task they run inside
the container instead. `check` and `convert` do not run them.

`hidden_tests` and `reference_patch` are applied with `git apply`. A local `repo` path is cloned
with `git clone`. Read those fields too.

Convert a dataset only from sources you trust, and review the output file before you validate it.
