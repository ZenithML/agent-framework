# Contributing to agent-framework

## Repository layout

This repo is both the plugin and its marketplace. Quick orientation:

```
.claude-plugin/marketplace.json     — marketplace manifest (this repo = the marketplace)
plugins/sdd/
  .claude-plugin/plugin.json        — plugin manifest (name, version, author)
  skills/<name>/SKILL.md            — slash commands, invoked as /sdd:<name>
  agents/<name>.md                  — specialist agents called by skills
  hooks/                            — SessionStart hook (remote/web setup)
  standards/                        — shared harness conventions
  config/                           — config schema + examples
  templates/docs/                   — canonical doc templates
plugins/ci-runner/                  — the ci-runner command (self-hosted runners) and its skill
scripts/
  install-skills.sh                 — flat-copy the harness into a consuming project
  vendor.sh                         — vendor the plugin into a consuming project
  check-all.sh, checks/             — the mechanical gates
tests/
  run-fixtures.sh                   — negative controls for every gate
  install-paths.sh                  — every install route (see docs/installation.md)
  ci-runner.sh                      — the ci-runner command, against a fake gh
```

## Setting up locally

### Dogfooding this repo

Launch `claude` from the checkout root. Committed `.claude/skills` and `.claude/agents`
links expose the canonical plugin files directly; use `/ship`, `/spec` and `/lint-harness`.
Codex discovers the same skills through `.agents/skills`. No plugin installation or cached
marketplace is needed for source development. Restart the session or run `/reload-skills`
after changing discovery links.

To exercise the namespaced plugin route separately, run the existing live launcher from an
empty test repository:

```bash
/path/to/agent-framework/scripts/dev.sh  # add --with-game-art / --with-ui-design / --with-ci-runner as needed
```

It runs `claude --plugin-dir /path/to/agent-framework/plugins/sdd` without installing a
plugin or caching a copy. That test session uses `/sdd:ship`, etc.; `/reload-plugins` refreshes
edits. The real startup regression tests cover both this route and plain source discovery.

### Loading it into a test repo

No build step. Clone, then load the plugin into any test repo:

```bash
git clone git@github.com:zenithml/agent-framework.git
```

In a Claude Code session inside the test repo:

```
# Local development (use a local checkout)
/plugin marketplace add /path/to/agent-framework
/plugin install sdd@sdd-harness --scope project
```

Recommended for consumers (fetches plugin from GitHub):

```
/plugin marketplace add zenithml/agent-framework
/plugin install sdd@sdd-harness --scope project
```

Vendoring into a consumer repository (commit a local, pinned copy):

```
# Run from a checkout of this repo:
scripts/vendor.sh /path/to/your-project
```

The vendor script uses the consuming repository's directory name as the local marketplace key by default (e.g. `.claude/vendors/my-repo` and plugin id `sdd@my-repo`). Use `--name <key>` to choose a custom marketplace key, or `--dry-run` to preview actions without changing files.

To point a consuming repo at your checkout through its settings instead, use a directory source in that repo's `.claude/settings.json`:

```json
{
  "extraKnownMarketplaces": {
    "sdd-harness": {
      "source": { "source": "directory", "path": "/path/to/agent-framework" }
    }
  },
  "enabledPlugins": {
    "sdd@sdd-harness": true
  }
}
```

Edits to a local checkout are picked up on the next session start, with no reinstall needed. Keep directory sources in a project's settings, not your global `~/.claude/settings.json`: Claude Code keeps one source per marketplace name per machine, so a global one redirects every repo that uses `sdd-harness`.

## Making changes

### Editing a skill

Skills live at `plugins/sdd/skills/<name>/SKILL.md`. Each file:

- Starts with YAML frontmatter (`name`, `description`)
- Contains a **Configuration preamble** (copy verbatim from any existing skill) so the agent resolves `.claude/sdd/config.json` placeholders
- Uses numbered steps — see `plugins/sdd/standards/harness.md` for the cross-reference design rules that govern execution-layer docs

After editing any skill, run `/lint-harness` in this source checkout before opening a PR.

### Adding a skill

1. Create `plugins/sdd/skills/<name>/SKILL.md`
2. The directory name becomes the slash command: `skills/my-skill/` → `/sdd:my-skill` in a plugin, `/my-skill` in this checkout
3. Run `claude plugin validate ./plugins/sdd --strict` and `/lint-harness` in this source checkout

No manifest edit is needed. Claude Code always scans a plugin's `skills/` directory, so a new directory is picked up automatically. `plugin.json` deliberately carries **no** `skills` field — its schema expects directory paths, not per-skill entries, and a hand-maintained list would only be a second place to forget.

### Editing an agent

Agents live at `plugins/sdd/agents/<name>.md`. Skills spawn them by name. Before renaming an agent, search the skills directory for its current name to find all callsites.

### Config schema

`plugins/sdd/config/config.schema.json` is the source of truth for `.claude/sdd/config.json` shape. After a schema change, update both example files (`config.example.npm.json`, `config.example.python.json`) and the placeholder table in `README.md`.

### Adding a reference to game-art

A tool or an idea for the art skills (`plugins/game-art/`) passes five checks before it is used:

1. Its licence allows commercial use, and no region limits it.
2. It needs no service beyond the user's Claude and Google plans, and no key.
3. No pinned tool or listed idea already covers it.
4. Its scripts are read before they run, and no key or network use is hidden in them.
5. One real trial has been run, and its output has been looked at.

The result is one of three outcomes, stated in the pull request:

