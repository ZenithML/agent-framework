"""The pixel-character script (docs/specs/game-art, Architecture 9): `cut` and `sheet` around two upstream tools.

The upstream tools (nb3-pixel-craft's extract_nb3_strip.py and assemble_sheet.py) are not run here. Small
stand-ins with the same command lines are written into a temporary folder, and they answer as the
environment variables say. The pictures are real PNG files drawn with Pillow. Pillow and NumPy are needed:
without them this file is skipped, and with CI set it fails, so that CI never skips it silently.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import importlib.util
import unittest
from pathlib import Path
from unittest import mock

try:
    import numpy  # noqa: F401  (the script needs it; the test checks it is there)
    from PIL import Image, ImageDraw
except ImportError as error:
    if os.environ.get("CI"):
        raise
    raise unittest.SkipTest(f"Pillow and NumPy are needed for this file: {error}")

ROOT = Path(__file__).resolve().parents[1]
CHARACTER = ROOT / "plugins/game-art/skills/pixel-character/scripts/character.py"
CELLS = {"chibi_32": 32, "cozy_48": 48, "studio_64": 64, "heroic_128": 128, "side_chibi_64": 64, "quad_pet_64": 64}
FOOT_Y = {"chibi_32": 27, "cozy_48": 40, "studio_64": 58, "heroic_128": 110, "side_chibi_64": 59, "quad_pet_64": 51}
# Frames per strip: the 1x4 layouts (side and heroic) have four, the others eight.
FRAMES = {body: 4 if body in ("side_chibi_64", "heroic_128") else 8 for body in CELLS}

# Stand-in for extract_nb3_strip.py: cuts the picture's inner area into frames of the cell size, and makes magenta
# transparent. Like the real tool it takes the frame count from the picture's aspect: 16:9 is four frames, 4:3 eight
# (quad_pet_64 always eight). STAND_IN_EXTRACT_FAIL makes it fail the way the upstream tool does on a bad input.
EXTRACT = """
import argparse, os, sys
import numpy as np
from PIL import Image
CELLS = {"chibi_32": 32, "cozy_48": 48, "studio_64": 64, "heroic_128": 128, "side_chibi_64": 64, "quad_pet_64": 64}
ap = argparse.ArgumentParser()
ap.add_argument("--input", required=True)
ap.add_argument("--archetype", required=True, choices=sorted(CELLS))
ap.add_argument("--output", required=True)
args = ap.parse_args()
if os.environ.get("STAND_IN_EXTRACT_FAIL"):
    print("upstream stand-in failed on purpose", file=sys.stderr)
    sys.exit(1)
cell = CELLS[args.archetype]
image = Image.open(args.input).convert("RGBA")
width, height = image.size
frames = 8 if args.archetype == "quad_pet_64" or width / height < 1.5 else 4
band = max(1, round(width * 0.01))
inner = image.crop((band, band, width - band, height - band))
columns, rows = (4, 2) if frames == 8 else (frames, 1)
slot_width, slot_height = inner.width // columns, inner.height // rows
strip = Image.new("RGBA", (cell * frames, cell), (0, 0, 0, 0))
for k in range(frames):
    row, column = divmod(k, columns)
    box = (column * slot_width, row * slot_height, (column + 1) * slot_width, (row + 1) * slot_height)
    frame = inner.crop(box).resize((cell, cell), Image.NEAREST)
    pixels = np.array(frame)
    magenta = (pixels[..., 0] >= 200) & (pixels[..., 1] <= 60) & (pixels[..., 2] >= 200)
    pixels[magenta, 3] = 0
    strip.paste(Image.fromarray(pixels), (k * cell, 0))
