# bench — Requirements

**Status:** Approved
**Last Updated:** 2026-12-19

## Problem Statement

We cannot yet say whether `/sdd:ship` (and which profile) produces better changes than a plain agent,
or at what cost. Answering that needs a benchmark: past tasks with hidden acceptance tests, run under
several workflows ("arms") and scored the same way. The tasks come from different places in different
formats: public datasets (FeatBench, SWE-bench Pro, SWE-bench Multilingual or Live) for a common,
comparable baseline, and an organisation's own merged pull requests for "what works for us". Every
consuming project should be able to bring its own tasks and compare them with the same public set.

This domain is the benchmark's foundation, delivered as a new opt-in plugin `bench` with an
`sdd-bench` command. This first slice defines one task format, converts datasets into it, and checks
that each task is sound before any agent is run on it: a task whose hidden tests do not fail before
the change, or do not pass with the known-good change, would score agents on noise. Later slices
(retrospective report, organisation miner, runner and scorer, pilot) build on this format and are out
of scope here.

## Goals

- G1: One documented task format, `sdd-bench/task@1`, one JSON object per line, that carries
  everything needed to run and score a task without knowing which dataset it came from.
- G2: `sdd-bench check` reports every task in a file that breaks the format, with the task id and the
  field, without running anything.
- G3: `sdd-bench convert` turns a SWE-bench-schema dataset file (SWE-bench, Pro, Multilingual and
  Live share it), a FeatBench dataset file, or an existing `task@1` file into a `task@1` file, and new formats can be added as one adapter module
  without changing the rest of the tool.
- G4: `sdd-bench validate` runs each task's tests in its environment and keeps only sound tasks:
  fail-to-pass tests fail at the base commit and pass with the reference patch, and pass-to-pass tests
  pass both times.
- G5: The plugin is opt-in: installing or upgrading the `sdd` plugin does not install it, and it needs
  nothing beyond python3's standard library, git and (for tasks that name an image) Docker.

## Out of Scope

- Running an agent on a task, arms, token or cost capture, scoring, and reports (runner slice).
- Mining tasks from an organisation's merged pull requests (miner slice); the format only has to
  hold such tasks.
- The retrospective report over merged PRs (retro slice).
- Downloading datasets: the user supplies a local file. Hugging Face and dataset registries are not
  contacted.
- Building Docker images. A task names an image that already exists locally or can be pulled.
- NoCode-bench and other adapters beyond the three named in G3.
- Per-test results parsed from test reports (JUnit and similar). This slice decides pass or fail
  from the test command's exit code: each fail-to-pass id runs alone, the pass-to-pass ids run as
  one group, so a failing pass-to-pass group is reported without naming which test broke it.
- A skill or agent that drives the tool.

## User Stories & Acceptance Criteria

### Story 1: One task format

The format is defined by this table; `sdd-bench check` (Story 2) enforces it, and the plugin README
reproduces it.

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

Unknown extra fields are kept and not reported, so later slices can add fields.

**Given** a task's `test_cmd` and a list of test ids to run
**When** the tool runs it
**Then** it replaces `{tests}` with the ids, each shell-quoted and separated by spaces, and runs the
result with `sh -c` in the checkout (or in the image's `workdir`); exit code 0 means every test in
that invocation passed, any other code means at least one did not.

### Story 2: Check a task file

**Given** a `task@1` file with some broken tasks (any break of a rule in the Story 1 table, or a
line that is not a JSON object; blank lines are ignored)
**When** the user runs `sdd-bench check <file>`
**Then** it prints one `FAIL: <task id, or line N when there is no id>: <field>: <reason>` line per
problem (every problem of a task is listed, in file order; a duplicate id uses the field `id`, a line
that is not a JSON object uses the field `line`), then `<k> problems in <n> lines`, and exits 1; a file with no problems prints `OK: <n> tasks` and exits 0, and a file with no tasks at all prints
`FAIL: no tasks` and exits 1.

**Given** a file that does not exist or cannot be read
**When** the user runs `sdd-bench check` or any other command on it
**Then** the command prints the reason and exits 2.

### Story 3: Convert a SWE-bench-schema dataset

**Given** a local file of SWE-bench-schema instances, either a JSON array or JSONL (detected from
the first non-blank character) (`instance_id`, `repo`,
`base_commit`, `problem_statement`, `patch`, `test_patch`, `FAIL_TO_PASS`, `PASS_TO_PASS`), where the
two test lists may be JSON arrays or JSON-encoded strings as in Hugging Face exports
**When** the user runs `sdd-bench convert --adapter swebench --input <file> --output <out>
[--env-map <file>] [--dataset <name>]`
**Then** each instance becomes one `task@1` task with `id` = `instance_id`, `prompt_kind` `issue`,
`repo` = `https://github.com/<repo>.git`, `hidden_tests` from `test_patch`, `reference_patch` from
`patch`, `language` from `repo_language` when present, `created_at` when present, and `source` =
`{"adapter": "swebench", "dataset": <--dataset, default "swebench">}`.

**Given** an env map, a JSON object keyed by `owner/name` or `owner/name@<version>`, where
`<version>` is the instance's `version` field (the versioned key wins over the plain one), each value an object with optional `test_cmd` and `env` (same shape as the
task field)
**When** an instance is converted
**Then** `test_cmd` and `env` come from the matching entry; if the instance names an image itself
(`image_name` or `docker_image`), that image replaces `env.image` and the entry's `workdir` is kept,
with `/testbed` as the workdir when the entry gives none.

