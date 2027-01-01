"""affected: which tests a change needs, and the commands that run them. A module of evidence.py, no CLI.

It reads the repository only. ci_tests says whether CI runs the tests of a pull request (workflows and GitLab
jobs, read against the paths of the real change), pick says which test files a changed file needs (by import, by
its file name with the extension, by path, by name, then one step at a time through the files that use it), and plan
turns a test command into the commands that run those files. Python 3 standard library only. When unsure it picks
more: an unneeded test costs time, a missing one costs safety.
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
USUAL_TESTS = ("test_*.py", "*_test.*", "*.test.*", "*.spec.*")
TEST_DIRS = {"test", "tests", "__tests__"}
SUPPORT = {"conftest.py", "__init__.py"}
FILE_LIMIT = 1 << 20
CODE_EXT = set(detect.LANGUAGES)
DEPENDENCY = ("package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb",
              "pyproject.toml", "poetry.lock", "Pipfile", "Pipfile.lock", "requirements*.txt", "setup.cfg", "setup.py",
              "tox.ini", "pytest.ini", "go.mod", "go.sum", "Cargo.toml", "Cargo.lock", "Gemfile", "Gemfile.lock",
              "jest.config.*", "vitest.config.*", "vite.config.*", "babel.config.*", ".babelrc", "tsconfig*.json",
              ".mocharc*", "Makefile", "makefile")
LOCK_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb", "Cargo.lock", "poetry.lock",
              "Pipfile.lock", "go.sum", "composer.lock", "Gemfile.lock"}
PR_EVENTS = ("pull_request", "pull_request_target")
GITLAB_RESERVED = {"stages", "variables", "default", "include", "workflow", "before_script", "after_script", "image",
                   "services", "cache"}
WRAPPERS = {"npx", "pnpm", "yarn", "bun", "bunx", "npm", "exec", "run", "poetry", "uv", "--no-install", "--"}
ASSIGN = re.compile(r"^[A-Za-z_]\w*=")
METACHAR = re.compile(r"[|<>`$(){}\\]")
TEST_RUNNER = re.compile(r"(?<![\w-])(pytest|go test|npm (?:run )?test|npm t|pnpm (?:run )?test|yarn (?:run )?test"
                         r"|bun (?:run )?test|make test|node --test|mvn (?:verify|test)|gradle test"
                         r"|gradlew\s+(?:\S+\s+)*(?:test|check)|mvnw\s+(?:\S+\s+)*(?:test|verify)|cargo test|rspec"
                         r"|jest|vitest|mocha|ctest|tox|nox|phpunit|dotnet test|just test|unittest)\b")
INSTALL = re.compile(r"\b(pip3?|npm|pnpm|yarn|bun|cargo|gem|bundle|poetry|uv|apt(?:-get)?|brew|composer)\s+"
                     r"(install|add|get|i|ci)\b")
NONE_MARKER = re.compile(r"No tests? found|No (?:\w+ )?test files found|\bRan 0 tests\b|\bno test files\b|\bno tests ran\b",
                         re.I)
PICKS_ITSELF = re.compile(r"(^|\s)--affected\b|\bnx affected\b|--changed(Since)?(=|\s+)[^\s-]")
PYTEST_VALUE_OPTIONS = {"-c", "-p", "-o", "-W", "--rootdir", "--config-file", "--confcutdir", "--basetemp",
                        "--ignore", "--ignore-glob", "--deselect", "--junitxml", "--cov-config"}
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


def glob_regex(glob):
    """A GitHub path filter: `*` stops at a slash, `**` does not, `?` is one character that is not a slash."""
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif glob.startswith("**", i):
            out, i = out + ".*", i + 2
        elif glob[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif glob[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(glob[i]), i + 1
    return re.compile(out + r"\Z")


def gh_match(path, patterns):
    """Whether GitHub's filter list matches the path: the last pattern that matches decides, `!` negates."""
    matched = False
    for p in patterns:
        negated = p.startswith("!")
        if glob_regex(p[1:] if negated else p).match(path):
            matched = not negated
    return matched


