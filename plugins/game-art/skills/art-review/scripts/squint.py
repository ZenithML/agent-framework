#!/usr/bin/env python3
"""Squint at a picture: one PNG of three panels, and the brightness numbers of the picture.

Run by `game_art.py squint` through uv, with Pillow and NumPy. The panels sit side by side, each of one size:
the picture, its lightness in greys, and three tones of a small copy (what the eye lands on). Transparent pixels
are a light and dark checker in every panel. The numbers are printed over the pixels with alpha of at least 128,
in CIE L* (0 to 100), read a strip at a time so that a large picture does not need its numbers in memory. No
verdict is printed: the skill reads the numbers against ART.md and the kind of asset.
"""
import argparse
import errno
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

SMALL_SIDE = 320  # both sides at most this: enlarged by the largest whole factor that keeps both within PANEL_SIDE
PANEL_SIDE = 640  # a larger side is made to fit this
TONE_SIDE = 64  # the copy for the tones is shrunk to this on its longer side, no larger than the picture
ALPHA_MIN = 128  # pixels with less alpha are left out of the numbers and shown as the checker
TONE_LOW, TONE_HIGH = 35, 65  # the printed shares: dark is below 35, middle 35 to 65, light above 65
TONE_GREYS = np.array([0, 128, 255], dtype=np.uint8)
CHECK_LIGHT, CHECK_DARK = 200, 100  # the checker that stands for transparency
CHECKER_FIELDS = 20  # a checker field is 1/20 of a panel's longer side
MIN_SPREAD = 30  # the tone limits count a spread of the 5th and 95th percentile under this as this
STRIP_PIXELS = 4_000_000  # the numbers are read this many pixels at a time
BINS = 10001  # L* to 0.01, for the histogram that the percentiles come from
LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


class Failure(Exception):
    """A picture that cannot be squinted at, or an --out that cannot be written. The message says what to do."""


def lightness(rgb):
    """CIE L* (0 to 100) of sRGB pixels, an array of shape (..., 3) of 0 to 255, in float32."""
    srgb = np.asarray(rgb, dtype=np.float32) / np.float32(255)
    linear = np.where(srgb <= 0.04045, srgb / np.float32(12.92), ((srgb + 0.055) / 1.055) ** 2.4)
    luminance = (linear.astype(np.float32) @ LUMA).astype(np.float32)
    low = (903.3 * luminance + 16) / 116
    return (116 * np.where(luminance > 216 / 24389, np.cbrt(luminance), low) - 16).astype(np.float32)


def index_of(lum):
    """The histogram bin of L* values: L* to 0.01."""
    return np.clip(np.round(lum * 100), 0, BINS - 1).astype(np.int64)


def tones(lum):
    """0 for dark (below 35), 1 for middle (35 to 65), 2 for light (above 65), per L* value."""
    index = index_of(lum)
    return np.where(index < TONE_LOW * 100, 0, np.where(index <= TONE_HIGH * 100, 1, 2))


def tone_limits(p5, p95):
    """The limits of the tone panel: the middle of the 5th and 95th percentile, a sixth of their distance each way."""
    middle = (p5 + p95) / 2
    spread = max(p95 - p5, MIN_SPREAD)
    return middle - spread / 6, middle + spread / 6


def panel_tones(lum, low, high):
    """0 for dark (below low), 2 for light (above high), 1 for middle, per L* value."""
    return np.where(lum < low, 0, np.where(lum > high, 2, 1))


def measure(strips):
    """The numbers over the pixels with alpha of at least ALPHA_MIN, from RGBA strips, without holding them all."""
    hist = np.zeros(BINS, dtype=np.int64)
    for strip in strips:
        counted = strip[strip[:, :, 3] >= ALPHA_MIN][:, :3]
        if len(counted):
            hist += np.bincount(index_of(lightness(counted)), minlength=BINS)
    total = int(hist.sum())
    if total == 0:
        return {"counted": 0}
    index = np.arange(BINS)
    cumulative = np.cumsum(hist)

    def share(mask):
        return 100 * float(hist[mask].sum()) / total

    def percentile(q):
        return float(np.searchsorted(cumulative, q / 100 * total)) / 100

    return {
        "counted": total,
        "near_black": share(index < 5 * 100),
        "near_white": share(index > 97 * 100),
        "p5": percentile(5),
        "p95": percentile(95),
        "dark": share(index < TONE_LOW * 100),
        "middle": share((index >= TONE_LOW * 100) & (index <= TONE_HIGH * 100)),
        "light": share(index > TONE_HIGH * 100),
    }


