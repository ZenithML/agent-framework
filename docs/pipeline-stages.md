# The pipeline, stage by stage

What happens when you run `/sdd-ship <feature>`: each stage in order, what it is for, who does
the work, what it leaves behind, and when it stops to ask you. Read
[How it works](how-it-works.md) first for the overview; read
[Reviewing the pipeline's work](reviewing.md) for what to check at each stage.

Commands are written as a [flat install](installation.md#flat-copy-recommended) names them
(`/sdd-ship`). Installed as a plugin they are `/sdd:ship`, and in Codex and agy `$sdd-ship`.
The procedure itself is [`ship-runbook.md`](../plugins/sdd/standards/ship-runbook.md); when this
page and the runbook disagree, the runbook wins. This page describes sdd **0.30.0**.

- [Before you start](#before-you-start)
- [The whole run at a glance](#the-whole-run-at-a-glance)
- [How much the run does: profile and effort](#how-much-the-run-does-profile-and-effort)
- [Decide what to build: stages 0 to 2](#decide-what-to-build-stages-0-to-2)
- [Build it, one task at a time: stage 3](#build-it-one-task-at-a-time-stage-3)
- [Check the whole change and ship it: stages 4b to 5](#check-the-whole-change-and-ship-it-stages-4b-to-5)
- [When a run stops and asks you](#when-a-run-stops-and-asks-you)
- [Skills around the pipeline](#skills-around-the-pipeline)

---

## Before you start

Install the harness and run `/sdd-init` once (see [Getting started](../README.md#getting-started)).
After that, a run needs only a sentence:

```
/sdd-ship add CSV export to the reports page
```

The run picks a profile and an effort level from that sentence and tells you which it chose and
why. You can answer with another level. Everything in [Configuration](configuration.md) is for
when the defaults do not fit your repository: you do not need it for a first run.

## The whole run at a glance

**What this picture shows:** every agent that takes part in one run, and the messages between
them, from your sentence to the pull request link.
**Why it matters:** it shows which steps your own session does (writing the spec, design and PR)
and which go to a separate agent with a clean context (the critic, executor, tester and
qa-engineer). That separation is what makes the checks independent.

![Sequence of one run between you, the orchestrator session, critic, executor, tester, qa-engineer and CI, including readiness, the design gate, the test gates per task, the proof gate, the diff review and the ledger refresh](assets/how-it-works/03-ship-run.excalidraw.svg)

The session you typed `/sdd-ship` into is the **orchestrator**. It follows the runbook, but it
never writes product code or tests itself.

## How much the run does: profile and effort

Two settings scale a run. The **profile** decides which risk controls run; the **effort** decides
how much work the run puts into them.

**What this picture shows:** the stages each profile runs, from the shortest (`fast`) to the
most careful (`strict`).
**Why it matters:** a typo fix and a payments change should not cost the same. Choose the
profile by what a mistake would cost, not by how big the change is.

![Three profiles: fast runs readiness, one executor, the existing tests, diff review and publish; standard adds spec and plan, the design gate, per-task tests, critique and QA, exploratory QA and the proof gate; strict adds full failure modes, Prosecutor and Defender, the mutation gate and a second-opinion review](assets/how-it-works/06-profiles.excalidraw.svg)

**What this picture shows:** what changes between the three effort levels.
**Why it matters:** effort is the dial for time and depth inside a profile. It sets the time
limit, how many fix rounds each loop gets, and whether critique and QA run per task or once.

![Effort levels: light implies the fast profile with a 60 minute limit and no critique, QA or exploration; standard has a 180 minute limit, critique and QA once for three tasks or fewer, and exploration only when a UI or command changed; thorough has 360 minutes, critique and QA per task, exploration and a second-opinion review](assets/how-it-works/14-effort.excalidraw.svg)

| You want | Run |
|---|---|
| A small fix, UI tweak or docs change | `/sdd-ship <change> --effort light` (profile `fast`) |
| An ordinary feature (the usual case) | `/sdd-ship <feature>`; the run picks `standard` |
| A change across several areas, or hard to undo | `/sdd-ship <feature> --effort thorough` |
| Payments, auth, data loss, concurrency | `/sdd-ship <feature> --profile strict` |
| No spec approval, straight to a PR | add `--autonomous` (merging is never automated) |

---

## Decide what to build: stages 0 to 2

**What this picture shows:** the stages that run before any code is written, the critic loops
inside them, your approval, and the file each stage leaves behind.
**Why it matters:** most expensive mistakes are building the wrong thing. These stages make the
agent say what it will build, and get that checked by you and by a critic, while changing it is
still cheap.

![Stages 0 to 2: readiness, the spec with a critic loop, your approval, the plan with a critic loop, and the design gate, with what each stage produces](assets/how-it-works/15-stage-decide.excalidraw.svg)

| Stage | Purpose | Who | Leaves behind | Stops for you when |
|---|---|---|---|---|
| 0 Readiness | Know up front which checks can really run in this repository | `gate-readiness.py` | A list of the gates that run or skip, and a warning only when you must act | `strict` finds a required gate with nothing behind it (no test or mutation command) |
| 1 Spec | Agree what "done" means before designing anything | Your session, then a `critic` review loop | `requirements.md`: user stories and Given/When/Then acceptance criteria | Always, in interactive runs: you approve the spec or say what to change |
| 2 Plan | Decide how to build it and how it will be tested | Your session, then a `critic` review loop | `design.md` (architecture, decisions, failure modes, test and QA scenarios) and a local `tasks.md` | The critic keeps asking for changes after the last round |
| Design gate | A mechanical check that the design is complete | `gate-design.py` | Pass, or one `FAIL:` line per gap | The design still fails after its retries |

While planning, the session works from the docs only. It does not read the code, so the design
says what the feature should do rather than describing what the code already does. Under `fast`
there is no spec or plan: the change description is the one task.

---

## Build it, one task at a time: stage 3

**What this picture shows:** what happens to each task in `tasks.md`: tests first, then code,
then a row of gates and two independent reviews.
**Why it matters:** each check catches a different shortcut. The test gates catch tests that
never run; the read-only gate catches code made "green" by weakening a test; the critic catches
code that does not match the design; the tester catches behaviour that does not work, without
ever seeing the code.

![Stage 3 for one task: the executor commits failing tests, then the code; test gates check the new tests ran and every suite is listed; the read-only gate checks committed tests were not weakened; optional boundary and mutation gates; code critique; QA by a tester that never sees the code](assets/how-it-works/16-stage-build.excalidraw.svg)

| Step | Purpose | Who |
|---|---|---|
| Tests, then code | Test-first: the tests say what the code must do before it exists | `executor`, one fresh agent per task |
| Test gates | The new tests actually ran, and every test suite is listed in CI | `gate-tests.py ran`, `listed` |
| Read-only gate | The code did not pass by deleting, editing or skipping a committed test | `gate-tests.py readonly` (`standard`, `strict`) |
| Boundary gate | Code stays inside the module boundaries you declared | `gate-boundaries.py`, only when `boundaries` is configured |
| Mutation gate | The tests catch small planted bugs, so they really test something | `commands.mutate`, under `strict` or `--mutate` |
| Code critique | Someone other than the author reads the change against the design | `critic`, which has no write tool |
| QA | The feature works from the outside, scenario by scenario, with proof | `tester`, which gets no source code |

Under `strict` the tests and the code come from two separate agents with opposite goals, a
Prosecutor and a Defender, so the code cannot be shaped around tests it wrote for itself:

![Strict TDD: the Prosecutor writes failing tests from design.md, the Defender writes the code with tests read-only, and a mutation gate adds tests until no mutant survives before code critique](assets/how-it-works/04-strict-tdd.excalidraw.svg)

If the executor finds the design does not answer a question, it stops and reports a design gap
instead of guessing; the run goes back to the plan. If it believes a committed test is wrong, it
disputes the test rather than editing it, and a separate test author decides.

---

## Check the whole change and ship it: stages 4b to 5

**What this picture shows:** what happens once every task has passed: exploratory testing, proof,
a review of the whole diff, a final re-check, and the pull request.
**Why it matters:** per-task checks look at one piece at a time. These stages look at the change
as a user and a reviewer would, and they leave a record in the PR of what was checked, so you do
not have to take the run's word for it.

![Stages 4b to 5: exploratory QA, the critic checks its fixes, the proof gate, diff review pass 1, fixes for high findings and pass 2, the ledger refresh, publish and CI, then your merge](assets/how-it-works/17-stage-check.excalidraw.svg)

| Stage | Purpose | Who | Leaves behind |
|---|---|---|---|
| 4b Explore | Use the running app like a person would, beyond the planned scenarios | `qa-engineer`; a `critic` checks each fix it makes | Bug fixes, each with a regression test, and a friction report |
| Proof gate | Every QA scenario has evidence, and every fixed bug has a before and after | `proof.py check` | `.review/proof/`: screenshots, recordings, command output |
| 4c Diff review | A first read of the whole diff, as a reviewer would | `/sdd-review-diff` and `gate-review.py` | `.review/findings.json`; a high finding must come with a reproduction |
| Ledger refresh | Re-run the gates at the final commit, so nothing recorded is stale | `ledger.py check` | `.review/ledger.json` |
| 5 Publish | Open the pull request and get CI green | Your session, then CI | The PR, with Verification, Proof and Cost sections |

Exploratory QA runs at `thorough` effort, and at `standard` only when a UI or a command a person
runs changed. A docs-only change has nothing to run, so it records why it skipped. The diff
review gets at most two passes: high findings are fixed test-first between them, and pass 2 may
not raise new speculative findings.

---

## When a run stops and asks you

**What this picture shows:** every loop in the run and how many fix rounds it gets before it
stops.
**Why it matters:** an agent that retries forever wastes time, and one that skips a failing check
ships a bug. A budget forces a third outcome: stop, say what is stuck, and let you decide.

![Retry budgets for every loop: critic revisions, design gate, red tests and gates, code critique, QA, missing proof, diff review passes and CI fixes; a used-up budget or time limit stops and asks you](assets/how-it-works/05-retry-budgets.excalidraw.svg)

When a budget or the time limit runs out, the run tells you which budget, which gate keeps
failing or which design gap needs a decision, and waits. It never skips a gate, edits a gate
script or lowers the profile to get past one. At the time limit an interactive run asks whether
to go on; an autonomous run skips exploratory QA, finishes the required stages and stops on the
first that still fails.

---

## Skills around the pipeline

**What this picture shows:** the other workflows in the plugin and how they connect to
`/sdd-ship`.
**Why it matters:** not every job is "build this feature". These skills start from a correction,
a prototype, a migration or a bug hunt, and most of them hand the change to the same pipeline,
so it gets the same checks.

![Skills around the pipeline: codify and productionize open their changes through /sdd-ship; verify-kit gives the tester and qa-engineer a way to drive the app; bug-hunt and migrate open their own PRs; qa-explore fixes one flow; review-pr, fix-pr and triage-pr work on an open PR](assets/how-it-works/20-around-the-pipeline.excalidraw.svg)

| Skill | Use it when |
|---|---|
| `/sdd-codify` | You corrected the agent and want a check that fails the next time the rule is broken |
| `/sdd-productionize` | A prototype has to become production code, with evidence of what improved |
| `/sdd-migrate` | Code moves to another framework, library or API, with behaviour kept |
| `/sdd-bug-hunt` | You want one area audited for bugs, and the confirmed ones fixed in one PR |
| `/sdd-qa-explore` | You want one flow played with and what breaks fixed |
| `/sdd-verify-kit` | The agents need one command to start and drive your app, and a map of its features |
| `/sdd-review-pr`, `/sdd-fix-pr`, `/sdd-triage-pr` | A pull request is open and needs a review, fixes, or a reading order |

The full list, with every flag, is in [Plugins](plugins.md).
