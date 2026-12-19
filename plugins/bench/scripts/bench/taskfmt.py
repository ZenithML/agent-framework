"""The sdd-bench/task@1 format: field rules, problem reporting and JSONL I/O.

A task file is JSONL, one JSON object per line. Blank lines are ignored. Each object is checked
against the field table in order; every rule break is a Problem.
"""
import json
import re
from typing import NamedTuple, Optional

SCHEMA = "sdd-bench/task@1"
PROMPT_KINDS = ("feature", "issue", "doc-diff")
SIZES = ("small", "medium", "large")
REQUIRED = ("schema", "id", "source", "repo", "base_commit", "prompt", "prompt_kind", "env",
            "test_cmd", "hidden_tests", "reference_patch", "fail_to_pass", "pass_to_pass")
# Story 1 table order; problems for one task are reported in this order.
FIELDS = REQUIRED + ("language", "tags", "size", "created_at")
_RANK = {field: index for index, field in enumerate(FIELDS)}
_CREATED_AT = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?",
    re.ASCII)


class Problem(NamedTuple):
    """One rule break. pos is the source line (or 1-based list position); None for file-level."""
    pos: Optional[int]
    ref: Optional[str]
    field: Optional[str]
    reason: str


def _nonempty(value):
    return isinstance(value, str) and value.strip() != ""


def _is_diff(value):
    if not isinstance(value, str):
        return False
    lines = value.split("\n")
    return (any(line.startswith("--- ") for line in lines)
            and any(line.startswith("+++ ") for line in lines)
            and any(line.startswith("@@") for line in lines))


def _entries_nonempty(value):
    return isinstance(value, list) and all(_nonempty(entry) for entry in value)


def _rule(field, value):
    """Return the reason the value breaks the rule for field, or None when it is valid."""
    if field == "schema":
        return None if value == SCHEMA else f"must be exactly {SCHEMA}"
    if field in ("id", "repo", "base_commit", "prompt"):
        return None if _nonempty(value) else "must be a non-empty string"
    if field == "source":
        ok = (isinstance(value, dict) and _nonempty(value.get("adapter"))
              and _nonempty(value.get("dataset")))
        return None if ok else "must be an object with non-empty adapter and dataset"
    if field == "prompt_kind":
        return None if value in PROMPT_KINDS else "must be one of feature, issue, doc-diff"
    if field == "env":
        return _env_reason(value)
    if field == "test_cmd":
        ok = isinstance(value, str) and "{tests}" in value
        return None if ok else "must be a string containing {tests}"
    if field in ("hidden_tests", "reference_patch"):
        return None if _is_diff(value) else "must be a unified diff (needs ---, +++ and @@ lines)"
    if field == "fail_to_pass":
        if not isinstance(value, list):
            return "must be a list of strings"
        if not value:
            return "must have at least one entry"
        return None if _entries_nonempty(value) else "entries must be non-empty strings"
    if field == "pass_to_pass":
        if not isinstance(value, list):
            return "must be a list of strings"
        return None if _entries_nonempty(value) else "entries must be non-empty strings"
    if field == "language":
        return None if isinstance(value, str) else "must be a string"
    if field == "tags":
        ok = isinstance(value, list) and all(isinstance(tag, str) for tag in value)
        return None if ok else "must be a list of strings"
    if field == "size":
        return None if value in SIZES else "must be one of small, medium, large"
    if field == "created_at":
        ok = isinstance(value, str) and _CREATED_AT.fullmatch(value) is not None
        return None if ok else "must be an ISO 8601 date or date-time"
    return None


def _env_reason(value):
    if not isinstance(value, dict):
        return "must have exactly one form: image and workdir, or setup"
    keys = set(value)
    if keys == {"image", "workdir"}:
        ok = _nonempty(value["image"]) and _nonempty(value["workdir"])
        return None if ok else "image and workdir must be non-empty strings"
    if keys == {"setup"}:
        return None if _nonempty(value["setup"]) else "setup must be a non-empty string"
    return "must have exactly one form: image and workdir, or setup"


def usable_id(task):
    """The task's id when it is a non-empty string, else None."""
    ident = task.get("id")
    return ident if _nonempty(ident) else None


def check_task(task, ref=None, pos=None):
    """Return the Problems for one task object, in Story 1 table order."""
    if ref is None:
        ref = usable_id(task) or "task"
    problems = []
    for field in FIELDS:
        if field not in task:
            if field in REQUIRED:
                problems.append(Problem(pos, ref, field, "missing"))
            continue
        reason = _rule(field, task[field])
        if reason is not None:
            problems.append(Problem(pos, ref, field, reason))
    return problems


def check_tasks(tasks):
    """Check a list of task objects: every rule per task, plus duplicate ids across the list.

    A task's position is its "_line" key when set (JSONL readers, label "line N"), else its "_task"
    key (JSON array readers, label "task N" by original array position), else its 1-based position
    in tasks.
    """
    problems = []
    first_seen = {}
    for index, task in enumerate(tasks, 1):
        if "_line" in task:
            pos = task["_line"]
            label = f"line {pos}"
        elif "_task" in task:
            pos = task["_task"]
            label = f"task {pos}"
        else:
            pos = index
            label = f"task {pos}"
        ident = usable_id(task)
        found = check_task(task, ident if ident is not None else label, pos)
        if ident is not None:
            if ident in first_seen:
                found.append(Problem(pos, ident, "id",
                                     f"duplicate id, first used at {first_seen[ident]}"))
            else:
                first_seen[ident] = label
        found.sort(key=lambda problem: _RANK.get(problem.field, len(FIELDS)))
        problems.extend(found)
    return problems


def check_lines(path):
    """Read a JSONL task file. Return (tasks, problems).

    tasks are the JSON objects, each with a "_line" key. Problems are in file order. A file with no
    JSON object has one file-level problem with reason "no tasks" (ref None).
    Raises OSError or UnicodeError when the file cannot be read.
    """
    with open(path, encoding="utf-8-sig") as handle:
        text = handle.read()
    tasks = []
    line_problems = []
    for lineno, raw in enumerate(text.split("\n"), 1):
        if raw.strip() == "":
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            obj = None
        if not isinstance(obj, dict):
            line_problems.append(Problem(lineno, f"line {lineno}", "line", "not a JSON object"))
            continue
        obj["_line"] = lineno
        tasks.append(obj)
    problems = line_problems + check_tasks(tasks)
    problems.sort(key=lambda problem: (problem.pos, _RANK.get(problem.field, -1)))
    if not tasks:
        problems.append(Problem(None, None, None, "no tasks"))
    return tasks, problems


def dumps(value, **kwargs):
    """json.dumps that keeps non-ASCII text readable, but escapes a string UTF-8 cannot encode
    (a lone surrogate) so the output is still written."""
    text = json.dumps(value, ensure_ascii=False, **kwargs)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = json.dumps(value, ensure_ascii=True, **kwargs)
    return text


def write_tasks(path, tasks):
    """Write tasks as JSONL, one object per line, without the private "_line" and "_task" keys."""
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        for task in tasks:
            row = {key: value for key, value in task.items() if key not in ("_line", "_task")}
            handle.write(dumps(row) + "\n")
