"""affected: which tests a change needs, and the commands that run them. A module of evidence.py, no CLI.

It reads the repository only. ci_tests says whether CI runs the tests of a pull request, pick says which test files a
changed file needs (by import, path or name, then one step at a time through the files that use it), and plan turns a
test command into the commands that run those files. Python 3 standard library only. When unsure it picks more: an
unneeded test costs time, a missing one costs safety.
"""
import fnmatch
import importlib.util
import posixpath
import re
import shlex
from pathlib import Path


def sibling(name):
    """Another script of this folder, as a module."""
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


detect = sibling("detect")
ledger = sibling("ledger")

GENERAL = {"index", "main", "utils", "util", "helpers", "common", "types", "__init__"}  # names that say little
TEST_DIRS = {"test", "tests", "__tests__"}
SUPPORT = {"conftest.py", "__init__.py"}
FILE_LIMIT = 1 << 20
DEPENDENCY = ("package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb",
              "pyproject.toml", "poetry.lock", "Pipfile", "Pipfile.lock", "requirements*.txt", "setup.cfg", "setup.py",
              "tox.ini", "pytest.ini", "go.mod", "go.sum", "Cargo.toml", "Cargo.lock", "Gemfile", "Gemfile.lock",
              "jest.config.*", "vitest.config.*", "vite.config.*", "babel.config.*", ".babelrc", "tsconfig*.json",
              ".mocharc*", "Makefile", "makefile")
DOC_IGNORE = re.compile(r"\.(md|mdx|rst|txt|png|jpe?g|gif|svg|webp)$|^(\*\*/)?(docs?|images?)/")
PR_EVENTS = ("pull_request", "pull_request_target")
GITLAB_RESERVED = {"stages", "variables", "default", "include", "workflow", "before_script", "after_script", "image",
                   "services", "cache"}
WRAPPERS = {"npx", "pnpm", "yarn", "bun", "bunx", "npm", "exec", "run", "poetry", "uv", "--no-install", "--"}
TEST_RUNNER = re.compile(r"(?<![\w-])(pytest|go test|npm (?:run )?test|npm t|pnpm (?:run )?test|yarn (?:run )?test"
                         r"|bun (?:run )?test|make test|node --test|mvn (?:verify|test)|gradle test|cargo test|rspec"
                         r"|jest|vitest|mocha|ctest|tox|nox|phpunit|dotnet test|just test|unittest)\b")
NONE_MARKER = re.compile(r"No tests? found|No test files found|\bRan 0 tests\b|\bno test files\b|\bno tests ran\b",
                         re.I)
PICKS_ITSELF = re.compile(r"(^|\s)--affected\b|\bnx affected\b|--changed(Since)?(=|\s+)[^\s-]")
FROM_PY = re.compile(r"^\s*from\s+(\.*)([\w.]*)\s+import\s+([^\n#]+)", re.M)
IMPORT_PY = re.compile(r"^\s*import\s+([\w.]+(?:\s+as\s+\w+)?(?:\s*,\s*[\w.]+(?:\s+as\s+\w+)?)*)", re.M)
JS_SPEC = re.compile(r"""\b(?:from|import|require|mock)\s*\(?\s*['"]([^'"\n]+)['"]""")
GO_SPEC = re.compile(r'^\s*(?:import\s+)?(?:[\w.]+\s+)?"([^"\n]+)"', re.M)
KEY = re.compile(r"""^(?:- +)?["']?([^"':#]+?)["']?\s*:(?:\s+(.*))?$""")


# ---- CI workflows -----------------------------------------------------------

class Node:
    """A line of a YAML file and the lines nested under it."""

    def __init__(self, text, indent):
        self.text, self.indent, self.children = text, indent, []


