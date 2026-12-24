# Improvement backlog

A running, ranked list of candidate improvements to the harness, kept up to date by the
continuous-improvement loop. One row per candidate; each shipped item links its PR. Impact and
effort are rough (H/M/L). Evidence links point to the source behind each item, listed under
[Sources](#sources).

## Ranked candidates

| # | Candidate | Impact | Effort | Status | Evidence |
|---|---|---|---|---|---|
| 0a | Required evaluation names must resolve to discovered skills | H | L | Implemented on `fix/eval-coverage-validation` | [Coverage validation](evaluation-coverage-validation.md) |
| 0 | Reject empty or malformed baseline evaluation content; the gate currently accepts blank prompts and expectations | H | L | In PR [#46](https://github.com/ZenithML/agent-framework/pull/46) | [Evaluation validation](evaluation-content-validation.md) |
| 1 | `install-skills.sh --status`: read-only drift report (version, add/update/remove, local edits, conflicts, pending upstream merges, Codex MCP drift) with exit codes a consumer CI job can use | H | L | In PR #42 | [S1], [S2], [S3] |
| 2 | Trigger evals: extend `baseline-evals.json` with near-miss `should_trigger` / `should_not_trigger` query sets; gate their shape; an opt-in runner over `claude plugin eval` / `claude -p` (never in CI by default) | H | M | In PR [#45](https://github.com/ZenithML/agent-framework/pull/45); live baseline incomplete (usage limit) | [S4], [S5], [S6] |
| 3 | Skill size and spec-limit gate: SKILL.md body ≤ 500 lines, description ≤ 1,024 chars, `name` matches directory; baseline the one current offender (`sdd-init`, 590 lines) | M | L | In PR #44 (body ceiling; name/description limits were already gated) | [S7], [S8] |
| 4 | `tests/install-paths.sh` fails 9 Codex checks on a stock macOS `python3` (3.9, no `tomli`) with no hint; skip them locally with a clear message, keep them failing in CI | M | L | In PR #43 | Observed locally |
| 5 | Baseline evals for the core pipeline skills (`spec`, `plan`, `critique`, `review-pr`, `create-pr`, `fix-pr`, `ship`): only 8 of 25 skills are in `evals_required` | H | M | Partly done: `ship` added (with `review-diff`), runnable with `scripts/behaviour_evals_run.py`; the other six remain | [S4], [S7] |
| 6 | Critic verdict as a binary checklist (each criterion yes/no with cited evidence) instead of one holistic PASS/REVISE | M | M | Candidate | [S9], [S10] |
| 7 | Spec-drift gate: flag a change that touches a domain's code but not its spec, or acceptance criteria with no linked test | M | H | Candidate | [S11], [S12] |
| 8 | Explicit-only side-effecting skills (`create-pr`, `publish`, `fix-pr`): `disable-model-invocation` (Claude) / `allow_implicit_invocation: false` (Codex) | M | L | **Needs user decision**: changes how those skills are reached | [S8], [S13] |
| 9 | Token budget per skill: report words/tokens per SKILL.md and flag the largest (`sdd-init` ~3.9k words, `create-pr` ~3.1k) for progressive disclosure into reference files | M | M | Candidate | [S7], [S14] |

Notes:
- Open PR #30 (`always_on_budget`, `script_refs` gates) overlaps item 9 for `AGENTS.md`; item 9
  targets SKILL.md bodies and must not duplicate it.
- A lighter path for small changes (Kiro's Quick Spec / Bugfix spec, [S15]) appears covered by
  `/ship` risk profiles (#29); re-check before proposing anything there.

## Sources

- [S1] Spec Kit upgrade guide (hash manifest, edited files left alone): https://github.github.com/spec-kit/upgrade.html
- [S2] Spec Kit issues on re-init dropping customised skill content: https://github.com/github/spec-kit/issues/3990, https://github.com/github/spec-kit/issues/3849
- [S3] Copier three-way template updates: https://copier.readthedocs.io/en/latest/updating/
- [S4] Agent Skills, optimizing descriptions (trigger eval sets, near-miss negatives, train/validation split): https://agentskills.io/skill-creation/optimizing-descriptions
- [S5] Claude Code plugin evals (graders, baseline arm, `tool_used: Skill`): https://code.claude.com/docs/en/plugin-evals
- [S6] Agent Skills, evaluating skills (with/without-skill runs): https://agentskills.io/skill-creation/evaluating-skills
- [S7] Anthropic skill authoring best practices (≤ 500-line body, evals first, ≥ 3 scenarios): https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices
- [S8] Agent Skills specification (name/description limits): https://agentskills.io/specification ; Claude Code skills: https://code.claude.com/docs/en/skills
- [S9] Checklist-based evaluation improves evaluator agreement: https://arxiv.org/abs/2403.18771
- [S10] LLMs cannot self-correct reasoning without external feedback: https://arxiv.org/abs/2310.01798
- [S11] OpenSpec review (spec drift as the main complaint): https://rywalker.com/research/openspec
- [S12] "Rotten specs": https://dev.to/irr123456/rotten-specs-83a
- [S13] Codex skills (implicit invocation, `.agents/skills` discovery): https://developers.openai.com/codex/skills
- [S14] Spec Kit field test (review load of generated markdown): https://blog.scottlogic.com/2025/11/26/putting-spec-kit-through-its-paces-radical-idea-or-reinvented-waterfall.html
- [S15] Kiro bugfix and quick specs: https://kiro.dev/blog/specs-bugfix-and-design-first/
