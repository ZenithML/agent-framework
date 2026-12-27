# Fewer checks — Design

**Status:** Approved
**Last Updated:** 2026-12-26

## Decisions

| Decision | Why | Rejected |
|---|---|---|
| Remove, not hide behind a setting | A setting nobody sets is what this change is about | Keep the scripts and drop the docs |
| An old config is ignored, with one note for `pipeline.profile` only | It is the one old setting that changed how careful a run was. The others did nothing where they were unset, and the review found no run that used them | Fail on unknown settings |
| Do not map `strict` to `thorough` for the run | A silent change of time limit and cost would surprise; the note says what to set | Read `pipeline.profile` as an effort |
| `ledger.py` keeps `strict` as another name for `standard`, for reading only | Open pull requests must still pass CI after an upgrade | Fail them |
| Keep the profiles `fast` and `standard` inside the scripts | They are the two lists of required stages, and the ledger line in old and new pull requests names them | Rename them to effort levels |
| Keep executor mode `test-author` | A test that the design contradicts must be fixed by someone who did not write the code | Let the implementing executor edit it |

## What a run loses

Nothing checks any more that a test suite is in the list of suites the test command runs.
`gate-tests.py ran` runs the added files, and says so when that does not show that the full command runs them.
Nothing plants bugs in the code by machine to see if a test notices. The critic is still asked to name a
branch or return that no test would notice.

## Test Scenarios

| Scenario | Covers |
|---|---|
| Removed names appear nowhere in the plugin | FC-1 |
| A config with every old setting gives the same readiness output as a bare one | FC-3 |
| Old profile setting with and without an effort | FC-4 |
| A `strict` body with `mutation` and `boundaries` stages passes and fails like `standard` | FC-5 |
| The runbook's readiness stage has no refusal | FC-7 |
| `--profile strict` | FC-8 |
