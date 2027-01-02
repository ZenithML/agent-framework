"""The numbers of a clip: `game_art.py motion` reads a rigged GLB and measures how its bones move.

Standard library only. game_art.py reads the file and hands over the JSON document and the binary
chunk; nothing here opens a file. Lengths are compared with the size of the skeleton, so that a mouse
and a giant get the same limits.
"""
import math
import re
import struct

RATE = 30  # samples per second
# Shares of the skeleton's size (the longest edge of the box around its bones in the rest pose).
STILL = 0.002  # a clip in which no bone moves this far plays as a frozen pose
SEAM = 0.01    # the last pose of a loop may differ this much from the first
SINK = 0.03    # a foot bone may go this far below its height in the rest pose
NEAR = 0.012   # a foot bone this close to its rest height stands on the ground
SLIDE = 0.03   # a standing foot may drift this far from the ground under it
JUMP = 0.08    # a bone that moves this far in one sample, and hardly before and after, pops
STANCE = 5     # samples in a row that make a stand; a foot that swings past the ground is shorter
FRAME = 2.0     # a loop that ends one frame early skips no more than this many steps of the bone's own motion
CHECKS = ("still", "loop", "slide", "sink")

TOE = re.compile(r"toe|ball", re.I)
FOOT = re.compile(r"foot|ankle|paw|hoof", re.I)
NOT_A_FOOT = re.compile(r"ik|pole|ctrl|control|target|roll", re.I)
LOOP = re.compile(r"_loop$", re.I)
FORMATS = {5120: ("b", 127), 5121: ("B", 255), 5122: ("h", 32767), 5123: ("H", 65535), 5126: ("f", None)}
WIDTH = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}


def pick(items, index):
    if not isinstance(index, int) or index < 0:
        raise ValueError(f"bad index {index!r}")
    return items[index]


def accessor_rows(document, binary, index):
    """The values of an accessor as a list of tuples of floats."""
    accessor = pick(document["accessors"], index)
    if "sparse" in accessor:
        raise ValueError("its animation uses sparse accessors, which are not read")
    letter, most = FORMATS[accessor["componentType"]]
    width, count = WIDTH[accessor["type"]], accessor["count"]
    if "bufferView" not in accessor:
        return [(0.0,) * width] * count
    view = pick(document["bufferViews"], accessor["bufferView"])
    if any("meshopt" in name for name in view.get("extensions", {})):
        raise ValueError("its animation is compressed (meshopt); check the file before gltfpack compresses it")
    row = struct.Struct(f"<{width}{letter}")
    step = view.get("byteStride") or row.size
    start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    rows = [row.unpack_from(binary, start + step * number) for number in range(count)]
    if most and accessor.get("normalized"):
        rows = [tuple(max(value / most, -1.0) for value in values) for values in rows]
    return rows


# --- Poses --------------------------------------------------------------------------------------

def unit(q):
    length = math.sqrt(sum(part * part for part in q)) or 1.0
    return tuple(part / length for part in q)


def slerp(a, b, share):
    dot = sum(x * y for x, y in zip(a, b))
    if dot < 0:
        b, dot = tuple(-part for part in b), -dot
    if dot > 0.9995:
        return unit(tuple(x + (y - x) * share for x, y in zip(a, b)))
    angle = math.acos(min(dot, 1.0))
    left, right = math.sin((1 - share) * angle), math.sin(share * angle)
    return unit(tuple((x * left + y * right) / math.sin(angle) for x, y in zip(a, b)))


def matrix_of(move, turn, scale):
    """A 3x4 matrix, by rows."""
    x, y, z, w = unit(turn)
    a, b, c = scale
    return ((a * (1 - 2 * (y * y + z * z)), b * 2 * (x * y - z * w), c * 2 * (x * z + y * w), move[0]),
            (a * 2 * (x * y + z * w), b * (1 - 2 * (x * x + z * z)), c * 2 * (y * z - x * w), move[1]),
            (a * 2 * (x * z - y * w), b * 2 * (y * z + x * w), c * (1 - 2 * (x * x + y * y)), move[2]))


