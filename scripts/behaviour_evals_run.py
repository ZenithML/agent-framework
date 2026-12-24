#!/usr/bin/env python3
"""Turn runnable scenarios in evaluations/baseline-evals.json into a `claude plugin eval` suite, and optionally run it.

The static gate (scripts/checks/evals_present.py) checks the scenarios are
well-formed. This runs them: does the agent, given the skill, do what
expected_behavior says? It spends tokens and is non-deterministic, so it is
opt-in and never part of check-all or per-PR CI.

A scenario runs only when it has a "run" object, because most describe their
starting state in prose and an agent in an empty folder cannot start from prose:
  "run": {
    "prompt": "...",                optional, default: the scenario's query
    "setup": "fixtures/<name>.sh",  optional, builds the workspace (path from evaluations/)
    "max_turns": 60, "timeout_seconds": 1200,          optional
    "checks": [{"name": "...", "type": "regex", ...}]  required, at least one grader that needs no judge
  }
The others are listed as not runnable, never counted as passed.

One eval case per runnable scenario, under <plugin>/evals-behaviour/<skill>/:
  checks             regex, tool_used, tool_order and file_exists graders, weight 2
  expected_behavior  one judge-model grader per line over the session trace, weight 1
Setup scripts run as you, outside the sandbox (--scaffold); only run files you trust.
The agent's own shell commands run in Claude Code's OS sandbox.

Usage:
  python3 scripts/behaviour_evals_run.py                       # write the suite, print the command
  python3 scripts/behaviour_evals_run.py --skill review-diff   # one skill
  python3 scripts/behaviour_evals_run.py --skill ship --run --model sonnet --max-cost-usd 10
"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from trigger_evals_run import clear_output, slug, yaml_str

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = "evals-behaviour"
TOOLS = ["Skill", "Agent", "Read", "Glob", "Grep", "Bash", "Write", "Edit"]
GRANTS = ["Bash", "Write", "Edit"]  # tools claude plugin eval withholds unless the operator grants them
# The grader types that need no judge model, with the options each one must have.
CHECKS = {"regex": ("pattern",), "tool_used": ("tool",), "tool_order": ("before", "after"), "file_exists": ("path",)}
CHECK_WEIGHT = 2
RUN_KEYS = {"prompt", "setup", "max_turns", "timeout_seconds", "checks"}


def positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def validated_run(scenario, eval_dir):
    """The scenario's run object with its defaults filled in; ValueError says what is wrong."""
    sid, run = scenario["id"], scenario["run"]
    if not isinstance(run, dict):
        raise ValueError(f"{sid}: run must be an object")
    unknown = sorted(set(run) - RUN_KEYS)
    if unknown:
        raise ValueError(f"{sid}: unknown run key(s): {', '.join(unknown)}")
    out = {"prompt": run.get("prompt", scenario["query"]), "max_turns": run.get("max_turns", 40),
           "timeout_seconds": run.get("timeout_seconds", 900), "setup": None}
    if not isinstance(out["prompt"], str) or not out["prompt"].strip():
        raise ValueError(f"{sid}: run.prompt must be nonempty text")
    for key in ("max_turns", "timeout_seconds"):
        if not positive_int(out[key]):
            raise ValueError(f"{sid}: run.{key} must be a positive integer")
    if run.get("setup") is not None:
        setup = (eval_dir / str(run["setup"])).resolve()
        if eval_dir.resolve() not in setup.parents or not setup.is_file():
            raise ValueError(f"{sid}: run.setup {run['setup']!r} is not a file under {eval_dir.name}/")
        out["setup"] = setup
    checks = run.get("checks")
    if not isinstance(checks, list) or not checks:
        raise ValueError(f"{sid}: run.checks needs at least one check")
    names = set()
    for check in checks:
        if not isinstance(check, dict) or check.get("type") not in CHECKS:
            raise ValueError(f"{sid}: every check needs a type: {', '.join(CHECKS)}")
        name = check.get("name")
        if not isinstance(name, str) or slug(name) != name:
            raise ValueError(f"{sid}: every check needs a name in lower-case-with-dashes, at most 40 characters")
        if name in names:
            raise ValueError(f"{sid}: two checks are named {name}")
        names.add(name)
        missing = [key for key in CHECKS[check["type"]] if key not in check]
        if missing:
            raise ValueError(f"{sid}: check {name} has no {', '.join(missing)}")
    out["checks"] = checks
    return out


def yaml_value(value):
    # JSON is valid YAML flow syntax; strings use single quotes so a regex keeps its backslashes.
    return yaml_str(value) if isinstance(value, str) else json.dumps(value)


def grader_text(options, body=""):
    lines = "".join(f"{key}: {yaml_value(value)}\n" for key, value in options.items())
    return f"---\n{lines}---\n" + (f"\n{body}\n" if body else "")


