#!/usr/bin/env python3
"""proof: record and check the screenshots, recordings, traces and outputs that show a change works.

Harness-agnostic (python3 standard library only). Proof lives in `.review/proof/` under the root
(default: the current directory): `manifest.json` lists the entries, the copied files sit beside
it, `.lock` serialises writers, and `.review/.gitignore` holds `*` so proof is never committed by
accident. Writers hold an OS lock (fcntl.flock on POSIX, msvcrt.locking on Windows), so a killed
writer never leaves a stale lock. The manifest is replaced whole, so readers never see a partial
file.

Usage:
  proof.py add --scenario S --kind {screenshot,recording,trace,output}
               [--phase {before,after,single}] [--bug B] [--agent A] [--command C] [--note N]
               (--file F | --text T | --stdin) [--root DIR]
  proof.py skip --reason R [--root DIR]
  proof.py check [--design D] [--root DIR]
  proof.py list [--md] [--root DIR]

  add    copy a file (or write text or stdin as a .txt file) and record it under the next id.
  skip   record that no proof is needed (for example a docs-only change).
  check  validate the manifest; with --design, require one entry per QA scenario of the design.
         Prints FAIL: lines, then SKIPPED: <reason> or OK: <n> entries.
  list   print the entries, or a Markdown table with --md (with a Commit column).

Exit:  0 ok, 1 check failed, 2 usage, bad input, or a manifest that cannot be written to.
"""
import argparse
import contextlib
import datetime
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

KINDS = ("screenshot", "recording", "trace", "output")
PHASES = ("before", "after", "single")
REQUIRED = ("id", "scenario", "kind", "phase", "file", "created")
ID_RE = re.compile(r"P(\d{3,})")
TITLE_PREFIX = re.compile(r"^(?:Scenario\s*\d+\s*:|QA\s*\d+\s*:)\s*", re.IGNORECASE)


class UsageError(Exception):
    """Bad arguments, bad input, or a manifest that is not usable (exit 2)."""


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def empty_manifest():
    return {"version": 1, "skipped": None, "entries": []}


def store_dir(root):
    return Path(root) / ".review" / "proof"


def git_head(root):
    """HEAD of the repository containing root, or '' outside git (VI-3.3)."""
    try:
        r = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                           encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def ensure_store(proof_dir):
    """Create the proof folder and the .gitignore one level up. Call while holding the lock."""
    proof_dir.mkdir(parents=True, exist_ok=True)
    gi = proof_dir.parent / ".gitignore"
    text = gi.read_text(encoding="utf-8") if gi.exists() else ""
    if "*" not in [line.strip() for line in text.splitlines()]:
        if text and not text.endswith("\n"):
            text += "\n"
        gi.write_text(text + "*\n", encoding="utf-8")


@contextlib.contextmanager
def locked(proof_dir):
    """Hold an exclusive OS lock on proof_dir/.lock until the block exits."""
    proof_dir.mkdir(parents=True, exist_ok=True)
    with open(proof_dir / ".lock", "a+b") as fh:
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


def load_manifest_strict(path):
    """The manifest, or an empty one when missing. Raises UsageError if it is not usable."""
    if not path.exists():
        return empty_manifest()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise UsageError(f"manifest is not valid JSON: {path}")
    version = data.get("version") if isinstance(data, dict) else None
    if isinstance(data, dict) and not isinstance(version, bool) and version == 1 \
            and isinstance(data.get("entries"), list):
        data.setdefault("skipped", None)
        return data
    raise UsageError(f"manifest is not a version 1 manifest with an entries list: {path}")


def save_manifest(proof_dir, data):
    """Write to a temporary file in the same folder, then rename it over the manifest."""
    tmp = proof_dir / f".manifest-{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, proof_dir / "manifest.json")
    finally:
        if tmp.exists():
            tmp.unlink()


def next_id(entries):
    numbers = [0]
    for e in entries:
        if isinstance(e, dict) and isinstance(e.get("id"), str):
            m = ID_RE.fullmatch(e["id"])
            if m:
                numbers.append(int(m.group(1)))
    return f"P{max(numbers) + 1:03d}"


def slugify(scenario):
    slug = re.sub(r"[^a-z0-9]+", "-", scenario.lower()).strip("-")[:40].rstrip("-")
    return slug or "entry"


def read_source(args):
    """Return (bytes, extension) for the one source given. Raises UsageError otherwise."""
    given = [flag for flag, present in (("--file", args.file is not None),
                                        ("--text", args.text is not None),
                                        ("--stdin", args.stdin)) if present]
    if len(given) != 1:
        raise UsageError("give exactly one of --file, --text or --stdin")
    if args.file is not None:
        path = Path(args.file)
        if not path.is_file():
            raise UsageError(f"no such file: {args.file}")
        data, ext = path.read_bytes(), path.suffix.lower()
    elif args.text is not None:
        data, ext = args.text.encode("utf-8"), ".txt"
    else:
        data, ext = sys.stdin.buffer.read(), ".txt"
    if not data:
        raise UsageError("the proof is empty")
    return data, ext


