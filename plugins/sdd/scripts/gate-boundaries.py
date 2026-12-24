#!/usr/bin/env python3
"""gate-boundaries: fail when an import breaks a rule in the `boundaries` config key.

Harness-agnostic (python3 standard library only). Rules come from .claude/sdd/config.json or $SDD_CONFIG. Each
source file under the root is scanned for imports; a file matching a rule's `from` globs that
imports a target matching one of its `deny` globs is a violation. Violations listed in the
baseline print as ALLOWED and do not fail; baseline entries that no longer occur print as FIXED.

Usage: gate-boundaries.py [--config PATH] [--root DIR] [--baseline PATH] [--write-baseline] [--json]
  --config PATH     rules file (default: $SDD_CONFIG, else <root>/.claude/sdd/config.json)
  --root DIR        repository root (default: current directory)
  --baseline PATH   baseline file (default: <root>/.claude/sdd/boundaries-baseline.json;
                    boundaries-baseline.json beside the config when SDD_CONFIG names it)
  --write-baseline  record every current violation in the baseline and exit 0
  --json            print a JSON report instead of lines

Output lines:
  FAIL: <file>:<line> imports <target> (<rule>): <message>
  ALLOWED: <file>:<line> imports <target> (<rule>)
  FIXED: <file> no longer imports <target> (<rule>)
  NOTE: no boundaries configured
  boundaries: <n> files, <f> failing, <a> allowed, <x> fixed, <u> unreadable

Exit: 0 clean (only allowed or fixed violations, or no rules), 1 a violation is not in the
baseline, 2 malformed config, rule or baseline.
"""
import argparse
import json
import os
import posixpath
import re
import sys
from pathlib import Path

SCAN_EXTS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".py")
RESOLVE_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py")
INDEX_NAMES = tuple("index" + ext for ext in RESOLVE_EXTS) + ("__init__.py",)
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "dist", "build", ".review"}
DEFAULT_CONFIG = ".claude/sdd/config.json"
DEFAULT_BASELINE = ".claude/sdd/boundaries-baseline.json"
DEFAULT_SOURCE = "src"

BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
JS_LINE_COMMENT = re.compile(r"(^|(?<=\s))//[^\n]*", re.M)
PY_COMMENT = re.compile(r"(^|(?<=\s))#[^\n]*", re.M)
JS_PATTERNS = [
    re.compile(r"""\bfrom\s*['"]([^'"\n]+)['"]"""),
    re.compile(r"""\bimport\s*['"]([^'"\n]+)['"]"""),
    re.compile(r"""\bimport\s*\(\s*['"]([^'"\n]+)['"]"""),
    re.compile(r"""\brequire\s*\(\s*['"]([^'"\n]+)['"]"""),
]
PY_IMPORT = re.compile(r"^[ \t]*import[ \t]+([^\n]+)", re.M)
PY_FROM = re.compile(r"^[ \t]*from[ \t]+(\.+[\w.]*|[A-Za-z_][\w.]*)[ \t]+import[ \t]+(\([^)]*\)|[^\n]*)", re.M)


def die(message):
    print(f"gate-boundaries: {message}", file=sys.stderr)
    raise SystemExit(2)


def glob_regex(glob):
    """`**/` is zero or more segments, `**` anything, `*` one segment, `?` one character."""
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        else:
            c = glob[i]
            out.append({"*": "[^/]*", "?": "[^/]"}.get(c, re.escape(c)))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def matches_any(regexes, text):
    return any(rx.match(text) for rx in regexes)


def load_config(path):
    """Return (rules, source_dir). A missing config file means no rules."""
    if not path.exists():
        return [], DEFAULT_SOURCE
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        die(f"cannot read config {path}")
    if not isinstance(cfg, dict):
        die(f"config {path} must be a JSON object")
    source = cfg.get("source")
    source_dir = source.get("dir", DEFAULT_SOURCE) if isinstance(source, dict) else DEFAULT_SOURCE
    if not isinstance(source_dir, str):
        die("source.dir must be a string")
    boundaries = cfg.get("boundaries", [])
    if not isinstance(boundaries, list):
        die("boundaries must be a list")
    rules, names = [], set()
    for index, rule in enumerate(boundaries, 1):
        if not isinstance(rule, dict):
            die(f"rule {index} is not an object")
        name = rule.get("name")
        if not isinstance(name, str) or not name:
            die(f"rule {index} has no name")
        if name in names:
            die(f"rule {name} is repeated")
        names.add(name)
        for key in ("from", "deny"):
            value = rule.get(key)
            if not (isinstance(value, list) and value and all(isinstance(g, str) and g for g in value)):
                die(f"rule {name}: {key} must be a non-empty list of strings")
        if not isinstance(rule.get("message"), str):
            die(f"rule {name}: message must be a string")
        rules.append({
            "name": name,
            "from": [glob_regex(g) for g in rule["from"]],
            "deny": [glob_regex(g) for g in rule["deny"]],
            "message": rule["message"],
        })
    return rules, source_dir


def load_baseline(path):
    """Return the set of (rule, file, target) keys. A missing baseline is empty."""
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        die(f"baseline {path} is not valid JSON")
    if not isinstance(data, dict) or not isinstance(data.get("violations"), list):
        die(f"baseline {path} must hold a violations list")
    keys = set()
    for entry in data["violations"]:
        if not (isinstance(entry, dict) and all(isinstance(entry.get(k), str) for k in ("rule", "file", "target"))):
            die(f"baseline {path} has an entry without rule, file and target strings")
        keys.add((entry["rule"], entry["file"], entry["target"]))
    return keys


