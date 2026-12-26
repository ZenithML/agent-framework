#!/usr/bin/env python3
"""gate-tests: checks that the tests an agent adds are run, listed and known.

Harness-agnostic (python3 standard library only). Subcommands:

  ran     when test files were added, each one ran and passed on its own (--files, an evidence.py
          snapshot taken with --test-files), or the test count rose from the before snapshot to
          the after snapshot (passed + failed). Unparsed counts are UNKNOWN there.
  listed  every tracked test file is in test.suiteList (a file holding a JSON array of paths,
          or one path per line) unless a test.suiteExclude glob matches it.
  known   every failing test named with --failing has a valid entry in
          .claude/sdd/known-failures.json, and every entry is well formed and not expired
          (an entry is still valid on its `expires` day, in UTC).
  readonly  committed tests are not weakened after --tests-commit C: no file C added or modified
          loses or changes a line, is deleted or is renamed (old path) after C, and no line added
          after C to a test file is a skip marker (it.skip(, xit(, @pytest.mark.skip, ...).
          Lines added to a test file pass. --all-tests protects every test file that exists at C,
          not only the files of C. When several commits are given, a file that a later one of them
          changes is checked from that later commit on. A change such a commit itself makes to
          tests that were already there prints a NOTE line for a reviewer and does not fail.
          Changes that a merge brought in from branching.mainBranch (default main; its origin/
          copy counts too) are left out. An edit made in the merge commit itself is not.

Test file: a repo-relative path matching a glob of test.filePattern (comma-separated; default
`**/*.test.*, **/*.spec.*, **/*_test.*, **/test_*.py`; a path under a `__pycache__/` directory is
never a test file). A glob matches with fnmatch (`*` crosses
`/`); a leading `**/` also matches at the repository root; a glob with no `/` also matches the
basename. Run from the repository root. A non-empty SDD_CONFIG replaces the default config path.

Usage: gate-tests.py ran --files SNAPSHOT.json [--added FILE ...]
       gate-tests.py ran --before B.json --after A.json [--added FILE ...]
       gate-tests.py listed [--config PATH]        (default config: $SDD_CONFIG, else .claude/sdd/config.json)
       gate-tests.py known [--failing NAME ...] [--file PATH]
                                                   (default file: .claude/sdd/known-failures.json)
       gate-tests.py readonly --tests-commit C [--tests-commit C2 ...] [--all-tests] [--config PATH]
Exit:  0 pass, skipped or unknown; 1 gate failed; 2 usage or unreadable input.
"""
import argparse
import datetime
import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_CONFIG = ".claude/sdd/config.json"
DEFAULT_KNOWN = ".claude/sdd/known-failures.json"
DEFAULT_FILE_PATTERN = "**/*.test.*, **/*.spec.*, **/*_test.*, **/test_*.py"
KNOWN_FIELDS = ("test", "reason", "owner", "expires")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


class UsageError(Exception):
    pass


# ---------------------------------------------------------------- config and matcher