def times(one, other):
    return tuple(tuple(sum(row[k] * other[k][column] for k in range(3)) + (row[3] if column == 3 else 0.0)
                       for column in range(4)) for row in one)


class Track:
    """One animated property of one node."""

    def __init__(self, document, binary, sampler, path):
        self.keys = [row[0] for row in accessor_rows(document, binary, sampler["input"])]
        self.rows = accessor_rows(document, binary, sampler["output"])
        self.way = sampler.get("interpolation", "LINEAR")
        self.turns = path == "rotation"
        if not self.keys or len(self.rows) != len(self.keys) * (3 if self.way == "CUBICSPLINE" else 1):
            raise ValueError("an animation track has no keys, or not one value for each key")

    def value(self, number):
        return self.rows[number * 3 + 1] if self.way == "CUBICSPLINE" else self.rows[number]

    def at(self, moment):
        keys = self.keys
        if moment <= keys[0]:
            return self.value(0)
        if moment >= keys[-1]:
            return self.value(len(keys) - 1)
        low, high = 0, len(keys) - 1
        while high - low > 1:
            middle = (low + high) // 2
            low, high = (middle, high) if keys[middle] <= moment else (low, middle)
        gap = keys[high] - keys[low]
        share = (moment - keys[low]) / gap if gap else 0.0
        a, b = self.value(low), self.value(high)
        if self.way == "STEP":
            return a
        if self.way == "CUBICSPLINE":
            leave, arrive = self.rows[low * 3 + 2], self.rows[high * 3]
            s, t = share, share * share
            c = t * s
            return tuple((2 * c - 3 * t + 1) * p + gap * (c - 2 * t + s) * m + (3 * t - 2 * c) * q + gap * (c - t) * n
                         for p, m, q, n in zip(a, leave, b, arrive))
        return slerp(a, b, share) if self.turns else tuple(x + (y - x) * share for x, y in zip(a, b))


class Skeleton:
    def __init__(self, document):
        self.nodes = document.get("nodes", [])
        self.parents = {child: index for index, node in enumerate(self.nodes) for child in node.get("children", [])}
        joints = {joint for skin in document.get("skins", []) for joint in skin["joints"]}
        for joint in joints:
            pick(self.nodes, joint)
        self.joints = sorted(joints)
        self.order, placed = [], set()
        for joint in self.joints:  # every bone after its parents
            line, index = [], joint
            while index is not None and index not in placed:
                if index in line:
                    raise ValueError("its node tree loops")
                line.append(index)
                index = self.parents.get(index)
            self.order += reversed(line)
            placed |= set(line)

    def name(self, index):
        return self.nodes[index].get("name") or f"node {index}"

    def pose(self, tracks, moment):
        """{bone: (x, y, z)} in the world; without tracks, the rest pose."""
        world = {}
        for index in self.order:
            node = self.nodes[index]
            moved = {path: track.at(moment) for path, track in tracks.get(index, {}).items()}
            if "matrix" in node and not moved:
                m = node["matrix"]
                own = tuple(tuple(m[column * 4 + row] for column in range(4)) for row in range(3))
            else:
                own = matrix_of(moved.get("translation", node.get("translation", (0, 0, 0))),
                                moved.get("rotation", node.get("rotation", (0, 0, 0, 1))),
                                moved.get("scale", node.get("scale", (1, 1, 1))))
            parent = self.parents.get(index)
            world[index] = own if parent is None else times(world[parent], own)
        return {joint: tuple(row[3] for row in world[joint]) for joint in self.joints}

    def feet(self, names):
        """The bones that stand on the ground: those named, else toes, and ankles of legs without toes."""
        if names:
            by_name = {self.name(joint): joint for joint in self.joints}
            missing = [name for name in names if name not in by_name]
            if missing:
                raise LookupError(f"it has no bone named {', '.join(missing)}. Its bones: {', '.join(sorted(by_name))}")
            return [by_name[name] for name in names]
        joints = set(self.joints)  # in the order of the tree: a file may store a child before its parent
        named = [bone for bone in self.order if bone in joints and not NOT_A_FOOT.search(self.name(bone))]
        found = []
        for toe in (joint for joint in named if TOE.search(self.name(joint))):
            if not self.above(toe) & set(found):  # of a chain of toe bones, the first
                found.append(toe)
        over_toes = set().union(*map(self.above, found)) if found else set()
        for foot in (joint for joint in named if FOOT.search(self.name(joint))):
            if foot not in over_toes and foot not in found and not self.above(foot) & set(found):
                found.append(foot)
        return sorted(found)

    def above(self, index):
        line = set()
        while (index := self.parents.get(index)) is not None:
            line.add(index)
        return line


