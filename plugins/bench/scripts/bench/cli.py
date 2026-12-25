"""sdd-bench command line: argparse, output lines and exit codes."""
import argparse
import datetime as dt
import math
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from adapters import _common
from bench import (clock, curate, followups, gates, ghcollect, gitrepo, mine, prsfmt, registry, retro,
                   review, skilluse, taskfmt, testfiles, validate)

EXIT_OK = 0
EXIT_PROBLEMS = 1
EXIT_UNREADABLE = 2
EXIT_INTERRUPTED = 130
REPORT_SCHEMA = "sdd-bench/validate-report@1"


def _rank(field):
    return taskfmt.FIELDS.index(field) if field in taskfmt.FIELDS else len(taskfmt.FIELDS)


def _render(problem, prefix="FAIL"):
    if problem.ref is None:
        return f"{prefix}: {problem.reason}"
    if problem.field is None:
        return f"{prefix}: {problem.ref}: {problem.reason}"
    return f"{prefix}: {problem.ref}: {problem.field}: {problem.reason}"


def cmd_check(path):
    try:
        tasks, problems = taskfmt.check_lines(path)
    except OSError as exc:
        print(f"error: {path}: {exc.strerror or exc}")
        return EXIT_UNREADABLE
    except UnicodeError as exc:
        print(f"error: {path}: {exc}")
        return EXIT_UNREADABLE
    if problems:
        # every non-blank line is either a task object or a "line" problem
        non_blank = len(tasks) + sum(1 for p in problems if p.field == "line")
        for problem in problems:
            print(_render(problem))
        print(f"{len(problems)} problems in {non_blank} lines")
        return EXIT_PROBLEMS
    print(f"OK: {len(tasks)} tasks")
    return EXIT_OK


def cmd_adapters(adapters_dir=None):
    adapters, broken = registry.discover(adapters_dir)
    for adapter in adapters:
        print(f"{adapter.name}  {adapter.description}")
    for item in broken:
        print(f"{item.file}: broken: {item.reason}")
    return EXIT_OK


def cmd_convert(args, adapters_dir=None):
    adapters, _ = registry.discover(adapters_dir)
    adapter = registry.find(adapters, args.adapter)
    if adapter is None:
        known = ", ".join(a.name for a in adapters) or "none"
        print(f"error: unknown adapter: {args.adapter} (known: {known})")
        return EXIT_UNREADABLE
    try:
        env_map = _common.load_env_map(args.env_map) if args.env_map else {}
        result = adapter.convert(Path(args.input), {
            "env_map": env_map,
            "dataset": args.dataset,
            "test_cmd": args.test_cmd,
            "workdir": args.workdir,
        })
    except _common.InputError as exc:
        print(f"error: {exc}")
        return EXIT_UNREADABLE

    tasks = list(result.get("tasks", []))
    skipped = list(result.get("skipped", []))
    problems = list(result.get("problems", [])) + taskfmt.check_tasks(tasks)
    problems.sort(key=lambda p: (-1 if p.pos is None else p.pos, _rank(p.field)))

    try:
        taskfmt.write_tasks(args.output, tasks)
    except OSError as exc:
        print(f"error: {args.output}: {exc.strerror or exc}")
        return EXIT_UNREADABLE

    for item in skipped:
        print(f"SKIPPED: {item['ref']}: {item['reason']}")
    for problem in problems:
        print(_render(problem, adapter.problem_prefix))
    summary = f"Converted {len(tasks)} tasks"
    if skipped:
        summary += f" ({len(skipped)} skipped)"
    print(summary)

    counted = any(item.get("counts", True) for item in skipped)
    failed = bool(problems) or counted
    return EXIT_PROBLEMS if failed else EXIT_OK


def _writable_dir(path):
    return os.path.isdir(path) and os.access(path, os.W_OK | os.X_OK)


def _summary(verdicts):
    counts = {"valid": 0, "invalid": 0, "error": 0}
    for verdict in verdicts:
        counts[verdict.verdict] += 1
    return f"{counts['valid']} valid, {counts['invalid']} invalid, {counts['error']} errors"