def load_config(path, explicit):
    """The config object. An absent default config means every key has its default; an absent
    config named with --config is a usage error."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        if explicit:
            raise UsageError(f"config {path} does not exist")
        return {}
    except OSError as e:
        raise UsageError(f"cannot read config {path}: {e.strerror}")
    try:
        config = json.loads(text)
    except json.JSONDecodeError as e:
        raise UsageError(f"config {path} is not valid JSON: {e}")
    if not isinstance(config, dict):
        raise UsageError(f"config {path} must be a JSON object")
    return config


def config_for(args):
    if args.config is None:
        return load_config(os.environ.get("SDD_CONFIG") or DEFAULT_CONFIG, explicit=False)
    return load_config(args.config, explicit=True)


def test_settings(config):
    section = config.get("test", {})
    if not isinstance(section, dict):
        raise UsageError("config key 'test' must be an object")
    pattern = section.get("filePattern") or DEFAULT_FILE_PATTERN
    if not isinstance(pattern, str):
        raise UsageError("test.filePattern must be a string")
    exclude = section.get("suiteExclude") or []
    if not isinstance(exclude, list) or not all(isinstance(g, str) for g in exclude):
        raise UsageError("test.suiteExclude must be an array of strings")
    suite = section.get("suiteList")
    if suite is not None and (not isinstance(suite, str) or not suite.strip()):
        raise UsageError("test.suiteList must be a non-empty string")
    return {
        "pattern": [g.strip() for g in pattern.split(",") if g.strip()],
        "exclude": [g.strip() for g in exclude if g.strip()],
        "suite_list": suite.strip() if suite else None,
    }


def matches_glob(path, glob):
    if fnmatch.fnmatchcase(path, glob):
        return True
    if glob.startswith("**/") and fnmatch.fnmatchcase(path, glob[3:]):
        return True
    return "/" not in glob and fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], glob)


def matches_any(path, globs):
    return any(matches_glob(path, g) for g in globs)


def is_test_file(path, patterns):
    return "__pycache__" not in path.split("/")[:-1] and matches_any(path, patterns)


def norm(path):
    path = path.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def git(*args):
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        raise UsageError(f"cannot run git: {e}")
    if r.returncode != 0:
        raise UsageError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


# ---------------------------------------------------------------- ran

def read_snapshot(path, which):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise UsageError(f"cannot read {which} snapshot {path}: {e.strerror}")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise UsageError(f"{which} snapshot {path} is not valid JSON: {e}")
    if not isinstance(data, dict):
        raise UsageError(f"{which} snapshot {path} must be a JSON object")
    return data


def total_tests(snapshot):
    """passed + failed from an evidence.py snapshot, or None when the counts were not parsed."""
    tests = snapshot.get("tests")
    if not isinstance(tests, dict):
        return None
    passed, failed = tests.get("passed"), tests.get("failed")
    if not isinstance(passed, int) or not isinstance(failed, int):
        return None
    return passed + failed


def files_result(args):
    """The exit code of `ran --files`: every added file has a passing run of its own."""
    runs = read_snapshot(args.files, "files").get("test_files")
    if args.added and not isinstance(runs, dict):
        raise UsageError(f"{args.files} has no test_files; take it with evidence.py snapshot --test-files")
    problems, notes = [], []
    for path in args.added:
        entry = runs.get(os.path.normpath(norm(path)).replace(os.sep, "/"))
        if not isinstance(entry, dict):
            problems.append(f"FAIL: {path} was not run")
        elif entry.get("exit") != 0:
            problems.append(f"FAIL: {path} did not pass (exit {entry.get('exit')})")
        elif total_tests(entry) == 0:
            problems.append(f"FAIL: {path} passed but no tests ran in it")
        elif total_tests(entry) is None:
            notes.append(f"NOTE: {path} passed, but its test count could not be read")
    if test_settings(config_for(args))["suite_list"] is None:
        notes.append("NOTE: test.suiteList is not set, so nothing shows that commands.test runs these files")
    for line in problems + notes:
        print(line)
    if problems:
        return 1
    print(f"OK: {len(args.added)} added test file(s) ran and passed")
    return 0


def cmd_ran(args):
    given = [args.files is not None, args.before is not None, args.after is not None]
    if given not in ([True, False, False], [False, True, True]) and not (args.added == [] and not any(given)):
        raise UsageError("ran needs --files, or both --before and --after")
    args.added = args.added or []
    before = after = None
    if args.before is not None:
        before = read_snapshot(args.before, "before")
        after = read_snapshot(args.after, "after")
    missing = [p for p in args.added if not Path(p).exists()]
    if missing:
        raise UsageError(f"--added file does not exist: {missing[0]}")
    if not args.added:
        print("OK: no test files added")
        return 0
    if args.files is not None:
        return files_result(args)
    b, a = total_tests(before), total_tests(after)
    if b is None or a is None:
        which = "before" if b is None else "after"
        print(f"UNKNOWN: {which} snapshot has no parsed test counts")
        return 0
    if a <= b:
        print(f"FAIL: {len(args.added)} test file(s) added but the test count did not rise "
              f"({b} -> {a}); is the new file run by commands.test?")
        return 1
    print(f"OK: test count rose ({b} -> {a}) with {len(args.added)} test file(s) added")
    return 0


# ---------------------------------------------------------------- listed

def read_suite_list(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise UsageError(f"cannot read test.suiteList {path}: {e.strerror}")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, list) and all(isinstance(p, str) for p in data):
        entries = data
    else:
        entries = [line for line in text.splitlines()
                   if line.strip() and not line.lstrip().startswith("#")]
    return {norm(p) for p in entries if norm(p)}


def cmd_listed(args):
    settings = test_settings(config_for(args))
    suite = settings["suite_list"]
    if suite is None:
        print("SKIP: test.suiteList is not set")
        return 0
    listed = read_suite_list(suite)
    tracked = [norm(p) for p in git("ls-files", "-z").split("\0") if p]
    unlisted = [p for p in tracked
                if is_test_file(p, settings["pattern"])
                and not matches_any(p, settings["exclude"])
                and p not in listed]
    for p in unlisted:
        print(f"FAIL: {p} is a test file that is not in test.suiteList ({suite}); "
              "list it there or match it with test.suiteExclude")
    if unlisted:
        return 1
    print("OK: every test file is in test.suiteList")
    return 0


# ---------------------------------------------------------------- known

def load_known(path):
    """The entries array, or None when the file is absent."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as e:
        raise UsageError(f"cannot read {path}: {e.strerror}")
    try:
        entries = json.loads(text)
    except json.JSONDecodeError as e:
        raise UsageError(f"{path} is not valid JSON: {e}")
    if not isinstance(entries, list):
        raise UsageError(f"{path} must be a JSON array")
    return entries


