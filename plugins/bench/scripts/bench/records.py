"""The run-ledger and cost lines of one pull request body. Both come from untrusted text: each decoder
returns a dict, None when the body has no such line, or UNREADABLE when the line does not decode or a
field has the wrong type."""
import base64
import json
import re

from bench import ledger_group

UNREADABLE = "unreadable"
COST_RE = re.compile(r"<!-- sdd-cost:v1:(\S*) -->")
STATUSES = ("ran", "skipped", "failed")
FINDING_KEYS = ("p", "x", "o", "g", "d", "a")
MAX_NUMBER = 10 ** 12  # far above any real count or minute, and safe to turn into a float


def _number(value):
    # the range test also refuses NaN and infinity
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 <= value <= MAX_NUMBER)


def _count(value):
    return _number(value) and isinstance(value, int)


def _text_or_none(value):
    return value is None or isinstance(value, str)


def _ledger_row(row):
    exit_code = row.get("x")
    return (isinstance(row.get("s"), str) and isinstance(row.get("t"), str) and row["t"] in STATUSES
            and (exit_code is None or (isinstance(exit_code, int) and not isinstance(exit_code, bool)))
            and isinstance(row.get("d", False), bool)
            and all(_text_or_none(row.get(key)) for key in ("h", "r", "p")))


def ledger(body):
    """The payload of the last sdd-ledger line."""
    found = ledger_group.EMBED_RE.findall(body)
    if not found:
        return None
    payload = ledger_group._decode(found[-1])
    if payload is None or not all(_ledger_row(row) for row in payload["e"]):
        return UNREADABLE
    return payload


def _findings(value):
    return value is None or (
        isinstance(value, dict) and all(_count(value.get(key)) for key in FINDING_KEYS)
        and isinstance(value.get("c", []), list)
        and all(isinstance(sha, str) for sha in value.get("c", [])))


def _cost_row(row):
    return (isinstance(row, dict) and isinstance(row.get("s"), str) and _number(row.get("m"))
            and _count(row.get("r")) and (row.get("k") is None or _number(row["k"]))
            and _findings(row.get("f")))


def _cost_payload(obj):
    if not isinstance(obj, dict) or type(obj.get("v")) is not int or obj["v"] != 1:
        return False
    rows = obj.get("stages")
    return (isinstance(rows, list) and all(_cost_row(row) for row in rows)
            and len({row["s"] for row in rows}) == len(rows)
            and _number(obj.get("active")) and _number(obj.get("waited"))
            and ("limit" not in obj or _number(obj["limit"]))
            and all(_text_or_none(obj.get(key)) for key in ("effort", "profile", "harness"))
            and ("stops" not in obj or _count(obj["stops"])))


def cost(body):
    """The payload of the last sdd-cost line."""
    found = COST_RE.findall(body)
    if not found:
        return None
    try:
        payload = json.loads(base64.b64decode(found[-1], validate=True).decode("utf-8"))
    except (ValueError, RecursionError):  # binascii.Error and UnicodeDecodeError are ValueErrors
        return UNREADABLE
    return payload if _cost_payload(payload) else UNREADABLE
