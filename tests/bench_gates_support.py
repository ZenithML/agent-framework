"""Helpers for the tests of `sdd-bench retro gates`: PR bodies with ledger and cost lines, prs@1 files
and a CLI runner with SDD_BENCH_NOW fixed."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
ENTRY = BENCH_SCRIPTS / "sdd-bench"
NOW = "2026-03-30T12:00:00Z"  # window starts 03-16T12:00, rolling window 03-02T12:00


def line(kind, obj):
    payload = base64.b64encode(json.dumps(obj).encode("utf-8")).decode("ascii")
    return f"<!-- sdd-{kind}:v1:{payload} -->"


def lrow(stage, status="ran", exit_code=0, reason=None):
    return {"s": stage, "t": status, "x": exit_code if status != "skipped" else None,
            "h": "abc1234", "d": False, "r": reason, "p": "standard"}


def found(p=1, x=0, o=0, g=0, d=0, a=0, c=()):
    return {"p": p, "x": x, "o": o, "g": g, "d": d, "a": a, "c": list(c)}


def crow(stage, minutes, rounds=0, f=None):
    return {"s": stage, "m": minutes, "r": rounds, "k": None, "f": f}


def cost(stages, active=10, waited=0, stops=None, harness=None):
    obj = {"v": 1, "effort": "standard", "profile": "standard", "limit": 180, "active": active,
           "waited": waited, "stages": stages}
    if stops is not None:
        obj["stops"] = stops
    if harness is not None:
        obj["harness"] = harness
    return obj


def body(ledger=None, cost_obj=None):
    parts = ["Some text."]
    if ledger is not None:
        parts.append(line("ledger", {"v": 1, "e": ledger}))
    if cost_obj is not None:
        parts.append(line("cost", cost_obj))
    return "\n\n".join(parts) + "\n"


def pr(number, day="03-20", text="", title=None, merged_at=None):
    merged = merged_at or f"2026-{day}T10:00:00Z"
    return {"number": number, "title": title or f"feat: change {number}", "body": text,
            "created_at": "2026-01-01T00:00:00Z", "merged_at": merged, "commits": 1,
            "additions": 1, "deletions": 1, "ci_failed_commits": None}


class GatesCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def prs_file(self, prs, repo="o/r", name=None, since="2026-01-01T00:00:00Z"):
        path = self.dir / (name or repo.replace("/", "-") + ".json")
        path.write_text(json.dumps({"schema": "sdd-bench/prs@1", "repo": repo, "since": since,
                                    "collected_at": NOW, "prs": prs}), encoding="utf-8")
        return path

    def run_cli(self, *args, now=NOW):
        env = dict(os.environ, SDD_BENCH_NOW=now)
        return subprocess.run([sys.executable, str(ENTRY), "retro", *map(str, args)],
                              capture_output=True, text=True, cwd=self.dir, env=env)

    def gates(self, *args, now=NOW):
        """Run `retro gates`, expect success, return (markdown, json object)."""
        out, js = self.dir / "gates.md", self.dir / "gates.json"
        result = self.run_cli("gates", *args, "--out", out, "--json", js, now=now)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return out.read_text(encoding="utf-8"), json.loads(js.read_text(encoding="utf-8"))


def stage(data, window, name):
    matches = [row for row in data[window]["stages"] if row["stage"] == name]
    assert len(matches) == 1, f"{name} in {window}: {matches}"
    return matches[0]


def repo(data, window, name):
    return [row for row in data[window]["repos"] if row["repo"] == name][0]


def signals(data, name):
    return sorted(row["signal"] for row in data["signals"] if row["stage"] == name)
