#!/usr/bin/env python3
"""Surface (material) sets for scene-look: fetch one from Poly Haven, make one from a tile, or check one.

Run by `game_art.py material` through uv, with Pillow and NumPy. A set is a folder of three square pictures of one
size (basecolor, normal in OpenGL style, and orm: occlusion, roughness and metal as glTF packs them) and material.json.
Poly Haven's addresses are constants; a test may pass others as arguments. No key is used.
"""
import argparse
import hashlib
import http.client
import json
import math
import os
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image

API_ORIGIN = "https://api.polyhaven.com"
DOWNLOAD_ORIGIN = "https://dl.polyhaven.org"
USER_AGENT = "game-art"
TIMEOUT = 60  # seconds for one request
MAX_BYTES = 200 * 1024 * 1024  # per file
CHUNK = 64 * 1024
TEXTURE_EDGE = {"pc": 4096, "vr": 2048}
SIZES = {"1k": 1024, "2k": 2048, "4k": 4096}
# Our role, and the key of the picture in Poly Haven's file list: Diffuse, normal (OpenGL) and packed arm.
ROLES = (("basecolor", "Diffuse"), ("normal", "nor_gl"), ("orm", "arm"))
EXTENSIONS = (".jpg", ".jpeg", ".png")
NAME = re.compile(r"^[a-z0-9][a-z0-9_]*$")
# Seam and normal limits, picked from 131 real Poly Haven sets (the design's 3 and 2 did not fit them).
# A seam: the mean difference across the edge is over SEAM_FACTOR times the mean difference between
# neighbouring pixels inside, plus SEAM_LEVELS, and over the 98th percentile of those inside differences (a
# joint on the edge is then not enough). With 3 and 2, 14 genuine sets were refused (10 by their orm, whose smooth
# inside differences are small); 8 and 6 refuse none, and the closest genuine picture is 5.8 levels under.
# The same limits catch only 3 of 131 colour pictures cropped and resized back, and none shifted: a texture that
# looks alike at its edges tiles by eye, and no edge measure tells it from a seamless one.
SEAM_FACTOR, SEAM_LEVELS = 8, 6
# From here on a tile may have been cropped, or may be genuine: `make` asks a person to look.
LOOK_FACTOR, LOOK_LEVELS = 3, 2
# A normal map points out of the surface: blue averages 200 or more. Genuine sets average 214 and up; colour
# pictures 175 and down; an orm with metal everywhere, 252, fails on red. Red and green average within
# NORMAL_WINDOW of the middle, 128: genuine sets are at most 27 off; the corrugated-iron orm is 126 off.
NORMAL_BLUE, NORMAL_WINDOW = 200, 40
INFO_FIELDS = ("version", "name", "metres", "source", "author", "licence", "url", "estimated")
MAX_METRES = 1000  # a tile or a set larger than this is not a surface
SET_PICTURE = re.compile(r"^(basecolor|normal|orm)\.(jpg|jpeg|png)$")
IGNORED_FILES = (".DS_Store",)  # a Finder file does not make a folder hold other things


class Failure(Exception):
    """A set that cannot be made, fetched or passed. The message says what is wrong and what to do."""


def valid_metres(value):
    """A size in metres: a real number above 0 and at most MAX_METRES (not a bool, not NaN or infinite)."""
    return (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            and 0 < value <= MAX_METRES)


def in_unit(value):
    """A share from 0 to 1, with no NaN or infinity."""
    return isinstance(value, (int, float)) and math.isfinite(value) and 0 <= value <= 1


