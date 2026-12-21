"""Read-only git access for bench mine (design Component Design, gitrepo.py).

Every command runs with pinned options (`core.quotePath=false`, `color.ui=never`,
`log.showSignature=false`) and with
GIT_LITERAL_PATHSPECS=1, so glob characters in paths are literal. Output is decoded as utf-8 with
surrogateescape, so non-utf-8 bytes survive a round trip.
"""
import os
import subprocess

ARG_LIMIT = 100_000  # characters per command line, counted as sum(len(arg) + 1)
PINNED = ["-c", "core.quotePath=false", "-c", "color.ui=never", "-c", "log.showSignature=false"]
DIFF_FLAGS = ["--no-renames", "--no-ext-diff", "--no-textconv", "--no-color",
              "--src-prefix=a/", "--dst-prefix=b/"]
# --binary is patch-only: it implies patch output, which would break --numstat parsing.
PATCH_FLAGS = [*DIFF_FLAGS, "--binary"]


class GitError(Exception):
    """A failed git command; `message` is `git <subcommand> failed (exit <code>): <line>`."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def _first_line(text):
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return "no error output"


class Git:
    def __init__(self, clone):
        self.clone = str(clone)

    def _argv(self, args):
        return ["git", "-C", self.clone, *PINNED, *args]

    def _proc(self, args):
        env = dict(os.environ, GIT_LITERAL_PATHSPECS="1")
        return subprocess.run(self._argv(args), env=env, stdin=subprocess.DEVNULL,
                              capture_output=True)

    def run(self, args):
        """The stdout of `git <args>` as str; GitError when git exits non-zero."""
        result = self._proc(args)
        if result.returncode != 0:
            stderr = result.stderr.decode("utf-8", "surrogateescape")
            raise GitError(f"git {args[0]} failed (exit {result.returncode}): {_first_line(stderr)}")
        return result.stdout.decode("utf-8", "surrogateescape")

    def first_parent_subjects(self, branch):
        """[(sha, subject)] along the first-parent history of `branch`, newest first."""
        out = self.run(["log", "--first-parent", "--format=%H%x00%s%x00", "-z",
                        f"refs/heads/{branch}", "--"])
        tokens = out.split("\0")
        # Each record is sha, subject and the -z terminator, so records come in triples.
        return [(tokens[i], tokens[i + 1]) for i in range(0, len(tokens) - 2, 3)]

    def parents(self, sha):
        """The parent shas of `sha`, first parent first, from the header lines of cat-file."""
        out = self.run(["cat-file", "-p", sha])
        header = out.split("\n\n", 1)[0]
        return [line[len("parent "):] for line in header.split("\n") if line.startswith("parent ")]

    def changed(self, parent, sha):
        """[(status, path)] between two commits; a rename is a D and an A."""
        out = self.run(["diff", "--no-renames", "--no-ext-diff", "--no-textconv",
                        "--name-status", "-z", parent, sha])
        tokens = out.split("\0")
        return [(tokens[i], tokens[i + 1]) for i in range(0, len(tokens) - 1, 2)]

    def patch(self, parent, sha, paths):
        """The patch of `paths` between two commits, batched and joined in order."""
        return "".join(self._batched(["diff", *PATCH_FLAGS, parent, sha], paths))

    def numstat(self, parent, sha, paths):
        """[(added, removed, path)] with None for binary files, batched like patch()."""
        out = "".join(self._batched(["diff", *DIFF_FLAGS, "--numstat", "-z", parent, sha],
                                    paths))
        stats = []
        for record in out.split("\0"):
            if record:
                added, removed, path = record.split("\t", 2)
                stats.append((None if added == "-" else int(added),
                              None if removed == "-" else int(removed), path))
        return stats

    def _batched(self, base, paths):
        """Run `base` with `paths` after `--`, in batches whose command line stays under ARG_LIMIT."""
        if not paths:
            return []
        prefix = sum(len(arg) + 1 for arg in self._argv([*base, "--"]))
        batches, current, size = [], [], prefix
        for path in paths:
            cost = len(path) + 1
            if current and size + cost >= ARG_LIMIT:
                batches.append(current)
                current, size = [], prefix
            current.append(path)
            size += cost
        batches.append(current)
        return [self.run([*base, "--", *batch]) for batch in batches]

    def ls_tree(self, sha):
        """Every file path in the tree of `sha`."""
        out = self.run(["ls-tree", "-r", "--name-only", "-z", sha])
        return [path for path in out.split("\0") if path]

    def show(self, sha, path):
        """The content of `path` at `sha`."""
        return self.run(["show", f"{sha}:{path}"])

    def branch_exists(self, branch):
        """True when refs/heads/<branch> exists; exit 1 means missing, other failures raise."""
        result = self._proc(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"])
        if result.returncode not in (0, 1):
            stderr = result.stderr.decode("utf-8", "surrogateescape")
            raise GitError(f"git rev-parse failed (exit {result.returncode}): "
                           f"{_first_line(stderr)}")
        return result.returncode == 0
