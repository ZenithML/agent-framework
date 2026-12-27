# Proof and Checks — Design

**Status:** Review
**Last Updated:** 2026-12-02

> **Removed in 0.35.0:** the boundary gate (Story 4) and the `boundary` layer of `/sdd:codify`. See [fewer-checks](../fewer-checks/requirements.md).

## Architecture

Four stdlib scripts in `plugins/sdd/scripts/`, two skills, and edits to three role files, the
ship runbook and the config schema. The flat installer already copies `plugins/sdd/scripts/.`
into `.claude/scripts/`, so no installer change is needed.

### Component Design

- **`scripts/proof.py`** — subcommands `add`, `skip`, `check`, `list`.
  - `add --scenario S --kind K [--phase P] [--bug B] [--agent A] [--command C] [--note N]
    (--file F | --text T | --stdin) [--root DIR]`. `--root` defaults to the current directory;
    everything lives under `<root>/.review/proof/`. It creates `.review/proof/` and
    `.review/.gitignore` (`*`) when missing, then takes an exclusive OS lock on
    `.review/proof/.lock` (`fcntl.flock` on Linux and macOS, `msvcrt.locking` on Windows). The OS
    drops the lock when a process dies, so there is no stale-lock state to clean up. Under the lock
    it reads the manifest, picks the next id, copies the file, clears `skipped` (proof now exists),
    writes the manifest to a temporary file in the same folder and renames it over the old one
    (`os.replace`), then releases the lock. File name: `<id>-<slug>-<phase><ext>`, where phase is
    `single` when `--phase` is omitted, the extension is the source file's (none when it has none,
    `.txt` for text), and an empty slug becomes `entry`.
  - `skip --reason R` creates the folder, `.gitignore` and manifest if needed and sets `skipped`,
    under the same lock.
  - `check [--design D]` and `list [--md]` take no lock: they read the manifest, which is only ever
    replaced whole. `check` validates and prints `FAIL:` lines, then `SKIPPED: <reason>` or
    `OK: <n> entries`. With `--design`, a design with no `###` QA scenarios requires nothing.
  - `list [--md]` prints the entries.
- **`scripts/gate-boundaries.py`** — `[--config PATH] [--root DIR] [--baseline PATH]
  [--write-baseline] [--json]`. Loads `boundaries` from `.claude/sdd/config.json`, validates rules,
  walks the tree (Definitions: Boundary scan), extracts imports, resolves each specifier, and
  matches `from` against the importing file and `deny` against the target. Globs are translated to
  regular expressions (`**/` → zero or more segments, `**` at the end → anything, `*` → `[^/]*`,
  `?` → `[^/]`), anchored at both ends.
  - **JS/TS extraction.** Block comments `/* ... */` are replaced by the same number of newlines
    and `//` comments that start a line or follow whitespace are removed, so line numbers stay
    true. Then these patterns run over the whole text, and the reported line is the line of the
    quoted specifier: `from\s*['"]spec['"]` (covers `import ... from` and `export ... from`, also
    across lines), `import\s*['"]spec['"]` (side-effect import), `import\s*\(\s*['"]spec['"]`,
    `require\s*\(\s*['"]spec['"]`. A non-literal argument (`require(name)`) does not match.
  - **Python extraction.** Per statement start line, after removing `#` comments that start a
    line or follow whitespace: `import a.b [as x][, c]` gives one target per module;
    `from M import names` gives target `M`, where `M` may be absolute (`a.b`) or relative (`.c`,
    `..c`); `from . import x, y` (no module after the dots) gives one target per name (`./x`,
    `./y`). A parenthesised multi-line name list reports the `from` line.
- **`scripts/recall.py`** — `scan [--since N] [--min-count N] [--threshold X] [--format md|json]
  [--max-samples N] PATH...` and `stopwords`. A PATH may be a file or a folder (searched for
  `*.jsonl`). Readers: Claude Code lines with `type == "user"` and `message.content` as a string
  or a list of `{"type": "text"}` parts (`tool_result` parts ignored); Codex lines with
  `type == "response_item"` and `payload.type == "message"`, `payload.role == "user"`, text from
  `input_text` parts. The session is the file path. Corrections and grouping follow the
  Definitions in requirements.md. Samples are cut to 300 characters. `--cwd DIR` keeps only
  sessions whose recorded working folder is DIR or inside it: Claude Code lines carry a top-level
  `cwd`; Codex files carry it in the `session_meta` (or `turn_context`) payload's `cwd`. A
  session with no recorded folder is dropped when `--cwd` is given. Missing PATHs are skipped;
  when no file is left it prints `No transcripts found.` and exits 0.
