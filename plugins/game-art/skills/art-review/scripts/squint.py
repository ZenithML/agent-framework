#!/usr/bin/env python3
"""Squint at a picture: one PNG of three panels, and the brightness numbers of the picture.

Run by `game_art.py squint` through uv, with Pillow and NumPy. The panels sit side by side, each of one size:
the picture, its lightness in greys, and three tones of a small copy (what the eye lands on). The numbers are
printed over the pixels with alpha of at least 128, in CIE L* (0 to 100). No verdict is printed: the skill
reads the numbers against ART.md and the kind of asset.
"""
import argparse
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image

SMALL_SIDE = 320  # both sides at most this: enlarged by the largest whole factor that keeps both within PANEL_SIDE
PANEL_SIDE = 640  # a larger side is made to fit this
TONE_SIDE = 64  # the copy for the tones is shrunk to this on its longer side, no larger than the picture
MIDDLE_GREY = 128  # transparent pixels are shown on this
ALPHA_MIN = 128  # pixels with less alpha are left out of the numbers
TONE_LOW, TONE_HIGH = 35, 65  # dark is below 35, middle 35 to 65, light above 65
TONE_GREYS = np.array([0, MIDDLE_GREY, 255], dtype=np.uint8)
LUMA = np.array([0.2126, 0.7152, 0.0722])


class Failure(Exception):
    """A picture that cannot be squinted at. The message says what is wrong."""


def load(path):
    """The picture as an RGBA array, or Failure naming what is wrong with it."""
    try:
        with Image.open(path) as image:
            rgba = np.asarray(image.convert("RGBA"))
    except FileNotFoundError:
        raise Failure(f"there is no picture at {path}; give the path of a PNG, JPG or WebP")
    except Exception as error:  # Pillow raises many types for a broken file
        raise Failure(f"cannot read {path} as a picture ({error}); give a picture that opens")
    if not (rgba[:, :, 3] >= ALPHA_MIN).any():
        raise Failure(f"{path} has no pixel with alpha of at least {ALPHA_MIN}; there is nothing to squint at")
    return rgba


def lightness(rgb):
    """CIE L* (0 to 100) of sRGB pixels, an array of shape (..., 3) of 0 to 255."""
    srgb = rgb.astype(np.float64) / 255
    linear = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    luminance = linear @ LUMA
    cube = np.cbrt(luminance)
    low = (903.3 * luminance + 16) / 116
    return 116 * np.where(luminance > 216 / 24389, cube, low) - 16


def over_grey(rgba):
    """The picture's colour over middle grey, as RGB uint8, by its alpha."""
    alpha = rgba[:, :, 3:4].astype(np.float64) / 255
    blended = rgba[:, :, :3] * alpha + MIDDLE_GREY * (1 - alpha)
    return np.round(blended).astype(np.uint8)


def tones(lum):
    """0 for dark, 1 for middle, 2 for light, per L* value."""
    return np.where(lum < TONE_LOW, 0, np.where(lum <= TONE_HIGH, 1, 2))


def numbers(rgba):
    """The printed numbers over the pixels with alpha of at least ALPHA_MIN, at the picture's own size."""
    counted = rgba[rgba[:, :, 3] >= ALPHA_MIN][:, :3]
    lum = lightness(counted)
    share = tones(lum)
    total = len(lum)
    return {
        "counted": total,
        "near_black": 100 * np.mean(lum < 5),
        "near_white": 100 * np.mean(lum > 97),
        "p5": float(np.percentile(lum, 5)),
        "p95": float(np.percentile(lum, 95)),
        "dark": 100 * np.mean(share == 0),
        "middle": 100 * np.mean(share == 1),
        "light": 100 * np.mean(share == 2),
    }


