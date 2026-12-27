# Proof and Checks — Requirements

**Status:** Review
**Last Updated:** 2026-12-02

> **Removed in 0.35.0:** the boundary gate (Story 4) and the `boundary` layer of `/sdd:codify`. See [fewer-checks](../fewer-checks/requirements.md).

## Problem Statement

The harness already makes agents prove some things: a red-green-revert proof per explored bug, a
reproduction for every high review finding, before/after numbers from `evidence.py`. Three habits
that let a team trust unsupervised agent work are still missing.

First, the proof does not reach a reviewer. The tester and the qa-engineer take screenshots and
save command output into a temporary folder that nobody sees, so a person who wants to judge a
change still has to read the diff. There is no fixed place or format for proof, so a host (such
as a web UI) cannot show it, and nothing checks that each QA scenario left any proof at all.

Second, corrections do not stick. When a person corrects an agent ("don't import the store from
the UI", "no GNU-only flags, this runs on macOS"), the correction lands as a sentence in
AGENTS.md or memory, the weakest layer: nothing fails when it is broken. The same correction is
made again in a later session, and nobody notices because the repeats are spread across
transcripts. The harness has no step that turns a correction into a failing check, no generic
way to state an architecture boundary as a check, and no way to find repeated corrections.

Third, every QA run re-learns how to drive the product. Agents write a fresh browser or shell
script each time, and there is no map from a user-visible feature to how to reach it.

These practices come from Lauren Tan's account of running thousands of agent PRs a month: review
the proof, not the diff; turn every correction into a check at the highest layer that can hold
it; give agents one reusable verification tool and a feature map.

## Goals

1. **G1 Proof record.** `proof.py add` records a proof file or text under `.review/proof/` with
   an entry in `.review/proof/manifest.json` (format below).
2. **G2 Proof check.** `proof.py check` exits 1 for an invalid manifest, a missing file, a QA
   scenario of a given design with no proof, or a bug with only one of before/after.
3. **G3 Tester proof.** In `/sdd:ship`, the tester's instructions require one `proof.py add` per
   QA scenario it runs.
4. **G4 Explorer proof.** In `/sdd:ship`, the qa-engineer's instructions require a `before` and an
   `after` entry per bug it fixes.
5. **G5 Proof gate and PR section.** The ship runbook runs `proof.py check` before Stage 4c, and
   the publisher adds a "Proof" section from `proof.py list --md` to the PR description it drafts.
6. **G6 Boundary gate.** `gate-boundaries.py` fails on an import that breaks a rule in
   `boundaries` in `.claude/sdd/config.json`, except for violations listed in a baseline.
7. **G7 Codify.** `/sdd:codify` turns one correction into a check, records why each stronger layer
   was not used, and proves the check fails on a planted violation and passes on the clean tree.
8. **G8 Recall.** `recall.py scan` prints groups of repeated user corrections found in Claude Code
   and Codex transcripts; `/sdd:codify --recall` writes them to `.review/codify/findings.md` for
   approval.
9. **G9 Verify kit.** `/sdd:verify-kit` writes a feature map and a verify command for one
   repository, and `feature-map.py check` exits 1 on a malformed map or a missing code path.
10. **G10 Portable.** Every new script imports only the Python standard library and is installed
    to `.claude/scripts/` by the flat installer.

## Definitions

- **Manifest.** `.review/proof/manifest.json` is `{"version": 1, "entries": [...], "skipped":
  null | "<reason>"}`. An entry has required fields `id` (`P` + three or more digits, unique),
  `scenario` (non-empty), `kind` (`screenshot` | `recording` | `trace` | `output`), `phase`
  (`before` | `after` | `single`), `file` (a name inside `.review/proof/`), `created` (ISO-8601
  UTC), and optional `note`, `command`, `agent`, `bug`.
- **Correction.** A user message in a transcript whose first 200 characters, lower-cased, contain
  a cue: `no,`, `no.`, `don't`, `do not`, `never`, `stop `, `instead`, `wrong`, `not what`,
  `i said`, `i told you`, `again`, `shouldn't`, `should not`. Messages starting with `<` (command
  and system wrappers) and tool results are never corrections.
- **Similar.** Two corrections are similar when the Jaccard index of their word sets (lower-case
  words of three or more letters, minus a fixed stop-word list) is at least the threshold
  (default 0.5).
- **Entry fields.** `--kind` is required and `--phase` defaults to `single`. `id` is the next
  free number after the highest existing id, zero-padded to three digits (`P001`), allocated while
  holding a lock file `.review/proof/.lock`. The file name slug is the scenario lower-cased, with
  every run of characters other than `a-z0-9` replaced by `-`, trimmed of `-`, cut to 40
  characters, or `entry` when that leaves nothing. A file with no extension keeps none. `bug`
  and `agent` are free non-empty strings.
- **QA scenario title.** In design.md, the text of each heading one level below the `QA Scenarios`
  heading (level 2, or level 3 as in the design template; up to the next heading of its level or higher), with a leading `Scenario <n>:` or `QA<n>:` prefix and
  surrounding whitespace removed. A manifest entry matches when its `scenario` equals the title,
  ignoring case and surrounding whitespace.
- **Grouping.** Corrections are read in time order. Each joins the first existing group whose
  first message (its seed) is similar to it; otherwise it seeds a new group. A group's count is the
  number of distinct sessions it holds. The stop-word list is fixed in `recall.py` and printed by
  `recall.py stopwords`.
- **Session reference.** `<file path>#<line number>`.
- **Boundary scan.** The gate scans files with the extensions `.js .jsx .mjs .cjs .ts .tsx .py`
  under the repository root, skipping `.git`, `node_modules`, `.venv`, `venv`, `dist`, `build`
  and `.review`. Globs are matched against paths relative to the repository root with `/`
  separators: `*` matches within one path segment and `**` matches any number of segments. A
  Python absolute import `a.b` is first resolved as the path `a/b` (relative to the root and to
  `source.dir`) with the extension rules; `from .c import d` resolves `c` relative to the
  importing file's folder (`..` for each extra dot). Unresolved Python imports match `deny`
  against the dotted name.
- **Feature map columns.** Feature: the name a user would use. Reach: how a user gets there (a
  URL path, a command, a menu path). Drive: the `verify.cli` invocation that opens or runs it.
  Code: one or more repository paths, comma-separated, each in backticks.
- **Layers**, strongest first: `structure` (an API, type or module change that makes the wrong
  call impossible), `lint` (a rule in a linter the project already runs), `boundary` (a rule in
  `boundaries`), `test` (a test that fails on a violation), `prose` (a line in AGENTS.md).

## Out of Scope

- Showing proof in a host UI (for example agent-anywhere's Review tab). The host reads the
  manifest; that work belongs to the host.
- Changing `/sdd:create-pr`, `/sdd:review-diff` or `evidence.py`, which another change is editing.
- Auto-merge, trust scores per area, and skill evals.
- Uploading proof files to the code host; proof stays local under `.review/`.
- Producing video; the manifest accepts a recording made by whatever browser tool is in use.
- Scheduling recall; scheduling belongs to the host.
- Transcripts of providers other than Claude Code and Codex.

## User Stories & Acceptance Criteria

### Story 1: Record proof

As a reviewer, I want each piece of proof an agent produces saved in one known place with a
record of what it shows, so that I can judge a change from its proof.

- **AC1.1** Given a non-empty file, When `proof.py add --scenario S --kind screenshot --file F`
  runs, Then F is copied to `.review/proof/<id>-<slug of S>-<phase><ext of F>`, one entry is
  appended to the manifest, `.review/.gitignore` contains `*`, and the exit code is 0.
- **AC1.2** Given `--kind video` or `--phase during`, When `add` runs, Then it exits 2 and the
  manifest is unchanged.
- **AC1.3** Given `--kind output` with `--text T` or `--stdin` instead of `--file`, When `add`
  runs, Then the text is saved as a `.txt` file; any other kind with `--text` or `--stdin` exits 2.
- **AC1.4** Given none or more than one of `--file`, `--text`, `--stdin`, or a missing or empty
  file, When `add` runs, Then it exits 2 and the manifest is unchanged.
- **AC1.5** Given ten `add` calls started at the same time, When all finish, Then the manifest
  holds ten entries with distinct ids.
- **AC1.6** Given `--bug B --phase before` and later `--bug B --phase after`, When `list` runs,
  Then both entries show bug B.

### Story 2: Check proof

As a pipeline, I want a script to decide whether the proof is complete, so that missing proof
stops a run instead of being noticed by a person later.

- **AC2.1** Given no manifest, an unknown version, an entry missing a required field, an unknown
  kind or phase, a duplicate id, or an entry whose file is missing, empty or outside
  `.review/proof/`, When `proof.py check` runs, Then it prints one `FAIL:` line per problem and
  exits 1.
- **AC2.2** Given `--design D` and a scenario title under D's QA Scenarios heading with no
  entry whose `scenario` equals it, When `check` runs, Then it prints `FAIL: no proof for QA
  scenario "<title>"` and exits 1. Given the section has list items and no titles, Then it prints a
  `FAIL:` line that asks for a heading per scenario and exits 1.
- **AC2.3** Given a bug id with a `before` entry and no `after` entry (or the reverse), When
  `check` runs, Then it prints a `FAIL:` line for that bug and exits 1.
- **AC2.4** Given `proof.py skip --reason R` with a non-empty R, When `check` runs, Then the
  manifest and its entries are still validated as in AC2.1, the `--design` coverage check is not
  run, and a valid manifest prints `SKIPPED: R` and exits 0. An empty R makes `skip` exit 2.
- **AC2.5** Given a valid manifest, When `proof.py list --md` runs, Then it prints a Markdown
  table with columns Scenario, Kind, Phase, Bug, File, Note; without `--md` it prints one line per
  entry; with no manifest it prints `No proof recorded.` and exits 0.
- **AC2.6** Given no `--design`, When `check` runs, Then the QA coverage check is not run.

### Story 3: Proof in /sdd:ship

As a person running `/sdd:ship`, I want the agents to leave proof for every QA scenario and every
fixed bug, and the PR to list it, so that I can review the result first.

- **AC3.1** Given the tester role file, When it is read, Then it tells the tester to record each
  QA scenario's screenshot or output with `proof.py add --agent tester`, using the scenario title,
  and it still declares no file-read tool.
- **AC3.2** Given the qa-engineer role file, When it is read, Then it tells the qa-engineer to
  record a `before` entry when it reproduces a bug and an `after` entry once the fix passes, both
  with `--bug <its bug id>`.
- **AC3.3** Given the ship runbook, When it is read, Then a Proof Gate step runs `proof.py check
  --design docs/specs/<domain>/design.md` after Stage 4b and before Stage 4c under `standard` and
  `strict`; on exit 1 the missing scenarios go back to the tester once, and on a second exit 1 the
  run stops and tells the user which scenarios lack proof. Under `fast` the gate is skipped and
  logged like other skipped stages.
- **AC3.4** Given a run whose change has nothing to run (docs, config or harness text only), When
  the runbook reaches the Proof Gate, Then it runs `proof.py skip --reason "<reason>"` and the gate
  passes.
- **AC3.5** Given the publisher role file, When it drafts a PR description, Then the draft has a
  "Proof" section with the output of `proof.py list --md`, or the skip reason. `/sdd:create-pr`
  already takes a supplied description and uses it as the PR body, so it is not changed.

### Story 4: Boundary gate

As a maintainer, I want architecture boundaries written as rules a script checks, so that an
agent that crosses one gets a failing check instead of a review comment.

- **AC4.1** Given a rule `{"name": "ui-no-store", "from": ["src/ui/**"], "deny": ["src/store/**"],
  "message": "go through the API"}` and `src/ui/a.ts` containing `import x from "../store/db"`,
  When `gate-boundaries.py` runs, Then it prints `FAIL: src/ui/a.ts:<line> imports src/store/db.ts
  (ui-no-store): go through the API` and exits 1.
- **AC4.2** Given ES `import ... from`, `export ... from`, `import("...")`, `require("...")`,
  Python `import a.b` and `from .c import d`, When the gate runs, Then each is read as an import.
- **AC4.3** Given a relative specifier, When the gate resolves it, Then it tries the path as
  written, then the extensions `.ts .tsx .js .jsx .mjs .cjs .py`, then `index` with those
  extensions (and `__init__.py`) inside it, and uses the first that exists; when none exists, the
  normalised path as written is the target.
- **AC4.4** Given a bare specifier (`react`, `@scope/pkg/sub`, `os.path`), When the gate matches
  `deny`, Then the glob is matched against the specifier as written.
- **AC4.5** Given `--write-baseline`, When the gate runs, Then it writes every current violation
  as `{"rule", "file", "target"}` (no line number) to the baseline (default
  `.claude/sdd/boundaries-baseline.json`, or `--baseline PATH`) and exits 0.
- **AC4.6** Given a baseline, When the gate runs, Then violations in it print as `ALLOWED:` and do
  not fail, baseline entries that no longer occur print as `FIXED:`, and the exit code is 1 only
  when a violation is not in the baseline.
- **AC4.7** Given no `boundaries` key or `boundaries: []`, When the gate runs, Then it prints a
  note and exits 0.
- **AC4.10** Given `--baseline PATH` that does not exist, When the gate runs without
  `--write-baseline`, Then it treats the baseline as empty; given a baseline that is not valid JSON
  or holds an entry without `rule`, `file` and `target` strings, Then it exits 2.
- **AC4.11** Given one file importing the same denied target on several lines, When the gate runs,
  Then each line prints, and one baseline entry allows all of them.
- **AC4.8** Given a rule that is not an object, lacks `name`, `from`, `deny` or `message`, has
  `from` or `deny` that is not a non-empty list of strings, or repeats a name, or `boundaries` is
  not a list, When the gate runs,
  Then it exits 2 naming the rule.
- **AC4.9** Given the ship runbook, When it is read, Then Stage 3 runs the gate after each task's
  tests when `boundaries` is set, and an exit 1 goes back to the executor like a red test.

### Story 5: Codify a correction

As a person who just corrected an agent, I want the correction turned into a check that fails,
so that no later agent repeats the mistake.

- **AC5.1** Given `/sdd:codify "<correction>"`, When it finishes, Then `.review/codify/<slug>.md`
  states the rule, the current violation count, the chosen layer, and for every stronger layer
  one line on why it cannot hold the rule.
- **AC5.2** Given the chosen check, When the skill proves it, Then the report shows the check's
  command failing with a planted violation and passing after the plant is removed.
- **AC5.3** Given violations already exist, When the check is added, Then existing ones are
  baselined (boundary baseline, or the linter's own suppression list) so only new ones fail, and
  the report lists them as follow-up cleanup.
- **AC5.4** Given the chosen layer needs a linter or tool the project does not run today, When
  the skill reaches that point, Then it asks the person and installs nothing without a yes.
- **AC5.5** Given the chosen layer is `structure`, When the skill opens the change, Then it runs
  `/sdd:ship --profile standard`; for any other layer it runs `/sdd:ship --profile fast`.
- **AC5.6** Given `--report-only`, When the skill finishes, Then only `.review/codify/` changed.

### Story 6: Recall repeated corrections

As a maintainer, I want past sessions scanned for corrections I keep repeating, so that I can
choose which ones to codify.

- **AC6.1** Given Claude Code JSONL (`{"type": "user", "message": {"content": ...}}`) and Codex
  JSONL (`{"type": "response_item", "payload": {"type": "message", "role": "user", ...}}`), When
  `recall.py scan <paths...>` runs, Then user text is read from both and tool results are ignored.
- **AC6.2** Given two similar corrections in two sessions and one unrelated correction, When
  `scan` runs with the default `--min-count 2`, Then it prints one group with count 2, its sample
  texts and the two session references, and not the unrelated one; two similar corrections in the
  same session count 1.
- **AC6.3** Given `--since N` (default 30), When `scan` runs, Then messages older than N days are
  ignored, by the line's top-level `timestamp` field (ISO-8601), or the file's modification time
  when it has none.
- **AC6.4** Given `--format json`, When `scan` runs, Then it prints `{"groups": [{"count",
  "samples", "refs"}], "scanned", "skipped"}`; given `--format md` (the default), Then it prints
  one section per group with its count, samples and refs.
- **AC6.5** Given an unreadable file or a line that is not JSON, When `scan` runs, Then it is
  skipped, counted in a `skipped` total, and the exit code is 0.
- **AC6.6** Given `/sdd:codify --recall`, When it finishes the scan, Then it writes
  `.review/codify/findings.md` and stops for the person to pick findings (unless
  `--autonomous`, which picks every group), then codifies each picked one as in Story 5.

### Story 7: Verify kit

As a QA agent, I want one command that starts and drives the app and a map of where each feature
is, so that I verify a change without writing a new script each time.

- **AC7.1** Given a repository with `.claude/sdd/config.json`, When `/sdd:verify-kit` finishes,
  Then `verify.featureMap` (default `.claude/verify/feature-map.md`) is a Markdown table with
  columns Feature, Reach, Drive, Code as defined above; `verify.cli` is set in the config to a
  command whose `<cli> up` exits 0 with the app reachable and whose `<cli> down` stops it; and
  `feature-map.py check` exits 0.
- **AC7.2** Given a map row whose Code path does not exist, or a map with no table or with
  different columns, When `feature-map.py check` runs, Then it prints one `FAIL:` line per
  problem and exits 1.
- **AC7.3** Given `/sdd:verify-kit --refresh`, When it runs, Then it reads `git diff --name-only
  <devBranch>...HEAD` and updates the rows whose Code paths changed, plus a row for each route,
  command or menu entry added in that diff.
- **AC7.4** Given `verify.cli` is set, When the qa-engineer and tester role files are read, Then
  both tell the agent to start and drive the app with that command; only the qa-engineer is told
  to read the feature map, and the runbook passes the tester the command, not the map.

### Story 8: Portable scripts

As a user of Codex or agy, I want the new scripts to run with plain python3, so that the
pipeline behaves the same in every host.

- **AC8.1** Given each new script, When a test reads its imports, Then every imported module is
  in the Python standard library.
- **AC8.2** Given a flat install into an empty project, When it finishes, Then `proof.py`,
  `gate-boundaries.py`, `recall.py` and `feature-map.py` are in `.claude/scripts/`.

## Constraints

- Scripts are python3 standard library only and call no GNU-only command-line flags (macOS).
- No new agent role; change only the existing tester, qa-engineer and publisher role files.
- `boundaries` and `verify` are optional config additions: a MINOR version bump.

## References

- [Lauren Tan, All Code Is Slop (Except Mine), AI Engineer CODE 2026](https://ai.engineer/code/2026/talks/lauren-tan)
- [`plugins/sdd/standards/ship-runbook.md`](../../../plugins/sdd/standards/ship-runbook.md)
- [`docs/specs/refactoring/requirements.md`](../refactoring/requirements.md) (evidence.py)
