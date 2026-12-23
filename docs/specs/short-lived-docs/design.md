# Short-lived docs: keep working files out of git — Design

**Status:** Approved
**Last Updated:** 2026-12-18

Implements [requirements.md](requirements.md).

## Architecture

### Component / Hook Design

**1. Installer: managed ignore block (`scripts/install-skills.sh`).** Three new shell functions,
called once near the end of an install, after the config file has been seeded or kept:

- `short_lived_paths <target>`: prints the short-lived patterns, one per line, in this order:
  `<docs.root>/specs/*/tasks.md`, `.review/`, `.claude/sdd/upstream/`. `docs.root` is read from
  `<target>/.claude/sdd/config.json` with `python3 -c` (json module) when python3 and the file
  exist; any failure, a missing key or a non-string value gives `docs`. A trailing `/` on
  `docs.root` is stripped.
- `write_managed_block <file> <patterns...>`: rewrites `<file>` so it holds exactly one managed
  block with those patterns.
  - Markers: `# >>> sdd harness: short-lived files (managed by install-skills.sh) >>>` and
    `# <<< sdd harness: short-lived files <<<`.
  - It counts start and end marker lines (ignoring a trailing `\r`). Exactly one of each, start
    before end: well-formed. None of either: no block. Anything else: malformed. On malformed it
    prints `warning: <file> has a broken sdd harness block; left unchanged` to stderr and returns 0.
  - Line ending: CRLF when the file's first line ends in `\r`, else LF (a new file is LF).
  - Well-formed: the lines before the start marker and after the end marker are kept byte for
    byte, and the new block replaces the old one in place. No block: the file's bytes are kept,
    one line ending is appended when the file is non-empty and does not end in `\n`, and the block
    is appended. The result is written to a temp file in the same directory and moved over
    `<file>` only when it differs (`cmp -s`), so an unchanged run leaves the file and its mtime
    alone.
  - Implemented with `awk` (POSIX, works with BSD awk) plus `printf`; no `sed -i`.
- `remove_managed_block <file>`: when `<file>` exists and its block is well-formed, writes the file
  without the block's lines (every other byte kept); missing file or no block: no-op; malformed: the same warning, unchanged.
- `report_tracked <target> <patterns...>`: when `git -C <target> rev-parse --is-inside-work-tree`
  succeeds, runs `git -C <target> ls-files -z -- ':(glob)<pattern>' ...` for the patterns (a
  directory pattern `p/` becomes `p/**`, and a pattern with no slash except a trailing one, such as
  `.review/`, becomes `**/.review/**`, so the report matches at any depth exactly as `.gitignore`
  does). With N>0 files it prints
  `<N> short-lived file(s) are still tracked; untrack them with:` and then
  `git rm -r --cached -- '<p1>' '<p2>' ...`, single-quoting each path and writing `'` as `'\''`.
  `ls-files` paths are relative to `<target>` when run with `-C <target>`. It prints nothing for
  N=0 or outside a work tree.

**Mode wiring.** Flat install: `write_managed_block <target>/.gitignore`, then
`remove_managed_block` on the exclude file when the target is in a work tree (path from
`git -C <target> rev-parse --git-path info/exclude`, made absolute against `<target>` when
relative). `--local`: `write_managed_block` on that exclude file (creating its `info/` directory
if needed), `.gitignore` untouched. Both modes then call `report_tracked`.

**2. Pipeline text (`plugins/sdd/`).** Instruction edits, no code:

- `standards/doc-structure.md`: the layout comment and `tasks.md` rules say it is a local,
  untracked working checklist, ignored by the installer's managed block; INDEX lists
  `requirements.md` and `design.md` only; the What Belongs Where row says "(untracked)".
- `agents/planner.md`: step 7 says `tasks.md` is an untracked working file; step 9 INDEX entry
  links requirements.md and design.md only.
- `agents/executor.md` step 7: tick the box in `tasks.md` (the local working copy; tasks.md is not
  committed) and commit the code and test files only.
- `standards/ship-runbook.md` Design Gate: "Commit design.md once the gate passes; tasks.md is not
  committed (it stays a local, ignored working file)." Also the orchestrator paragraph's wording.
- `skills/prepare-docs/SKILL.md` step 1 reads the local `tasks.md` when present; the commit step
  names `INDEX.md`, `requirements.md`, `design.md` and ADRs: "tasks.md is not committed".
- `agents/publisher.md`, `skills/implement`, `skills/tasks`, `skills/ship/SKILL.md`: any sentence
  implying a tracked `tasks.md` is reworded (publisher still reads it locally for the PR body; on
  a fresh clone without it, it drafts Changes from the commits).
