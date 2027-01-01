"""The surface (material) sets of scene-look (docs/specs/game-art, Architecture 11, Stories 18 and 20).

`game_art.py material fetch|make|check` runs skills/scene-look/scripts/material.py through uv, as `character` does.
Two kinds of test here:

(a) The script itself, imported from its file. Poly Haven stands in as a local HTTP server on 127.0.0.1: its address
    is a function argument (`api=`, `files=`), or the module constants that hold the real hosts are patched. No test
    reaches the network, and no option or environment variable can point the script elsewhere.
(b) The wrapper in game_art.py, run as a command with a fake `uv` on PATH that records its arguments.

Pillow and NumPy are needed, as in test_pixel_character.py: without them this file is skipped, and with CI set it
fails, so that CI never skips it silently.
"""
import contextlib
import functools
import hashlib
import importlib.util
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
MATERIAL = ROOT / "plugins/game-art/skills/scene-look/scripts/material.py"
GAME_ART = ROOT / "plugins/game-art/skills/director/scripts/game_art.py"


def load_material():
    spec = importlib.util.spec_from_file_location("material", MATERIAL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


material = load_material()


# --- pictures ---------------------------------------------------------------------------------

def tile_array(size, seed=1):
    """Colour that wraps: random noise averaged with its neighbours, over and over, the edges joined."""
    noise = np.random.default_rng(seed).random((size, size, 3))
    for _ in range(3):
        noise = (noise + np.roll(noise, 1, 0) + np.roll(noise, -1, 0)
                 + np.roll(noise, 1, 1) + np.roll(noise, -1, 1)) / 5
    noise = (noise - noise.min()) / (noise.max() - noise.min())
    return (noise * 255).astype(np.uint8)


def gradient_array(size):
    """A ramp from left to right: its first and last columns are far apart, so it has a seam."""
    ramp = np.tile(np.linspace(0, 255, size).astype(np.uint8), (size, 1))
    return np.stack([ramp] * 3, axis=2)


def disc_array(size=256):
    """A bright disc of a quarter of the width on dark ground."""
    yy, xx = np.mgrid[0:size, 0:size]
    inside = (yy - size / 2) ** 2 + (xx - size / 2) ** 2 < (size / 4) ** 2
    value = np.where(inside, 230, 30).astype(np.uint8)
    return np.stack([value] * 3, axis=2)


def flat(width, height, colour):
    return np.zeros((height, width, 3), dtype=np.uint8) + np.array(colour, dtype=np.uint8)


def save(array, path):
    Image.fromarray(array).save(path)
    return path


@functools.lru_cache(maxsize=None)
def jpeg_bytes(kind, size):
    """The bytes of a JPEG picture: a tile, a flat normal map or a flat packed picture."""
    arrays = {"tile": lambda: tile_array(size), "normal": lambda: flat(size, size, (128, 128, 255)),
              "orm": lambda: flat(size, size, (255, 128, 0))}
    buffer = io.BytesIO()
    Image.fromarray(arrays[kind]()).save(buffer, format="JPEG", quality=95)
    return buffer.getvalue()


def md5(data):
    return hashlib.md5(data).hexdigest()


# --- a Poly Haven stand-in on 127.0.0.1 -------------------------------------------------------

class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):  # a client that gave up is not an error to print
        pass


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen.append((self.path, self.headers.get("User-Agent")))
        status, headers, body = self.server.routes.get(self.path, (404, {}, b"{}"))
        if callable(body):
            body = body()
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


def file_entries(base, name, blobs, size="1k"):
    """The answer of /files/NAME for the given picture bytes, keyed by Poly Haven's names."""
    return {key: {size: {"jpg": {"url": f"{base}/file/{name}_{key}.jpg", "md5": md5(blob), "size": len(blob)}}}
            for key, blob in blobs.items()}


def default_blobs():
    return {"Diffuse": jpeg_bytes("tile", 1024), "nor_gl": jpeg_bytes("normal", 1024),
            "arm": jpeg_bytes("orm", 1024)}


