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

`docs.root` also feeds the installer's short-lived ignore pattern: the managed block ignores
`<docs.root>/specs/*/tasks.md`. Change `docs.root`, then re-run the installer so the block matches.
See [Short-lived files stay out of git](installation.md#short-lived-files-stay-out-of-git).

### Exploratory QA in `/sdd:ship`

On by default (at `standard` effort, only when a UI or a command changed). A `/sdd:ship` run ends with an exploratory QA pass by the
`qa-engineer` (bugs fixed test-first, friction listed in the PR). To turn it off by default for a repo, set:

```json
"pipeline": { "explore": false }
```

`/sdd:ship --explore` or `--no-explore` overrides the setting for one run.

### Effort in `/sdd:ship`

One setting moves a run between a small fix, an ordinary feature and a risky change:

| Effort | Use for | Runs | Time limit |
|---|---|---|---|
| `light` | small fixes, UI tweaks, docs | the `fast` profile: change, tests, diff review, CI | 60 minutes |
| `standard` | ordinary features | short spec and design with one critic round, one critique and QA pass for up to 3 tasks, exploratory QA when a UI or a command changed | 180 minutes |
| `thorough` | several domains, hard to undo, sensitive files | longer docs, critique and QA per task, exploratory QA, a second reviewer | 360 minutes |

```json
"pipeline": { "effort": "auto", "lightMaxLines": 200 },
"review": { "sensitivePaths": ["src/auth/**", "db/migrations/**"] }
```

With `auto` (the default) the session picks a level for each change and says why in one line.
`/sdd:ship --effort light|standard|thorough` sets it for one run. Leave `pipeline.effort` on `auto` and
list your sensitive files: that is all most repositories need.

Two things raise a level that you did not set with a flag:

- **A sensitive file.** A change that touches `review.sensitivePaths` runs at `thorough`.
- **Size.** A `light` run whose change grows past `pipeline.lightMaxLines` (default 200, added plus removed)
  asks whether to go on at `standard`. In our own merged pull requests, larger changes needed a later fix
  about twice as often. With `--autonomous` it goes on at `standard`.

Both are checked again on the real change before the review. When you say "stay", the run stays and asks only
about something new. With a flag you get a note, not a question.

`effort.py` counts fix rounds and active minutes, so a run cannot argue its way past them. Time spent
waiting for you does not count. At the limit the run asks whether to go on; with `--autonomous` it finishes
the required stages without more fix rounds. The pull request gets a Cost table with minutes, fix rounds and,
when the host reports them, tokens per stage. Each review pass also records what it found, in a Found column.

### Pipeline profile in `/sdd:ship`

`/sdd:ship` always runs inline: the session that ran it follows the pipeline, writes the spec,
plan and PR, and spawns the critic, executor, tester and qa-engineer as separate agents with
scoped inputs. To run several missions at once, start one session or thread per mission in your
host (for example agent-anywhere); the pipeline does not orchestrate across missions.

The profile says which risk controls run. It follows from the effort, so set it only when the whole
repository needs `strict` (or `fast`). `standard` is the default, and writing it down changes nothing:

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

## Config and specs outside the repository

A host (a tool that runs agent sessions for you) can run the plugin on a repository that holds
neither its config nor its specs. It sets two environment variables for the session:

| Variable | Effect |
|---|---|
| `SDD_CONFIG` | Path of the config file, used in place of `.claude/sdd/config.json`. Give an absolute path; a relative one resolves like the default does in each script. `--config` still wins. Name the file `*.json`: the hook and the QA agents load it as JSON by that extension. `gate-boundaries.py` keeps `boundaries-baseline.json` beside it |
| `SDD_SPECS_DIR` | Folder that holds one directory per domain, in place of `<docs.root>/specs` |

Unset or empty, nothing changes. When `SDD_SPECS_DIR` is outside the repository, the pipeline does
not commit specs, does not add them to `docs/INDEX.md`, and describes the change in the pull request
without linking to them. `docs.root` keeps its meaning.

One limit: `scripts/escapes.py` ignores `SDD_SPECS_DIR` and looks only under `<docs.root>/specs/`.
With specs outside the repository they are never in a commit, so an origin's `spec` flag is always
"no".

Review findings and the run ledger are still written to `.review/` in the working tree. Add
`.review/` to `.git/info/exclude` so they stay out of git and the ledger sees a clean tree. Two
optional files are still read from the repository only: `.claude/sdd/known-failures.json` and
`.claude/sdd/review-triage.json`.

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

## Verification integrity

The pipeline records what ran on which commit in `.review/ledger.json`, and CI can check that
record. Three optional keys shape the test gates and the second reviewer; all three are in
[`config.schema.json`](../plugins/sdd/config/config.schema.json).

```json
"test": {
  "suiteList": "tests/suites.txt",
  "suiteExclude": ["e2e/**", "**/*.integration.test.ts"]
},
"review": {
  "secondOpinion": { "command": "your-reviewer --json", "name": "second-opinion", "timeout": 600 }
}
```

- `test.suiteList` is a repo-relative path to the file that lists the suites your test command
  runs. The file is a JSON array of paths, or one path per line; blank lines and lines starting
  with `#` are ignored. `gate-tests.py listed` fails for each tracked test file that is neither in
  the list nor matched by `test.suiteExclude`, so a test file no command runs cannot pass. Unset,
  the check prints `SKIP`. Set it when `commands.testOne` is set: `gate-tests.py ran` then runs only the added
  files, and this list is what shows that the full command runs them too.
- `test.suiteExclude` lists globs (fnmatch, as for `test.filePattern`) for test files that the test
  command deliberately does not run, such as end-to-end or integration suites.
- `review.secondOpinion` runs a reviewer from another model family after `/sdd:review-diff`.
  `command` is a shell command that reads the review prompt on stdin and prints one JSON object with
  a `findings` list on stdout. `name` (default `second-opinion`) is written to each merged finding.
  `timeout` (default `600`, seconds) kills the command's process group; a timed-out run is skipped
  and its output is never merged. Unset, `scripts/second-opinion.py` reports `SKIPPED`.

### Known failures

A test that is red for a reason the current change does not own can be tolerated, but only by name,
with an owner and an expiry date. The entries live in `.claude/sdd/known-failures.json`, a JSON
array:

```json
[
  {
    "test": "applies the VAT rate once at checkout",
    "owner": "payments",
    "reason": "Rounding fix is tracked in #412",
    "expires": "2027-01-15"
  }
]
```

Every entry needs all four keys. `test` must equal the failing test's name exactly. `expires` is
`YYYY-MM-DD`, and an entry is valid through that day (UTC) and no longer after. `gate-tests.py known`
fails for an entry with a missing key, a malformed or expired date, and for any `--failing` name
that is not the `test` of a valid entry. Each tolerated failure is named with its owner and
`expires` in the PR's Testing section, and it is recorded in the ledger as `known-failures`.

### Consumer CI: the ledger check

`/sdd:create-pr` and the publisher write a Verification section into the PR body, with a
`sdd-ledger:v1` line that encodes the latest result of each stage and the commit it ran on. CI
re-checks that line against the pull request's head commit. A repository that installs the harness
as a flat copy adds this job; the script is `.claude/scripts/ledger.py`:

```yaml
on:
  pull_request:
    types: [opened, synchronize, reopened, edited]
jobs:
  ledger:
    # Only PRs opened by an SDD run carry a ledger; small fixes made without /sdd:ship do not.
    if: contains(github.event.pull_request.body, 'sdd-ledger:v1')
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0   # the ledger's commits must exist in the clone
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Verification ledger
        run: python3 .claude/scripts/ledger.py check --from-body "$GITHUB_EVENT_PATH" --head ${{ github.event.pull_request.head.sha }}
```

The job runs on `pull_request` with these four types, not the defaults. The check reads the PR body, and the
event payload carries the body as it was when the event fired. A push fires `synchronize`, and `create-pr`
rewrites the body before an update push, so the body names that push's HEAD. A body rewrite that is not a
push fires `edited`. The default types (`opened`, `synchronize`, `reopened`) leave out `edited`, so a body
rewrite alone would never be checked; list `edited` as shown.

The `if:` line skips the job for PRs whose body has no ledger line, such as a small fix or a docs
change made without `/sdd:ship` (a standalone `create-pr` records no `readiness`, so its ledger
could never pass the standard set). Drop the `if:` to require a ledger on every PR. The check makes
a skipped or stale gate visible and red; it does not stop an agent that leaves the ledger out.

A plugin install has no `.claude/scripts/` directory. Point the step at a copy of `ledger.py`; the
script is one standard-library file, so vendoring it is enough. `ledger.py check --help` lists the
flags (`--from-body`, `--head`, `--profile`, `--ledger`).

The job fails with one `FAIL:` line per stage, the first reason only:

| Message (printed as `FAIL: <stage>: <message>`) | Why | What to do |
|---|---|---|
| `no sdd-ledger line in the PR body` | The body was not written by the pipeline, or was edited by hand | Run `ledger.py render` and paste its output unchanged |
| `missing: no entry recorded` | A required stage was never recorded | Run that stage, or record it as `skipped` with a reason |
| `failed` or `failed (exit N)` | The stage ran and failed, or a run was refused (for example a `strict` readiness exit 1) | Fix the failure and rerun the stage |
| `ran with no exit code` | A `ran` entry has no exit code | Record the stage again with `--exit` |
| `skipped without a reason` | A `skipped` entry has no reason | Record the stage again with `--reason` |
| `recorded on a dirty tree` | The stage was recorded with uncommitted changes, so it is not tied to a commit | Commit, then record the stage again |
| `no commit recorded` | The entry has no commit | Record the stage again |
| `commit <sha> not found; fetch full history (fetch-depth: 0)` | The clone is shallow | Set `fetch-depth: 0` |
| `stale: recorded at <sha>, not an ancestor of <head>` | A per-task stage was recorded on a commit that is not in the head's history | Rerun the stage at the head commit |
| `stale: review is not fresh at <head>` | A per-task stage is fine, but `review` is not recorded at the head | Run the verification pass and record `review` at the head |
| `stale: recorded at <sha>, the change to <head> is not documentation-only` | Code changed after the stage ran | Rerun the stage at the head commit |
| `unknown status` | A hand-edited entry has a status other than `ran`, `skipped` or `failed` | Record the stage again |

Required stages come from the profile. `fast` needs `test` and `review`; `standard` adds `design`,
`tests-ran`, `tests-readonly`, `critique`, `qa`, `explore` and `proof`; `strict` adds `mutation`.
The profile is the stronger of the latest `readiness` entry's profile and `--profile`, so a run
declared `strict` is never checked as `fast`. A ledger with no `readiness` entry and no `--profile`
fails on `readiness` itself, so leaving the profile out cannot pass.

Per-task stages (`tests-ran`, `critique`, `qa`, `explore`) ran on each task's commit, before later
tasks and fix commits. They stay fresh when their commit is an ancestor of the head, as long as
`review` is itself fresh at the head, because `review` reads the whole final diff.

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
