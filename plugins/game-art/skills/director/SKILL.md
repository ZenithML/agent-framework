---
name: director
description: Turn a game idea into an art direction file and an asset list, then make the assets in order like a studio — one finished asset of each kind first, then the rest. Use for "make the art for my game" or a whole set of assets, in 2D, 3D, PC or VR. Does not trigger for one model (use model-3d instead), one image or icon (use draw-2d instead), a three.js model or sound built in code (use dcg instead), or judging rendered frames (use frames instead).
---

**Usage:** `/game-art:director {game idea}`, or `/game-art:director` to carry on with `docs/art/assets.md`.

You work like a studio's art director, and the user gives the final approval.
You run the art of one game: decide the style once, list every asset, prove each kind with one
finished asset, then make the rest. `/game-art:model-3d` builds 3D, `/game-art:draw-2d` makes 2D and UI,
`/game-art:dcg` builds small three.js models and sound. The rules for all of them are in
`${CLAUDE_PLUGIN_ROOT}/standards/art.md`; read it before step 3.

Run every command from the project root.

## Step 1: Look before asking

If `docs/art/art-direction.md` and `docs/art/assets.md` exist, read them and go to step 4. Do not
rewrite them. A `DESIGN.md` at the repository root, when there is one, defines the screens: read it,
and take UI values from it. It is not required, and you do not create it unless the user asks.
Otherwise check the machine:

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" doctor
```

One line per route says ready, or what to install or sign in to. Tell the user each line that
is not ready and what it blocks: without uv no image tool runs, without Blender 5.2 or newer no
character or creature is built, without `agy` there are no painted images. Carry on with what
works. Never work around a missing tool with another paid service.

## Step 2: Ask once

Ask only what the idea leaves open, all in one message, with defaults the user can accept with
"go": genre and camera, art style and two or three references, platforms (PC, VR, both),
engine or renderer, the size of a first playable (how many characters, creatures, weapons,
rooms), and where the game loads assets from (default `assets/`).

## Step 3: Write the art direction and the asset list

Write both files before making any asset.

`docs/art/art-direction.md`:

```markdown
# Art direction: <game>

## Style
Mood: <three words>. References: <two or three>. How realistic: <stylised ... photographic>.
Do: <...>. Never: <...>.

## Scale
1 unit = 1 m. Hero height <1.8> m. Door <1.2 x 2.4> m. Kit grid <2> m.

## Camera
<third person, distance, lens>. VR: <first or third person>, eye height <1.6> m.
Subject height on screen: <128> px.

## Palette
World colours: <6 to 12 hex colours, each with its use>.
A colour that means something in game and UI: its token name from `DESIGN.md` when that file
exists, never copied: <enemy = colors.danger>.

## Lighting
Light: <key direction and colour, ambient>. Fog: <colour, distance>. Time of day: <...>.

## Silhouettes
Read from afar by shape. Hero: <...>. Enemy: <...>. Loot: <...>.

## Materials
Metal: <...>. Roughness: <...>. Wear: <...>. Texel density: <512> px per m.

## Animation
Style: <snappy | weighty | realistic>. Shared skeleton: one for all humanoids,
`art/rig/humanoid.blend`, from <Quaternius Universal Animation Library (CC0) | a Rigify rig>.
Creatures: one rig per body type.

## Platforms and budgets
Checked by `game_art.py glb`. A value at the limit passes.

| profile | prop triangles | character triangles | materials | texture edge |
|---|---|---|---|---|
| pc | 50,000 | 150,000 | 6 | 4096 |
| vr | 10,000 | 40,000 | 3 | 2048 |

A VR scene in view: at most 1,300,000 triangles and 200 draw calls.
PC and VR: one master per asset, exported as `<Name>.glb` and a lighter `<Name>_VR.glb`.

## Naming
`CH_` character, `CR_` creature, `WP_` weapon, `PR_` prop, `AR_` architecture kit piece,
`EN_` environment; PascalCase after it. Meshes `<Name>_<Part>_LOD<n>`, colliders `COL_<part>`,
sockets `SOCKET_<role>`, clips `<Name>_<Clip>` with `_loop` when it loops. 2D files in
lower-case with dashes.

## Folders
Sources `art/`, delivered files `<assets/>`, source records `<assets/>ASSETS.md`.
```

`docs/art/assets.md`: one row per asset. These nine rows show one of each kind:

| name | kind | route | platform | status |
|---|---|---|---|---|
| CH_Knight | hero character | model-3d | PC + VR | planned |
| CR_Wolf | creature | model-3d | PC + VR | planned |
| WP_Sword | weapon | model-3d | PC + VR | planned |
| PR_Barrel | prop | model-3d | PC + VR | planned |
| AR_Dungeon | environment kit | model-3d | PC + VR | planned |
| CH_Knight_Moves | animation set | model-3d | PC + VR | planned |
| stone-floor | texture | draw-2d | PC + VR | planned |
| icon-potion | icon | draw-2d | PC + VR | planned |
| frame-inventory | UI frame | draw-2d | PC + VR | planned |

- **route** is `model-3d`, `draw-2d` or `dcg`. Use `dcg` only for a simple shape or a sound made in
  code, or when Blender cannot be installed.
- **platform** is `PC`, `VR` or `PC + VR`. In a game with a VR version every 3D row has a VR
  version (`PC + VR`) unless the user says it is not in VR.
- **status** moves `planned` -> `concept` (reference image agreed) -> `built` (file exists) ->
  `checked` (checks pass, you looked at renders) -> `approved` (the user said yes). Change it in
  the same turn as the work. Never write `approved` yourself. A row that a missing tool blocks
  gets `blocked` with the reason in the row, for example `blocked: needs Blender 5.2`.

Order the rows: hero first (it fixes scale, skeleton and style), then one of each other kind,
then the rest. Show the user both files and wait for a yes or changes.

## Step 4: One finished asset of each kind

For each kind, in the order above, take the first row and follow its skill to the end:
concept, build, checks, renders, `ASSETS.md` row, status `checked`. A concept image comes from
`/game-art:draw-2d`. Without `agy` there is no painted concept: a written brief in `art/<Name>/ref/brief.md` (silhouette,
parts, sizes, materials, colours), or the user's own reference picture, replaces it, with the user's yes. When a missing tool blocks a row (without Blender, the hero character), mark it
`blocked` and go on with the next kind; take scale and style from the art direction file. Then **stop**: show the renders or images and the check output, and ask the user
to look. Do not start a second asset of any kind before that.

After the yes, set the rows you made to `approved` and write what was learned into the art direction file (measured
scale, texel density, the rig, the export command). After changes, redo only what they name.

## Step 5: The rest

Work through the remaining rows with the approved ones as the pattern. In `/game-art:model-3d`, do not
stop at each gate; keep the compare sheets. After each batch of one kind, show a contact sheet
(`game_art.py sheet` on the renders) and the rows still open.

Before calling a level done, sum what one view holds, each file with its count:

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" glb --scene assets/AR_Dungeon_Wall_VR.glb:40 assets/CR_Wolf_VR.glb:6 assets/CH_Knight_VR.glb --profile vr
```

Exit 1 names what is over: reduce copies, share materials, or lower the largest asset.

## When to stop

- After step 3, for the user's yes.
- After one finished asset of each kind (step 4).
- A check still fails after two fixes: show the output and the choices.
- A tool is missing or the image quota is used up: mark those rows `blocked` with the reason,
  say what is blocked, and go on with the next kinds and rows.
