# Affected tests, once — Design

**Status:** Approved
**Last Updated:** 2027-01-01

## Architecture

### Components

| Part | Change |
|---|---|
| `scripts/affected.py` (new, a module without a CLI) | reads the repository: `ci_tests(repo, base, commands)`, `pick(repo, files)`, `plan(...)` |
| `scripts/evidence.py tests` (new subcommand) | decides the scope, runs the plan, prints, records the `test` stage |
| `scripts/evidence.py snapshot --test-files` | without `commands.testOne`, asks `affected.py` for the command of one file |
| `scripts/ledger.py` | the one-line summary shows the reason of a `test` that ran |
| runbook, `create-pr`, executor, tester, qa-engineer, `/ship` and related skills | AT-14, AT-16 to AT-18 |

```
evidence.py tests [--scope auto|affected|full] [--files F ...] [--base REF] [--config PATH]
                  [--again] [--no-record] [--timeout SECONDS]
```

`auto` is `affected` when `ci_tests` finds a workflow, else `full`. Exit 0 passed or nothing to run, 1 a test failed,
2 usage or setup. A run that is recorded (clean tree, no `--files`, no `--no-record`) also writes
`.review/evidence/tests.json` (`sha`, `base` commit, `scope`, `commands`, `ok`, `status`, `reason`). A later run reuses it
only when it passed, base and commands are the same, and its scope is not narrower. `known-failures` stays a decision of
the caller.

### CI detection (`ci_tests`)

Text, not a YAML parser: comments are dropped first. `.github/workflows/*.y{a,}ml` with a `pull_request` or
`pull_request_target` trigger that covers new pushes. Its `branches`, if any, match the base branch and its
`branches-ignore` do not; `paths` and `paths-ignore` are applied to the changed files as GitHub does.
Jobs are the blocks one level under `jobs:`, steps the list items in them. A job or step does not count with
`continue-on-error: true`, or with an `if:` other than the few forms known to hold on an ordinary pull request (not a
draft, the event is `pull_request`, an output of an earlier job). Filters on one line (`{branches: [x]}`) do not count
either. A step counts when a `run:` line has a test command and no `||`. A job that `uses:` a local
workflow counts when a job there does. A test command is a known runner (`pytest`, `go test`, `npm test`, `make test`,
`node --test`, `mvn verify`, ...; installing one is not running it), the repository's own test command, a script file
that this command runs, or a script of the repository that holds one of these.
In `.gitlab-ci.yml` the same holds for each job's `script:`; a job does not count with `allow_failure: true`,
`when: manual`, `when: never`, `only:` or `except:`, a hidden name (`.x`), or `rules:` without one that runs on
`merge_request_event`.
When in doubt a workflow does not count: that costs time, not safety.

### Picking (`pick`)

Test files: those that match `test.filePattern` from the config, and the usual names (`test_*.py`, `*_test.*`, `*.test.*`, `*.spec.*`,
code files under `test/`, `tests/`, `__tests__/`). Support files there (`conftest.py`, helpers, fixtures) are sources.
A file uses a changed file when it holds its path, its file name, its module name in an import or `require` (`pkg.mod`,
`from pkg import mod`, `./mod`, `./folder` for an index file), or it is a test named after it. A bare word without the
extension is not a mention. Short and general names (`index`, `main`, `utils`) count only with their folder. Steps: the direct users
that are tests; if none, the users of the source files that use it, until tests are found or nothing new is.
Each changed file is followed on its own, so one file without tests does not widen the others, and across folders, so a
shared folder picks the tests of its users. Changed documentation (`ledger.is_doc`) is left out. Nothing inside
`SKIP_DIRS` is picked as a test, but a changed fixture there is followed.

### Running single tests (`plan`)

For each command that `detect.find` gives, the runner is read from its text, or from the script or the one-line recipe
it calls (`npm test`, `make test`), followed twice at most:

| Runner | Command |
|---|---|
| picks by itself (`--affected`, `nx affected`, `--changedSince`/`--changed` with a value) | as it is, for every scope; the reason says `affected` |
| Jest, Vitest | the script plus `--changedSince=<merge base>` / `--changed=<merge base>` and `--passWithNoTests`; then, for changed files that the runner cannot follow (deleted, or not JavaScript) and for `--files`, the picked files (Jest: `--runTestsByPath`) |
| pytest | the command plus the files. An argument that is an existing path is dropped, unless it follows an option |
| `unittest` | `python3 -m unittest discover -s <folder> -p <file>`, once per file |
| `node --test` | its flags plus the files |
| Go | the command with `./...` replaced by the packages that changed and, from the import lines, every package that imports them; whole command when it has no `./...` |
| `commands.testOne` set | once per file that matches `test.filePattern`, before all rows above except the first |
| anything else: a chain in which the last part is not the runner, `cd`, shell syntax or globs that would have to be written again, a Makefile target with prerequisites or several lines | the whole command |

Scope `full` runs every command. Scope `affected` runs the parts whose folder and language the change touches
(`detect.touched`) and the parts that hold a picked test. Each part is decided alone: when it has no picked test, or its
runner reports none (`No tests found`, `Ran 0 tests`, only `no test files`, with exit 0, or exit 5 of pytest and
`unittest`), then with CI its name goes into the reason (`no test covers web`) and without CI its whole command runs. Any
other failing exit is a failure. Coverage limits are switched off for a partial run. Every command runs even when an
earlier one failed. The stage is `ran` when at least one test command ran and all passed, else `skipped`. Arguments are quoted with `shlex`; `--` goes before
extra arguments for npm only.

