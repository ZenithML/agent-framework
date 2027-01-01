# Verification Integrity — Requirements

**Status:** Approved
**Last Updated:** 2026-12-25

> **Removed in 0.35.0:** the mutation gate, `gate-tests.py listed`, the second-opinion review and the `strict` profile. See [fewer-checks](../fewer-checks/requirements.md).

## Problem Statement

The harness has gates for design, boundaries, mutation, proof, review and pre-PR checks, but in
the repositories that use it they mostly do not run, and nothing outside the session that ran them
can tell whether they did. Checked on 2026-12-03:

- No consumer sets `commands.mutate`, `boundaries`, `verify.cli` or `review.sensitivePaths`, and
  one has no `commands.lint`. An unset `commands.mutate` under `strict` is only a warning in the
  run notes. A gate that skips looks the same as a gate that passed.
- Of 25 merged pull requests in one consumer, all run with the `standard` profile (exploratory QA
  on), one carries an Exploratory QA section. Stage skips are logged only in the transcript.
- Proof and evidence live in `.review/`, which is never committed. `proof.py` records no commit,
  so proof for an older commit reads the same as proof for HEAD.
- 24 of 196 test suites in one consumer are not run by its test command or CI. An executor can
  add a test file that no command runs and every gate stays green. Pull requests list tests that
  "also fail on main" with no owner or end date.
- Under `strict`, the Defender's rule that the Prosecutor's tests are read-only is prose only.
  Every reviewer runs on the same model family as the executor.
- `/sdd:codify` learns only from human corrections in transcripts. Bugs that shipped and were
  fixed later, the clearest sign that a gate missed something, are never read.

## Goals

1. G1: `gate-readiness.py` reports, for a given config and profile, every gate that will not run
   and the key that turns it on, and exits 1 under `strict` when a gate `strict` requires cannot
   run.
2. G2: `gate-tests.py` fails when a task adds test files and the test count does not rise, when a
   listed suite file is missing from the suite list, and when a failing test has no unexpired
   known-failure entry.
3. G3: `ledger.py` records each gate result against HEAD.
4. G4: `ledger.py render` produces the PR's Verification section and an embedded copy of the
   ledger.
5. G5: `ledger.py check` fails when a required stage is missing, failed or stale, including from a
   PR body in CI.
6. G6: `gate-tests.py readonly` fails when commits after the Prosecutor's commit change its tests
   or add skip markers to any test file.
7. G7: `second-opinion.py` runs a configured second reviewer and merges its findings into
   `.review/findings.json` so that `gate-review.py` judges them.
8. G8: `escapes.py` traces fix commits to the commits whose lines they changed and writes a report
   that `/sdd:codify --escapes` reads.

## Out of Scope

- Changes to consumer repositories (agent-anywhere, zenith, the private platform) beyond what the
  installer copies; their config and CI steps follow in their own pull requests.
- Signing or tamper-proofing the ledger. It is written by the agent; the goal is that a skipped or
  stale gate is visible and fails CI, not that a dishonest agent is stopped.
- Telling which test file a count increase came from. `ran` is count-based; `listed` covers repos
  with a suite list.
- Running skill evaluations, acceptance-criteria-to-test tracing and post-release smoke tests.
- Code-host branch protection or merge rules.
- A user interface. Hosts such as agent-anywhere read the files this produces.

## Definitions

- **Stage names** used by the ledger: `readiness`, `test`, `lint`, `design`, `boundaries`,
  `tests-ran`, `tests-listed`, `tests-readonly`, `mutation`, `critique`, `qa`, `explore`, `proof`,
  `review`, `review-second`, `pre-pr`, `known-failures`. `ledger.py record` rejects any other name
  with exit 2.
