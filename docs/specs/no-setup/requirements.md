# No setup — Requirements

**Status:** Approved
**Last Updated:** 2026-12-26

> **Removed in 0.35.0:** the `strict` profile and the settings for mutation, import rules, the second reviewer and the test list. See [fewer-checks](../fewer-checks/requirements.md).

## Problem Statement

The config has 43 settings. All are optional on paper, but a repository without a config file stops at the
first step of a ship run, and an empty config warns that there is no test command even when `package.json` has
one. The pull request then shows a table of warnings that name settings to set, for checks that ran anyway or
that the repository never asked for. A person who reads one thinks that every repository needs all of it.

## Goals

- **G1** A ship run works in a repository without a config file. Settings are for special cases.
- **G2** The linter is an ordinary command that a script finds, runs and records. No model judges style.
- **G3** A pull request says in one line what was checked. It names a problem only when there is one.
- **G4** A warning means that a person must do something.

## Out of Scope

- Installing a linter, a git hook or any other tool.
- Finding a linter through `.pre-commit-config.yaml`: running pre-commit can download tools. An existing hook
  keeps working as it does today.
- Finding `mutate`, `coverage`, `bench` and `verify` commands. They stay settings.

## User Stories & Acceptance Criteria

### Story 1: Commands are found

- **NS-1** Given `commands.<name>` is set, then that command is used and nothing is searched. An empty string
  means the repository has none on purpose.
- **NS-2** Given it is not set, then the repository's own declared command is used, for `test`, `lint`,
  `typecheck`, `build`, `dev` and `install`: a `<name>` target in a root `Makefile` or `justfile`, else the
  `<name>` script in `package.json` (npm's "no test specified" placeholder does not count), run with the package
  manager of the lock file. Else for `test`: pytest when it is configured, `go test ./...` for `go.mod`,
  `cargo test` for `Cargo.toml`.
  A `test` script that watches files (`--watch`) does not count. Commands run with `CI=true` and no input.
- **NS-3** Given no lint command is declared, then a linter the repository has configured is used: ESLint, Biome,
  Ruff, Flake8, golangci-lint, Clippy or RuboCop. A dependency without a config is not enough.
- **NS-4** Given a repository with several parts (folders with their own manifest or linter config), then for `lint`
  each part has its own command. A `Makefile` or `justfile` target at the root covers everything. A script in a
  parent `package.json` covers a configured linter below it when it is a JavaScript linter or the script names the
  tool; a declared `lint` script in a part is kept unless the parent script runs the workspaces itself. For the
  other names a parent script covers the scripts below it. Files that git ignores do not count, and folders of
  examples, fixtures and vendored code do not either.
- **NS-4a** Given `evidence.py snapshot --touched REF`, then a type check found in a subfolder runs only when the
  change since REF has a file in that folder; the others are named as skipped. A type check at the root and a
  configured one always run. When the change cannot be read, every one runs. `create-pr` passes the flag (0.38.0).
- **NS-5** `detect.py show` prints every command with where it came from, `--json` for scripts. It runs nothing
  but git. The runbook, the skills and the agents take a command that is not set from it, not from their own guess.

### Story 2: The linter runs before the pull request

- **NS-6** Given `evidence.py lint`, then it runs the linter of each part that the change since the merge base
  touches, records the result as the `lint` stage of the ledger, and exits 0 when all pass. A part is touched by any
  file below it, except a source file of another language. Without a base, every part runs.
- **NS-7** Given no linter was found, or the change touches no part with one, then it prints one line, records
  nothing and exits 0.
- **NS-8** Given a linter reports problems, then it is run once more on the merge base in a separate checkout.
  Problems that exist there too do not count: when nothing is new, the stage is recorded as skipped with
  `the linter already failed before this change; nothing new` and the exit is 0. Otherwise the new lines are
  printed, the stage is recorded as failed and the exit is 1. The failure always counts when the two runs cannot be
  compared: no base, a crash, a time-out, no output, other exit codes, or output that names no file. Totals, line
  numbers and column padding do not make a problem new, and neither does moving its file.
- **NS-9** Given a linter is configured but not installed here, then nothing is installed, the stage is recorded
  as skipped with `<tool> is set up but not installed here`, and the exit is 0.
- **NS-10** Given a lint command changes tracked files, then the stage is recorded as failed, the exit is 1 and
  the output names them: the changes must be committed first.
- **NS-11 (pipeline)** `create-pr` runs `evidence.py lint` once before the push and again after a later fix, and
  the Ledger refresh does the same. It is the only writer of the `lint` stage, and `lint` is not part of the
  `pre-pr` snapshot. Exit 1 is a failing check in the fix budget. The harness installs no git hook.

### Story 3: Sensitive files without a list

- **NS-12** Given `review.sensitivePaths` is not set, then a built-in list is used: sign-in, payments, secrets,
  database migrations, and release or deploy workflows. It does not match documentation or tests.
  A list in the config replaces it, and `[]` turns it off. Ordinary CI workflow files are not in it: in one
  repository they were part of 26% of all changes, mostly to register a test.
- **NS-13** `effort.py start --paths` and `effort.py fit` use it, and the message says `built-in list`. `detect.py sensitive` prints the
  changed files that match, and create-pr takes the risk tier from it.

### Story 4: The pull request is short

- **NS-14** Given `ledger.py render`, then the Verification section starts with one line, `Checked: <names>.`, in
  plain words for the stages that ran and passed. Then one line each, with the reason, for a stage that failed, a
  stage that was skipped although the profile requires it, a skipped `lint`, and a required stage that is missing
  or out of date by the rules of `ledger.py check`. The full table is folded in a `<details>` block. The `sdd-ledger:v1` line is
  unchanged.
- **NS-15** Given `effort.py render`, then the Cost section is one line with the table folded. The `sdd-cost:v1`
  line is unchanged.
- **NS-16** The readiness table is no longer part of the pull request.

### Story 5: Warnings are for a person

- **NS-17** Given `gate-readiness.py`, then a missing config at the default path is an empty config. A path given
  with `--config` must exist; a missing `SDD_CONFIG` file counts as the default one.
- **NS-18** Then `test` is `WARN` only when no command is set or found, and `mutation` only when it was asked for
  without a command. An optional check that is off is `SKIP` with its reason and no setting name: `lint`,
  `boundaries` and `review-second`. `qa` and `explore` run whenever the profile or a setting asks for them, and
  `risk` always runs.
- **NS-19** Under `strict`, `test` and `mutation` still refuse as before.

### Story 6: Docs

- **NS-20** `docs/configuration.md` holds what most people need: no file, the three effort levels, the two
  settings worth knowing (`pipeline.effort`, `review.sensitivePaths`). Everything else is in `docs/advanced-configuration.md`.

## Non-Functional Requirements

- Python 3 standard library only, as every script. `gate-readiness.py` and `ledger.py` still work
  when they are copied alone: without `detect.py` beside it, readiness finds nothing and does not break.
- `detect.py`, `gate-readiness.py` and `effort.py` start only git.

## Dependencies & Assumptions

- `plugins/sdd` 0.33.0. Changes `verification-integrity` VI-1.1 to VI-1.8 and the Verification section, and
  `run-effort` AC-13 and AC-14 (the built-in list).