def cmd_validate(args):
    if args.workdir is not None and not _writable_dir(args.workdir):
        print(f"error: --workdir {args.workdir}: not a writable directory")
        return EXIT_UNREADABLE
    try:
        tasks, problems = taskfmt.check_lines(args.file)
    except OSError as exc:
        print(f"error: {args.file}: {exc.strerror or exc}")
        return EXIT_UNREADABLE
    except UnicodeError as exc:
        print(f"error: {args.file}: {exc}")
        return EXIT_UNREADABLE
    if problems:
        for problem in problems:
            print(_render(problem))
        return EXIT_PROBLEMS

    by_id = {task["id"]: task for task in tasks}
    selected = list(dict.fromkeys(args.tasks)) or [task["id"] for task in tasks]
    unknown = [ident for ident in selected if ident not in by_id]
    if unknown:
        for ident in unknown:
            print(f"error: unknown task id: {ident}")
        return EXIT_UNREADABLE

    base_dir = os.path.dirname(os.path.abspath(args.file))
    if args.workdir is not None:
        root = os.path.abspath(args.workdir)
        owned_root = False
    else:
        root = tempfile.mkdtemp(prefix="sdd-bench-")
        owned_root = True

    verdicts = []
    interrupted = False
    try:
        for ident in selected:
            task = dict(by_id[ident], repo=validate.resolve_repo(by_id[ident]["repo"], base_dir))
            verdict = validate.run_task(task, root, args.timeout, args.keep)
            verdicts.append(verdict)
            for line in verdict.lines():
                print(line)
            if verdict.interrupted:
                interrupted = True
                break
    except KeyboardInterrupt:
        interrupted = True
    finally:
        if owned_root and not args.keep:
            if validate.finish_teardown(lambda: shutil.rmtree(root, ignore_errors=True)):
                interrupted = True

    print(_summary(verdicts))
    if args.report:
        report = {"schema": REPORT_SCHEMA, "tasks": [v.as_report() for v in verdicts]}
        try:
            with open(args.report, "w", encoding="utf-8") as handle:
                handle.write(taskfmt.dumps(report, indent=2) + "\n")
        except OSError as exc:
            print(f"error: {args.report}: {exc.strerror or exc}")
            return EXIT_UNREADABLE
    if interrupted:
        return EXIT_INTERRUPTED
    all_valid = bool(verdicts) and all(v.verdict == "valid" for v in verdicts)
    return EXIT_OK if all_valid else EXIT_PROBLEMS


def _followup_counts(clone, escapes, fix_window, prs, now):
    """(fixes, reverts) per pull request number: escapes.py in the clone, then the first-parent subjects."""
    followups.check_work_tree(clone)
    script = followups.find_escapes_script(escapes)
    oldest = min(clock.parse_datetime(pr["merged_at"]) for pr in prs)
    days = followups.escape_days(oldest, now)
    numbers = {pr["number"] for pr in prs}
    fixes = followups.followup_fixes(clone, script, days, fix_window, numbers)
    reverts = followups.reverts(clone, followups.branch_of(clone), numbers)
    return fixes, reverts


def cmd_retro_report(args):
    try:
        now = clock.now()
    except ValueError as exc:
        print(f"error: {exc}")
        return EXIT_UNREADABLE
    try:
        obj = prsfmt.load(args.file)
    except prsfmt.PrsError as exc:
        print(f"error: {exc}")
        return EXIT_UNREADABLE
    prs = obj["prs"]
    clone = args.clone is not None
    fixes = reverts = None
    try:
        if prs and clone:
            fixes, reverts = _followup_counts(args.clone, args.escapes, args.fix_window, prs, now)
    except followups.RetroError as exc:
        print(f"error: {exc.message}")
        return EXIT_UNREADABLE

    owner, name = obj["repo"].split("/")
    out = args.out or os.path.join("bench-results", f"retro-{owner}-{name}.md")
    meta = {"repo": obj["repo"], "since": obj["since"], "collected_at": obj["collected_at"],
            "fix_window": args.fix_window}
    rows = retro.rows(prs, fixes, reverts)
    try:
        prsfmt.write_text(out, retro.render_markdown(meta, rows, clone))
    except OSError as exc:
        print(f"error: {out}: {exc.strerror or exc}")
        return EXIT_UNREADABLE
    if args.json:
        try:
            prsfmt.dump(args.json, retro.render_json(meta, rows, clone))
        except OSError as exc:
            print(f"error: {args.json}: {exc.strerror or exc}")
            return EXIT_UNREADABLE
    print(f"Wrote {out}")
    return EXIT_OK


