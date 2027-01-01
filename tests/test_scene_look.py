"""The look command of the scene-look skill (docs/specs/game-art, Architecture 11, Stories 19 and 20).

(a) `game_art.py look check`: every rule of the look file and the two printed colours.
(b) `look shot` and `look bake`: the command line, with fakes on a temporary PATH; a wrong look starts nothing.
(c) The parts of look.py that need no bpy.
(d) Real pictures and a real bake, when Blender or the bpy package is here. Nothing is downloaded for them:
    without an installed Blender, `uv` is asked offline.
"""
import contextlib
import copy
import functools
import importlib.util

import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "plugins/game-art/skills"
SCRIPT = SKILLS / "director/scripts/game_art.py"
LOOK = SKILLS / "scene-look/scripts/look.py"
MAC_BLENDER = "/Applications/Blender.app/Contents/MacOS/Blender"

FAKE = """
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({"prog": os.path.basename(sys.argv[0]), "argv": sys.argv[1:]}) + "\\n")
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""

DUSK = {
    "version": 1, "name": "Harbour dusk",
    "sun": {"azimuth": 250, "height": 18, "color": "#FFB873", "strength": 3.2, "softness": 3},
    "sky": {"color": "#8FA6D9", "strength": 0.6},
    "fog": {"color": "#C9B7B0", "start": 15, "density": 0.01},
    "lamps": [{"name": "Lantern", "at": [2, -3, 2.4], "color": "#FFC27A", "strength": 60, "radius": 0.1}],
    "views": [{"name": "gate", "eye": [-9, 6, 5], "look_at": [4, 0, 1], "fov": 40}],
}


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem + "_for_scene_look", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def changed(where, value, look=DUSK):
    """A copy of a look with one field set; `where` is a path such as ("sun", "height")."""
    look = copy.deepcopy(look)
    holder = look
    for key in where[:-1]:
        holder = holder[key]
    holder[where[-1]] = value
    return look


def without(where, look=DUSK):
    look = copy.deepcopy(look)
    holder = look
    for key in where[:-1]:
        holder = holder[key]
    del holder[where[-1]]
    return look


def plain_look(**parts):
    """A look whose two colours are easy to work out by hand."""
    look = {"version": 1, "name": "Plain",
            "sun": {"azimuth": 270, "height": 30, "color": "#FFFFFF", "strength": 3, "softness": 1},
            "sky": {"color": "#808080", "strength": 0.5},
            "views": [{"name": "top", "eye": [0, 0, 10], "look_at": [0, 0, 0], "fov": 30}]}
    look.update(parts)
    return look


class RuleTests(unittest.TestCase):
    """Each rule of the look file, through the function that lists what is wrong."""

    @classmethod
    def setUpClass(cls):
        cls.problems = staticmethod(load(SCRIPT).look_problems)

    def assert_names(self, look, field):
        problems = self.problems(look)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith(field + " "), problems)

    def test_the_example_of_the_design_is_right(self):
        self.assertEqual(self.problems(DUSK), [])

    def test_fog_and_lamps_may_be_left_out(self):
        self.assertEqual(self.problems(plain_look()), [])
        self.assertEqual(self.problems(plain_look(lamps=[])), [])

    def test_each_missing_field_is_named(self):
        for field in ("version", "name", "sun", "sky", "views"):
            with self.subTest(field):
                self.assert_names(without((field,)), field)
        for part in ("sun", "sky", "fog"):
            for field in DUSK[part]:
                with self.subTest(part=part, field=field):
                    self.assert_names(without((part, field)), f"{part}.{field}")
        for part in ("lamps", "views"):
            for field in DUSK[part][0]:
                with self.subTest(part=part, field=field):
                    self.assert_names(without((part, 0, field)), f"{part}[0].{field}")

    def test_each_unknown_field_is_named(self):
        for where, name in ((("bloom",), "bloom"), (("sun", "angle"), "sun.angle"), (("sky", "top"), "sky.top"),
                            (("fog", "end"), "fog.end"), (("lamps", 0, "range"), "lamps[0].range"),
                            (("views", 0, "lens"), "views[0].lens")):
            with self.subTest(name):
                self.assert_names(changed(where, 1), name)

    def test_the_edges_of_every_range(self):
        ranges = ((("sun", "azimuth"), (0, 360), (-0.1, 360.1)),
                  (("sun", "height"), (0.1, 90), (0, -5, 90.1)),
                  (("sun", "strength"), (0, 20), (-0.1, 20.1)),
                  (("sun", "softness"), (0, 20), (-0.1, 20.1)),
                  (("sky", "strength"), (0, 5), (-0.1, 5.1)),
                  (("fog", "start"), (0, 500), (-0.1,)),
                  (("fog", "density"), (0, 0.5), (-0.1,)),
                  (("lamps", 0, "strength"), (0, 5000), (-0.1, 5001)),
                  (("lamps", 0, "radius"), (0, 2), (-0.1, 2.1)),
                  (("views", 0, "fov"), (8, 100), (7.9, 100.1)))
        for where, right, wrong in ranges:
            name = f"{where[0]}.{where[1]}" if len(where) == 2 else f"{where[0]}[0].{where[2]}"
            for value in right:
                with self.subTest(name, right=value):
                    self.assertEqual(self.problems(changed(where, value)), [])
            for value in (*wrong, "1", None, True, [1], math.nan, math.inf):
                with self.subTest(name, wrong=value):
                    self.assert_names(changed(where, value), name)

    def test_a_colour_is_a_hash_and_six_hex_digits(self):
        places = ((("sun", "color"), "sun.color"), (("sky", "color"), "sky.color"), (("fog", "color"), "fog.color"),
                  (("lamps", 0, "color"), "lamps[0].color"))
        for where, name in places:
            self.assertEqual(self.problems(changed(where, "#ffb8Aa")), [])
            for value in ("FFB873", "#FFF", "#GGGGGG", "#FFB87300", "#FFB873\n", "red", 5, None, [1, 1, 1]):
                with self.subTest(name, value=value):
                    self.assert_names(changed(where, value), name)

    def test_a_point_is_three_numbers(self):
        for where, name in ((("lamps", 0, "at"), "lamps[0].at"), (("views", 0, "eye"), "views[0].eye"),
                            (("views", 0, "look_at"), "views[0].look_at")):
            for value in ([1, 2], [1, 2, 3, 4], [1, 2, "3"], [1, 2, math.inf], [1, True, 3], "1,2,3", {"x": 1}):
                with self.subTest(name, value=value):
                    self.assert_names(changed(where, value), name)

    def test_a_view_looks_somewhere(self):
        self.assert_names(changed(("views", 0, "look_at"), DUSK["views"][0]["eye"]), "views[0].look_at")

    def test_version_and_name(self):
        for value in (2, "1", True, None):
            self.assert_names(changed(("version",), value), "version")
        for value in ("", "  ", 5, None):
            self.assert_names(changed(("name",), value), "name")

    def test_view_and_lamp_names_can_be_file_names_and_are_unique(self):
        for part in ("views", "lamps"):
            for value in ("", "two words", "a/b", "../a", "a.b", "a\n", "\u00e9", 5, None):
                with self.subTest(part, value=value):
                    self.assert_names(changed((part, 0, "name"), value), f"{part}[0].name")
            self.assertEqual(self.problems(changed((part, 0, "name"), "North_gate-2")), [])
            for other in ("same", "SAME"):  # a Mac has one file for both spellings
                twice = [dict(DUSK[part][0], name="same"), dict(DUSK[part][0], name=other)]
                self.assert_names(changed((part,), twice), f"{part}[1].name")

    def test_parts_of_another_type_are_named(self):
        for field in ("sun", "sky", "fog"):
            for value in ([], "x", None, 3):
                with self.subTest(field, value=value):
                    self.assert_names(changed((field,), value), field)
        for field in ("lamps", "views"):
            for value in ({}, "x", None):
                with self.subTest(field, value=value):
                    self.assert_names(changed((field,), value), field)
            self.assert_names(changed((field,), ["x"]), f"{field}[0]")
        self.assert_names(changed(("views",), []), "views")

    def test_every_problem_is_listed(self):
        look = changed(("sun", "height"), 0, changed(("sky", "color"), "blue"))
        self.assertEqual([line.split()[0] for line in self.problems(look)], ["sun.height", "sky.color"])


class ColourTests(unittest.TestCase):
    """The colours of a horizontal floor with base colour 0.8, worked out by hand.

    L(0x80) = ((0.50196 + 0.055) / 1.055) ^ 2.4 = 0.21586
    shadow  = 0.8 x 0.21586 x 0.5 = 0.08634, S() = 1.055 x 0.08634 ^ (1 / 2.4) - 0.055 = 0.3252 = 83 of 255
    sun     = 0.8 x (0.10793 + 3 x sin(30) / pi) = 0.46832, S() = 0.7141 = 182 of 255
    """

    @classmethod
    def setUpClass(cls):
        cls.colours = staticmethod(load(SCRIPT).look_colours)

    def test_the_hand_worked_numbers(self):
        self.assertEqual(self.colours(plain_look()), {"sun": ("#B6B6B6", []), "shadow": ("#535353", [])})

    def test_channels_are_worked_out_apart(self):
        look = plain_look(sun={"azimuth": 0, "height": 30, "color": "#FF0000", "strength": 3, "softness": 1})
        self.assertEqual(self.colours(look)["sun"], ("#B65353", []))

    def test_the_dark_end_is_a_straight_line(self):
        # L(0x0A) = 10 / 255 / 12.92; 0.8 of it is under 0.0031308, so S() multiplies by 12.92: 8 of 255
        self.assertEqual(self.colours(plain_look(sky={"color": "#0A0A0A", "strength": 1}))["shadow"],
                         ("#080808", []))

    def test_a_channel_over_1_is_cut_and_named(self):
        bright = self.colours(plain_look(sky={"color": "#FF8080", "strength": 2}))
        self.assertEqual(bright["shadow"], ("#FF9F9F", ["red"]))
        exact = self.colours(plain_look(sky={"color": "#FFFFFF", "strength": 1.25}))
        self.assertEqual(exact["shadow"], ("#FFFFFF", []))


class CommandCase(unittest.TestCase):
    """A temporary folder with a look, a scene and a PATH that holds only fakes."""

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()
        (self.tmp / "bin").mkdir()
        self.log = self.tmp / "calls.jsonl"
        self.env = {"PATH": str(self.tmp / "bin"), "HOME": str(self.tmp), "FAKE_LOG": str(self.log)}
        self.fake("blender")
        self.write(DUSK)
        (self.tmp / "level.glb").write_bytes(b"glTF")

    def fake(self, name):
        path = self.tmp / "bin" / name
        path.write_text(f"#!{sys.executable}\n{FAKE}", encoding="utf-8")
        path.chmod(0o755)

    def write(self, look, name="dusk.json", encoding="utf-8"):
        text = look if isinstance(look, str) else json.dumps(look)
        (self.tmp / name).write_text(text, encoding=encoding)

    def run_look(self, *args, **env):
        return subprocess.run([sys.executable, str(SCRIPT), "look", *args], env=dict(self.env, **env),
                              cwd=str(self.tmp), capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]


class CheckCommandTests(CommandCase):
    def test_a_right_look_passes_with_two_colours_and_starts_nothing(self):
        self.write(plain_look())
        run = self.run_look("check", "dusk.json")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertRegex(run.stdout, r"(?m)^PASS dusk\.json")
        self.assertRegex(run.stdout, r"(?m)sun.*#B6B6B6$")
        self.assertRegex(run.stdout, r"(?m)shadow.*#535353$")
        self.assertIn("#E7E7E7", run.stdout)
        self.assertEqual(self.calls(), [])

    def test_it_says_which_channel_is_cut(self):
        self.write(plain_look(sky={"color": "#FF8080", "strength": 2}))
        run = self.run_look("check", "dusk.json")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertRegex(run.stdout, r"(?m)shadow.*#FF9F9F.*red.*cut")

    def test_a_byte_order_mark_is_read(self):
        self.write(DUSK, encoding="utf-8-sig")
        self.assertEqual(self.run_look("check", "dusk.json").returncode, 0)

    def test_a_file_that_cannot_be_read_is_said_plainly(self):
        (self.tmp / "latin.json").write_bytes(b'{"name": "caf\xe9"}')
        self.write("{", "broken.json")
        self.write("[]", "list.json")
        for name in ("gone.json", "latin.json", "broken.json", "list.json"):
            with self.subTest(name):
                run = self.run_look("check", name)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertIn(name, run.stderr)
                self.assertNotIn("Traceback", run.stderr)

    def test_a_wrong_look_is_named_by_every_verb_and_starts_no_blender(self):
        for look, field in ((changed(("sun", "height"), 0), "sun.height"),
                            (changed(("sky", "color"), "blue"), "sky.color"),
                            (changed(("bloom",), 1), "bloom")):
            self.write(look)
            for args in (("check", "dusk.json"), ("shot", "dusk.json", "level.glb", "out"),
                         ("bake", "dusk.json", "level.glb", "--out", "baked.glb")):
                with self.subTest(field, verb=args[0]):
                    run = self.run_look(*args)
                    self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                    self.assertIn(field, run.stderr)
                    self.assertEqual(self.calls(), [])
                    self.assertFalse((self.tmp / "out").exists())


class StartTests(CommandCase):
    def argv(self, *args):
        return ["-b", "--factory-startup", "--python-exit-code", "1", "-P", str(LOOK), "--", *args]

    def test_shot_runs_look_py_with_blender(self):
        run = self.run_look("shot", "dusk.json", "level.glb", "out")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.calls(), [{"prog": "blender", "argv": self.argv(
            "shot", "dusk.json", "level.glb", "out", "--size", "960x540")}])

    def test_bake_runs_look_py_with_blender(self):
        run = self.run_look("bake", "dusk.json", "level.glb", "--out", "baked.glb")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.calls(), [{"prog": "blender", "argv": self.argv(
            "bake", "dusk.json", "level.glb", "--out", "baked.glb", "--detail", "0.5")}])

    def test_options_are_passed_on(self):
        self.run_look("shot", "dusk.json", "level.glb", "out", "--size", "320x200")
        self.run_look("bake", "dusk.json", "level.glb", "--detail", "0.25", "--out", "baked.glb")
        shot, bake = self.calls()
        self.assertEqual(shot["argv"][-2:], ["--size", "320x200"])
        self.assertEqual(bake["argv"][-2:], ["--detail", "0.25"])

    def test_the_exit_code_comes_back(self):
        for args in (("shot", "dusk.json", "level.glb", "out"),
                     ("bake", "dusk.json", "level.glb", "--out", "baked.glb")):
            self.assertEqual(self.run_look(*args, FAKE_EXIT="3").returncode, 3)

    @unittest.skipIf(os.path.exists(MAC_BLENDER), "a real Blender is installed")
    def test_without_blender_the_bpy_package_runs_it(self):
        (self.tmp / "bin/blender").unlink()
        self.fake("uv")
        run = self.run_look("shot", "dusk.json", "level.glb", "out")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.calls(), [{"prog": "uv", "argv": [
            "run", "--no-project", "--python", "3.13", "--with", "bpy==5.3.1", str(LOOK), "--",
            "shot", "dusk.json", "level.glb", "out", "--size", "960x540"]}])

    def test_wrong_arguments_exit_2_and_start_nothing(self):
        for args in ((), ("paint",), ("check",), ("shot", "dusk.json", "level.glb"),
                     ("shot", "dusk.json", "level.glb", "out", "--size", "big"),
                     ("shot", "dusk.json", "level.glb", "out", "--size", "0x5"),
                     ("bake", "dusk.json", "level.glb"),
                     ("bake", "dusk.json", "level.glb", "--out", "baked.gltf"),
                     ("bake", "dusk.json", "level.glb", "--out", "b.glb", "--detail", "0.24"),
                     ("bake", "dusk.json", "level.glb", "--out", "b.glb", "--detail", "4.1"),
                     ("bake", "dusk.json", "level.glb", "--out", "b.glb", "--detail", "nan")):
            with self.subTest(args):
                self.assertEqual(self.run_look(*args).returncode, 2)
        self.assertEqual(self.calls(), [])
        for detail in ("0.25", "4"):
            run = self.run_look("bake", "dusk.json", "level.glb", "--out", "b.glb", "--detail", detail)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_a_missing_scene_or_a_bake_over_its_own_level_starts_nothing(self):
        for args, words in ((("shot", "dusk.json", "gone.glb", "out"), "gone.glb"),
                            (("bake", "dusk.json", "gone.glb", "--out", "b.glb"), "gone.glb"),
                            (("bake", "dusk.json", "level.glb", "--out", "./level.glb"), "level.glb")):
            with self.subTest(args):
                run = self.run_look(*args)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertIn(words, run.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_dry_run_prints_the_command(self):
        run = subprocess.run([sys.executable, str(SCRIPT), "--dry-run", "look", "shot", "a.json", "b.glb", "out"],
                             env=self.env, cwd=str(self.tmp), capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("look.py -- shot a.json b.glb out", run.stdout)
        self.assertEqual(self.calls(), [])

    def test_help_explains_the_verbs(self):
        run = self.run_look("--help")
        self.assertEqual(run.returncode, 0, run.stderr)
        for word in ("check", "shot", "bake"):
            self.assertIn(word, run.stdout)

    def test_a_flat_install_finds_its_scene_look_folder(self):
        flat = self.tmp / "flat/skills"
        for source, folder in ((SCRIPT, "game-art-director"), (LOOK, "game-art-scene-look")):
            (flat / folder / "scripts").mkdir(parents=True)
            shutil.copy(source, flat / folder / "scripts")
        run = subprocess.run([sys.executable, str(flat / "game-art-director/scripts/game_art.py"), "--dry-run",
                              "look", "shot", "a.json", "b.glb", "out"],
                             env=self.env, cwd=str(self.tmp), capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("game-art-scene-look/scripts/look.py", run.stdout)


class PurePartTests(unittest.TestCase):
    """The parts of look.py that need no bpy."""

    @classmethod
    def setUpClass(cls):
        cls.look = load(LOOK)

    def assert_near(self, found, wanted):
        self.assertEqual(len(found), len(wanted))
        for one, other in zip(found, wanted):
            self.assertAlmostEqual(one, other, places=5)

    def test_it_loads_without_bpy(self):
        self.assertNotIn("bpy", sys.modules)

    def test_arguments_are_those_after_the_double_dash(self):
        args = self.look.parse_args(["blender", "-b", "-P", "look.py", "--", "shot", "a.json", "b.glb", "out",
                                     "--size", "640x360"])
        self.assertEqual((args.verb, args.look, args.scene, args.out_dir, args.size),
                         ("shot", "a.json", "b.glb", "out", (640, 360)))
        args = self.look.parse_args(["look.py", "--", "bake", "a.json", "b.glb", "--out", "c.glb"])
        self.assertEqual((args.verb, args.scene, args.out, args.detail), ("bake", "b.glb", "c.glb", 0.5))

    def test_a_point_of_the_map_in_blender(self):
        # the map has x right, z south, y up and points [x, z, y]; Blender has y north and z up
        self.assert_near(self.look.to_blender([2, -3, 2.4]), (2, 3, 2.4))

    def test_where_the_sun_stands(self):
        for azimuth, height, wanted in ((0, 0.0001, (0, 1, 0)), (90, 0.0001, (1, 0, 0)), (180, 0.0001, (0, -1, 0)),
                                        (270, 0.0001, (-1, 0, 0)), (123, 90, (0, 0, 1)),
                                        (90, 30, (math.sqrt(3) / 2, 0, 0.5))):
            with self.subTest(azimuth=azimuth, height=height):
                self.assert_near(self.look.towards_sun(azimuth, height), wanted)

    def test_colours_are_made_linear(self):
        self.assert_near(self.look.linear("#FF8000"), (1.0, 0.2158605, 0.0))

    def test_the_fog_formula(self):
        fog = {"start": 15, "density": 0.01}
        self.assertEqual(self.look.fog_amount(fog, 0), 0)
        self.assertEqual(self.look.fog_amount(fog, 15), 0)
        self.assertAlmostEqual(self.look.fog_amount(fog, 115), 1 - math.exp(-1))

    def test_pictures_are_named_after_the_look_file_and_the_view(self):
        self.assertEqual(self.look.picture_path("art/looks/LK_Harbour_Dusk.json", "gate", "out"),
                         os.path.join("out", "LK_Harbour_Dusk-gate.png"))

    def test_colliders_and_lower_lods_are_sorted_out_with_their_children(self):
        parents = {"Body_LOD0": None, "Body_LOD1": None, "Body_LOD2.001": None, "Hat": "Body_LOD1", "Gem": None,
                   "COL_body": None, "UCX_box": None, "wall-colonly": None, "Lamp": "COL_body",
                   "COL_hat": "Body_LOD1", "Strap": "Body_LOD0"}
        colliders, dropped = self.look.sort_out({name: name for name in parents}, parents)
        self.assertEqual(colliders, {"COL_body", "UCX_box", "wall-colonly", "Lamp", "COL_hat"})
        self.assertEqual(dropped, {"Body_LOD1", "Body_LOD2.001", "Hat"})

    def test_the_lowest_lod_is_kept_and_colliders_do_not_count(self):
        parents = {"A_LOD1": None, "A_LOD2": None, "COL_A_LOD0": None}
        self.assertEqual(self.look.sort_out({name: name for name in parents}, parents),
                         ({"COL_A_LOD0"}, {"A_LOD2"}))

    def test_moving_meshes_are_named(self):
        document = {
            "nodes": [{"name": "Wall", "mesh": 0}, {"name": "Guard", "mesh": 0, "skin": 0}, {"name": "Flag", "mesh": 1},
                      {"name": "Hinge", "children": [4]}, {"name": "Door", "mesh": 0}, {"name": "Path"}],
            "meshes": [{"primitives": [{"attributes": {}}]}, {"primitives": [{"attributes": {}, "targets": [{}]}]}],
            "animations": [{"channels": [{"target": {"node": 3, "path": "rotation"}}, {"target": {"path": "weights"}},
                                         {"target": {"node": 5, "path": "translation"}}]}]}
        self.assertEqual(self.look.moving_meshes(document), ["Guard", "Flag", "Door"])
        self.assertEqual(self.look.moving_meshes({"nodes": [{"name": "Wall", "mesh": 0}],
                                                  "meshes": [{"primitives": [{"attributes": {}}]}]}), [])

    def test_the_strength_to_lower_is_the_brightest_light(self):
        self.assertEqual(self.look.too_strong(plain_look(sky={"color": "#FFFFFF", "strength": 3})), "sky.strength")
        self.assertEqual(self.look.too_strong(plain_look(sun=dict(DUSK["sun"], strength=12))), "sun.strength")
        dim = plain_look(sun=dict(DUSK["sun"], strength=0.5), lamps=DUSK["lamps"])
        self.assertEqual(self.look.too_strong(dim), "lamps[0].strength")

    def test_a_finished_material_is_unlit_and_keeps_colour_and_alpha(self):
        full = {"name": "Leaf", "doubleSided": True, "alphaMode": "MASK", "alphaCutoff": 0.3,
                "normalTexture": {"index": 1}, "occlusionTexture": {"index": 2}, "emissiveFactor": [0, 0, 0],
                "pbrMetallicRoughness": {"baseColorFactor": [1, 0, 0, 1], "baseColorTexture": {"index": 0},
                                         "metallicFactor": 1, "metallicRoughnessTexture": {"index": 2}},
                "extensions": {"KHR_materials_ior": {"ior": 1.3}}}
        document = {"materials": [full, {"name": "Hit", "normalTexture": {"index": 1}}],
                    "meshes": [{"primitives": [{"material": 0}]}, {"primitives": [{"material": 1}]}],
                    "nodes": [{"name": "Tree", "mesh": 0}, {"name": "COL_tree", "mesh": 1}],
                    "extensionsUsed": ["KHR_materials_ior", "KHR_texture_transform"]}
        untouched = copy.deepcopy(document["materials"][1])
        self.look.make_unlit(document)
        leaf, hit = document["materials"]
        self.assertEqual(leaf["extensions"], {"KHR_materials_unlit": {}})
        self.assertEqual((leaf["name"], leaf["doubleSided"], leaf["alphaMode"], leaf["alphaCutoff"]),
                         ("Leaf", True, "MASK", 0.3))
        self.assertEqual(leaf["pbrMetallicRoughness"]["baseColorFactor"], [1, 0, 0, 1])
        self.assertEqual(leaf["pbrMetallicRoughness"]["baseColorTexture"], {"index": 0})
        self.assertNotIn("metallicRoughnessTexture", leaf["pbrMetallicRoughness"])
        self.assertNotIn("normalTexture", leaf)
        self.assertNotIn("occlusionTexture", leaf)
        self.assertEqual(hit, untouched)
        self.assertIn("KHR_materials_unlit", document["extensionsUsed"])

    def test_lights_and_cameras_go_and_their_objects_stay(self):
        document = {"nodes": [{"name": "Bulb", "extensions": {"KHR_lights_punctual": {"light": 0}}},
                              {"name": "Cam", "camera": 0, "children": [0]}],
                    "cameras": [{"type": "perspective"}], "extensions": {"KHR_lights_punctual": {"lights": [{}]}}}
        self.look.drop_lights(document)
        self.assertEqual(document, {"nodes": [{"name": "Bulb"}, {"name": "Cam", "children": [0]}]})

    def test_reading_back_names_what_is_wrong(self):
        source = {"nodes": [{"name": "Wall", "mesh": 0}, {"name": "Tree_LOD0"}, {"name": "Tree_LOD1"},
                            {"name": "COL_wall", "mesh": 0}, {"name": "Wall"}]}
        unlit = {"name": "Stone", "extensions": {"KHR_materials_unlit": {}}}
        good = {"nodes": [{"name": "Wall", "mesh": 0}, {"name": "Wall.001"}, {"name": "Tree_LOD0"},
                          {"name": "COL_wall", "mesh": 1}],
                "meshes": [{"primitives": [{"attributes": {"COLOR_0": 1}, "material": 0}]},
                           {"primitives": [{"attributes": {}, "material": 1}]}],
                "materials": [unlit, {"name": "Hit"}]}
        self.assertEqual(self.look.faults(good, source), [])

        def broken(change):
            document = copy.deepcopy(good)
            change(document)
            return " ".join(self.look.faults(document, source))

        self.assertIn("Tree_LOD0", broken(lambda d: d["nodes"].pop(2)))
        self.assertIn("Wall", broken(lambda d: d["nodes"].pop(1)))
        self.assertIn("COLOR_0", broken(lambda d: d["meshes"][0]["primitives"][0]["attributes"].clear()))
        self.assertIn("Stone", broken(lambda d: d["materials"][0].pop("extensions")))
        self.assertIn("Wall", broken(lambda d: d["meshes"][0]["primitives"][0].pop("material")))

    def test_a_wrong_file_is_said_plainly(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "dusk.json").write_text(json.dumps(DUSK), encoding="utf-8")
            (Path(folder) / "text.glb").write_text("not a model, but long enough to read", encoding="utf-8")
            for name in ("gone.glb", "text.glb"):
                for args in (("shot", "dusk.json", name, "out"), ("bake", "dusk.json", name, "--out", "out.glb")):
                    with self.subTest(args):
                        run = subprocess.run([sys.executable, str(LOOK), "--", *args], cwd=folder,
                                             capture_output=True, text=True, timeout=60)
                        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                        self.assertIn(name, run.stderr)
                        self.assertNotIn("Traceback", run.stderr)
                        self.assertEqual(sorted(os.listdir(folder)), ["dusk.json", "text.glb"])


# --- a small GLB, written here so that no test depends on an exporter ------------------------------

def png(width, height, pixel):
    """An RGB PNG from pixel(x, y)."""
    rows = b"".join(b"\0" + b"".join(bytes(pixel(x, y)) for x in range(width)) for y in range(height))
    chunks = ((b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)), (b"IDAT", zlib.compress(rows)),
              (b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(
        struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        for kind, data in chunks)


def png_pixels(path):
    """(width, height, rows of (r, g, b)) of an 8-bit RGB or RGBA PNG."""
    data = Path(path).read_bytes()
    width, height, depth, kind = struct.unpack(">IIBB", data[16:26])
    step = {2: 3, 6: 4}[kind]
    assert depth == 8
    packed, at = b"", 8
    while at < len(data):
        size, name = struct.unpack(">I4s", data[at:at + 8])
        packed += data[at + 8:at + 8 + size] if name == b"IDAT" else b""
        at += size + 12
    raw, rows, before = zlib.decompress(packed), [], bytearray(width * step)
    for y in range(height):
        start = y * (width * step + 1)
        method, line = raw[start], bytearray(raw[start + 1:start + 1 + width * step])
        for i in range(len(line)):
            left = line[i - step] if i >= step else 0
            up, corner = before[i], before[i - step] if i >= step else 0
            guess = left + up - corner
            paeth = min((left, up, corner), key=lambda value: abs(guess - value))
            line[i] = line[i] + (0, left, up, (left + up) // 2, paeth)[method] & 255
        rows.append([tuple(line[i:i + 3]) for i in range(0, len(line), step)])
        before = line
    return width, height, rows


FACES = (((1, 0, 0), (0, 1, 0), (0, 0, 1)), ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
         ((0, 1, 0), (0, 0, 1), (1, 0, 0)), ((0, -1, 0), (1, 0, 0), (0, 0, 1)),
         ((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (0, 1, 0), (1, 0, 0)))


class Glb:
    """Builds a GLB with boxes and horizontal plates in glTF axes."""

    def __init__(self):
        self.binary = b""
        self.document = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": []}], "nodes": [], "meshes": [],
                         "materials": [], "accessors": [], "bufferViews": [], "buffers": [{}]}

    def view(self, data):
        self.binary += b"\0" * (-len(self.binary) % 4)
        self.document["bufferViews"].append({"buffer": 0, "byteOffset": len(self.binary), "byteLength": len(data)})
        self.binary += data
        return len(self.document["bufferViews"]) - 1

    def accessor(self, rows, kind, code="f"):
        flat = [value for row in rows for value in row]
        entry = {"bufferView": self.view(struct.pack(f"<{len(flat)}{code}", *flat)), "count": len(rows),
                 "componentType": {"f": 5126, "H": 5123}[code], "type": kind}
        if kind == "VEC3":
            entry.update(min=[min(c) for c in zip(*rows)], max=[max(c) for c in zip(*rows)])
        self.document["accessors"].append(entry)
        return len(self.document["accessors"]) - 1

    def mesh(self, size, material=None, faces=FACES, colour=None, **extra):
        """A box of `size`, or only the faces given."""
        points, normals, uvs, indices = [], [], [], []
        for normal, across, along in faces:
            first = len(points)
            for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                points.append([(normal[i] + s * across[i] + t * along[i]) * size[i] / 2 for i in range(3)])
                normals.append(normal)
                uvs.append(((s + 1) / 2, (t + 1) / 2))
            indices += [(first + i,) for i in (0, 1, 2, 0, 2, 3)]
        primitive = {"attributes": {"POSITION": self.accessor(points, "VEC3"), "NORMAL": self.accessor(normals, "VEC3"),
                                    "TEXCOORD_0": self.accessor(uvs, "VEC2")},
                     "indices": self.accessor(indices, "SCALAR", "H"), **extra}
        if colour:
            primitive["attributes"]["COLOR_0"] = self.accessor([colour] * len(points), "VEC4")
        if material is not None:
            primitive["material"] = material
        self.document["meshes"].append({"primitives": [primitive]})
        return len(self.document["meshes"]) - 1

    def material(self, name, colour=(1, 1, 1, 1), metal=0, pbr=None, **extra):
        self.document["materials"].append({"name": name, "pbrMetallicRoughness": {
            "baseColorFactor": list(colour), "metallicFactor": metal, "roughnessFactor": 1, **(pbr or {})}, **extra})
        return len(self.document["materials"]) - 1

    def texture(self, name, data):
        self.document.setdefault("images", []).append(
            {"name": name, "mimeType": "image/png", "bufferView": self.view(data)})
        self.document.setdefault("textures", []).append({"source": len(self.document["images"]) - 1})
        return {"index": len(self.document["textures"]) - 1}

    def node(self, name, mesh, at=(0, 0, 0), **extra):
        self.document["nodes"].append({"name": name, "mesh": mesh, "translation": list(at), **extra})
        self.document["scenes"][0]["nodes"].append(len(self.document["nodes"]) - 1)

    def write(self, path):
        self.binary += b"\0" * (-len(self.binary) % 4)
        self.document["buffers"][0]["byteLength"] = len(self.binary)
        body = json.dumps(self.document).encode()
        body += b" " * (-len(body) % 4)
        Path(path).write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(body) + len(self.binary))
                               + struct.pack("<I4s", len(body), b"JSON") + body
                               + struct.pack("<I4s", len(self.binary), b"BIN\0") + self.binary)


class Reader:
    """Reads the numbers of a GLB back."""

    def __init__(self, path):
        self.document, self.binary = load(SCRIPT).read_glb(path)
        self.nodes = {node["name"]: node for node in self.document["nodes"] if "name" in node}

    def numbers(self, index):
        entry = self.document["accessors"][index]
        view = self.document["bufferViews"][entry["bufferView"]]
        code, top = {5126: ("f", 1), 5123: ("H", 65535), 5121: ("B", 255), 5125: ("I", 1)}[entry["componentType"]]
        width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[entry["type"]]
        size = struct.calcsize(code) * width
        start = view.get("byteOffset", 0) + entry.get("byteOffset", 0)
        step = view.get("byteStride", size)
        scale = top if entry.get("normalized") else 1
        return [tuple(value / scale for value in struct.unpack_from(f"<{width}{code}", self.binary, start + i * step))
                for i in range(entry["count"])]

    def primitive(self, name):
        return self.document["meshes"][self.nodes[name]["mesh"]]["primitives"][0]

    def material(self, name):
        return self.document["materials"][self.primitive(name)["material"]]

    def corners(self, name):
        """(position, normal, colour) of each vertex of a mesh."""
        attributes = self.primitive(name)["attributes"]
        return list(zip(*(self.numbers(attributes[key]) for key in ("POSITION", "NORMAL", "COLOR_0"))))

    def light(self, name, where=lambda position, normal: True):
        """The mean baked colour of the vertices that `where` accepts."""
        found = [colour[:3] for position, normal, colour in self.corners(name) if where(position, normal)]
        assert found, name
        return tuple(sum(channel) / len(found) for channel in zip(*found))


TOP = FACES[2:3]


@functools.lru_cache(maxsize=None)
def runner():
    """How look.py can run here with a real bpy, as a function of its arguments; None when it cannot."""
    blender = os.environ.get("BLENDER_BIN") or shutil.which("blender") or (
        MAC_BLENDER if os.access(MAC_BLENDER, os.X_OK) else None)
    if blender:
        return [blender, "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(LOOK), "--"]
    if importlib.util.find_spec("bpy"):
        return [sys.executable, str(LOOK), "--"]
    if shutil.which("uv"):
        uv = ["uv", "run", "--offline", "--no-project", "--python", "3.13", "--with", "bpy==5.3.1"]
        with contextlib.suppress(subprocess.TimeoutExpired):
            if subprocess.run([*uv, "python", "-c", "import bpy"], capture_output=True, timeout=100).returncode == 0:
                return [*uv, str(LOOK), "--"]
    return None


class BlenderCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if runner() is None and os.environ.get("GAME_ART_NEEDS_BPY"):
            raise AssertionError("GAME_ART_NEEDS_BPY is set, and neither Blender nor the bpy package is here")
        if runner() is None:
            raise unittest.SkipTest("neither Blender nor the bpy package is here")
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.tmp = Path(holder.name)

    @classmethod
    def run_look(cls, *args):
        return subprocess.run([*runner(), *args], cwd=str(cls.tmp), capture_output=True, text=True, timeout=110,
                              stdin=subprocess.DEVNULL)

    @classmethod
    def write_look(cls, name, look):
        (cls.tmp / name).write_text(json.dumps(look), encoding="utf-8")


class BakeTests(BlenderCase):
    """One bake of a small scene: the sun is low in the west, so shadows fall east (plus x)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        glb = Glb()
        floor = glb.material("Stone", pbr={"baseColorTexture": glb.texture("stone", png(4, 4, lambda x, y: (200, 90, 40)))},
                             normalTexture=glb.texture("bumps", png(8, 8, lambda x, y: (128, 128, 255))))
        paint = glb.material("Paint", (0.5, 0.2, 0.1, 1))
        metal = glb.material("Metal", (0.9, 0.6, 0.2, 1), metal=1)
        cloth = glb.material("Cloth", (1, 1, 1, 1), alphaMode="MASK", alphaCutoff=0.3, doubleSided=True)
        glow = glb.material("Glow", (0, 0, 0, 1), emissiveFactor=[1, 0.5, 0])
        sign = glb.material("Sign", (0.5, 0.5, 0.5, 1), emissiveFactor=[1, 1, 1],
                            emissiveTexture=glb.texture("letters", png(4, 4, lambda x, y: (9, 9, 9))))
        post = glb.mesh((0.4, 0.4, 0.4), paint)
        glb.node("Floor", glb.mesh((16, 0, 16), floor, TOP))
        glb.node("Crate", glb.mesh((2, 2, 2), paint), (0, 1, 0))
        glb.node("PostInShadow", post, (2, 0.2, 0))
        glb.node("PostInSun", post, (-5, 0.2, 5))
        glb.node("MetalBox", glb.mesh((1, 1, 1), metal), (-5, 0.5, -5))
        glb.node("Cloth", glb.mesh((1, 0, 1), cloth, TOP, colour=(0.5, 1, 1, 1)), (-5, 1, -2))
        glb.node("ClothPlain", glb.mesh((1, 0, 1), cloth, TOP), (-5, 1, 2))
        glb.node("Glow", glb.mesh((1, 1, 1), glow), (6, 0.5, 6))
        glb.node("Sign", glb.mesh((1, 1, 1), sign), (6, 0.5, -6))
        glb.node("Bare", glb.mesh((1, 1, 1)), (-6, 0.5, -7))
        glb.node("Tree_LOD0", glb.mesh((1, 1, 1), paint), (0, 0.5, -6))
        glb.node("Tree_LOD1", glb.mesh((1, 9, 1), paint), (0, 4.5, -6))
        glb.node("COL_wall", glb.mesh((0.2, 8, 16), floor), (-7.5, 4, 0))  # would put everything in shadow
        glb.write(cls.tmp / "level.glb")
        cls.write_look("low-sun.json", plain_look(
            sun={"azimuth": 270, "height": 30, "color": "#FFFFFF", "strength": 2, "softness": 1}))
        cls.bake_run = cls.run_look("bake", "low-sun.json", "level.glb", "--out", "out/baked.glb", "--detail", "0.5")
        if cls.bake_run.returncode:
            raise AssertionError(cls.bake_run.stdout + cls.bake_run.stderr)
        cls.baked = Reader(cls.tmp / "out/baked.glb")

    def test_the_floor_is_darker_behind_the_crate(self):
        def near(x):
            return lambda position, normal: abs(position[0] - x) < 0.6 and abs(position[2]) < 0.6

        shadow, sun = self.baked.light("Floor", near(2)), self.baked.light("Floor", near(-3))
        # sky 0.108, sun 2 x sin(30) / pi = 0.318
        self.assertLess(shadow[0], 0.15)
        self.assertAlmostEqual(sun[0], 0.426, delta=0.04)

    def test_long_edges_are_split(self):
        positions = [position for position, _, _ in self.baked.corners("Floor")]
        indices = [int(row[0]) for row in self.baked.numbers(self.baked.primitive("Floor")["indices"])]
        longest = max(math.dist(positions[indices[i + a]], positions[indices[i + b]])
                      for i in range(0, len(indices), 3) for a, b in ((0, 1), (1, 2), (2, 0)))
        self.assertLessEqual(longest, 0.5001)

    def test_triangles_before_and_after_are_printed(self):
        found = re.search(r"([\d,]+) triangles before, ([\d,]+) after", self.bake_run.stdout)
        self.assertIsNotNone(found, self.bake_run.stdout)
        before, after = (int(number.replace(",", "")) for number in found.groups())
        self.assertEqual(before, 3 * 2 + 8 * 12)
        counted = sum(len(self.baked.numbers(self.baked.primitive(name)["indices"])) // 3
                      for name in self.baked.nodes if "LOD1" not in name and not name.startswith("COL_"))
        self.assertEqual(after, counted)

    def test_names_are_kept_and_the_lower_lod_is_dropped_and_named(self):
        self.assertEqual(set(self.baked.nodes), {
            "Floor", "Crate", "PostInShadow", "PostInSun", "MetalBox", "Cloth", "ClothPlain", "Glow", "Sign", "Bare",
            "Tree_LOD0", "COL_wall"})
        self.assertIn("Tree_LOD1", self.bake_run.stdout)

    def test_every_material_but_the_colliders_is_unlit(self):
        for name in self.baked.nodes:
            with self.subTest(name):
                unlit = "KHR_materials_unlit" in self.baked.material(name).get("extensions", {})
                self.assertEqual(unlit, name != "COL_wall")
                self.assertEqual("COLOR_0" in self.baked.primitive(name)["attributes"], name != "COL_wall")

    def test_the_collider_is_as_it_was(self):
        self.assertEqual(len(self.baked.numbers(self.baked.primitive("COL_wall")["indices"])), 36)
        self.assertEqual(self.baked.nodes["COL_wall"]["translation"], [-7.5, 4, 0])

    def test_colour_pictures_stay(self):
        material = self.baked.material("Floor")
        self.assertEqual(material["name"], "Stone")
        texture = self.baked.document["textures"][material["pbrMetallicRoughness"]["baseColorTexture"]["index"]]
        self.assertEqual(self.baked.document["images"][texture["source"]]["name"], "stone")
        self.assertNotIn("normalTexture", material)
        self.assertIn("TEXCOORD_0", self.baked.primitive("Floor")["attributes"])
        self.assertEqual([round(value, 3) for value in
                          self.baked.material("Crate")["pbrMetallicRoughness"]["baseColorFactor"]], [0.5, 0.2, 0.1, 1])

    def test_two_instances_get_their_own_light(self):
        def top(position, normal):
            return normal[1] > 0.9

        self.assertGreater(self.baked.light("PostInSun", top)[0], 2 * self.baked.light("PostInShadow", top)[0])

    def test_a_metal_is_lit_like_other_surfaces(self):
        light = self.baked.light("MetalBox", lambda position, normal: normal[1] > 0.9)
        self.assertAlmostEqual(light[0], 0.426, delta=0.04)
        self.assertAlmostEqual(self.baked.material("MetalBox")["pbrMetallicRoughness"]["baseColorFactor"][0], 0.9, places=3)

    def test_a_colour_that_was_there_is_multiplied_in(self):
        tinted, plain = self.baked.light("Cloth"), self.baked.light("ClothPlain")
        self.assertAlmostEqual(tinted[0], plain[0] / 2, delta=0.02)
        self.assertAlmostEqual(tinted[1], plain[1], delta=0.03)

    def test_alpha_mode_cutoff_and_double_sided_stay(self):
        material = self.baked.material("Cloth")
        self.assertEqual((material["alphaMode"], material["doubleSided"]), ("MASK", True))
        self.assertAlmostEqual(material["alphaCutoff"], 0.3, places=5)

    def test_a_glow_stays_and_takes_no_light(self):
        self.assertEqual([round(value, 2) for value in
                          self.baked.material("Glow")["pbrMetallicRoughness"]["baseColorFactor"]], [1, 0.5, 0, 1])
        for _, _, colour in self.baked.corners("Glow"):
            self.assertGreater(min(colour[:3]), 0.999)

    def test_a_glow_picture_is_lost_and_said(self):
        self.assertRegex(self.bake_run.stdout, r"Sign.*glow|glow.*Sign")
        self.assertEqual(self.baked.material("Sign")["pbrMetallicRoughness"]["baseColorFactor"][0], 0.5)
        self.assertLess(max(self.baked.light("Sign")), 0.6)

    def test_nothing_else_is_left_in_the_folder(self):
        self.assertEqual(os.listdir(self.tmp / "out"), ["baked.glb"])