def job_off(node):
    """A job or step that does not count: allowed to fail, switched off, or only for pushes."""
    cont = child(node, "continue-on-error")
    if cont is not None and parse(cont)[1].lower() == "true":
        return True
    cond = child(node, "if")
    text = parse(cond)[1] if cond is not None else ""
    return text.lower() == "false" or any(s in text for s in ("refs/heads/", "== 'push'", '== "push"',
                                                            "!= 'pull_request'"))


def test_level(repo, text, commands):
    """0 when a run is not a test run, 1 when it runs tests, 2 when it runs the repository's own test command.

    Installs do not count. A script counts when its own text runs tests, or runs the repository's command; it is read
    one level, from the repository, and a script with `test` in its name alone does not count.
    """
    if re.search(r"\|\|\s*true\b", text):
        return 0
    body = " && ".join(s for s in re.split(r"&&|;|\n", text) if s.strip() and not INSTALL.search(s))
    if not body:
        return 0
    if any(c in body for c in commands):
        return 2
    if TEST_RUNNER.search(body):
        return 1
    for script in re.findall(r"(?<![\w.-])((?:\./)?[\w./-]+\.(?:sh|bash|mjs|cjs|js|ts|py))\b", body):
        name = posixpath.normpath(script)
        if name in repo.have:
            content = repo.read(posixpath.dirname(name), posixpath.basename(name))
            if any(c in content for c in commands) or any(name in c for c in commands):
                return 2
            if TEST_RUNNER.search(content):
                return 1
    return 0


def trigger_ok(node, bases, changed):
    """Whether a pull request trigger covers the change: its types, paths and branch filters, as GitHub reads them."""
    if node is None:
        return True
    filters = {parse(c)[0]: c for c in node.children if parse(c)[0]}
    if "types" in filters and not {"opened", "synchronize"} & set(items(filters["types"])):
        return False
    if "paths" in filters and not any(gh_match(c, items(filters["paths"])) for c in changed):
        return False
    if "paths-ignore" in filters and not any(not gh_match(c, items(filters["paths-ignore"])) for c in changed):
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


def step_level(repo, step, commands):
    run = child(step, "run")
    return 0 if run is None else test_level(repo, "\n".join(n.text for n in walk(run)), commands)


def job_level(repo, job, commands, depth):
    if job_off(job):
        return 0
    uses = child(job, "uses")
    if uses is not None:  # a job that calls a workflow of this repository counts when that one tests
        raw = parse(uses)[1]
        if raw.startswith("./") and depth < 2:
            name = posixpath.normpath(raw)
            return github_jobs(repo, tree(repo.read(posixpath.dirname(name), posixpath.basename(name))), commands,
                               depth + 1)
        return 0
    steps = child(job, "steps")
    if steps is None:
        return 0
    return max([step_level(repo, s, commands) for s in steps.children if not job_off(s)] or [0])


def github_jobs(repo, root, commands, depth):
    jobs = child(root, "jobs")
    if jobs is None:
        return 0
    return max([job_level(repo, j, commands, depth) for j in jobs.children] or [0])


def gitlab_level(repo, text, commands):
    best = 0
    for job in tree(text).children:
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
        best = max([best] + [test_level(repo, s, commands) for s in items(child(job, "script"))])
    return best


def ci_tests(repo, base, commands, changed=(), docs_root="docs"):
    """The workflow file that tests pull requests into one of the base branches, or None.

    base is a branch name or a list of them; commands are the repository's test commands; changed are the files of
    the real change, which the paths filters of a workflow are read against (documentation does not count). When two
    workflows test, the one that runs the repository's own command is named. Text, not a YAML parser: when in doubt a
    workflow does not count, which only costs time.
    """
    bases = [base] if isinstance(base, str) else list(base)
    commands = [c.strip() for c in commands if c and c.strip()]
    code = [f for f in changed if not ledger.is_doc(f, docs_root)]
    best, found = 0, None
    for name in repo.files:
        if name.startswith(".github/workflows/") and name.endswith((".yml", ".yaml")) and "/" not in name[18:]:
            root = tree(repo.read(posixpath.dirname(name), posixpath.basename(name)))
            level = github_jobs(repo, root, commands, 0) if any(trigger_ok(t, bases, code)
                                                               for t in pr_triggers(root)) else 0
            if level > best:
                best, found = level, name
    if ".gitlab-ci.yml" in repo.have:
        level = gitlab_level(repo, repo.read("", ".gitlab-ci.yml"), commands)
        if level > best:
            best, found = level, ".gitlab-ci.yml"
    return found


