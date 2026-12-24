#!/usr/bin/env python3
"""escapes: traces fix commits to the commits whose lines they changed.

Harness-agnostic (python3 standard library only). For each `fix(...)` commit on the main line
within the window (--since days), its changed code lines (not test files, not documentation) are
blamed against the commit's first parent. Each distinct origin commit is listed with its
subject, PR number (from a trailing `(#N)`), age in days from the origin to the fix, and whether
the origin changed a file under <docs.root>/specs/. Origins older than --max-age days are left
out. Each fix gets tags: adds-test (it changed a test file), changes-spec (it changed a file under
docs.root) and no-check (neither). A fix that changes only test files or documentation is not an
escape. A root commit has no parent to blame and is skipped.

SDD_SPECS_DIR is ignored: only <docs.root>/specs/ is looked at. With specs outside the repository
they are never in a commit, so an origin's `spec` flag is always "no".

Contract: `adds-test` means the fix added or modified a test file (VI-5.3). The window keeps
fixes whose committer time is within --since days of now, judged per commit.
With --json, the JSON goes to stdout; the Markdown report is still written to --out.

The report goes to .review/codify/escapes.md (or --out). Config keys: docs.root (default docs),
test.filePattern (the test-file glob rule of gate-tests.py; default
`**/*.test.*, **/*.spec.*, **/*_test.*, **/test_*.py`) and branching.mainBranch (default main).
The config file is --config, else $SDD_CONFIG, else .claude/sdd/config.json; a missing file means every
default.

Usage: escapes.py [--since N] [--branch B] [--max-age D] [--json] [--out PATH] [--config PATH]
Exit:  0 traced (also with no fixes); 2 usage, not a git repository, unknown branch or
       unreadable config.
"""
import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_CONFIG = ".claude/sdd/config.json"
DEFAULT_OUT = ".review/codify/escapes.md"
DEFAULT_FILE_PATTERN = "**/*.test.*, **/*.spec.*, **/*_test.*, **/test_*.py"
DEFAULT_SINCE = 30
DEFAULT_MAX_AGE = 180
DAY = 86400
FIX = re.compile(r"^fix(\([^)]*\))?!?: ")
PR = re.compile(r"\(#(\d+)\)$")
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")
BLAME_HEADER = re.compile(r"^([0-9a-f]{40}) \d+ \d+")
C_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


class UsageError(Exception):
    pass


# ---------------------------------------------------------------- config and matcher

