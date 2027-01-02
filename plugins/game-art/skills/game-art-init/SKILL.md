---
name: game-art-init
description: Give a project the sensor — capture endpoint, named observation set, determinism, budgets — before any perceptual work starts. Also connects the art skills to the repository's pipeline, so features plan and check their own art (--connect). On a project that already has the sensor, steps 1 to 7 are skipped. Does not trigger there for observing or changing values — use frames or tune instead.
---

**Usage:** `/game-art:game-art-init` or `/game-art:game-art-init --connect`

- No flag: steps 1 to 7, then offer step 8.
- `--connect`: step 8 alone.

A project that already has the sensor skips steps 1 to 7.

Scaffold the verification apparatus for a project whose output is judged by
looking. **This is the first task in any perceptual plan, not a follow-up.**
Until it exists, the human is the only sensor in the system and progress is
bounded by how often they look.

> Run once per project. Afterwards use `/game-art:frames` and `/game-art:tune`.

---

## Step 1: Establish what "wrong" looks like here

Read the project and answer, in writing:

- What is the deliverable a human judges by eye? A rendered frame, a page, a
  chart, a document?
- What is the smallest thing that fully determines one of those outputs? That
  set is the project's **state**.
- What already animates or randomises on its own? Those are the things that will
  break determinism, and finding them now is much cheaper than finding them
  from a byte diff later.

## Step 2: Determinism first

An observation you cannot repeat is not evidence. Before building capture:

- **Seed every RNG on the path to the output.** A scoped global override is
  enough to start; it does not require migrating every call site.
- **Freeze the clock.** Anything reading wall-clock time — animation, grain,
  flicker — must be driven by an explicit, steppable time.
- **Never reach a state by waiting.** Step the simulation a fixed number of
  times. Headless environments do not run animation loops.
- **Suspend anything that advances on its own** for the duration of an
  observation, and restore it afterwards.

## Step 3: The capture endpoint

Build the smallest thing that writes the real output to a file the agent can
read. For a dev server, a route that renders one named state and writes an
image. Gate it on the dev build — its absence is then a reliable signal that a
production build is being inspected.

It must take a **state** and produce **one** output, deterministically. It must
capture through the product's own pipeline: photographing a path the user never
sees is worse than not looking.

## Step 4: The named observation set

Create the set as code, with `intent` a **required** field so a frame nobody can
justify does not compile. Seed it with, at minimum:

- one baseline per major visual mode / theme / level;
- the **worst case** for readability — the most crowded, most cluttered state;
- each thing whose appearance is load-bearing for the product;
- one state per tier or device class, if the project has them.

Derive observation parameters; never hand-write an angle or a coordinate.

## Step 5: Instrumentation and budgets

Record a cost reading per observation. Prefer a stable quantity (draw calls,
element count, query rows) over a noisy one (wall-clock time). **Leave budgets
empty on the first run** — an unmeasured frame should report as unbudgeted,
which is the correct verdict. Fill them from the first deterministic run plus
headroom.

Then prove the gate fires: lower one ceiling deliberately, confirm a non-zero
exit, and put it back.

## Step 6: Wire it up

- A one-command driver (`shoot` or equivalent) that runs the whole set headless
  and exits non-zero on a breach.
- A `## Screenshots` section in `docs/standards/art-direction/design.md`, only for what
  differs from the defaults: dev command, shoot command, frame list, theme file and
  pictures folder (defaults: the `dev` and `shoot` scripts, `src/theme/frames.*`,
  `src/theme/theme.*`, `.shots`).
- A traps table in the project's standard, empty but present.
- The look statement: the target, and a **reference** if one exists. "Make it
  look better" is not actionable; "like *this*" is.

## Step 7: Verify the sensor before trusting it

- Shoot the set twice with no changes. **Every output must be byte-identical.**
  If not, go back to step 2 — something still moves.
- Read every image. Confirm each contains what its `intent` claims.
- Confirm none of the capture code reaches the production build.

For steps 1 to 7: do not report them complete until the two-run comparison passes. A sensor
that lies is worse than no sensor: it produces confident wrong answers.

---

## Step 8: Connect the pipeline (optional)

