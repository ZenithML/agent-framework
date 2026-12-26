"""`sdd-bench retro gates`: per window, what each ship gate cost and found, the signals of the rolling
window, and the Markdown and JSON reports. Missing data is left out, never counted as zero."""
import datetime as dt
from decimal import Decimal

from bench import clock, followups, records, retro

GATES_SCHEMA = "sdd-bench/gates@1"
# Every known ledger and cost stage, in report order. A newer harness's other stages are ignored.
LEDGER_STAGES = ("readiness", "test", "lint", "design", "boundaries", "tests-ran", "tests-listed", "tests-readonly",
                 "mutation", "critique", "qa", "explore", "proof", "review", "review-second", "pre-pr",
                 "known-failures")
COST_STAGES = ("readiness", "spec", "plan", "implement", "critique", "qa", "explore", "proof", "review",
               "refresh", "publish")
# "readiness" has both a ledger row and a cost row; it is listed once, first.
STAGE_ORDER = tuple(dict.fromkeys(
    ("readiness", "spec", "plan", "implement", *LEDGER_STAGES, "refresh", "publish")))
JUDGED = ("critique", "qa", "explore", "review")
DOCUMENT = ("spec", "plan")
LEGITIMATE_STARTS = ("profile ", "effort ", "CI decides")
LEGITIMATE_PARTS = ("not set", "unset", "not configured")  # matched in any case
REASONS_SHOWN = 3
REASON_LIMIT = 120
NO_SHIP_RUNS = "No ship runs in either window."
LAST_RESULT_NOTE = ("The run ledger keeps the last result of each stage: a failure that was fixed before "
                    "the merge is not visible.")
OBSERVATIONAL_NOTE = ("Observational: the runs did not get the same kind of work, so these numbers do "
                      "not show what a stage would have found on another change.")
FINDING_FIELDS = ("passes", "runs_with_bug", "bugs", "fixed", "open", "test_gaps", "doc_points",
                  "false_alarms")


def pull_requests(files):
    """One entry per merged pull request of the prs@1 objects, with its decoded records."""
    out = []
    for obj in files:
        for pr in obj["prs"]:
            ledger = records.ledger(pr["body"])
            cost = records.cost(pr["body"])
            entry = {"repo": obj["repo"], "number": pr["number"],
                     "merged": clock.parse_datetime(pr["merged_at"]),
                     "unreadable": records.UNREADABLE in (ledger, cost),
                     "ledger": None if ledger in (None, records.UNREADABLE) else ledger,
                     "cost": None if cost in (None, records.UNREADABLE) else cost}
            entry["ship"] = entry["ledger"] is not None or entry["cost"] is not None
            entry["gates"] = _gates(entry["ledger"])
            entry["stages"] = {} if entry["cost"] is None else {
                row["s"]: row for row in entry["cost"]["stages"]}
            out.append(entry)
    return out


def _gates(ledger):
    """{stage: (status, reason)} from a ledger; the last row of a stage wins."""
    out = {}
    for row in ledger["e"] if ledger else []:
        status = row["t"]
        if status == "ran" and row.get("x") not in (None, 0):
            status = "failed"
        out[row["s"]] = (status, row.get("r"))
    return out


def in_window(prs, now, days):
    start = now - dt.timedelta(days=days)
    return [pr for pr in prs if start <= pr["merged"] <= now]


def _median(values):
    value = retro.median([Decimal(str(item)) for item in values])
    return retro._json_number(value)


def _coverage(name, prs):
    return {
        "repo": name,
        "merged_prs": len(prs),
        "ship_runs": sum(pr["ship"] for pr in prs),
        "ledger": sum(pr["ledger"] is not None for pr in prs),
        "cost": sum(pr["cost"] is not None for pr in prs),
        "findings": sum(any(row.get("f") for row in pr["stages"].values()) for pr in prs),
        "unreadable": sum(pr["unreadable"] for pr in prs),
    }


def _totals(prs):
    costs = [pr["cost"] for pr in prs if pr["cost"] is not None]
    stops = [cost["stops"] for cost in costs if "stops" in cost]
    return {
        "ship_runs": sum(pr["ship"] for pr in prs),
        "cost_records": len(costs),
        "stops_recorded": len(stops),
        "median_active_minutes": _median([cost["active"] for cost in costs]),
        "median_stops": _median(stops),
        "median_waited_minutes": _median([cost["waited"] for cost in costs]),
    }


