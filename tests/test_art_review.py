"""The art review's squint (docs/specs/game-art, Architecture 12, Story 21).

`game_art.py squint PICTURE --out FILE.png` runs plugins/game-art/skills/art-review/scripts/squint.py through uv,
as `material` does. Two kinds of test here:

(a) The script itself, imported from its file: the numbers of hand-made pictures, the panels, the failure rows.
(b) The wrapper in game_art.py, run as a command with a fake `uv` on PATH that records its arguments.

Pillow and NumPy are needed, as in test_scene_material.py: without them this file is skipped, and with CI set it
fails, so that CI never skips it silently.
"""
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import numpy as np
    from PIL import Image
except ImportError as error:
    if os.environ.get("CI"):
        raise
    raise unittest.SkipTest(f"Pillow and NumPy are needed for this file: {error}")

ROOT = Path(__file__).resolve().parents[1]
SQUINT = ROOT / "plugins/game-art/skills/art-review/scripts/squint.py"
GAME_ART = ROOT / "plugins/game-art/skills/director/scripts/game_art.py"

# The checker that stands for transparency is two greys of its own, not tone greys.
CHECK_LIGHT, CHECK_DARK = 200, 100
TONE_DARK, TONE_MIDDLE, TONE_LIGHT = 0, 128, 255


