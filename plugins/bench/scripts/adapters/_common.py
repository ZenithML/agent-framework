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
    return data
