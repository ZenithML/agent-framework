"""Render a GLB from front, side and three-quarter, to look at it without opening Blender.

    game_art.py blend render_views.py -- FILE.glb OUT_DIR [--size 768]
    game_art.py blend render_views.py -- FILE.glb OUT_DIR --clip NAME [--frames 8] [--view side]

It writes FILE-front.png, FILE-side.png and FILE-three_quarter.png into OUT_DIR. With --clip it writes
FILE-NAME-01.png and so on instead: that clip at even times from its first to its last pose, all from one
camera, with the ground where the model stands in its rest pose.

Runs inside Blender 5.x or with the bpy package. Cycles on the CPU, so it needs no screen or GPU. It
shows the file as `game_art.py glb` counts it (only the lowest `_LOD<n>`, no colliders) and a rigged
file in its rest pose, unless --clip names a clip.
"""
import argparse
import math
import os
import re
import sys

LOD = re.compile(r"_LOD(\d+)(\.\d+)?$")  # a Blender copy suffix is not part of the name
COLLIDER = re.compile(r"^(COL_|UCX_)|-colonly(\.\d+)?$")

# name: (turn around the subject, height above it), in degrees. 0 looks at the face of a glTF model.
VIEWS = {"front": (0, 8), "side": (90, 8), "three_quarter": (40, 22)}
LENS, SENSOR = 70.0, 36.0
MARGIN = 1.12
SAMPLES = 32
# name: (turn from the camera, height, strength, colour); suns, so the size of the subject does not matter
LIGHTS = {"key": (-40, 45, 3.0, (1.0, 0.96, 0.91)),
          "fill": (55, 15, 1.0, (0.9, 0.94, 1.0)),
          "rim": (160, 35, 2.5, (1.0, 1.0, 1.0))}


