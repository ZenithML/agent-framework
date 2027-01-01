# Affected tests, once — Requirements

**Status:** Approved
**Last Updated:** 2027-01-01

## Problem Statement

A ship run executes the repository's whole test command many times: after every task, after exploratory QA, after
review fixes, when the ledger is refreshed and before the pull request. Then CI runs it again. With a suite of 35
minutes a feature with four tasks spends hours on tests that CI repeats anyway.

## Goals

- **G1** While a change is built, only the tests that belong to it run (test-driven development).
- **G2** One broader run happens at the end, before the push. It covers the tests the change affects, when CI tests
  the pull request.
- **G3** A repository without such CI still gets its whole suite before the pull request.
- **G4** The user can ask for more, or for less, in one word. Nothing has to be set up.
- **G5** The pull request says what ran here and what is left to CI.

## Out of Scope

- New settings in the config file. Reading the dependency graph of every language.
- CI systems other than GitHub Actions and GitLab CI: they count as no CI, so the whole suite runs.
- The baseline and comparison runs of `/migrate` and `/productionize`, which need the whole suite by nature.
- The optional session-start hook, and `/test`, which a person calls to run the whole suite.

## User Stories & Acceptance Criteria

### Story 1: One command decides and records

- **AT-1** Given CI tests pull requests (AT-2), when `evidence.py tests` runs, then it runs only the affected tests,
  prints which, and records the `test` stage of the ledger.
- **AT-2** Given the workflows, when one has a pull request trigger for the base branch without a `paths` filter and a
  job in it runs a test command, then CI tests pull requests. A job that is commented out, off (`if: false`), only for
  pushes, or allowed to fail does not count. Given none, then the whole test command runs and the output says why.
  Whether that CI runs every suite is the repository's choice, so no text here claims that it does.
- **AT-3** Given `--scope full` or `--scope affected`, when it runs, then that is the scope, whatever CI does. Given
  `affected` without such CI, then the reason says `nothing else tests this pull request`.
- **AT-4** Given the tests pass, then the stage is `ran`, exit 0, with a reason that names the scope. Given one fails or
  the time limit ends the run, then it is `failed`, the end of the output is printed and the command exits 1. The
  known-failures rule (VI-2.8) and the CI-decides rule (VI-2.9) then apply as before.
- **AT-5** Given a run that passed, when only documentation changed since (the ledger's rule: files under the docs root
  and Markdown at the root), then nothing runs again and the result is recorded at HEAD. A narrower scope than the one
  asked for is not reused. `--again` runs anyway.
- **AT-6** Given a dirty tree, `--files` or `--no-record`, then the ledger is not written and nothing is reused.
- **AT-7** Given the repository has no test command, then it says so, records `skipped` with that reason, exits 0.

### Story 2: What is affected

- **AT-8** Given a changed file of any kind, when tests are picked, then these are: the file itself if it is a test;
  test files that import it, name it, or are named after it; and when none does, the same through the source files that
  import it, one step at a time, until tests are found. A deleted file is never run, but its users are picked.
- **AT-9** Given Jest or Vitest, then the runner picks from its own dependency graph. Given Go, then the packages that
  changed and every package that imports them run. Given pytest, `unittest`, `node --test` or `commands.testOne`, then
  the picked files run.
- **AT-10** Given the configured test command already picks tests by itself (`--affected`, `nx affected`,
  `--changed` with a value), then it runs as it is for every scope, and the output and the reason say `affected`.
- **AT-11** Given a changed part whose runner cannot be given single tests (Rust, an unknown script), then its whole
  command runs, and the output says so.
- **AT-12** Given picking found no test, or the runner reports that it found none, when CI tests pull requests, then the
  stage is `skipped` with `no test here covers the change; CI tests the pull request`; otherwise the whole command runs.
  Given only documentation changed, it is `skipped` with `only documentation changed` either way.
- **AT-13** Given `--files F...`, then those files count as the change, and when no test covers them the whole command
  runs. Given dependencies or test configuration changed (lockfile, manifest, runner config), then the output names them
  as files that can affect every test.

### Story 3: The pipeline runs tests once

- **AT-14 (pipeline)** Given a task, when the executor works on it, then it runs that task's test files and not the whole
  command. A `[tidy]` task has no test files of its own: it runs `evidence.py tests --files <its files>` before the first
  and after the last step. No whole-suite step follows a task, exploratory QA or a review fix.
- **AT-15** Given new test files and no `commands.testOne`, when `evidence.py snapshot --test-files` runs them, then it
  uses the runner of AT-9. Given a runner that cannot run one file, then the pipeline records `tests-ran` as skipped with
  that reason, and AT-11 runs the whole command at the end. This replaces the two whole-suite snapshots per task.
- **AT-16 (pipeline)** Given the code is final, then the Ledger refresh runs `evidence.py tests`, and `create-pr` runs the
  same command, which reuses the result. `test` is no longer in the `pre-pr` snapshot. A later fix runs it again.
- **AT-17 (pipeline)** Given `--tests affected|full` on `/ship` or `/create-pr`, or the same in plain words, then that
  scope is used. After an affected run the user is told in one line how to ask for all tests, and is asked nothing.
- **AT-18 (pipeline)** Given the push, then the run is finished only when CI is green. When no check of the pull request
  ran tests, the run goes back and runs `--scope full`.
- **AT-19** Given a recorded run, when the Verification section is rendered, then it shows what ran, such as
  `tests (affected: 4 test files; CI tests the pull request)`.

## Non-Functional Requirements

- Python 3 standard library only. Deciding takes seconds: it starts only git. Nothing is installed.
- File names reach the shell quoted.

## Dependencies & Assumptions

- Builds on the no-setup domain (`detect.py`) and on 0.38.0 (`ledger.py render` refuses open checks).
- Changes verification-integrity VI-2.8 (two snapshots per task) and VI-2.9 (CI decides), and pre-pr-verification
  (the `test` check of step 2b).
- Requested by the maintainer on 2027-01-01: affected tests at the end by default, more on request.
