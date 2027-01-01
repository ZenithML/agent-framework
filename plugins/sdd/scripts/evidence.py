#!/usr/bin/env python3
"""evidence: before/after evidence for refactors, migrations and productionization.

Harness-agnostic (python3 standard library only). Three subcommands:

  snapshot  run the project's configured commands from $SDD_CONFIG, else .claude/sdd/config.json, and record, for
            each, whether it passed and how long it took, plus the numbers a script can read
            from its output: test counts, line coverage, benchmark timings,
            any `METRIC name=value` lines, and the size of the given paths.
  compare   diff two snapshots, print a Markdown table, and exit 1 on any regression: a check
            that passed and now fails, more failing or fewer passing tests, coverage
            down beyond a tolerance, a slower benchmark, or a check that was
            measured before and is missing after.
  lint      run the repository's own linter on the parts the change touches and record the `lint` stage
            in the ledger. Problems that the merge base has too do not count. No linter: nothing happens.
  tests     run the tests that the change needs and record the `test` stage. With CI that tests pull requests
            only the affected tests run (affected.py picks them); otherwise the whole test command runs.
            A passing run is reused when only documentation changed since.

Usage:
  evidence.py snapshot --label <name> [--out DIR] [--config PATH] [--only test,lint,...]
                       [--paths P ...] [--metric-cmd CMD ...] [--bench-runs N]
                       [--timeout SECONDS] [--json] [--test-files FILE ...] [--touched REF]
  evidence.py lint [--base REF] [--config PATH] [--timeout SECONDS]
  evidence.py tests [--scope auto|affected|full] [--files F ...] [--base REF] [--config PATH]
                    [--again] [--no-record] [--timeout SECONDS]
  evidence.py compare BEFORE.json AFTER.json [--max-coverage-drop PTS]
                       [--max-bench-regression PCT] [--allow-fewer-tests]
                       [--lower-is-better NAME ...] [--higher-is-better NAME ...]
                       [--max-metric-regression PCT] [--md FILE] [--json]
Exit:  0 pass, 1 regression (compare), a check that could not run (snapshot) or new lint problems (lint),
       2 usage.

Checks: typecheck, lint, build, test, coverage, bench, verify (`commands.verify` runs the
change end to end). Commands come from `commands.<name>` in the config, else from
detect.py. `test` and `lint` run with CI=true, and no command gets input. A `{changed_files}` placeholder
is filled with --paths; without --paths that command is skipped and noted.
`commands.bench` runs --bench-runs times (default 5) and records the median wall time.
--metric-cmd runs an extra command only for the `METRIC` lines it prints (for example a count of
remaining uses of an old API); a failing --metric-cmd is a usage error, not evidence.
--test-files runs `commands.testOne` once for each file (its `{file}` is filled in) and records the
result per file under `test_files`. Without commands.testOne, each file runs with the runner of its test command
(pytest, unittest, Jest, Vitest, node --test, go test); a runner that cannot run one file is a usage error.
Without --only, nothing else runs.
--touched REF skips a type check that detect.py found in a subfolder when the change since REF has no file there.
A type check at the root and a configured one always run.
Snapshots land in --out (default .review/evidence) as <label>.json; a .review/ directory gets a
`.gitignore` of `*` so evidence is never committed by accident.
"""
import argparse
import datetime
import importlib.util
import json
import math
import os
import posixpath
import re
import shlex
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path



def sibling(name):
    """Another script of this folder, as a module."""
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


detect = sibling("detect")
affected = sibling("affected")
ledger = sibling("ledger")
VERSION = 1
CHECKS = ["typecheck", "lint", "build", "test", "coverage", "bench", "verify"]
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
METRIC = re.compile(r"^\s*METRIC\s+([A-Za-z0-9_.:-]+)\s*=\s*(-?\d+(?:\.\d+)?)", re.M)
SKIP_DIRS = {".git", "node_modules", "dist", "build", "__pycache__", ".venv", "venv", ".next",
             "coverage", ".review", "target", ".turbo"}
TAIL = 40


# ---------------------------------------------------------------- output parsers

def clean(text):
    return ANSI.sub("", text or "")


def parse_tests(out):
    """Passed/failed counts from common runners' summaries, or None."""
    out = clean(out)
    # Jest: "Tests:       1 failed, 10 passed, 11 total"; Vitest: "Tests  2 failed | 10 passed (12)"
    for line in reversed(out.splitlines()):
        if re.match(r"\s*Tests:?\s", line) and re.search(r"\d+ (passed|failed)", line):
            p = re.search(r"(\d+) passed", line)
            f = re.search(r"(\d+) failed", line)
            if p or f:
                return {"passed": int(p.group(1)) if p else 0, "failed": int(f.group(1)) if f else 0}
    # pytest: "==== 3 failed, 10 passed, 1 skipped in 0.52s ===="
    for line in reversed(out.splitlines()):
        if re.search(r"\b(passed|failed|error)s?\b.* in [\d.]+s", line):
            p = re.search(r"(\d+) passed", line)
            f = re.search(r"(\d+) failed", line)
            e = re.search(r"(\d+) errors?", line)
            return {"passed": int(p.group(1)) if p else 0,
                    "failed": (int(f.group(1)) if f else 0) + (int(e.group(1)) if e else 0)}
    # node --test / TAP: "# pass 10" "# fail 0"
    p = re.findall(r"^# pass (\d+)", out, re.M)
    if p:
        f = re.findall(r"^# fail (\d+)", out, re.M)
        return {"passed": int(p[-1]), "failed": int(f[-1]) if f else 0}
    # unittest: "Ran 12 tests in 0.01s" then "OK" or "FAILED (failures=1, errors=2)"
    ran = re.findall(r"^Ran (\d+) tests? in", out, re.M)
    if ran:
        total = int(ran[-1])
        bad = sum(int(n) for n in re.findall(r"(?:failures|errors)=(\d+)", out))
        return {"passed": total - bad, "failed": bad}
    # go test -v: count "--- PASS" / "--- FAIL"
    gp, gf = len(re.findall(r"^\s*--- PASS", out, re.M)), len(re.findall(r"^\s*--- FAIL", out, re.M))
    if gp or gf:
        return {"passed": gp, "failed": gf}
    return None


