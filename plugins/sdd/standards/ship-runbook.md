# Ship Runbook

The procedure for one `/sdd:ship` run. The **orchestrator** follows it: the calling session, which
runs inside one feature session or thread. There is no orchestrator subagent, no worktree setup and
no resume table; running several features at once is the host's job (one session or thread per
feature). The ship skill, `${CLAUDE_PLUGIN_ROOT}/skills/ship/SKILL.md`, resolves the flags and the
risk profile; why the pipeline is shaped this way is in [agent-pipeline.md](agent-pipeline.md).
This file is the only copy of the procedure; the ship skill does not restate it.

The orchestrator coordinates and writes no product code or tests itself. Implementation comes
only from the executor, verdicts only from the critic and tester. It may spawn stage agents, run
git, the configured commands and the gate scripts, edit spec status lines and `tasks.md`
checkboxes, and talk to the user. It also does the authoring stages below: writes requirements.md,
design.md and the local tasks.md (never committed), creates issues, and opens the PR.

**Who does the authoring stages.** Planning (Stages 1 and 2) and publishing (Stage 5) need
continuity with the user, not independence, so the orchestrator does them itself: it reads the
role file (`${CLAUDE_PLUGIN_ROOT}/agents/planner.md`, `${CLAUDE_PLUGIN_ROOT}/agents/publisher.md`) in full and
follows its steps and constraints in this session. Where the role file says to output a handoff
and stop, take that handoff as the stage's result and go on with this runbook. The role's own
critic loop spawns the critic straight from this session. Stages that need independence (critic,
tester, qa-engineer) and the per-task executor are always separate agents.

**Configuration:** resolve `<TEST_CMD>`, `<LINT_CMD>`, `<BUILD_CMD>`, `<DEV_CMD>`, `<DEV_HOST_CMD>`, `<INSTALL_CMD>`, `<DEV_BRANCH>`, `<MAIN_BRANCH>`, `<SOURCE_DIR>`, and `<feature-branch>` from `.claude/sdd/config.json` at the repo root, replaced by `$SDD_CONFIG` when set; a command that is not set comes from `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/detect.py show` (one it does not find does not exist here), branches default to `main` and the source dir to `src`. Read `$SDD_CONFIG` and `$SDD_SPECS_DIR` once, at the start, and pass the resolved paths to every agent you spawn ([doc-structure.md](doc-structure.md), *Config and specs outside the repository*).

**Working directory:** the calling session's checkout.

---

## Model Selection

For every invocation, use the target role's declared tier and provider default:

- `workhorse`: planner, critic, archivist, publisher — planning, review and publication;
  qa-engineer — exploratory QA; in this pipeline only Stage 4b dispatches it, when explore is on (the `standard` and `strict` default; `--no-explore` opts out).
- `fast`: executor, tester — implementation and observable behaviour checks.

Read `${CLAUDE_PLUGIN_ROOT}/config/model-tiers.json`. Resolve the target role's optional
`provider_defaults.<active-provider>` override first, otherwise its `<tier>.<active-provider>`
entry in that catalog. Invalid catalogs or tiers select `inherit`; invalid or unsupported
explicit overrides also select `inherit` without trying another default. In Codex,
pass the resolved OpenAI ID as the native spawn's `model` argument when advertised as
supported and active. In Claude Code, pass the Anthropic default to the Agent tool;
`model:` remains the matching legacy default. Other providers use their matching entry.
An unknown provider, invalid tier, missing mapping, unavailable/deprecated model or
unverifiable model support selects `inherit`; omit the native model override where
literal `inherit` is unsupported. If the host rejects a model override, retry once
without it. Do not retry unrelated delegation failures as model errors.

Log the role, tier, provider, selected model (or `inherit`) and fallback reason:
```
[Orchestrator] Invoking executor (task 3): tier=fast provider=openai model=<resolved-model>
Reason: Supported target-role default
```

---

## Pipeline

```
Stage 0: Readiness → gate-readiness.py           → exit 1 (strict refusal) stops the run
         ↓
Stage 1: Spec    → planner (--spec-only)*        → requirements.md [critic embedded]
Stage 2: Plan    → planner (--design-and-tasks)* → design.md + tasks.md [critic embedded]
         ↓
         Design Gate → scripts/gate-design.py    → matrix + BDD mapping checked mechanically
Stage 3: Implement → executor (per task)         → strict: Prosecutor (failing tests) then Defender (code)
         ↓
         Test Gates → gate-tests.py ran, listed; gate-tests.py readonly after each code commit
         ↓
         Boundary Gate → gate-boundaries.py (when `boundaries` is set) → exit 1 back to executor
         ↓
         Mutation Gate → <MUTATE_CMD> (strict, or --mutate) → surviving mutants fed back to executor
         ↓
         Code Critique → critic (code context)   → PASS / REVISE
         ↓
Stage 4: QA      → tester (per task)             → PASS / FAIL
Stage 4b: Explore → qa-engineer (once; standard and strict, fast only with --explore) → fixes + friction report
         ↓
         Proof Gate → proof.py check (standard, strict: with --design; fast: only after 4b, without --design) → missing proof back to tester, once
Stage 4c: Review → /sdd:review-diff + scripts/gate-review.py → proof-of-bug findings, two passes at most
         ↓
         Ledger Refresh → re-run at the final HEAD; ledger.py check
         ↓
Stage 5: Publish → publisher*                    → docs verified, PR opened, CI passing
```

\* The orchestrator does this stage itself by following the role file. Every other stage is
always a separate agent, except Stage 4c, which runs the read-only `/sdd:review-diff` skill.

---

## Profiles

