# game-art: a game art package — Design

**Status:** Approved
**Last Updated:** 2026-12-28

## Architecture

### Component / Hook Design

1. **`plugins/game-art/`** is `plugins/render/` moved with `git mv`. Skills keep their names
   (`frames`, `tune`, `trap`, `dcg`) except `render-init`, which becomes `game-art-init`.
   Every `/render:<skill>` in the repository's live docs and skills becomes `/game-art:<skill>`; old specs stay as written.
   Version 0.4.0. `marketplace.json` lists `game-art` and gains `"renames": {"render": "game-art"}`.
2. **Three new skills**, each with `evaluations/baseline-evals.json`: `director` (art direction, asset list, order of work),
   `draw-2d` (2D and UI), `model-3d` (3D). They share `plugins/game-art/skills/director/scripts/game_art.py`, one Python 3
   standard-library file. It holds the pins and starts upstream tools:

   | Command | Runs | Needs |
   |---|---|---|
   | `doctor` | `uv --version`, `blender --version`, `claude auth status`, `agy models` | nothing |
   | `glb FILE... --profile pc\|vr --kind prop\|character [--json]` | our own reader | nothing |
   | `glb --scene FILE[:COUNT]... --profile vr [--json]` | our own reader | nothing |
   | `upstream NAME` | `git fetch` of one commit into the user cache, prints the skills folder | git |
   | `blend SCRIPT [-- args]` | `blender -b --factory-startup --python-exit-code 1 -P SCRIPT -- args`, or `uv run --no-project --python 3.13 --with bpy==5.3.1 SCRIPT -- args` | Blender or uv |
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
   Blender is `$BLENDER_BIN`, then `blender` on PATH, then `/Applications/Blender.app/Contents/MacOS/Blender`. doctor names its version, and asks for
   5.2 or newer when it is older or missing. `upstream` knows `blender-game-skills`
   (`majidmanzarpour`, f5a1a73aad4a75911185df76dcafd60b1a506c6d) and `blender-skills` (`EL4CTEO`,
   d26a1324ab74b5e1b952b1f7d5e776231d3aae8e). The cache is `$XDG_CACHE_HOME` or `~/.cache`, `game-art/<name>/<commit>`; a
   fetch goes to a temporary folder beside it and is renamed into place when complete.
   `glb` limits per asset are the presets of blender-skills' `blender-game-optimization`:

   | Profile | Prop triangles | Character triangles | Materials | Texture edge |
   |---|---|---|---|---|
   | vr | 10,000 | 40,000 | 3 | 2048 |
   | pc | 50,000 | 150,000 | 6 | 4096 |

   A value at the limit passes. Triangles count primitives of modes 4 (also when no mode is given), 5 and 6 per mesh node of the default scene (all
   root nodes when none is named), instances included. When a file has nodes named `*_LOD<n>`, only the lowest number in the file (normally `_LOD0`)
   and nodes without the suffix count; a Blender copy suffix such as `.001` is ignored in names; nodes named `COL_*`, `UCX_*` or `*-colonly` never do; a left-out node leaves out its children too. Draw calls are the counted primitives. Materials
   and textures are those the counted primitives use. Bones are the distinct joints of all skins; clips are the named animations. A scene is compared
   with the low end of Meta's Quest 3 range: 1,300,000 triangles and 200 draw calls: over either exits 1 and names it; material and texture limits do not apply. `--scene` with `pc` exits 2. Texture size is read from PNG,
   JPEG or WebP headers inside the file; one it cannot read is reported as unknown and does not fail. The report of a file also
   lists the LOD numbers of its meshes (`lods: 0, 1, 2`, or `none`; `lods` in JSON), so that a level lost at export is seen.
