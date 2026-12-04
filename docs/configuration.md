# Configuration

Both plugins are stack-agnostic. Project-specific commands and paths come from a small
`.claude/sdd/config.json` in each consuming repo rather than being hardcoded.

## What `sdd-init` sets up

The `sdd-init` skill does four things:
1. detects your tech stack from `package.json`, `pyproject.toml` and `setup.py`, including
   monorepo layouts
2. shows you the resulting config for confirmation
3. writes `.claude/sdd/config.json`
4. commits the following docs scaffold, plus a pull request template (see below):

```
AGENTS.md                              — routing map: standards + skill routing table
docs/
  INDEX.md                             — master index (Standards section pre-populated)
  standards/
    branching/design.md                — branch topology, naming rules, commit conventions
    code-style/design.md               — linting tools and coding conventions
  specs/<domain>/                      — created by /sdd:ship as features are developed
  decisions/                           — architectural decision records (or your existing ADR folder, see below)
```

**Standards are stubs to grow into.** `sdd-init` fills in what it can detect: the branching
topology (see [Branching](branching.md)), branch names, and linting tools (ruff, ESLint,
Prettier). The team then adds project-specific rules, such as type annotation policy, component
conventions and performance budgets.

Standards contain rules in plain language for both humans and agents. They do not contain
implementation commands. Those live in skills, which read `.claude/sdd/config.json` for the real
toolchain specifics.

Templates for requirements, design, tasks and ADRs ship with the harness and the pipeline uses
them automatically. They live at `.claude/templates/docs/` for a flat install, or
`${CLAUDE_PLUGIN_ROOT}/templates/docs/` for the plugin methods.

## Writing the config by hand

`sdd-init` covers the common case. If you need to write `.claude/sdd/config.json` by hand, for
CI-only setup or an unusual toolchain, the full schema is
[`plugins/sdd/config/config.schema.json`](../plugins/sdd/config/config.schema.json). Example
configs:

- [`config.example.npm.json`](../plugins/sdd/config/config.example.npm.json): React / Node
- [`config.example.python.json`](../plugins/sdd/config/config.example.python.json): Python / FastAPI

Every field is optional. Without the file, skills auto-detect commands from manifests and
default branches to `main`.

### How placeholders resolve

Skills use placeholders that map to config keys:

| Placeholder | Config key |
|---|---|
| `<INSTALL_CMD>` | `commands.install` |
| `<TEST_CMD>` / `<TEST_CMD> <test-file>` | `commands.test` / `commands.testOne` |
| `<LINT_CMD>` · `<BUILD_CMD>` | `commands.lint` · `commands.build` |
| `<DEV_CMD>` · `<DEV_HOST_CMD>` | `commands.dev` · `commands.devHost` |
| `<SHOOT_CMD>` | `commands.shoot` |
| `<VERIFY_CMD>` | `commands.verify` |
| `<SOURCE_DIR>` | `source.dir` |
| `<ADR_DIR>` | `docs.adrDir` (default `<docs.root>/decisions`) |
| `<MAIN_BRANCH>` · `<DEV_BRANCH>` | `branching.mainBranch` · `branching.devBranch` |
| `<feature-branch>` | `branching.featurePrefix` + `<domain>` |
| dev URL | `devServer.url` (default `http://localhost:3000`) |

### Exploratory QA in `/sdd:ship`

On by default. Every `/sdd:ship` run ends with an exploratory QA pass by the
`qa-engineer` (bugs fixed test-first, friction listed in the PR). To turn it off by default for a repo, set:

```json
"pipeline": { "explore": false }
```

`/sdd:ship --explore` or `--no-explore` overrides the setting for one run.

### Pipeline profile in `/sdd:ship`

`/sdd:ship` always runs inline: the session that ran it follows the pipeline, writes the spec,
plan and PR, and spawns the critic, executor, tester and qa-engineer as separate agents with
scoped inputs. To run several missions at once, start one session or thread per mission in your
host (for example agent-anywhere); the pipeline does not orchestrate across missions.

How much of the pipeline runs depends on the risk of the change:

| Profile | Runs | Use for |
|---|---|---|
| `fast` | existing tests, `/sdd:review-diff` (proof of bug on high findings), CI | small bugfixes, UI tweaks, docs |
| `standard` (default) | spec and design with critic, tests, exploratory QA, `/sdd:review-diff` | ordinary features and fixes |
| `strict` | full Failure Modes & Degradation Matrix, critic, Prosecutor/Defender tests, mutation gate, exploratory QA, `/sdd:review-diff` | payments, auth, data loss, concurrency |

```json
"pipeline": { "profile": "strict" }
```

`/sdd:ship --profile fast|standard|strict` overrides the setting for one run. Two mechanical
gate scripts back the profiles and run in any harness: `plugins/sdd/scripts/gate-design.py`
(design.md matrix and BDD mapping) and `plugins/sdd/scripts/gate-review.py` (`.review/findings.json`
rules); see the ship runbook.

### Test credentials for exploratory QA

`/sdd:qa-explore` signs in to protected areas only with credentials from environment variables.
Name the variables, never the values, in `devServer.credentialEnv`:

```json
"devServer": {
  "url": "http://localhost:3000",
  "credentialEnv": { "username": "QA_USER", "password": "QA_PASSWORD" }
}
```

You can also name them in the invocation. When none are named or set, the agent tests only the
public surface and reports the protected area as not tested.

## ADR directory

The pipeline writes cross-cutting architectural decision records to `docs/decisions/` by default.
A repo that already keeps ADRs somewhere else points the harness at that folder:

```json
"docs": { "adrDir": "docs/adr" }
```

The path is relative to the repo root. `sdd-init` looks for an existing ADR folder (an adr-tools
`.adr-dir` file, or a folder such as `docs/adr/` or `doc/architecture/decisions/` with Markdown
files in it), proposes it, and asks when it finds more than one. New ADRs follow the naming the
existing files use. On a repo that already has `.claude/sdd/config.json`, run `sdd-init` and
choose "add missing keys" to add `docs.adrDir` without rewriting the rest.

## Pre-PR verification

`/sdd:create-pr` verifies the change before it pushes (its Step 2): a self-review, the checks
recorded by `scripts/evidence.py`, and one run of the change as a user would. Two optional keys
shape it:

```json
"commands": { "verify": "npm run e2e" },
"review": { "sensitivePaths": ["src/auth/**", "db/migrations/**"] }
```

- `commands.verify` (`<VERIFY_CMD>`) runs the change end to end, such as an e2e suite or a smoke
  script. It is recorded as the `verify` check. Unset, it is reported as skipped, never as passed.
- `review.sensitivePaths` lists glob patterns (`fnmatch`; `**` crosses directories). A PR that
  changes a matching file gets Risk tier `high` in its description.

The self-review has its own two passes; three fix rounds are shared across the checks and the run. A red check is not
pushed unless you say so. `/sdd:create-pr --no-verify "<reason>"` skips the step and records the
reason in Testing.

## Pull request template

`/sdd:create-pr` and the publisher fill one description template, so PRs opened by the pipeline
look the same as PRs people open by hand. Point `pullRequest.template` at it:

```json
"pullRequest": { "template": ".gitlab/merge_request_templates/Default.md" }
```

Any path works, so this is not tied to one code host. Use the path your host pre-fills for
people: `.github/pull_request_template.md` on GitHub, `.gitlab/merge_request_templates/Default.md`
on GitLab, or anything (such as `docs/pull_request_template.md`) elsewhere. Without the key,
skills look in those common locations, then fall back to a built-in default with the same
sections. `sdd-init` writes the template at the path for your remote and records the key.

## SessionStart hook for web and CI

The plugin ships a `SessionStart` hook (`hooks/hooks.json`) that runs automatically in
**remote sessions** (claude.ai/code and CI). It installs dependencies and runs the test suite,
driven by `.claude/sdd/config.json`. If a `GITHUB_PERSONAL_ACCESS_TOKEN` environment variable is
present, it also sets up the `gh` CLI; set the variable in your claude.ai project secrets or CI
environment.

The hook does nothing in local Claude Code sessions, so it is safe to leave enabled. Plugin
hooks load automatically once the plugin is enabled. The flat copy declares the hook in
`.claude/settings.json` for you.