class HiddenPointTests(BlenderCase):
    """Points that no one sees must not darken the visible part of their face. The sun stands in the south."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        glb = Glb()
        stone = glb.material("Stone", (0.8, 0.8, 0.8, 1))
        glb.node("Floor", glb.mesh((12, 0, 12), stone, TOP))
        glb.node("Wall", glb.mesh((6, 6, 0.5), stone), (0, 3, -5))  # its south face is at z -4.75
        glb.node("Plate", glb.mesh((1.3, 1.5, 0.05), stone), (0, 3, -4.725))
        glb.node("Sunk", glb.mesh((1.3, 2, 1.3), stone), (3, 0.5, 2))  # from 0.5 under the floor to 1.5 over it
        glb.node("Shelf", glb.mesh((3, 0.1, 3), stone), (-3, 0.4, 2))  # the floor under it is in the open
        glb.write(cls.tmp / "hidden.glb")
        cls.write_look("south.json", plain_look(
            sun={"azimuth": 180, "height": 30, "color": "#FFFFFF", "strength": 2, "softness": 1}))
        run = cls.run_look("bake", "south.json", "hidden.glb", "--out", "hidden-baked.glb", "--detail", "0.4")
        if run.returncode:
            raise AssertionError(run.stdout + run.stderr)
        cls.baked = Reader(cls.tmp / "hidden-baked.glb")
        cls.open = cls.baked.light("Floor", lambda position, normal: position[2] > 5 and abs(position[0]) < 2)[0]

    def levels(self, name, where):
        found = [colour[0] for position, normal, colour in self.baked.corners(name) if where(position, normal)]
        self.assertTrue(found, name)
        return found

    def test_the_wall_under_a_thin_plate_is_as_bright_as_beside_it(self):
        beside = self.levels("Wall", lambda p, n: n[2] > 0.9 and 1.2 < abs(p[0]) < 2 and abs(p[1]) < 1)
        under = self.levels("Wall", lambda p, n: n[2] > 0.9 and abs(p[0]) < 0.6 and abs(p[1]) < 0.7)
        middle = sum(beside) / len(beside)
        for value in under:
            self.assertAlmostEqual(value, middle, delta=0.05)

    def test_the_floor_inside_a_sunk_box_takes_the_light_in_front_of_it(self):
        # the first row of points inside the south side, which share triangles with the visible floor
        for value in self.levels("Floor", lambda p, n: abs(p[0] - 3) < 0.6 and 2.26 < p[2] < 2.64):
            self.assertGreater(value, 0.8 * self.open)

    def test_a_wall_under_the_floor_takes_the_light_above_it(self):
        def south(low, high):
            return self.levels("Sunk", lambda p, n: n[2] > 0.9 and low < p[1] + 0.5 < high)

        above = south(0.2, 1.4)
        for value in south(-0.6, -0.01):
            self.assertGreater(value, 0.8 * sum(above) / len(above))

    def test_cast_shadows_stay(self):
        behind = self.levels("Floor", lambda p, n: abs(p[0] - 3) < 0.5 and 0 < p[2] < 1.2)
        under_the_shelf = self.levels("Floor", lambda p, n: abs(p[0] + 3) < 0.8 and 1 < p[2] < 2)
        self.assertLess(max(behind), 0.45 * self.open)
        self.assertLess(max(under_the_shelf), 0.45 * self.open)


class RefusedBakeTests(BlenderCase):
    def test_a_moving_mesh_is_named_and_nothing_is_written(self):
        glb = Glb()
        glb.node("Guard", glb.mesh((1, 1, 1)), skin=0)
        glb.document["nodes"].append({"name": "Hip"})
        glb.document["skins"] = [{"joints": [1]}]
        glb.write(self.tmp / "moving.glb")
        self.write_look("noon.json", plain_look())
        run = self.run_look("bake", "noon.json", "moving.glb", "--out", "moving-baked.glb")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("Guard", run.stderr)
        self.assertFalse((self.tmp / "moving-baked.glb").exists())

    def test_lights_cameras_mirrored_and_unlit_objects_of_the_level(self):
        glb = Glb()
        glb.node("Floor", glb.mesh((8, 0, 8), None, TOP))
        glb.node("Box", glb.mesh((1, 1, 1)), (0, 0.5, 0), scale=[-1, 1, 1])
        sky = glb.material("Sky", (0.2, 0.3, 0.9, 1), extensions={"KHR_materials_unlit": {}})
        glb.node("Card", glb.mesh((1, 1, 1), sky), (0, 0.5, 3))
        document = glb.document
        document["extensionsUsed"] = ["KHR_materials_unlit", "KHR_lights_punctual"]
        document["extensions"] = {"KHR_lights_punctual": {"lights": [{"type": "point", "intensity": 90000}]}}
        document["cameras"] = [{"type": "perspective", "perspective": {"yfov": 1, "znear": 0.1}}]
        document["nodes"] += [{"name": "Bulb", "translation": [0, 3, 0],
                               "extensions": {"KHR_lights_punctual": {"light": 0}}}, {"name": "Cam", "camera": 0}]
        document["scenes"][0]["nodes"] += [3, 4]
        glb.write(self.tmp / "lights.glb")
        self.write_look("dim.json", plain_look())
        run = self.run_look("bake", "dim.json", "lights.glb", "--out", "lights-baked.glb")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        baked = Reader(self.tmp / "lights-baked.glb")
        self.assertEqual(set(baked.nodes), {"Floor", "Box", "Card", "Bulb", "Cam"})
        self.assertEqual(baked.document["extensionsUsed"], ["KHR_materials_unlit"])
        # the light of the file is not used: the far corner has sky 0.108 and sun 0.477 only
        far = baked.light("Floor", lambda position, normal: position[0] < -3 and position[2] < -3)
        self.assertAlmostEqual(far[0], 0.585, delta=0.03)
        self.assertGreater(min(baked.light("Card")), 0.999)
        self.assertEqual(round(baked.material("Card")["pbrMetallicRoughness"]["baseColorFactor"][2], 3), 0.9)

    def test_too_much_light_is_said_with_the_strength_to_lower(self):
        glb = Glb()
        glb.node("Floor", glb.mesh((2, 0, 2), None, TOP))
        glb.write(self.tmp / "floor.glb")
        self.write_look("bright.json", plain_look(sun=dict(plain_look()["sun"], strength=15)))
        run = self.run_look("bake", "bright.json", "floor.glb", "--out", "bright.glb")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("sun.strength", run.stdout)
        self.assertEqual(max(Reader(self.tmp / "bright.glb").light("Floor")), 1)


class ShotTests(BlenderCase):
    """A floor of linear 0.8 and a small plate 20 m above it: the picture against the printed colours."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        glb = Glb()
        white = glb.material("White", (0.8, 0.8, 0.8, 1), extensions={"KHR_materials_specular": {"specularFactor": 0}})
        glb.document["extensionsUsed"] = ["KHR_materials_specular"]
        glb.node("Floor", glb.mesh((80, 0, 80), white, TOP))
        glb.node("Plate", glb.mesh((3, 0.1, 3), white), (0, 20, 0))
        glb.node("COL_roof", glb.mesh((80, 0.1, 80), white), (0, 30, 0))
        glb.write(cls.tmp / "floor.glb")
        sun = {"azimuth": 270, "height": 45, "color": "#FFB873", "strength": 2.4, "softness": 1}
        look = plain_look(sun=sun, sky={"color": "#8FA6D9", "strength": 0.6}, views=[
            {"name": "sun", "eye": [-15, 5, 10], "look_at": [-15, 5, 0], "fov": 10},
            {"name": "shadow", "eye": [20, 0, 10], "look_at": [20, 0, 0], "fov": 4},
            {"name": "sky", "eye": [-15, 5, 10], "look_at": [-35, 5, 25], "fov": 10}])
        cls.look = look
        cls.write_look("open.json", look)
        cls.fog = {"color": "#C9B7B0", "start": 5, "density": 0.1}
        cls.write_look("fog.json", dict(look, fog=cls.fog))
        for name in ("open.json", "fog.json"):
            run = cls.run_look("shot", name, "floor.glb", "out", "--size", "32x24")
            if run.returncode:
                raise AssertionError(run.stdout + run.stderr)
        cls.printed = load(SCRIPT).look_colours(look)

    def middle(self, name):
        width, height, rows = png_pixels(self.tmp / "out" / name)
        self.assertEqual((width, height), (32, 24))
        block = [pixel for row in rows[8:16] for pixel in row[12:20]]
        return [sum(channel) / len(block) for channel in zip(*block)]

    def assert_colour(self, name, wanted):
        found = self.middle(name)
        for one, other in zip(found, wanted):
            self.assertAlmostEqual(one, other, delta=3, msg=f"{name}: {found} is not {wanted}")

    def test_the_printed_colours_are_in_the_picture(self):
        for place in ("sun", "shadow"):
            printed = self.printed[place][0]
            self.assert_colour(f"open-{place}.png", [int(printed[i:i + 2], 16) for i in (1, 3, 5)])

    def screen(self, value):
        return 255 * (12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055)

    def test_the_fog_is_mixed_in_linear_light_and_lights_nothing(self):
        linear = load(LOOK).linear
        amount = 1 - math.exp(-0.1 * 5)
        sky, sun, fog = (linear(part["color"]) for part in (self.look["sky"], self.look["sun"], self.fog))
        floor = [0.8 * (a * 0.6 + b * 2.4 * math.sin(math.radians(45)) / math.pi) for a, b in zip(sky, sun)]
        self.assert_colour("fog-sun.png", [self.screen(a * (1 - amount) + b * amount) for a, b in zip(floor, fog)])

    def test_the_sky_has_its_own_colour_and_no_fog(self):
        wanted = [self.screen(value * 0.6) for value in load(LOOK).linear("#8FA6D9")]
        self.assert_colour("open-sky.png", wanted)
        self.assert_colour("fog-sky.png", wanted)


