#!/usr/bin/env python3
"""second-opinion: runs a second reviewer over the change and merges its findings into
.review/findings.json, so that gate-review.py judges them like the first reviewer's.

Harness-agnostic (python3 standard library only). Subcommand:

  run --base B [--findings PATH] [--config PATH]

Reads review.secondOpinion from the config: command (string, unset means no second opinion),
name (reviewer name, default second-opinion), timeout (seconds, default 600). It writes the
review prompt and `git diff B...HEAD` to .review/second-opinion/prompt.md, runs the command with
the prompt on stdin in its own process group, and saves stdout to .review/second-opinion/output.txt and stderr to stderr.txt.
The first JSON object in stdout with a `findings` list is merged in: each new finding gets
"reviewer": name, exact duplicates (same file, line and summary) are dropped, and when the total
exceeds 15 the kept findings are existing highs, new highs, existing others, new others, in that
order. The verdict becomes `revise` when a kept finding is high, else `pass`.

A timed-out, failed or silent second reviewer leaves the findings file unchanged and prints
SKIPPED: <reason>, exit 0. The findings file must exist and be JSON before anything else runs
(exit 2), because the first review has to have run. A findings file with pass_mode
`verification` is left alone: the command is not run and it prints
SKIPPED: second opinion runs on the audit pass only, exit 0. Each new finding is checked with gate-review.py's
own rules and dropped, with the reason printed, when it would be rejected. The output line counts
what was merged, what was dropped as invalid, duplicate or over the cap, and why.

Usage: second-opinion.py run --base B [--findings PATH] [--config PATH]
       (default findings: .review/findings.json; default config: $SDD_CONFIG, else .claude/sdd/config.json)
Exit:  0 merged or skipped; 2 usage or unreadable input.
"""
import argparse
import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

DEFAULT_FINDINGS = ".review/findings.json"
DEFAULT_CONFIG = ".claude/sdd/config.json"
OUT_DIR = Path(".review/second-opinion")
DEFAULT_NAME = "second-opinion"
DEFAULT_TIMEOUT = 600
MAX_FINDINGS = 15

PROMPT_RULES = (
    "You are a second reviewer of this change. Review only the diff below for correctness,\n"
    "security, scope, tests and maintainability.\n"
    "\n"
    "When you finish, print only one JSON object and nothing else, in this shape:\n"
    '{"version": 1, "pass_mode": "audit", "verdict": "pass" or "revise", "findings": [...]}\n'
    "Each finding is an object with: file, line (positive integer), side (\"new\" or \"old\"),\n"
    "severity (\"high\", \"medium\" or \"low\"), category (\"correctness\", \"security\", \"scope\",\n"
    "\"tests\" or \"maintainability\"), summary, failure_scenario and, for a high finding,\n"
    "reproduction: a failing test or an exact trace that proves the bug. Give at most 15 findings.\n"
    "The verdict is \"revise\" exactly when a finding is high, otherwise \"pass\".\n"
)


class UsageError(Exception):
    pass