## Decisions

| # | Question | Options Considered | Decision | Rationale |
|---|----------|--------------------|----------|-----------|
| 1 | Where does the choice live? | prose in each skill; a script | a script | the pipeline, `create-pr` and a person get the same answer, and it can be tested |
| 2 | How is "the pull request gets CI" known? | a setting; the host's API; the workflow files | the files | no setup, no network, works before the first push |
| 3 | What if picking finds nothing? | pass silently; whole suite | skipped with a reason when CI tests it, else whole suite | never claims a pass; CI is the check |
| 4 | Wrong guess: too few tests | dependency graph per language | accept, CI decides | red CI goes back to the executor as today |
| 5 | Ask the user how much to run? | a question each time; a flag and plain words | flag, one-line mention | a run must not wait for an answer |
| 6 | A new test file with an unknown runner | two whole runs per task; skip | skip with a reason | the whole command runs at the end for such a runner |
| 7 | Does CI run the whole suite? | prove it; do not claim it | do not claim it | many repositories pick tests in CI too and run the rest on the main branch |

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | no remote, no base branch found, shallow clone | whole command runs, and the output says why | S8 |
| Concurrency/State | the tree is dirty, or HEAD moved since the recorded run | nothing recorded, or nothing reused unless only docs changed | S5, S6 |
| Boundary & Payloads | names with spaces or quotes, unreadable file, a broken `package.json`, 1,000 picked files | quoted; skipped; noted as today; above 200 files the whole command runs | S7 |
| Boundary & Payloads | the test command runs out of time | killed with its children, recorded `failed`, exit 1 | S9 |

## Test Scenarios

### Unit Tests

- `ci_tests`: trigger forms (`on: pull_request`, list, map, quoted `"on"`), `branches`, `paths`, commented-out step, job
  off, push-only, allowed to fail, `|| true`, `paths-ignore`, a step with its own `if:`, lint-only workflow, called local workflow, own script, GitLab with and without rules.
- `pick`: changed test; import, path and name match; two steps through a source file; short name not matched; deleted file;
  helper in `tests/`; docs left out.
- `plan`: each row of the table, paths removed from pytest, chain before the runner, subfolder, quoting, Go importers.

### BDD Scenarios

- **Scenario:** S1 Given a PR workflow and one changed module, when `tests` runs, then one test file runs and the ledger says `affected`.
- **Scenario:** S2 Given no PR workflow, then the whole command runs and the output names the reason.
- **Scenario:** S3 Given `--scope full` with a PR workflow, then the whole command runs; `--scope affected` without one says so.
- **Scenario:** S4 Given a failing affected test, then `failed`, exit 1, output shown.
- **Scenario:** S5 Given a pass, a docs commit and a second run, then nothing runs and the record is at the new HEAD; after a code
  commit, with `--again`, a wider scope, another base or another command it runs.
- **Scenario:** S6 Given a dirty tree, `--files` or `--no-record`, then the ledger is unchanged.
- **Scenario:** S7 Given no covering test, then skipped with CI and whole without; the same when the runner reports no tests;
  only docs: skipped; only a lockfile: named, then as no covering test.
- **Scenario:** S8 Given no base to compare with, then the whole command runs.
- **Scenario:** S9 Given a command over the time limit, then it is recorded as failed.
- **Scenario:** S10 Given no test command, then skipped, exit 0.
- **Scenario:** S11 Given a command with `--affected`, then it runs unchanged and the scope is `affected`.
- **Scenario:** S12 Given an unknown runner, then its whole command runs and the output says so.
- **Scenario:** S13 Given `--test-files` without `testOne`, then a pytest, unittest, Jest or node file runs; an unknown runner exits 2.
- **Scenario:** S14 Given a recorded run, then the rendered summary shows its scope.
- **Scenario:** S15 Given the pipeline text, when it is read, then the runbook, `create-pr` and the agents say what AT-14, AT-16, AT-17 and AT-18 ask (text checks).

### BDD Traceability

| BDD Scenario | Component(s) / Module(s) | Notes |
|---|---|---|
| S1, S2, S3, S11, S12 | affected.py, evidence.py | AT-1, AT-2, AT-3, AT-8, AT-9, AT-10, AT-11 |
| S4, S5, S6, S8, S9, S10 | evidence.py | AT-4, AT-5, AT-6, AT-7 |
| S7 | affected.py, evidence.py | AT-12, AT-13 |
| S13, S14 | evidence.py, ledger.py | AT-15, AT-19 |
| S15 | runbook, skills, agents | AT-14, AT-16, AT-17, AT-18 |

### QA Scenarios

#### Affected run in a repository with pull request CI

In a scratch git repository with two modules, a test for each, and a workflow that runs the tests on pull requests, change
one module on a branch and run `evidence.py tests`. Only its test runs; the output names it and says CI tests the pull
request; `ledger.py render` shows the scope. Run it again: nothing runs.

#### Whole run without pull request CI, and on request

Remove the workflow: both tests run and the output says why. Put it back and pass `--scope full`: both run.

#### Pipeline text

Read the runbook's Stage 3 to Stage 5 and `create-pr` Step 2 as a first-time reader: there is one place that runs the
tests at the end, and how to ask for all of them is clear.

## Edge Cases & Error Handling

- Nothing changed since the base: scope `affected` records `skipped`, `nothing changed`. Scope `full` runs as always.
- A changed file under two nested commands runs with the nearest one, as `detect.touched` does.
