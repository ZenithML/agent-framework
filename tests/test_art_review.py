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


def load_squint():
    spec = importlib.util.spec_from_file_location("squint", SQUINT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


squint = load_squint()


def rgba(pixels):
    """An RGBA array from rows of (r, g, b, a) tuples."""
    return np.array(pixels, dtype=np.uint8)


def solid(width, height, value, alpha=255):
    return np.full((height, width, 4), [value, value, value, alpha], dtype=np.uint8)


class TempCase(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()

    def save(self, name, array):
        path = self.tmp / name
        Image.fromarray(array, "RGBA").save(path)
        return path


# --- the numbers -----------------------------------------------------------------------------

class NumbersTests(unittest.TestCase):
    def test_lightness_of_known_greys(self):
        self.assertAlmostEqual(squint.lightness(np.array([[0, 0, 0]]))[0], 0.0, places=6)
        self.assertAlmostEqual(squint.lightness(np.array([[255, 255, 255]]))[0], 100.0, places=4)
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
        below = rgba([[(0, 0, 0, 127), (255, 255, 255, 128)]])
        stats = squint.numbers(below)
        self.assertEqual(stats["counted"], 1)
        self.assertAlmostEqual(stats["near_white"], 100.0)
        self.assertAlmostEqual(stats["near_black"], 0.0)
        at_edge = rgba([[(0, 0, 0, 128), (255, 255, 255, 127)]])
        stats = squint.numbers(at_edge)
        self.assertEqual(stats["counted"], 1)
        self.assertAlmostEqual(stats["near_black"], 100.0)
        self.assertAlmostEqual(stats["near_white"], 0.0)

    def test_tone_bands_split_at_35_and_65(self):
        lum = np.array([34.9, 35.0, 65.0, 65.1])
        self.assertEqual(squint.tones(lum).tolist(), [0, 1, 1, 2])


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
        with Image.open(out) as image:
            panels = np.asarray(image.convert("RGB"))
        self.assertEqual(panels.shape, (640, 1920, 3))
        picture = panels[:, :640]
        for y, x in ((0, 0), (39, 39), (40, 0), (333, 611)):
            expected = sprite[y // 40, x // 40, :3]
            self.assertTrue((picture[y, x] == expected).all(), (y, x))
        self.assertTrue((picture[0:40, 0:40] == picture[0, 0]).all())

    def test_greys_panel_has_no_colour(self):
        picture = solid(20, 10, 0)
        picture[:, :10] = [200, 30, 30, 255]
        path = self.save("red.png", picture)
        out = self.tmp / "red-squint.png"
        squint.main([str(path), "--out", str(out)])
        with Image.open(out) as image:
            panels = np.asarray(image.convert("RGB"))
        greys = panels[:, panels.shape[1] // 3: 2 * panels.shape[1] // 3]
        self.assertTrue((greys[:, :, 0] == greys[:, :, 1]).all())
        self.assertTrue((greys[:, :, 1] == greys[:, :, 2]).all())

    def test_tone_panel_uses_three_greys_and_middle_grey_for_transparent(self):
        gradient = np.zeros((200, 200, 4), dtype=np.uint8)
        gradient[:, :, :3] = np.linspace(0, 255, 200).astype(np.uint8)[None, :, None]
        gradient[:, :, 3] = 255
        gradient[:, 150:, 3] = 0
        path = self.save("gradient.png", gradient)
        out = self.tmp / "gradient-squint.png"
        squint.main([str(path), "--out", str(out)])
        with Image.open(out) as image:
            panels = np.asarray(image.convert("RGB"))
        tone = panels[:, 2 * panels.shape[1] // 3:, 0]
        self.assertTrue(set(np.unique(tone).tolist()) <= {0, 128, 255})


# --- the failure rows ---------------------------------------------------------------------------

class FailureTests(TempCase):
    def run_squint(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = squint.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_fully_transparent_picture_exits_1_and_leaves_out_alone(self):
        path = self.save("clear.png", solid(8, 8, 0, alpha=0))
        out = self.tmp / "out.png"
        out.write_bytes(b"older panels")
        code, _, err = self.run_squint(str(path), "--out", str(out))
        self.assertEqual(code, 1)
        self.assertIn("nothing to squint at", err)
        self.assertEqual(out.read_bytes(), b"older panels")
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), sorted(["clear.png", "out.png"]))

    def test_broken_file_exits_1_and_writes_nothing(self):
        path = self.tmp / "broken.png"
        path.write_bytes(b"this is not a picture")
        out = self.tmp / "out.png"
        code, _, err = self.run_squint(str(path), "--out", str(out))
        self.assertEqual(code, 1)
        self.assertIn("cannot read", err)
        self.assertFalse(out.exists())

    def test_missing_picture_exits_1(self):
        code, _, err = self.run_squint(str(self.tmp / "none.png"), "--out", str(self.tmp / "out.png"))
        self.assertEqual(code, 1)
        self.assertIn("there is no picture", err)

    def test_out_equal_to_the_picture_is_refused(self):
        path = self.save("same.png", solid(8, 8, 90))
        before = path.read_bytes()
        code, _, err = self.run_squint(str(path), "--out", str(path))
        self.assertEqual(code, 1)
        self.assertIn("give another file", err)
        self.assertEqual(path.read_bytes(), before)

    def test_unwritable_out_exits_1_and_names_the_folder(self):
        path = self.save("ok.png", solid(8, 8, 90))
        code, _, err = self.run_squint(str(path), "--out", str(self.tmp / "missing" / "out.png"))
        self.assertEqual(code, 1)
        self.assertIn("cannot write", err)

    def test_success_prints_each_number_with_its_meaning(self):
        path = self.save("grey.png", solid(8, 8, 128))
        out = self.tmp / "grey-squint.png"
        code, text, _ = self.run_squint(str(path), "--out", str(out))
        self.assertEqual(code, 0)
        for words in ("near black", "near white", "5th percentile", "95th percentile",
                      "dark tone", "middle tone", "light tone", "wrote"):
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


if __name__ == "__main__":
    unittest.main()
