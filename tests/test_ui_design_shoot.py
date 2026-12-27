"""Tests for plugins/ui-design/skills/look/scripts/shoot.mjs (ui-design Story 6).

The argument and no-browser tests need only node. The tests that take pictures are skipped, with
the reason, when Playwright or its browser is missing.
"""

import json
import os
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOOT = ROOT / "plugins" / "ui-design" / "skills" / "look" / "scripts" / "shoot.mjs"
NODE = shutil.which("node")
INSTALL = "npm i -D playwright && npx playwright install chromium"
SAME = "dark: same picture as light"

PROBE = """
const { execFileSync } = require('child_process');
let pw;
try {
  const root = execFileSync('npm', ['root', '-g']).toString().trim();
  try { pw = require(require('path').join(root, 'playwright')); } catch { pw = require('playwright'); }
} catch { console.error('Playwright is not installed'); process.exit(1); }
pw.chromium.launch().then((b) => b.close(), () => { console.error('Playwright has no Chromium'); process.exit(1); });
"""


def browser_problem():
    if not NODE:
        return "node is not installed"
    probe = subprocess.run([NODE, "-e", PROBE], capture_output=True, text=True, timeout=60)
    return probe.stderr.strip() if probe.returncode else ""


def run(args, cwd, env=None, script=SHOOT):
    return subprocess.run([NODE, str(script), *map(str, args)], cwd=str(cwd), env=env,
                          capture_output=True, text=True, timeout=90)


def png_size(path):
    head = Path(path).read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG: %s" % path
    return struct.unpack(">II", head[16:24])


class Folder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.tmp = Path(temp.name).resolve()

    @classmethod
    def write(cls, name, body):
        path = cls.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return path

    @classmethod
    def hidden_playwright(cls):
        """A copy of the script and an environment in which no Playwright can be found."""
        empty = cls.tmp / "no-path"
        empty.mkdir(exist_ok=True)
        script = cls.tmp / "shoot.mjs"
        shutil.copy(SHOOT, script)
        env = {k: v for k, v in os.environ.items() if k != "NODE_PATH"}
        env.update(PATH=str(empty), HOME=str(empty))
        return script, env


@unittest.skipUnless(NODE, "node is not installed")
class ArgumentTest(Folder):
    def shoot(self, *args):
        script, env = self.hidden_playwright()
        return run(args, self.tmp, env, script)

    def test_help_gives_options_and_exit_codes(self):
        result = self.shoot("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for word in ("--out", "--dark-class", "--dark-attr", "--wait", "--timeout", "Exit"):
            self.assertIn(word, result.stdout)
        for code in ("0 ", "1 ", "2 ", "3 "):
            self.assertRegex(result.stdout, r"(?m)^\s+%s" % code)

    def test_bad_arguments_exit_2(self):
        page = self.write("page.html", "<p>x</p>")
        cases = [
            [],
            [page, "--nope"],
            [page, "--out"],
            [page, "--dark-class", "dark", "--dark-attr", "data-theme=dark"],
            [page, "--dark-class", "two words"],
            [page, "--dark-attr", "data-theme"],
            [page, "--dark-attr", "bad name=dark"],
            [page, "--wait", "soon"],
            [page, "--timeout", "0"],
            [page, "--timeout", "600001"],
            [page, "--wait", "600001"],
        ]
        for args in cases:
            with self.subTest(args=args):
                result = self.shoot(*args)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertTrue(result.stderr.strip())

    def test_a_missing_file_exits_2_and_is_named(self):
        for target in ("nowhere.html", (self.tmp / "gone.html").as_uri(), self.tmp):
            with self.subTest(target=target):
                result = self.shoot(target)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn(Path(str(target)).name, result.stderr)

    def test_only_http_https_and_files_are_targets(self):
        for target in ("data:text/html,hi", "javascript:alert(1)", "ftp://example.com/", "localhost:3000"):
            with self.subTest(target=target):
                result = self.shoot(target)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("http", result.stderr)


@unittest.skipUnless(NODE, "node is not installed")
class NoBrowserTest(Folder):
    def test_no_playwright_exits_3_with_the_install_command(self):
        page = self.write("page.html", "<p>x</p>")
        script, env = self.hidden_playwright()
        result = run([page, "--out", self.tmp / "out"], self.tmp, env, script)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn(INSTALL, result.stderr)
        self.assertFalse(list(self.tmp.glob("out/*.png")))

    def test_no_browser_exits_3_after_trying_installed_chrome(self):
        """The project's own Playwright is used, and it has no browser to start."""
        project = self.tmp / "project"
        page = self.write("project/page.html", "<p>x</p>")
        self.write("project/node_modules/playwright/index.js",
                   "exports.chromium = { launch: async (o) => {\n"
                   "  require('fs').appendFileSync('launches', (o && o.channel || 'own') + '\\n');\n"
                   "  throw new Error('no browser here'); } };\n")
        result = run([page], project)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn(INSTALL, result.stderr)
        self.assertEqual((project / "launches").read_text().split(), ["own", "chrome"])

    def test_a_browser_that_dies_is_reported_for_every_page(self):
        project = self.tmp / "dies"
        pages = [self.write("dies/%s.html" % name, "<p>x</p>") for name in "ab"]
        self.write("dies/node_modules/playwright/index.js",
                   "exports.chromium = { launch: async () => ({\n"
                   "  newContext: async () => { throw new Error('browser has been closed'); },\n"
                   "  close: async () => {} }) };\n")
        result = run([*pages, "--out", project / "out"], project)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count("browser has been closed"), 8, result.stdout + result.stderr)
        report = json.loads((project / "out" / "report.json").read_text())
        self.assertEqual([p["error"] for p in report["pictures"]], ["browser has been closed"] * 8)