class NeededBpyTests(unittest.TestCase):
    def test_a_run_that_needs_bpy_fails_without_it_and_another_skips(self):
        with unittest.mock.patch.dict(globals(), runner=lambda: None):
            with unittest.mock.patch.dict(os.environ, GAME_ART_NEEDS_BPY="1"), self.assertRaises(AssertionError):
                BlenderCase.setUpClass()
            with unittest.mock.patch.dict(os.environ, GAME_ART_NEEDS_BPY=""), self.assertRaises(unittest.SkipTest):
                BlenderCase.setUpClass()


class GlowTests(BlenderCase):
    """Plates under the sky only, whose light is 0.108, with glows of several strengths."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        glb = Glb()
        picture = glb.texture("tiles", png(4, 4, lambda x, y: (200, 90, 40)))
        kinds = {"Faint": ((0.5, 0.5, 0.5, 1), None, [0.05, 0.05, 0.05]), "Equal": ((0.5, 0.5, 0.5, 1), None, [0.5] * 3),
                 "FaintPicture": ((1, 1, 1, 1), picture, [0.05, 0, 0]), "StrongPicture": ((1, 1, 1, 1), picture, [1, 1, 1]),
                 "Dark": ((0, 0, 0, 1), None, [0.05, 0.05, 0.05])}
        for index, (name, (colour, texture, glow)) in enumerate(kinds.items()):
            pbr = {"baseColorTexture": texture} if texture else None
            glb.node(name, glb.mesh((2, 0, 2), glb.material(name, colour, pbr=pbr, emissiveFactor=glow), TOP),
                     (index * 20, 0, 0))
        glb.write(cls.tmp / "glow.glb")
        cls.write_look("sky.json", plain_look(sun=dict(plain_look()["sun"], strength=0)))
        run = cls.run_look("bake", "sky.json", "glow.glb", "--out", "glow-baked.glb")
        if run.returncode:
            raise AssertionError(run.stdout + run.stderr)
        cls.baked = Reader(cls.tmp / "glow-baked.glb")

    def colour(self, name):
        return self.baked.material(name)["pbrMetallicRoughness"].get("baseColorFactor", [1, 1, 1, 1])[0]

    def test_a_faint_glow_is_added_and_the_colour_stays(self):
        self.assertAlmostEqual(self.colour("Faint"), 0.5, places=3)
        self.assertAlmostEqual(self.baked.light("Faint")[0] * 0.5, 0.108 * 0.5 + 0.05, delta=0.01)

    def test_a_glow_as_bright_as_the_surface_becomes_its_colour(self):
        self.assertAlmostEqual(self.colour("Equal"), 0.5, places=3)
        self.assertGreater(min(self.baked.light("Equal")), 0.999)
        self.assertAlmostEqual(self.colour("Dark"), 0.05, places=3)
        self.assertGreater(min(self.baked.light("Dark")), 0.999)

    def test_a_colour_picture_stays_under_any_glow(self):
        for name in ("FaintPicture", "StrongPicture"):
            self.assertIn("baseColorTexture", self.baked.material(name)["pbrMetallicRoughness"])
        red, green, _ = self.baked.light("FaintPicture")
        self.assertAlmostEqual(red, 0.158, delta=0.01)
        self.assertAlmostEqual(green, 0.108, delta=0.01)
        self.assertGreater(min(self.baked.light("StrongPicture")), 0.999)


class LampTests(BlenderCase):
    """One lamp 2 m over a floor, without sun and sky."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        glb = Glb()
        glb.node("Floor", glb.mesh((20, 0, 20), None, TOP))
        glb.write(cls.tmp / "dark.glb")
        cls.write_look("lamp.json", plain_look(
            sun=dict(plain_look()["sun"], strength=0), sky={"color": "#FFFFFF", "strength": 0},
            lamps=[{"name": "Lantern", "at": [5, 0, 2], "color": "#FFFFFF", "strength": 100, "radius": 0.1}],
            views=[{"name": "near", "eye": [5, 0, 10], "look_at": [5, 0, 0], "fov": 5},
                   {"name": "far", "eye": [-8, 0, 10], "look_at": [-8, 0, 0], "fov": 5}]))

    def test_the_baked_floor_is_bright_under_the_lamp_only(self):
        run = self.run_look("bake", "lamp.json", "dark.glb", "--out", "lamp.glb")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        baked = Reader(self.tmp / "lamp.glb")
        near = baked.light("Floor", lambda p, n: math.hypot(p[0] - 5, p[2]) < 1)
        far = baked.light("Floor", lambda p, n: p[0] < -7 and abs(p[2]) < 1)
        self.assertGreater(near[0], 0.1)
        self.assertGreater(near[0], 30 * far[0])

    def test_the_picture_is_bright_under_the_lamp_only(self):
        run = self.run_look("shot", "lamp.json", "dark.glb", "out", "--size", "32x24")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        near, far = (png_pixels(self.tmp / f"out/lamp-{name}.png")[2][12][16][0] for name in ("near", "far"))
        self.assertGreater(near, 100)
        self.assertLess(far, 40)


