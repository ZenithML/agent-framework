# Plugins

This repository ships six Claude Code plugins. `.claude-plugin/marketplace.json` at the repo
root lists them all, so **the repository is itself the marketplace** (`sdd-harness`).

## sdd: the spec-driven pipeline

**spec → plan → implement → QA → publish**, with critic gates built into each stage and a TDD
loop for implementation.

```
plugins/sdd/
  .claude-plugin/plugin.json   — plugin manifest
  skills/<name>/SKILL.md        — 23 skills (invoked as /sdd:<name> as a plugin, /sdd-<name> in a flat install)
  agents/<name>.md              — 7 agents (planner, critic, executor,
                                  tester, publisher, archivist, qa-engineer)
  hooks/                        — SessionStart hook (remote/web setup, config-driven)
  templates/docs/               — canonical requirements/design/tasks/ADR templates
  standards/                    — harness, doc-structure, branching-model, agent-pipeline,
                                  ship-runbook, refactoring
  scripts/                      — gate-design, gate-review, gate-readiness, gate-tests,
                                  evidence, proof, ledger, escapes (python3 stdlib)
  config/                       — config.schema.json + example configs (npm, python)
```

| Pipeline | Git / PR | Maintenance |
|---|---|---|
| `ship` (entry point) | `create-pr` | `sdd-init` (onboarding) |
| `spec` · `plan` · `tasks` | `fix-pr` | `audit` |
| `implement` · `critique` · `qa` · `qa-explore` · `bug-hunt` · `productionize` · `migrate` · `codify` · `verify-kit` | `review-pr` · `review-diff` · `triage-pr` | `lint-harness` |
| `publish` · `prepare-docs` | `branching-model` | `test` |

> A flat install (`scripts/install-skills.sh`) prefixes every skill with its plugin name, so
> `ship` is `/sdd-ship` there (`/sdd:ship` as a plugin) and game-art's `frames` is `/game-art-frames`.

> Repository-specific release skills and release/CI-automation layers (tag-release,
> prepare-release, back-merge, version bumping) are **intentionally excluded**. They are too
> tied to each repository's GitHub Actions workflows, so each consuming repo owns its release
> workflow.

`/sdd:qa` dispatches the sealed `tester`: one task's QA
Scenarios, no file-read tool and an instruction not to read source (its `Bash` could), report-only. `/sdd:qa-explore <feature-or-flow> [--report-only]`
dispatches `qa-engineer` to play with the running app like a human tester (a browser for web
apps, the shell for CLI and TUI apps), and for each bug that reproduces it lands a failing
regression test, a minimal fix and proof the test bites. UX friction is reported, not changed.

`/sdd:ship` runs the same agent once per feature by default, after every task passes QA and before
publish (`"pipeline": {"explore": true}` is the default in `config.schema.json`). Pass
`/sdd:ship <feature> --no-explore` to skip it for one run, or set `"pipeline": {"explore": false}`
in `.claude/sdd/config.json` (`--explore` turns it back on for one run).

`/sdd:create-pr` verifies the change before it pushes: the self-review (reused while it is still
current), the checks in `evidence.py`, and a run of the change, with three fix rounds shared
across them. `--no-verify <reason>` skips it and records the reason in Testing.

`/sdd:bug-hunt <area | --all> [--report-only] [--autonomous]` goes deeper over a whole area: the
critic reads all of its code for bugs (`bugs` context, read-only), `qa-engineer` uses it in the
running app in report-only mode, and both are merged into one prioritised report under
`.review/bug-hunt/`. After you approve the list (or unattended with `--autonomous`, for
scheduled runs), `qa-engineer --fix-list` fixes each bug test-first, the critic checks the fixes,
and one PR is opened.

`/sdd:productionize <area | --all>` takes a prototype to production quality with evidence. It
snapshots the area's checks (`scripts/evidence.py`), scores it against a ten-item
production-readiness rubric with file-level evidence, and after you approve the gaps runs a
`/sdd:ship` pipeline whose tasks are labelled `[characterize]` (pin current behaviour first),
`[tidy]` (structure only, tests read-only) and `[change]` (behaviour, test first). A final
snapshot is compared with the baseline, and a regression blocks the PR.

`/sdd:migrate <from> <to>` moves code to a new framework, library, API or format. It
inventories every use of the old thing, picks a pattern (codemod waves, branch by abstraction,
strangler fig, expand and contract, parallel run), pins behaviour, pilots one slice, then
migrates in waves that are each one revertable commit, checked against the baseline. Both
skills follow [`plugins/sdd/standards/refactoring.md`](../plugins/sdd/standards/refactoring.md),
and their PRs carry a before/after evidence table. `evidence.py` reads the optional
`commands.typecheck`, `commands.coverage` and `commands.bench` keys.