def cmd_add(args):
    scenario = args.scenario.strip()
    if not scenario:
        raise UsageError("--scenario must not be empty")
    optional = {}
    for field in ("note", "command", "agent", "bug"):
        value = getattr(args, field)
        if value is not None:
            if not value.strip():
                raise UsageError(f"--{field} must not be empty")
            optional[field] = value.strip()
    if (args.text is not None or args.stdin) and args.kind != "output":
        raise UsageError("--text and --stdin need --kind output")
    data, ext = read_source(args)
    proof_dir = store_dir(args.root)
    try:
        with locked(proof_dir):
            ensure_store(proof_dir)
            manifest = load_manifest_strict(proof_dir / "manifest.json")
            entry_id = next_id(manifest["entries"])
            name = f"{entry_id}-{slugify(scenario)}-{args.phase}{ext}"
            (proof_dir / name).write_bytes(data)
            entry = {"id": entry_id, "scenario": scenario, "kind": args.kind, "phase": args.phase,
                     "file": name, "created": utc_now(), "head": git_head(args.root)}
            entry.update(optional)
            manifest["entries"].append(entry)
            manifest["skipped"] = None  # proof now exists
            save_manifest(proof_dir, manifest)
    except OSError as exc:
        raise UsageError(f"cannot write proof under {proof_dir}: {exc}")
    print(f"{entry_id}: {name}")
    return 0


def cmd_skip(args):
    reason = args.reason.strip()
    if not reason:
        raise UsageError("--reason must not be empty")
    proof_dir = store_dir(args.root)
    try:
        with locked(proof_dir):
            ensure_store(proof_dir)
            manifest = load_manifest_strict(proof_dir / "manifest.json")
            manifest["skipped"] = reason
            save_manifest(proof_dir, manifest)
    except OSError as exc:
        raise UsageError(f"cannot write proof under {proof_dir}: {exc}")
    print(f"skipped: {reason}")
    return 0


def norm(text):
    """Match key for a scenario title: no Scenario/QA prefix, single spaces, lower case."""
    text = TITLE_PREFIX.sub("", text.strip(), count=1)
    return " ".join(text.split()).lower()


def qa_titles(text):
    """(titles, bullets) of the QA Scenarios section, or None when that heading is absent. The
    heading is level 2 or, as in the design template, level 3; the titles are the headings one
    level below it. bullets says whether the section has list items."""
    lines = text.splitlines()
    start = level = None
    for i, line in enumerate(lines):
        if line.strip() in ("## QA Scenarios", "### QA Scenarios"):
            start, level = i + 1, line.strip().index(" ")
            break
    if start is None:
        return None
    titles, bullets = [], False
    for line in lines[start:]:
        if re.match(rf"#{{1,{level}}}\s", line):  # a heading of the same or a higher level ends it
            break
        bullets = bullets or re.match(r"\s*([-*+]|\d+[.)])\s", line) is not None
        m = re.match(rf"#{{{level + 1}}}\s+(.*)$", line)
        if m:
            title = " ".join(TITLE_PREFIX.sub("", m.group(1).strip(), count=1).split())
            if title:
                titles.append(title)
    return titles, bullets


def manifest_problems(data, proof_dir):
    problems = []
    if not isinstance(data, dict):
        return ["manifest is not a JSON object"]
    version = data.get("version")
    if isinstance(version, bool) or version != 1:
        problems.append(f"unknown manifest version: {version!r}")
    entries = data.get("entries")
    if not isinstance(entries, list):
        problems.append("manifest has no entries list")
        return problems
    seen = set()
    bugs = {}
    for index, e in enumerate(entries, 1):
        if not isinstance(e, dict):
            problems.append(f"entry {index} is not an object")
            continue
        label = e.get("id") if isinstance(e.get("id"), str) else f"entry {index}"
        for field in REQUIRED:
            if field not in e:
                problems.append(f"{label}: missing field {field}")
        if "id" in e and not isinstance(e["id"], str):
            problems.append(f"{label}: id must be a string")
        if isinstance(e.get("id"), str):
            if not ID_RE.fullmatch(e["id"]):
                problems.append(f"{label}: id must be P followed by three or more digits")
            elif e["id"] in seen:
                problems.append(f"duplicate id {e['id']}")
            seen.add(e["id"])
        if "scenario" in e and not (isinstance(e["scenario"], str) and e["scenario"].strip()):
            problems.append(f"{label}: scenario must not be empty")
        if "kind" in e and e["kind"] not in KINDS:
            problems.append(f"{label}: unknown kind {e['kind']!r}")
        if "phase" in e and e["phase"] not in PHASES:
            problems.append(f"{label}: unknown phase {e['phase']!r}")
        if "created" in e:
            try:
                datetime.datetime.fromisoformat(str(e["created"]).replace("Z", "+00:00"))
            except ValueError:
                problems.append(f"{label}: created is not an ISO-8601 time")
        if "file" in e:
            f = e["file"]
            if not isinstance(f, str) or not f or "/" in f or "\\" in f or f in (".", "..") \
                    or os.path.isabs(f):
                problems.append(f"{label}: file must be a name inside .review/proof/: {f!r}")
            elif not (proof_dir / f).is_file():
                problems.append(f"{label}: file is missing: {f}")
            elif (proof_dir / f).stat().st_size == 0:
                problems.append(f"{label}: file is empty: {f}")
        if "bug" in e:
            bug = e["bug"]
            if not (isinstance(bug, str) and bug.strip()):
                problems.append(f"{label}: bug must not be empty")
            else:
                bugs.setdefault(bug.strip(), set()).add(e.get("phase"))
    for bug in sorted(bugs):
        for side in ("before", "after"):
            if side not in bugs[bug]:
                problems.append(f"bug {bug} has no {side} proof")
    return problems