def load_squint():
    spec = importlib.util.spec_from_file_location("squint", SQUINT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


squint = load_squint()


def solid(width, height, value, alpha=255):
    return np.full((height, width, 4), [value, value, value, alpha], dtype=np.uint8)


def bands(greys, width=9, height=3):
    """Three equal bands of the given greys, left to right, all opaque."""
    picture = np.zeros((height, width, 4), dtype=np.uint8)
    picture[:, :, 3] = 255
    third = width // 3
    for index, grey in enumerate(greys):
        picture[:, index * third:(index + 1) * third, :3] = grey
    return picture


class TempCase(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()

    def save(self, name, array):
        path = self.tmp / name
        Image.fromarray(array, "RGBA").save(path)
        return path

    def run_squint(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = squint.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def panels_of(self, out):
        with Image.open(out) as image:
            return np.asarray(image.convert("RGB"))


# --- the numbers -----------------------------------------------------------------------------

class NumbersTests(TempCase):
    def test_lightness_of_known_greys(self):
        self.assertAlmostEqual(squint.lightness(np.array([[0, 0, 0]]))[0], 0.0, places=4)
        self.assertAlmostEqual(squint.lightness(np.array([[255, 255, 255]]))[0], 100.0, places=3)
        self.assertAlmostEqual(squint.lightness(np.array([[128, 128, 128]]))[0], 53.6, delta=0.1)

    def test_all_grey_is_one_middle_tone(self):
        stats = squint.numbers(solid(8, 8, 128))
        self.assertEqual(stats["counted"], 64)
        self.assertEqual(stats["near_black"], 0)
        self.assertEqual(stats["near_white"], 0)
        self.assertAlmostEqual(stats["middle"], 100.0)
        self.assertEqual(stats["dark"], 0)
        self.assertEqual(stats["light"], 0)
        self.assertAlmostEqual(stats["p5"], 53.6, delta=0.2)
        self.assertAlmostEqual(stats["p95"], 53.6, delta=0.2)

    def test_half_black_half_white(self):
        picture = solid(10, 4, 0)
        picture[:, 5:] = 255
        stats = squint.numbers(picture)
        self.assertAlmostEqual(stats["near_black"], 50.0)
        self.assertAlmostEqual(stats["near_white"], 50.0)
        self.assertAlmostEqual(stats["dark"], 50.0)
        self.assertAlmostEqual(stats["middle"], 0.0)
        self.assertAlmostEqual(stats["light"], 50.0)
        self.assertAlmostEqual(stats["p5"], 0.0, places=3)
        self.assertAlmostEqual(stats["p95"], 100.0, places=3)

    def test_transparent_border_is_left_out(self):
        picture = solid(10, 10, 0)  # black everywhere, the border transparent
        picture[1:-1, 1:-1] = [255, 255, 255, 255]
        picture[[0, -1], :, 3] = 0
        picture[:, [0, -1], 3] = 0
        stats = squint.numbers(picture)
        self.assertEqual(stats["counted"], 64)
        self.assertEqual(stats["near_black"], 0)
        self.assertAlmostEqual(stats["near_white"], 100.0)

    def test_alpha_127_is_left_out_and_128_counted(self):
        below = np.array([[(0, 0, 0, 127), (255, 255, 255, 128)]], dtype=np.uint8)
        stats = squint.numbers(below)
        self.assertEqual(stats["counted"], 1)
        self.assertAlmostEqual(stats["near_white"], 100.0)
        self.assertAlmostEqual(stats["near_black"], 0.0)
        at_edge = np.array([[(0, 0, 0, 128), (255, 255, 255, 127)]], dtype=np.uint8)
        stats = squint.numbers(at_edge)
        self.assertEqual(stats["counted"], 1)
        self.assertAlmostEqual(stats["near_black"], 100.0)
        self.assertAlmostEqual(stats["near_white"], 0.0)

    def test_printed_tone_bands_split_at_35_and_65(self):
        lum = np.array([34.9, 35.0, 65.0, 65.1])
        self.assertEqual(squint.tones(lum).tolist(), [0, 1, 1, 2])

    def test_printed_shares_keep_35_and_65_for_a_pale_scene(self):
        # three bands of greys at L* 60, 70 and 80: the printed shares use the fixed 35 and 65, so the first
        # band is middle (60 is between them) and the other two are light
        stats = squint.numbers(bands([145, 171, 198]))
        self.assertAlmostEqual(stats["dark"], 0.0)
        self.assertAlmostEqual(stats["middle"], 100 / 3)
        self.assertAlmostEqual(stats["light"], 200 / 3)

    def test_a_16_bit_grey_is_scaled_to_8_bits(self):
        # 0, 65535, 32896 and 65535 are the 8-bit 0, 255, 128 and 255
        path = self.tmp / "grey16.png"
        Image.fromarray(np.array([[0, 65535], [32896, 65535]], dtype=np.uint16)).save(path)
        with Image.open(path) as image:
            self.assertIn("16", image.mode)
            stats = squint.numbers(squint.to_rgba(image))
        self.assertEqual(stats["counted"], 4)
        self.assertAlmostEqual(stats["near_black"], 25.0)
        self.assertAlmostEqual(stats["near_white"], 50.0)
        self.assertAlmostEqual(stats["middle"], 25.0)

    def test_the_strips_give_the_same_numbers(self):
        picture = np.zeros((31, 17, 4), dtype=np.uint8)
        picture[:, :, 3] = 255
        picture[:, :, :3] = np.linspace(0, 255, 31).astype(np.uint8)[:, None, None]
        path = self.save("stripes.png", picture)
        one, many = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(one):
            squint.main([str(path), "--out", str(self.tmp / "one.png")])
        with mock.patch.object(squint, "STRIP_PIXELS", 7), contextlib.redirect_stdout(many):
            squint.main([str(path), "--out", str(self.tmp / "many.png")])
        self.assertEqual(one.getvalue().splitlines()[:9], many.getvalue().splitlines()[:9])


# --- the tone limits --------------------------------------------------------------------------

class ToneLimitTests(unittest.TestCase):
    def test_limits_are_a_sixth_of_the_distance_from_the_middle(self):
        low, high = squint.tone_limits(70, 90)  # the distance is 20, counted as 30
        self.assertAlmostEqual(low, 75.0)
        self.assertAlmostEqual(high, 85.0)

    def test_a_wide_picture_uses_its_full_distance(self):
        low, high = squint.tone_limits(0, 100)
        self.assertAlmostEqual(low, 100 / 3)
        self.assertAlmostEqual(high, 200 / 3)


# --- the panels -------------------------------------------------------------------------------

class PanelSizeTests(unittest.TestCase):
    def test_small_pictures_are_enlarged_by_the_largest_whole_factor(self):
        self.assertEqual(squint.panel_size(100, 50), (600, 300))
        self.assertEqual(squint.panel_size(16, 16), (640, 640))
        self.assertEqual(squint.panel_size(320, 320), (640, 640))

    def test_middle_sizes_are_kept(self):
        self.assertEqual(squint.panel_size(400, 300), (400, 300))
        self.assertEqual(squint.panel_size(321, 10), (321, 10))

    def test_a_side_over_640_is_made_to_fit(self):
        self.assertEqual(squint.panel_size(1000, 500), (640, 320))
        self.assertEqual(squint.panel_size(1920, 1080), (640, 360))


class PanelTests(TempCase):
    def test_three_panels_of_one_size_side_by_side(self):
        path = self.save("wide.png", solid(100, 50, 200))
        out = self.tmp / "out.png"
        self.assertEqual(squint.main([str(path), "--out", str(out)]), 0)
        with Image.open(out) as image:
            self.assertEqual(image.size, (1800, 300))

    def test_sixteen_pixel_sprite_is_enlarged_block_by_block(self):
        sprite = np.zeros((16, 16, 4), dtype=np.uint8)
        sprite[:, :, 3] = 255
        sprite[::2, ::2, :3] = 255  # a checker of white and black, one pixel each
        sprite[1::2, 1::2, :3] = 255
        path = self.save("sprite.png", sprite)
        out = self.tmp / "sprite-squint.png"
        self.assertEqual(squint.main([str(path), "--out", str(out)]), 0)
        panels = self.panels_of(out)
        self.assertEqual(panels.shape, (640, 1920, 3))
        picture = panels[:, :640]
        for y, x in ((0, 0), (39, 39), (40, 0), (333, 611)):
            expected = sprite[y // 40, x // 40, :3]
            self.assertTrue((picture[y, x] == expected).all(), (y, x))
        self.assertTrue((picture[0:40, 0:40] == picture[0, 0]).all())

    def test_greys_panel_has_exactly_the_two_expected_greys(self):
        picture = np.zeros((1, 2, 4), dtype=np.uint8)
        picture[:, :, 3] = 255
        picture[:, 1, :3] = 210  # L* 84.2, which is 215 of 255
        path = self.save("two.png", picture)
        out = self.tmp / "two-squint.png"
        squint.main([str(path), "--out", str(out)])
        greys = self.panels_of(out)[:, 640:1280]
        self.assertEqual(sorted(np.unique(greys).tolist()), [0, 215])
        self.assertTrue((greys[:, :, 0] == greys[:, :, 1]).all())
        self.assertTrue((greys[:, :, 1] == greys[:, :, 2]).all())

    def test_tone_panel_has_exactly_three_tones_for_three_equal_bands(self):
        path = self.save("bands.png", bands([0, 128, 255]))
        out = self.tmp / "bands-squint.png"
        squint.main([str(path), "--out", str(out)])
        panels = self.panels_of(out)
        width = panels.shape[1] // 3
        tone = panels[:, 2 * width:, 0]
        self.assertEqual(sorted(np.unique(tone).tolist()), [TONE_DARK, TONE_MIDDLE, TONE_LIGHT])
        self.assertEqual(tone[0, 100], TONE_DARK)
        self.assertEqual(tone[0, 320], TONE_MIDDLE)
        self.assertEqual(tone[0, 550], TONE_LIGHT)

    def test_tone_limits_follow_a_pale_picture(self):
        # the bands are L* 60, 70 and 80: the limits become 65 and 75, so the first band is dark
        path = self.save("pale.png", bands([145, 171, 198]))
        out = self.tmp / "pale-squint.png"
        squint.main([str(path), "--out", str(out)])
        panels = self.panels_of(out)
        width = panels.shape[1] // 3
        tone = panels[:, 2 * width:, 0]
        self.assertEqual(sorted(np.unique(tone).tolist()), [TONE_DARK, TONE_MIDDLE, TONE_LIGHT])
        self.assertEqual(tone[0, 100], TONE_DARK)
        self.assertEqual(tone[0, 320], TONE_MIDDLE)
        self.assertEqual(tone[0, 550], TONE_LIGHT)

    def test_transparent_pixels_are_a_checker_in_all_three_panels(self):
        picture = np.zeros((10, 20, 4), dtype=np.uint8)
        picture[:, 10:] = 255  # the left half is transparent
        path = self.save("half.png", picture)
        out = self.tmp / "half-squint.png"
        squint.main([str(path), "--out", str(out)])
        panels = self.panels_of(out)
        width = panels.shape[1] // 3
        for index in range(3):
            panel = panels[:, index * width:(index + 1) * width, 0]
            left, right = panel[:, :320], panel[:, 320:]
            self.assertEqual(sorted(np.unique(left).tolist()), [CHECK_DARK, CHECK_LIGHT])
            # the tone panel follows the picture: a picture of one white has its limits around that white
            self.assertEqual(np.unique(right).tolist(), [TONE_MIDDLE] if index == 2 else [255])
            self.assertEqual(panel[0, 0], CHECK_LIGHT)
            self.assertEqual(panel[0, 31], CHECK_LIGHT)
            self.assertEqual(panel[0, 32], CHECK_DARK)  # the field is 1/20 of the longer side: 32 px here

    def test_a_picture_turned_by_exif_is_drawn_turned(self):
        path = self.tmp / "turned.png"
        exif = Image.Exif()
        exif[0x0112] = 6  # turned a quarter
        Image.fromarray(solid(20, 10, 90), "RGBA").save(path, exif=exif.tobytes())
        out = self.tmp / "turned-squint.png"
        self.assertEqual(squint.main([str(path), "--out", str(out)]), 0)
        with Image.open(out) as image:
            self.assertEqual(image.size, (960, 640))  # 10 x 20 px, enlarged by 32

    def test_an_animation_uses_its_first_frame_and_says_so(self):
        path = self.tmp / "moving.gif"
        Image.new("RGBA", (8, 8), (0, 0, 0, 255)).save(
            path, save_all=True, append_images=[Image.new("RGBA", (8, 8), (255, 255, 255, 255))],
            duration=100, loop=0)
        code, text, _ = self.run_squint(str(path), "--out", str(self.tmp / "moving-squint.png"))
        self.assertEqual(code, 0)
        self.assertIn("first frame", text)
        self.assertIn("near black (L* below 5): 100.0", text)


# --- the failure rows ---------------------------------------------------------------------------

class FailureTests(TempCase):
    def test_fully_transparent_picture_exits_1_and_leaves_out_alone(self):
        path = self.save("clear.png", solid(8, 8, 0, alpha=0))
        out = self.tmp / "out.png"
        out.write_bytes(b"older panels")
        code, _, err = self.run_squint(str(path), "--out", str(out))
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith(str(path)), err)
        self.assertIn("nothing to squint at", err)
        self.assertEqual(out.read_bytes(), b"older panels")
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), sorted(["clear.png", "out.png"]))

    def test_broken_file_exits_1_and_writes_nothing_and_names_the_picture(self):
        path = self.tmp / "broken.png"
        path.write_bytes(b"this is not a picture")
        out = self.tmp / "out.png"
        code, _, err = self.run_squint(str(path), "--out", str(out))
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith(str(path)), err)
        self.assertIn("cannot read", err)
        self.assertFalse(out.exists())

    def test_missing_picture_exits_1_and_names_the_picture(self):
        path = self.tmp / "none.png"
        code, _, err = self.run_squint(str(path), "--out", str(self.tmp / "out.png"))
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith(str(path)), err)
        self.assertIn("no such file", err)

    def test_decompression_bomb_and_memory_errors_become_the_scripts_message(self):
        path = self.save("big.png", solid(8, 8, 90))
        with mock.patch.object(squint.Image, "open", side_effect=Image.DecompressionBombError("too many pixels")):
            code, _, err = self.run_squint(str(path), "--out", str(self.tmp / "a.png"))
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith(str(path)), err)
        self.assertIn("too large", err)
        with mock.patch.object(squint, "survey", side_effect=MemoryError()):
            code, _, err = self.run_squint(str(path), "--out", str(self.tmp / "b.png"))
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith(str(path)), err)
        self.assertIn("too large", err)
        self.assertFalse((self.tmp / "a.png").exists() or (self.tmp / "b.png").exists())

    def test_out_equal_to_the_picture_is_refused(self):
        path = self.save("same.png", solid(8, 8, 90))
        before = path.read_bytes()
        code, _, err = self.run_squint(str(path), "--out", str(path))
        self.assertEqual(code, 1)
        self.assertIn("give another file", err)
        self.assertEqual(path.read_bytes(), before)

    def test_out_that_is_a_hard_link_to_the_picture_is_refused(self):
        path = self.save("linked.png", solid(8, 8, 90))
        alias = self.tmp / "alias.png"
        os.link(path, alias)
        before = path.read_bytes()
        code, _, err = self.run_squint(str(path), "--out", str(alias))
        self.assertEqual(code, 1)
        self.assertIn("give another file", err)
        self.assertEqual(path.read_bytes(), before)

    def test_out_that_is_a_folder_exits_1_with_its_own_message(self):
        path = self.save("ok.png", solid(8, 8, 90))
        for out in (str(self.tmp), "."):
            code, _, err = self.run_squint(str(path), "--out", out)
            self.assertEqual(code, 1)
            self.assertTrue(err.startswith("--out"), err)
            self.assertIn("is a folder", err)
        code, _, err = self.run_squint(str(path), "--out", str(self.tmp / "made") + os.sep)
        self.assertEqual(code, 1)
        self.assertIn("is a folder", err)
        self.assertFalse((self.tmp / "made").exists())

    def test_a_missing_folder_of_out_is_made(self):
        path = self.save("ok.png", solid(8, 8, 90))
        out = self.tmp / "new" / "deep" / "x.png"
        code, _, err = self.run_squint(str(path), "--out", str(out))
        self.assertEqual(code, 0, err)
        self.assertTrue(out.is_file())

    def test_success_prints_each_number_with_its_meaning(self):
        path = self.save("grey.png", solid(8, 8, 128))
        out = self.tmp / "grey-squint.png"
        code, text, _ = self.run_squint(str(path), "--out", str(out))
        self.assertEqual(code, 0)
        for words in ("near black", "near white", "5th percentile", "95th percentile",
                      "dark tone", "middle tone", "light tone", "tone limits", "wrote"):
            self.assertIn(words, text)
        self.assertTrue(out.is_file())