class AlphaFogTests(BlenderCase):
    def test_fog_covers_only_what_is_there_of_a_clear_surface(self):
        glb = Glb()
        for name, x, alpha in (("Clear", -20, 0), ("Half", 20, 0.5)):
            material = glb.material(name, (0.8, 0.8, 0.8, alpha), alphaMode="BLEND")
            glb.node(name, glb.mesh((10, 10, 0), material, FACES[4:5]), (x, 50, 0))
        glb.write(self.tmp / "panes.glb")
        views = [{"name": name, "eye": [x, 20, 50], "look_at": [x, 0, 50], "fov": 5}
                 for name, x in (("clear", -20), ("half", 20))]
        look = plain_look(sky={"color": "#8FA6D9", "strength": 0.6}, views=views,
                          fog={"color": "#C9B7B0", "start": 0, "density": 1})
        self.write_look("thick.json", look)
        run = self.run_look("shot", "thick.json", "panes.glb", "out", "--size", "32x24")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        linear = load(LOOK).linear
        sky, fog = [value * 0.6 for value in linear("#8FA6D9")], linear("#C9B7B0")
        for name, wanted in (("clear", sky), ("half", [(a + b) / 2 for a, b in zip(sky, fog)])):
            pixel = png_pixels(self.tmp / f"out/thick-{name}.png")[2][12][16]
            for one, value in zip(pixel, wanted):
                self.assertAlmostEqual(one, 255 * (1.055 * value ** (1 / 2.4) - 0.055), delta=3, msg=name)


