# bench-retro — Requirements

**Status:** Approved
**Last Updated:** 2026-12-19

## Problem Statement

Before spending agent runs on an A/B benchmark, a team can learn something for free from the pull
requests it has already merged. Since the run ledger (sdd 0.24.0), a pull request opened through
`/sdd:ship` carries a `<!-- sdd-ledger:v1:<base64> -->` line in its body that records which profile
ran. The code host knows how long each pull request stayed open and which of its commits had red CI,
and the `sdd` plugin's `escapes.py` traces later `fix(...)` commits back to the pull request whose
lines they changed. Put together, these give a first, cheap look at whether changes made with
`/sdd:ship` (and with which profile) need fewer CI rounds and fewer follow-up fixes and reverts than
changes made without it.

This is slice 2 of the benchmark design (layer 1, "retro"). It adds `sdd-bench retro` to the `bench`
plugin from slice 1. It is observational: the groups did not get the same kind of work, so the report
says so and does not claim cause. The A/B runner (slice 4) is the fair comparison.

## Goals

- G1: `sdd-bench retro collect` reads the merged pull requests of one GitHub repository in a time
  window into a documented, host-neutral file (`sdd-bench/prs@1`), so another code host can feed the
  same report by writing that file.
- G2: `sdd-bench retro report` groups those pull requests by the workflow their body records and
  reports, per group: count, time to merge, CI red commits, follow-up fixes within a window and
  reverts.
- G3: `report` makes no network request: it reads only the collected file, and the local clone when
  `--clone` is given.

## Out of Scope

- Running agents, the A/B runner and scoring (slice 4); mining tasks from pull requests (slice 3).
- Collectors for GitLab or other hosts (the `prs@1` file is the extension point).
- Statistical tests or confidence intervals: the report gives counts, percents and medians only.
- Changing `escapes.py` or the ledger format.
- Follow-up fixes and reverts in repositories that do not squash-merge with a `(#N)` subject suffix
  (they show 0; the report says so, Story 5).

## Definitions

- **Now**: the current UTC time, or the value of the environment variable `SDD_BENCH_NOW` (an ISO
  8601 date-time with an offset) when it is set. Every time computation uses it, so tests are
  deterministic.
- **Date-time**: an ISO 8601 date-time with seconds and an offset (`Z` or `±HH:MM`), as GitHub returns
  them. The tool writes UTC with `Z`.
- **Median**: the middle value of the sorted values; for an even count, the mean of the two middle
  values. Values that are unknown (`null`) are left out; with no known values the median is unknown.
- **Percent**: a whole number, rounded half up, written `<count> (<p>%)`.

## User Stories & Acceptance Criteria

### Story 1: The pull-request file format

`sdd-bench/prs@1` is one JSON object:

| Field | Type | Rule |
|---|---|---|
| `schema` | string | exactly `sdd-bench/prs@1` |
| `repo` | string | `owner/name`: two non-empty parts of letters, digits, `.`, `_` or `-` |
| `since` | string | date-time: the start of the window |
| `collected_at` | string | date-time |
| `prs` | list of objects | may be empty |

Each entry of `prs`:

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

All fields are required. A JSON boolean is not an integer. Unknown extra fields are kept and ignored.

**Given** a file that cannot be read, is not valid JSON, or whose top level is not an object
**When** the user runs `sdd-bench retro report` on it
**Then** it prints `error: <file>: <reason>` and exits 2.

**Given** a file that breaks a rule in the tables
**When** the user runs `sdd-bench retro report` on it
**Then** it prints `error: <file>: <field path>: <reason>` for the first problem, checking the top
level fields in table order, then each entry of `prs` in list order with its fields in table order
(field paths like `prs[3].merged_at`, counted from 0), and exits 2.

### Story 2: Collect merged pull requests from GitHub

