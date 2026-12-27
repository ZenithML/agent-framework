#!/usr/bin/env python3
"""The ui-design skills' command: check DESIGN.md, find colours that drifted from it, check SVG icons.

Standard library only; Python 3.9 or newer; macOS and Linux.
"""
import argparse
import base64
import colorsys
import contextlib
import html
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.parsers import expat

LINTER = "@google/design.md@0.5.0"
LINT_TIMEOUT = 120

USAGE = """usage: ui_design.py COMMAND ...

  lint [FILE]                          check DESIGN.md with Google's linter (needs Node and the network once)
                                       exit 0 valid; 1 an error or a text pair below WCAG AA;
                                       2 nothing was checked; 3 the linter did not run
  drift [--design FILE] [--json] [PATH...]
                                       list colours in the code that DESIGN.md does not hold
                                       exit 0 none; 1 some; 2 no DESIGN.md, no colour in it or no source file
  svg FILE... [--sheet OUT.html]       check icons and write one page that shows them
                                       exit 0 all pass; 1 a rule is broken; 2 no file or an unreadable one

ui_design.py COMMAND --help explains a command."""


def say(message):
    print(f"ui-design: {message}", file=sys.stderr, flush=True)


# --- lint -------------------------------------------------------------------------------------

def yaml_parts(text):
    """The front matter and the ```yaml blocks of a Markdown file."""
    front = re.match(r"\ufeff?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", text, re.DOTALL)
    if front:
        yield front.group(1)
    for block in re.finditer(r"^```ya?ml[ \t]*\r?\n(.*?)^```", text, re.DOTALL | re.MULTILINE):
        yield block.group(1)


def is_pair(entry):
    return all(re.search(rf"(?<![\w-])[\"']?{key}[\"']?[ \t]*:", entry) for key in ("backgroundColor", "textColor"))


def count_pairs(text):
    """The `components` entries that have both backgroundColor and textColor, block or flow style."""
    count = 0
    for part in yaml_parts(text):
        lines = [line for line in part.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        for at, line in enumerate(lines):
            if not line.startswith("components:"):
                continue
            if "{" in line:  # the whole mapping in flow style
                count += sum(is_pair(group) for group in re.findall(r"\{[^{}]*:[^{}]*(?:\{[^{}]*\}[^{}]*)*\}",
                                                                     line.split("{", 1)[1]))
                continue
            entries, indent = [], None
            for child in lines[at + 1:]:
                depth = len(child) - len(child.lstrip())
                if not depth:
                    break
                indent = depth if indent is None else indent
                if depth <= indent:
                    entries.append(child)
                else:
                    entries[-1] += "\n" + child
            count += sum(map(is_pair, entries))
    return count


def run_linter(npx, path):
    """(stdout, stderr) of the linter, or None after LINT_TIMEOUT. npx's children are stopped with it."""
    process = subprocess.Popen([npx, "-y", "-p", LINTER, "designmd", "lint", str(path)], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
                               start_new_session=True)
    try:
        return process.communicate(timeout=LINT_TIMEOUT)
    except subprocess.TimeoutExpired:
        return None
    finally:
        if process.poll() is None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)
            process.communicate()


def lint(args):
    path = Path(args.file).resolve()
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        say(f"nothing was checked: cannot read {args.file}: {error.strerror}.")
        return 2
    npx = shutil.which("npx")
    if not npx:
        say("the file was not checked: npx is missing. Install Node 18 or later, then run this again.")
        return 3
    output = run_linter(npx, path)
    if output is None:
        say(f"the file was not checked: no answer in {LINT_TIMEOUT} s. Check the network (npm registry) "
            "and run this again.")
        return 3
    try:
        findings = json.loads(output[0])["findings"]
        lines = [(f.get("severity"), f.get("rule"), f.get("path"), f["message"]) for f in findings]
    except (ValueError, KeyError, TypeError, AttributeError):
        tail = "\n".join((output[1] + "\n" + output[0]).strip().splitlines()[-8:])
        say(f"the file was not checked: the linter did not run (Node and the npm registry are needed).\n{tail}")
        return 3
    for severity, rule, place, message in lines:
        print(" ".join(filter(None, (severity, rule, f"{place}:" if place else None, message.strip()))))
    if not any(rule == "token-summary" for _, rule, _, _ in lines):
        say(f"nothing was checked: the linter read no design tokens in {args.file} (see its message above).")
        return 2
    pairs = count_pairs(text)
    print(f"text pairs checked: {pairs}" if pairs else "contrast: no pair to check")
    return int(any(severity == "error" or rule == "contrast-ratio" for severity, rule, _, _ in lines))


