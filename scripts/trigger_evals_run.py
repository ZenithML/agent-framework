#!/usr/bin/env python3
"""Turn each skill's evaluations/trigger-evals.json into a `claude plugin eval` suite, and optionally run it.

The static gate (scripts/checks/trigger_evals.py) checks the sets are
well-formed. This measures them: does the model actually pick the skill for
its should_trigger queries, and leave it alone for the near-misses? It spends
tokens and is non-deterministic, so it is opt-in and never part of check-all.

One eval case per query, under <plugin>/evals-trigger/<skill>/:
  positive  tool_used Skill matching the skill, min 1
  negative  tool_used Skill matching the skill, max 0
Cases run with --ablation none: a trigger check needs no no-plugin baseline,
and in a two-arm run Skill graders are indicators only, not scored.
Each query runs --runs times (default 3); --threshold 0.5 counts a query as
passing when it triggers (or stays quiet) in at least half its runs, the
pass rule from https://agentskills.io/skill-creation/optimizing-descriptions.

Usage:
  python3 scripts/trigger_evals_run.py                    # write the suite, print the command
  python3 scripts/trigger_evals_run.py --run              # write it and run claude plugin eval
  python3 scripts/trigger_evals_run.py --skill review-pr --run --model sonnet
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = "evals-trigger"


def slug(text, n=40):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:n].strip("-") or "query"


def skill_regex(skill):
    # Matches the bare and the namespaced (sdd:<skill>) form of the Skill input.
    return r'"skill"\s*:\s*"(?:[\w-]+:)?' + re.escape(skill) + '"'


def yaml_str(text):
    return "'" + str(text).replace("'", "''") + "'"


def write_case(case_dir, skill, item, max_turns):
    positive = item["should_trigger"]
    tags = ["trigger", f"skill-{skill}", "positive" if positive else "negative"]
    case_dir.mkdir(parents=True)
    (case_dir / "prompt.md").write_text(
        "---\n"
        f"description: {yaml_str(('should trigger ' if positive else 'should not trigger ') + skill)}\n"
        f"tags: [{', '.join(tags)}]\n"
        f"max_turns: {max_turns}\n"
        "allowed_tools: [Skill, Read, Glob, Grep]\n"
        "---\n\n"
        f"{item['query']}\n",
        encoding="utf-8",
    )
    graders = case_dir / "graders"
    graders.mkdir()
    bound = "min: 1\n" if positive else "min: 0\nmax: 0\n"
    (graders / ("triggers.md" if positive else "stays-quiet.md")).write_text(
        "---\n"
        "type: tool_used\n"
        "tool: Skill\n"
        f"input_match: {yaml_str(skill_regex(skill))}\n"
        f"{bound}"
        "---\n",
        encoding="utf-8",
    )


def find_sets(plugin_dir, only):
    for path in sorted((plugin_dir / "skills").glob("*/evaluations/trigger-evals.json")):
        skill = path.parent.parent.name
        if only and skill not in only:
            continue
        yield skill, json.loads(path.read_text(encoding="utf-8"))


def clear_output(out):
    """Empty a generated suite, keeping results/; also used by behaviour_evals_run.py."""
    if out.is_symlink() or (out.exists() and not out.is_dir()):
        raise ValueError(f"refusing to replace non-directory or symlink output: {out}")
    if out.exists():
        for child in out.iterdir():
            if child.name == "results":
                continue
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()


def build(plugin_dir, only, max_turns):
    out = plugin_dir / EVAL_DIR
    clear_output(out)
    counts = {}
    for skill, items in find_sets(plugin_dir, only):
        used = set()
        for i, item in enumerate(items, 1):
            name = f"{i:02d}-{'pos' if item['should_trigger'] else 'neg'}-{slug(item['query'])}"
            while name in used:
                name += "-x"
            used.add(name)
            write_case(out / skill / name, skill, item, max_turns)
        counts[skill] = len(items)
    return out, counts


def command(plugin_dir, runs, model, concurrency, threshold):
    cmd = ["claude", "plugin", "eval", str(plugin_dir), "--eval-dir", EVAL_DIR,
           "--ablation", "none", "--runs", str(runs), "--threshold", str(threshold),
           "--no-publish", "-j", str(concurrency)]
    if model:
        cmd += ["--model", model]
    return cmd


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--plugin", default="plugins/sdd", help="plugin directory (default: plugins/sdd)")
    ap.add_argument("--skill", action="append", help="limit to this skill (repeatable)")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--max-turns", type=int, default=3)
    ap.add_argument("--model", help="pin the model, as a CI run should")
    ap.add_argument("-j", "--concurrency", type=int, default=2)
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--run", action="store_true", help="run claude plugin eval after writing the suite")
    args = ap.parse_args(argv)

    plugin_dir = (ROOT / args.plugin).resolve() if not Path(args.plugin).is_absolute() else Path(args.plugin)
    try:
        out, counts = build(plugin_dir, set(args.skill or []), args.max_turns)
    except (OSError, ValueError) as e:
        print(f"cannot build trigger suite: {e}", file=sys.stderr)
        return 2
    if not counts:
        print("no trigger-evals.json found" + (f" for {', '.join(args.skill)}" if args.skill else ""), file=sys.stderr)
        return 2
    total = sum(counts.values())
    print(f"wrote {total} case(s) for {len(counts)} skill(s) to {out}")
    for skill, n in counts.items():
        print(f"  {skill}: {n}")
    cmd = command(plugin_dir, args.runs, args.model, args.concurrency, args.threshold)
    print(f"{total * args.runs} agent run(s): " + " ".join(cmd))
    if not args.run:
        print("add --run to execute (spends tokens; add --trust-plugin yourself for an unattended run)")
        return 0
    if shutil.which("claude") is None:
        print("claude CLI not on PATH", file=sys.stderr)
        return 2
    return subprocess.run(cmd).returncode


if __name__ == "__main__":
    sys.exit(main())
