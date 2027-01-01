---
name: scene-look
description: Give a 3D level its materials, light and shadow — material sets on its surfaces, two or three lighting looks rendered from the same cameras to choose from, numbers that any engine can match, and light baked into the model for VR. Use for "light my level", "make it dusk", "textures for the floor and walls" or shadows in VR. Does not trigger for a level's layout (use level instead), one model (use model-3d instead), one flat texture or a 2D backdrop (use draw-2d instead), or theme values of a running app (use tune instead).
---

**Usage:** `/game-art:scene-look {level name}`

Order: world; material sets; put on; looks; check; pictures; yes; bake for VR; engine; record. Run every command from the project root.

## Step 1: Look first, then read the world

Keep the sets in `art/materials/` and the looks in `art/looks/`. When this level has a look in `art/looks/approved/`, go to step 6 (on a finished level, render it once more first). When it has looks but no approved one, go to the check in step 4.

Read `ART.md`. In a `2D` world stop: no look, no material set and no bake, because its light is painted into the pictures (`/game-art:draw-2d`). Every look fits `## Lighting`, whose line `Look: art/looks/approved/<Name>.json` names the default look for a level without one of its own. A look may be tried on the grey level once `LV_<Name>_Grey` is `approved`; before that, go back to `/game-art:level`. Run `game_art.py doctor` as in step 2: `material` needs `uv`; pictures of a look and the bake need Blender, or `uv` for the `bpy` package; checking a look needs only Python.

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

Save this as `art/build/put_on.py`. It replaces every material and UV of the meshes you name, so name only objects that are one surface each; linked copies share one mesh and so one set. Name all sets in one run. One tile becomes as large as the set's `metres`; look at the size of the stones and the direction of the boards afterwards. This step is for the finished level; for a grey level the source is `preview-<n>/blockout.glb` and the output a new file:

```python
"""put_on.py -- SOURCE(.blend or .glb) OUT.glb SET_FOLDER=Object,Object* [SET_FOLDER=...]"""
import bpy, fnmatch, json, pathlib, sys
source, out, *jobs = sys.argv[sys.argv.index("--") + 1:]
if source.endswith(".blend"):
    bpy.ops.wm.open_mainfile(filepath=source)
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=source)
packed = bpy.data.node_groups.get("glTF Material Output")  # the exporter reads occlusion from this group
if not packed:
    packed = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
    packed.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
for folder, names in ((pathlib.Path(job.split("=")[0]).resolve(), job.split("=")[1].split(",")) for job in jobs):
    metres = json.loads((folder / "material.json").read_text(encoding="utf-8"))["metres"]
    if folder.name in bpy.data.materials:  # from an earlier run
        bpy.data.materials[folder.name].name += "_old"
    mat = bpy.data.materials.new(folder.name)
    mat.use_nodes = True
    add, link = mat.node_tree.nodes.new, mat.node_tree.links.new
    shader = next(node for node in mat.node_tree.nodes if node.type == "BSDF_PRINCIPLED").inputs
    bump, split, extra = add("ShaderNodeNormalMap"), add("ShaderNodeSeparateColor"), add("ShaderNodeGroup")
    extra.node_tree = packed
    for part, socket in (("basecolor", shader["Base Color"]), ("normal", bump.inputs["Color"]), ("orm", split.inputs[0])):
        node = add("ShaderNodeTexImage")
        node.image = bpy.data.images.load(str(next(folder.glob(part + ".*"))))
        node.image.colorspace_settings.name = "sRGB" if part == "basecolor" else "Non-Color"
        node.image.pack()
        link(node.outputs["Color"], socket)
    link(bump.outputs["Normal"], shader["Normal"])
    link(split.outputs["Red"], extra.inputs["Occlusion"])
    link(split.outputs["Green"], shader["Roughness"])
    link(split.outputs["Blue"], shader["Metallic"])
    meshes = {}  # linked copies share one mesh and its UVs
    for name in names:
        found = {obj.data: obj for obj in bpy.data.objects if obj.type == "MESH" and fnmatch.fnmatchcase(obj.name, name)}
        if not found:
            raise SystemExit(f"no mesh is named {name}")
        meshes.update(found)
    for mesh, obj in meshes.items():
        mesh.materials.clear()
        mesh.materials.append(mat)
        while mesh.uv_layers:
            mesh.uv_layers.remove(mesh.uv_layers[0])
        uv, turn = mesh.uv_layers.new(name="UVMap").data, obj.matrix_world.to_3x3().inverted().transposed()
        for face in mesh.polygons:  # box projection: along the axis that the face looks along most
            normal = turn @ face.normal
            axis = max(range(3), key=lambda i: abs(normal[i]))
            side = 1 if normal[axis] > 0 else -1
            for corner in face.loop_indices:
                x, y, z = obj.matrix_world @ mesh.vertices[mesh.loops[corner].vertex_index].co
                u, v = ((side * y, z), (-side * x, z), (x, side * y))[axis]
                uv[corner].uv = (u / metres, v / metres)
if source.endswith(".blend"):
    bpy.ops.wm.save_mainfile()
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB")
```

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" blend art/build/put_on.py -- art/levels/Harbour/Harbour.blend assets/LV_Harbour.glb "art/materials/cobble=Quay*" art/materials/plaster=House
```

## Step 4: Two or three looks, checked and rendered

Write two or three files `art/looks/LK_<Level>_<Mood>.json` that differ in time of day or mood. Copy the same `views` into each, from the game's real camera. The axes are those of `world.json`: points `[x,z,y]` in metres. `azimuth` is where the sun stands (0 north, 90 east), `height` its degrees above the ground, `strength` of a lamp is in watts. `fog` and `lamps` may be left out, and other fields fail.

```json
{"version":1,"name":"Harbour dusk","sun":{"azimuth":250,"height":18,"color":"#FFB873","strength":3.2,"softness":3},"sky":{"color":"#8FA6D9","strength":0.6},"fog":{"color":"#C9B7B0","start":15,"density":0.01},"lamps":[{"name":"Lantern","at":[2,-3,2.4],"color":"#FFC27A","strength":60,"radius":0.1}],"views":[{"name":"gate","eye":[-9,6,5],"look_at":[4,0,1],"fov":40}]}
```

```bash
S="${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
python3 "$S" look check art/looks/LK_Harbour_Dusk.json
python3 "$S" look shot art/looks/LK_Harbour_Dusk.json art/levels/Harbour/preview-1/blockout.glb art/looks/shots
python3 "$S" sheet art/looks/shots/LK_Harbour_*.png --out art/review/looks-harbour.png
```

Run `check` and `shot` for every look, on `assets/LV_Harbour.glb` once it is there. `check` names a wrong field, and prints two colours per look: a test floor in sun and in shadow. Read the sheet: the way is readable, shadows are not black, and bright places keep their colour.

## Step 5: Stop for the yes

Show the sheet and the two colours of each look, set the row `checked`, ask which look to take or what to change, then stop here and end the work. After the user's yes, `mkdir -p art/looks/approved`, copy the chosen file there with `cp`, and set its row `approved`, with the chosen mood in its name. Never edit `approved/` by hand: a change is a new look file, new pictures and a new yes. Ask whether it is also the default, and if so write the `Look:` line.

## Step 6: Bake for VR

Only for a game with a VR version, and only from the approved copy and the finished level. Things that move (characters, doors) stay out of the bake: keep them out of `LV_Harbour.glb`, each in its own file. A skinned or animated mesh exits 1 with its name; a door without animation is not noticed, so look for it yourself. The engine puts no light on the baked file. Moving things are lit with the look's numbers and get a blob shadow: a soft dark oval on the ground under them. Glowing materials light what is near them; a material that was already unlit keeps its look and takes no light. Shadow edges are as sharp as `--detail` (0.25 to 4 metres): slanting ones are jagged, and a shadow can start that much late at the foot of a thing. A smaller number makes more triangles, so raise it when the scene check fails.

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

Rows in the asset list: kind `material set` and kind `look` (`LK_Harbour_Dusk`), both route `scene-look`. In `ASSETS.md` add a row per set and baked file, with author and licence from `material.json`: `| cobble/ | <url> | Poly Haven, game_art.py material | cobblestone_floor_08, by <author> | CC0 |`. A game with a fetched set shows "Textures from Poly Haven" in its credits.

Stop for the user's choice (step 5), and when a check still fails after two fixes: show the output and the choices. When a tool or the network is missing, mark the row `blocked` with the reason and go on.
