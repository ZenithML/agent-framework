"""Test and doc file classification for bench mine (requirements Definitions).

The matching rule is gate-tests.py's: a glob matches when fnmatchcase matches the whole path, or
when it starts with `**/` and the rest matches the path, or when it has no `/` and matches the
file name. A path under a `__pycache__/` folder is never a test file.
"""
import fnmatch
import json
from pathlib import Path

DEFAULT_PATTERNS = ["**/*.test.*", "**/*.spec.*", "**/*_test.*", "**/test_*.py"]


def patterns(clone, explicit):
    """`explicit` (--test-pattern values) when given, else test.filePattern from the clone's
    .claude/sdd/config.json (comma-separated, trimmed, empty entries dropped), else the defaults."""
    if explicit:
        return list(explicit)
    try:
        text = (Path(clone) / ".claude" / "sdd" / "config.json").read_text(encoding="utf-8")
        config = json.loads(text)
    except (OSError, UnicodeDecodeError, ValueError):
        return list(DEFAULT_PATTERNS)
    section = config.get("test") if isinstance(config, dict) else None
    value = section.get("filePattern") if isinstance(section, dict) else None
    if not isinstance(value, str):
        return list(DEFAULT_PATTERNS)
    entries = [entry.strip() for entry in value.split(",")]
    entries = [entry for entry in entries if entry]
    return entries or list(DEFAULT_PATTERNS)


def matches_glob(path, glob):
    if fnmatch.fnmatchcase(path, glob):
        return True
    if glob.startswith("**/") and fnmatch.fnmatchcase(path, glob[3:]):
        return True
    return "/" not in glob and fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], glob)


def is_test(path, patterns):
    """True when `path` is a test file under `patterns`."""
    return "__pycache__" not in path.split("/")[:-1] and any(
        matches_glob(path, glob) for glob in patterns)


def is_doc(path, patterns):
    """True when `path` ends in .md and is not a test file."""
    return path.endswith(".md") and not is_test(path, patterns)
