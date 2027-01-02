"""`game_art.py motion` and `render_views.py --clip` on a made-up pair of legs that walks."""
import importlib.util
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GAME_ART = Path(__file__).resolve().parents[1] / "plugins" / "game-art" / "skills"
SCRIPT = GAME_ART / "director" / "scripts" / "game_art.py"
RENDER_VIEWS = GAME_ART / "model-3d" / "scripts" / "render_views.py"
RATE, LENGTH = 30, 30  # one second
SPEED = 1.2


def turn(degrees):
    half = math.radians(degrees) / 2
    return (math.sin(half), 0.0, 0.0, math.cos(half))


class Legs:
    """A hip at 1 m with two foot bones on the ground, 20 cm apart, and a small triangle on each bone."""

    def __init__(self, scale=1.0, feet=("Foot.L", "Foot.R")):
        self.scale, self.blob = scale, b""
        self.views, self.accessors, self.clips = [], [], []
        self.rest = [(0, 1, 0), (-0.1, -1, 0), (0.1, -1, 0)]
        bones = [{"name": name, "translation": [part * scale for part in place]}
                 for name, place in zip(("Hips", *feet), self.rest)]
        bones[0]["children"] = [1, 2]
        points = [(x * scale, y * scale, z * scale) for cx, cy in ((0, 1), (-0.1, 0), (0.1, 0))
                  for x, y, z in ((cx - 0.05, cy, 0), (cx + 0.05, cy, 0), (cx, cy + 0.3, 0.05))]
        inverse = [(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -x * scale, -y * scale, 0, 1)
                   for x, y in ((0, 1), (-0.1, 0), (0.1, 0))]
        mesh = {"primitives": [{"attributes": {
            "POSITION": self.store(points, "VEC3", bounds=True),
            "JOINTS_0": self.store([(number // 3, 0, 0, 0) for number in range(9)], "VEC4", "B", 5121),
            "WEIGHTS_0": self.store([(1, 0, 0, 0)] * 9, "VEC4")}}]}
        self.doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 3]}],
                    "nodes": [*bones, {"name": "Body", "mesh": 0, "skin": 0}], "meshes": [mesh],
                    "skins": [{"joints": [0, 1, 2], "inverseBindMatrices": self.store(inverse, "MAT4")}]}

    def store(self, rows, kind, letter="f", component=5126, bounds=False, **extra):
        data = b"".join(struct.pack(f"<{len(row)}{letter}", *row) for row in rows)
        self.views.append({"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(data)})
        self.blob += data + b"\0" * (-len(data) % 4)
        accessor = {"bufferView": len(self.views) - 1, "componentType": component, "count": len(rows), "type": kind}
        if bounds:
            accessor.update(min=list(map(min, zip(*rows))), max=list(map(max, zip(*rows))))
        self.accessors.append({**accessor, **extra})
        return len(self.accessors) - 1

    def clip(self, name, tracks, way="LINEAR"):
        """`tracks` is {bone number: [place at each frame]}, each place relative to the bone's rest place."""
        channels, samplers = [], []
        for bone, places in tracks.items():
            keys = [(number / RATE,) for number in range(len(places))]
            rows = [tuple((a + b) * self.scale for a, b in zip(self.rest[bone], place)) for place in places]
            if way == "CUBICSPLINE":
                rows = [row for value in rows for row in ((0, 0, 0), value, (0, 0, 0))]
            channels.append({"sampler": len(samplers), "target": {"node": bone, "path": "translation"}})
            samplers.append({"input": self.store(keys, "SCALAR", bounds=True), "output": self.store(rows, "VEC3"),
                             "interpolation": way})
        self.clips.append({"name": name, "channels": channels, "samplers": samplers})
        return self

    def pack(self):
        doc = dict(self.doc, animations=self.clips, accessors=self.accessors, bufferViews=self.views,
                   buffers=[{"byteLength": len(self.blob)}])
        if not self.clips:
            del doc["animations"]
        body = json.dumps(doc).encode()
        body += b" " * (-len(body) % 4)
        chunks = struct.pack("<I4s", len(body), b"JSON") + body + struct.pack("<I4s", len(self.blob), b"BIN\0") + self.blob
        return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def step(moment, skate=0.0):
    """Where a foot is in a walk on the spot: on the ground for half the time, passing back evenly, then lifted forward."""
    moment %= 1.0
    half = SPEED / 4
    if moment <= 0.5:
        share = moment / 0.5
        return (0, 0, half - 2 * half * share + skate * math.sin(math.pi * share))
    share = (moment - 0.5) / 0.5
    return (0, 0.15 * math.sin(math.pi * share), -half + 2 * half * share)


def walk(frames=LENGTH, **fault):
    moments = [number / LENGTH for number in range(frames + 1)]
    return {1: [step(moment, **fault) for moment in moments], 2: [step(moment + 0.5) for moment in moments]}


class MotionTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)

    def motion(self, model, *args):
        (self.tmp / "a.glb").write_bytes(model if isinstance(model, bytes) else model.pack())
        return subprocess.run([sys.executable, str(SCRIPT), "motion", "a.glb", *args], cwd=self.tmp,
                              capture_output=True, text=True, timeout=60)

    def report(self, model, *args):
        run = self.motion(model, "--json", *args)
        self.assertIn(run.returncode, (0, 1), run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["ok"], run.returncode == 0)
        return report

    def failed(self, model, *args):
        return [failure["check"] for clip in self.report(model, *args)["clips"] for failure in clip["failures"]]

    def test_a_clean_walk_on_the_spot_passes_and_gives_its_speed(self):
        report = self.report(Legs().clip("Walk_loop", walk()))
        clip = report["clips"][0]
        self.assertEqual((report["feet"], clip["failures"], clip["look"]), (["Foot.L", "Foot.R"], [], []))
        self.assertAlmostEqual(clip["ground_speed"], SPEED, places=2)
        self.assertLess(clip["slide_m"], 0.001)
        self.assertIn(f"move it at {SPEED} m/s", self.motion(Legs().clip("Walk_loop", walk())).stdout)

    def test_a_clean_walk_that_travels_passes(self):
        hips = [(0, 0, SPEED * number / LENGTH) for number in range(LENGTH + 1)]
        clip = self.report(Legs().clip("Walk_loop", {0: hips, **walk()}))["clips"][0]
        self.assertEqual(clip["failures"], [])
        self.assertAlmostEqual(clip["ground_speed"], 0, places=2)

    def test_a_sliding_foot_is_named_with_its_time(self):
        run = self.motion(Legs().clip("Walk_loop", walk(skate=0.1)))
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertRegex(run.stdout, r"slide: Foot\.L slides \d+\.\d cm while it stands, 0\.\d\d s to 0\.\d\d s")

    def test_limits_follow_the_size_of_the_figure(self):
        for scale in (0.05, 20):
            with self.subTest(scale):
                self.assertEqual(self.failed(Legs(scale).clip("W_loop", walk())), [])
                self.assertEqual(self.failed(Legs(scale).clip("W_loop", walk(skate=0.1))), ["slide"])

    def test_a_slide_in_a_clip_that_plays_once_is_a_thing_to_look_at(self):
        clip = self.report(Legs().clip("Fall", walk(skate=0.1)))["clips"][0]
        self.assertEqual(clip["failures"], [])
        self.assertIn("slides", clip["look"][0])
        self.assertEqual(self.failed(Legs().clip("Fall", walk(skate=0.1)), "--loop", "Fall"), ["slide"])

    def test_skip_leaves_a_check_out_and_says_so(self):
        run = self.motion(Legs().clip("Walk_loop", walk(skate=0.1)), "--skip", "slide")
        self.assertEqual(run.returncode, 0, run.stdout)
        self.assertIn("not checked: slide", run.stdout)

    def test_a_loop_that_does_not_close_fails(self):
        self.assertIn("loop", self.failed(Legs().clip("Walk_loop", walk(frames=20))))
        self.assertEqual(self.failed(Legs().clip("Walk", walk(frames=20))), [])

    def test_a_loop_that_ends_one_frame_early_is_a_thing_to_look_at(self):
        clip = self.report(Legs().clip("Walk_loop", walk(frames=LENGTH - 1)))["clips"][0]
        self.assertEqual(clip["failures"], [])
        self.assertTrue(any("one frame early" in text for text in clip["look"]), clip)

    def test_a_foot_below_the_ground_fails_in_a_loop(self):
        dip = [(0, -0.1 * math.sin(math.pi * number / LENGTH), 0) for number in range(LENGTH + 1)]
        self.assertEqual(self.failed(Legs().clip("Idle_loop", {0: dip})), ["sink"])

    def test_a_frozen_clip_fails(self):
        self.assertEqual(self.failed(Legs().clip("Hit", {1: [(0, 0, 0)] * 10})), ["still"])
        self.assertEqual(self.failed(Legs().clip("Hit", {})), ["still"])

    def test_a_bone_that_jumps_in_one_frame_is_a_thing_to_look_at(self):
        places = [(0, 0, 0)] * 10 + [(0, 0.5, 0)] * 10
        clip = self.report(Legs().clip("Hit", {1: places}))["clips"][0]
        self.assertEqual(clip["failures"], [])
        self.assertTrue(any("Foot.L jumps 50.0 cm" in text for text in clip["look"]), clip)

    def test_every_interpolation_is_read(self):
        for way in ("LINEAR", "STEP", "CUBICSPLINE"):
            with self.subTest(way):
                clip = self.report(Legs().clip("Walk_loop", walk(), way))["clips"][0]
                self.assertAlmostEqual(clip["ground_speed"], SPEED, places=1)

    def test_a_turning_hip_moves_the_feet_also_in_whole_numbers(self):
        for letter, component, most, extra in (("f", 5126, 1, {}), ("h", 5122, 32767, {"normalized": True})):
            with self.subTest(component):
                legs = Legs()
                rows = [tuple(type(0.0 if letter == "f" else 0)(part * most) for part in turn(angle)) for angle in (0, 90)]
                legs.clips = [{"name": "Lie", "channels": [{"sampler": 0, "target": {"node": 0, "path": "rotation"}}],
                               "samplers": [{"input": legs.store([(0,), (1,)], "SCALAR"),
                                             "output": legs.store(rows, "VEC4", letter, component, **extra)}]}]
                script = importlib.util.spec_from_file_location("motion_script", SCRIPT.with_name("motion.py"))
                motion = importlib.util.module_from_spec(script)
                script.loader.exec_module(motion)
                doc = dict(legs.doc, accessors=legs.accessors, bufferViews=legs.views)
                track = motion.Track(doc, legs.blob, legs.clips[0]["samplers"][0], "rotation")
                pose = motion.Skeleton(doc).pose({0: {"rotation": track}}, 0.5)  # half way: 45 degrees
                for got, wanted in zip(pose[1], (-0.1, 1 - math.sqrt(0.5), -math.sqrt(0.5))):
                    self.assertAlmostEqual(got, wanted, places=3)

    def test_feet_it_cannot_find_are_said_and_can_be_named(self):
        legs = Legs(feet=("IKFoot", "Hand")).clip("Walk_loop", walk(skate=0.1))
        run = self.motion(legs)
        self.assertEqual(run.returncode, 0, run.stdout)
        self.assertIn("were not measured: name the bones with --feet", run.stdout)
        self.assertEqual(self.failed(legs, "--feet", "IKFoot,Hand"), ["slide"])

    def test_feet_that_never_stand_are_said(self):
        up = {bone: [(0, 0.2 + 0.1 * math.sin(2 * math.pi * number / LENGTH), 0) for number in range(LENGTH + 1)]
              for bone in (1, 2)}
        clip = self.report(Legs().clip("Fly_loop", up))["clips"][0]
        self.assertIn("sliding was not measured", clip["look"][0])

    def test_toes_stand_for_their_foot(self):
        legs = Legs()
        legs.doc["nodes"][1]["children"] = [4]
        legs.doc["nodes"].append({"name": "Toe.L"})
        legs.doc["skins"][0]["joints"].append(4)
        self.assertEqual(self.report(legs.clip("Walk_loop", walk()))["feet"], ["Foot.R", "Toe.L"])

    def test_a_toe_tip_stored_before_its_toe_is_no_second_foot(self):
        legs = Legs()
        legs.doc["nodes"][1]["children"] = [5]
        legs.doc["nodes"] += [{"name": "Toe_End.L"}, {"name": "Toe.L", "children": [4]}]
        legs.doc["skins"][0]["joints"] += [4, 5]
        self.assertEqual(self.report(legs.clip("Walk_loop", walk()))["feet"], ["Foot.R", "Toe.L"])

    def test_only_the_named_clips(self):
        legs = Legs().clip("Walk_loop", walk()).clip("Bad_loop", walk(skate=0.1))
        self.assertEqual([clip["clip"] for clip in self.report(legs, "--clip", "Walk_loop")["clips"]], ["Walk_loop"])

    def test_what_cannot_be_measured_exits_2_and_says_why(self):
        packed = Legs().clip("Walk", walk())
        for view in packed.views:
            view["extensions"] = {"EXT_meshopt_compression": {}}
        boneless = Legs().clip("Walk", walk())
        del boneless.doc["skins"]
        for model, args, words in ((packed, (), "gltfpack"), (boneless, (), "no skeleton"), (Legs(), (), "no clips"),
                                   (Legs().clip("Walk", walk()), ("--clip", "Run"), "Its clips: Walk"),
                                   (Legs().clip("Walk", walk()), ("--feet", "Toe"), "Its bones: Foot.L"),
                                   (b"not a model", (), "not a GLB"), (Legs().clip("W", walk()).pack()[:200], (), "truncated")):
            with self.subTest(words):
                run = self.motion(model, *args)
                self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                self.assertIn(words, run.stderr)
                self.assertNotIn("Traceback", run.stderr)
        run = subprocess.run([sys.executable, str(SCRIPT), "motion", "gone.glb"], cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual((run.returncode, "gone.glb" in run.stderr), (2, True))


class SkillTextTests(unittest.TestCase):
    """The check is of use only where an agent is told to run it."""

    def test_each_route_that_makes_clips_runs_it(self):
        for name in ("model-3d", "dcg", "game-art-init"):
            with self.subTest(name):
                text = (GAME_ART / name / "SKILL.md").read_text(encoding="utf-8")
                self.assertRegex(text, r'(game_art\.py"?|"\$S") motion ')
        self.assertIn("--clip", (GAME_ART / "model-3d" / "SKILL.md").read_text(encoding="utf-8"))


class ClipPictureTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("render_views_script", RENDER_VIEWS)
        self.views = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.views)

    def test_times_and_names(self):
        self.assertEqual(self.views.moments(0, 30, 4), [0, 10, 20, 30])
        self.assertEqual(self.views.moments(5, 30, 1), [5])
        self.assertEqual(self.views.file_part("Armature|Walk loop"), "Armature_Walk_loop")
        self.assertEqual(self.views.file_part("../.."), "clip")

    def test_pictures_of_a_clip_with_the_real_bpy(self):
        if not importlib.util.find_spec("bpy"):
            if os.environ.get("GAME_ART_NEEDS_BPY"):
                self.fail("GAME_ART_NEEDS_BPY is set, and the bpy package is not here")
            self.skipTest("needs the bpy package")
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "a.glb").write_bytes(Legs().clip("Walk_loop", walk()).clip("Idle", {0: [(0, 0, 0)] * 5}).pack())

            def shoot(clip):
                return subprocess.run([sys.executable, str(RENDER_VIEWS), "--", "a.glb", "out", "--clip", clip,
                                       "--frames", "3", "--size", "48"], cwd=folder, capture_output=True, text=True, timeout=300)

            run = shoot("Walk_loop")
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            pictures = sorted(Path(folder, "out").iterdir())
            self.assertEqual([path.name for path in pictures], [f"a-Walk_loop-0{number}.png" for number in (1, 2, 3)])
            from PIL import Image
            first, middle, last = (Image.open(path).convert("L").tobytes() for path in pictures)

            def unlike(one, other):
                return sum(abs(a - b) for a, b in zip(one, other)) / len(one)
            self.assertGreater(unlike(first, middle), 4 * unlike(first, last))  # the legs have swapped, then come back
            run = shoot("Run")
            self.assertEqual(run.returncode, 1)
            self.assertIn("The clips: Idle, Walk_loop", run.stderr)


if __name__ == "__main__":
    unittest.main()