def _ledger_numbers(name, prs):
    listed = [pr for pr in prs if name in pr["gates"]]
    if not listed:
        return None
    statuses = [pr["gates"][name][0] for pr in listed]
    return {
        "listed": len(listed),
        "ran": statuses.count("ran"),
        "skipped": statuses.count("skipped"),
        "failed": statuses.count("failed"),
        "rows": [{"repo": pr["repo"], "pr": pr["number"], "status": pr["gates"][name][0],
                  "reason": pr["gates"][name][1]}
                 for pr in listed if pr["gates"][name][0] != "ran"],
    }


def _finding_numbers(rows):
    """The findings of the cost rows of one stage; rows without "f" are left out."""
    rows = [row for row in rows if row.get("f")]
    if not rows:
        return {"runs": 0, **dict.fromkeys(FINDING_FIELDS), "minutes": None, "minutes_per_bug": None}
    found = [row["f"] for row in rows]
    total = {key: sum(f[key] for f in found) for key in records.FINDING_KEYS}
    bugs = total["x"] + total["o"]
    minutes = sum(Decimal(str(row["m"])) for row in rows)
    return {
        "runs": len(rows),
        "passes": total["p"],
        "runs_with_bug": sum(f["x"] + f["o"] > 0 for f in found),
        "bugs": bugs,
        "fixed": total["x"],
        "open": total["o"],
        "test_gaps": total["g"],
        "doc_points": total["d"],
        "false_alarms": total["a"],
        "minutes": retro._json_number(minutes),
        "minutes_per_bug": retro._json_number(minutes / bugs) if bugs else None,
    }


def _stage(name, prs):
    """One stage row, or None when no ship run has anything about it."""
    ledger = _ledger_numbers(name, prs) if name in LEDGER_STAGES else None
    rows = [pr["stages"][name] for pr in prs if name in pr["stages"]] if name in COST_STAGES else []
    if ledger is None and not rows:
        return None
    cost = None
    if rows:
        cost = {"runs": len(rows), "median_minutes": _median([row["m"] for row in rows]),
                "median_fix_rounds": _median([row["r"] for row in rows])}
    findings = _finding_numbers(rows) if name in JUDGED + DOCUMENT else None
    return {"stage": name, "ledger": ledger, "cost": cost, "findings": findings}


def _window(repos, prs):
    stages = [_stage(name, prs) for name in STAGE_ORDER]
    return {
        "repos": [_coverage(name, [pr for pr in prs if pr["repo"] == name]) for name in repos],
        "totals": _totals(prs),
        "stages": [row for row in stages if row is not None],
    }


def _counted_skips(ledger):
    """The skips that are not explained by the run's settings."""
    return sum(1 for row in ledger["rows"] if row["status"] == "skipped"
               and not (row["reason"] or "").startswith(LEGITIMATE_STARTS)
               and not any(part in (row["reason"] or "").lower() for part in LEGITIMATE_PARTS))


def _judgement(name, findings, prs, min_runs):
    """watch, keep, scale or cut: the first rule that matches. Compared on unrounded numbers."""
    runs = findings["runs"]
    if runs < min_runs:
        return "watch"
    with_bug, bugs = findings["runs_with_bug"], findings["bugs"]
    minutes = sum(Decimal(str(pr["stages"][name]["m"])) for pr in prs
                  if pr["stages"].get(name, {}).get("f"))
    if with_bug * 2 >= runs or (bugs and minutes <= 30 * bugs):
        return "keep"
    if with_bug * 10 >= runs or name == "review":
        return "scale"
    return "cut"


