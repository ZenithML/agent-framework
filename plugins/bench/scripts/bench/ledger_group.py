"""Classify a pull request by the sdd-ledger line in its body (requirements Story 3)."""
import base64
import binascii
import json
import re

# The same pattern ledger.py uses to find its embedded line.
EMBED_RE = re.compile(r"<!-- sdd-ledger:v1:(\S*) -->")
PROFILES = ("fast", "standard", "strict")


def classify(body):
    """Return the group for a pull request body: none, ledger-unreadable, sdd, or sdd-<profile>."""
    found = EMBED_RE.findall(body)
    if not found:
        return "none"
    payload = _decode(found[-1])
    if payload is None:
        return "ledger-unreadable"
    profile = None
    for row in payload["e"]:
        p = row.get("p")
        if isinstance(p, str) and p:
            profile = p
    if profile in PROFILES:
        return f"sdd-{profile}"
    return "sdd"


def _decode(encoded):
    """The payload as a dict with a version 1 'e' list of objects, or None when unreadable."""
    try:
        payload = json.loads(base64.b64decode(encoded, validate=True).decode("utf-8"))
    except (binascii.Error, ValueError, RecursionError):
        return None
    if not isinstance(payload, dict):
        return None
    version = payload.get("v")
    if type(version) is not int or version != 1:
        return None
    rows = payload.get("e")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return None
    return payload
