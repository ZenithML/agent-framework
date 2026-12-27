"""ui_design.py: lint, drift and svg (docs/specs/ui-design, Stories 4, 5 and 7).

Google's linter is a fake `npx` on a temporary PATH that prints the linter's JSON and records its
arguments. No test needs the network. The drift tests use git when the scenario needs it.
"""
import base64
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/ui-design/skills/system/scripts/ui_design.py"
LINTER = ["-y", "-p", "@google/design.md@0.5.0", "designmd", "lint"]
NOT_CHECKED = "not checked: named colours, oklch(), Tailwind classes, see-through black and white"


def load():
    spec = importlib.util.spec_from_file_location("ui_design", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def finding(severity, rule, path=None, message="message"):
    found = {"severity": severity, "message": message}
    if path:
        found["path"] = path
    if rule:
        found["rule"] = rule
    return found


def report(*findings):
    count = lambda severity: sum(f["severity"] == severity for f in findings)
    return json.dumps({"findings": list(findings), "summary": {
        "errors": count("error"), "warnings": count("warning"), "infos": count("info")}})


SUMMARY = finding("info", "token-summary", message="Design system defines 2 colors, 2 components.")

PAIRS = """---
name: t
components:
  body:
    backgroundColor: "{colors.light.bg}"
    textColor: "{colors.light.fg}"
  button: {backgroundColor: "#000000", textColor: "#ffffff"}
  divider:
    backgroundColor: "#cccccc"
spacing:
  md: 8px
---
# t

```yaml
components:
  chip:
    textColor: "#000000"
    backgroundColor: "#ffffff"
```
"""


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def put(self, name, text):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def run_script(self, *args, path=None, cwd=None):
        env = dict(os.environ)
        if path is not None:
            env["PATH"] = path
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True,
                              text=True, cwd=str(cwd or self.dir), env=env, timeout=60)


class HelpTests(Case):
    def test_help_names_the_commands_and_exit_codes(self):
        result = self.run_script("--help")
        self.assertEqual(result.returncode, 0)
        for word in ("lint", "drift", "svg", "exit"):
            self.assertIn(word, result.stdout.lower())

    def test_no_command_and_unknown_command_exit_2(self):
        self.assertEqual(self.run_script().returncode, 2)
        self.assertEqual(self.run_script("paint").returncode, 2)


