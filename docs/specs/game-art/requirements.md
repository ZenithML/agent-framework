# game-art: a game art package — Requirements

**Status:** Approved
**Last Updated:** 2027-01-01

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
- Upstream tools run at pinned commits and are cited in one table, with dates; none of their code is copied here.
- A game says once whether its world is 2D, 3D or pixel characters in a 3D world. The director then plans only what fits.
- A `level` skill takes a level from a plan to a walkable grey version in the browser, checked, before any detailed model is built.
- A `pixel-character` skill makes pixel characters that walk, run and idle in 2, 4 or 8 directions.
- A `scene-look` skill gives a level its materials, light and shadow: a lit picture to approve, exact numbers that any engine can match, and a
  version with the light baked in for VR.
- An `art-review` skill looks at a picture, says in the words of the trade what is missing and names at most three changes that help most, so that
  nobody has to know the words first.
- The clips of an animated model are measured and their poses looked at before anyone is told that it is finished.
- A maintainer has one short routine for judging a new reference and citing it.
- A game repository can connect these skills to the pipeline that builds its features, through one standard that it owns.
  Neither side names the other, and deleting that file disconnects them.
- The plugin is called `game-art`. An existing `render` install is moved over and keeps its local edits.

## Out of Scope

- Video and image-to-video animation (needs Grok or a paid key).
- Making every feature work on every provider: painted art relies on Antigravity.
- Animated 2D characters that are not pixel art; `draw-2d` makes them as still images.
- Building whole 2D maps (tile sets and tile maps).
- Changing the upstream level preview beyond its language: it is a working aid that is not shipped in a game, and its accessibility is
  upstream's.
- Upstream's scene, prop and paper-doll skills, and its script that paints through a paid image service.
- Engine import (Godot, Unity, Unreal). Assets are plain GLB; engine steps can come later. For light the skill gives numbers and two colours to
  match, not engine project files.
- Moving water, particles, bloom and other effects that only an engine draws; weather and a day that passes. The review may name them, and who makes them.
- A complete glossary: models know most words already. Game feel, sound, film editing and trailers.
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
**Then** one table names each upstream project with author, licence, pinned commit, the date of that commit, the date we added it
and what we use, and the pins are the ones the script runs. A row without one of these fails the test suite.

### Story 9: the director
**Given** a user describes a game (for example a 3D action RPG that also has a VR version)
**When** the agent follows the `director` skill
**Then** it writes `ART.md` (style, scale, camera with VR eye height, palette, lighting,
silhouettes, materials, animation with the shared skeleton, platforms and budgets, naming, folders) and
`docs/art/assets.md` (one row per asset: name, kind, route, platform, status), makes one asset per kind and shows it before
making the rest, and sends each row to `model-3d`, `draw-2d`, `dcg`, `level` or `pixel-character` (Story 14 says which). For PC and VR it plans one master with a lighter VR version.

**Given** a `DESIGN.md` at the repository root
**When** the director or `draw-2d` works
**Then** what is drawn flat on the screen follows `DESIGN.md` and what is in the world and lit follows
`ART.md`; a colour with a meaning in both is named by its token, not copied. Without the file,
`draw-2d` uses `ART.md`. The file is not required, and is not created unless the user asks.

### Story 10: 3D models
**Given** a row for a character, creature, weapon, prop or environment piece whose route is `model-3d`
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

### Story 14: 2D, 3D or both
**Given** a new game
**When** the agent follows the `director` skill
**Then** it takes the kind of world from the user's words, or asks for it in its one message of questions, writes it as the first
section of `ART.md`, and plans only the asset kinds of that world:

| World | Planned | Left out |
|---|---|---|
| `3D` | models and their animation sets, levels, 2D art | pixel characters |
| `2D` | pixel characters, sprites, backgrounds, 2D art | models, animation sets, levels, triangle budgets, the VR fields and VR versions |
| `pixel characters in a 3D world` | pixel characters, levels, models (with animation sets) for everything that is not a pixel character, 2D art | models of humanoids and four-legged animals |

