---
name: scene-look
description: Give a 3D level its materials, light and shadow — material sets on its surfaces, two or three lighting looks rendered from the same cameras to choose from, numbers that any engine can match, and light baked into the model for VR. Use for "light my level", "make it dusk", "textures for the floor and walls" or shadows in VR. Does not trigger for a level's layout (use level instead), one model (use model-3d instead), one flat texture or a 2D backdrop (use draw-2d instead), or theme values of a running app (use tune instead).
---

**Usage:** `/game-art:scene-look {level name}`

Order: world; material sets; put on; looks; check; pictures; yes; finished level in its look; bake for VR; engine; record. Run every command from the project root.

## Step 1: Look first, then read the world

Keep the sets in `art/materials/` and the looks in `art/looks/`. What to do depends on the level:

- **Grey level:** steps 2 to 5, with the pictures made from `Harbour_surfaced.glb`, the grey level with its sets on, never from the bare `blockout.glb`. When it has looks but no approved one, go to the check in step 4. After the yes, stop: the bake waits for the finished level.
- **Finished level:** do steps 2 and 3 again on the `.blend`, also when its look is already approved, because the sets on the grey level are not on the new models. Only then, with an approved look, continue at step 6; without one, at step 4.

Read `ART.md`. In a `2D` world stop: no look, no material set and no bake, because its light is painted into the pictures (`/game-art:draw-2d`). Every look fits `## Lighting`, whose line `Look: art/looks/approved/<Name>.json` names the default look for a level without one of its own. A look may be tried on the grey level once `LV_<Name>_Grey` is `approved`; before that, go back to `/game-art:level`. Run `game_art.py doctor` as in step 2: `material` needs `uv`; putting sets on, pictures of a look and the bake also need Blender, or `uv` for the `bpy` package; checking a look needs only Python.

## Step 2: Material sets

List the level's surfaces (floor, wall, roof, wood) from `## Materials`, with at most one set per surface. Fetch first: the name is the last part of the texture's address on polyhaven.com. When none fits, paint a seamless tile with `/game-art:draw-2d` and `make` a set from it, with the tile's real size in metres.

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" doctor
python3 "$S" material fetch cobblestone_floor_08 --out art/materials/cobble --size 1k
python3 "$S" material make art/concept/plaster.png --out art/materials/plaster --metres 2 --roughness 0.9 --licence "Antigravity terms"
python3 "$S" material check art/materials/cobble --profile vr
```

Check every set; leave `--profile vr` out for a game without VR. A set holds `basecolor`, `normal` (OpenGL style), `orm` (occlusion, roughness, metal) and `material.json`. Exit 1 names what is wrong. A set from `make` has its surface detail estimated from the colour: say so.

## Step 3: Put them on

Write `art/materials/sets_Harbour.json`: each set folder with the names of the objects it goes on (`*` allowed). `put` replaces every material and UV of those objects, so name only objects that are one surface each, and all sets in one file.

```json
{"art/materials/cobble": ["Quay*", "Bridge"], "art/materials/plaster": ["House"]}
```

The source is never changed. Run the line for the level you have: the first for a grey level, the second for a finished one.

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" material put art/levels/Harbour/preview-1/blockout.glb art/materials/sets_Harbour.json --out art/levels/Harbour/Harbour_surfaced.glb
python3 "$S" material put art/levels/Harbour/Harbour.blend art/materials/sets_Harbour.json --out assets/LV_Harbour.glb
```

`put` checks every set first. It exits 1 and writes nothing when a name has no mesh (it lists the names that are there) or a mesh is named for two sets; the grey and the finished level have other names, so change the file for the second. Modifiers are applied, and objects hidden from renders are left out and named. One tile is as large as the set's `metres`: look at the size of the stones and the direction of the boards in the pictures of step 4. After the second line, run the checks of `/game-art:level` step 8 again.

## Step 4: Two or three looks, checked and rendered

Write two or three files `art/looks/LK_<Level>_<Mood>.json` that differ in time of day or mood. Copy the same `views` into each, from the game's real camera. The axes are those of `world.json`: points `[x,z,y]` in metres. `azimuth` is where the sun stands (0 north, 90 east), `height` its degrees above the ground, `strength` of a lamp is in watts, and `fov` is the vertical angle in degrees. Keep every lamp outside the meshes, next to the lantern and not in it: a closed mesh keeps the light in, and `shot` and `bake` print a warning that names both. `fog` and `lamps` may be left out, and other fields fail.

