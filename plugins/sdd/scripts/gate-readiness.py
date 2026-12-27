#!/usr/bin/env python3
"""gate-readiness: which ship gates will run, skip or warn for a config and profile.

Harness-agnostic (python3 standard library only). It evaluates the readiness table in
order and prints one line per gate:

  RUN <gate>
  SKIP <gate>: <reason>
  WARN <gate>: <reason> (set <key>)

A command that is not set is looked up by detect.py, so a repository needs no config. A WARN means that a
person must act: the gate was asked for and cannot run, and the key turns it on. A SKIP needs nothing. Under the strict
profile a WARN on `test` or `mutation` is a refusal: the script adds
`FAIL: strict requires <gate>: set <key>` after the gate lines and exits 1.

Profile: --profile, else pipeline.profile, else standard. Explore is on when
pipeline.explore is a boolean, else for standard and strict; off for fast.

Usage: gate-readiness.py [--profile fast|standard|strict] [--config PATH] [--md]
       (default config: $SDD_CONFIG, else .claude/sdd/config.json; --md prints a Markdown table)
Exit:  0 no refusal, 1 strict refusal, 2 unreadable or invalid config, unknown profile.
"""
import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path

PROFILES = ("fast", "standard", "strict")
DEFAULT_CONFIG = ".claude/sdd/config.json"
STRICT_REQUIRED = ("test", "mutation")


class UsageError(Exception):
    pass


def found_command(name):
    """Whether detect.py finds a command. Without detect.py beside this script, nothing is found."""
    script = Path(__file__).with_name("detect.py")
    if not script.is_file():
        return False
    spec = importlib.util.spec_from_file_location("detect", script)
    detect = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(detect)
    try:
        return bool(detect.commands(detect.repo_root() or os.getcwd(), {}, [name])[0][name])
    except (detect.DetectError, OSError):
        return False


def load_config(path, named=True):
    """The config object. A missing file at the default path is an empty config."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        if not named:
            return {}
        raise UsageError(f"cannot read config {path}: No such file or directory")
    except OSError as e:
        raise UsageError(f"cannot read config {path}: {e.strerror}")
    except UnicodeDecodeError as e:
        raise UsageError(f"config {path} is not UTF-8: {e.reason}")
    try:
        config = json.loads(text)
    except json.JSONDecodeError as e:
        raise UsageError(f"config {path} is not valid JSON: {e}")
    if not isinstance(config, dict):
        raise UsageError(f"config {path} must be a JSON object")
    return config


def get(config, dotted):
    node = config
    for part in dotted.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def is_set(value):
    if isinstance(value, str):
        return bool(value.strip())
    return isinstance(value, list) and bool(value)


def resolve_profile(flag, config):
    profile = flag if flag is not None else get(config, "pipeline.profile")
    if profile is None:
        return "standard"
    if profile not in PROFILES:
        raise UsageError(f"unknown profile {profile!r}; use fast, standard or strict")
    return profile


def run_row(gate):
    return (gate, "RUN", None, None)


def skip_row(gate, reason):
    return (gate, "SKIP", reason, None)


def warn_row(gate, reason, key):
    return (gate, "WARN", reason, key)


def gate_row(gate, ok, reason, key):
    """RUN when the condition holds, else WARN with the reason and the key that turns it on."""
    return run_row(gate) if ok else warn_row(gate, reason, key)


def evaluate(config, profile):
    """The VI-1.2 table, one row per gate in the fixed order."""
    def has(dotted):
        return is_set(get(config, dotted))

    def command(name):
        value = get(config, f"commands.{name}")
        return is_set(value) if value is not None else found_command(name)

    strict = profile == "strict"
    fast = profile == "fast"
    flag = get(config, "pipeline.explore")
    explore = flag if isinstance(flag, bool) else not fast
    asked_mutate = strict or get(config, "pipeline.mutate") is True

    rows = [
        gate_row("test", command("test"), "no test command found", "commands.test"),
        run_row("lint") if command("lint") else skip_row("lint", "no linter in this repository"),
        skip_row("design", "profile fast") if fast else run_row("design"),
        run_row("boundaries") if has("boundaries") else skip_row("boundaries", "no import rules, optional"),
    ]
    if not asked_mutate:
        rows.append(skip_row("mutation", f"profile {profile} and pipeline.mutate not set"))
    else:
        rows.append(gate_row("mutation", has("commands.mutate"),
                             "asked for but no mutate command", "commands.mutate"))
    if fast:
        rows.append(skip_row("qa", "profile fast"))
    else:
        rows.append(run_row("qa"))
    if not explore:
        rows.append(skip_row("explore", "explore is off"))
    else:
        rows.append(run_row("explore"))
    if fast and not explore:
        rows.append(skip_row("proof", "profile fast"))
    else:
        rows.append(run_row("proof"))
    rows.append(run_row("review"))
    if not strict:
        rows.append(skip_row("review-second", f"profile {profile}"))
    else:
        rows.append(run_row("review-second") if has("review.secondOpinion.command")
                    else skip_row("review-second", "no second reviewer, optional"))
    rows.append(run_row("risk"))
    return rows


def refusals(rows, profile):
    if profile != "strict":
        return []
    return [f"FAIL: strict requires {gate}: set {key}"
            for gate, status, _, key in rows if gate in STRICT_REQUIRED and status == "WARN"]


def plain_lines(rows):
    lines = []
    for gate, status, reason, key in rows:
        if status == "RUN":
            lines.append(f"RUN {gate}")
        elif status == "SKIP":
            lines.append(f"SKIP {gate}: {reason}")
        else:
            lines.append(f"WARN {gate}: {reason} (set {key})")
    return lines


def markdown_lines(rows):
    lines = ["| Gate | Status | Note |", "|---|---|---|"]
    for gate, status, reason, key in rows:
        if status == "RUN":
            note = ""
        elif status == "SKIP":
            note = reason
        else:
            note = f"{reason} (set {key})"
        lines.append(f"| {gate} | {status} | {note} |")
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description="Report which ship gates run, skip or warn.")
    ap.add_argument("--profile", help="fast, standard or strict (default: pipeline.profile, else standard)")
    ap.add_argument("--config", help="config file (default: $SDD_CONFIG, else .claude/sdd/config.json)")
    ap.add_argument("--md", action="store_true", help="print a Markdown table")
    args = ap.parse_args(argv)
    try:
        config = load_config(args.config or os.environ.get("SDD_CONFIG") or DEFAULT_CONFIG, named=bool(args.config))
        profile = resolve_profile(args.profile, config)
    except UsageError as e:
        print(f"gate-readiness: {e}", file=sys.stderr)
        return 2
    rows = evaluate(config, profile)
    failures = refusals(rows, profile)
    lines = markdown_lines(rows) if args.md else plain_lines(rows)
    if failures and args.md:
        lines.append("")
    print("\n".join(lines + failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