def signals(prs, min_runs):
    """[{stage, signal, why, numbers}] for the ship runs of the rolling window."""
    if not any(pr["ship"] for pr in prs):
        return []
    out = []
    for name in STAGE_ORDER:
        row = _stage(name, prs) or {"ledger": None, "cost": None, "findings": None}
        ledger = row["ledger"]
        findings = None
        if name in JUDGED + DOCUMENT:
            findings = row["findings"] or _finding_numbers([])
        numbers = {}
        if ledger:
            numbers.update(listed=ledger["listed"], failed=ledger["failed"],
                           skipped=ledger["skipped"], counted_skips=_counted_skips(ledger))
        if findings:
            numbers.update({key: findings[key] for key in
                            ("runs", "runs_with_bug", "bugs", "false_alarms", "doc_points",
                             "minutes", "minutes_per_bug")})
        why = []
        if ledger and ledger["failed"]:
            why.append(f"{ledger['failed']} merged with status failed")
        if ledger:
            skipped = numbers["counted_skips"]
            if skipped >= 3 and skipped * 4 >= ledger["listed"]:
                why.append(f"skipped in {skipped} of {ledger['listed']} runs")
        if name in JUDGED and findings["runs"]:
            if findings["false_alarms"] >= 3 and findings["false_alarms"] > findings["bugs"]:
                why.append(f"{findings['false_alarms']} false alarms, {findings['bugs']} bugs")
        if why:
            out.append({"stage": name, "signal": "fix", "why": "; ".join(why), "numbers": numbers})
        signal = None
        if name in JUDGED:
            signal = _judgement(name, findings, prs, min_runs)
            if signal == "watch":
                why_text = f"{findings['runs']} runs with findings, fewer than {min_runs}"
            else:
                why_text = (f"{findings['runs_with_bug']} of {findings['runs']} runs with a bug, "
                            f"minutes per bug {_shown(findings['minutes_per_bug'])}")
        elif name in DOCUMENT and findings["runs"]:
            signal = "read"
            why_text = f"{findings['doc_points']} document points in {findings['runs']} runs"
        if signal:
            out.append({"stage": name, "signal": signal, "why": why_text, "numbers": numbers})
    return out


def later_fixes(clone, script, prs, now, fix_window):
    """The escapes traced to one of `prs` (the ship runs of one repository in the rolling window)."""
    by_number = {pr["number"]: pr for pr in prs}
    days = followups.escape_days(min(pr["merged"] for pr in prs), now)
    out = []
    for escape in followups.escapes(clone, script, days, fix_window):
        numbers = followups.origin_numbers(escape, by_number)
        if not numbers:
            continue
        sha, subject = escape.get("sha"), escape.get("subject")
        if isinstance(sha, str) and isinstance(subject, str):
            out += [{"repo": by_number[number]["repo"], "pr": number, "sha": sha, "subject": subject}
                    for number in numbers]
    return out


def _harness_versions(prs):
    counts = {}
    for pr in prs:
        if pr["cost"] is not None:
            version = pr["cost"].get("harness")
            counts[version] = counts.get(version, 0) + 1
    ordered = sorted(counts.items(), key=lambda item: (item[0] is None, item[0] or ""))
    return [{"version": version, "runs": runs} for version, runs in ordered]


def build(files, prs, fixes, clones, now, settings):
    """The gates@1 object. settings holds window, rolling, min_runs and fix_window (days)."""
    repos = [obj["repo"] for obj in files]
    rolling = in_window(prs, now, settings["rolling"])
    start = now - dt.timedelta(days=settings["rolling"])
    notes = [LAST_RESULT_NOTE, OBSERVATIONAL_NOTE]
    for obj in files:
        if clock.parse_datetime(obj["since"]) > start:
            notes.append(f"The data for {obj['repo']} starts at {obj['since']}, after the start of "
                         f"the {settings['rolling']}-day window.")
    for name in repos:
        if name not in clones:
            notes.append(f"No later fixes for {name}: they need --clone.")
    return {
        "schema": GATES_SCHEMA,
        "now": clock.format_utc(now),
        "window_days": settings["window"],
        "rolling_days": settings["rolling"],
        "min_runs": settings["min_runs"],
        "fix_window": settings["fix_window"],
        "window": _window(repos, in_window(prs, now, settings["window"])),
        "rolling": _window(repos, rolling),
        "signals": signals([pr for pr in rolling if pr["ship"]], settings["min_runs"]),
        "later_fixes": fixes,
        "harness_versions": _harness_versions(rolling),
        "notes": notes,
    }


# ---- Markdown ---------------------------------------------------------------

def _shown(value):
    return retro.UNKNOWN if value is None else str(value)


LEDGER_HEADERS = ("Stage", "Ran", "Skipped", "Failed")
COST_KEYS = ("median_minutes", "median_fix_rounds")
FINDING_KEYS_SHOWN = ("runs", "passes", "runs_with_bug", "bugs", "test_gaps", "doc_points",
                      "false_alarms", "minutes_per_bug")
COST_HEADERS = ("Stage", "Median minutes", "Median fix rounds", "Runs with findings", "Passes",
                "Runs with a bug", "Bugs", "Test gaps", "Document points", "False alarms",
                "Minutes per bug")


