# No setup — Design

**Status:** Approved
**Last Updated:** 2026-12-26

> **Removed in 0.35.0:** the `strict` profile and the settings for mutation, import rules, the second reviewer and the test list. See [fewer-checks](../fewer-checks/requirements.md).

## Overview

One new script, `plugins/sdd/scripts/detect.py`, answers "which command does this repository use for X". The
scripts that need a command ask it. A new `lint` subcommand of `evidence.py` runs and records the linter.

## Architecture

### `detect.py`

`commands(root, config)` returns `{name: [Command]}`. A `Command` has `run`, `dir` (from the root), `source`
(`config`, `Makefile`, `package.json script`, `ruff.toml`...), `stack` (`any`, `js`, `python`, `go`, `rust`,
`ruby`) and `tool` (the program that must exist, or None). `one_line(commands)` joins them into one shell command:
`(cd <dir> && <run>) && ...`.

Files come from `git ls-files`, new files that git does not ignore included. Order per name: config, root `Makefile`/`justfile`, `package.json` scripts, then
the linter or test runner of each stack. Skipped folders: `node_modules`, `vendor`, `third_party`, `example`,
`examples`, `fixtures`, `testdata`. The lock file is looked up from the folder to the root.

| Linter | Found by | Run |
|---|---|---|
| ESLint | `eslint.config.*`, `.eslintrc*`, `eslintConfig` in `package.json` | the package manager's exec, never installing: `npx --no-install eslint .` |
| Biome | `biome.json`, `biome.jsonc` | the same with `biome lint .` |
| Ruff | `ruff.toml`, `.ruff.toml`, `[tool.ruff` in `pyproject.toml` | `ruff check --output-format concise .` |
| Flake8 | `.flake8`, `[flake8]` in `setup.cfg` or `tox.ini` | `flake8 .` |
| golangci-lint | `.golangci.*` | `golangci-lint run ./...` in the folder of each `go.mod` below it |
| Clippy | `clippy.toml`, `.clippy.toml`, `lints.clippy` in `Cargo.toml` | `cargo clippy` |
| RuboCop | `.rubocop.yml` | `rubocop` (`bundle exec` with a `Gemfile`) |

A program is taken from `node_modules/.bin`, `.venv/bin` or `venv/bin` of the folder or a parent, else from PATH;
with a `poetry.lock` it is `poetry run`. Not there, or exit 127: not installed (NS-9).

### `evidence.py lint [--base REF] [--config PATH] [--timeout S]`

1. Commands from `detect.py`, for the parts that the change touches. Languages: `.py .pyi`, `.go`, `.rs`, `.rb`, and
   `.js .jsx .mjs .cjs .ts .tsx .mts .cts .vue .svelte`.
2. `git status` before and after each run (NS-10).
3. On exit 1 (2 for `make`): `git worktree add --detach <temp> <merge base>` with every `node_modules`, `.venv` and
   `venv` of the parts linked in, and the same command there. Each output line is counted together with the last
   file named above it, after digits become `#` and the roots are removed. New lines are those that occur more often
   now. The worktree is always removed.
4. The result is written with `ledger.py record --stage lint`.

`snapshot` uses `detect.py` for a command that is not set, so `test`, `typecheck` and `build` need no config.

### Sensitive files

`**/auth/**`, `**/auth.*`, `**/oauth/**`, `**/oauth.*`, `**/login.*`, `**/authentication/**`, `**/authorization/**`,
`**/payment/**`, `**/payments/**`, `**/payment.*`, `**/payments.*`, `**/billing/**`, `**/billing.*`, `**/secrets/**`,
`**/credentials/**`, `**/.env*`, `**/migrations/**`, `**/migrate/**`, `**/alembic/versions/**`, and `.github/workflows/` files with `release`, `deploy` or `publish`
in the name. Not: `.md`, `.mdx`, `.rst`, `.txt`, images, and files in `docs`, `test`, `tests`, `__tests__` or with a test name.

The base of the change is `--base`, else the first that exists of `origin/` and local `devBranch`, `mainBranch`,
`origin/HEAD`, `main`, `master`.

### Readiness, effort, render

`gate-readiness.py`, `effort.py` and `evidence.py` load `detect.py` from their own folder; readiness goes on without it.
The built-in sensitive list is `SENSITIVE` in `detect.py`.

## Design Decisions

