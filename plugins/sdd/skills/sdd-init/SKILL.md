---
name: sdd-init
description: >
  Use when a repository is adopting this harness for the first time and needs bootstrapping —
  detect the stack, write config.json, seed the docs scaffold, make the initial commit. Does not
  trigger on a repository already carrying config.json and a docs scaffold, and does not trigger
  to add a single skill to an initialised repo.
---

**Usage:** `/sdd-init` (or `/sdd:sdd-init` when installed as a plugin)

Bootstraps a repo with a flat harness or the sdd plugin enabled but no `.claude/sdd/config.json` yet. Detects the tech stack from manifest files, derives command defaults, confirms with the user, writes the config, seeds the docs scaffold (`docs/INDEX.md`, an ADR directory, `AGENTS.md`) and a pull request template, and commits everything.

---

## Step 1: Guard — check for existing config

```bash
test -f "${SDD_CONFIG:-.claude/sdd/config.json}" && echo EXISTS || echo ABSENT
```

- **ABSENT** → continue to Step 2.
- **EXISTS** → show the current content of `.claude/sdd/config.json` to the user and ask: *".claude/sdd/config.json already exists. Overwrite it, or only add the keys it is missing?"* Wait for the answer.
  - **Overwrite** → continue to Step 2.
  - **Add missing keys** → run only the steps that derive a key the file lacks (for example Step 5b when `docs.adrDir` is absent, or Step 5c when `docs.standardsDir` is absent), confirm those values in Step 6, merge them into the existing file in Step 7 without changing the keys it already has, then continue from Step 8 (which never overwrites existing files).
  - **Neither** → exit and report what was found.

## Step 2: Detect manifest files

Search for manifest files at the repo root and one level deep:

```bash
find . -maxdepth 2 \( -name "package.json" -o -name "pyproject.toml" -o -name "setup.py" \) \
  ! -path "*/node_modules/*" ! -path "*/.git/*" | sort
```

Read each found manifest in full. Build a list of detected stacks:

| Manifest found | Stack |
|---|---|
| `package.json` at root or in a subdir | JavaScript / TypeScript |
| `pyproject.toml` or `setup.py` at root or in a subdir | Python |
| Both | Hybrid monorepo |

Note the directory containing each manifest — a manifest at root means a flat single-stack project; manifests in subdirs (e.g. `backend/`, `frontend/`) indicate a monorepo layout. Record these paths for Steps 3–4.

## Step 3: Derive command defaults

**Python stack** (`pyproject.toml` / `setup.py` found):

Read `pyproject.toml` if present. Check for `[tool.ruff]`, `[tool.pytest.ini_options]`, and `[project.optional-dependencies]` sections.

- `install`: `pip install -e '.[dev]'` if a `dev` optional-dependency group exists, else `pip install -e .`; prefix with the Python manifest's subdir if monorepo (e.g. `pip install -e 'backend[dev]'`)
- `test` / `testOne`: `pytest` / `pytest {file}`; prefix with the subdir scope if monorepo (e.g. `pytest backend`)
- `lint`: `ruff check .` if `[tool.ruff]` is present, else `flake8`
- `build`: `python -m build` (requires the `build` package; replace with `hatch build`, `flit build`, or `poetry build` if those tools appear in `[build-system]` of `pyproject.toml`)
- `dev` / `devHost`: `uvicorn <module>:app --reload` / same with `--host 0.0.0.0`
  - Infer `<module>` from `pyproject.toml` `[project.scripts]` entry point, or try common patterns in order: `<package_name>.main`, `app.main`, `backend.main`, `src.main`
  - Use `fastapi dev` instead if FastAPI ≥ 0.99 appears in dependencies
- `devServer.url`: `http://localhost:8000`

**JavaScript / TypeScript stack** (`package.json` found):

Read the `scripts` section of `package.json` directly. Use actual script names found rather than guessing:

- **Detect the package manager first:** check for `pnpm-lock.yaml` (→ pnpm), `yarn.lock` (→ yarn), `package-lock.json` (→ npm ci), otherwise → npm install. All commands below use the detected PM.
- `install`: `pnpm install` / `yarn install` / `npm ci` / `npm install` per detection. pnpm and yarn manage monorepo workspaces from the root (single `pnpm install` or `yarn install`); for npm use `--prefix <subdir>` (e.g. `npm --prefix frontend ci`)
- `test`: `npm --prefix <subdir> test` (or `npm test` if flat); for pnpm use `pnpm --filter <pkg-name> test`, for yarn `yarn workspace <pkg-name> test`
- `lint`: run lint script if one exists; omit the key if not
- `build`: run build script if one exists
- `dev`: run dev script if one exists
- `devHost`: dev script with `--host` (e.g. `npm run dev -- --host`, or Vite equivalent)
- `devServer.url`: `http://localhost:5173` if Vite appears in `dependencies` or `devDependencies`, else `http://localhost:3000`

**Hybrid monorepo** (both stacks detected in subdirs):

Chain commands with `&&` to cover both sides. Derive each part from the rules above and combine. Example for `backend/` + `frontend/`:

```
install  → pip install -e 'backend[dev]' && npm --prefix frontend ci
test     → pytest backend && npm --prefix frontend test
lint     → ruff check backend && npm --prefix frontend run lint
build    → npm --prefix frontend run build
dev      → uvicorn backend.main:app --reload
devHost  → uvicorn backend.main:app --host 0.0.0.0 --reload
```

The `dev` / `devHost` and `devServer.url` fields describe the **primary** server (the one skills will open for screenshots and smoke tests). Default to the Python backend; note in the confirmation message that the frontend dev server is not included here.

## Step 4: Infer source dir and test metadata

**`source.dir`**:
- Flat Python: `src` if a `src/` directory exists at root, else the package name from `pyproject.toml` `[project].name` (hyphens → underscores), else `.`
- Flat JS/TS: `src` if a `src/` directory exists, else `.`
- Monorepo Python+JS: the Python subdir (e.g. `backend`)
- Monorepo Python-only or JS-only: the subdir containing the manifest

