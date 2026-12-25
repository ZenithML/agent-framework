# Agent Pipeline — Reference

This document describes the agent-driven development workflow the SDD plugin provides. It is the reference for anyone (human or AI) working on or extending the pipeline.

## Cross-harness delegation

Canonical role instructions live only in `agents/<agent-name>.md` under the plugin root
(or `.claude/agents/` in a flat consumer install). Discovery through `.agents/skills` is
a symlink to the canonical skills; there are no Codex role copies or generated agents.

Before every role invocation, including nested reviews:

1. Read the canonical role Markdown in full, including its frontmatter, tool contract,
   constraints and handoff schema. Read the scoped inputs required for the current stage.
2. In Claude Code, invoke the existing registered role using the Agent/Task mechanism;
   resolve the target role model as specified below, preserving its declared capabilities.
3. In Codex, start a native generic subagent. Pass the exact full role instructions as its
   task instructions, followed by only the scoped stage context and invocation arguments.
   Do not use a role summary, infer a custom agent registration, duplicate the role in
   another file, or inherit the caller's full conversation. The native subagent must have
   a fresh context containing just the role definition and permitted stage inputs.
4. Map Claude tool names to native equivalents (file reads/patches, shell commands, searches,
   browser tools and subagent spawning). Resolve the target role model as specified below;
   never send Claude model labels to Codex. Preserve role prohibitions and handoff
   formats while using those native tools. If native delegation is unavailable, report the
   limitation; do not substitute a self-review for an independent critic or tester.

### Provider model resolution

Each canonical role declares a semantic `tier` (`frontier`, `workhorse` or `fast`).
The shared model tier catalog at `${CLAUDE_PLUGIN_ROOT}/config/model-tiers.json` is the source of default model
IDs for all providers. In a flat install it lives at `.claude/sdd/model-tiers.json`.

| Tier | Roles |
|---|---|
| frontier | (none shipped; available for a consumer to move a role up) |
| workhorse | planner, critic, archivist, publisher, qa-engineer |
| fast | executor, tester |

Before every invocation, the caller reads the catalog and identifies the active host
provider from the session (`openai` in Codex, `anthropic` in Claude Code). Resolution is:

1. Require a readable JSON catalog containing the target role's valid tier. A missing or
   malformed catalog, missing/invalid tier, or unknown provider selects `inherit`.
2. If the target role declares `provider_defaults.<provider>`, use that explicit override.
   An absent provider key falls through to the catalog's `<tier>.<provider>` entry.
3. Require a non-empty string model ID that the host confirms as supported, accessible and
   active. Missing mappings, malformed overrides, unsupported/deprecated models or
   unverifiable support select `inherit` (the parent session model). An explicit invalid
   or unsupported override does not silently fall through to a different default.

Roles normally contain no `provider_defaults`; consumers may add a partial mapping when
one role needs a provider-specific exception, for example:

```yaml
tier: workhorse
provider_defaults:
  openai: <host-supported-model-id>
```

The legacy `model` field remains a static Claude compatibility value. It equals the
resolved Anthropic default (the role override when present, otherwise the tier catalog
entry). Callers implementing this contract resolve from the catalog and optional override;
`model` is not a fallback source. Changing an Anthropic default also requires updating
any affected legacy `model` fields; tests enforce that alignment for shipped roles.
There is no cross-provider name translation or substitution with another tier.

For Codex native spawning, the resolved supported ID is the `model` argument, with
fresh context (for example `fork_turns="none"` where exposed). For inheritance, omit
`model` rather than passing the literal `inherit` to a host that does not accept it.
If a spawn rejects an override as unavailable, unsupported or deprecated, retry once
with the same role and scoped inputs and no override; other errors retain their normal
failure handling. This applies to direct skill dispatch and every nested invocation.
Callers log the role, tier, provider, selected model and any fallback reason.

### Antigravity model selectors