def cmd_retro_collect(args):
    try:
        now = clock.now()
    except ValueError as exc:
        print(f"error: {exc}")
        return EXIT_UNREADABLE
    try:
        since_dt = now - dt.timedelta(days=args.since)
        since_text, collected_text = clock.format_utc(since_dt), clock.format_utc(now)
    except OverflowError:
        print(f"error: --since {args.since}: the window is outside the dates 0001 to 9999")
        return EXIT_UNREADABLE
    try:
        prs = ghcollect.collect(args.repo, since_dt, ci=not args.no_ci)
    except ghcollect.GhError as exc:
        print(f"error: {exc}")
        return EXIT_UNREADABLE
    obj = {
        "schema": prsfmt.SCHEMA,
        "repo": args.repo,
        "since": since_text,
        "collected_at": collected_text,
        "prs": prs,
    }
    try:
        prsfmt.dump(args.out, obj)
    except OSError as exc:
        print(f"error: {args.out}: {exc.strerror or exc}")
        return EXIT_UNREADABLE
    print(f"Collected {len(prs)} merged pull requests from {args.repo}")
    return EXIT_OK


def _gate_fixes(args, clones, prs, now):
    """The later fixes of every repository that has a clone and a ship run in the rolling window.
    A failure of one clone is raised with its repository in front."""
    for repo, clone in clones.items():
        try:
            followups.check_work_tree(clone)
        except followups.RetroError:
            raise followups.RetroError(f"--clone {repo}: {clone}: not a git work tree") from None
    recent = [pr for pr in gates.in_window(prs, now, args.rolling) if pr["ship"]]
    fixes = []
    for repo, clone in clones.items():
        members = [pr for pr in recent if pr["repo"] == repo]
        if members:
            script = followups.find_escapes_script(args.escapes)
            try:
                fixes += gates.later_fixes(followups.work_tree_root(clone), script, members, now,
                                           args.fix_window)
            except followups.RetroError as exc:
                raise followups.RetroError(f"--clone {repo}: {exc.message}") from None
    return fixes


def cmd_retro_gates(args):
    if args.window > args.rolling:
        print(f"error: --window {args.window} must not be above --rolling {args.rolling}")
        return EXIT_UNREADABLE
    try:
        now = clock.now()
        now - dt.timedelta(days=args.rolling)
    except ValueError as exc:
        print(f"error: {exc}")
        return EXIT_UNREADABLE
    except OverflowError:
        print(f"error: --rolling {args.rolling}: the window is outside the dates 0001 to 9999")
        return EXIT_UNREADABLE
    try:
        files = [prsfmt.load(path) for path in args.files]
    except prsfmt.PrsError as exc:
        print(f"error: {exc}")
        return EXIT_UNREADABLE
    repos = [obj["repo"] for obj in files]
    for repo in repos:
        if repos.count(repo) > 1:
            print(f"error: two files for the repository {repo}")
            return EXIT_UNREADABLE
    clones = {}
    for repo, path in args.clone:
        if repo not in repos:
            print(f"error: --clone {repo}: no file is for this repository")
            return EXIT_UNREADABLE
        if repo in clones:
            print(f"error: --clone {repo}: given twice")
            return EXIT_UNREADABLE
        clones[repo] = path
    prs = gates.pull_requests(files)
    try:
        fixes = _gate_fixes(args, clones, prs, now)
    except followups.RetroError as exc:
        print(f"error: {exc.message}")
        return EXIT_UNREADABLE
    settings = {"window": args.window, "rolling": args.rolling, "min_runs": args.min_runs,
                "fix_window": args.fix_window}
    data = gates.build(files, prs, fixes, clones, now, settings)
    out = args.out or os.path.join("bench-results", "gates.md")
    outputs = [(out, gates.render_markdown(data))]
    if args.json:
        outputs.append((args.json, taskfmt.dumps(data, indent=2) + "\n"))
    try:
        _write_all(outputs)
    except _OutputError as exc:
        print(f"error: {exc.path}: {exc.reason}")
        return EXIT_UNREADABLE
    print(f"Wrote {out}")
    return EXIT_OK


