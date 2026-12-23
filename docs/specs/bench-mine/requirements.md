# bench-mine — Requirements

**Status:** Approved
**Last Updated:** 2026-12-21

## Problem Statement

The benchmark needs an organisation dataset: tasks taken from the team's own merged pull requests,
so the A/B runner can show what works for this team, next to the public datasets. Writing such tasks
by hand is slow. Each merged pull request that changed tests already holds most of a task: the commit
before it is the base, its test changes are the hidden tests, the rest is the reference solution, and
its description says what was wanted. What it lacks is a prompt that does not leak the solution, and a
check that the tests really fail before and pass after.

This is slice 3 of the benchmark design. It adds `sdd-bench mine`, which turns merged pull requests
into candidate `sdd-bench/task@1` tasks with drafted prompts and a review sheet, and `sdd-bench
curate`, which keeps the candidates a person approved and `sdd-bench validate` found valid. It reads
the `sdd-bench/prs@1` file from `retro collect` (slice 2) and a local clone, so it needs no new
network code.

## Goals

- G1: `sdd-bench mine` writes one candidate task per eligible merged pull request, with the base
  commit, hidden tests, reference patch, test lists, environment and a drafted prompt, and lists every
  pull request it skipped with the reason.
- G2: A prompt drafted from a pull request description leaves out code, file paths, tables and the
  run ledger (Story 3 lists the exact rules), so it says what was wanted without showing how; a prompt
  taken from a spec is the spec's own text, which the person reviews.
- G3: A person reviews and edits the prompts in one Markdown sheet, and `sdd-bench curate` builds the
  final task file from the approved, valid candidates.

## Out of Scope

- Running agents and scoring (slice 4); the curated organisation task file itself (slice 5).
- Repositories that do not squash-merge with a `(#N)` subject suffix (their pull requests are skipped
  with a reason).
- Reading linked issues from the code host; prompts come from the pull request and its spec only.
- Generating prompts with a model: drafting is a fixed text transformation; the human review is the
  quality step.
- Test-id level lists: fail-to-pass and pass-to-pass entries are test file paths.

## Definitions

- **Test file**: a path, relative to the repository root, that is not under a `__pycache__/` folder
  and matches one of the test patterns, with the matching rule of `gate-tests.py`: a pattern matches
  when `fnmatchcase` matches the path, or the pattern starts `**/` and the rest matches the path, or the
  pattern has no `/` and matches the file name. The patterns are `--test-pattern` (repeatable) when
  given, else `test.filePattern` from the clone's `.claude/sdd/config.json` (comma-separated, each
  entry trimmed, empty entries dropped), else `**/*.test.*`, `**/*.spec.*`, `**/*_test.*`,
  `**/test_*.py`.
- **Doc file**: a path ending in `.md` that is not a test file.
- **Changed files** of a pull request: `git diff --no-renames --name-status -z P S` (real, unquoted
  paths), so a rename is a
  deletion of the old path and an addition of the new one; each path is classified on its own.
- **Patch** for a set of paths: `git diff --no-renames --binary P S -- <paths>`. A patch is **usable**
  when it has a line starting `--- `, a line starting `+++ ` and a line starting `@@` (the `task@1`
  rule).