class LintTests(Case):
    def fake_npx(self, stdout="", code=0, stderr="", sleep=0):
        """A PATH folder with an `npx` that records its arguments and answers as told."""
        bin_dir = self.dir / "bin"
        record = self.dir / "argv.json"
        script = (f"#!{sys.executable}\nimport json, sys, time\n"
                  f"json.dump(sys.argv[1:], open({str(record)!r}, 'w'))\n"
                  f"time.sleep({sleep})\nsys.stdout.write({stdout!r})\nsys.stderr.write({stderr!r})\n"
                  f"sys.exit({code})\n")
        self.put("bin/npx", script).chmod(0o755)
        return str(bin_dir), record

    def lint(self, stdout, code=0, design=PAIRS, **options):
        self.put("DESIGN.md", design)
        path, self.record = self.fake_npx(stdout, code, **options)
        return self.run_script("lint", path=path)

    def test_a_valid_file_exits_0_with_the_number_of_pairs(self):
        result = self.lint(report(SUMMARY))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("text pairs checked: 3", result.stdout)
        argv = json.loads(self.record.read_text())
        self.assertEqual(argv[:-1], LINTER)
        self.assertEqual(Path(argv[-1]), self.dir / "DESIGN.md")

    def test_a_named_file_is_linted(self):
        self.put("docs/other.md", PAIRS)
        path, record = self.fake_npx(report(SUMMARY))
        self.assertEqual(self.run_script("lint", "docs/other.md", path=path).returncode, 0)
        self.assertEqual(Path(json.loads(record.read_text())[-1]), self.dir / "docs/other.md")

    def test_a_weak_text_pair_exits_1_and_names_it(self):
        weak = finding("warning", "contrast-ratio", "components.body", "contrast ratio 4.48:1")
        result = self.lint(report(SUMMARY, weak))
        self.assertEqual(result.returncode, 1)
        self.assertIn("components.body", result.stdout)
        self.assertIn("4.48:1", result.stdout)

    def test_a_broken_reference_exits_1_and_names_it(self):
        broken = finding("error", "broken-ref", "components.x", "does not resolve")
        result = self.lint(report(SUMMARY, broken), code=1)
        self.assertEqual(result.returncode, 1)
        self.assertIn("components.x", result.stdout)
        self.assertIn("broken-ref", result.stdout)

    def test_other_warnings_are_printed_and_do_not_fail(self):
        primary = finding("warning", "missing-primary", "colors", "No 'primary' color defined.")
        result = self.lint(report(SUMMARY, primary))
        self.assertEqual(result.returncode, 0)
        self.assertIn("No 'primary' color defined.", result.stdout)

    def test_no_pair_to_check(self):
        result = self.lint(report(SUMMARY), design='---\ncolors:\n  primary: "#000000"\n---\n# t\n')
        self.assertEqual(result.returncode, 0)
        self.assertIn("contrast: no pair to check", result.stdout)

    def test_no_file_exits_2_and_does_not_run_the_linter(self):
        path, record = self.fake_npx(report(SUMMARY))
        result = self.run_script("lint", path=path)
        self.assertEqual(result.returncode, 2)
        self.assertIn("nothing was checked", result.stdout + result.stderr)
        self.assertIn("DESIGN.md", result.stdout + result.stderr)
        self.assertFalse(record.exists())

    def test_a_file_without_tokens_exits_2_with_the_linters_message(self):
        for message, rule in (("No YAML content found.", None), ("Flow sequence in block collection", None)):
            result = self.lint(report(finding("warning", rule, message=message)), design="# t\n\n| a | #fff |\n")
            self.assertEqual(result.returncode, 2)
            self.assertIn("nothing was checked", result.stdout + result.stderr)
            self.assertIn(message, result.stdout + result.stderr)
        result = self.lint(report(), design="")
        self.assertEqual(result.returncode, 2)

    def test_npx_that_fails_exits_3_with_its_last_lines(self):
        result = self.lint("", code=1, stderr="npm error code ENOTFOUND registry.npmjs.org\n")
        self.assertEqual(result.returncode, 3)
        self.assertIn("ENOTFOUND", result.stdout + result.stderr)

    def test_output_that_is_not_the_linters_json_exits_3(self):
        for output in ("hello", "[]", '{"other": 1}'):
            self.assertEqual(self.lint(output).returncode, 3, output)

    def test_no_npx_exits_3_and_says_what_is_missing(self):
        self.put("DESIGN.md", PAIRS)
        (self.dir / "empty").mkdir()
        result = self.run_script("lint", path=str(self.dir / "empty"))
        self.assertEqual(result.returncode, 3)
        self.assertIn("npx", result.stdout + result.stderr)
        self.assertIn("Node", result.stdout + result.stderr)

    def test_a_linter_that_hangs_exits_3_within_the_limit(self):
        module = load()
        self.assertEqual(module.LINT_TIMEOUT, 120)
        design = self.put("DESIGN.md", PAIRS)
        path, _ = self.fake_npx(report(SUMMARY), sleep=60)
        out = io.StringIO()
        started = time.monotonic()
        with mock.patch.object(module, "LINT_TIMEOUT", 1), mock.patch.dict(os.environ, {"PATH": path}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = module.main(["lint", str(design)])
        self.assertEqual(code, 3)
        self.assertLess(time.monotonic() - started, 30)
        self.assertIn("1 s", out.getvalue())


class ColourTests(unittest.TestCase):
    def test_each_notation_maps_to_the_same_rgb(self):
        module = load()
        for text in ("#f00", "#F00F", "#ff0000", "#FF000080", "rgb(255,0,0)", "rgba(255, 0, 0, .5)",
                     "rgb(255 0 0 / 50%)", "rgb(100%, 0%, 0%)", "hsl(0, 100%, 50%)", "hsla(360deg 100% 50% / 0.2)"):
            self.assertEqual([rgb for _, rgb in module.colours(text)], [(255, 0, 0)], text)

    def test_what_is_not_a_colour_value(self):
        module = load()
        for text in ("red", "oklch(0.5 0.1 20)", "rgb(var(--a), 0, 0)", "#ff", "#fffff", "#fffg", "&#160;"):
            self.assertEqual(list(module.colours(text)), [], text)


class DriftTests(Case):
    def design(self, text="| ink | #111111 |\n"):
        self.put("DESIGN.md", text)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.dir), *args], check=True, capture_output=True)

    def drift(self, *args, **options):
        return self.run_script("drift", *args, **options)

    def found(self, *args, **options):
        """(exit code, {hex: [(file, line), ...]}) from --json."""
        result = self.drift("--json", *args, **options)
        data = json.loads(result.stdout)
        return result.returncode, {c["hex"]: [(p["file"], p["line"]) for p in c["places"]] for c in data["colours"]}

    def test_drift_finds_and_groups_notations_most_used_first(self):
        self.design()
        self.put("a.css", "a { color: #fff; }\nb { color: #FFFFFF; }\nc { color: #123456; }\n")
        self.put("src/b.tsx", "const c = 'rgb(255,255,255)';\n")
        result = self.drift()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertLess(result.stdout.index("#ffffff"), result.stdout.index("#123456"))
        self.assertRegex(result.stdout, r"#ffffff\D+3\b")
        for place in ("a.css:1", "a.css:2", "src/b.tsx:1"):
            self.assertIn(place, result.stdout)
        self.assertEqual(result.stdout.rstrip().splitlines()[-1], NOT_CHECKED)
        code, colours = self.found()
        self.assertEqual((code, len(colours["#ffffff"])), (1, 3))

    def test_drift_is_clean_with_defined_colours_and_design_ok(self):
        self.design()
        self.put("a.css", "a { color: rgb(17, 17, 17); }\nb { color: #abcdef; } /* design-ok */\n")
        self.put("b.js", "const x = '#fedcba'; // design-ok\n")
        self.put("c.html", "<p style='color:#fedcba'>x</p> <!-- design-ok -->\n")
        result = self.drift()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(NOT_CHECKED, result.stdout)

    def test_design_ok_skips_its_line_wherever_the_word_is(self):
        self.design()
        self.put("a.js", "const designOk = 'design-ok #abcdef';\n")
        self.put("b.css", "a { content: \"design-ok\"; color: #abcdef; }\n")
        self.assertEqual(self.found(), (0, {}))

    def test_colours_anywhere_in_design_md_count(self):
        self.design("# t\n\nUse rgb(1, 2, 3) for ink.\n\n| a | `#ABC` |\n| b | hsl(0, 100%, 50%) |\n")
        self.put("a.css", "a { color: #010203; background: #aabbcc; border-color: #f00; }\n")
        self.assertEqual(self.drift().returncode, 0)

    def test_another_design_file(self):
        self.put("docs/style.md", "#abcdef")
        self.put("a.css", "a { color: #abcdef; }\n")
        self.assertEqual(self.drift("--design", "docs/style.md").returncode, 0)

    def test_what_drift_finds_in_code(self):
        self.design()
        self.put("a.tsx", "\n".join([
            'const a = "1px solid #ccc";',                       # 1
            'const b = "1px solid #333";',                       # 2
            "const c = `",                                       # 3
            "  color: #000;",                                    # 4
            "`;",
            "const d = `#222222`;",                              # 6
            "// was #aa0000",
            "  x(); // #aa0001",
            "/* #aa0002",
            "   #aa0003 */",
            "<!-- #aa0004 -->",
            '<a href="#add">x</a><Link to="#bad">y</Link>',
            '<path fill="url(#abc)" />',
            "<p>Fixes issue #123 and PR #4567</p>",
            "const e = '#11223344';",                            # 15
            "const f = [0, #444];",                              # 16
            "<i className=\"bg-[#555]\" />",                     # 17
            "this.#add(); x = '&#160;';",
            'const g = "http://x"; const h = "#666666";',        # 19
        ]) + "\n")
        self.put("b.vue", "<template><a>#fed</a></template>\n<style>\n#fade, #add > a {\n  color: #777;\n}\n"
                          "#bed { border: thin #888 }\n</style>\n")
        self.put("c.scss", "#cab:hover {\n  color: #{$x} #999;\n  b { c: #123 }\n}\n")
        code, colours = self.found()
        self.assertEqual(code, 1)
        self.assertEqual({hex_: [line for name, line in places if name == "a.tsx"]
                          for hex_, places in colours.items() if any(n == "a.tsx" for n, _ in places)},
                         {"#cccccc": [1], "#333333": [2], "#000000": [4], "#222222": [6], "#112233": [15],
                          "#444444": [16], "#555555": [17], "#666666": [19],
                          "#aa0004": [11]})  # `<!--` is a comment in markup files only
        others = sorted((name, line, hex_) for hex_, places in colours.items()
                        for name, line in places if name != "a.tsx")
        self.assertEqual(others, [("b.vue", 4, "#777777"), ("b.vue", 6, "#888888"),
                                  ("c.scss", 2, "#999999"), ("c.scss", 3, "#112233")])

    def test_a_selector_given_to_the_dom_is_not_a_colour(self):
        """`#add` and `#bed` are ids when a DOM query takes them."""
        self.design()
        self.put("a.js", "\n".join([
            "document.querySelector('#add').onclick = f;",
            'all = root.querySelectorAll("#bed");',
            "const near = el.closest(`#fade`) || el.matches( '#cab' );",
            '$("#dad").show();',
            "el.style.color = '#123';",                          # 5
            "paint('#456'); el.style.setProperty('--x', '#789');",
        ]) + "\n")
        code, colours = self.found()
        self.assertEqual(code, 1)
        self.assertEqual(sorted(colours), ["#112233", "#445566", "#778899"])

    def test_what_drift_skips(self):
        self.design()
        self.git("init", "-q")
        self.put(".gitignore", "ignored.css\nbuild/\n")
        self.put("kept.css", "a { color: #111; }\n")
        for name in ("tests/a.css", "src/__tests__/a.js", "e2e/a.ts", "spec/a.css", "test/a.css", "a.test.tsx",
                     "a.spec.js", "a.min.css", "ignored.css", "build/a.css", "node_modules/x/a.css", "notes.txt"):
            self.put(name, "#abcdef '#abcdef'\n")
        self.git("add", "-f", "node_modules", "kept.css")
        code, colours = self.found()
        self.assertEqual((code, colours), (0, {}))

    def test_tracked_and_untracked_files_are_read_from_the_repository_root(self):
        self.design()
        self.git("init", "-q")
        self.put("web/tracked.css", "a { color: #abcdef; }\n")
        self.git("add", "web/tracked.css")
        self.put("untracked.less", "a { color: #abcdee; }\n")
        (self.dir / "web/sub").mkdir()
        code, colours = self.found("--design", self.dir / "DESIGN.md", cwd=self.dir / "web/sub")
        self.assertEqual((code, sorted(colours)), (1, ["#abcdee", "#abcdef"]))

    def test_a_path_given_by_hand_is_read_even_when_ignored(self):
        self.design()
        self.git("init", "-q")
        self.put(".gitignore", "ignored.css\nout/\n")
        self.put("ignored.css", "a { color: #abcdef; }\n")
        self.put("out/b.css", "a { color: #abcdee; }\n")
        code, colours = self.found("ignored.css", "out")
        self.assertEqual((code, sorted(colours)), (1, ["#abcdee", "#abcdef"]))

    def test_outside_git_the_folder_is_walked_without_node_modules(self):
        self.design()
        self.put("deep/a.astro", "<div style='color:#abcdef'></div>\n")
        self.put("node_modules/x/a.css", "a { color: #000; }\n")
        self.put("deep/node_modules/a.css", "a { color: #000; }\n")
        code, colours = self.found()
        self.assertEqual((code, list(colours)), (1, ["#abcdef"]))

    def test_nothing_to_read_exits_2(self):
        self.design()
        result = self.drift()
        self.assertEqual(result.returncode, 2)
        self.assertIn("no source file", result.stdout + result.stderr)

    def test_no_colour_in_the_design_file_exits_2(self):
        self.design("# nothing here\n")
        self.put("a.css", "a { color: #000; }\n")
        result = self.drift()
        self.assertEqual(result.returncode, 2)
        self.assertIn("no colour", result.stdout + result.stderr)

    def test_no_design_file_exits_2(self):
        self.put("a.css", "a { color: #000; }\n")
        result = self.drift()
        self.assertEqual(result.returncode, 2)
        self.assertIn("DESIGN.md", result.stderr)

    def test_a_missing_path_exits_2_and_names_it(self):
        self.design()
        self.put("a.css", "a {}\n")
        result = self.drift("a.css", "nowhere")
        self.assertEqual(result.returncode, 2)
        self.assertIn("nowhere", result.stderr)

    def test_a_large_file_is_skipped_and_named(self):
        self.design()
        self.put("a.css", "a { color: #111; }\n")
        self.put("big.css", "a { color: #abcdef; }\n" + " " * (1024 * 1024))
        result = self.drift()
        self.assertEqual(result.returncode, 0)
        self.assertIn("big.css", result.stdout + result.stderr)

    def test_a_file_that_is_not_utf8_is_read(self):
        self.design()
        self.put("a.css", b"/* \xff */ a { color: #abcdef; }\n")
        self.assertEqual(self.drift().returncode, 1)


SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
       'stroke-width="2" stroke-linecap="round">{body}</svg>\n')
PATH_BODY = '<path d="M4 4h16"/>'


class SvgTests(Case):
    def icon(self, name, body=PATH_BODY, text=None):
        return self.put(name, text if text is not None else SVG.format(body=body))

    def test_an_icon_set_passes_and_the_sheet_holds_each_icon_six_times(self):
        self.icon("add.svg")
        self.icon("fill.svg", text='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="currentColor">'
                                   '<circle r="4"/></svg>')
        self.icon("clip.svg", '<defs><clipPath id="c"><rect/></clipPath></defs><use href="#c" '
                              'clip-path="url(#c)" style="fill: none; stroke: currentColor"/>')
        result = self.run_script("svg", "add.svg", "fill.svg", "clip.svg", "--sheet", "out/sheet.html")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        html = (self.dir / "out/sheet.html").read_text(encoding="utf-8")
        images = re.findall(r'<img[^>]*width="(\d+)"[^>]*src="data:image/svg\+xml;base64,([^"]+)"', html)
        self.assertEqual(len(images), 18)
        self.assertEqual(sorted(size for size, _ in images), sorted(["16", "24", "48"] * 6))
        for name in ("add", "fill", "clip"):
            self.assertIn(name, html)
        decoded = [base64.b64decode(data).decode("utf-8") for _, data in images]
        self.assertTrue(all("http://www.w3.org/2000/svg" in svg and " color=" in svg for svg in decoded))
        self.assertGreaterEqual(len(set(decoded)), 6, "light and dark need different colours")

    def test_an_unsafe_or_off_style_icon_is_named_with_its_rule(self):
        cases = {
            "script": SVG.format(body="<script>alert(1)</script>"),
            "foreignObject": SVG.format(body="<foreignObject/>"),
            "text": SVG.format(body="<text>a</text>"),
            "image": SVG.format(body="<image/>"),
            "event": SVG.format(body='<path onclick="x()"/>'),
            "link": SVG.format(body='<use href="https://example.com/a.svg#b"/>'),
            "xlink": SVG.format(body='<a xmlns:x="http://www.w3.org/1999/xlink" x:href="a.svg"><path/></a>'),
            "url": SVG.format(body='<path style="filter: url(http://example.com/f)"/>'),
            "import": SVG.format(body='<style>@import "a.css";</style>'),
            "stylesheet": '<?xml-stylesheet href="a.css"?>' + SVG.format(body=PATH_BODY),
            "doctype": '<!DOCTYPE svg [<!ENTITY a "b">]>' + SVG.format(body="&a;"),
            "colour": SVG.format(body='<path fill="#f00"/>'),
            "stylecolour": SVG.format(body='<path style="stroke: red"/>'),
            "viewbox": '<svg viewBox="0 0 16 16" fill="none"/>',
            "rootfill": '<svg viewBox="0 0 24 24"><path/></svg>',
            "root": '<g viewBox="0 0 24 24" fill="none"/>',
        }
        rules = {"script": "script", "foreignObject": "foreignObject", "text": "text", "image": "image",
                 "event": "onclick", "link": "link", "xlink": "link", "url": "link", "import": "link",
                 "stylesheet": "link", "doctype": "DOCTYPE", "colour": "#f00", "stylecolour": "red",
                 "viewbox": "viewBox", "rootfill": "fill", "root": "svg"}
        unsafe = {"script", "foreignObject", "image", "event", "link", "xlink", "url", "import", "stylesheet",
                  "doctype"}
        for name, source in cases.items():
            with self.subTest(name):
                self.icon(f"{name}.svg", text=source)
                self.icon("good.svg")
                result = self.run_script("svg", f"{name}.svg", "good.svg", "--sheet", f"{name}.html")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                named = [line for line in result.stdout.splitlines() if line.startswith(f"{name}.svg:")]
                self.assertTrue(named, result.stdout)
                self.assertIn(rules[name], "\n".join(named))
                self.assertNotIn("good.svg:", result.stdout)
                html = (self.dir / f"{name}.html").read_text(encoding="utf-8")
                self.assertEqual(html.count("<img"), 6 if name in unsafe else 12)

    def test_a_utf16_doctype_is_refused(self):
        self.icon("a.svg", text="x")
        (self.dir / "a.svg").write_bytes(('<!DOCTYPE svg [<!ENTITY a "b">]>' + SVG.format(body="&a;"))
                                         .encode("utf-16"))
        result = self.run_script("svg", "a.svg")
        self.assertEqual(result.returncode, 1)
        self.assertIn("DOCTYPE", result.stdout)

    def test_two_stroke_widths_are_named(self):
        self.icon("a.svg")
        self.icon("b.svg", text=SVG.format(body=PATH_BODY).replace('stroke-width="2"', 'stroke-width="1.5"'))
        result = self.run_script("svg", "a.svg", "b.svg")
        self.assertEqual(result.returncode, 1)
        self.assertIn("stroke-width", result.stdout)
        self.assertIn("a.svg", result.stdout)
        self.assertIn("b.svg", result.stdout)

    def test_a_missing_stroke_width_counts_as_1_and_2px_as_2(self):
        self.icon("a.svg")
        self.icon("b.svg", text=SVG.format(body=PATH_BODY).replace('stroke-width="2"', 'style="stroke-width: 2.0px"'))
        self.assertEqual(self.run_script("svg", "a.svg", "b.svg").returncode, 0)
        self.icon("c.svg", text=SVG.format(body=PATH_BODY).replace(' stroke-width="2"', ""))
        self.assertEqual(self.run_script("svg", "a.svg", "c.svg").returncode, 1)

    def test_no_file_or_an_unreadable_one_exits_2_and_names_it(self):
        self.assertEqual(self.run_script("svg").returncode, 2)
        result = self.run_script("svg", "missing.svg")
        self.assertEqual(result.returncode, 2)
        self.assertIn("missing.svg", result.stdout + result.stderr)
        self.icon("broken.svg", text="<svg><path></svg>")
        result = self.run_script("svg", "broken.svg", "--sheet", "s.html")
        self.assertEqual(result.returncode, 2)
        self.assertIn("broken.svg", result.stdout)
        self.assertNotIn("<img", (self.dir / "s.html").read_text(encoding="utf-8"))


