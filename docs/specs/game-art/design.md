# game-art: a game art package — Design

**Status:** Approved
**Last Updated:** 2026-12-30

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
   | `motion FILE [--clip NAMES] [--loop NAMES] [--feet BONES] [--skip CHECK] [--json]` | our own reader, `motion.py` beside it | nothing |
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
   `markdown` block; there is no script and no setting. The standards folder is the repository's own (default `docs/standards/`). The text as of 0.5.0 (item 7 adds the worlds, levels and pixel characters; the skill holds the current text):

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

7. **Worlds (Story 14)**: `ART.md` starts with `## World`, one line: `3D`, `2D` or `pixel characters in a 3D world`. In `director`:
   - Step 1: `ART.md` without that section is not left alone: propose the world by the rule of Story 14, ask, add only that section, then go on. Step 2 asks for the world first, unless the user said it; 2D with VR is refused there.
   - Step 3: the table of Story 14 and the rule for other creatures and figures under 32 px decide the kinds and routes, with example rows `LV_Harbour_Grey | grey level | level`, `LV_Harbour | level | level` (a finished level is a row of its own, `blocked: needs a yes on LV_Harbour_Grey` until the grey row is `approved`) and
     `CH_Knight_Pixel | pixel character | pixel-character`. `LV_` joins the name prefixes. In a 2D world `## Scale` holds sizes in px, and `## Platforms and budgets`, the VR text and the skeleton are left out.
   - Step 4: hero, then the first level's grey version (its yes comes in the `level` skill), then the other kinds. In a mixed world with VR, a `checked` first pixel character waits for the user's yes after a look in the headset; no headset: the user may say yes without it.
   The world is a line in the game's own file; there is no setting. In `game-art-init` Step 8 the Spec rule reads the kinds from `## World`: in a 2D or mixed world the rule of
   Story 14 gives `pixel character` or `sprite`, nothing in a 2D world is a model, and a 3D world has characters and creatures as before; a new level is two rows, grey and finished. The Plan rule gets two lines: `level` (the skill; `level check <world.json>` for a grey level; for
   a finished level also `level finished`) and `pixel-character` (the skill; `check <sheet> --expect-size <WxH> --require-alpha`), and "A grey level needs no approved example: it always gets a task. The finished level and its models get tasks only when the grey row is `approved`." Every other kind, pixel characters too, keeps the rule that a first example must be approved. `draw-2d` and `model-3d` point to the new routes in one line each.
8. **`level` skill** (Story 15) and command. `game_art.py level VERB` runs one script of `hd2d-world-builder` (`https://github.com/Return7-T/hd2d-world-builder`, 8d5004738401c7059b8a307de8f759d4f049c888, 2026-12-24; fetched on first use) and returns its exit code:

   | Verb | Runs |
   |---|---|
   | `check WORLD.json [ROUTES.json]` | `node check-world.mjs` |
   | `preview WORLD.json NEW_FOLDER [ROUTES.json]` | `node blockout.mjs`: `index.html` (no network), `plan.svg`, `blockout.glb`, a Godot project. Then the wrapper puts the page's own texts in English; a text it cannot find exits 1 |
   | `views WORLD.json [upstream options]` | `node check-views.mjs`: what the game camera hides; exit 2 lists places to look at |
   | `finished APPROVED.json WORLD.json LEVEL.glb` | `node check-stage.mjs` when the GLB holds images, else `node check-modeling.mjs` |
   | `walk SCENE.blend WORLD.json ROUTES.json` | `blender -b --factory-startup SCENE.blend --python-exit-code 1 -P check-clearance.py -- WORLD ROUTES`; installed Blender only, never `bpy` |

   For every verb but `walk`, Node is looked up on PATH and must be 18 or newer, else exit 1 with the install words doctor prints; doctor gets a `Levels:` line. Files: `art/levels/<Name>/` holds `world.json`,
   `routes.json`, `approved/` (both files, copied after the yes), `preview-<n>/` (a new folder each time) and the `.blend`; the level GLB goes to the assets folder as `LV_<Name>.glb`.
   The skill: read `ART.md`; two or three layouts as short text with a top-view sketch (SVG), each with a different route; map data in metres
   (`x` right, `z` south, `y` up, points `[x,z,y]`; a last point with `false` must be blocked); check; preview; look at it in a browser; keys explained (WASD, Shift, Space, drag, wheel, R); `views` when the game camera is fixed;
   stop for the yes; then models by `model-3d` placed at Blender `(x, -z, y)`, `finished`, `walk`, pictures of both versions from the same camera, budgets with `glb --scene`,
   `ASSETS.md`. VR: route and scale work the same; the skill says the preview is not in VR and the `views` camera is not a headset.