def entry_label(entry, index):
    test = entry.get("test") if isinstance(entry, dict) else None
    return f"'{test}'" if isinstance(test, str) and test else f"#{index}"


def entry_problem(entry, today):
    """Why an entry is not a valid known failure, or None when it is valid."""
    if not isinstance(entry, dict):
        return "is not an object"
    for field in KNOWN_FIELDS:
        value = entry.get(field)
        if not isinstance(value, str) or not value.strip():
            return f"has no {field}"
    expires = entry["expires"]
    if not DATE.fullmatch(expires):
        return f"expires {expires!r} is not YYYY-MM-DD"
    try:
        when = datetime.datetime.strptime(expires, "%Y-%m-%d").date()
    except ValueError:
        return f"expires {expires!r} is not a valid date"
    if when < today:
        return f"expired {expires}"
    return None


def cmd_known(args):
    entries = load_known(args.file)
    if entries is None:
        entries = []
    today = datetime.datetime.now(datetime.timezone.utc).date()
    failed = False
    valid = {}
    for index, entry in enumerate(entries, 1):
        problem = entry_problem(entry, today)
        if problem:
            print(f"FAIL: known-failures entry {entry_label(entry, index)} {problem}")
            failed = True
        else:
            valid.setdefault(entry["test"], entry)
    names = args.failing or []
    for name in names:
        entry = valid.get(name)
        if entry is None:
            print(f"FAIL: {name} is failing and has no valid known-failures entry")
            failed = True
        else:
            print(f"KNOWN: {name} (owner {entry['owner']}, expires {entry['expires']})")
    if not failed:
        if names:
            print("OK: every failing test is known")
        elif valid:
            print(f"OK: {len(valid)} valid known-failure entr{'y' if len(valid) == 1 else 'ies'}")
        else:
            print("OK: no known failures")
    return 1 if failed else 0


# ---------------------------------------------------------------- readonly

