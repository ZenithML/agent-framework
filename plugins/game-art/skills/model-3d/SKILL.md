---
name: model-3d
description: Build a rigged, textured, game-ready GLB in Blender — character, creature, weapon, prop or environment kit, with LODs, a VR version and a triangle budget check. Use for "model this", a 3D asset from concept art, rigging or animating a game character. Does not trigger for 2D images or UI (use draw-2d instead), a whole asset list (use director instead), or a small three.js model or sound made without Blender (use dcg instead).
---

**Usage:** `/game-art:model-3d {asset name or row of docs/art/assets.md}`

The spine is the pinned `blender-image-to-3d` skill: phases 0 to 10, each passed on rendered
evidence. Open one pinned `blender-skills` skill where it adds a tool. Rules and licences:
`${CLAUDE_PLUGIN_ROOT}/standards/art.md`. Run every command from the project root.

A level (the walkable place) is made with `/game-art:level`, which sends its models here. Its materials, light and baked shadow come from `/game-art:scene-look`.

## Step 1: Inputs

1. Read `ART.md` (scale, camera, budgets, skeleton, naming) and the asset's row in
   `docs/art/assets.md`. Without that file, ask for platform (PC, VR), real size and budget.
2. Have a concept image in `art/<Name>/ref/`. If there is none, make one with `/game-art:draw-2d`
   (front and side view, plain background) and get the user's yes. Status `concept`. Without `agy`
   there is no painted concept: a written brief of a few lines in `art/<Name>/ref/brief.md` (silhouette,
   parts, sizes, materials, colours), or the user's own reference picture, replaces it, with the user's yes.

## Step 2: Tools

Shell variables do not survive between tool calls. Write them once to `art/build/env.sh`; every
later block starts by sourcing it. First run `doctor`:

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" doctor
```

Then write the file, with the Blender path `doctor` printed in both `export` lines (without
Blender, leave them empty):

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
VIEWS="${CLAUDE_PLUGIN_ROOT}/skills/model-3d/scripts/render_views.py"
mkdir -p art/build
BGS="$(python3 "$S" upstream blender-game-skills)" || BGS=""
BS="$(python3 "$S" upstream blender-skills)" || BS=""
I3D="${BGS:+"$BGS"/blender-image-to-3d}"
RUN="${BS:+"$BS"/blender-core/scripts/run_in_blender.py}"
cat > art/build/env.sh <<EOF
S="$S"
VIEWS="$VIEWS"
I3D="$I3D"
BS="$BS"
RUN="$RUN"
export BLENDER_BIN="/path/doctor/printed"
export BLENDER_EXE="/path/doctor/printed"
EOF
```

`$VIEWS` renders a GLB for a look. `$I3D` is the spine skill and `$BS` the folder of `blender-skills`. The paths belong to this
machine: write the file again on another one. A set that cannot be fetched (offline) leaves its variables empty; the file is
still written, and the no-Blender path below works without them.

**Without Blender 5.2 or newer:** do not build a character or creature; tell the user to install
Blender from blender.org. Simple props and weapons can still be made with a `bpy` script (below);
there are then no upstream gates, so say that in your report.

## Step 3: Follow the spine

Read `$I3D/SKILL.md` and, for the asset's category, its section in `$I3D/references/categories.md`.
Work in `art/<Name>/`. The art direction's budgets win over the upstream table. Pillow is needed only by
the compare sheet. The spine's `scripts/...` commands run like this:

```bash
. art/build/env.sh
"$BLENDER_BIN" --background --python "$I3D"/scripts/init_master.py -- --help
uv run --no-project --with pillow "$I3D"/scripts/compose_review.py --help
```

| Phase | Script in `$I3D/scripts` | Also open |
|---|---|---|
| 0 brief, 1 master file | `init_master.py` | `TARGET` comes from the art direction |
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
. art/build/env.sh
python3 "$RUN" --blend art/<Name>/file.blend --tool <tool> -- <options>
```

`-- --help` after a tool name lists its options.

At each gate, show the compare sheet for the first asset of its kind; for later ones tell the
user nothing until the end unless a gate fails.

### LODs (static meshes, after phase 5)

Make them on the baked file, so the copies carry the UVs and material:

```bash
. art/build/env.sh
python3 "$RUN" --blend art/PR_Barrel/PR_Barrel_baked.blend --tool make_lods -- \
  --objects PR_Barrel_Body_LOD0 --mode collapse --ratios 0.5 0.25 --rename \
  --save art/PR_Barrel/PR_Barrel_baked.blend
