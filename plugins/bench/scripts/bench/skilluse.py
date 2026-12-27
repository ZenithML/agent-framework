"""`sdd-bench retro skills`: how often each skill of a folder was used in Claude Code session logs.
A use is a Skill tool call or a typed slash command. Only skill names and counts leave this module."""
import json
import re
from pathlib import Path

from bench import clock

SKILLS_SCHEMA = "sdd-bench/skills@1"
COMMAND_RE = re.compile(r"<command-name>([^<>\s]+)</command-name>")
FLAT_PREFIXES = ("sdd-", "game-art-", "render-")
# Skills renamed without a prefix change: the logged name of the former skill counts for the new one.
RENAMED = {"render-init": "game-art-init"}
_FRACTION = re.compile(r"(?<=:\d\d)\.\d+")


def skill_names(folder):
    """The names of the <name>/SKILL.md folders."""
    return sorted(path.name for path in Path(folder).iterdir() if (path / "SKILL.md").is_file())


def match(logged, names):
    """The skill a logged name means, or None."""
    name = logged.removeprefix("/").rpartition(":")[2]
    if name in names:
        return name
    name = RENAMED.get(name, name)
    if name in names:
        return name
    for prefix in FLAT_PREFIXES:
        if name.startswith(prefix):
            short = name[len(prefix):]
            return short if short in names else None
    return None


def _logged_names(line):
    """The skill and command names in one log line."""
    message = line.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if line.get("type") == "assistant" and isinstance(content, list):
        for item in content:
            if (isinstance(item, dict) and item.get("type") == "tool_use"
                    and item.get("name") == "Skill" and isinstance(item.get("input"), dict)):
                skill = item["input"].get("skill")
                if isinstance(skill, str):
                    yield skill
    elif line.get("type") == "user":
        if isinstance(content, list):  # text blocks only: a tool result can quote a command tag
            content = [item.get("text") for item in content
                       if isinstance(item, dict) and item.get("type") == "text"]
        else:
            content = [content]
        for text in content:
            if isinstance(text, str):
                yield from COMMAND_RE.findall(text)


def _timestamp(value):
    if not isinstance(value, str):
        return None
    return clock.parse_datetime(_FRACTION.sub("", value))


def count(folders, names, start, end):
    """([{name, uses, sessions}] for every name, the number of files read), from the **/*.jsonl files
    under `folders`."""
    uses = dict.fromkeys(names, 0)
    sessions = {name: set() for name in names}
    paths = sorted({path for folder in folders for path in Path(folder).rglob("*.jsonl")
                    if path.is_file()})
    read = 0
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                read += 1
                for text in handle:
                    try:
                        line = json.loads(text)
                    except (ValueError, RecursionError):
                        continue
                    if not isinstance(line, dict):
                        continue
                    when = _timestamp(line.get("timestamp"))
                    if when is None or not start <= when <= end:
                        continue
                    session = line.get("sessionId")
                    session = session if isinstance(session, str) and session else path.stem
                    for logged in _logged_names(line):
                        name = match(logged, uses)
                        if name is not None:
                            uses[name] += 1
                            sessions[name].add(session)
        except OSError:
            continue  # a log that cannot be opened is skipped, like a bad line
    rows = [{"name": name, "uses": uses[name], "sessions": len(sessions[name])} for name in names]
    return rows, read
