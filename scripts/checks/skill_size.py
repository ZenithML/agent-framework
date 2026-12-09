#!/usr/bin/env python3
"""Gate: every SKILL.md stays within the line budget for a skill.

A skill's whole SKILL.md enters the context window as soon as the skill
triggers, and stays there. Anthropic's skill-authoring guidance and the Agent
Skills specification both put the ceiling at 500 lines, and say to move detail
into reference files loaded on demand (progressive disclosure):
  https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices
  https://agentskills.io/specification

`skill_max_lines` in harness-config.json sets the ceiling (default 500).
A skill already over it when the gate arrived is listed in
`skill_size_allowances` with its line count at that time. The allowance only
shrinks:
  - the file may not grow past its allowance;
  - an allowance larger than the merge base's value for that skill is refused;
  - an allowance the skill no longer needs (it fits the ceiling, or the skill
    is gone) fails, so it gets deleted rather than kept as headroom.
"""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import Report, config, merge_base_show, repo_root, skill_files, skill_name

DEFAULT_MAX_LINES = 500
CONFIG_REL = "scripts/checks/harness-config.json"


def line_count(path):
    return len(path.read_text(encoding="utf-8").splitlines())


def validate_config(cfg, r, context=""):
    """Reject malformed numeric limits rather than silently changing the ratchet."""
    location = f"{CONFIG_REL}{context}"
    if not isinstance(cfg, dict):
        r.fail(location, "configuration must be a JSON object")
        return None
    ceiling = cfg.get("skill_max_lines", DEFAULT_MAX_LINES)
    if type(ceiling) is not int or ceiling <= 0:
        r.fail(location, "skill_max_lines must be a positive integer")
        return None
    allowances = cfg.get("skill_size_allowances", {})
    if not isinstance(allowances, dict):
        r.fail(location, "skill_size_allowances must be a JSON object")
        return None
    valid = True
    for name, value in allowances.items():
        if type(value) is not int or value <= 0:
            r.fail(location, f"skill_size_allowances['{name}'] must be a positive integer")
            valid = False
    return (ceiling, allowances) if valid else None


def main():
    root = repo_root()
    r = Report("skill_size")
    try:
        cfg = config(root)
    except (OSError, ValueError) as e:
        r.fail(CONFIG_REL, f"cannot read configuration: {e}")
        return r.finish()
    limits = validate_config(cfg, r)
    if limits is None:
        return r.finish()
    ceiling, allowances = limits
    files = skill_files(root, cfg)
    if not files:
        print("  no skills found")
        return 0

    seen = set()
    over = 0
    for path in files:
        rel = path.relative_to(root)
        name = skill_name(path)
        seen.add(name)
        lines = line_count(path)
        allowance = allowances.get(name)
        if allowance is None:
            if lines > ceiling:
                r.fail(rel, f"{lines} lines, over the {ceiling}-line ceiling - move detail into "
                            "reference files the skill links to and loads on demand")
            continue
        over += 1
        if lines > allowance:
            r.fail(rel, f"{lines} lines, over its allowance of {allowance} - the allowance "
                        "records a legacy size and only shrinks")
        elif lines <= ceiling:
            r.fail(CONFIG_REL, f"skill_size_allowances['{name}'] is no longer needed "
                               f"({lines} lines fits the {ceiling}-line ceiling) - delete it")

    for name in sorted(set(allowances) - seen):
        r.fail(CONFIG_REL, f"skill_size_allowances['{name}'] names no skill - delete it")

    base_text = merge_base_show(root, CONFIG_REL)
    if base_text:
        try:
            base_cfg = json.loads(base_text)
        except json.JSONDecodeError as e:
            r.fail(CONFIG_REL, f"invalid JSON at merge base: {e}")
            return r.finish()
        base_limits = validate_config(base_cfg, r, " at merge base")
        if base_limits is None:
            return r.finish()
        # Before this gate existed there was no allowance list to ratchet against.
        if "skill_size_allowances" in base_cfg:
            _, base = base_limits
            for name, value in sorted(allowances.items()):
                if name not in base:
                    r.fail(CONFIG_REL, f"skill_size_allowances['{name}'] is new - a skill over "
                                       f"the {ceiling}-line ceiling gets split, not an allowance")
                elif value > base[name]:
                    r.fail(CONFIG_REL, f"skill_size_allowances['{name}'] raised from "
                                       f"{base[name]} to {value} - allowances only shrink")

    print(f"  checked {len(files)} skill(s) against a {ceiling}-line ceiling; "
          f"{over} on a shrinking allowance")
    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