- **`scripts/feature-map.py`** — `check [PATH] [--root DIR]`. PATH defaults to `verify.featureMap`
  from the config, else `.claude/verify/feature-map.md`. Finds the first Markdown table, requires
  the header Feature | Reach | Drive | Code, and for each row requires non-empty cells and that
  each backticked Code path exists under the root.
- **`skills/codify/SKILL.md`** (new, strict frontmatter, three evals) — usage
  `/sdd:codify "<correction>" | --recall [--since N] [--report-only] [--autonomous]`. Steps: state
  the rule; count violations; walk the layers strongest first and write one line per layer
  rejected; write the check; plant a violation, run the check (must fail), remove the plant, run
  it again (must pass); baseline existing violations; write `.review/codify/<slug>.md`; open the
  change with `/sdd:ship --profile fast`, or `standard` for `structure`. `--recall` runs
  `recall.py scan --cwd <repo root> ~/.claude/projects ~/.codex/sessions` (the `--cwd` filter keeps
  this repository's sessions only; absent folders are skipped), writes
  `.review/codify/findings.md`, and stops for the person to pick.
- **`skills/verify-kit/SKILL.md`** (new, strict frontmatter, three evals) — usage
  `/sdd:verify-kit [--refresh]`. Writes the feature map from the docs, routes and commands it can
  find, and a verify command at `.claude/verify/verify` (a shell or python3 script with `up`,
  `down`, `open <reach>`, `shot <name>` that calls `proof.py add`, `run <command>`), sets
  `verify.cli` and `verify.featureMap`, and runs `feature-map.py check`. `--refresh` follows
  AC7.3.
- **Role files.** `tester.md`: record proof per scenario with `proof.py add --agent tester`; use
  `verify.cli` when given. `qa-engineer.md`: record `before`/`after` per bug; read the feature map
  and use `verify.cli` when set. `publisher.md`: add a "Proof" section from `proof.py list --md`.
- **`standards/ship-runbook.md`.** Stage 3 runs `gate-boundaries.py` after each task's tests when
  `boundaries` is set. A new **Proof Gate** between Stage 4b and Stage 4c. The tester's inputs gain
  `verify.cli` (the command only).
- **`config/config.schema.json`.** Optional `boundaries` (array of rules) and `verify`
  (`{cli, featureMap}`).

### Data Model

Manifest (`.review/proof/manifest.json`):

```json
{
  "version": 1,
  "skipped": null,
  "entries": [
    {"id": "P001", "scenario": "Add an item", "kind": "screenshot", "phase": "single",
     "file": "P001-add-an-item-single.png", "created": "2026-12-02T10:00:00Z",
     "note": "cart shows 1 item", "agent": "tester"}
  ]
}
```

Boundary baseline (`.claude/sdd/boundaries-baseline.json`):

```json
{"version": 1, "violations": [{"rule": "ui-no-store", "file": "src/ui/a.ts", "target": "src/store/db.ts"}]}
```

### Data Flow

tester and qa-engineer → `proof.py add` → `.review/proof/` → Proof Gate (`proof.py check
--design`) → publisher (`proof.py list --md`) → PR description; hosts read the manifest directly.
Correction → `/sdd:codify` (optionally from `recall.py scan`) → check (lint, boundary rule,
test) → `/sdd:ship` → PR.

### Exact behaviour (closes open details)

- **proof.py add.** A manifest that is not JSON, has another `version`, or lacks `entries` makes
  `add` and `skip` exit 2 without writing (`check` reports it as FAIL). An empty `--text ''` or
  empty stdin exits 2. An existing `.review/.gitignore` is left alone if any line is `*`;
  otherwise `*` is appended. The extension is the source name's last suffix lower-cased (`a.tar.gz`
  → `.gz`, `X.PNG` → `.png`).
