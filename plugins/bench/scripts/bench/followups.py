"""Follow-up fixes and reverts for bench retro (requirements Story 4).

Fixes come from the sdd plugin's escapes.py, run in the clone with its JSON output written to a
temporary folder outside the clone. Reverts come from the first-parent subjects of the branch.
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REVERT_START = 'Revert "'
TRAILING_PR = re.compile(r"\(#(\d+)\)$")
DEFAULT_BRANCH = "main"
DEFAULT_ESCAPES = Path(__file__).resolve().parents[3] / "sdd" / "scripts" / "escapes.py"


class RetroError(Exception):
    """A failure whose text is printed after `error: ` (the CLI exits 2)."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def _first_line(text):
    """The first non-blank line, stripped, or 'no error output' when there is none."""
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return "no error output"


def _is_pr_number(value):
    return isinstance(value, int) and not isinstance(value, bool)


def find_escapes_script(explicit, cwd=None):
    """The escapes.py to run: `explicit` (made absolute against `cwd`, else the caller's working
    directory) or the sdd plugin's copy beside this plugin."""
    if explicit is None:
        path, typed = DEFAULT_ESCAPES, str(DEFAULT_ESCAPES)
    else:
        typed = explicit
        path = Path(os.path.abspath(os.path.join(cwd or os.getcwd(), explicit)))
    if not path.is_file():
        raise RetroError(f"escapes.py not found at {typed}")
    return path


def check_work_tree(clone):
    """Raise RetroError unless `clone` is inside a git work tree."""
    result = subprocess.run(["git", "-C", clone, "rev-parse", "--is-inside-work-tree"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0 or result.stdout.strip() != "true":
        raise RetroError(f"--clone {clone}: not a git work tree")


def work_tree_root(clone):
    """The top folder of the work tree containing `clone` (a subfolder is resolved to it)."""
    result = subprocess.run(["git", "-C", clone, "rev-parse", "--show-toplevel"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0 or not result.stdout.strip():
        raise RetroError(f"--clone {clone}: not a git work tree")
    return result.stdout.rstrip("\n")


def branch_of(clone):
    """branching.mainBranch from the clone's .claude/sdd/config.json, else 'main'."""
    try:
        text = (Path(clone) / ".claude" / "sdd" / "config.json").read_text(encoding="utf-8")
        config = json.loads(text)
    except (OSError, UnicodeDecodeError, ValueError):
        return DEFAULT_BRANCH
    branching = config.get("branching") if isinstance(config, dict) else None
    main = branching.get("mainBranch") if isinstance(branching, dict) else None
    return main if isinstance(main, str) and main else DEFAULT_BRANCH


def escape_days(oldest_merged_at, now):
    """Whole days from the oldest merge to now, rounded up, plus one (the escapes window)."""
    delta = now - oldest_merged_at
    return -(-delta // dt.timedelta(days=1)) + 1


def escapes(clone, script, days, fix_window):
    """The "escapes" list of escapes.py --json, run in `clone`."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "escapes.md"
        argv = [sys.executable, str(script), "--json", "--since", str(days),
                "--max-age", str(fix_window), "--out", str(out)]
        result = subprocess.run(argv, cwd=clone, capture_output=True, text=True,
                                encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise RetroError(f"escapes.py failed (exit {result.returncode}): "
                         f"{_first_line(result.stderr)}")
    try:
        report = json.loads(result.stdout)
    except ValueError:
        report = None
    if not isinstance(report, dict) or not isinstance(report.get("escapes"), list):
        raise RetroError("escapes.py failed (exit 0): output is not its JSON report")

    return report["escapes"]


def origin_numbers(escape, numbers):
    """The distinct pull requests in `numbers` among the origins of one escape, in their order."""
    origins = escape.get("origins") if isinstance(escape, dict) else None
    if not isinstance(origins, list):
        return []
    distinct = []
    for origin in origins:
        pr = origin.get("pr") if isinstance(origin, dict) else None
        if _is_pr_number(pr) and pr in numbers and pr not in distinct:
            distinct.append(pr)
    return distinct


def followup_fixes(clone, script, days, fix_window, numbers):
    """Count, per pull request in `numbers`, the escapes whose origins it is (once per escape)."""
    counts = {}
    for escape in escapes(clone, script, days, fix_window):
        for pr in origin_numbers(escape, numbers):
            counts[pr] = counts.get(pr, 0) + 1
    return counts


def parse_revert(subject):
    """The pull request a revert subject counts against, or None.

    `Revert "feat: x (#12)" (#15)` gives 12: the quoted part is the text between the first and the
    last quote, and its trailing (#N) is the pull request reverted."""
    if not subject.startswith(REVERT_START):
        return None
    quoted = subject[len(REVERT_START):subject.rfind('"')]
    match = TRAILING_PR.search(quoted)
    return int(match.group(1)) if match else None


def reverts(clone, branch, numbers):
    """Count reverts per pull request in `numbers` from the branch's first-parent subjects."""
    result = subprocess.run(["git", "-C", clone, "-c", "log.showSignature=false", "log",
                             "--first-parent", "--format=%s", f"refs/heads/{branch}", "--"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise RetroError(f"git log failed (exit {result.returncode}): "
                         f"{_first_line(result.stderr)}")
    counts = {}
    for subject in result.stdout.split("\n"):  # not splitlines(): U+2028 and U+0085 are not line ends
        pr = parse_revert(subject)
        if pr is not None and pr in numbers:
            counts[pr] = counts.get(pr, 0) + 1
    return counts