2D art means UI, icons, single textures (one repeating tile included, no tile set) and concept images. A pixel character is a humanoid
(orcs and skeletons too) or a four-legged animal in cells of 32 to 128 px; in a mixed world one that only stands is a pixel character with
the idle movement, in a 2D world it may be a still `draw-2d` sprite. One under 32 px is a frame-by-frame `draw-2d` pixel sprite. Any other
creature (bird, slime, spider) is a model in a mixed world and a `draw-2d` sprite in a 2D one. `ART.md` leaves out the
fields that do not apply. A 2D world with a VR version is not supported, and the director says so.

**Given** pixel characters in a 3D world with a VR version
**When** the first pixel character is `checked`
**Then** the director asks the user to look at it in the headset, and makes no second one before their yes.

**Given** an `ART.md` from an earlier version, without that section
**When** the director runs
**Then** it proposes the world that the asset list fits (`3D` when a row has the route `model-3d` and none has `pixel-character`), asks for a yes, and adds
only that section. When the list is missing or fits more than one, it asks without a proposal.

**Given** a row for a level or a pixel character
**When** the director, or a pipeline connected as in Story 13, works on it
**Then** the row names the route `level` or `pixel-character`, and the standard that connects the pipeline names that skill file and the
check that must exit 0: for a grey level the map check, for a finished level also the finished-level check, for a pixel character the image check with the sheet's size and transparency.
A feature that needs a new level gets the grey level only, a row of its own; the finished level is a second row that waits for the user's yes.

### Story 15: a level that can be walked before it is built
**Given** a place to build in a 3D world
**When** the agent follows the `level` skill
**Then** it shows the user two or three layouts that differ in their routes, writes the chosen one as map data with the routes that
must work and those that must be blocked, checks it, and gives the user a preview to walk through in a browser without a network.
The preview page is in English and keeps the map's own names. The skill explains its keys in the user's language. It stops there for the user's yes, before any detailed model, and
after the yes copies the map data to an `approved` folder that is not edited again.

**Given** map data with a route that a wall blocks, or a blocked route that is open
**When** the level check runs
**Then** it exits non-zero and names the route and the place.

**Given** an approved grey level and its detailed models, made with `model-3d` and put together in one GLB
**When** the agent runs the finished-level check with the approved folder, the current map data and that GLB
**Then** it exits non-zero when the current map data differs from the approved one, or the GLB is not readable or holds no mesh. A wanted change
goes back to the preview and the user's yes. With Blender installed, a walk check follows every open route against the visible models, with
the player's height and width from the map data, and exits non-zero naming the places where the ground is missing or
something hangs in the player's body above ankle height (0.22 m). Whether models sit on the grey ones is judged by eye in pictures from the same camera. Without Blender
the skill says that the walk check was not done.
The level gets a row in `ASSETS.md`.

**Given** no Node.js 18 or newer
**When** a level command that needs it runs
**Then** it exits 1 and says what to install, and doctor says the same.

### Story 16: a pixel character that walks
**Given** a character for a 2D or mixed game, and a signed-in `agy`
**When** the agent follows the `pixel-character` skill
**Then** it settles the view, the size (32 to 128 px cells) and the movements, paints the character and one direction only (two images, three for the 128 px body),
and shows both to the user before it paints the rest. It says how many images the rest takes. People can walk, run and idle seen
from the side (2 directions), from above (4) or at an angle (8); four-legged animals at an angle (8).

**Given** the painted pictures
**When** the agent runs `character cut` on each picture and then `character sheet` (not the contact sheet of Story 5)
**Then** they write a transparent sheet on an exact pixel grid, with mirrored directions filled in, and a file that names cell size, rows
and the ground line. The sheet passes the image check, is looked at, and gets a row in `ASSETS.md`. The skill gives the import values for the engine.

**Given** a picture that is missing or not readable, a frame without a figure, a background that is not plain magenta, or a direction that is missing
**When** `character cut` or `character sheet` runs
**Then** it exits non-zero, names the picture and the frame or direction, and writes no result.

**Given** no `agy`, or a quota that is used up at any image
**When** the agent reaches a painting step
**Then** it keeps the pictures already made, and offers the user the pose picture and prompt to use by hand in the Gemini app, with the
path to save the result to, from where the cut command goes on. Otherwise the row says `blocked` with the directions still missing. It never uses a
service that needs a key.

