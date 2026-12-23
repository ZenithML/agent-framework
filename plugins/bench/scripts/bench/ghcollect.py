"""Read the merged pull requests of one GitHub repository through `gh api` (sdd-bench retro collect)."""
import json
import subprocess

from bench import clock

PER_PAGE = 100
RED_CONCLUSIONS = ("failure", "timed_out")


class GhError(Exception):
    """str(error) is the text after `error: `."""


def gh_json(path):
    """Run `gh api <path>` and return the parsed JSON response."""
    try:
        proc = subprocess.run(["gh", "api", path], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=False)
    except FileNotFoundError:
        raise GhError("gh not found") from None
    if proc.returncode != 0:
        lines = [line.strip() for line in proc.stderr.splitlines() if line.strip()]
        detail = lines[0] if lines else f"exit {proc.returncode}"
        raise GhError(f"gh api {path}: {detail}")
    try:
        return json.loads(proc.stdout)
    except ValueError:
        raise GhError(f"gh api {path}: output is not JSON") from None


def _unexpected(path):
    return GhError(f"gh api {path}: unexpected response")


def _field(path, obj, key):
    if not isinstance(obj, dict) or key not in obj:
        raise _unexpected(path)
    return obj[key]


def _items(path, value):
    if not isinstance(value, list):
        raise _unexpected(path)
    return value


def _utc(path, text):
    parsed = clock.parse_datetime(text)
    if parsed is None:
        raise _unexpected(path)
    return clock.format_utc(parsed)


def _merged_numbers(owner, name, since_dt):
    """Numbers of the closed pull requests merged on or after since_dt, in list order."""
    numbers = []
    seen = set()
    page = 1
    while True:
        path = (f"repos/{owner}/{name}/pulls?state=closed&sort=updated&direction=desc"
                f"&per_page={PER_PAGE}&page={page}")
        entries = _items(path, gh_json(path))
        for entry in entries:
            merged = clock.parse_datetime(_field(path, entry, "merged_at"))
            number = _field(path, entry, "number")
            if merged is not None and merged >= since_dt and number not in seen:
                seen.add(number)
                numbers.append(number)
        if len(entries) < PER_PAGE:
            return numbers
        updated = [clock.parse_datetime(_field(path, entry, "updated_at")) for entry in entries]
        if all(when is not None and when < since_dt for when in updated):
            return numbers
        page += 1


def _pull(owner, name, number):
    path = f"repos/{owner}/{name}/pulls/{number}"
    pr = gh_json(path)
    body = _field(path, pr, "body")
    return {
        "number": number,
        "title": _field(path, pr, "title"),
        "body": "" if body is None else body,
        "created_at": _utc(path, _field(path, pr, "created_at")),
        "merged_at": _utc(path, _field(path, pr, "merged_at")),
        "commits": _field(path, pr, "commits"),
        "additions": _field(path, pr, "additions"),
        "deletions": _field(path, pr, "deletions"),
    }


def _commit_shas(owner, name, number):
    shas = []
    page = 1
    while True:
        path = f"repos/{owner}/{name}/pulls/{number}/commits?per_page={PER_PAGE}&page={page}"
        commits = _items(path, gh_json(path))
        shas.extend(_field(path, commit, "sha") for commit in commits)
        if len(commits) < PER_PAGE:
            return shas
        page += 1


def _commit_is_red(owner, name, sha):
    page = 1
    while True:
        path = f"repos/{owner}/{name}/commits/{sha}/check-runs?per_page={PER_PAGE}&page={page}"
        runs = _items(path, _field(path, gh_json(path), "check_runs"))
        if any(_field(path, run, "conclusion") in RED_CONCLUSIONS for run in runs):
            return True  # one red run is enough; later pages are not fetched
        if len(runs) < PER_PAGE:
            return False
        page += 1


def _red_commits(owner, name, number):
    return sum(1 for sha in _commit_shas(owner, name, number)
               if _commit_is_red(owner, name, sha))


def collect(repo, since_dt, ci=True):
    """The prs@1 entries of the pull requests of owner/name merged since since_dt, sorted by number."""
    owner, name = repo.split("/", 1)
    prs = []
    for number in _merged_numbers(owner, name, since_dt):
        pr = _pull(owner, name, number)
        # a push between the two requests can list more commits than the pull request reported
        pr["ci_failed_commits"] = min(_red_commits(owner, name, number), pr["commits"]) if ci else None
        prs.append(pr)
    return sorted(prs, key=lambda pr: pr["number"])
