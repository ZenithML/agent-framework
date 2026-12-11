#!/usr/bin/env python3
"""Gate: skills that must trigger reliably ship a trigger-eval set that can catch a miss.

A skill only works if the model picks it, and the description is all the model
sees when it decides. Baseline evals (evals_present) check what a skill does
once loaded; they say nothing about whether it loads. The Agent Skills guidance
measures that with a set of realistic queries labelled should_trigger, about
half of them near-misses that share keywords with the skill but belong
elsewhere:
  https://agentskills.io/skill-creation/optimizing-descriptions

File: <skill>/evaluations/trigger-evals.json, a list of
  {"query": "...", "should_trigger": true}
  {"query": "...", "should_trigger": false, "routes_to": "<sibling skill>" | "none"}

Static checks, for skills listed in `trigger_evals_required` (a ratchet):
  - at least `trigger_evals_min_each` (default 5) positive and negative queries;
  - no placeholder or duplicate queries;
  - every negative says where the query belongs (`routes_to`), naming a real
    skill other than this one, or "none"; at least `trigger_evals_min_near_miss`
    (default 3) name a real sibling - negatives nobody would confuse with the
    skill test nothing;
  - across skills: one query cannot be a positive for two skills, and a
    negative that routes to skill B cannot be listed as a negative in B's own
    set. Either way the labels contradict each other.

Running the set against a model is separate and opt-in (scripts/trigger_evals_run.py):
it costs tokens and is non-deterministic, so it never runs in CI by default.
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import Report, config, repo_root, skill_files, skill_name

FILE = Path("evaluations") / "trigger-evals.json"
PLACEHOLDER = re.compile(r"^\s*(todo|tbd|xxx+|placeholder|\.\.\.)?\s*$", re.I)


def norm(query):
    return " ".join(str(query).lower().split())


def load(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return None, f"not valid JSON: {e}"
    if not isinstance(data, list):
        return None, "must be a JSON list of {query, should_trigger[, routes_to]} objects"
    return data, None


def main():
    root = repo_root()
    r = Report("trigger_evals")
    cfg = config(root)
    required = set(cfg.get("trigger_evals_required", []))
    min_each = int(cfg.get("trigger_evals_min_each", 5))
    min_near = int(cfg.get("trigger_evals_min_near_miss", 3))

    # One entry per skill name: the .claude/skills discovery link points at the
    # same plugin directories, so the same skill can be found twice.
    skills = {}
    for path in skill_files(root):
        skills.setdefault(skill_name(path), path.parent)
    if not required:
        print(f"  no skills listed in trigger_evals_required yet (of {len(skills)})")
        return 0

    sets = {}
    for name in sorted(required):
        if name not in skills:
            r.fail("scripts/checks/harness-config.json", f"trigger_evals_required names '{name}', which is not a skill")
            continue
        path = skills[name] / FILE
        rel = path.relative_to(root)
        if not path.exists():
            r.fail(skills[name].relative_to(root), f"{FILE.as_posix()} does not exist")
            continue
        data, err = load(path)
        if err:
            r.fail(rel, err)
            continue
        sets[name] = (rel, data)

        pos = neg = near = 0
        seen = set()
        for i, item in enumerate(data):
            where = f"[{i}]"
            if not isinstance(item, dict):
                r.fail(rel, f"{where} is not an object")
                continue
            query = item.get("query")
            if not isinstance(query, str) or PLACEHOLDER.match(query):
                r.fail(rel, f"{where} has no real query")
                continue
            if norm(query) in seen:
                r.fail(rel, f"{where} duplicates an earlier query: {query!r}")
            seen.add(norm(query))
            label = item.get("should_trigger")
            if not isinstance(label, bool):
                r.fail(rel, f"{where} should_trigger must be true or false")
                continue
            routes = item.get("routes_to")
            if label:
                pos += 1
                if routes is not None:
                    r.fail(rel, f"{where} routes_to is only for queries that should not trigger")
                continue
            neg += 1
            if routes is None:
                r.fail(rel, f"{where} should not trigger but names no routes_to (a sibling skill or \"none\")")
            elif not isinstance(routes, str):
                r.fail(rel, f"{where} routes_to must be a string")
            elif routes == name:
                r.fail(rel, f"{where} routes_to its own skill - label it should_trigger: true instead")
            elif routes != "none":
                if routes not in skills:
                    r.fail(rel, f"{where} routes_to '{routes}', which is not a skill")
                else:
                    near += 1

        if pos < min_each:
            r.fail(rel, f"{pos} should_trigger query(ies), needs at least {min_each}")
        if neg < min_each:
            r.fail(rel, f"{neg} should-not-trigger query(ies), needs at least {min_each}")
        if near < min_near:
            r.fail(rel, f"{near} near-miss negative(s) routed to a sibling skill, needs at least {min_near}")

    # Cross-skill consistency, over every set that parsed.
    positives, negatives = {}, {}
    for name, (rel, data) in sets.items():
        for item in data:
            if not isinstance(item, dict) or not isinstance(item.get("query"), str):
                continue
            key = norm(item["query"])
            if item.get("should_trigger") is True:
                if key in positives and positives[key] != name:
                    r.fail(rel, f"{item['query']!r} should trigger both '{positives[key]}' and '{name}'")
                positives.setdefault(key, name)
            elif item.get("should_trigger") is False:
                negatives.setdefault(key, set()).add(name)
    for name, (rel, data) in sets.items():
        for item in data:
            if not isinstance(item, dict) or item.get("should_trigger") is not False:
                continue
            target = item.get("routes_to")
            if not isinstance(target, str):
                continue
            key = norm(item.get("query", ""))
            if target != name and target in sets and target in negatives.get(key, set()):
                r.fail(rel, f"{item['query']!r} routes_to '{target}', but '{target}' lists it as should-not-trigger")
            owner = positives.get(key)
            if owner and owner != name and target != owner:
                r.fail(rel, f"{item['query']!r} routes_to '{target}', but '{owner}' claims it as should_trigger")

    print(f"  checked {len(sets)} trigger-eval set(s) of {len(required)} required")
    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