def refuse_unless_set(target):
    """An --out folder may be missing, empty, or an older set: material.json and only a set's files. Else Failure.

    Checked before any download or write, so that a folder that is not a set is left exactly as it was.
    """
    here = Path.cwd().resolve()
    if target.resolve() == here or target.resolve() in here.parents:
        raise Failure(f"{target} is the current folder or one of its parents; choose a folder of its own for --out, "
                      "nothing was changed")
    if not target.exists():
        return
    if not target.is_dir():
        raise Failure(f"{target} is not a folder; choose another --out, nothing was changed")
    names = sorted(p.name for p in target.iterdir() if p.name not in IGNORED_FILES)
    if not names:
        return
    if "material.json" not in names or not (target / "material.json").is_file():
        raise Failure(f"{target} holds {', '.join(names)} and no material.json, so it is not a set; choose another "
                      "--out, nothing was changed")
    others = [n for n in names if n != "material.json"
              and not (SET_PICTURE.match(n) and (target / n).is_file())]
    if others:
        raise Failure(f"{target} holds {', '.join(others)}, which is not part of a set; choose another --out, "
                      "nothing was changed")


# --- pictures ---------------------------------------------------------------------------------

def read_rgb(path):
    """The picture as an array of 8-bit RGB, rows by columns by channels."""
    with Image.open(path) as image:
        return np.array(image.convert("RGB"))


def periodic_blur(values, sigma):
    """A Gaussian blur that wraps at the edges, so that a tile stays closed at its seam."""
    rows, columns = values.shape
    fy = np.fft.fftfreq(rows)[:, None]
    fx = np.fft.fftfreq(columns)[None, :]
    kernel = np.exp(-2 * (np.pi * sigma) ** 2 * (fx ** 2 + fy ** 2))
    return np.real(np.fft.ifft2(np.fft.fft2(values) * kernel))


def to_bytes(values):
    """Floats from 0 to 1 as 8-bit values."""
    return np.clip(np.round(values * 255), 0, 255).astype(np.uint8)


def edge_differences(pixels):
    """(edge, inside, high) of PIXELS (int16, rows, columns, channels), in levels: the mean difference between the
    first and last column, and the mean and the 98th percentile of those between neighbouring columns."""
    edge_pixels = np.abs(pixels[:, 0] - pixels[:, -1]).sum(axis=1, dtype=np.int32) / 3.0
    inside_pixels = (np.abs(pixels[:, 1:] - pixels[:, :-1]).sum(axis=2, dtype=np.int32) / 3.0).ravel()
    return float(edge_pixels.mean()), float(inside_pixels.mean()), float(np.percentile(inside_pixels, 98))


def both_edges(rgb):
    """(name, edge, inside, high) for the columns and then for the rows."""
    pixels = rgb.astype(np.int16)
    for axis, view in (("column", pixels), ("row", pixels.transpose(1, 0, 2))):
        yield (axis, *edge_differences(view))


def seam_problem(rgb):
    """The seam rule across the columns, then across the rows: a sentence saying so, or None."""
    for axis, edge, inside, high in both_edges(rgb):
        if edge > SEAM_FACTOR * inside + SEAM_LEVELS and edge > high:
            return f"has a visible seam: its first and last {axis} differ by {edge:.1f} levels, neighbours by {inside:.1f}"
    return None


def seam_question(label, rgb):
    """The `LOOK:` line for a tile whose edge may be a seam though the rule lets it pass, or None."""
    found = [f"first and last {axis} differ by {edge:.1f} levels, neighbours by {inside:.1f}"
             for axis, edge, inside, _ in both_edges(rgb) if edge > LOOK_FACTOR * inside + LOOK_LEVELS]
    if not found:
        return None
    return (f"LOOK: {label} may not close at its edges ({'; '.join(found)}). View it repeated 2 x 2; if you see a line, "
            "run `game_art.py edit background-tile` on it and make the set again.")


def normal_problem(rgb):
    """Why a picture is not an OpenGL normal map, or None."""
    blue = rgb[..., 2].mean()
    if blue < NORMAL_BLUE:
        return f"its blue averages {blue:.0f}, where a normal map points out of the surface at {NORMAL_BLUE} or more"
    red, green = rgb[..., 0].mean(), rgb[..., 1].mean()
    if max(abs(red - 128), abs(green - 128)) > NORMAL_WINDOW:
        return (f"its red averages {red:.0f} and its green {green:.0f}; a normal map has both near 128, "
                f"within {NORMAL_WINDOW}")
    return None