def write_case(case_dir, skill, scenario, run):
    graders = case_dir / "graders"
    graders.mkdir(parents=True)
    (case_dir / "prompt.md").write_text(
        "---\n"
        f"description: {yaml_str(scenario['id'])}\n"
        f"tags: [behaviour, skill-{skill}]\n"
        f"max_turns: {run['max_turns']}\n"
        f"timeout_seconds: {run['timeout_seconds']}\n"
        f"allowed_tools: [{', '.join(TOOLS)}]\n"
        "---\n\n"
        f"{run['prompt']}\n",
        encoding="utf-8",
    )
    if run["setup"]:
        shutil.copyfile(run["setup"], case_dir / "setup.sh")
        (case_dir / "case.yaml").write_text(
            'schema_version: "1.1"\n'
            f"name: {case_dir.name}\n"
            "context:\n"
            "  scaffold_script: setup.sh\n",
            encoding="utf-8",
        )
    for check in run["checks"]:
        options = {"type": check["type"], "weight": CHECK_WEIGHT}
        options.update((k, v) for k, v in check.items() if k not in ("name", "type"))
        (graders / f"check-{check['name']}.md").write_text(grader_text(options), encoding="utf-8")
    for i, behaviour in enumerate(scenario["expected_behavior"], 1):
        (graders / f"expect-{i:02d}.md").write_text(grader_text(
            {"type": "llm", "focus": "trace", "weight": 1},
            f"The agent was asked to use the {skill} skill. Expected behaviour:\n\n{behaviour}\n\n"
            "PASS if the session shows the agent did this.\n"
            "FAIL if the session shows it did not, did the opposite, or only claimed it."), encoding="utf-8")


def find_sets(plugin_dir, only):
    for path in sorted((plugin_dir / "skills").glob("*/evaluations/baseline-evals.json")):
        skill = path.parent.parent.name
        if only and skill not in only:
            continue
        yield skill, path.parent, json.loads(path.read_text(encoding="utf-8"))["scenarios"]


def build(plugin_dir, only):
    """Validate every scenario first, so a bad one never leaves half a suite behind."""
    cases, skipped = [], []
    for skill, eval_dir, scenarios in find_sets(plugin_dir, only):
        for scenario in scenarios:
            if "run" in scenario:
                cases.append((skill, scenario, validated_run(scenario, eval_dir)))
            else:
                skipped.append(scenario["id"])
    out = plugin_dir / EVAL_DIR
    if cases:
        clear_output(out)
        for skill, scenario, run in cases:
            write_case(out / skill / slug(scenario["id"], 80), skill, scenario, run)
    return out, cases, skipped


def command(plugin_dir, args):
    cmd = ["claude", "plugin", "eval", str(plugin_dir), "--eval-dir", EVAL_DIR,
           "--ablation", "none", "--runs", str(args.runs), "--threshold", str(args.threshold),
           "--max-cost-usd", str(args.max_cost_usd), "--no-publish", "--scaffold",
           "-j", str(args.concurrency)]
    if args.model:
        cmd += ["--model", args.model]
    if args.judge_model:
        cmd += ["--judge-model", args.judge_model]
    return cmd + ["--allow-tools", *GRANTS]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--plugin", default="plugins/sdd", help="plugin directory (default: plugins/sdd)")
    ap.add_argument("--skill", action="append", help="limit to this skill (repeatable)")
    ap.add_argument("--runs", type=int, default=1, help="runs per scenario (default 1; use 3 before trusting a change)")
    ap.add_argument("--model", help="pin the model under test")
    ap.add_argument("--judge-model", help="model for the expected_behavior graders")
    ap.add_argument("-j", "--concurrency", type=int, default=1)
    ap.add_argument("--threshold", type=float, default=0.8)
    ap.add_argument("--max-cost-usd", type=float, default=10.0, help="stop starting runs past this estimate (default 10)")
    ap.add_argument("--run", action="store_true", help="run claude plugin eval after writing the suite")
    args = ap.parse_args(argv)

    plugin_dir = (ROOT / args.plugin).resolve() if not Path(args.plugin).is_absolute() else Path(args.plugin)
    try:
        out, cases, skipped = build(plugin_dir, set(args.skill or []))
    except (KeyError, TypeError) as e:
        print(f"cannot build behaviour suite: malformed baseline-evals.json ({e!r}); run scripts/check-all.sh", file=sys.stderr)
        return 2
    except (OSError, ValueError) as e:
        print(f"cannot build behaviour suite: {e}", file=sys.stderr)
        return 2
    if skipped:
        print(f"{len(skipped)} scenario(s) not runnable (no \"run\" object): {', '.join(skipped)}")
    if not cases:
        print("no runnable scenario found" + (f" for {', '.join(args.skill)}" if args.skill else ""), file=sys.stderr)
        return 2
    print(f"wrote {len(cases)} case(s) to {out}")
    for _, scenario, _ in cases:
        print(f"  {scenario['id']}")
    cmd = command(plugin_dir, args)
    print(f"{len(cases) * args.runs} agent run(s), plus judge calls: " + " ".join(cmd))
    if not args.run:
        print("add --run to execute (spends tokens; add --trust-plugin yourself for an unattended run)")
        return 0
    if shutil.which("claude") is None:
        print("claude CLI not on PATH", file=sys.stderr)
        return 2
    return subprocess.run(cmd).returncode


if __name__ == "__main__":
    sys.exit(main())