def cmd_retro_skills(args):
    try:
        now = clock.now()
        start = now - dt.timedelta(days=args.since)
    except ValueError as exc:
        print(f"error: {exc}")
        return EXIT_UNREADABLE
    except OverflowError:
        print(f"error: --since {args.since}: the window is outside the dates 0001 to 9999")
        return EXIT_UNREADABLE
    for option, folders in (("--logs", args.logs), ("--skills", [args.skills])):
        for folder in folders:
            if not os.path.isdir(folder):
                print(f"error: {option} {folder}: not a folder")
                return EXIT_UNREADABLE
    try:
        names = skilluse.skill_names(args.skills)
        if not names:  # an empty table would read as "no skill is unused"
            print(f"error: --skills {args.skills}: no <name>/SKILL.md folders")
            return EXIT_UNREADABLE
        rows, log_files = skilluse.count(args.logs, names, start, now)
    except OSError as exc:
        print(f"error: {exc.filename}: {exc.strerror or exc}")
        return EXIT_UNREADABLE
    if not log_files:  # zeros would read as "nobody uses these skills"
        print(f"error: no session logs (*.jsonl) under {', '.join(args.logs)}")
        return EXIT_UNREADABLE
    if args.json:
        obj = {"schema": skilluse.SKILLS_SCHEMA, "since": clock.format_utc(start),
               "now": clock.format_utc(now), "log_files": log_files, "skills": rows}
        try:
            prsfmt.dump(args.json, obj)
        except OSError as exc:
            print(f"error: {args.json}: {exc.strerror or exc}")
            return EXIT_UNREADABLE
    print(f"Skill use in the last {args.since} days")
    print("| Skill | Uses | Sessions |\n|---|---|---|")
    for row in rows:
        print(f"| {row['name']} | {row['uses']} | {row['sessions']} |")
    print(f"Read {log_files} log files.")
    return EXIT_OK


class _OutputError(Exception):
    def __init__(self, path, exc):
        super().__init__(path)
        self.path = path
        self.reason = exc.strerror or str(exc)


def _write_all(outputs):
    """Write every (path, text) or none: each text goes to a temp file next to its target first, and
    only when all of those succeeded are they moved into place. Errors name the path as given."""
    for path, _ in outputs:
        if os.path.isdir(path):
            raise _OutputError(path, IsADirectoryError(21, "Is a directory"))
    staged = []
    try:
        for path, text in outputs:
            try:
                staged.append((prsfmt.stage_text(path, text), path))
            except OSError as exc:
                raise _OutputError(path, exc) from None
        for index, (temp, path) in enumerate(staged):
            try:
                os.replace(temp, path)
            except OSError as exc:
                raise _OutputError(path, exc) from None
            staged[index] = (None, path)
    finally:
        for temp, _ in staged:
            if temp is not None and os.path.exists(temp):
                os.unlink(temp)