9. **`pixel-character` skill** (Story 16) and command. `nb3-pixel-craft` (`https://github.com/cayden970207/nb3-pixel-craft`, 4735224b41d8a8e888bca3c7c32e063b5e872add, 2026-12-29) is fetched with only `tools`, `mannequins`,
   `starters`, `references`, `SKILL.md` and `LICENSE` (11 MB of 89), a sparse checkout; its sister skills, which hold the paid script, are not fetched. `upstream nb3-pixel-craft` prints the root folder, the others print `skills` as before.
   `game_art.py character ARGS` runs `uv run --no-project --python 3.13 --with pillow==13.0.0 --with numpy==2.5.3 skills/pixel-character/scripts/character.py --tools <root>/tools ARGS`, our own script around two upstream tools:

   | Verb | Does |
   |---|---|
   | `cut PICTURE --body BODY --out FILE.png` | checks that at least 90% of a border strip (1% of the width) is magenta, runs `extract_nb3_strip.py` into a temporary folder, checks that every frame has a figure no larger than its cell, then moves the strip to FILE |
   | `sheet --body BODY --view side\|top\|angle\|animal --strips FOLDER --name NAME --out FILE.png` | runs `assemble_sheet.py --emit-meta` into a temporary folder, then moves FILE.png and FILE.meta.json into place |

   A failed check exits 1, names the picture and the frame, direction or background, and leaves an older FILE as it was. In `sheet` a missing strip, and upstream's empty or clipped frames, fail; its floating foot and wobble
   findings are printed as `LOOK:` lines and do not fail, because a person decides. The metadata gets `footY` (27, 40, 58, 110, 59, 51 in the order of the bodies below) and the final file name. BODY is `chibi_32`, `cozy_48`, `studio_64`,
   `heroic_128`, `side_chibi_64` or `quad_pet_64`. Views are upstream's `side2`, `topdown4`, `iso8`, `quad_iso8`; `side` goes with `side_chibi_64`, `animal` with `quad_pet_64`, `top` and `angle` with the other four, and another pair exits 2
   naming the right views. One sheet per movement: strips are `<Name>_<movement>_<DIR>.png` (`..._<DIR>_h0.png` and `_h1.png` for `heroic_128`) and `--name` is `<Name>_<movement>`. DIR to paint: R for side; S, E, N for top; S, SE, E, NE, N for angle and animal.
   Pictures from 1024 to 2304 px wide work: tried with blurred JPEG copies of the pose cards.
   The skill's references, all in the fetched folder:

   | View | Character picture from | Pose card | Prompts | Ratio |
   |---|---|---|---|---|
   | top, angle | `starters/<body>/*_nb3_card.png` | `mannequins/<body>/<topdown4 or iso8>/cards/ref2_<movement>_<DIR>_2x4.png` | A1, B0 | 4:3 |
   | the same, `heroic_128` | the same | `..._<DIR>_h0.png`, then `_h1.png` with the painted h0 as first picture | A1, B, C | 16:9 |
   | side | `mannequins/side_chibi_64/side2/cards/ref_pose_idle_R.png` | `.../side2/cards/ref2_<movement>_R_1x4.png` | S1, S2 | 16:9 |
   | animal | `starters/quad_pet_64/*_nb3_card.png` and `mannequins/quad_pet_64/<species>/iso8/ref1_pose_SE.png` | `.../<species>/iso8/cards/ref2_<movement>_<DIR>_2x4.png` | Q1, Q2 | 4:3 |

   Species: `cat_chibi`, `dog_shiba`, `teacup_piggy`, `fox_spirit`, the nearest one. Steps: `ART.md`; view, body, movements; say the number of images (1 for the character, then per movement 1 for side, 3 for top, 5 for angle and animal,
   double for `heroic_128`); paint the character at 1:1, then one direction, each `paint --ref <first> --ref <second>` and never `--transparent`, the cutter needs the magenta; cut; show both; stop for the yes; the rest; sheet; `check`; look at each row at three times its size;
   `ASSETS.md`; import values from `references/engine-import-guide.md`. In a 3D world the sheet stands on a flat card that faces the camera. Without `agy`, or when the quota ends, the pictures made stay, and the user gets the picture paths, the prompt and the path to save
   to for the Gemini app; else the row says `blocked` with the missing directions. When Antigravity is the agent it uses its own image tool with the same pictures.
10. **Sources (Stories 8 and 17)**: the Upstream table in `art.md` becomes `Project | Author | Licence | Commit | Commit date | Added | Use | What we use`, `Use` being `run` or `idea`. Below it `### Ideas`:
   `Source | Author | Page date | Read | What we took`, with Meta's Quest ranges as its first row. The image quota rule there gets its one exception, three images for a 128 px pixel character. `CONTRIBUTING.md` gets `### Adding a reference to game-art`: five checks (licence allows commercial use and is not limited by region; no
   service beyond the user's Claude and Google plans; not covered already; scripts read before they run, and no key or network use hidden in them; one real trial) and three outcomes (`run`, `idea`, left out and why, in the pull request).
   game-art 0.6.0; sdd stays as it is, because the installer copies every skill folder of the plugin.

