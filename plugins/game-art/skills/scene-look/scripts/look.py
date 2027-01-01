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

LOD = re.compile(r"_LOD(\d+)$")
COLLIDER = re.compile(r"^(COL_|UCX_)|-colonly$")
COPY_SUFFIX = re.compile(r"\.\d{3,}$")  # Blender's `.001` on a duplicated name
UNLIT = "KHR_materials_unlit"
TRIANGLES = (4, 5, 6)  # the glTF primitive modes with a surface

SHOT_SAMPLES = 64
BAKE_SAMPLES = 512
WHITE = 0.8  # the stand-in that light is baked on, and what bounces it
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
        scene.render.filepath = picture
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
    """A white diffuse copy to bake on. It keeps the alpha, for its shadow, and the glow, which lights its neighbours."""
    copy = material.copy()
    shader = principled(copy)
    if shader is None:
        return copy
    nodes, links = copy.node_tree.nodes, copy.node_tree.links
    white = nodes.new("ShaderNodeBsdfDiffuse")
    white.inputs["Color"].default_value = (WHITE, WHITE, WHITE, 1)
    glow, both = nodes.new("ShaderNodeEmission"), nodes.new("ShaderNodeAddShader")
    copy_input(copy, shader.inputs["Emission Color"], glow.inputs["Color"])
    copy_input(copy, shader.inputs["Emission Strength"], glow.inputs["Strength"])
    links.new(white.outputs[0], both.inputs[0])
    links.new(glow.outputs[0], both.inputs[1])
    # The baked point itself is seen like a camera sees it, and has light even where the picture is clear.
    share, mix = nodes.new("ShaderNodeMath"), nodes.new("ShaderNodeMixShader")
    share.operation = "MAXIMUM"
    copy_input(copy, shader.inputs["Alpha"], share.inputs[0])
    links.new(nodes.new("ShaderNodeLightPath").outputs["Is Camera Ray"], share.inputs[1])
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
    glow = [0, 0, 0] if lost else [min(value * strength, 1) for value in emission.default_value[:3]]
    textured, colour = has_picture(shader.inputs["Base Color"]), plain_colour(shader.inputs["Base Color"])
    glows, added = False, None
    if max(glow) > 0:
        glows = not textured and brightness(glow) >= brightness(colour) - 1e-6
        # the corner colour is multiplied with the surface colour, so a plain one is divided out
        added = None if glows else glow if textured else [one / max(other, 1e-3) for one, other in zip(glow, colour)]
    if glows:
        plain.inputs["Base Color"].default_value = (*glow, 1)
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


def corner_groups(mesh):
    """The corners that meet at a point on one side of an edge, as one group: (group of each corner, a corner of
    each group, its size, the normal of each corner)."""
    import numpy

    corners = numpy.empty(len(mesh.loops), "i")
    mesh.loops.foreach_get("vertex_index", corners)
    normals = numpy.empty(len(mesh.loops) * 3, "f")
    mesh.corner_normals.foreach_get("vector", normals)
    normals = normals.reshape(-1, 3)
    keys = numpy.column_stack((corners, numpy.rint(normals * 100).astype("i")))
    _, first, group, counts = numpy.unique(keys, axis=0, return_index=True, return_inverse=True, return_counts=True)
    return group.ravel(), first, counts, normals


def solid_tree(objects):
    """What can hide a point, for rays in the world. Taken before the edges are split. Cut-out, clear and unlit
    materials hide nothing."""
    from mathutils.bvhtree import BVHTree

    points, triangles = [], []
    for obj in objects:
        first, place = len(points), obj.matrix_world
        points += [place @ vertex.co for vertex in obj.data.vertices]
        turned = place.determinant() < 0  # a mirrored object has its faces the other way round
        for polygon in obj.data.polygons:
            shader = principled(obj.data.materials[min(polygon.material_index, len(obj.data.materials) - 1)])
            if shader and not shader.inputs["Alpha"].links and shader.inputs["Alpha"].default_value == 1:
                face = [first + index for index in polygon.vertices]
                triangles.append(face[::-1] if turned else face)
    return BVHTree.FromPolygons(points, triangles) if triangles else None