- **proof.py check.** `--design` naming a missing file, or a design with no QA Scenarios
  heading (level 2 or 3), prints `FAIL:` and exits 1. Under `skip`, every AC2.1 and AC2.3 check still runs; only
  the scenario coverage check is dropped.
- **proof.py list.** With `skipped` set, `list` and `list --md` print `Proof skipped: <reason>`
  first, then the entries if any. With no entries and no skip, both print `No proof recorded.`.
  The publisher's Proof section is exactly `list --md`.
- **Proof Gate routing.** The runbook passes the `FAIL:` lines from `check` back once: lines about
  QA scenarios go to the tester (record proof for those scenarios), lines about a bug pair go to
  the orchestrator, which records the missing side from the qa-engineer's report (or reverts that
  bug as NOT FIXED), and lines about the manifest itself are fixed by the orchestrator re-running
  the failed `add`. Any `FAIL:` after that one retry stops the run.
- **gate-boundaries.py output.** `--config` defaults to `<root>/.claude/sdd/config.json`.
  `source.dir` is the existing config key (`<SOURCE_DIR>`); a Python absolute import is tried
  under the root first, then under `source.dir`. Lines: `FAIL: <file>:<line> imports <target>
  (<rule>): <message>`, `ALLOWED: <file>:<line> imports <target> (<rule>)`, `FIXED: <file> no
  longer imports <target> (<rule>)`, `NOTE: no boundaries configured`, and a last line
  `boundaries: <n> files, <f> failing, <a> allowed, <x> fixed, <u> unreadable`. `--json` prints
  `{"violations": [{"rule","file","line","target","message","allowed"}], "fixed": [...],
  "files": n, "unreadable": n}`.
- **recall.py.** `--max-samples` defaults to 3; `refs` lists one reference per message in the
  group; `samples` the first N texts. Messages with no timestamp sort by file modification time,
  then line number. Text parts are joined with a newline (Claude `text` parts, Codex
  `input_text` parts).
- **feature-map.py.** A Code cell must hold at least one backticked path; a cell with none fails.
  A path may be a file or a folder; glob characters (`*?[`) fail as not a path.

## Decisions

| # | Question | Options Considered | Decision | Rationale |
|---|----------|--------------------|----------|-----------|
| 1 | Where proof lives | `.review/evidence/` (evidence.py), a new `.review/proof/` | `.review/proof/` | evidence.py writes snapshots to `.review/evidence/` and is being changed elsewhere; a separate folder keeps the two independent |
| 2 | How agents write the manifest | Edit JSON by hand, a script | `proof.py add` | Hand-edited JSON breaks and races; a script validates and locks |
| 3 | Locking | Lock file with `O_EXCL` and stale-lock removal, OS lock (`fcntl.flock` / `msvcrt.locking`) | OS lock | The OS releases it when a process dies, so no stale-lock race; both modules are stdlib |
| 4 | Import parsing | A real parser per language, regular expressions | Regular expressions over comment-stripped text (JS) and statement lines (Python), as in Architecture | Stdlib only and good enough for a gate; reported line is the specifier's line |
| 11 | Repository filter for recall | Folder naming conventions, recorded `cwd` | Recorded `cwd` | Codex keeps all sessions in one folder; `cwd` works for both hosts |
| 12 | Proof Gate when Stage 4b is skipped | Skip the gate, run it | Run it | The tester's proof alone satisfies coverage; 4b only adds bug pairs |
| 5 | Baseline identity | rule+file+line, rule+file+target | rule+file+target | Line numbers move with every edit and would churn the baseline |
| 6 | Correction detection | An LLM classifier, cue words | Cue words, then the agent judges groups in the skill | Deterministic and testable; judgment stays with the agent and the person |
| 7 | Getting proof into the PR | Change create-pr, publisher drafts it | Publisher drafts the section | create-pr already takes a supplied body and is being changed in another PR |
| 8 | Tester and the feature map | Give both, give the command only | Command only | The map names code paths; the tester must stay sealed from source |
| 9 | New skill vs extending bug-hunt | Extend, new `codify` and `verify-kit` | New skills | Different triggers and outputs; bug-hunt finds bugs, codify prevents classes of them |
| 10 | Version | MINOR, MAJOR | MINOR (0.22.0) | New skills and optional config keys; nothing breaks |

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Concurrency/State | Ten `proof.py add` calls run at once | All ten entries land with distinct ids; none is lost | Concurrent adds keep every entry |
| Concurrency/State | A process holding the lock is killed | The OS releases the lock and the next add proceeds | A killed writer does not block later adds |
| Concurrency/State | The Proof Gate fails twice in one run | The first failure sends the missing scenarios to the tester; the second stops the run and names them | The Proof Gate stops after one retry |
| Concurrency/State | The manifest is written while another process reads it | Every read during concurrent adds parses as valid JSON | A partial manifest is never read |
| Transport/Network | A transcript folder is on a slow or unavailable mount and a file cannot be read | The file is skipped and counted; the scan still exits 0 | Unreadable transcript files are skipped |
| Transport/Network | `git diff` against the dev branch fails in `--refresh` (no remote branch fetched) | The skill reports the failure and falls back to a full map review instead of guessing | Refresh without a base branch reviews the whole map |
| Boundary & Payloads | `--kind video` or `--phase during` | Exit 2, manifest unchanged | Invalid kind or phase is rejected |
| Boundary & Payloads | Missing or empty source file, or two sources given | Exit 2, manifest unchanged | Bad add input is rejected |
| Boundary & Payloads | Manifest with an unknown version, missing field, duplicate id or a file outside `.review/proof/` | `check` prints one FAIL per problem, exit 1 | Invalid manifests fail the check |
| Boundary & Payloads | A QA scenario has no entry | `check --design` fails naming it | Missing scenario proof fails the check |
| Boundary & Payloads | A bug has a before but no after | `check` fails naming the bug | Unpaired bug proof fails the check |
| Boundary & Payloads | `boundaries` missing or `[]` | Note, exit 0 | No rules passes with a note |
| Boundary & Payloads | A malformed rule or baseline | Exit 2 naming it | Malformed rules and baselines are rejected |
| Boundary & Payloads | A line of a transcript is not JSON | Skipped and counted | Non-JSON transcript lines are skipped |
| Boundary & Payloads | A feature map row names a missing path | `check` fails naming the row | A stale code path fails the map check |