def dependency_files(files):
    """The changed files that can change every test: lock files, manifests and runner configuration."""
    return [f for f in files if any(fnmatch.fnmatchcase(posixpath.basename(f), p) for p in DEPENDENCY)]


# ---- picking ----------------------------------------------------------------

def split_pattern(pattern):
    """test.filePattern: comma-separated globs, as gate-tests.py reads it. A list is taken as it is."""
    if not pattern:
        return []
    if isinstance(pattern, str):
        return [g.strip() for g in pattern.split(",") if g.strip()]
    return list(pattern)


def is_test(name, pattern=None):
    """A test file: it matches test.filePattern or the usual names, or it is code in a test folder that is not support.
    Nothing under a skipped folder or __pycache__ is a test."""
    parts = name.split("/")
    if set(parts[:-1]) & (detect.SKIP_DIRS | {"__pycache__"}):
        return False
    base = posixpath.basename(name)
    if any(detect.matches_glob(name, g) for g in split_pattern(pattern)):
        return True
    if any(fnmatch.fnmatchcase(base, p) for p in USUAL_TESTS):
        return True
    return (posixpath.splitext(base)[1] in CODE_EXT and bool(set(parts[:-1]) & TEST_DIRS)
            and base not in SUPPORT and not base.startswith("_") and not re.search(r"helper|fixture|mock", base))


def stem(name):
    """cart.ts is cart, cart.test.ts is cart, __init__.py is __init__."""
    return posixpath.basename(name).split(".")[0]


def subject(name):
    """The source a test is named after: test_cart.py, cart_test.go and cart.spec.ts are cart."""
    return re.sub(r"^test_|_test$", "", stem(name))


def strip_ext(name):
    """Without a code extension only: `cart.service` stays, `cart.service.ts` is `cart.service`."""
    root, ext = posixpath.splitext(name)
    return root if ext in CODE_EXT else name


def clean_path(path):
    path = posixpath.normpath(path) if path else ""
    return "" if path == "." else path


def suffixes(path):
    """`a/b/c` and its suffixes `b/c` and `c`."""
    parts = path.split("/")
    return ["/".join(parts[i:]) for i in range(len(parts))]