def numbers(picture):
    """The numbers of a Pillow picture, or of one RGBA array."""
    if isinstance(picture, Image.Image):
        return survey(picture)
    return measure([picture])


def to_rgba(image):
    """The picture as RGBA. A 16-bit or 32-bit grey is scaled to 8 bits (65535 becomes 255); its transparent colour,
    when the file names one, is transparent."""
    if image.mode == "I" or image.mode.startswith("I;16"):
        raw = np.asarray(image, dtype=np.float32)
        grey = np.clip(raw / 257, 0, 255).astype(np.uint8)
        key = image.info.get("transparency")
        alpha = np.full(grey.shape, 255, dtype=np.uint8)
        if isinstance(key, int):
            alpha[raw == key] = 0
        return Image.fromarray(np.dstack([grey, grey, grey, alpha]), "RGBA")
    return image.convert("RGBA")


def strips_of(image):
    """The RGBA pixels of a picture, STRIP_PIXELS at a time, top to bottom."""
    width, height = image.size
    step = max(1, STRIP_PIXELS // max(1, width))
    for top in range(0, height, step):
        bottom = min(height, top + step)
        yield np.asarray(to_rgba(image.crop((0, top, width, bottom))))


def survey(image):
    """The numbers of a picture, at its own size."""
    return measure(strips_of(image))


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


def checker(size):
    """Light and dark fields, each 1/20 of the panel's longer side."""
    width, height = size
    field = max(1, round(max(width, height) / CHECKER_FIELDS))
    yy, xx = np.mgrid[0:height, 0:width]
    return np.where((xx // field + yy // field) % 2 == 0, CHECK_LIGHT, CHECK_DARK).astype(np.uint8)


def over_checker(colour, shown, check):
    """colour (height, width, 3) where shown, the checker elsewhere."""
    out = np.repeat(check[:, :, None], 3, axis=2)
    out[shown] = colour[shown]
    return out


def tone_panel(source, size, low, high):
    """Three tones of a copy shrunk to TONE_SIDE, enlarged to the panel: transparent pixels are left for the checker."""
    width, height = source.size
    longest = max(width, height)
    copy = source
    if longest > TONE_SIDE:
        scale = TONE_SIDE / longest
        copy = source.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.Resampling.BOX)
    arr = np.asarray(copy)
    grey = TONE_GREYS[panel_tones(lightness(arr[:, :, :3]), low, high)]
    grey_big = np.asarray(Image.fromarray(grey).resize(size, Image.Resampling.NEAREST))
    shown_big = np.asarray(Image.fromarray(np.where(arr[:, :, 3] >= ALPHA_MIN, 255, 0).astype(np.uint8))
                           .resize(size, Image.Resampling.NEAREST)) >= ALPHA_MIN
    return grey_big, shown_big


def panels(source, stats):
    """One image of three panels side by side, each of one size, and the tone limits used."""
    width, height = source.size
    size = panel_size(width, height)
    low, high = tone_limits(stats["p5"], stats["p95"])
    check = checker(size)
    full = to_rgba(source)
    arr = np.asarray(resize(full, size))
    shown = arr[:, :, 3] >= ALPHA_MIN
    picture = over_checker(arr[:, :, :3], shown, check)
    lum = lightness(arr[:, :, :3])
    greys = np.clip(np.round(np.clip(lum, 0, 100) * 2.55), 0, 255).astype(np.uint8)
    grey_panel = over_checker(np.repeat(greys[:, :, None], 3, axis=2), shown, check)
    grey, tone_shown = tone_panel(full, size, low, high)
    tone = over_checker(np.repeat(grey[:, :, None], 3, axis=2), tone_shown, check)
    canvas = np.concatenate([picture, grey_panel, tone], axis=1)
    return Image.fromarray(canvas.astype(np.uint8)), size, low, high


def open_picture(path):
    """The picture as Pillow opens it, turned as its EXIF says, and its frame count; Failure naming it otherwise."""
    try:
        image = Image.open(path)
        image.load()  # the pixels, so that a truncated file is named here and not at the EXIF turn
    except FileNotFoundError:
        raise Failure(f"{path}: no such file; give the path of a PNG, JPG or WebP")
    except (Image.DecompressionBombError, MemoryError):
        raise Failure(f"{path}: too large to squint at here; give a smaller picture")
    except Exception as error:  # Pillow raises many types for a broken or cut-off file
        raise Failure(f"{path}: cannot read it as a picture ({error}); give a picture that opens")
    if image.mode == "F":
        raise Failure(f"{path}: a float picture is not read, as its values are not a 16-bit grey; "
                      "save it as a PNG of 8 or 16 bits first")
    if image.mode == "I":
        low, high = image.getextrema()
        if low < 0 or high > 65535:
            raise Failure(f"{path}: 32-bit values from {low} to {high} are outside 0 to 65535; "
                          "save it as a 16-bit PNG first")
    frames = getattr(image, "n_frames", 1)
    try:
        return ImageOps.exif_transpose(image), frames
    except Exception as error:
        raise Failure(f"{path}: cannot turn it as its EXIF says ({error}); give a picture without that tag")


def too_long(out):
    return Failure(f"--out {out}: the name is too long for this folder; give a shorter file name")


def write(canvas, out):
    """Write beside OUT and rename, so that a failed write leaves the older file as it was."""
    part = out.with_name(f".{out.name}.part.png")
    try:
        canvas.save(part, format="PNG")
        os.replace(part, out)
    except OSError as error:
        if error.errno == errno.ENAMETOOLONG:
            raise too_long(out)
        raise Failure(f"cannot write {out} ({error.strerror or error}); check the folder is writable")
    finally:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass  # the part file has no name the system takes; nothing was written under it


def check_out(picture, out):
    """Refuse an --out that is a folder or the picture itself; make its missing folder."""
    target = Path(out)
    try:
        folder = str(out).endswith(("/", os.sep)) or target.is_dir()
        same = not folder and target.exists() and os.path.samefile(picture, target)
    except OSError as error:
        if error.errno == errno.ENAMETOOLONG:
            raise too_long(out)
        raise Failure(f"--out {out}: cannot use this name ({error.strerror or error})")
    if folder:
        raise Failure(f"--out {out} is a folder; give a file name, such as squint.png")
    if same:
        raise Failure(f"--out {out} is the picture itself ({picture}); give another file, such as squint.png")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise Failure(f"--out {out}: cannot make the folder {target.parent} ({error.strerror or error})")
    return target


def run(picture, out):
    """Write the panels and return what to print."""
    image, frames = open_picture(picture)
    target = check_out(picture, out)
    try:
        stats = survey(image)
        if stats["counted"] == 0:
            raise Failure(f"{picture}: no pixel has alpha of at least {ALPHA_MIN}; nothing to squint at")
        canvas, size, low, high = panels(image, stats)
    except (MemoryError, Image.DecompressionBombError):
        raise Failure(f"{picture}: too large to squint at here; give a smaller picture")
    write(canvas, target)
    return image.size, frames, stats, size, low, high


def report(picture, out, size_of_picture, frames, stats, size, low, high):
    """The numbers, each line naming what it means."""
    width, height = size_of_picture
    first = f" (first frame of {frames} used)" if frames > 1 else ""
    yield (f"squint: {picture} is {width} x {height} px{first}; {stats['counted']} pixels with alpha of at least "
           f"{ALPHA_MIN} are counted, the rest are left out")
    yield f"squint: near black (L* below 5): {stats['near_black']:.1f} % of the counted pixels"
    yield f"squint: near white (L* above 97): {stats['near_white']:.1f} % of the counted pixels"
    yield f"squint: 5th percentile L* {stats['p5']:.1f} (5 % of the pixels are this dark or darker)"
    yield f"squint: 95th percentile L* {stats['p95']:.1f} (5 % of the pixels are this light or lighter)"
    yield f"squint: dark tone (L* below {TONE_LOW}): {stats['dark']:.1f} %"
    yield f"squint: middle tone (L* {TONE_LOW} to {TONE_HIGH}): {stats['middle']:.1f} %"
    yield f"squint: light tone (L* above {TONE_HIGH}): {stats['light']:.1f} %"
    yield (f"squint: tone limits of the panels: dark below L* {low:.1f}, light above {high:.1f} "
           f"(from the 5th and 95th percentile)")
    yield (f"squint: wrote {out}: three panels of {size[0]} x {size[1]} px, left to right: the picture, "
           f"its lightness in greys, its three tones")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="squint.py", description="Three panels and brightness numbers of a picture.")
    parser.add_argument("picture", metavar="PICTURE")
    parser.add_argument("--out", required=True, metavar="FILE.png", help="the panels, as a PNG; its folder is made")
    args = parser.parse_args(argv)
    try:
        size_of_picture, frames, stats, size, low, high = run(args.picture, args.out)
    except Failure as failure:
        print(str(failure), file=sys.stderr)
        return 1
    for line in report(args.picture, args.out, size_of_picture, frames, stats, size, low, high):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