# --- drift ------------------------------------------------------------------------------------

STYLE_SHEETS = (".css", ".scss", ".less")
SOURCES = STYLE_SHEETS + (".html", ".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte", ".astro")
TEST_FOLDERS = {"test", "tests", "__tests__", "spec", "e2e"}
MAX_BYTES = 1024 * 1024
NOT_CHECKED = "not checked: named colours, oklch(), Tailwind classes"

_NUMBER = r"[+-]?(?:\d+\.?\d*|\.\d+)"
_SEP = r"(?:\s*,\s*|\s+)"
_ALPHA = rf"(?:\s*[,/]\s*{_NUMBER}%?)?\s*\)"
HEX = r"(?<![&\w])#(?P<hex>[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![\w-])"
RGB = rf"(?<![\w-])rgba?\(\s*(?P<r>{_NUMBER}%?){_SEP}(?P<g>{_NUMBER}%?){_SEP}(?P<b>{_NUMBER}%?){_ALPHA}"
HSL = rf"(?<![\w-])hsla?\(\s*(?P<h>{_NUMBER})(?:deg)?{_SEP}(?P<s>{_NUMBER})%?{_SEP}(?P<l>{_NUMBER})%?{_ALPHA}"
COLOUR = re.compile(f"{HEX}|{RGB}|{HSL}", re.IGNORECASE)

# Strings are matched so that a `/*` or `//` inside one opens no comment. A quote after a letter is an apostrophe.
COMMENT = re.compile(r"""(?P<string>"(?:\\.|[^"\\\n])*"|(?<![A-Za-z0-9])'(?:\\.|[^'\\\n])*')"""
                     r"""|/\*.*?\*/|<!--.*?-->|(?<!\S)//[^\n]*""", re.DOTALL)
STYLE_BLOCK = re.compile(r"<style\b[^>]*>(.*?)</style>", re.DOTALL | re.IGNORECASE)
LINK_BEFORE = re.compile(r"""(?:\b(?:href|to)\s*=\s*\{?\s*["'`]?|\burl\(\s*["']?)$""", re.IGNORECASE)
WORD_BEFORE = re.compile(r"(?<![\w.#-])([A-Za-z]+)[ \t]+$")
BORDER_STYLES = {"solid", "dashed", "dotted", "double", "groove", "ridge", "inset", "outset", "none", "hidden"}


def channel(text):
    """One rgb() channel, a number or a percentage, as 0 to 255."""
    value = float(text[:-1]) * 2.55 if text.endswith("%") else float(text)
    return min(255, max(0, int(value + 0.5)))


def rgb_of(match):
    """(r, g, b) of one COLOUR match; opacity is dropped."""
    digits = match.group("hex")
    if digits:
        if len(digits) < 6:
            digits = "".join(digit * 2 for digit in digits)
        return tuple(int(digits[at:at + 2], 16) for at in (0, 2, 4))
    if match.group("r"):
        return tuple(channel(match.group(name)) for name in "rgb")
    hue = float(match.group("h")) / 360 % 1
    saturation, lightness = (min(1.0, max(0.0, float(match.group(name)) / 100)) for name in "sl")
    return tuple(int(value * 255 + 0.5) for value in colorsys.hls_to_rgb(hue, lightness, saturation))


def colours(text):
    """(match, rgb) for every colour value in the text."""
    for match in COLOUR.finditer(text):
        yield match, rgb_of(match)


def blank(text):
    return re.sub(r"[^\n]", " ", text)


def without_comments(text):
    return COMMENT.sub(lambda m: m.group(0) if m.group("string") else blank(m.group(0)), text)


def counts_in_code(text, match, in_style):
    """False for a hex that is a selector, a link or a number in prose."""
    if not match.group("hex"):
        return True
    before = text[max(0, match.start() - 80):match.start()]
    if LINK_BEFORE.search(before):
        return False
    if in_style:  # a selector is followed by `{` before the next `;` or `}`
        end = re.compile(r"[{;}]").search(text, match.end())
        return not (end and end.group(0) == "{")
    if before and not (before[-1].isspace() or before[-1] in "\"'`[(,:"):
        return False
    digits = match.group("hex")
    if len(digits) <= 4 and digits.isdigit():
        word = WORD_BEFORE.search(before)
        if word and word.group(1).lower() not in BORDER_STYLES:
            return False
    return True