```

It makes `_LOD1` and `_LOD2` and hides them, also from rendering; the export leaves such objects
out until step 5 shows them. These copies are static: for a rigged mesh, make the LODs as phase 4
of the spine says and check them in poses.

### Humanoid skeleton (phase 6)

All humanoids share `art/rig/humanoid.blend`. Make it once.

Save this as `art/build/save_rig.py`; both sources below use it:

```python
import sys
import bpy

source, out = sys.argv[sys.argv.index("--") + 1:]
rigify = source.lower().endswith(".blend")  # holds the GAME_<rig> skeleton of rigify_build
if rigify:
    bpy.ops.wm.open_mainfile(filepath=source)
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if source.lower().endswith(".fbx"):
        bpy.ops.import_scene.fbx(filepath=source)
    else:
        bpy.ops.import_scene.gltf(filepath=source)
rigs = [obj for obj in bpy.data.objects
        if obj.type == "ARMATURE" and (not rigify or obj.name.startswith("GAME_"))]
if len(rigs) != 1:
    raise SystemExit(f"expected one armature, found {len(rigs)}")
rig = rigs[0]
world = rig.matrix_world.copy()
rig.parent = None
rig.matrix_world = world
for bone in rig.pose.bones:  # they follow the Rigify control rig, which is not kept
    for constraint in list(bone.constraints):
        bone.constraints.remove(constraint)
for obj in list(bpy.data.objects):
    if obj != rig:
        bpy.data.objects.remove(obj)
rig.name = "Humanoid"
for action in bpy.data.actions:
    action.use_fake_user = True
bpy.ops.wm.save_as_mainfile(filepath=out)
print("bones:", len(rig.data.bones), "clips:", sorted(action.name for action in bpy.data.actions))
```

**With the library** (the user has downloaded the Quaternius Universal Animation Library, CC0,
120+ clips; ask for the path of its GLB or FBX):

```bash
. art/build/env.sh
mkdir -p art/rig
python3 "$S" blend art/build/save_rig.py -- /path/to/library.glb "$PWD/art/rig/humanoid.blend"
```

**Without it**, fit a Rigify metarig to the first character (read `blender-character-rigging`):

```bash
. art/build/env.sh
python3 "$RUN" --blend art/CH_Knight/CH_Knight_baked.blend --tool rigify_build -- --add basic_human --fit CH_Knight_Body_LOD0 --save art/build/metarig.blend
```

`--fit` only scales. Check each joint of `META_CH_Knight_Body_LOD0` against the mesh, move the
edit bones with a `bpy` script that saves the same file, then generate and keep the game skeleton:

```bash
. art/build/env.sh
python3 "$RUN" --blend art/build/metarig.blend --tool rigify_build -- --metarig META_CH_Knight_Body_LOD0 --generate --game-skeleton --save art/build/rigify.blend
mkdir -p art/rig
python3 "$S" blend art/build/save_rig.py -- "$PWD/art/build/rigify.blend" "$PWD/art/rig/humanoid.blend"
```

The shared rig then has the first character's proportions and no clips. It is not fitted again
with Rigify: later characters move the joints of their copy, as below.

Write which one in the art direction file. For a character, `build/06_rig.py` takes a copy of the shared rig,
keeps every bone name and moves the joints (in edit mode) to the character's proportions. Run it
with `--master art/<Name>/<Name>_baked.blend`:

```python
library = os.path.abspath("art/rig/humanoid.blend")  # the template imports os
if "Rig" in bpy.data.objects:  # a rerun replaces the copy
    bpy.data.objects.remove(bpy.data.objects["Rig"])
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
. art/build/env.sh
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
clips.py -- LIBRARY_BLEND CHARACTER_BLEND --finish  remove the shared rig and the library's clips,
                                                     and drop retarget's `Rig|` from the new ones"""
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
    for action in [action for action in bpy.data.actions if action.name.startswith("Rig|")]:
        name = action.name.removeprefix("Rig|")
        if name in bpy.data.actions:  # an earlier take of this clip
            bpy.data.actions.remove(bpy.data.actions[name])
        action.name = name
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
. art/build/env.sh
C="$PWD/art/CH_Knight/CH_Knight_baked.blend"; LIB="$PWD/art/rig/humanoid.blend"
python3 "$S" blend art/build/clips.py -- "$LIB" "$C" Walk
python3 "$RUN" --blend "$C" --tool retarget -- --source Humanoid --target Rig --show-map
python3 "$RUN" --blend "$C" --tool retarget -- --source Humanoid --target Rig --name CH_Knight_Walk_loop --save "$C"
python3 "$RUN" --blend "$C" --tool loop_check -- --object Rig --action "Rig|CH_Knight_Walk_loop"
python3 "$S" blend art/build/clips.py -- "$LIB" "$C" --finish
```

`--show-map` must report no `unmapped_key_parts`; else pass `--map bones.json`
(`{"target bone": "source bone"}`). `retarget` names the action `Rig|<clip>`; `--finish` renames
it to `<clip>`. Run `--finish` once, after the last clip and before export.

### Environment kit

Read `blender-environment-kits` in `$BS`. Build two neighbouring pieces first, then check the grid
before making more:

```bash
. art/build/env.sh
python3 "$RUN" --blend art/AR_Dungeon/kit.blend --tool kit_check --require-pass -- \
  --objects AR_Dungeon_Wall AR_Dungeon_Floor --prefix AR_ --grid 0.5 --pivot corner --texture 2048
