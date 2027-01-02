# Docs Index

## Guides

| Guide | Document |
|---|---|
| How it works: diagrams of the pipeline, agents, effort levels, upgrades and layering | [`how-it-works.md`](how-it-works.md) |
| The pipeline, stage by stage: each stage and gate for a new user | [`pipeline-stages.md`](pipeline-stages.md) |
| Reviewing the pipeline's work: what to check at each stage | [`reviewing.md`](reviewing.md) |
| Installation: flat copy, marketplace, vendored copy | [`installation.md`](installation.md) |
| Plugins: `sdd`, `game-art`, `ui-design` and `ci-runner`, and every skill | [`plugins.md`](plugins.md) |
| Configuration: what works without a config, effort levels, sensitive files, the linter | [`configuration.md`](configuration.md) |
| Advanced configuration: every other setting, `sdd-init`, CI ledger check, hosts | [`advanced-configuration.md`](advanced-configuration.md) |
| Branching topologies | [`branching.md`](branching.md) |

## Standards

| Domain | Document | Status |
|---|---|---|
| Branching | [`standards/branching/design.md`](standards/branching/design.md) | Accepted |
| Release | [`standards/release/design.md`](standards/release/design.md) | Accepted |
| PR Review | [`standards/review/design.md`](standards/review/design.md) | Accepted |

## Specs

