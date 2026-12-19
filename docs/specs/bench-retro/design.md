# bench-retro — Design

**Status:** Approved
**Last Updated:** 2026-12-19

## Architecture

`sdd-bench retro` is a new subcommand group of the `bench` plugin's CLI (slice 1), with two
subcommands: `collect` (network, through `gh api` only) and `report` (offline). They meet at one
file, `sdd-bench/prs@1`, so another code host only needs its own collector.

```
gh api ──► retro collect ──► prs.json (prs@1) ──► retro report ──► report.md (+ retro.json)
                                                      ▲
                                    --clone: escapes.py --json, git log --first-parent
```

### Component / Hook Design

| Module (under `plugins/bench/scripts/bench/`) | Responsibility |
|---|---|
| `clock.py` | `now()` (UTC, or `SDD_BENCH_NOW`), `parse_datetime(text)` (ISO 8601 with seconds and an offset, else `None`), `format_utc(dt)` (`YYYY-MM-DDTHH:MM:SSZ`). |
| `prsfmt.py` | `SCHEMA = "sdd-bench/prs@1"`; `load(path)` returns the parsed object or raises `PrsError(message)` with the exact text after `error: ` of Story 1 (`<file>: <reason>` or `<file>: <field path>: <reason>`); `dump(path, obj)` writes JSON with a final newline, creating parent folders, through a temporary file in the same folder and `os.replace`, so a failure leaves an existing file unchanged. |
| `ledger_group.py` | `classify(body) -> str`: Story 3, with `EMBED_RE = re.compile(r"<!-- sdd-ledger:v1:(\S*) -->")` (the `ledger.py` pattern) and `base64.b64decode(payload, validate=True)`. |
| `ghcollect.py` | `collect(repo, since_dt, ci) -> list of prs@1 entries` through `gh_json(path)`, which runs `gh api <path>` and returns parsed JSON or raises `GhError(message)` (`gh not found`, or `gh api <path>: <first non-blank stderr line>`, `exit <code>` when stderr is blank). Paging as Story 2. |
| `followups.py` | `find_escapes_script(explicit)`; `followup_fixes(clone, script, days, fix_window, numbers) -> {pr: count}` runs `python3 <script> --json --since <days> --max-age <fix_window> --out <tmp>` with `cwd=clone`, `<tmp>` in a `tempfile.TemporaryDirectory` outside the clone; `reverts(clone, branch, numbers) -> {pr: count}`; `branch_of(clone)` reads `branching.mainBranch` from `<clone>/.claude/sdd/config.json`, else `main` (as `escapes.py` does). Errors raise `RetroError(message)` with the Story 4 texts. |
| `retro.py` | `rows(prs, groups, fixes, reverts)` per pull request; `summarize(rows)` per group (Story 5 columns); `render_markdown(meta, rows, groups, clone)`; `render_json(...)`; median and percent helpers. |
| `cli.py` (changed) | `retro` subparser with `collect` and `report`; maps `PrsError`, `GhError`, `RetroError` to `error: ...` and exit 2. |

`escapes.py` lookup: `--escapes <path>` when given, made absolute against the caller's working
directory before anything runs in the clone (the not-found message shows the path as typed), else
`Path(__file__).resolve().parents[3] / "sdd" / "scripts" / "escapes.py"` (from
`plugins/bench/scripts/bench/followups.py` up to `plugins/`).

### Data Model

`prs@1` and `retro@1` are as in requirements Stories 1 and 5. Per pull request, `report` computes:

| Value | Rule |
|---|---|
| `group` | `classify(body)` |
| `hours_to_merge` | `(merged_at - created_at)` in hours, one decimal |
| `red_commits` | `ci_failed_commits` (may be `null`) |
| `followup_fixes` | count from `followup_fixes`, `null` without `--clone` |
| `reverts` | count from `reverts`, `null` without `--clone` |
| `lines_changed` | `additions + deletions` |

Rounding: Python `decimal` with `ROUND_HALF_UP` for one-decimal values and for percents, so `2.25`
gives `2.3` and `12.5%` gives `13%`. Medians are computed on unrounded values, then rounded. In the
Markdown tables, one-decimal values are printed with one decimal (`3.0`), counts as integers, and the
group medians of integer columns with one decimal.

Group summary (`summarize`):

| Key | Rule |
|---|---|
| `prs` | number of pull requests in the group |
| `median_hours_to_merge` | median of `hours_to_merge` |
| `prs_with_red_ci` | pull requests with `red_commits >= 1`; `null` when no `red_commits` is known |
| `prs_with_red_ci_known` | pull requests with `red_commits` not `null` |
| `median_red_commits` | median of known `red_commits`; `null` when none |
| `prs_with_followup_fix` | pull requests with `followup_fixes >= 1`; `null` without `--clone` |
| `reverts` | sum of `reverts`; `null` without `--clone` |
| `median_lines_changed` | median of `lines_changed` |

