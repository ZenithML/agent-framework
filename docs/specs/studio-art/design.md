# Studio: 2D art, and a name that fits — Design

**Status:** Approved
**Last Updated:** 2026-12-27

## Architecture

### Component / Hook Design

1. **`plugins/studio/`** is `plugins/render/` moved with `git mv`. Skills keep their names
   (`frames`, `tune`, `trap`, `dcg`) except `render-init`, which becomes `studio-init` (as `sdd-init`).
   Every `/render:<skill>` in the repository's live docs and skills becomes `/studio:<skill>`; old specs stay as written.
   Version 0.4.0. `marketplace.json` lists `studio` and gains `"renames": {"render": "studio"}`.
2. **`plugins/studio/skills/art/`** holds `SKILL.md`, `evaluations/baseline-evals.json` and
   `scripts/art.py`, one Python 3 standard-library file. It holds the pins and starts upstream tools:

   | Command | Runs | Needs |
   |---|---|---|
   | `doctor` | `uv --version`, `claude auth status`, `agy models` | nothing |
   | `pixel --grid FILE --out-dir DIR [args]` | `sprite-gen pixel-draw` | uv |
   | `pixel --subject TEXT --out-dir DIR [args]` | the same, drawn by Claude in a run of its own | uv, Claude sign-in |
   | `paint --prompt TEXT --out FILE.png [args]` | `sprite-gen gen --provider antigravity --report FILE.report.json` | uv, agy sign-in |
   | `edit <verb> [args]` | one of `cutout`, `slice-sheet`, `recolor`, `recolor-palette`, `background-tile`, `shadow` (local only) | uv |
   | `check FILE... [--expect-size WxH] [--require-alpha] [--max-colors N] [--json]` | `asset_report.py` | uv |
   | `sheet FILE... --out FILE.png` | `build_preview_sheet.py` | uv |

   sprite-gen v4.7.0 runs as `uvx --from git+https://github.com/aldegad/sprite-gen@927b393b3a105346d21c9feff90345974e3d4d62 sprite-gen <verb> ...`.
   The two scripts run as `uv run <base>/asset_report.py` and `<base>/build_preview_sheet.py`, `<base>` being
   `https://raw.githubusercontent.com/gamedev-skills/awesome-gamedev-agent-skills/2edd54a2af7234030770e862b155057df79988be/skills/disciplines/create-game-assets/scripts`.
   Arguments pass through unchanged and in order (`pixel --subject TEXT` becomes `pixel-draw --subject TEXT`; upstream
   starts the unmodified `claude -p`). The upstream exit code is returned. `pixel` needs exactly one of `--grid`, `--subject`.
   Before `paint` starts upstream it looks for `agy` on PATH; without it, exit 1 with the install and sign-in words doctor prints. A signed-out
   `agy` is upstream's answer. `doctor` gives each check 20 seconds with no stdin. `claude auth status --json`:
   ready when `loggedIn` is true and `authMethod` is `claude.ai` or `oauth_token`, else "sign in". `agy models`: exit 0 ready,
   other exit "open `agy` once to sign in". A timeout is "no answer, try again". Only `uv` decides doctor's exit code.
   `--dry-run` before the command prints the command as one shell line and runs nothing.
3. **`plugins/studio/standards/art.md`**: the style brief, how to choose a route, the image quota rule, the checks, the
   source record, and an **Upstream** table with project, author, licence, pinned commit and what is used.
4. **`scripts/install-skills.sh`**: `--with-studio` installs the plugin, `--with-render` is an alias.
   The rename map gains the former flat names (`render-frames` -> `studio-frames`, ...,
   `render-init` -> `studio-init`), so the existing migration moves them. `--status` finds an install under either
   prefix and models the move: a manifest file under a former name whose new file is missing is listed under `would rename`,
   and as a conflict when it was edited; it is not listed as added, removed or kept. The markdown rewrite and the installer's messages say `studio`. `scripts/dev.sh` takes both flags.
