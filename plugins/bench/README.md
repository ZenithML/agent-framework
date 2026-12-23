# bench

Benchmark coding agents on tasks you choose.

You can compare a plain agent with an agent that runs `/sdd:ship`. You can run both on your
organization's own tasks, and on public datasets so the results can be compared with other
projects. Every dataset goes into one task format, `sdd-bench/task@1`.

This release covers the task format, the converters, `validate`, and a retro report over the
merged pull requests of a GitHub repository. Running agents and scoring them come in later
releases.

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
network, and only through `gh api`.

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
window and for `collected_at`. `report` uses it to work out the days it passes to `escapes.py`. A value
that is not such a date-time is refused in both commands, before any other work: it prints
`error: SDD_BENCH_NOW: must be an ISO 8601 date-time with seconds and an offset: <value>` and exits 2.
Set it in tests to make the output the same every run.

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
