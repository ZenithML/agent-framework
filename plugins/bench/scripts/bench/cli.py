"""sdd-bench command line: argparse, output lines and exit codes."""
import argparse
from pathlib import Path

from adapters import _common
from bench import registry, taskfmt

EXIT_OK = 0
EXIT_PROBLEMS = 1
EXIT_UNREADABLE = 2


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
    if not tasks:
        print("FAIL: no tasks")
    summary = f"Converted {len(tasks)} tasks"
    if skipped:
        summary += f" ({len(skipped)} skipped)"
    print(summary)

    counted = any(item.get("counts", True) for item in skipped)
    failed = bool(problems) or counted or not tasks
    return EXIT_PROBLEMS if failed else EXIT_OK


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
    return parser


def main(argv=None, adapters_dir=None):
    """Run the CLI. adapters_dir overrides the adapters folder (for tests)."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "check":
        return cmd_check(args.file)
    if args.command == "adapters":
        return cmd_adapters(adapters_dir)
    if args.command == "convert":
        return cmd_convert(args, adapters_dir)
    parser.error(f"unknown command: {args.command}")
