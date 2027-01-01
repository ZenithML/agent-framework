"""Put material sets on the named meshes of a level and write a new GLB. The source is never changed.

    game_art.py material put SOURCE.blend|.glb SETS.json --out FILE.glb

SETS.json names the objects of each set folder, `*` allowed: {"art/materials/cobble": ["Quay*", "Bridge"]}.
game_art.py checks every set first and then starts this script, inside Blender 5.2 or newer or with the bpy
package. One tile is as large as the set's `metres`, by box projection along the axes of the world.
"""
import argparse
import collections
import fnmatch
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # Blender does not add it
from look import COLLIDER, principled, read_glb, same_file  # noqa: E402

PARTS = ("basecolor", "normal", "orm")
PACKED = "glTF Material Output"  # the exporter reads occlusion from a node group with this name


def fail(message):
    print(f"put_on: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def parse_args(argv):
    """The arguments after `--`; Blender puts its own before it."""
    parser = argparse.ArgumentParser(prog="put_on.py")
    parser.add_argument("source")
    parser.add_argument("sets")
    parser.add_argument("--out", required=True)
    return parser.parse_args(argv[argv.index("--") + 1:] if "--" in argv else argv[1:])


def assign(sets, meshes, hidden=()):
    """({mesh object: set folder}, problems) from {set folder: names} and the names of the mesh objects.

    `hidden` names those that the file hides from renders; they are left out of the new file."""
    found, problems = {}, []
    for folder, names in sets.items():
        for name in names:
            matches = [mesh for mesh in meshes if fnmatch.fnmatchcase(mesh, name)]
            unseen = [mesh for mesh in hidden if fnmatch.fnmatchcase(mesh, name)]
            if not matches and unseen:
                problems.append(f"{', '.join(unseen)}: hidden from renders, by itself or by its collection, and so not "
                                f"in the new file; show it, or take it out of set {folder}")
            elif not matches:
                problems.append(f"no mesh is named {name} (set {folder})")
            for mesh in matches:
                if found.setdefault(mesh, folder) != folder:
                    problems.append(f"{mesh} is named for two sets, {found[mesh]} and {folder}")
    return found, problems


def faults(document, meshes, dressed):
    """What is wrong with the new file: a mesh that is gone, or a set that is not on."""
    nodes = {node["name"]: node for node in document.get("nodes", []) if "mesh" in node and "name" in node}
    found = [f"{name} is missing" for name in meshes if name not in nodes]
    for name in dressed:
        for part in document["meshes"][nodes[name]["mesh"]]["primitives"] if name in nodes else ():
            material = document["materials"][part["material"]] if "material" in part else {}
            pictures = {**material, **material.get("pbrMetallicRoughness", {})}
            lost = [key for key in ("baseColorTexture", "normalTexture", "metallicRoughnessTexture", "occlusionTexture")
                    if key not in pictures]
            if lost or "TEXCOORD_0" not in part["attributes"]:
                found.append(f"{name} has no {', '.join(lost) or 'TEXCOORD_0'}")
    return found


# --- bpy from here on -------------------------------------------------------------------------

def load(source):
    import bpy

    try:
        if source.lower().endswith(".blend"):
            bpy.ops.wm.open_mainfile(filepath=source)
        else:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.import_scene.gltf(filepath=source, disable_bone_shape=True)
    except RuntimeError as error:
        fail(f"cannot open {source}: {str(error).strip()}")
    if bpy.context.object and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")


def hidden_objects():
    """What the file hides from a render, by itself or by its collections. Colliders are never shown, and stay."""
    import bpy

    shown, layers = set(), [bpy.context.view_layer.layer_collection]
    while layers:
        layer = layers.pop()
        if not layer.collection.hide_render:
            layers += layer.children
            if not layer.exclude:
                shown.update(layer.collection.objects)
    return [obj for obj in bpy.context.scene.objects
            if (obj.hide_render or obj not in shown) and not COLLIDER.search(obj.name)]


def drop_hidden(hidden):
    """Take out what is hidden, such as the cutter of a boolean. The modifiers that need it are applied by now."""
    import bpy

    for obj in bpy.context.scene.objects:
        if obj.parent in hidden and obj not in hidden:
            place = obj.matrix_world.copy()
            obj.parent = None
            obj.matrix_world = place
    names = sorted(obj.name for obj in hidden)
    for obj in hidden:
        bpy.data.objects.remove(obj)
    bpy.context.view_layer.update()
    if names:
        print(f"left out, hidden from renders: {', '.join(names)}")


def apply_modifiers(objects):
    """Give each object with modifiers the finished mesh. Armatures stay, and so does a mesh with shape keys."""
    import bpy

    finished, kept = {}, []
    changed = [obj for obj in objects if any(modifier.type != "ARMATURE" for modifier in obj.modifiers)]
    for obj in list(changed):
        if obj.data.shape_keys:
            kept.append(obj.name)
            changed.remove(obj)
    rigs = [(modifier, modifier.show_viewport) for obj in changed for modifier in obj.modifiers
            if modifier.type == "ARMATURE"]
    for modifier, _ in rigs:
        modifier.show_viewport = False
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    for obj in changed:  # all are read before one is changed: a boolean needs its cutter as it was
        finished[obj] = bpy.data.meshes.new_from_object(obj.evaluated_get(graph), preserve_all_data_layers=True,
                                                        depsgraph=graph)
    for obj, mesh in finished.items():
        mesh.name = obj.data.name
        obj.data = mesh
        for modifier in [modifier for modifier in obj.modifiers if modifier.type != "ARMATURE"]:
            obj.modifiers.remove(modifier)
    for modifier, shown in rigs:
        modifier.show_viewport = shown
    if kept:
        print(f"modifiers not applied, because the mesh has shape keys: {', '.join(sorted(kept))}")


def set_material(folder, tint, one_sided):
    """The material of a set. `tint` is the colour attribute to multiply in, or None."""
    import bpy

    material = bpy.data.materials.new(folder.name)
    material.use_nodes = True
    material.use_backface_culling = one_sided
    nodes, links = material.node_tree.nodes, material.node_tree.links
    shader = principled(material).inputs
    pictures = {}
    for part in PARTS:
        node = nodes.new("ShaderNodeTexImage")
        picture = next(path for path in sorted(folder.iterdir())
                       if path.stem == part and path.suffix.lower() in (".jpg", ".jpeg", ".png"))
        node.image = bpy.data.images.load(str(picture), check_existing=True)
        node.image.name = f"{folder.name}_{part}"
        node.image.colorspace_settings.name = "sRGB" if part == "basecolor" else "Non-Color"
        pictures[part] = node.outputs["Color"]
    if tint:
        mix, colour = nodes.new("ShaderNodeMix"), nodes.new("ShaderNodeAttribute")
        mix.data_type, mix.blend_type = "RGBA", "MULTIPLY"
        mix.inputs["Factor"].default_value = 1
        colour.attribute_name = tint
        links.new(pictures["basecolor"], mix.inputs[6])
        links.new(colour.outputs["Color"], mix.inputs[7])
        links.new(mix.outputs[2], shader["Base Color"])
    else:
        links.new(pictures["basecolor"], shader["Base Color"])
    bump, split = nodes.new("ShaderNodeNormalMap"), nodes.new("ShaderNodeSeparateColor")
    links.new(pictures["normal"], bump.inputs["Color"])
    links.new(bump.outputs["Normal"], shader["Normal"])
    links.new(pictures["orm"], split.inputs[0])
    links.new(split.outputs["Green"], shader["Roughness"])
    links.new(split.outputs["Blue"], shader["Metallic"])
    group = bpy.data.node_groups.get(PACKED) or bpy.data.node_groups.new(PACKED, "ShaderNodeTree")
    if "Occlusion" not in group.interface.items_tree:
        group.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    packed = nodes.new("ShaderNodeGroup")
    packed.node_tree = group
    links.new(split.outputs["Red"], packed.inputs["Occlusion"])
    return material


def used_colour(obj):
    """The colour attribute that the object's materials show, or None."""
    shown = {node.attribute_name or obj.data.color_attributes.active_color_name if node.type == "ATTRIBUTE"
             else node.layer_name or obj.data.color_attributes.active_color_name
             for slot in obj.material_slots if slot.material and slot.material.node_tree
             for node in slot.material.node_tree.nodes if node.type in ("ATTRIBUTE", "VERTEX_COLOR")}
    return next((colour.name for colour in obj.data.color_attributes if colour.name in shown), None)


def project(obj, metres):
    """Box projection: each face gets the two axes of the world that it faces least, in tiles of `metres`."""
    import numpy

    mesh, place = obj.data, numpy.array(obj.matrix_world)
    points = numpy.empty(len(mesh.vertices) * 3, "f")
    mesh.vertices.foreach_get("co", points)
    points = points.reshape(-1, 3) @ place[:3, :3].T + place[:3, 3]
    turn = numpy.array(obj.matrix_world.to_3x3().inverted_safe())  # a normal turns by the inverse, transposed
    normals = numpy.empty(len(mesh.polygons) * 3, "f")
    mesh.polygons.foreach_get("normal", normals)
    normals = normals.reshape(-1, 3) @ turn
    counts, corners = numpy.empty(len(mesh.polygons), "i"), numpy.empty(len(mesh.loops), "i")
    mesh.polygons.foreach_get("loop_total", counts)
    mesh.loops.foreach_get("vertex_index", corners)
    axis = numpy.abs(normals).argmax(axis=1)
    side = numpy.where(normals[numpy.arange(len(axis)), axis] > 0, 1, -1)
    axis, side = numpy.repeat(axis, counts), numpy.repeat(side, counts)
    x, y, z = points[corners].T
    across = numpy.choose(axis, (side * y, -side * x, x))
    along = numpy.choose(axis, (z, z, side * y))
    while mesh.uv_layers:
        mesh.uv_layers.remove(mesh.uv_layers[0])
    layer = mesh.uv_layers.new(name="UVMap")
    layer.uv.foreach_set("vector", (numpy.column_stack((across, along)) / metres).astype("f").ravel())


def dress(objects, chosen):
    """Put the chosen set on each object and take the old material and UVs off."""
    import bpy

    made = {}
    for name in {Path(folder).resolve().name for folder in chosen.values()}:  # the sets keep their own names
        older = bpy.data.materials.get(name)
        if older:
            older.name = f"{name}_old"
    for name, folder in chosen.items():
        obj, folder = objects[name], Path(folder).resolve()
        if obj.data.users > 1:  # every copy stands elsewhere on the picture
            obj.data = obj.data.copy()
        old = [slot.material for slot in obj.material_slots if slot.material]
        kind = (folder, used_colour(obj), bool(old) and all(material.use_backface_culling for material in old))
        if kind not in made:
            made[kind] = set_material(*kind)
        obj.data.materials.clear()
        obj.data.materials.append(made[kind])
        for slot in obj.material_slots:
            slot.link = "DATA"
        obj.data.polygons.foreach_set("material_index", [0] * len(obj.data.polygons))
        project(obj, json.loads((folder / "material.json").read_text(encoding="utf-8-sig"))["metres"])


def write(out, meshes, dressed):
    """Export beside `out`, read the file back, and only then put it in place."""
    import bpy

    folder = os.path.dirname(os.path.abspath(out))
    os.makedirs(folder, exist_ok=True)
    temporary = tempfile.mkdtemp(prefix=".put-", dir=folder)
    try:
        path = os.path.join(temporary, "new.glb")
        bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", export_extras=True, export_lights=True,
                                  export_cameras=True, export_vertex_color="MATERIAL", export_all_vertex_colors=True)
        wrong = faults(read_glb(path)[0], meshes, dressed)
        if wrong:
            fail(f"the new file is not right, so {out} was not written: {'; '.join(wrong)}.")
        os.replace(path, out)
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def main(argv):
    args = parse_args(argv)
    with open(args.sets, encoding="utf-8-sig") as stream:
        sets = json.load(stream)
    if same_file(args.out, args.source):
        fail(f"--out {args.out} is the source itself. Give another name.")
    # Blender may change the working folder when it opens a file
    source, out = os.path.abspath(args.source), os.path.abspath(args.out)
    sets = {os.path.abspath(folder): names for folder, names in sets.items()}

    import bpy

    load(source)
    objects = {obj.name: obj for obj in bpy.context.view_layer.objects if obj.type == "MESH"}
    hidden = hidden_objects()
    unseen = [obj.name for obj in hidden]
    chosen, problems = assign(sets, [name for name in objects if name not in unseen],
                              [name for name in objects if name in unseen])
    if problems:
        fail(f"{'; '.join(problems)}. Nothing was written. The meshes are: {', '.join(sorted(objects))}.")
    apply_modifiers(objects.values())
    drop_hidden(hidden)
    meshes = [obj.name for obj in bpy.context.view_layer.objects if obj.type == "MESH" and obj.data.polygons]
    dress({name: bpy.data.objects[name] for name in chosen}, chosen)
    write(out, meshes, chosen)
    counts = collections.Counter(chosen.values())
    for folder, count in counts.items():
        print(f"{os.path.basename(folder)}: on {count} mesh{'es' if count > 1 else ''}")
    print(out)


if __name__ == "__main__":
    main(sys.argv)
