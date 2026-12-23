#!/usr/bin/env python3
"""Gate: every skill ships real baseline evaluations.

The three-scenario shape is not decoration - happy path proves the skill
works, the gate proves it refuses, and the signature-failure scenario names
the mistake this specific skill is most likely to make. A file of TODO
placeholders satisfies a file-exists check while asserting nothing, so the
content is checked too.
"""

import json
import re
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import Report, config, repo_root, skill_files, skill_name

REQUIRED_FIELDS = ["schema_version", "skill", "skill_version_at_eval_creation", "purpose", "scenarios"]
REQUIRED_SCENARIOS = 3
ID_SUFFIXES = ["-001-happy-path", "-002-gate", "-003-"]
PLACEHOLDER = re.compile(r"^\s*(todo|tbd|xxx+|placeholder|\.\.\.)\s*$", re.I)


def real_text(value):
    return isinstance(value, str) and bool(value.strip()) and not PLACEHOLDER.match(value)


def main():
    root = repo_root()
    r = Report("evals_present")
    files = skill_files(root)
    names = {skill_name(path) for path in files}
    required = config(root).get("evals_required", sorted(names))
    if (not isinstance(required, list)
            or not all(isinstance(name, str) and name.strip() for name in required)):
        r.fail("scripts/checks/harness-config.json",
               "evals_required must be a list of nonempty skill names")
        return r.finish()
    required_skills = set(required)
    for name in sorted(required_skills - names):
        r.fail("scripts/checks/harness-config.json",
               f"evals_required names '{name}', which is not a discovered skill")
    covered = [s for s in files if skill_name(s) in required_skills]
    if not required_skills:
        print(f"  no skills listed in evals_required yet (of {len(files)}) - "
              "the list is a ratchet, add names as evals land")
        return r.finish()

    for skill_md in covered:
        name = skill_md.parent.name
        path = skill_md.parent / "evaluations" / "baseline-evals.json"
        rel = path.relative_to(root)
        if not path.exists():
            r.fail(skill_md.parent.relative_to(root), "evaluations/baseline-evals.json does not exist")
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            r.fail(rel, f"not valid JSON: {e}")
            continue

        if not isinstance(data, dict):
            r.fail(rel, "must be a JSON object")
            continue

        for field in REQUIRED_FIELDS:
            if field not in data:
                r.fail(rel, f"missing field '{field}'")

        if data.get("skill") and data["skill"] != name:
            r.fail(rel, f"skill '{data['skill']}' does not match directory '{name}'")

        for field in REQUIRED_FIELDS[:-1]:
            if field in data and not real_text(data[field]):
                r.fail(rel, f"'{field}' must be nonempty text, not a placeholder")

        scenarios = data.get("scenarios")
        if not isinstance(scenarios, list):
            r.fail(rel, "scenarios must be a JSON list")
            continue
        if len(scenarios) < REQUIRED_SCENARIOS:
            r.fail(rel, f"has {len(scenarios)} scenario(s), needs at least {REQUIRED_SCENARIOS}")

        for idx, sc in enumerate(scenarios):
            if not isinstance(sc, dict):
                r.fail(rel, f"scenario[{idx}] must be a JSON object")
                continue
            for field in ("id", "query", "expected_behavior"):
                if field not in sc:
                    r.fail(rel, f"scenario[{idx}] missing '{field}'")
            for field in ("id", "query"):
                if field in sc and not real_text(sc[field]):
                    r.fail(rel, f"scenario[{idx}] '{field}' must be nonempty text, not a placeholder")
            if "expected_behavior" in sc:
                behaviours = sc["expected_behavior"]
                if (not isinstance(behaviours, list) or not behaviours
                        or not all(real_text(b) for b in behaviours)):
                    r.fail(rel, f"scenario[{idx}] expected_behavior must be a nonempty list of real text")

        for i, suffix in enumerate(ID_SUFFIXES):
            if i < len(scenarios) and isinstance(scenarios[i], dict):
                sid = scenarios[i].get("id")
                if real_text(sid) and (not sid.startswith(name) or suffix not in sid):
                    r.fail(rel, f"scenario[{i}] id '{sid}' should be '{name}{suffix}...'")

        if len(scenarios) >= 3 and isinstance(scenarios[2], dict):
            third = scenarios[2].get("id")
            if real_text(third) and (third.endswith("-003-")
                                     or ("signature" not in third and third.count("-") < 3)):
                r.warn(rel, f"scenario[2] id '{third}' should name the actual failure mode, not a generic label")

    print(f"  checked {len(covered)} of {len(files)} skill(s) (evals_required)")
    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