**Given** a repository `owner/name` that `gh` can read
**When** the user runs `sdd-bench retro collect --repo owner/name --out <file> [--since <days>]`
(`--out` required, `--since` a positive whole number of days, default 90)
**Then** it sets the window start to now minus `<days>` days and:
1. lists `repos/<owner>/<name>/pulls?state=closed&sort=updated&direction=desc&per_page=100&page=N`
   for N = 1, 2, ... and stops after a page with fewer than 100 entries or whose entries were all
   updated before the window start;
2. keeps the pull requests whose `merged_at` is set and not before the window start;
3. for each, reads `repos/<owner>/<name>/pulls/<n>` (title, body, created_at, merged_at, commits,
   additions, deletions);
4. for `ci_failed_commits`, lists `repos/<owner>/<name>/pulls/<n>/commits?per_page=100&page=N`
   (paged the same way) and, for each commit,
   `repos/<owner>/<name>/commits/<sha>/check-runs?per_page=100&page=N` (paged until a page has fewer
   than 100 runs); a commit counts when any check run's conclusion is `failure` or `timed_out`;
5. writes the `prs@1` file (entries sorted by `number`, parent folders created, an existing file
   replaced), prints `Collected <n> merged pull requests from <owner/name>` and exits 0.

**Given** `--no-ci`
**When** collect runs
**Then** it makes no commits or check-run requests and writes `ci_failed_commits: null`.

**Given** `gh` is not installed, or a `gh api` call exits non-zero
**When** collect runs
**Then** it prints `error: gh not found`, or `error: gh api <path with query>: <first non-blank line of
its error output>`, leaves any existing `--out` file unchanged, and exits 2.

**Given** a `--since` that is not a positive whole number, or a `--repo` not of the form in Story 1
**When** collect runs
**Then** it exits 2 with a usage error before any request.

### Story 3: Classify each pull request by workflow

**Given** a pull request body
**When** the report classifies it
**Then** it finds the ledger lines with the same pattern as `ledger.py`
(`<!-- sdd-ledger:v1:(\S*) -->`) and uses the last match:
- no match: group `none`;
- the payload is not strict base64 of UTF-8 JSON, or the JSON is not an object whose `v` is the
  integer 1 and whose `e` is a list of objects: group `ledger-unreadable`;
- otherwise the profile is the last `p` among the entries of `e` that is a non-empty string; the
  group is `sdd-<profile>` for `fast`, `standard` or `strict`, and `sdd` when there is no such `p` or
  it is another value.

### Story 4: Follow-up fixes and reverts

**Given** `--clone <path>`, a local clone of the repository
**When** the report runs on a file with at least one pull request
**Then**:
1. it runs the `sdd` plugin's `escapes.py` in the clone as
   `escapes.py --json --since <days> --max-age <fix-window> --out <a temporary file outside the clone>`,
   where `<days>` is the whole number of days from the oldest `merged_at` in the file to now, rounded
   up, plus 1; `escapes.py` reads the clone's own `.claude/sdd/config.json`, if any, and its branch
   default (`branching.mainBranch`, else `main`); `--fix-window` is a positive whole number of days,
   default 14;
2. for each escape in its output, each distinct `pr` among the origins that is a pull request in the
   file gets one follow-up fix;
3. it reads the first-parent subjects of the same branch (`git log --first-parent --format=%s`); a
   subject that starts `Revert "` is a revert; its quoted part is the text between that first `"` and
   the last `"`; if the quoted part ends with `(#N)`, pull request N gets one revert (two reverts of
   the same pull request count two; reverts are not limited to the fix window). For example `Revert "feat: x (#12)" (#15)` counts against 12,
   and `Revert "Revert "feat: x (#12)" (#15)" (#16)` counts against 15.

**Given** no `--clone`
**When** the report runs
**Then** follow-up fixes and reverts are unknown (`n/a` in Markdown, `null` in JSON) and the report
says "Follow-up fixes and reverts need --clone."