This step writes one standard, `game-art.md`. A pipeline that follows the `## Stage rules`
of the repository's standards then plans and checks art with each feature. Its text:

   ```markdown
   # Game art

   The look of the world is in `ART.md`, the screens in `DESIGN.md` when there is one, and every asset is a row in
   `docs/art/assets.md`.

   ## Stage rules

   - **Spec**: add a section `Art` that lists each asset the feature needs with its kind and route, or says "no new
     art". Read `## World` in `ART.md`. In a 3D world a humanoid is a character and any other living thing a creature.
     In a 2D world nothing goes to model-3d, level or scene-look: a moving humanoid or four-legged animal of 32 to 128 px is a `pixel character`; a standing one may be a still `sprite`, route draw-2d; every other figure (a bird, a slime) is a `sprite`, route draw-2d.
     In both worlds a figure under 32 px is a frame-by-frame `sprite`, route draw-2d.
     In the mixed world a humanoid or four-legged animal of 32 to 128 px is a `pixel character`, a standing one too (movement: idle), and never a model; other creatures are models. A new level is two rows: a grey level (`LV_<Name>_Grey`, kind `grey level`) and the finished level (`LV_<Name>`, kind `level`). Outside a 2D world its surfaces are rows of the kind `material set` and its light is a row of the kind `look` (`LK_<Name>_<Mood>`), both route scene-look. When `ART.md` is missing, or a kind has no
     `approved` row in the asset list, say that the user must first approve one example of it, made with
     `${CLAUDE_PLUGIN_ROOT}/skills/director/SKILL.md`.
   - **Plan**: add one task per asset of an approved kind. An asset of a kind with no approved example gets no task, only a row
     `blocked: needs an approved first example`. The task names the asset, the skill file to read in full and follow,
     its row in the asset list (the task adds it), and the check command that must exit 0:
     - 3D: `${CLAUDE_PLUGIN_ROOT}/skills/model-3d/SKILL.md`;
       `python3 ${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py glb <file> --profile pc --kind <kind>`,
       and the same with `--profile vr` for the VR file.
       `--kind` is `character` for characters and creatures, `prop` for the rest.
       For animations the task lists the clips that the report must name.
       Their check is also `python3 ${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py motion <file>`.
     - Images, sprites, backgrounds, icons and UI: `${CLAUDE_PLUGIN_ROOT}/skills/draw-2d/SKILL.md`;
       `python3 ${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py check <file>` for a PNG.
       An SVG has no check command: open it in a browser and look at it.
     - Simple shapes and sound made in code (route `dcg`): `${CLAUDE_PLUGIN_ROOT}/skills/dcg/SKILL.md`.
       A GLB takes the 3D check. A sound has no check command: the user listens to it.
     - Level: `${CLAUDE_PLUGIN_ROOT}/skills/level/SKILL.md`;
       `python3 ${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py level check <world.json>` for a grey level; a finished level also `level check <world.json>`, `level finished <approved world.json> <world.json> <LV_Name.glb>`, and, for a VR version, `python3 ${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py glb --scene <LV_Name.glb> --profile vr`.
     - Pixel character: `${CLAUDE_PLUGIN_ROOT}/skills/pixel-character/SKILL.md`;
       `python3 ${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py check <sheet> --expect-size <WxH> --require-alpha`.
     - Material set: `${CLAUDE_PLUGIN_ROOT}/skills/scene-look/SKILL.md`;
       `python3 ${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py material check <folder> [--profile vr]`. The task of a finished level also follows this skill: `material put <LV_Name.blend> <sets.json> --out <LV_Name.glb>` and `look shot <approved look.json> <LV_Name.glb> <folder>`, also when the look was approved on the grey level.
     - Look: `${CLAUDE_PLUGIN_ROOT}/skills/scene-look/SKILL.md`;
       `python3 ${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py look check <look.json>`. For a VR version, once the look is `approved` and the finished level is there, also `look bake <approved look.json> <LV_Name.glb> --out <LV_Name_VR.glb>` and `glb --scene <LV_Name_VR.glb> --profile vr`.

     A grey level needs no approved example: it always gets a task. The finished level and its models get tasks only when the grey row is `approved`. A look gets a task only when the grey row is `approved`. Every other kind, pixel characters too, keeps the rule that a first example must be approved.

     An art task has no unit test: its check fails before the file exists and passes after. It leaves pictures of the
     asset, and its row says `checked`.
     Only the user writes `approved`. Code tasks use a placeholder, so they do not wait for art.
   - **Publish**: every asset of the feature is `checked` or `approved` in the asset list, or `blocked` with the
     reason. The pull request description shows a picture of each new asset and names the blocked ones.
   ```

Fill in the paths, relative to the repository. Paths outside the repository (a plugin
install) differ per machine and version, so do not write them. Write the skill's name
(`director`, `draw-2d`, `art-review`, `model-3d`, `dcg`, `level`, `pixel-character`, `scene-look`) and `game_art.py` instead, and add this line
under `## Stage rules`: "In the folder of the game-art plugin, a skill is
`skills/<name>/SKILL.md` and the script `skills/director/scripts/game_art.py`. The task
gives their full path on this machine."

1. Find the repository's standards folder (default `docs/standards/`, created when there
   is none). A folder of an installed tool is not it.
2. The file is there: if identical to that text, say it is up to date and stop. Otherwise
   show a diff. Change nothing without a yes, and keep the user's edits.
3. It is not: show the name and full text, and ask whether features here go through a
   pipeline that follows these Stage rules. Write it only after a yes. After a no, write
   nothing: every art skill works as before.

After writing, add the file to a docs index that lists standards, and say how to undo:
Deleting the file disconnects the art skills.

---

## Rules

- **Build the sensor before the feature.** If quality cannot be read out of a
  file, that is the first task in the plan.
- **The first run should fail loudly** — every observation unbudgeted, nothing
  compared yet. That is the apparatus working.
- **Prefer numeric proxies to images wherever one exists.** Images are for
  discovery; proxies gate CI, where an image cannot.