Markdown cells: `PRs with red CI` is `<prs_with_red_ci> (<p>%)` with `p` over
`prs_with_red_ci_known`; `PRs with a follow-up fix` is `<n> (<p>%)` with `p` over `prs`; `null` is
`n/a`.

### Data Flow

**collect.** Parse arguments (argparse type checks: `--since` positive int, `--repo` matches
`^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$`). `since_dt = now() - days`. Page the closed list; for each entry
with `merged_at` not before `since_dt`, read the pull request; unless `--no-ci`, page its commits and
each commit's check runs. Build entries, sort by number, `dump` atomically. Any `GhError` stops the
run before `dump`.

**report.** `load` the file (Story 1 errors exit 2). Validate `--fix-window` (argparse positive int).
If `prs` is empty, write the short report and stop. If `--clone`: check `git -C <clone> rev-parse
--is-inside-work-tree` prints `true`, then find `escapes.py`, then compute `days =
ceil((now - oldest merged_at) / 1 day) + 1`, run it, parse stdout as JSON (an object with an
`escapes` list; on exit 0 with other output the error is `escapes.py failed (exit 0): output is not
its JSON report`; on a non-zero exit with blank stderr the line part is `no error output`), and map each escape's distinct origin `pr` values in the file to +1; then run `git
-C <clone> log --first-parent --format=%s <branch>` and apply the revert rule. `escapes.py` already
exits 2 on an unknown branch, so a failing `git log` here is unexpected; it raises
`RetroError("git log failed (exit <code>): <first non-blank stderr line>")`, exit 2. Build rows and groups,
render, write `--out` (and `--json`), print `Wrote <out>`.

Revert rule: `subject.startswith('Revert "')`; `quoted = subject[len('Revert "'):subject.rfind('"')]`
(empty when the last `"` is the opening one); `re.search(r"\(#(\d+)\)$", quoted)`.

## Decisions

| # | Question | Options Considered | Decision | Rationale |
|---|----------|--------------------|----------|-----------|
| 1 | One command or two | One `retro` that calls `gh`; `collect` + `report` | Two, joined by `prs@1` | Report is offline, rerunnable and testable; other hosts write `prs@1` |
| 2 | Follow-up fixes | Copy blame logic; reference-based heuristics; run `escapes.py` | Run `escapes.py` | One implementation of escape tracing; approved design names it |
| 3 | Escapes report file | Let it write into the clone; temp file | `--out` to a temporary folder | Does not litter the user's clone |
| 4 | Ledger parsing | Import `ledger.py`; own copy of the pattern | Own small parser with the same regex and strict base64 | `ledger.py` raises usage errors and exits; bench must not depend on sdd internals beyond running `escapes.py` |
| 5 | Clock | `datetime.now()`; injectable | `SDD_BENCH_NOW` env var | Deterministic tests through the CLI |
| 6 | Version | Keep 0.1.0; bump | `bench` 0.2.0 | New user-visible commands (release standard) |

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | `gh` missing or a `gh api` call fails mid-collection | `error: gh ...`, exit 2, existing `--out` unchanged | gh failure leaves the old file |
| Transport/Network | More than 100 closed pull requests, commits or check runs | Pages until a short page (or an all-old page for the PR list) | Collect pages past 100 |
| Concurrency/State | `--out` written while another run reads it | Atomic replace through a temporary file in the same folder | gh failure leaves the old file |
| Concurrency/State | `escapes.py` would write into the clone | `--out` points at a temporary folder; the clone's status is unchanged | Report leaves the clone clean |
| Boundary & Payloads | `prs@1` with a wrong type, a boolean as an integer, a bad date-time, merged before created | First problem in documented order, exit 2 | Broken prs file names the first problem |
| Boundary & Payloads | Ledger line malformed, not base64, wrong version, no profile | `ledger-unreadable` or `sdd` per Story 3 | Ledger lines are classified |
| Boundary & Payloads | `escapes.py` missing | `error: escapes.py not found at <path>`, exit 2, no report | Missing escapes script is an error |
| Boundary & Payloads | `escapes.py` printing non-JSON on exit 0 | `error: escapes.py failed (exit 0): output is not its JSON report`, exit 2 | Escapes script printing non-JSON is an error |
| Boundary & Payloads | `--fix-window` 0 or not a number | Usage error, exit 2, no report | Bad fix window exits 2 |
| Boundary & Payloads | Empty `prs` | Short report, no git or escapes run, exit 0 | Empty window gives a short report |

## Test Scenarios

### Unit Tests

- `clock.parse_datetime` accepts `Z` and `±HH:MM` with seconds and rejects a date only, a missing offset and garbage; `now()` honours `SDD_BENCH_NOW`.
- `prsfmt.load` reports the first problem in Story 1 order for each rule, including a boolean `number`, `ci_failed_commits` above `commits`, and a duplicate number.
- `classify` covers: no line, two lines (last wins), bad base64, non-JSON, `v` of `"1"` or `true`, `e` not a list, an entry not an object, profiles `fast`/`standard`/`strict`, another profile, no `p`.
- Revert parsing covers the two Story 4 examples, a subject without `(#N)`, and `Revert "` with no closing quote.
- Median of odd, even, empty; percent rounding half up (`1/8` gives 13%).

### BDD Scenarios

- **Scenario:** Collect writes merged pull requests. Given a fake `gh` that serves two closed pull requests, one merged inside the window and one not merged, When `retro collect --repo o/r --out prs.json` runs with `SDD_BENCH_NOW` set, Then prs.json holds the merged one with every Story 1 field, `Collected 1 merged pull requests from o/r` is printed and the exit code is 0.
- **Scenario:** Collect pages past 100. Given a fake `gh` whose first closed page has 100 entries and second has 3, and a pull request with 101 commits, When collect runs, Then both list pages and both commit pages are requested.
- **Scenario:** Collect stops at an old page. Given a first page of 100 entries all updated before the window, When collect runs, Then no second page is requested.
- **Scenario:** Red commits are counted. Given a pull request with three commits whose check runs are success, failure and timed_out, When collect runs, Then `ci_failed_commits` is 2.
- **Scenario:** No CI skips check runs. Given `--no-ci`, When collect runs, Then no commits or check-runs path is requested and `ci_failed_commits` is null.
- **Scenario:** gh failure leaves the old file. Given an existing prs.json and a fake `gh` that fails on the second call with an error line, When collect runs, Then `error: gh api <path>: <line>` is printed, the exit code is 2 and prs.json is unchanged.
- **Scenario:** Missing gh is an error. Given no `gh` on PATH, When collect runs, Then `error: gh not found` is printed and the exit code is 2.
- **Scenario:** Bad collect arguments exit 2. Given `--since 0` or `--repo nope`, When collect runs, Then the exit code is 2 and the fake `gh` was not called.
- **Scenario:** Broken prs file names the first problem. Given a prs file whose `prs[1].merged_at` is before its `created_at` and whose `prs[2].number` is a boolean, When `retro report` runs, Then `error: <file>: prs[1].merged_at: ...` is printed and the exit code is 2.
- **Scenario:** Unreadable prs file exits 2. Given a missing file, a non-JSON file, or a JSON list, When report runs, Then `error: <file>: <reason>` is printed and the exit code is 2.
- **Scenario:** Ledger lines are classified. Given pull requests whose bodies carry a standard ledger line, a fast one, a line with bad base64, and no line, When report runs, Then their groups are `sdd-standard`, `sdd-fast`, `ledger-unreadable` and `none`.
- **Scenario:** Report without a clone. Given a valid prs file, When report runs without `--clone`, Then the Markdown has the title, the window line, the observational sentence, "Follow-up fixes and reverts need --clone.", the By workflow and Pull requests tables with `n/a` in the fix and revert columns, `Wrote <path>` is printed and the exit code is 0.
- **Scenario:** Report with a clone counts fixes and reverts. Given a temporary git repository whose first-parent history has `feat: a (#1)`, `fix: b (#2)` and `Revert "feat: c (#3)" (#4)`, a stub escapes script that prints an escape with origins in pull requests 1 and 1 and 9, and a prs file with pull requests 1 to 4, When report runs with `--clone` and `--escapes <stub>`, Then pull request 1 has 1 follow-up fix, pull request 3 has 1 revert, the report says "Follow-up fixes and reverts count only pull requests whose squash commit subject ends with (#N).", and the stub was called with `--json --since <days> --max-age 14 --out <path outside the clone>`.
- **Scenario:** Report leaves the clone clean. Given the real `escapes.py` and a temporary repository, When report runs with `--clone`, Then `git status --porcelain` in the clone is empty afterwards.
- **Scenario:** Missing escapes script is an error. Given `--clone` at a git repository and `--escapes` at a missing path, When report runs, Then `error: escapes.py not found at <path>` is printed, no report is written and the exit code is 2.
- **Scenario:** Failing escapes script is an error. Given a stub that exits 3 with an error line, When report runs with `--clone`, Then `error: escapes.py failed (exit 3): <line>` is printed and the exit code is 2.
- **Scenario:** Escapes script printing non-JSON is an error. Given a stub that prints `hello` and exits 0, When report runs with `--clone`, Then `error: escapes.py failed (exit 0): output is not its JSON report` is printed, no report is written and the exit code is 2.
- **Scenario:** Relative escapes path resolves from the caller. Given a stub at `./stub.py` in the caller's directory and `--clone` at another folder, When report runs with `--escapes stub.py`, Then the stub runs and the exit code is 0.
- **Scenario:** Bad fix window exits 2. Given `--fix-window 0` or `--fix-window x`, When report runs, Then the exit code is 2 and no report is written.
- **Scenario:** Clone that is not a work tree is an error. Given `--clone` at an empty folder, When report runs, Then `error: --clone <path>: not a git work tree` is printed and the exit code is 2.
- **Scenario:** Empty window gives a short report. Given a prs file with no pull requests and `--clone` at an empty folder, When report runs, Then the report has the title, window line, observational sentence and "No merged pull requests in the window." and the exit code is 0.
- **Scenario:** Report layout and defaults. Given a prs file for `o/r` with pull requests in groups `none`, `sdd-fast`, `sdd-strict`, `sdd` and `ledger-unreadable`, and an existing `bench-results/retro-o-r.md` in the working directory, When report runs without `--out` and with `--json out/sub/r.json`, Then `bench-results/retro-o-r.md` is replaced and starts with `# Retro: o/r` and the window line, its By workflow rows are in the order sdd-strict, sdd-fast, sdd, none, ledger-unreadable, and `out/sub/r.json` was created with its folders.
- **Scenario:** JSON report has the documented keys. Given `--json r.json`, When report runs, Then r.json has `schema` `sdd-bench/retro@1`, the top keys, and per group and per pull request the keys of Story 5, with `null` for unknown values.
- **Scenario:** Group numbers follow the rules. Given a group of four pull requests with hours 1, 2, 3, 10, red commits 0, 1, null, 3, and lines 10, 20, 30, 40, When report runs, Then the group row shows median hours 2.5, `2 (67%)` with red CI, median red commits 1.0 and median lines 25.0.
- **Scenario:** The plugin documents retro. Given the repository, When checked, Then `plugin.json` and the marketplace list bench 0.2.0 and the README documents `retro collect`, `retro report` and every `prs@1` field.

### BDD Traceability

| BDD Scenario | Component(s) / Module(s) | Notes |
|---|---|---|
| Collect writes merged pull requests; Collect pages past 100; Collect stops at an old page; Red commits are counted; No CI skips check runs | ghcollect.py, cli.py | Story 2, fake `gh` on PATH |
| gh failure leaves the old file; Missing gh is an error; Bad collect arguments exit 2 | ghcollect.py, prsfmt.py, cli.py | Story 2 errors |
| Broken prs file names the first problem; Unreadable prs file exits 2 | prsfmt.py, clock.py | Story 1 |
| Ledger lines are classified | ledger_group.py | Story 3 |
| Report with a clone counts fixes and reverts; Report leaves the clone clean; Missing escapes script is an error; Failing escapes script is an error; Escapes script printing non-JSON is an error; Relative escapes path resolves from the caller; Clone that is not a work tree is an error | followups.py | Story 4 |
| Bad fix window exits 2 | cli.py | Story 4 |
| Report without a clone; Report layout and defaults; Empty window gives a short report; JSON report has the documented keys; Group numbers follow the rules | retro.py, cli.py | Story 5 |
| The plugin documents retro | plugin.json, marketplace.json, README.md | Constraints |

## QA Scenarios

Run from the repository root with `plugins/bench/scripts/sdd-bench`, `SDD_BENCH_NOW` set, and a fake
`gh` on PATH where noted (the tester writes it).

### Report from a hand-written prs file

A hand-written `prs@1` file with three pull requests (one with a standard ledger line, one with a
fast one, one with none) gives a report whose By workflow table has rows `sdd-standard`, `sdd-fast`
and `none` in that order, `n/a` in the fix and revert columns, and exit 0.

### Report on this repository with a clone

`retro report` on a hand-written prs file whose numbers match real merged pull requests of this
repository, with `--clone .`, finishes with exit 0, leaves `git status` unchanged, and shows a
number (not `n/a`) in the fix column.

### Broken prs file is refused

A prs file with `merged_at` before `created_at` prints `error: ...: prs[0].merged_at: ...` and exits 2.

### Collect through a fake gh

With a fake `gh` that prints canned JSON, `retro collect --repo o/r --out x.json` writes a file that
`retro report x.json` accepts.

## Edge Cases & Error Handling

- A pull request body that is `null` on GitHub is written as `""`.
- A `merged_at` exactly at the window start is kept.
- A pull request updated while collect pages through the list can appear on two pages; collect keeps
  its first appearance, so the file never repeats a number (Story 1).
- An escape origin with `pr: null` or a number not in the file is ignored.
- `escapes.py` writes to stderr on success; only its exit code and stdout are used.
- A title with `|` or a newline is escaped (`\|`, space) in the Markdown table.
