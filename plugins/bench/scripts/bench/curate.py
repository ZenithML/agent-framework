"""bench curate (requirements Story 5): keep the candidates a person approved and validate found valid."""
import json

REPORT_SCHEMA = "sdd-bench/validate-report@1"


class CurateError(Exception):
    """A report that cannot be read or breaks a rule. str(error) is the text after `error: `."""


def load_report(path):
    """Return {id: verdict} from a sdd-bench/validate-report@1 file; raise CurateError."""
    try:
        with open(path, encoding="utf-8-sig") as handle:
            obj = json.load(handle)
    except OSError as exc:
        raise CurateError(f"{path}: cannot be read: {exc.strerror or exc}") from None
    except UnicodeError:
        raise CurateError(f"{path}: cannot be read: not valid UTF-8") from None
    except ValueError:
        raise CurateError(f"{path}: not valid JSON") from None
    if not isinstance(obj, dict):
        raise CurateError(f"{path}: not a JSON object")
    if obj.get("schema") != REPORT_SCHEMA:
        raise CurateError(f"{path}: schema must be exactly {REPORT_SCHEMA}")
    if not isinstance(obj.get("tasks"), list):
        raise CurateError(f"{path}: tasks must be a list")
    verdicts = {}
    for index, entry in enumerate(obj["tasks"], 1):
        ident = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(ident, str):
            raise CurateError(f"{path}: task {index}: id must be a string")
        if not isinstance(entry.get("verdict"), str):
            raise CurateError(f"{path}: {ident}: verdict must be a string")
        if ident in verdicts:
            raise CurateError(f"{path}: {ident}: more than one entry for this id")
        verdicts[ident] = entry["verdict"]
    return verdicts


def curate(tasks, sheet, report):
    """Return (kept, lines): the kept tasks (sheet prompt, no review field) and the KEPT/DROPPED lines.

    sheet is {id: (status, prompt)} and report is {id: verdict}."""
    kept = []
    lines = []
    for task in tasks:
        ident = task["id"]
        reason = None
        if ident not in sheet:
            reason = "not in the review sheet"
        elif sheet[ident][0] != "approved":
            reason = f"status {sheet[ident][0]}"
        elif ident not in report:
            reason = "not in the report"
        elif report[ident] != "valid":
            reason = f"verdict {report[ident]}"
        elif sheet[ident][1] == "":
            reason = "empty prompt"
        if reason is not None:
            lines.append(f"DROPPED: {ident}: {reason}")
            continue
        row = {key: value for key, value in task.items() if key not in ("_line", "review")}
        row["prompt"] = sheet[ident][1]
        kept.append(row)
        lines.append(f"KEPT: {ident}")
    return kept, lines