def code_colours(text, suffix):
    """(line, rgb) for every colour value in one source file; `design-ok` comments skip their line."""
    code = without_comments(text)
    code = re.sub(r"#\{[^{}\n]*\}", lambda m: blank(m.group(0)), code)  # SCSS interpolation
    skipped = {number for number, (old, new) in enumerate(zip(text.split("\n"), code.split("\n")), 1)
               if old.count("design-ok") > new.count("design-ok")}
    if suffix in STYLE_SHEETS:
        styles = [(0, len(code))]
    else:
        styles = [match.span(1) for match in STYLE_BLOCK.finditer(code)]
    line, counted = 1, 0
    for match, rgb in colours(code):
        line, counted = line + code.count("\n", counted, match.start()), match.start()
        in_style = any(start <= match.start() < end for start, end in styles)
        if line not in skipped and counts_in_code(code, match, in_style):
            yield line, rgb


def git_output(folder, *args):
    """git's output in `folder`, or None when it fails or git is missing."""
    try:
        result = subprocess.run(["git", "-C", str(folder), *args], capture_output=True)
    except OSError:
        return None
    return os.fsdecode(result.stdout) if result.returncode == 0 else None


def repository_root(folder):
    out = git_output(folder, "rev-parse", "--show-toplevel")
    return Path(out.strip()).resolve() if out else None


def is_source(relative):
    name = relative.name.lower()
    folders = set(relative.parts[:-1])
    return (name.endswith(SOURCES) and not folders & (TEST_FOLDERS | {"node_modules"})
            and not any(mark in name for mark in (".test.", ".spec.", ".min.")))


def files_under(path):
    """The files git tracks or would track under `path`; the whole folder outside git or when git ignores it."""
    if path.is_file():
        return [path]
    if repository_root(path) and git_output(path, "check-ignore", "-q", ".") is None:
        listed = git_output(path, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ".")
        if listed is not None:
            names = dict.fromkeys(listed.split("\0"))  # a file in a merge conflict is listed three times
            return [path / name for name in names if name]
    found = []
    for folder, folders, names in os.walk(path):
        folders[:] = sorted(set(folders) - {"node_modules", ".git"})
        found += [Path(folder) / name for name in sorted(names)]
    return [file for file in found if not file.is_symlink()]


def source_files(paths):
    """The source files under the paths, without tests, minified files and node_modules."""
    found = {}
    for path in paths:
        base = path if path.is_dir() else path.parent
        root = repository_root(base) or base
        for file in files_under(path):
            relative = file.relative_to(root) if root in file.parents else Path(file.name)
            if is_source(relative) and file.is_file():
                found[file] = None
    return sorted(found)


def shown(path):
    relative = os.path.relpath(path)
    return str(path) if relative.startswith("..") else Path(relative).as_posix()


def drift(args):
    try:
        design = Path(args.design).read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        say(f"cannot read {args.design}: {error.strerror}. Give the file with --design.")
        return 2
    defined = {rgb for _, rgb in colours(design)}
    if not defined:
        say(f"{args.design} holds no colour (hex, rgb() or hsl()), so there is nothing to compare with.")
        return 2
    missing = [path for path in args.paths if not os.path.exists(path)]
    if missing:
        say(f"no such file or folder: {', '.join(missing)}")
        return 2
    paths = [Path(path).resolve() for path in args.paths] or [repository_root(Path.cwd()) or Path.cwd().resolve()]

    places, read, large = {}, 0, []
    for file in source_files(paths):
        try:
            if file.stat().st_size > MAX_BYTES:
                large.append(shown(file))
                continue
            text = file.read_text(encoding="utf-8", errors="replace")
        except OSError as error:
            say(f"cannot read {shown(file)}: {error.strerror}")
            continue
        read += 1
        for line, rgb in code_colours(text, file.suffix.lower()):
            if rgb not in defined:
                places.setdefault("#%02x%02x%02x" % rgb, []).append((shown(file), line))
    for name in large:
        say(f"skipped, over 1 MB: {name}")
    if not read:
        say(f"no source file was read (endings: {', '.join(end[1:] for end in SOURCES)}).")
        return 2

    ordered = sorted(places.items(), key=lambda item: (-len(item[1]), item[0]))
    if args.json:
        print(json.dumps({
            "colours": [{"hex": name, "count": len(where), "places": [{"file": f, "line": n} for f, n in where]}
                        for name, where in ordered],
            "files_read": read, "skipped_large": large, "not_checked": NOT_CHECKED}, indent=2))
    else:
        for name, where in ordered:
            print(f"{name}  {len(where)}")
            for file, line in where:
                print(f"  {file}:{line}")
        print(f"{len(ordered)} colour(s) not in {args.design}, {read} file(s) read")
        print(NOT_CHECKED)
    return int(bool(places))