UNCHECKED = """---
name: t
components:
  body:
    backgroundColor: "{colors.light.bg}"
    textColor: var(--fg)
  chip: {backgroundColor: "{spacing.md}", textColor: "#ffffff"}
  note:
    backgroundColor: rgb(0, 0, 0)  # ink
    textColor: white
  half:
    backgroundColor: "#000000"
    textColor: #ffffff
---
"""

FLOW = """---
name: t
components: {
  body: {backgroundColor: "{colors.bg}", textColor: "{colors.fg}"},
  button: {
    backgroundColor: "#000000",
    textColor: "#ffffff"
  },
  divider: {backgroundColor: "#cccccc"}
}
spacing:
  md: 8px
---
"""


class LintPairTests(Case):
    """Only pairs that the linter can compute are counted."""

    fake_npx, lint = LintTests.fake_npx, LintTests.lint

    def test_pairs_the_linter_skips_are_named_and_not_counted(self):
        result = self.lint(report(SUMMARY), design=UNCHECKED)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("text pairs checked: 1", result.stdout)
        lines = [line for line in result.stdout.splitlines() if line.startswith("not checked: ")]
        self.assertEqual(lines, ["not checked: components.body", "not checked: components.chip",
                                 "not checked: components.half"])

    def test_no_checkable_pair_left(self):
        design = "---\ncomponents:\n  body:\n    backgroundColor: var(--bg)\n    textColor: var(--fg)\n---\n"
        result = self.lint(report(SUMMARY), design=design)
        self.assertEqual(result.returncode, 0)
        self.assertIn("not checked: components.body", result.stdout)
        self.assertIn("contrast: no pair to check", result.stdout)

    def test_flow_style_over_several_lines_counts_pairs(self):
        result = self.lint(report(SUMMARY), design=FLOW)
        self.assertIn("text pairs checked: 2", result.stdout)