11. **`scene-look` skill** (Stories 18 to 20) and two commands. Our own code; no upstream code is fetched. `hd2d-world-builder`'s English `materials.md` and `lighting.md` (same pinned commit)
   are credited for ideas in the Upstream row's last column.

   `game_art.py material VERB` runs `skills/scene-look/scripts/material.py` through `uv run --no-project --python 3.13 --with pillow==13.0.0 --with numpy==2.5.3`:

   | Verb | Does |
   |---|---|
   | `fetch ID --out DIR [--size 1k\|2k\|4k]` | asks `https://api.polyhaven.com` (`/info/ID`, `/files/ID`) with the user agent `game-art`, downloads `Diffuse`, `nor_gl` and `arm` as JPG from `dl.polyhaven.org` only, checks each md5. Default 1k. An ID that is not a texture with these three, square, in that size exits 1 and says what is missing. `metres` is the first of `dimensions` (mm) / 1000 |
   | `make COLOR.png --out DIR --metres N [--roughness 0.8] [--metal 0] [--depth 1.0] [--name] [--author] [--licence]` | exits 1 on a picture that is not square, not a power of two or has a seam (words: run `edit background-tile`, resize). Name, author and licence default to the folder name, `own` and `not stated`. Height from blurred brightness, slopes taken with wrap-around so that the seam stays closed; occlusion from the height; constant metal |
   | `check DIR [--profile pc\|vr]` | the rules of Story 18, limits as `glb` uses them (4096, 2048); `pc` when left out |

   | `put SOURCE SETS.json --out FILE.glb` | our own script `put_on.py` through `blend`: puts sets on the named meshes of a `.blend` or `.glb` and writes a new GLB |

   `SETS.json` is `{"art/materials/cobble":["Quay*","Bridge"],"art/materials/plaster":["House"]}`: a set folder and the object names (`*` allowed) it goes on. `put` never changes SOURCE and refuses FILE equal to it. It replaces the materials and UVs of those meshes only: one tile is as large as the set's `metres`, by box projection in world axes, with mesh
   instances split first, since each stands elsewhere. Modifiers are applied; vertex colours, custom properties, names, other materials, and animation stay. A name without a mesh, a mesh named for two sets, and a set that `material check` refuses exit 1 and write nothing. The result is written beside FILE, read back (names, textures) and renamed.
   `--out DIR` of `fetch` and `make` may be missing, empty or an older set (it holds `material.json` and nothing but a set's files); any other folder exits 1 and stays as it was.

   DIR holds `basecolor.jpg` or `.png`, `normal.*`, `orm.*` and `material.json`: `{"version":1,"name","metres","source","author","licence","url","estimated"}`. It is built in a temporary folder beside DIR and renamed into place.
   Seam: the mean difference between the first and last column (and row) is compared with the differences between neighbouring columns (rows) inside. Over 8 times their mean plus 6 levels, and over 98% of them, is a seam and exits 1; no genuine set of 131 fetched from Poly Haven is over it.
   A tile that only looks cropped cannot be told from a genuine one by numbers, so `make` prints a `LOOK:` line from 3 times plus 2 levels on, asking to view the tile repeated 2 x 2. Normal map: mean blue at least 200, mean red and green within 40 of 128 (all 131 pass; their colour and orm pictures do not).

   `game_art.py look VERB`: `check LOOK.json` runs in `game_art.py` itself (standard library). `shot LOOK.json SCENE.glb OUT_DIR [--size WxH]` and `bake LOOK.json LEVEL.glb --out FILE.glb [--detail 0.5]` check first, then run
   `skills/scene-look/scripts/look.py` through `blend` (installed Blender, else `bpy`), Cycles on the CPU.

   The look file, `art/looks/<Name>.json`, in the axes of `world.json` (`x` right, `z` south, `y` up, points `[x,z,y]`, metres):

   ```json
   {"version":1,"name":"Harbour dusk",
    "sun":{"azimuth":250,"height":18,"color":"#FFB873","strength":3.2,"softness":3},
    "sky":{"color":"#8FA6D9","strength":0.6},
    "fog":{"color":"#C9B7B0","start":15,"density":0.01},
    "lamps":[{"name":"Lantern","at":[2,-3,2.4],"color":"#FFC27A","strength":60,"radius":0.1}],
    "views":[{"name":"gate","eye":[-9,6,5],"look_at":[4,0,1],"fov":40}]}
   ```

   `azimuth` is where the sun stands: 0 north (minus z), 90 east (plus x), 0 to 360. `height` above 0 to 90. `strength` of the sun 0 to 20 and of the sky 0 to 5, `softness` 0 to 20 degrees, lamp strength 0 to 5000 W, `radius` 0 to 2. `fov` is vertical, 8 to 100.
   Required: version, name, sun, sky, at least one view. Fog and lamps may be left out. View and lamp names are unique and made of letters, digits, dash and underscore, because they become file names. Unknown fields fail.

   Colours in the file are sRGB; `L()` makes them linear (Blender gets linear values) and `S()` turns a result back. The picture uses the Standard view transform, without tone mapping, so the numbers can be compared. `look check` prints the two colours of a horizontal test floor:
   shadow = `S(0.8 x L(sky.color) x sky.strength)`, sun = `S(0.8 x (L(sky.color) x sky.strength + L(sun.color) x sun.strength x sin(height) / pi))`, each channel cut at 1 before `S`, and it says so when one is cut.
   The test square to compare has base colour `#E7E7E7` (linear 0.8), roughness 1, no specular, on open ground, without lamps, nearer than `fog.start`.
   Fog: in linear light and for camera rays only, so that it lights nothing, every surface is mixed towards the fog colour by `1 - exp(-density x max(0, distance from the camera - start))`, the formula the skill gives for engines. The sky is not fogged. Pictures go to `OUT_DIR/<look file name>-<view>.png`, so `game_art.py sheet` puts looks side by side.

   Bake: colliders are copied unbaked and cast no shadow; lower LODs are dropped and named; a skinned, morphing or animated mesh exits 1, naming it, because it moves. Every instance first gets mesh data of its own, since each copy stands in other light (the file grows, triangle and draw call counts do not).
   Edges longer than `--detail` metres are split (0.25 to 4). Light and bounce are baked on a diffuse stand-in that keeps each surface's own colour and colour picture, with the look's sun, sky and lamps, into the corner colours, without the receiving surface's colour. Bounced light is thus tinted and as weak as in the picture, and a metal is lit like other surfaces and loses its reflections. A `COLOR_0` that is already there is multiplied in. Fog is not baked.
   A glowing material without a glow picture keeps its glow: the glow colour becomes the unlit colour and takes no baked light. That holds only when the glow is at least as bright as the surface colour and the material has no colour picture; otherwise the glow is added to the baked light and the colour picture stays. One with a glow picture loses the glow, and the command names it. Both light their neighbours in the bake, as in the picture. A material that was unlit before keeps its look, takes no baked light and is named. Alpha mode, cutoff and double-sided stay.
   Where a channel goes over 1, all three are scaled down together, so that the hue stays; when more than 2% of the corners are cut, the command says so and names the strength to lower. Each material becomes unlit (`KHR_materials_unlit`) with its colour and colour texture kept, normal and orm pictures dropped. Output is written beside FILE and renamed.
   Then the command reads the file back: the same names of kept objects, `COLOR_0` on every mesh and unlit on every material but the colliders; else exit 1 and no FILE.
   Points that no one sees (covered by something at most 0.1 m above them, inside a solid, under the ground, or within 0.01 m of such a point), and points of another object closer to a strong glow than half of `--detail` (at most 0.25 m), which would show as a star, take the light of the nearest visible points of the same surface, so that a window, a tread or the foot of a house has no dark rim.
   Limit: shadow edges are as sharp as `--detail`, so a slanting one is jagged, and at the foot of a thing its shadow and the dark line of contact can start up to one `--detail` late.
   Time: every point is sampled until its light is even, for at most ten passes over the whole level; the command prints the expected wait when that can pass about a minute. Noise that is left is averaged with neighbours that differ by no more than the noise.

   The skill: read `## World` (2D: stop) and `## Lighting`, where the line `Look: art/looks/approved/<Name>.json` names the default look; a list of the level's surfaces, at most one set per surface, fetched first, painted when none fits; `material put` into a new GLB (`art/levels/<Name>/<Name>_surfaced.glb` for the pictures of a grey level, `assets/LV_<Name>.glb` from the `.blend` for the finished one; the skill's steps 2 and 3 are done again for the finished level, also when a look is already approved); two or three looks; `check`; `shot`; `sheet`; all looks of a level have the same `views`, which the skill copies; stop for the yes; copy to `art/looks/approved/`;
   the finished level; `bake` for VR; `glb --scene`; `ASSETS.md` rows with author and licence. Asset list: kind `material set` (route `scene-look`) and kind `look` (`LK_<Level>_<Mood>`, route `scene-look`). A look may be tried on the grey level once that is `approved`.
   `level` step 8 points to it, the director gets both kinds in the `3D` and mixed worlds, the connection standard gets the two routes with their checks. In a mixed world pixel characters are not lit by the bake: the skill says to tint them with the sun and shadow colours. game-art 0.7.0.

