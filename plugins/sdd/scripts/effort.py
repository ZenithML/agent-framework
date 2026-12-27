#!/usr/bin/env python3
"""effort: how much one ship run does, with fix rounds and active minutes counted here.

Harness-agnostic (python3 standard library only). The state is `.review/effort.json`.

Usage:
  effort.py start [--effort E] [--profile P] [--pick E --reason R] [--config PATH]
                  [--paths P ...]      the files the change will touch: a sensitive one raises the level
                  [--change | --new]   change the level and keep what was used | drop an open run
  effort.py fit [--base REF] [--raise | --keep] [--config PATH]
                                  does the change still fit the level? raise the run, or keep it as the user said
  effort.py stage NAME            close the open stage and open NAME
  effort.py spend LOOP [--key K]  ask for one more fix round of LOOP (K: the task number)
  effort.py pause | resume        stop the clock while the run waits for the user (each pause is a stop)
  effort.py found [--stage S] [--fixed N --fix SHA ...] [--open N] [--test-gaps N] [--doc-points N]
                  [--false-alarms N] | --none
                                  record one review pass: what it found, fixes by their commits
  effort.py extend --minutes N    raise the time limit after the user agreed
  effort.py tokens N [--stage S]  add tokens the host reported to a stage
  effort.py finish                close the run
  effort.py show | render         print the settings | the Cost section of the PR description

  found: S is spec, plan, critique, qa, explore or review (default: the open stage). --fix needs --fixed.

  --effort and --profile are the user's flags. --pick is the session's own choice: a flag or
  pipeline.effort wins over it, and pipeline.profile fast or strict fixes it. A file that matches
  review.sensitivePaths raises every level that no flag set to thorough. A light run is for up to
  pipeline.lightMaxLines changed lines (default 200, added plus removed).

Exit:  0 ok, 1 the loop's rounds are used up, 2 usage or setup problem, 3 the time limit is reached,
       4 the change needs a higher level.
       `stage` still opens the stage on exit 3; `spend` counts nothing on exit 1 or 3.
"""
import argparse
import base64
import fnmatch
import json
import os
import subprocess
import sys
import time
from pathlib import Path

LEVELS = {
    "light": {"minutes": 60, "critique_scope": "off", "explore": "off", "second_opinion": False,
              "doc_lines": None, "session_reasoning": "medium"},
    "standard": {"minutes": 180, "critique_scope": "whole change up to 3 tasks, else per task",
                 "explore": "when a UI or a command a person runs changed", "second_opinion": False,
                 "doc_lines": 120, "session_reasoning": "high"},
    "thorough": {"minutes": 360, "critique_scope": "per task", "explore": "on",
                 "second_opinion": True, "doc_lines": None, "session_reasoning": "high"},
}
FITS = {"fast": ("light",), "standard": ("standard", "thorough"),
        "strict": ("thorough", "standard")}  # the first one is the profile's default
SAME = {"design-gate": 2, "test-gate": 2, "boundary-gate": 2, "readonly-gate": 1, "mutation-gate": 2,
        "red-test": 2, "code-critic": 2, "review": 1, "pre-pr": 3, "ci": 3}
CAPS = {"light": {**SAME, "spec-critic": 0, "design-critic": 0, "qa": 0},
        "standard": {**SAME, "spec-critic": 1, "design-critic": 1, "qa": 2},
        "thorough": {**SAME, "spec-critic": 2, "design-critic": 2, "qa": 3}}
LOOP_STAGE = {"spec-critic": "spec", "design-critic": "plan", "design-gate": "plan",
              "test-gate": "implement", "boundary-gate": "implement", "readonly-gate": "implement",
              "mutation-gate": "implement", "red-test": "implement", "code-critic": "critique",
              "qa": "qa", "review": "review", "pre-pr": "publish", "ci": "publish"}
PER_TASK = ("test-gate", "boundary-gate", "readonly-gate", "mutation-gate", "red-test", "code-critic", "qa")
STAGES = ("readiness", "spec", "plan", "implement", "critique", "qa", "explore", "proof", "review",
          "refresh", "publish")
FOUND_STAGES = ("spec", "plan", "critique", "qa", "explore", "review")
FOUND_COUNTS = (("fixed", "fixed", "fixed"), ("open", "open", "open"), ("test_gaps", "test gap", "test gaps"),
                ("doc_points", "doc point", "doc points"), ("false_alarms", "false alarm", "false alarms"))