- **Squash commit** of pull request N: the newest commit on the first-parent history of the branch
  (`--branch`, else `branching.mainBranch` from the clone's config, else `main`) whose subject ends
  with `(#N)`.

## User Stories & Acceptance Criteria

### Story 1: Mine candidate tasks

**Given** a valid `prs@1` file (slice 2, Story 1), a local clone `--clone <path>` of its repository, and
a test command `--test-cmd <cmd>` containing `{tests}` (or an `--env-map` entry for the repository with
a `test_cmd`, slice 1)
**When** the user runs `sdd-bench mine <prs-file> --clone <path> --out <candidates.jsonl>
[--review <sheet.md>] [--test-cmd <cmd>] [--env-map <file>] [--setup <cmd> | --image <img> --workdir
<dir>] [--branch <b>] [--test-pattern <glob>]... [--p2p others|none]`
**Then** for each pull request in the file, in number order, it finds the squash commit S and its first
parent P and, when the pull request is eligible (Story 2), writes one `task@1` line with:

| Field | Value |
|---|---|
| `id` | `org/<name>#<N>` (`<name>` from the file's `repo`) |
| `source` | `{"adapter": "org", "dataset": "<owner>/<name>"}` |
| `repo` | `https://github.com/<owner>/<name>.git` |
| `base_commit` | P (full sha) |
| `prompt` | drafted as in Story 3 |
| `prompt_kind` | `feature` when the title matches `^feat(\([^)]*\))?!?: ` (case-sensitive), else `issue` |
| `env` | see "Environment" below |
| `test_cmd` | see "Environment" below |
| `hidden_tests` | the patch for the changed test files |
| `reference_patch` | the patch for every other changed file |
| `fail_to_pass` | the changed test files that exist in S (added or modified), sorted |
| `pass_to_pass` | with `--p2p others` (default): the test files in P's tree (`git ls-tree -r --name-only P`) that are not changed files, sorted; with `none`: empty |
| `tags` | `["org"]`, plus the pull request's group (slice 2, Story 3: the last ledger line) when the group is not `none` (so `ledger-unreadable` is a tag too) |
| `size` | from `git diff --no-renames --numstat P S -- <reference paths>`: the sum of added plus removed over lines whose counts are numbers (binary files count 0); `small` when the sum is below 50, `medium` below 300, else `large` |
| `created_at` | the pull request's `merged_at` |
| `review` | `pending` (an extra field that `check` ignores) |

It writes the file (parent folders created, an existing file replaced; with zero candidates the file
is empty), prints `SKIPPED: #<N>: <reason>` for each skipped pull request, then `Mined <k> candidate
tasks (<s> skipped)`, and exits 0. Every written line passes `sdd-bench check`.

**Environment.** `--setup` and `--image` together are a usage error; `--image` needs `--workdir` and
`--workdir` needs `--image`. The env map entry is looked up by the file's `repo` (slice 1 rule: the
`owner/name` key). `env` is `{"setup": <cmd>}` from `--setup`, else `{"image": ..., "workdir": ...}`
from `--image` and `--workdir`, else the map entry's `env`, else `{"setup": "true"}`. `test_cmd` is
`--test-cmd`, else the map entry's `test_cmd`.

**Given** the checks below, in this order, before any output is written
**When** mine runs
**Then** it prints the message and exits 2, writing nothing:
1. argparse usage errors (missing `--clone` or `--out`, a bad `--p2p` value, `--setup` with `--image`,
   `--image` without `--workdir` or the reverse): the usage message;
2. the prs file is not valid: the slice 2 Story 1 text, `error: <file>: ...`;
3. the env map cannot be read or is not valid: `error: <file>: ...` (slice 1 texts);
4. no test command: `error: no test command: give --test-cmd or an --env-map entry with test_cmd`;
5. the test command that will be used (after the precedence above) lacks `{tests}`:
   `error: test command must contain {tests}`;
6. the env that will be used comes from the map and is not one of the two `task@1` forms: `error: env map entry for
   <owner/name>: env must be {"setup"} or {"image", "workdir"}`;
7. `--clone` is not a git work tree: `error: --clone <path>: not a git work tree`;
8. the branch does not exist in the clone: `error: branch <b> not found`;
9. a git command fails while mining (for example a commit missing from a shallow clone):
   `error: git <subcommand> failed (exit <code>): <first non-blank line of its error output>`.
In every case the output file and the review sheet are left as they were.

### Story 2: Which pull requests become candidates

**Given** a pull request in the file
**When** mine looks at it
**Then** it is skipped, with the first reason that applies in this order:
1. `no squash commit`: no commit on the branch's first-parent history has a subject ending `(#N)`;
2. `revert`: the squash commit's subject starts `Revert "`;
3. `root commit`: S has no parent (checked before any diff); a squash commit with more than one
   parent uses its first parent as P;
4. `no test change`: no changed file is a test file;
5. `tests only`: every changed file is a test file or a doc file;
6. `no test file left`: every changed test file was deleted (nothing for `fail_to_pass`);
7. `test patch has no text diff`: the hidden-tests patch is not usable (for example only binary files);
8. `reference patch has no text diff`: the reference patch is not usable (for example a pure mode
   change or only binary files).

Otherwise it becomes a candidate.

### Story 3: Draft the prompt

**Given** a candidate
**When** mine drafts its prompt
**Then**:
- **spec branch**: when exactly one changed file (status added or modified) has the file name
  `requirements.md`, the prompt is that file's text at S with every line removed that starts
  `**Status:**` or `**Last Updated:**`;
- **description branch**: otherwise the prompt is the title without its prefix, a blank line, and the
  body after these steps, in this order:
  1. remove HTML comments (`<!--` to the next `-->`, across lines; this removes the run ledger line);
  2. remove fenced code blocks (from a line starting with three backticks or `~~~` to the next line
     starting with the same fence, or to the end of the body when it is not closed);
  3. remove everything from the first line that is exactly `## Verification` to the end;
  4. remove lines starting `_Requested by`, lines starting `🤖 Generated with`, lines whose stripped
     text is a single `http://` or `https://` URL, and table lines (stripped text starting and ending
     with `|`);
  5. remove inline code spans (backtick to the next backtick on the same line);
  6. remove each whitespace-separated token that, after stripping the punctuation `()[]{}<>,.;:!?"'`
     from both ends, contains a `/` and a `.` (a file path or URL);
  7. collapse runs of blank lines into one;
- the title's prefix is a match of `^[a-z]+(\([^)]*\))?!?: ` (so `feat(x)!: ` too);
- in both branches leading and trailing whitespace is removed; when the result is empty, the prompt is
  the title without its prefix, and when that is empty too, the full title.

### Story 4: The review sheet

**Given** `--review <sheet.md>`
**When** mine writes candidates
**Then** it also writes a Markdown sheet (parent folders created, replaced if present) with a heading
`# Review: <owner>/<name>`, a line that says how to use it, and for each candidate in file order:

```
## <id>
Status: pending
Source: #<N> <title>
<!-- prompt -->
<prompt text>
<!-- /prompt -->
```

The person sets the status to `approved` or `rejected` and can edit the prompt text between the two
markers; curate uses the edited text.

The sheet is parsed line by line: outside the prompt markers, a line starting `## ` starts a section
whose id is the rest of the line, trimmed; inside the markers (from a line that is
`<!-- prompt -->` to a line that is `<!-- /prompt -->`, each compared with surrounding spaces, tabs
and carriage returns removed) no line is a heading or a marker of another kind. So that a prompt can hold a line that looks
like a marker (a spec prompt that quotes this format), mine escapes it: a prompt line that, with
surrounding spaces, tabs and carriage returns removed, is one or more backslashes or none followed by `<!-- prompt -->`
or `<!-- /prompt -->` gets one more backslash in front of its first non-blank character in the sheet,
and curate removes one backslash from such a line when it reads the prompt, so the prompt round-trips
unchanged. The status is the text after the first `Status:` line's colon, trimmed and lower-cased,
so `Approved` is approved. Text before the first section (the `# Review:` heading and the usage line)
is ignored.

### Story 5: Curate the final task file

**Given** a candidates file, a review sheet, and a validate report (`sdd-bench validate --report`,
slice 1)
**When** the user runs `sdd-bench curate <candidates.jsonl> --review <sheet.md> --report <report.json>
--out <tasks.jsonl>`
**Then** it writes, in candidates file order, each candidate whose sheet status is `approved` and whose
report verdict is `valid`, with the prompt from the sheet (whitespace trimmed) and without the `review`
field; prints `KEPT: <id>` or `DROPPED: <id>: <reason>` for every candidate, where the reason is the
first that applies of `not in the review sheet`, `status <status>` (anything but `approved`), `not in
the report`, `verdict <verdict>`, `empty prompt`; then `Curated <k> of <n> candidates`; and exits 0.
Every written line passes `sdd-bench check`.

Sheet sections for ids that are not candidates are ignored, including their format (the errors below
apply only to sections whose id is a candidate). A candidates file with no tasks gives
`Curated 0 of 0 candidates`, an empty output file and exit 0.

**Given** a candidates file with a line that fails the `task@1` rules (the `review` field is ignored), a
sheet section without both prompt markers, without a `Status:` line, or a second section for the same
id, a report that is not a JSON object with `schema` `sdd-bench/validate-report@1` and a `tasks` list,
or a report entry without a string `id` and `verdict`, or two entries for one id
**When** curate runs
**Then** it prints `error: <file>: <reason>` (for the sheet and the report, naming the id), writes
nothing, and exits 2.

## Constraints

- Python 3 standard library only, Linux and macOS; part of the `bench` plugin, bumping it to 0.3.0.
- No network: mine reads the `prs@1` file and the clone; git runs with the clone as its only target.
- Reuses the slice 1 env map and `task@1` checks and the slice 2 `prs@1` loader and ledger grouping.
- Exit codes: 0 done, 2 usage, unreadable input or a failing git command.
- Docs: the plugin README documents `mine`, `curate`, the review sheet and the org workflow (collect,
  mine, review, validate, curate).

## References

- Benchmark design (approved): https://claude.ai/artifact/XhEjLFXAKJ5u4h1U7FJNLu
- Slice 1 spec: `docs/specs/bench/requirements.md`; slice 2 spec: `docs/specs/bench-retro/requirements.md`
