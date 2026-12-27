---
name: model
description: Build a rigged, textured, game-ready GLB in Blender — character, creature, weapon, prop or environment kit, with LODs, a VR version and a triangle budget check. Use for "model this", a 3D asset from concept art, rigging or animating a game character. Does not trigger for 2D images or UI (use art instead), a whole asset list (use workshop instead), or a small three.js model or sound made without Blender (use dcg instead).
---

**Usage:** `/studio:model {asset name or row of docs/art/assets.md}`

The spine is the pinned `blender-image-to-3d` skill: phases 0 to 10, each passed on rendered
evidence. Open one pinned `blender-skills` skill where it adds a tool. Rules and licences:
`${CLAUDE_PLUGIN_ROOT}/standards/art.md`. Run every command from the project root.

## Step 1: Inputs

1. Read `docs/art/bible.md` (scale, camera, budgets, skeleton, naming) and the asset's row in
   `docs/art/assets.md`. Without a bible, ask for platform (PC, VR), real size and budget.
2. Have a concept image in `art/<Name>/ref/`. If there is none, make one with `/studio:art`
   (front and side view, plain background) and get the user's yes. Status `concept`.

## Step 2: Tools

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/workshop/scripts/studio.py"
python3 "$S" doctor
python3 "$S" upstream blender-game-skills
python3 "$S" upstream blender-skills
```

Each `upstream` prints a folder. Below, `$BGS` is the first and `$BS` the second; set both at the
top of each command that uses them, with the Blender path `doctor` printed:

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/workshop/scripts/studio.py"
BGS="$(python3 "$S" upstream blender-game-skills)"; BS="$(python3 "$S" upstream blender-skills)"
export BLENDER_BIN="/path/doctor/printed"; export BLENDER_EXE="$BLENDER_BIN"
I3D="$BGS"/blender-image-to-3d; RUN="$BS"/blender-core/scripts/run_in_blender.py
```

**Without Blender 5.2 or newer:** do not build a character or creature; tell the user to install
Blender from blender.org. Simple props and weapons can still be made with a `bpy` script (below);
there are then no upstream gates, so say that in your report.

## Step 3: Follow the spine

Read `$I3D/SKILL.md` and, for the asset's category, its section in `$I3D/references/categories.md`.
Work in `art/<Name>/`. The bible's budgets win over the upstream table. Pillow is needed only by
the compare sheet: `uv run --with pillow "$I3D"/scripts/compose_review.py --help`.

| Phase | Script in `$I3D/scripts` | Also open |
|---|---|---|
| 0 brief, 1 master file | `init_master.py` | `TARGET` comes from the bible |
| 2 blockout, 3 forms | `review_render.py`, `compose_review.py`, `world_gate.py` | |
| 4 topology and LODs | `validate.py` | `blender-game-optimization` |
| 5 UVs, baking, materials | `bake_maps.py` | `blender-texture-baking` |
| 6 rig | `validate.py` | `blender-character-rigging` |
| 7 secondary motion | | |
| 8 animation | | `blender-animation` |
| 9 export, round trip | `export_delivery.py`, `roundtrip.py` | `blender-export-pipelines` |
| 10 acceptance | `review_render.py` | |

Props, weapons and kit pieces with nothing that moves skip phases 6 to 8. The skill names are
folders in `$BS`; read its `SKILL.md` before using its tools. Tools run as:

```bash
python3 "$RUN" --blend art/<Name>/file.blend --tool <tool> -- <options>
```

`-- --help` after a tool name lists its options.

At each gate, show the compare sheet for the first asset of its kind; for later ones tell the
user nothing until the end unless a gate fails.

### LODs (phase 4)

```bash
python3 "$RUN" --blend art/PR_Barrel/PR_Barrel_master.blend --tool make_lods -- \
  --objects PR_Barrel_Body_LOD0 --mode collapse --ratios 0.5 0.25 --rename \
  --save art/PR_Barrel/PR_Barrel_master.blend
```

`--rename` gives `_LOD0`, `_LOD1`, `_LOD2`. These copies are static: for a rigged mesh, make the
LODs as phase 4 of the spine says and check them in poses.

### Humanoid skeleton (phase 6)

All humanoids share `art/rig/humanoid.blend`. Make it once.

- The user has downloaded the Quaternius Universal Animation Library (CC0, 120+ clips; ask for
  the path of its GLB or FBX): save `art/build/save_rig.py`, then run it.