def load_config(path):
    """The config object, or {} when the file is absent (every key then has its default)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as e:
        raise UsageError(f"cannot read config {path}: {e}")
    try:
        config = json.loads(text)
    except json.JSONDecodeError as e:
        raise UsageError(f"config {path} is not valid JSON: {e}")
    if not isinstance(config, dict):
        raise UsageError(f"config {path} must be a JSON object")
    return config


def settings(config):
    docs = config.get("docs", {})
    branching = config.get("branching", {})
    test = config.get("test", {})
    for name, section in (("docs", docs), ("branching", branching), ("test", test)):
        if not isinstance(section, dict):
            raise UsageError(f"config key '{name}' must be an object")
    root = docs.get("root") or "docs"
    pattern = test.get("filePattern") or DEFAULT_FILE_PATTERN
    if not isinstance(root, str) or not isinstance(pattern, str):
        raise UsageError("docs.root and test.filePattern must be strings")
    main = branching.get("mainBranch") or "main"
    if not isinstance(main, str):
        raise UsageError("branching.mainBranch must be a string")
    return {
        "docs_root": root.strip().strip("/"),
        "test_globs": [g.strip() for g in pattern.split(",") if g.strip()],
        "main_branch": main,
    }


def matches_glob(path, glob):
    if fnmatch.fnmatchcase(path, glob):
        return True
    if glob.startswith("**/") and fnmatch.fnmatchcase(path, glob[3:]):
        return True
    return "/" not in glob and fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], glob)


def is_test(path, globs):
    """A test file matches a glob; a path under a __pycache__ directory never is."""
    return "__pycache__" not in path.split("/")[:-1] and any(matches_glob(path, g) for g in globs)


def is_doc(path, docs_root):
    return path.startswith(docs_root + "/") or ("/" not in path and path.endswith(".md"))


# ---------------------------------------------------------------- git

def run_git(*args):
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
    except OSError as e:
        raise UsageError(f"cannot run git: {e.strerror}")


def git(*args):
    r = run_git(*args)
    if r.returncode != 0:
        raise UsageError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def git_ok(*args):
    return run_git(*args).returncode == 0


def unquote_path(text):
    """A path as git writes it in ---/+++ headers: C-style quoted (octal bytes for non-ASCII)
    when it holds special characters, else as is."""
    if len(text) < 2 or not (text.startswith('"') and text.endswith('"')):
        return text
    body = text[1:-1]
    out = bytearray()
    i = 0
    while i < len(body):
        ch = body[i]
        if ch != "\\" or i + 1 >= len(body):
            out += ch.encode("utf-8")
            i += 1
            continue
        octal = body[i + 1:i + 4]
        if len(octal) == 3 and all(c in "01234567" for c in octal):
            out.append(int(octal, 8))
            i += 4
        elif body[i + 1] in C_ESCAPES:
            out.append(C_ESCAPES[body[i + 1]])
            i += 2
        else:
            out += ch.encode("utf-8")
            i += 1
    return out.decode("utf-8", errors="replace")


def check_repository(branch):
    if not git_ok("rev-parse", "--is-inside-work-tree"):
        raise UsageError("not inside a git work tree")
    if not git_ok("rev-parse", "--verify", "--quiet", f"{branch}^{{commit}}"):
        raise UsageError(f"branch {branch!r} does not exist")


def changed_files(parent, sha):
    out = git("diff", "-z", "--no-renames", "--name-only", parent, sha)
    return [name for name in out.split("\0") if name]


def changed_ranges(parent, sha, paths):
    """Old-side line ranges (start, count) per file, from the -U0 hunks of parent..sha."""
    out = git("diff", "--no-renames", "-U0", parent, sha, "--", *paths)
    ranges = {}
    path = None
    in_header = False
    for line in out.splitlines():
        if line.startswith("diff --git "):
            in_header, path = True, None
            continue
        if in_header:
            if line.startswith("--- "):
                old = unquote_path(line[4:].rstrip("\t"))
                if old == "/dev/null":
                    path = None
                else:
                    path = old[2:] if old.startswith("a/") else old
                continue
            if not line.startswith("@@"):
                continue
            in_header = False
        m = HUNK.match(line)
        if m and path is not None:
            count = int(m.group(2)) if m.group(2) is not None else 1
            if count > 0:
                ranges.setdefault(path, []).append((int(m.group(1)), count))
    return ranges


def blame_origins(parent, path, ranges):
    shas = []
    for start, count in ranges:
        out = git("blame", "--porcelain", "-L", f"{start},+{count}", parent, "--", path)
        for line in out.splitlines():
            m = BLAME_HEADER.match(line)
            if m and m.group(1) not in shas:
                shas.append(m.group(1))
    return shas


def origin_entry(sha, fix_time, max_age, docs_root):
    """The origin's record, or None when it is older than max_age days before the fix."""
    subject, when = git("log", "-1", "--format=%s%x00%ct", sha).rstrip("\n").split("\0")
    age = fix_time - int(when)
    if age > max_age * DAY:
        return None
    names = git("show", "-z", "--name-only", "--no-renames", "--format=", sha)
    spec = any(n.lstrip("\n").startswith(docs_root + "/specs/") for n in names.split("\0"))
    pr = PR.search(subject)
    return {
        "sha": sha,
        "subject": subject,
        "pr": int(pr.group(1)) if pr else None,
        "days": age // DAY,
        "spec": spec,
    }


# ---------------------------------------------------------------- tracing

def trace_fix(sha, parent, subject, fix_time, cfg, max_age):
    files = changed_files(parent, sha)
    tests = [f for f in files if is_test(f, cfg["test_globs"])]
    code = [f for f in files if not is_test(f, cfg["test_globs"])
            and not is_doc(f, cfg["docs_root"])]
    if not code:
        return None

    origins = []
    seen = set()
    ranges = changed_ranges(parent, sha, code)
    for path in code:
        for origin_sha in blame_origins(parent, path, ranges.get(path, [])):
            if origin_sha in seen:
                continue
            seen.add(origin_sha)
            entry = origin_entry(origin_sha, fix_time, max_age, cfg["docs_root"])
            if entry is not None:
                origins.append(entry)

    spec_change = any(f.startswith(cfg["docs_root"] + "/") for f in files)
    tags = []
    if tests:
        tags.append("adds-test")
    if spec_change:
        tags.append("changes-spec")
    if not tags:
        tags.append("no-check")
    return {"sha": sha, "subject": subject, "tags": tags, "origins": origins}