def cmd_mine(args):
    try:
        obj = prsfmt.load(args.file)
        env_map = _common.load_env_map(args.env_map) if args.env_map else {}
        env, test_cmd = mine.resolve_env(args, env_map, obj["repo"])
        followups.check_work_tree(args.clone)
        root = followups.work_tree_root(args.clone)  # --clone may be a subfolder of the work tree
        branch = args.branch or followups.branch_of(root)
        git = gitrepo.Git(root)
        if not git.branch_exists(branch):
            raise mine.MineError(f"branch {branch} not found")
        patterns = testfiles.patterns(root, args.test_pattern)
        tasks, skipped, sources = mine.mine(obj["prs"], git, branch, patterns, obj["repo"],
                                            env, test_cmd, args.p2p)
    except (prsfmt.PrsError, _common.InputError) as exc:
        print(f"error: {exc}")
        return EXIT_UNREADABLE
    except (mine.MineError, followups.RetroError, gitrepo.GitError) as exc:
        print(f"error: {exc.message}")
        return EXIT_UNREADABLE
    outputs = [(args.out, "".join(taskfmt.dumps(task) + "\n" for task in tasks))]
    if args.review:
        outputs.append((args.review, review.render_sheet(obj["repo"], tasks, sources)))
    try:
        _write_all(outputs)
    except _OutputError as exc:
        print(f"error: {exc.path}: {exc.reason}")
        return EXIT_UNREADABLE
    for number, reason in skipped:
        print(f"SKIPPED: #{number}: {reason}")
    print(f"Mined {len(tasks)} candidate tasks ({len(skipped)} skipped)")
    return EXIT_OK


def cmd_curate(args):
    try:
        try:
            tasks, problems = taskfmt.check_lines(args.candidates)
        except OSError as exc:
            raise curate.CurateError(f"{args.candidates}: {exc.strerror or exc}") from None
        except UnicodeError as exc:
            raise curate.CurateError(f"{args.candidates}: {exc}") from None
        problems = [p for p in problems if p.ref is not None]  # drop the file-level "no tasks"
        if problems:
            for problem in problems:
                field = None if problem.field == "line" else problem.field  # "line N: line:" repeats itself
                parts = [part for part in (problem.ref, field, problem.reason) if part]
                print(f"error: {args.candidates}: " + ": ".join(parts))
            return EXIT_UNREADABLE
        sheet = review.parse_sheet(args.review, {task["id"] for task in tasks})
        report = curate.load_report(args.report)
    except (review.ReviewError, curate.CurateError) as exc:
        print(f"error: {exc}")
        return EXIT_UNREADABLE
    kept, lines = curate.curate(tasks, sheet, report)
    try:
        _write_all([(args.out, "".join(taskfmt.dumps(task) + "\n" for task in kept))])
    except _OutputError as exc:
        print(f"error: {exc.path}: {exc.reason}")
        return EXIT_UNREADABLE
    for line in lines:
        print(line)
    print(f"Curated {len(kept)} of {len(tasks)} candidates")
    return EXIT_OK


def _positive_int(text):
    if re.fullmatch(r"[0-9]+", text, re.ASCII) is None or int(text) < 1:
        raise argparse.ArgumentTypeError(f"must be a positive whole number of days: {text}")
    return int(text)


def _repo_arg(text):
    if re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", text, re.ASCII) is None:
        raise argparse.ArgumentTypeError(f"must be owner/name: {text}")
    return text


def _clone_arg(text):
    repo, equals, path = text.partition("=")
    if not equals or not path:
        raise argparse.ArgumentTypeError(f"must be owner/name=path: {text}")
    return _repo_arg(repo), path


def _timeout(text):
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text}") from None
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"must be a positive number of seconds: {text}")
    return value