**`test.filePattern`** and **`test.configFile`**:
- Python: `test_*.py, *_test.py` / `pyproject.toml`
- JS/TS with Vitest (`vitest.config.*` present or `vitest` in devDependencies): `*.test.ts, *.test.tsx` / `vitest.config.ts`
- JS/TS with Jest otherwise: `*.test.ts, *.test.tsx` / `jest.config.ts` (or `.js` variant if found)
- Hybrid: use Python test metadata (the skill pipeline's TDD loop operates on the backend by default)

## Step 5: Detect branching model

```bash
git branch -r 2>/dev/null | grep -oE 'origin/(main|master|development|develop|dev)\b' | sed 's|origin/||' | sort
```

Apply this logic:

- Remote has `development`, `develop`, or `dev` → **Gitflow** resolved: set `devBranch` to the first one found in this preference order: `development` > `develop` > `dev`; set `mainBranch` to `main` if present, otherwise `master` if present, otherwise ask the user which production branch to use. Record topology as `gitflow`.
- Remote has only `main` or `master`, or no remote branches found → **GitHub Flow** (the default): record `mainBranch` (and `devBranch` equal to it) and topology `github-flow`. Step 6 offers trunk-based as the alternative; do not ask an open question.

## Step 5a: Pick the pull request template path

If the repo already has a description template at any of `.github/pull_request_template.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `.gitlab/merge_request_templates/Default.md`, `docs/pull_request_template.md` or `pull_request_template.md`, use the first one found.

Otherwise pick the path from the code host of `git remote get-url origin`:

| Remote host | Template path |
|---|---|
| `github.com` or a GitHub Enterprise host | `.github/pull_request_template.md` |
| `gitlab.com` or a self-managed GitLab host | `.gitlab/merge_request_templates/Default.md` |
| anything else, or no remote | `<DOCS_ROOT>/pull_request_template.md` |

Put the path in the proposed config as `pullRequest.template`, so the user confirms or changes it in Step 6 like any other value.

## Step 5b: Find the ADR directory

Repos adopting the harness often keep architectural decision records already, under a name other than `<DOCS_ROOT>/decisions/`. Look for them before proposing a new folder:

```bash
cat .adr-dir 2>/dev/null   # written by adr-tools
for d in <DOCS_ROOT>/decisions <DOCS_ROOT>/adr <DOCS_ROOT>/adrs <DOCS_ROOT>/architecture/decisions \
         doc/adr doc/adrs doc/architecture/decisions adr adrs decisions; do
  [ -d "$d" ] || continue
  count=$(find "$d" -maxdepth 1 -name '*.md' | wc -l | tr -d ' ')
  [ "$count" -gt 0 ] || continue
  printf '%s %s\n' "$d" "$count"
done
```

- **`.adr-dir` exists** → use the path it names.
- **Exactly one directory with `.md` files** → use it.
- **Several** → ask in Step 6 which one holds the ADRs, listing each with its file count.
- **None** → use `<DOCS_ROOT>/decisions`.

Record the result as `<ADR_DIR>`. Put it in the proposed config as `docs.adrDir` unless it is `<DOCS_ROOT>/decisions` (the default). When existing ADRs were found, note their naming (for example `ADR-001-name.md` or `001-name.md`) for the Step 6 message: new ADRs follow it.

## Step 5c: Find the standards directory

Repos often keep their conventions already, in a folder other than `<DOCS_ROOT>/standards/`. Look before proposing a new one:

```bash
for d in <DOCS_ROOT>/standards <DOCS_ROOT>/guidelines <DOCS_ROOT>/conventions <DOCS_ROOT>/engineering \
         standards guidelines conventions engineering/standards engineering/guidelines; do
  [ -d "$d" ] || continue
  count=$(find "$d" -name '*.md' | wc -l | tr -d ' ')
  [ "$count" -gt 0 ] || continue
  printf '%s %s\n' "$d" "$count"
done
```

- **Exactly one directory with `.md` files** → use it.
- **Several** → ask in Step 6 which one holds the standards, listing each with its file count.
- **None** → use `<DOCS_ROOT>/standards`.

Record the result as `<STANDARDS_DIR>`. Put it in the proposed config as `docs.standardsDir` unless it is `<DOCS_ROOT>/standards` (the default). The pipeline reads the `## Stage rules` of the standards there at each stage (see `${CLAUDE_PLUGIN_ROOT}/standards/doc-structure.md`), and the standards this skill writes go there.

## Step 6: Confirm with the user

Compose the full config JSON from the values derived in Steps 3–5c. Omit any key whose value matches the schema default and was not explicitly overridden by the user — keep the file minimal. Always include `"$schema": "https://raw.githubusercontent.com/zenithml/agent-framework/main/plugins/sdd/config/config.schema.json"`.

Present the config and any open questions in a **single message** — do not make separate round trips.

**If topology is Gitflow (detected):** show the config JSON and say: *"Here's what I detected. Confirm to write this, or tell me what to change. I'll also create the docs scaffold (`<DOCS_ROOT>/INDEX.md`, `<STANDARDS_DIR>/`, `<ADR_DIR>/`, `AGENTS.md`) and the pull request template at `pullRequest.template` unless those files already exist."*

**If topology is GitHub Flow (the default — single main branch or fresh repo):** show the config JSON and the default together in one message:

> *"Here's what I detected — please confirm or correct the config:*
>
> [config JSON]
>
> *No separate development branch exists, so I'll use **GitHub Flow** (the default): feature branches cut from `main`, merged via PR; `main` is always deployable and deploying on merge. If the team instead works **trunk-based** — very short-lived branches (hours to a couple of days), incomplete work behind feature flags — say so and I'll record that instead.*
>
> *I'll also create the docs scaffold (`<DOCS_ROOT>/INDEX.md`, `<STANDARDS_DIR>/`, `<ADR_DIR>/`, `AGENTS.md`) and the pull request template at `pullRequest.template` unless those files already exist."*

(Use `docs.root` from the proposed config for `<DOCS_ROOT>`; default to `docs`. Use the Step 5b result for `<ADR_DIR>` and the Step 5c result for `<STANDARDS_DIR>`.)

In the same message, say where ADRs will go:
- **Existing ADRs found** → *"Your ADRs are in `<ADR_DIR>` (N files, named like `<example>`). New ADRs will go there with the same naming. Is that right?"*
- **Several candidates** → *"I found ADR-like folders in `<dir-1>` (N files) and `<dir-2>` (M files). Which one holds your ADRs?"*
- **None found** → *"New ADRs will go in `<DOCS_ROOT>/decisions/`. If you keep them somewhere else, tell me the folder."*

Whatever the user names becomes `docs.adrDir` (omit the key when it is `<DOCS_ROOT>/decisions`).

When Step 5c found an existing standards folder other than `<DOCS_ROOT>/standards`, say so: *"Your standards are in `<STANDARDS_DIR>` (N files); the pipeline will read them there, and new standards go there too. Is that right?"* Whatever the user names becomes `docs.standardsDir` (omit the key when it is `<DOCS_ROOT>/standards`).

Record the topology (GitHub Flow unless the user picks trunk-based) for use in Step 8a. (Both GitHub Flow and trunk-based use the same config shape — `devBranch == mainBranch` — so the topology choice does not affect the config JSON.)

Wait for the user's response:
- **Confirmed as-is** → proceed to Step 6a.
- **Corrections given** → apply the changes, show the updated JSON, and ask once more before writing.

## Step 6a: Offer plugin source choice

First detect a flat install using `.claude/sdd/.harness-version` and
`.claude/skills/sdd-ship/SKILL.md`, or, for an install made before 0.20,
`.claude/skills/ship/SKILL.md` (pre-0.20 marker, kept verbatim by the installer). If the stamp
and either marker exist, retain that installation and proceed to
Step 7 without adding plugin registrations or offering a second copy. Codex uses this flat
route. Existing plugin registrations should be reported for manual reconciliation, not
silently enabled or removed. An existing flat install is not a reason to rerun onboarding.

For a plugin installation only: after the user confirms the generated .claude/sdd/config.json but before writing files, present a single combined message offering how to install/enable the sdd plugin for the repository. Offer three choices and ask for a single selection. Use the Bash tool to run commands, Read/Edit/Write to show or modify files, and ask the user for confirmations before any commit.

Choices (present as buttons):

- "Use remote GitHub (recommended)" — plugin resolved from GitHub each session.
- "Vendor plugin into this repo (pin & commit local copy)" — copy plugin into `.claude/vendors/<repo-name>/` and enable `sdd@<repo-name>`.
- "Skip / I'll configure later" — do not change `.claude/settings.json`.

If the user chooses "Use remote GitHub (recommended)":

1. Ensure a `.claude/settings.json` at repo root has the following keys (create or update):

```json
{
  "extraKnownMarketplaces": {
    "sdd-harness": { "source": { "source": "github", "repo": "zenithml/agent-framework" } }
  },
  "enabledPlugins": { "sdd@sdd-harness": true }
}
```

2. Implementation (agent actions):
- If `.claude/settings.json` exists, run:

```bash
python3 - <<'PY'
import json,sys
p='.claude/settings.json'
# (agent: run a safe update that preserves unrelated keys)
PY
```

(Prefer using a small python snippet or the Write/Edit tools to merge the keys while preserving other data.)

- Show the user the diff: `git --no-pager diff -- .claude/settings.json || true`.
- Ask: "Stage and commit this change?" If the user confirms, run `git add .claude/settings.json && git commit -m "chore: enable sdd@sdd-harness (marketplace: zenithml/agent-framework)"`.

If the user chooses "Vendor plugin into this repo (pin & commit local copy)":

1. Run dry-run: `scripts/vendor.sh --dry-run <target-dir>` and show its output.
2. Ask: "Proceed to copy files and update .claude/settings.json?" If yes, run:

```bash
scripts/vendor.sh --name <vendor-key> <target-dir>
```

where `<vendor-key>` defaults to the repo directory name; the script updates `.claude/settings.json` to add the vendor marketplace and enable `sdd@<vendor-key>`.

3. After the script completes, show the added files under `.claude/vendors/<vendor-key>/` (use `ls -R .claude/vendors/<vendor-key> | sed -n '1,200p'`) and show `git status --porcelain` and `git --no-pager diff -- .claude/settings.json`.
4. Ask: "Stage and commit the vendored files?" If confirmed, run:

```bash
git add .claude/
git commit -m "chore: vendor sdd plugin for <vendor-key>"
```

If the user chooses "Skip / I'll configure later":

- Proceed to Step 7 without modifying `.claude/settings.json`.

Notes and constraints:
- Always show the planned commands and their outputs and ask for explicit confirmation before mutating the repository (staging or committing).
- Preserve unrelated keys in existing `.claude/settings.json` when updating.
- Use `--dry-run` to preview the vendor script behaviour before making changes.

## Step 7: Write .claude/sdd/config.json

```bash
mkdir -p "$(dirname "${SDD_CONFIG:-.claude/sdd/config.json}")"
```

Write the confirmed JSON to `.claude/sdd/config.json`, or to `$SDD_CONFIG` when set (then leave it out of Step 10's commit).

## Step 8: Seed the docs scaffold

Read `docs.root` from the confirmed config (default: `docs`). Use that value as `<DOCS_ROOT>` throughout this step.

For every file below, skip it silently if it already exists — never overwrite.

If any file write fails (permission error, disk full, etc.), report the error, list which files were and were not written, and exit without committing. The user can fix the cause and re-run the `sdd-init` skill — the existing-file guard prevents double-writes.

---

### 8a. Branching standard

```bash
mkdir -p <STANDARDS_DIR>/branching
```

Write `<STANDARDS_DIR>/branching/design.md` using the topology resolved in Steps 5–6 and the branch names from the confirmed config. Fill in the concrete branch names — do not use placeholders.

**Gitflow template** (devBranch ≠ mainBranch):

```markdown
# Branching Model — Standard

This project uses **Gitflow**: features are developed on `feature/*` branches cut
from `<DEV_BRANCH>` and merged back via PR. `<MAIN_BRANCH>` is production-only.

## Topology

| Branch | Purpose |
|---|---|
| `<MAIN_BRANCH>` | Production / release — never pushed to directly |
| `<DEV_BRANCH>` | Integration — all feature PRs target this branch |
| `feature/<domain>` | One branch per feature domain, cut from `<DEV_BRANCH>` |
| `hotfix/<name>` | Urgent production fixes — cut from `<MAIN_BRANCH>`, PR'd into both branches |

## Rules

- Never push directly to `<MAIN_BRANCH>` or `<DEV_BRANCH>` — both are PR-only.
- Merge `<DEV_BRANCH>` into a feature branch and resolve conflicts locally before opening a PR.
- Use Conventional Commits prefixes: `feat:`, `fix:`, `chore:`, `docs:`, `refactor:`, `test:`.
- Delete feature branches after merging.
```

**GitHub Flow template** (devBranch == mainBranch, topology = github-flow):

```markdown
# Branching Model — Standard

This project uses **GitHub Flow**: feature branches are cut from `<MAIN_BRANCH>`,
developed, then merged back via PR. `<MAIN_BRANCH>` is always in a deployable state;
merging a PR triggers deployment.

## Topology

| Branch | Purpose |
|---|---|
| `<MAIN_BRANCH>` | Always deployable — merging here triggers deployment |
| `feature/<domain>` | One branch per feature domain, cut from `<MAIN_BRANCH>` |
| `hotfix/<name>` | Urgent fixes, also cut from `<MAIN_BRANCH>` |

## Rules

- `<MAIN_BRANCH>` must always be deployable — never merge a branch with failing tests or incomplete features.
- Open a PR early for discussion, not only when the branch is ready to merge.
- Never push directly to `<MAIN_BRANCH>` — it is PR-only.
- Use Conventional Commits prefixes: `feat:`, `fix:`, `chore:`, `docs:`, `refactor:`, `test:`.
- Delete feature branches after merging.
```

**Trunk-based template** (devBranch == mainBranch, topology = trunk-based):

```markdown
# Branching Model — Standard

This project uses **trunk-based development**: very short-lived feature branches are
cut from `<MAIN_BRANCH>` and merged back frequently. Incomplete work is hidden behind
feature flags rather than kept in long-lived branches.

## Topology

| Branch | Purpose |
|---|---|
| `<MAIN_BRANCH>` | Trunk — all feature PRs target this branch |
| `feature/<domain>` | Short-lived branch, cut from `<MAIN_BRANCH>` — merge within a day or two |
| `hotfix/<name>` | Urgent fixes, also cut from `<MAIN_BRANCH>` |

## Rules

- Never push directly to `<MAIN_BRANCH>` — it is PR-only.
- Keep feature branches short-lived (hours to a couple of days); use feature flags for incomplete work.
- Every commit to `<MAIN_BRANCH>` must leave the build and tests green.
- Use Conventional Commits prefixes: `feat:`, `fix:`, `chore:`, `docs:`, `refactor:`, `test:`.
- Delete feature branches after merging.
```

---

### 8b. Code style standard

```bash
mkdir -p <STANDARDS_DIR>/code-style
```

Write `<STANDARDS_DIR>/code-style/design.md` using the linting tools detected in Steps 2–3. Include only the sections relevant to the detected stacks. Do not include commands — those live in skills.

**Python section** (include if Python stack detected):

```markdown
## Python

- Linter: **ruff**. Configuration in `pyproject.toml` under `[tool.ruff]`.
  <!-- Replace with flake8 / pylint if ruff was not detected -->
- All public functions and classes must have type annotations.
- Docstrings for public APIs only; inline comments for non-obvious invariants only.
- Maximum line length: 88 characters (ruff default).
```

**TypeScript / React section** (include if JS/TS stack detected):

```markdown
## TypeScript / React

- Linter: **ESLint**. Configuration in `eslint.config.*` or `.eslintrc.*`.
  <!-- Add Prettier note if detected in devDependencies -->
- TypeScript strict mode must remain enabled.
- Prefer named exports over default exports.
- One component per file; filename matches the component name in PascalCase.
```

**General section** (always include):

```markdown
## General

- No commented-out code committed to the repository.
- No TODO / FIXME comments — open an issue instead.
- PR descriptions must reference the relevant spec domain.
```

---

### 8c. Docs index

```bash
mkdir -p <DOCS_ROOT>
```

Write `<DOCS_ROOT>/INDEX.md` with the Standards section pre-populated from the standards just created:

```markdown
# Documentation Index

## Standards

| Standard | Description |
|---|---|
| [Branching model](standards/branching/design.md) | Branch topology and commit conventions |
| [Code style](standards/code-style/design.md) | Linting tools and coding conventions |

## Specs

| Domain | Status | Summary |
|---|---|---|

## Decisions

| ADR | Status | Summary |
|---|---|---|
```

If `<ADR_DIR>` already holds ADRs, add one Decisions row per file: link it, and take Status and Summary from the file (its title when it has no summary line).

---

### 8d. Decisions directory

Skip this when `<ADR_DIR>` already exists. Otherwise:

```bash
mkdir -p <ADR_DIR>
touch <ADR_DIR>/.gitkeep
```

---

### 8e. AGENTS.md

Preserve an existing `AGENTS.md`, including the flat installer's routing map and any project
rules. Merge only missing navigation for the confirmed documentation and installed skills;
never replace the whole file. If absent, write the routing map below. For flat installations
use `/sdd-ship`, `/sdd-spec`, etc.; in Codex also show `$sdd-ship` or `/skills`. Plugin installations keep
the `/sdd:` namespace. Canonical role instructions remain in the installed `agents/` Markdown,
with skill discovery through `.agents/skills`; onboarding creates no Codex agent copies.

```markdown
## Standards

| Topic | Document |
|---|---|
| Branching model | `<STANDARDS_DIR>/branching/design.md` |
| Code style | `<STANDARDS_DIR>/code-style/design.md` |

## Skill routing

| Task type | Skill |
|---|---|
| Any code change | `/sdd:ship` |
| Review a PR | `/sdd:review-pr` |
| Review the local change before it goes public | `/sdd:review-diff` |
| Triage a large PR before reviewing it | `/sdd:triage-pr` |
| Play with the running app, find and fix bugs | `/sdd:qa-explore` |
| Deep bug hunt over an area, report then fixes in one PR | `/sdd:bug-hunt` |
| Make a prototype production-ready, with before/after evidence | `/sdd:productionize` |
| Migrate to a new framework, library, API or format in revertable waves | `/sdd:migrate` |
| Turn a correction into a check that fails, or recall repeated corrections | `/sdd:codify` |
| Start and drive the running app with one verify command and a feature map | `/sdd:verify-kit` |
```

---

### 8f. Pull request template

If a file already exists at `pullRequest.template` (the path confirmed in Step 6), leave it as it is: the existing template stays the source of truth.

Otherwise write the template below to that path. The host pre-fills the GitHub and GitLab paths for people, and `/sdd:create-pr` and the publisher read the configured path, so every PR or MR in the repo has one shape.

````markdown
## Summary

<!-- One or two sentences a reviewer can read on their own: what changes and why.
     Lead with the outcome, not the files. Title: `type(scope): description`, written for a reader. -->

**Before:** <!-- what a user or developer sees today -->

**After:** <!-- what they see once this merges; screenshots go here for UI changes -->

## Risk

**Tier:** <low | medium | high>: <one-line reason>
**How to undo:** <revert this PR | turn off <flag> | <migration down step>>
**Written by:** <agent (prompted by <person>) | person | both>

## Changes

<!-- Grouped by area, a few bullets each; add task ids when there is a spec (e.g. "Data model (T1–T2)").
     Delete this section for a small PR where the diff says it all. -->

### Area

-

## Not in this PR

<!-- Optional: what is deliberately left out or deferred, and where it goes next. Delete if nothing. -->

## Testing

<!-- What you ran and what happened. Leave a box unchecked only with a reason. -->

- [ ] Unit tests:
- [ ] Lint / typecheck:
- [ ] Build:
- [ ] Manual / QA:

## Verification

<!-- The readiness table (`gate-readiness.py --md`), then the output of `ledger.py render`. Paste both unchanged; rebuild both on every push. -->

## Review notes

<!-- Where to start reading, the risky parts, anything you are unsure about. -->

## Deploy notes

<!-- Optional: migrations, env or config changes, breaking changes, rollout order. Delete if nothing. -->

## Related

<!-- Closes #N, the spec or ADR, PRs this builds on or overlaps with (and how to resolve the overlap). -->
````

---

## Step 9: Commit

Check whether the repo has any commits:

```bash
git log --oneline -1 2>/dev/null || echo NO_COMMITS
```

Determine which sdd-related files exist and are untracked or modified. Substitute `<DOCS_ROOT>` with the actual resolved path (from `docs.root` in the confirmed config, defaulting to `docs`), `<ADR_DIR>` with `docs.adrDir` (defaulting to `<DOCS_ROOT>/decisions`), `<STANDARDS_DIR>` with `docs.standardsDir` (defaulting to `<DOCS_ROOT>/standards`), and `<PR_TEMPLATE_PATH>` with `pullRequest.template` from the confirmed config before running:

```bash
git status --short \
  .claude/sdd/config.json \
  .claude/settings.json \
  AGENTS.md \
  <PR_TEMPLATE_PATH> \
  <DOCS_ROOT>/INDEX.md \
  <ADR_DIR>/.gitkeep \
  <STANDARDS_DIR>/branching/design.md \
  <STANDARDS_DIR>/code-style/design.md \
  2>/dev/null
```

Stage only files that appear in that output, then commit:

- **NO_COMMITS** (fresh repo): commit message `chore: install sdd-harness plugin`
- **Has commits**: commit message `chore: initialise sdd-harness — config and docs scaffold`

Report the commit hash. Suggest `/sdd:ship <feature>` as the next step.

## Step 10: Readiness

Print the readiness table for the default profile at the end, so the person sees which gates will run
and which keys turn the others on:

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-readiness.py --profile <default>
```

`<default>` is `pipeline.profile` from the confirmed config, else `standard`. Show the output as it is.
Each WARN line names the key to set. Do not change the config to clear a WARN here.