- `agents/archivist.md` and `skills/audit/SKILL.md`: spec completeness needs requirements.md and
  design.md; both contain `A domain without tasks.md is not a gap`, and say "Task / issue linkage"
  and "Status consistency" are skipped for such a domain.
- `templates/docs/tasks.md`: a one-line note that the file is local and untracked.

**3. Docs.** `docs/installation.md` gets a "Short-lived files stay out of git" section with both
markers, the three paths, the `--local` exclude variant and the `git rm -r --cached` command.
`docs/configuration.md` notes that `docs.root` feeds the ignore pattern.

**4. Release.** `plugins/sdd/.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`
go to 0.26.0 (minor: behaviour change).

### Data Model

No persistent state beyond the two text files (`.gitignore`, `info/exclude`) and their managed
block, defined above.

### Data Flow

`install-skills.sh <target>` → copy harness (unchanged) → read `docs.root` → build patterns →
write block (flat: `.gitignore`, remove from exclude; local: exclude) → list tracked short-lived
files → print the untrack command.

## Decisions

| # | Question | Options Considered | Decision | Rationale |
|---|----------|--------------------|----------|-----------|
| 1 | Where does `tasks.md` live? | Keep path and ignore it; move to `.review/` | Keep `docs/specs/<domain>/tasks.md`, ignored | Every role already reads that path; only commit steps change |
| 2 | Untrack existing files automatically? | Installer runs `git rm --cached`; print the command | Print the command | The installer never removes user files from the index; each consumer does it in a reviewed PR |
| 3 | Read `docs.root` how? | grep/sed on JSON; python3 json | python3, fallback `docs` | Correct JSON parsing; python3 is already needed for Codex MCP sync; fallback keeps bash-only installs working |
| 4 | Include `.codex/`? | Yes; no | No | Out of scope in requirements: committing Codex config is a separate, documented choice |
| 5 | Same block markers in both files? | Different markers per file; same | Same | One parser for both; the file a block is in says which mode wrote it |
| 6 | Glob pathspec for the report | `git ls-files` then filter in shell; `:(glob)` pathspec | `:(glob)` pathspec | Git matches `*` within one directory level, as .gitignore does, and handles odd paths with `-z` |

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | No network use: the installer reads and writes local files only; the nearest case is a target git does not recognise as a work tree | `.gitignore` is still written; the report and the exclude handling are skipped | Not a git repository |
| Concurrency/State | The installer is re-run | Written only when content differs: a re-run is a no-op | Re-running is stable |
| Concurrency/State | The installer cannot write the new content (unwritable directory) | Content goes to a temp file in the same directory, then `mv` replaces the file; when the temp file cannot be created the original file keeps its bytes and the install fails with the shell's error; after a successful run no temp file is left | Failed write keeps the old file |
| Concurrency/State | A run completes | No temp file stays next to the written file | No temp file is left behind |
| Concurrency/State | Block written by an older installer with a different `docs.root` | Replaced in place with the current patterns, still one block | docs.root change updates the block |
| Boundary & Payloads | `.gitignore` missing, empty, no trailing newline, CRLF | Created, or block appended with one added line ending of the file's kind | No trailing newline gets one line ending |
| Boundary & Payloads | `.gitignore` uses CRLF | Block lines, and any added line ending, are CRLF | CRLF file gets a CRLF block |
| Boundary & Payloads | Start marker without end marker, end without start, or two start markers, in `.gitignore` or `info/exclude` | File unchanged, warning on stderr, install exits 0 | Broken block is left alone |
| Boundary & Payloads | `info/exclude` missing or without a block on a flat install | Nothing is written there | Flat install leaves a plain exclude alone |
| Boundary & Payloads | A tracked short-lived file in a nested `.review/` | Reported, as `.gitignore` ignores it at any depth | Tracked checklists are reported with a runnable command |
| Boundary & Payloads | Tracked paths with spaces or quotes | Each path single-quoted, `'` escaped, command runs as printed | Tracked checklists are reported with a runnable command |
| Boundary & Payloads | `config.json` missing, invalid JSON, or `docs.root` not a string | Pattern uses `docs` | Bad config falls back to docs |

## Test Scenarios

### Unit Tests

Shell tests in `tests/install-paths.sh` (fresh temp targets, real `git init`) and a Python
`unittest` file `tests/test_short_lived_docs.py` for the text checks.

