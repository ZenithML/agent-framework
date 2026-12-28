# game-art: a game art package — Requirements

**Status:** Approved
**Last Updated:** 2026-12-28

## Problem Statement

A person building a 3D action RPG, with a VR version, needs what an art studio makes: concept art, characters,
creatures, weapons, props, environment kits, textures, rigs, animation, icons and UI, all in one style and light
enough to run. The `render` plugin checks visual work and builds simple three.js models and sound; it has no
2D art, no Blender route, no plan for a whole asset list and no VR limits. Its name describes only the
checking half. Good open-source tools for the missing parts exist and need no extra service.

## Goals

- One skill, `director`, turns a game idea into an art direction file and an asset list, then drives the other skills
  through it: one finished asset of each kind first, then the rest.
- A `model-3d` skill builds rigged, textured, game-ready GLB models in Blender with pinned upstream skills.
- One command says whether a GLB, or a whole scene of them, fits a PC or a standalone VR budget.
- With the `draw-2d` skill, an agent can make pixel art of 8 to 48 px itself, and painted images through the user's own
  Antigravity (`agy`) sign-in.
- Our commands never use a provider API key and never start a paid route.
- Every raster asset passes a check command before it is used, and every asset, SVG included, has a row in `ASSETS.md`.
- Upstream tools run at pinned commits and are cited in one table; none of their code is copied here.
- A game repository can connect these skills to the pipeline that builds its features, through one standard that it owns.
  Neither side names the other, and deleting that file disconnects them.
- The plugin is called `game-art`. An existing `render` install is moved over and keeps its local edits.

## Out of Scope

- Video and image-to-video animation (needs Grok or a paid key).
- Making every feature work on every provider: painted art relies on Antigravity.
- Engine import (Godot, Unity, Unreal). Assets are plain GLB; engine steps can come later.
- Bundling image-to-3D models. The standard names one that a user with a 24 GB NVIDIA GPU can run, and says which licence excludes the EU.
- Replacing `dcg`: it stays for small three.js models and sound made without Blender.
- Moving `zenith-agent-platform` to the new name; it pins an older release and is not affected.

## User Stories & Acceptance Criteria

### Story 1: pixel art without another model call
**Given** an agent wrote a character grid (a palette and rows of keys)
**When** it runs the pixel command on that file
**Then** the output folder holds the PNG frames, an enlarged preview and a report. A grid that breaks a rule exits non-zero and names the frame and row.

### Story 2: painted art on the Google plan
**Given** `agy` is installed and signed in
**When** the agent runs the paint command with a prompt and an output path
**Then** a PNG and a report with the prompt and provider are written there.

**Given** `agy` is missing, signed out or out of image quota
**When** the agent runs the paint command
**Then** it exits non-zero with upstream's reason, writes no PNG, and tries no other provider and no second time.

### Story 3: no paid route
**Given** variables that hold provider keys are set (the design lists the names)
**When** any command runs
**Then** the upstream tool does not see them.

**Given** an option that names another provider, a paid batch or credits (the design lists them)
**When** any command runs with it
**Then** it exits 2, names the option, and starts nothing. Spending AI credits after the plan's quota is a
switch in the user's own Antigravity account that we cannot read; doctor and the skill say so.

### Story 4: know what works here
**Given** any machine with Python
**When** the agent runs the doctor command
**Then** it prints one line per route (local tools, Blender, Claude, Antigravity) that says ready, or what to do, and makes no
image. It exits 0 when `uv` is there and 1 when it is not.

### Story 5: check before use
**Given** image files and a size, transparency or colour limit
**When** the agent runs the check command
**Then** it exits 0 when all pass, else non-zero naming the file and the limit.

**Given** a set of image files
**When** the agent runs the sheet command with an output path
**Then** that file shows all of them, enlarged and labelled, on one image.

### Story 6: the draw-2d skill
**Given** a user asks for a sprite, icon, texture or UI illustration
**When** the agent follows the skill
**Then** the skill has it write a style brief first; pick SVG, pixel or painted by the kind of asset; paint at most two images before
showing them to the user; run check; look at the asset in the real screen; and add a row to `ASSETS.md` with
file, tool and commit, prompt or grid, and licence. When Antigravity is itself the agent, it uses its own image
generator and follows the same steps.

### Story 7: rename without breakage
**Given** a project with `render@sdd-harness` enabled
**When** it updates the marketplace
**Then** the marketplace's `renames` map sends `render` to `game-art`.

**Given** a flat install made with `--with-render`
**When** the new installer runs with `--with-game-art` or `--with-render`
**Then** `render-*` skills move to `game-art-*` with local edits kept. When the `game-art-*` file already exists, an unedited old
file is removed, and an edited one stays with a warning.