class StandCase(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()
        self.server = Server(("127.0.0.1", 0), Handler)
        self.server.routes = {}
        self.server.seen = []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"

    def publish(self, name="cobble", blobs=None, files=None, info=None):
        """Serve a set: /info, /files and each picture. Tests change the answers they need to break."""
        blobs = default_blobs() if blobs is None else blobs
        for key, blob in blobs.items():
            self.server.routes[f"/file/{name}_{key}.jpg"] = (200, {"Content-Type": "image/jpeg"}, blob)
        if files is None:
            files = file_entries(self.base, name, blobs)
        self.server.routes[f"/files/{name}"] = (200, {}, json.dumps(files).encode("utf-8"))
        if info is None:
            info = {"name": name, "authors": {"Jane Doe": "All"}, "dimensions": [2000, 2000]}
        self.server.routes[f"/info/{name}"] = (200, {}, json.dumps(info).encode("utf-8"))

    def file_requests(self):
        return [path for path, _ in self.server.seen if path.startswith("/file/")]

    def leftovers(self):
        """Folders a failed run may have left beside the set: their names start with a dot."""
        return sorted(p.name for p in self.tmp.iterdir() if p.name.startswith("."))

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = material.main(list(args))
        return code, err.getvalue()


# --- make -------------------------------------------------------------------------------------

class MakeTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()
        self.tile = save(tile_array(256), self.tmp / "tile.png")

    def test_a_tile_makes_a_complete_set_that_passes_check(self):
        out = self.tmp / "set"
        material.make(self.tile, out, metres=2.0)
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ["basecolor.png", "material.json", "normal.png", "orm.png"])
        self.assertEqual(material.check_set(out, "pc"), [])
        self.assertEqual(material.check_set(out, "vr"), [])

    def test_the_source_file_says_the_detail_is_estimated_and_the_defaults_apply(self):
        out = self.tmp / "set"
        material.make(self.tile, out, metres=2.0)
        info = json.loads((out / "material.json").read_text(encoding="utf-8"))
        self.assertEqual(info["version"], 1)
        self.assertEqual(info["name"], "set")
        self.assertEqual(info["metres"], 2.0)
        self.assertEqual(info["author"], "own")
        self.assertEqual(info["licence"], "not stated")
        self.assertIs(info["estimated"], True)
        self.assertIn("tile.png", info["source"])

    def test_the_name_author_and_licence_given_are_written(self):
        out = self.tmp / "set"
        material.make(self.tile, out, metres=1.5, name="Brick", author="Ann", licence="CC0")
        info = json.loads((out / "material.json").read_text(encoding="utf-8"))
        self.assertEqual((info["name"], info["author"], info["licence"]), ("Brick", "Ann", "CC0"))

    def test_a_bright_disc_bumps_green_the_opengl_way(self):
        # OpenGL: green points up the texture, which is toward the top row. A rise toward the bottom
        # edge of the disc's top edge is above it, so green is over 128 above the disc and under 128 below.
        colour = save(disc_array(), self.tmp / "disc.png")
        out = self.tmp / "set"
        material.make(colour, out, metres=1.0)
        normal = np.array(Image.open(out / "normal.png").convert("RGB")).astype(float)
        above = normal[56:63, 108:149, 1].mean()
        below = normal[193:201, 108:149, 1].mean()
        self.assertGreater(above, 128)
        self.assertLess(below, 128)

    def test_red_tilts_toward_the_rise_on_each_side_of_the_disc(self):
        colour = save(disc_array(), self.tmp / "disc.png")
        out = self.tmp / "set"
        material.make(colour, out, metres=1.0)
        normal = np.array(Image.open(out / "normal.png").convert("RGB")).astype(float)
        left = normal[108:149, 56:63, 0].mean()   # the disc's rise is to the right
        right = normal[108:149, 193:201, 0].mean()  # its fall is to the right
        self.assertLess(left, 128)
        self.assertGreater(right, 128)

    def test_the_packed_picture_holds_occlusion_roughness_and_metal(self):
        colour = save(disc_array(), self.tmp / "disc.png")
        out = self.tmp / "set"
        material.make(colour, out, metres=1.0, roughness=0.3, metal=0.5)
        packed = np.array(Image.open(out / "orm.png").convert("RGB")).astype(float)
        self.assertAlmostEqual(packed[..., 1].mean(), 0.3 * 255, delta=1)
        self.assertAlmostEqual(packed[..., 2].mean(), 0.5 * 255, delta=1)
        self.assertLess(packed[..., 0].min(), packed[..., 0].max())  # occlusion comes from the height

    def test_a_picture_that_is_not_square_is_refused_and_nothing_is_made(self):
        colour = save(flat(256, 128, (120, 110, 100)), self.tmp / "wide.png")
        out = self.tmp / "set"
        with self.assertRaises(material.Failure) as context:
            material.make(colour, out, metres=1.0)
        self.assertIn("not square", str(context.exception))
        self.assertFalse(out.exists())
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name.startswith(".")], [])

    def test_a_size_that_is_not_a_power_of_two_is_refused(self):
        colour = save(tile_array(200), self.tmp / "odd.png")
        with self.assertRaises(material.Failure) as context:
            material.make(colour, self.tmp / "set", metres=1.0)
        self.assertIn("power of two", str(context.exception))

    def test_a_visible_seam_is_refused_and_the_way_out_is_named(self):
        colour = save(gradient_array(256), self.tmp / "ramp.png")
        with self.assertRaises(material.Failure) as context:
            material.make(colour, self.tmp / "set", metres=1.0)
        self.assertIn("seam", str(context.exception))
        self.assertIn("background-tile", str(context.exception))

    def test_a_made_set_replaces_an_older_one_in_place(self):
        out = self.tmp / "set"
        material.make(self.tile, out, metres=2.0)
        material.make(self.tile, out, metres=3.0)
        info = json.loads((out / "material.json").read_text(encoding="utf-8"))
        self.assertEqual(info["metres"], 3.0)
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name.startswith(".")], [])

    def test_metres_and_roughness_out_of_range_are_usage_errors(self):
        out = self.tmp / "set"
        for options in (["--metres", "0"], ["--metres", "1", "--roughness", "1.5"], ["--metres", "1", "--metal", "-1"]):
            with self.subTest(options=options), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as context:
                    material.main(["make", str(self.tile), "--out", str(out), *options])
                self.assertEqual(context.exception.code, 2)
        self.assertFalse(out.exists())


# --- check ------------------------------------------------------------------------------------

class CheckTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()
        self.good = self.tmp / "good"
        material.make(save(tile_array(256), self.tmp / "tile.png"), self.good, metres=2.0)

    def copy(self):
        target = Path(tempfile.mkdtemp(dir=self.tmp)) / "set"
        shutil.copytree(self.good, target)
        return target

    def test_the_limits_are_the_ones_glb_uses(self):
        self.assertEqual(material.TEXTURE_EDGE, {"pc": 4096, "vr": 2048})

    def test_a_missing_picture_is_named(self):
        folder = self.copy()
        (folder / "orm.png").unlink()
        problems = material.check_set(folder, "pc")
        self.assertTrue(any(p.startswith("orm") and "missing" in p for p in problems), problems)

    def test_a_jpeg_basecolor_passes(self):
        folder = self.copy()
        (folder / "basecolor.png").unlink()
        save(tile_array(256), folder / "basecolor.jpg")
        self.assertEqual(material.check_set(folder, "pc"), [])

    def test_a_picture_that_is_not_square_is_named(self):
        folder = self.copy()
        save(flat(256, 128, (120, 110, 100)), folder / "basecolor.png")
        problems = material.check_set(folder, "pc")
        self.assertTrue(any("basecolor.png" in p and "not square" in p for p in problems), problems)

    def test_a_picture_of_another_size_is_named(self):
        folder = self.copy()
        Image.open(folder / "normal.png").convert("RGB").resize((128, 128)).save(folder / "normal.png")
        problems = material.check_set(folder, "pc")
        self.assertTrue(any("normal.png" in p and "other" in p for p in problems), problems)

    def test_a_size_that_is_not_a_power_of_two_is_named(self):
        folder = self.copy()
        save(tile_array(192), folder / "basecolor.png")
        problems = material.check_set(folder, "pc")
        self.assertTrue(any("basecolor.png" in p and "power of two" in p for p in problems), problems)

    def test_a_picture_over_the_profile_edge_is_named_and_the_other_profile_passes(self):
        folder = self.copy()
        with mock.patch.dict(material.TEXTURE_EDGE, {"vr": 128}):
            vr = material.check_set(folder, "vr")
            pc = material.check_set(folder, "pc")
        self.assertTrue(any("basecolor.png" in p and "128" in p for p in vr), vr)
        self.assertEqual(pc, [])

    def test_a_colour_picture_in_the_normal_place_is_not_a_normal_map(self):
        folder = self.copy()
        save(tile_array(256, seed=7), folder / "normal.png")
        problems = material.check_set(folder, "pc")
        self.assertTrue(any("normal.png" in p and "not a normal map" in p for p in problems), problems)

    def test_a_visible_seam_is_named(self):
        folder = self.copy()
        save(gradient_array(256), folder / "basecolor.png")
        problems = material.check_set(folder, "pc")
        self.assertTrue(any("basecolor.png" in p and "seam" in p for p in problems), problems)

    def test_the_source_file_must_have_its_fields(self):
        folder = self.copy()
        info = json.loads((folder / "material.json").read_text(encoding="utf-8"))
        del info["licence"]
        info["metres"] = 0
        (folder / "material.json").write_text(json.dumps(info), encoding="utf-8")
        problems = material.check_set(folder, "pc")
        self.assertTrue(any("licence" in p for p in problems), problems)
        self.assertTrue(any("metres" in p for p in problems), problems)

    def test_a_folder_that_is_not_there_is_named(self):
        problems = material.check_set(self.tmp / "nothing", "pc")
        self.assertTrue(problems)

    def test_main_exits_0_for_a_good_set_and_1_naming_the_picture_for_a_bad_one(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(material.main(["check", str(self.good), "--profile", "vr"]), 0)
        folder = self.copy()
        (folder / "orm.png").unlink()
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(material.main(["check", str(folder)]), 1)
        self.assertIn("orm", err.getvalue())


# --- fetch from Poly Haven (a local stand-in) --------------------------------------------------

class FetchTests(StandCase):
    def test_a_set_is_fetched_with_its_three_pictures_and_a_source_file(self):
        self.publish()
        out = self.tmp / "cobble"
        material.fetch("cobble", out, api=self.base, files=self.base)
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ["basecolor.jpg", "material.json", "normal.jpg", "orm.jpg"])
        self.assertEqual((out / "basecolor.jpg").read_bytes(), default_blobs()["Diffuse"])
        info = json.loads((out / "material.json").read_text(encoding="utf-8"))
        self.assertEqual(info, {"version": 1, "name": "cobble", "metres": 2.0, "source": "Poly Haven",
                                "author": "Jane Doe", "licence": "CC0", "url": "https://polyhaven.com/a/cobble",
                                "estimated": False})
        self.assertEqual(material.check_set(out, "vr"), [])

    def test_every_request_carries_the_game_art_user_agent(self):
        self.publish()
        material.fetch("cobble", self.tmp / "cobble", api=self.base, files=self.base)
        agents = {agent for _, agent in self.server.seen}
        self.assertEqual(agents, {"game-art"})

    def test_the_command_fetches_1k_by_default_and_exits_0(self):
        self.publish()
        with mock.patch.object(material, "API_ORIGIN", self.base), \
                mock.patch.object(material, "DOWNLOAD_ORIGIN", self.base):
            code, err = self.run_main("fetch", "cobble", "--out", str(self.tmp / "cobble"))
        self.assertEqual(code, 0, err)
        self.assertTrue((self.tmp / "cobble" / "orm.jpg").is_file())

    def test_a_size_the_set_does_not_have_is_named_and_nothing_is_made(self):
        self.publish()
        with self.assertRaises(material.Failure) as context:
            material.fetch("cobble", self.tmp / "cobble", size="2k", api=self.base, files=self.base)
        self.assertIn("2k", str(context.exception))
        self.assertFalse((self.tmp / "cobble").exists())

    def test_a_wrong_md5_leaves_the_older_folder_as_it_was(self):
        self.publish()
        files = file_entries(self.base, "cobble", default_blobs())
        files["nor_gl"]["1k"]["jpg"]["md5"] = "0" * 32
        self.publish(files=files)
        out = self.tmp / "cobble"
        older_set(out)
        with self.assertRaises(material.Failure) as context:
            material.fetch("cobble", out, api=self.base, files=self.base)
        self.assertIn("md5", str(context.exception))
        self.assertIn("normal", str(context.exception))
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["basecolor.jpg", "material.json"])
        self.assertEqual((out / "basecolor.jpg").read_bytes(), b"old")
        self.assertEqual(self.leftovers(), [])

    def test_an_unknown_name_leaves_the_folder_as_it_was(self):
        out = self.tmp / "cobble"
        older_set(out)
        with mock.patch.object(material, "API_ORIGIN", self.base), \
                mock.patch.object(material, "DOWNLOAD_ORIGIN", self.base):
            code, err = self.run_main("fetch", "no_such_thing", "--out", str(out))
        self.assertEqual(code, 1)
        self.assertIn("no_such_thing", err)
        self.assertIn("does not know", err)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["basecolor.jpg", "material.json"])
        self.assertEqual(self.file_requests(), [])

    def test_a_set_without_arm_names_what_is_missing(self):
        blobs = default_blobs()
        files = file_entries(self.base, "cobble", blobs)
        del files["arm"]
        self.publish(files=files)
        with self.assertRaises(material.Failure) as context:
            material.fetch("cobble", self.tmp / "cobble", api=self.base, files=self.base)
        self.assertIn("arm", str(context.exception))
        self.assertFalse((self.tmp / "cobble").exists())

    def test_a_picture_that_is_not_square_or_not_the_size_is_named(self):
        blobs = default_blobs()
        buffer = io.BytesIO()
        Image.fromarray(flat(1024, 512, (90, 80, 70))).save(buffer, format="JPEG")
        blobs["Diffuse"] = buffer.getvalue()
        self.publish(blobs=blobs)
        with self.assertRaises(material.Failure) as context:
            material.fetch("cobble", self.tmp / "cobble", api=self.base, files=self.base)
        self.assertIn("basecolor", str(context.exception))
        self.assertIn("1024 x 512", str(context.exception))

    def test_a_download_on_another_host_is_refused_before_it_starts(self):
        self.publish()
        files = file_entries(self.base, "cobble", default_blobs())
        files["Diffuse"]["1k"]["jpg"]["url"] = f"http://localhost:{self.port}/file/cobble_Diffuse.jpg"
        self.publish(files=files)
        with self.assertRaises(material.Failure) as context:
            material.fetch("cobble", self.tmp / "cobble", api=self.base, files=self.base)
        self.assertIn("refused", str(context.exception))
        self.assertEqual(self.file_requests(), [])

    def test_a_plain_http_address_is_refused_because_the_real_origin_is_https(self):
        self.publish()
        with self.assertRaises(material.Failure) as context:
            material.fetch("cobble", self.tmp / "cobble", api=self.base)  # files= left to the real https origin
        self.assertIn("refused", str(context.exception))
        self.assertEqual(self.file_requests(), [])

    def test_a_redirect_to_another_host_is_refused(self):
        self.publish()
        self.server.routes["/file/cobble_Diffuse.jpg"] = (
            302, {"Location": f"http://localhost:{self.port}/file/moved.jpg"}, b"")
        self.server.routes["/file/moved.jpg"] = (200, {}, default_blobs()["Diffuse"])
        with self.assertRaises(material.Failure) as context:
            material.fetch("cobble", self.tmp / "cobble", api=self.base, files=self.base)
        self.assertIn("redirect", str(context.exception))
        self.assertNotIn("/file/moved.jpg", self.file_requests())
        self.assertFalse((self.tmp / "cobble").exists())

    def test_a_download_that_takes_too_long_fails(self):
        self.publish()
        self.server.routes["/file/cobble_Diffuse.jpg"] = (200, {}, lambda: (time.sleep(2), b"late")[1])
        with mock.patch.object(material, "TIMEOUT", 0.3):
            with self.assertRaises(material.Failure):
                material.fetch("cobble", self.tmp / "cobble", api=self.base, files=self.base)
        self.assertFalse((self.tmp / "cobble").exists())

    def test_a_picture_over_the_size_limit_fails(self):
        self.publish()
        with mock.patch.object(material, "MAX_BYTES", 1000):
            with self.assertRaises(material.Failure) as context:
                material.fetch("cobble", self.tmp / "cobble", api=self.base, files=self.base)
        self.assertIn("1000", str(context.exception))

    def test_a_name_that_is_not_a_plain_poly_haven_name_sends_no_request(self):
        self.publish()
        for name in ("../cobble", "cob/ble", "Cobble?x=1"):
            with self.subTest(name=name), self.assertRaises(material.Failure):
                material.fetch(name, self.tmp / "x", api=self.base, files=self.base)
        self.assertEqual(self.server.seen, [])

    def test_the_real_hosts_agent_and_limits_are_pinned(self):
        self.assertEqual(material.API_ORIGIN, "https://api.polyhaven.com")
        self.assertEqual(material.DOWNLOAD_ORIGIN, "https://dl.polyhaven.org")
        self.assertEqual(material.USER_AGENT, "game-art")
        self.assertEqual(material.MAX_BYTES, 200 * 1024 * 1024)
        self.assertGreater(material.TIMEOUT, 0)