- **`run`**: pin it at one commit in the Upstream table of `plugins/game-art/standards/art.md` (`Use` is `run`), and give the script the same commit.
- **`idea`**: take the idea only. Name the commit read in the Upstream table (`Use` is `idea`), or add an Ideas row when the source has no commit (an article, a hosted tool): link, author, the page's date or `undated`, the date read, and what was taken.
- **Left out**: say why in the pull request, and add no row.

The first two add a row to the art standard in the same pull request. The test suite checks the form of every row, not its values: all its fields, a 40-character commit, `run` or `idea`, and a date as a real `YYYY-MM-DD` (or `undated` in the Ideas table). The `run` commits must be the pins in `game_art.py`, so a new `run` row needs its pin in the script too.

### Standards

`plugins/sdd/standards/` defines *what* the conventions are. Skills define *how* agents execute them. Keep the two layers separate — standards should not name specific skills as enforcement mechanisms. See `plugins/sdd/standards/harness.md` for the full design rules and known anti-patterns.

## Linting

Two checks, with different jobs.

**Manifest and frontmatter — mechanical.** Run after any change to a manifest, skill, or agent:

```bash
claude plugin validate . --strict            # marketplace.json + every listed plugin
claude plugin validate ./plugins/sdd --strict  # plugin.json, skill/agent frontmatter, hooks.json
```

`--strict` treats warnings as errors, which is what makes the marketplace/plugin version-agreement warning a failure rather than a note.

**Harness anti-patterns — judgment.** Run after editing any skill, agent, or standard:

```
/lint-harness
```

It checks for step-delegation cross-references, prohibited screenshot mechanisms, rule drift between execution-layer files, and skill-name references in changed standards.

CI runs `claude plugin validate --strict` (advisory until the CLI version is pinned), `./scripts/check-all.sh`, `./tests/run-fixtures.sh` and `./tests/install-paths.sh`. `/lint-harness` is a judgment check and stays manual: run it before marking a PR ready.

The gates need only Python 3 (standard library). The Codex checks in `./tests/install-paths.sh`
validate TOML, so they need Python 3.11+ or the `tomli` package. On an older `python3` (macOS
ships 3.9) they are skipped with a `skip` line locally and fail in CI, where `CI` is set.

## Versioning

Versions follow semver. For any change intended as a release:

1. Bump `"version"` in `plugins/sdd/.claude-plugin/plugin.json`
2. Bump the matching entry in `.claude-plugin/marketplace.json`
3. Commit: `git commit -am "release: v<version>"`
4. Tag the commit: `git tag v<version> && git push origin v<version>`

Consumer repos pinning `"ref": "v0.1.0"` are unaffected until they update their ref. Repos without a `ref` track `main` and pick up changes on the next session start.

## License

This project is licensed under the [Apache License 2.0](LICENSE). By submitting a pull request you agree that your contribution is licensed under the same terms (Apache-2.0 §5).

## Support

Issues and pull requests are welcome and handled on a best-effort basis — there is no support SLA. Security reports go through [`SECURITY.md`](SECURITY.md), not public issues.

## Skill trigger evaluations

`./scripts/check-all.sh` validates the query sets listed in
`trigger_evals_required` in `scripts/checks/harness-config.json`. Coverage is
ratcheted: listed skills cannot be removed. Each set has at least five positive
and five negative queries, including three near-misses routed to other skills.
The static check validates labels and consistency; it does not measure a model.

Generate the optional Claude Code suite without spending tokens:

```bash
python3 scripts/trigger_evals_run.py
python3 scripts/trigger_evals_run.py --skill review-pr --run --model sonnet
```

The second command requires a Claude CLI with `plugin eval` support and spends
model tokens. It runs each query three times with a 0.5 score threshold and no
baseline arm. Results stay local under `plugins/sdd/evals-trigger/results/`,
which is ignored by git and preserved when regenerating cases. The generated
command can be run directly with additional CLI flags, such as `--trust-plugin`
for an unattended run of this trusted plugin. Do not treat authentication,
quota, or timeout failures as routing misses; inspect the per-run errors.
A Skill call proves activation, not successful completion of the skill.
This runner measures Claude's Skill tool; it does not certify Codex routing.

The initial sets cover review-diff, review-pr, triage-pr and fix-pr. They are
small starting sets, not a held-out benchmark. Before tuning descriptions,
expand them and reserve validation queries as described in the
[Agent Skills guidance](https://agentskills.io/skill-creation/optimizing-descriptions).

## Skill behaviour evaluations

`evaluations/baseline-evals.json` says what a skill must do in three scenarios.
`./scripts/check-all.sh` checks only that the file is well formed. To see whether an
agent does it, run the scenarios:

```bash
python3 scripts/behaviour_evals_run.py                  # write the suite, spend nothing
python3 scripts/behaviour_evals_run.py --run --max-cost-usd 0   # also load it in the CLI, start no run
python3 scripts/behaviour_evals_run.py --skill review-diff --run --model sonnet
```

The last command spends model tokens: each scenario is a full agent session, and every
line of `expected_behavior` is graded by a judge model. `--max-cost-usd` (default 10)
stops new runs past that estimate. It is not part of `check-all.sh` or per-PR CI.
Results stay under `plugins/sdd/evals-behaviour/results/`, which git ignores.

Only a scenario with a `run` object can run; the others describe their starting state in
prose and are listed as not runnable. `run` holds a `setup` script that builds the
workspace and `checks` that need no judge; the docstring of the runner has the fields.
`ship` and `review-diff` are covered so far. `setup` scripts run as you, outside the
sandbox. A judge sees only the first and last 12 messages of a session, so put what must
hold in `checks`, and read the report before you call a low score a regression.