def tree(text):
    """The lines nested by indentation. Comments are dropped first; a `- ` item is a node of its own."""
    root = Node("", -1)
    stack = [root]
    for line in text.splitlines():
        body = line.strip()
        if not body or body.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        body = re.sub(r"\s+#.*$", "", body) if body.count('"') % 2 == 0 and body.count("'") % 2 == 0 else body
        while len(stack) > 1:
            top = stack[-1]
            keeps = top.indent == indent and body.startswith("- ") and top.text.endswith(":") \
                and not top.text.startswith("- ")  # `steps:` with its items at the same column
            if top.indent < indent or (top.indent == indent and keeps):
                break
            stack.pop()
        node = Node(body, indent)
        stack[-1].children.append(node)
        stack.append(node)
    return root


def parse(node):
    """(key, value) of a node; the key is None for a list item without `key:`."""
    m = KEY.match(node.text)
    if m:
        return m.group(1).strip(), unquote((m.group(2) or "").strip())
    return None, unquote(node.text[2:].strip() if node.text.startswith("- ") else node.text)


def unquote(text):
    return text[1:-1] if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"" else text


def child(node, key):
    """The first node with this key, in the node itself (a `- key: value` item) or below it."""
    return next((c for c in [node, *node.children] if parse(c)[0] == key), None)


def items(node):
    """The scalar values under a key: an inline list, the inline value, or the list items below it."""
    if node is None:
        return []
    value = parse(node)[1]
    out = [unquote(p.strip()) for p in value.strip("[]{}").split(",") if p.strip()] if value.startswith("[") \
        else ([value] if value else [])
    return out + [parse(c)[1] for c in node.children if parse(c)[0] is None]


def walk(node):
    yield node
    for c in node.children:
        yield from walk(c)


def job_off(node):
    """A job or step that does not count: allowed to fail, switched off, or only for pushes."""
    cont = child(node, "continue-on-error")
    if cont is not None and parse(cont)[1].lower() == "true":
        return True
    cond = child(node, "if")
    text = parse(cond)[1] if cond is not None else ""
    return text.lower() == "false" or any(s in text for s in ("refs/heads/", "== 'push'", '== "push"',
                                                            "!= 'pull_request'"))


def runs_tests(text, commands):
    """Whether a run of a CI step is a test command: a known runner, the repository's own, or a test script."""
    if re.search(r"\|\|\s*true\b", text):
        return False
    if TEST_RUNNER.search(text) or any(c in text for c in commands):
        return True
    return any("test" in p for t in re.findall(r"[\w./-]+\.(?:sh|bash|mjs|cjs|js|ts|py)\b", text)
               for p in t.split("/"))


def trigger_ok(node, bases):
    """Whether a pull request trigger covers the base branches: no paths filter, branch filters that match."""
    if node is None:
        return True
    filters = {parse(c)[0]: c for c in node.children if parse(c)[0]}
    if "paths" in filters:
        return False
    if "paths-ignore" in filters and not all(DOC_IGNORE.search(p) for p in items(filters["paths-ignore"])):
        return False
    if "branches" in filters and not any(fnmatch.fnmatchcase(b, p) for b in bases
                                         for p in items(filters["branches"])):
        return False
    return not ("branches-ignore" in filters and any(fnmatch.fnmatchcase(b, p) for b in bases
                                                     for p in items(filters["branches-ignore"])))


def pr_triggers(root):
    """The pull request events of `on:`: None for a bare event, else the node with its filters."""
    on = child(root, "on")
    if on is None:
        return []
    out = [None for name in items(on) if name.split(":")[0].strip() in PR_EVENTS]
    for c in on.children:
        name = parse(c)[0] or parse(c)[1]
        if name in PR_EVENTS:
            out.append(c)
    return out


def step_tests(step, commands):
    run = child(step, "run")
    return run is not None and runs_tests("\n".join(n.text for n in walk(run)), commands)


def job_counts(repo, job, commands, depth):
    if job_off(job):
        return False
    uses = child(job, "uses")
    if uses is not None:  # a job that calls a workflow of this repository counts when that one tests
        raw = parse(uses)[1]
        if raw.startswith("./") and depth < 2:
            name = posixpath.normpath(raw)
            text = repo.read(posixpath.dirname(name), posixpath.basename(name))
            return bool(text) and github_jobs(repo, tree(text), commands, depth + 1)
        return False
    steps = child(job, "steps")
    return steps is not None and any(step_tests(s, commands) for s in steps.children if not job_off(s))