def fix_commits(branch, since):
    """Fix commits on the first-parent line whose committer time is inside the window. The
    history is walked whole and each commit is filtered on its own time: `git log --since`
    stops at the first older commit, which would hide recent fixes behind an old one."""
    cutoff = int(time.time()) - since * DAY
    out = git("log", "--first-parent", "--format=%H%x00%P%x00%s%x00%ct", branch)
    for line in out.splitlines():
        sha, parents, subject, when = line.split("\0")
        if int(when) >= cutoff and FIX.match(subject):
            yield sha, parents.split(), subject, int(when)


def summarize(escapes):
    return {
        "fixes": len(escapes),
        "with_origin": sum(1 for e in escapes if e["origins"]),
        "spec_origins": sum(1 for e in escapes if any(o["spec"] for o in e["origins"])),
    }


def summary_line(summary):
    return (f"{summary['fixes']} fixes; {summary['with_origin']} traced to an origin; "
            f"{summary['spec_origins']} traced to a change that had a spec")


def render_markdown(data):
    lines = [summary_line(data["summary"]), ""]
    if not data["escapes"]:
        lines += ["No fix commits to trace in this window.", ""]
    for e in data["escapes"]:
        lines += [f"## {e['subject']}", "",
                  f"- Commit: `{e['sha'][:7]}`",
                  f"- Tags: {', '.join(e['tags'])}", ""]
        if not e["origins"]:
            lines += ["No origin traced (the fix only adds lines, or its origins are older than "
                      "--max-age).", ""]
            continue
        lines += ["| Origin | Subject | PR | Days | Spec |", "|---|---|---|---|---|"]
        for o in e["origins"]:
            pr = f"#{o['pr']}" if o["pr"] is not None else ""
            subject = o["subject"].replace("|", "\\|")
            lines.append(f"| `{o['sha'][:7]}` | {subject} | {pr} | {o['days']} | "
                         f"{'yes' if o['spec'] else 'no'} |")
        lines.append("")
    return "\n".join(lines)


def run(args):
    if args.since < 0 or args.max_age < 0:
        raise UsageError("--since and --max-age must be zero or more days")
    config = load_config(args.config)
    cfg = settings(config)
    branch = args.branch or cfg["main_branch"]
    check_repository(branch)

    escapes = []
    for sha, parents, subject, fix_time in fix_commits(branch, args.since):
        if not parents:
            continue
        escape = trace_fix(sha, parents[0], subject, fix_time, cfg, args.max_age)
        if escape is not None:
            escapes.append(escape)

    data = {
        "version": 1,
        "branch": branch,
        "since": args.since,
        "escapes": escapes,
        "summary": summarize(escapes),
    }
    out = Path(args.out)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_markdown(data), encoding="utf-8")
    except OSError as e:
        raise UsageError(f"cannot write report {out}: {e.strerror}")

    if args.json:
        print(json.dumps(data, indent=2))
    else:
        print(summary_line(data["summary"]))
        print(f"report: {out}")
    return 0


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Trace fix commits to the commits whose lines they changed.")
    parser.add_argument("--since", type=int, default=DEFAULT_SINCE,
                        help=f"window in days (default {DEFAULT_SINCE})")
    parser.add_argument("--branch", help="branch to read (default branching.mainBranch, else main)")
    parser.add_argument("--max-age", type=int, default=DEFAULT_MAX_AGE,
                        help=f"drop origins older than this many days (default {DEFAULT_MAX_AGE})")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--out", default=DEFAULT_OUT,
                        help=f"report path (default {DEFAULT_OUT})")
    parser.add_argument("--config", default=os.environ.get("SDD_CONFIG") or DEFAULT_CONFIG,
                        help="config path (default: $SDD_CONFIG, else .claude/sdd/config.json)")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        return run(args)
    except UsageError as e:
        print(f"escapes: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