def resolve_path(root, path):
    """Return the existing file for a root-relative path, or None (Definitions: Boundary scan)."""
    if path and (root / path).is_file():
        return path
    for ext in RESOLVE_EXTS:
        if (root / (path + ext)).is_file():
            return path + ext
    for name in INDEX_NAMES:
        candidate = posixpath.join(path, name)
        if (root / candidate).is_file():
            return candidate
    return None


def js_imports(text):
    text = BLOCK_COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    text = JS_LINE_COMMENT.sub("", text)
    found = set()
    for pattern in JS_PATTERNS:
        for m in pattern.finditer(text):
            found.add((m.start(1), m.group(1)))
    return [(text.count("\n", 0, pos) + 1, spec) for pos, spec in sorted(found)]


def python_imports(text):
    """Return (line, dots, dotted-module) tuples; `from . import x` yields module x with one dot."""
    text = PY_COMMENT.sub("", text)
    found = []
    for m in PY_IMPORT.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        for item in m.group(1).split(","):
            parts = item.split()
            if parts:
                found.append((line, 0, parts[0]))
    for m in PY_FROM.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        spec = m.group(1)
        dots = len(spec) - len(spec.lstrip("."))
        module = spec[dots:]
        if module:
            found.append((line, dots, module))
            continue
        names = m.group(2).strip().strip("()")
        for item in names.split(","):
            parts = item.split()
            if parts and parts[0] != "*":
                found.append((line, dots, parts[0]))
    return found


def resolve_js(root, rel, spec):
    if not spec.startswith("."):
        return spec
    path = posixpath.normpath(posixpath.join(posixpath.dirname(rel), spec))
    return resolve_path(root, path) or path


def resolve_python(root, source_dir, rel, dots, module):
    parts = module.split(".")
    if dots == 0:
        for base in ("", source_dir):
            found = resolve_path(root, posixpath.normpath(posixpath.join(base, *parts)))
            if found:
                return found
        return module
    base = posixpath.dirname(rel)
    for _ in range(dots - 1):
        base = posixpath.dirname(base)
    path = posixpath.normpath(posixpath.join(base, *parts))
    return resolve_path(root, path) or path


def file_imports(root, source_dir, rel, text):
    """Return (line, target) for every import in one file."""
    if rel.endswith(".py"):
        return [(line, resolve_python(root, source_dir, rel, dots, module))
                for line, dots, module in python_imports(text)]
    return [(line, resolve_js(root, rel, spec)) for line, spec in js_imports(text)]


def scan_files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            if name.endswith(SCAN_EXTS):
                yield Path(dirpath, name).relative_to(root).as_posix()


def write_baseline(path, violations):
    entries = sorted({(v["rule"], v["file"], v["target"]) for v in violations})
    data = {"version": 1, "violations": [{"rule": r, "file": f, "target": t} for r, f, t in entries]}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except OSError:
        die(f"cannot write baseline {path}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", help="rules file (default: $SDD_CONFIG, else <root>/.claude/sdd/config.json)")
    ap.add_argument("--root", default=".", help="repository root (default: current directory)")
    ap.add_argument("--baseline", help="baseline file (default: <root>/.claude/sdd/, or beside $SDD_CONFIG)")
    ap.add_argument("--write-baseline", action="store_true", help="record every current violation")
    ap.add_argument("--json", action="store_true", help="print a JSON report")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    env_config = None if args.config else os.environ.get("SDD_CONFIG")
    config_path = Path(args.config) if args.config else root / (env_config or DEFAULT_CONFIG)
    rules, source_dir = load_config(config_path)
    if not rules:
        if args.json:
            print(json.dumps({"violations": [], "fixed": [], "files": 0, "unreadable": 0}))
        else:
            print("NOTE: no boundaries configured")
        return 0
    default_baseline = (config_path.with_name(Path(DEFAULT_BASELINE).name) if env_config
                        else root / DEFAULT_BASELINE)
    baseline_path = Path(args.baseline) if args.baseline else default_baseline
    baseline = set() if args.write_baseline else load_baseline(baseline_path)

    files = unreadable = 0
    violations = []
    for rel in scan_files(root):
        files += 1
        try:
            text = (root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            unreadable += 1
            continue
        imports = file_imports(root, source_dir, rel, text)
        for rule in rules:
            if not matches_any(rule["from"], rel):
                continue
            for line, target in imports:
                if matches_any(rule["deny"], target):
                    violations.append({"rule": rule["name"], "file": rel, "line": line, "target": target,
                                       "message": rule["message"], "allowed": False})

    if args.write_baseline:
        write_baseline(baseline_path, violations)
        for v in violations:
            v["allowed"] = True
    current = {(v["rule"], v["file"], v["target"]) for v in violations}
    for v in violations:
        v["allowed"] = v["allowed"] or (v["rule"], v["file"], v["target"]) in baseline
    fixed = [{"rule": r, "file": f, "target": t} for r, f, t in sorted(baseline - current)]
    failing = sum(1 for v in violations if not v["allowed"])
    allowed = len(violations) - failing

    if args.json:
        print(json.dumps({"violations": violations, "fixed": fixed, "files": files, "unreadable": unreadable}))
    else:
        for v in violations:
            where = f"{v['file']}:{v['line']} imports {v['target']} ({v['rule']})"
            print(f"ALLOWED: {where}" if v["allowed"] else f"FAIL: {where}: {v['message']}")
        for entry in fixed:
            print(f"FIXED: {entry['file']} no longer imports {entry['target']} ({entry['rule']})")
        print(f"boundaries: {files} files, {failing} failing, {allowed} allowed, {len(fixed)} fixed, "
              f"{unreadable} unreadable")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