- New repo: `.gitignore` created with one block listing the three patterns.
- Existing lines kept in order, block appended once; a hand-written `.claude/sdd/upstream/` line kept.
- Second run: `cmp` of `.gitignore` before and after is equal.
- `docs.root` set to `documentation`: block now lists `documentation/specs/*/tasks.md`, still one block.
- Invalid config JSON: pattern is `docs/specs/*/tasks.md`.
- `git check-ignore` ignores `docs/specs/x/tasks.md`, not `requirements.md` or `design.md`.
- `--local` twice: no `.gitignore`; exclude file has one block; tasks.md ignored.
- `--local` then flat: block in `.gitignore`, gone from exclude, other exclude lines unchanged.
- flat then `--local`: `.gitignore` unchanged, exclude has one block.
- Tracked `docs/specs/a/tasks.md`, `docs/specs/b c/tasks.md`, `.review/findings.json`: exact two
  output lines; files still tracked; running the printed line untracks exactly those three.
- Same fixture installed with `--local`: the same two lines.
- Tracked `docs/specs/it's/tasks.md` and `sub/.review/x.json`: both named, the first written
  `'docs/specs/it'\''s/tasks.md'`; running the printed line untracks both.
- Nothing tracked: no "still tracked" line in output.
- No trailing newline: file starts `node_modules/\n` then block; CRLF file: original bytes are a
  prefix, block lines end `\r\n`; CRLF without final terminator gets one `\r\n`.
- Start marker only, end marker only, two start markers: each leaves the file unchanged, warning
  names `.gitignore`, exit 0.
- Malformed block in `info/exclude` then a flat install: exclude unchanged, warning names it, exit 0.
- Flat install with no `info/exclude` file, and with one holding only user lines: neither is
  created or changed.
- After any install, the target and the exclude directory hold no leftover temp file.
- Read-only target directory with a `.gitignore`: file bytes unchanged, exit non-zero (skipped when
  running as root, where `chmod` does not stop writes).
- Old block for `docs.root` `other` between user lines, LF and CRLF: surrounding bytes identical,
  block updated once, CRLF kept.
- Not a git repo: block written, no tracked output, exit 0.
- Subdirectory target `pkg/`: `pkg/.gitignore` has the block, command names `'docs/specs/a/tasks.md'`.
- Text test (a): no line in `plugins/sdd/**/*.md` mentioning `tasks.md` has `git add`; each line
  with `tasks.md` and `commit` has a whole-word `not`/`never`/`no`.
- Text test (b): executor.md, ship-runbook.md and prepare-docs SKILL.md each have a sentence with
  `tasks.md` and `not committed`.
- Text test (c): archivist.md and audit SKILL.md contain `A domain without tasks.md is not a gap`;
  doc-structure.md and planner.md say `untracked` about `tasks.md`; no INDEX example in
  doc-structure.md links `tasks.md`.
- Text test (d): installation.md contains both markers, the three paths, `info/exclude` and
  `git rm -r --cached`.

### BDD Scenarios

- **Scenario:** A new consumer never tracks a checklist. Given a fresh git repo, When the installer runs, Then `.gitignore` has one block and `tasks.md` under a spec is ignored while requirements.md and design.md are not.
- **Scenario:** Existing gitignore content is kept. Given user lines in `.gitignore`, When the installer runs, Then they are unchanged and in order and the block follows once.
- **Scenario:** Re-running is stable. Given an installed target, When the installer runs again, Then `.gitignore` is byte-identical.
- **Scenario:** docs.root change updates the block. Given `docs.root` changed to `documentation`, When the installer runs, Then the block lists `documentation/specs/*/tasks.md` once.
- **Scenario:** Bad config falls back to docs. Given an invalid config.json, When the installer runs, Then the block lists `docs/specs/*/tasks.md`.
- **Scenario:** Local trial. Given `--local` run twice, Then no `.gitignore`, one block in info/exclude, tasks.md ignored.
- **Scenario:** Switching between local and committed installs. Given `--local` then flat, Then the block moves to `.gitignore`; given flat then `--local`, Then `.gitignore` is unchanged and exclude has one block.
- **Scenario:** Tracked checklists are reported with a runnable command. Given tracked short-lived files (including a path with a space, one with a `'`, and a nested `.review/` file), When the installer runs with or without `--local`, Then it prints the count line and the quoted `git rm -r --cached` line, leaves them tracked, and the printed line untracks exactly them.
- **Scenario:** Nothing tracked, nothing said. Given no tracked short-lived file, Then no tracked line is printed.
- **Scenario:** No trailing newline gets one line ending. Given `node_modules/` without newline, Then the file starts `node_modules/\n` then the block.
- **Scenario:** CRLF file gets a CRLF block. Given a CRLF `.gitignore` (with or without a final terminator), Then original bytes are kept, one `\r\n` added if missing, block lines end `\r\n`.
- **Scenario:** Broken block is left alone. Given a start marker without an end, an end without a start, or two starts, in `.gitignore` or (on a flat install) in `info/exclude`, Then that file is unchanged, a warning names it, exit 0.
- **Scenario:** Flat install leaves a plain exclude alone. Given no `info/exclude`, or one without a block, When a flat install runs, Then it is not created or changed.
- **Scenario:** Failed write keeps the old file. Given a target directory made read-only (`chmod a-w`) with an existing `.gitignore`, When the installer writes the block, Then `.gitignore` keeps its original bytes and the installer exits non-zero.
- **Scenario:** Replacing a block keeps the lines around it. Given user lines before and after an old block written for another `docs.root`, in an LF file and in a CRLF file, When the installer runs, Then the bytes before and after the block are identical and in order, the block lists the current pattern once, and the CRLF file's block lines end in `\r\n`.
- **Scenario:** No temp file is left behind. Given any install, Then no temp file remains next to `.gitignore` or `info/exclude`.
- **Scenario:** Not a git repository. Given a plain directory, Then the block is written, no tracked output, exit 0.
- **Scenario:** Subdirectory target. Given target `pkg/` tracking `pkg/docs/specs/a/tasks.md`, Then `pkg/.gitignore` has the block and the command names `'docs/specs/a/tasks.md'`.
- **Scenario:** The pipeline does not commit tasks.md. Given the plugin markdown, When the text test runs, Then parts (a) and (b) pass.
- **Scenario:** Audit without a checklist. Given archivist and audit text, When the text test runs, Then part (c) passes.
- **Scenario:** Installation guide documents it. Given docs/installation.md, When the text test runs, Then part (d) passes.

