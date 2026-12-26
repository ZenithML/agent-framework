---
name: ship
description: >
  Use when a code change should run the whole pipeline end to end without stopping at each stage
  — a feature, fix or refactor described in one sentence. Runs inline in this session, scaled by
  --effort light, standard or thorough: spec, plan, implement, critique, QA, exploratory
  QA, diff review and publish. Does not trigger when the caller names a single stage (use that
  stage's own skill) or when no change is described yet.
---

Before every delegation, Read
the target role's `${CLAUDE_PLUGIN_ROOT}/agents/<role>.md` in full. In Codex, pass
that exact canonical role definition and only this stage's scoped inputs to a fresh native
subagent; do not assume a registered custom role. Resolve the target role's `tier`
by reading `${CLAUDE_PLUGIN_ROOT}/config/model-tiers.json`. For the active host provider
(`openai` in Codex), prefer the target role's optional `provider_defaults.<provider>`
override; otherwise use the catalog's `<tier>.<provider>` entry. Missing or malformed
catalogs and invalid tiers select `inherit`. An explicit invalid or unsupported override
also selects `inherit`, without trying the tier default.
Pass that model as the native `model` argument only when the host confirms support; missing mappings,
invalid tiers, unknown providers, deprecated models or unverifiable support use `inherit`
(the parent session model; omit the Codex model override). If the host rejects the model,
retry once without the override, preserving the full role and scoped inputs. Do not
retry unrelated spawn failures as model errors. Log the role, tier, provider, selected
model and any fallback reason. Never translate Claude model labels across providers.
Read and apply the Cross-harness delegation
contract in `${CLAUDE_PLUGIN_ROOT}/standards/agent-pipeline.md`.

When `$SDD_SPECS_DIR` or `$SDD_CONFIG` is set, pass the resolved paths to the agent; they replace
`docs/specs/` and `.claude/sdd/config.json` (`${CLAUDE_PLUGIN_ROOT}/standards/doc-structure.md`,
*Config and specs outside the repository*).

**Usage:** `/sdd:ship <feature-description> [--effort light|standard|thorough] [--autonomous] [--explore | --no-explore] [--mutate] [--profile fast|standard|strict]`

The primary entry point for all code changes. The full (`standard`) pipeline:

```
spec → plan → gate-design → (implement → critique → qa) → [explore] → review-diff → publish
```

The procedure for every run is `${CLAUDE_PLUGIN_ROOT}/standards/ship-runbook.md`. Read it in full before the
first stage. This session follows it: there is no separate orchestrator agent. To work on several
features at once, start one session or thread per feature in your host (for example
agent-anywhere); each one runs `/sdd:ship` for its own change.

**Modes:**
- **interactive** (default): human approval gate after the spec, before design begins
- **autonomous** (`--autonomous`): no human gates; runs to completion

## Effort: the one dial

The first command of a run is `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/effort.py start`, as the runbook's **Effort**
section says: with the user's flags, or with your own `--pick` and a one-line reason when they gave none.

| Effort | Use for | Does | Time limit |
|---|---|---|---|
| `light` | small fixes, UI tweaks and docs, up to 200 changed lines | the `fast` profile: change, tests, diff review, CI | 60 minutes |
| `standard` | ordinary features and fixes | short spec and design with one critic round, one critique and QA pass for up to 3 tasks, exploratory QA when a UI or command changed | 180 minutes |
| `thorough` | several domains, hard to undo, or a file in `review.sensitivePaths` | longer docs, critique and QA per task, exploratory QA, second-opinion review | 360 minutes |

The run shows its level and why in one line, and the user can name another at any time. A file in
`review.sensitivePaths` raises it to `thorough`. After the code is written, `effort.py fit` checks the real change:
a `light` run that grew past the limit, or a sensitive file nobody expected, pauses and asks whether to go on
higher. Only a user's own flag stays below that, and the run then says so.

The script counts fix rounds and active minutes, not the session: ask it before every fix round, and at the
time limit ask the user whether to go on. The PR shows what each stage cost.

## Profiles: which risk controls run

The profile follows from the effort; a user names one only for `strict`. It comes from `--profile`, otherwise from the effort and `pipeline.profile` in
`.claude/sdd/config.json` (`$SDD_CONFIG` when set), otherwise it is `standard`; `effort.py start` prints it. `pipeline.profile: strict` or `fast` fixes an automatic pick; `standard` does not. An unknown value stops the run and asks the user.
Log `[Ship] Profile: <profile> (<flag | config | default | picked | raised>)`.

| Profile | Runs | Use for |
|---|---|---|
| `fast` | existing tests, review-diff (proof of bug), CI; no spec, design, critic or QA | small bugfixes, UI tweaks, docs |
| `standard` (default) | spec and design with critic, tests, exploratory QA, review-diff | ordinary features and fixes |
| `strict` | full Failure Modes & Degradation Matrix, critic, Prosecutor/Defender tests, mutation gate, exploratory QA, review-diff | payments, auth, data loss, concurrency |

The runbook's **Profiles** section has the per-stage table. Before Stage 1 the run checks readiness
with `gate-readiness.py`. Under `strict`, a `gate-readiness.py` exit 1 (an inert test or mutation gate) stops the run before Stage 1, and the user sets the key the output names. If a `fast` change turns out to need a
design decision (it touches an interface, data or auth), pause and ask the user whether to go on at
`standard` effort; do not escalate silently.

**Exploratory QA (`--explore`):** on in `standard` and `strict`, off in `fast`; `standard` effort
runs it only when a UI or a command a person runs changed. The
`qa-engineer` plays with the whole feature in the running app once, fixes the bugs it confirms
(each with a regression test, reviewed by the critic) and lists UX friction in the PR. `--explore`
or `--no-explore` overrides the profile for one run; `pipeline.explore` in `.claude/sdd/config.json`
overrides the profile default for a repo, and the flag overrides both.

**Mutation gate (`--mutate`):** on in `strict`, off otherwise. After a task's unit tests pass,
`commands.mutate` runs on the files changed since the base branch and every surviving mutant goes
back to the executor to be killed by a new test before critique (see Stage 3 of the runbook).
`--mutate` forces it on; `pipeline.mutate` sets the repo default; skipped with a warning when
`commands.mutate` is unset.

## How it runs

This session is the orchestrator. Follow the runbook stage by stage. Do the planning stages
(spec, plan, tasks) and publishing yourself, following `${CLAUDE_PLUGIN_ROOT}/agents/planner.md` and
`${CLAUDE_PLUGIN_ROOT}/agents/publisher.md` as the runbook says. Spawn `critic`, `executor`, `tester` and
`qa-engineer` (when explore is on) as separate agents with exactly the scoped inputs the runbook
lists, under the delegation contract above. This session
writes no product code or tests: implementation comes only from the executor, verdicts only from the
critic and tester. It may write the spec and design, the local tasks.md (never committed), create issues, open the PR, run git
and the configured commands, edit spec status lines and `tasks.md` checkboxes, and talk to the
user.

- **Mechanical gates:** run `${CLAUDE_PLUGIN_ROOT}/scripts/gate-design.py` after the design passes
  the critic and `${CLAUDE_PLUGIN_ROOT}/scripts/gate-review.py` after each review-diff pass, as
  the runbook says. They are plain python3 scripts, so they run the same in Claude Code, Codex and
  agy; a failing gate is fixed, not skipped.
- **Spec gate** (interactive): once the spec has passed the critic, ask the user as the
  runbook's **Spec gate** says, and continue in this session.
- **End:** report the PR link, or the escalation and what the user needs to decide.

See `${CLAUDE_PLUGIN_ROOT}/standards/agent-pipeline.md` for why the pipeline is shaped this way.