```

## Step 4: Without upstream gates (`bpy` only)

A prop or weapon made in one script, saved as `art/build/<Name>.py`:

```python
import os
import sys
import bpy

out, blend = sys.argv[sys.argv.index("--") + 1:]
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
for path in (out, blend):
    os.makedirs(os.path.dirname(path), exist_ok=True)
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB")
bpy.ops.wm.save_as_mainfile(filepath=blend)
```

```bash
. art/build/env.sh
python3 "$S" blend art/build/WP_Sword.py -- "$PWD/assets/WP_Sword.glb" "$PWD/art/WP_Sword/WP_Sword.blend"
python3 "$S" blend "$VIEWS" -- assets/WP_Sword.glb art/WP_Sword/review
```

The command says what ran the script. Read the three PNGs in `art/WP_Sword/review/`.

## Step 5: Export, VR version, look, check

The exporter leaves out what is hidden from rendering, LODs from `make_lods` among them. Save
this as `art/build/show_lods.py`:

```python
import re
import sys
import bpy

bpy.ops.wm.open_mainfile(filepath=sys.argv[sys.argv.index("--") + 1])
lower_lod = re.compile(r"_LOD[1-9]\d*$")
shown = []
for obj in bpy.context.view_layer.objects:
    if obj.type == "MESH" and lower_lod.search(obj.name):
        obj.hide_render = False
        obj.hide_set(False)
        shown.append(obj.name)
bpy.ops.wm.save_mainfile()
print("LODs shown:", sorted(shown))
```

Show the LODs, export with phase 9 of the spine, check the round trip and copy the combined GLB:

```bash
. art/build/env.sh
python3 "$S" blend art/build/show_lods.py -- "$PWD/art/CH_Knight/CH_Knight_baked.blend"
"$BLENDER_BIN" --background --python "$I3D"/scripts/export_delivery.py -- --blend art/CH_Knight/CH_Knight_baked.blend \
  --out art/CH_Knight/exports --name CH_Knight --format GLB --split-lods
"$BLENDER_BIN" --background --python "$I3D"/scripts/roundtrip.py -- --file art/CH_Knight/exports/CH_Knight.glb \
  --out art/CH_Knight/review/09_roundtrip
cp art/CH_Knight/exports/CH_Knight.glb assets/CH_Knight.glb
```

**VR version.** When the PC file passes `--profile vr`, copy it to `<Name>_VR.glb`. Otherwise
save this as `art/build/vr_version.py`. The ratio is the VR limit divided by the triangle count,
rounded down; `1` keeps the mesh and only shrinks textures over 2048. Look at the hard-surface edges after a reduction, since thin trim can tear: rebuild that part by hand if so.

```python
import re
import sys
import bpy

source, out, ratio, *glb = sys.argv[sys.argv.index("--") + 1:]  # glb: optional GLB path
bpy.ops.wm.open_mainfile(filepath=source)
lower_lod = re.compile(r"_LOD[1-9]\d*(\.\d+)?$")
for obj in list(bpy.data.objects):
    if obj.type == "MESH" and lower_lod.search(obj.name):
        bpy.data.objects.remove(obj)
