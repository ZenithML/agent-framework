"""Helpers shared by the adapters: reading input files and the InputError contract.

An input file is either a JSON array (first non-blank character "[") or JSONL, one record per line.
"""
import json
from typing import NamedTuple, Optional


class InputError(Exception):
    """An input file that cannot be read or parsed. The CLI prints it and exits 2."""


class Entry(NamedTuple):
    """One record of an input file. obj is None when the record is not a JSON object.

    pos is the 1-based line number when line is True (JSONL), else the 1-based array position.
    """
    pos: int
    obj: Optional[dict]
    line: bool

    @property
    def ref(self):
        return f"line {self.pos}" if self.line else f"task {self.pos}"


def _read_text(path):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return handle.read()
    except OSError as exc:
        raise InputError(f"{path}: {exc.strerror or exc}") from exc
    except UnicodeError as exc:
        raise InputError(f"{path}: not valid UTF-8 text ({exc})") from exc


def load_instances(path):
    """Read a JSON array or JSONL file into a list of Entry, in file order."""
    text = _read_text(path)
    if text.lstrip().startswith("["):
        return _load_array(path, text)
    return _load_lines(text)


def _load_array(path, text):
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise InputError(f"{path}: invalid JSON array: {exc}") from exc
    return [Entry(index, item if isinstance(item, dict) else None, False)
            for index, item in enumerate(data, 1)]


def _load_lines(text):
    entries = []
    for lineno, raw in enumerate(text.split("\n"), 1):
        if raw.strip() == "":
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            obj = None
        entries.append(Entry(lineno, obj if isinstance(obj, dict) else None, True))
    return entries


def load_env_map(path):
    """Read an env map: a JSON object from "<repo>" or "<repo>@<version>" to an entry object."""
    text = _read_text(path)
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise InputError(f"{path}: env map is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise InputError(f"{path}: env map must be a JSON object")
    for key, entry in data.items():
        if not isinstance(entry, dict):
            raise InputError(f"{path}: env map entry {key!r} must be a JSON object")
        if "env" in entry and not isinstance(entry["env"], dict):
            raise InputError(f"{path}: env map entry {key!r}: env must be a JSON object")
        if "test_cmd" in entry and not isinstance(entry["test_cmd"], str):
            raise InputError(f"{path}: env map entry {key!r}: test_cmd must be a string")
    return data


def map_entry(env_map, repo, version=None):
    """The env-map entry for an instance: "<repo>@<version>" when present, else "<repo>", else None."""
    if not isinstance(repo, str):
        return None
    if version is not None and f"{repo}@{version}" in env_map:
        return env_map[f"{repo}@{version}"]
    return env_map.get(repo)


def resolve_env(image, entry, workdir, test_cmd, default_test_cmd):
    """Resolve (env, test_cmd) for one task. Precedence is in design.md, Data Model.

    image: the instance's own image, or None. entry: the env-map entry or None.
    workdir: --workdir or None. test_cmd: --test-cmd or None. env is None when neither an image
    nor a setup is known; test_cmd is None when no source has one.
    """
    entry = entry or {}
    env_entry = entry.get("env") if isinstance(entry.get("env"), dict) else {}
    chosen_image = image or env_entry.get("image")
    if chosen_image:
        env = {"image": chosen_image, "workdir": env_entry.get("workdir") or workdir or "/testbed"}
    elif env_entry.get("setup"):
        env = {"setup": env_entry["setup"]}
    else:
        env = None
    if entry.get("test_cmd") is not None:
        chosen_cmd = entry["test_cmd"]
    elif test_cmd is not None:
        chosen_cmd = test_cmd
    else:
        chosen_cmd = default_test_cmd
    return env, chosen_cmd


def _file_header(entry):
    """The diff --git, ---, +++ lines for one FeatBench file entry, or None when it is malformed.

    An added file gets "new file mode" so git apply accepts "--- /dev/null" under a git header.
    """
    filename = entry.get("filename")
    if not isinstance(filename, str) or filename == "":
        return None
    status = entry.get("status")
    previous = entry.get("previous_filename")
    old = previous if status == "renamed" and isinstance(previous, str) and previous else filename
    lines = [f"diff --git a/{old} b/{filename}"]
    if status == "added":
        lines.append("new file mode 100644")
        lines.append("--- /dev/null")
    else:
        lines.append(f"--- a/{old}")
    lines.append("+++ /dev/null" if status == "removed" else f"+++ b/{filename}")
    return "\n".join(lines) + "\n"


def file_diffs_to_patch(entries):
    """Join FeatBench per-file diffs ({filename, status, patch, previous_filename?}) into one patch.

    Entries are joined in array order. An entry whose patch starts with "diff --git" or "--- " is
    used as is; other patches get the file header first. Entries without a patch string are left
    out. A trailing newline is added when missing. Returns None when the value is not a list of
    file diffs (not a list, an entry that is not an object, or a malformed filename).
    """
    if not isinstance(entries, list):
        return None
    pieces = []
    for entry in entries:
        if not isinstance(entry, dict):
            return None
        patch = entry.get("patch")
        if not isinstance(patch, str) or patch == "":
            continue
        if patch.startswith("diff --git") or patch.startswith("--- "):
            text = patch
        else:
            header = _file_header(entry)
            if header is None:
                return None
            text = header + patch
        if text and not text.endswith("\n"):
            text += "\n"
        pieces.append(text)
    return "".join(pieces)