def _stage_tables(stages):
    """The ledger results, then cost and findings; a table with no row is one line."""
    ledger = [[row["stage"], *[str(row["ledger"][key]) for key in ("ran", "skipped", "failed")]]
              for row in stages if row["ledger"]]
    # Findings come from cost rows, so a stage without cost has none.
    costs = [[row["stage"], *[_shown(row["cost"][key]) for key in COST_KEYS],
              *[_shown(row["findings"][key]) if row["findings"] else "-"
                for key in FINDING_KEYS_SHOWN]]
             for row in stages if row["cost"]]
    lines = retro._table(LEDGER_HEADERS, ledger) if ledger else ["No ledger results."]
    lines.append("")
    lines += retro._table(COST_HEADERS, costs) if costs else ["No stages with cost or findings."]
    return lines


def _reason_lines(stages):
    """Per stage, its most common skip and failure reasons with their counts."""
    lines = []
    for row in stages:
        counts = {}
        for item in row["ledger"]["rows"] if row["ledger"] else []:
            key = (item["status"], item["reason"] or "no reason")
            counts[key] = counts.get(key, 0) + 1
        if not counts:
            continue
        ordered = sorted(counts.items(), key=lambda entry: (-entry[1], entry[0]))
        lines.append(f"- {row['stage']}")
        for (status, reason), count in ordered[:REASONS_SHOWN]:
            if len(reason) > REASON_LIMIT:
                reason = reason[:REASON_LIMIT - 3] + "..."
            lines.append(f"  - {status}: {retro._title_cell(reason)} ({count})")
        more = len(ordered) - REASONS_SHOWN
        if more > 0:
            lines.append(f"  - and {more} more reason{'s' if more > 1 else ''} in the `--json` report")
    return lines or ["None."]


def _fix_lines(fixes):
    """One line per fix commit, naming every pull request it traces to."""
    grouped = {}
    for fix in fixes:
        grouped.setdefault((fix["repo"], fix["sha"], fix["subject"]), []).append(fix["pr"])
    return [f"- {', '.join(f'{repo}#{number}' for number in numbers)}: "
            f"`{retro._title_cell(sha[:7])}` {retro._title_cell(subject)}"
            for (repo, sha, subject), numbers in grouped.items()]


def render_markdown(data):
    windows = (("window", data["window_days"]), ("rolling", data["rolling_days"]))
    lines = ["# Ship gates", "",
             f"Now: {data['now']}. Windows: {data['window_days']} and {data['rolling_days']} days.", ""]
    if not data["rolling"]["totals"]["ship_runs"]:
        lines += [NO_SHIP_RUNS, ""]

    lines += ["## Coverage", ""]
    lines += retro._table(
        ("Days", "Repository", "Merged PRs", "Ship runs", "Ledger", "Cost record", "Findings",
         "Unreadable"),
        [[str(days), row["repo"], *[str(row[key]) for key in (
            "merged_prs", "ship_runs", "ledger", "cost", "findings", "unreadable")]]
         for window, days in windows for row in data[window]["repos"]])

    lines += ["", "## Totals", ""]
    lines += retro._table(
        ("Days", "Ship runs", "Median active minutes", "Median stops", "Median waiting minutes"),
        [[str(days), str(data[window]["totals"]["ship_runs"]),
          *[_shown(data[window]["totals"][key]) for key in (
              "median_active_minutes", "median_stops", "median_waited_minutes")]]
         for window, days in windows])
    versions = ", ".join(
        f"{retro._title_cell(row['version'] or 'not recorded')} ({row['runs']})"
        for row in data["harness_versions"])
    if versions:
        lines += ["", f"Harness versions in the {data['rolling_days']}-day window: {versions}."]

    for window, days in windows:
        lines += ["", f"## Stages, last {days} days", ""]
        lines += _stage_tables(data[window]["stages"])

    lines += ["", f"## Reasons, last {data['rolling_days']} days", ""]
    lines += _reason_lines(data["rolling"]["stages"])

    lines += ["", "## Signals", ""]
    lines += (retro._table(("Stage", "Signal", "Numbers"),
                           [[row["stage"], row["signal"], row["why"]] for row in data["signals"]])
              if data["signals"] else ["No signals."])

    lines += ["", "## Later fixes", ""]
    lines += _fix_lines(data["later_fixes"]) or ["None found."]

    lines += ["", "## Notes", ""]
    lines += [f"- {note}" for note in data["notes"]]
    return "\n".join(lines) + "\n"