**Given** instances whose task still breaks a Story 1 rule after that (for example no `test_cmd`, no
`env`, an empty `FAIL_TO_PASS`, or an empty `patch`)
**When** the conversion ends
**Then** those tasks are still written, each problem is listed as `INCOMPLETE: <id>: <field>: <reason>`, and the
command exits 1 so the gap cannot pass unnoticed; with no gaps it prints `Converted <n> tasks` and
exits 0.

**Given** an input that is neither a JSON array nor JSONL, or an instance missing one of the required
keys above, or a test list string that does not parse as a JSON array
**When** it is converted
**Then** an unreadable input or env map, or an env map that is not a JSON object, exits 2 with
nothing written; a bad instance is skipped and listed as
`SKIPPED: <instance_id or line N>: <reason>`, the rest are written, and the command exits 1.

### Story 4: Convert a FeatBench dataset

**Given** a local FeatBench dataset file (instances with `instance_id`, `repo`, `base_commit`,
`problem_statement`, `patch` and `test_patch` as arrays of per-file diffs, `FAIL_TO_PASS`,
`PASS_TO_PASS`, `created_at`, `version`, and optionally `docker_image`)
**When** the user runs `sdd-bench convert --adapter featbench --input <file> --output <out>`
**Then** each instance becomes one task with `id` = `instance_id`, `prompt_kind` `feature`, the
per-file diffs joined in order into one unified diff each for `reference_patch` and `hidden_tests`,
`test_cmd` from the env map entry, else `--test-cmd <template>`, else `python -m pytest -q {tests}`,
`env` = `{"image": <docker_image>, "workdir": <env-map workdir, else --workdir, else "/testbed">}`, `language` `python`,
`created_at`, and `source` = `{"adapter": "featbench", "dataset": "featbench@<version>"}`.

**Given** an instance with no `docker_image`
**When** it is converted
**Then** the env map (`--env-map`, same rules as Story 3) supplies `env`; with no match the task is
written and reported `INCOMPLETE` as in Story 3.

**Given** an instance marked `processed: false`
**When** it is converted
**Then** it is not written and is listed as `SKIPPED: <id>: not processed`; an instance without a
`processed` key is converted. Skipped instances alone do not make the exit code non-zero.

Malformed input is handled as in Story 3.

### Story 5: Pass through or add an adapter

**Given** a file already in `task@1` form
**When** the user runs `sdd-bench convert --adapter jsonl --input <file> --output <out>`
**Then** every task is written unchanged, the Story 2 `FAIL:` lines are printed for any that break
the format, and the command exits 1 when there was a problem and 0 otherwise.

**Given** a new dataset format
**When** a contributor adds one Python module to `plugins/bench/scripts/adapters/` that defines
`NAME`, a one-line `DESCRIPTION`, and `convert(path, options)` (the contract, including how it reports
skipped and incomplete instances, is fixed in design.md)
**Then** `sdd-bench adapters` lists it (one line per adapter: name and one-line description) and
`sdd-bench convert --adapter <name>` uses it, with no other file changed.

**Given** `--adapter` names no known adapter
**When** convert runs
**Then** it prints the known adapter names and exits 2. A module in that folder without `NAME` or
`convert`, or that fails to import, is reported by `sdd-bench adapters` as broken and is not usable.