def github_jobs(repo, root, commands, depth):
    jobs = child(root, "jobs")
    return jobs is not None and any(job_counts(repo, j, commands, depth) for j in jobs.children)


def gitlab_tests(text, commands):
    root = tree(text)
    for job in root.children:
        name = parse(job)[0]
        if not name or name in GITLAB_RESERVED or child(job, "script") is None:
            continue
        allow, when = child(job, "allow_failure"), child(job, "when")
        if allow is not None and parse(allow)[1].lower() == "true":
            continue
        if when is not None and parse(when)[1] in ("manual", "never"):
            continue
        if child(job, "only") is not None or child(job, "except") is not None:
            continue
        rules = child(job, "rules")
        if rules is not None and "merge_request" not in "\n".join(n.text for n in walk(rules)):
            continue
        if any(runs_tests(s, commands) for s in items(child(job, "script"))):
            return True
    return False


def ci_tests(repo, base, commands):
    """The workflow file that tests pull requests into one of the base branches, or None.

    base is a branch name or a list of them; commands are the repository's test commands. Text, not a YAML parser:
    when in doubt a workflow does not count, which only costs time.
    """
    bases = [base] if isinstance(base, str) else list(base)
    commands = [c.strip() for c in commands if c and c.strip()]
    for name in repo.files:
        if name.startswith(".github/workflows/") and name.endswith((".yml", ".yaml")) and "/" not in name[18:]:
            root = tree(repo.read(posixpath.dirname(name), posixpath.basename(name)))
            if any(trigger_ok(t, bases) for t in pr_triggers(root)) and github_jobs(repo, root, commands, 0):
                return name
    if ".gitlab-ci.yml" in repo.have and gitlab_tests(repo.read("", ".gitlab-ci.yml"), commands):
        return ".gitlab-ci.yml"
    return None


def dependency_files(files):
    """The changed files that can change every test: lock files, manifests and runner configuration."""
    return [f for f in files if any(fnmatch.fnmatchcase(posixpath.basename(f), p) for p in DEPENDENCY)]


# ---- picking ----------------------------------------------------------------

def is_test(name, glob=None):
    """The config's test.filePattern when set, else the usual names, else code in a test folder that is not support."""
    if set(name.split("/")[:-1]) & detect.SKIP_DIRS:
        return False
    if glob:
        return detect.matches_glob(name, glob)
    base = posixpath.basename(name)
    if any(fnmatch.fnmatchcase(base, p) for p in ("test_*.py", "*_test.*", "*.test.*", "*.spec.*")):
        return True
    in_test_dir = bool(set(name.split("/")[:-1]) & TEST_DIRS)
    return (detect.LANGUAGES.get(posixpath.splitext(base)[1]) is not None and in_test_dir
            and base not in SUPPORT and not base.startswith("_") and not re.search(r"helper|fixture|mock", base))


def stem(name):
    """cart.ts is cart, cart.test.ts is cart, __init__.py is __init__."""
    return posixpath.basename(name).split(".")[0]


def subject(name):
    """The source a test is named after: test_cart.py, cart_test.go and cart.spec.ts are cart."""
    return re.sub(r"^test_|_test$", "", stem(name))


def strip_ext(name):
    return posixpath.splitext(name)[0]


def clean_path(path):
    path = posixpath.normpath(path) if path else ""
    return "" if path == "." else path