class TriangleCapTests(BlenderCase):
    def test_a_level_too_large_for_the_detail_is_refused_at_once(self):
        glb = Glb()
        glb.node("Plain", glb.mesh((1000, 0, 1000), None, TOP))
        glb.write(self.tmp / "plain.glb")
        self.write_look("noon.json", plain_look())
        run = self.run_look("bake", "noon.json", "plain.glb", "--out", "plain-baked.glb", "--detail", "0.5")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("3,000,000", run.stderr)
        self.assertIn("--detail", run.stderr)
        self.assertFalse((self.tmp / "plain-baked.glb").exists())


# --- material put ---------------------------------------------------------------------------------

PUT_ON = SKILLS / "scene-look/scripts/put_on.py"


def write_set(folder, metres, colour):
    """A small set as `material.py` writes it."""
    folder.mkdir(parents=True)
    for part, pixel in (("basecolor", colour), ("normal", (128, 128, 255)), ("orm", (250, 200, 0))):
        (folder / f"{part}.png").write_bytes(png(16, 16, lambda x, y: pixel))
    info = {"version": 1, "name": folder.name, "metres": metres, "source": "made", "author": "own",
            "licence": "not stated", "url": "", "estimated": []}
    (folder / "material.json").write_text(json.dumps(info), encoding="utf-8")


