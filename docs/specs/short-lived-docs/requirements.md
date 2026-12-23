# Short-lived docs: keep working files out of git — Requirements

**Status:** Approved
**Last Updated:** 2026-12-18

Scope: `scripts/install-skills.sh` (flat copy, also with `--local`), the `sdd` plugin's skills,
agents, standards and templates that write or commit `tasks.md`, `plugins/sdd` 0.26.0.

## Problem Statement

A `/sdd:ship` run writes two kinds of files. Some are durable: `requirements.md` (the behaviour
a domain must keep), `design.md` (architecture and the domain's decisions table), ADRs and the
repository's standards. Others only matter while the change is being built: the `tasks.md`
checklist, and the run scratch under `.review/` (findings, ledger, evidence, proof).

`.review/` already keeps itself out of git (the scripts write a `.review/.gitignore` holding `*`),
but `tasks.md` does not: the runbook says to commit it with the design, the executor commits its
ticked boxes, `/sdd:prepare-docs` commits it as a docs checkpoint and the INDEX template links it.
Consumer repositories now carry dozens of finished checklists (56 in agent-anywhere, 58 in zenith)
that nobody reads again: the pull request already lists what was done. The maintainer does not
want these short-lived files tracked.

The flat installer never writes `.gitignore`, so each consumer hand-adds its own entries (for
example `.claude/sdd/upstream/`), and a new consumer gets none of them.

**Terms.** A **short-lived path** is one of: `<docs.root>/specs/*/tasks.md`, `.review/` and
`.claude/sdd/upstream/`, where `<docs.root>` is `docs.root` in the target's
`.claude/sdd/config.json` (default `docs`). The **managed block** is the lines between
`# >>> sdd harness: short-lived files (managed by install-skills.sh) >>>` and
`# <<< sdd harness: short-lived files <<<`.

## Goals

- **G1 Installer ignores short-lived paths.** A flat install (without `--local`) writes the
  managed block, listing every short-lived path, to the target's `.gitignore`, creating the file
  when it is missing. Outside the block the file keeps every byte, except that one line ending is
  added before the block when the file did not end with one. The block's lines, and that added
  line ending, are CRLF when the file's first line ends in CRLF, and LF otherwise. The target may
  be a subdirectory of a work tree: the file is `<target>/.gitignore`, whose patterns git reads
  relative to `<target>`.
- **G2 Idempotent and kept current.** Re-running the installer in the same mode leaves exactly one
  managed block, whose content matches the current short-lived paths (for example after
  `docs.root` changed); re-running with nothing changed leaves the file unchanged. A file holding a
  start marker without an end marker (or the reverse, or two start markers) is left unchanged, and
  the installer prints a warning naming the file and carries on with the rest of the install.
- **G3 `--local` stays uncommitted.** With `--local`, the managed block goes to the repository's
  `info/exclude` (the file `git rev-parse --git-path info/exclude` names, which is the same one the
  `--local` block already uses, shared by linked worktrees), with G1 and G2's rules; `.gitignore` is
  not created or changed, even when it already holds a managed block from an earlier flat install
  (then each file holds one block). A later flat install removes a well-formed managed block from
  `info/exclude` (leaving the `--local` block and every other line), so the rule lives in
  `.gitignore` only; when `info/exclude` is missing or holds no block it does nothing there, and when
  its block is malformed (as in G2) it leaves the file unchanged and prints the same warning.
- **G4 Tracked files are reported, not removed.** After writing the block, when the target is inside
  a git work tree and any file under it matching a short-lived path is tracked, the installer
  prints the line `<N> short-lived file(s) are still tracked; untrack them with:` and then one
  command, `git rm -r --cached -- <path> ...`, run from `<target>`, naming every such file relative
  to `<target>` in `git ls-files` order, each single-quoted (a `'` inside a path written as
  `'\''`), so the line can be pasted into a POSIX shell as is. It
  prints nothing about tracked files when there are none. It never runs `git rm` and never deletes
  or changes a working-tree file. This holds with and without `--local`.
- **G5 Non-git targets.** A flat install into a directory that is not a git work tree still writes
  `.gitignore` (G1) and skips the tracked-file report; `--local` keeps its existing refusal of a
  target that is not a git work-tree root.
- **G6 No skill or agent commits `tasks.md`.** The ship runbook, planner, executor, publisher,
  `prepare-docs`, `implement` and `tasks` instructions describe `tasks.md` as a local working file.
  Checked by a test in `tests/` with two parts. (a) Across `plugins/sdd/**/*.md`, no line that
  mentions `tasks.md` contains `git add`, and every line that mentions both `tasks.md` and `commit`
  also contains the word `not`, `never` or `no` (matched as whole words). (b) The three places that
  commit it today say it is not committed, each in a sentence containing `tasks.md` and `not
  committed`: executor.md's "Mark task complete and commit" step, ship-runbook.md's Design Gate,
  and the prepare-docs skill's commit step. Commands that add a directory or `-A` are not counted:
  with the block in place, git skips the ignored file.
- **G7 Docs no longer depend on a tracked `tasks.md`.** `doc-structure.md` defines `tasks.md` as a
  local, untracked checklist; the INDEX entries the planner writes link `requirements.md` and
  `design.md` only. The audit skill and archivist do not report a missing `tasks.md` as a gap, and
  for a domain without one they skip the "Task / issue linkage" and "Status consistency" checks
  (the two that read `tasks.md`). When `tasks.md` exists locally, those checks run on it as today.
  These are agent instructions, so a test in `tests/` checks their text: archivist.md and the audit
  skill each contain the sentence `A domain without tasks.md is not a gap`, doc-structure.md and
  planner.md each contain `untracked` in their `tasks.md` description, and the INDEX example in
  doc-structure.md, if any, has no `tasks.md` link.
- **G8 Documented.** `docs/installation.md` shows both marker lines, the three short-lived paths,
  that `--local` writes the block to `info/exclude` instead, and the `git rm -r --cached` command for
  untracking checklists committed before.

## Out of Scope

- `.codex/`: whether Codex's generated files are committed is a separate choice the installation
  guide already describes; the managed block does not list it.
- Running the installer on, or untracking files in, any consumer repository. Each layer
  (zenith-agent-platform, agent-anywhere, zenith) follows in its own pull request.
- Marketplace and vendored plugin installs: they do not run `install-skills.sh` and get the rule
  through the updated skills and `doc-structure.md` only.
- Moving `tasks.md` to another path, or dropping it from the pipeline.
- Removing `tasks.md` files already tracked in this repository (agent-framework's own specs).
- Resuming a change from a fresh clone without its `tasks.md`: the existing `/sdd:tasks` skill
  regenerates the checklist from `design.md`; the pipeline does not recreate it on its own.

## User Stories & Acceptance Criteria

### Story 1: A new consumer never tracks a checklist

**Given** a git repository with no `.gitignore` and no `.claude/sdd/config.json`
**When** the maintainer runs `install-skills.sh <target>`
**Then** `<target>/.gitignore` exists and holds one managed block listing
`docs/specs/*/tasks.md`, `.review/` and `.claude/sdd/upstream/`
**And** `git check-ignore docs/specs/x/tasks.md` in the target reports it ignored
**And** `git check-ignore docs/specs/x/requirements.md` and `docs/specs/x/design.md` report them
not ignored.

### Story 2: Existing `.gitignore` content is kept

**Given** a target whose `.gitignore` already has the user's own lines, including a hand-written
`.claude/sdd/upstream/` line
**When** the installer runs
**Then** every original line is still there, in the same order, and the managed block is appended
once after them.

### Story 3: Re-running is stable

**Given** a target installed once
**When** the installer runs again with no change
**Then** `.gitignore` is byte-for-byte unchanged
**And** when `docs.root` in `.claude/sdd/config.json` is changed to `documentation` and the
installer runs again, the block lists `documentation/specs/*/tasks.md` instead, still once.

### Story 4: Local trial

**Given** a git repository with no `.gitignore`
**When** the maintainer runs `install-skills.sh --local <target>` twice
**Then** `<target>/.gitignore` does not exist
**And** the file named by `git rev-parse --git-path info/exclude` holds exactly one managed block
**And** `git check-ignore -q docs/specs/x/tasks.md` exits 0 in the target.

### Story 5: Switching between local and committed installs

**Given** a target installed with `--local`
**When** the maintainer runs `install-skills.sh <target>` without `--local`
**Then** `.gitignore` holds the managed block
**And** `info/exclude` no longer holds it, and its other lines are unchanged
**And given** a flat install followed by an `--local` install
**Then** `.gitignore` is unchanged by the second run and `info/exclude` holds one managed block.

### Story 6: Checklists already committed

**Given** a target that tracks `docs/specs/a/tasks.md`, `docs/specs/b c/tasks.md` and
`.review/findings.json`
**When** the installer runs (flat or `--local`)
**Then** all three are still tracked and on disk
**And** the output has the line `3 short-lived file(s) are still tracked; untrack them with:`
followed by the line
`git rm -r --cached -- '.review/findings.json' 'docs/specs/a/tasks.md' 'docs/specs/b c/tasks.md'`
**And** when that printed line is then run in the target, it untracks exactly those 3 files and
leaves them on disk.

### Story 7: Nothing tracked, nothing said

**Given** a target that tracks no short-lived file
**When** the installer runs
**Then** its output has no line about tracked short-lived files.

### Story 8: Line endings and missing newline

**Given** a `.gitignore` whose bytes are `node_modules/` with no trailing newline
**When** the installer runs
**Then** the file starts with `node_modules/\n` followed by the LF managed block
**And given** a `.gitignore` whose lines end in `\r\n`
**When** the installer runs
**Then** the original bytes are a prefix of the new file and every block line ends in `\r\n`
**And given** a CRLF `.gitignore` whose last line has no line ending
**Then** one `\r\n` is added after that line, before the block.

### Story 9: Broken block

**Given** a `.gitignore` that holds the start marker but no end marker
**When** the installer runs
**Then** `.gitignore` is unchanged, the output has a warning naming `.gitignore`, and the install
otherwise completes with exit 0.

### Story 10: Not a git repository, or a subdirectory

**Given** a plain directory that is not a git work tree
**When** the maintainer runs `install-skills.sh <target>`
**Then** `<target>/.gitignore` holds the managed block, there is no tracked-file output, and the
install exits 0
**And given** a target `pkg/` inside a work tree that tracks `pkg/docs/specs/a/tasks.md`
**Then** `pkg/.gitignore` holds the block and the printed command names `'docs/specs/a/tasks.md'`.

### Story 11: The pipeline does not commit `tasks.md`

**Given** the sdd plugin's markdown (`plugins/sdd/**/*.md`)
**When** the G6 test runs
**Then** it finds no line that mentions `tasks.md` with `git add`, and no line that mentions
`tasks.md` and `commit` without `not`, `never` or `no `
**And** `doc-structure.md` and planner.md say `tasks.md` is an untracked working file that INDEX does
not link.

### Story 12: Audit without a checklist

**Given** the archivist and audit skill instructions
**When** the G7 text test runs
**Then** each says `A domain without tasks.md is not a gap` and that "Task / issue linkage" and
"Status consistency" are skipped for such a domain, and the test passes.

## Constraints

- The installer stays portable: bash 3.2 and BSD tools on macOS, no GNU-only flags.
- Never write outside the target repository, except the repository's `info/exclude` under `--local`
  (as `--local` does already).
- Never untrack or delete user files; only print the command.
- `./scripts/check-all.sh` and `./tests/install-paths.sh` pass; plugin version bumped per the release
  standard (minor: behaviour change).
- No UI, so no accessibility constraint applies.

## References

- [`docs/standards/release/design.md`](../../standards/release/design.md) — version bump (applied)
- [`plugins/sdd/standards/doc-structure.md`](../../../plugins/sdd/standards/doc-structure.md)
- [`docs/installation.md`](../../installation.md) — flat copy, `--local`, upgrade manifest
- Maintainer request, 2026-12-18: keep short-lived docs such as `tasks.md` out of consumer repositories