- **Required stages** per profile, checked by `ledger.py check`:

  | Profile | Required stages |
  |---|---|
  | `fast` | `test`, `review` |
  | `standard` | `fast` plus `design`, `tests-ran`, `tests-readonly`, `critique`, `qa`, `explore`, `proof` |
  | `strict` | `standard` plus `mutation` |

  A required stage passes when its latest entry is `ran` with exit 0, or `skipped` with a reason.
  `review-second`, `lint` and the others are recorded and rendered but not required. `readiness`
  is also required whenever the ledger has a `readiness` entry (so a refused strict run, recorded
  with exit 1, can never pass) or `--profile` is left out (VI-3.5).
- **Latest entry** for a stage: the last entry with that stage in the ledger file (it is
  append-only).
- **Documentation-only change** from a commit to a target commit T (HEAD, or `--head` in
  `ledger.py check`): every file in `git diff --name-only <commit> T` is under `docs.root` (default `docs/`) or is Markdown at the repository root (the `create-pr`
  Step 2a rule).
- **Test file**: a repo-relative POSIX path matching any glob in the existing key
  `test.filePattern` (comma-separated; default `**/*.test.*, **/*.spec.*, **/*_test.*, **/test_*.py`; paths under a `__pycache__/` directory are never test files).
  Globs use `fnmatch`, where `*` also crosses `/`; a leading `**/` also matches at the root, so
  `**/*.test.*` matches `a.test.js`; a glob with no `/` is also tried against the basename.
- **Explore on**: `--explore`/`--no-explore` for a run, else `pipeline.explore` when set (it
  overrides the profile in both directions), else on for `standard` and `strict`, off for `fast`.