def load_gate_review():
    """gate-review.py is the single source of the findings rules; load its check() from the same
    directory so a new finding is judged by exactly the rules that judge the merged file."""
    spec = importlib.util.spec_from_file_location("gate_review", Path(__file__).with_name("gate-review.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GATE = load_gate_review()
PROBE_HEADER = {"version": 1, "head": "probe", "base": "probe", "summary": "probe"}


# ---------------------------------------------------------------- inputs

def load_findings(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise UsageError(f"cannot read findings file {path}: {e.strerror}")
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as e:
        raise UsageError(f"findings file {path} is not valid JSON: {e}")
    if not isinstance(doc, dict) or not isinstance(doc.get("findings"), list):
        raise UsageError(f"findings file {path} must be a JSON object with a 'findings' list")
    for index, item in enumerate(doc["findings"]):
        if not isinstance(item, dict):
            raise UsageError(f"findings file {path} entry {index} is not a JSON object")
    return doc


def load_settings(path):
    """(command or None, reviewer name, timeout seconds) from review.secondOpinion."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        text = "{}"
    except OSError as e:
        raise UsageError(f"cannot read config {path}: {e.strerror}")
    try:
        config = json.loads(text)
    except json.JSONDecodeError as e:
        raise UsageError(f"config {path} is not valid JSON: {e}")
    if not isinstance(config, dict):
        raise UsageError(f"config {path} must be a JSON object")
    review = config.get("review", {})
    if not isinstance(review, dict):
        raise UsageError("config key 'review' must be an object")
    section = review.get("secondOpinion", {})
    if not isinstance(section, dict):
        raise UsageError("config key 'review.secondOpinion' must be an object")
    command = section.get("command")
    if command is not None and (not isinstance(command, str) or not command.strip()):
        raise UsageError("review.secondOpinion.command must be a non-empty string")
    name = section.get("name", DEFAULT_NAME)
    if not isinstance(name, str) or not name.strip():
        raise UsageError("review.secondOpinion.name must be a non-empty string")
    timeout = section.get("timeout", DEFAULT_TIMEOUT)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout < 1:
        raise UsageError("review.secondOpinion.timeout must be a positive integer (seconds)")
    return command, name.strip(), timeout


def git_diff(base):
    try:
        r = subprocess.run(["git", "diff", f"{base}...HEAD"], capture_output=True,
                           encoding="utf-8", errors="replace")
    except OSError as e:
        raise UsageError(f"cannot run git: {e}")
    if r.returncode != 0:
        raise UsageError(f"git diff {base}...HEAD failed: {r.stderr.strip()}")
    return r.stdout


# ---------------------------------------------------------------- running the reviewer

def kill_group(proc):
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)  # the group id is the pid: start_new_session
        except ProcessLookupError:
            pass


def run_command(command, prompt, timeout):
    """(returncode, stdout, stderr, timed_out). On timeout the whole process group is killed and
    what it printed so far is returned. stderr is kept apart so it cannot break the JSON in stdout."""
    proc = subprocess.Popen(command, shell=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, start_new_session=(os.name != "nt"), text=True,
                            encoding="utf-8", errors="replace")
    try:
        out, err = proc.communicate(prompt, timeout=timeout)
        return proc.returncode, out, err or "", False
    except subprocess.TimeoutExpired:
        kill_group(proc)
        try:
            out, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            out, err = "", ""
        return None, out or "", err or "", True


def first_findings_object(text):
    """The first JSON object in text that has a `findings` list, or None."""
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            obj, _ = decoder.raw_decode(text, start)
        except ValueError:
            obj = None
        if isinstance(obj, dict) and isinstance(obj.get("findings"), list):
            return obj
        start = text.find("{", start + 1)
    return None


# ---------------------------------------------------------------- merging

def dedupe_key(finding):
    return json.dumps([finding.get("file"), finding.get("line"), finding.get("summary")])


def invalid_reasons(finding):
    """Why gate-review.py would reject this finding inside an audit pass, or [] if it would accept
    it. Only audit passes are merged into, so the probe is an audit file with one finding."""
    high = isinstance(finding, dict) and finding.get("severity") == "high"
    probe = {**PROBE_HEADER, "pass_mode": "audit", "verdict": "revise" if high else "pass",
             "findings": [finding]}
    reasons = []
    for problem in GATE.check(probe):
        if problem.startswith("finding 1"):
            reasons.append(re.sub(r"^finding 1( \([^)]*\))?: ", "", problem))
    return reasons


def merge(existing, incoming, name):
    """The kept findings in priority order (existing highs, new highs, existing others, new
    others; file order within each group), the verdict, and a report of what was dropped and why.
    A new finding gate-review.py would reject is dropped; a new finding that duplicates an earlier
    one is dropped; existing findings are never dropped unless the cap requires it."""
    seen = {dedupe_key(f) for f in existing}
    new, invalid, duplicates = [], [], 0
    for index, item in enumerate(incoming, 1):
        reasons = invalid_reasons(item)
        if reasons:
            invalid.append(f"new finding {index}: " + "; ".join(reasons))
            continue
        key = dedupe_key(item)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        new.append({**item, "reviewer": name})
    entries = [(True, f) for f in existing] + [(False, f) for f in new]

    def rank(entry):
        is_existing, f = entry
        if f.get("severity") == "high":
            return 0 if is_existing else 1
        return 2 if is_existing else 3

    order = sorted(range(len(entries)), key=lambda i: (rank(entries[i]), i))
    kept = [entries[i][1] for i in order[:MAX_FINDINGS]]
    capped = [entries[i][0] for i in order[MAX_FINDINGS:]]
    cap_existing = sum(capped)
    cap_new = len(capped) - cap_existing
    verdict = "revise" if any(f.get("severity") == "high" for f in kept) else "pass"
    report = {"merged_new": len(new) - cap_new, "invalid": invalid, "duplicates": duplicates,
              "cap_existing": cap_existing, "cap_new": cap_new}
    return kept, verdict, report


def summarize(report, name, path, kept, verdict):
    parts = [f"merged {report['merged_new']} new finding(s) from {name}"]
    if report["invalid"]:
        parts.append(f"dropped {len(report['invalid'])} invalid ({'; '.join(report['invalid'])})")
    if report["duplicates"]:
        parts.append(f"dropped {report['duplicates']} duplicate(s)")
    cap = report["cap_existing"] + report["cap_new"]
    if cap:
        parts.append(f"dropped {cap} by the {MAX_FINDINGS}-finding cap "
                     f"({report['cap_existing']} existing, {report['cap_new']} new)")
    return f"OK: {'; '.join(parts)}; {len(kept)} finding(s) in {path}, verdict {verdict}"


def write_atomic(path, doc):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.is_file():
            tmp.unlink()


# ---------------------------------------------------------------- command

def cmd_run(args):
    doc = load_findings(args.findings)
    if doc.get("pass_mode") == "verification":
        print("SKIPPED: second opinion runs on the audit pass only; findings unchanged")
        return 0
    command, name, timeout = load_settings(args.config)
    if command is None:
        print("SKIPPED: review.secondOpinion.command is not set")
        return 0
    diff = git_diff(args.base)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prompt = PROMPT_RULES + f"\n--- diff: git diff {args.base}...HEAD ---\n" + diff
    (OUT_DIR / "prompt.md").write_text(prompt, encoding="utf-8")

    code, stdout, stderr, timed_out = run_command(command, prompt, timeout)
    (OUT_DIR / "output.txt").write_text(stdout, encoding="utf-8")
    (OUT_DIR / "stderr.txt").write_text(stderr, encoding="utf-8")
    if timed_out:
        print(f"SKIPPED: review.secondOpinion.command timed out after {timeout} s; "
              "findings unchanged")
        return 0
    if code != 0:
        print(f"SKIPPED: review.secondOpinion.command exited with status {code}; findings unchanged "
              f"(stderr saved to {OUT_DIR / 'stderr.txt'})")
        return 0
    found = first_findings_object(stdout)
    if found is None:
        print("SKIPPED: no JSON object with a findings list in the command output "
              f"(saved to {OUT_DIR / 'output.txt'}); findings unchanged")
        return 0

    kept, verdict, report = merge(doc["findings"], found["findings"], name)
    doc["findings"] = kept
    doc["verdict"] = verdict
    write_atomic(args.findings, doc)
    print(summarize(report, name, args.findings, kept, verdict))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(description="Merge a second reviewer's findings into findings.json.")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run", help="run the configured second reviewer and merge its findings")
    p.add_argument("--base", required=True, help="the diff base; the review covers base...HEAD")
    p.add_argument("--findings", default=DEFAULT_FINDINGS, help=f"findings file (default {DEFAULT_FINDINGS})")
    p.add_argument("--config", default=os.environ.get("SDD_CONFIG") or DEFAULT_CONFIG,
                   help="config file (default: $SDD_CONFIG, else .claude/sdd/config.json)")
    p.set_defaults(func=cmd_run)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except UsageError as e:
        print(f"second-opinion: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