def imports_of(name, text):
    """(kind, key) for each module a file imports. A relative import is an exact path of the repository, any other
    is a suffix (pkg.mod matches src/pkg/mod), and a Go import path is matched by the package it names."""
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
                keys.append(("suffix", part.split(" as ")[0].strip().replace(".", "/")))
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
    """The files of a repository, each read once. Dictionaries map an import key, a file name with its extension
    (or a path) and a test's subject to the files that have it, so a changed file is matched by lookups, not by
    scanning every text. Lock files and binary files are skipped; documentation is a user only when it changed."""

    def __init__(self, repo, pattern, changed, docs_root):
        self.tests, self.names, self.subjects = set(), [], {}
        self.imports, self.mentions, self.users_of = {}, {}, {}
        self.repo, self.pattern = repo, pattern
        changed = set(changed)
        for name in repo.files:
            if ledger.is_doc(name, docs_root) and name not in changed:
                continue
            if posixpath.basename(name) in LOCK_FILES or not self.small(name):
                continue
            text = repo.read(posixpath.dirname(name), posixpath.basename(name))
            if "\0" in text[:8000]:
                continue
            self.names.append(name)
            if is_test(name, pattern):
                self.tests.add(name)
                self.subjects.setdefault(subject(name), set()).add(name)
            for _, key in imports_of(name, text):
                for s in suffixes(key):
                    self.imports.setdefault(s, set()).add(name)
            for token in set(re.findall(r"[\w./-]+", text)):
                token = token.lstrip("./").rstrip(".")
                if "." in token or "/" in token:
                    for s in suffixes(token):
                        self.mentions.setdefault(s, set()).add(name)

    def small(self, name):
        try:
            return (self.repo.root / name).stat().st_size <= FILE_LIMIT
        except OSError:
            return False

    def users(self, target):
        """The files that use a changed file: import it, name its file with the extension, or are named after it."""
        if target not in self.users_of:
            self.users_of[target] = self._users(target)
        return self.users_of[target]

    def _users(self, target):
        t_dir, base = posixpath.dirname(target), posixpath.basename(target)
        ext = posixpath.splitext(base)[1]
        st = stem(target)
        weak = len(st) <= 3 or st in GENERAL
        if base == "conftest.py":  # every test below it uses it
            return sorted(t for t in self.tests if t != target and (not t_dir or t.startswith(t_dir + "/")))
        ids = [t_dir] if ext == ".go" else [strip_ext(target)]
        if st in ("__init__", "index") and t_dir:  # `import pkg` and `./folder` name the package file
            ids.append(t_dir)
        found = set()
        for ident in ids:
            for s in suffixes(ident):
                found |= self.imports.get(s, set())
        found |= self.mentions.get(target, set())  # the path
        names = self.mentions.get(base, set())  # the file name with its extension
        found |= {n for n in names if posixpath.dirname(n) == t_dir} if weak else names
        if st:  # named after: a short or general name only in its own folder
            same = {t for t in self.subjects.get(st, set()) if posixpath.dirname(t) == t_dir}
            found |= same if weak else self.subjects.get(st, set())
        if ext == ".go":  # the tests of the same package
            found |= {t for t in self.tests if posixpath.dirname(t) == t_dir and t.endswith(".go")}
        found.discard(target)
        return sorted(found)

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


def pick(repo, files, pattern=None, docs_root="docs"):
    """{changed file: the test files it needs}. Documentation is left out; a deleted file is followed, never run."""
    index = Index(repo, pattern, files, docs_root)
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


def join_tokens(tokens):
    """Shell text for tokens. An environment assignment keeps its name and has its value quoted."""
    out = []
    for t in tokens:
        if ASSIGN.match(t):
            name, value = t.split("=", 1)
            out.append(f"{name}={shlex.quote(value)}")
        else:
            out.append(shlex.quote(t))
    return " ".join(out)


def split_last(text):
    """The commands before the last one of a chain (`&&`, `;` or a new line), and that last one."""
    parts = [p.strip() for p in re.split(r"&&|;|\n", text) if p.strip()]
    return (" && ".join(parts[:-1]), parts[-1]) if parts else ("", "")


def runner_of(text):
    """(runner, tokens): the runner of a command after its environment settings and wrappers, or None."""
    try:
        tokens = shlex.split(text)
    except ValueError:
        return None, []
    i = 0
    while i < len(tokens):
        if ASSIGN.match(tokens[i]) or tokens[i] in WRAPPERS:
            i += 1
        elif tokens[i] in ("env", "cross-env"):
            i += 1
            while i < len(tokens) and (tokens[i].startswith("-") or ASSIGN.match(tokens[i])):
                i += 2 if tokens[i] == "-u" else 1
        else:
            break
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


def keep_args(tokens, where):
    """The runner's arguments without the paths that name an existing file or folder, which are given again.
    A path that is the value of an option such as --rootdir stays."""
    out = []
    for i, tok in enumerate(tokens):
        if i and not tok.startswith("-") and tokens[i - 1] not in PYTEST_VALUE_OPTIONS and (where / tok).exists():
            continue
        out.append(tok)
    return out


def value_of(tokens, option):
    if option not in tokens or tokens.index(option) + 1 >= len(tokens):
        return None
    return tokens[tokens.index(option) + 1]


def package_chain(repo, top, folder):
    """Whether every folder from top down to folder is a package (holds __init__.py)."""
    cur = top
    for seg in folder[len(top) + 1:].split("/"):
        cur = f"{cur}/{seg}"
        if f"{cur}/__init__.py" not in repo.have:
            return False
    return True


