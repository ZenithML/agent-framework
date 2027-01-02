---
name: codify
description: >
  Use when a person has corrected the agent and the correction should become a check that fails
  the next time it is broken: state the rule, find the strongest layer that can hold it
  (structure, lint, test or prose), prove the check fails on a planted violation and
  passes without it, baseline what already breaks, and open the change through /sdd:ship. With
  --recall, scan past Claude Code and Codex sessions for corrections repeated across sessions and
  pick which ones to codify. --report-only writes the report only. Does not trigger for a bug hunt
  over an area (that is /sdd:bug-hunt), for reviewing a local diff before it goes public (that is
  /sdd:review-diff), or for changing the lint harness or the skill and agent standards (that is
  /sdd:lint-harness).
version: 1.2.0
owner: zenithml
updated: 2027-01-02
source: docs/specs/proof-and-checks/design.md
changelog: |
  1.2.0 — From mattpocock/skills `retro` (MIT): read the existing checks first; mechanical rules get a check and judgement goes to the reviewer; what to change when no check fits. Recall uses `agx recall` where it exists and reads messages, not only word groups.
  1.1.0 — Add `--escapes [--since N]`: trace fixes merged since N days to the commits that caused them, show the report, then pick escapes to codify.
  1.0.0 — Initial release.
---

> **Configuration.** This skill uses project-specific commands and branch names. Resolve each placeholder from `.claude/sdd/config.json` at the repo root, replaced by `$SDD_CONFIG` when set (keys: `commands.test`→`<TEST_CMD>`, `commands.lint`→`<LINT_CMD>`, `branching.mainBranch`→`<MAIN_BRANCH>`, `source.dir`→`<SOURCE_DIR>`, `branching.featurePrefix`→`<FEATURE_PREFIX>`, default `feature/`). A command that is not set there comes from `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/detect.py show`; one it does not find does not exist here. Otherwise default the branch to `main`; default `<SOURCE_DIR>` to `src`. Use the resolved values wherever a placeholder appears below.

This skill delegates the new test to `${CLAUDE_PLUGIN_ROOT}/agents/executor.md` when the chosen layer is the test layer, and the change itself to `/sdd:ship`. Before each delegation, Read the target role in full. In Codex, pass that exact canonical role definition and only this stage's scoped inputs to a fresh native subagent; do not assume a registered custom role. Resolve the role's `tier` from `${CLAUDE_PLUGIN_ROOT}/config/model-tiers.json` and log the role, tier, model and any fallback. Read and apply the Cross-harness delegation contract in `${CLAUDE_PLUGIN_ROOT}/standards/agent-pipeline.md`.

When `$SDD_SPECS_DIR` or `$SDD_CONFIG` is set, pass the resolved paths to the agent; they replace
`docs/specs/` and `.claude/sdd/config.json` (`${CLAUDE_PLUGIN_ROOT}/standards/doc-structure.md`,
*Config and specs outside the repository*).

**Usage:** `/sdd:codify "<correction>" | --recall [--since N] [--report-only] [--autonomous] | --escapes [--since N]`

Turn a correction into the strongest check the project can run, prove the check bites, and
ship it, so the next agent cannot repeat the mistake.

```
state the rule → count violations → walk the layers → [Human gate] → write the check
  → prove it (plant, fail, remove, pass) → baseline → report → /sdd:ship
```

| Flag | Effect |
|---|---|
| (none) | One correction. Human gate after the layer is chosen, then write, prove, report and open the change through `/sdd:ship` |
| `--report-only` | Write `.review/codify/` only. Propose and prove the check in there, change nothing else, open nothing |
| `--autonomous` | No Human gate for a layer that needs no new tool. With `--recall`, codify every group. Never install a new tool without a yes, even here |
| `--since N` | With `--recall`: look back N days (default 30) |
| `--recall` | Find repeated corrections in past sessions, then let the person pick |
| `--escapes [--since N]` | Trace bugs fixed after merge to the commits that caused them (`escapes.py`), show the report, then let the person pick escapes to codify, as with `--recall`. With `--report-only`, stop after the report |

## Report-only mode

