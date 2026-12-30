#!/usr/bin/env python3
"""Pixel characters from painted pictures: `cut` one picture into a strip, `sheet` strips into a sheet.

Our script around two tools of nb3-pixel-craft at a pinned commit (run by game_art.py through uv, with
Pillow and NumPy). Each upstream tool runs in a Python started with -I, so that neither the working folder
nor the environment is read. Failures exit 1 and write nothing new; a picture that cannot be used is named.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

# Cell size and the ground line (the foot row) of each body, as nb3-pixel-craft defines them.
BODIES = {"chibi_32": (32, 27), "cozy_48": (48, 40), "studio_64": (64, 58), "heroic_128": (128, 110),
          "side_chibi_64": (64, 59), "quad_pet_64": (64, 51)}
TOP_BODIES = ("chibi_32", "cozy_48", "studio_64", "heroic_128")
# Frames per picture: side and heroic_128 are 16:9 pictures of four frames (one half each), the others 4:3 of eight.
FRAMES = {body: 4 if body in ("side_chibi_64", "heroic_128") else 8 for body in BODIES}
RATIO = {4: (16, 9), 8: (4, 3)}
# The pictures' aspect may differ from the ratio by this share before `cut` refuses it.
RATIO_TOLERANCE = 0.05
# view: (upstream perspective, the bodies it takes)
VIEWS = {"side": ("side2", ("side_chibi_64",)), "top": ("topdown4", TOP_BODIES),
         "angle": ("iso8", TOP_BODIES), "animal": ("quad_iso8", ("quad_pet_64",))}
# A border strip one percent of the width wide must be at least this magenta.
BORDER_SHARE = 0.9
# Head wobble above this many pixels is printed for a person to look at; it does not fail.
WOBBLE_LIMIT = 2.0
# The strip directions each perspective takes, as nb3-pixel-craft lists them.
SOURCES = {"side2": ("R",), "topdown4": ("S", "E", "N"), "iso8": ("S", "SE", "E", "NE", "N"),
           "quad_iso8": ("S", "SE", "E", "NE", "N")}
# The slots of each body as nb3-pixel-craft cuts them (extract_nb3_strip.py): the virtual grid (columns, rows) and
# the slot borders in its units. The 8-frame bodies are four columns by two rows, read row by row (frame 1 to 4 on
# the top row); the 4-frame bodies are one row.
SLOT_GRIDS = {
    "chibi_32": ((104, 78), [0, 26, 52, 78, 104], [0, 39, 78]),
    "cozy_48": ((140, 105), [0, 35, 70, 105, 140], [0, 52, 105]),
    "studio_64": ((180, 135), [0, 45, 90, 135, 180], [0, 67, 135]),
    "quad_pet_64": ((200, 150), [0, 50, 100, 150, 200], [0, 75, 150]),
    "heroic_128": ((256, 144), [0, 65, 128, 192, 256], [0, 144]),
    "side_chibi_64": ((192, 108), [0, 48, 96, 144, 192], [0, 108]),
}
# Runs one upstream script: -I ignores the environment and the working folder; the tools folder is appended
# after the standard library, because assemble_sheet.py imports its neighbour stabilize_strip.
BOOT = "import runpy, sys; sys.path.append(sys.argv[1]); sys.argv = sys.argv[2:]; runpy.run_path(sys.argv[0], run_name='__main__')"


def fail(message):
    print(f"character: {message}", file=sys.stderr)
    sys.exit(1)


def run_upstream(tools, script, args):
    """(exit code, stdout, stderr) of one upstream script."""
    done = subprocess.run([sys.executable, "-I", "-c", BOOT, str(tools), str(tools / script), *args],
                          capture_output=True, text=True, errors="replace")
    return done.returncode, done.stdout, done.stderr


def last_lines(text, count=3):
    """The last lines of an upstream message. Traceback frames are left out: they show our tool's paths and code."""
    lines = [line for line in text.strip().splitlines()
             if line.strip() and not line.startswith((" ", "\t", "Traceback", "File "))]
    return " | ".join(lines[-count:]) or "no message"


def magenta(rgb):
    return (rgb[..., 0] >= 200) & (rgb[..., 1] <= 60) & (rgb[..., 2] >= 200)


def border_magenta_share(rgb):
    height, width = rgb.shape[:2]
    band = max(1, round(width * 0.01))
    edge = np.zeros((height, width), dtype=bool)
    edge[:band, :] = edge[-band:, :] = True
    edge[:, :band] = edge[:, -band:] = True
    return float(magenta(rgb)[edge].mean())