The catalog's Google defaults (or a role's `provider_defaults.google` override) contain
concrete agy CLI IDs, checked against `agy models`.
The agy CLI's `--model` does not accept `pro`.

Antigravity's in-process `invoke_subagent` has a different interface: its `Model` enum
accepts `pro`, `flash`, `flash_lite` and `inherit`; `pro` routes to Argon on the backend.
For that tool only, adapt the supported Google catalog choice to its native selector:
Argon high/medium → `pro`, Flash high → `flash`. Use `inherit` when the current schema
cannot represent the selected model or support cannot be confirmed. The high/medium
variant is not expressible through this enum; the native tool controls that choice.
Do not pass CLI IDs to this enum or enum selectors to `agy --model`.
This is host-interface adaptation within Google, never cross-provider model translation.

Anthropic defaults retain Claude Code's supported `opus`, `sonnet` and `haiku` aliases,
matching the legacy `model` fields without pinning retired versioned IDs.
Host capability checks remain authoritative as provider catalogs change.

Codex role restrictions are advisory instructions, including read-only review and the
verifier's prohibition on source inspection. No per-role sandbox or tool allowlist is
installed by this harness. The Claude enforcement claims below apply to Claude Code only.

---

## Philosophy

- **`/sdd:ship` is the single entry point** for all code changes — feature, fix, or refactor.
- **Spec-driven development (SDD) is middleware**, not an entry point. Every stage reads existing specs and keeps them up to date.
- **Critics are embedded in planning.** The planning stage (the planner agent, or the inline `/sdd:ship` session) has requirements and design reviewed by the critic before moving on.
- **Test-driven development (TDD) is embedded** in the implement stage — red → green → refactor in one agent invocation.
- **Code critique runs after every implement task**, before QA. The orchestrator manages this loop.
- **One runbook, one orchestrator.** [ship-runbook.md](ship-runbook.md) is the procedure. The session that ran `/sdd:ship` follows it and writes the spec, plan and PR itself, while the critic, executor, tester and qa-engineer stay separate agents. How much runs is set by the risk profile (`fast`, `standard`, `strict`), and two harness-agnostic scripts, `scripts/gate-design.py` and `scripts/gate-review.py`, check the design and review artifacts mechanically.
- **Context isolation** between stages: no stage receives another stage's internals.

---

## Pipeline stages

```
/sdd:ship <feature-description>
    │
    ▼
Stage 1 — Spec        planner (--spec-only)        → requirements.md  [critic embedded]
    │                                                 Gate: human approval (interactive mode)
    ▼
Stage 2 — Plan        planner (--design-and-tasks) → design.md + tasks.md  [critic embedded]
    │  (per task in tasks.md)
    ▼
Stage 3 — Implement   executor: Prosecutor → Defender → tests + implementation, commit
    │                      (tests READ-ONLY to the Defender; TEST_DISPUTE to contest one)
    ▼
Mutation Gate         <MUTATE_CMD> on the diff     → surviving mutants killed by new tests  [opt-in: --mutate]
    │
    ▼
Code Critique         critic (code)                → PASS / REVISE (routes back to executor)
    │
    ▼
Stage 4 — QA          tester (adversarial)         → PASS / FAIL (no source read; up to 3 cycles)
    │
    ▼
Stage 4b — Explore    qa-engineer (once, default)  → fixes + friction report  [--no-explore skips]
    │
    ▼
Stage 5 — Publish     publisher                    → docs verified, PR opened, CI monitored
```

### Stage 1: Spec
The planner (inline: the `/sdd:ship` session) writes `requirements.md`; critic reviews (completeness, Given/When/Then, no ambiguity) and loops until PASS. In interactive mode, surfaces the approved spec for human sign-off; `--autonomous` skips the gate.

