"""Light a GLB as a look file says: render its views, or bake the light into a copy of the level.

    game_art.py look shot LOOK.json SCENE.glb OUT_DIR [--size 960x540]
    game_art.py look bake LOOK.json LEVEL.glb --out FILE.glb [--detail 0.5]

game_art.py checks the look file first and then starts this script. It runs inside Blender 5.2 or newer or
with the bpy package. Cycles on the CPU, so it needs no screen or GPU. Lights and cameras inside the GLB are not
used: the look has them all. Only the lowest `_LOD<n>` is shown, and no colliders.
"""
import argparse
import collections
import json
import math
import os
import re
import shutil
import struct
import sys
import tempfile
import time

LOD = re.compile(r"_LOD(\d+)$")
COLLIDER = re.compile(r"^(COL_|UCX_)|-colonly$")
COPY_SUFFIX = re.compile(r"\.\d{3,}$")  # Blender's `.001` on a duplicated name
UNLIT = "KHR_materials_unlit"
TRIANGLES = (4, 5, 6)  # the glTF primitive modes with a surface

SHOT_SAMPLES = 64
PASS_SAMPLES = 32
MOST_WORK = 10  # a bake takes at most as long as this many passes over all points
MOST_PASSES = 64  # over the points that stay noisy the longest
NOISE = 0.03  # a point is done when its error is this share of its light; `smooth` halves it again
WHITE = 0.8  # the baked point itself; what light bounces off keeps its own colour
CUT_SHARE = 0.02  # more corners over 1 than this are said
MOST_TRIANGLES = 3_000_000
COVER = 0.1  # metres: what lies this close on a surface hides it, such as a window on its wall
EDGE = 0.01  # metres: a point this close to a hidden one counts as hidden