class Handler(BaseHTTPRequestHandler):
    release = threading.Event()

    def do_GET(self):
        if self.path == "/hang":
            self.release.wait(60)
            return
        if self.path == "/private":
            self.send_response(302)
            self.send_header("Location", "/signin")
            self.end_headers()
            return
        status = 404 if self.path == "/gone" else 200
        body = b"<!doctype html><title>t</title><h1>Hello</h1>"
        self.send_response(status)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def html(style="", body="", script=""):
    return ('<!doctype html><meta name="viewport" content="width=device-width">'
            "<style>body{margin:0;background:#fff;color:#000}%s</style><body>%s<script>%s</script>"
            % (style, body, script))


BROWSER_PROBLEM = browser_problem()


@unittest.skipIf(BROWSER_PROBLEM, BROWSER_PROBLEM)
class PictureTest(Folder):
    def shoot(self, name, *args, env=None):
        out = self.tmp / name
        result = run([*args, "--out", out], self.tmp, env)
        self.assertIn(result.returncode, (0, 1), result.stdout + result.stderr)
        report = json.loads((out / "report.json").read_text(encoding="utf-8"))
        return result, out, report["pictures"]

    def test_pictures_of_a_page(self):
        page = self.write("My Page.html", html(
            body='<h1>Title</h1><div style="width:2000px;height:10px"></div>'
                 '<button id="tiny" style="width:16px;height:16px;padding:0;border:0">x</button> '
                 '<button id="big" style="width:80px;height:40px">ok</button>'
                 '<button id="hidden" style="display:none">no</button>',
            script="console.error('boom');"
                   "if (localStorage.seen) console.error('stored'); localStorage.seen = 1;"
                   "if (!matchMedia('(prefers-reduced-motion: reduce)').matches) console.error('motion');"))
        themed = self.write("themed.html", html(
            "@media (prefers-color-scheme: dark){body{background:#000;color:#fff}}", "<h1>Hi</h1>"))
        result, out, pictures = self.shoot("basic", page.name, themed.as_uri())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(str(out), result.stdout)

        names = ["%s-%d-%s.png" % (stem, width, scheme)
                 for stem in ("01-my-page", "02-themed")
                 for width in (1440, 390) for scheme in ("light", "dark")]
        self.assertEqual(sorted(p.name for p in out.glob("*.png")), sorted(names))
        self.assertEqual(sorted(p["file"] for p in pictures), sorted(names))
        for p in pictures:
            self.assertEqual(png_size(out / p["file"])[1] >= 800, True)
            self.assertEqual(p["cut"], False)
            self.assertIsNone(p["error"])
            self.assertIsNone(p["status"])
            self.assertTrue(p["url"].startswith("file://"))

        first = {(p["width"], p["scheme"]): p for p in pictures if p["file"].startswith("01-")}
        for (width, scheme), p in first.items():
            self.assertEqual(p["consoleErrors"], ["boom"])
            self.assertEqual(p["overflow"], 2000 - width if width < 2000 else 0)
            self.assertEqual("smallTargets" in p, width == 390)
            self.assertEqual(p.get("note"), SAME if scheme == "dark" else None)
        small = first[(390, "light")]["smallTargets"]
        self.assertEqual(len(small), 1, small)
        self.assertIn("tiny", small[0]["element"])
        self.assertEqual((small[0]["width"], small[0]["height"]), (16, 16))
        self.assertIn(SAME, result.stdout)

        for p in pictures:
            if p["file"].startswith("02-"):
                self.assertNotIn("note", p)
                self.assertEqual(p["overflow"], 0)
        self.assertNotEqual((out / "02-themed-390-light.png").read_bytes(),
                            (out / "02-themed-390-dark.png").read_bytes())

    def test_a_link_inside_a_line_of_text_is_not_a_small_target(self):
        """WCAG 2.5.8 exempts a target in a line of text; buttons and standalone links are not exempt."""
        page = self.write("links.html", html(
            "a,button{font-size:10px;line-height:12px}button{padding:0;border:0;height:12px}",
            '<p>Read <a href="#a" id="inline">the terms</a> first.</p>'
            '<p>Or <strong><a href="#b" id="nested">the rules</a></strong> instead.</p>'
            '<p><a href="#c" id="alone">alone</a></p>'
            '<nav><a href="#d" id="first">one</a> | <a href="#e" id="second">two</a></nav>'
            '<div>Label <a href="#f" id="boxed" style="display:inline-block">boxed</a></div>'
            '<p>Press <button id="button" style="display:inline">go</button> now.</p>'))
        _, _, pictures = self.shoot("links", page)
        small = [p for p in pictures if p["width"] == 390 and p["scheme"] == "light"][0]["smallTargets"]
        found = sorted(re.search(r"#(\w+)", t["element"]).group(1) for t in small)
        self.assertEqual(found, ["alone", "boxed", "button", "first", "second"])

    def check_set_theme(self, selector, *option):
        page = self.write("set.html", html(
            "%s,%s body{background:#000;color:#fff}" % (selector, selector), "<h1>Hi</h1>"))
        result, out, pictures = self.shoot(option[0].strip("-"), page, *option)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(SAME, result.stdout)
        self.assertEqual([p for p in pictures if "note" in p], [])
        for width in (1440, 390):
            self.assertNotEqual((out / ("01-set-%d-light.png" % width)).read_bytes(),
                                (out / ("01-set-%d-dark.png" % width)).read_bytes())

    def test_a_theme_set_by_class(self):
        self.check_set_theme("html.night", "--dark-class", "night")

    def test_a_theme_set_by_attribute(self):
        self.check_set_theme('html[data-theme="dark"]', "--dark-attr", "data-theme=dark")

    def test_a_page_that_does_not_answer(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(Handler.release.set)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            dead = "http://127.0.0.1:%d/" % sock.getsockname()[1]
        base = "http://127.0.0.1:%d" % server.server_address[1]
        targets = [base + "/hang", dead, base + "/gone", base + "/private", base + "/"]
        result, out, pictures = self.shoot("bad", *targets, "--timeout", "3000")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(len(pictures), 20)
        by_target = {t: [p for p in pictures if p["target"] == t] for t in targets}
        for target in targets[:2]:
            for p in by_target[target]:
                self.assertIsNone(p["file"])
                self.assertTrue(p["error"])
            self.assertIn(target, result.stdout)
        for target, status in ((targets[2], 404), (targets[3], 200), (targets[4], 200)):
            for p in by_target[target]:
                self.assertEqual(p["status"], status)
                self.assertTrue((out / p["file"]).is_file())
        self.assertEqual(by_target[targets[3]][0]["url"], base + "/signin")
        self.assertEqual(len(list(out.glob("*.png"))), 12)

    def test_a_tall_page_is_cut_and_wait_is_honoured(self):
        page = self.write("tall.html", html(
            body='<div style="height:20000px"></div>',
            script="setTimeout(() => console.error('late'), 2000);"))
        result, out, pictures = self.shoot("tall", page, "--wait", "2500")
        self.assertEqual(result.returncode, 0, result.stderr)
        for p in pictures:
            self.assertEqual(p["cut"], True)
            self.assertEqual(png_size(out / p["file"]), (p["width"], 10000))
            self.assertEqual(p["consoleErrors"], ["late"])

    def test_two_runs_do_not_mix(self):
        page = self.write("small.html", html(body="<p>x</p>"))
        temp = self.tmp / "temp"
        temp.mkdir()
        env = dict(os.environ, TMPDIR=str(temp))
        folders = []
        for _ in range(2):
            result = run([page], self.tmp, env)
            self.assertEqual(result.returncode, 0, result.stderr)
            made = [p for p in temp.iterdir() if (p / "report.json").is_file() and p not in folders]
            self.assertEqual(len(made), 1, result.stdout)
            self.assertIn(str(made[0]), result.stdout)
            self.assertEqual(len(list(made[0].glob("*.png"))), 4)
            folders += made

    def test_a_page_that_blocks_its_main_thread_does_not_hang_the_command(self):
        stuck = self.write("stuck.html", html(
            body="<p>x</p>", script="addEventListener('load', () => setTimeout(() => { for (;;) {} }, 0));"))
        good = self.write("good.html", html(body="<p>y</p>"))
        result, out, pictures = self.shoot("stuck", stuck, good, "--timeout", "3000")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(len(pictures), 8)
        for p in pictures:
            if p["target"] == str(stuck):
                self.assertIsNone(p["file"])
                self.assertTrue(p["error"])
            else:
                self.assertTrue((out / p["file"]).is_file())
        self.assertIn(str(stuck), result.stdout)

    def test_a_reused_folder_loses_only_the_pictures_of_its_last_report(self):
        first = self.write("first.html", html(body="<p>x</p>"))
        second = self.write("second.html", html(body="<p>y</p>"))
        self.shoot("reused", first)
        out = self.tmp / "reused"
        (out / "mine.png").write_bytes(b"mine")
        (out / "notes.txt").write_text("mine", encoding="utf-8")
        outside = self.write("01-outside-390-light.png", "mine")
        report = json.loads((out / "report.json").read_text(encoding="utf-8"))
        report["pictures"] += [{"file": "../01-outside-390-light.png"}, {"file": "notes.txt"}, {"file": None}]
        (out / "report.json").write_text(json.dumps(report), encoding="utf-8")
        self.shoot("reused", second)
        self.assertEqual(sorted(p.name for p in out.iterdir()), sorted(
            ["01-second-%d-%s.png" % (w, s) for w in (1440, 390) for s in ("light", "dark")]
            + ["mine.png", "notes.txt", "report.json"]))
        self.assertTrue(outside.is_file())

    def test_a_listed_picture_that_is_already_gone_is_no_error(self):
        page = self.write("small.html", html(body="<p>x</p>"))
        self.shoot("gone", page)
        (self.tmp / "gone" / "01-small-390-light.png").unlink()
        result, out, _ = self.shoot("gone", page)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(list(out.glob("*.png"))), 4)

    def test_a_report_of_something_else_is_left_alone(self):
        page = self.write("small.html", html(body="<p>x</p>"))
        for name, body in (("other", '{"pictures": [{"file": "01-a-390-light.png"}]}'), ("text", "not json")):
            with self.subTest(name):
                report = self.write("%s/report.json" % name, body)
                kept = self.write("%s/01-a-390-light.png" % name, "mine")
                result = run([page, "--out", self.tmp / name], self.tmp)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn(str(report), result.stderr)
                self.assertEqual(report.read_text(encoding="utf-8"), body)
                self.assertTrue(kept.is_file())
                self.assertEqual(len(list((self.tmp / name).glob("*.png"))), 1)

    def test_an_interrupted_run_leaves_its_pictures_listed(self):
        Handler.release.clear()  # an earlier test sets it, and then /hang answers at once
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(Handler.release.set)
        good = self.write("first.html", html(body="<p>x</p>"))
        out = self.tmp / "interrupted"
        process = subprocess.Popen(
            [NODE, str(SHOOT), str(good), "http://127.0.0.1:%d/hang" % server.server_address[1],
             "--out", str(out), "--timeout", "60000"],
            cwd=str(self.tmp), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        listed, end = [], time.monotonic() + 30
        while len(listed) < 4 and time.monotonic() < end and process.poll() is None:
            time.sleep(0.2)
            try:
                listed = json.loads((out / "report.json").read_text(encoding="utf-8"))["pictures"]
            except (OSError, ValueError):
                pass
        process.terminate()
        process.wait(30)
        report = json.loads((out / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["tool"], "ui-design/shoot")
        self.assertEqual(sorted(p["file"] for p in report["pictures"]),
                         sorted(p.name for p in out.glob("*.png")))
        self.assertEqual(len(report["pictures"]), 4)

    def test_a_page_that_blocks_the_screenshot_does_not_hang_the_command(self):
        """A full-page picture resizes the window, so this blocks at that step and not before."""
        stuck = self.write("resize.html", html(
            body='<div style="height:3000px"></div>', script="addEventListener('resize', () => { for (;;) {} });"))
        good = self.write("after.html", html(body="<p>y</p>"))
        result, out, pictures = self.shoot("resize", stuck, good, "--timeout", "3000")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        for p in pictures:
            if p["target"] == str(stuck):
                self.assertIsNone(p["file"])
                self.assertTrue(p["error"])
            else:
                self.assertTrue((out / p["file"]).is_file())

    def test_the_same_picture_note_hints_at_the_flags_except_on_an_icon_sheet(self):
        plain = self.write("plain.html", html(body="<p>x</p>"))
        sheet = self.write("sheet.html", '<meta name="ui-design-sheet">' + html(body="<p>x</p>"))
        result, _, pictures = self.shoot("notes", plain, sheet)
        lines = [line for line in result.stdout.splitlines() if line.startswith(SAME)]
        self.assertEqual(len(lines), 2, result.stdout)
        for line in lines:
            self.assertIn(str(plain), line)
            self.assertIn("(set the theme with --dark-class or --dark-attr)", line)
        self.assertEqual([p["note"] for p in pictures if "note" in p], [SAME, SAME])
        self.assertEqual({tuple(sorted(p)) for p in pictures if p["target"] == str(sheet) and p["width"] == 1440},
                         {tuple(sorted(("target", "url", "status", "width", "scheme", "file", "error",
                                        "consoleErrors", "overflow", "cut")))})

    def test_what_loads_or_appears_on_scroll_is_in_the_picture(self):
        """A lazy image and a reveal far below the fold look as a person who scrolls there sees them."""
        self.write("dot.svg", '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>')
        page = self.write("scroll.html", html(
            ".rv{opacity:0;height:50px;background:#000}.rv.in{opacity:1}",
            '<div style="height:9000px"></div><div class="rv"></div>'
            '<img loading="lazy" src="dot.svg" width="100" height="100">',
            "const seen = new IntersectionObserver((all) => all.forEach((e) => {"
            "  if (e.isIntersecting) { e.target.classList.add('in'); console.error('revealed'); "
            "    seen.unobserve(e.target); } }));"
            "seen.observe(document.querySelector('.rv'));"
            "document.querySelector('img').onload = () => console.error('image');"
            "let left = false; addEventListener('scroll', () => {"
            "  if (scrollY) left = true; else if (left) console.error('back at the top'); });"))
        _, _, pictures = self.shoot("scroll", page)
        for p in pictures:
            self.assertEqual(sorted(p["consoleErrors"]), ["back at the top", "image", "revealed"], p["file"])

    def test_a_checkbox_with_a_large_label_is_not_a_small_target(self):
        """The label is part of the target: tapping it ticks the box."""
        page = self.write("labels.html", html(
            "label{display:block;height:40px;width:200px}input{margin:0}"
            ".sr{position:absolute;width:1px;height:1px;opacity:.01}label.low{height:12px;font-size:10px}",
            '<label><input type="checkbox" id="wrapped">Wrapped</label>'
            '<input type="radio" id="named"><label for="named">Named</label>'
            '<label><input type="checkbox" class="sr" id="toggle">Toggle</label>'
            '<label class="low"><input type="checkbox" id="low">Low</label>'
            '<div><input type="checkbox" id="lone"></div>'))
        _, _, pictures = self.shoot("labels", page)
        small = [p for p in pictures if p["width"] == 390 and p["scheme"] == "light"][0]["smallTargets"]
        self.assertEqual(sorted(re.search(r"#(\w+)", t["element"]).group(1) for t in small), ["lone", "low"])

    def test_a_hidden_button_is_not_a_small_target(self):
        button = '<button id="%s" style="width:10px;height:10px;padding:0;border:0;%s"></button>'
        page = self.write("hidden.html", html(
            body=button % ("seen", "") + button % ("invisible", "visibility:hidden")
            + button % ("clear", "opacity:0") + '<div style="opacity:0">%s</div>' % (button % ("faded", ""))))
        _, _, pictures = self.shoot("hidden", page)
        small = [p for p in pictures if p["width"] == 390 and p["scheme"] == "light"][0]["smallTargets"]
        self.assertEqual([t["element"] for t in small], ["button#seen"])

    def test_an_out_folder_that_cannot_be_made_exits_2(self):
        page = self.write("small.html", html(body="<p>x</p>"))
        self.write("a-file", "x")
        result = run([page, "--out", self.tmp / "a-file" / "out"], self.tmp)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("cannot write", result.stderr)


if __name__ == "__main__":
    unittest.main()
