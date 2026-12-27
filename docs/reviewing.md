# Reviewing the pipeline's work

A `/sdd-ship` run checks itself at every stage, but you still own the result. This page says
where your attention pays off, what to look at in each thing the run produces, and what to push
back on. The stages themselves are explained in [The pipeline, stage by stage](pipeline-stages.md).

- [Where you review](#where-you-review)
- [The spec: requirements.md](#the-spec-requirementsmd)
- [The design: design.md](#the-design-designmd)
- [The tests and the code](#the-tests-and-the-code)
- [QA evidence and exploratory QA](#qa-evidence-and-exploratory-qa)
- [The diff review](#the-diff-review)
- [The pull request](#the-pull-request)
- [When the run escalates](#when-the-run-escalates)
- [How to push back](#how-to-push-back)

---

## Where you review

**What this picture shows:** the two points where a run needs you (approving the spec, and
reviewing and merging the PR), one optional read, and the points where an escalation can stop the
run for a decision. Under each review point: the questions worth asking there.
**Why it matters:** your time is worth most at the two ends. At the spec you can still change
what gets built at almost no cost. At the PR you have the evidence the run collected, so you
judge that evidence rather than re-doing the run's checks.

![Where you review: approve the spec after stage 1, optionally skim design.md after the plan, review and merge the PR at the end; escalations from the build, proof gate or diff review stop the run for your decision](assets/how-it-works/18-where-you-review.excalidraw.svg)

| When | What you do | How long it should take |
|---|---|---|
| After stage 1, the spec gate | Approve `requirements.md` or say what to change | A few minutes; it is short on purpose |
| After stage 2 (optional) | Skim `design.md`, mainly its failure modes and QA scenarios | A few minutes, for risky changes |
| Any time the run escalates | Answer the question it asks | Depends on the decision |
| After stage 5 | Review the PR and merge it | Start with the evidence sections, then the diff |

With `--autonomous` there is no spec gate, so the PR is your only review point. Read the spec in
the PR's Related section before the code.

---

## The spec: requirements.md

The spec is the contract every later stage is checked against: the tests, the critic and the
tester all work from it. A wrong spec produces a well-tested wrong feature.

Look at:

- **Problem Statement and Goals.** Is this the problem you meant? Would you recognise it in the
  words of whoever asked for it?
- **Out of Scope.** Anything listed here will not be built. Anything missing from it may be.
- **Acceptance criteria.** Each one is a Given/When/Then a person could check by hand. Read them
  as the tester will: if a criterion cannot fail, it tests nothing.
- **Edge cases.** Empty input, a slow network, a second user doing the same thing at once.
  Whatever you would ask about in a planning meeting, ask here.

Push back when a criterion is vague ("should be fast", "handles errors gracefully"), when a goal
has no criterion, or when the spec describes a solution instead of a need. Acceptance criteria
freeze once the design is approved; changing them later is a recorded decision, not an edit.

---

## The design: design.md

The design says how the feature will be built and how it will be tested. Reading it is optional,
but worth a few minutes for anything risky.

Look at:

- **Decisions.** Each choice with its reason and the options it rejected. Do you agree with the
  trade-off?
- **Failure Modes & Degradation Matrix.** What happens when a dependency is down, a request is
  slow, two writes collide or a payload is too large. Every row should name a test. Under
  `strict` the matrix must cover transport, concurrency and boundaries.
- **QA Scenarios.** These are what the tester runs from the outside, and what the proof gate
  needs evidence for. Are they the things a real user would try?

Push back when a failure mode you care about is missing, or when a QA scenario only restates a
unit test.

---

## The tests and the code

In the PR's commits, each task has a **tests commit** followed by a **code commit**. That order
is what test-first looks like in history, and it is what makes the review quicker.

Look at:

- **The tests commit first.** Read the tests on their own: do they check the acceptance
  criteria, including the unhappy paths? A test that would pass against an empty function is not
  a test.
- **Then the code commit.** Does it do what the tests ask, and no more?
- **Changes to old tests.** The read-only gate stops a task from weakening a committed test.
  When a test genuinely had to change, it was done in a separate tests-only commit and the critic
  judged whether the design called for it. Those commits deserve a careful look.

Push back on code that touches files the tasks do not mention, on mocks that stand in for the
thing being tested, and on tests that assert implementation details instead of behaviour.

---

## QA evidence and exploratory QA

The tester never saw the code, so its PASS means "it works from the outside". The proof is what
lets you check that claim without running the app yourself.

Look at:

- **The Proof section of the PR.** One entry per QA scenario: a screenshot, a recording or the
  command output. Open the ones for the scenarios you care most about. Does the evidence actually
  show the scenario passing?
- **Bug pairs.** For each bug exploratory QA fixed there is a `before` (the bug happening) and an
  `after` (it no longer does), plus a regression test.
- **The friction report.** Things that work but feel wrong: confusing wording, an extra step, a
  slow screen. The run reports these and does not change them, so they are yours to decide.
- **The skip line.** If exploratory QA did not run, the Testing section says why. "Docs only" is
  fine; "nothing answered at the dev URL" means nobody tried the app.

---

## The diff review

Before the PR opens, `/sdd-review-diff` reads the whole change the way a reviewer would. Its
findings are in `.review/findings.json` locally, and the summary is in the PR's Review notes.

Severities:

| Severity | Means | What happened to it |
|---|---|---|
| `high` | A bug the reviewer could reproduce or trace exactly | Fixed test-first before the PR opened, then checked in pass 2 |
| `medium` | A real defect on a less likely path, or a missing test | Listed in Review notes; your call |
| `low` | Worth fixing, harmless if not | Listed in Review notes; your call |

A high finding must come with a reproduction, so the review cannot block the run on speculation.
Read the medium findings in Review notes and decide whether each one belongs in this PR or a
follow-up. Under `strict` or `thorough`, a second reviewer adds its own pass.

---

## The pull request

**What this picture shows:** each section of the PR description and where its content comes from.
**Why it matters:** every section is generated from something the run recorded, not written from
memory, so you can trace any claim in the PR back to a file or a gate.

![Anatomy of the pull request: Summary, Risk and Changes come from requirements.md and design.md; Testing from QA and exploratory QA; Verification from the run ledger; Proof from the proof manifest; Cost from the effort script; Review notes from the diff review](assets/how-it-works/19-pr-anatomy.excalidraw.svg)

A good reading order:

1. **Summary and Risk.** What changes, the risk tier, and how to undo it. If the risk tier
   surprises you, stop and find out why.
2. **Verification.** One line says what was checked. Below it is a line for each check that failed, was
   skipped or is missing. The folded table has every gate with the commit it ran on. CI checks the same ledger, and fails when a required stage is missing, failed
   or older than the final commit. Read those lines first.
3. **Testing.** QA scenarios run, exploratory QA or why it was skipped, and any known failures,
   each with an owner and an expiry date.
4. **Proof.** As above: open the evidence for the scenarios that matter most.
5. **Review notes.** Where to start reading, the risky parts, and the non-blocking findings.
6. **Cost.** Time, fix rounds and tokens per stage. A stage that used all its rounds is a hint
   about where the change was hard.
7. **The diff.** Tests commit, then code commit, task by task.

Then merge it yourself. Merging is never automated.

---

## When the run escalates

An escalation means a budget ran out, a gate keeps failing, or the design has a gap only you can
close. The run says which, and waits.

| The run says | Usually means | Good answers |
|---|---|---|
| The critic still asks for changes | The spec or design has an open question | Decide it, or accept the critic's points as review notes |
| A design gap | The executor found a question the design does not answer | Answer it; the run revises the plan and goes on |
| QA keeps failing | The behaviour or the scenario is wrong | Say which: fix the code, or record a decision to change the scenario |
| Missing proof | A scenario has no evidence after one retry | Check whether the scenario can be run at all; fix the scenario or the dev setup |
| `strict` refuses to start | A required gate has nothing behind it | Set the command it names (for example a mutation command), or run `standard` |
| Time limit reached | The run used its effort's minutes | Extend it, or stop and keep the branch as it is |

Never answer by asking the run to skip the gate: it will not, and a gate that keeps failing is
usually right.

---

## How to push back

| Where | How |
|---|---|
| At the spec gate | Reply in the session with what to change. The run revises the spec, re-runs the critic and asks again |
| On the design | Say what to change before the build starts; the run revises the plan and re-runs the design gate |
| On the open PR | Leave review comments, then run `/sdd-fix-pr` to address them, or fix it yourself |
| On a large PR | Run `/sdd-triage-pr` for a reading order: what to read closely and what is safe to skim |
| On a repeated mistake | Run `/sdd-codify` to turn your correction into a check that fails next time |