# --- What is measured ------------------------------------------------------------------------------

def distance(a, b):
    return math.dist(a, b)


def middle(values):
    values = sorted(values)
    half = len(values) // 2
    return values[half] if len(values) % 2 else (values[half - 1] + values[half]) / 2


def stances(heights, rest, near):
    """(first, last) of each time a foot stands, without the samples in which it lands and leaves."""
    runs, start = [], None
    for number, height in enumerate([*heights, math.inf]):
        if height <= rest + near:
            start = number if start is None else start
        elif start is not None:
            if number - start >= STANCE:
                runs.append((start + 1, number - 2))
            start = None
    return runs


def worst(pairs):
    return max(pairs, key=lambda pair: pair[0], default=(0.0, None))


def measure_clip(skeleton, tracks, rest, size, feet, loops):
    keys = [track.keys for paths in tracks.values() for track in paths.values()]
    begin, end = min(k[0] for k in keys), max(k[-1] for k in keys)
    steps = max(round((end - begin) * RATE), 1)
    gap = (end - begin) / steps
    poses = [skeleton.pose(tracks, begin + gap * number) for number in range(steps + 1)]
    first, last = poses[0], poses[-1]
    report = {"seconds": round(end - begin, 3), "loops": loops, "failures": [], "look": []}

    def fail(check, text):
        report["failures"].append({"check": check, "text": text})

    def of_feet(check, text):  # a fall or a lunge may drag a foot; a walk that plays over and over may not
        fail(check, text) if loops else report["look"].append(text)

    def when(number):
        return f"{begin + gap * number:.2f} s"

    travelled, bone = worst((distance(pose[joint], first[joint]), joint) for pose in poses for joint in first)
    if travelled < STILL * size:
        fail("still", "nothing moves: the clip is empty or was not retargeted")
        return report

    if loops:
        # The whole figure may have walked on: take out what the bones moved together, level with the ground.
        on = [middle(last[joint][axis] - first[joint][axis] for joint in first) for axis in range(3)]
        on[1] = 0.0

        def moved(joint, start, stop, share):
            return distance(stop[joint], [a + b * share for a, b in zip(start[joint], on)])

        apart = {joint: moved(joint, first, last, 1) for joint in first}
        own = {joint: FRAME * max(moved(joint, first, poses[1], 1 / steps), moved(joint, poses[-2], last, 1 / steps))
               for joint in first}
        report["seam_m"] = round(max(apart.values()), 4)
        far, bone = worst((gap_, joint) for joint, gap_ in apart.items() if gap_ > max(SEAM * size, own[joint]))
        if bone is not None:
            fail("loop", f"the last pose is not the first: {skeleton.name(bone)} is {far * 100:.1f} cm away")
        elif max(apart.values()) > SEAM * size:
            report["look"].append("the loop ends one frame early: add the first pose as its last key")

    stands = [(foot, run) for foot in feet
              for run in stances([pose[foot][1] for pose in poses], rest[foot][1], NEAR * size)]
    pace = [(0.0, 0.0)]
    if gap and stands:
        pace = [tuple((poses[n + 1][foot][axis] - poses[n][foot][axis]) / gap for axis in (0, 2))
                for foot, (start, stop) in stands for n in range(start, stop)] or pace
    ground = (middle(p[0] for p in pace), middle(p[1] for p in pace))  # how the ground passes under the feet
    report["ground_speed"] = round(math.hypot(*ground), 2)
    slides = []
    for foot, (start, stop) in stands:
        drift = [tuple(poses[n][foot][axis] - ground[at] * gap * n for at, axis in enumerate((0, 2)))
                 for n in range(start, stop + 1)]
        slides.append((max(distance(a, b) for a in drift for b in drift), (foot, start, stop)))
    far, where = worst(slides)
    if feet:
        report["slide_m"] = round(far, 4)
        report["stands"] = len(stands)
    if where and far > SLIDE * size:
        foot, start, stop = where
        of_feet("slide", f"{skeleton.name(foot)} slides {far * 100:.1f} cm while it stands, {when(start)} to {when(stop)}")

    deep, where = worst((rest[foot][1] - pose[foot][1], (foot, number)) for number, pose in enumerate(poses) for foot in feet)
    if where and deep > SINK * size:
        of_feet("sink", f"{skeleton.name(where[0])} goes {deep * 100:.1f} cm below where it stands, at {when(where[1])}")
    if feet and not stands:
        report["look"].append("no foot comes down to its standing height, so sliding was not measured")

    hops = {joint: [distance(a[joint], b[joint]) for a, b in zip(poses, poses[1:])] for joint in first}
    hop, where = worst((steps_[n], (joint, n)) for joint, steps_ in hops.items() for n in range(1, len(steps_) - 1)
                       if steps_[n] > JUMP * size and steps_[n] > 4 * max(steps_[n - 1], steps_[n + 1]))
    if where:
        report["look"].append(f"{skeleton.name(where[0])} jumps {hop * 100:.1f} cm in one frame, at {when(where[1])}")
    return report