# A skip marker must start a token, so `sys.exit(` (an `xit(` suffix), `process.exit(` and
# `@IgnoreRest` are not markers.
SKIP_MARKERS = [
    (r"(?<![\w.])xit\(", "xit("),
    (r"(?<![\w])xdescribe\(", "xdescribe("),
    (r"(?<![\w])xtest\(", "xtest("),
    (r"\.skip\(", ".skip("),
    (r"@pytest\.mark\.skip", "@pytest.mark.skip"),
    (r"\bpytest\.skip\(", "pytest.skip("),
    (r"@unittest\.skip", "@unittest.skip"),
    (r"\.skipTest\(", ".skipTest("),
    (r"\bt\.Skip\(", "t.Skip("),
    (r"@Disabled\b", "@Disabled"),
    (r"@Ignore\b", "@Ignore"),
    (r"#\[ignore\]", "#[ignore]"),
]
SKIP_RES = [(re.compile(pattern), label) for pattern, label in SKIP_MARKERS]
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def short_sha(commit):
    return git("rev-parse", "--verify", "--short", f"{commit}^{{commit}}").strip()


def is_ancestor(commit, of="HEAD"):
    try:
        r = subprocess.run(["git", "merge-base", "--is-ancestor", commit, of], capture_output=True)
    except OSError as e:
        raise UsageError(f"cannot run git: {e}")
    return r.returncode == 0


def parse_name_status(text):
    """(status, old path, new path) rows from `git diff --name-status -z`."""
    tokens = text.split("\0")
    rows, i = [], 0
    while i < len(tokens) and tokens[i]:
        status = tokens[i]
        if status[0] in "RC":
            rows.append((status, norm(tokens[i + 1]), norm(tokens[i + 2])))
            i += 3
        else:
            rows.append((status, norm(tokens[i + 1]), norm(tokens[i + 1])))
            i += 2
    return rows


GIT_ESCAPES = {"a": "\a", "b": "\b", "t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r",
               '"': '"', "\\": "\\"}


def unquote_git_path(text):
    """A path as git prints it in a diff header. Names with special characters are C-style
    quoted, with octal escapes for each non-ASCII byte; decode them back to the real name."""
    if len(text) < 2 or not (text.startswith('"') and text.endswith('"')):
        return text
    body, out, i = text[1:-1], bytearray(), 0
    while i < len(body):
        if body[i] == "\\" and i + 1 < len(body):
            octal = body[i + 1:i + 4]
            if len(octal) == 3 and all(c in "01234567" for c in octal):
                out.append(int(octal, 8))
                i += 4
                continue
            out += GIT_ESCAPES.get(body[i + 1], body[i + 1]).encode("utf-8")
            i += 2
        else:
            out += body[i].encode("utf-8")
            i += 1
    return out.decode("utf-8", errors="replace")


def header_path(raw, prefix):
    """The path in a `---`/`+++` header (None for /dev/null), without the a/ or b/ prefix."""
    name = raw[:-1] if raw.endswith("\t") else raw  # git adds a tab after a name with a space
    name = unquote_git_path(name)
    if name == "/dev/null":
        return None
    return name[len(prefix):] if name.startswith(prefix) else name


def scan_patch(patch, is_test):
    """From a `git diff -U0` patch: the skip markers in added lines of test files, as
    (path, line number, label, line text), and the set of paths with at least one removed or
    changed line. Header lines are recognised only outside hunks, so an added line that begins
    with `++` or `--` is still read as content."""
    markers, removed = [], set()
    path = old_path = None
    in_hunk, line_no = False, 0
    for raw in patch.splitlines():
        if raw.startswith("diff --git "):
            path = old_path = None
            in_hunk = False
        elif not in_hunk and raw.startswith("--- "):
            old_path = header_path(raw[4:], "a/")
        elif not in_hunk and raw.startswith("+++ "):
            path = header_path(raw[4:], "b/")
        elif raw.startswith("@@"):
            hunk = HUNK.match(raw)
            in_hunk = hunk is not None
            line_no = int(hunk.group(1)) if hunk else 0
        elif in_hunk and raw.startswith("+"):
            if path is not None and is_test(path):
                text = raw[1:]
                for regex, label in SKIP_RES:
                    if regex.search(text):
                        markers.append((path, line_no, label, text.strip()))
                        break
            line_no += 1
        elif in_hunk and raw.startswith("-"):
            name = path if path is not None else old_path
            if name is not None:
                removed.add(name)
        elif in_hunk and raw.startswith(" "):
            line_no += 1
    return markers, removed