def build_parser():
    parser = argparse.ArgumentParser(prog="sdd-bench", description="Benchmark task files.")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check a sdd-bench/task@1 JSONL file")
    check.add_argument("file")
    commands.add_parser("adapters", help="list the dataset adapters")
    convert = commands.add_parser("convert", help="convert a dataset to sdd-bench/task@1 JSONL")
    convert.add_argument("--adapter", required=True)
    convert.add_argument("--input", required=True)
    convert.add_argument("--output", required=True)
    convert.add_argument("--env-map")
    convert.add_argument("--dataset")
    convert.add_argument("--test-cmd")
    convert.add_argument("--workdir")
    validate_cmd = commands.add_parser("validate", help="run the conditions on each task")
    validate_cmd.add_argument("file")
    validate_cmd.add_argument("--task", action="append", default=[], dest="tasks")
    validate_cmd.add_argument("--workdir")
    validate_cmd.add_argument("--keep", action="store_true")
    validate_cmd.add_argument("--timeout", type=_timeout, default=1800)
    validate_cmd.add_argument("--report")
    retro = commands.add_parser("retro", help="merged-pull-request retro (slice 2)")
    retro_commands = retro.add_subparsers(dest="retro_command", required=True)
    retro_collect = retro_commands.add_parser("collect", help="read merged pull requests through gh")
    retro_collect.add_argument("--repo", required=True, type=_repo_arg)
    retro_collect.add_argument("--out", required=True)
    retro_collect.add_argument("--since", type=_positive_int, default=90)
    retro_collect.add_argument("--no-ci", action="store_true")
    retro_report = retro_commands.add_parser("report", help="report on a sdd-bench/prs@1 file")
    retro_report.add_argument("file")
    retro_report.add_argument("--clone")
    retro_report.add_argument("--escapes")
    retro_report.add_argument("--fix-window", type=_positive_int, default=14)
    retro_report.add_argument("--out")
    retro_report.add_argument("--json")
    retro_gates = retro_commands.add_parser("gates", help="what each ship gate cost and found")
    retro_gates.add_argument("files", nargs="+", metavar="file")
    retro_gates.add_argument("--clone", action="append", default=[], type=_clone_arg)
    retro_gates.add_argument("--window", type=_positive_int, default=14)
    retro_gates.add_argument("--rolling", type=_positive_int, default=28)
    retro_gates.add_argument("--min-runs", type=_positive_int, default=20)
    retro_gates.add_argument("--escapes")
    retro_gates.add_argument("--fix-window", type=_positive_int, default=14)
    retro_gates.add_argument("--out")
    retro_gates.add_argument("--json")
    retro_skills = retro_commands.add_parser("skills", help="count skill uses in session logs")
    retro_skills.add_argument("--logs", required=True, nargs="+", action="extend")
    retro_skills.add_argument("--skills", required=True)
    retro_skills.add_argument("--since", type=_positive_int, default=28)
    retro_skills.add_argument("--json")
    mine_cmd = commands.add_parser("mine", help="turn merged pull requests into candidate tasks")
    mine_cmd.add_argument("file")
    mine_cmd.add_argument("--clone", required=True)
    mine_cmd.add_argument("--out", required=True)
    mine_cmd.add_argument("--review")
    mine_cmd.add_argument("--test-cmd")
    mine_cmd.add_argument("--env-map")
    env_group = mine_cmd.add_mutually_exclusive_group()
    env_group.add_argument("--setup")
    env_group.add_argument("--image")
    mine_cmd.add_argument("--workdir")
    mine_cmd.add_argument("--branch")
    mine_cmd.add_argument("--test-pattern", action="append", default=[])
    mine_cmd.add_argument("--p2p", choices=["others", "none"], default="others")
    curate_cmd = commands.add_parser("curate", help="keep the approved, valid candidates")
    curate_cmd.add_argument("candidates")
    curate_cmd.add_argument("--review", required=True)
    curate_cmd.add_argument("--report", required=True)
    curate_cmd.add_argument("--out", required=True)
    return parser


def main(argv=None, adapters_dir=None):
    """Run the CLI. adapters_dir overrides the adapters folder (for tests)."""
    for stream in (sys.stdout, sys.stderr):
        # a lone surrogate in task text must not crash printing
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "mine":
        if (args.image is None) != (args.workdir is None):
            parser.error("--image and --workdir must be given together")
        return cmd_mine(args)
    if args.command == "curate":
        return cmd_curate(args)
    if args.command == "check":
        return cmd_check(args.file)
    if args.command == "adapters":
        return cmd_adapters(adapters_dir)
    if args.command == "convert":
        return cmd_convert(args, adapters_dir)
    if args.command == "validate":
        return cmd_validate(args)
    if args.command == "retro":
        if args.retro_command == "collect":
            return cmd_retro_collect(args)
        if args.retro_command == "gates":
            return cmd_retro_gates(args)
        if args.retro_command == "skills":
            return cmd_retro_skills(args)
        return cmd_retro_report(args)
    parser.error(f"unknown command: {args.command}")