def imports_of(name, text):
    """(kind, key) for each module a file imports. A relative import is an exact path of the repository, any other
    is a suffix (pkg.mod matches src/pkg/mod), and a Go import path is matched by the folder it ends with."""
    folder, ext = posixpath.dirname(name), posixpath.splitext(name)[1]
    keys = []
    if ext in (".py", ".pyi"):
        for dots, module, names in FROM_PY.findall(text):
            base = folder
            for _ in range(len(dots) - 1):
                base = posixpath.dirname(base)
            kind, path = ("exact", clean_path(posixpath.join(base, module.replace(".", "/")))) if dots \
                else ("suffix", module.replace(".", "/"))
            if path:
                keys.append((kind, path))
            for part in names.split(","):
                n = part.split(" as ")[0].strip().strip("()").strip()
                if n and n != "*":
                    keys.append((kind, clean_path(posixpath.join(path, n))))
        for names in IMPORT_PY.findall(text):
            for part in names.split(","):
                keys.append(("suffix", strip_ext(part.split(" as ")[0].strip().replace(".", "/"))))
    elif detect.LANGUAGES.get(ext) == "js":
        for spec in JS_SPEC.findall(text):
            if spec.startswith("."):
                keys.append(("exact", strip_ext(posixpath.normpath(posixpath.join(folder, spec)))))
            else:
                keys.append(("suffix", strip_ext(re.sub(r"^(@|~)/", "", spec))))
    elif ext == ".go":
        keys += [("gopkg", p) for p in GO_SPEC.findall(text)]
    return [(k, key) for k, key in keys if key]


class Index:
    """The files of a repository, read when first needed, with what each one imports and names."""

    def __init__(self, repo, glob=None):
        self.repo, self.glob, self.texts, self.keys, self.users_of = repo, glob, {}, {}, {}
        self.names = [n for n in repo.files if self.small(n)]
        self.tests = {n for n in self.names if is_test(n, glob)}

    def small(self, name):
        try:
            return (self.repo.root / name).stat().st_size <= FILE_LIMIT
        except OSError:
            return False

    def text(self, name):
        if name not in self.texts:
            self.texts[name] = self.repo.read(posixpath.dirname(name), posixpath.basename(name))
        return self.texts[name]

    def imports(self, name):
        if name not in self.keys:
            self.keys[name] = imports_of(name, self.text(name))
        return self.keys[name]

    def refers(self, name, target, t_dir, st, weak):
        """Whether a file imports, names or is named after the target."""
        t_noext = strip_ext(target)
        same = posixpath.dirname(name) == t_dir
        if target.endswith(".go") and name.endswith(".go") and same and name in self.tests:
            return True  # a Go test in the same package
        for kind, key in self.imports(name):
            if kind == "gopkg":
                if t_dir and (key == t_dir or key.endswith("/" + t_dir)):
                    return True
            elif kind == "exact":
                if key == t_noext or (posixpath.basename(t_noext) == "index" and key == t_dir):
                    return True
            elif t_noext == key or t_noext.endswith("/" + key):
                return True
        text = self.text(name)
        if target in text:
            return True
        if not st or (weak and not same):  # a general or short name counts only with its folder
            return False
        if re.search(rf"(?<![\w-]){re.escape(st)}(?![\w-])", text):
            return True
        return name in self.tests and subject(name) == st

    def users(self, target):
        if target not in self.users_of:
            t_dir, st = posixpath.dirname(target), stem(target)
            if posixpath.basename(target) == "conftest.py":  # every test below it uses it
                found = [t for t in sorted(self.tests) if t != target and (not t_dir or t.startswith(t_dir + "/"))]
            else:
                weak = len(st) <= 3 or st in GENERAL
                found = [n for n in self.names if n != target and self.refers(n, target, t_dir, st, weak)]
            self.users_of[target] = found
        return self.users_of[target]

    def follow(self, target):
        """The tests for a file: its users that are tests, else the tests of its users, one step at a time."""
        seen, level = {target}, [target]
        while level:
            nxt = []
            for t in level:
                for u in self.users(t):
                    if u not in seen:
                        seen.add(u)
                        nxt.append(u)
            tests = sorted(u for u in nxt if u in self.tests)
            if tests:
                return tests
            level = [u for u in nxt if u not in self.tests]
        return []


def pick(repo, files, glob=None, docs_root="docs"):
    """{changed file: the test files it needs}. Documentation is left out; a deleted file is followed, never run."""
    index = Index(repo, glob)
    picked = {}
    for name in files:
        if ledger.is_doc(name, docs_root):
            continue
        picked[name] = [name] if name in index.tests else index.follow(name)
    return picked


# ---- running single tests ---------------------------------------------------

def result(kind, runs=(), files=(), note=""):
    return {"kind": kind, "runs": list(runs), "files": sorted(set(files)), "note": note}


