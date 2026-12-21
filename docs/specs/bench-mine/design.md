# bench-mine — Design

**Status:** Approved
**Last Updated:** 2026-12-21

## Architecture

Two new commands in the `bench` CLI. `mine` reads a `prs@1` file (slice 2) and a local clone and writes
candidate `task@1` lines plus an optional review sheet. `curate` joins the candidates, the edited sheet
and a `validate` report (slice 1) into the final task file. Neither touches the network.

```
prs.json ─┐
clone ────┴─► mine ─► candidates.jsonl ─► validate --report r.json ─┐
                    └► review.md (person edits) ────────────────────┴─► curate ─► org.jsonl
```

### Component / Hook Design

| Module (under `plugins/bench/scripts/bench/`) | Responsibility |
|---|---|
| `testfiles.py` | `patterns(clone, explicit)` (Definitions: `--test-pattern`, else the clone's `test.filePattern`, else the defaults); `is_test(path, patterns)` with the `gate-tests.py` rule; `is_doc(path, patterns)`. |
| `gitrepo.py` | `Git(clone)` with `run(args) -> str` raising `GitError("git <subcommand> failed (exit <code>): <line>")` (the same shape as slice 2's `git log failed` text). Every command runs as `git -C <clone> -c core.quotePath=false -c color.ui=never ...` with `GIT_LITERAL_PATHSPECS=1` in its environment, so `*`, `?`, `[` and `:` in paths are literal. `first_parent_subjects(branch) -> [(sha, subject)]` (`log --first-parent --format=%H%x00%s%x00 -z`); `parents(sha)` reads the `parent <sha>` lines of `cat-file -p <sha>` (so a shallow boundary commit still shows its parent, and the missing parent object then fails `changed` with a git error); `changed(P, S) -> [(status, path)]` (`diff --no-renames --no-ext-diff --no-textconv --name-status -z`); `patch(P, S, paths)` (`diff --no-renames --no-ext-diff --no-textconv --no-color --binary --src-prefix=a/ --dst-prefix=b/ P S -- <paths>`, with the paths in batches whose command line stays under 100,000 characters and the outputs joined in batch order, since every file's diff stands alone); `numstat(P, S, paths)` (same flags and batches, with `--numstat -z` in place of `--binary`, which would add patch text); `ls_tree(sha)` (`ls-tree -r --name-only -z`); `show(sha, path)` (`show <sha>:<path>`); `branch_exists(b)` (`rev-parse --verify --quiet refs/heads/<b>`). Check 7 and the branch default reuse slice 2's `followups.check_work_tree` and `followups.branch_of`; `testfiles.patterns` reads `test.filePattern` from the same config file. |
| `prompt.py` | `strip_prefix(title)`; `from_description(title, body)` (Story 3 steps 1 to 7 in order); `from_spec(text)`; `draft(title, body, spec_text)` with the empty fallbacks. |
| `mine.py` | `squash_commits(subjects) -> {N: sha}` (newest first-parent commit whose subject ends `(#N)`, with slice 2's `TRAILING_PR` pattern); `consider(pr, git, patterns, squash) -> Candidate or Skip(reason)` (Story 2 order); `build_task(...)` (Story 1 table); `resolve_env(args, env_map, repo)` (Environment paragraph and checks 4 to 6). Check 6 and the flags use `taskfmt`'s env rule (`_env_reason`), so an empty `--setup ''`, `--image ''` or a map env with empty strings is refused at check 6 with `error: env <reason>` (for flags) or the check 6 text (for the map). |
| `review.py` | `write_sheet(path, repo, tasks, sources)` (`sources`: id to pull request number and title, for the Source line; only the first prompt block of a section is used); `parse_sheet(path, candidate_ids) -> {id: (status, prompt)}` (Story 4 parsing; errors only for candidate ids). |
| `curate.py` | `load_report(path)`; `curate(tasks, sheet, report) -> (kept, lines)` with the Story 5 reasons in order. |
| `cli.py` (changed) | `mine` and `curate` subcommands; a mutually exclusive group makes `--setup` with `--image` a usage error, and `parser.error` handles `--image` without `--workdir` and the reverse (check 1); checks 2 to 8 run before any git read of commits; outputs are written only after every pull request was considered, through `prsfmt.write_text` (atomic). |

### Data Model

A candidate is a `task@1` object plus `"review": "pending"`. The review sheet is Markdown (Story 4).
`curate` reads `sdd-bench/validate-report@1` (slice 1): `{"schema", "tasks": [{"id", "verdict", ...}]}`.

Story 2 checks per pull request N, in order, with S from `squash_commits` and P the first parent:

| # | Check | Uses |
|---|---|---|
| 1 | N in the squash map | `first_parent_subjects` |
| 2 | S's subject starts `Revert "` | the subject |
| 3 | S has a parent | `parents(S)` |
| 4 to 6 | test / non-test / added-or-modified test files | `changed(P, S)` and `testfiles` |
| 7, 8 | usable hidden and reference patches | `patch(...)`, the `taskfmt` diff rule |

Spec branch of the prompt: the changed files with status `A` or `M` whose name (after the last `/`) is
`requirements.md`; exactly one gives `show(S, path)`.

### Data Flow

**mine.** Parse arguments (check 1). Load the prs file (2), the env map (3), resolve the test command
and env (4 to 6). Check the clone (7) and the branch (8: `--branch`, else the clone config's
`branching.mainBranch`, else `main`). Read the first-parent subjects once. For each pull request in
number order run the Story 2 checks; build the task for a candidate. Any `GitError` stops the run with
exit 2 before writing (9). Run `taskfmt.check_task` on every built task as a guard; with checks 4 to 8
and the Story 2 and 3 rules it cannot fail on user input, so a failure is a bug, reported as
`error: internal: <problem>`, exit 2. Write the candidates (and the sheet) and print the
summary.

**curate.** Read the candidates with `taskfmt.check_lines` semantics, ignoring the `review` field and
treating "no tasks" as zero candidates. Parse the sheet for the candidate ids, load the report, then for
each candidate pick the first failing reason or keep it with the sheet prompt; write atomically.

## Decisions

| # | Question | Options Considered | Decision | Rationale |
|---|----------|--------------------|----------|-----------|
| 1 | Where pull requests come from | New gh collector; the slice 2 `prs@1` file | `prs@1` file | No new network code; the same file feeds retro and mine |
| 2 | How to find a pull request's change | Merge commit; GitHub API; squash subject `(#N)` | Squash subject on the first-parent history | All our repositories squash-merge; works offline |
| 3 | Test lists | Test ids from runner output; test file paths | File paths | Runner-agnostic; `{tests}` takes paths for node, pytest and unittest-by-path |
| 4 | Prompt drafting | A model; a fixed transformation | Fixed transformation plus human review | Deterministic, testable, no cost; the review catches leaks |
| 5 | Review format | Edit the JSONL; a Markdown sheet | Markdown sheet with markers | A person can read and edit a prompt in two minutes |
| 6 | Version | Keep; bump | bench 0.3.0 | New commands |

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | Shallow clone: P or S missing | `error: git ... failed`, exit 2, outputs unchanged | Git failure leaves outputs unchanged |
| Concurrency/State | Output written while read | Atomic replace | Git failure leaves outputs unchanged |
| Concurrency/State | Mine must not change the clone | Only read-only git commands; status unchanged | Mine leaves the clone untouched |
| Boundary & Payloads | Binary, rename, mode-only and root changes | Skipped with the Story 2 reason | Ineligible pull requests are skipped with reasons |
| Boundary & Payloads | Body with code, paths, tables, ledger line | Removed by the Story 3 steps | Description prompt drops code and paths |
| Boundary & Payloads | Sheet with headings inside a prompt | Not section boundaries | Sheet prompt with headings round-trips |
| Boundary & Payloads | Bad env or test command combinations | Ordered checks, exit 2 | Environment errors come in order |

## Test Scenarios

### Unit Tests

- `testfiles.is_test`: `**/` prefix at the root, a basename pattern, a `__pycache__` path, config patterns trimmed, a `.test.md` file is a test file and not a doc file.
- `prompt.strip_prefix` for `feat: `, `fix(x): `, `feat!: `, `feat(x)!: `, no prefix; `from_description` for each step, including an unclosed fence and a path wrapped in parentheses; the empty fallbacks.
- `mine.squash_commits` picks the newest of two commits ending `(#5)`.
- `review.parse_sheet`: `Approved` with spaces, missing markers, missing status, duplicate section, malformed section for a non-candidate id ignored.
- `curate` reasons in order.

### BDD Scenarios

- **Scenario:** Mine writes a candidate task. Given a temp repository whose `main` has `feat: add x (#1)` changing `src/x.py` and adding `tests/test_x.py`, an existing `tests/test_y.py`, and a prs file with pull request 1 whose body has a standard ledger line, When `mine prs.json --clone repo --out c.jsonl --test-cmd 'python -m pytest {tests}'` runs, Then c.jsonl has one task with id `org/<name>#1`, `base_commit` the parent sha, `fail_to_pass` `["tests/test_x.py"]`, `pass_to_pass` `["tests/test_y.py"]`, tags `["org", "sdd-standard"]`, `size` small, `prompt_kind` feature, `review` pending, it passes `sdd-bench check`, `Mined 1 candidate tasks (0 skipped)` is printed and the exit code is 0.
- **Scenario:** Ineligible pull requests are skipped with reasons. Given pull requests and their squash commits: #1 none (`no squash commit`); #2 `Revert "feat: a (#9)" (#2)` (`revert`); #3 the repository's root commit (`root commit`); #4 changes `src/a.py` only (`no test change`); #5 changes `tests/test_a.py` and `README.md` (`tests only`); #6 deletes `tests/test_b.py` and changes `src/b.py` (`no test file left`); #7 adds a binary `tests/test_c.py` (NUL bytes) and changes `src/c.py` (`test patch has no text diff`); #8 changes `tests/test_d.py` text and only the mode of `src/d.sh` (`reference patch has no text diff`), When mine runs, Then exactly those eight `SKIPPED: #<N>: <reason>` lines are printed and no task is written.
- **Scenario:** Merge commit uses its first parent. Given the squash commit for #9 is a merge commit with two parents, When mine runs, Then the task's `base_commit` is the first parent.
- **Scenario:** Renames are split. Given a pull request that renames `tests/test_a.py` to `tests/test_b.py` and changes `src/a.py`, When mine runs, Then `fail_to_pass` is `["tests/test_b.py"]` and `tests/test_a.py` is not in `pass_to_pass`.
- **Scenario:** Description prompt drops code and paths. Given a body with a ledger line, a fenced block, inline code, `src/x.py`, a table, a `## Verification` section and a `_Requested by` line, When mine drafts, Then the prompt is the title without its prefix and the remaining prose only.
- **Scenario:** Spec branch needs exactly one added or modified requirements.md. Given a pull request that changes two `requirements.md` files, and another that deletes one, When mine drafts, Then both prompts come from the description.
- **Scenario:** Spec prompt is used when one requirements.md changed. Given a pull request adding `docs/specs/x/requirements.md` with a Status line, When mine drafts, Then the prompt is that file's text without the Status line.
- **Scenario:** Checks come in order. Given an invalid prs file together with no test command, When mine runs, Then the prs error is printed; given a valid prs file, an unreadable env map and no test command, Then the env map error is printed; given a test command without `{tests}` and `--clone` at a plain folder, Then the test command error is printed.
- **Scenario:** Usage errors exit 2. Given a missing `--clone`, a missing `--out`, `--p2p some`, `--image` without `--workdir`, and `--workdir` without `--image`, When mine runs, Then each exits 2 with a usage message and writes nothing.
- **Scenario:** Empty flag values are refused. Given `--setup ''` with `--test-cmd 'run {tests}'`, When mine runs, Then an `error: env ...` line is printed and the exit code is 2.
- **Scenario:** Environment errors come in order. Given no test command, then a test command without `{tests}`, then a map env with an unknown form, then `--setup` with `--image`, When mine runs, Then each gives its exact error and exit 2 and no output file.
- **Scenario:** Map-only and default environments. Given an env map entry with `env.setup` and `test_cmd` and no flags, When mine runs, Then the task uses both; given only `--test-cmd`, Then env is `{"setup": "true"}`.
- **Scenario:** Test patterns and branch selection. Given a clone config with `test.filePattern` `spec/**` and `branching.mainBranch` `trunk`, When mine runs, Then files under `spec/` are test files and the history of `trunk` is read; given `--test-pattern 'check_*.py' --branch main`, Then those win.
- **Scenario:** Task details. Given candidates whose reference patches change 49, 50, 299 and 300 lines (plus one binary file each), titles `fix: x` and `feat(y)!: z`, and bodies with a strict ledger line, a bad ledger line and none, When mine runs, Then sizes are small, medium, medium, large, `prompt_kind` is `issue` and `feature`, tags are `["org","sdd-strict"]`, `["org","ledger-unreadable"]`, `["org"]`, and `created_at` is the pull request's `merged_at`; with `--p2p none`, `pass_to_pass` is empty.
- **Scenario:** Zero candidates. Given a prs file whose pull requests are all skipped and `--out new/dir/c.jsonl`, When mine runs, Then the folders are created, the file is empty, `Mined 0 candidate tasks (<n> skipped)` is printed and the exit code is 0.
- **Scenario:** Flags override the env map. Given an env map entry with a setup and a test command, and `--image img --workdir /w --test-cmd 'run {tests}'`, When mine runs, Then the task's env is the image and workdir and its test command is `run {tests}`.
- **Scenario:** Git failure leaves outputs unchanged. Given existing output and sheet files, a shallow clone (`git clone --depth 1 file://...`) whose only commit is the squash commit of pull request 1, and a prs file naming it, When mine runs (`parents` reads the parent line, then `changed` fails on the missing parent object), Then a `git ... failed` error is printed, the exit code is 2 and both files are unchanged.
- **Scenario:** Clone and branch errors. Given `--clone` at a plain folder, then `--branch nope`, When mine runs, Then `error: --clone <path>: not a git work tree` and then `error: branch nope not found`, exit 2.
- **Scenario:** Mine leaves the clone untouched. Given a clone with a dirty work tree, When mine runs, Then `git status --porcelain` and `HEAD` are unchanged.
- **Scenario:** Review sheet lists the candidates. Given `--review r.md`, When mine runs, Then r.md has `# Review: <owner>/<name>` and one section per candidate with `Status: pending`, the source line and the prompt between markers.
- **Scenario:** Marker-like prompt lines round-trip. Given a spec prompt containing the lines `<!-- /prompt -->`, `  <!-- prompt -->` and `\\<!-- /prompt -->` written to the sheet, When the sheet is read back, Then each is escaped in the sheet (one extra backslash), the prompt read back equals the original, and a closing marker with trailing spaces (`<!-- /prompt -->  `) still ends the prompt.
- **Scenario:** Sheet prompt with headings round-trips. Given a spec prompt with `## Goals` headings written to the sheet, When curate parses the approved sheet, Then the prompt is unchanged and no extra section appears.
- **Scenario:** Curate keeps approved valid tasks. Given three candidates (approved and valid, approved and invalid, rejected), an edited prompt for the first, and a report, When curate runs, Then the output has only the first, with the edited prompt and no `review` field, `KEPT`/`DROPPED` lines with the reasons are printed, `Curated 1 of 3 candidates`, exit 0.
- **Scenario:** Curate drop reasons. Given candidates a (no sheet section), b (`Status: pending`), c (approved, not in the report), d (approved, verdict `error`), e (approved, valid, empty prompt between the markers), f (approved, valid), and a malformed sheet section for an id that is not a candidate, When curate runs, Then it prints `DROPPED: a: not in the review sheet`, `DROPPED: b: status pending`, `DROPPED: c: not in the report`, `DROPPED: d: verdict error`, `DROPPED: e: empty prompt`, `KEPT: f` and `Curated 1 of 6 candidates`, exit 0.
- **Scenario:** Curate refuses broken inputs. Given, one at a time: a candidates line missing `prompt`, a candidate section without markers, a candidate section without a `Status:` line, two sections for one candidate id, a report that is a JSON list, a report with the wrong schema, a report entry without `verdict`, and two report entries for one id, When curate runs, Then each gives `error: <file>: ...` (naming the id where there is one) and exit 2 and no output.
- **Scenario:** Curate with no candidates. Given an empty candidates file, When curate runs, Then it prints `Curated 0 of 0 candidates`, writes an empty file and exits 0.
- **Scenario:** The plugin documents mining. Given the repository, When checked, Then bench is 0.3.0 in the plugin and marketplace, and the README documents `mine`, `curate`, the review sheet and the org workflow.

### BDD Traceability

| BDD Scenario | Component(s) / Module(s) | Notes |
|---|---|---|
| Mine writes a candidate task; Renames are split; Flags override the env map; Map-only and default environments; Test patterns and branch selection; Task details; Zero candidates | mine.py, gitrepo.py, testfiles.py, cli.py | Story 1 |
| Ineligible pull requests are skipped with reasons; Merge commit uses its first parent | mine.py, gitrepo.py | Story 2 |
| Description prompt drops code and paths; Spec branch needs exactly one added or modified requirements.md; Spec prompt is used when one requirements.md changed | prompt.py, mine.py | Story 3 |
| Checks come in order; Usage errors exit 2; Empty flag values are refused; Environment errors come in order; Git failure leaves outputs unchanged; Clone and branch errors; Mine leaves the clone untouched | cli.py, mine.py, gitrepo.py | Story 1 errors |
| Review sheet lists the candidates; Sheet prompt with headings round-trips | review.py | Story 4 |
| Curate keeps approved valid tasks; Curate drop reasons; Curate refuses broken inputs; Curate with no candidates | curate.py, review.py, cli.py | Story 5 |
| The plugin documents mining | plugin.json, marketplace.json, README.md | Constraints |

## QA Scenarios

Run from the repository root with `plugins/bench/scripts/sdd-bench`.

### Mine this repository

A hand-written `prs@1` file (repo `zenithml/agent-framework`, any valid dates and counts, empty bodies)
listing pull requests 40 (changes `tests/test_script_hardening.py` with scripts), 32 (docs only) and
47 (no squash commit on `main`), with `mine <file> --clone . --branch main --test-cmd 'python3 -m
unittest {tests}' --review r.md --out c.jsonl` (after `git fetch origin main:main` if the local `main`
is behind), writes one candidate for #40 that passes `sdd-bench check`, prints `SKIPPED: #32: no test
change` and `SKIPPED: #47: no squash commit`, and leaves `git status` unchanged.

### Review and curate round trip

Approving the candidate in r.md and editing its prompt, then `curate` with a hand-written valid report,
writes a task with the edited prompt; rejecting it instead gives `DROPPED: ...: status rejected`.

### Broken inputs are refused

`mine` without a test command, and `curate` with a sheet section missing its markers, each print an
`error:` line and exit 2.

## Edge Cases & Error Handling

- A pull request number that appears in two squash subjects uses the newest commit.
- A path with spaces, non-ASCII characters or glob characters is read through `-z` and passed to git
  after `--` as a literal pathspec (`GIT_LITERAL_PATHSPECS=1`).
- A test file added and later deleted in the same squash commit does not appear (the diff is P to S).
- `pass_to_pass` can be long; slice 1's validate runs it in chunks.