### BDD Traceability

| BDD Scenario | Component(s) / Module(s) | Notes |
|---|---|---|
| A new consumer never tracks a checklist | install-skills.sh write_managed_block | Story 1, G1 |
| Existing gitignore content is kept | write_managed_block | Story 2, G1 |
| Re-running is stable | write_managed_block | Story 3, G2 |
| docs.root change updates the block | short_lived_paths | Story 3, G2 |
| Bad config falls back to docs | short_lived_paths | FM matrix |
| Local trial | --local wiring | Story 4, G3 |
| Switching between local and committed installs | remove_managed_block | Story 5, G3 |
| Tracked checklists are reported with a runnable command | report_tracked | Story 6, G4 |
| Nothing tracked, nothing said | report_tracked | Story 7, G4 |
| No trailing newline gets one line ending | write_managed_block | Story 8, G1 |
| CRLF file gets a CRLF block | write_managed_block | Story 8, G1 |
| Broken block is left alone | write/remove_managed_block | Story 9, G2, G3 |
| Flat install leaves a plain exclude alone | remove_managed_block | G3 |
| No temp file is left behind | write/remove_managed_block | FM matrix |
| Failed write keeps the old file | write_managed_block | FM matrix |
| Replacing a block keeps the lines around it | write_managed_block | Story 3, G1, G2 |
| Not a git repository | wiring, report_tracked | Story 10, G5 |
| Subdirectory target | report_tracked | Story 10, G1/G4 |
| The pipeline does not commit tasks.md | plugin markdown | Story 11, G6 |
| Audit without a checklist | archivist.md, audit SKILL.md, doc-structure.md, planner.md | Story 12, G7 |
| Installation guide documents it | docs/installation.md | G8 |

## QA Scenarios

### Fresh install ignores and reports a committed checklist

In a scratch `git init` repo with a committed `docs/specs/demo/tasks.md`, run
`scripts/install-skills.sh <repo>`: `.gitignore` shows the managed block with the three paths;
output shows `1 short-lived file(s) are still tracked; untrack them with:` and
`git rm -r --cached -- 'docs/specs/demo/tasks.md'`; running that line leaves the file on disk and
`git status` shows it deleted from the index; `git check-ignore docs/specs/demo/tasks.md` prints it.

### Second install changes nothing

Run the installer a second time: `git diff --no-index` of a saved copy of `.gitignore` shows nothing.

### Local install writes the block to info/exclude

In a second scratch repo, run with `--local`: no `.gitignore`; `cat .git/info/exclude` shows the block.

## Edge Cases & Error Handling

- `info/exclude` in a linked worktree: `--git-path` returns the common dir's file, shared by
  worktrees, as the `--local` block already does.
- The exclude path is relative when run with `-C`: resolved against `<target>`.
- `docs.root` with a trailing slash: stripped, so the pattern has no `//`.
- An unreadable or unwritable `.gitignore`: the write fails with the shell's error and the install
  exits non-zero, as other write failures in the installer do.