class PutCommandTests(CommandCase):
    def setUp(self):
        super().setUp()
        self.fake("uv")
        self.write({"art/cobble": ["Quay*", "Bridge"], "art/plaster": ["House"]}, "sets.json")
        for name in ("cobble", "plaster"):
            write_set(self.tmp / "art" / name, 2, (200, 90, 40))

    def put(self, *args, **env):
        return subprocess.run([sys.executable, str(SCRIPT), "material", "put", *args], env=dict(self.env, **env),
                              cwd=str(self.tmp), capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)

    def test_each_set_is_checked_and_then_blender_runs_the_script(self):
        run = self.put("level.glb", "sets.json", "--out", "new.glb")
        self.assertEqual(run.returncode, 0, run.stderr)
        first, second, last = self.calls()
        for call, folder in ((first, "art/cobble"), (second, "art/plaster")):
            self.assertEqual(call["prog"], "uv")
            self.assertEqual(call["argv"][-3:], [str(SKILLS / "scene-look/scripts/material.py"), "check", folder])
        self.assertEqual(last, {"prog": "blender", "argv": [
            "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(PUT_ON), "--",
            "level.glb", "sets.json", "--out", "new.glb"]})

    def test_a_refused_set_stops_it(self):
        self.assertEqual(self.put("level.glb", "sets.json", "--out", "new.glb", FAKE_EXIT="1").returncode, 1)
        self.assertEqual(len(self.calls()), 1)

    def test_without_uv_it_says_so_and_starts_nothing(self):
        (self.tmp / "bin/uv").unlink()
        run = self.put("level.glb", "sets.json", "--out", "new.glb")
        self.assertEqual(run.returncode, 1)
        self.assertIn("astral.sh/uv", run.stderr)
        self.assertEqual(self.calls(), [])

    def test_wrong_files_are_named_and_start_nothing(self):
        self.write("{", "broken.json")
        self.write([], "list.json")
        self.write({}, "empty.json")
        self.write({"art/cobble": "Quay"}, "text.json")
        self.write({"art/cobble": [""]}, "blank.json")
        self.write({"art/gone": ["Quay"]}, "gone-set.json")
        (self.tmp / "level.obj").write_bytes(b"x")
        for args, words in ((("gone.glb", "sets.json", "--out", "new.glb"), "gone.glb"),
                            (("level.obj", "sets.json", "--out", "new.glb"), "level.obj"),
                            (("level.glb", "sets.json", "--out", "./level.glb"), "level.glb"),
                            (("level.glb", "broken.json", "--out", "new.glb"), "broken.json"),
                            (("level.glb", "list.json", "--out", "new.glb"), "list.json"),
                            (("level.glb", "empty.json", "--out", "new.glb"), "empty.json"),
                            (("level.glb", "text.json", "--out", "new.glb"), "art/cobble"),
                            (("level.glb", "blank.json", "--out", "new.glb"), "art/cobble"),
                            (("level.glb", "gone-set.json", "--out", "new.glb"), "art/gone")):
            with self.subTest(args):
                run = self.put(*args)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertIn(words, run.stderr)
                self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(self.calls(), [])

    def test_wrong_arguments_exit_2(self):
        for args in ((), ("level.glb",), ("level.glb", "sets.json"), ("level.glb", "sets.json", "--out", "new.gltf")):
            self.assertEqual(self.put(*args).returncode, 2)
        self.assertEqual(self.calls(), [])


class AssignTests(unittest.TestCase):
    """Which set goes on which mesh; needs no bpy."""

    def test_names_and_patterns(self):
        assign = load(PUT_ON).assign
        sets = {"cobble": ["Quay*", "Quay_A"], "plaster": ["House"]}
        self.assertEqual(assign(sets, ["Quay_A", "Quay_B", "House", "house", "Tree"]),
                         ({"Quay_A": "cobble", "Quay_B": "cobble", "House": "plaster"}, []))

    def test_every_problem_is_named(self):
        assign = load(PUT_ON).assign
        _, problems = assign({"cobble": ["Quay*", "Gone"], "plaster": ["*_A", "Lost*"]}, ["Quay_A", "Quay_B"])
        self.assertEqual(len(problems), 3, problems)
        for words in ("Gone", "Lost*", "Quay_A"):
            self.assertIn(words, " ".join(problems))