def inspect(document, binary, clips=(), feet=(), loops=(), skip=()):
    """The report of a file. LookupError: a clip or bone that the caller named is not there."""
    skeleton = Skeleton(document)
    if not skeleton.joints:
        raise LookupError("it has no skeleton, so there is no clip to measure")
    animations = [(animation.get("name") or f"clip {number}", animation)
                  for number, animation in enumerate(document.get("animations", []))]
    names = [name for name, _ in animations]
    missing = [name for name in (*clips, *loops) if name not in names]
    if missing or not animations:
        raise LookupError(f"it has no clip {', '.join(missing)}. Its clips: {', '.join(names)}"
                          if animations else "it has no clips")
    standing = skeleton.feet(feet)
    rest = skeleton.pose({}, 0.0)
    size = max(max(p[axis] for p in rest.values()) - min(p[axis] for p in rest.values()) for axis in range(3))
    if not size:
        raise LookupError("all its bones are in one place, so nothing can be compared with its size")
    reports = []
    for name, animation in animations:
        if clips and name not in clips:
            continue
        tracks = {}
        for channel in animation.get("channels", []):
            target = channel["target"]
            if target.get("node") in skeleton.order and target["path"] in ("translation", "rotation", "scale"):
                sampler = pick(animation["samplers"], channel["sampler"])
                tracks.setdefault(target["node"], {})[target["path"]] = Track(document, binary, sampler, target["path"])
        if tracks:
            report = measure_clip(skeleton, tracks, rest, size, standing, name in loops or bool(LOOP.search(name)))
        else:
            report = {"seconds": 0.0, "loops": False, "look": [],
                      "failures": [{"check": "still", "text": "nothing moves: no bone has a track in this clip"}]}
        report["failures"] = [failure for failure in report["failures"] if failure["check"] not in skip]
        reports.append({"clip": name, **report})
    return {"size_m": round(size, 3), "feet": [skeleton.name(foot) for foot in standing], "clips": reports}
