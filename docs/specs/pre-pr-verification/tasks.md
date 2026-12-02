# Pre-PR Verification — Tasks

**Source:** [requirements.md](requirements.md) | [design.md](design.md)
**Last Updated:** 2026-12-02

Per-task issues are not used for this domain; the PR links the spec.

## Tasks

- [x] 1. `evidence.py`: `verify` in `CHECKS`; config schema `commands.verify` and `review.sensitivePaths`; tests in `tests/test_evidence.py` and `tests/test_pre_pr_verification.py` (schema)
- [ ] 2. `create-pr`: Step 2 Verify before push (reuse, checks, run the change, self-review, `--no-verify <reason>`), renumbered steps, Testing from evidence, Risk section and tier rule, Step 8 caps and no-rerun rule, Rules; contract tests in `tests/test_pre_pr_verification.py`
- [ ] 3. Publisher, ship runbook and `sdd-init`: Risk section in the default template, Testing filled by create-pr, infrastructure-only re-run, three-round publish cap; repo `.github/pull_request_template.md`; contract tests
- [ ] 4. Docs: `docs/configuration.md`, `docs/plugins.md`, `docs/research/pre-pr-verification.md`, `docs/INDEX.md`; sdd 0.22.0 in `plugin.json` and `marketplace.json`
