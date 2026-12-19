"""sdd-bench command line: argparse, output lines and exit codes."""
import argparse

from bench import taskfmt

EXIT_OK = 0
EXIT_PROBLEMS = 1
EXIT_UNREADABLE = 2


def _render(problem):
    if problem.ref is None:
        return f"FAIL: {problem.reason}"
    return f"FAIL: {problem.ref}: {problem.field}: {problem.reason}"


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


def build_parser():
    parser = argparse.ArgumentParser(prog="sdd-bench", description="Benchmark task files.")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check a sdd-bench/task@1 JSONL file")
    check.add_argument("file")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "check":
        return cmd_check(args.file)
    parser.error(f"unknown command: {args.command}")