**Given** `--clone` that is not a git work tree, `escapes.py` not found (looked up at `--escapes <path>`,
else at `sdd/scripts/escapes.py` in the plugins folder that holds the bench plugin), or `escapes.py`
exiting non-zero or printing output that is not its JSON report
**When** the report runs on a file with at least one pull request
**Then** it prints `error: --clone <path>: not a git work tree`, `error: escapes.py not found at <path>`
or `error: escapes.py failed (exit <code>): <first non-blank line of its error output>` respectively,
writes no report, and exits 2. The checks run in that order: work tree, then `escapes.py` found,
then its run.

**Given** a `--fix-window` that is not a positive whole number
**When** the report runs
**Then** it exits 2 with a usage error.

### Story 5: The report

**Given** a valid `prs@1` file
**When** the user runs `sdd-bench retro report <file> [--clone <path>] [--fix-window <days>]
[--out <path>] [--json <path>]`
**Then** it writes a Markdown report to `--out` (default `bench-results/retro-<owner>-<name>.md`;
parent folders created, an existing file replaced), prints `Wrote <path>` and exits 0. The report has,
in order:
1. the title `# Retro: <owner/name>` and a line `Window: <since> to <collected_at>. Fix window:
   <fix-window> days.`;
2. the sentence "Observational: the groups did not get the same kind of work, so differences are not
   caused by the workflow alone. Use the A/B runner for a fair comparison.";
3. with `--clone`, the sentence "Follow-up fixes and reverts count only pull requests whose squash
   commit subject ends with (#N)."; without it, the sentence of Story 4;
4. `## By workflow`: a table with one row per group that has at least one pull request, in the order
   `sdd-strict`, `sdd-standard`, `sdd-fast`, `sdd`, `none`, `ledger-unreadable`, with the columns
   `Workflow`, `PRs`, `Median hours to merge` (one decimal), `PRs with red CI` (percent of the group's
   pull requests whose `ci_failed_commits` is known; `n/a` when none is known), `Median red commits`,
   `PRs with a follow-up fix` (percent of all the group's pull requests), `Reverts` (sum),
   `Median lines changed` (`additions + deletions`); unknown values are `n/a`;
5. `## Pull requests`: one row per pull request sorted by number, columns `PR` (`#N`), `Workflow`,
   `Hours to merge`, `Red commits`, `Follow-up fixes`, `Reverts`, `Lines changed`, `Title` (with `|`
   escaped).

**Given** `--json <path>`
**When** the report runs
**Then** it also writes (parent folders created) a JSON object with `schema: "sdd-bench/retro@1"`,
`repo`, `since`, `collected_at` (strings as in the file), `fix_window` (integer), `clone` (boolean),
`groups` (list in table order of objects with `group`, `prs`, `median_hours_to_merge`,
`prs_with_red_ci`, `prs_with_red_ci_known`, `median_red_commits`, `prs_with_followup_fix`, `reverts`,
`median_lines_changed`) and `prs` (list by number of objects with `number`, `group`,
`hours_to_merge`, `red_commits`, `followup_fixes`, `reverts`, `lines_changed`, `title`); counts are
integers, medians and hours numbers rounded to one decimal, unknown values `null`.

**Given** a file with no pull requests
**When** the report runs
**Then** it writes items 1 and 2 and "No merged pull requests in the window.", does not run
`escapes.py` or git, and exits 0.

## Constraints

- Python 3 standard library only, Linux and macOS; part of the `bench` plugin, bumping it to 0.2.0.
- `collect` is the only part that touches the network, and only through `gh api`.
- Uses `escapes.py` as it is, by running it, rather than copying its blame logic.
- Exit codes: 0 done, 2 usage, unreadable input or a failing external command.
- Docs: the plugin README documents both subcommands and the `prs@1` format.

## References

- Benchmark design (approved): https://claude.ai/artifact/XhEjLFXAKJ5u4h1U7FJNLu
- Slice 1 spec: `docs/specs/bench/requirements.md`
- Run ledger and its PR-body line: `plugins/sdd/scripts/ledger.py`
- Escape tracing: `plugins/sdd/scripts/escapes.py`