# --- svg --------------------------------------------------------------------------------------

SVG_NS = "http://www.w3.org/2000/svg"
BANNED = ("script", "foreignObject", "text", "image")
COLOUR_PROPERTIES = ("fill", "stroke", "color", "stop-color", "flood-color", "lighting-color")
ALLOWED_COLOUR = re.compile(r"currentcolor|none|url\(\s*[\"']?#[^)]*\)", re.IGNORECASE)
OUTSIDE_URL = re.compile(r"url\(\s*[\"']?(?!\s*[\"']?#)|@import", re.IGNORECASE)
SIZES = (16, 24, 48)
THEMES = (("light", "#ffffff", "#111111"), ("dark", "#111111", "#f5f5f5"))


class Doctype(Exception):
    pass


def refuse_doctype(*_):
    raise Doctype


def parse_svg(data):
    """(root element, has an xml-stylesheet instruction). A DOCTYPE is refused before anything of it is read."""
    stylesheets = []
    scanner = expat.ParserCreate()
    scanner.StartDoctypeDeclHandler = refuse_doctype
    scanner.ProcessingInstructionHandler = lambda target, _: stylesheets.append(target)
    scanner.Parse(data, True)
    return ET.fromstring(data), "xml-stylesheet" in stylesheets


def local(name):
    return name.rsplit("}", 1)[-1]


def declarations(css):
    """(property, value) pairs of a style attribute or a style sheet."""
    for match in re.finditer(r"([-a-zA-Z]+)\s*:\s*([^;{}]+)", css):
        yield match.group(1).lower(), match.group(2).replace("!important", "").strip()


def width_of(value):
    number = re.fullmatch(rf"\s*({_NUMBER})(?:px)?\s*", value)
    return f"{float(number.group(1)):g}" if number else value.strip()


def check_icon(root, stylesheet):
    """([(rule, message)], unsafe, stroke widths) for one parsed icon."""
    broken, unsafe, widths, stroked = [], [], set(), False
    if stylesheet:
        unsafe.append(("link", "an xml-stylesheet instruction is an outside link"))
    if local(root.tag) != "svg":
        broken.append(("root", "the root element is not svg"))
    if root.get("viewBox") != "0 0 24 24":
        broken.append(("viewBox", 'viewBox must be "0 0 24 24"'))
    if root.get("fill") is None and "fill" not in dict(declarations(root.get("style", ""))):
        broken.append(("fill", "the root element has no fill, so a shape is black"))
    for element in root.iter():
        tag = local(element.tag)
        if tag in BANNED:
            found = broken if tag == "text" else unsafe  # text is off style, but safe to show
            found.append((tag, f"a {tag} element is not allowed"))
        styles = list(declarations(element.get("style", "")))
        css = element.get("style", "")
        if tag == "style":
            sheet = "".join(element.itertext())
            styles += declarations(sheet)
            css += sheet
        attributes = [(local(name), value) for name, value in element.attrib.items()]
        for name, value in attributes:
            if name.lower().startswith("on"):
                unsafe.append((name, f"the event attribute {name} is not allowed"))
            if (name == "href" and not value.strip().startswith("#")) or OUTSIDE_URL.search(value):
                unsafe.append(("link", f"outside link in {name}: {value[:80]}"))
        if tag == "style" and OUTSIDE_URL.search(css):
            unsafe.append(("link", "outside link in a style element"))
        for name, value in attributes + styles:
            if name in COLOUR_PROPERTIES:
                if not ALLOWED_COLOUR.fullmatch(value.strip()):
                    broken.append(("colour", f"{name} is {value}; only currentColor or none"))
                stroked = stroked or (name == "stroke" and value.strip().lower() != "none")
            elif name == "stroke-width":
                widths.add(width_of(value))
    if stroked and not widths:
        widths.add("1")  # SVG's default
    return broken + unsafe, bool(unsafe), widths


def sheet_images(root, foreground):
    """The icon as <img> tags, which run no script; `color` on the root gives currentColor its value."""
    if not root.tag.startswith("{"):
        root.set("xmlns", SVG_NS)
    root.set("color", foreground)
    data = base64.b64encode(ET.tostring(root, encoding="utf-8")).decode("ascii")
    return "".join(f'<img alt="" width="{size}" height="{size}" src="data:image/svg+xml;base64,{data}">'
                   for size in SIZES)