def coverage_problems(design, entries):
    if not design.is_file():
        return [f"no design file at {design}"]
    try:
        found = qa_titles(design.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        return [f"design is not UTF-8: {design}"]
    if found is None:
        return ["design has no QA Scenarios heading (level 2 or 3)"]
    titles, bullets = found
    if bullets and not titles:
        return ["the QA Scenarios are a list: give each QA scenario its own heading, one level below"]
    covered = {norm(e["scenario"]) for e in entries
               if isinstance(e, dict) and isinstance(e.get("scenario"), str)}
    return [f'no proof for QA scenario "{t}"' for t in titles if norm(t) not in covered]


def cmd_check(args):
    proof_dir = store_dir(args.root)
    path = proof_dir / "manifest.json"
    if not path.exists():
        print(f"FAIL: no manifest at {path}")
        return 1
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("FAIL: manifest is not valid JSON")
        return 1
    problems = manifest_problems(data, proof_dir)
    entries = data.get("entries") if isinstance(data, dict) else None
    entries = entries if isinstance(entries, list) else []
    skipped = data.get("skipped") if isinstance(data, dict) else None
    if args.design and not skipped:  # a skip drops only the scenario coverage check
        problems.extend(coverage_problems(Path(args.design), entries))
    for problem in problems:
        print(f"FAIL: {problem}")
    if problems:
        return 1
    if skipped:
        print(f"SKIPPED: {skipped}")
    else:
        print(f"OK: {len(entries)} entries")
    return 0


def md_cell(value):
    return "" if value is None else str(value).replace("|", "\\|").replace("\n", " ")


def cmd_list(args):
    m = load_manifest_strict(store_dir(args.root) / "manifest.json")
    entries = [e for e in m["entries"] if isinstance(e, dict)]
    lines = []
    if m.get("skipped"):
        lines.append(f"Proof skipped: {m['skipped']}")
    if not entries and not m.get("skipped"):
        lines.append("No proof recorded.")
    if args.md and entries:
        scenarios = len({e.get("scenario") for e in entries})
        lines += [f"{len(entries)} record{'s' * (len(entries) != 1)} for {scenarios} "
                  f"scenario{'s' * (scenarios != 1)}.", "", "<details><summary>Every record</summary>", ""]
        lines.append("| Scenario | Kind | Phase | Bug | File | Commit | Note |")
        lines.append("|---|---|---|---|---|---|---|")
        for e in entries:
            head = e.get("head") if isinstance(e.get("head"), str) else ""
            cells = [e.get(k) for k in ("scenario", "kind", "phase", "bug", "file")]
            cells.append(head[:7])
            cells.append(e.get("note"))
            lines.append("| " + " | ".join(md_cell(c) for c in cells) + " |")
        lines += ["", "</details>"]
    elif entries:
        for e in entries:
            lines.append(f"{e.get('id')} {e.get('phase')} {e.get('kind')} {e.get('scenario')} "
                         f"bug={e.get('bug') or '-'} file={e.get('file')}")
    print("\n".join(lines))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(prog="proof.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    add = sub.add_parser("add", help="record a proof entry from a file, text or stdin")
    add.add_argument("--scenario", required=True)
    add.add_argument("--kind", required=True, choices=KINDS)
    add.add_argument("--phase", default="single", choices=PHASES)
    add.add_argument("--bug")
    add.add_argument("--agent")
    add.add_argument("--command")
    add.add_argument("--note")
    src = add.add_mutually_exclusive_group(required=True)
    src.add_argument("--file")
    src.add_argument("--text")
    src.add_argument("--stdin", action="store_true")
    add.add_argument("--root", default=".")
    add.set_defaults(func=cmd_add)

    skip = sub.add_parser("skip", help="record that no proof is needed")
    skip.add_argument("--reason", required=True)
    skip.add_argument("--root", default=".")
    skip.set_defaults(func=cmd_skip)

    check = sub.add_parser("check", help="validate the manifest, optionally against a design")
    check.add_argument("--design")
    check.add_argument("--root", default=".")
    check.set_defaults(func=cmd_check)

    lst = sub.add_parser("list", help="print the entries")
    lst.add_argument("--md", action="store_true", help="print a Markdown table")
    lst.add_argument("--root", default=".")
    lst.set_defaults(func=cmd_list)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except UsageError as exc:
        print(f"proof: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