STATE = ".review/effort.json"
DEFAULT_CONFIG = ".claude/sdd/config.json"
LIGHT_MAX_LINES = 200  # of 702 merged pull requests, larger ones needed a later fix about twice as often


class UsageError(Exception):
    """Bad arguments, config or state (exit 2)."""


def now():
    return time.time()


def branch():
    """The checked-out branch, or None outside git or on a detached HEAD."""
    try:
        r = subprocess.run(["git", "symbolic-ref", "--short", "-q", "HEAD"], capture_output=True,
                           encoding="utf-8", errors="replace")
    except OSError:
        return None
    return r.stdout.strip() or None


# ---- resolving the level ----------------------------------------------------

def read_config(path):
    path = Path(path)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise UsageError(f"config is not valid JSON: {path}")
    return data if isinstance(data, dict) else {}


def section(config, name):
    value = config.get(name)
    return value if isinstance(value, dict) else {}


def pipeline_choice(config):
    """(pipeline.effort or None for auto, pipeline.profile or None) from the config."""
    pipeline = section(config, "pipeline")
    effort, profile = pipeline.get("effort", "auto"), pipeline.get("profile")
    if effort != "auto" and effort not in tuple(LEVELS):
        raise UsageError(f"pipeline.effort must be auto, light, standard or thorough, not {effort!r}")
    if profile is not None and profile not in tuple(FITS):
        raise UsageError(f"pipeline.profile must be fast, standard or strict, not {profile!r}")
    return (None if effort == "auto" else effort), profile


def risk_settings(config):
    """(review.sensitivePaths, pipeline.lightMaxLines) from the config."""
    globs = section(config, "review").get("sensitivePaths", [])
    if not isinstance(globs, list) or not all(isinstance(g, str) for g in globs):
        raise UsageError("review.sensitivePaths must be a list of glob strings")
    limit = section(config, "pipeline").get("lightMaxLines", LIGHT_MAX_LINES)
    if not is_count(limit) or limit == 0:
        raise UsageError(f"pipeline.lightMaxLines must be a whole number above 0, not {limit!r}")
    return globs, limit


def resolve(effort, profile, pick, cfg_effort, cfg_profile):
    """(effort, profile, source, note). Flags win over the config, the config over the pick."""
    if profile:
        if effort and effort not in FITS[profile]:
            raise UsageError(f"--effort {effort} does not fit --profile {profile}")
        if effort:
            return effort, profile, "flag", None
        level = cfg_effort if cfg_effort in FITS[profile] else FITS[profile][0]
        return level, profile, "flag", None
    chosen, source = (effort, "flag") if effort else (cfg_effort, "config")
    if chosen:
        if chosen == "light" and cfg_profile == "strict":
            raise UsageError("effort light does not fit profile strict; "
                             "pass --profile fast to lower the risk profile for this run")
        if chosen == "light":
            return chosen, "fast", source, None
        return chosen, "strict" if cfg_profile == "strict" else "standard", source, None
    if not pick:
        profile = cfg_profile or "standard"
        return FITS[profile][0], profile, "config" if cfg_profile else "default", None
    if cfg_profile not in ("fast", "strict"):  # standard is the default, so writing it down fixes nothing
        return pick, "fast" if pick == "light" else "standard", "picked", None
    level = FITS[cfg_profile][0]
    note = None if level == pick else f"changed from {pick} by pipeline.profile {cfg_profile}"
    return level, cfg_profile, "picked", note


def rank(level):
    return tuple(LEVELS).index(level)


def raised_profile(profile):
    return "standard" if profile == "fast" else profile


# ---- risk and size ----------------------------------------------------------

def matches_glob(path, glob):
    """The rule of gate-tests.py: `*` crosses `/`, a leading `**/` also matches at the root, and a
    glob without `/` also matches the file name."""
    return (fnmatch.fnmatchcase(path, glob)
            or (glob.startswith("**/") and fnmatch.fnmatchcase(path, glob[3:]))
            or ("/" not in glob and fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], glob)))


def sensitive(files, globs):
    """[(file, the first glob it matches)], in file order."""
    found = ((f, next((g for g in globs if matches_glob(f, g)), None)) for f in files)
    return [(f, g) for f, g in found if g is not None]