With `--report-only`, nothing in the project changes. The skill writes only under `.review/codify/`.
The proposed check, the scratch copy used for the plant and the report all live there. The Human gate
is not reached: the run stops after Step 7. Each step below says what it does in this mode.

## Step 1: State the rule

Write the correction as one testable sentence, for example "The UI must not import the store."
If the correction has no testable form, ask for a rewrite before going on. Give the rule a slug
(lowercase, `a-z0-9-`, at most 40 characters).

Report-only: the same. The slug names `.review/codify/<slug>/`, the only place a proposal goes.

## Step 2: Read what already checks, then count violations

Read what the project already runs: `<TEST_CMD>`, `<LINT_CMD>`, the package scripts, the CI workflow and the git
hooks. A check that exists but that nothing runs before a push is a finding: wire it into `<TEST_CMD>` or
`<LINT_CMD>` and write no second one. A repository that runs no check at all before a merge is a finding of its own.


Search `<SOURCE_DIR>` for the pattern the rule forbids (Grep or `rg`). Record the count and the
paths. Zero is a valid answer: the rule then only needs a check that stops the next violation.

Report-only: the same search. It only reads.

## Step 3: Walk the layers, strongest first

First sort the rule. A **mechanical** rule (a fixed pattern, a banned call, an import shape, where a file may live,
a command that must pass) always gets a deterministic check, never prose. A **judgement** rule (needs reading for
meaning) is for the reviewer, not the implementer: put its line in the standard or guide the code review reads, not
in the instructions every implementing agent loads.

Try each layer in this order and stop at the first one that can hold the rule:

1. `structure`: an API, type or module change that makes the wrong call impossible.
2. `lint`: a rule in a linter the project already runs (`<LINT_CMD>`), such as a restricted import.
3. `test`: a test that fails on a violation. It can read the source files, for example to check imports between folders.
4. `prose`: a line in AGENTS.md. Use it only when no check can hold the rule.

Write one line for every stronger layer that you rejected, and say why it cannot hold the rule
(for example "lint: no linter runs on imports between folders"). Name any new tool the chosen layer
needs (a linter or checker the project does not run today).

Report-only: the same. The layer and the rejected lines go in the report.

### When the correction is not a rule code can break

Fix what let the agent go wrong, and say in the report which of these it is. Each is a `prose` change:

| What happened | Change |
|---|---|
| It searched long for a file or document | Add a pointer where it looked first |
| A command cost far more time or output than its answer | Name the cheaper command |
| It lacked information it could have had | Say where the information is, or how to reach it |
| The always-loaded instructions are long and the rule drowned | Move detail behind a pointer; keep the map short |
| An instruction changes nothing an agent would do anyway | Delete it |

## Human gate

Runs after Step 3 and before any write to the project. Skipped under `--report-only`.

Show the rule, the violation count, the chosen layer and any new tool the layer needs. Wait for a yes
before Step 4. Never install a new tool without a yes, even under `--autonomous`: a layer that needs a
new tool stops the run and goes into the report. Under `--autonomous`, a layer that needs no new tool
goes on without waiting.

## Step 4: Write the check

Only after the Human gate. Write the check for the chosen layer:

- `structure`: change the code so the wrong call does not compile or import. The change is a
  `[change]`-style ship run.
- `lint`: add the rule to the linter config the project already uses.
- `test`: add one test whose name states the rule. The executor role writes it, failing first.
- `prose`: add one line to AGENTS.md, and say in the report that no check holds the rule.

Report-only: write the proposed check into `.review/codify/<slug>/` instead: a lint rule or a test file. Do not touch the project.

## Step 5: Prove it

1. To prove it, plant a violation: one line in a file under `<SOURCE_DIR>` that breaks the rule. Run
   the check. It must fail. Keep the output.
2. Then remove the plant. Run the check again. It must pass. Keep the output.
3. Show the plant and the removal, and paste both outputs into the report.

A check that passes with the plant in place does not bite. Fix the check and do not go on. A
`prose` rule has no check to run; say so in the report instead.

Report-only: the project is never planted. Work from a scratch copy under `.review/codify/scratch/`, one
path per layer:

- `lint`: copy the affected files and the proposed lint rule there. Run the project's linter (`<LINT_CMD>`)
  pointed at the copy.