# --- the wrapper in game_art.py, with a fake uv -----------------------------------------------

FAKE_UV = f"""#!{sys.executable}
import json, os, sys
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({{"argv": sys.argv[1:], "env": dict(os.environ)}}) + "\\n")
sys.exit(0)
"""


class WrapperTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.log = self.tmp / "calls.jsonl"
        self.env = {"PATH": str(self.bin), "HOME": str(self.tmp), "FAKE_LOG": str(self.log)}
        self.fake_uv()

    def fake_uv(self):
        path = self.bin / "uv"
        path.write_text(FAKE_UV, encoding="utf-8")
        path.chmod(0o755)

    def run_game_art(self, *args, env=None, script=GAME_ART):
        return subprocess.run([sys.executable, str(script), *args], env=dict(self.env, **(env or {})),
                              cwd=str(self.tmp), capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def uv_argv(self, *tail):
        return ["run", "--no-project", "--python", "3.13", "--with", "pillow==13.0.0", "--with", "numpy==2.5.3",
                str(MATERIAL), *tail]

    def test_check_runs_the_script_through_uv_with_pinned_pillow_and_numpy(self):
        run = self.run_game_art("material", "check", "set", "--profile", "vr")
        self.assertEqual(run.returncode, 0, run.stderr)
        calls = self.calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(calls[0]["argv"], self.uv_argv("check", "set", "--profile", "vr"))

    def test_fetch_and_make_pass_their_arguments_on(self):
        run = self.run_game_art("material", "fetch", "cobblestone_floor_08", "--out", "M1", "--size", "2k")
        self.assertEqual(run.returncode, 0, run.stderr)
        run = self.run_game_art("material", "make", "c.png", "--out", "M2", "--metres", "2.5")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual([call["argv"] for call in self.calls()],
                         [self.uv_argv("fetch", "cobblestone_floor_08", "--out", "M1", "--size", "2k"),
                          self.uv_argv("make", "c.png", "--out", "M2", "--metres", "2.5")])

    def test_without_uv_it_exits_1_and_names_the_install(self):
        (self.bin / "uv").unlink()
        run = self.run_game_art("material", "check", "set")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("uv is not installed", run.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_verb_other_than_fetch_make_or_check_exits_2(self):
        for tokens in (["material", "paint"], ["material"]):
            with self.subTest(tokens=tokens):
                run = self.run_game_art(*tokens)
                self.assertEqual(run.returncode, 2, run.stderr)
        self.assertEqual(self.calls(), [])

    def test_help_names_the_three_verbs(self):
        run = self.run_game_art("material", "--help")
        self.assertEqual(run.returncode, 0, run.stderr)
        for word in ("fetch", "make", "check", "Poly Haven"):
            self.assertIn(word, run.stdout)
        self.assertIn("material", self.run_game_art("--help").stdout)

    def test_dry_run_prints_the_uv_line_and_runs_nothing(self):
        run = self.run_game_art("--dry-run", "material", "check", "set")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("pillow==13.0.0", run.stdout)
        self.assertIn("scene-look/scripts/material.py", run.stdout)
        self.assertEqual(self.calls(), [])

    def test_provider_keys_are_not_passed_on(self):
        run = self.run_game_art("material", "check", "set", env={"POLYHAVEN_API_KEY": "secret"})
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("POLYHAVEN_API_KEY", self.calls()[0]["env"])

    def test_a_flat_install_finds_the_scene_look_script(self):
        flat = self.tmp / "flat/skills"
        (flat / "game-art-director/scripts").mkdir(parents=True)
        (flat / "game-art-scene-look/scripts").mkdir(parents=True)
        (flat / "game-art-director/scripts/game_art.py").write_text(GAME_ART.read_text(encoding="utf-8"),
                                                                    encoding="utf-8")
        (flat / "game-art-scene-look/scripts/material.py").write_text("", encoding="utf-8")
        run = self.run_game_art("--dry-run", "material", "check", "set",
                                script=flat / "game-art-director/scripts/game_art.py")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("game-art-scene-look/scripts/material.py", run.stdout)


# --- the --out folder, answers cut off, and numbers that are not finite -----------------------

def older_set(folder):
    """An older set on disk: its source file and one picture, as an earlier run left them."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "basecolor.jpg").write_bytes(b"old")
    (folder / "material.json").write_text("{}", encoding="utf-8")


def digest_tree(folder):
    """Every file directly in FOLDER with its bytes, so that a test can tell that nothing changed."""
    return {p.name: p.read_bytes() for p in sorted(Path(folder).iterdir()) if p.is_file()}


class OutFolderTests(StandCase):
    def foreign(self, name="cobble"):
        out = self.tmp / name
        out.mkdir()
        (out / "notes.txt").write_text("keep me", encoding="utf-8")
        return out

    def test_fetch_refuses_a_folder_of_other_files_before_any_request(self):
        self.publish()
        out = self.foreign()
        before = digest_tree(out)
        with self.assertRaises(material.Failure) as context:
            material.fetch("cobble", out, api=self.base, files=self.base)
        self.assertIn("notes.txt", str(context.exception))
        self.assertEqual(digest_tree(out), before)
        self.assertEqual(self.server.seen, [])
        self.assertEqual(self.leftovers(), [])

    def test_make_refuses_a_folder_of_other_files_and_changes_nothing(self):
        out = self.foreign()
        tile = save(tile_array(256), self.tmp / "tile.png")
        before = digest_tree(out)
        with self.assertRaises(material.Failure):
            material.make(tile, out, metres=1.0)
        self.assertEqual(digest_tree(out), before)
        self.assertEqual(self.leftovers(), [])
        code, err = self.run_main("make", str(tile), "--out", str(out), "--metres", "1")
        self.assertEqual(code, 1)
        self.assertIn("notes.txt", err)

    def test_a_subfolder_or_a_picture_without_the_source_file_is_not_a_set(self):
        tile = save(tile_array(256), self.tmp / "tile.png")
        sub = self.tmp / "sub"
        (sub / "textures").mkdir(parents=True)
        with self.assertRaises(material.Failure):
            material.make(tile, sub, metres=1.0)
        self.assertTrue((sub / "textures").is_dir())
        pictures = self.tmp / "pictures"
        pictures.mkdir()
        (pictures / "basecolor.jpg").write_bytes(b"old")
        before = digest_tree(pictures)
        self.publish()
        with self.assertRaises(material.Failure):
            material.fetch("cobble", pictures, api=self.base, files=self.base)
        self.assertEqual(digest_tree(pictures), before)

    def test_an_older_set_is_replaced_and_ds_store_is_ignored(self):
        self.publish()
        old = self.tmp / "cobble"
        old.mkdir()
        (old / "basecolor.jpg").write_bytes(b"old")
        (old / "material.json").write_text("{}", encoding="utf-8")
        (old / ".DS_Store").write_bytes(b"finder")
        material.fetch("cobble", old, api=self.base, files=self.base)
        self.assertEqual(material.check_set(old, "vr"), [])
        empty = self.tmp / "empty"
        empty.mkdir()
        (empty / ".DS_Store").write_bytes(b"finder")
        material.fetch("cobble", empty, api=self.base, files=self.base)
        self.assertTrue((empty / "material.json").is_file())

    def test_a_folder_holding_only_material_json_is_an_older_set(self):
        out = self.tmp / "cobble"
        out.mkdir()
        (out / "material.json").write_text("{}", encoding="utf-8")
        self.publish()
        material.fetch("cobble", out, api=self.base, files=self.base)
        self.assertEqual(material.check_set(out, "vr"), [])

    def test_a_source_tile_inside_the_folder_is_refused_before_the_folder_is_replaced(self):
        out = self.tmp / "set"
        material.make(save(tile_array(256), self.tmp / "t.png"), out, metres=1.0)
        before = digest_tree(out)
        with self.assertRaises(material.Failure) as context:
            material.make(out / "basecolor.png", out, metres=1.0)
        self.assertIn("inside", str(context.exception))
        self.assertEqual(digest_tree(out), before)
        empty = self.tmp / "empty"
        empty.mkdir()
        tile = save(tile_array(256), empty / "tile.png")
        with self.assertRaises(material.Failure):
            material.make(tile, empty, metres=1.0)
        self.assertTrue(tile.is_file())


def http_answer(body, declared=None, chunked=False):
    """A raw HTTP answer. `declared` is the Content-Length sent (larger than the body cuts it off)."""
    head = ["HTTP/1.1 200 OK", "Connection: close"]
    if chunked:
        head.append("Transfer-Encoding: chunked")
    else:
        head.append(f"Content-Length: {len(body) if declared is None else declared}")
    return ("\r\n".join(head) + "\r\n\r\n").encode("ascii") + body


class RawStand(unittest.TestCase):
    """A server on 127.0.0.1 that sends exactly the bytes a test gives it, so that an answer can be cut off."""

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(8)
        self.addCleanup(self.listener.close)
        self.port = self.listener.getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.routes = {}
        self.seen = []
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self.answer, args=(conn,), daemon=True).start()

    def answer(self, conn):
        with conn:
            data = b""
            while b"\r\n\r\n" not in data:
                piece = conn.recv(4096)
                if not piece:
                    return
                data += piece
            path = data.split(b" ")[1].decode("ascii")
            self.seen.append(path)
            try:
                conn.sendall(self.routes.get(path, b"HTTP/1.1 404 Not Found\r\nContent-Length: 2\r\n"
                                                   b"Connection: close\r\n\r\n{}"))
            except OSError:
                pass

    def serve(self, path, body, declared=None, chunked=False):
        self.routes[path] = http_answer(body, declared, chunked)

    def serve_set(self, name="cobble", listing_body=None, listing_declared=None, pictures=None):
        """A full set on this server, with some answers replaced: a listing, or pictures as (body, declared[, chunked])."""
        blobs = default_blobs()
        for key, blob in blobs.items():
            self.serve(f"/file/{name}_{key}.jpg", blob)
        for path, (body, declared, *rest) in (pictures or {}).items():
            self.serve(path, body, declared, bool(rest and rest[0]))
        if listing_body is None:
            self.serve(f"/files/{name}", json.dumps(file_entries(self.base, name, blobs)).encode("utf-8"))
        else:
            self.serve(f"/files/{name}", listing_body, listing_declared)
        info = {"name": name, "authors": {"Jane Doe": "All"}, "dimensions": [2000, 2000]}
        self.serve(f"/info/{name}", json.dumps(info).encode("utf-8"))

    def leftovers(self):
        return sorted(p.name for p in self.tmp.iterdir() if p.name.startswith("."))


class CutOffTests(RawStand):
    def test_a_cut_off_api_answer_is_named_and_the_folder_kept(self):
        out = self.tmp / "cobble"
        older_set(out)
        self.serve("/info/cobble", b'{"name": "cob', declared=200)
        with self.assertRaises(material.Failure) as context:
            material.fetch("cobble", out, api=self.base, files=self.base)
        self.assertIn("cut off", str(context.exception))
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["basecolor.jpg", "material.json"])

    def test_a_cut_off_listing_is_named(self):
        self.serve_set(listing_body=b'{"Diffuse": {"1k"', listing_declared=300)
        with self.assertRaises(material.Failure) as context:
            material.fetch("cobble", self.tmp / "cobble", api=self.base, files=self.base)
        self.assertIn("cut off", str(context.exception))
        self.assertFalse((self.tmp / "cobble").exists())

    def test_a_cut_off_picture_is_named_and_the_older_folder_kept(self):
        out = self.tmp / "cobble"
        older_set(out)
        blob = default_blobs()["Diffuse"]
        self.serve_set(pictures={"/file/cobble_Diffuse.jpg": (blob[:1000], len(blob))})
        with self.assertRaises(material.Failure) as context:
            material.fetch("cobble", out, api=self.base, files=self.base)
        self.assertIn("basecolor", str(context.exception))
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["basecolor.jpg", "material.json"])
        self.assertEqual(self.leftovers(), [])

    def test_a_chunked_picture_that_breaks_off_is_refused(self):
        self.serve_set(pictures={"/file/cobble_Diffuse.jpg": (b"5\r\nhello\r\n", None, True)})
        with self.assertRaises(material.Failure):
            material.fetch("cobble", self.tmp / "cobble", api=self.base, files=self.base)
        self.assertFalse((self.tmp / "cobble").exists())
        self.assertEqual(self.leftovers(), [])


class NumbersTests(StandCase):
    def setUp(self):
        super().setUp()
        self.tile = save(tile_array(256), self.tmp / "tile.png")

    def test_make_refuses_a_metres_that_is_not_finite_or_out_of_range(self):
        for value in (float("inf"), float("nan"), 0.0, -1.0, 1001.0):
            with self.subTest(value=value), self.assertRaises(material.Failure):
                material.make(self.tile, self.tmp / "set", metres=value)
        self.assertFalse((self.tmp / "set").exists())

    def test_make_refuses_roughness_metal_and_depth_that_are_not_finite(self):
        options = ({"roughness": float("nan")}, {"roughness": float("inf")}, {"roughness": 1.5},
                   {"metal": float("inf")}, {"metal": float("nan")}, {"depth": float("inf")},
                   {"depth": float("nan")}, {"depth": 0.0})
        for extra in options:
            with self.subTest(extra=extra), self.assertRaises(material.Failure):
                material.make(self.tile, self.tmp / "set", metres=1.0, **extra)
        self.assertFalse((self.tmp / "set").exists())

    def test_the_command_refuses_them_as_usage_errors(self):
        for option in (["--metres", "inf"], ["--metres", "nan"], ["--metres", "1001"], ["--roughness", "nan"],
                       ["--metal", "inf"], ["--depth", "inf"], ["--depth", "nan"]):
            args = ["make", str(self.tile), "--out", str(self.tmp / "set")]
            if "--metres" not in option:
                args += ["--metres", "1"]
            with self.subTest(option=option), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as context:
                    material.main(args + option)
                self.assertEqual(context.exception.code, 2)
        self.assertFalse((self.tmp / "set").exists())

    def test_check_refuses_a_metres_that_is_not_finite_or_above_1000(self):
        folder = self.tmp / "set"
        material.make(self.tile, folder, metres=1.0)
        text = ('{"version": 1, "name": "set", "metres": %s, "source": "tile", "author": "own", '
                '"licence": "not stated", "url": "", "estimated": true}')
        for literal in ("NaN", "Infinity", "-Infinity", "0", "-1", "1001"):
            (folder / "material.json").write_text(text % literal, encoding="utf-8")
            with self.subTest(metres=literal):
                problems = material.check_set(folder, "pc")
                self.assertTrue(any("metres" in p for p in problems), problems)
        (folder / "material.json").write_text(text % "1000", encoding="utf-8")
        self.assertEqual(material.check_set(folder, "pc"), [])

    def test_fetch_refuses_a_set_whose_size_is_over_1000_metres(self):
        self.publish(info={"name": "cobble", "authors": {"Jane Doe": "All"}, "dimensions": [2000000, 2000]})
        with self.assertRaises(material.Failure) as context:
            material.fetch("cobble", self.tmp / "cobble", api=self.base, files=self.base)
        self.assertIn("metres", str(context.exception))
        self.assertFalse((self.tmp / "cobble").exists())



# --- the limits chosen from real sets, the messages, and the current folder ------------------

def drawn_orm(size=256):
    """A small packed picture: occlusion varies, roughness varies, metal is 0 (blue 0), as glTF packs them."""
    rng = np.random.default_rng(3)
    red = rng.integers(180, 256, (size, size), dtype=np.uint8)
    green = rng.integers(60, 200, (size, size), dtype=np.uint8)
    return np.stack([red, green, np.zeros((size, size), dtype=np.uint8)], axis=2)


class LimitTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()

    def test_a_textured_colour_picture_is_refused_as_a_normal_map(self):
        for seed in (3, 5, 7):
            with self.subTest(seed=seed):
                problem = material.picture_problems("normal.png", tile_array(256, seed), "normal", "pc", None)
                self.assertIn("not a normal map", problem or "")

    def test_an_orm_picture_is_refused_as_a_normal_map(self):
        problem = material.picture_problems("normal.png", drawn_orm(), "normal", "pc", None)
        self.assertIn("not a normal map", problem or "")

    def test_a_metal_heavy_packed_picture_is_refused_as_a_normal_map(self):
        corrugated = flat(256, 256, (254, 179, 251))  # red and green far from the middle, blue high
        problem = material.picture_problems("normal.png", corrugated, "normal", "pc", None)
        self.assertIn("not a normal map", problem or "")

    def test_a_bump_map_and_a_flat_normal_pass(self):
        out = self.tmp / "bump"
        material.make(save(disc_array(), self.tmp / "disc.png"), out, metres=1.0)
        for rgb in (material.read_rgb(out / "normal.png"), flat(256, 256, (128, 128, 255))):
            self.assertIsNone(material.picture_problems("normal.png", rgb, "normal", "pc", None))

    def test_blue_below_200_is_not_a_normal_map(self):
        problem = material.picture_problems("normal.png", flat(256, 256, (128, 128, 190)), "normal", "pc", None)
        self.assertIn("not a normal map", problem or "")
        self.assertIsNone(material.picture_problems("normal.png", flat(256, 256, (128, 128, 215)), "normal", "pc",
                                                    None))

    def test_the_seam_message_for_a_set_picture_does_not_point_at_the_tile_command(self):
        problem = material.picture_problems("basecolor.png", gradient_array(256), "basecolor", "pc", None)
        self.assertIn("seam", problem or "")
        self.assertNotIn("background-tile", problem)
        self.assertIn("fetch", problem)

    def test_the_seam_message_for_the_tile_names_the_tile_command(self):
        problem = material.tile_problem("ramp.png", gradient_array(256))
        self.assertIn("background-tile", problem)


class CurrentFolderTests(StandCase):
    def setUp(self):
        super().setUp()
        self.work = self.tmp / "work"
        self.work.mkdir()
        previous = os.getcwd()
        os.chdir(self.work)
        self.addCleanup(os.chdir, previous)

    def test_fetch_refuses_the_current_folder_or_a_parent_before_any_request(self):
        self.publish()
        for out in (".", "..", "../..", "/"):
            with self.subTest(out=out), self.assertRaises(material.Failure) as context:
                material.fetch("cobble", out, api=self.base, files=self.base)
            self.assertIn("current folder", str(context.exception))
        self.assertEqual(self.server.seen, [])
        self.assertTrue(self.work.is_dir())

    def test_make_refuses_the_current_folder_or_a_parent_and_keeps_the_tile(self):
        tile = save(tile_array(256), self.work / "tile.png")
        for out in (".", ".."):
            with self.subTest(out=out), self.assertRaises(material.Failure):
                material.make(tile, out, metres=1.0)
        self.assertTrue(tile.is_file())
        self.assertEqual(self.leftovers(), [])


class EdgeHintTests(unittest.TestCase):
    """An edge that only looks cropped is a question for a person, not a failure."""

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()

    def make(self, pixels):
        tile, shown = save(pixels, self.tmp / "tile.png"), io.StringIO()
        with contextlib.redirect_stdout(shown):
            code = material.main(["make", str(tile), "--out", str(self.tmp / "set"), "--metres", "1"])
        return code, [line for line in shown.getvalue().splitlines() if "LOOK:" in line]

    def test_an_edge_over_the_lower_limit_prints_one_look_line_and_passes(self):
        # neighbours differ by 2 levels across; the edge by 12: over 3 x 2 + 2, under 8 x 2 + 6
        row = np.where(np.arange(256) % 2, 102, 100)
        row[-6:] = 100 + 2 * np.arange(1, 7)
        across = np.stack([np.tile(row.astype(np.uint8), (256, 1))] * 3, axis=2)
        for name, pixels in (("columns", across), ("rows", across.transpose(1, 0, 2))):
            with self.subTest(name):
                code, lines = self.make(pixels)
                self.assertEqual(code, 0)
                self.assertEqual(len(lines), 1, lines)
                self.assertIn("tile.png", lines[0])
                self.assertIn("2 x 2", lines[0])
                self.assertTrue((self.tmp / "set/material.json").is_file())

    def test_a_closed_tile_prints_none(self):
        self.assertEqual(self.make(tile_array(256)), (0, []))



if __name__ == "__main__":
    unittest.main()
