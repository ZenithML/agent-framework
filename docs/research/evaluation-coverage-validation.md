# Required evaluation coverage must resolve

A temporary copy of the passing `evals_present` fixture with
`evals_required: ["misspelled-skill"]` exited 0 and printed that no skills were
listed. Removing the last required skill directory also bypassed the check.
Neither case means evaluation coverage was intentionally disabled.

The gate now validates the coverage list and resolves every configured name
against discovered skills. Missing names produce findings even when there are
no skills left. An explicitly empty list still opts out, and an absent key
still defaults to all discovered skills. This preserves gradual adoption and
keeps the existing coverage ratchet useful.

Regression cases cover an unknown name alone, a mixed valid/unknown list,
deletion of the final required skill, malformed lists, explicit opt-out and
default discovery. No plugin behavior changes; this is a tooling bug fix.

[Agent Skills evaluation guidance](https://agentskills.io/skill-creation/evaluating-skills)
starts from explicit cases for each skill. A coverage name that resolves to no
skill cannot establish that coverage. Static checks still do not measure model
quality; they only ensure the required artifacts exist and are checked.