strip.save(args.output)
print(f"{args.output}: {frames} frames")
"""

# Stand-in for assemble_sheet.py: the same rows, the same strip names and the same report keys. The 8-frame views
# take one whole strip per direction (<prefix>_<DIR>.png) or two halves (_h0 and _h1, 4 frames each); side takes one
# 4-frame strip. A missing strip is an uncaught exception, as in the real tool. It exits 2 when its checks fail.
ASSEMBLE = """
import argparse, json, os, sys
import numpy as np
from PIL import Image
CELLS = {"chibi_32": 32, "cozy_48": 48, "studio_64": 64, "heroic_128": 128, "side_chibi_64": 64, "quad_pet_64": 64}
SPECS = {
    "side2": (4, [("R", "R", False), ("L", "R", True)]),
    "topdown4": (8, [("S", "S", False), ("E", "E", False), ("N", "N", False), ("W", "E", True)]),
    "iso8": (8, [("S", "S", False), ("SE", "SE", False), ("E", "E", False), ("NE", "NE", False), ("N", "N", False),
                 ("NW", "NE", True), ("W", "E", True), ("SW", "SE", True)]),
}
SPECS["quad_iso8"] = SPECS["iso8"]
ap = argparse.ArgumentParser()
ap.add_argument("--perspective", required=True, choices=sorted(SPECS))
ap.add_argument("--archetype", required=True, choices=sorted(CELLS))
ap.add_argument("--input-dir", required=True)
ap.add_argument("--prefix", default="")
ap.add_argument("--output", required=True)
ap.add_argument("--emit-meta", action="store_true")
args = ap.parse_args()
if os.environ.get("STAND_IN_ASSEMBLE_FAIL"):
    print("upstream stand-in failed on purpose", file=sys.stderr)
    sys.exit(1)
if os.environ.get("STAND_IN_ASSEMBLE_GARBLE"):
    print("this is not json")
    sys.exit(0)
if os.environ.get("STAND_IN_RAISE"):
    raise RuntimeError("upstream stand-in raised")
frames, rows = SPECS[args.perspective]
halves = args.perspective != "side2"
cell = CELLS[args.archetype]
def path(source, half=None):
    name = f"{args.prefix}_{source}" + (f"_{half}" if half else "") + ".png"
    return os.path.join(args.input_dir, name)
sources = []
for _, source, _ in rows:
    if source not in sources:
        sources.append(source)
missing, parts_of = [], {}
for source in sources:
    if halves and not os.path.isfile(path(source)):
        parts = [path(source, "h0"), path(source, "h1")]
    else:
        parts = [path(source)]
    absent = [p for p in parts if not os.path.isfile(p)]
    if absent:
        missing.extend(absent)
    else:
        parts_of[source] = parts
if missing:
    raise FileNotFoundError("Missing canonical strip(s):\\n  " + "\\n  ".join(missing))
strips = {}
for source, parts in parts_of.items():
    line = Image.new("RGBA", (cell * frames, cell), (0, 0, 0, 0))
    x = 0
    for p in parts:
        image = Image.open(p).convert("RGBA")
        if image.size[1] != cell or image.size[0] % cell:
            raise ValueError(f"Expected whole frames of {cell} px for {p}, got {image.size}")
        line.paste(image, (x, 0))
        x += image.size[0]
    if x != cell * frames:
        raise ValueError(f"Expected {cell * frames} px wide for {source}, got {x}")
    strips[source] = line
sheet = Image.new("RGBA", (cell * frames, cell * len(rows)), (0, 0, 0, 0))
row_reports = []
for index, (code, source, flip) in enumerate(rows):
    line = strips[source]
    empty = clipped = 0
    for f in range(frames):
        cellim = line.crop((f * cell, 0, (f + 1) * cell, cell))
        if flip:
            cellim = cellim.transpose(Image.FLIP_LEFT_RIGHT)
        sheet.paste(cellim, (f * cell, index * cell))
        alpha = np.array(cellim)[..., 3]
        if not alpha.any():
            empty += 1
        elif alpha[0].any() or alpha[-1].any() or alpha[:, 0].any() or alpha[:, -1].any():
            clipped += 1
    row_reports.append({"dir": code, "clipFrames": clipped, "emptyFrames": empty, "floatingFootAlert": False})
