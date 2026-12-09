# Baseline evaluation content validation

The existing `evals_present` gate promises real baseline evaluations, but a
copy of its passing fixture still exited 0 after replacing the purpose and
all scenario queries with empty strings and expected behaviors with `[""]`.
JSON roots and scenario entries of the wrong type could also raise tracebacks.

## Decision

Treat baseline metadata, scenario IDs and queries as nonempty strings, rejecting
placeholder-only values. Expected behavior must be a nonempty array whose every
entry is real text. Validate document, scenario-list and scenario-object shapes
before reading their fields. Preserve the existing minimum of three scenarios,
ID conventions and coverage list. This is a gate correction, not a change to
skill behavior or the evaluation format used by current shipped skills.

Regression tests mutate a passing fixture one field at a time. They verify a
nonzero exit, an actionable field-specific finding and no traceback. Existing
positive fixtures and all shipped evaluations must remain accepted.

## Evidence and limits

[Agent Skills evaluation guidance](https://agentskills.io/skill-creation/evaluating-skills)
defines a case as a realistic prompt and an expected output, with optional input
files. Empty strings provide neither. Its recommendation to start with a small
set including a boundary case supports strengthening existing cases before
adding more paperwork.

This check validates structure and nonempty content. It does not judge whether
an assertion is meaningful, execute a skill or establish model quality. Those
remain behavioral evaluation work; static success must not be reported as a
passing model benchmark.