## Test Scenarios

### Unit Tests

- proof.py: add copies the file and appends an entry with the next id and slugged file name.
- proof.py: add with text or stdin writes a `.txt` file only for kind output.
- proof.py: skip with an empty reason exits 2.
- proof.py: list prints a Markdown table, or `No proof recorded.`.
- gate-boundaries.py: each import form is extracted with its line number.
- gate-boundaries.py: relative, bare and Python specifiers resolve as defined.
- gate-boundaries.py: globs `*` and `**` match as defined.
- recall.py: Claude Code and Codex user text is read; tool results and `<`-wrappers are not.
- recall.py: cue words detect corrections; similar corrections group; same-session repeats count once.
- recall.py: `--since` filters by timestamp, or mtime when absent.
- feature-map.py: a valid map passes; a wrong header or no table fails.
- Every new script imports only standard-library modules.

### BDD Scenarios

- **Scenario:** Concurrent adds keep every entry — Given ten `proof.py add` calls started at once, When all finish, Then the manifest has ten entries with distinct ids.
- **Scenario:** A killed writer does not block later adds — Given a process that took the lock and was killed, When `add` runs, Then it records the entry.
- **Scenario:** The Proof Gate stops after one retry — Given the ship runbook, When the Proof Gate exits 1 a second time, Then the runbook says to stop and tell the user which scenarios lack proof.
- **Scenario:** Add names and records the file — Given a non-empty `shot.png`, When `add --scenario "Add an item" --kind screenshot --file shot.png` runs in an empty folder, Then `.review/proof/P001-add-an-item-single.png` exists, the manifest has one entry, `.review/.gitignore` is `*`, and the exit is 0.
- **Scenario:** Bug entries are listed with their bug — Given before and after entries for bug B1, When `list` runs, Then both rows show B1.
- **Scenario:** No design means no coverage check — Given a valid manifest, When `check` runs without `--design`, Then it exits 0.
- **Scenario:** A missing baseline counts as empty — Given `--baseline` naming a file that does not exist and one violation, When the gate runs, Then it exits 1 with that violation.
- **Scenario:** One baseline entry covers repeated lines — Given a file importing the same denied target on two lines, When the gate runs, Then both lines print, and after `--write-baseline` both are ALLOWED.
- **Scenario:** Recall prints JSON — Given `--format json`, When `scan` runs, Then the output parses as JSON with `groups`, `scanned` and `skipped`.
- **Scenario:** Recall keeps one repository — Given sessions recorded in two folders, When `scan --cwd <one>` runs, Then only that folder's sessions are read.
- **Scenario:** Verify kit leaves a working setup — Given the verify-kit SKILL.md, Then it requires the map with the four columns, `verify.cli` with `up` and `down`, both config keys, and a passing `feature-map.py check`.
- **Scenario:** A partial manifest is never read — Given twenty concurrent adds, When a reader loads the manifest repeatedly while they run, Then every load parses as valid JSON.
- **Scenario:** Invalid kind or phase is rejected — Given `--kind video` or `--phase during`, When `add` runs, Then it exits 2 and the manifest is unchanged.
- **Scenario:** Bad add input is rejected — Given no source, two sources, or an empty file, When `add` runs, Then it exits 2 and the manifest is unchanged.
- **Scenario:** Invalid manifests fail the check — Given a manifest with an unknown version, a missing field, a duplicate id, or a file outside `.review/proof/`, When `check` runs, Then it prints a FAIL line for each and exits 1.
- **Scenario:** Missing scenario proof fails the check — Given a design with QA scenarios A and B and proof only for A, When `check --design` runs, Then it fails naming B.
- **Scenario:** Unpaired bug proof fails the check — Given bug B1 with only a before entry, When `check` runs, Then it fails naming B1.
- **Scenario:** Skipped proof passes the check — Given `skip --reason "docs only"`, When `check --design` runs, Then it prints `SKIPPED: docs only` and exits 0.
- **Scenario:** A denied import fails the gate — Given the ui-no-store rule and a UI file importing the store, When the gate runs, Then it prints the FAIL line with file, line, target, rule and message and exits 1.
- **Scenario:** Baselined violations are allowed — Given a baseline written with `--write-baseline`, When the gate runs again, Then the old violation prints ALLOWED and the exit is 0, and a new violation exits 1.
- **Scenario:** Fixed baseline entries are reported — Given a baseline entry that no longer occurs, When the gate runs, Then it prints FIXED and exits 0.
- **Scenario:** No rules passes with a note — Given no `boundaries` key, When the gate runs, Then it exits 0 with a note.
- **Scenario:** Malformed rules and baselines are rejected — Given a rule without `deny` or a baseline that is not JSON, When the gate runs, Then it exits 2 naming it.
- **Scenario:** Repeated corrections are grouped — Given two similar corrections in two sessions and one unrelated one, When `recall.py scan` runs, Then one group with count 2 is printed.
- **Scenario:** Unreadable transcript files are skipped — Given an unreadable file among transcripts, When `scan` runs, Then it is counted as skipped and the exit is 0.
- **Scenario:** Non-JSON transcript lines are skipped — Given a transcript with a broken line, When `scan` runs, Then the line is counted as skipped.
- **Scenario:** A stale code path fails the map check — Given a feature map row naming a missing file, When `feature-map.py check` runs, Then it fails naming the row.
- **Scenario:** Refresh without a base branch reviews the whole map — Given `/sdd:verify-kit --refresh` where `git diff` fails, When it runs, Then it says so and reviews every row.
- **Scenario:** The pipeline asks for proof — Given the tester, qa-engineer and publisher role files and the ship runbook, When read, Then they carry the proof steps, the Proof Gate and the boundary step, and the tester still has no file-read tool.
- **Scenario:** The skills hold their contracts — Given the codify and verify-kit SKILL.md files, Then they carry the layer order, the plant-and-revert proof, the human gate, `--report-only`, and no project-specific names.
- **Scenario:** Scripts are installed — Given a flat install into an empty project, Then the four scripts are in `.claude/scripts/`.