def shown(path):
    """A file name for one line of output: newlines and bytes that are not UTF-8 are escaped."""
    return path.replace("\n", "\\n").encode("utf-8", "backslashreplace").decode("utf-8")


def sensitive_reason(hits):
    return "; ".join(f"{shown(path)} matches review.sensitivePaths {glob}" for path, glob in hits)


def expected_paths(paths, root):
    """Paths as typed, from the repository root. Each is also tried as a folder."""
    out = []
    for path in paths:
        path = os.path.relpath(path, root) if os.path.isabs(path) else os.path.normpath(path)
        path = path.replace(os.sep, "/")
        out += [path, path + "/"]
    return out


def git(*args, cwd=None):
    """The output of a git command, or None when it failed."""
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, encoding="utf-8",
                           errors="surrogateescape")
    except OSError:
        return None
    return r.stdout if r.returncode == 0 else None


def repo_root():
    return (git("rev-parse", "--show-toplevel") or "").rstrip("\n") or None


def merge_base(base, config):
    """The commit where this work left the branch it will merge into."""
    if base:
        refs = [base]
    else:
        branching = section(config, "branching")
        names = [branching.get("devBranch"), branching.get("mainBranch") or "main"]
        refs = [ref for name in names if isinstance(name, str) and name for ref in (f"origin/{name}", name)]
    ref = next((r for r in refs if commit_sha(r)), None)
    if ref is None:
        raise UsageError(f"no branch to compare with (tried {', '.join(refs)}): pass --base REF")
    found = git("merge-base", ref, "HEAD")
    if not found:
        raise UsageError(f"no common commit with {ref}: pass --base REF")
    return found.strip()


def count_lines(path):
    """The lines of a new file as git counts them: 0 for a binary file, 1 for a link."""
    try:
        if path.is_symlink():
            return 1
        data = path.read_bytes()
    except OSError:
        return 0
    if b"\0" in data[:8000]:
        return 0
    return data.count(b"\n") + (bool(data) and not data.endswith(b"\n"))


def changed(base, root):
    """(files, changed lines) since base, with uncommitted edits and new files. A moved file is listed under
    both names and counts only its edits, as on a pull request."""
    diff = git("diff", "--numstat", "-z", "--find-renames", "--no-ext-diff", "--no-textconv", "--no-relative",
               base, "--", cwd=root)
    new = git("ls-files", "--others", "--exclude-standard", "-z", cwd=root)
    if diff is None or new is None:
        raise UsageError("git could not list the change")
    files, lines = [], 0
    rows = iter(diff.split("\0")[:-1])
    for row in rows:
        added, removed, name = row.split("\t", 2)
        lines += sum(int(n) for n in (added, removed) if n != "-")
        files += [name] if name else [next(rows), next(rows)]  # a move has its two names in the next fields
    for name in new.split("\0")[:-1]:
        files.append(name)
        lines += count_lines(Path(root, name))
    return files, lines


# ---- state ------------------------------------------------------------------

def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def found_ok(found):
    return isinstance(found, dict) and all(
        k in FOUND_STAGES and isinstance(v, dict) and is_count(v.get("passes"))
        and all(is_count(v.get(name)) for name, _, _ in FOUND_COUNTS)
        and isinstance(v.get("fixes"), list) and all(isinstance(x, str) for x in v["fixes"])
        for k, v in found.items())


def kept_ok(kept):
    return (isinstance(kept, dict) and isinstance(kept.get("size"), bool) and isinstance(kept.get("paths"), list)
            and all(isinstance(p, str) for p in kept["paths"]))


def well_formed(s):
    return (isinstance(s, dict) and s.get("version") == 1
            and s.get("effort") in tuple(LEVELS) and s.get("profile") in tuple(FITS)
            and all(is_number(s.get(k)) for k in ("minutes", "active", "waited", "ticked_at"))
            and isinstance(s.get("paused"), bool) and isinstance(s.get("finished"), bool)
            and (s.get("stage") is None or s.get("stage") in STAGES)
            and isinstance(s.get("rounds"), dict)
            and all(isinstance(v, int) for v in s["rounds"].values())
            and isinstance(s.get("source"), str)
            and all(k in s and (s[k] is None or isinstance(s[k], str)) for k in ("reason", "branch"))
            and isinstance(s.get("stages"), dict)
            and all(k in STAGES and isinstance(v, dict) and is_number(v.get("seconds"))
                    and (v.get("tokens") is None or is_number(v["tokens"]))
                    for k, v in s["stages"].items())
            and ("stops" not in s or is_count(s["stops"]))
            and ("found" not in s or found_ok(s["found"]))
            and ("kept" not in s or kept_ok(s["kept"])))