def cov_flag(repo, folder, last):
    """Whether pytest runs with coverage: --cov in the command or in the folder's pytest configuration."""
    if "--cov" in last:
        return True
    return any("--cov" in repo.read(folder, n) for n in ("pytest.ini", "setup.cfg", "tox.ini", "pyproject.toml"))


def module_of(repo, folder):
    """(module path, folder of its go.mod) of the nearest go.mod above the folder, or None."""
    for up in detect.parents(folder):
        if posixpath.join(up, "go.mod") in repo.have:
            m = re.search(r"^module\s+(\S+)", repo.read(up, "go.mod"), re.M)
            if m:
                return m.group(1), up
    return None


def import_path(repo, folder):
    mod = module_of(repo, folder)
    if mod is None:
        return None
    path, up = mod
    rest = folder[len(up) + 1:] if up and folder.startswith(up + "/") else ("" if folder == up else folder)
    return posixpath.join(path, rest) if rest else path


def go_packages(repo, folder, changed):
    """The packages below the folder that a change reaches: the packages of the changed files (a changed file that is
    not Go counts for the nearest folder with Go files), then every package that imports one of them, to a fixpoint."""
    pkg_dirs = {posixpath.dirname(n) for n in repo.files if n.endswith(".go")}
    seed = set()
    for c in changed:
        d = posixpath.dirname(c)
        if c.endswith(".go"):
            seed.add(d)
        else:
            seed.add(next((up for up in detect.parents(d) if up in pkg_dirs), None))
    seed.discard(None)
    imports = {}
    for n in repo.files:
        if n.endswith(".go"):
            text = repo.read(posixpath.dirname(n), posixpath.basename(n))
            imports[n] = {k for kind, k in imports_of(n, text) if kind == "gopkg"}
    members = set(seed)
    paths = {p for p in (import_path(repo, d) for d in members) if p}
    grown = True
    while grown:
        grown = False
        for n, imps in imports.items():
            d = posixpath.dirname(n)
            if d not in members and imps & paths:
                members.add(d)
                p = import_path(repo, d)
                if p:
                    paths.add(p)
                grown = True
    out = []
    for d in sorted(members):
        if d in pkg_dirs and detect.below(d, folder):
            out.append("." if d == folder else "./" + rel(d, folder))
    return out