def coverage_from_files(root, since):
    """Line coverage % from a report written during this run, or None."""
    def fresh(p):
        return p.is_file() and p.stat().st_mtime >= since - 1
    p = root / "coverage" / "coverage-summary.json"          # istanbul / v8 json-summary
    if fresh(p):
        try:
            return float(json.loads(p.read_text(encoding="utf-8"))["total"]["lines"]["pct"])
        except (ValueError, KeyError, TypeError):
            pass
    p = root / "coverage.json"                                # coverage.py `coverage json`
    if fresh(p):
        try:
            return float(json.loads(p.read_text(encoding="utf-8"))["totals"]["percent_covered"])
        except (ValueError, KeyError, TypeError):
            pass
    for rel in ("coverage.xml", "coverage/cobertura-coverage.xml"):  # Cobertura
        p = root / rel
        if fresh(p):
            m = re.search(r'<coverage[^>]*\bline-rate="([\d.]+)"', p.read_text(encoding="utf-8", errors="replace"))
            if m:
                return round(float(m.group(1)) * 100, 2)
    return None


def coverage_from_output(out):
    out = clean(out)
    m = re.findall(r"^All files\s*\|\s*([\d.]+)\s*\|\s*[\d.]+\s*\|\s*[\d.]+\s*\|\s*([\d.]+)", out, re.M)
    if m:                                                     # istanbul text: % Lines is column 4
        return float(m[-1][1])
    m = re.findall(r"^TOTAL\s.*?(\d+(?:\.\d+)?)%\s*$", out, re.M)  # coverage.py report
    if m:
        return float(m[-1])
    m = re.findall(r"coverage: ([\d.]+)% of statements", out)  # go test -cover
    if m:
        return float(m[-1])
    return None


def metrics_from_output(out):
    return {name: float(v) for name, v in METRIC.findall(clean(out))}


def size_of(root, paths):
    files = lines = 0
    resolved_root = root.resolve()
    for rel in paths:
        base = (root / rel)
        items = [base] if base.is_file() else (p for p in base.rglob("*") if p.is_file())
        for p in items:
            try:
                parents = p.resolve().relative_to(resolved_root).parts[:-1]
            except (ValueError, OSError):  # outside the repository or unresolvable: not part of the area
                continue
            if any(part in SKIP_DIRS for part in parents):
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            files += 1
            lines += sum(1 for line in text.splitlines() if line.strip())
    return {"files": files, "lines": lines}


# ---------------------------------------------------------------- snapshot

def git(root, *args):
    try:
        return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def kill_tree(proc):
    """Kill the shell and everything it started, so that a child holding the output pipe cannot block the run."""
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)  # the shell runs in its own session (start_new_session)
        else:
            proc.kill()
    except OSError:
        pass


def run(cmd, root, timeout, ci=False):
    start = time.time()
    env = {**os.environ, "CI": "true"} if ci else None  # a test runner must not start to watch files
    proc = subprocess.Popen(cmd, shell=True, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", env=env,
                            start_new_session=os.name == "posix")
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        code, out = proc.returncode, (stdout or "") + "\n" + (stderr or "")
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        try:
            stdout, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:  # a process that left the group still holds the pipe
            stdout = ""
        code = 124
        out = clean(stdout) + f"\n[evidence] timed out after {timeout}s"
    except BaseException:  # Ctrl-C does not reach a process group of its own
        kill_tree(proc)
        raise
    return code, out, round(time.time() - start, 3), start


def leave_untouched(found, cfg, root, ref):
    """Take the type checks of subfolders without a changed file out of `found`. Returns those folders.
    When the change cannot be read, every check stays."""
    try:
        files, _ = detect.changed(detect.merge_base(ref, cfg, root), root)
    except detect.DetectError:
        return []
    parts = found.get("typecheck")
    if not parts:  # none found, or the config sets one
        return []
    out = [c for c in parts if c["dir"] and not any(detect.below(os.path.dirname(f), c["dir"]) for f in files)]
    found["typecheck"] = [c for c in parts if c not in out]
    return sorted(c["dir"] for c in out)