| Domain | Document | Status |
|---|---|---|
| ci-runner: scale, resource caps, workflow readiness check (0.3.0) | [`requirements.md`](specs/ci-runner/requirements.md), [`design.md`](specs/ci-runner/design.md), [`tasks.md`](specs/ci-runner/tasks.md) | Approved |
| review-triage: risk triage for large PRs (0.11.0) | [`requirements.md`](specs/review-triage/requirements.md), [`design.md`](specs/review-triage/design.md), [`tasks.md`](specs/review-triage/tasks.md) | Approved |
| qa-explore: exploratory QA that finds and fixes bugs (0.14.0) | [`requirements.md`](specs/qa-explore/requirements.md), [`design.md`](specs/qa-explore/design.md), [`tasks.md`](specs/qa-explore/tasks.md) | Approved |
| bug-hunt: static + runtime bug hunt with a gated fix PR (0.14.0) | [`requirements.md`](specs/bug-hunt/requirements.md), [`design.md`](specs/bug-hunt/design.md), [`tasks.md`](specs/bug-hunt/tasks.md) | Approved |
| refactoring: `/sdd:productionize`, `/sdd:migrate`, executor `characterize`/`tidy`, `evidence.py` (0.21.0) | [`requirements.md`](specs/refactoring/requirements.md), [`design.md`](specs/refactoring/design.md), [`tasks.md`](specs/refactoring/tasks.md) | Approved |
| ship-orchestration: inline /ship, planning and publishing in the calling session (0.15.0, 0.16.0; architect mode removed in 0.19.0) | [`requirements.md`](specs/ship-orchestration/requirements.md), [`design.md`](specs/ship-orchestration/design.md), [`tasks.md`](specs/ship-orchestration/tasks.md) | Approved |
| flat-skill-prefix: `sdd-`/`render-` prefix for flat-installed skills, with upgrade migration (0.20.0) | [`requirements.md`](specs/flat-skill-prefix/requirements.md), [`design.md`](specs/flat-skill-prefix/design.md), [`tasks.md`](specs/flat-skill-prefix/tasks.md) | Approved |
| proof-and-checks: proof record and gate, boundary gate, `/sdd:codify` with recall, `/sdd:verify-kit` (0.22.0) | [`requirements.md`](specs/proof-and-checks/requirements.md), [`design.md`](specs/proof-and-checks/design.md), [`tasks.md`](specs/proof-and-checks/tasks.md) | Review |
| pre-pr-verification: `create-pr` verifies before push, Risk section, fix and CI-failure caps (0.23.0) | [`requirements.md`](specs/pre-pr-verification/requirements.md), [`design.md`](specs/pre-pr-verification/design.md), [`tasks.md`](specs/pre-pr-verification/tasks.md) | Approved |
| verification-integrity: gate readiness, test gates, run ledger checked by CI, read-only tests and second-opinion review, escape tracing (0.24.0) | [`requirements.md`](specs/verification-integrity/requirements.md), [`design.md`](specs/verification-integrity/design.md), [`tasks.md`](specs/verification-integrity/tasks.md) | Approved |
| short-lived-docs: `tasks.md` and run scratch stay out of git; the flat installer writes a managed ignore block (0.26.0) | [`requirements.md`](specs/short-lived-docs/requirements.md), [`design.md`](specs/short-lived-docs/design.md) | Approved |
| bench: benchmark task format, SWE-bench and FeatBench converters, validate (bench 0.1.0) | [`requirements.md`](specs/bench/requirements.md), [`design.md`](specs/bench/design.md) | Approved |
| bench-retro: retro report over merged PRs grouped by run-ledger profile (bench 0.2.0) | [requirements.md](specs/bench-retro/requirements.md), [design.md](specs/bench-retro/design.md) | Approved |
| bench-mine: mine merged PRs into candidate tasks, review sheet, curate (bench 0.3.0) | [requirements.md](specs/bench-mine/requirements.md), [design.md](specs/bench-mine/design.md) | Approved |
| run-effort: one effort setting for ship, enforced fix-round and time limits, cost on the PR (0.30.0) | [`requirements.md`](specs/run-effort/requirements.md), [`design.md`](specs/run-effort/design.md) | Approved |
| harness-review: findings per gate in each ship run, numbers per gate over merged PRs, a skill that proposes what to fix, keep, scale or cut (0.31.0, bench 0.4.0) | [`requirements.md`](specs/harness-review/requirements.md), [`design.md`](specs/harness-review/design.md) | Approved |
| fewer-checks: mutation, import-rule and test-list checks, the second reviewer and the `strict` profile removed (0.35.0) | [`requirements.md`](specs/fewer-checks/requirements.md), [`design.md`](specs/fewer-checks/design.md) | Approved |
| game-art: the `render` plugin becomes `game-art`, a game art package: 3D in Blender, 2D, budgets for PC and VR (0.36.0, game-art 0.4.0); connecting the art skills to a repository's pipeline (game-art 0.5.0); levels, pixel characters and the world of each game (game-art 0.6.0); materials, light and shadow for levels, baked for VR (game-art 0.7.0); art review (game-art 0.8.0); measured animation clips (game-art 0.9.0) | [`requirements.md`](specs/game-art/requirements.md), [`design.md`](specs/game-art/design.md) | Approved |
| ui-design: one `DESIGN.md` that every screen follows, icons and pictures of real pages (0.37.0, ui-design 0.1.0) | [`requirements.md`](specs/ui-design/requirements.md), [`design.md`](specs/ui-design/design.md) | Approved |
| affected-tests: a ship run tests what the change affects, once, at the end; CI checks the rest (0.38.0) | [`requirements.md`](specs/affected-tests/requirements.md), [`design.md`](specs/affected-tests/design.md) | Approved |
| no-setup: commands and linter found by a script, built-in sensitive files, short pull request text (0.34.0) | [`requirements.md`](specs/no-setup/requirements.md), [`design.md`](specs/no-setup/design.md) | Approved |

## Research

| Topic | Document |
|---|---|
| DeepSeek Harness analysis + harness-quality rubric | [`research/deepseek-harness-analysis.md`](research/deepseek-harness-analysis.md) |
| Refactoring with evidence: PoC to production and migrations, sources and ideas for later | [`research/refactoring-evidence.md`](research/refactoring-evidence.md) |
| Harness² analysis — prompt and evidence discipline to borrow | [`research/harness2-analysis.md`](research/harness2-analysis.md) |
| Pre-PR verification: what `create-pr` checks before it pushes, sources and later work | [`research/pre-pr-verification.md`](research/pre-pr-verification.md) |
| Ranked harness improvements and research evidence | [`research/improvement-backlog.md`](research/improvement-backlog.md) |
| Rejecting blank and malformed baseline evaluations | [`research/evaluation-content-validation.md`](research/evaluation-content-validation.md) |
| Required evaluation coverage must resolve to skills | [`research/evaluation-coverage-validation.md`](research/evaluation-coverage-validation.md) |

## Decisions

_No ADRs yet._
