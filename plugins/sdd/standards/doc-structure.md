# Doc Structure — Standard

This standard is the single source of truth for the `docs/` hierarchy a project using the SDD plugin maintains. It defines how documentation is organised to support spec-driven development. Agents and humans consult it when creating, locating, or auditing documentation.

For the broader harness architecture (three-layer model, AGENTS.md contract, cross-reference rules), see [`harness.md`](harness.md).

## Directory Layout

```
docs/
  INDEX.md                    — master index: standards, specs, reference guides, decisions

  standards/<domain>/         — project-specific process standards: rules and conventions by topic
    design.md                 — the standard definition

  specs/<domain>/             — one directory per feature domain
    requirements.md           — what and why (source of truth for intended behavior)
    design.md                 — how (architecture, decisions, test scenarios)
    tasks.md                  — implementation checklist: local and untracked, never committed

  decisions/                  — architectural decision records
    ADR-NNN-short-name.md     — numbered sequentially, kebab-case
```

The ADR directory is configurable: `docs.adrDir` in `.claude/sdd/config.json` (written as `<ADR_DIR>` in skills and agents) points at a repo's existing folder, such as `docs/adr/`. Everything below that says `docs/decisions/` means that directory.

The standards directory is configurable the same way: `docs.standardsDir` (written as `<STANDARDS_DIR>`) points at the folder where a repo already keeps its conventions, such as `engineering/guidelines/`. Everything below that says `docs/standards/` means that directory.

## Config and specs outside the repository

A host can run the pipeline on a repository without writing its config or specs there. Read the two variables (`echo "$SDD_CONFIG" "$SDD_SPECS_DIR"`) before resolving configuration or touching specs. An agent with no shell takes the resolved paths from its caller, so a caller passes them to every agent it spawns. Unset or empty changes nothing.

- **`SDD_CONFIG`** is the config file, for reading and writing, wherever skills, agents and standards name `.claude/sdd/config.json`. An explicit `--config` still wins. `gate-boundaries.py` keeps `boundaries-baseline.json` beside it.
- **`SDD_SPECS_DIR`** is the specs folder in place of `<docs.root>/specs`: `docs/specs/<domain>/` anywhere means `$SDD_SPECS_DIR/<domain>/`. A relative value starts at the repository root.

When `SDD_SPECS_DIR` is outside the repository:

- do not commit specs;
- add no spec entries to `docs/INDEX.md` (ADR and standards rows are still added);
- a domain exists when its folder is there;
- write the pull request description by summarising the requirements, with no link or path to the specs.

The pipeline's working files stay in the working tree: list `.review/` in `.git/info/exclude` when nothing else ignores it, or the run ledger sees a dirty tree.

> Canonical templates for `requirements.md`, `design.md`, `tasks.md`, and ADRs ship with the plugin at `${CLAUDE_PLUGIN_ROOT}/templates/docs/`. Agents read those when creating new docs.

## File Rules

### `docs/INDEX.md`
- Lists every standard in `docs/standards/`
- Lists every domain in `docs/specs/` with its current status
- Lists every file in `docs/decisions/` (or `docs.adrDir`)
- Links each domain's `requirements.md` and `design.md` only; `tasks.md` is local and untracked, so INDEX does not link it
- **Must be updated** whenever a standard, domain, ADR, or reference guide is added or its status changes

### `docs/standards/` (or `docs.standardsDir`)
- One standard per topic: `docs/standards/<domain>/design.md`, or a single `docs/standards/<name>.md` in a repo that already keeps them flat
- A standard that every change must follow (a user-guide update, a migration note, a security review) ends with a `## Stage rules` section, one paragraph per stage it touches:
  - **Spec**: what `requirements.md` must contain, such as a section
  - **Plan**: a task `tasks.md` must have, and where in the list
  - **Publish**: what must be done, which checks must pass, and which lines the pull request description needs before a pull request is opened
- The pipeline reads these rules from the repository at each stage. They stay in the repository's standards directory; a repository does not edit the plugin to add one

### `docs/specs/<domain>/`
Create a domain directory when a change introduces any of:
- A new screen, route, or user-facing surface
- A new module, hook, or service
- A new data model
- A new persistent-state key (e.g. localStorage, DB column, cache key)

Do **not** create a domain spec for bug fixes, config changes, or docs-only changes.

Each domain has up to three files: `requirements.md`, `design.md`, `tasks.md`. Not every domain needs all three — use what fits the scope of the change.

#### `requirements.md`
- **Status values:** `Draft` → `Review` → `Approved`
- **Required sections:** Problem Statement, Goals, Out of Scope, User Stories & Acceptance Criteria, Constraints, References
- Every goal must be independently testable
- Every user story must have Given/When/Then acceptance criteria
- Constraints must include accessibility requirements (e.g. WCAG 2.1 AA) for any UI changes

#### `design.md`
- **Status values:** `Draft` → `Review` → `Approved`
- **Required sections:** Architecture, Decisions, Failure Modes & Degradation Matrix, Test Scenarios (Unit Tests, BDD Scenarios, BDD Traceability, QA Scenarios), Edge Cases & Error Handling
- Decisions table must have no unresolved rows (no TBD)
- **Failure Modes & Degradation Matrix** table is mandatory and must contain at least:
  - **Transport/Network** (timeouts, connection drop, 429 rate limit backoff)
  - **Concurrency/State** (race conditions, dirty reads, idempotent re-try)
  - **Boundary & Payloads** (nulls, empty collections, oversized payloads, schema violations)
  - Each entry must specify: **Failure Condition**, **Expected System Behavior**, and **Test Scenario** (mapped to BDD test scenarios)
- BDD scenarios must trace to acceptance criteria in requirements.md and failure modes in the Failure Modes & Degradation Matrix
- QA scenarios must be executable without reading source code

#### `tasks.md`
- **Local and untracked:** a working checklist that is never committed. The installer's managed `.gitignore` block ignores `<docs.root>/specs/*/tasks.md`, and INDEX does not link it
- **Required sections:** `## Tasks` with a Source header linking to requirements.md and design.md
- Tasks ordered by dependency: data model → utilities → services/modules → UI → integration
- Each task completable in a single commit
- When issue tracking is used, completed tasks (`[x]`) should reference an issue number `(#N)`. Projects that do not use per-task issues may omit this.

### `docs/decisions/` (or `docs.adrDir`)
- Named `ADR-NNN-short-name.md`, numbered sequentially from `001`. A repo that already has ADRs keeps its own naming and numbering
- **Required sections:** Context, Decision, Consequences
- **Status values:** `Proposed` → `Accepted` → `Superseded by ADR-NNN`
- Append-only — to reverse a decision, write a new ADR that supersedes it
- Use for cross-cutting concerns only; domain-specific decisions go in `design.md`

### `README.md`
- Lives at the project root (not in `docs/`)
- **Required sections:** project description/overview, tech stack, getting started (install + run)
- **Must be updated** when structural or behavioural changes are merged

## What Belongs Where

| Content | Location |
|---|---|
| Feature behavior and acceptance criteria | `docs/specs/<domain>/requirements.md` |
| Implementation design and decisions | `docs/specs/<domain>/design.md` |
| Implementation checklist (untracked) | `docs/specs/<domain>/tasks.md` |
| Cross-cutting architectural decisions | `docs/decisions/ADR-NNN-short-name.md` |
| Domain-specific decisions | `docs/specs/<domain>/design.md` Decisions table |
| Project-specific process rules (release flow, incident response, etc.) | `docs/standards/<domain>/design.md` |
| Product/platform reference guides | `docs/` top level |
| Project overview and setup | `README.md` |