# --- the wrapper in game_art.py, with a fake uv -----------------------------------------------

FAKE_UV = f"""#!{sys.executable}
import json, os, sys
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({{"argv": sys.argv[1:]}}) + "\\n")
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""


class WrapperTests(TempCase):
    def setUp(self):
        super().setUp()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.log = self.tmp / "calls.jsonl"
        self.env = {"PATH": str(self.bin), "HOME": str(self.tmp), "FAKE_LOG": str(self.log)}
        fake = self.bin / "uv"
        fake.write_text(FAKE_UV, encoding="utf-8")
        fake.chmod(0o755)

    def run_game_art(self, *args, env=None):
        return subprocess.run([sys.executable, str(GAME_ART), *args], env=dict(self.env, **(env or {})),
                              cwd=str(self.tmp), capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_squint_runs_the_script_through_uv_with_pinned_pillow_and_numpy(self):
        run = self.run_game_art("squint", "pic.png", "--out", "out.png")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.calls()[0]["argv"],
                         ["run", "--no-project", "--python", "3.13", "--with", "pillow==13.0.0",
                          "--with", "numpy==2.5.3", str(SQUINT), "pic.png", "--out", "out.png"])

    def test_the_exit_code_of_the_script_is_passed_on(self):
        run = self.run_game_art("squint", "pic.png", "--out", "out.png", env={"FAKE_EXIT": "3"})
        self.assertEqual(run.returncode, 3, run.stderr)

    def test_without_uv_it_exits_1_and_names_the_install(self):
        (self.bin / "uv").unlink()
        run = self.run_game_art("squint", "pic.png", "--out", "out.png")
        self.assertEqual(run.returncode, 1)
        self.assertIn("uv is not installed", run.stderr)
        self.assertEqual(self.calls(), [])

    def test_dry_run_prints_the_command_and_runs_nothing(self):
        run = self.run_game_art("--dry-run", "squint", "pic.png", "--out", "out.png")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("squint.py", run.stdout)
        self.assertEqual(self.calls(), [])

    def test_help_names_the_output(self):
        run = self.run_game_art("squint", "--help")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--out", run.stdout)


# --- review findings 4, 5, 9 and 10 -----------------------------------------------------------

class ReviewFindingTests(TempCase):
    def test_a_16_bit_grey_keeps_its_transparent_colour(self):
        # the left half is the transparent colour 0, the right half a grey of 128 (32896 in 16 bits)
        path = self.tmp / "trns16.png"
        values = np.zeros((10, 20), dtype=np.uint16)
        values[:, 10:] = 32896
        Image.fromarray(values).save(path, transparency=0)
        with Image.open(path) as image:
            stats = squint.numbers(image)
        self.assertEqual(stats["counted"], 100)
        self.assertAlmostEqual(stats["near_black"], 0.0)
        self.assertAlmostEqual(stats["middle"], 100.0)

    def test_a_truncated_picture_is_named_as_unreadable_not_as_exif(self):
        path = self.save("cut.png", np.random.default_rng(3).integers(0, 255, (64, 64, 4), dtype=np.uint8))
        data = path.read_bytes()
        path.write_bytes(data[: len(data) // 2])
        out = self.tmp / "cut-squint.png"
        code, _, err = self.run_squint(str(path), "--out", str(out))
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith(str(path)), err)
        self.assertIn("cannot read", err)
        self.assertNotIn("EXIF", err)
        self.assertFalse(out.exists())

    def test_a_float_picture_is_refused_with_its_own_message(self):
        path = self.tmp / "ramp.tif"
        Image.fromarray(np.linspace(0, 1, 16, dtype=np.float32)[None, :].repeat(4, axis=0), "F").save(path)
        out = self.tmp / "ramp-squint.png"
        code, _, err = self.run_squint(str(path), "--out", str(out))
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith(str(path)), err)
        self.assertIn("float picture", err)
        self.assertFalse(out.exists())

    def test_a_32_bit_integer_picture_outside_0_to_65535_is_refused(self):
        path = self.tmp / "big.tif"
        Image.fromarray(np.array([[0, 100000], [5, 7]], dtype=np.int32), "I").save(path)
        out = self.tmp / "big-squint.png"
        code, _, err = self.run_squint(str(path), "--out", str(out))
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith(str(path)), err)
        self.assertIn("0 to 65535", err)
        self.assertFalse(out.exists())

    def test_a_32_bit_integer_picture_inside_0_to_65535_is_read(self):
        path = self.tmp / "ok.tif"
        Image.fromarray(np.array([[0, 65535], [32896, 32896]], dtype=np.int32), "I").save(path)
        code, text, err = self.run_squint(str(path), "--out", str(self.tmp / "ok-squint.png"))
        self.assertEqual(code, 0, err)
        self.assertIn("near white (L* above 97): 25.0", text)

    def test_an_out_name_that_is_too_long_gets_the_scripts_message(self):
        path = self.save("fits.png", solid(8, 8, 90))
        out = self.tmp / ("a" * 250 + ".png")
        code, _, err = self.run_squint(str(path), "--out", str(out))
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("--out"), err)
        self.assertIn("shorter file name", err)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["fits.png"])


if __name__ == "__main__":
    unittest.main()