def fail(message):
    print(f"look: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def size(text):
    width, _, height = text.partition("x")
    return int(width), int(height)


def parse_args(argv):
    """The arguments after `--`; Blender puts its own before it. game_art.py has checked their ranges."""
    parser = argparse.ArgumentParser(prog="look.py")
    verbs = parser.add_subparsers(dest="verb", required=True)
    shot = verbs.add_parser("shot")
    bake = verbs.add_parser("bake")
    for verb in (shot, bake):
        verb.add_argument("look")
        verb.add_argument("scene")
    shot.add_argument("out_dir")
    shot.add_argument("--size", type=size, default=(960, 540))
    bake.add_argument("--out", required=True)
    bake.add_argument("--detail", type=float, default=0.5)
    return parser.parse_args(argv[argv.index("--") + 1:] if "--" in argv else argv[1:])


# --- the look file ----------------------------------------------------------------------------

def to_blender(point):
    """[x, z, y] of the map (x right, z south, y up) in Blender, where y is north and z is up."""
    x, south, up = point
    return x, -south, up


def towards_sun(azimuth, height):
    """From the ground to the sun, in Blender. Azimuth 0 is north, 90 is east."""
    azimuth, height = math.radians(azimuth), math.radians(height)
    return math.sin(azimuth) * math.cos(height), math.cos(azimuth) * math.cos(height), math.sin(height)


def linear(colour):
    """#RRGGBB as three linear values."""
    values = [int(colour[at:at + 2], 16) / 255 for at in (1, 3, 5)]
    return tuple(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in values)


def fog_amount(fog, distance):
    """How much of the fog colour is mixed in, in linear light. fog_nodes builds the same formula."""
    return 1 - math.exp(-fog["density"] * max(0, distance - fog["start"]))


def picture_path(look_file, view, out_dir):
    # a contact sheet labels a picture with its file name only, so the name says which look
    return os.path.join(out_dir, f"{os.path.splitext(os.path.basename(look_file))[0]}-{view}.png")


def too_strong(look):
    """The field to lower when much of the baked light is over 1."""
    sun = max(linear(look["sun"]["color"])) * look["sun"]["strength"] / math.pi
    sky = max(linear(look["sky"]["color"])) * look["sky"]["strength"]
    lamps = look.get("lamps", [])
    if lamps and sun + sky < 1:
        return f"lamps[{max(range(len(lamps)), key=lambda index: lamps[index]['strength'])}].strength"
    return "sun.strength" if sun >= sky else "sky.strength"


# --- the GLB document -------------------------------------------------------------------------

def read_glb(path):
    """(JSON document, the chunks after it) of a GLB 2 file."""
    with open(path, "rb") as stream:
        data = stream.read()
    if len(data) < 20 or data[:4] != b"glTF" or data[16:20] != b"JSON":
        raise ValueError("it is not a GLB file")
    end = 20 + struct.unpack("<I", data[12:16])[0]
    return json.loads(data[20:end].decode("utf-8")), data[end:]


def write_glb(path, document, rest):
    body = json.dumps(document, separators=(",", ":")).encode("utf-8")
    body += b" " * (-len(body) % 4)
    with open(path, "wb") as stream:
        stream.write(struct.pack("<4sIII4s", b"glTF", 2, 20 + len(body) + len(rest), len(body), b"JSON") + body + rest)


def sort_out(names, parents):
    """(colliders, dropped lower LODs) among the keys of {key: name}, by {key: parent key or None}.

    Children go with their parent, and a collider stays one under a dropped LOD.
    """
    names = {key: COPY_SUFFIX.sub("", name) for key, name in names.items()}

    def line(key):
        while key is not None:
            yield key
            key = parents.get(key)

    colliders = {key for key in names if any(COLLIDER.search(names[above]) for above in line(key))}
    levels = {key: int(LOD.search(name).group(1)) for key, name in names.items()
              if key not in colliders and LOD.search(name)}
    lowest = min(levels.values(), default=0)
    dropped = {key for key in names if key not in colliders
               and any(levels.get(above, lowest) > lowest for above in line(key))}
    return colliders, dropped


def parent_nodes(document):
    nodes = document.get("nodes", [])
    return {child: index for index, node in enumerate(nodes) for child in node.get("children", [])}


def sorted_nodes(document):
    """sort_out for the nodes of a document, by index."""
    names = {index: node.get("name", "") for index, node in enumerate(document.get("nodes", []))}
    return sort_out(names, parent_nodes(document))


def moving_meshes(document):
    """The names of the nodes whose mesh is skinned, has morph targets, or moves in an animation."""
    parents = parent_nodes(document)
    animated = {channel.get("target", {}).get("node") for animation in document.get("animations", [])
                for channel in animation.get("channels", [])} - {None}
    found = []
    for index, node in enumerate(document.get("nodes", [])):
        if "mesh" not in node:
            continue
        above, moves = index, "skin" in node
        while above is not None and not moves:
            moves = above in animated
            above = parents.get(above)
        if moves or any(part.get("targets") for part in document["meshes"][node["mesh"]]["primitives"]):
            found.append(node.get("name") or f"node {index}")
    return found


def lit_primitives(document):
    """(node name, primitive) of every mesh that is not a collider."""
    colliders, _ = sorted_nodes(document)
    for index, node in enumerate(document.get("nodes", [])):
        if "mesh" in node and index not in colliders:
            for primitive in document["meshes"][node["mesh"]]["primitives"]:
                yield node.get("name") or f"node {index}", primitive


def make_unlit(document):
    """Leave only colour and alpha in the materials of everything but the colliders, and make them unlit."""
    for index in {primitive["material"] for _, primitive in lit_primitives(document) if "material" in primitive}:
        full = document["materials"][index]
        colour = {key: value for key, value in full.get("pbrMetallicRoughness", {}).items()
                  if key.startswith("baseColor")}
        kept = {key: full[key] for key in ("name", "extras", "alphaMode", "alphaCutoff", "doubleSided") if key in full}
        # metal and roughness are for a reader that does not know the extension
        document["materials"][index] = {
            **kept, "pbrMetallicRoughness": {**colour, "metallicFactor": 0, "roughnessFactor": 1},
            "extensions": {UNLIT: {}}}
    used = set()

    def collect(value):
        if isinstance(value, dict):
            used.update(value.get("extensions") or {})
            value = list(value.values())
        if isinstance(value, list):
            for child in value:
                collect(child)

    collect(document)
    for key in ("extensionsUsed", "extensionsRequired"):
        names = [name for name in document.pop(key, []) if name in used]
        if key == "extensionsUsed" and UNLIT in used and UNLIT not in names:
            names.append(UNLIT)
        if names:
            document[key] = names


def drop_lights(document):
    """Take the lights and cameras out. Their objects stay, as places with a name."""
    document.pop("cameras", None)
    for holder in [document, *document.get("nodes", [])]:
        holder.pop("camera", None)
        if holder.get("extensions", {}).pop("KHR_lights_punctual", None) is not None and not holder["extensions"]:
            del holder["extensions"]


def faults(document, source):
    """What is wrong with a baked document, compared with the level it was made from."""
    def names(nodes, left_out=()):
        return collections.Counter(COPY_SUFFIX.sub("", node["name"]) for index, node in enumerate(nodes)
                                   if node.get("name") and index not in left_out)

    lost = names(source.get("nodes", []), sorted_nodes(source)[1]) - names(document.get("nodes", []))
    found = [f"the object {name} is missing" for name in lost]
    for name, primitive in lit_primitives(document):
        if primitive.get("mode", 4) in TRIANGLES and "COLOR_0" not in primitive["attributes"]:
            found.append(f"{name} has no COLOR_0")
        if "material" not in primitive:
            found.append(f"{name} has no material")
        else:
            material = document["materials"][primitive["material"]]
            if UNLIT not in material.get("extensions", {}):
                found.append(f"the material {material.get('name')} of {name} is not unlit")
    return found


# --- bpy from here on -------------------------------------------------------------------------

def load(path):
    """Import the file into an empty scene: (mesh objects to light, colliders, dropped lower LODs)."""
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    try:
        bpy.ops.import_scene.gltf(filepath=path, disable_bone_shape=True)
    except RuntimeError as error:
        fail(f"cannot import {path}: {str(error).strip()}")
    objects = list(bpy.context.scene.objects)
    colliders, dropped = sort_out({obj.name: obj.name for obj in objects},
                                  {obj.name: obj.parent.name if obj.parent else None for obj in objects})
    lit = []
    for obj in objects:
        if obj.type == "ARMATURE":
            obj.data.pose_position = "REST"
        if obj.type == "MESH" and obj.data.polygons and obj.name not in colliders | dropped:
            lit.append(obj)
        else:
            obj.hide_render = True  # the lights of the file too: the look has them all
    if not lit:
        fail(f"{path} has no mesh to light.")
    for obj in lit:
        if not obj.data.materials:
            obj.data.materials.append(None)
        for index, material in enumerate(obj.data.materials):
            if material is None:
                obj.data.materials[index] = white_material()
    return lit, [obj for obj in objects if obj.name in colliders], [obj for obj in objects if obj.name in dropped]


def white_material():
    """For a mesh without a material."""
    import bpy

    material = bpy.data.materials.get("White")
    if material is None:
        material = bpy.data.materials.new("White")
        material.use_nodes = True
        shader = principled(material)
        shader.inputs["Base Color"].default_value = (1, 1, 1, 1)
        shader.inputs["Roughness"].default_value = 1
        shader.inputs["Specular IOR Level"].default_value = 0
    return material


def principled(material):
    """The Principled shader of a material, or None: a material that is unlit already has none."""
    return next((node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None)


def copy_input(material, old, new):
    """Give one input of a node the link or the value of another input."""
    if old.links:
        material.node_tree.links.new(old.links[0].from_socket, new)
    else:
        value = old.default_value
        new.default_value = value if isinstance(value, float) else value[:]


def light_scene(look):
    """Cycles, the picture's colours as plain sRGB, and the look's sky, sun and lamps. Returns the lights."""
    import bpy
    from mathutils import Vector

    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure, scene.view_settings.gamma = 0, 1
    scene.render.dither_intensity = 0

    world = bpy.data.worlds.new("sky")
    scene.world = world
    world.use_nodes = True
    background = world.node_tree.nodes["Background"]
    background.inputs["Color"].default_value = (*linear(look["sky"]["color"]), 1)
    background.inputs["Strength"].default_value = look["sky"]["strength"]

    lights = []

    def add(name, kind, colour, strength):
        data = bpy.data.lights.new(name, kind)
        data.color, data.energy = linear(colour), strength
        light = bpy.data.objects.new(name, data)
        light.visible_camera = False
        scene.collection.objects.link(light)
        lights.append(light)
        return light

    sun = add("sun", "SUN", look["sun"]["color"], look["sun"]["strength"])
    sun.data.angle = math.radians(look["sun"]["softness"])
    towards = Vector(towards_sun(look["sun"]["azimuth"], look["sun"]["height"]))
    sun.rotation_euler = towards.to_track_quat("Z", "Y").to_euler()
    for lamp in look.get("lamps", []):
        light = add(lamp["name"], "POINT", lamp["color"], lamp["strength"])
        light.data.shadow_soft_size = lamp["radius"]
        light.location = to_blender(lamp["at"])
    return lights


# --- shot

def math_node(nodes, links, operation, first, second=None):
    node = nodes.new("ShaderNodeMath")
    node.operation = operation
    for socket, value in zip(node.inputs, (first, second)):
        if isinstance(value, (int, float)):
            socket.default_value = value
        elif value is not None:
            links.new(value, socket)
    return node.outputs[0]


def add_fog(material, fog):
    """Mix the fog colour over a material for camera rays only. What is cut out by alpha stays clear."""
    nodes, links = material.node_tree.nodes, material.node_tree.links
    output = material.node_tree.get_output_node("CYCLES")
    if output is None or not output.inputs["Surface"].links:
        return
    surface = output.inputs["Surface"].links[0].from_socket
    glows = any(node.type == "EMISSION" for node in nodes)

    beyond = math_node(nodes, links, "SUBTRACT", nodes.new("ShaderNodeCameraData").outputs["View Distance"], fog["start"])
    beyond = math_node(nodes, links, "MAXIMUM", beyond, 0)
    clear = math_node(nodes, links, "EXPONENT", math_node(nodes, links, "MULTIPLY", beyond, -fog["density"]))
    amount = math_node(nodes, links, "SUBTRACT", 1, clear)
    amount = math_node(nodes, links, "MULTIPLY", amount, nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"])

    def mix(share, first, second):
        node = nodes.new("ShaderNodeMixShader")
        links.new(share, node.inputs[0])
        links.new(first, node.inputs[1])
        links.new(second, node.inputs[2])
        return node.outputs[0]

    haze = nodes.new("ShaderNodeEmission")
    haze.inputs["Color"].default_value = (*linear(fog["color"]), 1)
    result = mix(amount, surface, haze.outputs[0])
    shader = principled(material)
    if shader is not None:
        emission = shader.inputs["Emission Strength"]
        glows = bool(emission.links) or emission.default_value > 0
        if shader.inputs["Alpha"].links or shader.inputs["Alpha"].default_value < 1:
            share = nodes.new("ShaderNodeValue")
            share.outputs[0].default_value = shader.inputs["Alpha"].default_value
            share = share.outputs[0]
            if shader.inputs["Alpha"].links:
                share = shader.inputs["Alpha"].links[0].from_socket
                links.remove(shader.inputs["Alpha"].links[0])
            shader.inputs["Alpha"].default_value = 1
            result = mix(share, nodes.new("ShaderNodeBsdfTransparent").outputs[0], result)
    links.new(result, output.inputs["Surface"])
    if not glows:  # else Cycles takes every foggy surface for a lamp, which only costs time
        material.cycles.emission_sampling = "NONE"


def can_denoise():
    """Whether this build of Cycles has a denoiser; a build without one fails to render with it on."""
    try:
        import _cycles
    except ImportError:
        return False
    return bool(getattr(_cycles, "with_openimagedenoise", False))


def shot(args, look):
    import bpy
    from mathutils import Vector

    lit, _, _ = load(args.scene)
    warn_of_buried_lamps(look, Solids(lit))
    light_scene(look)
    if "fog" in look:
        for material in {material for obj in lit for material in obj.data.materials}:
            add_fog(material, look["fog"])

    scene = bpy.context.scene
    scene.cycles.samples = SHOT_SAMPLES
    scene.cycles.use_denoising = can_denoise()
    scene.render.resolution_x, scene.render.resolution_y = args.size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    camera.data.sensor_fit = "VERTICAL"
    camera.data.clip_start, camera.data.clip_end = 0.01, 100_000
    scene.collection.objects.link(camera)
    scene.camera = camera
    os.makedirs(args.out_dir, exist_ok=True)
    for view in look["views"]:
        eye = Vector(to_blender(view["eye"]))
        camera.location = eye
        camera.rotation_euler = (Vector(to_blender(view["look_at"])) - eye).to_track_quat("-Z", "Y").to_euler()
        camera.data.angle_y = math.radians(view["fov"])
        picture = picture_path(args.look, view["name"], args.out_dir)
        scene.render.filepath = picture.replace("{", "{{").replace("}", "}}")  # Blender reads {name} as a variable
        bpy.ops.render.render(write_still=True)
        print(picture, flush=True)


# --- bake

def too_many(detail):
    fail(f"the level would have more than {MOST_TRIANGLES:,} triangles at --detail {detail:g}. Give a larger --detail, "
         "or bake the level in parts.")


def least_triangles(obj, detail):
    """How many triangles an object has at least when no edge is longer than `detail`."""
    import numpy

    mesh, place = obj.data, numpy.array(obj.matrix_world)[:3, :3]
    mesh.calc_loop_triangles()
    points, corners = numpy.empty(len(mesh.vertices) * 3, "f"), numpy.empty(len(mesh.loop_triangles) * 3, "i")
    mesh.vertices.foreach_get("co", points)
    mesh.loop_triangles.foreach_get("vertices", corners)
    a, b, c = (points.reshape(-1, 3) @ place.T)[corners.reshape(-1, 3)].transpose(1, 0, 2)
    area = numpy.linalg.norm(numpy.cross(b - a, c - a), axis=1).sum() / 2
    return area / (math.sqrt(3) / 4 * detail * detail)


def split_edges(obj, detail, room):
    """Turn a mesh into triangles without an edge longer than `detail` metres in the world.

    The rule looks at the length only, so two faces that share a place split it at the same points.
    """
    import bmesh
    import numpy

    mesh = obj.data
    # Blender packs custom normals in a form that cannot be mixed, so they travel as plain numbers.
    normals = numpy.empty(len(mesh.loops) * 3, "f")
    mesh.corner_normals.foreach_get("vector", normals)
    mesh.attributes.new("look_normal", "FLOAT_VECTOR", "CORNER").data.foreach_set("vector", normals)
    place = obj.matrix_world
    work = bmesh.new()
    work.from_mesh(mesh)
    bmesh.ops.triangulate(work, faces=work.faces[:])
    while True:
        ends = {vertex: place @ vertex.co for vertex in work.verts}
        long = [edge for edge in work.edges
                if edge.link_faces and (ends[edge.verts[0]] - ends[edge.verts[1]]).length > detail * 1.0001]
        if not long:
            break
        bmesh.ops.subdivide_edges(work, edges=long, cuts=1, use_grid_fill=True)
        bmesh.ops.triangulate(work, faces=[face for face in work.faces if len(face.verts) > 3])
        if len(work.faces) > room:
            too_many(detail)
    work.to_mesh(mesh)
    work.free()
    normals = numpy.empty(len(mesh.loops) * 3, "f")
    carried = mesh.attributes["look_normal"]
    carried.data.foreach_get("vector", normals)
    mesh.attributes.remove(carried)
    mesh.normals_split_custom_set(normals.reshape(-1, 3).tolist())


def stand_in(material):
    """A diffuse copy to bake on. It keeps the colour for the light that bounces off it, the alpha for its shadow, and
    the glow, which lights its neighbours."""
    copy = material.copy()
    shader = principled(copy)
    if shader is None:
        return copy
    nodes, links = copy.node_tree.nodes, copy.node_tree.links
    for node in nodes:  # an empty name means the active colours, and here those are the light
        if node.type == "VERTEX_COLOR":
            node.layer_name = node.layer_name or "Color"
    # The baked point itself is seen like a camera sees it. There the surface is white, so that its own colour is not
    # in its light, and has light even where the picture is clear.
    seen = nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"]
    diffuse, colour = nodes.new("ShaderNodeBsdfDiffuse"), nodes.new("ShaderNodeMix")
    colour.data_type = "RGBA"
    links.new(seen, colour.inputs["Factor"])
    copy_input(copy, shader.inputs["Base Color"], colour.inputs[6])
    colour.inputs[7].default_value = (WHITE, WHITE, WHITE, 1)
    links.new(colour.outputs[2], diffuse.inputs["Color"])
    glow, both = nodes.new("ShaderNodeEmission"), nodes.new("ShaderNodeAddShader")
    copy_input(copy, shader.inputs["Emission Color"], glow.inputs["Color"])
    copy_input(copy, shader.inputs["Emission Strength"], glow.inputs["Strength"])
    links.new(diffuse.outputs[0], both.inputs[0])
    links.new(glow.outputs[0], both.inputs[1])
    share, mix = nodes.new("ShaderNodeMath"), nodes.new("ShaderNodeMixShader")
    share.operation = "MAXIMUM"
    copy_input(copy, shader.inputs["Alpha"], share.inputs[0])
    links.new(seen, share.inputs[1])
    links.new(share.outputs[0], mix.inputs[0])
    links.new(nodes.new("ShaderNodeBsdfTransparent").outputs[0], mix.inputs[1])
    links.new(both.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], copy.node_tree.get_output_node("CYCLES").inputs["Surface"])
    return copy


def has_picture(socket):
    """Whether a picture is behind an input."""
    return any(link.from_node.type == "TEX_IMAGE" or any(map(has_picture, link.from_node.inputs))
               for link in socket.links)


def plain_colour(socket):
    """The colour of an input without a picture. The importer multiplies it with the corner colours in a node."""
    while socket.links:
        socket = next((entry for entry in socket.links[0].from_node.inputs if entry.type == "RGBA" and not entry.links),
                      None)
        if socket is None:
            return 1.0, 1.0, 1.0
    return tuple(socket.default_value[:3])


def brightness(colour):
    return 0.2126 * colour[0] + 0.7152 * colour[1] + 0.0722 * colour[2]


def strip_material(material):
    """Leave only colour and alpha. Returns (whether the glow is the colour now, the faint glow to add to the baked
    light or None, whether a glow picture was lost)."""
    shader = principled(material)
    nodes, links = material.node_tree.nodes, material.node_tree.links
    plain = nodes.new("ShaderNodeBsdfPrincipled")
    plain.inputs["Metallic"].default_value, plain.inputs["Roughness"].default_value = 0, 1
    copy_input(material, shader.inputs["Alpha"], plain.inputs["Alpha"])
    emission, strength = shader.inputs["Emission Color"], shader.inputs["Emission Strength"].default_value
    lost = bool(emission.links) and strength > 0
    glow = [0, 0, 0] if lost else [value * strength for value in emission.default_value[:3]]
    textured, colour = has_picture(shader.inputs["Base Color"]), plain_colour(shader.inputs["Base Color"])
    glows, added = False, None
    if max(glow) > 0:
        glows = not textured and brightness(glow) >= brightness(colour) - 1e-6
        # the corner colour is multiplied with the surface colour, so a plain one is divided out
        added = None if glows else glow if textured else [one / max(other, 1e-3) for one, other in zip(glow, colour)]
    if glows:
        over = max(*glow, 1)  # all three are scaled down together, which keeps the hue
        plain.inputs["Base Color"].default_value = (*(value / over for value in glow), 1)
    else:
        copy_input(material, shader.inputs["Base Color"], plain.inputs["Base Color"])
    links.new(plain.outputs[0], material.node_tree.get_output_node("CYCLES").inputs["Surface"])
    nodes.remove(shader)
    for node in [node for node in nodes if node.type == "GROUP"]:  # the importer's node for occlusion
        nodes.remove(node)
    return glows, added, lost


def corner_colours(mesh, attribute):
    """A colour attribute as one linear RGBA row per corner."""
    import numpy

    rows = numpy.empty(len(attribute.data) * 4, "f")
    attribute.data.foreach_get("color", rows)
    rows = rows.reshape(-1, 4)
    if attribute.domain == "POINT":
        corners = numpy.empty(len(mesh.loops), "i")
        mesh.loops.foreach_get("vertex_index", corners)
        rows = rows[corners]
    return rows


class Solids:
    """What can hide a point, as trees for rays in the world. Made before the edges are split. Cut-out, clear and
    unlit materials hide nothing."""

    def __init__(self, objects):
        from mathutils.bvhtree import BVHTree

        self.parts, points, triangles, glowing = [], [], [], ([], [], [])
        for obj in objects:
            place, first, own = obj.matrix_world, len(points), []
            corners = [place @ vertex.co for vertex in obj.data.vertices]
            turned = place.determinant() < 0  # a mirrored object has its faces the other way round
            for polygon in obj.data.polygons:
                shader = principled(obj.data.materials[min(polygon.material_index, len(obj.data.materials) - 1)])
                if shader and not shader.inputs["Alpha"].links and shader.inputs["Alpha"].default_value == 1:
                    face = list(polygon.vertices)
                    own.append(face[::-1] if turned else face)
                    if strong_glow(shader):
                        glowing[1].append([first + index for index in own[-1]])
                        glowing[2].append(obj)
            if not own:
                continue
            points += corners
            triangles += [[first + index for index in face] for face in own]
            low, high = ([side(corner[axis] for corner in corners) for axis in range(3)] for side in (min, max))
            self.parts.append((obj, low, high, BVHTree.FromPolygons(corners, own)))
        self.all = BVHTree.FromPolygons(points, triangles) if triangles else None
        self.glowing = BVHTree.FromPolygons(points, glowing[1]) if glowing[1] else None
        self.glow_owners = glowing[2]

    def near(self, low, high):
        """The solids whose bounds meet a box."""
        return [part for part in self.parts
                if all(part[1][axis] <= high[axis] and part[2][axis] >= low[axis] for axis in range(3))]


def same_file(one, other):
    """Whether two names are one file. A disk may ignore the case of names, so the names alone do not say it."""
    return os.path.realpath(one) == os.path.realpath(other) or (
        os.path.exists(one) and os.path.exists(other) and os.path.samefile(one, other))


def strong_glow(shader):
    emission, strength = shader.inputs["Emission Color"], shader.inputs["Emission Strength"].default_value
    return strength > 0 and (bool(emission.links) or brightness(emission.default_value) * strength >= 0.3)


def depth(point, parts):
    """How many closed solids a point is in, at least; below 0 in one whose faces look inwards, such as a room.

    Along a ray each face seen from behind is a way out of a solid, and each seen from the front a way in.
    """
    from mathutils import Vector

    deepest = 0
    for _, low, high, tree in parts:
        if not all(low[axis] < point[axis] < high[axis] for axis in range(3)):
            continue
        votes = []
        for ray in ((0.31, 0.17, 0.94), (-0.52, 0.81, 0.27), (0.44, -0.63, -0.64)):  # no wall looks that way
            ray, start, count = Vector(ray).normalized(), point, 0
            for _ in range(64):
                place, face, _, _ = tree.ray_cast(start, ray)
                if place is None:
                    break
                count += 1 if face.dot(ray) > 0 else -1
                start = place + ray * 1e-4
            votes.append(count)
        middle = sorted(votes)[1]
        if abs(middle) > abs(deepest):
            deepest = middle
    return deepest


def under_ground(point, normal, tree):
    """Whether a point is below a ground that is a single sheet: its back is right above, and nothing is below.

    The rays lean away from the surface that the point is on."""
    from mathutils import Vector

    for x, y in ((0.03, 0.02), (-0.04, 0.01), (0.01, -0.03)):
        x, y = x + 0.1 * normal.x, y + 0.1 * normal.y
        up, down = Vector((x, y, 1)).normalized(), Vector((x, y, -1)).normalized()
        face = tree.ray_cast(point, up, 2)[1]
        if face is None or face.dot(up) <= 0 or tree.ray_cast(point, down)[1] is not None:
            return False
    return True


def sides(normal):
    """Two directions along a surface, at right angles."""
    side = normal.orthogonal().normalized()
    return side, normal.cross(side)


def hidden_points(points, normals, light, solids, owner, reach):
    """Which points no one sees, so that their light says nothing about what one sees beside them.

    Something lies on them, they are inside a solid or under the ground, or on the very edge of such a place, where
    they are half dark by chance. Points so close to a strong glow that one triangle cannot show how fast its light
    falls off count too. That a point sees no sky hides nothing: it may be in a room.
    """
    from mathutils import Vector

    if solids.all is None or not len(points):
        return [False] * len(points)
    margin = EDGE * 2
    parts = solids.near(points.min(axis=0) - margin, points.max(axis=0) + margin)
    found = []
    for place, normal, brightest in zip(points.tolist(), normals.tolist(), light.max(axis=1).tolist()):
        normal = Vector(normal)
        start = Vector(place) + normal * 0.002
        if solids.glowing:
            _, _, index, _ = solids.glowing.find_nearest(start, reach)
            if index is not None and solids.glow_owners[index] is not owner:
                found.append(True)
                continue
        inside = depth(start, parts)
        hidden = (solids.all.ray_cast(start, normal, COVER)[0] is not None or under_ground(start, normal, solids.all)
                  or (inside != 0 and brightest < 0.01))
        if not hidden:
            for one in sides(normal):
                for side in (one, -one):
                    beside = start + side * EDGE
                    if (solids.all.ray_cast(beside, normal, COVER)[0] is not None
                            or under_ground(beside, normal, solids.all) or (inside == 0 and depth(beside, parts) > 0)):
                        hidden = True
                        break
                if hidden:
                    break
        found.append(hidden)
    return found


def smooth(values, error, known, edges):
    """Average neighbours that differ by no more than their noise. The edges of shadows differ by more, and stay."""
    import numpy

    one, other = numpy.concatenate((edges, edges[:, ::-1])).T
    both = known[one] & known[other]
    one, other = one[both], other[both]
    for _ in range(2):
        alike = (numpy.abs(values[one] - values[other]).max(axis=1)
                 <= 2 * numpy.sqrt(error[one] ** 2 + error[other] ** 2))
        source, target = one[alike], other[alike]
        counts = 1 + numpy.bincount(target, minlength=len(values))
        squares = error ** 2 + numpy.bincount(target, error[source] ** 2, minlength=len(values))
        for channel in range(3):
            total = numpy.bincount(target, values[source, channel], minlength=len(values))
            values[:, channel] = (values[:, channel] + total) / counts
        error = numpy.sqrt(squares) / counts


def spread(values, known, edges):
    """Give the points that are not known the mean of their known neighbours, ring by ring, along the edges."""
    import numpy

    one, other = numpy.concatenate((edges, edges[:, ::-1])).T
    known = known.copy()
    while True:
        useful = known[one] & ~known[other]
        if not useful.any():
            return
        source, target = one[useful], other[useful]
        counts = numpy.bincount(target, minlength=len(known))
        reached = counts > 0
        for channel in range(3):
            total = numpy.bincount(target, values[source, channel], minlength=len(known))
            values[reached, channel] = total[reached] / counts[reached]
        known |= reached


class Surface:
    """The points of one split mesh that get light, in the world: one per place and side of an edge."""

    def __init__(self, obj):
        import numpy

        mesh, place = obj.data, numpy.array(obj.matrix_world)
        self.obj = obj
        corners = numpy.empty(len(mesh.loops), "i")
        mesh.loops.foreach_get("vertex_index", corners)
        normals = numpy.empty(len(mesh.loops) * 3, "f")
        mesh.corner_normals.foreach_get("vector", normals)
        normals = normals.reshape(-1, 3)
        keys = numpy.column_stack((corners, numpy.rint(normals * 100).astype("i")))
        _, first, group = numpy.unique(keys, axis=0, return_index=True, return_inverse=True)
        self.group = group.ravel()  # the point of each corner
        where = numpy.empty(len(mesh.vertices) * 3, "f")
        mesh.vertices.foreach_get("co", where)
        self.points = where.reshape(-1, 3)[corners[first]] @ place[:3, :3].T + place[:3, 3]
        turned = normals[first] @ numpy.array(obj.matrix_world.to_3x3().inverted_safe())
        self.normals = turned / numpy.maximum(numpy.linalg.norm(turned, axis=1, keepdims=True), 1e-9)
        self.mirrored = obj.matrix_world.determinant() < 0
        used = numpy.empty(len(mesh.polygons), "i")
        mesh.polygons.foreach_get("material_index", used)
        self.used = numpy.minimum(used, len(mesh.materials) - 1)  # the material of each triangle


def covering(triangles, wanted):
    """Which triangles to bake so that each wanted point is in one, with few points twice."""
    import numpy

    taken, covered = numpy.zeros(len(triangles), bool), bytearray((~wanted).tobytes())
    useful = numpy.flatnonzero(wanted[triangles].any(axis=1))
    for new in (3, 2, 1):
        for index, (a, b, c) in zip(useful.tolist(), triangles[useful].tolist()):
            if 3 - covered[a] - covered[b] - covered[c] >= new:
                taken[index] = covered[a] = covered[b] = covered[c] = True
    return taken


def joined(surfaces, stand_ins):
    """(triangles, a function that makes a mesh of some of them) of all surfaces, with one vertex per point.

    Blender sets a bake up again for every object, and it samples every corner of the baked one on its own. So all
    surfaces are one mesh, and only some triangles of it are baked.
    """
    import bpy
    import numpy

    points = numpy.concatenate([surface.points for surface in surfaces]).astype("f")
    normals = numpy.concatenate([surface.normals for surface in surfaces])
    corners = sum(len(surface.group) for surface in surfaces)
    vertices, used = numpy.empty(corners, "i"), numpy.empty(corners // 3, "i")
    materials, layers, colours = [], {}, None
    vertex = corner = 0
    for surface in surfaces:
        mesh, count = surface.obj.data, len(surface.group)
        order = numpy.arange(count)
        if surface.mirrored:  # its faces would look the other way
            order = order.reshape(-1, 3)[:, ::-1].ravel()
        part = slice(corner, corner + count)
        vertices[part] = surface.group[order] + vertex
        slots = []
        for material in mesh.materials:
            if material not in materials:
                materials.append(material)
            slots.append(materials.index(material))
        used[corner // 3:(corner + count) // 3] = numpy.array(slots)[surface.used]
        for layer in mesh.uv_layers:
            rows = numpy.empty(count * 2, "f")
            layer.uv.foreach_get("vector", rows)
            layers.setdefault(layer.name, numpy.zeros((corners, 2), "f"))[part] = rows.reshape(-1, 2)[order]
        before = mesh.color_attributes.get("Color")
        if before is not None:
            colours = numpy.ones((corners, 4), "f") if colours is None else colours
            colours[part] = corner_colours(mesh, before)[order]
        vertex, corner = vertex + len(surface.points), corner + count

    def make(faces):
        mesh, mine = bpy.data.meshes.new("part"), numpy.repeat(faces, 3)
        mesh.vertices.add(len(points))
        mesh.vertices.foreach_set("co", points.ravel())
        mesh.loops.add(int(mine.sum()))
        mesh.loops.foreach_set("vertex_index", vertices[mine])
        mesh.polygons.add(int(faces.sum()))
        mesh.polygons.foreach_set("loop_start", numpy.arange(0, int(mine.sum()), 3, "i"))
        for material in materials:
            mesh.materials.append(stand_ins[material])
        mesh.polygons.foreach_set("material_index", used[faces])
        for layer, rows in layers.items():
            mesh.uv_layers.new(name=layer).uv.foreach_set("vector", rows[mine].ravel())
        if colours is not None:
            mesh.color_attributes.new("Color", "FLOAT_COLOR", "CORNER").data.foreach_set("color", colours[mine].ravel())
        mesh.update(calc_edges=True)
        mesh.normals_split_custom_set_from_vertices(normals.tolist())
        mesh.color_attributes.active_color = mesh.color_attributes.new("Light", "FLOAT_COLOR", "POINT")
        return mesh

    return vertices.reshape(-1, 3), make


def bake_points(surfaces, stand_ins):
    """(light, error) of every point for each surface. Passes go on over the points whose light is not even yet."""
    import bpy
    import numpy

    scene = bpy.context.scene
    triangles, make = joined(surfaces, stand_ins)
    level, rest = (bpy.data.objects.new(name, bpy.data.meshes.new(name)) for name in ("baked", "rest"))
    for obj in (level, rest):
        scene.collection.objects.link(obj)
    for obj in scene.objects:
        obj.select_set(obj is level)
    for surface in surfaces:
        surface.obj.hide_render = True
    bpy.context.view_layer.objects.active = level
    scene.cycles.samples, scene.cycles.use_adaptive_sampling = PASS_SAMPLES, False

    size = sum(len(surface.points) for surface in surfaces)
    total, squares, counts = numpy.zeros((size, 3)), numpy.zeros((size, 3)), numpy.zeros(size)
    rows = numpy.empty(size * 4, "f")
    noisy, full, work, started, told = numpy.ones(size, bool), 0, 0, time.monotonic(), 0
    for number in range(1, MOST_PASSES + 1):
        if number == 1 or (number > 4 and number % 4 == 1):  # the meshes change only when enough points are done
            faces = covering(triangles, noisy)
            baked = numpy.unique(triangles[faces])
            old = level.data, rest.data
            level.data, rest.data = make(faces), make(~faces)
            for mesh in old:
                bpy.data.meshes.remove(mesh)
            full = full or faces.sum()
        scene.cycles.seed = number
        bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT", "INDIRECT"}, target="VERTEX_COLORS")
        level.data.color_attributes["Light"].data.foreach_get("color", rows)
        light = rows.reshape(-1, 4)[baked, :3].astype("d")
        total[baked] += light
        squares[baked] += light * light
        counts[baked] += 1
        work += faces.sum() / full
        taken = time.monotonic() - started
        if told or taken / work * MOST_WORK > 45:
            if not told:
                print(f"baking {size:,} points: up to {taken / work * MOST_WORK / 60 + 0.1:.1f} minutes", flush=True)
            elif taken - told > 10:
                print(f"{taken:.0f} s, {noisy.mean():.0%} of the points are not done yet", flush=True)
            if not told or taken - told > 10:
                told = taken
        if number >= 4 and number % 4 == 0:
            mean = total / counts[:, None]
            spare = numpy.maximum(squares / counts[:, None] - mean * mean, 0) / (counts[:, None] - 1)
            error = numpy.sqrt(spare).max(axis=1)
            noisy = error > NOISE * numpy.maximum(mean.max(axis=1), 0.05)
            if not noisy.any() or work >= MOST_WORK:
                break
    for obj in (level, rest):
        bpy.data.objects.remove(obj)
    ends = numpy.cumsum([len(surface.points) for surface in surfaces])[:-1]
    return list(zip(numpy.split(mean.astype("f"), ends), numpy.split(error.astype("f"), ends)))


def store_light(surface, light, error, hidden, glowing, faint, bare):
    """Multiply the baked light with the colours that were there, as the only colour attribute, `Color`.

    Glowing materials get plain white, `faint` ones their glow on top, and `bare` ones (unlit before) keep what
    they had. Where a channel is over 1, all three are scaled down together, which keeps the hue.
    Returns (the visible points over 1, how many visible points took light).
    """
    import numpy

    mesh, group = surface.obj.data, surface.group
    triangles = group.reshape(-1, 3)
    edges = numpy.concatenate((triangles[:, :2], triangles[:, 1:], triangles[:, ::2]))
    smooth(light, error, ~hidden, edges)
    spread(light, ~hidden, edges)
    light = numpy.column_stack((light[group], numpy.ones(len(group), "f")))
    before = mesh.color_attributes.get("Color")
    before = numpy.ones_like(light) if before is None else corner_colours(mesh, before)
    used = numpy.repeat(surface.used, 3)
    glows = numpy.array([material in glowing for material in mesh.materials])[used]
    was_unlit = numpy.array([material in bare for material in mesh.materials])[used]
    light[glows | was_unlit] = 1
    before[glows, :3] = 1
    light *= before
    takes = ~(glows | was_unlit) & ~hidden[group]
    over = takes & (light[:, :3] > 1).any(axis=1)
    light[:, :3] += numpy.array([faint.get(material, (0, 0, 0)) for material in mesh.materials], "f")[used]
    light[:, :3] /= numpy.maximum(light[:, :3].max(axis=1, keepdims=True), 1)
    for attribute in list(mesh.color_attributes):
        mesh.color_attributes.remove(attribute)
    stored = mesh.color_attributes.new("Color", "FLOAT_COLOR", "CORNER")
    stored.data.foreach_set("color", numpy.clip(light, 0, 1).astype("f").ravel())
    mesh.color_attributes.active_color = stored
    mesh.color_attributes.render_color_index = 0
    return numpy.unique(group[over]), len(numpy.unique(group[takes]))


def too_bright(look, places, solids):
    """The field to lower: of the light that gives most, at most of the (point, normal) pairs."""
    from mathutils import Vector

    sun, sky, lamps = look["sun"], look["sky"], look.get("lamps", [])
    towards = Vector(towards_sun(sun["azimuth"], sun["height"]))
    found = collections.Counter()
    for point, normal in places:
        point, normal = Vector(point), Vector(normal)
        start = point + normal * 0.002

        def reaches(ray, far):
            return solids.all is None or solids.all.ray_cast(start, ray, far)[0] is None

        given = {"sky.strength": max(linear(sky["color"])) * sky["strength"] * reaches(normal, 1e6),
                 "sun.strength": max(linear(sun["color"])) * sun["strength"] / math.pi
                 * max(0, normal.dot(towards)) * reaches(towards, 1e6)}
        for index, lamp in enumerate(lamps):
            way = Vector(to_blender(lamp["at"])) - start
            far = max(way.length, 0.01)
            given[f"lamps[{index}].strength ({lamp['name']})"] = (
                max(linear(lamp["color"])) * lamp["strength"] * max(0, normal.dot(way) / far)
                / (4 * math.pi ** 2 * far * far) * reaches(way / far, far))
        best = max(given, key=given.get)
        if given[best] > 0:
            found[best] += 1
    return found.most_common(1)[0][0] if found else too_strong(look)


def warn_of_buried_lamps(look, solids):
    for lamp in look.get("lamps", []):
        place = to_blender(lamp["at"])
        for part in solids.parts:
            from mathutils import Vector

            if depth(Vector(place), [part]) > 0:
                print(f"WARNING: the lamp {lamp['name']} is inside the mesh {part[0].name}, which keeps its light in. "
                      "Move it out, beside the mesh.")


def bake(args, look, source):
    import bpy
    import numpy

    lit, colliders, dropped = load(args.scene)
    for obj in lit:  # every copy of a mesh stands in other light
        if obj.data.users > 1:
            obj.data = obj.data.copy()
    shared = {material for obj in lit for material in obj.data.materials}
    for obj in colliders:  # their materials stay as they are
        if obj.type == "MESH":
            for index, material in enumerate(obj.data.materials):
                if material in shared:
                    obj.data.materials[index] = material.copy()
    if dropped:
        print(f"left out, a lower level of detail: {', '.join(sorted(obj.name for obj in dropped))}")
        for obj in colliders:
            if obj.parent in dropped:
                place = obj.matrix_world.copy()
                obj.parent = None
                obj.matrix_world = place
        for obj in dropped:
            bpy.data.objects.remove(obj)

    bpy.context.view_layer.update()
    bare = {material for material in shared if principled(material) is None}
    baked_before = bare == shared and all(obj.data.color_attributes.get("Color") for obj in lit)
    before = sum(len(obj.data.polygons) for obj in lit)
    takes_light = [obj for obj in lit if not bare.issuperset(obj.data.materials)]
    if sum(least_triangles(obj, args.detail) for obj in takes_light) > MOST_TRIANGLES:
        too_many(args.detail)
    solids = Solids(lit)
    warn_of_buried_lamps(look, solids)
    after = before - sum(len(obj.data.polygons) for obj in takes_light)
    for obj in takes_light:
        split_edges(obj, args.detail, MOST_TRIANGLES - after)
        after += len(obj.data.polygons)

    surfaces = [Surface(obj) for obj in lit]
    if takes_light:
        lights = light_scene(look)
        baked = bake_points(surfaces, {material: stand_in(material) for material in shared})
        for light in lights:
            bpy.data.objects.remove(light)
    else:
        baked = [(numpy.ones_like(surface.points, "f"), numpy.zeros(len(surface.points), "f")) for surface in surfaces]

    glowing, faint, lost = set(), {}, []
    for material in shared - bare:
        glows, added, picture = strip_material(material)
        if glows:
            glowing.add(material)
        if added:
            faint[material] = added
        if picture:
            lost.append(material.name)
    bright, counted = [], 0
    for surface, (light, error) in zip(surfaces, baked):
        hidden = numpy.array(hidden_points(surface.points, surface.normals, light, solids, surface.obj,
                                           min(args.detail / 2, 0.25)), bool)
        over, taking = store_light(surface, light, error, hidden, glowing, faint, bare)
        bright += [(surface.points[index], surface.normals[index]) for index in over]
        counted += taking

    write_checked(args.out, source)
    print(f"{args.out}: {before:,} triangles before, {after:,} after (--detail {args.detail:g})")
    if lost:
        print(f"lost their glow, because it is a picture: {', '.join(sorted(lost))}")
    if baked_before:
        print(f"{os.path.basename(args.scene)} is baked already and keeps its old light. To change it, bake the level "
              "from before its bake.")
    elif bare:
        print(f"unlit before, kept without baked light: {', '.join(sorted(material.name for material in bare))}")
    if len(bright) > CUT_SHARE * counted:
        field = too_bright(look, bright[::len(bright) // 500 + 1], solids)
        print(f"{len(bright) / counted:.0%} of the points that one can see are brighter than 1 and were cut. "
              f"Lower {field} in the look and bake again.")


def write_checked(out, source):
    """Export the scene beside `out`, finish and read it back, and only then put it in place."""
    import bpy

    folder = os.path.dirname(os.path.abspath(out))
    os.makedirs(folder, exist_ok=True)
    temporary = tempfile.mkdtemp(prefix=".look-", dir=folder)
    try:
        path = os.path.join(temporary, "baked.glb")
        bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", export_vertex_color="ACTIVE",
                                  export_all_vertex_colors=False, export_animations=False, export_lights=True,
                                  export_cameras=True, export_extras=True)
        document, rest = read_glb(path)
        drop_lights(document)
        make_unlit(document)
        write_glb(path, document, rest)
        wrong = faults(read_glb(path)[0], source)
        if wrong:
            fail(f"the baked file is not right, so {out} was not written: {'; '.join(wrong)}.")
        os.replace(path, out)
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def main(argv):
    args = parse_args(argv)
    try:
        source = read_glb(args.scene)[0]
    except (OSError, ValueError) as error:
        fail(f"cannot read {args.scene}: {error}")
    with open(args.look, encoding="utf-8-sig") as stream:
        look = json.load(stream)
    args.scene = os.path.abspath(args.scene)
    if args.verb == "shot":
        args.out_dir = os.path.abspath(args.out_dir)
        shot(args, look)
        return
    moving = moving_meshes(source)
    if moving:
        fail(f"these meshes move, so their light cannot be baked: {', '.join(moving)}. Leave them out of the level, "
             "and light them in the engine with the numbers of the look.")
    if same_file(args.out, args.scene):
        fail(f"--out {args.out} is the level itself. Give another name, so that the level can be baked again.")
    bake(args, look, source)


if __name__ == "__main__":
    main(sys.argv)