**Given** a flat install under either name
**When** the installer runs with `--status`
**Then** it says that the game-art plugin is included and lists what a re-run would change. The art settings (`render`, `commands.shoot`) are no longer part of `.claude/sdd/config.json`: the screenshot skills read a `## Screenshots` section in the look standard, or use their defaults.

### Story 8: credit
**Given** the plugin's standards
**When** a reader opens the art standard
**Then** one table names each upstream project with author, licence, pinned commit and use, and the pins are the ones the script runs.

### Story 9: the director
**Given** a user describes a game (for example a 3D action RPG that also has a VR version)
**When** the agent follows the `director` skill
**Then** it writes `ART.md` (style, scale, camera with VR eye height, palette, lighting,
silhouettes, materials, animation with the shared skeleton, platforms and budgets, naming, folders) and
`docs/art/assets.md` (one row per asset: name, kind, route, platform, status), makes one asset per kind and shows it before
making the rest, and sends each row to `model-3d`, `draw-2d` or `dcg`. For PC and VR it plans one master with a lighter VR version.

**Given** a `DESIGN.md` at the repository root
**When** the director or `draw-2d` works
**Then** what is drawn flat on the screen follows `DESIGN.md` and what is in the world and lit follows
`ART.md`; a colour with a meaning in both is named by its token, not copied. Without the file,
`draw-2d` uses `ART.md`. The file is not required, and is not created unless the user asks.

### Story 10: 3D models
**Given** a row for a character, creature, weapon, prop or environment piece
**When** the agent follows the `model-3d` skill
**Then** it works from a concept image or the art direction file, uses the pinned Blender skills, shares one humanoid skeleton,
makes LODs, exports GLB, looks at renders of it, passes the budget check, and records sources in `ASSETS.md`.

**Given** the name of a pinned upstream skill set
**When** the agent runs the upstream command
**Then** it gets a local folder at exactly that commit, fetched once; an unknown name exits 2 and lists the known ones.

### Story 11: budgets
**Given** a GLB file, a profile (`pc` or `vr`) and a kind (`prop` or `character`)
**When** the agent runs the glb command
**Then** it reports triangles of the most detailed LOD, draw calls, materials, largest texture, bones and clips, and exits 1 naming each limit
that is passed, else 0. A file that is not a readable GLB exits 2.

**Given** several GLB files with counts
**When** the agent runs it with the scene option and the `vr` profile
**Then** the sums are compared with Meta's published Quest 3 range for a busy scene.

### Story 12: a Blender script without a Blender install
**Given** a Python script that uses `bpy`
**When** the agent runs the blend command
**Then** an installed Blender runs it when there is one, else the Blender Foundation's `bpy` package does, and the command says which. The script's exit code is returned.

### Story 13: connect to the repository's pipeline
**Given** a game repository whose features go through a pipeline that follows the `## Stage rules` in its standards folder
**When** the user runs `game-art-init`, or `game-art-init --connect` for this step alone
**Then** the agent shows `docs/standards/game-art.md` and writes it after a yes. It says where the look and the asset list
are, and gives three rules: the spec lists the art a feature needs, or "no new art"; the plan has one task per asset with
the skill file to follow and the check that must pass, and code tasks use a placeholder; the pull request shows pictures.

**Given** the file already exists
**When** the step runs again
**Then** the agent shows what a newer version would change, and changes nothing without a yes.

**Given** a no, or no such pipeline
**When** the step runs
**Then** no file is written, and every art skill works as before.

## Constraints

- Our script uses the Python standard library only. `doctor`, `glb` and `upstream` need no `uv` (`upstream` needs `git`), nor does `blend` with Blender installed; the rest do.
  The pinned Blender skills need an installed Blender 5.2 or newer. `pixel --subject` also needs a Claude sign-in
  and `paint` an Antigravity one. No configuration file is needed. macOS and Linux.
- Terms: only the unmodified `agy` binary in headless mode, for the person signed in.
- UI art meets WCAG 2.1 AA: text stays real text (1.4.5), meaningful graphics have 3:1 contrast (1.4.11) and a text
  alternative, decorative ones are hidden from assistive technology (1.1.1). The skill lists these as checks.

## References

- blender-game-skills (MIT), blender-skills (MIT), sprite-gen (Apache-2.0), awesome-gamedev-agent-skills (Apache-2.0), agent-sprite-forge (MIT), ply2d (MIT)
- [Meta: Quest performance ranges](https://developers.meta.com/vr/documentation/unity/unity-perf/)
- [Antigravity FAQ](https://antigravity.google/docs/faq), [Claude Code plugin renames](https://code.claude.com/docs/en/plugins/host-marketplace)
- [`flat-skill-prefix`](../flat-skill-prefix/design.md), [`release`](../../standards/release/design.md)