def tile_problem(label, rgb):
    """What stops a colour picture from being a tile, or None: square, a power of two, no seam."""
    height, width = rgb.shape[:2]
    if width != height:
        return f"{label} is {width} x {height}, not square: resize it to a square first"
    if width & (width - 1):
        return f"{label} is {width} pixels, not a power of two: resize it to 256, 512, 1024 or 2048"
    seam = seam_problem(rgb)
    return f"{label} {seam}; run `game_art.py edit background-tile` to close it" if seam else None


# --- check ------------------------------------------------------------------------------------

def find_pictures(folder):
    """Each role's picture: its path, or a problem when it is missing or there are two."""
    found, problems = {}, []
    for role, _ in ROLES:
        paths = [folder / f"{role}{ext}" for ext in EXTENSIONS if (folder / f"{role}{ext}").is_file()]
        if not paths:
            problems.append(f"{role}: missing, there is no {role}.jpg or {role}.png")
        elif len(paths) > 1:
            problems.append(f"{role}: more than one picture ({', '.join(p.name for p in paths)}), keep one")
        else:
            found[role] = paths[0]
    return found, problems


def picture_problems(name, rgb, role, profile, reference):
    """The rules of Story 18 for one picture, in their order; the first failure is reported."""
    height, width = rgb.shape[:2]
    if width != height:
        return f"{name} is {width} x {height}, not square"
    if width & (width - 1):
        return f"{name} is {width} pixels, not a power of two"
    edge = TEXTURE_EDGE[profile]
    if width > edge:
        return f"{name} is {width} pixels, over the {profile} limit of {edge}"
    if reference and (width, height) != reference:
        return f"{name} is {width} x {height}, other pictures are {reference[0]} x {reference[1]}"
    seam = seam_problem(rgb)
    if seam:
        return (f"{name} {seam}; fetch the set again, or make it again from a painted tile with "
                "`game_art.py material make`")
    if role == "normal":
        problem = normal_problem(rgb)
        if problem:
            return f"{name} is not a normal map: {problem}"
    return None


def info_problems(folder):
    """material.json must be there with its fields, metres above 0."""
    path = folder / "material.json"
    if not path.is_file():
        return ["material.json: missing, the source file of the set is needed"]
    try:
        info = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return ["material.json: not readable JSON"]
    if not isinstance(info, dict):
        return ["material.json: must be a JSON object"]
    problems = [f"material.json: {field} is missing" for field in INFO_FIELDS if field not in info]
    if "metres" in info and not valid_metres(info["metres"]):
        problems.append("material.json: metres must be a number above 0 and at most 1000")
    return problems


def check_set(folder, profile="pc"):
    """Every problem with a set, as a list of sentences that name the picture. An empty list passes."""
    folder = Path(folder)
    if not folder.is_dir():
        return [f"{folder} is not a folder"]
    found, problems = find_pictures(folder)
    reference = None
    for role, _ in ROLES:
        if role not in found:
            continue
        try:
            rgb = read_rgb(found[role])
        except (OSError, ValueError):
            problems.append(f"{found[role].name} cannot be read as a picture")
            continue
        if reference is None:
            reference = rgb.shape[1], rgb.shape[0]
        problem = picture_problems(found[role].name, rgb, role, profile, reference)
        if problem:
            problems.append(problem)
    return problems + info_problems(folder)


# --- building a set in a folder beside the target ---------------------------------------------

def scratch(target):
    """A new folder beside TARGET, where a set is built before it replaces TARGET."""
    target.parent.mkdir(parents=True, exist_ok=True)
    build = Path(tempfile.mkdtemp(prefix=f".{target.name}-", dir=target.parent))
    os.chmod(build, 0o755)
    return build


