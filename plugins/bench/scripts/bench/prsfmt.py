"""The sdd-bench/prs@1 file: load with first-problem reporting (Story 1 order) and atomic dump."""
import json
import os
import re
import tempfile

from bench import clock

SCHEMA = "sdd-bench/prs@1"
TOP_FIELDS = ("schema", "repo", "since", "collected_at", "prs")
ENTRY_FIELDS = ("number", "title", "body", "created_at", "merged_at", "commits", "additions",
                "deletions", "ci_failed_commits")
DATE_REASON = "must be a date-time with seconds and an offset"
REPO_REASON = "must be owner/name with letters, digits, '.', '_' or '-' on each side"
_REPO = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", re.ASCII)


class PrsError(Exception):
    """A file that cannot be read or breaks a rule. str(error) is the text after `error: `."""


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _top_reason(obj, field):
    if field not in obj:
        return "is required"
    value = obj[field]
    if field == "schema":
        return None if value == SCHEMA else f"must be exactly {SCHEMA}"
    if field == "repo":
        return None if isinstance(value, str) and _REPO.fullmatch(value) else REPO_REASON
    if field in ("since", "collected_at"):
        return None if clock.parse_datetime(value) is not None else DATE_REASON
    return None if isinstance(value, list) else "must be a list"


def _entry_reason(pr, field, seen):
    if field not in pr:
        return "is required"
    value = pr[field]
    if field == "number":
        if not _is_int(value) or value < 1:
            return "must be a positive integer"
        if value in seen:
            return f"duplicates prs[{seen[value]}].number"
        return None
    if field in ("title", "body"):
        return None if isinstance(value, str) else "must be a string"
    if field in ("created_at", "merged_at"):
        parsed = clock.parse_datetime(value)
        if parsed is None:
            return DATE_REASON
        if field == "merged_at" and parsed < clock.parse_datetime(pr["created_at"]):
            return "must not be before created_at"
        return None
    if field == "ci_failed_commits":
        if value is None:
            return None
        if _is_int(value) and 0 <= value <= pr["commits"]:
            return None
        return "must be null or an integer from 0 to commits"
    return None if _is_int(value) and value >= 0 else "must be a non-negative integer"


def _first_problem(obj):
    """Return (field path, reason) for the first rule break in Story 1 order, or None."""
    for field in TOP_FIELDS:
        reason = _top_reason(obj, field)
        if reason:
            return field, reason
    seen = {}
    for index, pr in enumerate(obj["prs"]):
        if not isinstance(pr, dict):
            return f"prs[{index}]", "must be an object"
        for field in ENTRY_FIELDS:
            reason = _entry_reason(pr, field, seen)
            if reason:
                return f"prs[{index}].{field}", reason
            if field == "number":
                seen[pr["number"]] = index
    return None


def load(path):
    """Return the parsed prs@1 object, or raise PrsError with the first problem found."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        raise PrsError(f"{path}: cannot be read: {exc.strerror or exc}") from None
    except UnicodeDecodeError:
        raise PrsError(f"{path}: is not valid UTF-8") from None
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PrsError(f"{path}: is not valid JSON: {exc.msg}") from None
    except ValueError as exc:  # e.g. an integer literal over sys.get_int_max_str_digits()
        raise PrsError(f"{path}: is not valid JSON: {exc}") from None
    except RecursionError:
        raise PrsError(f"{path}: is not valid JSON: nesting is too deep") from None
    if not isinstance(obj, dict):
        raise PrsError(f"{path}: top level must be a JSON object")
    problem = _first_problem(obj)
    if problem is not None:
        field, reason = problem
        raise PrsError(f"{path}: {field}: {reason}")
    return obj


def _umask():
    mask = os.umask(0)
    os.umask(mask)
    return mask


def stage_text(path, text):
    """Write text to a temporary file in path's folder (created when missing) and return its name;
    os.replace(temp, path) then publishes it. The caller removes the temp file when not publishing."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)  # as typed: "a/b/.." needs a/b to exist
    fd, temp = tempfile.mkstemp(dir=folder, prefix=".sdd-bench-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="backslashreplace") as handle:
            handle.write(text)
        # mkstemp creates 0600; give the file the mode a plain open() would have.
        os.chmod(temp, 0o666 & ~_umask())
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise
    return temp


def write_text(path, text):
    """Write text to path through a temporary file in the same folder, so a failure leaves an existing
    file unchanged; parent folders are created."""
    temp = stage_text(path, text)
    try:
        os.replace(temp, path)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise


def dump(path, obj):
    """Write obj as JSON with a final newline, replacing path atomically; parents are created."""
    write_text(path, json.dumps(obj, indent=2) + "\n")  # serialising fails before the file is touched