class PutCase(BlenderCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        write_set(cls.tmp / "art/cobble", 2, (200, 90, 40))
        write_set(cls.tmp / "art/plaster", 0.5, (220, 220, 210))

    @classmethod
    def run_script(cls, script, *args):
        words = [str(script) if word == str(LOOK) else word for word in runner()]
        return subprocess.run([*words, *args], cwd=str(cls.tmp), capture_output=True, text=True, timeout=110,
                              stdin=subprocess.DEVNULL)

    @classmethod
    def put(cls, source, sets, out):
        (cls.tmp / "sets.json").write_text(json.dumps(sets), encoding="utf-8")
        return cls.run_script(PUT_ON, source, "sets.json", "--out", out)

    def assert_tile(self, reader, name, metres):
        """Every edge is as long on the picture as in the world."""
        attributes = reader.primitive(name)["attributes"]
        points, uvs = reader.numbers(attributes["POSITION"]), reader.numbers(attributes["TEXCOORD_0"])
        corners = [int(row[0]) for row in reader.numbers(reader.primitive(name)["indices"])]
        for i in range(0, len(corners), 3):
            for a, b in ((0, 1), (1, 2), (2, 0)):
                one, other = corners[i + a], corners[i + b]
                self.assertAlmostEqual(math.dist(points[one], points[other]),
                                       math.dist(uvs[one], uvs[other]) * metres, places=4)

    def assert_set(self, reader, name, folder):
        material = reader.material(name)
        self.assertEqual(material["name"], folder)
        pbr = material["pbrMetallicRoughness"]
        self.assertEqual(material["occlusionTexture"]["index"], pbr["metallicRoughnessTexture"]["index"])
        document = reader.document
        for texture, part in ((pbr["baseColorTexture"], "basecolor"), (material["normalTexture"], "normal"),
                              (pbr["metallicRoughnessTexture"], "orm")):
            image = document["images"][document["textures"][texture["index"]]["source"]]
            view = document["bufferViews"][image["bufferView"]]
            self.assertIn(part, image["name"])
            self.assertEqual(load(SCRIPT).image_size(reader.binary[view.get("byteOffset", 0):][:view["byteLength"]]),
                             (16, 16))


BLEND = """
import bpy, sys
bpy.ops.wm.read_factory_settings(use_empty=True)
link = bpy.context.scene.collection.objects.link
def box(name, size, at, material):
    x, y, z = (value / 2 for value in size)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(a * x, b * y, c * z) for c in (-1, 1) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))], [],
                     [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
    mesh.materials.append(bpy.data.materials.get(material) or bpy.data.materials.new(material))
    made = bpy.data.objects.new(name, mesh)
    made.location = at
    link(made)
    return made
floor = box("Floor", (4, 4, 0.2), (2, 2, -0.1), "Old")
floor["walk"] = 7
row = floor.modifiers.new("Row", "ARRAY")
row.count, row.use_relative_offset, row.use_constant_offset = 2, False, True
row.constant_offset_displace = (4, 0, 0)
wall = box("Wall", (4, 0.5, 2), (2, 0, 1), "Old")
other = bpy.data.objects.new("Wall_B", wall.data)
other.location, other.rotation_euler = (0.3, 2, 1), (0, 0, 1.5707963)
link(other)
door = box("Door", (1, 0.1, 2), (5, 0, 1), "Wood")
thick = door.modifiers.new("Row", "ARRAY")
thick.count = 3
for frame, turn in ((1, 0), (20, 1.5)):
    door.rotation_euler.z = turn
    door.keyframe_insert("rotation_euler", frame=frame)
bpy.context.scene.frame_set(1)
box("Cutter", (1, 1, 1), (2, 2, 1), "Old").hide_render = True
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""


class PutOnBlendTests(PutCase):
    """One put on a .blend with two instances, modifiers, an extra, an animation and a hidden cutter."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        (cls.tmp / "make.py").write_text(BLEND, encoding="utf-8")
        made = cls.run_script(cls.tmp / "make.py", str(cls.tmp / "level.blend"))
        before = (cls.tmp / "level.blend").read_bytes()
        cls.put_run = cls.put("level.blend", {"art/cobble": ["Floor"], "art/plaster": ["Wall*"]}, "out/new.glb")
        if cls.put_run.returncode:
            raise AssertionError(made.stdout + made.stderr + cls.put_run.stdout + cls.put_run.stderr)
        cls.same = before == (cls.tmp / "level.blend").read_bytes()
        cls.new = Reader(cls.tmp / "out/new.glb")

    def test_the_source_is_unchanged_and_nothing_else_is_written(self):
        self.assertTrue(self.same)
        self.assertEqual(os.listdir(self.tmp / "out"), ["new.glb"])

    def test_both_sets_are_on_at_their_size_in_metres(self):
        for name, folder, metres in (("Floor", "cobble", 2), ("Wall", "plaster", 0.5), ("Wall_B", "plaster", 0.5)):
            with self.subTest(name):
                self.assert_set(self.new, name, folder)
                self.assert_tile(self.new, name, metres)

    def test_the_modifier_is_applied_before_the_projection(self):
        attributes = self.new.primitive("Floor")["attributes"]
        points, normals, uvs = (self.new.numbers(attributes[key]) for key in ("POSITION", "NORMAL", "TEXCOORD_0"))
        uvs = [uv for uv, normal in zip(uvs, normals) if normal[1] > 0.9]
        self.assertAlmostEqual(max(p[0] for p in points) - min(p[0] for p in points), 8, places=4)
        self.assertAlmostEqual(max(uv[0] for uv in uvs) - min(uv[0] for uv in uvs), 4, places=4)

    def test_instances_stand_elsewhere_on_the_picture(self):
        self.assertNotEqual(self.new.nodes["Wall"]["mesh"], self.new.nodes["Wall_B"]["mesh"])
        one, other = (sorted(self.new.numbers(self.new.primitive(name)["attributes"]["TEXCOORD_0"]))
                      for name in ("Wall", "Wall_B"))
        self.assertGreater(max(math.dist(a, b) for a, b in zip(one, other)), 0.1)

    def test_names_extras_animation_and_other_materials_stay(self):
        self.assertEqual(set(self.new.nodes), {"Floor", "Wall", "Wall_B", "Door"})
        self.assertIn("Cutter", self.put_run.stdout)
        self.assertEqual(self.new.nodes["Floor"]["extras"]["walk"], 7)
        self.assertEqual(self.new.material("Door")["name"], "Wood")
        points = self.new.numbers(self.new.primitive("Door")["attributes"]["POSITION"])
        self.assertAlmostEqual(max(p[0] for p in points) - min(p[0] for p in points), 3, places=4)
        targets = {self.new.document["nodes"][channel["target"]["node"]]["name"]
                   for animation in self.new.document["animations"] for channel in animation["channels"]}
        self.assertEqual(targets, {"Door"})


class PutOnGlbTests(PutCase):
    def level(self):
        glb = Glb()
        cloth = glb.material("Cloth", pbr={"baseColorTexture": glb.texture("weave", png(8, 8, lambda x, y: (9, 200, 9)))})
        glb.node("Floor", glb.mesh((4, 0, 4), cloth, TOP, colour=(0.5, 1, 1, 1)), extras={"walk": True})
        glb.node("Rug", glb.mesh((1, 0, 1), cloth, TOP, colour=(1, 0.5, 1, 1)), (0, 1, 0))
        glb.write(self.tmp / "level.glb")
        return (self.tmp / "level.glb").read_bytes()

    def test_vertex_colours_extras_and_other_materials_stay(self):
        before = self.level()
        run = self.put("level.glb", {"art/cobble": ["Floor"]}, "new.glb")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual((self.tmp / "level.glb").read_bytes(), before)
        new = Reader(self.tmp / "new.glb")
        self.assert_set(new, "Floor", "cobble")
        self.assert_tile(new, "Floor", 2)
        for name, channel in (("Floor", 0), ("Rug", 1)):
            for _, _, colour in new.corners(name):
                self.assertAlmostEqual(colour[channel], 0.5, delta=0.01)
        self.assertEqual(new.nodes["Floor"]["extras"], {"walk": True})
        rug = new.material("Rug")
        self.assertEqual(rug["name"], "Cloth")
        self.assertIn("baseColorTexture", rug["pbrMetallicRoughness"])

    def test_a_wrong_name_writes_nothing(self):
        before = self.level()
        for sets, words in (({"art/cobble": ["Floor", "Roof*"]}, "Roof*"),
                            ({"art/cobble": ["Floor"], "art/plaster": ["F*"]}, "Floor")):
            with self.subTest(words):
                run = self.put("level.glb", sets, "wrong.glb")
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertIn(words, run.stderr)
                self.assertNotIn("Traceback", run.stderr)
                self.assertFalse((self.tmp / "wrong.glb").exists())
        self.assertEqual((self.tmp / "level.glb").read_bytes(), before)


# look.py without the step that lights hidden points like their neighbours
RAW = """
import sys
sys.path.insert(0, {folder!r})
import look
look.hidden_points = lambda points, normals, *rest: [False] * len(points)
look.main(sys.argv)
"""


class RoomTests(PutCase):
    """Lit rooms: what hides nothing must keep its light."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        (cls.tmp / "raw.py").write_text(RAW.format(folder=str(LOOK.parent)), encoding="utf-8")
        house = Glb()
        for name, size, at in (("Ground", (16, 0.2, 16), (0, -0.1, 0)), ("WallN", (6, 3, 0.3), (0, 1.5, -3)),
                               ("WallE", (0.3, 3, 6.3), (3, 1.5, 0)), ("WallW", (0.3, 3, 6.3), (-3, 1.5, 0)),
                               ("WallS1", (2.25, 3, 0.3), (-1.875, 1.5, 3)), ("WallS2", (2.25, 3, 0.3), (1.875, 1.5, 3)),
                               ("Lintel", (1.5, 0.8, 0.3), (0, 2.6, 3)), ("Roof", (6.6, 0.3, 6.6), (0, 3.15, 0)),
                               ("Plate", (1.1, 1.3, 0.05), (0, 1.4, -2.825))):
            house.node(name, house.mesh(size), at)
        house.write(cls.tmp / "house.glb")
        hall = Glb()
        for name, size, at in (("Ground", (7, 0.3, 7), (0, -0.15, 0)), ("WallN", (7, 3, 0.3), (0, 1.5, -3)),
                               ("WallE", (0.3, 3, 7), (3, 1.5, 0)), ("WallW", (0.3, 3, 7), (-3, 1.5, 0)),
                               ("WallS", (7, 3, 0.3), (0, 1.5, 3)), ("Roof", (7, 0.3, 7), (0, 3.15, 0))):
            hall.node(name, hall.mesh(size), at)
        hall.write(cls.tmp / "hall.glb")
        cls.write_look("lamp.json", plain_look(
            sun=dict(plain_look()["sun"], azimuth=250, height=40, strength=1),
            lamps=[{"name": "Lantern", "at": [-1, -0.6, 2.2], "color": "#FFFFFF", "strength": 40, "radius": 0.1}]))
        cls.levels = {}
        for name in ("house", "hall"):
            for script, kind in ((LOOK, "bake"), (cls.tmp / "raw.py", "raw")):
                run = cls.run_script(script, "bake", "lamp.json", f"{name}.glb", "--out", f"{name}-{kind}.glb")
                if run.returncode:
                    raise AssertionError(run.stdout + run.stderr)
                cls.levels[name, kind] = Reader(cls.tmp / f"{name}-{kind}.glb")

    def points(self, level, name, where):
        """{position: light} of the points that `where` accepts."""
        for kind in ("bake", "raw"):
            yield {tuple(round(value, 3) for value in p): c[0]
                   for p, n, c in self.levels[level, kind].corners(name) if where(p, n)}

    def test_the_open_floor_of_a_room_keeps_its_light(self):
        for level in ("house", "hall"):
            with self.subTest(level):
                baked, raw = self.points(level, "Ground", lambda p, n: n[1] > 0.9 and max(abs(p[0]), abs(p[2])) < 2.8)
                self.assertGreater(len(baked), 50)
                self.assertGreater(max(raw.values()), 2 * min(raw.values()))  # the lamp makes a pool
                for place, light in raw.items():
                    self.assertAlmostEqual(baked[place], light, delta=0.04, msg=place)

    def test_the_walls_have_no_dark_rim(self):
        for level in ("house", "hall"):
            with self.subTest(level):
                # inner face of the west wall; the lowest and the highest row lie at the floor and the roof
                baked, _ = self.points(level, "WallW", lambda p, n: n[0] > 0.9 and abs(p[2]) < 2.5)
                inner = [light for (x, y, z), light in baked.items() if abs(y) < 1.2]
                outer = [light for (x, y, z), light in baked.items() if abs(y) > 1.4]
                self.assertTrue(outer)
                self.assertGreater(min(outer), 0.6 * min(inner))

    def test_the_floor_in_the_wall_takes_the_light_of_the_room(self):
        baked, raw = self.points("hall", "Ground", lambda p, n: n[1] > 0.9 and -3.1 < p[0] < -2.86 and abs(p[2]) < 2)
        self.assertTrue(baked)
        self.assertLess(min(raw.values()), 0.01)
        self.assertGreater(min(baked.values()), 0.1)

    def test_the_wall_under_a_plate_is_lit(self):
        baked, raw = self.points("house", "WallN", lambda p, n: n[2] > 0.9 and abs(p[0]) < 0.5 and abs(p[1] + 0.1) < 0.6)
        self.assertLess(min(raw.values()), 0.01)
        self.assertGreater(min(baked.values()), 0.1)


class BrightLightTests(BlenderCase):
    """Light over 1 is scaled down with its hue, and the message names what made it."""

    def bake(self, name, look, *nodes):
        glb = Glb()
        for node, size, at in nodes:
            glb.node(node, glb.mesh(size, None, TOP if size[1] == 0 else FACES), at)
        glb.write(self.tmp / f"{name}.glb")
        self.write_look(f"{name}.json", look)
        run = self.run_look("bake", f"{name}.json", f"{name}.glb", "--out", f"{name}-baked.glb")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run, Reader(self.tmp / f"{name}-baked.glb")

    def test_the_hue_of_a_lamp_stays(self):
        lamp = {"name": "Lantern", "at": [0, 0, 1], "color": "#FFC27A", "strength": 400, "radius": 0.1}
        run, baked = self.bake("warm", plain_look(sun=dict(plain_look()["sun"], strength=0), lamps=[lamp],
                                                  sky={"color": "#FFFFFF", "strength": 0}), ("Floor", (4, 0, 4), (0, 0, 0)))
        light = baked.light("Floor", lambda p, n: math.hypot(p[0], p[2]) < 0.6)
        wanted = load(LOOK).linear("#FFC27A")
        for one, other in zip(light, wanted):
            self.assertAlmostEqual(one, other, delta=0.02)
        self.assertRegex(run.stdout, r"lamps\[0\]\.strength.*Lantern")
        self.assertNotIn("sun.strength", run.stdout)

    def test_the_sun_is_named_when_it_makes_it(self):
        run, _ = self.bake("shade", plain_look(sun=dict(plain_look()["sun"], height=90, strength=12)),
                           ("Floor", (4, 0, 4), (0, 0, 0)), ("Roof", (8, 0.2, 8), (0, 3, 0)))
        self.assertIn("sun.strength", run.stdout)


class WarningTests(PutCase):
    def setUp(self):
        glb = Glb()
        glb.node("Floor", glb.mesh((4, 0, 4), None, TOP))
        glb.node("Post", glb.mesh((0.4, 2, 0.4)), (0, 1, 0))
        glb.write(self.tmp / "post.glb")
        lamps = [{"name": name, "at": at, "color": "#FFC27A", "strength": 10, "radius": 0.05}
                 for name, at in (("Buried", [0, 0, 1.5]), ("Free", [1, 1, 1.5]))]
        self.write_look("lamps.json", plain_look(lamps=lamps))

    def test_a_lamp_inside_a_mesh_is_named_with_the_mesh(self):
        for args in (("shot", "lamps.json", "post.glb", "out", "--size", "16x12"),
                     ("bake", "lamps.json", "post.glb", "--out", "post-baked.glb")):
            with self.subTest(args[0]):
                run = self.run_look(*args)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                line, = [line for line in run.stdout.splitlines() if "Buried" in line]
                self.assertIn("Post", line)
                self.assertNotIn("Free", run.stdout)

    def test_a_level_that_is_baked_already_is_said(self):
        self.assertEqual(self.run_look("bake", "lamps.json", "post.glb", "--out", "once.glb").returncode, 0)
        run = self.run_look("bake", "lamps.json", "once.glb", "--out", "twice.glb")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertRegex(run.stdout, r"once\.glb is baked already.*old light")
        once, twice = (Reader(self.tmp / name).light("Floor") for name in ("once.glb", "twice.glb"))
        for one, other in zip(once, twice):
            self.assertAlmostEqual(one, other, delta=0.02)

    def test_folders_with_braces_work(self):
        folder = self.tmp / "a{c}{{d}"
        folder.mkdir(exist_ok=True)
        for name in ("post.glb", "lamps.json"):
            shutil.copy(self.tmp / name, folder / name)
        run = self.run_look("shot", "a{c}{{d}/lamps.json", "a{c}{{d}/post.glb", "a{c}{{d}/out", "--size", "16x12")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(os.listdir(folder / "out"), ["lamps-top.png"])
        run = self.run_look("bake", "a{c}{{d}/lamps.json", "a{c}{{d}/post.glb", "--out", "a{c}{{d}/baked/b.glb")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(os.listdir(folder / "baked"), ["b.glb"])


class SameFileTests(CommandCase):
    """A hard link stands for the other spelling of a name on a disk that ignores case."""

    def test_the_source_under_another_name_is_refused(self):
        self.fake("uv")
        os.link(self.tmp / "level.glb", self.tmp / "LEVEL.glb")
        write_set(self.tmp / "art/cobble", 2, (200, 90, 40))
        self.write({"art/cobble": ["Quay"]}, "sets.json")
        for args in (("look", "bake", "dusk.json", "level.glb", "--out", "LEVEL.glb"),
                     ("material", "put", "level.glb", "sets.json", "--out", "LEVEL.glb")):
            with self.subTest(args[0]):
                run = subprocess.run([sys.executable, str(SCRIPT), *args], env=self.env, cwd=str(self.tmp),
                                     capture_output=True, text=True, timeout=60)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertIn("LEVEL.glb", run.stderr)
        self.assertEqual(self.calls(), [])

    def test_the_scripts_refuse_it_too(self):
        glb = Glb()
        glb.node("Quay", glb.mesh((1, 1, 1)))
        glb.write(self.tmp / "level.glb")
        os.link(self.tmp / "level.glb", self.tmp / "LEVEL.glb")
        self.write({"art/cobble": ["Quay"]}, "sets.json")
        for script, args in ((LOOK, ("bake", "dusk.json", "level.glb", "--out", "LEVEL.glb")),
                             (PUT_ON, ("level.glb", "sets.json", "--out", "LEVEL.glb"))):
            with self.subTest(script.name):
                run = subprocess.run([sys.executable, str(script), "--", *args], cwd=str(self.tmp),
                                     capture_output=True, text=True, timeout=60)
                self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                self.assertIn("LEVEL.glb", run.stderr)
                self.assertNotIn("Traceback", run.stderr)


HIDDEN_BLEND = BLEND.replace("bpy.ops.wm.save_as_mainfile", """
def into(name, obj):
    folder = bpy.data.collections.get(name) or bpy.data.collections.new(name)
    if folder.name not in bpy.context.scene.collection.children:
        bpy.context.scene.collection.children.link(folder)
    bpy.context.scene.collection.objects.unlink(obj)
    folder.objects.link(obj)
    folder.hide_render = True
into("Cutters", box("Knife", (1, 1, 1), (2, 0, 1), "Old"))
into("Cutters", box("COL_Wall", (4, 0.5, 2), (2, 0, 1), "Old"))
box("UCX_Floor", (4, 4, 0.2), (2, 2, -0.1), "Old").hide_render = True
box("Chest", (1, 1, 1), (9, 0, 1), "plaster")
cut = bpy.data.objects["Wall"].modifiers.new("Cut", "BOOLEAN")
cut.object, cut.operation = bpy.data.objects["Knife"], "DIFFERENCE"
bpy.ops.wm.save_as_mainfile""")


class HiddenObjectTests(PutCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        (cls.tmp / "make.py").write_text(HIDDEN_BLEND, encoding="utf-8")
        made = cls.run_script(cls.tmp / "make.py", str(cls.tmp / "level.blend"))
        if not (cls.tmp / "level.blend").is_file():
            raise AssertionError(made.stdout + made.stderr)

    def test_a_cutter_in_a_hidden_collection_goes_and_colliders_stay(self):
        run = self.put("level.blend", {"art/plaster": ["Wall"]}, "new.glb")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        new = Reader(self.tmp / "new.glb")
        self.assertEqual(set(new.nodes), {"Floor", "Wall", "Wall_B", "Door", "Chest", "COL_Wall", "UCX_Floor"})
        self.assertIn("Knife", run.stdout)
        self.assertGreater(len(new.numbers(new.primitive("Wall")["indices"])), 36)  # the cut is there

    def test_the_material_of_a_set_keeps_the_name_of_its_folder(self):
        run = self.put("level.blend", {"art/plaster": ["Wall"]}, "named.glb")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        new = Reader(self.tmp / "named.glb")
        self.assert_set(new, "Wall", "plaster")
        self.assertNotEqual(new.material("Chest")["name"], "plaster")
        self.assertNotIn("baseColorTexture", new.material("Chest")["pbrMetallicRoughness"])

    def test_a_hidden_object_in_the_sets_file_is_said_to_be_hidden(self):
        for name in ("Cutter", "Knife"):
            run = self.put("level.blend", {"art/plaster": [name]}, "wrong.glb")
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            self.assertRegex(run.stderr, rf"{name}.*hidden from renders")
            self.assertFalse((self.tmp / "wrong.glb").exists())


class OwnColourTests(BlenderCase):
    """Bounced light has the colour of what it comes from; the stored light leaves the lit surface's own out."""

    def bake(self, name, look, glb):
        glb.write(self.tmp / f"{name}.glb")
        self.write_look(f"{name}.json", look)
        run = self.run_look("bake", f"{name}.json", f"{name}.glb", "--out", f"{name}-baked.glb")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return Reader(self.tmp / f"{name}-baked.glb")

    def test_a_closed_grey_room_looks_like_its_picture(self):
        glb = Glb()
        grey = glb.material("Grey", (0.3, 0.3, 0.3, 1), extensions={"KHR_materials_specular": {"specularFactor": 0}})
        glb.document["extensionsUsed"] = ["KHR_materials_specular"]
        for name, size, at in (("Ground", (7, 0.3, 7), (0, -0.15, 0)), ("WallN", (7, 3, 0.3), (0, 1.5, -3)),
                               ("WallE", (0.3, 3, 7), (3, 1.5, 0)), ("WallW", (0.3, 3, 7), (-3, 1.5, 0)),
                               ("WallS", (7, 3, 0.3), (0, 1.5, 3)), ("Roof", (7, 0.3, 7), (0, 3.15, 0))):
            glb.node(name, glb.mesh(size, grey), at)
        # two points of the floor and three of the walls, each at least 0.9 m from an edge of the room
        places = {"floor1": [1.5, 1.2, 0], "floor2": [-1.5, -1.5, 0], "east": [2.85, 0.5, 1.5],
                  "north": [-0.8, -2.85, 1.3], "south": [1, 2.85, 1.6]}
        look = plain_look(lamps=[{"name": "Lamp", "at": [-0.5, 0.4, 2], "color": "#FFFFFF", "strength": 40,
                                  "radius": 0.1}],
                          views=[{"name": name, "eye": [0.3, 0.2, 1.4], "look_at": at, "fov": 8}
                                 for name, at in places.items()])
        self.bake("grey", look, glb)
        for level in ("grey", "grey-baked"):
            run = self.run_look("shot", "grey.json", f"{level}.glb", f"out-{level}", "--size", "32x24")
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        for name in places:
            pictures = (png_pixels(self.tmp / f"out-{level}" / f"grey-{name}.png")[2] for level in ("grey", "grey-baked"))
            lit, baked = (sum(pixel[0] for row in rows for pixel in row) / (32 * 24) for rows in pictures)
            self.assertGreater(lit, 40, name)
            self.assertAlmostEqual(baked, lit, delta=6, msg=name)  # of 255 levels on screen

    def test_a_red_wall_tints_the_white_floor_beside_it(self):
        picture = png(4, 4, lambda x, y: (230, 10, 10))
        for kind in ("factor", "corner colour", "picture", "metal"):
            with self.subTest(kind):
                glb = Glb()
                red, colour = (0.8, 0.02, 0.02, 1), None
                if kind == "corner colour":
                    wall, colour = glb.material("Wall"), red
                elif kind == "picture":
                    wall = glb.material("Wall", pbr={"baseColorTexture": glb.texture("red", picture)})
                else:
                    wall = glb.material("Wall", red, metal=int(kind == "metal"))
                glb.node("Floor", glb.mesh((6, 0, 6), glb.material("White"), TOP))
                glb.node("Wall", glb.mesh((0.3, 3, 6), wall, colour=colour), (-2, 1.5, 0))
                baked = self.bake("red", plain_look(sun=dict(plain_look()["sun"], azimuth=90, strength=2)), glb)
                near = baked.light("Floor", lambda p, n: -1.8 < p[0] < -1.2 and abs(p[2]) < 1.5)
                far = baked.light("Floor", lambda p, n: p[0] > 2.5 and abs(p[2]) < 1.5)
                self.assertGreater(near[0], 1.5 * near[1])
                self.assertLess(far[0], 1.1 * far[1])  # a render of this scene has 1.065 here, and 1.75 near the wall
                # its own colour is not in its light: only the white floor and the sky light the wall
                if kind != "corner colour":
                    light = baked.light("Wall", lambda p, n: n[0] > 0.9 and abs(p[1]) < 1)
                    self.assertAlmostEqual(light[0], light[1], delta=0.02)
                    self.assertGreater(light[1], 0.3)

    def test_a_black_surface_has_the_light_of_a_white_one(self):
        glb = Glb()
        for index, (name, value) in enumerate((("White", 1), ("Dark", 0.002), ("Black", 0))):
            glb.node(name, glb.mesh((2, 0, 2), glb.material(name, (value, value, value, 1)), TOP), (index * 9, 0, 0))
        baked = self.bake("black", plain_look(), glb)
        white = baked.light("White")[0]
        for name in ("Dark", "Black"):
            for _, _, colour in baked.corners(name):
                self.assertAlmostEqual(colour[0], white, delta=0.02, msg=name)

    def test_a_glow_over_one_keeps_its_hue(self):
        glb = Glb()
        glb.node("Window", glb.mesh((1, 1, 1), glb.material(
            "Window", (0.8, 0.8, 0.8, 1), emissiveFactor=[1, 0.45, 0.08],
            extensions={"KHR_materials_emissive_strength": {"emissiveStrength": 3}})))
        glb.document["extensionsUsed"] = ["KHR_materials_emissive_strength"]
        found = self.bake("window", plain_look(), glb).material("Window")["pbrMetallicRoughness"]["baseColorFactor"]
        for one, other in zip(found, (1, 0.45, 0.08)):
            self.assertAlmostEqual(one, other, delta=0.01)


if __name__ == "__main__":
    unittest.main()