def sides(normal):
    """Two directions along a surface, at right angles."""
    side = normal.orthogonal().normalized()
    return side, normal.cross(side)


def around(normal):
    """Directions from a surface: straight up first, then rings that are less and less steep."""
    side, other = sides(normal)
    yield normal
    for height in (60, 40, 25):
        height = math.radians(height)
        for step in range(8):
            turn = math.radians(step * 45 + 10)  # 10: not along the walls of a square house
            yield (normal * math.sin(height)
                   + (side * math.cos(turn) + other * math.sin(turn)) * math.cos(height)).normalized()


def enclosed(point, normal, dark, tree):
    """Whether something lies on a point, or it is inside a solid or under the ground.

    What lies within COVER straight above a point covers it. Else no ray may get out, and a point without light is
    sealed in. One with light is enclosed when all that is around it lies on it, or when it is under the ground:
    there only rays down get out, into nothing, and the others meet backs of faces, never a front.
    """
    start = point + normal * 0.002
    far = front = below = above = False
    for index, ray in enumerate(around(normal)):
        _, face, _, distance = tree.ray_cast(start, ray)
        if face is None:
            if ray.z > 0.25:  # a flatter one can leave under the edge of a small ground
                return False
            below = True
            continue
        above = above or ray.z > 0
        if distance * ray.dot(normal) <= COVER:
            if index == 0:
                return True
        elif face.dot(ray) > 0:
            far = True
        else:
            front = True
    return dark or (not front and (above if below else not far))


def is_hidden(point, normal, light, sky, tree):
    """Whether the baked light of a point says nothing about what one sees beside it."""
    if light < 0.02 * sky:  # not even the sky gets there
        return True
    if enclosed(point, normal, light < 0.01, tree):
        return True
    # A point on the very edge of what hides its neighbour is half dark by chance.
    return any(enclosed(point + side * EDGE, normal, True, tree)
               for one in sides(normal) for side in (one, -one))


def spread(values, known, edges):
    """Give the groups that are not known the mean of their known neighbours, ring by ring, along the edges."""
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


def clean_light(obj, light, sky, tree):
    """Even out the light of corners that meet, and light hidden points like the nearest visible ones.

    One value per point and side means less noise and a smaller file. A hidden point is black, and its black
    would spread over the visible part of each triangle that it belongs to.
    """
    import numpy
    from mathutils import Vector

    mesh = obj.data
    group, first, counts, normals = corner_groups(mesh)
    values = numpy.column_stack([numpy.bincount(group, light[:, channel]) / counts for channel in range(3)])
    if tree is not None:
        place, turn = obj.matrix_world, obj.matrix_world.to_3x3().inverted_safe().transposed()
        known = numpy.ones(len(first), bool)
        for index, corner in enumerate(first.tolist()):
            point = place @ mesh.vertices[mesh.loops[corner].vertex_index].co
            normal = (turn @ Vector(normals[corner])).normalized()
            known[index] = not is_hidden(point, normal, values[index].max(), sky, tree)
        triangles = group.reshape(-1, 3)  # split_edges left only triangles
        spread(values, known, numpy.concatenate((triangles[:, :2], triangles[:, 1:], triangles[:, ::2])))
    light[:, :3] = values[group]