class DriftReviewTests(Case):
    git = DriftTests.git

    def setUp(self):
        super().setUp()
        self.put("DESIGN.md", "| ink | #111111 |\n")

    def found(self, *args):
        result = self.run_script("drift", "--json", *args)
        data = json.loads(result.stdout)
        return {c["hex"]: [(p["file"], p["line"]) for p in c["places"]] for c in data["colours"]}

    def lines(self, name, *source):
        self.put(name, "\n".join(source) + "\n")
        return sorted(line for places in self.found(name).values() for _, line in places)

    def test_a_slash_star_in_a_regex_or_template_literal_opens_no_comment(self):
        for name in ("a.js", "a.tsx", "a.vue"):
            self.assertEqual(self.lines(name,
                                        "url.replace(/\\/*$/, '');",
                                        "const a = '#aaaaaa';",
                                        "const g = `${dir}/*.png`;",
                                        "const b = '#bbbbbb';",
                                        "const h = `",
                                        "  see /* here",
                                        "`;",
                                        "const c = '#cccccc';  /* #dddddd */",
                                        "f(/* #eeeeee */ x, {/* #eeeeef */});"), [2, 4, 8, 8, 9, 9], name)

    def test_design_ok_in_a_css_template_literal_still_skips_its_line(self):
        self.assertEqual(self.lines("s.ts", "const s = css`", "  color: #abcdef; /* design-ok */",
                                    "  color: #abcdee;", "`;"), [3])

    def test_a_comment_in_a_style_block_is_still_a_comment(self):
        self.assertEqual(self.lines("a.html", "<style>a{}/* #abcdef */</style>"), [])

    def test_a_hex_in_an_at_rule_prelude_is_a_value(self):
        self.assertEqual(self.lines("a.scss",
                                    "@include button(#ff0000) {",
                                    "}",
                                    "@each $c in #f00, #0f0 {",
                                    "}",
                                    "a { @if $c == #fff {",
                                    "} }",
                                    "@media print {",
                                    "  #fade { x: y }",
                                    "}",
                                    "@at-root #add { x: y }"), [1, 3, 3, 5])

    def test_rgb_percentages_round_half_up(self):
        self.put("a.css", "a { color: rgb(50%,50%,50%); }\n")
        self.assertEqual(list(self.found()), ["#808080"])

    def test_scss_interpolation_does_not_hide_a_value(self):
        self.assertEqual(self.lines("a.scss", "a { border: #999999 #{$style}; }"), [1])

    def test_a_file_in_a_merge_conflict_is_counted_once(self):
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        for branch, value in (("main", "#aaaaaa"), ("other", "#bbbbbb"), ("main", "#cccccc")):
            if branch == "other":
                self.git("checkout", "-q", "-b", "other")
            elif value == "#cccccc":
                self.git("checkout", "-q", "main")
            self.put("a.css", f"a {{ color: {value}; }}\n")
            self.git("add", "a.css")
            self.git("commit", "-q", "-m", value)
        merge = subprocess.run(["git", "-C", str(self.dir), "merge", "other"], capture_output=True)
        self.assertNotEqual(merge.returncode, 0)
        self.assertEqual({hex_: len(places) for hex_, places in self.found().items()},
                         {"#cccccc": 1, "#bbbbbb": 1})

    def check_symlink(self):
        outside = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        (outside / "o.css").write_text("a { color: #abcdef; }\n", encoding="utf-8")
        self.put("a.css", "a { color: #111; }\n")
        os.symlink(outside / "o.css", self.dir / "link.css")
        os.symlink(outside, self.dir / "linked")
        self.assertEqual(self.found(), {})

    def test_a_symlink_is_not_followed_outside_git(self):
        self.check_symlink()

    def test_a_symlink_is_not_followed_in_git(self):
        self.git("init", "-q")
        self.check_symlink()