### Stage 2: Plan
Reads approved `requirements.md`; the planner (inline: the `/sdd:ship` session) writes `design.md` (decisions, architecture, test + QA scenarios); critic reviews (no TBDs, scenario coverage, consistency) and loops until PASS; planner then writes `tasks.md` (and GitHub issues with `--issues`).

**Acceptance criteria are frozen at design approval.** The QA Scenarios in `design.md` are what
the sealed verifier later checks, and the planner is the agent that wrote them. A `DESIGN_GAP`
route-back may revise them only as an explicit, recorded decision — never as a side effect of a
retry. If a scenario changes, say so in the design's Decisions table and re-approve; a test that
moves to accommodate the code it is grading has stopped being a test.

### Stage 3: Implement
The executor is the only agent that writes code. Full TDD per task: red (failing tests from design.md Test Scenarios) → tests commit → green (minimum code) → refactor → code commit. On a design gap it reports `DESIGN_GAP` and the orchestrator routes back to the planner.

#### Adversarial dual-agent TDD
A single agent that writes both tests and code tends to write tests its own code already passes. Under `strict`, Stage 3 therefore splits the executor into two invocations with opposed goals:

- **Prosecutor** (`mode: test-author`) writes failing tests from the design's Test Scenarios and Failure Modes Matrix and touches no product code.
- **Defender** (`mode: implement`) receives those tests as READ-ONLY and writes the minimum code to pass them. If a test contradicts the design it returns `TEST_DISPUTE` (test, design clause, reason) rather than editing it; the Prosecutor fixes or defends the test, and an unresolved dispute becomes a `DESIGN_GAP`.

Under `standard` one executor does both, in two commits. In both profiles `gate-tests.py readonly` compares every later commit with the tests commit and fails when a committed test lost or changed a line, was deleted, renamed or skipped; tests that are only added pass. An old test that the tests commit itself changed is reported to the critic. The gate cannot tell whether the first version of a test was any good: that stays with the critic, and with the mutation gate when it is on.

#### Mutation Testing Gate
Opt-in via `pipeline.mutate` or `--mutate`, and requires `commands.mutate` (`<MUTATE_CMD>`). Once unit tests pass, mutation testing runs on the files in `git diff <base>..HEAD` only. Each surviving mutant is fed to the executor (`mode: kill-mutant`) to write a failing test that kills it, for at most 2 cycles, before Code Critique starts. Provably equivalent mutants are recorded and excluded.

### Code Critique
After each task, or once over the whole change at `standard` effort with 3 tasks or fewer, the critic checks design adherence (no unspecced keys/modules/components), test quality (behaviour-focused, covers design scenarios), mutant inversion (an existing test fails if a changed branch is inverted or a return nullified), and code quality. On REVISE the orchestrator routes back to the executor (max 2 cycles).

### Stage 4: QA
Tests observable behaviour against `design.md` QA Scenarios. **Never reads source code** — and
the `tester` agent declares no `Read`, `Grep`, or `Glob` tool. It does have `Bash`, which could
read source, so that part of the rule is an instruction and is not enforced. See the verifier seal
in [harness.md](harness.md) for why. On FAIL, gives behavioural feedback to the executor (max 3 cycles).

### Stage 4b — Explore (on by default; `--no-explore` opts out)
At `standard` effort it runs only when the change affects a UI or a command a person runs.
Runs by default on `/sdd:ship` (`"pipeline": {"explore": true}` in `config.schema.json`), or when
`/sdd:ship --explore` is passed; pass `--no-explore` to skip it for one run, or set
`"pipeline": {"explore": false}` in `.claude/sdd/config.json` to turn it off by default for a repo.
After every task has passed QA, the `qa-engineer` plays with the whole feature once in the running
app, fixes each bug it confirms test-first, and reports UX friction without changing it. Its fix
commits go through the code critic (max 2 cycles, else they are reverted) and the full test suite;
its report goes into the PR description. It does not replace Stage 4: the tester stays the
independent verdict, because the explorer reads and edits the code.