def rel(name, folder):
    """A repository path as the part's folder sees it."""
    return name[len(folder) + 1:] if folder and name.startswith(folder + "/") else name


def join_cmd(prefix, last):
    return f"{prefix} && {last}" if prefix else last


def split_last(text):
    """The commands before the last one of a chain (`&&`, `;` or a new line), and that last one."""
    parts = [p.strip() for p in re.split(r"&&|;|\n", text) if p.strip()]
    return (" && ".join(parts[:-1]), parts[-1]) if parts else ("", "")


def runner_of(text):
    """(runner, tokens): the runner of a command after its wrappers (npx, pnpm exec, poetry run, python -m), or None."""
    try:
        tokens = shlex.split(text)
    except ValueError:
        return None, []
    i = 0
    while i < len(tokens) and tokens[i] in WRAPPERS:
        i += 1
    rest = tokens[i:]
    if len(rest) >= 2 and re.fullmatch(r"python[\d.]*", posixpath.basename(rest[0])) and rest[1] == "-m":
        rest = rest[2:]
    if not rest:
        return None, tokens
    first = posixpath.basename(rest[0])
    if first in ("jest", "vitest", "pytest", "unittest"):
        return first, tokens
    if first == "node" and "--test" in rest:
        return "node", tokens
    if first == "go" and rest[1:2] == ["test"]:
        return "go", tokens
    return None, tokens


def make_recipe(repo, target):
    """The recipe of a Makefile target, its lines joined with `&&`, or None."""
    text = next((t for t in (repo.read("", n) for n in ("Makefile", "makefile", "GNUmakefile")) if t), "")
    lines, inside = [], False
    for line in text.splitlines():
        if re.match(rf"^{re.escape(target)}\s*:(?![:=])", line):
            inside = True
        elif inside and line.startswith("\t"):
            lines.append(line[1:].strip().lstrip("@-"))
        elif inside and line.strip() and not line.startswith("#"):
            break
    return " && ".join(line for line in lines if line) or None


def resolved(repo, part):
    """The command text behind a part: a package.json script or a Makefile recipe it calls, at most twice."""
    text = part["run"]
    for _ in range(2):
        m = re.fullmatch(r"(?:npm|pnpm|yarn|bun) (?:run )?([\w:.-]+)", text.strip())
        nxt = repo.scripts(part["dir"]).get(m.group(1)) if m else None
        if not m:
            m = re.fullmatch(r"make ([\w.-]+)", text.strip())
            nxt = make_recipe(repo, m.group(1)) if m else None
        if not nxt:
            break
        text = nxt
    return text


def extend(part, body, args):
    """The part's command with extra arguments. npm passes them after `--` to the script's last command."""
    outer = part["run"]
    if body == outer or re.match(r"(npm|pnpm|yarn|bun) ", outer):
        return f"{outer}{' -- ' if outer.startswith('npm ') else ' '}{args}"
    return f"{body} {args}"


PYTEST_VALUE_OPTIONS = {"-c", "-p", "-o", "-W", "--rootdir", "--config-file", "--confcutdir", "--basetemp",
                        "--ignore", "--ignore-glob", "--deselect", "--junitxml", "--cov-config"}


def keep_args(tokens, where):
    """The runner's arguments without the paths that name an existing file or folder, which are given again.
    A path that is the value of an option such as --rootdir stays."""
    out = []
    for i, tok in enumerate(tokens):
        if i and not tok.startswith("-") and tokens[i - 1] not in PYTEST_VALUE_OPTIONS and (where / tok).exists():
            continue
        out.append(tok)
    return out


def go_packages(repo, folder, changed):
    """The packages below the folder that the changed Go files are in, and the packages that import them."""
    dirs = {posixpath.dirname(c) for c in changed if c.endswith(".go")}
    dirs.discard("")
    if dirs:
        for name in repo.files:
            if name.endswith(".go") and any(k == "gopkg" and (key == d or key.endswith("/" + d))
                                            for d in dirs for k, key in imports_of(name, repo.read(
                                                posixpath.dirname(name), posixpath.basename(name)))):
                dirs.add(posixpath.dirname(name))
    pkgs = []
    for d in sorted(dirs):
        if detect.below(d, folder) and (repo.root / d).is_dir():
            pkgs.append("./" + rel(d, folder) if rel(d, folder) else ".")
    return pkgs