def panel_size(width, height):
    """The size of each panel: enlarged, kept, or made to fit PANEL_SIDE."""
    longest = max(width, height)
    if longest > PANEL_SIDE:
        scale = PANEL_SIDE / longest
        return max(1, round(width * scale)), max(1, round(height * scale))
    if longest <= SMALL_SIDE:
        factor = min(PANEL_SIDE // width, PANEL_SIDE // height)
        return width * factor, height * factor
    return width, height


def resize(image, size):
    """Nearest neighbour when it grows, Lanczos when it shrinks; the same size comes back as it is."""
    if size == image.size:
        return image
    method = Image.Resampling.NEAREST if size[0] >= image.size[0] else Image.Resampling.LANCZOS
    return image.resize(size, method)


def tone_copy(rgba):
    """A copy shrunk to TONE_SIDE on its longer side, no larger than the picture, as tone greys (RGB)."""
    height, width = rgba.shape[:2]
    longest = max(width, height)
    if longest > TONE_SIDE:
        scale = TONE_SIDE / longest
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        small = np.asarray(Image.fromarray(rgba).resize(size, Image.Resampling.BOX))
    else:
        small = rgba
    grey = TONE_GREYS[tones(lightness(small[:, :, :3]))]
    grey[small[:, :, 3] < ALPHA_MIN] = MIDDLE_GREY
    return Image.fromarray(grey).convert("RGB")


def panels(rgba):
    """One image of three panels side by side, each of one size."""
    width, height = rgba.shape[1], rgba.shape[0]
    size = panel_size(width, height)
    picture = over_grey(rgba)
    lum = lightness(picture)
    greys = np.round(np.clip(lum, 0, 100) * 2.55).astype(np.uint8)
    canvas = Image.new("RGB", (size[0] * 3, size[1]))
    canvas.paste(resize(Image.fromarray(picture), size), (0, 0))
    canvas.paste(resize(Image.fromarray(greys).convert("RGB"), size), (size[0], 0))
    canvas.paste(resize(tone_copy(rgba), size), (2 * size[0], 0))
    return canvas, size


def report(path, rgba, stats, size, out):
    """The numbers, each line naming what it means."""
    height, width = rgba.shape[:2]
    yield (f"squint: {path} is {width} x {height} px; {stats['counted']} pixels with alpha of at least "
           f"{ALPHA_MIN} are counted, the rest are left out")
    yield f"squint: near black (L* below 5): {stats['near_black']:.1f} % of the counted pixels"
    yield f"squint: near white (L* above 97): {stats['near_white']:.1f} % of the counted pixels"
    yield f"squint: 5th percentile L* {stats['p5']:.1f} (5 % of the pixels are this dark or darker)"
    yield f"squint: 95th percentile L* {stats['p95']:.1f} (5 % of the pixels are this light or lighter)"
    yield f"squint: dark tone (L* below {TONE_LOW}): {stats['dark']:.1f} %"
    yield f"squint: middle tone (L* {TONE_LOW} to {TONE_HIGH}): {stats['middle']:.1f} %"
    yield f"squint: light tone (L* above {TONE_HIGH}): {stats['light']:.1f} %"
    yield (f"squint: wrote {out}: three panels of {size[0]} x {size[1]} px, left to right: the picture, "
           f"its lightness in greys, its three tones")


def write(canvas, out):
    """Write beside OUT and rename, so that a failed write leaves the older file as it was."""
    part = out.with_name(f".{out.name}.part.png")
    try:
        canvas.save(part, format="PNG")
        os.replace(part, out)
    except OSError as error:
        raise Failure(f"cannot write {out} ({error.strerror or error}); check the folder exists and is writable")
    finally:
        if part.exists():
            part.unlink()


def run(picture, out):
    source = Path(picture)
    target = Path(out)
    if source.resolve() == target.resolve():
        raise Failure(f"--out is the picture itself ({picture}); give another file, such as squint.png")
    rgba = load(picture)
    stats = numbers(rgba)
    canvas, size = panels(rgba)
    write(canvas, target)
    return stats, rgba, size


def main(argv=None):
    parser = argparse.ArgumentParser(prog="squint.py", description="Three panels and brightness numbers of a picture.")
    parser.add_argument("picture", metavar="PICTURE")
    parser.add_argument("--out", required=True, metavar="FILE.png", help="the panels, as a PNG beside the picture")
    args = parser.parse_args(argv)
    try:
        stats, rgba, size = run(args.picture, args.out)
    except Failure as failure:
        print(f"squint: {failure}", file=sys.stderr)
        return 1
    for line in report(args.picture, rgba, stats, size, args.out):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