### Stage 5: Publish
`/sdd:prepare-docs` (verify tasks, update INDEX, audit, commit checkpoint) → draft PR description from specs → `/sdd:create-pr` → monitor CI; route code failures back to the executor, retry infra flakes once.

---

## Manual stage invocation

| Skill | Stage |
|---|---|
| `/sdd:spec <domain>` | Stage 1 — requirements.md (critic embedded) |
| `/sdd:plan <domain>` | Stage 2 — design.md + tasks.md (critic embedded) |
| `/sdd:tasks <domain>` | Stage 2b — regenerate tasks.md only |
| `/sdd:implement <domain> <task-id>` | Stage 3 — implement one task (TDD) |
| `/sdd:critique code <domain>` | Code critique — review executor output |
| `/sdd:qa <domain> <task-id>` | Stage 4 — QA one task |
| `/sdd:publish <domain>` | Stage 5 — verify docs, open PR, monitor CI |
| `/sdd:prepare-docs <domain>` | Stage 5 (sub-step) — doc checkpoint commit |
| `/sdd:audit [domain]` | On-demand — doc conformance check |
| `/sdd:bug-hunt <area \| --all> [--report-only] [--autonomous]` | Outside the pipeline — static audit (critic, `bugs`) + runtime pass (qa-engineer, report-only), prioritised report, gate, fixes, one PR |
| `/sdd:productionize <area \| --all> [--report-only] [--autonomous] [--profile standard\|strict]` | Wraps a `/sdd:ship` run — baseline evidence, readiness rubric (critic + facts), gate, labelled characterize/tidy/change tasks, evidence gate, one PR |
| `/sdd:migrate <from> <to> [--area <path>] [--report-only] [--autonomous]` | Outside the pipeline — inventory, pattern, baseline, gate, pilot, revertable waves (executor `tidy`, critic), contract, evidence, one PR |
| `/sdd:qa-explore <feature-or-flow> [--report-only]` | Stage 4b on its own, or ad hoc — exploratory QA that fixes confirmed bugs with a regression test each |
| `/sdd:codify "<correction>" \| --recall [--since N] [--report-only] [--autonomous]` | Outside the pipeline — state the rule, walk the layers (structure, lint, boundary, test, prose), plant-and-remove proof, baseline, Human gate, then `/sdd:ship` |
| `/sdd:verify-kit [--refresh]` | Outside the pipeline — writes the feature map and the verify command, checks both, Human gate |

---

## Agents

| Agent | Role |
|---|---|
| `planner` | Spec and task authoring (with embedded critic loops) |
| `critic` | Adversarial reviewer — requirements, design, and code; read-only static bug audit (`bugs`) for `/sdd:bug-hunt` |
| `executor` | TDD implementation; `characterize` (pin current behaviour) and `tidy` (structure only, read-only tests) modes for `/sdd:productionize` and `/sdd:migrate` |
| `tester` | Adversarial QA — behaviour testing, no source read |
| `publisher` | Docs verification, PR authoring, CI monitoring |
| `archivist` | Documentation audit (read-only, on-demand) |
| `qa-engineer` | Exploratory QA — Stage 4b when `--explore` is on, `/sdd:bug-hunt` (report-only pass, `--fix-list` fixes), or ad hoc — plays with the running app, fixes confirmed bugs test-first, reports friction (`/sdd:qa-explore`) |

Every agent declares a `role:` whose tool contract is defined in
[harness.md](harness.md#agent-roles-and-tool-contracts). The contract is what actually binds:
context isolation stated in prose is an instruction a model can exceed, whereas a tool that is
not declared cannot be called.

**`/sdd:ship`** runs the full multi-agent pipeline with context isolation, using Claude Code's Agent/Task tool (or Codex native subagents) to spawn each agent above. The calling session spawns them; it runs inside one feature session or thread. Running several missions at once is the host's job (for example agent-anywhere starts one thread per feature), not the pipeline's.
