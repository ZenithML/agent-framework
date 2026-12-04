#!/usr/bin/env python3
"""recall: find the corrections a person keeps repeating across past agent sessions.

Harness-agnostic (python3 standard library only). Reads Claude Code and Codex JSONL transcripts,
keeps the user's messages that look like corrections ("no, don't ...", "never ...", "stop ..."),
groups similar ones (word-set Jaccard index), and prints the groups seen in at least --min-count
sessions. Each group is a candidate for codify (`/sdd:codify` when installed as a plugin).

Usage:
  recall.py scan [--since N] [--min-count N] [--threshold X] [--format md|json]
                 [--max-samples N] [--cwd DIR] PATH...
  recall.py stopwords

  scan       PATH is a transcript file or a folder (searched recursively for *.jsonl). Missing
             paths are skipped. --since N (default 30) ignores messages older than N days, by the
             line's top-level timestamp, or the file's modification time when it has none.
             --min-count N (default 2) keeps groups seen in N or more sessions; a session is one
             file, so repeats inside one file count once. --threshold X (default 0.5) is the
             similarity needed to join a group. --max-samples N (default 3) bounds the sample texts
             per group. --cwd DIR keeps only sessions recorded in DIR or inside it. --format md
             (default) or json, which prints {"groups": [{"count", "samples", "refs"}],
             "scanned", "skipped"}. A ref is "<file path>#<line number>". Unreadable files and
             lines that are not JSON are skipped and counted in "skipped"; exit is 0.
  stopwords  print the fixed stop-word list used when comparing corrections, one per line.

Exit: 0 on success, 2 on usage errors.
"""
import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# A correction is a user message whose first 200 characters, lower-cased, contain one of these.
CUES = ("no,", "no.", "don't", "do not", "never", "stop ", "instead", "wrong", "not what",
        "i said", "i told you", "again", "shouldn't", "should not")
CUE_WINDOW = 200
SAMPLE_CHARS = 300
STOPWORDS = frozenset("""
    about above after all also and any are aren because been before being but can could
    couldn did didn does doesn don done for from got had has hasn have haven her here hers him
    his how into isn its just more most much must nor not now off once only other our ours out
    over own same she should shouldn some such than that the their theirs them then there these
    they this those through too under until very was wasn were weren what when where which while
    who whom why will with won would wouldn you your yours yourself
""".split())
WORD = re.compile(r"[a-z]{3,}")


def is_correction(text):
    """True when a user message reads as a correction. Wrappers starting with '<' never count."""
    stripped = text.lstrip()
    if not stripped or stripped.startswith("<"):
        return False
    head = stripped[:CUE_WINDOW].lower()
    return any(cue in head for cue in CUES)


def words(text):
    return {w for w in WORD.findall(text.lower()) if w not in STOPWORDS}


def similarity(a, b):
    """Jaccard index of the two word sets; 0.0 when both are empty."""
    wa, wb = words(a), words(b)
    union = wa | wb
    return len(wa & wb) / len(union) if union else 0.0


def parse_ts(value):
    """Epoch seconds for an ISO-8601 timestamp (naive means UTC), or None."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.timestamp()


def claude_user_text(obj):
    """Text of a Claude Code user line; tool_result parts are ignored. None when not user text."""
    if obj.get("type") != "user" or not isinstance(obj.get("message"), dict):
        return None
    content = obj["message"].get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [p["text"] for p in content
                 if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str)]
        return "\n".join(parts) if parts else None
    return None


def codex_user_text(obj):
    """Text of a Codex user message line (input_text parts). None when not user text."""
    payload = obj.get("payload")
    if (obj.get("type") != "response_item" or not isinstance(payload, dict)
            or payload.get("type") != "message" or payload.get("role") != "user"
            or not isinstance(payload.get("content"), list)):
        return None
    parts = [p["text"] for p in payload["content"]
             if isinstance(p, dict) and p.get("type") == "input_text" and isinstance(p.get("text"), str)]
    return "\n".join(parts) if parts else None


def recorded_cwd(obj):
    """The working folder a line records: top-level cwd (Claude) or payload cwd (Codex)."""
    if isinstance(obj.get("cwd"), str):
        return obj["cwd"]
    payload = obj.get("payload")
    if obj.get("type") in ("session_meta", "turn_context") and isinstance(payload, dict):
        if isinstance(payload.get("cwd"), str):
            return payload["cwd"]
    return None


def read_session(path):
    """(user messages as (line, timestamp, text), recorded cwd, skipped lines), or None if unreadable."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    messages, cwd, skipped = [], None, 0
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            skipped += 1
            continue
        if not isinstance(obj, dict):
            skipped += 1
            continue
        if cwd is None:
            cwd = recorded_cwd(obj)
        text = claude_user_text(obj)
        if text is None:
            text = codex_user_text(obj)
        if text is not None:
            messages.append((number, parse_ts(obj.get("timestamp")), text))
    return messages, cwd, skipped


