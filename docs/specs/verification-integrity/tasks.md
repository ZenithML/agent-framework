# Verification Integrity — Tasks

**Source:** [requirements.md](requirements.md) | [design.md](design.md)
**Last Updated:** 2026-12-03

Per-task issues are not used for this domain; the PR links the spec. Order follows the agreed
priority: readiness, test gates, ledger, independent checks, escapes.

## Tasks

- [x] 1. `gate-readiness.py` (VI-1.1 to VI-1.7) with `tests/test_gate_readiness.py`
- [x] 2. `gate-tests.py` `ran`, `listed`, `known` (VI-2.1 to VI-2.7); schema `test.suiteList`, `test.suiteExclude`; tests in `tests/test_gate_tests.py`
- [x] 3. `ledger.py` `record`, `render`, `check` (VI-3.1, VI-3.2, VI-3.4 to VI-3.8) and `proof.py add` records `head` with a Commit column in `list --md` (VI-3.3); tests in `tests/test_ledger.py` and `tests/test_proof.py`
- [x] 4. `gate-tests.py readonly` (VI-4.1 to VI-4.3) and `second-opinion.py` (VI-4.5 to VI-4.7); schema `review.secondOpinion`; tests in `tests/test_gate_tests.py` and `tests/test_second_opinion.py`
- [x] 5. `escapes.py` (VI-5.1 to VI-5.6) with `tests/test_escapes.py`
- [x] 6. Pipeline text (VI-1.8, VI-2.8, VI-3.9, VI-4.4, VI-4.8, VI-5.7): ship runbook Stage 0 and Ledger section, test gates, readonly, known failures, state machine; ship, create-pr, publisher, review-diff, codify, sdd-init; contract tests in `tests/test_verification_integrity.py`
- [x] 7. Docs and release: `docs/configuration.md` (new keys, consumer CI step), `docs/plugins.md`, `docs/how-it-works.md`, `docs/INDEX.md`; sdd 0.24.0 in `plugin.json` and `marketplace.json`