```python
import sys
import bpy

source, out = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
if source.lower().endswith(".fbx"):
    bpy.ops.import_scene.fbx(filepath=source)
else:
    bpy.ops.import_scene.gltf(filepath=source)
for obj in list(bpy.data.objects):
    if obj.type != "ARMATURE":
        bpy.data.objects.remove(obj)
rigs = [obj for obj in bpy.data.objects if obj.type == "ARMATURE"]
if len(rigs) != 1:
    raise SystemExit(f"expected one armature, found {len(rigs)}")
rigs[0].name = "Humanoid"
for action in bpy.data.actions:
    action.use_fake_user = True
bpy.ops.wm.save_as_mainfile(filepath=out)
print("bones:", len(rigs[0].data.bones), "clips:", sorted(action.name for action in bpy.data.actions))
```

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/workshop/scripts/studio.py"
mkdir -p art/rig
python3 "$S" blend art/build/save_rig.py -- /path/to/library.glb "$PWD/art/rig/humanoid.blend"
```

- Not downloaded: use a Rigify rig instead, as `blender-character-rigging` describes
  (`rigify_build --add basic_human --fit <mesh>`, check the joints, `--generate`, then
  `--game-skeleton`), and save the game skeleton as `art/rig/humanoid.blend`. It has no clips.

Write which one in the bible. For a character, `build/06_rig.py` takes a copy of the shared rig,
keeps every bone name and moves the joints (in edit mode) to the character's proportions:

```python
with bpy.data.libraries.load(library) as (stored, loaded):
    loaded.objects = ["Humanoid"]
rig = loaded.objects[0]
rig.name = "Rig"
rig.animation_data_clear()
for action in list(bpy.data.actions):
    bpy.data.actions.remove(action)
bpy.data.collections["RIG_DEF"].objects.link(rig)
```

Then bind and check:

```bash
python3 "$RUN" --blend art/CH_Knight/CH_Knight_baked.blend --tool bind_mesh -- --armature Rig --meshes CH_Knight_Body_LOD0 --limit 4 --save art/CH_Knight/CH_Knight_baked.blend
python3 "$RUN" --blend art/CH_Knight/CH_Knight_baked.blend --tool rig_check -- --armature Rig --meshes CH_Knight_Body_LOD0 --profile game
python3 "$RUN" --blend art/CH_Knight/CH_Knight_baked.blend --tool stress_poses -- --armature Rig --save art/CH_Knight/stress.blend
```

Creatures: `rigify_build --add` has `basic_quadruped`, `horse`, `wolf`, `cat`, `bird`, `shark`.

### Animation set (phase 8, library rig)

`retarget` needs the library rig in the character's file and takes the source's active clip.
Save this as `art/build/clips.py`:

```python
"""clips.py -- LIBRARY_BLEND CHARACTER_BLEND CLIP      load the shared rig, make CLIP its active action
clips.py -- LIBRARY_BLEND CHARACTER_BLEND --finish  remove the shared rig and the library's clips"""
import sys
import bpy

library, character, clip = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=character)
with bpy.data.libraries.load(library) as (stored, _):
    library_clips = list(stored.actions)
if clip == "--finish":
    for name in ["Humanoid", *library_clips]:
        for block in (bpy.data.objects, bpy.data.actions):
            if name in block:
                block.remove(block[name])
else:
    if "Humanoid" not in bpy.data.objects:
        with bpy.data.libraries.load(library) as (stored, loaded):
            loaded.objects = ["Humanoid"]
            loaded.actions = stored.actions
        bpy.context.scene.collection.objects.link(loaded.objects[0])
    source = bpy.data.objects["Humanoid"]
    action = bpy.data.actions[clip]
    source.animation_data_create().action = action
    if action.slots:
        source.animation_data.action_slot = action.slots[0]
for action in bpy.data.actions:
    action.use_fake_user = True
bpy.ops.wm.save_mainfile()
print("clips:", sorted(action.name for action in bpy.data.actions))
```

For each clip the game needs (the printed list has the names), load, retarget, then check loops.
Name every result `<Name>_<Clip>`, never the library's own name:

```bash
C="$PWD/art/CH_Knight/CH_Knight_baked.blend"; LIB="$PWD/art/rig/humanoid.blend"
python3 "$S" blend art/build/clips.py -- "$LIB" "$C" Walk
python3 "$RUN" --blend "$C" --tool retarget -- --source Humanoid --target Rig --show-map
python3 "$RUN" --blend "$C" --tool retarget -- --source Humanoid --target Rig --name CH_Knight_Walk_loop --save "$C"
python3 "$RUN" --blend "$C" --tool loop_check -- --object Rig --action CH_Knight_Walk_loop
python3 "$S" blend art/build/clips.py -- "$LIB" "$C" --finish
```

`--show-map` must report no `unmapped_key_parts`; else pass `--map bones.json`
(`{"target bone": "source bone"}`). Run `--finish` once, after the last clip and before export.

### Environment kit

Read `blender-environment-kits` in `$BS`. Build two neighbouring pieces first, then check the grid
before making more:

```bash
python3 "$RUN" --blend art/AR_Dungeon/kit.blend --tool kit_check --require-pass -- \
  --objects AR_Dungeon_Wall AR_Dungeon_Floor --prefix AR_ --grid 0.5 --pivot corner --texture 2048
```

## Step 4: Without upstream gates (`bpy` only)

A prop or weapon made in one script, saved as `art/build/<Name>.py`:

```python
import sys
import bpy

out = sys.argv[sys.argv.index("--") + 1]
bpy.ops.wm.read_factory_settings(use_empty=True)

steel = bpy.data.materials.new("steel")
steel.use_nodes = True
shader = steel.node_tree.nodes["Principled BSDF"]
shader.inputs["Base Color"].default_value = (0.45, 0.47, 0.5, 1.0)
shader.inputs["Metallic"].default_value = 1.0
shader.inputs["Roughness"].default_value = 0.4


