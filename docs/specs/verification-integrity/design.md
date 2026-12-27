# Verification Integrity — Design

**Status:** Approved
**Last Updated:** 2026-12-03

> **Removed in 0.35.0:** the mutation gate, `gate-tests.py listed`, the second-opinion review and the `strict` profile. See [fewer-checks](../fewer-checks/requirements.md).

## Decision

Add five standard-library scripts under `plugins/sdd/scripts/` and wire them into the ship
runbook, `create-pr`, the publisher, `review-diff`, `codify` and `sdd-init`:

| Script | Stories | What it decides |
|---|---|---|
| `gate-readiness.py` | 1 | which gates run, skip or warn for a config and profile; strict refuses inert required gates |
| `gate-tests.py` (`ran`, `listed`, `known`, `readonly`) | 2, 4 | new tests are run, suites are listed, failures are known, the Prosecutor's tests are untouched |
| `ledger.py` (`record`, `render`, `check`) | 3 | what ran on which commit; the PR's Verification section; CI's freshness check |
| `second-opinion.py` (`run`) | 4 | a second reviewer's findings merged into `.review/findings.json` |
| `escapes.py` | 5 | fix commits traced to the commits whose lines they changed |

`proof.py add` gains a `head` field. A shared helper module is not added: each script stays a
single file a consumer can read and run on its own, as the existing gates do. Two small helpers
are therefore repeated, each about 20 lines, with one test file asserting they agree:

- **Config**: read `.claude/sdd/config.json` (`--config` overrides); a missing file means all
  defaults (`gate-readiness.py` too, since `no-setup`). Keys read: `docs.root` (default
  `docs`), `test.filePattern`, `branching.mainBranch` (default `main`).
- **Test-file matcher** (`gate-tests.py`, `escapes.py`): the requirements' Definitions rule. For
  each comma-separated glob G (stripped): match the path with `fnmatch.fnmatchcase(path, G)`; if G
  starts with `**/`, also match the path against `G[3:]`; if G has no `/`, also match the
  basename.
- **Documentation classifier** (`ledger.py`, `escapes.py`): a path is documentation when it
  starts with `<docs.root>/`, or has no `/` and ends in `.md` (Markdown at the repository root).

Version: sdd 0.24.0 (stacked on 0.23.0, pre-PR verification).

### Alternatives considered

| Option | Why not |
|---|---|
| Commit the ledger to the branch (`.sdd/ledger.json`) | Every gate run would dirty the tree and need a commit, which moves HEAD and makes the ledger stale by construction; the PR body is already rewritten on every push |
| A PreToolUse hook that blocks `git push` without a ledger | Hooks are Claude Code only; the scripts must run the same under Codex and agy. CI is the host-neutral enforcement point |
| Match a new test file's name in the test output | Runners print file names inconsistently and `evidence.py` keeps only the last 40 lines; a count delta plus an optional suite list is reliable and cheap |
| Make `readonly` part of `gate-boundaries.py` | Boundaries are import rules from config; test integrity is a different input (a commit) and belongs with the other test gates |
| Run the second opinion as a subagent on another model | A Claude Code subagent cannot use another provider's model; a shell command (for example `codex exec` or `gemini -p`) works from any host |
| Put escape tracing into `recall.py` | `recall.py` reads transcripts; escapes read git only. A separate script keeps both small, and codify reads both reports |

## Architecture

### `gate-readiness.py`

`gate-readiness.py [--profile P] [--config PATH] [--md]`. Loads the config (default
`.claude/sdd/config.json`), resolves the profile (flag, `pipeline.profile`, `standard`) and
evaluates the table in VI-1.2 in order. Each gate yields `(gate, status, reason, key)`. Plain
output prints the lines from VI-1.1; `--md` prints `| Gate | Status | Note |` with Status `RUN`,
`SKIP` or `WARN`, and Note empty for RUN, the reason for SKIP, and `<reason> (set <key>)` for
WARN; FAIL lines follow the table as plain lines. Under `strict`, a WARN on
`test` or `mutation` adds `FAIL: strict requires <gate>: set <key>` and exit 1. Exit 2 for an
unreadable config or unknown profile.

### `gate-tests.py`

One script, four subcommands, sharing config loading and the test-file matcher helper above
(including its leading `**/` rule).

