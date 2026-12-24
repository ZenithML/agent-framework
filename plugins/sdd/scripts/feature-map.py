#!/usr/bin/env python3
"""feature-map: check that a verify feature map is a well-formed table whose code paths exist.

Harness-agnostic (python3 standard library only). One subcommand:

  check  read the feature map as a Markdown table with the columns Feature, Reach, Drive, Code,
         and verify that every row's Code cell names at least one backticked repository path
         (comma-separated, each in backticks) and that each path exists. A path may be a file or
         a folder; glob characters (* ? [) are not paths and fail.

Usage:
  feature-map.py check [PATH] [--root DIR]

PATH defaults to `verify.featureMap` from $SDD_CONFIG (relative to <root>), else <root>/.claude/sdd/config.json, else
.claude/verify/feature-map.md. <root> defaults to the current directory.

Output: one `FAIL: ...` line per problem and exit 1. Otherwise `OK: <n> features` and exit 0.
Exit:   0 pass, 1 problems found, 2 usage.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

COLUMNS = ["Feature", "Reach", "Drive", "Code"]
DEFAULT_MAP = ".claude/verify/feature-map.md"
GLOB_CHARS = set("*?[")
BACKTICKED = re.compile(r"`([^`]*)`")
SEPARATOR = re.compile(r"^:?-+:?$")


def resolve_map(root, arg):
    """The map path relative to root: the PATH argument, else the config key, else the default."""
    if arg:
        return arg
    try:
        config = os.environ.get("SDD_CONFIG") or ".claude/sdd/config.json"
        data = json.loads((root / config).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    verify = data.get("verify") if isinstance(data, dict) else None
    value = verify.get("featureMap") if isinstance(verify, dict) else None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return DEFAULT_MAP


def split_cells(line):
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return [cell.strip() for cell in text.split("|")]


def table_rows(lines):
    """The first Markdown table as (line number, cells) pairs; the header is the first pair."""
    rows, started = [], False
    for number, line in enumerate(lines, 1):
        if line.strip().startswith("|"):
            rows.append((number, split_cells(line)))
            started = True
        elif started:
            break
    return rows


def check_map(root, rel, text):
    problems = []
    rows = table_rows(text.splitlines())
    if not rows:
        return [f"FAIL: {rel}: no table found (expected columns | Feature | Reach | Drive | Code |)"], 0
    header_number, header = rows[0]
    if header != COLUMNS:
        problems.append(f"FAIL: {rel}:{header_number} table columns must be "
                        f"| {' | '.join(COLUMNS)} |, found | {' | '.join(header)} |")
        return problems, 0
    data = [(n, cells) for n, cells in rows[1:]
            if not all(SEPARATOR.match(c) for c in cells)]
    for number, cells in data:
        name = cells[0] if cells else ""
        where = f'{rel}:{number} feature "{name}"'
        if len(cells) != len(COLUMNS):
            problems.append(f"FAIL: {where}: expected {len(COLUMNS)} cells, found {len(cells)}")
            continue
        empty = [column for column, cell in zip(COLUMNS, cells) if not cell]
        if empty:
            problems.append(f"FAIL: {where}: empty {', '.join(empty)} cell")
            continue
        paths = [p.strip() for p in BACKTICKED.findall(cells[3])]
        if not paths or not all(paths):
            problems.append(f"FAIL: {where}: Code has no backticked path")
            continue
        for path in paths:
            if GLOB_CHARS & set(path):
                problems.append(f'FAIL: {where}: Code path "{path}" is a glob, not a path')
            elif Path(path).is_absolute() or ".." in Path(path).parts:
                problems.append(f'FAIL: {where}: Code path "{path}" must be relative and inside the repository')
            elif not (root / path).exists():
                problems.append(f'FAIL: {where}: Code path "{path}" does not exist')
            else:
                try:
                    (root / path).resolve().relative_to(root.resolve())
                except (ValueError, OSError):  # a symlink that leads out of the repository
                    problems.append(f'FAIL: {where}: Code path "{path}" must be relative and inside the repository')
    return problems, len(data)


def cmd_check(args):
    root = Path(args.root).resolve()
    rel = resolve_map(root, args.path)
    path = root / rel
    if not path.is_file():
        print(f"FAIL: no feature map at {rel}")
        return 1
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"FAIL: cannot read feature map at {rel}: {exc}")
        return 1
    problems, count = check_map(root, rel, text)
    if problems:
        for line in problems:
            print(line)
        return 1
    print(f"OK: {count} features")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="feature-map.py",
        description="Check that a verify feature map is well formed and its code paths exist.")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="validate the feature map table and its Code paths")
    check.add_argument("path", nargs="?", help="feature map file (default: verify.featureMap, "
                                               "else .claude/verify/feature-map.md)")
    check.add_argument("--root", default=".", help="repository root (default: current directory)")
    args = parser.parse_args(argv)
    return cmd_check(args)


if __name__ == "__main__":
    sys.exit(main())