### Story 17: a new reference
**Given** a maintainer with a link to a tool or an idea
**When** they follow `CONTRIBUTING.md`
**Then** it has them check licence, cost, overlap and safety, try the tool, and decide: use it at a pinned commit, take the idea only, or
leave it out. The first two add a row to the art standard, and the pull request says why. The Upstream table (Story 8) has a column that
says `run` or `idea`: the script's pins are exactly the `run` rows, and an `idea` row names the commit that was read. An Ideas table holds what
has no commit (an article, a hosted tool): link, author, the page's date or "undated", the date it was read, what was taken. A row
in either table with a field missing or a date that is not `YYYY-MM-DD` (or "undated" where allowed) fails the test suite.

### Story 18: material sets
**Given** a surface a level needs (stone floor, plaster, planks)
**When** the agent gets a set from Poly Haven by its name, or makes one from a painted seamless tile
**Then** one folder holds the colour, the surface direction (normal, OpenGL style) and one picture with occlusion, roughness and metal as glTF packs
them, all the same square size, and a small file with the source, the author, the licence and the size in metres. A set made from a tile says
that its surface detail is estimated from the colour. No account or key is used.

**Given** a material set
**When** the material check runs
**Then** it exits non-zero and names the picture when one is missing, not square, not a power of two, of another size than the others, over the profile's texture edge, has a visible
seam, or is not a normal map.

**Given** an unknown name, a name that has no such three square pictures, no network, or a download that breaks off
**When** the agent gets a set
**Then** it exits non-zero with the reason, and an older folder stays as it was.

### Story 19: a look to approve
**Given** an approved grey level, or a finished one
**When** the agent follows the `scene-look` skill
**Then** it writes two or three looks that differ in time of day or mood as plain data (sun direction, colour, strength and softness, sky, fog, lamps, cameras), renders
each from the same cameras, shows the pictures side by side, and stops for the user's choice. The chosen look gets a row in the asset list and is
copied to an `approved` folder that is not edited; the bake uses that copy. A look fits `## Lighting` in `ART.md`, which also names the default look file for levels without one of their own.

**Given** a look file with a missing or unknown field, a value out of range, or a colour that is not `#RRGGBB`
**When** the look check, the picture or the bake runs
**Then** it exits non-zero before anything is rendered and names the field.

**Given** an approved look
**When** the game is set up in any engine
**Then** the look command prints what a plain near-white test floor must look like in sun and in shadow, as two colours, so that a person can match the engine's lights to the
picture by comparing a test square. The skill says which parts an engine must draw itself: live shadows, fog, glow.

### Story 20: baked light for VR
**Given** a level GLB and its approved look
**When** the agent runs the bake
**Then** it writes a second GLB in which light and shadow of things that do not move are stored in the model. The colour pictures, the names of the objects it keeps, the colliders and
glowing surfaces stay, and no lights are needed in the engine. With tone mapping and fog off, an engine that reads vertex colours and the unlit material extension shows the same picture. The command prints the triangles before and after; the VR scene check judges them.

**Given** things that move (characters, doors)
**When** the skill is followed
**Then** they stay out of the bake, and the skill says to light them with the look's numbers and give them a simple blob shadow in VR.

**Given** a 2D world
**When** the director plans
**Then** it plans no look, no material set and no bake.

### Story 21: a review that names what is missing
**Given** a picture of an asset or a level, and a remark such as "it looks flat", or no remark
**When** the agent follows the `art-review` skill
**Then** it looks at the picture itself, and at a small version in greys with measured brightness, goes through eight areas (shape, composition, surfaces, light, effects, camera,
animation, 2D and pixel art), leaves out those that the picture cannot show, and answers with at most three changes, the most useful first. Each has what is seen and where in the picture, the term with a
plain explanation, the exact setting, file or command to change, and who does it: model, surface, look, layout, picture, animation or engine.

**Given** a style in `ART.md` that wants what would otherwise be a fault (flat colours, hard outlines, near black)
**When** the picture is reviewed
**Then** it is not reported, and a change never goes against `ART.md`. When the picture is fine the review says so and invents nothing.

**Given** a game with a VR version
**When** a change is proposed
**Then** it suits VR or comes with its VR replacement; blur, depth of field, camera shake and cameras that move by themselves are never proposed for VR.

