#!/usr/bin/env python3
"""ledger: record each verification stage against the commit it ran on, and check the record.

Harness-agnostic (python3 standard library only). The ledger is `.review/ledger.json`, an
append-only list of stage results. Writers hold an exclusive lock on `.review/ledger.lock`
(fcntl.flock on POSIX, msvcrt.locking on Windows) and replace the file whole, so two gates that
record at once keep both entries and readers never see a partial file.

Usage:
  ledger.py record --stage S --status {ran,skipped,failed} [--exit N] [--reason R]
                   [--output F] [--profile P] [--ledger PATH]
  ledger.py render [--unverified REASON] [--ledger PATH]
  ledger.py check [--profile P] [--head SHA] [--config PATH]   (default config: $SDD_CONFIG,
                                                              else .claude/sdd/config.json)
                  [--ledger PATH | --from-body FILE]

  record  append one stage result for HEAD. The head commit, the dirty flag and the time come
          from git; a skipped stage needs --reason, a ran stage needs --exit.
  render  print the Verification section: what was checked in one line, one line for each stage a reader
          should know about, the latest entry per stage as a folded table, then a line
          `<!-- sdd-ledger:v1:<base64> -->` that `check --from-body` reads in CI. In a ship run (the
          readiness entry names a profile) with a required stage that did not pass, it prints no section
          and exits 1. --unverified prints it with the user's reason on top.
  check   fail unless every stage the profile requires passed at HEAD (or at --head). The
          profile defaults to the latest readiness entry's profile; with neither, readiness is
          required too. --from-body reads the embedded line from a PR body (a GitHub event JSON
          or plain text). Prints one FAIL: line per failing stage, or OK: <n> stages at <sha>.

Exit:  0 ok, 1 check failed, 2 usage, bad input, or a ledger or body that cannot be read.
"""
import argparse
import base64
import contextlib
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

STAGES = ("readiness", "test", "lint", "design", "tests-ran", "tests-readonly", "critique", "qa", "explore",
          "proof", "review", "pre-pr", "known-failures")
STATUSES = ("ran", "skipped", "failed")
FAST = ("test", "review")
STANDARD = FAST + ("design", "tests-ran", "tests-readonly", "critique", "qa", "explore", "proof")
REQUIRED = {"fast": FAST, "standard": STANDARD}
REMOVED_PROFILES = {"strict": "standard"}  # in pull requests from before 0.35.0
PROFILE_ORDER = ("fast", "standard")
PER_TASK = ("tests-ran", "critique", "qa", "explore")  # run on each task's commit, not at HEAD
WORDS = {"test": "tests", "lint": "linter", "design": "design",
         "tests-ran": "new tests run", "tests-readonly": "tests not weakened",
         "critique": "code critique", "qa": "QA", "explore": "exploratory QA",
         "proof": "proof of each scenario", "review": "code review",
         "pre-pr": "pre-PR checks", "readiness": "readiness", "known-failures": "known failures"}
DEFAULT_LEDGER = ".review/ledger.json"
DEFAULT_CONFIG = ".claude/sdd/config.json"
DEFAULT_DOCS_ROOT = "docs"
EMBED_RE = re.compile(r"<!-- sdd-ledger:v1:(\S*) -->")


class UsageError(Exception):
    """Bad arguments, bad input, or a ledger or body that cannot be used (exit 2)."""


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_v1(value):
    return isinstance(value, int) and not isinstance(value, bool) and value == 1


def git(*args):
    """Run git in the current directory. Returns (returncode, stdout)."""
    try:
        r = subprocess.run(["git", *args], capture_output=True, encoding="utf-8",
                           errors="replace")
    except OSError:  # git is not installed
        return 127, ""
    return r.returncode, r.stdout


def resolve_commit(ref):
    """The full SHA of a commit that exists in this clone, or None."""
    rc, out = git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return out.strip() if rc == 0 else None


