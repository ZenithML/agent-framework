"""The review sheet for bench mine (requirements Story 4): write_sheet writes it, parse_sheet reads the
person's edits back for the candidate ids only."""
from bench import prsfmt

OPEN = "<!-- prompt -->"
CLOSE = "<!-- /prompt -->"
USAGE = ("Set Status to approved or rejected and edit the prompt between the markers; "
         "curate uses the edited prompt.")


BLANKS = " \t\r"


def _marker_like(line):
    """The number of backslashes in front of a marker if the line, with surrounding spaces, tabs and
    carriage returns removed, is backslashes (or none) followed by a prompt marker; otherwise None."""
    bare = line.strip(BLANKS)
    for marker in (OPEN, CLOSE):
        if bare.endswith(marker):
            slashes = bare[:-len(marker)]
            if set(slashes) <= {"\\"}:
                return len(slashes)
    return None


def _escape(prompt):
    """One more backslash before the first non-blank character of every marker-like line."""
    out = []
    for line in prompt.split("\n"):
        if _marker_like(line) is not None:
            indent = len(line) - len(line.lstrip(BLANKS))
            line = line[:indent] + "\\" + line[indent:]
        out.append(line)
    return "\n".join(out)


def _unescape(line):
    """Remove one backslash from an escaped marker-like line (the inverse of _escape)."""
    if (_marker_like(line) or 0) > 0:
        indent = len(line) - len(line.lstrip(BLANKS))
        return line[:indent] + line[indent + 1:]
    return line


class ReviewError(Exception):
    """A sheet that cannot be read or breaks a rule. str(error) is the text after `error: `."""


def render_sheet(repo, tasks, sources):
    """The sheet text for candidate tasks; sources maps id -> (pull request number, title)."""
    lines = [f"# Review: {repo}", "", USAGE]
    for task in tasks:
        number, title = sources[task["id"]]
        lines += ["", f"## {task['id']}", "Status: pending", f"Source: #{number} {title}",
                  OPEN, _escape(task["prompt"]), CLOSE]
    return "\n".join(lines) + "\n"


def write_sheet(path, repo, tasks, sources):
    """Write the sheet for candidate tasks (see render_sheet)."""
    prsfmt.write_text(path, render_sheet(repo, tasks, sources))


def _read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError as exc:
        raise ReviewError(f"{path}: cannot be read: {exc.strerror or exc}") from None
    except UnicodeDecodeError:
        raise ReviewError(f"{path}: cannot be read: not valid UTF-8") from None


def _sections(text):
    """Split the sheet line by line. Inside prompt markers no line is a heading or a status."""
    sections = []
    current = None
    in_prompt = False
    for line in text.split("\n"):
        if in_prompt:
            if line.strip(BLANKS) == CLOSE:
                in_prompt = False
            else:
                current["blocks"][-1].append(_unescape(line))
        elif line.startswith("## "):
            current = {"id": line[3:].strip(), "status": None, "blocks": [], "unclosed": False}
            sections.append(current)
        elif current is None:
            continue  # text before the first section
        elif line.strip(BLANKS) == OPEN:
            current["blocks"].append([])
            in_prompt = True
        elif line.startswith("Status:") and current["status"] is None:
            current["status"] = line[len("Status:"):].strip().lower()
    if in_prompt:
        current["unclosed"] = True
    return sections


def parse_sheet(path, candidate_ids):
    """Return {id: (status, prompt)} for the candidate ids that have a section; other sections are
    ignored whatever their format.

    The first Status line outside the markers and the first prompt block of a section are used.
    An unclosed prompt marker in a section for another id hides every later section, so those
    candidates are absent from the result (curate reports them as not in the review sheet)."""
    sections = _sections(_read(path))
    result = {}
    seen = set()
    for section in sections:
        sid = section["id"]
        if sid not in candidate_ids:
            continue
        if sid in seen:
            raise ReviewError(f"{path}: {sid}: more than one section for this id")
        seen.add(sid)
        if not section["blocks"]:
            raise ReviewError(f"{path}: {sid}: missing prompt markers")
        if section["unclosed"]:
            raise ReviewError(f"{path}: {sid}: prompt marker {OPEN} is not closed by {CLOSE}")
        if section["status"] is None:
            raise ReviewError(f"{path}: {sid}: missing Status line")
        result[sid] = (section["status"], "\n".join(section["blocks"][0]).strip())
    return result