def plan(repo, part, tests, by_path, changed, base, test_one=""):
    """What runs for one part of the test command when the scope is affected.

    tests are the picked test files, by_path those that the runner must be given by path (from a deleted or
    non-JavaScript change, or --files), changed the changed files that exist, base the merge base (None: no graph
    run). Returns {"kind", "runs", "files", "note"}: kind is own (the runner picks its own tests), files (the runs
    name tests), whole (the runner cannot run single tests) or none. Runs go in the part's folder.
    """
    folder, outer = part["dir"], part["run"]
    body = resolved(repo, part)
    prefix, last = split_last(body)
    mine = sorted(t for t in tests if detect.touched([part], [t]))
    if PICKS_ITSELF.search(body):
        return result("own", [outer])
    if test_one:  # the user's own single-file command comes before every runner row
        if not mine:
            return result("none")
        return result("files", [test_one.replace("{file}", shlex.quote(rel(t, folder))) for t in mine], mine)
    name, tokens = runner_of(last)
    if name is None or (name in ("pytest", "unittest", "node", "go") and re.search(r"[|<>`$(){}\\]", last)):
        return result("whole", [outer])
    where = repo.root / folder
    if name in ("jest", "vitest"):
        runs, note = [], ""
        if base and any(detect.below(c, folder) and detect.LANGUAGES.get(posixpath.splitext(c)[1]) == "js"
                        for c in changed):
            flag = f"--changedSince={base}" if name == "jest" else f"--changed={base}"
            runs.append(extend(part, body, f"{flag} --passWithNoTests"))
            note = "tests that import the change"
        byp = [t for t in mine if t in by_path]
        if byp:
            names = " ".join(shlex.quote(rel(t, folder)) for t in byp)
            runs.append(extend(part, body, (f"--runTestsByPath {names}" if name == "jest" else names)))
        return result("files" if runs else "none", runs, byp, note)
    if name == "pytest":
        if not mine:
            return result("none")
        args = keep_args(tokens, where) + [rel(t, folder) for t in mine]
        return result("files", [join_cmd(prefix, shlex.join(args))], mine)
    if name == "unittest":
        if not mine:
            return result("none")
        runs = []
        for t in mine:
            d, f = posixpath.split(rel(t, folder))
            cmd = f"python3 -m unittest discover -s {shlex.quote(d or '.')} -p {shlex.quote(f)}"
            runs.append(join_cmd(prefix, cmd))
        return result("files", runs, mine)
    if name == "node":
        if not mine:
            return result("none")
        flags = [t for t in tokens if t.startswith("-")]
        return result("files", [join_cmd(prefix, shlex.join(["node", *flags, *[rel(t, folder) for t in mine]]))], mine)
    if name == "go":
        if "./..." not in tokens:
            return result("whole", [outer])
        pkgs = go_packages(repo, folder, changed)
        if not pkgs:
            return result("none")
        args = [x for t in tokens for x in (pkgs if t == "./..." else [t])]
        return result("files", [join_cmd(prefix, shlex.join(args))], (), "the packages that import the change")
    return result("whole", [outer])


def reports_none(cmd, code, out):
    """Whether the runner says that it found no test to run (pytest exits 5 for that)."""
    return bool(NONE_MARKER.search(out or "")) or (code == 5 and "pytest" in cmd)


def single_file(repo, parts, name):
    """(folder, command, why) that runs one test file with the runner of its part; command is None when it cannot."""
    part = next((p for p in parts if detect.touched([p], [name])), None)
    if part is None:
        return None, None, "no test command covers it"
    res = plan(repo, part, [name], {name}, [name], None)
    if res["kind"] != "files" or len(res["runs"]) != 1:
        return part["dir"], None, f"`{part['run']}` cannot run one test file"
    return part["dir"], res["runs"][0], ""