def commit_paths(commit, *options):
    """The paths a commit changed against its first parent (a merge commit lists none)."""
    return {norm(p) for p in git("diff-tree", "--no-commit-id", "-r", "--root", "--no-renames",
                                 "-z", "--name-only", *options, commit).split("\0") if p}


def main_refs(config):
    """The refs of the main branch that do not already hold HEAD. When HEAD is on main there is
    none, and every change counts as this branch's own."""
    section = config.get("branching")
    name = section.get("mainBranch") if isinstance(section, dict) else None
    name = name if isinstance(name, str) and name.strip() else "main"
    refs = []
    for ref in (f"refs/remotes/origin/{name}", f"refs/heads/{name}"):
        r = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], capture_output=True)
        if r.returncode == 0 and not is_ancestor("HEAD", ref):
            refs.append(ref)
    return refs


def blob(commit, path):
    """The content of a file at a commit as bytes, or None when it is not there."""
    r = subprocess.run(["git", "cat-file", "blob", f"{commit}:{path}"], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def clean_merge(ours, base, theirs):
    """What git makes of the three versions by itself, or None when they conflict."""
    if ours == base:
        return theirs
    if theirs == base:
        return ours
    if None in (ours, base, theirs):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        names = []
        for name, data in (("ours", ours), ("base", base), ("theirs", theirs)):
            Path(tmp, name).write_bytes(data)
            names.append(str(Path(tmp, name)))
        r = subprocess.run(["git", "merge-file", "-p", *names], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def merge_edits(merge, parents, is_test):
    """The test files whose content in a merge commit is not what the merge gives by itself."""
    first = parents[0]
    changed = {norm(p) for p in git("diff", "--name-only", "--no-renames", "-z", first, merge).split("\0") if p}
    changed = {p for p in changed if is_test(p)}
    if len(parents) != 2:
        return changed
    base = git("merge-base", first, parents[1]).split()[0]
    return {p for p in changed
            if blob(merge, p) != clean_merge(blob(first, p), blob(base, p), blob(parents[1], p))}


def own_edits(commit, refs, is_test):
    """(paths, markers) that this branch's own commits after `commit` account for: the files that
    lost a line, were deleted or were edited in a merge commit, and the added skip markers as
    (path, text). Commits of the main branch in `refs` are left out."""
    paths, markers = set(), set()
    for line in git("rev-list", "--parents", f"{commit}..HEAD", "--not", *refs).splitlines():
        own, *parents = line.split()
        if len(parents) > 1:
            paths |= merge_edits(own, parents, is_test)
            continue
        found, removed = scan_patch(git("diff-tree", "--no-commit-id", "-r", "--root", "-p", "-U0",
                                        "--no-renames", own), is_test)
        paths |= removed | commit_paths(own, "--diff-filter=D")
        markers |= {(path, text) for path, _, _, text in found}
    return paths, markers


def readonly_problems(commit, short, settings, all_tests, superseded, refs):
    """The violations after one tests commit, and the test files it protects. Files in
    `superseded` belong to a later tests commit, which is checked on its own."""
    def is_test(path):
        return is_test_file(path, settings["pattern"])

    protected = commit_paths(commit, "--diff-filter=AM")
    if all_tests:
        protected |= {norm(p) for p in git("ls-tree", "-r", "--name-only", "-z", commit).split("\0")
                      if p and is_test(norm(p))}
    protected -= superseded
    problems = []
    rows = parse_name_status(git("diff", "--name-status", "-M", "-z", commit, "HEAD"))
    markers, removed = scan_patch(git("diff", "-U0", "--no-renames", commit, "HEAD"), is_test)
    own = own_edits(commit, refs, is_test) if refs else None
    for status, old, new in rows:
        if old not in protected or (own is not None and old not in own[0]):
            continue
        if status == "D":
            problems.append(f"FAIL: {old} was deleted after the tests commit {short}")
        elif status[0] == "R":
            problems.append(f"FAIL: {old} was renamed to {new} after the tests commit {short}")
        elif status == "M" and old in removed:
            problems.append(f"FAIL: {old} was modified after the tests commit {short}"
                            " (a line was removed or changed)")
    for path, line_no, label, text in markers:
        mine = own is None or path in own[0] or (path, text) in own[1]
        if mine and path not in superseded:
            problems.append(f"FAIL: {path}:{line_no} adds a skip marker ({label}): {text}")
    return protected, problems


def tests_commit_notes(commit, short, settings):
    """What a tests commit itself did to tests that were already there, and the skip markers it
    added. Changing old tests can be right when behaviour changes, so a reviewer decides."""
    def is_test(path):
        return is_test_file(path, settings["pattern"])

    patch = git("diff-tree", "--no-commit-id", "-r", "--root", "-p", "-U0", "--no-renames", commit)
    markers, removed = scan_patch(patch, is_test)
    notes = [f"NOTE: the tests commit {short} itself removed or changed lines in {path}"
             for path in sorted(removed) if is_test(path)]
    notes += [f"NOTE: the tests commit {short} itself adds a skip marker ({label}) at {path}:{line_no}"
              for path, line_no, label, _ in markers]
    return notes


def cmd_readonly(args):
    config = config_for(args)
    settings = test_settings(config)
    commits = args.tests_commit
    for commit in commits:
        if not is_ancestor(commit):
            raise UsageError(f"tests commit {commit} is not an ancestor of HEAD (or is not a commit)")
    commits = list(dict.fromkeys(git("rev-parse", "--verify", f"{c}^{{commit}}").strip() for c in commits))
    shorts, unchanged, problems, notes = [], set(), [], []
    for commit in commits:
        short = short_sha(commit)
        shorts.append(short)
        superseded = set()
        for later in commits:
            if later != commit and is_ancestor(commit, later):
                superseded |= commit_paths(later)
        protected, found = readonly_problems(commit, short, settings, args.all_tests, superseded,
                                             main_refs(config))
        unchanged |= protected
        problems.extend(found)
        notes.extend(tests_commit_notes(commit, short, settings))
    for line in dict.fromkeys(notes + problems):
        print(line)
    if problems:
        return 1
    print(f"OK: {len(unchanged)} test files unchanged since {', '.join(shorts)}")
    return 0


# ---------------------------------------------------------------- entry point

def build_parser():
    ap = argparse.ArgumentParser(description="Check that added tests run, are listed and known.")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("ran", help="the test count rose when test files were added")
    p.add_argument("--files", help="evidence.py snapshot taken with --test-files")
    p.add_argument("--before", help="evidence.py snapshot taken before the change")
    p.add_argument("--after", help="evidence.py snapshot taken after the change")
    p.add_argument("--added", nargs="*", help="test files the change added")
    p.add_argument("--config", help="config file (default: $SDD_CONFIG, else .claude/sdd/config.json; the default may be absent)")
    p.set_defaults(func=cmd_ran)

    p = sub.add_parser("listed", help="every test file is in test.suiteList")
    p.add_argument("--config", help="config file (default: $SDD_CONFIG, else .claude/sdd/config.json; the default may be absent)")
    p.set_defaults(func=cmd_listed)

    p = sub.add_parser("known", help="failing tests have valid known-failure entries")
    p.add_argument("--failing", nargs="*", default=[], help="names of the failing tests")
    p.add_argument("--file", default=DEFAULT_KNOWN, help=f"known failures (default {DEFAULT_KNOWN})")
    p.set_defaults(func=cmd_known)

    p = sub.add_parser("readonly", help="committed tests are not weakened after their commit")
    p.add_argument("--tests-commit", required=True, dest="tests_commit", action="append",
                   help="a commit that added tests (repeat for each task)")
    p.add_argument("--all-tests", action="store_true",
                   help="protect every test file that exists at the tests commit")
    p.add_argument("--config", help="config file (default: $SDD_CONFIG, else .claude/sdd/config.json; the default may be absent)")
    p.set_defaults(func=cmd_readonly)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except UsageError as e:
        print(f"gate-tests: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