### Story 6: Validate tasks

**Given** a checked `task@1` file and a task in it
**When** the user runs `sdd-bench validate <file> [--task <id>]... [--workdir <dir>] [--keep]
[--timeout <seconds>] [--report <file>]`
**Then** it first applies the Story 2 checks to the whole file and, on any problem, prints the
`FAIL:` lines and exits 1 without running anything; otherwise, for each selected task (all tasks when
no `--task` is given), it clones `repo` into a fresh directory under the workdir (default: a new
temporary directory), checks out `base_commit`, prepares `env`, applies `hidden_tests`, and checks
four conditions:
- C1 base, fail-to-pass: each `fail_to_pass` id, run alone, exits non-zero;
- C2 base, pass-to-pass: the `pass_to_pass` ids, run together, exit 0 (an empty list passes);
- C3 reference, fail-to-pass: after applying `reference_patch`, each `fail_to_pass` id, run alone,
  exits 0;
- C4 reference, pass-to-pass: after applying `reference_patch`, the `pass_to_pass` ids, run together,
  exit 0.

All four conditions run in this order even when an earlier one fails, so the verdict shows every
broken condition; a condition is `not-run` only when an ERROR (below) stopped the task first.

**Given** those results
**When** a task meets all four conditions
**Then** it is reported `VALID: <id>`; otherwise one `INVALID: <id>: <condition>` line per failed
condition, naming the `fail_to_pass` ids that broke C1 or C3, followed by the last 20 lines of the
failing run's output.

**Given** `--task <id>` names an id not in the file
**When** validate starts
**Then** it prints the unknown id and exits 2 without running anything.

**Given** `--workdir` names a directory that does not exist or is not writable
**When** validate starts
**Then** it prints the reason and exits 2 without running anything.

**Given** the `--report <file>` option
**When** validation finishes
**Then** a JSON report lists each task with its id, verdict (`valid`, `invalid` or `error`), each
condition's result (`pass`, `fail` or `not-run`), the error reason when there is one, and the seconds
taken, so a later slice can keep only valid tasks.

**Given** a task whose environment cannot be prepared (the repo cannot be cloned, the commit is
missing, a patch does not apply, Docker is missing or the image cannot be pulled, or the setup
command fails)
**When** it is validated
**Then** it is reported `ERROR: <id>: <reason>` and the other tasks still run.

**Given** a task whose setup, image pull or any single test command runs longer than
`--timeout <seconds>` (default 1800)
**When** it is validated
**Then** the run is stopped and the task is reported `ERROR: <id>: timed out` and the rest go on.

**Given** a repeated `--task <id>`
**When** validate runs
**Then** that task runs once.

**Given** a validation run with a mix of verdicts
**When** it ends
**Then** it prints `<v> valid, <i> invalid, <e> errors`, and exits 0 only when every selected task is
VALID, 1 otherwise.

**Given** a task whose validation finished with any verdict, including ERROR and timeout
**When** it is done
**Then** its working directory is removed, unless `--keep` was given, in which case the path is
printed.

**Given** a task whose `repo` is a local git repository
**When** it is validated
**Then** the tool works only in its own clone, so the local repository's branches, working tree and
`HEAD` are the same before and after.

## Constraints

- Python 3 standard library only, like the other harness scripts; runs on Linux and macOS.
- Opt-in: a separate plugin under `plugins/bench/` with its own version, listed in the marketplace;
  not installed by the `sdd` installer.
- Test ids are passed to the shell quoted; no part of a task file is ever evaluated as code by the
  tool other than `test_cmd` and `env.setup`, which are commands by definition. The docs warn that
  a task file from an untrusted source runs its commands.
- Exit codes follow the harness scripts: 0 ok, 1 a check or validation failed, 2 usage or setup
  problem.
- Docs: the plugin README documents the format and every command; `docs/plugins.md` lists the plugin.

## References

- Design proposal approved by Spencer (2026-12-19): https://claude.ai/artifact/XhEjLFXAKJ5u4h1U7FJNLu
- FeatBench: https://arxiv.org/html/2509.22237 and its dataset fields (README of TsinghuaISE/FeatBench)
- SWE-bench dataset schema: https://swebench.com/SWE-bench/guides/datasets
- SWE-bench Pro: https://github.com/scaleapi/SWE-bench_Pro-os
- Release standard (version bump for a new plugin): `docs/standards/release/design.md`