def plan(repo, part, tests, by_path, changed, base, test_one="", pattern=None):
    """What runs for one part of the test command when the scope is affected.

    tests are the picked test files; by_path are those that the runner must be given by path (a change that the graph
    run does not follow: outside the folder, deleted, not JavaScript, or --files); changed are the changed code files,
    deleted ones too; base is the merge base (None: no graph run). test_one is commands.testOne, used for the files
    that match the pattern (test.filePattern; all of them when there is none). Returns {"kind", "runs", "files",
    "note"}: kind is own (the runner picks its own tests), files, whole (the runner cannot run single tests) or none.
    Runs go in the part's folder.
    """
    folder, outer = part["dir"], part["run"]
    body = resolved(repo, part)
    prefix, last = split_last(body)
    mine = sorted(t for t in tests if detect.touched([part], [t]))
    if PICKS_ITSELF.search(body):
        return result("own", [outer])
    if test_one and mine:
        globs = split_pattern(pattern)
        fits = [t for t in mine if not globs or any(detect.matches_glob(t, g) for g in globs)]
        rest = [t for t in mine if t not in fits]
        one = [test_one.replace("{file}", shlex.quote(rel(t, folder))) for t in fits]
        if not rest:
            return result("files", one, fits)
        other = plan(repo, part, rest, by_path, changed, base, "", pattern)
        if other["kind"] in ("own", "whole"):
            return other
        if other["kind"] == "none":
            note = f"no runner here for {len(rest)} test files"
            return result("files", one, fits, note) if one else result("none", (), (), note)
        return result("files", one + other["runs"], fits + other["files"], other["note"])
    name, tokens = runner_of(last)
    if name is None or (METACHAR.search(last) and (name in ("pytest", "unittest", "node", "go")
                                                   or (name in ("jest", "vitest") and body != outer))):
        return result("whole", [outer])
    where = repo.root / folder
    if name in ("jest", "vitest"):
        runs, note = [], ""
        if base and any(detect.below(c, folder) and c in repo.have and detect.LANGUAGES.get(
                posixpath.splitext(c)[1]) == "js" for c in changed):
            flags = (f"--changedSince={base} --passWithNoTests --coverage=false" if name == "jest"
                     else f"--changed={base} --passWithNoTests --coverage.enabled=false")
            runs.append(extend(part, body, flags))
            note = "tests that import the change"
        byp = [t for t in mine if t in by_path]
        if byp:
            names = " ".join(shlex.quote(rel(t, folder)) for t in byp)
            runs.append(extend(part, body, f"--coverage=false --runTestsByPath {names}" if name == "jest"
                               else f"--coverage.enabled=false {names}"))
        return result("files" if runs else "none", runs, byp, note)
    if name == "pytest":
        if not mine:
            return result("none")
        extra = ["--no-cov"] if cov_flag(repo, folder, last) else []
        args = keep_args(tokens, where) + [rel(t, folder) for t in mine] + extra
        return result("files", [join_cmd(prefix, join_tokens(args))], mine)
    if name == "unittest":
        if not mine:
            return result("none")
        idx = tokens.index("unittest")
        head = tokens[:idx + 1] if idx >= 2 and tokens[idx - 1] == "-m" else ["python3", "-m", "unittest"]
        s_cmd, t_cmd = value_of(tokens, "-s"), value_of(tokens, "-t")
        top = posixpath.normpath(posixpath.join(folder, s_cmd)) if s_cmd else None
        runs = []
        for t in mine:
            d, f = posixpath.dirname(t), posixpath.basename(t)
            start = top if top and (d == top or (d.startswith(top + "/") and package_chain(repo, top, d))) else d
            args = head + ["discover", "-s", "." if start == folder else rel(start, folder), "-p", f]
            args += ["-t", t_cmd] if t_cmd else []
            runs.append(join_cmd(prefix, join_tokens(args)))
        return result("files", runs, mine)
    if name == "node":
        if not mine:
            return result("none")
        i = tokens.index("--test")
        flags = [t for t in tokens[i + 1:] if t.startswith("-")]
        return result("files", [join_cmd(prefix, join_tokens(tokens[:i + 1] + flags + [rel(t, folder) for t in mine]))],
                      mine)
    if name == "go":
        if "./..." not in tokens:
            return result("whole", [outer])
        pkgs = go_packages(repo, folder, changed)
        if not pkgs:
            return result("none")
        args = [x for t in tokens for x in (pkgs if t == "./..." else [t])]
        return result("files", [join_cmd(prefix, join_tokens(args))], (), "the packages that import the change")
    return result("whole", [outer])


def reports_none(cmd, code, out, counted):
    """Whether the runner says that it found no test to run. `counted` is {passed, failed} as the output reads, or
    None. A run with counted tests, a go `ok` or `FAIL` line, or a failure without the marker is not that."""
    if counted and counted.get("passed", 0) + counted.get("failed", 0) > 0:
        return False
    if re.search(r"^(ok\s|FAIL\b|--- (PASS|FAIL))", out or "", re.M):
        return False
    return bool(NONE_MARKER.search(out or "")) or (code == 5 and ("pytest" in cmd or "unittest" in cmd))


def single_file(repo, parts, name):
    """(folder, command, why) that runs one test file with the runner of its part; command is None when it cannot.
    A Go file runs its own package, verbosely, so that its count can be read."""
    part = next((p for p in parts if detect.touched([p], [name])), None)
    if part is None:
        return None, None, "no test command covers it"
    if runner_of(split_last(resolved(repo, part))[1])[0] == "go":
        pkg = posixpath.dirname(name)
        return part["dir"], f"go test -v {'.' if pkg == part['dir'] else './' + rel(pkg, part['dir'])}", ""
    res = plan(repo, part, [name], {name}, [name], None)
    if res["kind"] != "files" or len(res["runs"]) != 1:
        return part["dir"], None, f"`{part['run']}` cannot run one test file"
    return part["dir"], res["runs"][0], ""