**Given** the user asks for a review
**When** the changes are named
**Then** nothing is changed until the user picks; an approved asset, look or layout changes only through its own skill's yes.

**Given** a skill that makes art (`model-3d`, `scene-look`, `draw-2d`, `pixel-character`) has the first asset of a kind, or a look, ready to show
**When** it has passed its checks
**Then** it reviews the pictures once and makes the changes that lie inside its own unapproved work and need no further painted image. A changed version passes the same checks again or is dropped; the better one is kept, its record is brought up to date, and
the user sees it with what was left open.

**Given** a batch of further assets in the director's run
**When** its contact sheet is shown
**Then** the sheet is reviewed once, as a report: nothing is changed by it.

**Given** a term that the plugin's table does not hold
**When** it is the right one
**Then** the agent uses it all the same, and checks the documentation of the tool or engine before naming a setting it is not sure of.

### Story 22: a movement is checked, not trusted
**Given** a rigged GLB with clips
**When** `game_art.py motion` runs on it
**Then** it names for each clip that fails the check, the bone and the time, and exits 1: nothing moves; the last pose of a loop is not its first; in a loop, a foot slides while it
stands or goes below the height where it stands. A clip named `*_loop`, or given with `--loop`, is a loop.

**Given** a walk made on the spot
**When** it is measured
**Then** the ground passing evenly under the feet is not sliding, and the report gives the speed at which the game must move the figure.

**Given** a clip that plays once (a fall, a lunge), a loop that ends one frame early, or a bone that jumps in one frame
**When** it is measured
**Then** it is a thing to look at, and no failure.

**Given** feet that cannot be found by name, or that never come down to their standing height
**When** the file is measured
**Then** the report says that sliding was not measured. It is never silent about a check it did not make.

**Given** a clip name
**When** `render_views.py --clip` runs
**Then** it writes pictures of that clip at even times, from one camera, with the ground where the model stands.

## Constraints

- `squint` needs `uv`; without it the review goes on by eye and says that the brightness was not measured.
- `look check` needs only Python; `material` needs `uv`, and `fetch` the network; `look shot` and `look bake` need Blender, or `uv` for the `bpy` package.
- Our script uses the Python standard library only. `doctor`, `glb` and `upstream` need no `uv` (`upstream` needs `git`), nor does `blend` with Blender
  installed; the image commands and `pixel-character` do. The `level` commands need Node.js 18 or newer and `git`, and the walk check
  of the finished level an installed Blender.
  The pinned Blender skills need an installed Blender 5.2 or newer. `pixel --subject` also needs a Claude sign-in
  and `paint` an Antigravity one. No configuration file is needed. macOS and Linux.
- Terms: only the unmodified `agy` binary in headless mode, for the person signed in.
- UI art meets WCAG 2.1 AA: text stays real text (1.4.5), meaningful graphics have 3:1 contrast (1.4.11) and a text
  alternative, decorative ones are hidden from assistive technology (1.1.1). The skill lists these as checks.

## References

- Art terms, all read 2027-01-01: [agent-prompts](https://github.com/melodic-software/agent-prompts) (MIT), [game-polish-skill](https://github.com/adewale/game-polish-skill) (MIT), [vibedgames](https://github.com/kyh/vibedgames) (MIT);
  [Unreal: XR best practices](https://dev.epicgames.com/documentation/en-us/unreal-engine/xr-best-practices-in-unreal-engine)
- [hd2d-world-builder](https://github.com/Return7-T/hd2d-world-builder) (MIT), [nb3-pixel-craft](https://github.com/cayden970207/nb3-pixel-craft) (code MIT, pictures CC0), read 2026-12-30
- blender-game-skills (MIT), blender-skills (MIT), sprite-gen (Apache-2.0), awesome-gamedev-agent-skills (Apache-2.0), agent-sprite-forge (MIT), ply2d (MIT)
- [Meta: Quest performance ranges](https://developers.meta.com/vr/documentation/unity/unity-perf/)
- [Antigravity FAQ](https://antigravity.google/docs/faq), [Claude Code plugin renames](https://code.claude.com/docs/en/plugins/host-marketplace)
- [`flat-skill-prefix`](../flat-skill-prefix/design.md), [`release`](../../standards/release/design.md)