- `test`: copy the proposed test and the files it needs there. Run it with the project's test runner
  (`<TEST_CMD>` with the scratch path) against the copy. Plant and remove the violation in the copy.
- `structure`: there is no check to plant. The report states the proposed API, type or module change, and
  writes "proof deferred: structure change". The proof is deferred to the `/sdd:ship` run that makes the change.
- `prose`: no executable check exists. The report says so, which is why prose is the last resort.

Delete the scratch copy once the outputs are in the report.

## Step 6: Baseline existing violations

Existing violations from Step 2 must not block the change. Baseline them so only new ones fail:

- `lint`: the linter's own suppression list.
- `test`: mark the known failing cases as a named, listed exception in the test, never a silent skip.

List every baselined violation in the report as follow-up cleanup. Do not fix them in this change.

Report-only: write no baseline. Only list the existing violations from Step 2 as follow-up cleanup.

## Step 7: Write the report

Write `.review/codify/<slug>.md` with: the rule, the violation count, the chosen layer, one line
for each rejected stronger layer, the two proof outputs from Step 5, the violations listed as
follow-up cleanup. Create `.review/.gitignore` containing `*` if it is missing.

Report-only: this is the last step. Show the report path and the layer, and stop. Only
`.review/codify/` changed.

## Step 8: Open the change

Runs only without `--report-only`. After the gate (or under `--autonomous` with no new tool), run one
ship run with the rule as the feature input and the report as the spec:

- when the layer is `structure`: `/sdd:ship --profile standard`
- for any other layer: `/sdd:ship --profile fast`

Do not open a change whose proof in Step 5 did not pass.

## Step 9: Recall repeated corrections (`--recall`)

Report-only: the scan and the findings file run as below; the run then stops, and nothing is codified.

1. Run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/recall.py scan --cwd <repo root> ~/.claude/projects ~/.codex/sessions`, with `--since N` when given. The `--cwd` filter keeps this repository's sessions only, and absent folders are skipped.
   When the command `agx recall` exists, run `agx recall --since N` instead: it reads every account and agent on
   the machine, worktrees included, and keeps only what the person typed.
2. The script groups by shared words, so a rule stated in two different ways stays apart, and a correction without
   a cue word ("why did you ...?") is missed. Read the person's messages too (with `agx recall`, the copies it
   names; else `--min-count 1`) and merge the groups that state the same rule.
3. Judge each group. Drop any group that is not a rule (a question, a one-off task, a status note). Order the rest
   by what a repeat costs, highest first.
4. Write `.review/codify/findings.md` with each kept group: its count, its rule as one sentence and
   its session references. Transcript text never leaves `.review/`: in chat, show only the
   counts and the rule sentences.
5. The run stops for the person to pick, unless `--autonomous`, which picks every group.
6. Codify each picked group from Step 1, one at a time, each with its own report, Human gate and ship run.

With `--recall --report-only`, only `.review/codify/findings.md` is written, and nothing is codified.

## Step 10: Escapes (`--escapes`)

Runs only with `--escapes`. It finds the fixes merged since N days (default 30) and the commits that
caused them, so a person can codify the gate that missed each one.

1. Run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/escapes.py --since N` from the repo root. It writes
   `.review/codify/escapes.md`.
2. Show `.review/codify/escapes.md` in chat: the summary line, then each escape with its tags and origins.
3. Let the person pick escapes to codify, as with `--recall` (Step 9). Each picked escape becomes one
   rule sentence for Step 1, and then one codify run with its own report, Human gate and ship run.
4. `--report-only` stops after the report: nothing is codified.

## Constraints

- One rule per run. Never bundle two corrections into one check.
- Never install a linter or tool the project does not run without the person's yes, under `--autonomous` too.
- Never write to the project before the Human gate. Under `--report-only`, never write to the project at all.
- Never skip the plant-and-remove proof for a `lint` or `test` check. A check that has not failed once is not a check. A `structure` change defers its proof to the ship run; a `prose` line has no check.
- Never write a baseline under `--report-only`, and never fix the existing violations in the same change.
- Transcript text never leaves `.review/`.
- With `--report-only`, change only `.review/codify/`.