```json
{"version":1,"name":"Harbour dusk","sun":{"azimuth":250,"height":18,"color":"#FFB873","strength":3.2,"softness":3},"sky":{"color":"#8FA6D9","strength":0.6},"fog":{"color":"#C9B7B0","start":15,"density":0.01},"lamps":[{"name":"Lantern","at":[2,-3,2.4],"color":"#FFC27A","strength":60,"radius":0.1}],"views":[{"name":"gate","eye":[-9,6,5],"look_at":[4,0,1],"fov":40}]}
```

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" look check art/looks/LK_Harbour_Dusk.json
python3 "$S" look shot art/looks/LK_Harbour_Dusk.json art/levels/Harbour/Harbour_surfaced.glb art/looks/shots
python3 "$S" sheet art/looks/shots/LK_Harbour_*.png --out art/review/looks-harbour.png --columns 2 --cell-size 760
```

Run `check` and `shot` for every look, on `assets/LV_Harbour.glb` when the level is finished. `check` names a wrong field, and prints two colours per look: a test floor in sun and in shadow. Read the sheet: the way is readable, shadows are not black, and bright places keep their colour.

**Review.** Run `/game-art:art-review` once on one shot of a look, not for concept images or compare sheets. A grey level is not reviewed for surfaces or light. A change is a new look file or set, with new pictures; make only the changes that lie in this skill's own unapproved work and only name the others; run the checks again; drop a worse version. After a change, make the sheet again, only from the looks that are shown; when a version was dropped, name the files, not the wildcard.

## Step 5: Stop for the yes

Show the sheet and the two colours of each look, set the row `checked`, ask which look to take or what to change, then stop here and end the work. After the user's yes, `mkdir -p art/looks/approved`, copy the chosen file there with `cp`, and set its row `approved`, with the chosen mood in its name. Never edit `approved/` by hand: a change is a new look file, new pictures and a new yes. One exception: when a finished model blocks an approved view, a copy of the look with changed `views` only needs no new yes on the light; show the new pictures all the same. Ask whether it is also the default, and if so write the `Look:` line.

## Step 6: The finished level in its look, then the bake for VR

Only with the approved copy and the finished level. Render it and show the pictures beside the approved ones: the same mood, every surface with its set. A game without VR ends with this picture: go on with step 7.

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" look shot art/looks/approved/LK_Harbour_Dusk.json assets/LV_Harbour.glb art/looks/shots/finished
```

For a game with a VR version, bake. It takes seconds for a small level and up to a few minutes for a large or closed one, and prints the expected wait when that is long: give the command a long timeout (10 minutes).

When it says that light is cut, look at the picture of the baked file: a little, near a lamp or on a sunlit wall, is fine. When a large part has lost its shading, lower the strength it names in a new look, with new pictures and a new yes. Bake from the level, not from a file that is baked already: that one keeps its old light.

Things that move (characters, doors) stay out of the bake: keep them out of `LV_Harbour.glb`, each in its own file. A skinned or animated mesh exits 1 with its name; a door without animation is not noticed, so look for it yourself. The engine puts no light on the baked file. Moving things are lit with the look's numbers and get a blob shadow: a soft dark oval on the ground under them. Glowing materials light what is near them; a material that was already unlit keeps its look and takes no light. Shadow edges are as sharp as `--detail` (0.25 to 4 metres): slanting ones are jagged, and a shadow can start that much late at the foot of a thing. A smaller number makes more triangles, so raise it when the scene check fails.

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" look bake art/looks/approved/LK_Harbour_Dusk.json assets/LV_Harbour.glb --out assets/LV_Harbour_VR.glb --detail 0.5
python3 "$S" glb --scene assets/LV_Harbour_VR.glb --profile vr
```

## Step 7: Match it in any engine

- **Light:** units differ per engine, so match by the two colours, not by copying the strengths. Put a test square on open ground: base colour `#E7E7E7`, roughness 1, no specular, without lamps, nearer than `fog.start`, tone mapping off. Set the sky light until the square in shadow has the shadow colour, then the sun until it has the sun colour. Lamps are matched by eye with the picture.
- **Fog:** mix each surface towards the fog colour, in linear light, by `1 - exp(-density x max(0, distance from the camera - start))`; not the sky.
- **The engine draws itself:** live shadows, fog, glow (bloom) and reflections. They are not in a GLB. The baked file needs vertex colours and unlit materials (`KHR_materials_unlit`), and fog comes on top.
- **Pixel characters** (mixed world) are not lit by the bake: tint the sprite with the sun colour in the sun and with the shadow colour in the shade.

## Step 8: Record and stop

Rows in the asset list `docs/art/assets.md`, here and where a step sets a row: kind `material set` and kind `look` (`LK_Harbour_Dusk`), both route `scene-look`. In `ASSETS.md` next to the assets add a row per set and baked file, with author and licence from `material.json`: `| cobble/ | <url> | Poly Haven, game_art.py material | cobblestone_floor_08, by <author> | CC0 |`. A game with a fetched set shows "Textures from Poly Haven" in its credits.

Stop for the user's choice (step 5), and when a check still fails after two fixes: show the output and the choices. When a tool or the network is missing, mark the row `blocked` with the reason and go on.