### BDD Traceability

| BDD Scenario | Component(s) / Module(s) | Notes |
|---|---|---|
| Add names and records the file | proof.py | AC1.1 |
| Invalid kind or phase is rejected; Bad add input is rejected | proof.py | AC1.2, AC1.3, AC1.4 |
| Concurrent adds keep every entry; A killed writer does not block later adds; A partial manifest is never read | proof.py | AC1.5 |
| Bug entries are listed with their bug | proof.py | AC1.6, AC2.5 |
| Invalid manifests fail the check; Missing scenario proof fails the check; Unpaired bug proof fails the check; Skipped proof passes the check; No design means no coverage check | proof.py | AC2.1 to AC2.4, AC2.6 |
| A denied import fails the gate; Baselined violations are allowed; Fixed baseline entries are reported; No rules passes with a note; Malformed rules and baselines are rejected; A missing baseline counts as empty; One baseline entry covers repeated lines | gate-boundaries.py | AC4.1 to AC4.8, AC4.10, AC4.11 |
| Repeated corrections are grouped; Unreadable transcript files are skipped; Non-JSON transcript lines are skipped; Recall prints JSON; Recall keeps one repository | recall.py | AC6.1 to AC6.5 |
| A stale code path fails the map check; Refresh without a base branch reviews the whole map; Verify kit leaves a working setup | feature-map.py, verify-kit | AC7.1 to AC7.3 |
| The pipeline asks for proof; The Proof Gate stops after one retry | tester.md, qa-engineer.md, publisher.md, ship-runbook.md | AC3.1 to AC3.5, AC4.9, AC7.4 |
| The skills hold their contracts | codify, verify-kit | AC5.1 to AC5.6, AC6.6 |
| Scripts are installed | install-skills.sh, all scripts | AC8.1, AC8.2 |