12. **The art review** (Story 21). Three parts:

   `standards/art-terms.md`: eight tables, one per area, about 60 rows in all, with the columns `Sounds like | Term | Change | Who | VR`. `Sounds like` holds the words of a person who does not know the term. `Change` names a setting, command or step that exists in this plugin,
   or for the engine the feature to switch on. `Who` is one of `model` (model-3d), `surface` and `look` (scene-look), `layout` (level), `picture` (draw-2d, pixel-character), `animation` (model-3d, pixel-character), `engine` (the game project, its camera too, within `## Camera` of `ART.md`). `VR` is `same`, `avoid`, or `instead: <what>`. A short list under the tables gives the pages the facts were checked against, with the date read.
   Our own words; nothing is copied from the lists named in the Ideas and Upstream tables of `art.md`.

   `game_art.py squint PICTURE --out FILE.png`: runs `skills/art-review/scripts/squint.py` through `uv` (Pillow, NumPy; the same pins as `material`). FILE shows three panels side by side, each of one size: a picture with both sides at most 320 px is enlarged by the largest whole factor that keeps both sides within 640, nearest neighbour; one over 640 is made smaller to fit. The panels: the picture, its lightness in greys, and three tones (dark, middle, light) of a copy shrunk to 64 px on the longer side (no larger than the picture) and enlarged again, which shows what the eye lands on. Here the two limits follow the picture, so that a night or a pale scene shows its own light and dark places: the middle of the 5th and 95th percentile, minus and plus a sixth of their distance (a distance under 30 counts as 30).
   It prints, over the pixels with alpha of at least 128, at the picture's own size, in CIE L* (0 to 100): the share below 5 and above 97, the 5th and 95th percentile, and the share of each tone (below 35, to 65, above). It prints numbers and no verdict, because a white icon, a night scene or a fog is right to be at an edge; the skill reads them against `ART.md` (`DESIGN.md` for UI) and the kind of asset. Transparent pixels are
   shown as a light and dark grey checker in every panel. A 16-bit picture is scaled to 8 bits, a photo is turned as its EXIF says, of an animation the first frame is used and named. A missing folder of FILE is made. Unreadable, missing or fully transparent PICTURE, or FILE equal to PICTURE: exit 1, nothing written. FILE is written beside itself and renamed.

   `skills/art-review/SKILL.md`: find the picture (the path; else the one row `checked` in `docs/art/assets.md` that has a picture; with several or none, ask which; for a GLB without a picture, `look shot` or the renders of its skill); read `ART.md` and `art-terms.md`; run `squint`; open the picture and the squint picture; write one line for each area that fails with what is seen where, one line that names the areas that pass, and one for those not shown or not applicable; then at most three changes, ordered
   by how much they help against the work they cost; stop for the user's pick. Without `uv`: by eye, and it says so. Frames of a running app against its contract are `frames`, one value to try out is `tune`; the description says so. Used by another skill before its stop: one round inside that skill's own unapproved work, never a further `paint` or `edit` beyond the image limit (such a change is left open), 3D from the same camera, the skill's own checks again, a failing version dropped, never a second round for the same asset, the better one kept and its `ASSETS.md` row brought up to date.
   `model-3d`, `scene-look`, `draw-2d` and `pixel-character` get one line: `model-3d` step 5 after the renders, `scene-look` step 4 after the sheet, `draw-2d` step 5, `pixel-character` step 6; for the first asset of a kind and for a look, not for concept images or compare sheets. A batch in the director's step 5 is reviewed once, on its contact sheet, as a report only. A grey level is not reviewed for surfaces or light. `frames` keeps judging the frames of a running app against its contract. game-art 0.8.0.

