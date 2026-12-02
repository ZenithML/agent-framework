# Proof and Checks — Tasks

**Source:** [requirements.md](requirements.md) | [design.md](design.md)
**Last Updated:** 2026-12-02

Per-task issues are not used for this domain; the PR links the spec.

## Tasks

- [ ] 1. `scripts/proof.py` (`add`, `skip`, `check`, `list`) with `tests/test_proof.py`
- [ ] 2. `scripts/gate-boundaries.py` with `tests/test_boundaries.py`
- [ ] 3. `scripts/recall.py` (`scan`, `stopwords`) with `tests/test_recall.py`
- [ ] 4. `scripts/feature-map.py` (`check`) with `tests/test_feature_map.py`
- [ ] 5. Pipeline wiring: tester, qa-engineer and publisher role files, ship runbook (boundary step in Stage 3, Proof Gate, tester gets `verify.cli`), config schema (`boundaries`, `verify`); `tests/test_proof_pipeline.py` for the contracts and the stdlib-only imports
- [ ] 6. `codify` and `verify-kit` skills with evals, in `strict_skills` and `evals_required`; routing (AGENTS.md, agent-routing template, `docs/plugins.md`), `docs/INDEX.md`, CI test steps, sdd 0.22.0