low = bpy.data.collections.get("LOW")  # upstream master files: the export uses LOW, HIGH is the sculpt
meshes = low.all_objects if low else bpy.context.scene.objects
for obj in [obj for obj in meshes if obj.type == "MESH" and not obj.name.startswith(("COL_", "UCX_"))]:
    obj.hide_set(False)  # a hidden mesh is still exported, so unhide it before it is reduced
    obj.hide_viewport = False
    obj.hide_render = False
    if float(ratio) >= 1:
        continue
    if obj.data.shape_keys:
        raise SystemExit(f"{obj.name} has shape keys: reduce a copy by hand")
    obj.data = obj.data.copy()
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
if glb:  # our own glTF export: animations, and only the visible objects
    if low:  # with LOW, the GLB holds its meshes and the armatures; the rest is hidden for the export only
        names = {obj.name for obj in low.all_objects}
        for obj in bpy.context.scene.objects:
            if obj.type == "ARMATURE" or (obj.type == "MESH" and obj.name in names):
                obj.hide_set(False)
                obj.hide_viewport = False
                obj.hide_render = False
            else:
                obj.hide_set(True)
    bpy.ops.export_scene.gltf(filepath=glb[0], export_format="GLB", export_animations=True, use_visible=True)
```

```bash
. art/build/env.sh
python3 "$S" blend art/build/vr_version.py -- "$PWD/art/CH_Knight/CH_Knight_baked.blend" "$PWD/art/CH_Knight/CH_Knight_vr.blend" 0.6
```

Export that file too (its lower LODs are removed):

```bash
. art/build/env.sh
"$BLENDER_BIN" --background --python "$I3D"/scripts/export_delivery.py -- --blend art/CH_Knight/CH_Knight_vr.blend \
  --out art/CH_Knight/exports-vr --name CH_Knight_VR --format GLB
cp art/CH_Knight/exports-vr/CH_Knight_VR.glb assets/CH_Knight_VR.glb
```

More than 3 materials: atlas them first.

**Without Blender**, a `bpy` prop or weapon from step 4 goes through the same steps with `blend`.
Here upstream scripts need an installed Blender, so this path runs only our own scripts. If the
prop passes `--profile vr`, copy it; else make the VR version from its `.blend` (here at 0.6).
`vr_version.py` writes the GLB too, through its own glTF export:

```bash
. art/build/env.sh
python3 "$S" blend art/build/vr_version.py -- "$PWD/art/WP_Sword/WP_Sword.blend" "$PWD/art/WP_Sword/WP_Sword_vr.blend" 0.6 "$PWD/assets/WP_Sword_VR.glb"
python3 "$S" blend "$VIEWS" -- assets/WP_Sword_VR.glb art/WP_Sword/review-vr
```

Its look step is `render_views.py`, as in the last line: front, side and three-quarter. Check both
files as below with `--kind prop`.

**Look.** Render the exported result from front, side and three-quarter and read the images:

```bash
. art/build/env.sh
python3 "$RUN" --blend art/CH_Knight/CH_Knight_baked.blend --tool review_shots -- \
  --objects CH_Knight_Body_LOD0 --mode material --views front right three_quarter --out "$PWD/art/CH_Knight/review/final.png"
```

**Check** both files; `--kind character` for characters and creatures, `prop` for the rest:

```bash
. art/build/env.sh
python3 "$S" glb assets/CH_Knight.glb --profile pc --kind character
python3 "$S" glb assets/CH_Knight_VR.glb --profile vr --kind character
```

Exit 1 names each limit passed; fix the asset, not the limit. Exit 2 means the file cannot be
read. For an animated asset the report must list the clips. Compare its `lods:` with the levels
you made: an asset with two lower levels reads `lods: 0, 1, 2` (the VR file of a mesh with LODs
`lods: 0`). A missing level was hidden at export.

**Clips.** For an animated asset, measure the clips, then look at the poses of each one that moves the feet or hits:

```bash
. art/build/env.sh
python3 "$S" motion assets/CH_Knight.glb
python3 "$S" blend "$VIEWS" -- assets/CH_Knight.glb art/CH_Knight/review --clip CH_Knight_Walk_loop --frames 8
```

Exit 1 names the clip, the bone and the time: fix the clip, not the limit. `--skip slide` is for a slide that is meant; say so in the report. Give the game
the printed speed of each walk, or its feet skate. The pictures answer what numbers cannot: pull-back before a hit, weight, hands on what they hold.

**Review.** Run `/game-art:art-review` once on the render of the first asset of a kind, not for concept images or compare sheets. Make the changes that lie in this skill's own unapproved work and only name the others; run the checks again; drop a worse version.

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