13. **The clip check** (Story 22). `skills/director/scripts/motion.py`, standard library only, imported by `game_art.py motion`. It reads the skeleton and the clips (`LINEAR`, `STEP`, `CUBICSPLINE`;
   whole-number tracks too), works out where each bone is 30 times a second, and compares lengths with the size of the skeleton, the longest edge of the box around its bones in the rest pose.

   | Check | Fails when | In |
   |---|---|---|
   | `still` | no bone moves 0.2% of the size | every clip |
   | `loop` | a bone in the last pose is more than 1% from the first, and more than two steps of its own motion; what the whole figure walked on is taken out | loops |
   | `slide` | a standing foot drifts more than 3% from the ground under it | loops, else `look` |
   | `sink` | a foot bone goes more than 3% below its height in the rest pose | loops, else `look` |

   A foot stands while its bone is within 1.2% of its rest height for at least five samples; the first and last are left out, since it lands and leaves in them. The ground's speed is the median speed
   of all standing feet, so a walk on the spot and one that travels are measured alike. Feet are toe or ball bones, and foot, ankle, paw or hoof bones of legs without them; IK and pole bones are not. 
   Limits were set on 10 CC0 characters by Quaternius (2027-01-02): a clean human walk drifts 0.4%, walks that visibly skate 6 to 11%. Falls and lunges there drag a foot on purpose, which is why only loops fail.
   Exit 2: no skeleton, no clip, an unknown clip or bone, a broken file, or tracks compressed with meshopt (measure before `gltfpack`).

   `render_views.py --clip NAME [--frames 8] [--view side]` plays the importer's NLA track of that name. The camera fits all its poses, so nothing leaves the picture and sizes compare.
   Not measured: hands on what they hold, weight, anticipation. `model-3d` step 5 has the agent look for these in the pictures.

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
| 14 | Where a game says 2D or 3D | a setting; a flag of the init skill; a line in `ART.md` | a line in `ART.md` | the user's wish: the game says it; one file holds the art choices |
| 15 | Levels | own map checker; upstream's scripts at a pinned commit; upstream's whole skill | upstream's scripts, our own skill text | its skill assumes HD-2D and is in Chinese; the scripts work for any 3D look |
| 16 | Pixel characters | extend `draw-2d`; a skill of its own | a skill of its own | many more steps and images than one sprite; `draw-2d` stays short |
| 17 | Painting them | upstream's paid script; `paint` | `paint` | no service beyond the user's plans |
| 18 | Upstream's cutter accepts an empty picture | trust it; check its report | check its report | a bad picture must not become an asset |
| 19 | Light for any engine | a project per engine; baked pictures only; numbers, a picture and two colours to match | numbers, a picture and two colours | the user's choice of any engine; GLB cannot carry shadows or fog, and engine light units differ |
| 20 | Baked light | light map pictures; one baked atlas per level; corner colours with unlit materials | corner colours | light maps are not in glTF; an atlas blurs repeating textures; corner colours are core glTF and cheap in VR |
| 21 | Free material sets | none; ambientCG; Poly Haven | Poly Haven | CC0; its [API terms](https://github.com/Poly-Haven/Public-API/blob/master/ToS.md) (read 2027-01-01) allow any use, commercial too, with a program name and a visible credit; and its packed picture already has glTF's order |
| 22 | Knowing the words | copy a glossary; fetch a pinned list; a short table of terms our tools act on, and a review | the table and the review | models know most words already (game-polish-skill's own tests, read 2027-01-01: what helps is judgement, not vocabulary); a list of 1,600 terms would have to be kept and read |
| 23 | Who starts a change after a review | the review itself; the user; the skill that made the picture | the user, or the skill inside its own unapproved work | the user gives the approvals, and a review that edits cannot be trusted as a review |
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
| Boundary & Payloads | a picture without a figure, or without a plain background | `character cut` exits 1 naming the frame, and writes nothing | a bad picture is not cut |
| Boundary & Payloads | a route blocked by a wall, or an open one that should be blocked | upstream's exit code and message, naming the route | a level check names the route |
| Boundary & Payloads | Node.js is missing or older than 18 | exit 1 with the install words, nothing fetched | levels need Node.js 18 |
| Concurrency/State | `character cut` is stopped half way | FILE is not there, or is the older one unchanged | a bad picture is not cut |
| Transport/Network | Poly Haven is not reachable, does not know the name, or a file's md5 is wrong | exit 1 with the reason; an older folder is unchanged | a material that cannot be fetched leaves the old one |
| Boundary & Payloads | a look file with a wrong, missing or unknown field | exit 1 naming the field, nothing rendered | a wrong look is named |
| Boundary & Payloads | a picture that is missing, broken or fully transparent | `squint` exits 1 with the reason, writes nothing | a picture that cannot be squinted at |
| Boundary & Payloads | `uv` is missing | `squint` exits 1 with the install words; the review goes on by eye and says so | the review without uv |
| Concurrency/State | a change made after a review breaks a check | the skill drops that version and shows the one before | a worse version is dropped |
| Boundary & Payloads | a level with a skinned or animated mesh | `look bake` exits 1 naming it, no file | a moving thing is not baked |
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
- level: each verb's command line, exit code passed on, `finished` picks the script by the GLB's images, `walk` without Blender exits 1, Node missing or 17 exits 1 and 18 passes
- character: the `uv` command line; and, with small stand-ins for the two upstream tools and real pictures (Pillow and NumPy, installed in CI): body and view pairs; a green, grey or missing background and an empty or oversized frame exit 1
  and leave an existing FILE unchanged; upstream exit 1 and unreadable output; empty rows fail, wobble only prints `LOOK:`; `footY` in the metadata
- the skills' text: `director` has the world step, the old `ART.md` step, the 2D and VR rules and the headset yes; the Step 8 standard has both routes with their checks and the grey-level rule; `level` stops before models, copies to `approved/`,
  says when the walk check was not done, and writes `ASSETS.md`; `pixel-character` stops after the first direction, has the by-hand route and `blocked`; `CONTRIBUTING.md` has the five checks and three outcomes
- material: a local server stands in for Poly Haven through an argument of the function (never an option): right files, wrong md5, unknown name, no `arm`, not square, a download address on another host, the user agent; `make` keeps the seam closed, packs occlusion, roughness, metal, refuses a bad tile, and a bright disc on dark has green over 128 on its upper edge and under 128 on its lower (OpenGL); each rule of `check`; an older folder survives
- look: every rule of `check` and its edges, the two colours against hand-worked numbers; `shot` and `bake` check first and pass exit codes on; the parts of `look.py` that need no Blender (axes, fog formula, names left out), and with `bpy` when it is installed: a cube on a floor gives a darker corner in its shadow, names, textures and colliders kept, two instances of one mesh get different colours, a metal is not black, a glow stays, a skinned mesh refused
- `scene-look` text: 2D stops, the stop for the yes, the approved copy, what the engine draws, the blob shadow, moving things stay out; the director and the connection standard have both kinds and no such row in a 2D world
- `squint` (`tests/test_art_review.py`): the numbers of hand-made pictures (all grey, half black and half white, a transparent border), three panels of one size, a 16 px sprite enlarged by a whole factor, alpha 127 left out and 128 counted, a broken or fully transparent picture exits 1 and leaves FILE, FILE equal to PICTURE is refused, the `uv` command line and exit code through `game_art.py`
- `art-terms.md`: eight tables, none empty, every column filled, `Who` and `VR` from their lists, no term twice, blur, depth of field, shake and self-moving cameras are `avoid`, every `game_art.py` verb and skill named exists, the sources have dates
- `art-review` text: reads `ART.md` and the table, runs `squint`, at most three changes, none for a fine picture, stops for the pick; the four skills have the review line in the named step, with the image limit and the checks again; the director reviews a batch once, as a report
- upstream: sparse fetch holds only the listed paths; its folder is the root; keys are not passed to node
- every row of the Upstream and Ideas tables has all fields and valid dates; the `run` rows are the script's pins
- the marketplace maps `render` to `game-art`, and no live doc or skill names `/render:`

`tests/install-paths.sh`: render install moves to game-art (unedited, edited, half moved), the alias flag, `--status`.

- motion (`tests/test_motion.py`): a made-up walk, clean and with one fault each; on the spot and travelling; limits follow the size; all interpolations; what exits 2; poses with the real `bpy`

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
- **Scenario:** a level check names the route — Given a house on a route When `level check` runs the real tool Then it exits 1 and names the route and the place
- **Scenario:** a preview can be walked — Given valid map data When `level preview` runs Then `index.html` opens with no network request and W moves the figure
- **Scenario:** a material that cannot be fetched leaves the old one — Given a folder with a set When `material fetch` fails Then it exits 1 with the reason and the folder is unchanged
- **Scenario:** a wrong look is named — Given a look file with an unknown field, a bad colour or a height of 0 When `look check`, `shot` or `bake` runs Then it exits 1, names the field and starts no Blender
- **Scenario:** a moving thing is not baked — Given a GLB with a skinned mesh When `look bake` runs Then it exits 1, names the mesh and writes nothing
- **Scenario:** baked light shows the shadow — Given a cube on a floor and a low sun When `look bake` runs Then the floor's corner colours are darker behind the cube, every material is unlit, and names, colour pictures and colliders are kept
- **Scenario:** a material set is complete — Given a Poly Haven texture or a seamless tile When `material fetch` or `make` runs Then the folder has the three pictures and a source file, and `material check` exits 0
- **Scenario:** a folder that is no set is left alone — Given `--out` names a folder with other files When `material fetch` or `make` runs Then it exits 1 and every file is still there
- **Scenario:** sets go on a level — Given a level with two instances of a wall and a floor with a modifier When `material put` runs Then a new GLB has both sets at their size in metres, the modifier applied, the other materials kept, and the source is unchanged
- **Scenario:** a bad material set is named — Given a set with a picture missing, of another size, too large, with a seam or not a normal map When `material check` runs Then it exits 1 and names the picture
- **Scenario:** looks are compared and chosen — Given a grey level and two looks with the same views When the skill is followed Then the pictures are on one sheet, two test colours are printed per look, and work stops for the user's choice
- **Scenario:** the preview is in English — Given a map When `level preview` runs Then the page has no Chinese text outside the map's own names
- **Scenario:** a finished level keeps its plan — Given an approved map and a changed one When `level finished` runs Then it exits 1 and says the layout changed; unchanged data passes
- **Scenario:** levels need Node.js 18 — Given no Node.js, or 17 When a `level` command that needs it runs Then it exits 1, says what to install and fetches nothing
- **Scenario:** a walking character from pictures — Given one picture per direction When `cut` and `sheet` run the real tool Then the sheet has 4 rows for `top` and 8 for `angle` and a metadata file
- **Scenario:** a bad picture is not cut — Given an all-magenta or all-green picture and each body When `character cut` runs the real tool Then it exits 1, names the frame or the background and writes no file
- **Scenario:** a picture that cannot be read — Given a missing file, or a text file named .png When `character cut` runs Then it exits 1, names it and writes nothing
- **Scenario:** the director asks for the world — Given an idea that does not say 2D or 3D When the director asks its questions Then the world is the first one
- **Scenario:** 2D in VR is refused — Given a 2D world and a VR version When the director plans Then it says that this is not supported and offers the mixed world
- **Scenario:** the headset yes — Given a mixed world with VR and a `checked` first pixel character When the user has not said yes Then the director makes no second one
- **Scenario:** a direction is missing — Given strips without E When `character sheet` runs Then it exits 1, names E and writes no file
- **Scenario:** the walk check names places — Given Blender, and a beam at head height on a route When `level walk` runs Then it exits non-zero and names the beam and places; without Blender it exits 1 and says what to install
- **Scenario:** an old `ART.md` gets a world — Given one without `## World` and a list with models When the director runs Then it proposes `3D`, asks, and adds only that section
- **Scenario:** the pipeline plans a new level — Given the connected standard When a feature needs a new level Then its plan has a grey level task with `level check`, and no task for its detailed models
- **Scenario:** the quota ends half way — Given two of three directions When the quota is used up Then the pictures stay, the user gets the by-hand route, or the row says `blocked` and names the third
- **Scenario:** every source is dated — Given the art standard When its tables are read Then no field is missing and the `run` rows equal the script's pins
- **Scenario:** the game says its world — Given the director skill When a game is 2D Then its list has no model, level or triangle budget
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

- **Scenario:** a picture that cannot be squinted at — Given a fully transparent PNG When `squint` runs Then it exits 1 and writes nothing
- **Scenario:** the review without uv — Given no `uv` When the art-review skill is read Then it goes on by eye and says that the brightness was not measured
- **Scenario:** a worse version is dropped — Given the review lines of the four skills When read Then a changed version passes the checks again or is dropped, and no image is painted beyond the limit
- **Scenario:** the style wins — Given the art-review skill When read Then `ART.md` is read before judging, and what it asks for is never a fault
- **Scenario:** nothing changes before the pick — Given a review the user asked for When the skill is read Then it ends with the named changes and the user's choice, and edits nothing
- **Scenario:** no blur in VR — Given the terms table When read Then depth of field, motion blur, camera shake and self-moving cameras are `avoid`
- **Scenario:** a word outside the table — Given the art-review skill When read Then it may use other terms, and checks documentation for a setting it is not sure of
- **Scenario:** the terms name real tools — Given the terms table When read Then every command and skill in it exists in the plugin

### QA Scenarios

#### A flat picture is reviewed

Make a small scene with `blend` (a ground, three box houses, a bridge, all one pale grey) and render it with a look of strong sky and weak sun. Give the skill that picture, an `ART.md` that asks for a warm evening with a clear way to the bridge, and the words "it looks flat". `squint` exits 0 and writes three panels. The answer has at most three changes, each with what is seen and where, the term, a setting that exists and who does it; no file is changed. Repeat with an `ART.md` that says flat colours without shading are wanted: shading is not reported.

#### A good picture is left alone

Give it a 16 px potion icon made with `pixel` (dark outline, two tones, transparent ground) and an `ART.md` that asks for just that. It names no needed change, and says that the picture is fine.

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

#### A level is planned, walked and finished

Follow the level skill for "a small harbour with a bridge", without the detailed models. `level check` exits 0; `level preview` gives a page that loads with the network off, where W moves the figure. Put a house on an open route: `level check`
exits 1 and names the route. Copy the map to `approved`, run `level finished` with the preview's `blockout.glb`: exit 0. Change one floor in the current map: exit 1, the layout changed.

#### A level gets its look
Take the preview GLB of a small level. Write two looks (noon, dusk) with two views each; `look check` exits 0 and prints two colours each. `look shot` both, `sheet` them: shadows fall away from the sun, dusk is warmer, far things fade into the fog. Change `height` to 0: exit 1 naming `sun.height`, no Blender started.

#### A level baked for VR
`look bake` the same level with the dusk look: exit 0, triangles before and after printed. `glb --scene --profile vr` exits 0. Open the file in a browser viewer (three.js, no lights, no tone mapping): the shadows are there and the names are the same.

#### A material set is fetched and made
`material fetch cobblestone_floor_08 --out M1`, then `material check M1 --profile vr`: exit 0, `material.json` names the author and CC0. `material make` a seamless tile: check exits 0. Replace its normal picture with the colour: exit 1 naming it. `material fetch no_such_thing --out M1`: exit 1, M1 unchanged.

#### A pixel character without painting

Use the pose cards of `studio_64` as if they were painted pictures (`ref2_walk_S_2x4.png`, E, N). `character cut` each, `character sheet --view top`: a 512x256 transparent sheet with rows S, E, N, W and a metadata file with cell size, rows
and `footY` 58. `check --expect-size 512x256 --require-alpha` exits 0. An all-green picture, and a run without E, exit 1 and write nothing.

#### A 2D game has no 3D art

In an empty folder, follow the director for "a 2D side-scroller on PC". `ART.md` starts with `## World` and `2D`; the list has no model, level or VR row, and a walking hero with the route `pixel-character`.

#### A maintainer adds a reference

Follow `CONTRIBUTING.md` for one repository link and one article link. Each ends in a row with every field and a date, or in a reason to leave it out. Remove a date and run `tests/test_game_art.py`: it fails and names the row.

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