def inside(path, folder):
    """True when path is folder or inside it (Path.is_relative_to needs Python 3.9)."""
    try:
        path.resolve().relative_to(folder.resolve())
    except (ValueError, OSError):
        return False
    return True


def collect_files(paths):
    files = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            files.extend(sorted(path.rglob("*.jsonl")))
        elif path.exists():
            files.append(path)
    return files


def sample_text(text):
    return " ".join(text.split())[:SAMPLE_CHARS]


def group_corrections(corrections, threshold):
    """Each correction joins the first group whose seed is similar enough, else seeds a new group."""
    groups = []
    for path, number, text in corrections:
        for group in groups:
            if similarity(group["seed"], text) >= threshold:
                group["items"].append((path, number, text))
                break
        else:
            groups.append({"seed": text, "items": [(path, number, text)]})
    return groups


def scan(args):
    now = time.time()
    cutoff = now - args.since * 86400
    files = collect_files(args.paths)
    if not files:
        print("No transcripts found.")
        return 0

    scanned = skipped = 0
    found = []  # (time, path, line, text)
    for path in files:
        session = read_session(path)
        if session is None:
            skipped += 1
            continue
        scanned += 1
        messages, cwd, bad_lines = session
        skipped += bad_lines
        if args.cwd is not None and not (cwd and inside(Path(cwd), Path(args.cwd))):
            continue
        mtime = path.stat().st_mtime
        for number, ts, text in messages:
            when = ts if ts is not None else mtime
            if when >= cutoff and is_correction(text):
                found.append((when, str(path), number, text))
    found.sort(key=lambda item: (item[0], item[1], item[2]))

    corrections = [(path, number, text) for _, path, number, text in found]
    result = []
    for group in group_corrections(corrections, args.threshold):
        sessions = len({path for path, _, _ in group["items"]})
        if sessions < args.min_count:
            continue
        result.append({
            "count": sessions,
            "samples": [sample_text(text) for _, _, text in group["items"][:args.max_samples]],
            "refs": [f"{path}#{number}" for path, number, _ in group["items"]],
        })
    result.sort(key=lambda group: -group["count"])

    if args.format == "json":
        print(json.dumps({"groups": result, "scanned": scanned, "skipped": skipped}, indent=2))
        return 0

    out = ["# Repeated corrections", ""]
    if not result:
        out.append("No repeated corrections found.")
        out.append("")
    for number, group in enumerate(result, 1):
        out.append(f"## Group {number} (count {group['count']})")
        out.append("")
        out.append("Samples:")
        out.extend(f"- {sample}" for sample in group["samples"])
        out.append("")
        out.append("Refs:")
        out.extend(f"- {ref}" for ref in group["refs"])
        out.append("")
    out.append(f"scanned: {scanned} files, skipped: {skipped}")
    print("\n".join(out))
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="recall.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    scan_p = sub.add_parser("scan", help="group repeated corrections across transcripts")
    scan_p.add_argument("--since", type=int, default=30, help="ignore messages older than N days")
    scan_p.add_argument("--min-count", type=int, default=2, help="minimum sessions per group")
    scan_p.add_argument("--threshold", type=float, default=0.5, help="similarity needed to group")
    scan_p.add_argument("--format", choices=("md", "json"), default="md")
    scan_p.add_argument("--max-samples", type=int, default=3, help="sample texts per group")
    scan_p.add_argument("--cwd", metavar="DIR", help="keep sessions recorded in DIR or inside it")
    scan_p.add_argument("paths", nargs="+", metavar="PATH", help="transcript files or folders")
    sub.add_parser("stopwords", help="print the stop-word list")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "stopwords":
        for word in sorted(STOPWORDS):
            print(word)
        return 0
    return scan(args)


if __name__ == "__main__":
    sys.exit(main())
