"""Rows, group summaries and the Markdown and JSON reports of `sdd-bench retro report` (requirements
Story 5). Rounding is ROUND_HALF_UP; medians are taken on unrounded values and rounded afterwards."""
import re
from decimal import ROUND_HALF_UP, Context, Decimal

from bench import clock, ledger_group

RETRO_SCHEMA = "sdd-bench/retro@1"
GROUP_ORDER = ("sdd-strict", "sdd-standard", "sdd-fast", "sdd", "none", "ledger-unreadable")
UNKNOWN = "n/a"
OBSERVATIONAL = ("Observational: the groups did not get the same kind of work, so differences are not "
                 "caused by the workflow alone. Use the A/B runner for a fair comparison.")
CLONE_SENTENCE = ("Follow-up fixes and reverts count only pull requests whose squash commit subject "
                  "ends with (#N).")
NO_CLONE_SENTENCE = "Follow-up fixes and reverts need --clone."
NO_PRS_SENTENCE = "No merged pull requests in the window."
GROUP_HEADERS = ("Workflow", "PRs", "Median hours to merge", "PRs with red CI", "Median red commits",
                 "PRs with a follow-up fix", "Reverts", "Median lines changed")
PR_HEADERS = ("PR", "Workflow", "Hours to merge", "Red commits", "Follow-up fixes", "Reverts",
              "Lines changed", "Title")
_ONE_DP = Decimal("0.1")
_WIDE = Context(prec=5000)  # the default 28 digits cannot quantize a line count over 10**27
_NEWLINES = re.compile(r"\r\n|\r|\n")


def _round1(value):
    return value.quantize(_ONE_DP, rounding=ROUND_HALF_UP, context=_WIDE)


def median(values):
    """The median of Decimal values, or None when there are none."""
    ordered = sorted(values)
    if not ordered:
        return None
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def percent(part, whole):
    """part of whole as a whole number, rounded half up."""
    return int((Decimal(part) * 100 / Decimal(whole)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _hours(pr):
    seconds = (clock.parse_datetime(pr["merged_at"]) - clock.parse_datetime(pr["created_at"]))
    return Decimal(int(seconds.total_seconds())) / Decimal(3600)


def rows(prs, fixes=None, reverts=None):
    """One row per pull request, sorted by number. fixes and reverts map a number to its count, or are
    None without --clone (the values are then None)."""
    out = []
    for pr in sorted(prs, key=lambda item: item["number"]):
        number = pr["number"]
        out.append({
            "number": number,
            "title": pr["title"],
            "group": ledger_group.classify(pr["body"]),
            "hours": _hours(pr),
            "red_commits": pr["ci_failed_commits"],
            "followup_fixes": None if fixes is None else fixes.get(number, 0),
            "reverts": None if reverts is None else reverts.get(number, 0),
            "lines_changed": pr["additions"] + pr["deletions"],
        })
    return out


def summarize(all_rows):
    """One summary per group that has a pull request, in table order (keys as in the JSON report)."""
    summaries = []
    for group in GROUP_ORDER:
        members = [row for row in all_rows if row["group"] == group]
        if not members:
            continue
        known = [row["red_commits"] for row in members if row["red_commits"] is not None]
        with_fix_data = members[0]["followup_fixes"] is not None
        summaries.append({
            "group": group,
            "prs": len(members),
            "median_hours_to_merge": median([row["hours"] for row in members]),
            "prs_with_red_ci": (sum(1 for value in known if value >= 1) if known else None),
            "prs_with_red_ci_known": len(known),
            "median_red_commits": median([Decimal(value) for value in known]),
            "prs_with_followup_fix": (
                sum(1 for row in members if row["followup_fixes"] >= 1) if with_fix_data else None),
            "reverts": sum(row["reverts"] for row in members) if with_fix_data else None,
            "median_lines_changed": median([Decimal(row["lines_changed"]) for row in members]),
        })
    return summaries


def _one_dp(value):
    """A Decimal rounded to one decimal, as a string, or n/a when unknown."""
    return UNKNOWN if value is None else str(_round1(value))


def _count(value):
    return UNKNOWN if value is None else str(value)


def _share(count, whole):
    return f"{count} ({percent(count, whole)}%)"


def _title_cell(title):
    return _NEWLINES.sub(" ", title).replace("|", "\\|")


def _table(headers, body):
    lines = [f"| {' | '.join(headers)} |", "|" + "---|" * len(headers)]
    lines += [f"| {' | '.join(cells)} |" for cells in body]
    return lines


def _group_cells(summary):
    prs = summary["prs"]
    known = summary["prs_with_red_ci_known"]
    red = UNKNOWN if known == 0 else _share(summary["prs_with_red_ci"], known)
    fixes = (UNKNOWN if summary["prs_with_followup_fix"] is None
             else _share(summary["prs_with_followup_fix"], prs))
    return [summary["group"], str(prs), _one_dp(summary["median_hours_to_merge"]), red,
            _one_dp(summary["median_red_commits"]), fixes, _count(summary["reverts"]),
            _one_dp(summary["median_lines_changed"])]


def _pr_cells(row):
    return [f"#{row['number']}", row["group"], _one_dp(row["hours"]), _count(row["red_commits"]),
            _count(row["followup_fixes"]), _count(row["reverts"]), str(row["lines_changed"]),
            _title_cell(row["title"])]


def render_markdown(meta, all_rows, clone):
    """The Markdown report. meta holds repo, since, collected_at and fix_window."""
    lines = [
        f"# Retro: {meta['repo']}",
        "",
        f"Window: {meta['since']} to {meta['collected_at']}. Fix window: {meta['fix_window']} days.",
        "",
        OBSERVATIONAL,
        "",
    ]
    if not all_rows:
        lines += [NO_PRS_SENTENCE, ""]
        return "\n".join(lines)
    lines += [CLONE_SENTENCE if clone else NO_CLONE_SENTENCE, ""]
    lines += ["## By workflow", ""]
    lines += _table(GROUP_HEADERS, [_group_cells(s) for s in summarize(all_rows)])
    lines += ["", "## Pull requests", ""]
    lines += _table(PR_HEADERS, [_pr_cells(row) for row in all_rows])
    return "\n".join(lines) + "\n"


def _json_number(value):
    return None if value is None else float(_round1(value))


def render_json(meta, all_rows, clone):
    """The retro@1 object written by --json."""
    groups = [{
        "group": s["group"],
        "prs": s["prs"],
        "median_hours_to_merge": _json_number(s["median_hours_to_merge"]),
        "prs_with_red_ci": s["prs_with_red_ci"],
        "prs_with_red_ci_known": s["prs_with_red_ci_known"],
        "median_red_commits": _json_number(s["median_red_commits"]),
        "prs_with_followup_fix": s["prs_with_followup_fix"],
        "reverts": s["reverts"],
        "median_lines_changed": _json_number(s["median_lines_changed"]),
    } for s in summarize(all_rows)]
    prs = [{
        "number": row["number"],
        "group": row["group"],
        "hours_to_merge": _json_number(row["hours"]),
        "red_commits": row["red_commits"],
        "followup_fixes": row["followup_fixes"],
        "reverts": row["reverts"],
        "lines_changed": row["lines_changed"],
        "title": row["title"],
    } for row in all_rows]
    return {
        "schema": RETRO_SCHEMA,
        "repo": meta["repo"],
        "since": meta["since"],
        "collected_at": meta["collected_at"],
        "fix_window": meta["fix_window"],
        "clone": clone,
        "groups": groups,
        "prs": prs,
    }
