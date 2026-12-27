#!/usr/bin/env python3
"""evidence: before/after evidence for refactors, migrations and productionization.

Harness-agnostic (python3 standard library only). Three subcommands:

  snapshot  run the project's configured commands from $SDD_CONFIG, else .claude/sdd/config.json, and record, for
            each, whether it passed and how long it took, plus the numbers a script can read
            from its output: test counts, line coverage, mutation score, benchmark timings,
            any `METRIC name=value` lines, and the size of the given paths.
  compare   diff two snapshots, print a Markdown table, and exit 1 on any regression: a check
            that passed and now fails, more failing or fewer passing tests, coverage or
            mutation score down beyond a tolerance, a slower benchmark, or a check that was
            measured before and is missing after.
  lint      run the repository's own linter on the parts the change touches and record the `lint` stage
            in the ledger. Problems that the merge base has too do not count. No linter: nothing happens.

Usage:
  evidence.py snapshot --label <name> [--out DIR] [--config PATH] [--only test,lint,...]
                       [--paths P ...] [--metric-cmd CMD ...] [--bench-runs N]
                       [--timeout SECONDS] [--json] [--test-files FILE ...]
  evidence.py lint [--base REF] [--config PATH] [--timeout SECONDS]
  evidence.py compare BEFORE.json AFTER.json [--max-coverage-drop PTS] [--max-mutation-drop PTS]
                       [--max-bench-regression PCT] [--allow-fewer-tests]
                       [--lower-is-better NAME ...] [--higher-is-better NAME ...]
                       [--max-metric-regression PCT] [--md FILE] [--json]
Exit:  0 pass, 1 regression (compare), a check that could not run (snapshot) or new lint problems (lint),
       2 usage.

Checks: typecheck, lint, build, test, coverage, mutate, bench, verify (`commands.verify` runs the
change end to end). Commands come from `commands.<name>` in the config, else from
detect.py. `test` and `lint` run with CI=true, and no command gets input. A `{changed_files}` placeholder (used by
`commands.mutate`) is filled with --paths; without --paths that command is skipped and noted.
`commands.bench` runs --bench-runs times (default 5) and records the median wall time.
--metric-cmd runs an extra command only for the `METRIC` lines it prints (for example a count of
remaining uses of an old API); a failing --metric-cmd is a usage error, not evidence.
--test-files runs `commands.testOne` once for each file (its `{file}` is filled in) and records the
result per file under `test_files`. Without --only, nothing else runs.
Snapshots land in --out (default .review/evidence) as <label>.json; a .review/ directory gets a
`.gitignore` of `*` so evidence is never committed by accident.
"""
import argparse
import collections
import datetime
import importlib.util
import json
import math
import os
import re
import shlex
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
VERSION = 1
CHECKS = ["typecheck", "lint", "build", "test", "coverage", "mutate", "bench", "verify"]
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


def mutation_from_files(root, since):
    p = root / "reports" / "mutation" / "mutation.json"       # Stryker mutation-testing-report-schema
    if not (p.is_file() and p.stat().st_mtime >= since - 1):
        return None
    try:
        detected = valid = 0
        for f in json.loads(p.read_text(encoding="utf-8"))["files"].values():
            for m in f.get("mutants", []):
                s = m.get("status")
                if s in ("CompileError", "RuntimeError", "Ignored"):
                    continue
                valid += 1
                detected += s in ("Killed", "Timeout")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return round(100 * detected / valid, 2) if valid else None


def mutation_from_output(out):
    out = clean(out)
    m = re.findall(r"mutation score[^\d\n]*([\d.]+)", out, re.I)  # Stryker, mutmut wrappers, generic
    if m:
        return float(m[-1])
    m = re.findall(r"Killed \d+ \((\d+)%\)", out)                  # PIT
    if m:
        return float(m[-1])
    m = re.search(r"(\d+) missed, (\d+) caught", out)              # cargo-mutants
    if m:
        missed, caught = int(m.group(1)), int(m.group(2))
        return round(100 * caught / (missed + caught), 2) if missed + caught else None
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


