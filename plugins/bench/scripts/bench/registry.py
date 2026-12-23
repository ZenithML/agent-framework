"""Discover dataset adapters in scripts/adapters/.

A module is an adapter when its file name does not start with "_" and it defines NAME, DESCRIPTION
and convert. Files are read in sorted order; a module that fails to import, lacks one of those, or
repeats a NAME already taken by an earlier file is listed as broken and cannot be selected.
"""
import importlib.util
from pathlib import Path
from typing import NamedTuple, Optional

ADAPTERS_DIR = Path(__file__).resolve().parent.parent / "adapters"
DEFAULT_PROBLEM_PREFIX = "INCOMPLETE"


class Adapter(NamedTuple):
    name: str
    description: str
    convert: object
    problem_prefix: str
    file: str


class Broken(NamedTuple):
    file: str
    reason: str


def _text(value):
    return isinstance(value, str) and value.strip() != ""


def _load(path):
    """Return (module, None) when the file imports, else (None, reason)."""
    spec = importlib.util.spec_from_file_location(f"sdd_bench_adapter_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except (Exception, SystemExit) as exc:
        return None, f"import failed: {type(exc).__name__}: {exc}"
    return module, None


def _check(module):
    """Return the reason the module is not an adapter, or None."""
    if not _text(getattr(module, "NAME", None)):
        return "no NAME"
    if not _text(getattr(module, "DESCRIPTION", None)):
        return "no DESCRIPTION"
    if not callable(getattr(module, "convert", None)):
        return "no convert"
    return None


def discover(adapters_dir=None):
    """Return (adapters sorted by name, broken in file order). A missing folder has none."""
    folder = Path(adapters_dir) if adapters_dir is not None else ADAPTERS_DIR
    if not folder.is_dir():
        return [], []
    adapters = []
    broken = []
    first_file = {}
    for path in sorted(folder.glob("*.py")):
        if path.name.startswith("_"):
            continue
        module, reason = _load(path)
        if reason is None:
            reason = _check(module)
        if reason is None and module.NAME in first_file:
            reason = f"duplicate NAME {module.NAME}, first defined in {first_file[module.NAME]}"
        if reason is not None:
            broken.append(Broken(path.name, reason))
            continue
        first_file[module.NAME] = path.name
        adapters.append(Adapter(
            name=module.NAME,
            description=module.DESCRIPTION,
            convert=module.convert,
            problem_prefix=getattr(module, "PROBLEM_PREFIX", DEFAULT_PROBLEM_PREFIX),
            file=path.name))
    adapters.sort(key=lambda adapter: adapter.name)
    return adapters, broken


def find(adapters, name) -> Optional[Adapter]:
    """The adapter called name from a discover() list, or None."""
    for adapter in adapters:
        if adapter.name == name:
            return adapter
    return None