class DriftSimpleRuleTests(Case):
    git = DriftTests.git
    found, lines = DriftReviewTests.found, DriftReviewTests.lines

    def setUp(self):
        super().setUp()
        self.put("DESIGN.md", "| ink | #111111 |\n")

    def test_only_these_comments_are_left_out_of_scripts(self):
        self.assertEqual(self.lines("a.ts",
                                    "  /* #aaaaaa */",
                                    "/* one",
                                    "   #aaaaaa */ const x = 1;",
                                    "// #aaaaaa /* not opened",
                                    "const a = '#bbbbbb'; // was #aaaaaa",
                                    "const r = /[/*]/; const b = '#cccccc'; /* */",
                                    "const t = `a /* ${x}`; const c = '#dddddd';",
                                    "/* never closed #eeeeee",
                                    "const h = `<!-- #abcdef -->`;"), [5, 6, 7, 8, 9])

    def test_html_comments_are_left_out_of_markup_files(self):
        for name in ("a.html", "a.vue", "a.svelte", "a.astro"):
            self.assertEqual(self.lines(name, "<p> <!-- #abcdef", "#abcdef --> </p>"), [], name)

    def test_style_blocks_are_cut_out_of_markup_files_only(self):
        source = 'const s = "<style>a{} /* #abcdef */</style>";'
        for name in ("a.js", "a.jsx", "a.ts", "a.tsx"):
            self.assertEqual(self.lines(name, source), [1], name)
        self.assertEqual(self.lines("a.html", "<style>a{} /* #abcdef */</style>"), [])

    def test_a_style_tag_in_an_html_comment_opens_no_block(self):
        self.assertEqual(self.lines("a.html", "<!-- <style> -->", '<p style="color: #abcdef">{{ x }}</p>',
                                    "<style>a{}</style>"), [2])

    def test_see_through_black_and_white_are_not_reported(self):
        self.put("a.css", "".join(f"a {{ color: {value}; }}\n" for value in (
            "rgba(0,0,0,.5)", "rgb(0 0 0 / 50%)", "#00000080", "#fff8", "#0000", "hsla(0, 0%, 100%, 0.2)",
            "rgba(255,255,255,0)")))
        self.assertEqual(self.found(), {})
        self.put("b.css", "".join(f"a {{ color: {value}; }}\n" for value in (
            "#000000ff", "rgba(0,0,0,1)", "rgb(255 255 255 / 100%)", "#ffff", "rgba(1,0,0,.5)", "#abcdef00")))
        self.assertEqual({hex_: len(places) for hex_, places in self.found().items()},
                         {"#000000": 2, "#ffffff": 2, "#010000": 1, "#abcdef": 1})

    def check_build_folders(self):
        for folder in ("vendor", "dist", "build"):
            self.put(f"{folder}/a.css", "a { color: #abcdef; }\n")
            self.put(f"web/{folder}/a.css", "a { color: #abcdef; }\n")
        self.put("kept.css", "a { color: #111; }\n")
        self.assertEqual(self.found(), {})

    def test_vendor_dist_and_build_are_skipped_outside_git(self):
        self.check_build_folders()

    def test_vendor_dist_and_build_are_skipped_in_git(self):
        self.git("init", "-q")
        self.check_build_folders()

    def test_a_long_at_rule_prelude_is_still_a_prelude(self):
        self.assertEqual(self.lines("a.scss", f"@include x($a: {'a' * 700}, $b: #{{$c}}, $d: #abcdef) {{", "}"),
                         [1])