- **Findings file**: `.review/findings.json` in the findings v1 shape that `gate-review.py`
  validates (`verdict`, `findings[]` with `severity` of `high`, `medium` or `low`), at most 15
  findings (`gate-review.py`'s limit).

## User Stories & Acceptance Criteria

### Story 1: Gate readiness

As the person starting a ship run, I want to know before it starts which gates will run, so that a
gate that would skip is never mistaken for one that passed.

- **VI-1.1** Given a config and `--profile P`, When `gate-readiness.py` runs, Then it prints one
  line per gate in this order: test, lint, design, boundaries, mutation, qa, explore, proof,
  review, review-second, risk. Each line is exactly `RUN <gate>`, `SKIP <gate>: <reason>` or
  `WARN <gate>: <reason> (set <key>)`, with single spaces. Any `FAIL:` lines (VI-1.3) follow
  after the last gate line.
- **VI-1.2** The status of each gate follows this table (`P` is the profile):

  | Gate | RUN when | Otherwise |
  |---|---|---|
  | test | `commands.test` set or found | WARN (set `commands.test`); required under every profile |
  | lint | `commands.lint` set or a linter found | SKIP: no linter in this repository |
  | design | P is `standard` or `strict` | SKIP: profile fast |
  | boundaries | `boundaries` non-empty | SKIP: no import rules, optional |
  | mutation | P is `strict`, or `pipeline.mutate` true, and `commands.mutate` set | SKIP when neither P nor `pipeline.mutate` asks for it; WARN (set `commands.mutate`) when asked for but unset; required under strict |
  | qa | P is not `fast` | SKIP under fast |
  | explore | explore on (see Definitions) | SKIP when explore is off |
  | proof | P is not `fast`, or explore is on | SKIP: profile fast |
  | review | always | — |
  | review-second | `review.secondOpinion.command` set and P is `strict` | SKIP: profile, or no second reviewer |
  | risk | always; the built-in list is used when `review.sensitivePaths` is not set | — |

- **VI-1.3** Given profile `strict` and `test` or `mutation` is WARN, When the script runs, Then it
  prints `FAIL: strict requires <gate>: set <key>` and exits 1. This is an intended change: a
  `strict` run without `commands.mutate` used to continue with a warning and now stops.
- **VI-1.4** Given profile `fast` or `standard`, When any gate is WARN, Then the script exits 0.
- **VI-1.5** Given `--md`, Then it prints a Markdown table `| Gate | Status | Note |` with the same
  rows, and the exit code is unchanged.
- **VI-1.6** Given an invalid config file, a missing one named with `--config`, or an unknown profile, Then it exits 2 with the
  reason on stderr.
- **VI-1.7** Given `--profile` is omitted, Then the profile is `pipeline.profile`, else `standard`.
- **VI-1.8 (pipeline)** The ship runbook runs `gate-readiness.py` before Stage 1, records it as
  `readiness`, stops on exit 1 and tells the user, and tells the user of a WARN. The table does not go
  into the PR body (amended by `no-setup`). `sdd-init` prints the lines at its end.

### Story 2: Tests that run

As a reviewer, I want every test the agent adds to be run by the project's test command, and every
tolerated failure to have an owner.

- **VI-2.1** Given two `evidence.py` snapshot files and `--added` test files, When
  `gate-tests.py ran --before B.json --after A.json --added F...` runs, Then it fails when
  `passed + failed` in A is not greater than in B, with `FAIL: <n> test file(s) added but the
  test count did not rise (<before> -> <after>); is the new file run by commands.test?`.
- **VI-2.2** Given `--added` files and either snapshot has `tests: null`, Then it prints `UNKNOWN: <which> snapshot has
  no parsed test counts` and exits 0. It never prints `OK` in that case.
- **VI-2.2a** Given `ran --files S.json --added F...`, where S comes from `evidence.py snapshot
  --test-files F...` (it runs `commands.testOne` once per file and nothing else), Then it fails once for
  each added file that was not run, did not exit 0, or passed with a readable count of 0 tests. A count it
  cannot read is a `NOTE:`, and so is an unset `test.suiteList`, because then nothing shows that
  `commands.test` runs the file. `--files` together with `--before` or `--after` exits 2.
- **VI-2.3** Given `--added` with no files, Then it prints `OK: no test files added` and exits 0.
  Given a snapshot path that cannot be read or parsed, or an `--added` path that does not
  exist, Then it exits 2.
- **VI-2.4** Given `test.suiteList` (a repo-relative path to a file holding a JSON array of paths,
  or one path per line with blank lines and `#` lines ignored; JSON is tried first), When
  `gate-tests.py listed` runs, Then it fails once per test file that is tracked by git, is not
  matched by a glob in `test.suiteExclude`, and is not in the list. `suiteExclude` wins over the
  pattern.
- **VI-2.5** Given `test.suiteList` is unset, Then `listed` prints `SKIP: test.suiteList is not
  set` and exits 0. Given `--config PATH` naming a file that does not exist, Then it exits 2 (only the
  default config path may be absent). Given it is set but the file is missing, Then it exits 2.
- **VI-2.6** Given `.claude/sdd/known-failures.json` (a JSON array), When `gate-tests.py known`
  runs, Then it fails for each entry missing `test`, `reason`, `owner` or `expires`, for an
  `expires` that is not `YYYY-MM-DD`, and for one whose date is before today in UTC (an entry is
  still valid on its `expires` day).
- **VI-2.7** Given `--failing NAME...`, Then `known` also fails for each name that is not exactly
  the `test` of a valid entry. Given no known-failures file, Then every `--failing` name fails and
  a run with no `--failing` prints `OK: no known failures` and exits 0.
- **VI-2.8 (pipeline)** After each executor task that adds test files, the ship runbook runs those files
  with `--test-files` and runs `ran` (since 0.39.0 without two full snapshots, see [affected-tests](../affected-tests/requirements.md)), plus `listed` when `test.suiteList` is set; exit 1 goes
  back to the executor like a red test (max 2 cycles). When `<TEST_CMD>` is red in a ship run or in
  `create-pr`, the agent runs `known --failing` with the failing names and continues only on exit
  0; the PR's Testing section names each tolerated failure with its owner and `expires`.
- **VI-2.9 (pipeline)** Given the tests that `evidence.py tests` picks cannot finish or be trusted on this machine and CI
  tests the pull request, Then the run records `test` as skipped with a reason that starts `CI decides:` and names
  what passed locally (at least every test file the change adds or touches), and it is finished only when
  CI is green. A failure in what ran locally is still red. Where CI does not test pull requests the rule does not apply.

### Story 3: Run ledger

As a reviewer, I want the Verification section of a PR to come from a record of what ran on which
commit, and CI to fail when that record is missing a stage or is out of date.

- **VI-3.1** Given a stage result, When `ledger.py record --stage S --status ran|skipped|failed
  [--exit N] [--reason R] [--output F] [--profile P]` runs, Then it appends to
  `.review/ledger.json` (`{"version": 1, "entries": [...]}`) an entry with `stage`, `status`,
  `exit`, `reason`, `profile`, `head` (`git rev-parse HEAD`), `dirty` (non-empty
  `git status --porcelain`), `created` (UTC ISO 8601) and `output_sha256` when `--output` is given.
  It creates `.review/` with a `.gitignore` of `*` when absent.
- **VI-3.2** Given `--status skipped` without `--reason`, or `--status ran` without `--exit`, or an
  unknown stage name, Then it exits 2 and writes nothing.
- **VI-3.3** Given `proof.py add`, Then the new entry carries `head`; `proof.py list --md` shows the
  first 7 characters in a Commit column.
- **VI-3.4** Given the ledger, When `ledger.py render` runs, Then it prints `## Verification`, a
  table `| Stage | Status | Commit | Note |` with the latest entry per stage in the order of the
  stage list, and a last line `<!-- sdd-ledger:v1:<base64 of the compact JSON of the latest entry
  per stage> -->`.
- **VI-3.4a** Given a ship run (the `readiness` entry names a profile) in which a required stage did not pass,
  When `ledger.py render` runs, Then it prints no section, lists one `FAIL:` line per stage on stderr and exits 1.
  Given `--unverified REASON`, Then it prints the section with `**Not fully verified:** REASON` first; an empty
  reason exits 2. Outside a ship run the section is always printed (0.38.0).
- **VI-3.5** Given `--profile P` (when a `readiness` entry records a stronger profile, the
  stronger one is used, in the order fast < standard < strict, so a run declared strict is never
  checked as fast; default: the `profile` of the latest `readiness` entry; with no
  `--profile` and no `readiness` entry, `readiness` itself fails as missing and the `standard` set
  is checked, so a ledger cannot pass by leaving the profile out) and `--head SHA` (default
  `git rev-parse HEAD`; SHA must exist locally, else exit 2), When `ledger.py check` runs, Then it
  prints one `FAIL:` line and exits 1 for each required stage whose latest entry is missing, is
  `failed`, is `ran` with a non-zero exit, was recorded with `dirty` true, or is stale. A stage is
  stale when it was recorded at a commit other than SHA and the change from it to SHA is not
  documentation-only. The per-task stages `tests-ran`, `critique`, `qa` and `explore` run on each
  task's commit, before later tasks and fix commits, so for them stale means instead that their
  commit is not an ancestor of SHA, or that `review` (which reads the whole final diff) is itself
  not fresh at SHA.
- **VI-3.6** Given an entry's commit is not in the local clone, Then the check fails for that stage
  with `FAIL: <stage>: commit <sha> not found; fetch full history (fetch-depth: 0)`.
- **VI-3.7** Given `--from-body FILE`, Then `check` reads `pull_request.body` when FILE is JSON with
  that field, otherwise FILE's text, and decodes the `sdd-ledger:v1` line. Given no such line, Then
  it prints `FAIL: no sdd-ledger line in the PR body` and exits 1. Given a line that does not
  decode, Then it exits 2.
- **VI-3.8** Given every required stage passes, Then `check` prints `OK: <n> stages at <short
  sha>` and exits 0.
- **VI-3.9 (pipeline)** The ship runbook, `create-pr` and the publisher record each gate and stage
  they run or skip; `create-pr` and the publisher put the `render` output in the PR body and
  replace it on every push. `docs/configuration.md` shows the consumer CI step
  `python3 .claude/scripts/ledger.py check --from-body "$GITHUB_EVENT_PATH" --head
  "${{ github.event.pull_request.head.sha }}"` with `fetch-depth: 0`.
- **VI-3.10 (pipeline)** Given an optional check (`lint`, `boundaries`, `tests-listed`, `review-second`, and
  `mutation` outside `strict`) whose setting is missing or that the profile or effort leaves out, Then the
  run records no ledger entry for it; the readiness table shows it.

### Story 4: Independent checks

As a maintainer, I want the rule that keeps the Defender away from the Prosecutor's tests enforced
by a script, and a second opinion from another model family when I ask for one.

- **VI-4.1** Given `--tests-commit C` (repeatable, one per task's Prosecutor commit), When
  `gate-tests.py readonly` runs, Then it fails once for each file added or modified in C that
  `git diff --name-status -M C HEAD` shows as deleted or renamed, or as modified with at least one
  line removed or changed (`git diff C HEAD -- <file>` has a `-` line). A modification that only
  adds lines, such as a kill-mutant or regression test appended later, passes; skip markers in
  those added lines are still caught (VI-4.2).
- **VI-4.2** Then it also fails once for each line added in `C..HEAD` to a test file that matches a
  skip marker: `.skip(`, `xit(`, `xdescribe(`, `xtest(`, `@pytest.mark.skip`, `pytest.skip(`,
  `@unittest.skip`, `.skipTest(`, `t.Skip(`, `@Disabled`, `@Ignore`, `#[ignore]`. A marker matches
  as a substring, so `@unittest.skipIf` and `@pytest.mark.skipif` count, except `@Disabled` and
  `@Ignore`, which match only as whole annotations (so `@IgnoreRest` does not count).
- **VI-4.2a** Given commits that a merge brought in from `branching.mainBranch` (default `main`, local or
  `origin/`), Then what they changed in test files does not count. The branch's own commits, merges of other
  branches, and an edit made in a merge commit (its content is not what git's merge gives by itself) do.
  Given HEAD is on the main branch, Then every change counts.
- **VI-4.3** Given C is not an ancestor of HEAD, Then it exits 2. Given no violations, Then it
  prints `OK: <n> test files unchanged since <short C>` and exits 0.
- **VI-4.4 (pipeline)** Under `standard` and `strict`, the ship runbook runs `readonly --all-tests`
  after each commit that follows the task's tests commit and records it as `tests-readonly`; exit 1
  goes back to the executor once, then escalates. Under `standard`, where one executor writes tests
  and code, the tests commit is read from git, and the task's start commit stands in when there is none.
- **VI-4.4a** Given `--all-tests`, Then VI-4.1 covers every test file that exists at C, not only the
  files C added or modified.
- **VI-4.4b** Given several tests commits, Then a file that a later one of them changed is checked
  against that later commit only. What a tests commit itself did to existing tests (a line removed
  or changed, a skip marker added) is printed as a `NOTE:` line and does not change the exit code;
  the runbook passes those lines to the code critic.
- **VI-4.5** Given a findings file whose `pass_mode` is `verification`, Then `second-opinion.py`
  prints `SKIPPED: second opinion runs on the audit pass only`, exits 0 and leaves the file
  unchanged. Given `review.secondOpinion.command` and the diff base, When `second-opinion.py run
  --base B` runs, Then it writes the prompt (review rules plus `git diff B...HEAD`) to
  `.review/second-opinion/prompt.md`, runs the command with the prompt on stdin, and takes the
  first JSON object in stdout that has a `findings` list.
- **VI-4.6** Then it adds each of those findings to `.review/findings.json` with `"reviewer":
  "<review.secondOpinion.name, default second-opinion>"`, drops exact duplicates (same file, line
  and summary), and when the combined count (existing plus new) exceeds 15 keeps the first 15 in
  this order: existing highs, new highs, existing others, new others. It sets `verdict` to
  `revise` when any kept finding is high, and exits 0.
- **VI-4.7** Given the command is unset, exits non-zero, times out (`review.secondOpinion.timeout`,
  default 600 seconds) or prints no JSON object with a `findings` list, Then `.review/findings.json`
  is unchanged, it prints `SKIPPED: <reason>` and exits 0.
- **VI-4.8 (pipeline)** `/sdd:review-diff` runs `second-opinion.py` after its own audit pass (pass
  1 only, never the verification pass) under `strict` or with `--second-opinion`, then records `review-second` as `ran` or `skipped` with the
  printed reason. `gate-review.py` then runs as today.

### Story 5: Learning from escapes

As a maintainer, I want bugs that were fixed after merge traced to the commits that introduced
them, so that the gate that missed them can be fixed.

- **VI-5.1** Given `--since N` (days, default 30) and `--branch B` (default `branching.mainBranch`,
  else `main`), When `escapes.py` runs, Then it reads `git log --first-parent B` for the window and
  keeps commits whose subject matches `^fix(\([^)]*\))?!?: `.
- **VI-5.2** Then for each fix, against its first parent, it blames the old side of each changed
  or removed line in files that are not test files and not documentation, and lists each distinct
  origin commit with `sha`, `subject`, `pr` (from a trailing `(#N)`, else null), `days` between the
  origin and the fix, and `spec` (whether the origin changed a file under `docs.root`/specs).
  Origins older than `--max-age` days (default 180) before the fix are left out. A fix that only
  adds lines has nothing to blame.
- **VI-5.3** Then each fix gets `tags`: `adds-test` when it changed a test file, `changes-spec`
  when it changed a file under `docs.root`, and `no-check` when it did neither.
- **VI-5.4** Given a fix that changes only test files or documentation, Then it is left out. Given
  a fix with no origin left after the `--max-age` filter (or one that only adds lines), Then
  it is listed with `origins: []`.
- **VI-5.5** Then it writes `.review/codify/escapes.md` (a summary line, then one section per fix:
  subject, tags, origins as a table) and, with `--json`, prints `{"version": 1, "branch", "since",
  "escapes": [...], "summary": {"fixes", "with_origin", "spec_origins"}}`, where all three count
  fixes: `fixes` listed, `with_origin` with at least one origin, `spec_origins` with at least one
  origin whose `spec` is true. The summary line reads `<fixes> fixes; <with_origin> traced to an
  origin; <spec_origins> traced to a change that had a spec`.
- **VI-5.6** Given a branch that does not exist or a directory that is not a git repository, Then
  it exits 2. Otherwise it exits 0, also with no fixes.
- **VI-5.7 (pipeline)** `/sdd:codify --escapes [--since N]` runs `escapes.py`, shows the report,
  and lets the person pick escapes to codify the same way as `--recall`; `--report-only` stops
  after the report.

## Constraints

- Every new script is Python 3 standard library only, runs from the repository root, and uses the
  exit codes of the existing gates: 0 pass, 1 fail, 2 usage or bad input.
- New and changed scripts write only under `.review/`; they read config and git.
- Every new config key (`test.suiteList`, `test.suiteExclude`, `review.secondOpinion`) is optional,
  defined in `config.schema.json` and documented in `docs/configuration.md`. A repository without
  them behaves as today, except that `strict` now stops when `commands.test` or `commands.mutate` is
  unset (VI-1.3), the run prints readiness lines, and the PR carries a Verification section.
- The scripts run the same under Claude Code, Codex and agy (no host-specific tools).
- git calls use only flags available in git 2.30 and later (`--name-status -M`, `blame
  --porcelain`, `log --first-parent`), and no GNU-only shell tools, so they run on macOS.
- Criteria marked "(pipeline)" are prompt-level changes to skills and the runbook; they are checked
  by `tests/` fixtures that assert the text is present, as for earlier pipeline changes.

## References

- [Pre-PR verification](../pre-pr-verification/requirements.md) (0.23.0): `evidence.py`,
  `create-pr` Step 2, the documentation-only reuse rule.
- [Proof and checks](../proof-and-checks/requirements.md) (0.22.0): `proof.py`, `/sdd:codify`.
- [Ship runbook](../../../plugins/sdd/standards/ship-runbook.md).
