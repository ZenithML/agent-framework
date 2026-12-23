"""Prompt drafting for bench mine (requirements Story 3; design Component Design row for prompt.py).

A fixed text transformation: no model, no network. A description prompt keeps the prose of a pull
request body and drops what would leak the solution (comments, code, paths, tables, the run ledger).

Spacing rule: a line that loses anything (a code span in step 5, a path or URL token in step 6) is
rebuilt as its remaining whitespace-separated tokens joined by single spaces, so its indentation goes
with it. A line that loses nothing keeps its text exactly. Lines emptied by a removal become blank and
then fall to step 7.
"""
import re

PREFIX = re.compile(r"^[a-z]+(\([^)]*\))?!?: ")
PUNCT = "()[]{}<>,.;:!?\"'"
SPEC_DROP = ("**Status:**", "**Last Updated:**")
COMMENT = re.compile(r"<!--.*?-->", re.S)
CODE_SPAN = re.compile(r"`[^`]*`")
VERIFICATION = "## Verification"
DROP_STARTS = ("_Requested by", "🤖 Generated with")
URL_ONLY = re.compile(r"^https?://\S+$")
FENCES = ("```", "~~~")


def strip_prefix(title):
    """The title without a leading Conventional Commits prefix (`type(scope)!: `)."""
    match = PREFIX.match(title)
    return title[match.end():] if match else title


def from_spec(text):
    """The spec text with its Status and Last Updated lines removed."""
    return "\n".join(line for line in text.splitlines() if not line.startswith(SPEC_DROP))


def _drop_fenced(lines):
    """Step 2: remove fenced blocks, fence lines included; an unclosed fence runs to the end."""
    kept, fence = [], None
    for line in lines:
        if fence is None:
            opener = next((f for f in FENCES if line.startswith(f)), None)
            if opener is None:
                kept.append(line)
            else:
                fence = opener
        elif line.startswith(fence):
            fence = None
    return kept


def _cut_verification(lines):
    """Step 3: remove the exact `## Verification` line and everything after it."""
    for index, line in enumerate(lines):
        if line.rstrip() == VERIFICATION:
            return lines[:index]
    return lines


def _is_boilerplate(line):
    """Step 4: attribution, generated-by, bare URL and table lines."""
    stripped = line.strip()
    return (line.startswith(DROP_STARTS)
            or URL_ONLY.match(stripped) is not None
            or (stripped.startswith("|") and stripped.endswith("|")))


def _is_path(token):
    """Step 6: a token that, stripped of punctuation at both ends, has a slash and a dot."""
    core = token.strip(PUNCT)
    return "/" in core and "." in core


def _scrub(line):
    """Steps 5 and 6 on one line, with the spacing rule from the module docstring."""
    without_spans = CODE_SPAN.sub("", line)
    if without_spans != line:
        line = " ".join(without_spans.split())
    tokens = line.split()
    if any(_is_path(token) for token in tokens):
        line = " ".join(token for token in tokens if not _is_path(token))
    return line


def _collapse_blank(lines):
    """Step 7: a run of blank lines becomes one blank line."""
    out = []
    for line in lines:
        blank = not line.strip()
        if blank and out and out[-1] == "":
            continue
        out.append("" if blank else line)
    return out


def from_description(title, body):
    """The title without its prefix, a blank line, then the body after steps 1 to 7."""
    text = COMMENT.sub("", body or "")
    lines = _cut_verification(_drop_fenced(text.splitlines()))
    lines = [line for line in lines if not _is_boilerplate(line)]
    lines = _collapse_blank([_scrub(line) for line in lines])
    body_text = "\n".join(lines).strip()
    head = strip_prefix(title).strip()
    return f"{head}\n\n{body_text}" if body_text else head


def draft(title, body, spec_text):
    """The task prompt: the spec text when given, else the description; then stripped, with the
    fallbacks title without prefix, then the full title."""
    if spec_text is not None:
        drafted = from_spec(spec_text).strip()
    else:
        drafted = from_description(title, body).strip()
    if drafted:
        return drafted
    return strip_prefix(title).strip() or title.strip()