class LintFlowCommentTests(Case):
    fake_npx, lint = LintTests.fake_npx, LintTests.lint

    def test_a_comment_with_an_apostrophe_keeps_the_later_entries(self):
        design = ('---\ncomponents: {\n  a: {backgroundColor: "#000", textColor: "#fff"},  # it\'s the {main one\n'
                  '  b: {backgroundColor: "#000", textColor: "#fff"},\n  # don\'t\n'
                  '  c: {backgroundColor: "#000", textColor: "#fff"}\n}\n---\n')
        result = self.lint(report(SUMMARY), design=design)
        self.assertIn("text pairs checked: 3", result.stdout, result.stdout + result.stderr)


class SvgStyleElementTests(Case):
    icon = SvgTests.icon

    def test_a_style_element_is_a_broken_rule(self):
        self.icon("a.svg", "<style>path{stroke-width:2}</style>" + PATH_BODY)
        result = self.run_script("svg", "a.svg", "--sheet", "s.html")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("a.svg: style:", result.stdout)
        self.assertEqual((self.dir / "s.html").read_text(encoding="utf-8").count("<img"), 6)


class SvgReviewTests(Case):
    icon = SvgTests.icon

    def check(self, *names):
        return self.run_script("svg", *names)

    def test_a_stroked_shape_without_a_width_counts_as_1_beside_one_that_has_it(self):
        head = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor">'
        self.icon("a.svg", text=head + '<path stroke-width="2" d="M1 1h2"/><path d="M1 2h2"/></svg>')
        result = self.check("a.svg")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("stroke-width: 1 ", result.stdout)
        self.icon("b.svg", text=head + '<g stroke-width="2"><path d="M1 1h2"/></g>'
                                       '<path stroke="none" d="M1 2h2"/>'
                                       '<clipPath id="c"><rect/></clipPath></svg>')
        self.assertEqual(self.check("b.svg").returncode, 0)

    def test_animation_elements_are_unsafe(self):
        for tag in ("set", "animate", "animateTransform", "animateMotion"):
            with self.subTest(tag):
                self.icon("a.svg", f'<path d="M1 1h2"><{tag} attributeName="d" to="x"/></path>')
                result = self.run_script("svg", "a.svg", "--sheet", "s.html")
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(f"a.svg: {tag}:", result.stdout)
                self.assertNotIn("<img", (self.dir / "s.html").read_text(encoding="utf-8"))

    def test_a_file_without_the_svg_xmlns_fails(self):
        for name, attribute in (("a", ""), ("b", 'xmlns="http://example.com/ns"')):
            self.icon(f"{name}.svg", text=f'<svg {attribute} viewBox="0 0 24 24" fill="none"/>')
            result = self.check(f"{name}.svg")
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn(f"{name}.svg: xmlns:", result.stdout)

    def test_the_sheet_carries_its_marker(self):
        self.icon("a.svg")
        self.assertEqual(self.run_script("svg", "a.svg", "--sheet", "s.html").returncode, 0)
        self.assertIn('<meta name="ui-design-sheet"', (self.dir / "s.html").read_text(encoding="utf-8"))

    def test_an_unwritable_sheet_exits_2(self):
        self.icon("a.svg")
        self.put("file", "x")
        result = self.run_script("svg", "a.svg", "--sheet", "file/s.html")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("cannot write", result.stderr)


if __name__ == "__main__":
    unittest.main()