def write_sheet(path, icons):
    ET.register_namespace("", SVG_NS)
    sections = []
    for theme, background, foreground in THEMES:
        cells = "".join(f"<figure>{sheet_images(root, foreground)}<figcaption>{html.escape(Path(name).stem)}"
                        "</figcaption></figure>" for name, root in icons)
        sections.append(f'<section style="background:{background};color:{foreground}"><h2>{theme}</h2>'
                        f"{cells}</section>")
    page = ('<!doctype html>\n<meta charset="utf-8">\n<title>Icons</title>\n<style>body{margin:0;font:12px sans-serif}'
            "section{padding:16px}figure{display:inline-block;margin:8px;text-align:center}"
            "img{margin:0 6px;vertical-align:middle}</style>\n" + "\n".join(sections) + "\n")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(page, encoding="utf-8")


def svg(args):
    icons, widths, broken, unreadable = [], [], False, False
    for name in args.files:
        try:
            root, stylesheet = parse_svg(Path(name).read_bytes())
        except Doctype:
            print(f"{name}: DOCTYPE: XML with a DOCTYPE is refused")
            broken = True
            continue
        except (OSError, expat.ExpatError, ET.ParseError, ValueError, LookupError) as error:
            print(f"{name}: unreadable: {error}")
            unreadable = True
            continue
        failures, unsafe, used = check_icon(root, stylesheet)
        for rule, message in failures:
            print(f"{name}: {rule}: {message}")
        broken = broken or bool(failures)
        widths += [(width, name) for width in sorted(used)]
        if not unsafe:
            icons.append((name, root))
    if len({width for width, _ in widths}) > 1:
        broken = True
        for width, name in widths:
            print(f"{name}: stroke-width: {width} (all files must use one width)")
    if args.sheet:
        try:
            write_sheet(args.sheet, icons)
        except OSError as error:
            say(f"cannot write {args.sheet}: {error.strerror}")
            return 2
        print(f"sheet: {args.sheet} ({len(icons)} icons)")
    if unreadable:
        return 2
    if not broken:
        print(f"{len(icons)} icon(s) pass")
    return int(broken)


# --- command line -----------------------------------------------------------------------------

def parser_for(command, description):
    return argparse.ArgumentParser(prog=f"ui_design.py {command}", description=description,
                                   formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)


def command_lint(tokens):
    parser = parser_for("lint", f"Check a DESIGN.md with {LINTER} through npx.\n"
                                "Exit 0 valid; 1 an error or a text pair below WCAG AA; 2 nothing was checked "
                                "(no file or no tokens);\n3 the linter did not run (Node or the network).")
    parser.add_argument("file", nargs="?", default="DESIGN.md", metavar="FILE")
    return lint(parser.parse_args(tokens))


def command_drift(tokens):
    parser = parser_for("drift", "List the colours in the code that DESIGN.md does not hold, most used first.\n"
                                 "A line with a `design-ok` comment is skipped.\n"
                                 "Exit 0 none; 1 some; 2 no DESIGN.md, no colour in it or no source file.")
    parser.add_argument("paths", nargs="*", metavar="PATH", help="files or folders (default: the repository)")
    parser.add_argument("--design", default="DESIGN.md", metavar="FILE")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    return drift(parser.parse_args(tokens))


def command_svg(tokens):
    parser = parser_for("svg", "Check SVG icons: viewBox 0 0 24 24, a fill on the root, only currentColor or none,\n"
                               "one stroke-width, no script, text, image, event attribute, outside link or DOCTYPE.\n"
                               "Exit 0 all pass; 1 a rule is broken; 2 no file or an unreadable one.")
    parser.add_argument("files", nargs="+", metavar="FILE")
    parser.add_argument("--sheet", metavar="OUT.html", help="write one page with every icon at 16, 24 and 48 px")
    return svg(parser.parse_args(tokens))


COMMANDS = {"lint": command_lint, "drift": command_drift, "svg": command_svg}


def main(argv=None):
    tokens = list(sys.argv[1:] if argv is None else argv)
    if tokens[:1] in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    if not tokens or tokens[0] not in COMMANDS:
        print(USAGE, file=sys.stderr)
        return 2
    return COMMANDS[tokens[0]](tokens[1:])


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda number, frame: sys.exit(128 + number))  # so that npx is stopped too
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