@contextlib.contextmanager
def locked(lock_path):
    """Hold an exclusive OS lock on lock_path until the block exits."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+b") as fh:
        if os.name == "nt":  # pragma: no cover - exercised on Windows only
            import msvcrt
            if os.fstat(fh.fileno()).st_size == 0:
                fh.write(b"\0")
                fh.flush()
            fh.seek(0)
            while True:
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            yield  # closing the file releases the lock, even if the block raised


def load_entries(path):
    """The entries of a ledger file, or [] when it is missing. Raises UsageError if unusable."""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise UsageError(f"ledger is not valid JSON: {path}")
    if not (isinstance(data, dict) and is_v1(data.get("version"))
            and isinstance(data.get("entries"), list)):
        raise UsageError(f"not a version 1 ledger with an entries list: {path}")
    return data["entries"]


def save_entries(path, entries):
    """Write to a temporary file beside the ledger, then rename it over the ledger."""
    tmp = path.parent / f".ledger-{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "entries": entries}, fh, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def ensure_store(path):
    """Create the ledger's folder and a .gitignore of `*` in it, so the ledger is never committed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    gi = path.parent / ".gitignore"
    text = gi.read_text(encoding="utf-8") if gi.exists() else ""
    if "*" not in [line.strip() for line in text.splitlines()]:
        if text and not text.endswith("\n"):
            text += "\n"
        gi.write_text(text + "*\n", encoding="utf-8")


def latest_by_stage(entries):
    latest = {}
    for e in entries:
        if isinstance(e, dict) and isinstance(e.get("stage"), str):
            latest[e["stage"]] = e  # the ledger is append-only, so the last one wins
    return latest


# ---- record -----------------------------------------------------------------