def fail(message):
    print(f"render_views: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def parse_args(argv):
    """The arguments after `--`; Blender puts its own before it."""
    parser = argparse.ArgumentParser(prog="render_views.py")
    parser.add_argument("file", help="the GLB to look at")
    parser.add_argument("out_dir", help="where FILE-front.png, FILE-side.png and FILE-three_quarter.png go")
    parser.add_argument("--size", type=positive, default=768, help="edge of each picture in pixels")
    parser.add_argument("--clip", help="show this clip of the file instead of the rest pose")
    parser.add_argument("--frames", type=positive, default=8, help="pictures of the clip, first and last pose included")
    parser.add_argument("--view", choices=list(VIEWS), default="side", help="where the camera of a clip stands")
    return parser.parse_args(argv[argv.index("--") + 1:] if "--" in argv else argv[1:])


def left_out(parents):
    """The names not to show, from {name: parent name or None}. Children go with their parent."""
    levels = [int(found.group(1)) for found in map(LOD.search, parents) if found]
    lowest = min(levels, default=0)

    def own(name):
        found = LOD.search(name)
        return bool(COLLIDER.search(name) or (found and int(found.group(1)) > lowest))

    def hidden(name):
        while name is not None:
            if own(name):
                return True
            name = parents.get(name)
        return False

    return {name for name in parents if hidden(name)}


def moments(start, end, count):
    """`count` even times from start to end, both included."""
    return [start + (end - start) * number / max(count - 1, 1) for number in range(count)]


def file_part(name):
    """A clip's name as a part of a file name."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_.") or "clip"


def camera_distance(points, half_width):
    """How far back the camera stands so that every point is in the picture. A point is (right, up,
    away from the camera) from the centre aimed at; half_width is the tangent of half the view."""
    return max(max(abs(right), abs(up)) / half_width - away for right, up, away in points)


# --- bpy from here on -------------------------------------------------------------------------

def load(path):
    """Import the file into an empty scene and return the mesh objects to show."""
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    try:
        bpy.ops.import_scene.gltf(filepath=path)
    except RuntimeError as error:
        fail(f"cannot import {path}: {str(error).strip()}")
    objects = list(bpy.context.scene.objects)
    hidden = left_out({obj.name: obj.parent.name if obj.parent else None for obj in objects})
    shapes = set()  # the importer's bone widgets are meshes too, and not part of the model
    for obj in objects:
        if obj.type == "ARMATURE":
            obj.data.pose_position = "REST"
            shapes |= {bone.custom_shape for bone in obj.pose.bones if bone.custom_shape}
    shown = []
    for obj in objects:
        if obj.name in hidden or obj in shapes:
            obj.hide_render = True
        elif obj.type == "MESH" and obj.data.polygons:
            shown.append(obj)
    if not shown:
        fail(f"{path} has no mesh to render.")
    return shown


def play(clip):
    """Pose every object as `clip` says, and return its first and last frame.

    The importer puts each clip on a muted NLA track of its name, on every object that the clip moves."""
    import bpy

    names, spans = set(), []
    for obj in bpy.context.scene.objects:
        if obj.type == "ARMATURE":
            obj.data.pose_position = "POSE"
        if not obj.animation_data:
            continue
        obj.animation_data.action = None
        for track in obj.animation_data.nla_tracks:
            names.add(track.name)
            track.is_solo = False
            track.mute = track.name != clip
            if not track.mute:
                spans += [(strip.frame_start, strip.frame_end) for strip in track.strips]
    if not spans:
        fail(f"there is no clip {clip}. The clips: {', '.join(sorted(names)) or 'none'}")
    return min(start for start, _ in spans), max(end for _, end in spans)


def go_to(moment):
    import bpy

    bpy.context.scene.frame_set(math.floor(moment), subframe=moment - math.floor(moment))


def world_points(objects):
    import bpy

    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    points = []
    for obj in objects:
        evaluated = obj.evaluated_get(graph)
        mesh = evaluated.to_mesh()
        points += [evaluated.matrix_world @ vertex.co for vertex in mesh.vertices]
        evaluated.to_mesh_clear()
    return points


def direction(turn, height):
    """From the subject towards something `turn` degrees round it (0 is the front, -Y) and `height` up."""
    from mathutils import Vector

    turn, height = math.radians(turn), math.radians(height)
    return Vector((math.sin(turn) * math.cos(height), -math.cos(turn) * math.cos(height), math.sin(height)))


def can_denoise():
    """Whether this build of Cycles has a denoiser; a build without one fails to render with it on."""
    try:
        import _cycles
    except ImportError:
        return False
    return bool(getattr(_cycles, "with_openimagedenoise", False))


def studio_scene(floor, extent, size):
    """The render settings, a grey surrounding, the ground, the lights and the camera."""
    import bpy

    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = can_denoise()
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    world = bpy.data.worlds.new("surrounding")
    scene.world = world
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    # Metal shows what surrounds it, so reflections get a bright room and the camera a dark backdrop.
    room, backdrop = nodes["Background"], nodes.new("ShaderNodeBackground")
    room.inputs["Color"].default_value = (0.85, 0.87, 0.9, 1.0)
    backdrop.inputs["Color"].default_value = (0.035, 0.04, 0.05, 1.0)
    ray, mix = nodes.new("ShaderNodeLightPath"), nodes.new("ShaderNodeMixShader")
    links.new(ray.outputs["Is Camera Ray"], mix.inputs["Fac"])
    links.new(room.outputs["Background"], mix.inputs[1])
    links.new(backdrop.outputs["Background"], mix.inputs[2])
    links.new(mix.outputs["Shader"], nodes["World Output"].inputs["Surface"])

    ground_material = bpy.data.materials.new("ground")
    ground_material.use_nodes = True
    shader = ground_material.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (0.022, 0.022, 0.026, 1.0)
    shader.inputs["Roughness"].default_value = 0.9
    shader.inputs["Specular IOR Level"].default_value = 0.0  # else the bright room greys the floor
    edge = extent * 200
    mesh = bpy.data.meshes.new("ground")
    mesh.from_pydata([(-edge, -edge, floor), (edge, -edge, floor), (edge, edge, floor), (-edge, edge, floor)],
                     [], [(0, 1, 2, 3)])
    mesh.materials.append(ground_material)
    scene.collection.objects.link(bpy.data.objects.new("ground", mesh))

    lights = {}
    for name, (_, _, strength, colour) in LIGHTS.items():
        data = bpy.data.lights.new(name, "SUN")
        data.energy, data.color, data.angle = strength, colour, math.radians(20)
        lights[name] = bpy.data.objects.new(name, data)
        scene.collection.objects.link(lights[name])

    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    camera.data.lens, camera.data.sensor_width = LENS, SENSOR
    scene.collection.objects.link(camera)
    scene.camera = camera
    return camera, lights


def render(path, out_dir, size, clip=None, frames=8, view="side"):
    import bpy
    from mathutils import Vector

    shown = load(path)
    points = world_points(shown)
    floor = min(point[2] for point in points)
    times = [None]
    if clip is not None:
        times = moments(*play(clip), frames)
        points = []
        for moment in times:
            go_to(moment)
            points += world_points(shown)
    low = Vector([min(point[axis] for point in points) for axis in range(3)])
    high = Vector([max(point[axis] for point in points) for axis in range(3)])
    centre, extent = (low + high) / 2, max(max(high - low), 1e-4)
    camera, lights = studio_scene(floor - extent * 0.002, extent, size)
    os.makedirs(out_dir, exist_ok=True)
    # a contact sheet labels a picture with its file name only, so the name says which model
    stem = os.path.splitext(os.path.basename(path))[0]

    for name, (turn, height) in VIEWS.items() if clip is None else [(view, VIEWS[view])]:
        back = direction(turn, height)
        aim = (-back).to_track_quat("-Z", "Y")
        right, up = aim @ Vector((1, 0, 0)), aim @ Vector((0, 1, 0))
        offsets = [point - centre for point in points]
        distance = camera_distance([(o.dot(right), o.dot(up), -o.dot(back)) for o in offsets],
                                   SENSOR / 2 / LENS / MARGIN)
        camera.location = centre + back * distance
        camera.rotation_euler = aim.to_euler()
        camera.data.clip_start, camera.data.clip_end = distance / 100, distance + extent * 1000
        for light, (light_turn, light_height, _, _) in LIGHTS.items():
            towards = direction(turn + light_turn, light_height)
            lights[light].rotation_euler = (-towards).to_track_quat("-Z", "Y").to_euler()
        for number, moment in enumerate(times, 1):
            if moment is not None:
                go_to(moment)
                name = f"{file_part(clip)}-{number:02d}"
            picture = os.path.join(out_dir, f"{stem}-{name}.png")
            bpy.context.scene.render.filepath = picture
            bpy.ops.render.render(write_still=True)
            print(picture, flush=True)


def main(argv):
    args = parse_args(argv)
    path = os.path.abspath(args.file)
    if not os.path.isfile(path):
        fail(f"there is no file at {args.file}.")
    with open(path, "rb") as stream:
        start = stream.read(4)
    if path.lower().endswith(".glb") and start != b"glTF":
        fail(f"{args.file} is not a GLB file.")
    render(path, os.path.abspath(args.out_dir), args.size, args.clip, args.frames, args.view)


if __name__ == "__main__":
    main(sys.argv)