`/sdd:codify "<correction>"` turns a correction into the strongest check the project can run. It
states the rule, counts the current violations, walks the layers from `structure` to `prose` and
writes one line for each stronger layer it rejects. Then it plants a violation to show the check
fails, removes the plant to show the check passes, and ships the change. Existing violations are
baselined and listed as follow-up cleanup. `--recall` scans past Claude Code and Codex sessions for
corrections that repeat across sessions, and waits for you to pick which ones to codify. Nothing is
installed without your yes.

`/sdd:verify-kit [--refresh]` writes a feature map (`.claude/verify/feature-map.md`, with the columns
Feature, Reach, Drive and Code) and a verify command (`.claude/verify/verify`) that starts and drives
the running app with `up`, `down`, `open`, `shot` and `run`. `shot` records each capture with
`proof.py add`. `--refresh` updates only the rows the branch changed.

`proof.py` records the proof each QA scenario needs under `.review/proof/` and checks it. It
runs on python3 with the standard library only.

The verification-integrity scripts make a run's gates visible and checkable, and all of them are
single standard-library files:

- `detect.py` finds the repository's commands, its linter and the sensitive files in a change; `evidence.py lint`
  runs the linter on the parts the change touches and counts only new problems. `evidence.py tests` runs the tests
  that the change affects when CI tests pull requests, else all of them.
- `gate-readiness.py` reports which gates run, skip or warn for the config and the profile
  (`--md` prints the table). It runs first, as Stage 0 of the ship runbook and in `sdd-init`.
- `gate-tests.py` has three checks on the test gates. `ran` fails when a new test file did not run
  and pass on its own. `known` validates
  `.claude/sdd/known-failures.json` and tolerates only named, unexpired failures. `readonly` fails
  when committed tests lost or changed lines, or were deleted, renamed or skipped, after the task's tests
  commit; `--all-tests` covers the tests that were there before the task too. Changes merged in from
  the main branch do not count.
- `effort.py` sets how much a ship run does (`start`), counts fix rounds and active minutes (`spend`,
  `stage`), records what each review pass found (`found`), and renders the cost per stage (`render`).
- `ledger.py` records each stage's result with the commit it ran on (`record`), renders the
  Verification section of the PR body (`render`), and checks the latest result per stage against
  the profile in CI (`check`). The record lives in `.review/ledger.json`, which is not committed.
- `escapes.py` traces each fix commit to the commits whose lines it changed, and reports each
  origin's PR, age and whether it touched a spec. `/sdd:codify --escapes [--since N]` reads that
  report.