def cmd_record(args):
    reason = (args.reason or "").strip() or None
    if args.status == "skipped" and reason is None:
        raise UsageError("--status skipped needs a non-empty --reason")
    if args.status == "ran" and args.exit is None:
        raise UsageError("--status ran needs --exit")
    rc, head = git("rev-parse", "HEAD")
    if rc != 0:
        raise UsageError("no HEAD commit: run record inside a git repository with a commit")
    _, status = git("status", "--porcelain")
    entry = {"stage": args.stage, "status": args.status, "exit": args.exit, "reason": reason,
             "profile": args.profile, "head": head.strip(), "dirty": bool(status.strip()),
             "created": utc_now()}
    if args.output is not None:
        try:
            digest = hashlib.sha256()
            with open(args.output, "rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    digest.update(chunk)
            entry["output_sha256"] = digest.hexdigest()
        except OSError as exc:
            raise UsageError(f"cannot read --output {args.output}: {exc}")
    path = Path(args.ledger)
    try:
        with locked(path.parent / "ledger.lock"):
            ensure_store(path)
            entries = load_entries(path)
            entries.append(entry)
            save_entries(path, entries)
    except OSError as exc:
        raise UsageError(f"cannot write the ledger at {path}: {exc}")
    dirty = " (dirty)" if entry["dirty"] else ""
    print(f"recorded {args.stage}: {args.status} at {entry['head'][:7]}{dirty}")
    return 0


# ---- render -----------------------------------------------------------------

def compact(latest):
    """The base64 payload: the latest entry per stage, in stage-list order, in short keys."""
    rows = [{"s": s, "t": latest[s].get("status"), "x": latest[s].get("exit"),
             "h": latest[s].get("head"), "d": latest[s].get("dirty"),
             "r": latest[s].get("reason"), "p": latest[s].get("profile")}
            for s in STAGES if s in latest]
    return {"v": 1, "e": rows}


def md_cell(value):
    return "" if value is None else str(value).replace("|", "\\|").replace("\n", " ")


def status_text(e):
    if e.get("status") == "ran":
        return f"ran (exit {e.get('exit')})"
    return str(e.get("status"))


def commit_text(e):
    head = e.get("head") or ""
    return head[:7] + (" (dirty)" if e.get("dirty") else "")


def required_stages(latest, profile):
    """The stages that must pass: the stronger of the given and the recorded profile decides, so neither
    can weaken the check. None when there is no profile to read."""
    recorded = latest.get("readiness", {}).get("profile")
    recorded = REMOVED_PROFILES.get(recorded, recorded) if isinstance(recorded, str) else None
    known = [p for p in (profile, recorded) if p in REQUIRED]
    return list(REQUIRED[max(known, key=PROFILE_ORDER.index)]) if known else None


def summary_lines(latest, docs_root):
    """What passed in one line, then one line for each stage that a reader should know about."""
    head = resolve_commit("HEAD") or ""
    required = required_stages(latest, None) or []
    review_problem = stage_problem("review", latest.get("review"), head, docs_root, None)
    passed, notes = [], []
    for stage in STAGES:
        entry = latest.get(stage)
        if entry is None and stage not in required:
            continue
        needed = stage in required
        problem = stage_problem(stage, entry, head, docs_root, review_problem if needed else None)
        if problem is not None and (needed or entry["status"] != "skipped"):
            reason = entry.get("reason") if entry else None
            notes.append(f"- **{WORDS[stage]}:** {md_cell(problem)}" + (f" ({md_cell(reason)})" if reason else ""))
        elif entry["status"] == "skipped":
            if needed or stage in ("test", "lint", "review"):
                notes.append(f"- **{WORDS[stage]}:** skipped, {md_cell(entry.get('reason'))}")
        elif stage not in ("readiness", "known-failures"):
            if stage == "test" and entry.get("reason"):  # what ran: affected tests, or the whole command and why
                passed.append(f"{WORDS[stage]} ({md_cell(entry['reason'])})")
            else:
                passed.append(WORDS[stage])
    return [f"Checked: {', '.join(passed) or 'nothing passed'}."] + ([""] + notes if notes else [])


def render_text(entries, docs_root=DEFAULT_DOCS_ROOT, unverified=None):
    latest = latest_by_stage(entries)
    lines = ["## Verification", ""]
    if unverified:
        lines += [f"**Not fully verified:** {md_cell(unverified)}", ""]
    rows = [s for s in STAGES if s in latest]
    if not rows:
        lines.append("No verification recorded.")
    else:
        lines += [*summary_lines(latest, docs_root), "", "<details><summary>Every stage</summary>", ""]
        lines.append("| Stage | Status | Commit | Note |")
        lines.append("|---|---|---|---|")
        for s in rows:
            e = latest[s]
            lines.append(f"| {s} | {md_cell(status_text(e))} | {md_cell(commit_text(e))} "
                         f"| {md_cell(e.get('reason'))} |")
        lines += ["", "</details>", ""]
    payload = json.dumps(compact(latest), separators=(",", ":"))
    encoded = base64.b64encode(payload.encode("utf-8")).decode("ascii")
    lines.append(f"<!-- sdd-ledger:v1:{encoded} -->")
    return "\n".join(lines) + "\n"


def cmd_render(args):
    entries, docs_root = load_entries(Path(args.ledger)), load_docs_root(args.config)
    latest = latest_by_stage(entries)
    reason = None
    if args.unverified is not None:
        reason = args.unverified.strip()
        if not reason:
            raise UsageError("--unverified needs the user's reason")
    required = required_stages(latest, None)  # None outside a ship run: there is no set of stages to hold it to
    problems = open_problems(latest, required, resolve_commit("HEAD") or "", docs_root) if required else []
    if problems and reason is None:
        print("\n".join(problems), file=sys.stderr)
        print("ledger: these checks did not pass, so do not publish. Run or record each one again on a clean tree. "
              "Only when the user says to publish anyway, pass --unverified with their reason.", file=sys.stderr)
        return 1
    sys.stdout.write(render_text(entries, docs_root, reason if problems else None))
    return 0


# ---- check ------------------------------------------------------------------

def load_docs_root(config_path):
    """docs.root from the config; the default when the file is missing or has no such key."""
    path = Path(config_path)
    if not path.exists():
        return DEFAULT_DOCS_ROOT
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise UsageError(f"config is not valid JSON: {path}")
    docs = data.get("docs") if isinstance(data, dict) else None
    root = docs.get("root") if isinstance(docs, dict) else None
    if isinstance(root, str) and root.strip("/"):
        return root.strip("/")
    return DEFAULT_DOCS_ROOT


def is_doc(path, docs_root):
    """Documentation: under docs.root, or Markdown at the repository root."""
    return path.startswith(docs_root + "/") or ("/" not in path and path.endswith(".md"))


def docs_only_change(from_sha, to_sha, docs_root):
    rc, out = git("diff", "-z", "--name-only", "--no-renames", from_sha, to_sha)
    if rc != 0:
        return False
    return all(is_doc(f, docs_root) for f in out.split("\0") if f)  # -z: names are not quoted


def is_ancestor(sha, head):
    rc, _ = git("merge-base", "--is-ancestor", sha, head)
    return rc == 0


def stage_problem(stage, e, head, docs_root, review_problem):
    """The first reason a required stage does not pass, or None when it passes.

    review_problem is review's own result at head (None when fresh); per-task stages need it.
    """
    if e is None:
        return "missing: no entry recorded"
    status = e.get("status")
    if status == "failed":
        return "failed"
    if status == "ran":
        code = e.get("exit")
        if not isinstance(code, int) or isinstance(code, bool):
            return "ran with no exit code"
        if code != 0:
            return f"failed (exit {code})"
    elif status == "skipped":
        if not (isinstance(e.get("reason"), str) and e["reason"].strip()):
            return "skipped without a reason"
    else:
        return f"unknown status {status!r}"
    if e.get("dirty") is not False:
        return "recorded on a dirty tree"
    recorded = e.get("head")
    if not isinstance(recorded, str) or not recorded:
        return "no commit recorded"
    full = resolve_commit(recorded)
    if full is None:
        return f"commit {recorded} not found; fetch full history (fetch-depth: 0)"
    if stage in PER_TASK:
        if not is_ancestor(full, head):
            return f"stale: recorded at {recorded[:7]}, not an ancestor of {head[:7]}"
        if review_problem is not None:
            return f"stale: review is not fresh at {head[:7]}"
        return None
    if full != head and not docs_only_change(full, head, docs_root):
        return f"stale: recorded at {recorded[:7]}, the change to {head[:7]} is not documentation-only"
    return None


def open_problems(latest, required, head, docs_root):
    """One FAIL: line for each required stage that did not pass at head."""
    if "readiness" in latest and "readiness" not in required:
        required = ["readiness", *required]  # a recorded readiness run must not have been refused
    review_problem = stage_problem("review", latest.get("review"), head, docs_root, None)
    reasons = ((s, stage_problem(s, latest.get(s), head, docs_root, review_problem)) for s in required)
    return [f"FAIL: {stage}: {reason}" for stage, reason in reasons if reason is not None]


def well_formed_row(r):
    """Each decoded field has the type check relies on; anything else is malformed (exit 2)."""
    exit_code = r.get("x")
    return (isinstance(r.get("s"), str)
            and r.get("t") in STATUSES
            and (exit_code is None or (isinstance(exit_code, int) and not isinstance(exit_code, bool)))
            and (r.get("h") is None or isinstance(r.get("h"), str))
            and isinstance(r.get("d"), bool)
            and (r.get("r") is None or isinstance(r.get("r"), str))
            and (r.get("p") is None or (isinstance(r.get("p"), str) and r.get("p") in (*REQUIRED, *REMOVED_PROFILES))))


def entries_from_body(path):
    """Entries decoded from the embedded line of a PR body, or None when there is no such line."""
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise UsageError(f"cannot read --from-body {path}: {exc}")
    body = raw
    try:
        event = json.loads(raw)
    except ValueError:
        event = None
    if isinstance(event, dict) and isinstance(event.get("pull_request"), dict):
        text = event["pull_request"].get("body")
        body = text if isinstance(text, str) else ""
    found = EMBED_RE.findall(body)
    if not found:
        return None
    try:
        payload = json.loads(base64.b64decode(found[-1], validate=True).decode("utf-8"))
    except ValueError:
        raise UsageError("the sdd-ledger line in the PR body does not decode")
    rows = payload.get("e") if isinstance(payload, dict) and is_v1(payload.get("v")) else None
    if not isinstance(rows, list):
        raise UsageError("the sdd-ledger line in the PR body is not a version 1 payload")
    entries = []
    for r in rows:
        if not (isinstance(r, dict) and well_formed_row(r)):
            raise UsageError("the sdd-ledger line in the PR body has a malformed entry")
        entries.append({"stage": r["s"], "status": r.get("t"), "exit": r.get("x"),
                        "head": r.get("h"), "dirty": r.get("d"), "reason": r.get("r"),
                        "profile": r.get("p")})
    return entries


def resolve_head(value):
    if value is None:
        rc, out = git("rev-parse", "HEAD")
        if rc != 0:
            raise UsageError("cannot resolve HEAD: not a git repository with a commit")
        return out.strip()
    if value.startswith("-"):
        raise UsageError(f"--head must be a commit, not {value!r}")
    full = resolve_commit(value)
    if full is None:
        raise UsageError(f"--head {value} is not a commit in this clone")
    return full


def cmd_check(args):
    head = resolve_head(args.head)
    docs_root = load_docs_root(args.config)
    if args.from_body is not None:
        entries = entries_from_body(Path(args.from_body))
        if entries is None:
            print("FAIL: no sdd-ledger line in the PR body")
            return 1
    else:
        entries = load_entries(Path(args.ledger or DEFAULT_LEDGER))
    latest = latest_by_stage(entries)

    # No profile to read: leaving it out must not weaken the check.
    required = required_stages(latest, args.profile) or ["readiness", *STANDARD]
    problems = open_problems(latest, required, head, docs_root)
    if problems:
        print("\n".join(problems))
        return 1
    print(f"OK: {len(set(required) | ({'readiness'} & set(latest)))} stages at {head[:7]}")
    return 0


# ---- CLI --------------------------------------------------------------------

def build_parser():
    ap = argparse.ArgumentParser(prog="ledger.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    rec = sub.add_parser("record", help="append a stage result for HEAD")
    rec.add_argument("--stage", required=True, choices=STAGES)
    rec.add_argument("--status", required=True, choices=STATUSES)
    rec.add_argument("--exit", type=int)
    rec.add_argument("--reason")
    rec.add_argument("--output", help="file whose SHA-256 is stored with the entry")
    rec.add_argument("--profile", choices=sorted(REQUIRED))
    rec.add_argument("--ledger", default=DEFAULT_LEDGER)
    rec.set_defaults(func=cmd_record)

    ren = sub.add_parser("render", help="print the Verification section")
    ren.add_argument("--ledger", default=DEFAULT_LEDGER)
    ren.add_argument("--unverified", metavar="REASON",
                     help="the user said to publish although a required stage did not pass, and why")
    ren.add_argument("--config", default=os.environ.get("SDD_CONFIG") or DEFAULT_CONFIG,
                     help="config file (default: $SDD_CONFIG, else .claude/sdd/config.json)")
    ren.set_defaults(func=cmd_render)

    chk = sub.add_parser("check", help="fail unless the required stages passed at HEAD")
    chk.add_argument("--profile", choices=sorted(REQUIRED))
    chk.add_argument("--head", help="commit to check against (default: HEAD)")
    chk.add_argument("--config", default=os.environ.get("SDD_CONFIG") or DEFAULT_CONFIG,
                     help="config file (default: $SDD_CONFIG, else .claude/sdd/config.json)")
    source = chk.add_mutually_exclusive_group()
    source.add_argument("--ledger", help=f"ledger file (default: {DEFAULT_LEDGER})")
    source.add_argument("--from-body", help="event JSON or text holding the sdd-ledger line")
    chk.set_defaults(func=cmd_check)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except UsageError as exc:
        print(f"ledger: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