3. **`plugins/game-art/standards/art.md`**: the style brief, scale and naming, the PC and VR rules (one master, a lighter VR version, real depth in
   geometry where a player looks closely, few transparent surfaces), CC0 sources (Poly Haven, Quaternius animations, MakeHuman bases), image-to-3D notes, how to choose a route, the image quota rule, the checks, the
   source record, and an **Upstream** table with project, author, licence, pinned commit and what is used.
   **`director`** writes both files before any asset, in the formats of Story 9, asks only what the idea leaves open (one message, with
   defaults), stops after one asset per kind for the user's look, and keeps `assets.md` statuses current (`planned`, `concept`, `built`, `checked`, `approved`, or `blocked` with the reason).
   **`model-3d`** follows `blender-image-to-3d` phase by phase as the spine and opens one `blender-skills` skill where it adds a tool:
   `blender-character-rigging` (rig, weights), `blender-animation` (`retarget`), `blender-environment-kits` (`kit_check`), `blender-game-optimization`
   (`make_lods --rename` gives `_LOD0`...), `blender-texture-baking`, `blender-export-pipelines`. The humanoid skeleton is the Quaternius Universal Animation
   Library rig (CC0, 120+ clips) saved once as `art/rig/humanoid.blend`; when the user has not downloaded it, a Rigify rig from
   `blender-character-rigging` takes its place, and the art direction file says which. With only the `bpy` package: simple props and weapons by `blend`, no
   upstream gates, and the skill says to install Blender before characters and creatures. That script saves a `.blend` in
   `art/<Name>/` so that the VR step works, and exports with our own glTF call; upstream scripts are only ever run by an installed Blender, and `skills/model-3d/scripts/render_views.py` (ours, run by `blend`) renders a GLB from front, side and three-quarter
   with Cycles on the CPU, so the look step works without Blender too. In `director`, rows a missing tool blocks are marked `blocked` and the rest go on.
   Each `baseline-evals.json` has three scenarios (happy path, refusal, signature failure) that name the files, columns and order to observe;
   for `director`: an ARPG with VR gives both files, a stop after the first of each kind, and a VR version of every 3D row.
4. **`scripts/install-skills.sh`**: `--with-game-art` installs the plugin, `--with-render` is an alias.
   The rename map gains the former flat names (`render-frames` -> `game-art-frames`, ...,
   `render-init` -> `game-art-init`), so the existing migration moves them. `--status` finds an install under either
   prefix and models the move: a manifest file under a former name whose new file is missing is listed under `would rename`,
   and as a conflict when it was edited; it is not listed as added, removed or kept. The markdown rewrite and the installer's messages say `game-art`. `scripts/dev.sh` takes both flags.
5. **Docs**: README, `docs/plugins.md`, `docs/installation.md`, `docs/INDEX.md`, the art settings leave
   `config.schema.json`. sdd goes to 0.36.0 because the installer and schema text ship with its release.