loud = bool(os.environ.get("STAND_IN_WOBBLE"))
wobble = 3.0 if (loud or os.environ.get("STAND_IN_WOBBLE_ONLY")) else 0.0
floating = ["E"] if loud else []
total_clip = sum(r["clipFrames"] for r in row_reports)
total_empty = sum(r["emptyFrames"] for r in row_reports)
passed = total_clip == 0 and total_empty == 0 and wobble <= 2.0 and not floating
report = {"output": args.output, "perspective": args.perspective, "archetype": args.archetype,
          "cellSize": [cell, cell], "sheetSize": [sheet.width, sheet.height], "cols": frames,
          "rows": [r[0] for r in rows],
          "qc": {"pass": passed, "totalClipFrames": total_clip, "totalEmptyFrames": total_empty,
                 "floatingFootRows": floating, "maxHeadCxWobblePx": wobble, "perRow": row_reports}}
os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
sheet.save(args.output)
if args.emit_meta:
    meta = os.path.splitext(args.output)[0] + ".meta.json"
    with open(meta, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    report["metaFile"] = meta
print(json.dumps(report, indent=2))
sys.exit(0 if passed else 2)
"""


def picture_size(body):
    """A 16:9 picture holds four frames (side_chibi_64, heroic_128), a 4:3 picture eight."""
    return (1024, 576) if FRAMES[body] == 4 else (1024, 768)


def draw_picture(path, body, background=(255, 0, 255), skip=(), oversize=None, size=None):
    """A picture with one figure per frame, on a plain background. `oversize` fills that frame edge to edge."""
    frames = FRAMES[body]
    width, height = size or picture_size(body)
    image = Image.new("RGB", (width, height), background)
    band = max(1, round(width * 0.01))
    # 8-frame pictures are upstream's 2x4 card: four columns, two rows, read row by row.
    columns, rows = (4, 2) if frames == 8 else (frames, 1)
    slot_width, slot_height = (width - 2 * band) // columns, (height - 2 * band) // rows
    draw = ImageDraw.Draw(image)
    for k in range(frames):
        if k in skip:
            continue
        row, column = divmod(k, columns)
        x0, y0 = band + column * slot_width, band + row * slot_height
        if k == oversize:
            box = (x0, y0, x0 + slot_width - 1, y0 + slot_height - 1)
        else:
            box = (x0 + slot_width // 4, y0 + 3 * band, x0 + slot_width - slot_width // 4, y0 + slot_height - 3 * band)
        draw.rectangle(box, fill=(30, 110, 220))
    image.save(path)
    return path


def size_of(path):
    with Image.open(path) as image:
        return image.size


def blank_strip(path, body, frames, clip_frame=None):
    """A strip of the right size: empty frames, or one frame whose figure touches its edges."""
    cell = CELLS[body]
    strip = Image.new("RGBA", (cell * frames, cell), (0, 0, 0, 0))
    if clip_frame is not None:
        strip.paste((30, 110, 220, 255), (clip_frame * cell, 0, (clip_frame + 1) * cell, cell))
    strip.save(path)
    return path


class PixelCharacterTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()
        self.tools = self.tmp / "tools"
        self.tools.mkdir()
        (self.tools / "extract_nb3_strip.py").write_text(EXTRACT, encoding="utf-8")
        (self.tools / "assemble_sheet.py").write_text(ASSEMBLE, encoding="utf-8")
        self.env = dict(os.environ)
        for name in ("STAND_IN_EXTRACT_FAIL", "STAND_IN_ASSEMBLE_FAIL", "STAND_IN_ASSEMBLE_GARBLE",
                     "STAND_IN_WOBBLE"):
            self.env.pop(name, None)
        self.work = self.tmp / "work"
        self.work.mkdir()

    def run_character(self, *args, **env):
        return subprocess.run([sys.executable, str(CHARACTER), "--tools", str(self.tools), *args],
                              env=dict(self.env, **env), cwd=str(self.work), capture_output=True, text=True,
                              timeout=120)

    def cut(self, picture, body, out, **env):
        return self.run_character("cut", str(picture), "--body", body, "--out", str(out), **env)

    def strip_folder(self, body, name, sources, folder=None):
        """Cut one picture per source into `<name>_<source>.png` and return the folder."""
        folder = folder or self.work / "strips"
        folder.mkdir(exist_ok=True)
        for source in sources:
            picture = draw_picture(self.tmp / f"p-{body}-{source}.png", body)
            run = self.cut(picture, body, folder / f"{name}_{source}.png")
            self.assertEqual(run.returncode, 0, run.stderr)
        return folder


class CutTests(PixelCharacterTests):
    def test_each_body_is_cut_into_one_cell_per_frame(self):
        for body, cell in CELLS.items():
            with self.subTest(body=body):
                out = self.work / f"{body}.png"
                run = self.cut(draw_picture(self.tmp / f"{body}.png", body), body, out)
                self.assertEqual(run.returncode, 0, run.stderr)
                with Image.open(out) as image:
                    self.assertEqual(image.size, (cell * FRAMES[body], cell))
                    self.assertEqual(image.mode, "RGBA")
                    self.assertIn(0, image.getchannel("A").getextrema())
                self.assertFalse(list(self.work.glob("*.part")))

    def test_pictures_from_1024_to_2304_px_wide_work(self):
        for width in (1024, 2304):
            with self.subTest(width=width):
                picture = self.tmp / f"wide-{width}.png"
                draw = draw_picture(picture, "studio_64")
                image = Image.open(draw).convert("RGB").resize((width, width * 3 // 4))
                image.save(picture)
                out = self.work / f"wide-{width}.png"
                run = self.cut(picture, "studio_64", out)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(size_of(out), (512, 64))

    def test_a_green_background_is_refused_and_nothing_is_written(self):
        out = self.work / "green.png"
        run = self.cut(draw_picture(self.tmp / "green.png", "studio_64", background=(0, 255, 0)), "studio_64", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("background", run.stderr)
        self.assertIn("green.png", run.stderr)
        self.assertFalse(out.exists())

    def test_a_grey_background_is_refused(self):
        out = self.work / "grey.png"
        run = self.cut(draw_picture(self.tmp / "grey.png", "cozy_48", background=(128, 128, 128)), "cozy_48", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("background", run.stderr)
        self.assertFalse(out.exists())

    def test_an_all_magenta_picture_has_no_figure_in_frame_one(self):
        out = self.work / "blank.png"
        run = self.cut(draw_picture(self.tmp / "blank.png", "studio_64", skip=range(8)), "studio_64", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("frame 1", run.stderr)
        self.assertFalse(out.exists())

    def test_a_figure_larger_than_its_cell_is_refused_and_the_frame_is_named(self):
        out = self.work / "big.png"
        run = self.cut(draw_picture(self.tmp / "big.png", "studio_64", oversize=3), "studio_64", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("frame 4", run.stderr)
        self.assertFalse(out.exists())

    def test_a_missing_picture_is_named(self):
        out = self.work / "none.png"
        run = self.cut(self.tmp / "missing.png", "studio_64", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("missing.png", run.stderr)
        self.assertFalse(out.exists())

    def test_a_text_file_named_png_is_named(self):
        fake = self.tmp / "text.png"
        fake.write_text("hello", encoding="utf-8")
        out = self.work / "text-out.png"
        run = self.cut(fake, "studio_64", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("text.png", run.stderr)
        self.assertFalse(out.exists())

    def test_an_existing_file_is_unchanged_when_the_cut_fails(self):
        out = self.work / "keep.png"
        out.write_bytes(b"older result")
        run = self.cut(draw_picture(self.tmp / "keep-blank.png", "studio_64", skip=range(8)), "studio_64", out)
        self.assertEqual(run.returncode, 1)
        self.assertEqual(out.read_bytes(), b"older result")

    def test_an_upstream_failure_is_passed_on(self):
        out = self.work / "upstream.png"
        run = self.cut(draw_picture(self.tmp / "up.png", "studio_64"), "studio_64", out, STAND_IN_EXTRACT_FAIL="1")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("upstream stand-in failed", run.stderr)
        self.assertFalse(out.exists())

    def test_a_side_or_heroic_picture_at_4_3_is_refused_and_named(self):
        for body in ("side_chibi_64", "heroic_128"):
            with self.subTest(body=body):
                picture = draw_picture(self.tmp / f"{body}-43.png", body, size=(1024, 768))
                out = self.work / f"{body}-43.png"
                run = self.cut(picture, body, out)
                self.assertEqual(run.returncode, 1, run.stderr)
                self.assertIn(f"{body}-43.png", run.stderr)
                self.assertIn("16:9", run.stderr)
                self.assertFalse(out.exists())

    def test_a_top_or_angle_picture_at_16_9_is_refused_and_named(self):
        picture = draw_picture(self.tmp / "studio-169.png", "studio_64", size=(1024, 576))
        out = self.work / "studio-169.png"
        run = self.cut(picture, "studio_64", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("studio-169.png", run.stderr)
        self.assertIn("4:3", run.stderr)
        self.assertFalse(out.exists())

    def test_a_background_that_is_half_magenta_is_refused(self):
        picture = self.tmp / "half.png"
        image = Image.new("RGB", (1024, 768), (0, 255, 0))
        image.paste((255, 0, 255), (0, 0, 512, 768))
        image.save(picture)
        out = self.work / "half.png"
        run = self.cut(picture, "studio_64", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("background", run.stderr)
        self.assertFalse(out.exists())

    def test_an_unknown_body_is_refused(self):
        run = self.run_character("cut", "p.png", "--body", "giant_200", "--out", "o.png")
        self.assertEqual(run.returncode, 2)


class SheetTests(PixelCharacterTests):
    def sheet(self, view, body, folder, name, out, **env):
        return self.run_character("sheet", "--view", view, "--body", body, "--strips", str(folder), "--name", name,
                                  "--out", str(out), **env)

    def test_a_top_sheet_has_rows_s_e_n_and_w_and_its_meta(self):
        folder = self.strip_folder("studio_64", "Knight_walk", ("S", "E", "N"))
        out = self.work / "Knight_walk_top.png"
        run = self.sheet("top", "studio_64", folder, "Knight_walk", out)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(size_of(out), (512, 256))
        meta = json.loads((self.work / "Knight_walk_top.meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["cellSize"], [64, 64])
        self.assertEqual(meta["rows"], ["S", "E", "N", "W"])
        self.assertEqual(meta["footY"], 58)
        self.assertEqual(meta["file"], "Knight_walk_top.png")
        self.assertEqual(meta["output"], str(out))

    def test_each_view_and_body_pair_gets_its_rows_and_foot_line(self):
        cases = (
            ("side", "side_chibi_64", ("R",), ["R", "L"]),
            ("animal", "quad_pet_64", ("S", "SE", "E", "NE", "N"), 8),
            ("angle", "chibi_32", ("S", "SE", "E", "NE", "N"), 8),
            ("top", "cozy_48", ("S", "E", "N"), 4),
        )
        for view, body, sources, rows in cases:
            with self.subTest(view=view, body=body):
                folder = self.strip_folder(body, "Pet_walk", sources, folder=self.work / f"{view}-{body}")
                out = self.work / f"{view}-{body}.png"
                run = self.sheet(view, body, folder, "Pet_walk", out)
                self.assertEqual(run.returncode, 0, run.stderr)
                meta = json.loads((self.work / f"{view}-{body}.meta.json").read_text(encoding="utf-8"))
                count = rows if isinstance(rows, int) else len(rows)
                self.assertEqual(len(meta["rows"]), count)
                self.assertEqual(meta["footY"], FOOT_Y[body])

    def test_a_missing_direction_is_named_and_writes_nothing(self):
        folder = self.strip_folder("studio_64", "Knight_walk", ("S", "N"))
        out = self.work / "missing.png"
        run = self.sheet("top", "studio_64", folder, "Knight_walk", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("Knight_walk_E.png", run.stderr)
        self.assertFalse(out.exists())
        self.assertFalse((self.work / "missing.meta.json").exists())

    def test_an_empty_frame_in_a_strip_fails_the_sheet(self):
        folder = self.strip_folder("studio_64", "Knight_walk", ("S", "N"))
        blank_strip(folder / "Knight_walk_E.png", "studio_64", 8)
        out = self.work / "empty.png"
        run = self.sheet("top", "studio_64", folder, "Knight_walk", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("empty", run.stderr)
        self.assertFalse(out.exists())

    def test_a_clipped_frame_in_a_strip_fails_the_sheet(self):
        folder = self.strip_folder("studio_64", "Knight_walk", ("S", "N"))
        blank_strip(folder / "Knight_walk_E.png", "studio_64", 8, clip_frame=2)
        out = self.work / "clipped.png"
        run = self.sheet("top", "studio_64", folder, "Knight_walk", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("clipped", run.stderr)
        self.assertFalse(out.exists())

    def test_wobble_and_floating_feet_print_look_lines_and_do_not_fail(self):
        folder = self.strip_folder("studio_64", "Knight_walk", ("S", "E", "N"))
        out = self.work / "look.png"
        run = self.sheet("top", "studio_64", folder, "Knight_walk", out, STAND_IN_WOBBLE="1")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("LOOK:", run.stdout)
        self.assertIn("floating", run.stdout)
        self.assertTrue(out.exists())

    def test_unreadable_upstream_output_fails_and_writes_nothing(self):
        folder = self.strip_folder("studio_64", "Knight_walk", ("S", "E", "N"))
        out = self.work / "garbled.png"
        run = self.sheet("top", "studio_64", folder, "Knight_walk", out, STAND_IN_ASSEMBLE_GARBLE="1")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertFalse(out.exists())

    def test_an_upstream_failure_is_passed_on(self):
        folder = self.strip_folder("studio_64", "Knight_walk", ("S", "E", "N"))
        out = self.work / "failed.png"
        run = self.sheet("top", "studio_64", folder, "Knight_walk", out, STAND_IN_ASSEMBLE_FAIL="1")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("upstream stand-in failed", run.stderr)
        self.assertFalse(out.exists())

    def test_every_missing_direction_is_named_before_upstream_runs(self):
        folder = self.strip_folder("studio_64", "Knight_walk", ("S",))
        out = self.work / "none-left.png"
        run = self.sheet("top", "studio_64", folder, "Knight_walk", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        for name in ("Knight_walk_E.png", "Knight_walk_N.png"):
            self.assertIn(name, run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertFalse(out.exists())

    def test_a_heroic_sheet_names_both_halves_of_each_missing_direction(self):
        folder = self.work / "heroic-strips"
        folder.mkdir()
        out = self.work / "hero.png"
        run = self.sheet("top", "heroic_128", folder, "Knight_walk", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        for name in ("Knight_walk_S_h0.png", "Knight_walk_S_h1.png", "Knight_walk_E_h0.png", "Knight_walk_N_h1.png"):
            self.assertIn(name, run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertFalse(out.exists())

    def test_a_strip_of_the_wrong_size_is_named_before_upstream_runs(self):
        folder = self.strip_folder("studio_64", "Knight_walk", ("S", "N"))
        blank_strip(folder / "Knight_walk_E.png", "studio_64", 4)
        out = self.work / "wrong-size.png"
        run = self.sheet("top", "studio_64", folder, "Knight_walk", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("Knight_walk_E.png", run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertFalse(out.exists())

    def test_a_wobble_alone_prints_its_head_look_line(self):
        folder = self.strip_folder("studio_64", "Knight_walk", ("S", "E", "N"))
        out = self.work / "wobble.png"
        run = self.sheet("top", "studio_64", folder, "Knight_walk", out, STAND_IN_WOBBLE_ONLY="1")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("LOOK: the head moves", run.stdout)
        self.assertNotIn("floating", run.stdout)

    def test_an_upstream_traceback_is_not_printed(self):
        folder = self.strip_folder("studio_64", "Knight_walk", ("S", "E", "N"))
        out = self.work / "raised.png"
        run = self.sheet("top", "studio_64", folder, "Knight_walk", out, STAND_IN_RAISE="1")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("upstream stand-in raised", run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertNotIn('File "', run.stderr)
        self.assertFalse(out.exists())

    def test_a_view_that_does_not_fit_the_body_exits_2_and_names_the_right_views(self):
        folder = self.work
        run = self.sheet("side", "studio_64", folder, "x", self.work / "o.png")
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("side_chibi_64", run.stderr)
        self.assertIn("top", run.stderr)
        run = self.sheet("top", "quad_pet_64", folder, "x", self.work / "o.png")
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("animal", run.stderr)
        self.assertFalse((self.work / "o.png").exists())


class PublishTests(PixelCharacterTests):
    def test_a_write_that_fails_half_way_leaves_the_old_file(self):
        spec = importlib.util.spec_from_file_location("character_under_test", CHARACTER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        source = self.tmp / "new.png"
        source.write_bytes(b"new result" * 100)
        target = self.work / "keep-half.png"
        target.write_bytes(b"older result")

        def half_copy(src, dst):
            Path(dst).write_bytes(b"new")
            raise OSError("disk full")

        with mock.patch.object(module.shutil, "copyfile", half_copy):
            with self.assertRaises(OSError):
                module.publish(source, target)
        self.assertEqual(target.read_bytes(), b"older result")


def draw_card(path, extra=()):
    """A 4:3 studio_64 card: one figure in each of its eight upstream slots (four columns, two rows), plus `extra`
    boxes in the figure colour. Slot borders at 1024x768: x 256, 512, 768 and y 384."""
    image = Image.new("RGB", (1024, 768), (255, 0, 255))
    draw = ImageDraw.Draw(image)
    for frame in range(8):
        row, column = divmod(frame, 4)
        x0, y0 = column * 256, row * 384
        draw.rectangle((x0 + 64, y0 + 80, x0 + 192, y0 + 300), fill=(30, 110, 220))
    for box in extra:
        draw.rectangle(box, fill=(30, 110, 220))
    image.save(path)
    return path


class SlotBorderTests(PixelCharacterTests):
    def test_a_staff_over_a_vertical_border_is_refused_and_both_frames_are_named(self):
        picture = draw_card(self.tmp / "staff.png", extra=[(252, 120, 260, 330)])
        out = self.work / "staff.png"
        run = self.cut(picture, "studio_64", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("frame 1 and frame 2", run.stderr)
        self.assertIn("smaller", run.stderr)
        self.assertFalse(out.exists())

    def test_a_hat_over_the_row_border_is_refused_and_both_rows_are_named(self):
        picture = draw_card(self.tmp / "hat.png", extra=[(100, 330, 160, 400)])
        out = self.work / "hat.png"
        run = self.cut(picture, "studio_64", out)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("frame 1 and frame 5", run.stderr)
        self.assertIn("smaller", run.stderr)
        self.assertFalse(out.exists())

    def test_a_figure_that_comes_close_to_a_border_without_crossing_is_not_refused(self):
        picture = draw_card(self.tmp / "close.png", extra=[(230, 120, 250, 330)])
        out = self.work / "close.png"
        run = self.cut(picture, "studio_64", out)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("crosses", run.stderr)
        self.assertTrue(out.exists())


if __name__ == "__main__":
    unittest.main()