def load(path):
    if not path.exists():
        raise UsageError(f"no run recorded at {path}: run `effort.py start` first")
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise UsageError(f"not valid JSON: {path}")
    if not well_formed(state):
        raise UsageError(f"not a version 1 effort state: {path}")
    state.setdefault("stops", 0)  # states written before 0.31.0 have neither key
    state.setdefault("found", {})
    state.setdefault("kept", {"size": False, "paths": []})  # since 0.33.0
    return state


def save(path, state):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        ignore = path.parent / ".gitignore"
        text = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
        if "*" not in [line.strip() for line in text.splitlines()]:
            ignore.write_text(text + ("\n" if text and not text.endswith("\n") else "") + "*\n",
                              encoding="utf-8")
        tmp = path.parent / f".effort-{os.getpid()}.tmp"
        tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        raise UsageError(f"cannot write {path}: {exc}")


def tick(state):
    """Add the time since the last call to the open stage, or to the waiting time when paused."""
    if state["finished"]:
        return
    current = now()
    gap = max(0.0, current - state["ticked_at"])  # a clock set back must not remove time
    state["ticked_at"] = current
    if state["paused"]:
        state["waited"] += gap
        return
    state["active"] += gap
    if state["stage"]:
        state["stages"][state["stage"]]["seconds"] += gap


def open_run(path):
    state = load(path)
    if state["finished"]:
        raise UsageError("this run is finished: run `effort.py start` for a new one")
    tick(state)
    return state


def over_time(state):
    return state["active"] >= state["minutes"] * 60


def time_line(state):
    return f"{round(state['active'] / 60)} of {round(state['minutes'])} minutes used"


def settings(state):
    level = LEVELS[state["effort"]]
    strict = state["profile"] == "strict"
    return {"branch": state["branch"], "effort": state["effort"], "profile": state["profile"], "source": state["source"],
            "reason": state["reason"], "minutes": state["minutes"],
            "critique_scope": "per task" if strict else level["critique_scope"],
            "explore": level["explore"], "second_opinion": level["second_opinion"] or strict,
            "doc_lines": level["doc_lines"], "session_reasoning": level["session_reasoning"],
            "rounds": CAPS[state["effort"]]}