`effort.py start` resolves the profile together with the effort (see [Effort](#effort)). The profile
scales the pipeline to the risk of the change. A stage marked `-` is skipped and logged as
`[Orchestrator] <stage>: skipped (profile <name>)`.

| Stage | `fast` | `standard` | `strict` |
|---|---|---|---|
| 0 Readiness | yes | yes | yes, refuses an inert test or mutation gate |
| 1 Spec + critic | - | yes | yes |
| 2 Plan + critic | - | yes | yes, with the full Failure Modes & Degradation Matrix |
| Design Gate | - | `--profile standard` | `--profile strict` |
| 3 Implement | one `full` executor on the change description | one `full` executor per task | Prosecutor then Defender per task |
| Test gates (`ran`, `listed`) | after the executor | after each executor task | after each executor task |
| Readonly gate | - | after each code commit of a task | after each Defender and kill-mutant commit |
| Boundary Gate | when `boundaries` is set, after `<TEST_CMD>` | when `boundaries` is set, after each task's tests | when `boundaries` is set, after each task's tests |
| Mutation Gate | - | only with `--mutate` | yes, when `commands.mutate` is set |
| Code Critique | - | yes, scope set by the effort | per task |
| 4 QA (tester) | - | yes, scope set by the effort | per task |
| 4b Explore | only with `--explore` | yes, unless the effort skips it | yes, unless the effort skips it |
| Proof Gate | only with `--explore`, no `--design` | yes | yes |
| 4c Review | yes | yes | yes |
| 5 Publish + CI | yes | yes | yes |
| Ledger refresh and check | yes | yes | yes |

`fast` is existing tests plus review-diff plus CI. It writes no domain docs: there is no
requirements, design or tasks file, the executor gets the change description as its one task and
adds a regression test with a fix, and the orchestrator runs `<TEST_CMD>` after it (red goes back to
the executor, max 2 cycles). When `boundaries` is set, the boundary gate (`gate-boundaries.py`) runs after the orchestrator's `<TEST_CMD>` too. Use it only for small bugfixes, UI tweaks and docs. If the work needs a
design decision, pause and ask the user whether to go on at `standard` (`effort.py start --change --pick standard --reason "needs a design"`; when `pipeline.profile` is `fast`, `--effort standard`).

Explicit flags win over the profile: `--explore` / `--no-explore` for Stage 4b and `--mutate` for
the Mutation Gate. `pipeline.explore` and `pipeline.mutate` in config set a repo default that the
profile and the effort do not override.

---

## Effort

Effort is the one dial a user needs: small fix, ordinary feature or risky change. It sets how much the run
does, and the profile (which risk controls it has) follows from it, except that `strict` is asked for by name. `effort.py` holds the
levels, counts fix rounds and time, and records what each stage cost. All commands are
`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/effort.py <command>`, from the repo root.

| | `light` | `standard` | `thorough` |
|---|---|---|---|
| Profile | `fast` | `standard` | `standard` |
| Active minutes | 60 | 180 | 360 |
| Code Critique and Stage 4 QA | - | once over the whole change when tasks.md has 3 tasks or fewer, else per task | per task |
| Stage 4b Explore | - | only when the change affects a UI or a command a person runs | on |
| Second opinion in Stage 4c | - | - | on |
| Length to aim for, requirements.md and design.md | - | 120 lines each | no limit |

Under `strict` critique and QA are always per task and the second opinion is on, at either effort.

**Start.** The first command of every run:

- The user gave `--effort` or `--profile`: `effort.py start` with those flags.
- Neither was given: pick a level from the change description and pass it with one line of reason,
  `effort.py start --pick <level> --reason "<why>" --paths <file> ...`. Pick `light` for a small fix, UI tweak or
  docs with no design decision that you expect to stay under 200 changed lines, `standard` for an ordinary
  feature, `thorough` for a change across several domains or one that is hard to undo. `pipeline.effort` in the
  config wins over the pick.

In both cases pass `--paths` with the files you expect to change; a look at the code is enough, it does not
have to be complete. A sensitive file (`review.sensitivePaths`, else the built-in list of `detect.py`) raises a level that no flag set
to `thorough`.
Show the user every `NOTE:` line the script prints.

Show the user the `[Ship] Effort:` line it prints; they can answer with another level
(`effort.py start --change --effort <level>`, which keeps the time and rounds already used). Use the
profile it prints for the rest of the run. Exit 2 with "a run is already open" means this run's state survived
a lost context when the branch it names is this run's: read it with `effort.py show` and carry on. When it names
another change, that run was abandoned: use `--new`.
When the printed `session_reasoning` differs from this session's setting, say so once: only the user or the host can change it.

**Fit.** Run `effort.py fit` after the last implement task, before Code Critique (under `fast`: before Stage 4b or
4c), and again at the start of every Ledger refresh. It compares the real change with the level. The script
compares with `branching.devBranch`, else `mainBranch`, from the config: when the pull request goes to another
branch, or the config names neither, pass that branch with `--base`. Exit 0 goes on. Exit 4
means a `light` run grew past `pipeline.lightMaxLines` or the change touches a sensitive file:

- Interactive: pause, show the reason, and ask whether to go on at the higher level (recommended) or to stay.
  Higher is `effort.py fit --raise`, stay is `effort.py fit --keep`; then `effort.py resume`. Never answer with
  `start --change`: that is for a level the user names, and it ends these checks.
- Autonomous: `effort.py fit --raise`.

When you propose a higher level yourself and the user agrees, use `start --change --pick <level>`, so the checks
stay on. `--effort` is for a level the user named.

**After a raise.** Use the new profile from here on, also when the raise came in the Ledger refresh:

1. Run `gate-readiness.py` with the new profile and record `readiness` again.
2. Do not write a spec or design for code that exists. When there is none, record `design` as skipped with the
   reason `raised from light after the code was written`.
3. Run every stage the new level needs that this run has not done, in the usual order: Code Critique, Stage 4 QA,
   Stage 4b as the new level says, the Proof Gate and the test gates. Without a design their input is the change
   description, a list of what a user should now see (write it from the description, not from the code) and
   the diff since the merge base; the Proof Gate runs without `--design`, and the readonly gate takes the merge
   base as `START`. A missing design is never a reason to skip one of them.
4. After a raise to `thorough`, Stage 4c starts again with a new audit pass and `--second-opinion`.

**Stages.** Run `effort.py stage <name>` when a stage starts; it closes the one before. Names: `readiness`,
`spec`, `plan`, `implement`, `critique`, `qa`, `explore`, `proof`, `review`, `refresh`, `publish`. When the
host reports the tokens an agent used, add them with `effort.py tokens <count>`.

**Fix rounds.** Before every fix round, ask for it: `effort.py spend <loop>`, with `--key <task number>` in the loops
marked per task below (leave it out when one pass covers the whole change). Exit 0 allows the round. Exit 1 means the cap is used: do what the stage says for a spent
budget. The script decides; the cycle numbers written in the stages below are the `thorough` caps.

| Loop | Ask before |
|---|---|
| `spec-critic`, `design-critic` | revising requirements.md or design.md after a critic REVISE |
| `design-gate` | revising design.md after `gate-design.py` fails |
| `test-gate`, `boundary-gate`, `readonly-gate`, `mutation-gate` (per task) | sending that gate's failure to the executor |
| `red-test` (per task) | sending a red `<TEST_CMD>` to the executor |
| `code-critic` (per task) | sending a code critic REVISE to the executor |
| `qa` (per task) | sending a tester FAIL to the executor |
| `review` | the fixes between pass 1 and pass 2 of Stage 4c |
| `pre-pr` | a fix round in create-pr Step 2d |
| `ci` | a code fix after CI fails |

When `spec-critic` or `design-critic` has no round left and the critic still says REVISE, apply that feedback
without another review, list its points at the Spec gate and in the PR's Review notes, and go on.

**Findings.** After each pass of the critic (`spec`, `plan`, `critique`), the tester (`qa`), the qa-engineer
(`explore`) or the diff review (`review`), run `effort.py found` once that pass's fixes are committed, or at once
when it found nothing or nothing gets fixed. Pass the counts, or `--none` when the pass found nothing. Make one
call per pass, never one per finding, and never leave it out because the pass was clean. Name the stage with
`--stage` when it is not the open one. The critic's check of qa-engineer fixes is not a pass of its own.

| Count | What it is |
|---|---|
| `--fixed N --fix <sha>` | bugs the pass found and fixed; one `--fix` per commit that fixed them |
| `--open N` | bugs the pass found and left unfixed |
| `--test-gaps N` | a missing test |
| `--doc-points N` | an objection to the spec or the design |
| `--false-alarms N` | a finding that turned out to be wrong |

**Time.** Run `effort.py pause` before waiting for the user (the Spec gate, an escalation, any question) and
`effort.py resume` when they answer. Exit 3 from `stage` or `spend` means the time limit is reached:

- Interactive: pause, tell the user what is done and what is left, and ask whether to go on. On yes, run
  `effort.py resume` and `effort.py extend --minutes <n>`. On no, run `effort.py finish`, stop there and leave the branch as it is.
- Autonomous: skip Stage 4b when it has not run (reason `time limit`), give no more fix rounds, and finish the
  required stages. One that is still failing is an escalation. Never skip a required gate for time.

**End.** Run `effort.py finish` after CI passes, or when the run is abandoned. `effort.py render` prints the
Cost section for the PR description. After `finish`, replace that section in the open PR once, so it includes the
publish stage.

---

## Stage 0: Readiness

Run before Stage 1, under every profile, from the repo root, on a clean tree (a dirty entry fails the
check):

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-readiness.py --profile <profile>
```

It prints one line per gate (RUN, SKIP or WARN). Record the result with the script's exit code:

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py record --stage readiness --status ran --exit <code> --profile <profile>
```

Exit 0 goes on. On exit 1, strict refuses a required gate that is inert (`test` or `mutation`): stop
and tell the user which key to set (the `FAIL:` line names it). Record it as ran with exit 1 first, so
the ledger cannot pass. Do not start Stage 1. Exit 2 is a setup problem (unreadable config, unknown
profile): stop and escalate, and record `--status failed --exit 2 --reason "<message>"`. The output
is for this session: a WARN is something to tell the user now, a SKIP needs nothing. It does not go into the PR.

---

## Stage 1: Spec

First name the domain: a short kebab-case slug of the feature (reuse an existing
`docs/specs/<name>/` when the change belongs to it). `<feature-branch>` follows from it.

Skipped under `fast`: name the branch from a slug of the change and go to Stage 3.

Follow `${CLAUDE_PLUGIN_ROOT}/agents/planner.md` Phase 1 (`--spec-only`) yourself with the domain name,
feature description and mode. requirements.md is written and passes the critic review loop (the
critic is always a separate agent). In interactive mode the stage then waits for the user; handle it
as in **Spec gate** below.

```json
// Handoff expected:
{
  "stage": "planner",
  "status": "SUCCESS",
  "artifacts": {
    "domain": "my-feature",
    "domain_path": "docs/specs/my-feature/",
    "requirements_path": "docs/specs/my-feature/requirements.md"
  },
  "metadata": { "scope": "spec-only" }
}
```

In autonomous mode, set the `**Status:**` line of `requirements.md` to `Approved` as soon as the
spec stage ends with SUCCESS.

After this stage (once the spec is approved, or at once in autonomous mode): unless the session
is already on a feature branch for this change, create `<feature-branch>` from `<DEV_BRANCH>` and
commit the spec to it (no spec commit when `SDD_SPECS_DIR` is outside the repository).

---

## Stage 2: Plan

Skipped under `fast`.

Follow `${CLAUDE_PLUGIN_ROOT}/agents/planner.md` Phase 2 (`--design-and-tasks`, `--issues`) yourself.
requirements.md is read, design.md is written and passes the critic review loop, then tasks.md is
written and issues are created. Under `strict`, design.md's Failure Modes & Degradation Matrix
must be complete: every row has a failure condition, expected behaviour and a test scenario, and
the matrix covers Transport/Network, Concurrency/State and Boundary & Payloads. While planning
(Stages 1 and 2), do not open implementation or test files: plan from the docs, as planner.md
Phase 1 says. If code is already in this conversation, do not base the spec or design on it.

```json
// Handoff expected:
{
  "stage": "planner",
  "status": "SUCCESS",
  "artifacts": {
    "domain": "my-feature",
    "design_path": "docs/specs/my-feature/design.md",
    "tasks_path": "docs/specs/my-feature/tasks.md",
    "task_count": { "total": 8, "new": 8, "completed": 0 },
    "issue_urls": ["https://github.com/..."]
  },
  "metadata": { "scope": "design-and-tasks" }
}
```

### Design Gate

Skipped under `fast`. Once design.md has passed the critic, run the mechanical check:

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-design.py docs/specs/<domain>/design.md --profile <profile>
```

It validates the Failure Modes & Degradation Matrix (all columns filled, no template
placeholders; under `strict`, the three required categories) and that every row's Test Scenario
maps to a scenario in the design's Test Scenarios, and that at least one BDD scenario exists.
Exit 0 passes; exit 1 prints one `FAIL:` line per problem. On a failure, revise design.md yourself
by following planner.md Phase 2, re-run the critic loop and the gate (max 2 cycles); if it still
fails, escalate. Never edit the script or relax the profile to get past it. With `SDD_SPECS_DIR` outside the repository, skip the next sentence's commit. Commit design.md once the gate passes; tasks.md is not committed (it stays a local, ignored working file).
Then record the design gate at that commit with
`ledger.py record --stage design --status ran --exit 0`. After the retry budget, when the gate still
fails or exits 2, record `--status failed --exit <code> --reason "<first FAIL line or message>"` and
escalate.

---

## Stage 3: Implement

Under `standard`, and under `fast` with the change description as the one task, spawn one
`executor` in `mode: full` per task (red, tests commit, green, refactor, code commit), with the inputs below.
Under `strict`, Stage 3 is adversarial: tests and implementation are written in two separate
executor invocations so the code cannot be shaped around its own tests, and a mutation gate then
checks the tests actually bite.

Every invocation receives **only**:
- Domain name + task ID (under `fast`: the change description)
- Architecture + Test Scenarios (and Failure Modes Matrix, when present) sections of design.md
  (none under `fast`)
- Contents of tasks.md (none under `fast`)

Do NOT pass: other tasks' diffs, tester history, your internal state.

**Test gates (after each executor task).** Run the `ran` check on every task. For one that adds no test files,
`gate-tests.py ran --added` prints `OK: no test files added`. When `commands.testOne` is set, run only the
added files, after the executor commits:
```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/evidence.py snapshot --label after-<task> --test-files <test files>
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-tests.py ran --files .review/evidence/after-<task>.json --added <test files>
```
When it is not set, compare the test counts of two full runs, one before the executor starts and one after it
commits:
```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/evidence.py snapshot --label before-<task> --only test
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/evidence.py snapshot --label after-<task> --only test
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-tests.py ran --before .review/evidence/before-<task>.json --after .review/evidence/after-<task>.json [--added <test files>]
```
`--added` lists the test files the task added. Exit 0 passes: record it at the task's commit with
`ledger.py record --stage tests-ran --status ran --exit 0`. Exit 1 means an added file did not run, did not
pass or holds no tests, or that the test count did not rise: the `FAIL:` line says which. Send it back to the executor
like a red test (max 2 cycles). If it is still exit 1 after two cycles, escalate and record
`--status failed --exit 1 --reason "<FAIL line>"`. Exit 2 is a setup problem: escalate (see Exit 2 in
the Ledger section).

Then, when `test.suiteList` is set, run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-tests.py listed` and
record it with `ledger.py record --stage tests-listed --status ran --exit <code>`; exit 1 goes back to
the executor too. When it is not set, record nothing.

**Readonly gate (`standard` and `strict`).** It stops the code from being made green by weakening a
committed test. Before each task record `START=$(git rev-parse HEAD)`. The task's **tests commit** is the
Prosecutor's commit under `strict`. Under `standard` one executor writes the tests and the code, so take it
from git, not from the handoff: the first commit of `git log --reverse --name-only <START>..HEAD`, when it
changes tests and test support files only and is not the only commit. When there is no such commit (a task
without tests, or tests and code in one commit), use `START` itself: the tests that existed before the task
are still protected. Run the gate from the repo root after each executor commit that follows the tests commit
(code, Defender, kill-mutant and fix-cycle commits):
```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-tests.py readonly --tests-commit <tests commit of this task> --all-tests
```
The gate fails when a test file that existed at the tests commit was deleted or renamed, or had a line
removed or changed, and on a skip marker in an added line. A modification that only adds lines passes, so a
kill-mutant test or a regression test appended later passes. Changes that came in with a merge of the main
branch are left out; an edit made in the merge commit itself is not. Record it as
`ledger.py record --stage tests-readonly --status ran --exit 0` on exit 0. Exit 1 lists what changed: send
the `FAIL:` lines back to the executor once, to restore the tests and fix the code, then escalate, recording
`--status failed --exit 1 --reason "<FAIL line>"`. Exit 2 means a commit is not an ancestor of HEAD or git
failed: stop and escalate, recording `--status failed --exit 2 --reason "<message>"`.

A committed test may still be wrong. The executor then returns `TEST_DISPUTE` (see below), or the critic asks
for a test change in a REVISE. Under both profiles a separate `executor` in `mode: test-author` makes that
change in a tests-only commit, and that commit is added with one more `--tests-commit`: from there on the
gate checks the files it touched against it. Never add a commit the implementing executor made to get past
the gate. `NOTE:` lines name old tests that a tests commit itself changed or skipped. They do not fail the
gate; pass them to the Code Critique, which decides whether design.md calls for the change. Ignore a `NOTE:`
on `START`: that commit is not part of the task.

**Boundary gate (when `boundaries` is set).** After each task's tests pass, run
`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-boundaries.py` from the repo root. Exit 0 passes. Exit 1
is handled like a red test: an exit 1 goes back to the executor, max 2 cycles, then escalate. The
`FAIL:` lines are the feedback. Exit 2 means the `boundaries` config or the baseline is malformed:
escalate. When `boundaries` is not set, skip this step.

Under `fast`, after the executor commits, run `<TEST_CMD>` yourself. If it is red, send the output
back to the executor (max 2 cycles), then escalate. Then run the boundary gate above when
`boundaries` is set, then `effort.py fit` (see **Fit** in [Effort](#effort)). Go on to Stage 4b with
`--explore`, else to Stage 4c.

**Known failures.** A red `<TEST_CMD>` (in Stage 3, Stage 4c, the Ledger refresh or `create-pr`) lets the
run continue only when every failing test is known. Run
```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-tests.py known --failing <names>
```
with the failing test names. When it exits 0, the suite is red only on known failures: record
`ledger.py record --stage test --status skipped --reason "red only on known failures; see known-failures"`,
record `ledger.py record --stage known-failures --status ran --exit 0`, and continue. The PR's Testing
section names each tolerated failure with its owner and `expires`. Exit 1 means at least one failure is
unknown: it is a red test, back to the executor as above. Exit 2 is a setup problem: stop and escalate.
Never edit the known-failures file to get green.

**CI decides.** When the full `<TEST_CMD>` cannot finish or be trusted on this machine (it runs out of time,
the machine is overloaded, or the user asked not to run it here), and CI runs the whole suite on the pull
request, do not record it as failed. Run every test file the change adds or touches, and the suites that cover
the changed code, one at a time. When all of them pass, record
`ledger.py record --stage test --status skipped --reason "CI decides: <why>; passed here: <what ran>"` and go
on. The PR's Testing section says the same in an unticked line. A test that fails here is still a red test,
unless it is known or fails the same way on the base commit; name those in the reason. The run is finished
only when CI's full suite is green: red CI is a CI_FAIL (Stage 5). Where CI does not run the whole suite this
rule does not apply.

### 3a. Prosecutor — author the failing tests (`strict`)

Spawn `executor` in `mode: test-author`. It writes failing tests from the design's Test
Scenarios and Failure Modes Matrix, confirms they fail for the right reason (missing
implementation, not broken syntax), and commits tests only. It writes nothing under
`<SOURCE_DIR>` except test files. Its goal is to break any implementation that does not honour
the design.

### 3b. Defender — implement against read-only tests (`strict`)

Spawn a fresh `executor` in `mode: implement` with the committed test files marked
**READ-ONLY**. It implements the minimum code to pass them, refactors, commits. It must not edit,
delete, skip or weaken any assertion in those files. If it believes a test contradicts the
design, it returns a `TEST_DISPUTE` handoff instead of changing the test.

```json
// Handoff expected:
{
  "stage": "executor",
  "status": "SUCCESS | DESIGN_GAP | TEST_DISPUTE",
  "artifacts": {
    "task_id": 3,
    "test_files": ["src/lib/cart-total.test.ts"],
    "files_changed": ["src/lib/cart-total.ts"],
    "test_result": { "total": 15, "passed": 15, "failed": 0 },
    "commit_sha": "abc123"
  }
}
```

**If DESIGN_GAP:** Route back to the spec or plan stage (`--spec-only` or `--design-and-tasks`; revise it yourself by following planner.md, then re-run the Design Gate) for targeted revision, then resume executor. Under `fast` there is no design: stop and ask the user whether to go on at `standard`.

**If TEST_DISPUTE:** Re-run the Prosecutor (under `standard`, spawn a fresh `executor` in `mode: test-author`)
with the dispute (test, quoted design clause, reason). The Prosecutor either fixes the test or defends it by citing the design clause. If the
disagreement survives one round, treat it as a `DESIGN_GAP` and route to the planner. Max 1
dispute round per task; the executor that writes the code never resolves a dispute by editing tests.

### 3c. Mutation Testing Gate (`strict`, or `--mutate`)

Runs after the unit tests pass, when `commands.mutate` (`<MUTATE_CMD>`) is configured and the
profile is `strict`, `pipeline.mutate` is true or `--mutate` was passed. If `<MUTATE_CMD>` is unset, skip the gate
and record the warning in the run notes.

1. Compute the changed source files: `git diff --name-only <base>..HEAD -- <SOURCE_DIR>`,
   excluding test files.
2. Run `<MUTATE_CMD>` scoped to them (substitute `{changed_files}`), so only the diff is mutated.
3. For each surviving mutant, pass the executor (`mode: kill-mutant`) the file, line, and mutation
   description. It writes a failing test that kills the mutant (red), then confirms the mutant is
   caught, with the production code unchanged unless the mutant exposed a real defect. Commit.
4. Re-run the mutation command. Max 2 cycles. A mutant that is provably equivalent (no
   observable behaviour change) is recorded as such, with its reason, and not counted.
5. If mutants still survive after 2 cycles, escalate to the human; do not proceed to Critique.

---

## Code Critique (after the implement tasks)

Skipped under `fast`.

Under `standard` effort with 3 tasks or fewer (never under `strict`), run this once, after the last task,
and pass the changed files of the whole change and the readonly `NOTE:` lines of every task. Otherwise run it after each task.

Spawn `critic` agent with:
- `context`: `"code"`
- Changed source files from the executor's commit
- Architecture + Test Scenarios sections of design.md
- The readonly gate's `NOTE:` lines, when it printed any: for each one the critic answers whether design.md
  calls for the change to that old test, and an uncalled-for change is a REVISE

```json
// PASS:
{ "stage": "critic", "status": "PASS", "artifacts": { "context": "code" } }

// REVISE:
{
  "stage": "critic",
  "status": "REVISE",
  "artifacts": {
    "context": "code",
    "feedback": ["src/lib/cart-total.ts: New persistent-state key not in design.md"]
  }
}
```

**If REVISE:** Pass feedback to executor for fixes (max 2 cycles). Do not proceed to QA until critic passes. The critic runs after the Mutation Gate, so it reviews tests that have already survived mutation.

---

## Stage 4: QA

Skipped under `fast`. After code critique passes, spawn `tester` agent. When Code Critique ran once over the
whole change, spawn one tester with every QA scenario. Pass **only**:
- Domain name + task ID (no task ID for the whole change)
- QA Scenarios section of design.md
- Acceptance Criteria section of requirements.md
- The specific QA scenario to test (all of them for the whole change)
- `verify.cli` from `.claude/sdd/config.json`, when set: the command only, never the feature map.
  The tester starts and drives the app with it.

Do NOT pass: code, diffs, executor reasoning, source file paths.

```json
// PASS:
{ "stage": "tester", "status": "PASS", "artifacts": { "task_id": 3 } }

// FAIL:
{
  "stage": "tester",
  "status": "FAIL",
  "artifacts": {
    "task_id": 3,
    "feedback": "Total not updating after adding items to cart.",
    "screenshots": ["/tmp/fail.png"]
  },
  "metadata": { "cycle": 1 }
}
```

**Fix cycles:**
- On FAIL: pass feedback to executor for fixes (max 3 cycles per task)
- After 3 failures: escalate (see **Escalation** below)

---

## Stage 4b: Explore (optional)

Exploratory QA is off at `light` effort, on at `thorough`, and at `standard` on only when the change affects a
UI or a command a person runs (otherwise the skip reason is `effort standard, no UI or command changed`).
`--explore` and `--no-explore` override that for one run, and `pipeline.explore` sets the repo default. Skip
this stage when explore is off; log `[Orchestrator] Explore: off` and go to the Proof Gate. When explore
is on but the change has nothing to run (docs, config or harness only), skip it too, go to the Proof Gate, and keep the
line `Exploratory QA skipped: <reason>` for the publisher. Under `fast`, Stage 4c comes next. The Proof Gate needs Stage 4b to have run.

**Before spawning:** the working tree must be clean — commit or discard anything earlier stages
left uncommitted, because `qa-engineer` treats every dirty file as the user's work and will not
fix it. Record `START=$(git rev-parse HEAD)`; it is your record, independent of the agent's own.

Spawn `qa-engineer` once, in fix mode, with **only**:
- The feature description and the domain name
- The QA Scenarios section of design.md, as context, not a boundary
- The dev URL resolved from `devServer.url`, and the credential variable names from
  `devServer.credentialEnv`, if any
- When `verify.cli` is set: that command, and the feature map path (`verify.featureMap`, default
  `.claude/verify/feature-map.md`), so it can find features to explore

Do NOT pass: diffs, executor reasoning, tester or critic history.

**What comes back** is the agent's plain-text report (qa-engineer.md step 7): `MODE`,
`COMMITS`, then BUGS FOUND & FIXED (each with its test file and its `test:` and `fix:`
commits), FRICTION NOTED, NOT FIXED (why), CLEAN. There is no JSON handoff. If the report says
it stopped because nothing answered at the dev URL and no `<DEV_HOST_CMD>` is configured,
treat the stage as blocked: keep `Exploratory QA skipped: <its reason>` for the publisher and go to the Proof Gate.

**Checking its fixes** (only when `<START>..HEAD` is not empty):
1. Spawn `critic` (`context: "code"`) with the output of `git diff <START>..HEAD` inline (the
   critic cannot run git), the bug list from the report, the
   Architecture and Test Scenarios sections of design.md, and these criteria: each fix is
   minimal and targets one reported bug; each bug has a regression test; nothing else changed.
   These are bug fixes found by exploration, so "scope limited to the assigned task" means
   "limited to the reported bug".
2. On REVISE there is no second round with `qa-engineer` (it has no resume input and would
   re-explore from scratch). For each bug the critic rejects, revert
   both its `test:` and `fix:` commits (`git revert --no-edit <fix> <test>`, never a history rewrite; revert all of
   `<START>..HEAD` if the commits cannot be told apart) and move the bug to NOT FIXED with the
   critic's reason. Then record its `after` as NOT FIXED: `proof.py add --agent qa-engineer --bug <id> --phase after --kind output --text "NOT FIXED: <reason>"`.
3. Run `<TEST_CMD>`. If it fails, revert the commits of the bug whose test or fix breaks it the
   same way, and re-run until green; if it still fails, revert all of `<START>..HEAD`. Each bug reverted here gets the NOT FIXED `after` from step 2.
4. Keep the final report, with those moves applied, for Stage 5.

Exploration findings never send the pipeline back to the planner or the executor: a bug that
needs a product decision stays in the report.

---

### Proof Gate

Runs after Stage 4b and before Stage 4c under `standard` and `strict`, also when Stage 4b was
skipped or blocked. Under `fast` it runs only when Stage 4b ran (`--explore`), without `--design`:
a fast change has no design, so only bug pairs and the manifest are checked. Under `fast` without
`--explore` it is skipped: log `[Orchestrator] Proof Gate: skipped (profile fast)`.

Run the gate from the repo root, in this order:

1. **Nothing to run.** When the change is docs, config or harness text only, there is no QA
   Scenario and no bug. Run `skip` first, with the reason:
   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proof.py skip --reason "<reason>"
   ```
2. **Check.** Run the check. After a `skip`, it prints `SKIPPED: <reason>` and exits 0. Otherwise:
   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proof.py check --design docs/specs/<domain>/design.md
   ```
   Under `fast`, run `check` with no `--design`:
   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proof.py check
   ```

On exit 0 the gate passes: go to Stage 4c. On exit 1, route each `FAIL:` line by its kind:

- **Scenario failure** (a `FAIL:` line names a QA Scenario with no entry): send that scenario back
  to the `tester`, with the Stage 4 inputs and the scenario title. It records proof for it with
  `proof.py add --agent tester --scenario "<exact QA scenario title>"`. Then run the gate again.
- **Bug-pair failure** (a `FAIL:` line names a bug with only a `before` or only an `after`): the
  orchestrator records the missing side from the qa-engineer's report with `proof.py add --agent
  qa-engineer --bug <id> --phase <side>`. If the report gives no file for the fixed side, revert that
  bug's `test:` and `fix:` commits and record its `after` as NOT FIXED: `proof.py add --agent qa-engineer --bug <id> --phase after --kind output --text "NOT FIXED: <reason>"`. Then run the
  gate again.
- **Manifest failure** (a `FAIL:` line names the manifest itself: not JSON, unknown version or a
  duplicate id): the orchestrator re-runs the failed `proof.py add` with the same arguments. Then
  run the gate again.

**Retry.** The gate gets one retry. Send the missing proof back once, as above. If the second run
exits 1, stop the run: tell the user which scenarios lack proof (name them from the `FAIL:` lines)
and do not go to Stage 4c.

---

## Stage 4c: Review

Every profile runs this stage. It is the diff review that replaces a human's first read, with a
proof-of-bug rule so a review cannot block the pipeline on speculation. A review converges in at
most two passes, and `${CLAUDE_PLUGIN_ROOT}/scripts/gate-review.py` enforces the rules.

**Before starting:** the working tree must be clean (commit or discard what earlier stages left),
because review-diff reads the committed change.

1. **Pass 1.** Run `/sdd:review-diff` (read-only; it writes `.review/findings.json`). Under `strict`, run
   `/sdd:review-diff --second-opinion` instead (at `thorough` effort too): the skill then runs a second reviewer after its own pass and
   records `review-second` (`ledger.py record --stage review-second`) as ran or skipped with the printed
   reason, or as failed on exit 2. The second opinion runs on the audit pass only, never on pass 2. Then:
   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-review.py .review/findings.json
   ```
   Record the gate's result with `ledger.py record --stage review --status ran --exit <code>` on exit 0. On any other
   exit, record `--status failed --exit <code> --reason "<first FAIL line>"`. If the gate fails on the file
   itself (a `high` finding without a reproduction, a verdict that contradicts the findings, a malformed
   field), run `/sdd:review-diff` once more with the printed problems; the reviewer downgrades unprovable
   highs rather than inventing proof. If it still fails, record `review` failed and escalate.
2. **Verdict `pass`:** go to the Ledger refresh, then Stage 5. Carry the summary and any `medium` / `low`
   findings to the publisher as non-blocking review notes.
3. **Verdict `revise`:** keep pass 1 with `cp .review/findings.json .review/pass1.json`. For each
   `high` finding, spawn `executor` (`mode: full`) with the finding's file, line, failure scenario
   and reproduction only: it turns the reproduction into a failing test, commits the test, fixes the code, and
   commits. Run the readonly gate on the fix, as for a task in Stage 3. Do not pass the review transcript or other findings.
4. **Pass 2.** Run `/sdd:review-diff --verify` (no `--second-opinion`: the second opinion runs on the audit pass only), then:
   ```
   python3 ${CLAUDE_PLUGIN_ROOT}/scripts/gate-review.py .review/findings.json --previous .review/pass1.json --final
   ```
   Record `review` again with this gate's exit code, so the latest `review` entry is the final verdict. The
   gate checks that pass 2 follows the fix commit on the same base, lists only unresolved highs and proven
   regressions, and ends in `pass`. If it fails, record `review` failed and escalate with the remaining
   findings; there is no third pass and no new speculative findings in pass 2.
5. Run `<TEST_CMD>` after any fix commit; red goes back to the executor once, then escalate, unless every failing
   test is known (see Known failures in Stage 3).

## Ledger refresh

Runs after the last fix commit of Stage 4c, or straight after Stage 4c when there was none, and before
Stage 5. It makes the ledger fresh at the final HEAD, so `ledger.py check` can pass. It runs again after
any later code commit: a create-pr 2d fix or a CI_FAIL fix (see CI_FAIL in Stage 5). The per-task stages
(`tests-ran`, `critique`, `qa`, `explore`) stay as recorded: each passed on its own commit, and `review`
is checked against the whole final diff. Start with `effort.py fit`: a later fix can make the change too big or
touch a sensitive file, and a raise adds stages to run first (see **After a raise** in [Effort](#effort)). Every
other stage is recorded again at HEAD:

1. `readiness`: run `gate-readiness.py --profile <profile>` and record it.
2. `lint`: run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/evidence.py lint`, which finds the linter and records the
   result itself. Exit 1 is a failing check: back to the executor.
   `design`, `boundaries`, `mutation` and `proof`: where the stage ran earlier in this run, run its
   command again at HEAD (`gate-design.py`, `gate-boundaries.py`, `<MUTATE_CMD>` on the changed files,
   `proof.py check`) and record the result. Where a skip was recorded, record it again with
   the same reason.
3. `tests-listed` and `tests-readonly` (standard, strict): run `gate-tests.py listed`, and run
   `gate-tests.py readonly --tests-commit C1 --tests-commit C2 ... --all-tests` with the first task's `START`
   and every tests commit of the run (each task's, each accepted dispute's, and the `test:` commits of Stage 4b
   and Stage 4c that were not reverted), then record them. Appended regression tests pass this check. Where skipped, record the skip again.
4. `test`: run `<TEST_CMD>` at HEAD and record it, with the known-failures rule when it is red, or by the
   CI decides rule in Stage 3.
5. `review`: if a code commit came after the last `review` record, the review is stale. Run the verification
   pass on the new commits. Keep the last audit pass as `.review/pass1.json` (copy `.review/findings.json` there only when its `pass_mode` is `audit`; after an earlier verification pass, `.review/pass1.json` already holds it, and `gate-review.py` accepts only an audit pass as `--previous`). Run `/sdd:review-diff --verify`
   (no `--second-opinion`), then `gate-review.py .review/findings.json --previous .review/pass1.json --final`,
   and record `review` at the new HEAD with that gate's exit code. A failed gate is recorded failed, and the run
   escalates. If no code commit came after the last `review` record, the record stands.
6. Run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/ledger.py check --profile <profile>` from the repo root.
   Exit 0 goes on to Stage 5. Any other exit stops the run: tell the user which `FAIL:` lines remain (or
   which setup problem exit 2 names), and do not publish.

---

## Stage 5: Publish

Follow `${CLAUDE_PLUGIN_ROOT}/agents/publisher.md` yourself with the inputs below:
- Domain name and domain path (`docs/specs/<domain>/`); under `fast` there is none, so skip the
  domain-doc steps and draft the description from the change description and the commits
- When explore was on: the Stage 4b report, or its `Exploratory QA skipped: <reason>` line,
  for an "Exploratory QA" section of the PR description
- The Stage 4c summary and non-blocking findings, for the "Review notes" section
- create-pr reuses the Stage 4c findings (the `/prepare-docs` checkpoint commit only touches documentation) and runs the checks once at the final HEAD (its Step 2)

```json
// SUCCESS:
{
  "stage": "publisher",
  "status": "SUCCESS",
  "artifacts": { "pr_url": "https://github.com/.../pull/N", "ci_status": "passing" }
}

// CI_FAIL:
{
  "stage": "publisher",
  "status": "CI_FAIL",
  "artifacts": {
    "pr_url": "https://github.com/.../pull/N",
    "diagnosis": "code issue | infra flake | unknown"
  },
  "next_action": "executor | escalate"
}
```

**If CI_FAIL (code issue):** route to executor for fixes. A fix is a code commit after the Ledger refresh, so before the push the Ledger refresh runs again (its step 5 runs the verification pass on the fix and re-records `review` at the new HEAD), then `ledger.py check --profile <profile>`, and only then the publish stage is re-run and pushes. Without this, CI's ledger check fails on the stale entries. At most three code fix rounds per PR; after the third, escalate. publisher.md
hands a code failure to the orchestrator, which is this session; it routes the failure to the
executor itself.

## Ledger

Each gate and stage writes one entry to `.review/ledger.json` with `ledger.py record`: ran (with its exit
code) or skipped (with a reason). An optional check that is off, because its setting is missing or the profile
or effort does not run it, gets no entry: `lint`, `boundaries`, `tests-listed`, `mutation` (except under
`strict`) and `review-second`. A stage the profile requires is
always recorded. Record a result after the
commit it attests, never on a dirty tree. The step that runs a gate records it:

| Step | Record |
|---|---|
| Stage 0 Readiness | `ledger.py record --stage readiness` |
| Design Gate, after its commit | `ledger.py record --stage design` |
| Test gates, after each executor task | `ledger.py record --stage tests-ran` and `ledger.py record --stage tests-listed` |
| Boundary Gate | `ledger.py record --stage boundaries` |
| Readonly gate (standard, strict) | `ledger.py record --stage tests-readonly` |
| Mutation Gate | `ledger.py record --stage mutation` |
| Code Critique, per task or once for the whole change | `ledger.py record --stage critique` |
| Stage 4 QA, per task or once for the whole change | `ledger.py record --stage qa` |
| Stage 4b Explore | `ledger.py record --stage explore` |
| Proof Gate | `ledger.py record --stage proof` |
| Stage 4c review, after each `gate-review.py` run | `ledger.py record --stage review` |
| Stage 4c second opinion | `ledger.py record --stage review-second` |
| Known-failures check | `ledger.py record --stage known-failures` |
| `<TEST_CMD>` runs | `ledger.py record --stage test` |
| Ledger refresh | the stages it lists, again at the final HEAD |
| `create-pr` Step 2 | `ledger.py record --stage review`, `ledger.py record --stage test`, `evidence.py lint` (records `lint`), `ledger.py record --stage pre-pr` |

**Verdicts.** The critic and the tester record what they decided. A PASS (or an exit 0 gate) is
`--status ran --exit 0`. A REVISE or FAIL that is still there after the retry budget, or an escalation,
is `--status failed --reason "<verdict and the open issue>"`. A REVISE in the middle of the budget is not
recorded; the latest entry is what counts.

**Exit 2.** Exit 2 from a gate script is a usage or setup problem (a bad config or argument, a missing
file, a git failure). It is never a red test and is never retried as one. Stop, escalate, and record the
stage as `--status failed --exit 2 --reason "<message>"` when a record makes sense.

`create-pr` and the publisher render the ledger into the PR description with `ledger.py render`. CI checks
the same ledger with `ledger.py check`.

## State Machine

The cycle numbers are the `thorough` caps; `effort.py spend` decides whether a round is left (see [Effort](#effort)).
With one critique and QA pass over the whole change, IMPLEMENTATION runs for every task first.

```
READINESS        → exit 0 → SPEC (fast: IMPLEMENTATION)
READINESS        → exit 1 → ESCALATION (strict refusal; no Stage 1)
READINESS        → exit 2 → ESCALATION (setup problem)

SPEC             → SUCCESS (interactive) → SPEC GATE → PLANNING
                 → SUCCESS (autonomous)  → PLANNING
                 (fast: skipped)         → IMPLEMENTATION
PLANNING         → SUCCESS          → DESIGN_GATE
                 → DESIGN_GAP       → SPEC or PLANNING (targeted revision)

DESIGN_GATE      → exit 0           → IMPLEMENTATION(task 0)
                 → exit 1 (cycle<2) → PLANNING (revise design.md)
                 → exit 1 (cycle=2) → ESCALATION

IMPLEMENTATION   → COMPLETE         → BOUNDARY_GATE(task N) (test gates run first: TEST_GATES)
                 → DESIGN_GAP       → SPEC or PLANNING (targeted revision)

TEST_GATES       → exit 0 (or not set) → READONLY(task N) (standard, strict) | BOUNDARY_GATE(task N) (fast)
TEST_GATES       → exit 1 (cycle < 2) → IMPLEMENTATION(task N, retry)
TEST_GATES       → exit 1 (cycle == 2) → ESCALATION
TEST_GATES       → exit 2 → ESCALATION (setup problem)

READONLY (standard, strict) → exit 0 → BOUNDARY_GATE(task N)
READONLY (standard, strict) → exit 1 (cycle < 2) → IMPLEMENTATION(task N, retry)
READONLY (standard, strict) → exit 1 (cycle == 2) → ESCALATION
READONLY (standard, strict) → exit 2 → ESCALATION (setup problem)

BOUNDARY_GATE (standard, strict) → not set or exit 0 → CODE_CRITIQUE(task N)
                 → exit 1 (cycle < 2) → IMPLEMENTATION(task N, retry)
                 → exit 1 (cycle == 2) → ESCALATION
                 → exit 2 → ESCALATION
BOUNDARY_GATE (fast) → not set or exit 0 → EXPLORING (--explore) | REVIEWING
                 (fast) → exit 1 (cycle < 2) → IMPLEMENTATION(task N, retry)
                 (fast) → exit 1 (cycle == 2) or exit 2 → ESCALATION

CODE_CRITIQUE    → PASS             → QA(task N)
                 → REVISE (cycle<2) → IMPLEMENTATION(task N, retry)
                 → REVISE (cycle=2) → ESCALATION

QA               → PASS + more tasks → IMPLEMENTATION(task N+1)
                 → PASS + done       → EXPLORING (explore on) | PROOF_GATE (explore off, standard or strict) | REVIEWING (fast without explore)
                 → FAIL (cycle < 3)  → IMPLEMENTATION(task N, retry)
                 → FAIL (cycle == 3) → ESCALATION

EXPLORING        → skipped / blocked → PROOF_GATE (skip reason attached)
                 → report            → CHECK_FIXES (critic + <TEST_CMD>)
CHECK_FIXES      → PASS              → PROOF_GATE (report attached)
                 → REVISE / red      → revert those bugs' test + fix commits → PROOF_GATE

PROOF_GATE       → pass (exit 0)     → REVIEWING
                 → FAIL (cycle < 2)  → tester or orchestrator adds the missing proof → PROOF_GATE
                 → FAIL (cycle == 2) → ESCALATION (name the scenarios without proof)

REVIEWING        → pass 1 pass       → PUBLISHING
                 → pass 1 revise     → FIXING_FINDINGS (executor, highs only) → pass 2
                 → pass 2 pass       → PUBLISHING
                 → pass 2 revise / gate-review fails → ESCALATION (no third pass)

FIT (after the last task) → exit 0 → the next stage
FIT              → exit 4, raised → READINESS record, then the stages the new level adds
FIT              → exit 4, kept   → the next stage
FIT              → exit 2 → ESCALATION (setup problem)

LEDGER_REFRESH  → FIT raised → the stages the new level adds → LEDGER_REFRESH (to thorough: REVIEWING first)
LEDGER_REFRESH  → check exit 0 → PUBLISHING
LEDGER_REFRESH  → check exit 1 or 2 → ESCALATION (do not publish)
LEDGER_REFRESH  → review stale (code after last review) → REVIEWING (pass 2)

PUBLISHING       → SUCCESS           → DONE
                 → CI_FAIL (code, round < 3) → IMPLEMENTATION(fix) → PUBLISHING
                 → CI_FAIL (code, round < 3) fix committed → LEDGER_REFRESH → PUBLISHING
                 → CI_FAIL (code, round = 3) → ESCALATION
                 → CI_FAIL (infrastructure) → re-run once → DONE | ESCALATION
```

---

## Post-run reflection

After Stage 5 (and after `/sdd:fix-pr` when it finishes a PR), run one lightweight retro. It
looks at what the run changed or struggled with and proposes a rule or gate change; it never
edits the harness itself.

1. List the notable harness-relevant events (a gate that fired, a critic loop that needed a
   second round, a skipped stage, a rule the run worked around). Give each a verdict:
   `helped | hurt | no observed effect | confounded`. Prefer `confounded` whenever several things
   changed at once or a single run is all that stands behind the difference. A PASS verdict or a
   merged PR does not establish that a change helped.
2. Emit at most one entry, or the single line `NO_ENTRY`:

   ```
   cue: <the shape of situation, not this task's facts>
   lesson: <a proposed rule or gate change naming the component: skill, script, hook, standard>
   evidence: <the events above it rests on>
   confidence: low | medium | high
   ```
3. A lesson names its component, so it is one step from a `Gate`-column row in
   [harness.md](harness.md#rules-in-this-document). Report it in the final summary as a
   proposal; do not write it into rules, memory or config unprompted.

`NO_ENTRY` is the expected answer for an uneventful run.

---

## Context Engineering Rules

| Stage | Receives | Never receives |
|-------|----------|----------------|
| planner (spec) | feature description, mode, existing docs, this conversation | code, test files |
| planner (plan) | requirements.md, mode, existing docs, this conversation | code, test files |
| executor | design.md (Architecture + Test Scenarios), tasks.md, one task ID | other tasks' diffs, tester history |
| executor (gate retry) | the failing gate's `FAIL:` lines, one task ID | Prosecutor reasoning, other tasks' diffs, gate output beyond the `FAIL:` lines |
| critic (code) | changed source files, design.md (Architecture + Test Scenarios), the readonly gate's `NOTE:` lines | other tasks' diffs, tester feedback |
| tester | design.md (QA Scenarios), requirements.md, target scenario, `verify.cli` command when set | code, diffs, executor reasoning, feature map |
| qa-engineer (Stage 4b) | feature description, domain, design.md (QA Scenarios, as context), dev URL, credential variable names, `verify.cli` and feature map path when set | diffs, executor reasoning, tester or critic history |
| critic (code, Stage 4b) | `git diff <START>..HEAD` inline, bug list, design.md (Architecture + Test Scenarios), bug-fix criteria | the exploration transcript |
| executor (Stage 4c fix) | one high finding's file, line, failure scenario and reproduction | other findings, the review transcript |
| publisher | domain, domain path, Stage 4b report or skip reason when explore was on, Stage 4c summary | agent transcripts (it has none) |

---

## Rules

- Specs always come first — no code before Stage 2 completes (except under `fast`, which has no spec by design)
- Critic review is embedded in the planning stages for spec/design; the orchestrator manages code critique directly
- TDD is embedded in executor — red → green → refactor per task
- Tester is adversarial — its job is to find problems
- Domain specs are the single source of truth; route gaps back to spec, never resolve silently
- CI must pass before reporting DONE
- Gate scripts decide what a script can decide; a failing gate is fixed at its source, never skipped or edited
- A gate script's exit 2 is a setup problem: stop and escalate; it is never a red test

**Escalation** (any `ESCALATION` in the state machine): tell the user which budget ran out, which
gate keeps failing or which design gap needs a decision, and wait for them.

---

## Spec gate

Interactive mode only; `--autonomous` has no gate, and `fast` has no spec. `requirements.md` is at
`Review` and has passed the critic.

Show the user the requirements path and a short summary, and ask them to approve or say what to
change. On changes, revise requirements.md yourself, re-run the critic loop and ask again. On
approval, set the `**Status:**` line of `requirements.md` to `Approved` and continue with Stage 2.