6. **`game-art-init`, Step 8 (Story 13)**: the last step, or the only one with `--connect`. It holds the text of the standard in one
   `markdown` block; there is no script and no setting. The standards folder is the repository's own (default `docs/standards/`). The text:

   ```markdown
   # Game art

   The look of the world is in `ART.md`, the screens in `DESIGN.md` when there is one, and every asset is a row in
   `docs/art/assets.md`.

   ## Stage rules

   - **Spec**: add a section `Art` that lists each asset the feature needs with its kind and route, or says "no new art". A humanoid is a
     character, any other living thing a creature. When `ART.md` is missing, or a kind has no `approved` row in the asset list, say that the
     user must first approve one example of it, made with <director>.
   - **Plan**: add one task per asset of an approved kind. An asset of a kind with no approved example gets no task, only a row
     `blocked: needs an approved first example`. The task names the asset, the skill file to read in full and follow, its row in the asset list
     (the task adds it), and the check command that must exit 0:
     - 3D: <model-3d>; `python3 <game_art.py> glb <file> --profile pc --kind <kind>`, and the same with `--profile vr` for the VR file.
       `--kind` is `character` for characters and creatures, `prop` for the rest. For animations the task lists the clips that the report must name.
     - Images, icons and UI: <draw-2d>; `python3 <game_art.py> check <file>` for a PNG. An SVG has no check command: open it in a browser and look at it.
     - Simple shapes and sound made in code (route `dcg`): <dcg>. A GLB takes the 3D check. A sound has no check command: the user listens to it.
     An art task has no unit test: its check fails before the file exists and passes after. It leaves pictures of the asset, and its row says `checked`.
     Only the user writes `approved`. Code tasks use a placeholder, so they do not wait for art.
   - **Publish**: every asset of the feature is `checked` or `approved` in the asset list, or `blocked` with the reason. The pull request
     description shows a picture of each new asset and names the blocked ones.
   ```

   The step first looks for the file: identical means "up to date" and nothing is asked. A repository with no standards folder gets `docs/standards/`.
   In the skill the names in `<>` are `${CLAUDE_PLUGIN_ROOT}` paths, which a flat install turns into paths in the repository. When they come
   out as a path outside the repository (a plugin install), the agent does not write that path, because it differs per machine and version:
   it writes the skill's name, where the files are inside the plugin folder, and that the task gives their full path (tasks are local, not committed). game-art 0.5.0.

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
| 8 | 3D route | code-only three.js; Blender with upstream skills; hosted generators | Blender with upstream skills | game-ready rigs, UVs, baking and LODs; free; no extra service |
| 9 | Blender skills | install into the project; copy; fetch at a commit | fetch at a commit into a cache | the agent reads them when needed; project and always-on context stay small |
| 10 | Blender in a cloud container | require an install; `bpy` package | either, said openly | `bpy` runs our own scripts; upstream tools still need the real program |
| 11 | Image-to-3D | Hunyuan3D-2.1; TRELLIS.2; none | none built in, TRELLIS.2 named | Hunyuan3D's licence leaves out the EU; TRELLIS.2 is MIT but needs a 24 GB NVIDIA GPU |
| 1 | Plugin name | `render`, `art`, `visual`, `studio`, `game-art` | `game-art` | game-art: says what the package makes; `studio` was too generic |
| 12 | Name of the style file, and its split with `DESIGN.md` | one file for both; `DESIGN.md` only; `ART.md` beside an optional `DESIGN.md` | `ART.md` for the world and lit, `DESIGN.md` for what is drawn flat on the screen, one home per fact | the user's choice of name; `DESIGN.md`'s tokens describe screens, not lighting, materials or silhouettes |
| 2 | Upstream code | copy, submodule, run at a pinned commit | run at a pinned commit through uv | no copied code, exact version, credit stays with the authors |
| 3 | Painted route | several providers; Antigravity only | Antigravity only | the user's choice; one quota and one set of terms to explain |
| 4 | Pixel art inside a session | always a nested `claude` run; the session writes the grid | the session writes the grid, nested run optional | no second sign-in, works in any agent, upstream still checks the grid |
| 5 | Keep keys away from upstream | trust upstream's order; clear the environment | clear variables and refuse options | upstream falls back to a paid key when a login is missing |
| 6 | `render` and `commands.shoot` in the sdd config | rename; keep; remove | remove; the look standard's `## Screenshots` section holds what differs from the defaults | the two plugins stay separate; no known project sets them, and the sdd scripts ignore a leftover key |
| 13 | Connection to a pipeline | rules inside the pipeline; a script; a standard the repository owns | a standard the repository owns | the user's choice: the packages stay separate, and any pipeline that reads Stage rules works |
| 7 | Retry on a used-up quota | wait and retry; stop | stop and say so | the reset can be a day away and retries can use the quota |

Cleared variables, matched case-insensitively: names ending in `_API_KEY`, `_API_KEY_ID`, `_API_KEY_SECRET`, `_API_TOKEN` or `_AUTH_TOKEN`, names starting with
`SPRITE_GEN_`, names starting with
`CLAUDE_CODE_USE_`, `AWS_BEARER_TOKEN_BEDROCK` and `AGY_ADC_AUTH`. `CLAUDE_CODE_OAUTH_TOKEN` and `GH_TOKEN` are passed on. `pixel --subject` first reads `claude auth status --json` with the cleared environment and exits 1, starting nothing, unless doctor would call Claude ready. `--scene` may be given more than once; all files count.
Refused options apply to `pixel`, `paint` and `edit` only, never to the script arguments of `blend`.
The wrapper reads tokens left to right: `--opt=value`, or `--opt value`, where the token after an option that takes a value is
data and is not scanned (`--prompt --yes` is a prompt). A token refuses when it equals a refused option or is a prefix of one (`--r`, `--y` too), and is not a
prefix of an allowed option of that command (`--prov` refuses, `--pro` is left to upstream as ambiguous). Values that start with a dash are joined as
`--prompt=-glowing`, which upstream accepts. Refused: `--provider`,
`--batch`, `--batch-wait`, `--yes`, `--character`, `--idempotency-key`, `--resume` (a resumed run may hold a batch).

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | `uv` cannot fetch the pinned tool | uv's message is shown and its exit code returned | upstream failure is passed on |
| Transport/Network | the image quota is used up | exit code and message from upstream, no second try and no other provider | upstream failure is passed on |
| Concurrency/State | an installer run stopped half way through moving `render-*` | the next run finishes the move and keeps edits | render install moves to game-art |
| Transport/Network | a fetch of an upstream skill set breaks off | exit 1 with git's message, no half-filled folder, the next run starts again | an upstream fetch that fails leaves nothing |
| Concurrency/State | two runs fetch the same set | both end with the same complete folder | two fetches agree |
| Boundary & Payloads | a truncated, non-GLB or empty file | exit 2 naming the file | a broken GLB is refused |
| Boundary & Payloads | API keys are set | the child process does not have them | keys are not passed on |
| Boundary & Payloads | an option names another provider or a paid run | exit 2 before anything starts, naming the option | paid options are refused |
| Boundary & Payloads | `uv` or `agy` is missing | doctor says what to install; other commands exit 1 with the same words for uv | doctor reports each route |
| Boundary & Payloads | a prompt with quotes, newlines or a leading dash | passed as one argument, never through a shell; a leading dash as `--prompt=<text>` | prompts pass unchanged |

