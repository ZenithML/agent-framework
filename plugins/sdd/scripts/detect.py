#!/usr/bin/env python3
"""detect: which commands this repository uses, and which changed files are sensitive.

Harness-agnostic (python3 standard library only). It reads the repository and starts nothing but git, so
a repository needs no config: `commands.<name>` in the config is only for what cannot be found here.

Usage:
  detect.py show [--json] [--config PATH]       every command, where it comes from, and the sensitive files
  detect.py sensitive [--base REF] [--config PATH]
                                                the changed files that are sensitive, one per line with the glob

Order for each command: the config; a Makefile or justfile target at the root; a package.json script; then,
for lint, a linter the repository has set up (ESLint, Biome, Ruff, Flake8, golangci-lint, Clippy, RuboCop) and,
for test, pytest, `go test` or `cargo test`. Nothing is ever installed.

Exit:  0 ok, 2 usage or setup problem.
"""
import argparse
import fnmatch
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_CONFIG = ".claude/sdd/config.json"
NAMES = ("install", "test", "lint", "typecheck", "build", "dev")
SKIP_DIRS = {"node_modules", "vendor", "third_party", "example", "examples", "fixtures", "testdata"}
LANGUAGES = {".py": "python", ".pyi": "python", ".go": "go", ".rs": "rust", ".rb": "ruby",
             **{ext: "js" for ext in (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte")}}
WORKSPACES = re.compile(r"\b(turbo|nx|lerna|wsrun)\b|--workspaces?\b|-ws\b|--recursive\b|\s-r\b|workspaces foreach")
SENSITIVE = ("**/auth/**", "**/auth.*", "**/oauth/**", "**/oauth.*", "**/login.*", "**/authentication/**",
             "**/authorization/**", "**/payment/**", "**/payments/**", "**/payment.*", "**/payments.*",
             "**/billing/**", "**/billing.*", "**/secrets/**", "**/credentials/**", "**/.env*", "**/migrations/**",
             "**/migrate/**", "**/alembic/versions/**",
             ".github/workflows/*release*", ".github/workflows/*deploy*", ".github/workflows/*publish*")
NOT_SENSITIVE = ("*.md", "*.mdx", "*.rst", "*.txt", "*.png", "*.jpg", "*.jpeg", "*.gif", "*.svg", "**/docs/**",
                 "**/test/**", "**/tests/**", "**/__tests__/**", "*.test.*", "*.spec.*", "*_test.*", "test_*.py")


class DetectError(Exception):
    """Bad arguments or a setup problem (exit 2)."""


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


def config_path(given):
    """(path, whether it must exist) for a --config value."""
    return Path(given or os.environ.get("SDD_CONFIG") or DEFAULT_CONFIG), bool(given)


def read_config(given=None):
    """The config object. No file at the default path is an empty config; one named with --config must exist."""
    path, named = config_path(given)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if named:
            raise DetectError(f"config {path} does not exist")
        return {}
    except (OSError, ValueError) as exc:
        raise DetectError(f"cannot read config {path}: {exc}")
    if not isinstance(data, dict):
        raise DetectError(f"config {path} must be a JSON object")
    return data


def section(config, name):
    value = config.get(name)
    return value if isinstance(value, dict) else {}


# ---- the repository ---------------------------------------------------------

class Repo:
    """The files that git does not ignore, outside SKIP_DIRS, by folder."""

    def __init__(self, root):
        self.root = Path(root)
        listed = git("ls-files", "-z", "--cached", "--others", "--exclude-standard", cwd=root)
        names = listed.split("\0")[:-1] if listed is not None else [p.name for p in self.root.iterdir() if p.is_file()]
        self.broken = []
        self.files = sorted({n for n in names if not SKIP_DIRS & set(n.split("/")[:-1])})
        self.have = set(self.files)
        self.text = {}

    def folders(self, *patterns):
        """[(folder, file name)] of the files whose name matches, folders in order, parents first."""
        found = {}
        for name in self.files:
            folder, base = posixpath.split(name)
            if any(fnmatch.fnmatchcase(base, p) for p in patterns):
                found.setdefault(folder, base)
        return sorted(found.items())

    def read(self, folder, base):
        name = posixpath.join(folder, base)
        if name not in self.have:
            return ""
        if name not in self.text:
            try:
                self.text[name] = (self.root / name).read_text(encoding="utf-8", errors="replace")
            except OSError:
                self.text[name] = ""
        return self.text[name]

    def package(self, folder):
        text = self.read(folder, "package.json")
        if not text:
            return {}
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            name = posixpath.join(folder, "package.json")
            if name not in self.broken:
                self.broken.append(name)
            return {}
        return data

    def scripts(self, folder):
        found = self.package(folder).get("scripts")
        return {k: v for k, v in found.items() if isinstance(v, str)} if isinstance(found, dict) else {}

    def nearest(self, folder, *names):
        """The first of the names that a folder or one of its parents holds."""
        for up in parents(folder):
            for name in names:
                if posixpath.join(up, name) in self.have:
                    return name
        return None


def parents(folder):
    """The folder itself, then each parent, then the root ('')."""
    out = [folder]
    while folder:
        folder = posixpath.dirname(folder)
        out.append(folder)
    return out


def below(folder, parent):
    return parent == "" or folder == parent or folder.startswith(parent + "/")


def command(run, folder, source, stack="any", tool=None):
    return {"run": run, "dir": folder, "source": posixpath.join(folder, source) if folder else source,
            "stack": stack, "tool": tool}


def installed(root, folder, tool):
    """The path of a program from the folder: in the project's own folders first, then on PATH. None when missing."""
    for up in parents(folder):
        if (Path(root) / up / ".pnp.cjs").exists():  # Yarn without node_modules
            return tool
        for place in ("node_modules/.bin", ".venv/bin", "venv/bin", ".venv/Scripts", "venv/Scripts"):
            for name in (tool, tool + ".exe", tool + ".cmd"):
                if (Path(root) / up / place / name).exists():
                    return posixpath.relpath(posixpath.join(up, place, name), folder or ".")
    return tool if shutil.which(tool) else None


# ---- finding commands -------------------------------------------------------

def target(repo, name):
    """The Makefile or justfile target at the root."""
    for base, tool, pattern in (("Makefile", "make", r"^{}[ \t]*:(?![:=])"), ("makefile", "make", r"^{}[ \t]*:(?![:=])"),
                                ("GNUmakefile", "make", r"^{}[ \t]*:(?![:=])"),
                                ("justfile", "just", r"^@?{}(?![\w-])[^:\n]*:(?!=)"), ("Justfile", "just", r"^@?{}(?![\w-])[^:\n]*:(?!=)")):
        if re.search(pattern.format(re.escape(name)), repo.read("", base), re.M):
            return command(f"{tool} {name}", "", f"{base} target")
    return None


def manager(repo, folder):
    lock = repo.nearest(folder, "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb", "package-lock.json")
    return {"pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "bun.lock": "bun", "bun.lockb": "bun"}.get(lock, "npm")


def usable(name, script):
    if name == "test":
        return "no test specified" not in script and not re.search(r"--watch(All)?\b(?!=false)", script)
    return bool(script.strip())


def scripts(repo, name):
    """[(command, the script's text)] from every package.json, without those that a parent already covers."""
    out = []
    for folder, _ in repo.folders("package.json"):
        found = repo.scripts(folder)
        key = next((k for k in {"dev": ("dev", "start"), "typecheck": ("typecheck", "type-check")}.get(name, (name,))
                    if k in found and usable(name, found[k])), None)
        if key is None or any(below(folder, c["dir"]) and (name != "lint" or WORKSPACES.search(text)) for c, text in out):
            continue
        out.append((command(f"{manager(repo, folder)} run {key}", folder, "package.json script",
                            script_stack(name, found[key])), found[key]))
    return out


def script_stack(name, text):
    """`js` for a lint script that runs only JavaScript tools, else `any`: it may check files of every language."""
    js = re.search(r"\b(eslint|biome|oxlint|stylelint|prettier|tsc|vue-tsc|next lint|ng lint|xo|standard)\b", text)
    other = re.search(r"\b(ruff|flake8|pylint|black|mypy|golangci-lint|go|cargo|clippy|rubocop|shellcheck|make)\b", text)
    return "js" if name != "lint" or (js and not other) else "any"


def js_tool(repo, folder, tool, args):
    pm = manager(repo, folder)
    run = {"pnpm": "pnpm exec", "yarn": "yarn run", "bun": "bunx --no-install"}.get(pm, "npx --no-install")
    return f"{run} {tool} {args}"


def python_tool(repo, folder, tool, args):
    path = installed(repo.root, folder, tool)
    if (path is None or path == tool) and repo.nearest(folder, "poetry.lock"):
        return f"poetry run {tool} {args}".rstrip(), "poetry"
    return f"{path or tool} {args}".rstrip(), tool


def linters(repo):
    """Every linter that has a config of its own."""
    out = []

    def add(run, folder, source, stack, tool):
        if not any(c["linter"] == linter and below(folder, c["dir"]) for c in out):
            out.append({**command(run, folder, source, stack, tool), "linter": linter})

    linter = "eslint"
    places = dict(repo.folders("eslint.config.*", ".eslintrc", ".eslintrc.*"))
    for folder, _ in repo.folders("package.json"):
        if "eslintConfig" in repo.package(folder):
            places.setdefault(folder, "package.json")
    for folder, base in sorted(places.items()):
        add(js_tool(repo, folder, "eslint", "."), folder, base, "js", "eslint")
    linter = "biome"
    for folder, base in repo.folders("biome.json", "biome.jsonc"):
        add(js_tool(repo, folder, "biome", "lint ."), folder, base, "js", "biome")
    linter = "ruff"
    places = dict(repo.folders("ruff.toml", ".ruff.toml"))
    for folder, base in repo.folders("pyproject.toml"):
        if re.search(r"^\[tool\.ruff[\].]", repo.read(folder, base), re.M):
            places.setdefault(folder, base)
    for folder, base in sorted(places.items()):
        run, tool = python_tool(repo, folder, "ruff", "check --output-format concise .")
        add(run, folder, base, "python", tool)
    linter = "flake8"
    places = dict(repo.folders(".flake8"))
    for name in ("setup.cfg", "tox.ini"):
        for folder, base in repo.folders(name):
            if re.search(r"^\[flake8\]", repo.read(folder, base), re.M):
                places.setdefault(folder, base)
    for folder, base in sorted(places.items()):
        run, tool = python_tool(repo, folder, "flake8", ".")
        add(run, folder, base, "python", tool)
    linter = "golangci-lint"
    modules = [folder for folder, _ in repo.folders("go.mod")]
    for config, base in repo.folders(".golangci.*"):
        for folder in [m for m in modules if below(m, config)] or [config]:
            if not any(c["linter"] == linter and c["dir"] == folder for c in out):
                out.append({**command("golangci-lint run ./...", folder, "go.mod", "go", "golangci-lint"), "linter": linter})
    linter = "clippy"
    places = dict(repo.folders("clippy.toml", ".clippy.toml"))
    for folder, base in repo.folders("Cargo.toml"):
        if re.search(r"^\[(workspace\.)?lints\.clippy\]", repo.read(folder, base), re.M):
            places.setdefault(folder, base)
    for folder, base in sorted(places.items()):
        add("cargo clippy", folder, base, "rust", "cargo")
    linter = "rubocop"
    for folder, base in repo.folders(".rubocop.yml"):
        bundled = repo.nearest(folder, "Gemfile")
        add("bundle exec rubocop" if bundled else "rubocop", folder, base, "ruby", "bundle" if bundled else "rubocop")
    return out


def test_runners(repo):
    out = []

    def add(run, folder, source, stack, tool):
        if not any(c["stack"] == stack and below(folder, c["dir"]) for c in out):
            out.append({**command(run, folder, source, stack, tool), "linter": tool})

    places = dict(repo.folders("pytest.ini"))
    for name, pattern in (("pyproject.toml", r"^\[tool\.pytest\b"), ("setup.cfg", r"^\[tool:pytest\]"),
                          ("tox.ini", r"^\[pytest\]")):
        for folder, base in repo.folders(name):
            if re.search(pattern, repo.read(folder, base), re.M):
                places.setdefault(folder, base)
    for folder, base in repo.folders("conftest.py"):
        places.setdefault(posixpath.dirname(folder) if posixpath.basename(folder) in ("test", "tests") else folder, base)
    for name in ("pyproject.toml", "requirements*.txt", "Pipfile"):
        for folder, base in repo.folders(name):
            if re.search(r"(?<![\w-])pytest\b", repo.read(folder, base)):
                places.setdefault(folder, base)
    for folder, base in sorted(places.items()):
        run, tool = python_tool(repo, folder, "pytest", "")
        add(run, folder, base, "python", tool)
    for folder, base in repo.folders("test_*.py"):  # no pytest anywhere above: the standard library's runner
        if posixpath.basename(folder) in ("test", "tests"):
            add(f"python3 -m unittest discover -s {posixpath.basename(folder)}", posixpath.dirname(folder),
                f"{posixpath.basename(folder)}/{base}", "python", "python3")
    for folder, base in repo.folders("go.mod"):
        out.append({**command("go test ./...", folder, base, "go", "go"), "linter": "go test"})
    for folder, base in repo.folders("Cargo.toml"):
        add("cargo test", folder, base, "rust", "cargo")
    return out


def find(repo, name, config):
    """The commands for one name, in the order they run."""
    configured = section(config, "commands").get(name)
    if configured is not None:
        if not isinstance(configured, str):
            raise DetectError(f"commands.{name} must be a string")
        return [command(configured, "", "config")] if configured.strip() else []
    found = target(repo, name)
    if found:
        return [found]
    if name == "install":
        lock = repo.nearest("", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb", "package-lock.json")
        if "package.json" not in repo.have:
            return []
        run = "npm ci" if lock == "package-lock.json" else f"{manager(repo, '')} install"
        return [command(run, "", lock or "package.json", "js")]
    declared = scripts(repo, name)
    out = [c for c, _ in declared]
    for extra in linters(repo) if name == "lint" else test_runners(repo) if name == "test" else []:
        kind = extra.pop("linter")
        if not any(below(extra["dir"], c["dir"]) and (extra["stack"] == "js" or kind in text) for c, text in declared):
            out.append(extra)
    return out


def commands(root, config, names=NAMES):
    repo = Repo(root)
    return {name: find(repo, name, config) for name in names}, repo.broken


def one_line(found):
    """The commands of one name as a single shell command for the root, or None."""
    parts = [f"(cd {shell_quote(c['dir'])} && {c['run']})" if c["dir"] else c["run"] for c in found]
    return " && ".join(parts) or None


def shell_quote(text):
    return text if re.fullmatch(r"[\w./@+-]+", text) else "'" + text.replace("'", "'\\''") + "'"


def touched(found, files):
    """The commands whose folder holds one of the files, without files of another language."""
    def counts(c, name):
        language = LANGUAGES.get(posixpath.splitext(name)[1])
        return below(posixpath.dirname(name), c["dir"]) and (c["stack"] == "any" or language in (None, c["stack"]))
    return [c for c in found if any(counts(c, name) for name in files)]


# ---- the change -------------------------------------------------------------

def commit_sha(ref, cwd=None):
    """The full sha of a commit in the repository, or None."""
    if ref.startswith("-"):
        return None
    return (git("rev-parse", "--verify", "-q", f"{ref}^{{commit}}", cwd=cwd) or "").strip() or None


def merge_base(base, config, cwd=None):
    """The commit where this work left the branch it will merge into."""
    branching = section(config, "branching")
    names = [n for n in (branching.get("devBranch"), branching.get("mainBranch")) if isinstance(n, str) and n]
    refs = [base] if base else [ref for name in names for ref in (f"origin/{name}", name)] or [
        "origin/HEAD", "origin/main", "main", "origin/master", "master"]
    ref = next((r for r in refs if commit_sha(r, cwd)), None)
    if ref is None:
        raise DetectError(f"no branch to compare with (tried {', '.join(refs)}): pass --base REF")
    found = git("merge-base", ref, "HEAD", cwd=cwd)
    if not found:
        raise DetectError(f"no common commit with {ref}: pass --base REF")
    return found.strip()


def count_lines(path):
    """The lines of a new file as git counts them: 0 for a binary file, 1 for a link."""
    try:
        if path.is_symlink():
            return 1
        with path.open("rb") as f:
            chunk = f.read(8000)
            if b"\0" in chunk:
                return 0
            lines, last = 0, b"\n"
            while chunk:
                lines, last = lines + chunk.count(b"\n"), chunk[-1:]
                chunk = f.read(1 << 20)
            return lines + (last != b"\n")
    except OSError:
        return 0


def changed(base, root):
    """(files, changed lines) since base, with uncommitted edits and new files. A moved file is listed under
    both names and counts only its edits, as on a pull request."""
    diff = git("diff", "--numstat", "-z", "--find-renames", "--no-ext-diff", "--no-textconv", "--no-relative",
               base, "--", cwd=root)
    new = git("ls-files", "--others", "--exclude-standard", "-z", cwd=root)
    if diff is None or new is None:
        raise DetectError("git could not list the change")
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


def moved(base, root):
    """{old name: new name} of the files that were moved since base."""
    fields = (git("diff", "--name-status", "-z", "--find-renames", "--diff-filter=R", "--no-relative", base, "--",
                  cwd=root) or "").split("\0")[:-1]
    return {fields[i + 1]: fields[i + 2] for i in range(0, len(fields) - 2, 3)}


# ---- sensitive files --------------------------------------------------------

def matches_glob(path, glob):
    """The rule of gate-tests.py: `*` crosses `/`, a leading `**/` also matches at the root, and a
    glob without `/` also matches the file name."""
    return (fnmatch.fnmatchcase(path, glob)
            or (glob.startswith("**/") and fnmatch.fnmatchcase(path, glob[3:]))
            or ("/" not in glob and fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], glob)))


def sensitive_globs(config):
    """(globs, whether they are the built-in ones)."""
    globs = section(config, "review").get("sensitivePaths")
    if globs is None:
        return SENSITIVE, True
    if not isinstance(globs, list) or not all(isinstance(g, str) for g in globs):
        raise DetectError("review.sensitivePaths must be a list of glob strings")
    return globs, False


def sensitive(files, config):
    """[(file, the first glob it matches, where the glob is from)], in file order."""
    globs, built_in = sensitive_globs(config)
    out = []
    for name in files:
        if built_in and any(matches_glob(name, g) for g in NOT_SENSITIVE):
            continue
        glob = next((g for g in globs if matches_glob(name, g)), None)
        if glob is not None:
            out.append((name, glob, "the built-in list" if built_in else "review.sensitivePaths"))
    return out


# ---- CLI --------------------------------------------------------------------

def cmd_show(args):
    config = read_config(args.config)
    root = repo_root() or os.getcwd()
    found, broken = commands(root, config)
    globs, built_in = sensitive_globs(config)
    if args.json:
        print(json.dumps({"commands": {n: one_line(c) for n, c in found.items()}, "parts": found, "broken": broken,
                          "sensitive": {"built_in": built_in, "globs": list(globs)}}, indent=2))
        return 0
    for name, parts in found.items():
        if not parts:
            print(f"{name}: none found")
        for c in parts:
            print(f"{name}: {one_line([c])}   ({c['source']})")
    for name in broken:
        print(f"NOTE: {name} is not valid JSON and was ignored")
    print(f"sensitive files ({'the built-in list' if built_in else 'review.sensitivePaths'}): {', '.join(globs) or 'none'}")
    return 0


def cmd_sensitive(args):
    config = read_config(args.config)
    root = repo_root()
    if root is None:
        raise DetectError("not inside a git repository")
    files, _ = changed(merge_base(args.base, config, root), root)
    for name, glob, source in sensitive(files, config):
        print(f"{name}: {glob} ({source})".encode("utf-8", "backslashreplace").decode())
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="detect.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("show", help="every command and where it comes from")
    p.add_argument("--json", action="store_true")
    p.add_argument("--config")
    p.set_defaults(func=cmd_show)
    p = sub.add_parser("sensitive", help="the changed files that are sensitive")
    p.add_argument("--base")
    p.add_argument("--config")
    p.set_defaults(func=cmd_sensitive)
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except DetectError as exc:
        print(f"detect: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