def publish(build, target):
    """Move a finished build into TARGET; an older TARGET is removed only after the move."""
    old = None
    if target.exists():
        old = build.with_name(build.name + ".old")
        os.rename(target, old)
    try:
        os.rename(build, target)
    except OSError:
        if old is not None:
            os.rename(old, target)
        raise
    if old is not None:
        shutil.rmtree(old, ignore_errors=True)


def write_info(build, info):
    (build / "material.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")


# --- make -------------------------------------------------------------------------------------

def make(color, out, metres, roughness=0.8, metal=0.0, depth=1.0, name=None, author="own", licence="not stated"):
    """Make a set from a painted seamless tile: height from its brightness, then normal, occlusion and packing."""
    color = Path(color)
    target = Path(out)
    if not valid_metres(metres):
        raise Failure(f"metres must be a number above 0 and at most {MAX_METRES}, not {metres}")
    if not (in_unit(roughness) and in_unit(metal)):
        raise Failure("roughness and metal must be numbers from 0 to 1")
    if not (math.isfinite(depth) and depth > 0):
        raise Failure("depth must be a number above 0")
    refuse_unless_set(target)
    if target.resolve() in color.resolve().parents:
        raise Failure(f"{color} is inside {target}, which would be replaced; move the tile out of the folder first")
    try:
        rgb = read_rgb(color)
    except (OSError, ValueError) as error:
        raise Failure(f"{color} cannot be read as a picture: {error}")
    problem = tile_problem(color.name, rgb)
    if problem:
        raise Failure(problem)
    edge = rgb.shape[0]
    luminance = rgb.astype(np.float64) @ np.array([0.299, 0.587, 0.114]) / 255
    height = periodic_blur(luminance, max(1.0, edge / 64))
    slope_x = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) / 2  # across columns, wrapped
    slope_y = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) / 2  # down rows, wrapped
    strength = depth * edge / 16
    # OpenGL: green points up the texture, the way of the top row, so a rise toward the bottom is a fall in green.
    nx, ny = -slope_x * strength, slope_y * strength
    length = np.sqrt(nx ** 2 + ny ** 2 + 1)
    normal = np.stack([nx / length, ny / length, 1 / length], axis=2)
    wide = periodic_blur(height, edge / 8)
    occlusion = np.clip(1 - 2 * depth * (wide - height), 0, 1)
    packed = np.stack([occlusion, np.full_like(occlusion, roughness), np.full_like(occlusion, metal)], axis=2)
    info = {"version": 1, "name": name or target.resolve().name, "metres": metres, "source": f"tile: {color.name}",
            "author": author, "licence": licence, "url": "", "estimated": True}
    build = scratch(target)
    try:
        Image.fromarray(rgb).save(build / "basecolor.png")
        Image.fromarray(to_bytes(normal * 0.5 + 0.5)).save(build / "normal.png")
        Image.fromarray(to_bytes(packed)).save(build / "orm.png")
        write_info(build, info)
        publish(build, target)
    except BaseException:
        shutil.rmtree(build, ignore_errors=True)
        raise
    question = seam_question(color.name, rgb)
    if question:
        print(question)


# --- fetch from Poly Haven ----------------------------------------------------------------------

def check_origin(url, origin, what):
    """Refuse an address that is not on the origin (scheme, host and port) of the service."""
    parts = urllib.parse.urlsplit(url)
    if f"{parts.scheme}://{parts.netloc}".lower() != origin.lower():
        raise Failure(f"refused: {what} is at {parts.scheme}://{parts.netloc}, not on {origin}")


class SameOriginRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to the origin the request came from."""

    def __init__(self, origin, label):
        self.origin = origin
        self.label = label

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_origin(newurl, self.origin, f"the redirect of {self.label}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def opener_for(origin, label):
    return urllib.request.build_opener(SameOriginRedirects(origin, label))


def get_json(url, origin, name):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener_for(origin, "the answer").open(request, timeout=TIMEOUT) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise Failure(f"Poly Haven does not know {name}: check the name on its page address")
        raise Failure(f"Poly Haven answered HTTP {error.code} for {name}; try again later")
    except (http.client.HTTPException, ValueError) as error:
        raise Failure(f"Poly Haven's answer for {name} was cut off ({type(error).__name__}: {error}); "
                      "nothing was changed, run this again")
    except OSError as error:
        raise Failure(f"Poly Haven cannot be reached ({error}); check the network")
    try:
        return json.loads(body.decode("utf-8"))
    except ValueError:
        raise Failure(f"Poly Haven answered something that is not JSON for {name}")


def download(url, origin, path, label):
    """Save one picture into PATH while hashing it; return its md5. Only `origin` may serve it, and its redirects."""
    check_origin(url, origin, f"the {label} picture")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    digest = hashlib.md5()
    total = 0
    too_big = Failure(f"the {label} picture is over the size limit of {MAX_BYTES} bytes")
    try:
        with opener_for(origin, f"the {label} picture").open(request, timeout=TIMEOUT) as response, \
                open(path, "wb") as out:
            declared = response.headers.get("Content-Length", "")
            if declared.isdigit() and int(declared) > MAX_BYTES:
                raise too_big
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_BYTES:
                    raise too_big
                digest.update(chunk)
                out.write(chunk)
    except urllib.error.HTTPError as error:
        raise Failure(f"the {label} picture failed to download: HTTP {error.code}")
    except (http.client.HTTPException, ValueError) as error:
        raise Failure(f"the {label} picture was cut off ({type(error).__name__}: {error}); "
                      "nothing was changed, run this again")
    except OSError as error:
        raise Failure(f"the {label} picture failed to download: {error}")
    return digest.hexdigest()


def listed(listing, key, size, name):
    """The URL and md5 that Poly Haven lists for one picture at one size, or a reason."""
    try:
        entry = listing[key][size]["jpg"]
        url, digest = entry["url"], entry["md5"]
    except (KeyError, TypeError):
        raise Failure(f"{name} has no {key} picture at {size} as a JPG, so it is not a texture set of the three "
                      f"pictures (Diffuse, nor_gl and arm) at {size}; choose another name or another size")
    if not isinstance(url, str) or not isinstance(digest, str):
        raise Failure(f"Poly Haven lists {key} of {name} without an address or md5")
    return url, digest


def verify_fetched(build, size):
    """Each downloaded picture must be readable and square, and of the size asked for."""
    want = SIZES[size]
    for role, key in ROLES:
        path = build / f"{role}.jpg"
        try:
            with Image.open(path) as image:
                width, height = image.size
        except (OSError, ValueError):
            raise Failure(f"{key} ({role}.jpg) from Poly Haven is not a readable picture")
        if (width, height) != (want, want):
            raise Failure(f"{role}.jpg is {width} x {height}, not {want} x {want} as {size} needs")


def fetch(name, out, size="1k", api=None, files=None):
    """Fetch one texture set from Poly Haven into OUT. Nothing changes in OUT unless all of it arrives."""
    if not NAME.match(name):
        raise Failure(f"{name!r} is not a Poly Haven name: use the name from its page address")
    refuse_unless_set(Path(out))
    api = api or API_ORIGIN
    files = files or DOWNLOAD_ORIGIN
    info = get_json(f"{api}/info/{name}", api, name)
    listing = get_json(f"{api}/files/{name}", api, name)
    pictures = [(role, *listed(listing, key, size, name)) for role, key in ROLES]
    dimensions = info.get("dimensions")
    authors = info.get("authors")
    if not (isinstance(dimensions, list) and len(dimensions) == 2 and all(
            isinstance(value, (int, float)) and value > 0 for value in dimensions)):
        raise Failure(f"Poly Haven gives no size in mm for {name}; make the set from a tile with --metres instead")
    if not valid_metres(dimensions[0] / 1000):
        raise Failure(f"Poly Haven's size of {name} is over {MAX_METRES} metres, which is not a surface")
    if not (isinstance(authors, dict) and authors):
        raise Failure(f"Poly Haven gives no author for {name}")
    target = Path(out)
    build = scratch(target)
    try:
        for role, url, digest in pictures:
            path = build / f"{role}.jpg"
            actual = download(url, files, path, role)
            if actual != digest:
                raise Failure(f"the {role} picture ({name}) does not match its md5 in the Poly Haven list; "
                              "nothing was changed, so run this again")
        verify_fetched(build, size)
        write_info(build, {"version": 1, "name": name, "metres": dimensions[0] / 1000, "source": "Poly Haven",
                           "author": ", ".join(authors), "licence": "CC0",  # every Poly Haven asset is CC0
                           "url": f"https://polyhaven.com/a/{name}", "estimated": False})
        publish(build, target)
    except BaseException:
        shutil.rmtree(build, ignore_errors=True)
        raise


# --- command line -----------------------------------------------------------------------------

def metres_arg(text):
    value = float(text)
    if not valid_metres(value):
        raise argparse.ArgumentTypeError(f"{text} must be above 0 and at most {MAX_METRES}")
    return value


def depth_arg(text):
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError(f"{text} must be above 0")
    return value


def unit(text):
    value = float(text)
    if not in_unit(value):
        raise argparse.ArgumentTypeError(f"{text} must be from 0 to 1")
    return value


def build_parser():
    parser = argparse.ArgumentParser(prog="game_art.py material",
                                     description="Surface sets: fetch one from Poly Haven, make one from a tile, check one.")
    verbs = parser.add_subparsers(dest="verb", required=True, metavar="VERB")
    fetching = verbs.add_parser("fetch", help="a CC0 set from Poly Haven by its name")
    fetching.add_argument("name", help="the name on Poly Haven's page address, e.g. cobblestone_floor_08")
    fetching.add_argument("--out", required=True, metavar="DIR", help="the set's folder; replaced only when complete")
    fetching.add_argument("--size", choices=sorted(SIZES), default="1k", help="picture size (default 1k)")
    making = verbs.add_parser("make", help="a set from a painted seamless tile")
    making.add_argument("color", metavar="COLOR.png", help="the tile: square, a power of two, no seam")
    making.add_argument("--out", required=True, metavar="DIR", help="the set's folder; replaced only when complete")
    making.add_argument("--metres", type=metres_arg, required=True, help="the size of one tile in metres")
    making.add_argument("--roughness", type=unit, default=0.8, help="0 to 1 (default 0.8)")
    making.add_argument("--metal", type=unit, default=0.0, help="0 to 1 (default 0)")
    making.add_argument("--depth", type=depth_arg, default=1.0, help="how strong the bumps are (default 1.0)")
    making.add_argument("--name", help="the set's name (default: the folder's name)")
    making.add_argument("--author", default="own", help="default: own")
    making.add_argument("--licence", default="not stated", help="default: not stated")
    checking = verbs.add_parser("check", help="the rules of a set; names the picture that fails")
    checking.add_argument("folder", metavar="DIR")
    checking.add_argument("--profile", choices=sorted(TEXTURE_EDGE), default="pc",
                          help="the texture edge: pc 4096, vr 2048 (default pc)")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.verb == "fetch":
            fetch(args.name, args.out, size=args.size)
            print(f"material: {args.name} fetched into {args.out}")
            return 0
        if args.verb == "make":
            make(args.color, args.out, args.metres, roughness=args.roughness, metal=args.metal, depth=args.depth,
                 name=args.name, author=args.author, licence=args.licence)
            print(f"material: made {args.out} from {args.color}; run `material check` on it")
            return 0
        problems = check_set(args.folder, args.profile)
        for problem in problems:
            print(f"material: {problem}", file=sys.stderr)
        if problems:
            return 1
        print(f"material: {args.folder} passes the {args.profile} rules")
        return 0
    except Failure as failure:
        print(f"material: {failure}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
