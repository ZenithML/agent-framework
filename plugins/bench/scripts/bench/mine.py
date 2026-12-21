"""bench mine: turn merged pull requests into candidate task@1 objects (requirements Stories 1 to 3).

`consider` applies the Story 2 checks in order and returns a Candidate or a Skip; `build_task` makes
the Story 1 table; `resolve_env` applies the Environment paragraph and checks 4 to 6.
"""
import re
from typing import NamedTuple

from adapters import _common
from bench import ledger_group, prompt, taskfmt, testfiles
from bench.followups import TRAILING_PR

REVERT_START = 'Revert "'
FEATURE_TITLE = re.compile(r"^feat(\([^)]*\))?!?: ")
ENV_FORMS = 'env must be {"setup"} or {"image", "workdir"}'
DEFAULT_ENV = {"setup": "true"}
SPEC_NAME = "requirements.md"


class MineError(Exception):
    """A failure whose text is printed after `error: ` (the CLI exits 2)."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


class Skip(NamedTuple):
    reason: str


class Candidate(NamedTuple):
    sha: str
    parent: str
    changed: list


def squash_commits(subjects):
    """{N: sha} from newest-first (sha, subject) pairs: the newest subject ending (#N) wins."""
    squash = {}
    for sha, subject in subjects:
        match = TRAILING_PR.search(subject)
        if match:
            squash.setdefault(int(match.group(1)), sha)
    return squash


def resolve_env(args, env_map, repo):
    """(env, test_cmd) from the flags and the env map entry, raising MineError for checks 4 to 6."""
    entry = _common.map_entry(env_map, repo) or {}
    test_cmd = args.test_cmd if args.test_cmd is not None else entry.get("test_cmd")
    if test_cmd is None:
        raise MineError("no test command: give --test-cmd or an --env-map entry with test_cmd")
    if "{tests}" not in test_cmd:
        raise MineError("test command must contain {tests}")
    if args.setup is not None:
        env = {"setup": args.setup}
    elif args.image is not None:
        env = {"image": args.image, "workdir": args.workdir}
    elif "env" in entry:
        env = entry["env"]
        if taskfmt._env_reason(env) is not None:
            raise MineError(f"env map entry for {repo}: {ENV_FORMS}")
        return env, test_cmd
    else:
        return dict(DEFAULT_ENV), test_cmd
    reason = taskfmt._env_reason(env)
    if reason is not None:
        raise MineError(f"env {reason}")
    return env, test_cmd


def consider(pr, git, patterns, squash):
    """A Candidate for the pull request, or Skip(reason) with the first Story 2 reason."""
    if pr["number"] not in squash:
        return Skip("no squash commit")
    sha = squash[pr["number"]]
    if git.run(["show", "-s", "--format=%s", sha]).startswith(REVERT_START):
        return Skip("revert")
    parents = git.parents(sha)
    if not parents:
        return Skip("root commit")
    parent = parents[0]
    changed = git.changed(parent, sha)
    tests = [(status, path) for status, path in changed if testfiles.is_test(path, patterns)]
    if not tests:
        return Skip("no test change")
    if all(testfiles.is_test(p, patterns) or testfiles.is_doc(p, patterns) for _, p in changed):
        return Skip("tests only")
    if all(status == "D" for status, _ in tests):
        return Skip("no test file left")
    test_paths = [path for _, path in tests]
    if not taskfmt._is_diff(git.patch(parent, sha, test_paths)):
        return Skip("test patch has no text diff")
    ref_paths = [p for _, p in changed if not testfiles.is_test(p, patterns)]
    if not taskfmt._is_diff(git.patch(parent, sha, ref_paths)):
        return Skip("reference patch has no text diff")
    return Candidate(sha, parent, changed)


def _size(stats):
    total = sum((added or 0) + (removed or 0) for added, removed, _ in stats)
    return "small" if total < 50 else "medium" if total < 300 else "large"


def _spec_text(git, candidate):
    specs = [path for status, path in candidate.changed
             if status in ("A", "M") and path.rsplit("/", 1)[-1] == SPEC_NAME]
    return git.show(candidate.sha, specs[0]) if len(specs) == 1 else None


def build_task(pr, candidate, git, patterns, repo, env, test_cmd, p2p):
    """The Story 1 task object (with review: pending) for an eligible pull request."""
    owner, name = repo.split("/")
    parent, sha = candidate.parent, candidate.sha
    tests = [(s, p) for s, p in candidate.changed if testfiles.is_test(p, patterns)]
    ref_paths = [p for _, p in candidate.changed if not testfiles.is_test(p, patterns)]
    changed_paths = {p for _, p in candidate.changed}
    if p2p == "none":
        pass_to_pass = []
    else:
        pass_to_pass = sorted(p for p in git.ls_tree(parent)
                              if testfiles.is_test(p, patterns) and p not in changed_paths)
    group = ledger_group.classify(pr["body"])
    tags = ["org"] if group == "none" else ["org", group]
    return {
        "schema": taskfmt.SCHEMA,
        "id": f"org/{name}#{pr['number']}",
        "source": {"adapter": "org", "dataset": repo},
        "repo": f"https://github.com/{owner}/{name}.git",
        "base_commit": parent,
        "prompt": prompt.draft(pr["title"], pr["body"], _spec_text(git, candidate)),
        "prompt_kind": "feature" if FEATURE_TITLE.match(pr["title"]) else "issue",
        "env": env,
        "test_cmd": test_cmd,
        "hidden_tests": git.patch(parent, sha, [p for _, p in tests]),
        "reference_patch": git.patch(parent, sha, ref_paths),
        "fail_to_pass": sorted(p for s, p in tests if s != "D"),
        "pass_to_pass": pass_to_pass,
        "tags": tags,
        "size": _size(git.numstat(parent, sha, ref_paths)),
        "created_at": pr["merged_at"],
        "review": "pending",
    }


def mine(prs, git, branch, patterns, repo, env, test_cmd, p2p):
    """(tasks, skipped, sources) for every pull request in number order; GitError propagates."""
    squash = squash_commits(git.first_parent_subjects(branch))
    tasks, skipped, sources = [], [], {}
    for pr in sorted(prs, key=lambda item: item["number"]):
        result = consider(pr, git, patterns, squash)
        if isinstance(result, Skip):
            skipped.append((pr["number"], result.reason))
            continue
        task = build_task(pr, result, git, patterns, repo, env, test_cmd, p2p)
        problems = taskfmt.check_task(task)
        if problems:
            first = problems[0]
            raise MineError(f"internal: {first.ref}: {first.field}: {first.reason}")
        tasks.append(task)
        sources[task["id"]] = (pr["number"], pr["title"])
    return tasks, skipped, sources
