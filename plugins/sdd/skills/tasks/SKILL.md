---
name: tasks
description: >
  Use when a domain's design.md changed and only tasks.md needs regenerating, or when existing
  tasks need GitHub issues created and linked. Does not trigger when design.md is missing or
  stale (run /sdd:plan), does not trigger during a /sdd:ship run, and does not write or revise
  design content itself.
---

Before delegating, Read `${CLAUDE_PLUGIN_ROOT}/agents/planner.md` in full. In Codex, pass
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

**Usage:** `/sdd:tasks <domain> [--issues]`

Spawn the `planner` agent with `--tasks-only` and the domain name.

The planner will:
1. Read `docs/specs/<domain>/requirements.md` and `design.md`
2. Generate or update `docs/specs/<domain>/tasks.md` (a local, untracked working file: not committed)
3. With `--issues`: create a GitHub issue per task and link them in tasks.md

Use this to regenerate the task list after design changes, or to add issue links to an existing tasks.md. If `requirements.md` or `design.md` is missing, run `/spec` then `/plan` first.