def harness_version(scripts=Path(__file__).resolve().parent):
    """The harness version beside the scripts folder: a flat install's sdd/.harness-version, else the
    plugin's .claude-plugin/plugin.json, else None."""
    stamp = scripts.parent / "sdd" / ".harness-version"
    try:
        if stamp.is_file() and stamp.read_text(encoding="utf-8").strip():
            return stamp.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    try:
        version = json.loads((scripts.parent / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
        return version if isinstance(version, str) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def commit_sha(ref):
    """The full sha of a commit in the repository, or None."""
    if ref.startswith("-"):
        return None
    try:
        r = subprocess.run(["git", "rev-parse", "--verify", "-q", f"{ref}^{{commit}}"], capture_output=True,
                           encoding="utf-8", errors="replace")
    except OSError:
        return None
    if r.returncode != 0:
        return None
    return r.stdout.strip() or None


# ---- commands ---------------------------------------------------------------

def cmd_start(args):
    path = Path(args.state)
    old = None
    if args.change:
        old = open_run(path)
    elif path.exists() and not args.new:
        found = load(path)
        if not found["finished"]:
            raise UsageError(f"a run is already open on branch {found['branch']}: carry on with it, "
                             "or pass --new to drop it")
    config, warnings = read_config(args.config), []
    cfg_effort, cfg_profile = pipeline_choice(config)
    if old and old["profile"] == "strict":  # only --profile takes strict away from an open run
        cfg_profile = "strict"
    effort, profile, source, note = resolve(args.effort, args.profile, args.pick, cfg_effort, cfg_profile)
    if args.paths:
        globs, _ = risk_settings(config)
        hits = sensitive(expected_paths(args.paths, repo_root() or os.getcwd()), globs)
        if hits and effort != "thorough":
            if source == "flag":
                warnings.append(f"{sensitive_reason(hits[:1])}, and the level stays {effort} because a flag set it")
            else:
                note = "; ".join(filter(None, (note, f"raised from {effort}: {sensitive_reason(hits[:1])}")))
                effort, profile = "thorough", raised_profile(profile)
    if old and rank(effort) < rank(old["effort"]):
        if source == "flag":
            warnings.append(f"lowered from {old['effort']} to {effort} by a flag")
        else:
            effort, profile, source = old["effort"], old["profile"], old["source"]
            args.reason, note = old["reason"], None
    reason = "; ".join(r for r in ((args.reason or "").strip(), note) if r) or None
    current = now()
    state = {"version": 1, "effort": effort, "profile": profile, "source": source, "reason": reason,
             "minutes": LEVELS[effort]["minutes"], "active": 0.0, "waited": 0.0, "ticked_at": current,
             "paused": False, "finished": False, "stage": None, "stages": {}, "rounds": {},
             "branch": branch(), "stops": 0, "found": {},
             "kept": {"size": False, "paths": []}}
    if old:  # a new level gives a new limit, never the used time, rounds, stops or findings back
        state.update({k: old[k] for k in ("active", "waited", "stage", "stages", "rounds", "stops", "found", "kept")})
        if rank(effort) >= rank(old["effort"]):
            state["minutes"] = max(state["minutes"], old["minutes"])  # time the user granted stays
    save(path, state)
    announce(state)
    for warning in warnings:
        print(f"NOTE: {warning}")
    return 0


def announce(state):
    because = f": {state['reason']}" if state["reason"] else ""
    print(f"[Ship] Effort: {state['effort']}, profile {state['profile']} ({state['source']}){because}")
    print(json.dumps(settings(state), indent=2))


def cmd_fit(args):
    path = Path(args.state)
    state = open_run(path)
    config = read_config(args.config)
    globs, limit = risk_settings(config)
    root = repo_root()
    if root is None:
        raise UsageError("not inside a git repository")
    files, lines = changed(merge_base(args.base, config), root)
    kept = state["kept"]
    hits = [h for h in sensitive(files, globs) if h[0] not in kept["paths"]] if state["effort"] != "thorough" else []
    too_big = state["effort"] == "light" and lines > limit and not kept["size"]
    if not hits and not too_big:
        print(f"FITS {state['effort']}: {lines} changed lines")
        return 0
    level = "thorough" if hits else "standard"
    why = "; ".join(filter(None, (sensitive_reason(hits),  # everything --keep would cover
                                  f"{lines} changed lines, and light is for up to {limit}" if too_big else "")))
    if state["source"] == "flag":
        print(f"NOTE: {why}; the level stays {state['effort']} because a flag set it")
        return 0
    if args.keep:
        state["kept"] = {"size": kept["size"] or too_big, "paths": kept["paths"] + [f for f, _ in hits]}
        save(path, state)
        print(f"KEPT {state['effort']}: {why}")
        return 0
    if args.up:
        state.update(effort=level, profile=raised_profile(state["profile"]), source="raised", reason=why,
                     minutes=max(state["minutes"], LEVELS[level]["minutes"]))
        save(path, state)
        announce(state)
        return 0
    print(f"RAISE to {level}: {why}")
    return 4


def cmd_stage(args):
    path = Path(args.state)
    state = open_run(path)
    state["stage"], state["paused"] = args.name, False
    state["branch"] = branch()  # `start` runs before the feature branch exists
    state["stages"].setdefault(args.name, {"seconds": 0.0, "tokens": None})
    save(path, state)
    print(f"{args.name}: {time_line(state)}")
    if over_time(state):
        print("TIME: the time limit is reached")
        return 3
    return 0


def cmd_spend(args):
    path = Path(args.state)
    state = open_run(path)
    if state["paused"]:
        raise UsageError("the run is paused: run `effort.py resume` first")
    if args.key and args.loop not in PER_TASK:
        raise UsageError(f"{args.loop} runs once per change: no --key")
    key = f"{args.loop}:{args.key}" if args.key else args.loop
    used, cap = state["rounds"].get(key, 0), CAPS[state["effort"]][args.loop]
    code = 1 if used >= cap else 3 if over_time(state) else 0
    if code == 0:
        state["rounds"][key] = used + 1
    save(path, state)
    print({0: f"OK: {key} round {used + 1} of {cap}",
           1: f"CAP: {key} has used its {cap} round(s) at effort {state['effort']}",
           3: f"TIME: no more fix rounds, {time_line(state)}"}[code])
    return code


def cmd_pause(args):
    path = Path(args.state)
    state = open_run(path)
    if args.cmd == "pause" and not state["paused"]:
        state["stops"] += 1
    state["paused"] = args.cmd == "pause"
    save(path, state)
    print(f"{args.cmd}d: {time_line(state)}")
    return 0


def cmd_extend(args):
    path = Path(args.state)
    state = open_run(path)
    # Count from now when the run is already past its limit, so the user gets the time they agreed to.
    state["minutes"] = max(state["minutes"], state["active"] / 60) + args.minutes
    save(path, state)
    print(f"extended: {time_line(state)}")
    return 0


def cmd_tokens(args):
    path = Path(args.state)
    state = open_run(path)
    name = args.stage or state["stage"]
    if name is None:
        raise UsageError("no stage is open: pass --stage")
    row = state["stages"].setdefault(name, {"seconds": 0.0, "tokens": None})
    row["tokens"] = (row["tokens"] or 0) + args.count
    save(path, state)
    print(f"{name}: {row['tokens']} tokens")
    return 0


def cmd_found(args):
    path = Path(args.state)
    state = open_run(path)
    name = args.stage or state["stage"]
    if name not in FOUND_STAGES:
        raise UsageError("no review stage is open: pass --stage " + "|".join(FOUND_STAGES))
    counts = {"fixed": args.fixed or 0, "open": args.open or 0, "test_gaps": args.test_gaps or 0,
              "doc_points": args.doc_points or 0, "false_alarms": args.false_alarms or 0}
    if args.none and any(counts.values()):
        raise UsageError("--none is a pass that found nothing: drop the counts")
    if not args.none and not any(counts.values()):
        raise UsageError("no count above 0: pass the counts, or --none when the pass found nothing")
    if args.fix and not counts["fixed"]:
        raise UsageError("--fix names the commit of a fixed bug: pass --fixed 1 or more with it")
    if counts["fixed"] and not args.fix:
        raise UsageError("--fixed needs --fix <commit> for each fix")
    shas = []
    for ref in args.fix:
        sha = commit_sha(ref)
        if sha is None:
            raise UsageError(f"not a commit in this repository: {ref}")
        shas.append(sha)
    entry = state["found"].setdefault(name, {"passes": 0, **{k: 0 for k, _, _ in FOUND_COUNTS}, "fixes": []})
    entry["passes"] += 1
    for key, value in counts.items():
        entry[key] += value
    for sha in shas:
        if sha not in entry["fixes"]:
            entry["fixes"].append(sha)
    save(path, state)
    print(f"{name}: {found_text(entry)}")
    return 0


def cmd_finish(args):
    path = Path(args.state)
    state = open_run(path)
    state["finished"] = True
    save(path, state)
    print(f"finished: {time_line(state)}")
    return 0


def cmd_show(args):
    print(json.dumps(settings(load(Path(args.state))), indent=2))
    return 0


def found_text(entry):
    parts = [f"{entry[k]} {one if entry[k] == 1 else many}" for k, one, many in FOUND_COUNTS if entry[k]]
    return f"{', '.join(parts) or 'nothing'} ({entry['passes']} pass{'' if entry['passes'] == 1 else 'es'})"


def render_text(state):
    rounds = {}
    for key, count in state["rounds"].items():
        stage = LOOP_STAGE.get(key.split(":", 1)[0])
        rounds[stage] = rounds.get(stage, 0) + count
    names = [s for s in STAGES if s in state["stages"] or s in rounds or s in state["found"]]
    waited = round(state["waited"] / 60)
    lines = ["### Cost", "",
             f"Effort `{state['effort']}`, profile `{state['profile']}`: {time_line(state)}"
             + (f", plus {waited} waiting for the user." if waited else "."), "",
             "| Stage | Minutes | Fix rounds | Tokens | Found |", "|---|---|---|---|---|"]
    rows = []
    for name in names:
        row = state["stages"].get(name, {"seconds": 0.0, "tokens": None})
        minutes, tokens = round(row["seconds"] / 60, 1), row["tokens"]
        entry = state["found"].get(name)
        if entry:
            found = {"p": entry["passes"], "x": entry["fixed"], "o": entry["open"], "g": entry["test_gaps"],
                     "d": entry["doc_points"], "a": entry["false_alarms"],
                     "c": [sha[:7] for sha in entry["fixes"]]}
            shown = found_text(entry)
        else:
            found = None
            shown = "not recorded" if name in FOUND_STAGES else "-"
        rows.append({"s": name, "m": minutes, "r": rounds.get(name, 0), "k": tokens, "f": found})
        lines.append(f"| {name} | {minutes} | {rounds.get(name, 0)} "
                     f"| {'not reported' if tokens is None else format(tokens, ',')} | {shown} |")
    payload = {"v": 1, "effort": state["effort"], "profile": state["profile"],
               "limit": state["minutes"], "active": round(state["active"] / 60, 1),
               "waited": round(state["waited"] / 60, 1), "stops": state["stops"],
               "harness": harness_version(), "stages": rows}
    encoded = base64.b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode()
    return "\n".join([*lines, f"<!-- sdd-cost:v1:{encoded} -->"]) + "\n"


def cmd_render(args):
    path = Path(args.state)
    if path.exists():
        state = load(path)
        if state["branch"] == branch():  # another branch's cost does not belong on this one's PR
            tick(state)  # in memory only: count the stage that is still open
            sys.stdout.write(render_text(state))
    return 0


# ---- CLI --------------------------------------------------------------------

def positive(text):
    value = int(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be above zero")
    return value


def count(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def build_parser():
    ap = argparse.ArgumentParser(prog="effort.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--state", default=STATE, help=f"state file (default: {STATE})")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("start", help="resolve the level and start the clock")
    p.add_argument("--effort", choices=tuple(LEVELS))
    p.add_argument("--profile", choices=tuple(FITS))
    p.add_argument("--pick", choices=tuple(LEVELS))
    p.add_argument("--reason")
    p.add_argument("--config", default=os.environ.get("SDD_CONFIG") or DEFAULT_CONFIG)
    p.add_argument("--paths", nargs="+", metavar="PATH", help="files the change is expected to touch")
    again = p.add_mutually_exclusive_group()
    again.add_argument("--change", action="store_true", help="change the level of the open run")
    again.add_argument("--new", action="store_true", help="drop a run that is still open")
    p.set_defaults(func=cmd_start)
    p = sub.add_parser("fit", help="does the change still fit the level?")
    p.add_argument("--base", help="the branch it will merge into (default: devBranch, else mainBranch)")
    p.add_argument("--config", default=os.environ.get("SDD_CONFIG") or DEFAULT_CONFIG)
    answer = p.add_mutually_exclusive_group()
    answer.add_argument("--raise", dest="up", action="store_true", help="raise the open run when it does not fit")
    answer.add_argument("--keep", action="store_true", help="the user said to stay at this level")
    p.set_defaults(func=cmd_fit)
    p = sub.add_parser("stage", help="open a stage")
    p.add_argument("name", choices=STAGES)
    p.set_defaults(func=cmd_stage)
    p = sub.add_parser("found", help="record one review pass: what it found")
    p.add_argument("--stage", choices=FOUND_STAGES)
    p.add_argument("--fixed", type=count)
    p.add_argument("--fix", action="append", default=[], metavar="SHA", help="a commit that fixed bugs")
    p.add_argument("--open", type=count)
    p.add_argument("--test-gaps", type=count)
    p.add_argument("--doc-points", type=count)
    p.add_argument("--false-alarms", type=count)
    p.add_argument("--none", action="store_true", help="the pass found nothing")
    p.set_defaults(func=cmd_found)
    p = sub.add_parser("spend", help="ask for one more fix round")
    p.add_argument("loop", choices=sorted(LOOP_STAGE))
    p.add_argument("--key", type=positive, help="the task number, for loops that run per task")
    p.set_defaults(func=cmd_spend)
    for name in ("pause", "resume"):
        sub.add_parser(name).set_defaults(func=cmd_pause)
    p = sub.add_parser("extend", help="raise the time limit")
    p.add_argument("--minutes", type=positive, required=True)
    p.set_defaults(func=cmd_extend)
    p = sub.add_parser("tokens", help="add tokens to a stage")
    p.add_argument("count", type=positive)
    p.add_argument("--stage", choices=STAGES)
    p.set_defaults(func=cmd_tokens)
    for name, func in (("finish", cmd_finish), ("show", cmd_show), ("render", cmd_render)):
        sub.add_parser(name).set_defaults(func=func)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except UsageError as exc:
        print(f"effort: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
