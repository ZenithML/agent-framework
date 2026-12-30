---
name: level
description: Plan a walkable 3D level or place as map data, check its routes, preview it in a browser without a network, then make its finished version with models and a walk check. Use for "a harbour", "a town square", "a dungeon room" or any place in a 3D world. Does not trigger for one model (use model-3d instead), a pixel character (use pixel-character instead), a 2D backdrop or UI (use draw-2d instead), or the whole asset list (use director instead).
---

**Usage:** `/game-art:level {place name}`

Order: world; layouts; map data; check; preview; yes; models; finished and walk checks; record. The checks are upstream's `hd2d-world-builder` at a pinned commit, run by `game_art.py level`. Run every command from the project root.

## Step 1: Read the world

Read `ART.md`: its `## World` line must be `3D` or `pixel characters in a 3D world` (in `2D`, say no level is made, and use `/game-art:draw-2d`). Take scale and camera from it. A VR version uses the same route and scale; the preview is not in VR, and the `views` camera is not a headset.

## Step 2: Tools

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" doctor
```

The `Levels:` line says whether Node.js 18 or newer is on PATH; without it every level command but `walk` exits 1. The first level command fetches the pinned tool, so git must be installed.

## Step 3: Two or three layouts

Write two or three layouts as short text, each with a top-view SVG in `art/levels/<Name>/sketch-<n>.svg`: a different route from entrance to far end, its places and heights, and which route must work or be blocked.

## Step 4: Write the map data

Save `world.json` and `routes.json` in `art/levels/<Name>/`. Units are metres: `x` right, `z` south, `y` up; points are `[x,z,y]`. This pair is a small harbour with a ramp up to a bridge deck:

```json
{"version":1,"name":"Harbour","player":{"height":1.8,"radius":0.32,"step":0.35},"floors":[{"name":"Quay","x":-10,"z":-4,"X":6,"Z":4,"y":0},{"name":"Ramp","x":6,"z":-1.5,"X":10,"Z":1.5,"y":0,"end":2,"axis":"x"},{"name":"Bridge","x":10,"z":-1.5,"X":16,"Z":1.5,"y":2}],"solids":[{"kind":"house","x":-3,"z":-3,"X":1,"Z":-1,"y":0,"top":3}],"spots":[["Start",-8,0,0],["Far",14,0,2]]}
```

```json
[[[-8,0,0],[0,0,0],[6,0,0],[10,0,2],[14,0,2]],[[-6,-2,0],[3,-2,0,false]]]
```

The first route must work. The second ends with `false`, so its last segment must be blocked, and the house blocks it.

- `floors`: rectangles with `x` below `X` and `z` below `Z`, at height `y`; a slope has `axis` and `end`, the height at the larger coordinate.
- `solids`: `kind` `house`, `tower`, `tree`, `box` or `water`; `top` is the absolute top. `spots`: `[name, x, z, y]`, the first is the spawn.

## Step 5: Check

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" level check art/levels/Harbour/world.json
```

The `routes.json` beside `world.json` is read. Exit 1 names the route and the place: a wall on a route that must work, or an open route that must be blocked. Change the layout or the route, never the check.

## Step 6: Preview and views

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" level preview art/levels/Harbour/world.json art/levels/Harbour/preview-1
python3 "$S" level views art/levels/Harbour/world.json --route all
```

Each preview goes in a new folder (`preview-2`...), since the tool needs an empty one. It holds `index.html` (opens offline), `plan.svg`, `blockout.glb` and a Godot project. Open `index.html` in a browser. Explain the keys in the user's language: WASD walks, Shift runs, Space shows the overview, drag turns, the wheel zooms, R resets. `views` lists places the game camera hides (exit 2); match the game's camera first (the guide `view-checks.md` in the upstream folder `docs/en`).

## Step 7: Stop for the yes

Show the layout, `plan.svg`, the check output and the preview. Ask the user to walk it and say yes or name changes. Stop for the yes, and model nothing before it; a change means a new preview and a new yes. After the yes:

```bash
mkdir -p art/levels/Harbour/approved
cp art/levels/Harbour/world.json art/levels/Harbour/routes.json art/levels/Harbour/approved/
```

Never edit `approved/` by hand.

## Step 8: Models and the finished level

Make the models with `/game-art:model-3d`, placed in Blender at `(x, -z, y)` (metres; Blender's Z is up). Save `art/levels/Harbour/Harbour.blend`, export one GLB to `assets/LV_Harbour.glb`, then check:

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" level finished art/levels/Harbour/approved/world.json art/levels/Harbour/world.json assets/LV_Harbour.glb
python3 "$S" glb --scene assets/LV_Harbour.glb --profile vr
```

`finished` exits 1 when the map differs from `approved/`, or the GLB is unreadable or has no mesh: a wanted change
goes back to the preview and a new yes. The scene line is for a game with a VR version only: it shows the level's
share of the VR range. The PC profile has no scene limit, so on PC the frame rate is judged in the game. Each part
placed in the level is checked in model-3d, one by one with its own `glb` line; the per-asset limits are not for the
whole level.

The walk check needs installed Blender (never `bpy`). It follows every open route against the visible models and names each place where the ground is missing or something hangs in the body above ankle height:

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" level walk art/levels/Harbour/Harbour.blend art/levels/Harbour/approved/world.json art/levels/Harbour/approved/routes.json
```

Without Blender it exits 1: say in the report that the walk check was not done. Render both versions from the same views and judge by eye whether the models sit on the grey floor:

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
VIEWS="${CLAUDE_PLUGIN_ROOT}/skills/model-3d/scripts/render_views.py"
python3 "$S" blend "$VIEWS" -- art/levels/Harbour/preview-1/blockout.glb art/levels/Harbour/review-grey
python3 "$S" blend "$VIEWS" -- assets/LV_Harbour.glb art/levels/Harbour/review
```

## Step 9: Record

The level has two rows in the asset list: `LV_Harbour_Grey` (kind `grey level`, route `level`) and `LV_Harbour` (kind `level`, route `level`). Add a row per file to `ASSETS.md`:

```markdown
| file | source | tool and commit | prompt or grid | licence |
|---|---|---|---|---|
| LV_Harbour_Grey (preview-1/blockout.glb) | art/levels/Harbour/world.json | hd2d-world-builder 8d50047 | approved/world.json | made here |
| LV_Harbour.glb | art/levels/Harbour/Harbour.blend | hd2d-world-builder 8d50047, model-3d | approved/world.json | made here |
```

Set each row to `checked` after its check and a look; only the user writes `approved`.

## When to stop

- After the layouts (the user chooses) and after the preview (the user's yes, step 7).
- A check still fails after two fixes: show the output and the choices.
- Node.js or Blender is missing: say what to install, mark the row `blocked`, and go on.