## QA Scenarios

### Record and check proof from the shell

In an empty folder, run `proof.py add --scenario "Login works" --kind output --text "200 OK"`, then
`proof.py check`: it prints `OK: 1 entries` and exits 0, and `.review/proof/` holds the manifest
and one `.txt` file.

### Missing proof is caught

With a design.md whose QA Scenarios has two `###` scenarios and proof for one, `proof.py check
--design design.md` exits 1 and names the other.

### Proof table for a PR

After two adds, `proof.py list --md` prints a Markdown table with both entries.

### Boundary gate with a baseline

In a small JS project with a `boundaries` rule and one violating import, the gate exits 1; after
`--write-baseline` it exits 0 printing ALLOWED; adding a second violating import makes it exit 1
again.

### Recall finds a repeated correction

Given two fake Claude Code transcripts that both contain "no, don't use sed -i here, it breaks on
macOS", `recall.py scan` on their folder prints one group with count 2.

### Feature map check

A feature map whose Code column names an existing file passes `feature-map.py check`; renaming
that file makes it fail naming the row.

### Codify a correction end to end

In a scratch JS repository with two files where the UI imports the store, run
`/sdd:codify "the UI must not import the store" --report-only`: `.review/codify/<slug>.md` names
the layer `boundary`, gives one line each for `structure` and `lint`, shows the gate failing with
a planted import and passing without it, lists the two existing violations as baseline
follow-ups, and nothing outside `.review/` changed.

### Proof flows through a ship run

Run `/sdd:ship` (standard) on a small feature in a scratch web project: after Stage 4,
`.review/proof/manifest.json` has an entry per QA scenario with `agent` `tester`; the run log shows
the Proof Gate passing before review; the PR description has a Proof section. In a docs-only run
the manifest shows `skipped` with the reason and the gate passes.

### Scripts arrive with a flat install

Run `scripts/install-skills.sh` into an empty folder: `.claude/scripts/` holds `proof.py`,
`gate-boundaries.py`, `recall.py` and `feature-map.py`, and each runs `--help` with exit 0.

## Edge Cases & Error Handling

- `proof.py check` on a manifest that is not valid JSON prints one FAIL and exits 1.
- `proof.py add` with a scenario that slugs to an empty string uses `entry` as the slug.
- `proof.py add` after `skip` clears `skipped`, since proof now exists.
- `gate-boundaries.py` skips files it cannot decode as UTF-8 and counts them in the summary.
- An import whose specifier is built at run time (`require(name)`) is not a string literal and is
  ignored.
- `recall.py` with no PATH that exists prints `No transcripts found.` and exits 0.
- `feature-map.py check` with no map file exits 1 with `FAIL: no feature map at <path>`.