## Test Scenarios

### Unit Tests

`tests/test_game_art.py`, with fake `uvx`, `uv`, `agy` and `claude` on PATH that record arguments and environment:

- keys are not passed on; paid options are refused (each form); prompts pass unchanged; upstream failure is passed on
- paint always names antigravity and writes the report beside the output; without `--out` it exits 2
- glb: triangles by mode, LOD0 only, colliders left out, instances counted, each limit passed and at its edge, texture sizes, scene sums with counts, broken files, JSON
- upstream: a local git repository stands in; same commit, cached second time, failure leaves nothing, unknown name; blend: Blender first, `bpy` otherwise, arguments and exit code
- pixel passes `--grid`; `edit` refuses a verb that generates or is unknown
- doctor reports each route: ready, missing, signed out; exit 0 with uv, 1 without; never calls `gen` or `pixel-draw`
- pixel passes `--subject` through and refuses both or neither of the two; paint without agy exits 1, says how to get it, starts nothing
- doctor: a hanging check is cut off and reported (the limit can be lowered for the test through `game_art.py`'s function argument)
- the commits in `game_art.py` and in the Upstream table of `art.md` are the same, 40 hex digits each
- the marketplace maps `render` to `game-art`, and no live doc or skill names `/render:`

`tests/install-paths.sh`: render install moves to game-art (unedited, edited, half moved), the alias flag, `--status`.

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
- **Scenario:** a GLB over budget fails — Given a prop of 10,001 triangles When `glb --profile vr --kind prop` runs Then it exits 1 and names triangles; 10,000 passes
- **Scenario:** only the most detailed LOD counts — Given LOD0 to LOD2 and a collider When `glb` runs Then only LOD0 is counted
- **Scenario:** a VR scene is summed — Given files with counts When `glb --scene` runs Then the sums are compared with the Quest 3 range
- **Scenario:** a broken GLB is refused — Given a truncated file When `glb` runs Then it exits 2 and names it
- **Scenario:** upstream skills at one commit — Given a known name When `upstream` runs twice Then it prints the same folder at the pinned commit and fetches once
- **Scenario:** an unknown upstream name — Given a name not in the list When `upstream` runs Then it exits 2 and lists the known names
- **Scenario:** an existing game-art file wins — Given both `render-frames` and `game-art-frames` When re-installed Then an unedited old file is removed and an edited one stays with a warning
- **Scenario:** the sdd config holds no art settings — Given the schema and the example configs When read Then none has `render` or `commands.shoot`, and no game-art file names the sdd config or skills
- **Scenario:** an upstream fetch that fails leaves nothing — Given git fails When `upstream` runs Then it exits 1 and the folder does not exist
- **Scenario:** two fetches agree — Given two runs at once When both end Then both print the same complete folder
- **Scenario:** blend uses Blender first — Given Blender is or is not installed When `blend` runs Then it says which one runs the script and returns its exit code
- **Scenario:** the director and model-3d skills cover their steps — Given both SKILL.md files When read Then every step of Stories 9 and 10 is there
- **Scenario:** the skill covers the steps — Given the art SKILL.md When read Then it names the style, routes, two-image limit, checks, accessibility checks (1.1.1, 1.4.5, 1.4.11), real screen, `ASSETS.md` row and the Antigravity case
- **Scenario:** screens follow DESIGN.md — Given the director and draw-2d skills and the art standard When read Then flat screen art goes to `DESIGN.md` when it exists, world art to `ART.md`, and `DESIGN.md` is neither required nor created unasked
- **Scenario:** the connection step — Given the game-art-init skill When read Then it holds a standard with Spec, Plan and Publish rules under `## Stage rules`, writes it only after a yes, changes an existing one only after a yes, and names no pipeline
- **Scenario:** the connection after a flat install — Given a flat install When the installed skill is read Then every path in the standard exists in the project
- **Scenario:** the pins are cited — Given the Upstream table When compared with `game_art.py` Then commits match and each row has author, licence and use
- **Scenario:** the marketplace maps the old name — Given `marketplace.json` When read Then `renames.render` is `game-art`
- **Scenario:** render install moves to game-art — Given a flat render install with an edited skill When re-installed Then it is under `game-art-*` with the edit
- **Scenario:** old flag still works — Given `--with-render` When installing Then game-art skills are installed; and Given an old render install When `--status` runs Then it lists the renames

### QA Scenarios

#### Pixel art from a hand-written grid

Write a 16x16 grid in the format the draw-2d skill shows (`PALETTE`, one `<key> <#RRGGBB|transparent>` line each, `FRAME <name>`, 16 rows of 16 keys, `END`), run `game_art.py pixel --grid`, then `check --expect-size 16x16 --require-alpha`. The PNG shows the drawing, and check
exits 0. Remove one key from a row and run again: it exits non-zero and names the row.

#### A model made in code fits VR

Write a `bpy` script that exports a small GLB, run it with `blend`, then `glb` with `--profile vr --kind prop`. The command names
what ran the script; the report shows the triangle count and exits 0. With `--scene FILE:1000` the sums are 1000 times as large.

#### Upstream Blender skills

Run `upstream blender-game-skills` twice. Both print one folder that holds `blender-image-to-3d/SKILL.md`; the second is instant.

#### The director plan

In an empty folder, follow the director skill for "a 3D action RPG, later also in VR", up to the first asset. `ART.md` and
`docs/art/assets.md` exist with the fields and columns of Story 9, every 3D row has a VR version, and one weapon GLB passes `glb` for both profiles.

#### Nothing paid can run

With `OPENAI_API_KEY=x` set, run `paint` with `--provider openai`, and `pixel --subject` with `--batch`. Both exit 2 and make no file.

#### A feature with art is planned

In a small game repository with a flat install, `ART.md` and an asset list with one approved creature, follow `game-art-init --connect` and
answer yes. Then plan "add a fire boss" with the pipeline's planner: the spec lists the boss and its other art, and the plan has a task per asset with
an existing skill file and a check command that runs. Plan a feature without art: the spec says "no new art" and there is no art task.

#### Paint without agy

Run `paint --prompt x --out a.png` where `agy` is not installed. It exits non-zero, says how to get `agy`, and writes no PNG.

#### A contact sheet

Run `sheet` on two PNG files with `--out sheet.png`. The file shows both, enlarged and labelled.

#### The skill and its credits

Read the draw-2d skill and the art standard. The steps of Story 6 are there, and the Upstream table names author, licence, commit and use.

#### Doctor on a machine without agy

Run `doctor`. It lists the routes, says how to install and sign in to `agy`, exits 0 and makes no image.

#### Upgrade a flat render install

Install the previous release with `--with-render`, edit one render skill, then run the new installer with
`--with-game-art`. The skills are under
`game-art-*`, the edit is there, and the installer names one conflict to merge from `.claude/sdd/upstream/`. Before the upgrade, `--status` lists the renames.

## Edge Cases & Error Handling

- Python older than 3.9 is not supported. `game_art.py` with no command prints help and exits 2.
- A project that never had render sees no change: the plugin stays opt-in.
- `paint` outside its own quota rule still works for the user who asks for more images; the rule is guidance for the agent.