5. **Docs**: README, `docs/plugins.md`, `docs/installation.md`, `docs/INDEX.md`, the `render` key descriptions in
   `config.schema.json`. sdd goes to 0.36.0 because the installer and schema text ship with its release.

### Data Model

No new configuration and no stored state. Each painted image has upstream's report beside it; pixel art has
upstream's `grid.txt` and `report.json` in its folder. The skill lists every asset with its tool, commit and
prompt in `ASSETS.md` next to the assets. `doctor` ends its Antigravity line with a note that AI credits may be
spent after the quota when that is switched on in the account.

### Data Flow

skill sets the style -> `doctor` -> `pixel` / `paint` / SVG by hand -> `edit` -> `check`, `sheet` ->
look at it in the running screen -> `ASSETS.md`

## Decisions

| # | Question | Options Considered | Decision | Rationale |
|---|----------|--------------------|----------|-----------|
| 1 | Plugin name | `render`, `art`, `visual`, `studio` | `studio` | covers looking, 2D, 3D and sound; `art` leaves out sound and checking |
| 2 | Upstream code | copy, submodule, run at a pinned commit | run at a pinned commit through uv | no copied code, exact version, credit stays with the authors |
| 3 | Painted route | several providers; Antigravity only | Antigravity only | the user's choice; one quota and one set of terms to explain |
| 4 | Pixel art inside a session | always a nested `claude` run; the session writes the grid | the session writes the grid, nested run optional | no second sign-in, works in any agent, upstream still checks the grid |
| 5 | Keep keys away from upstream | trust upstream's order; clear the environment | clear variables and refuse options | upstream falls back to a paid key when a login is missing |
| 6 | `render` config key | rename; keep | keep | renaming breaks existing configs |
| 7 | Retry on a used-up quota | wait and retry; stop | stop and say so | the reset can be a day away and retries can use the quota |

Cleared variables: names ending in `_API_KEY`, `_API_KEY_ID`, `_API_KEY_SECRET` or `_AUTH_TOKEN`, names starting with
`SPRITE_GEN_`, names starting with
`CLAUDE_CODE_USE_`, `AWS_BEARER_TOKEN_BEDROCK` and `AGY_ADC_AUTH`. Refused options, also as `--opt=value` or as an argparse abbreviation: `--provider`,
`--batch`, `--batch-wait`, `--yes`, `--character`, `--idempotency-key`, `--resume` (a resumed run may hold a batch).

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | `uv` cannot fetch the pinned tool | uv's message is shown and its exit code returned | upstream failure is passed on |
| Transport/Network | the image quota is used up | exit code and message from upstream, no second try and no other provider | upstream failure is passed on |
| Concurrency/State | an installer run stopped half way through moving `render-*` | the next run finishes the move and keeps edits | render install moves to studio |
| Boundary & Payloads | API keys are set | the child process does not have them | keys are not passed on |
| Boundary & Payloads | an option names another provider or a paid run | exit 2 before anything starts, naming the option | paid options are refused |
| Boundary & Payloads | `uv` or `agy` is missing | doctor says what to install; other commands exit 1 with the same words for uv | doctor reports each route |
| Boundary & Payloads | a prompt with quotes, newlines or a leading dash | passed as one argument, never through a shell | prompts pass unchanged |

## Test Scenarios

### Unit Tests

`tests/test_studio_art.py`, with fake `uvx`, `uv`, `agy` and `claude` on PATH that record arguments and environment:

- keys are not passed on; paid options are refused (each form); prompts pass unchanged; upstream failure is passed on
- paint always names antigravity and writes the report beside the output; without `--out` it exits 2
- pixel passes `--grid`; `edit` refuses a verb that generates or is unknown
- doctor reports each route: ready, missing, signed out; exit 0 with uv, 1 without; never calls `gen` or `pixel-draw`
- pixel passes `--subject` through and refuses both or neither of the two; paint without agy exits 1, says how to get it, starts nothing
- doctor: a hanging check is cut off and reported (the limit can be lowered for the test through `art.py`'s function argument)
- the commits in `art.py` and in the Upstream table of `art.md` are the same, 40 hex digits each
- the marketplace maps `render` to `studio`, and no live doc or skill names `/render:`

`tests/install-paths.sh`: render install moves to studio (unedited, edited, half moved), the alias flag, `--status`.

### BDD Scenarios

- **Scenario:** pixel art from a grid — Given a valid grid When `pixel --grid` runs Then upstream gets that file and the folder
- **Scenario:** paint uses Antigravity only — Given a prompt When `paint` runs Then the provider is antigravity and the report path is set
- **Scenario:** a broken grid is named — Given a row that is one key short When `pixel --grid` runs the real tool Then it exits non-zero and names frame and row
- **Scenario:** paint without agy — Given no `agy` When `paint` runs Then it exits 1, says how to install and sign in, and writes nothing
- **Scenario:** pixel drawn by Claude — Given a subject When `pixel --subject` runs Then upstream gets the subject and no key
- **Scenario:** keys are not passed on — Given API keys are set When any command runs Then the child does not have them
- **Scenario:** paid options are refused — Given `--provider`, `--batch` or a credit option When a command runs Then it exits 2 and starts nothing
- **Scenario:** prompts pass unchanged — Given a prompt with quotes and newlines When `paint` runs Then upstream gets the same text
- **Scenario:** upstream failure is passed on — Given upstream exits 7 When a command runs Then it exits 7 after one call
- **Scenario:** doctor reports each route — Given a tool is missing or signed out When `doctor` runs Then that route says what to do, and the exit code is 1 only without `uv`
- **Scenario:** check and sheet run the pinned scripts — Given files and limits When they run Then check names a failing file and limit, and sheet writes one labelled image
- **Scenario:** the skill covers the steps — Given SKILL.md When read Then it names the style, routes, two-image limit, checks, accessibility checks (1.1.1, 1.4.5, 1.4.11), real screen, `ASSETS.md` row and the Antigravity case
- **Scenario:** the pins are cited — Given the Upstream table When compared with `art.py` Then commits match and each row has author, licence and use
- **Scenario:** the marketplace maps the old name — Given `marketplace.json` When read Then `renames.render` is `studio`
- **Scenario:** render install moves to studio — Given a flat render install with an edited skill When re-installed Then it is under `studio-*` with the edit
- **Scenario:** old flag still works — Given `--with-render` When installing Then studio skills are installed; and Given an old render install When `--status` runs Then it lists the renames

### QA Scenarios

#### Pixel art from a hand-written grid

Write a 16x16 grid in the format the art skill shows (`PALETTE`, one `<key> <#RRGGBB|transparent>` line each, `FRAME <name>`, 16 rows of 16 keys, `END`), run `art.py pixel --grid`, then `check --expect-size 16x16 --require-alpha`. The PNG shows the drawing, and check
exits 0. Remove one key from a row and run again: it exits non-zero and names the row.

#### Nothing paid can run

With `OPENAI_API_KEY=x` set, run `paint` with `--provider openai`, and `pixel --subject` with `--batch`. Both exit 2 and make no file.

#### Paint without agy

Run `paint --prompt x --out a.png` where `agy` is not installed. It exits non-zero, says how to get `agy`, and writes no PNG.

#### A contact sheet

Run `sheet` on two PNG files with `--out sheet.png`. The file shows both, enlarged and labelled.

#### The skill and its credits

Read the art skill and the art standard. The steps of Story 6 are there, and the Upstream table names author, licence, commit and use.

#### Doctor on a machine without agy

Run `doctor`. It lists the routes, says how to install and sign in to `agy`, exits 0 and makes no image.

#### Upgrade a flat render install

Install the previous release with `--with-render`, edit one render skill, then run the new installer with
`--with-studio`. The skills are under
`studio-*`, the edit is there, and the installer names one conflict to merge from `.claude/sdd/upstream/`. Before the upgrade, `--status` lists the renames.

## Edge Cases & Error Handling

- Python older than 3.9 is not supported. `art.py` with no command prints help and exits 2.
- A project that never had render sees no change: the plugin stays opt-in.
- `paint` outside its own quota rule still works for the user who asks for more images; the rule is guidance for the agent.