def snapshot(args):
    root = Path(args.root).resolve()
    cfg_path = root / (args.config or os.environ.get("SDD_CONFIG") or detect.DEFAULT_CONFIG)
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if args.config:
            print(f"cannot read {cfg_path}: no such file", file=sys.stderr)
            return 2
        cfg = {}
    except OSError as e:
        print(f"cannot read {cfg_path}: {e.strerror}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as e:
        print(f"{cfg_path} is not valid JSON: {e}", file=sys.stderr)
        return 2
    commands = dict(detect.section(cfg, "commands"))
    only = [c.strip() for c in args.only.split(",")] if args.only else [] if args.test_files else CHECKS
    unknown = [c for c in only if c not in CHECKS]
    if unknown:
        print(f"unknown check(s): {', '.join(unknown)}; choose from {', '.join(CHECKS)}", file=sys.stderr)
        return 2
    try:
        found, _ = detect.commands(root, cfg, [n for n in only if n in detect.NAMES and n not in commands])
    except detect.DetectError as e:
        print(e, file=sys.stderr)
        return 2
    untouched = leave_untouched(found, cfg, root, args.touched) if args.touched else []
    commands.update({name: detect.one_line(parts) for name, parts in found.items()})
    test_one = commands.get("testOne") or ""
    if args.test_files and test_one and "{file}" not in test_one:
        print("--test-files needs commands.testOne with a {file} placeholder", file=sys.stderr)
        return 2
    single = {}  # without commands.testOne: each file with the runner of its test command
    if args.test_files and not test_one:
        try:
            parts = detect.commands(root, cfg, ["test"])[0]["test"]
        except detect.DetectError as e:
            print(e, file=sys.stderr)
            return 2
        repo = detect.Repo(root)
        for given in args.test_files:
            name = os.path.normpath(given).replace(os.sep, "/")
            folder, cmd, why = affected.single_file(repo, parts, name)
            if cmd is None:
                print(f"--test-files cannot run {name}: {why}. Set commands.testOne with a {{file}} placeholder",
                      file=sys.stderr)
                return 2
            single[name] = (folder, cmd)

    snap = {"version": VERSION, "label": args.label,
            "created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "git": {"sha": git(root, "rev-parse", "HEAD"), "branch": git(root, "branch", "--show-current"),
                    "dirty": bool(git(root, "status", "--porcelain"))},
            "paths": args.paths, "commands": {}, "skipped": {}, "tests": None,
            "test_files": None, "coverage": None,
            "bench": None, "metrics": {}, "size": None}

    for name in only:
        cmd = commands.get(name)
        if name == "typecheck" and untouched:
            if not cmd:
                snap["skipped"][name] = f"the change does not touch {', '.join(untouched)}"
                continue
            snap["skipped"].update({f"{name} in {folder}": "the change does not touch it" for folder in untouched})
        if not cmd:
            snap["skipped"][name] = (
                "none in this repository" if name in detect.NAMES else f"commands.{name} is not configured")
            continue
        if "{changed_files}" in cmd:
            if not args.paths:
                snap["skipped"][name] = "needs --paths to fill {changed_files}"
                continue
            cmd = cmd.replace("{changed_files}", " ".join(shlex.quote(p) for p in args.paths))
        runs = args.bench_runs if name == "bench" else 1
        durations, code, out, started = [], 0, "", time.time()
        for i in range(runs):
            code, out, secs, start = run(cmd, root, args.timeout, ci=name in ("test", "lint"))
            if i == 0:
                started = start
            durations.append(secs)
            if code != 0:
                break
        snap["commands"][name] = {"cmd": cmd, "exit": code, "ok": code == 0,
                                  "seconds": durations[0] if runs == 1 else statistics.median(durations),
                                  "tail": "\n".join(clean(out).rstrip().splitlines()[-TAIL:])}
        snap["metrics"].update(metrics_from_output(out))
        if name == "test" or (name == "coverage" and snap["tests"] is None):
            snap["tests"] = parse_tests(out) or snap["tests"]
        if name == "coverage":
            found = coverage_from_files(root, started)
            snap["coverage"] = found if found is not None else coverage_from_output(out)
        if name == "bench" and code == 0:
            snap["bench"] = {"runs": durations, "median": statistics.median(durations)}
    for given in args.test_files:
        name = os.path.normpath(given).replace(os.sep, "/")
        if test_one:
            folder, cmd = root, test_one.replace("{file}", shlex.quote(name))
        else:
            folder, cmd = root / single[name][0], single[name][1]
        code, out, secs, _ = run(cmd, folder, args.timeout, ci=True)
        snap["test_files"] = snap["test_files"] or {}
        snap["test_files"][name] = {"cmd": cmd, "exit": code, "seconds": secs, "tests": parse_tests(out),
                                    "tail": "\n".join(clean(out).rstrip().splitlines()[-TAIL:])}
    for cmd in args.metric_cmd:
        code, out, _, _ = run(cmd, root, args.timeout)
        found = metrics_from_output(out)
        if code != 0 or not found:
            print(f"--metric-cmd failed or printed no METRIC line: {cmd}\n{clean(out)[-2000:]}", file=sys.stderr)
            return 2
        snap["metrics"].update(found)
    if "coverage" in snap["metrics"]:
        snap["coverage"] = snap["metrics"]["coverage"]
    if args.paths:
        snap["size"] = size_of(root, args.paths)

    out_dir = root / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    review = root / ".review"
    inside_review = review.resolve() in (out_dir.resolve(), *out_dir.resolve().parents)
    if inside_review and not (review / ".gitignore").exists():
        (review / ".gitignore").write_text("*\n", encoding="utf-8")
    target = out_dir / f"{args.label}.json"
    target.write_text(json.dumps(snap, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(snap, indent=2))
    else:
        print(f"[evidence] {args.label} at {snap['git']['sha'][:12] or 'no git'}"
              f"{' (dirty tree)' if snap['git']['dirty'] else ''} -> {target}")
        for name, c in snap["commands"].items():
            print(f"  {name}: {'pass' if c['ok'] else 'FAIL (exit %d)' % c['exit']} in {c['seconds']}s")
        for name, c in (snap["test_files"] or {}).items():
            print(f"  {name}: {'pass' if c['exit'] == 0 else 'FAIL (exit %d)' % c['exit']} in {c['seconds']}s")
        for name, why in snap["skipped"].items():
            print(f"  {name}: skipped, {why}")
    return 0


# ---------------------------------------------------------------- lint

FAILED_BEFORE = "the linter already failed before this change; nothing new"


def missing_program(code, out, command):
    """Whether the program behind a command is not installed here, as shells, make, Poetry, Bundler and Cargo say it."""
    if command["source"] == "config":  # a setting that names a missing program is wrong, not optional
        return False
    if code == 127 or (command["run"].startswith("make ") and re.search(r"^make.*\bError 127$", out, re.M)):
        return True
    return ((command["tool"] == "poetry" and "Command not found" in out)
            or (command["tool"] == "bundle" and code == 7)  # its gems are not installed
            or (command["run"].startswith("cargo clippy") and "is not installed for the toolchain" in out))


def problem_lines(out, roots, files, folder, moved):
    """{(file, problem): the lines as printed}. None when the output names no file.

    A line is a problem when it names a file of the repository, or starts with a position below one that does.
    Anything else, such as a total, is left out. Positions and column padding do not tell two problems apart.
    """
    current, previous, problems = "", "", {}
    for line in clean(out).splitlines():
        for root in roots:
            line = line.replace(root + os.sep, "")
        text, named = line.strip(), None
        for token in re.findall(r"[^\s:()'\"`,]+", text):
            name = os.path.normpath(token).replace(os.sep, "/")
            named = next((p for p in (name, os.path.normpath(os.path.join(folder, name)).replace(os.sep, "/"))
                          if p in files), None)
            if named:
                current = named
                break
        if named or (current and re.match(r"\d+:\d+\b", text)):
            problem = text.replace(token, "FILE") if named else text
            if text.startswith("-->"):  # Rust prints the message on the line above the place
                problem, text = f"{previous} {problem}", f"{previous} {text}"
            problem = " ".join(re.sub(r"\b\d+\b", "#", problem).split())
            problems.setdefault((moved.get(current, current), problem), []).append(
                text if named else f"{current}: {text}")
        previous = text
    return problems or None


def link_dependencies(root, tree, folders):
    """Make the installed packages of the repository visible in the base checkout, by links."""
    links = []
    for folder in {up for f in folders for up in detect.parents(f)}:
        for name in ("node_modules", ".venv", "venv"):
            source, link = root / folder / name, tree / folder / name
            if source.is_dir() and link.parent.is_dir() and not os.path.lexists(link):
                link.symlink_to(source.resolve(), target_is_directory=True)
                links.append(link)
    return links


def new_problems(command, code, out, base, root, timeout):
    """The problem lines that the merge base does not have, or None when the two runs cannot be compared."""
    if command["run"].startswith("make "):  # make exits 2 and names the linter's own exit code
        reports = code == 2 and re.search(r"^make.*\bError (1|101)$", out, re.M)
    else:
        reports = code == (101 if command["run"].startswith("cargo ") else 1)
    if base is None or not reports:  # any other code is a crash or a time-out, not a list of problems
        return None
    with tempfile.TemporaryDirectory() as temp:
        tree, links = Path(temp).resolve() / "base", []
        added = detect.git("-c", "core.hooksPath=/dev/null", "worktree", "add", "--detach", str(tree), base, cwd=root)
        if added is None:
            return None
        try:
            if not (tree / command["dir"]).is_dir():
                return None
            links = link_dependencies(root, tree, [command["dir"]])
            before_code, before, _, _ = run(command["run"], tree / command["dir"], timeout, ci=True)
        except OSError:
            return None
        finally:
            for link in links:
                try:
                    link.unlink()
                except OSError:
                    pass  # the linter removed it or put a real folder there
            detect.git("worktree", "remove", "--force", str(tree), cwd=root)
    if before_code != code:
        return None
    files = {n for ref in (base, "HEAD") for n in (detect.git("ls-tree", "-r", "-z", "--name-only", ref, cwd=root)
                                                 or "").split("\0")} | set(detect.Repo(root).files)
    moved = detect.moved(base, root)
    old = problem_lines(before, [str(tree)], files, command["dir"], moved)
    now = problem_lines(out, [str(root), str(root.resolve())], files, command["dir"], {})
    if old is None or now is None:
        return None
    new = []
    for key, lines in now.items():
        known = old.get(key, [])
        lines.sort(key=known.count)  # the ones that the base does not print word for word come first
        new += lines[:max(0, len(lines) - len(known))]
    return new


def nothing_to_lint(root, message):
    """Say it, and replace an earlier result of this change, which would otherwise stay in the pull request."""
    print(f"lint: {message}")
    try:
        entries = json.loads((root / ".review/ledger.json").read_text(encoding="utf-8")).get("entries", [])
    except (OSError, ValueError, AttributeError):
        return 0
    if any(isinstance(e, dict) and e.get("stage") == "lint" for e in entries):
        return record_lint(root, "--status", "skipped", "--reason", message)
    return 0


def record_lint(root, *result):
    """Write the result to the ledger. 0, or 2 when it could not be written."""
    return record_stage(root, "lint", *result)


def record_stage(root, stage, *result):
    """Write one stage's result to the ledger. 0, or 2 when it could not be written."""
    written = subprocess.run([sys.executable, str(Path(__file__).with_name("ledger.py")), "record", "--stage", stage,
                              *result], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if written.returncode != 0:
        print(written.stderr.strip() or "the ledger could not be written", file=sys.stderr)
        return 2
    return 0


def lint(args):
    root = detect.repo_root()
    if root is None:
        print("not inside a git repository", file=sys.stderr)
        return 2
    root = Path(root)
    try:
        cfg = detect.read_config(args.config)
        found, broken = detect.commands(root, cfg, ["lint"])
        found = found["lint"]
        try:
            base = detect.merge_base(args.base, cfg, root)
        except detect.DetectError:
            if args.base:
                raise
            base = None
        if found and base:
            found = detect.touched(found, detect.changed(base, root)[0])
            if not found:
                return nothing_to_lint(root, "the change touches no part that has a linter")
    except detect.DetectError as e:
        print(e, file=sys.stderr)
        return 2
    for name in broken:
        print(f"NOTE: {name} is not valid JSON and was ignored")
    if not found:
        return nothing_to_lint(root, "this repository has no linter")
    failed, skipped = [], []
    for command in found:
        where = f"{command['run']}" + (f" in {command['dir']}" if command["dir"] else "")
        tool = command["tool"]
        if tool and tool not in ("poetry", "bundle") and detect.installed(root, command["dir"], tool) is None:
            print(f"lint: {where}: {tool} is not installed here")
            skipped.append(f"{tool} is set up but not installed here")
            continue
        before = tree_state(root)
        code, out, secs, _ = run(command["run"], root / command["dir"], args.timeout, ci=True)
        edited = {name for name, _ in set(tree_state(root).items()) ^ set(before.items())}
        if edited:
            names = ", ".join(sorted(edited))
            print(f"FAIL lint: {where} changed files: {names}. Commit them, then run this again")
            failed.append("the linter changed files")
        elif code == 0:
            print(f"lint: {where}: pass in {secs}s")
        elif missing_program(code, out, command):
            print(f"lint: {where}: the linter is not installed here")
            skipped.append("the linter is set up but not installed here")
        else:
            new = new_problems(command, code, out, base, root, args.timeout)
            if new == []:
                print(f"lint: {where}: {FAILED_BEFORE}")
                skipped.append(FAILED_BEFORE)
                continue
            shown = "\n".join(new if new else clean(out).rstrip().splitlines()[-TAIL:])
            print(f"FAIL lint: {where} (exit {code})" + (", new problems:" if new else ":") + f"\n{shown}")
            failed.append(f"{command['run']} failed")
    if failed:
        result = ["--status", "failed", "--exit", "1", "--reason", "; ".join(dict.fromkeys(failed))]
    elif skipped:
        result = ["--status", "skipped", "--reason", "; ".join(dict.fromkeys(skipped))]
    else:
        result = ["--status", "ran", "--exit", "0"]
    return record_lint(root, *result) or (1 if failed else 0)


def tree_state(root):
    """{tracked file that differs from HEAD: its content's id}, to see what a command edited."""
    names = (detect.git("diff", "--name-only", "-z", "HEAD", "--", cwd=root) or "").split("\0")[:-1]
    return {n: detect.git("hash-object", "--", n, cwd=root) for n in names}


# ---------------------------------------------------------------- tests

TESTS_RECORD = ".review/evidence/tests.json"
MAX_PICKED = 200  # above this many test files the whole command runs: picking is not worth more


def read_record(root):
    try:
        return json.loads((root / TESTS_RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_record(root, state):
    out = root / TESTS_RECORD
    out.parent.mkdir(parents=True, exist_ok=True)
    if not (root / ".review/.gitignore").exists():
        (root / ".review/.gitignore").write_text("*\n", encoding="utf-8")
    out.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def reusable(prev, head, base, commands, mode, root, docs_root):
    """A passing run that still holds: same base and commands, a scope at least as wide, and HEAD is the same
    commit or only documentation changed since."""
    if not prev or prev.get("status") != "ran" or prev.get("base") != base or prev.get("commands") != commands:
        return False
    if mode == "full" and prev.get("scope") != "full":
        return False
    sha = prev.get("sha") or ""
    return sha == head or (bool(sha) and ledger.docs_only_change(sha, head, docs_root))


def settle(root, record, state, not_recorded, wf=None, hint=False, reused=None):
    """Record the stage when the tree is clean, keep the run for reuse, and print the line that says what ran."""
    if record:
        args = ["--status", state["status"], "--reason", state["reason"]]
        if state["exit"] is not None:
            args += ["--exit", str(state["exit"])]
        if record_stage(root, "test", *args):
            return 2
        write_record(root, state)
    shown = state["reason"].replace("affected: ", "affected, ", 1)
    if wf and "CI tests" in state["reason"]:
        shown += f" ({wf})"
    if reused:
        shown += f" (reused from {reused[:7]})"
    print(f"test: {shown}")
    if not record:
        print(f"test: not recorded: {not_recorded}")
    if hint:
        print("All tests: evidence.py tests --scope full")
    return 1 if state["status"] == "failed" else 0


def run_cmd(root, folder, cmd, timeout, none_ok=False):
    """Run one command of the test step in its folder and print its line.

    Returns (status, exit code). The status is ran, failed, or none: the runner found no test to run, which counts
    only when none_ok.
    """
    code, out, secs, _ = run(cmd, root / folder, timeout, ci=True)
    if none_ok and affected.reports_none(cmd, code, out, parse_tests(out)):
        status, verdict = "none", "no test ran"
    elif code != 0:
        status, verdict = "failed", f"FAIL (exit {code})"
    else:
        status, verdict = "ran", f"pass in {secs}s"
    print(f"  {cmd}: {verdict}")
    if status == "failed":
        print("\n".join(clean(out).rstrip().splitlines()[-TAIL:]))
    return status, code


def failed_reason(failures):
    """The first failing command, and how many more failed."""
    more = len(failures) - 1
    return f"{failures[0][0]} failed" + (f"; {more} more failed" if more else "")


def full_run(root, parts, args, state, record, not_recorded):
    """Every command of the test step, as it is. All of them run, so that one run shows every failure."""
    failures = []
    repo = detect.Repo(root)
    if all(affected.picks_itself(repo, part) for part in parts):
        state["reason"] = "affected: the test command picks its own tests"
    for part in parts:
        status, code = run_cmd(root, part["dir"], part["run"], args.timeout)
        if status == "failed":
            failures.append((part["run"], code))
    if failures:
        state.update(status="failed", reason=failed_reason(failures), exit=failures[0][1])
    return settle(root, record, state, not_recorded)


def count(files):
    return f"{len(files)} test file{'' if len(files) == 1 else 's'}"


def normal_file(name, root):
    if Path(name).is_absolute():
        name = os.path.relpath(name, root)
    return posixpath.normpath(name.replace(os.sep, "/"))


def remote_default(root):
    """The default branch of origin, as origin/HEAD names it, or None."""
    ref = git(root, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD").strip()
    return ref.replace("refs/remotes/origin/", "", 1) if ref.startswith("refs/remotes/origin/") else None


def tests(args):
    root = detect.repo_root()
    if root is None:
        print("not inside a git repository", file=sys.stderr)
        return 2
    root = Path(root)
    try:
        cfg = detect.read_config(args.config)
        found, broken = detect.commands(root, cfg, ["test"])
        base, base_error = None, None
        try:
            base = detect.merge_base(args.base, cfg, root)
        except detect.DetectError as e:
            if args.base:
                raise
            base_error = str(e)
    except detect.DetectError as e:
        print(e, file=sys.stderr)
        return 2
    for name in broken:
        print(f"NOTE: {name} is not valid JSON and was ignored")
    parts = found["test"]
    (root / ".review").mkdir(exist_ok=True)  # the ignore file first: the ledger's folder must not make the tree dirty
    if not (root / ".review/.gitignore").exists():
        (root / ".review/.gitignore").write_text("*\n", encoding="utf-8")
    dirty = bool(git(root, "status", "--porcelain").strip())
    head = git(root, "rev-parse", "HEAD").strip()
    not_recorded = ("the tree has uncommitted changes" if dirty else "--files was given" if args.files
                    else "--no-record was given" if args.no_record else "there is no commit" if not head else None)
    record = not_recorded is None
    if not parts:
        state = {"sha": head, "base": base, "scope": "full", "commands": [], "status": "skipped",
                 "reason": "no test command in this repository", "exit": None}
        return settle(root, record, state, not_recorded)
    test_one = detect.section(cfg, "commands").get("testOne") or ""
    glob = detect.section(cfg, "test").get("filePattern") or None
    docs_root = str(detect.section(cfg, "docs").get("root") or "docs").strip("/") or "docs"
    commands = [p["run"] for p in parts] + ([test_one] if test_one else [])
    repo = detect.Repo(root)
    branching = detect.section(cfg, "branching")
    configured = [n for n in (branching.get("devBranch"), branching.get("mainBranch")) if isinstance(n, str) and n]
    if args.base:
        names = [re.sub(r"^(refs/heads/|origin/)", "", args.base)]
    elif configured:
        names = [next((n for n in configured if detect.commit_sha(f"origin/{n}", root) or detect.commit_sha(n, root)),
                      configured[0])]  # the branch that merge_base compares with
    else:
        names = [remote_default(root)] if remote_default(root) else ["main", "master"]

    real, wf, mode, why = None, None, None, None
    if args.scope == "full":
        mode, why = "full", "all tests: requested with --scope full"
    elif base is None:
        mode, why = "full", f"all tests: {base_error}"
    else:
        try:
            real = list(dict.fromkeys(detect.changed(base, root)[0]))
        except detect.DetectError as e:
            mode, why = "full", f"all tests: {e}"
        if real is not None:
            wf = affected.ci_tests(repo, names, commands, real, docs_root)
            if wf or args.scope == "affected":
                mode = "affected"
            else:
                mode, why = "full", "all tests: no workflow here tests pull requests"
    # without CI the affected tests run, and a part with none runs its whole command (--files: always)
    fallback = mode == "affected" and (wf is None or bool(args.files))
    suffix = "CI tests the pull request" if wf else "nothing else tests this pull request"
    state = {"sha": head, "base": base, "scope": mode, "commands": commands, "status": "ran", "reason": why or "",
             "exit": 0}

    prev = read_record(root)
    if record and base and not args.again and reusable(prev, head, base, commands, mode, root, docs_root):
        state.update(reason=prev["reason"], scope=prev["scope"])
        return settle(root, True, state, None, wf, hint=mode == "affected", reused=prev.get("sha") or head)
    if real is not None and args.scope != "full":
        listed = [normal_file(f, root) for f in args.files] if args.files else real
        if not listed:
            state.update(reason="nothing changed", status="skipped", exit=None)
            return settle(root, record, state, not_recorded, wf, hint=mode == "affected")
        if all(ledger.is_doc(f, docs_root) for f in listed):
            state.update(reason="only documentation changed", status="skipped", exit=None)
            return settle(root, record, state, not_recorded, wf, hint=mode == "affected")
    if mode == "full":
        return full_run(root, parts, args, state, record, not_recorded)

    def code(names):
        return [f for f in names if not ledger.is_doc(f, docs_root)]

    explicit = {normal_file(f, root) for f in args.files or []}
    code_changed = code(listed)
    all_changed = list(dict.fromkeys([*code_changed, *code(real)]))
    picks = affected.pick(repo, code_changed, glob, docs_root)
    picked = sorted({t for ts in picks.values() for t in ts})
    if len(picked) > MAX_PICKED:
        state.update(scope="full", reason=f"all tests: more than {MAX_PICKED} test files are affected")
        return full_run(root, parts, args, state, record, not_recorded)
    if picked:
        print(f"picked {count(picked)}: " + ", ".join(picked[:10])
              + (f" and {len(picked) - 10} more" if len(picked) > 10 else ""))
    deps = affected.dependency_files(all_changed)
    if deps:
        print("files that can affect every test: " + ", ".join(deps))

    def followed(c, part):  # a changed JavaScript file under the part that the graph run follows
        return c in repo.have and c not in explicit and detect.below(c, part["dir"]) and \
            detect.LANGUAGES.get(posixpath.splitext(c)[1]) == "js"

    ran, notes, failures, files_run = [], [], [], set()

    def run_part(part, p):
        """Run the commands of one part. Whether a test ran or failed there."""
        seen = False
        for cmd, files in zip(p["runs"], p["covers"]):
            status, exit_code = run_cmd(root, part["dir"], cmd, args.timeout, none_ok=p["kind"] != "whole")
            seen = seen or status != "none"
            if status == "failed":
                failures.append((cmd, exit_code))
            elif status == "ran":
                files_run.update(files)
            elif files:
                notes.append(f"the runner found no test in {count(files)}")
        return seen

    served = {t for t in picked if any(detect.touched([p], [t]) for p in parts)}
    unserved = [t for t in picked if t not in served]  # such as a Python test behind a package.json script
    holders = [next((p for p in sorted(parts, key=lambda p: -len(p["dir"]))
                     if detect.below(posixpath.dirname(t), p["dir"])), None) for t in unserved]
    if None in holders:
        notes.append(f"no runner here for {count([t for t, h in zip(unserved, holders) if h is None])}")
    selected = [p for p in parts if p in holders or detect.touched([p], all_changed) or detect.touched([p], picked)]
    for part in selected or (parts if fallback else []):
        whole = affected.result("whole", [part["run"]])
        by_path = {t for c, ts in picks.items() if not followed(c, part) for t in ts}
        p = whole if part in holders else affected.plan(repo, part, picked, by_path, all_changed, base, test_one, glob)
        seen = run_part(part, p)
        if not seen and fallback:
            p, seen = whole, run_part(part, whole)
        if seen:
            ran.append(p)
            notes.append(p["note"])
        else:
            notes.append(f"no test covers {part['dir']}" if part["dir"] else p["note"] if p["kind"] == "none" else "")
    if failures:
        state.update(status="failed", reason=failed_reason(failures), exit=failures[0][1])
        return settle(root, record, state, not_recorded, wf, hint=True)
    items = [count(files_run)] if files_run else []
    if any(p["kind"] == "own" for p in ran):
        items.append("the test command picks its own tests")
    items += [f"the whole `{p['runs'][0]}`" for p in ran if p["kind"] == "whole"]
    items += [n for n in dict.fromkeys(notes) if n]
    if ran:
        state.update(reason="affected: " + ", ".join(items) + f"; {suffix}")
    else:
        state.update(status="skipped", exit=None,
                     reason=", ".join(["no test here covers the change", *items]) + f"; {suffix}")
    return settle(root, record, state, not_recorded, wf, hint=True)


# ---------------------------------------------------------------- compare

def fmt(v):
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def compare_snaps(before, after, opts):
    rows, problems = [], []

    def row(check, b, a, change, result):
        rows.append({"check": check, "before": fmt(b), "after": fmt(a), "change": change, "result": result})
        if result in ("regressed", "failing"):
            problems.append(f"{check}: {fmt(b)} -> {fmt(a)} ({result})")

    for name in CHECKS:
        b, a = before["commands"].get(name), after["commands"].get(name)
        if not b and not a:
            continue
        if b and not a:
            row(name, "pass" if b["ok"] else "fail", None, "not measured after", "regressed")
            continue
        if a and not b:
            row(name, None, "pass" if a["ok"] else "fail", "new check", "info" if a["ok"] else "regressed")
            continue
        result = "ok" if a["ok"] and b["ok"] else "improved" if a["ok"] else \
            "regressed" if b["ok"] else "failing"
        row(name, "pass" if b["ok"] else "fail", "pass" if a["ok"] else "fail", "", result)

    bt, at = before.get("tests"), after.get("tests")
    if bt and at:
        df = at["failed"] - bt["failed"]
        row("failing tests", bt["failed"], at["failed"], f"{df:+d}",
            "regressed" if df > 0 else "improved" if df < 0 else "failing" if at["failed"] else "ok")
        dp = at["passed"] - bt["passed"]
        row("passing tests", bt["passed"], at["passed"], f"{dp:+d}",
            "regressed" if dp < 0 and not opts.allow_fewer_tests else "improved" if dp > 0 else "ok")
    elif bt and not at:
        row("test counts", f"{bt['passed']} passed", None, "not readable after", "regressed")

    def pct_row(label, b, a, max_drop):
        if b is None and a is None:
            return
        if b is not None and a is None:
            row(label, b, a, "not measured after", "regressed")
            return
        if b is None:
            row(label, b, a, "new", "info")
            return
        d = round(a - b, 2)
        row(label, b, a, f"{d:+g} pts", "regressed" if d < -max_drop else "improved" if d > 0 else "ok")

    pct_row("line coverage %", before.get("coverage"), after.get("coverage"), opts.max_coverage_drop)

    bb, ab = before.get("bench"), after.get("bench")
    if bb and ab:
        pct = round(100 * (ab["median"] - bb["median"]) / bb["median"], 1) if bb["median"] else 0.0
        row("bench median s", bb["median"], ab["median"], f"{pct:+g}%",
            "regressed" if pct > opts.max_bench_regression else "improved" if pct < -opts.max_bench_regression else "ok")
    elif bb and not ab:
        row("bench median s", bb["median"], None, "not measured after", "regressed")

    bm, am = before.get("metrics", {}), after.get("metrics", {})
    for name in sorted(set(bm) | set(am)):
        if name == "coverage":
            continue
        b, a = bm.get(name), am.get(name)
        if b is None or a is None:
            gated = name in opts.lower_is_better or name in opts.higher_is_better
            row(name, b, a, "not measured after" if a is None else "new",
                "regressed" if a is None and gated else "info")
            continue
        pct = round(100 * (a - b) / abs(b), 1) if b else (0.0 if a == b else math.copysign(math.inf, a - b))
        result = "info"
        if name in opts.lower_is_better:
            result = "regressed" if pct > opts.max_metric_regression else "improved" if a < b else "ok"
        elif name in opts.higher_is_better:
            result = "regressed" if -pct > opts.max_metric_regression else "improved" if a > b else "ok"
        row(name, b, a, f"{a - b:+g}", result)
    for name in list(opts.lower_is_better) + list(opts.higher_is_better):
        if name not in bm and name not in am:
            problems.append(f"{name}: gated metric was not measured in either snapshot")

    bs, as_ = before.get("size"), after.get("size")
    if bs and as_:
        row("lines of code", bs["lines"], as_["lines"], f"{as_['lines'] - bs['lines']:+d}", "info")
        row("files", bs["files"], as_["files"], f"{as_['files'] - bs['files']:+d}", "info")

    notes = []
    for label, s in (("before", before), ("after", after)):
        if s.get("git", {}).get("dirty"):
            notes.append(f"The {label} snapshot was taken on a dirty tree.")
        for name, why in s.get("skipped", {}).items():
            notes.append(f"{label}: {name} skipped ({why}).")
    return rows, problems, notes


def markdown(before, after, rows, problems, notes):
    head = (f"Evidence: `{before['label']}` ({before['git']['sha'][:7] or 'n/a'}) vs "
            f"`{after['label']}` ({after['git']['sha'][:7] or 'n/a'})")
    out = [head, "", "| Check | Before | After | Change | Result |", "|---|---|---|---|---|"]
    out += [f"| {r['check']} | {r['before']} | {r['after']} | {r['change']} | {r['result']} |" for r in rows]
    out.append("")
    out.append("**Verdict:** " + ("regressed: " + "; ".join(problems) if problems else "no regressions"))
    if notes:
        out += [""] + [f"- {n}" for n in notes]
    return "\n".join(out) + "\n"


def compare(args):
    snaps = []
    for p in (args.before, args.after):
        try:
            s = json.loads(Path(p).read_text(encoding="utf-8"))
        except OSError as e:
            print(f"cannot read {p}: {e}", file=sys.stderr)
            return 2
        except json.JSONDecodeError as e:
            print(f"{p} is not valid JSON: {e}", file=sys.stderr)
            return 2
        if not isinstance(s, dict) or s.get("version") != VERSION or "commands" not in s:
            print(f"{p} is not an evidence snapshot (version {VERSION})", file=sys.stderr)
            return 2
        snaps.append(s)
    before, after = snaps
    rows, problems, notes = compare_snaps(before, after, args)
    md = markdown(before, after, rows, problems, notes)
    if args.md:
        Path(args.md).parent.mkdir(parents=True, exist_ok=True)
        Path(args.md).write_text(md, encoding="utf-8")
    if args.json:
        print(json.dumps({"rows": rows, "problems": problems, "notes": notes,
                          "verdict": "regressed" if problems else "pass"}, indent=2))
    else:
        print(md, end="")
    return 1 if problems else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("snapshot", help="run configured checks and record the evidence")
    s.add_argument("--label", required=True, help="e.g. baseline, wave-1, after")
    s.add_argument("--out", default=".review/evidence", help="directory, relative to --root")
    s.add_argument("--root", default=".", help="repository root (default: current directory)")
    s.add_argument("--config", help="relative to --root (default: $SDD_CONFIG, else .claude/sdd/config.json)")
    s.add_argument("--only", help="comma-separated subset of: " + ",".join(CHECKS))
    s.add_argument("--paths", nargs="*", default=[], help="area paths: fills {changed_files}, measures size")
    s.add_argument("--test-files", nargs="+", default=[], metavar="FILE",
                   help="run commands.testOne for each of these test files")
    s.add_argument("--metric-cmd", action="append", default=[], metavar="CMD",
                   help="extra command run only for its METRIC lines (repeatable)")
    s.add_argument("--bench-runs", type=int, default=5)
    s.add_argument("--timeout", type=int, default=1800, help="seconds per command run")
    s.add_argument("--json", action="store_true")
    s.add_argument("--touched", metavar="REF",
                   help="skip a type check found in a subfolder that the change since REF does not touch")

    p = sub.add_parser("lint", help="run the repository's own linter and record the result")
    p.add_argument("--base", help="the branch the change will merge into")
    p.add_argument("--config", help="default: $SDD_CONFIG, else .claude/sdd/config.json")
    p.add_argument("--timeout", type=int, default=1800, help="seconds per command run")

    t = sub.add_parser("tests", help="run the tests that the change needs and record the test stage")
    t.add_argument("--scope", choices=("auto", "affected", "full"), default="auto",
                   help="auto: affected when CI tests pull requests, else full (default)")
    t.add_argument("--files", nargs="+", metavar="F", help="the change is these files (repository-relative)")
    t.add_argument("--base", help="the branch the change will merge into")
    t.add_argument("--config", help="default: $SDD_CONFIG, else .claude/sdd/config.json")
    t.add_argument("--again", action="store_true", help="run even when the same passing run is recorded")
    t.add_argument("--no-record", action="store_true", help="do not write the ledger or the reuse record")
    t.add_argument("--timeout", type=int, default=1800, help="seconds per command run")

    c = sub.add_parser("compare", help="diff two snapshots; exit 1 on regression")
    c.add_argument("before")
    c.add_argument("after")
    c.add_argument("--max-coverage-drop", type=float, default=0.5, help="percentage points (default 0.5)")
    c.add_argument("--max-bench-regression", type=float, default=10.0, help="percent slower (default 10)")
    c.add_argument("--allow-fewer-tests", action="store_true",
                   help="do not fail when fewer tests pass (tests deliberately removed; say why in the PR)")
    c.add_argument("--lower-is-better", nargs="*", default=[], metavar="NAME")
    c.add_argument("--higher-is-better", nargs="*", default=[], metavar="NAME")
    c.add_argument("--max-metric-regression", type=float, default=5.0, help="percent (default 5)")
    c.add_argument("--md", help="also write the Markdown table to this file")
    c.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "snapshot":
        if args.bench_runs < 1:
            ap.error("--bench-runs must be at least 1")
        return snapshot(args)
    if args.cmd == "lint":
        return lint(args)
    if args.cmd == "tests":
        return tests(args)
    return compare(args)


if __name__ == "__main__":
    sys.exit(main())