def store_light(obj, glowing, faint, bare, sky, tree):
    """Multiply the baked light with the colours that were there, as the only colour attribute, `Color`.

    Glowing materials get plain white, `faint` ones their glow on top, and `bare` ones (unlit before) keep what
    they had.
    Returns (corners over 1, corners that took light).
    """
    import numpy

    mesh = obj.data
    light = corner_colours(mesh, mesh.color_attributes["Light"])
    light[:, 3] = 1
    clean_light(obj, light, sky, tree)
    before = mesh.color_attributes.get("Color")
    before = numpy.ones_like(light) if before is None else corner_colours(mesh, before)
    used = numpy.empty(len(mesh.polygons), "i")
    mesh.polygons.foreach_get("material_index", used)
    used = numpy.repeat(numpy.minimum(used, len(mesh.materials) - 1), 3)  # split_edges left only triangles
    glows = numpy.array([material in glowing for material in mesh.materials])[used]
    was_unlit = numpy.array([material in bare for material in mesh.materials])[used]
    light[glows | was_unlit] = 1
    before[glows, :3] = 1
    light *= before
    takes = ~(glows | was_unlit)
    over = int((light[takes, :3] > 1).any(axis=1).sum())
    light[:, :3] += numpy.array([faint.get(material, (0, 0, 0)) for material in mesh.materials], "f")[used]
    for attribute in list(mesh.color_attributes):
        mesh.color_attributes.remove(attribute)
    stored = mesh.color_attributes.new("Color", "FLOAT_COLOR", "CORNER")
    stored.data.foreach_set("color", numpy.clip(light, 0, 1).ravel())
    mesh.color_attributes.active_color = stored
    mesh.color_attributes.render_color_index = 0
    return over, int(takes.sum())


def bake(args, look, source):
    import bpy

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
    before = sum(len(obj.data.polygons) for obj in lit)
    after = 0
    if sum(least_triangles(obj, args.detail) for obj in lit) > MOST_TRIANGLES:
        too_many(args.detail)
    tree = solid_tree(lit)
    for obj in lit:
        split_edges(obj, args.detail, MOST_TRIANGLES - after)
        after += len(obj.data.polygons)

    originals = {obj: list(obj.data.materials) for obj in lit}
    stand_ins = {material: stand_in(material) for material in shared}
    for obj in bpy.context.scene.objects:
        obj.select_set(obj in originals)
    for obj in lit:
        for index, material in enumerate(originals[obj]):
            obj.data.materials[index] = stand_ins[material]
        obj.data.color_attributes.active_color = obj.data.color_attributes.new("Light", "FLOAT_COLOR", "CORNER")
    bpy.context.view_layer.objects.active = lit[0]
    lights = light_scene(look)
    bpy.context.scene.cycles.samples = BAKE_SAMPLES
    bpy.ops.object.bake(type="DIFFUSE", pass_filter={"DIRECT", "INDIRECT"}, target="VERTEX_COLORS")
    for light in lights:
        bpy.data.objects.remove(light)

    bare = {material for material in shared if principled(material) is None}
    glowing, faint, lost = set(), {}, []
    for material in shared - bare:
        glows, added, picture = strip_material(material)
        if glows:
            glowing.add(material)
        if added:
            faint[material] = added
        if picture:
            lost.append(material.name)
    sky = max(linear(look["sky"]["color"])) * look["sky"]["strength"]
    over = corners = 0
    for obj in lit:
        for index, material in enumerate(originals[obj]):
            obj.data.materials[index] = material
        cut, counted = store_light(obj, glowing, faint, bare, sky, tree)
        over, corners = over + cut, corners + counted

    write_checked(args.out, source)
    print(f"{args.out}: {before:,} triangles before, {after:,} after (--detail {args.detail:g})")
    if lost:
        print(f"lost their glow, because it is a picture: {', '.join(sorted(lost))}")
    if bare:
        print(f"unlit before, kept without baked light: {', '.join(sorted(material.name for material in bare))}")
    if over > CUT_SHARE * corners:
        print(f"{over / corners:.0%} of the corners are brighter than 1 and were cut. "
              f"Lower {too_strong(look)} in the look and bake again.")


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
    bake(args, look, source)


if __name__ == "__main__":
    main(sys.argv)