def run(cmd, root, timeout, ci=False):
    start = time.time()
    env = {**os.environ, "CI": "true"} if ci else None  # a test runner must not start to watch files
    try:
        proc = subprocess.run(cmd, shell=True, cwd=root, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, env=env,
                              stdin=subprocess.DEVNULL)
        code, out = proc.returncode, (proc.stdout or "") + "\n" + (proc.stderr or "")
    except subprocess.TimeoutExpired as e:
        code = 124
        out = clean((e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or ""))
        out += f"\n[evidence] timed out after {timeout}s"
    return code, out, round(time.time() - start, 3), start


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
    commands.update({name: detect.one_line(parts) for name, parts in found.items()})
    test_one = commands.get("testOne") or ""
    if args.test_files and "{file}" not in test_one:
        print("--test-files needs commands.testOne with a {file} placeholder", file=sys.stderr)
        return 2

    snap = {"version": VERSION, "label": args.label,
            "created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "git": {"sha": git(root, "rev-parse", "HEAD"), "branch": git(root, "branch", "--show-current"),
                    "dirty": bool(git(root, "status", "--porcelain"))},
            "paths": args.paths, "commands": {}, "skipped": {}, "tests": None,
            "test_files": None, "coverage": None,
            "mutation": None, "bench": None, "metrics": {}, "size": None}

    for name in only:
        cmd = commands.get(name)
        if not cmd:
            snap["skipped"][name] = "none in this repository" if name in detect.NAMES else f"commands.{name} is not configured"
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
        if name == "mutate":
            found = mutation_from_files(root, started)
            snap["mutation"] = found if found is not None else mutation_from_output(out)
        if name == "bench" and code == 0:
            snap["bench"] = {"runs": durations, "median": statistics.median(durations)}
    for given in args.test_files:
        name = os.path.normpath(given).replace(os.sep, "/")
        cmd = test_one.replace("{file}", shlex.quote(name))
        code, out, secs, _ = run(cmd, root, args.timeout, ci=True)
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
    if "mutation_score" in snap["metrics"]:
        snap["mutation"] = snap["metrics"]["mutation_score"]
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
        if detect.git("-c", "core.hooksPath=/dev/null", "worktree", "add", "--detach", str(tree), base, cwd=root) is None:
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
    written = subprocess.run([sys.executable, str(Path(__file__).with_name("ledger.py")), "record", "--stage", "lint",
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
    pct_row("mutation score %", before.get("mutation"), after.get("mutation"), opts.max_mutation_drop)

    bb, ab = before.get("bench"), after.get("bench")
    if bb and ab:
        pct = round(100 * (ab["median"] - bb["median"]) / bb["median"], 1) if bb["median"] else 0.0
        row("bench median s", bb["median"], ab["median"], f"{pct:+g}%",
            "regressed" if pct > opts.max_bench_regression else "improved" if pct < -opts.max_bench_regression else "ok")
    elif bb and not ab:
        row("bench median s", bb["median"], None, "not measured after", "regressed")

    bm, am = before.get("metrics", {}), after.get("metrics", {})
    for name in sorted(set(bm) | set(am)):
        if name in ("coverage", "mutation_score"):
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

    p = sub.add_parser("lint", help="run the repository's own linter and record the result")
    p.add_argument("--base", help="the branch the change will merge into")
    p.add_argument("--config", help="default: $SDD_CONFIG, else .claude/sdd/config.json")
    p.add_argument("--timeout", type=int, default=1800, help="seconds per command run")

    c = sub.add_parser("compare", help="diff two snapshots; exit 1 on regression")
    c.add_argument("before")
    c.add_argument("after")
    c.add_argument("--max-coverage-drop", type=float, default=0.5, help="percentage points (default 0.5)")
    c.add_argument("--max-mutation-drop", type=float, default=1.0, help="percentage points (default 1.0)")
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
    return compare(args)


if __name__ == "__main__":
    sys.exit(main())