The CI step that runs `ledger.py check` on each pull request, and the keys these scripts read, are
in [Configuration](advanced-configuration.md#verification-integrity).

How the stages hand off to each other is in
[`plugins/sdd/standards/agent-pipeline.md`](../plugins/sdd/standards/agent-pipeline.md). The
rules for writing skills and agents are in
[`plugins/sdd/standards/harness.md`](../plugins/sdd/standards/harness.md).

## game-art: game art and verification for perceptual work (formerly render)

For domains where a failure is something you *see* rather than something that throws.

```
plugins/game-art/
  .claude-plugin/plugin.json   — plugin manifest
  skills/<name>/SKILL.md        — 12 slash commands (invoked as /game-art:<name>)
  skills/director/scripts/      — game_art.py, the one command the art skills run
  standards/                    — agent-graphics, art, digital-content-generation, verification
```

An agent working on a visual domain with no way to see its output is guessing, and the human
becomes the only sensor in the system. This plugin is the method for fixing that. It gives the
agent a **capture endpoint**, a **named observation set**, **numeric proxies** cheap enough to
gate CI, and a **symptom-keyed traps table**, alongside **digital content generation (DCG)** for
code-driven rigged 3D models and procedural audio.

| Skill | Does |
|---|---|
| `/game-art:director` | Turn a game idea into an art direction file and an asset list, make one finished asset of each kind first, then the rest; PC and VR |
| `/game-art:model-3d` | Build a rigged, textured GLB in Blender with pinned upstream skills, with LODs, a VR version and a triangle budget check; its clips are measured (frozen, loop jump, sliding and sinking feet) and their poses rendered |
| `/game-art:draw-2d` | Sprites, icons, textures, concept images and UI art as SVG, a pixel grid or a painted image, checked before use |
| `/game-art:level` | A walkable 3D level: two or three layouts, map data whose routes are checked, a preview to walk in a browser, then the finished level with a walk check |
| `/game-art:scene-look` | Materials, light and shadow for a 3D level: checked material sets, two or three looks rendered side by side to choose from, two colours to match in any engine, and light baked into the model for VR |
| `/game-art:art-review` | Look at one picture and name what is missing: at most three changes, each with its term, the setting that exists and who makes it; the brightness is measured with `squint` when `uv` is there; nothing changes before the user's pick |
| `/game-art:pixel-character` | A pixel character that walks, runs or idles in 32 to 128 px cells: one picture and one direction first, then a transparent sheet on an exact grid |
| `/game-art:game-art-init` | Build the apparatus: determinism, capture, the named set, budgets. Run once, **before** any perceptual work. `--connect` connects the art skills to the repository's pipeline |
| `/game-art:frames` | Re-shoot the set, read every image, report against the look contract |
| `/game-art:tune` | Change one theme value against the set: baseline, vary, compare, keep the winner with the frames as evidence |
| `/game-art:trap` | Record a bug that threw nothing, keyed by its symptom, in the same change that fixes it |
| `/game-art:dcg` | Generate, rig, animate, or optimize code-driven 3D assets (GLTF, skeletal armatures, animation tracks) and procedural Web Audio |

It also carries the **harness / engine / theme** layering rule and its three falsifiable
boundary tests (swap, transplant, and a grep for colour literals in the engine), plus code-driven 3D asset generation rules. See
[`plugins/game-art/standards/agent-graphics.md`](../plugins/game-art/standards/agent-graphics.md) and
[`plugins/game-art/standards/digital-content-generation.md`](../plugins/game-art/standards/digital-content-generation.md).

**Worlds.** `/game-art:director` asks first whether the game is `3D`, `2D` or `pixel characters in a 3D world`, and writes that as the first section of `ART.md`. The world decides the kinds of asset that are planned: models, levels and their looks in 3D, pixel characters and sprites in 2D, both in a mixed world. A 2D world with a VR version is not supported.

**Connecting to a pipeline.** `/game-art:game-art-init --connect` shows a standard,
`game-art.md`, and writes it into the repository's standards folder after a yes. A pipeline that
follows `## Stage rules` then lists the art a feature needs, plans one task per asset with its check,
and shows pictures in the pull request. Delete the file to disconnect.

**What the three art skills need.** macOS or Linux and Python 3.9 or newer. `uv` runs the pinned
2D tools; `git` fetches the Blender skill sets; characters and creatures need Blender 5.2 or
newer (simple props can be made with the `bpy` package through `uv`); levels need Node.js 18 or newer;
pictures of a look and baked light need Blender or the `bpy` package; free textures come from Poly Haven without an account; painted images need your
own Antigravity (`agy`) sign-in, and `pixel --subject` a Claude sign-in. No provider API key is
used and no paid route is started. `game_art.py doctor` says which of these work. Upstream projects,
licences and pinned commits are in
[`plugins/game-art/standards/art.md`](../plugins/game-art/standards/art.md).

> The plugin ships no engine and no rendering library. It ships skills, standards and one
> standard-library script that checks GLB files and starts upstream tools at pinned commits; their
> code is fetched on your machine, not copied here. An engine is a per-project or per-org package,
> because it has a different consumer and a different release cadence.

## ui-design: one DESIGN.md that every screen follows

For any web app, game or not. It needs no other plugin.

```
plugins/ui-design/
  .claude-plugin/plugin.json   — plugin manifest
  skills/<name>/SKILL.md        — 3 slash commands (invoked as /ui-design:<name>)
  skills/system/scripts/        — ui_design.py: lint, drift, svg
  skills/look/scripts/          — shoot.mjs: pictures of real pages
```

| Skill | Does |
|---|---|
| `/ui-design:system` | Write `DESIGN.md` from the app's theme, or from a short talk when there is no app; an existing file is not rewritten |
| `/ui-design:icons` | Draw an SVG icon set with one grid, stroke and corner style, check it and look at it |
| `/ui-design:look` | Take pictures of real pages at desktop and phone width, light and dark, read them and report |

The format of `DESIGN.md` and its linter are Google's
[DESIGN.md](https://github.com/google-labs-code/design.md) (Apache-2.0, alpha). The linter runs at
a pinned version through `npx`; nothing is copied.

It needs Python 3.9 or newer and Node 18 or later. Pictures also need Playwright and its browser,
or an installed Chrome. Nothing is installed for you. No key or service is needed beyond your
agent's own sign-in. Painted images, pixel art and 3D are not part of this plugin.

## ci-runner: GitHub Actions on your own machine

A shell command first and a plugin second, so it works without Claude Code: `ci-runner install`
registers a self-hosted runner for a repository (or an organization) as a systemd service on
Linux or a launchd agent on macOS, `ci-runner workflow` writes a `select-runner.yml` reusable
workflow, and `ci-runner on` / `off` turn the runner on or off with repository variables. On sends
jobs to your machine when it is online and to GitHub-hosted runners when it is not.
`ci-runner scale N` sets how many instances (parallel jobs) the machine runs, `--cpu`/`--memory`
and `ci-runner limits` cap all of them together on Linux (one systemd slice), and
`ci-runner check` lists what a repo's workflows still need before they can run there. Generalised
from ZenithML/zenith's `self-hosted-runner/` scripts.

```
plugins/ci-runner/
  .claude-plugin/plugin.json   — plugin manifest
  scripts/ci-runner             — the command (bash 3.2 safe)
  install.sh                    — links scripts/ci-runner into ~/.local/bin
  templates/select-runner.yml   — the reusable workflow `ci-runner workflow` writes
  skills/setup/SKILL.md         — /ci-runner:setup, the order to run it in
```

| Skill | Does |
|---|---|
| `/ci-runner:setup` | Install the runner (dedicated account recommended), wire the workflows, then turn it on |

Self-hosted runners are for private repositories only. The plugin's
[README](../plugins/ci-runner/README.md) has the quick start, the on/off modes, choosing the
account, scaling, resource caps, the workflow check, how to make jobs runner-safe, and
troubleshooting.

## learn: learning with an AI tutor

A tutor that tracks what the learner actually knows. One learner model records graded
evidence and replays it into mastery, FSRS review schedules and a frontier of what to learn
next; the skills set goals, place the learner, plan sessions, tutor with a hint ladder and
grade against objective checks. See [`plugins/learn/README.md`](../plugins/learn/README.md).

```
plugins/learn/
  .claude-plugin/plugin.json   — plugin manifest
  skills/<name>/SKILL.md        — learn, learn-goal, learn-diagnose, learn-session, learn-eval
  scripts/                      — learn.py command line, learner model, FSRS, graders, log generator
  packs/<pack>/pack.json        — subject packs: concepts, prerequisites, items
  standards/                    — learner-model and tutoring standards
```

The first pack, `soc-foundations`, teaches cyber resilience (SOC, SIEM, NDR) on synthetic,
labelled logs. Detections are graded by running them: SQL directly in SQLite, Sigma rules
after conversion with pySigma's SQLite backend.

## bench: benchmarks for coding agents

Benchmark a plain agent against `/sdd:ship` profiles on your organization's own tasks and on
public datasets, with one task format for all of them. This release covers the format, the
converters from SWE-bench-schema and FeatBench data, and `validate`, which checks that each
task's hidden tests fail before and pass after its reference patch. Running agents and scoring
come later. Opt-in: the flat installer does not copy it. See
[`plugins/bench/README.md`](../plugins/bench/README.md).

From 0.2.0, `sdd-bench retro` reads the merged pull requests of one GitHub repository and reports,
per workflow recorded in their run-ledger line (`/sdd:ship` profile or none), the time to merge, red
CI, follow-up fixes and reverts. It is observational: it shows where to look, not what caused what.

From 0.3.0, `sdd-bench mine` turns the merged pull requests of one repository into candidate tasks: each
gets a base commit, its hidden tests, its reference patch and a drafted prompt, and a Markdown review sheet
lets a person approve, reject and edit each prompt. `sdd-bench curate` then keeps the approved candidates
that `validate` found valid. Neither command makes a network request; see the org dataset section of the
README.

From 0.4.0, `sdd-bench retro gates` reports, over the merged pull requests of several repositories, what
each gate of `/sdd:ship` cost and found, and `sdd-bench retro skills` counts skill uses in session logs.
The `/bench:harness-review` skill turns those numbers into ranked actions (fix, keep, scale, cut, watch)
with evidence and follows up earlier ones. It changes nothing in the harness.

```
plugins/bench/
  .claude-plugin/plugin.json   — plugin manifest
  README.md                     — the task format, every command, adapters, trust notes
  scripts/sdd-bench             — the command (python3 standard library)
  scripts/bench/                — task format, CLI, adapter registry, validate; retro: clock (SDD_BENCH_NOW),
                                  prsfmt (prs@1 file), ledger_group, ghcollect (gh api), followups (escapes.py
                                  and reverts), retro (report rows and Markdown/JSON); mine.py (candidate tasks),
                                  prompt.py (drafted prompts), testfiles.py (test and doc files), gitrepo.py
                                  (read-only git), review.py (the review sheet), curate.py (the final task file);
                                  records.py (ledger and cost lines), gates.py (numbers and signals per
                                  gate), skilluse.py (skill uses in logs)
  scripts/adapters/             — jsonl, swebench, featbench (one module per format)
  skills/harness-review/        — /bench:harness-review: SKILL.md and its evaluations
```