- `ran --before B --after A --added F...`: reads the two snapshots' `tests` objects; `total =
  passed + failed`. No `--added`: OK. Either `tests` null: UNKNOWN, exit 0. `after <= before`:
  FAIL, exit 1.
- `ran --files S --added F...`: reads `test_files` of one snapshot (`{path: {cmd, exit, seconds, tests,
  tail}}`), which `evidence.py --test-files` writes. The commands run in `evidence.py`, so `gate-tests.py`
  itself still starts nothing but git, and a host may keep allowing it without asking.
- `readonly` and merges from main: the changes since C count only when this branch made them. Its own
  commits are `rev-list C..HEAD --not <main refs>`. A plain commit counts for the files it took lines from
  or deleted and the markers it added. A two-parent merge counts for a test file whose content is not what
  `git merge-file` gives for its two parents and their merge base. Main refs that already hold HEAD are left
  out, so work on main itself is checked in full.
- `listed`: reads `test.suiteList`; parses JSON array, else lines. Lists tracked files with
  `git ls-files`, keeps test files not matched by `test.suiteExclude`, and fails for each one not in
  the list (paths compared after stripping `./`).
- `known [--failing NAME...] [--file PATH]`: validates `.claude/sdd/known-failures.json` entries
  (VI-2.6, today = `datetime.now(timezone.utc).date()`), then checks each `--failing` name against
  valid entries' `test`. Output lists tolerated failures as `KNOWN: <test> (owner <o>, expires
  <d>)` so the agent can copy them into Testing.
- `readonly --tests-commit C`: `git merge-base --is-ancestor C HEAD` (else exit 2). C's files:
  `git diff-tree --no-commit-id -r --name-only --diff-filter=AM C`. Changes since C:
  `git diff --name-status -M C HEAD`; a row fails when its status is `M` or `D` and its path is one
  of C's files, or its status is `R*` and its old (first) path is one of C's files. The range
  starts at C, so C's own lines never fail the gate; `NOTE:` lines report the old test lines C itself
  removed or changed and the skip markers it added (`git diff-tree -p -U0 C`). `--all-tests` adds every
  test file of `git ls-tree -r C` to C's files. With several commits, files changed by a listed
  descendant of C are left to that descendant.
  Skip markers: `git diff -U0 --no-renames C HEAD`; the current file is taken from each `+++ b/<path>`
  header (`+++ /dev/null` means deleted: skip); for test files, each added line (`+`, not `+++`) is
  checked with one regex per marker that requires the marker to start a token:
  `(?<![\w.])xit\(`, `(?<![\w])xdescribe\(`, `(?<![\w])xtest\(`, `\.skip\(`,
  `@pytest\.mark\.skip\b`, `\bpytest\.skip\(`, `@unittest\.skip\b`, `\bt\.Skip\(`,
  `@Disabled\b`, `@Ignore\b`, `#\[ignore\]`. So `sys.exit(` and `@IgnoreRest` do not match.

### `ledger.py`

- File: `--ledger PATH`, default `.review/ledger.json`, `{"version": 1, "entries": [...]}`. Writers take an exclusive lock on
  `.review/ledger.lock` (`fcntl.flock`; `msvcrt.locking` on Windows), read, append, write to a
  temporary file and `os.replace` it, as `proof.py` does.
- `record`: validates (VI-3.2), then appends the entry of VI-3.1. `output_sha256` is the SHA-256 of
  the file's bytes.
- `render [--ledger PATH]`: latest entry per stage in stage-list order. Status column: `ran (exit
  N)`, `skipped`, `failed`. Commit: 7 characters, plus ` (dirty)` when dirty. Note: the reason.
  Compact JSON: `{"v":1,"e":[{"s":stage,"t":status,"x":exit,"h":head,"d":dirty,"r":reason,"p":profile}]}`
  with `separators=(",", ":")`, base64 standard alphabet. An empty ledger renders `No verification
  recorded.` and an empty `e` list.
- `check [--profile P] [--head SHA] [--ledger PATH | --from-body FILE]`: builds the latest entry per
  stage from either source; profile default from the latest `readiness` entry's `profile`; with
  neither, `readiness` is added to the required set and the `standard` set is used; `--head`
  must resolve locally (`git rev-parse --verify`), else exit 2; required set from the Definitions table. For each required stage applies VI-3.5 in this
  order, to every status including `skipped`: missing, failed (`failed` or `ran` with non-zero
  exit), dirty, commit not found (VI-3.6, via `git cat-file -e <sha>^{commit}`), stale (`head !=
  SHA` and not documentation-only from `head` to SHA, using `git diff --name-only head SHA` and
  the documentation classifier). One `FAIL:` line per stage, the first reason only. These checks
  use only `stage`, `status`, `exit`, `head` and `dirty`, which the compact form keeps (`s`, `t`,
  `x`, `h`, `d`), so `--from-body` and the file give the same result.
- `readiness` is recorded by the caller as `ran` with the script's exit code; an exit 1 is a
  failed stage, so a strict run that was refused can never pass `check`.

### `second-opinion.py`

`second-opinion.py run --base B [--findings PATH] [--config PATH]`. Reads
`review.secondOpinion` (`command`, `name`, `timeout`). Unset command: `SKIPPED: review.secondOpinion.command
is not set`. Builds the prompt: a fixed header with the findings v1 schema, the proof-of-bug rule
and "print only one JSON object", then `git diff B...HEAD`. Writes it to
`.review/second-opinion/prompt.md`, runs the command through the shell with the prompt on stdin
and the timeout, in its own process group (`start_new_session=True`; on timeout
`os.killpg(pgid, SIGKILL)` then save what was printed to `output.txt` only: output from a timed-out run is never parsed
or merged, and the result is SKIPPED; on Windows `taskkill /T /F`), saves stdout to `.review/second-opinion/output.txt`, and scans stdout for the first
decodable JSON object with a `findings` list (`json.JSONDecoder.raw_decode` from each `{`).
Merges as VI-4.6 and writes the findings file atomically, setting `verdict` to `revise` when a
kept finding is high and `pass` otherwise. The findings file is read first: missing or not JSON
is exit 2, even when the command is unset, because the first review must have run. It does not validate the merged file;
`gate-review.py` does, and an unprovable high from the second reviewer is handled by the existing
rerun-and-downgrade rule.

### `escapes.py`

`escapes.py [--since N] [--branch B] [--max-age D] [--json] [--out PATH]`.
`git log --first-parent --since=<N>.days --format=%H%x00%s%x00%ct B`; subject regex from VI-5.1.
Exit 2 when `git rev-parse --is-inside-work-tree` fails or `git rev-parse --verify <B>` fails.
A fix with no parent (root commit) is skipped. A merge commit is diffed against its first
parent. For each fix: `git diff --no-renames --name-only <fix>^ <fix>` for its files, split into
test (matcher), docs (classifier) and code; `git diff --no-renames -U0 <fix>^ <fix> -- <code
files>` for hunks, taking old ranges from `@@ -a,b` headers with `b > 0` (`b` absent means 1)
and the file from the `--- a/<path>` line (`/dev/null` means added: nothing to blame). `git blame --porcelain -L a,+b <fix>^ -- <file>` gives origin
SHAs. Each origin's subject (`git log -1 --format=%s%x00%ct`), PR from `\(#(\d+)\)$`, `days` from
commit times, `spec` from `git show --name-only` touching `<docs.root>/specs/`. Origins older than
`--max-age` dropped. Report written to `.review/codify/escapes.md` (or `--out`).

### Pipeline text

- `standards/ship-runbook.md`: a **Stage 0: Readiness** before Stage 1 (VI-1.8); a **Ledger**
  section listing which step records which stage; test gates after each executor task (VI-2.8);
  `readonly` after each code commit under `standard` and `strict` (VI-4.4); the known-failures rule; state
  machine rows for READINESS and TEST_GATES.
- `skills/ship/SKILL.md`: profile table notes that strict stops on inert required gates.
- `skills/create-pr/SKILL.md`: Step 2 records `test`, `lint`, `review`, `pre-pr` in the ledger;
  Step 5 puts `ledger.py render` in the body (replacing the section on later pushes); the
  known-failures rule in 2d.
- `agents/publisher.md`: the Verification section from `ledger.py render`, refreshed on every push.
- `skills/review-diff/SKILL.md`: `--second-opinion`; strict runs it; records `review-second`.
- `skills/codify/SKILL.md`: `--escapes [--since N]` mode.
- `skills/sdd-init/SKILL.md`: prints the readiness table at the end.
- `config/config.schema.json`: `test.suiteList`, `test.suiteExclude`, `review.secondOpinion`.
- `docs/configuration.md`, `docs/how-it-works.md`, `docs/plugins.md`: the new keys, scripts and
  the consumer CI step.

## Decisions

| # | Question | Options Considered | Decision | Rationale |
|---|----------|--------------------|----------|-----------|
| 1 | Where the CI check reads the ledger | committed file; PR body; PR comment | PR body hidden line | Rewritten on every push already; readable offline from `$GITHUB_EVENT_PATH` without a token |
| 2 | Encoding of the embedded ledger | raw JSON; base64 JSON | base64 | Reasons can contain `-->`, which would end the HTML comment |
| 3 | What counts as stale | any commit change; docs-only exception; ancestor rule for per-task stages | docs-only exception; per-task stages (`tests-ran`, `critique`, `qa`, `explore`) need an ancestor commit plus a fresh `review` | Same rule as `create-pr` 2a; a docs checkpoint commit must not invalidate the run. Per-task stages run before later tasks and fixes by design, so re-running every critic and tester at the final HEAD would cost a second full run; the final `review` reads the whole diff and must be fresh |
| 4 | Required gates under strict | all gates; test and mutation | test and mutation | They are the two whose absence silently weakens the strict profile; others warn |
| 5 | Known-failure match | substring; exact | exact | A substring would let one entry cover unrelated failures |
| 6 | Second-opinion trigger | always; strict and flag | strict and `--second-opinion` | It costs a second model run; strict is the risk profile |
| 7 | Test count source | new parser; `evidence.py` snapshots | `evidence.py` | Already parses Jest, Vitest, pytest, node TAP, unittest and go |

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | the second-opinion command hangs | killed after `review.secondOpinion.timeout`; findings unchanged; SKIPPED with the reason | Second opinion times out |
| Transport/Network | the second-opinion command exits non-zero (no network, no login) | findings unchanged; SKIPPED with the exit code | Second opinion command fails |
| Transport/Network | CI clone is shallow and a ledger commit is missing | the stage fails with the fetch-depth hint | Ledger commit not in clone |
| Concurrency/State | two gates record to the ledger at once | both entries kept; the file stays valid JSON | Concurrent ledger writes keep both entries |
| Concurrency/State | code changed after a gate ran | that stage fails as stale | Stale stage fails the check |
| Concurrency/State | only docs changed after a gate ran | the stage passes | Docs-only change keeps a stage fresh |
| Concurrency/State | a gate ran on a dirty tree | that stage fails | Dirty entry fails the check |
| Boundary & Payloads | PR body without a ledger line | exit 1 with one FAIL line | PR body without ledger fails |
| Boundary & Payloads | ledger line that does not decode | exit 2 | Corrupt ledger line is a usage error |
| Boundary & Payloads | snapshot without parsed test counts | UNKNOWN, exit 0, never OK | Unparsed counts are unknown |
| Boundary & Payloads | known-failures entry with a bad date or missing owner | FAIL for that entry | Bad known-failure entry fails |
| Boundary & Payloads | second reviewer prints prose around the JSON or no JSON | first valid object used; none means SKIPPED | Second opinion output with prose |
| Boundary & Payloads | merged findings exceed 15 | highs kept first, total capped at 15 | Merged findings are capped |
| Boundary & Payloads | fix commit touching only tests or docs | left out of the escape report | Test-only fix is not an escape |
| Boundary & Payloads | tests commit not an ancestor of HEAD | exit 2 | Readonly rejects a foreign commit |

## Test Scenarios

### Unit Tests

- `gate-readiness.py`: each row of VI-1.2 for each profile; strict FAIL lines and exit codes;
  `--md`; bad config and profile.
- `gate-tests.py ran`: rise, no rise, unparsed, no added files, unreadable snapshot.
- `gate-tests.py listed`: unlisted file, excluded file, JSON and line formats, unset key, missing
  list.
- `gate-tests.py known`: valid, expired yesterday, valid today, bad date, missing field,
  `--failing` matched and unmatched, no file.
- `gate-tests.py readonly`: modified, deleted and renamed test, added skip markers per language,
  untouched tests, non-ancestor commit.
- `ledger.py record`: entry fields, dirty flag, validation errors, `.review/.gitignore` created,
  concurrent writers.
- `ledger.py render` and `check`: required sets per profile, latest-entry rule, stale, docs-only,
  dirty, missing commit, `--from-body` with an event JSON and with raw text, missing and corrupt
  lines, profile default from `readiness`.
- `proof.py add` records `head`; `list --md` has a Commit column.
- `second-opinion.py`: unset command, success with merge and dedupe, verdict change, cap, non-zero
  exit, timeout, no JSON, prose around JSON.
- `escapes.py`: fix traced to origin with PR number, tags, test-only fix left out, max-age, no
  fixes, missing branch, JSON shape.
- Pipeline text: runbook, ship, create-pr, publisher, review-diff, codify and sdd-init carry the new
  steps (string fixtures, as `tests/test_pre_pr_verification.py` does).

### BDD Scenarios

- **Scenario:** Readiness lists every gate. Given a config with only `commands.test`, When `gate-readiness.py --profile standard` runs, Then it prints the eleven gates in order with RUN, SKIP or WARN and the key to set, and exits 0 (VI-1.1, VI-1.2, VI-1.4, VI-1.7).
- **Scenario:** Strict refuses an inert mutation gate. Given no `commands.mutate`, When `--profile strict` runs, Then it prints `FAIL: strict requires mutation: set commands.mutate` and exits 1 (VI-1.3).
- **Scenario:** Readiness renders Markdown. Given `--md`, Then the output is a `| Gate | Status | Note |` table whose RUN rows have an empty Note and whose WARN rows end in `(set <key>)`, and the exit code matches the plain run (VI-1.5).
- **Scenario:** Readiness rejects bad input. Given an invalid config or `--profile turbo`, Then it exits 2 (VI-1.6).
- **Scenario:** New tests must raise the count. Given snapshots with 10 then 10 tests and one added file, When `gate-tests.py ran` runs, Then it fails; with 10 then 12 it passes (VI-2.1).
- **Scenario:** Ran handles no files and bad snapshots. Given `--added` with no files, Then it prints `OK: no test files added`; given a snapshot path that does not exist, Then it exits 2 (VI-2.3).
- **Scenario:** Unparsed counts are unknown. Given a snapshot with `tests: null`, Then `ran` prints UNKNOWN and exits 0 (VI-2.2).
- **Scenario:** Unlisted suites fail. Given `test.suiteList` naming two of three test files, When `listed` runs, Then it fails for the third unless `test.suiteExclude` matches it, in both the JSON and the line format (VI-2.4).
- **Scenario:** Listed without a suite list. Given no `test.suiteList`, Then `listed` prints SKIP and exits 0; given one pointing at a missing file, Then it exits 2 (VI-2.5).
- **Scenario:** Bad known-failure entry fails. Given an entry without `owner`, or one that expired yesterday, When `known` runs, Then it fails for that entry; an entry expiring today passes (VI-2.6).
- **Scenario:** Failing tests must be known. Given `--failing a b` and a valid entry for `a` only, Then `known` fails for `b`; given no known-failures file, Then `--failing a` fails and a run without `--failing` prints `OK: no known failures` (VI-2.7).
- **Scenario:** Ledger records the commit. Given a clean repo, When `ledger.py record --stage test --status ran --exit 0` runs, Then the entry has `head` equal to HEAD and `dirty` false, and `.review/.gitignore` exists (VI-3.1).
- **Scenario:** Ledger rejects incomplete entries. Given `--status skipped` without a reason, or stage `deploy`, Then it exits 2 and the file is unchanged (VI-3.2).
- **Scenario:** Proof records the commit. Given `proof.py add`, Then the entry has `head` and `list --md` shows a Commit column (VI-3.3).
- **Scenario:** Render embeds the ledger. Given two entries for `test`, When `render` runs, Then the table shows the later one and the `sdd-ledger:v1` line decodes to the same latest entries (VI-3.4).
- **Scenario:** Missing required stage fails. Given a ledger with only `test` and profile standard, When `check` runs, Then it fails for `review`, `design`, `tests-ran`, `critique`, `qa`, `explore` and `proof` (VI-3.5).
- **Scenario:** Leaving out the profile does not weaken the check. Given a ledger with `test` and `review` at HEAD and no `readiness` entry, When `check` runs without `--profile`, Then it fails for `readiness` and the other standard stages (VI-3.5).
- **Scenario:** Stale stage fails the check. Given `test` recorded before a code commit, When `check` runs at the new HEAD, Then `test` fails as stale (VI-3.5).
- **Scenario:** Per-task stage on an ancestor passes. Given `critique` recorded at an earlier commit of the branch and `review` recorded at HEAD, When `check` runs, Then `critique` passes; Given `review` is stale or `critique`'s commit is not an ancestor of HEAD, Then `critique` fails as stale (VI-3.5).
- **Scenario:** Docs-only change keeps a stage fresh. Given `test` recorded before a commit that only changes `docs/`, Then `test` passes (VI-3.5).
- **Scenario:** Unknown head is a usage error. Given `--head` naming a commit that does not exist, Then `check` exits 2 (VI-3.5).
- **Scenario:** Dirty entry fails the check. Given `test` recorded with a dirty tree, Then it fails (VI-3.5).
- **Scenario:** Ledger commit not in clone. Given an entry whose `head` is not in the repository, Then the stage fails with the fetch-depth hint (VI-3.6).
- **Scenario:** PR body without ledger fails. Given an event JSON whose `pull_request.body` has no ledger line, Then `check --from-body` exits 1 with `FAIL: no sdd-ledger line in the PR body` (VI-3.7).
- **Scenario:** Corrupt ledger line is a usage error. Given a line whose base64 does not decode to JSON, Then `check --from-body` exits 2 (VI-3.7).
- **Scenario:** Complete ledger passes. Given every fast stage ran at HEAD, Then `check --profile fast` prints `OK` and exits 0, from the file and from a rendered body (VI-3.7, VI-3.8).
- **Scenario:** Concurrent ledger writes keep both entries. Given two `record` processes started together, Then the ledger holds both entries and is valid JSON (VI-3.1).
- **Scenario:** Readonly catches edited tests. Given a tests commit and a later commit that modifies, deletes or renames one of its files, When `readonly` runs, Then it fails for that file (VI-4.1).
- **Scenario:** Readonly catches skip markers. Given a later commit adding `it.skip(` or `@unittest.skip` to a test file, Then it fails for that line; a later line `sys.exit(1)` or `@IgnoreRest` in a test file does not fail; untouched tests print OK (VI-4.2, VI-4.3).
- **Scenario:** Readonly rejects a foreign commit. Given a commit that is not an ancestor of HEAD, Then it exits 2 (VI-4.3).
- **Scenario:** Second opinion merges findings. Given a pass findings file and a command printing one high finding with a reproduction plus one finding identical in file, line and summary to an existing one, When `second-opinion.py run` runs, Then findings.json gains only the high, with `reviewer` set, and verdict `revise` (VI-4.5, VI-4.6).
- **Scenario:** Merged findings are capped. Given 2 existing highs and 10 existing lows, and 5 new highs and 3 new lows, Then 15 remain: the 2 existing highs, the 5 new highs and the first 8 existing lows, in that order (VI-4.6).
- **Scenario:** Second opinion output with prose. Given a command printing text, then the JSON object, then text, Then the object is used; given only text, Then SKIPPED (VI-4.5, VI-4.7).
- **Scenario:** Second opinion command fails. Given a command exiting 1, or no command set, Then findings.json is unchanged and it prints SKIPPED with the reason, exit 0 (VI-4.7).
- **Scenario:** Second opinion times out. Given a command that sleeps past the timeout, Then SKIPPED and findings unchanged (VI-4.7).
- **Scenario:** Escapes trace a fix to its origin. Given a `feat: add x (#5)` commit and a later `fix(x): y (#7)` changing its lines with a test, When `escapes.py --since 30 --json` runs, Then the escape lists origin PR 5 and tag `adds-test`, and the report file exists (VI-5.1, VI-5.2, VI-5.3, VI-5.5).
- **Scenario:** Escape tags and spec origins. Given an origin `feat: b (#3)` that also changed `docs/specs/b/requirements.md`, a fix to its lines that changes `docs/specs/b/design.md` and no test, and a second fix with neither, Then the first is tagged `changes-spec` with an origin whose `spec` is true, the second `no-check`, and the summary is `2 fixes; 2 traced to an origin; 1 traced to a change that had a spec` (VI-5.2, VI-5.3, VI-5.5).
- **Scenario:** Old or missing origins. Given `--max-age 1` and an origin committed 10 days before its fix, or a fix that only adds lines, Then the fix is listed with `origins: []` and does not count in `with_origin` (VI-5.2, VI-5.4).
- **Scenario:** Test-only fix is not an escape. Given a fix changing only test files, Then it is not listed (VI-5.4).
- **Scenario:** Escapes reject a missing branch. Given `--branch nope`, Then it exits 2; given no fix commits, Then it exits 0 with zero fixes (VI-5.6).
- **Scenario:** Pipeline text wires the gates. Given the runbook and skills, Then they name Stage 0 readiness, the test gates after executor tasks, readonly under strict, the ledger records, the rendered Verification section, the second opinion in review-diff, `--escapes` in codify and the readiness table in sdd-init (VI-1.8, VI-2.8, VI-3.9, VI-4.4, VI-4.8, VI-5.7).

### BDD Traceability

| BDD Scenario | Component(s) / Module(s) | Notes |
|---|---|---|
| Readiness lists every gate; Strict refuses an inert mutation gate; Readiness renders Markdown; Readiness rejects bad input | `gate-readiness.py` | VI-1.1 to VI-1.7 |
| New tests must raise the count; Ran handles no files and bad snapshots; Unparsed counts are unknown; Unlisted suites fail; Listed without a suite list; Bad known-failure entry fails; Failing tests must be known | `gate-tests.py` | VI-2.1 to VI-2.7 |
| Ledger records the commit; Ledger rejects incomplete entries; Render embeds the ledger; Missing required stage fails; Leaving out the profile does not weaken the check; Unknown head is a usage error; Stale stage fails the check; Per-task stage on an ancestor passes; Docs-only change keeps a stage fresh; Dirty entry fails the check; Ledger commit not in clone; PR body without ledger fails; Corrupt ledger line is a usage error; Complete ledger passes; Concurrent ledger writes keep both entries | `ledger.py` | VI-3.1, VI-3.2, VI-3.4 to VI-3.8 |
| Proof records the commit | `proof.py` | VI-3.3 |
| Readonly catches edited tests; Readonly catches skip markers; Readonly rejects a foreign commit | `gate-tests.py readonly` | VI-4.1 to VI-4.3 |
| Second opinion merges findings; Merged findings are capped; Second opinion output with prose; Second opinion command fails; Second opinion times out | `second-opinion.py` | VI-4.5 to VI-4.7 |
| Escapes trace a fix to its origin; Escape tags and spec origins; Old or missing origins; Test-only fix is not an escape; Escapes reject a missing branch | `escapes.py` | VI-5.1 to VI-5.6 |
| Pipeline text wires the gates | runbook, ship, create-pr, publisher, review-diff, codify, sdd-init | VI-1.8, VI-2.8, VI-3.9, VI-4.4, VI-4.8, VI-5.7 |

## QA Scenarios

- **QA 1: Readiness in a bare repo.** In a temporary git repo with `{"commands": {"test": "true"}}`, run `gate-readiness.py --profile strict`; see the FAIL line for mutation and exit 1. Add `commands.mutate` and see exit 0.
- **QA 2: An unrun test is caught.** In a temporary Python repo with `commands.test` set to `python3 -m unittest discover -s tests`, snapshot, add `tests/test_new.py` in a directory the command does not discover (`other/test_new.py`), snapshot again, run `gate-tests.py ran --added other/test_new.py`; see FAIL. Move it into `tests/`, snapshot, and see OK.
- **QA 3: The ledger goes stale.** Record `test` and `review` at HEAD, render into a file, run `check --profile fast --from-body` on it and see OK. Commit a code change and see both stages fail as stale; commit only a `docs/` change instead and see OK.
- **QA 4: Edited Prosecutor tests are caught.** Commit a test file, then commit a change that adds `@unittest.skip` to it; run `readonly --tests-commit <first>` and see two FAIL lines (modified file, skip marker).
- **QA 5: A second reviewer's high finding changes the verdict.** Set `review.secondOpinion.command` to a script that prints one high finding; run `second-opinion.py run --base <base>` on a pass findings file; see the finding with `reviewer` and verdict `revise`, then run `gate-review.py` and see it accepted.
- **QA 6: An escape is traced.** In a temporary repo, commit `feat: add calc (#1)`, then `fix: off by one in calc (#2)` changing a line of it and adding a test; run `escapes.py --since 30` and read `.review/codify/escapes.md`: the fix lists origin PR 1 with tag `adds-test`.

## Edge Cases & Error Handling

- A repository with no `.claude/sdd/config.json`: every script uses its defaults; commands come
  from `detect.py` (see `no-setup`).
- Windows paths in `test.suiteList` are normalised to `/`.
- `ledger.py check` with an empty ledger fails every required stage, not with a usage error.
- `escapes.py` on a repository with no commits in the window prints the summary with zeros.
- `second-opinion.py` never deletes `.review/findings.json`; when it is missing it exits 2, before
  looking at the command (the first review must have run). VI-4.7's SKIPPED applies once the
  findings file has been read.