def frame_problems(strip, cell, picture):
    """What is wrong with the frames of a cut strip: no figure, or a figure larger than its cell."""
    image = Image.open(strip).convert("RGBA")
    width, height = image.size
    if height != cell or width == 0 or width % cell:
        return [f"{picture}: the strip is {width}x{height}, not whole frames of {cell} px"]
    alpha = np.array(image)[..., 3]
    problems = []
    for index in range(width // cell):
        frame = alpha[:, index * cell:(index + 1) * cell]
        if not frame.any():
            problems.append(f"{picture}: frame {index + 1} has no figure")
            continue
        ys, xs = np.nonzero(frame)
        if xs.min() == 0 or ys.min() == 0 or xs.max() == cell - 1 or ys.max() == cell - 1:
            problems.append(f"{picture}: frame {index + 1} has a figure larger than its cell (clipped at the edge)")
    return problems


def figure_reach_over(figure, at):
    """(line, reach) for each line where figure pixels are on both sides of column `at`. The reach is how far the
    figure run through `at` goes past the border on its thinner side, in pixels: an outline's anti-aliasing or a
    JPEG halo on one side does not count, a figure that is on both sides does."""
    reaches = []
    for line in np.flatnonzero(figure[:, at - 1] & figure[:, at + 1]):
        row = figure[line]
        background = np.flatnonzero(~row)
        before = background[background < at]
        after = background[background > at]
        start = before.max() + 1 if before.size else 0
        end = after.min() - 1 if after.size else row.size - 1
        reaches.append((int(line), int(min(at - start, end - at))))
    return reaches


def slot_crossings(rgb, body):
    """The (frame, frame) pairs whose slot border a figure crosses: a figure reaching more than half a virtual pixel
    past the border on both sides. Frames count from 1, row by row."""
    (grid_w, grid_h), xs, ys = SLOT_GRIDS[body]
    height, width = rgb.shape[:2]
    figure = ~magenta(rgb)
    scale_x, scale_y = width / grid_w, height / grid_h
    cols, rows = len(xs) - 1, len(ys) - 1
    pairs = set()
    for k in range(1, cols):  # the border between columns k-1 and k, over every row
        for line, reach in figure_reach_over(figure, round(xs[k] * scale_x)):
            if reach > scale_x / 2:
                row = sum(1 for bound in ys[1:-1] if line >= bound * scale_y)
                pairs.add((row * cols + k, row * cols + k + 1))
    for j in range(1, rows):  # the border between rows j-1 and j, over every column
        for line, reach in figure_reach_over(figure.T, round(ys[j] * scale_y)):
            if reach > scale_y / 2:
                col = sum(1 for bound in xs[1:-1] if line >= bound * scale_x)
                pairs.add(((j - 1) * cols + col + 1, j * cols + col + 1))
    return sorted(pairs)


def publish(source, target):
    """Copy beside the target and rename it into place, so that an older file is never half replaced."""
    part = target.with_name(target.name + ".part")
    shutil.copyfile(source, part)
    os.replace(part, target)


def strip_files(body, name, source):
    """The strips of one direction, with their widths: one 8-frame strip, or the h0 and h1 halves of heroic_128."""
    cell, _ = BODIES[body]
    if body == "heroic_128":
        return [(f"{name}_{source}_{half}.png", 4 * cell) for half in ("h0", "h1")]
    return [(f"{name}_{source}.png", FRAMES[body] * cell)]


def strip_check(strips, perspective, body, name):
    """(missing, wrong size): every strip the sheet needs, checked before upstream runs."""
    cell, _ = BODIES[body]
    missing, wrong = [], []
    for source in SOURCES[perspective]:
        for file_name, width in strip_files(body, name, source):
            path = strips / file_name
            try:
                size = Image.open(path).size if path.is_file() else None
            except OSError:
                size = (0, 0)
            if size is None:
                missing.append(file_name)
            elif size != (width, cell):
                wrong.append(f"{file_name} is {size[0]}x{size[1]}, not {width}x{cell}")
    return missing, wrong


def cut(picture, body, out, tools):
    cell, _ = BODIES[body]
    try:
        with Image.open(picture) as image:
            rgb = np.array(image.convert("RGB"))
    except (OSError, ValueError) as error:
        fail(f"cannot read {picture}: {error}")
    frames = FRAMES[body]
    ratio_w, ratio_h = RATIO[frames]
    height, width = rgb.shape[:2]
    if abs(width / height - ratio_w / ratio_h) > RATIO_TOLERANCE * ratio_w / ratio_h:
        fail(f"{picture}: a {body} picture holds {frames} frames, so it is painted at {ratio_w}:{ratio_h}; "
             f"this one is {width}x{height}. Nothing was written. Paint it at {ratio_w}:{ratio_h} and run again.")
    share = border_magenta_share(rgb)
    if share < BORDER_SHARE:
        fail(f"{picture}: the background is not plain magenta: {share:.0%} of its border is magenta, "
             f"{BORDER_SHARE:.0%} is needed. Paint the background #FF00FF and run again.")
    crossed = slot_crossings(rgb, body)
    if crossed:
        pairs = "; ".join(f"frame {first} and frame {second}" for first, second in crossed)
        fail(f"{picture}: a figure crosses the slot border between {pairs}. Nothing was written. "
             "Paint the figure smaller so that it stays inside its frame, and run again.")
    with tempfile.TemporaryDirectory() as tmp:
        strip = Path(tmp) / "strip.png"
        code, _, err = run_upstream(tools, "extract_nb3_strip.py",
                                    ["--input", str(picture), "--archetype", body, "--output", str(strip)])
        if code != 0 or not strip.is_file():
            fail(f"{picture}: the upstream cut failed (exit {code}): {last_lines(err)}")
        problems = frame_problems(strip, cell, picture)
        if problems:
            fail("; ".join(problems) + ". Nothing was written. Paint that frame again.")
        count = Image.open(strip).size[0] // cell
        if count != frames:
            fail(f"{picture}: the cut gives {count} frames, {frames} are needed for {body}. Nothing was written.")
        out.parent.mkdir(parents=True, exist_ok=True)
        publish(strip, out)
    frames = Image.open(out).size[0] // cell
    print(f"cut: wrote {out} ({frames} frames of {cell} px)")
    return 0


def views_of(body):
    return " or ".join(view for view, (_, bodies) in VIEWS.items() if body in bodies)


def sheet(view, body, strips, name, out, tools):
    perspective, bodies = VIEWS[view]
    if body not in bodies:
        print(f"character: --view {view} takes {', '.join(bodies)}; {body} takes --view {views_of(body)}",
              file=sys.stderr)
        return 2
    cell, foot = BODIES[body]
    missing, wrong = strip_check(strips, perspective, body, name)
    if missing or wrong:
        parts = []
        if missing:
            parts.append("missing " + ", ".join(missing))
        if wrong:
            parts.append("wrong size: " + "; ".join(wrong))
        fail(f"the strips in {strips} are not all there: {'; '.join(parts)}. Nothing was written. "
             "Cut those pictures again.")
    with tempfile.TemporaryDirectory() as tmp:
        sheet_png = Path(tmp) / "sheet.png"
        code, stdout, err = run_upstream(tools, "assemble_sheet.py", [
            "--perspective", perspective, "--archetype", body, "--input-dir", str(strips), "--prefix", name,
            "--output", str(sheet_png), "--emit-meta"])
        try:
            report = json.loads(stdout)
        except ValueError:
            report = None
        if report is None or not sheet_png.is_file():
            fail(f"the upstream sheet failed (exit {code}): {last_lines(err or stdout)}")
        qc = report["qc"]
        problems = []
        if qc["totalEmptyFrames"]:
            problems.append(f"{qc['totalEmptyFrames']} empty frame(s) in the strips")
        if qc["totalClipFrames"]:
            problems.append(f"{qc['totalClipFrames']} clipped frame(s): a figure is larger than its cell")
        if problems:
            fail("; ".join(problems) + ". Nothing was written. Cut those pictures again.")
        for row in qc["floatingFootRows"]:
            print(f"LOOK: row {row} may have a floating foot or a foot that moves up; look at it at three times its size")
        if qc["maxHeadCxWobblePx"] > WOBBLE_LIMIT:
            print(f"LOOK: the head moves {qc['maxHeadCxWobblePx']:.1f} px sideways between frames; judge the wobble by eye")
        meta_path = Path(tmp) / "sheet.meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta.update({"file": out.name, "footY": foot, "output": str(out)})
        meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        out.parent.mkdir(parents=True, exist_ok=True)
        target_meta = out.with_name(out.stem + ".meta.json")
        publish(sheet_png, out)
        publish(meta_path, target_meta)
    width, height = report["sheetSize"]
    print(f"sheet: wrote {out} ({width}x{height}, rows {', '.join(report['rows'])}) and {target_meta}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Cut painted pixel-character pictures and sheet them.")
    parser.add_argument("--tools", required=True, type=Path, help="the tools folder of nb3-pixel-craft")
    commands = parser.add_subparsers(dest="command", required=True)
    cut_parser = commands.add_parser("cut", help="one painted picture into a strip of frames")
    cut_parser.add_argument("picture", type=Path)
    cut_parser.add_argument("--body", required=True, choices=sorted(BODIES))
    cut_parser.add_argument("--out", required=True, type=Path, help="the strip to write (FILE.png)")
    sheet_parser = commands.add_parser("sheet", help="the strips of one movement into one sheet")
    sheet_parser.add_argument("--view", required=True, choices=sorted(VIEWS))
    sheet_parser.add_argument("--body", required=True, choices=sorted(BODIES))
    sheet_parser.add_argument("--strips", required=True, type=Path, help="the folder of the strips")
    sheet_parser.add_argument("--name", required=True, help="the strips' prefix, e.g. Knight_walk")
    sheet_parser.add_argument("--out", required=True, type=Path, help="the sheet to write (FILE.png)")
    args = parser.parse_args(argv)
    if not (args.tools / "assemble_sheet.py").is_file() or not (args.tools / "extract_nb3_strip.py").is_file():
        fail(f"no nb3-pixel-craft tools in {args.tools}")
    if args.command == "cut":
        return cut(args.picture, args.body, args.out, args.tools)
    return sheet(args.view, args.body, args.strips, args.name, args.out, args.tools)


if __name__ == "__main__":
    sys.exit(main())