def box(size, z):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, z))
    obj = bpy.context.object
    obj.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(steel)
    return obj


parts = [box((0.04, 0.03, 0.2), 0.1), box((0.22, 0.05, 0.04), 0.22), box((0.07, 0.015, 0.8), 0.64)]
for obj in parts:
    obj.select_set(True)
bpy.context.view_layer.objects.active = parts[0]
bpy.ops.object.join()
bpy.context.object.name = "WP_Sword_LOD0"
bpy.context.scene.cursor.location = (0, 0, 0.1)  # the grip is the origin
bpy.ops.object.origin_set(type="ORIGIN_CURSOR")
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB")
```

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/workshop/scripts/studio.py"
python3 "$S" blend art/build/WP_Sword.py -- "$PWD/assets/WP_Sword.glb"
```

The command says what ran the script. Renders need Blender; without it, look at the GLB in the
game's own screen.

## Step 5: Export, VR version, look, check

Export with phase 9 of the spine, check the round trip, and copy the combined GLB:

```bash
"$BLENDER_BIN" --background --python "$I3D"/scripts/export_delivery.py -- --blend art/CH_Knight/CH_Knight_baked.blend \
  --out art/CH_Knight/exports --name CH_Knight --format GLB --split-lods
"$BLENDER_BIN" --background --python "$I3D"/scripts/roundtrip.py -- --file art/CH_Knight/exports/CH_Knight.glb \
  --out art/CH_Knight/review/09_roundtrip
cp art/CH_Knight/exports/CH_Knight.glb assets/CH_Knight.glb
```

**VR version.** When the PC file passes `--profile vr`, copy it to `<Name>_VR.glb`. Otherwise
save this as `art/build/vr_version.py`. The ratio is the VR limit divided by the triangle count,
rounded down; `1` keeps the mesh and only shrinks textures over 2048.

```python
import re
import sys
import bpy

source, out, ratio = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=source)
lower_lod = re.compile(r"_LOD[1-9]\d*(\.\d+)?$")
for obj in list(bpy.data.objects):
    if obj.type == "MESH" and lower_lod.search(obj.name):
        bpy.data.objects.remove(obj)
low = bpy.data.collections.get("LOW")
for obj in list(low.all_objects if low else bpy.context.scene.objects):
    if obj.type != "MESH" or obj.name.startswith(("COL_", "UCX_")) or float(ratio) >= 1:
        continue
    if obj.data.shape_keys:
        raise SystemExit(f"{obj.name} has shape keys: reduce a copy by hand")
    obj.data = obj.data.copy()
    obj.hide_set(False)
    bpy.context.view_layer.objects.active = obj
    modifier = obj.modifiers.new("vr", "DECIMATE")
    modifier.ratio = float(ratio)
    bpy.ops.object.modifier_move_to_index(modifier=modifier.name, index=0)
    bpy.ops.object.modifier_apply(modifier=modifier.name)
for image in bpy.data.images:
    width, height = image.size
    if max(width, height) > 2048:
        shrink = 2048 / max(width, height)
        image.scale(round(width * shrink), round(height * shrink))
        image.pack()
bpy.ops.wm.save_as_mainfile(filepath=out)
```

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/workshop/scripts/studio.py"
python3 "$S" blend art/build/vr_version.py -- "$PWD/art/CH_Knight/CH_Knight_baked.blend" "$PWD/art/CH_Knight/CH_Knight_vr.blend" 0.6
```

Export that file the same way with `--blend ..._vr.blend --out art/<Name>/exports-vr --name <Name>_VR`
and copy it to the asset folder. More than 3 materials: atlas them first.

**Look.** Render the exported result from front, side and three-quarter and read the images:

```bash
python3 "$RUN" --blend art/CH_Knight/CH_Knight_baked.blend --tool review_shots -- \
  --objects CH_Knight_Body_LOD0 --mode material --views front right three_quarter --out "$PWD/art/CH_Knight/review/final.png"
```

**Check** both files; `--kind character` for characters and creatures, `prop` for the rest:

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/workshop/scripts/studio.py"
python3 "$S" glb assets/CH_Knight.glb --profile pc --kind character
python3 "$S" glb assets/CH_Knight_VR.glb --profile vr --kind character
```

Exit 1 names each limit passed; fix the asset, not the limit. Exit 2 means the file cannot be
read. For an animated asset the report must list the clips.

## Step 6: Record

Add a row per delivered file to `ASSETS.md` in the asset folder, then set the row in
`docs/art/assets.md` to `checked`:

```markdown
| file | source | tool and commit | prompt or grid | licence |
|---|---|---|---|---|
| WP_Sword.glb | art/WP_Sword/ | blender-image-to-3d f5a1a73 | art/WP_Sword/ref/front.png | made here |
| CH_Knight.glb | art/CH_Knight/, clips from Universal Animation Library | blender-skills d26a132 | art/CH_Knight/ref/front.png | made here; clips CC0 |
```

Report what matches the concept, what was inferred, the check output, and what you did not verify.
