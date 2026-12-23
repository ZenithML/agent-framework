"""jsonl adapter: a task@1 file passed through unchanged; format problems are reported, not fixed."""
from bench.taskfmt import Problem
from adapters import _common

NAME = "jsonl"
DESCRIPTION = "task@1 JSONL passed through unchanged; format problems are reported as FAIL"
PROBLEM_PREFIX = "FAIL"


def convert(path, options):
    tasks = []
    problems = []
    for entry in _common.load_instances(path):
        if entry.obj is None:
            problems.append(Problem(entry.pos, entry.ref, "line", "not a JSON object"))
            continue
        if entry.line:
            entry.obj["_line"] = entry.pos
        else:
            entry.obj["_task"] = entry.pos
        tasks.append(entry.obj)
    return {"tasks": tasks, "skipped": [], "problems": problems}