| # | Question | Options | Chosen | Why |
|---|---|---|---|---|
| 1 | Who finds commands? | each skill; one script | one script | A model that guesses gives another answer in each run |
| 2 | Lint through a git hook? | hook; a step before the push | a step | A run makes many small commits; hooks are per clone and can be skipped |
| 3 | A linter that failed before | block; ignore; compare | compare | A repository with old problems must not block, and new problems must not hide behind them |
| 4 | Built-in list for CI files | all workflows; release and deploy only | release and deploy | All workflows raised one change in four |
| 5 | A setting next to the built-in list | add to it; replace it | replace | One rule to explain, and `[]` turns it off |
| 6 | Readiness statuses | a new OFF; SKIP | SKIP | Hosts that read the lines know RUN, SKIP and WARN |

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | Not applicable: nothing is downloaded | Nothing to degrade | Linter not installed |
| Concurrency/State | The base checkout cannot be made | The failure counts, the reason is printed | Base cannot be compared |
| Boundary & Payloads | `package.json` is not valid JSON | It is ignored and named in `show` | Broken manifest |
| Boundary & Payloads | The linter prints nothing and fails | The failure counts | Silent failure |

## Test Scenarios

### Unit Tests

- One repository layout per row of the linter table, each declared command, mixed stacks, skipped folders.

### BDD Scenarios

- **Scenario:** No config file. Given a repository with a `test` script and no config, when readiness runs, then `test` is RUN and the exit is 0.
- **Scenario:** Mixed repository. Given ESLint at the root and Ruff in `api/`, when only `api/a.py` changed, then only Ruff runs.
- **Scenario:** No linter. Given no linter, when `lint` runs, then it exits 0 and the ledger has no `lint` entry.
- **Scenario:** Linter not installed. Given `ruff.toml` and no `ruff`, when `lint` runs, then it exits 0 and records a skip that names ruff.
- **Scenario:** Old problems. Given a file that failed before, when another line changes, then the exit is 0; when a new problem is added, then the exit is 1 and only the new one is shown.
- **Scenario:** Base cannot be compared. Given no common commit, when the linter fails, then the exit is 1.
- **Scenario:** Silent failure. Given a linter that prints nothing and exits 1 here and on the base, when `lint` runs, then the exit is 1.
- **Scenario:** Broken manifest. Given a `package.json` that is not JSON, when `show` runs, then it exits 0 and names the file.
- **Scenario:** Short pull request. Given a ledger with a passed test and a skipped required stage, when it is rendered, then the first line names the test and the second line the skip with its reason.
- **Scenario:** A crash on both sides. Given a linter that exits 2 with the same message here and on the base, when `lint` runs, then the exit is 1.
- **Scenario:** The linter edits files. Given a lint script that rewrites a file, when `lint` runs, then the exit is 1 and the file is named.
- **Scenario:** A missing stage shows. Given a `standard` readiness entry and no `qa` entry, when the ledger is rendered, then a line names QA as missing.
- **Scenario:** Built-in sensitive files. Given no list, when `src/auth/a.ts` changes, then `fit` raises to `thorough`; when `docs/auth.md`, `src/auth.test.ts` or `.github/workflows/ci.yml` changes, then it does not.
- **Scenario:** Strict still refuses. Given no mutation command, when readiness runs under `strict`, then it exits 1.

### BDD Traceability

| BDD Scenario | Component(s) / Module(s) | Notes |
|---|---|---|
| No config file | `gate-readiness.py`, `detect.py` | NS-2, NS-17, NS-18 |
| Mixed repository, No linter, Linter not installed | `evidence.py`, `detect.py` | NS-3 to NS-9 |
| Old problems, Base cannot be compared, Silent failure | `evidence.py` | NS-8 |
| Broken manifest | `detect.py` | NS-5 |
| A crash on both sides, The linter edits files | `evidence.py` | NS-8, NS-10 |
| Short pull request, A missing stage shows | `ledger.py`, `effort.py` | NS-14, NS-15 |
| Built-in sensitive files | `detect.py`, `effort.py` | NS-12, NS-13 |
| Strict still refuses | `gate-readiness.py` | NS-19 |

### QA Scenarios

#### Scenario 1: A repository that never heard of the harness

In a scratch npm repository with a `test` and a `lint` script and no config: `gate-readiness.py` has no WARN,
`detect.py show` names both scripts, `evidence.py lint` runs the linter after a change and records it.

#### Scenario 2: Two stacks

A Python service with Ruff beside a JavaScript app: a change in one part runs only its linter.

#### Scenario 3: A repository with old lint problems

A change that adds nothing passes and says so. A change that adds a problem fails and shows only that one.

#### Scenario 4: The pull request text

Record a few stages and render: one line on top, the table folded, `ledger.py check --from-body` accepts it.

## Edge Cases & Error Handling

- A lint script that fixes files leaves the tree changed: NS-10.
- A linter that counts problems in a summary line: the digits are ignored, the problem lines are compared.
