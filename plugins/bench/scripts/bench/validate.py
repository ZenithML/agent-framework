"""Validate tasks: run conditions C1-C4 in a fresh workspace per task.

Two workspaces exist. LocalWorkspace clones the task's repo and prepares env.setup, and runs
commands in the clone. DockerWorkspace starts a container from env.image, where the repository
already sits at env.workdir; patches and commands go through docker exec, test commands with
-w workdir, and the container is removed at teardown (a removal that fails or hangs is reported as
a WARN line). Every subprocess runs in its own session so that a timeout or Ctrl-C kills its whole
process group, grandchildren included.
"""
import codecs
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import time

CONDITIONS = ("C1", "C2", "C3", "C4")
CHUNK_LIMIT = 100000
TAIL_LINES = 20
TESTS = "{tests}"
_SCP_LIKE = re.compile(r"^[A-Za-z0-9._-]+@[^/]+:")
_ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0")


class WorkspaceError(Exception):
    """The environment cannot be prepared; the reason is shown after ERROR:."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class TimedOut(Exception):
    """A subprocess ran past --timeout; its process group has been killed."""


def resolve_repo(repo, base_dir):
    """A relative local repo is taken from the task file's directory; URLs, absolute paths and
    scp-style remotes are returned unchanged."""
    if "://" in repo or os.path.isabs(repo) or _SCP_LIKE.match(repo):
        return repo
    return os.path.normpath(os.path.join(base_dir, repo))


def chunk_ids(ids):
    """Shell-quote each id and group the words into strings under CHUNK_LIMIT characters.

    A single id longer than the limit gets a chunk of its own.
    """
    chunks, current, size = [], [], 0
    for ident in ids:
        quoted = shlex.quote(ident)
        added = len(quoted) + (1 if current else 0)
        if current and size + added >= CHUNK_LIMIT:
            chunks.append(" ".join(current))
            current, size = [], 0
            added = len(quoted)
        current.append(quoted)
        size += added
    if current:
        chunks.append(" ".join(current))
    return chunks


def _terminated(patch):
    """A patch with the final newline git apply needs; some exporters strip it."""
    return patch if patch.endswith("\n") else patch + "\n"


def _kill_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait()
    if proc.stdout is not None:
        proc.stdout.close()


def _escape_or_pass(exc):
    """Encode error handler: U+DC80..U+DCFF go back to their original byte (surrogateescape, which
    is how bench mine decodes git output); any other lone surrogate is written as surrogatepass."""
    if not isinstance(exc, UnicodeEncodeError):
        raise exc
    out = bytearray()
    for ch in exc.object[exc.start:exc.end]:
        if "\udc80" <= ch <= "\udcff":
            out.append(ord(ch) - 0xDC00)
        else:
            out += ch.encode("utf-8", "surrogatepass")
    return bytes(out), exc.end


codecs.register_error("bench-surrogates", _escape_or_pass)


def patch_bytes(text):
    """The bytes git should receive for task text: original non-utf-8 bytes are restored."""
    return text.encode("utf-8", "bench-surrogates")


def run_process(argv, *, cwd, timeout, stdin_text=None):
    """Run argv in its own session. Return (exit code, combined output).

    Raises TimedOut past timeout and re-raises KeyboardInterrupt, after killing the group.
    """
    try:
        proc = subprocess.Popen(
            argv, cwd=cwd, env=_ENV,
            stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    except FileNotFoundError:
        raise WorkspaceError(f"{argv[0]} not found")
    except OSError as exc:
        raise WorkspaceError(f"cannot start {argv[0]}: {exc.strerror or exc}")
    try:
        data = None if stdin_text is None else patch_bytes(stdin_text)
        out, _ = proc.communicate(data, timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        raise TimedOut()
    except BaseException:
        _kill_group(proc)
        raise
    return proc.returncode, out.decode("utf-8", errors="replace")


def _first_line(text):
    return next((line for line in text.splitlines() if line.strip()), "")


def _new_dir(root, task_id):
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", task_id)
    while True:
        path = os.path.join(root, f"{safe}-{secrets.token_hex(2)}")
        try:
            os.mkdir(path)
            return path
        except FileExistsError:
            continue


class Workspace:
    """Where a task's conditions run: LocalWorkspace (a clone) or DockerWorkspace (a container).

    After teardown, leftover holds the name of a container that could not be removed.
    """

    def __init__(self, task, root, timeout, keep):
        self.task = task
        self.root = root
        self.timeout = timeout
        self.keep = keep
        self.kept = None
        self.leftover = None

    def prepare(self):
        raise NotImplementedError

    def apply(self, patch, label):
        raise NotImplementedError

    def run(self, command):
        raise NotImplementedError

    def teardown(self):
        raise NotImplementedError


class LocalWorkspace(Workspace):
    def __init__(self, task, root, timeout, keep):
        super().__init__(task, root, timeout, keep)
        self.dir = None
        self.repo = None

    def _git(self, args, stdin_text=None):
        return run_process(["git", *args], cwd=self.repo, timeout=self.timeout,
                           stdin_text=stdin_text)

    def _checkout(self):
        code, _ = self._git(["checkout", "--quiet", "--detach", self.task["base_commit"]])
        return code == 0

    def prepare(self):
        self.dir = _new_dir(self.root, self.task["id"])
        self.repo = os.path.join(self.dir, "repo")
        code, out = run_process(["git", "clone", "--quiet", "--", self.task["repo"], self.repo],
                                cwd=self.dir, timeout=self.timeout)
        if code != 0:
            reason = f"clone failed (exit {code})"
            line = _first_line(out)
            raise WorkspaceError(f"{reason}: {line}" if line else reason)
        if not self._checkout():
            self._git(["fetch", "--quiet", "origin", self.task["base_commit"]])
            if not self._checkout():
                raise WorkspaceError("base_commit not found")
        setup = self.task["env"].get("setup")
        if setup is not None:
            code, _ = self.run(setup)
            if code != 0:
                raise WorkspaceError(f"setup failed (exit {code})")

    def apply(self, patch, label):
        code, _ = self._git(["apply", "--whitespace=nowarn", "-"], stdin_text=patch)
        if code != 0:
            raise WorkspaceError(f"{label} does not apply")

    def run(self, command):
        return run_process(["sh", "-c", command], cwd=self.repo, timeout=self.timeout)

    def teardown(self):
        if self.dir is None:
            return
        if self.keep:
            self.kept = self.repo if os.path.isdir(self.repo) else self.dir
        else:
            shutil.rmtree(self.dir, ignore_errors=True)


class DockerWorkspace(Workspace):
    """Image tasks: the repository is inside the image at workdir. Every command runs through
    docker exec in a container started from the image and removed at teardown."""

    def __init__(self, task, root, timeout, keep):
        super().__init__(task, root, timeout, keep)
        self.image = task["env"]["image"]
        self.workdir = task["env"]["workdir"]
        self.name = None

    def _docker(self, args, stdin_text=None):
        return run_process(["docker", *args], cwd=self.root, timeout=self.timeout,
                           stdin_text=stdin_text)

    def _exec(self, argv, stdin_text=None, workdir=None):
        flags = ["-i"] if stdin_text is not None else []
        if workdir is not None:
            flags += ["-w", workdir]
        return self._docker(["exec", *flags, self.name, *argv], stdin_text=stdin_text)

    def prepare(self):
        code, _ = self._docker(["image", "inspect", self.image])
        if code != 0:
            code, _ = self._docker(["pull", self.image])
            if code != 0:
                raise WorkspaceError("image unavailable")
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", self.task["id"])
        # set before the run so that an interrupted start is still removed; cleared when docker
        # refused, because then the name may belong to another run's container
        self.name = f"sdd-bench-{safe}-{secrets.token_hex(2)}"
        code, out = self._docker(["run", "-d", "--name", self.name, "--entrypoint", "sleep",
                                  self.image, "infinity"])
        if code != 0:
            self.name = None
            line = _first_line(out)
            raise WorkspaceError(f"container start failed: {line}" if line
                                 else "container start failed")
        code, _ = self._exec(["git", "-C", self.workdir, "checkout", "--quiet", "--detach",
                              self.task["base_commit"]])
        if code != 0:
            raise WorkspaceError("base_commit not found")

    def apply(self, patch, label):
        code, _ = self._exec(["git", "-C", self.workdir, "apply", "--whitespace=nowarn", "-"],
                             stdin_text=patch)
        if code != 0:
            raise WorkspaceError(f"{label} does not apply")

    def run(self, command):
        return self._exec(["sh", "-c", command], workdir=self.workdir)

    def teardown(self):
        if self.name is None:
            return
        if self.keep:
            self.kept = f"container {self.name}"
            return
        try:
            code, _ = run_process(["docker", "rm", "-f", self.name], cwd=self.root,
                                  timeout=self.timeout)
        except (TimedOut, WorkspaceError):
            # a removal that hangs is abandoned so the verdict still prints; the timeout
            # already killed the docker client
            code = 1
        if code != 0:
            self.leftover = self.name
        self.name = None


def make_workspace(task, root, timeout, keep):
    if "image" in task.get("env", {}):
        return DockerWorkspace(task, root, timeout, keep)
    return LocalWorkspace(task, root, timeout, keep)


class Verdict:
    def __init__(self, task_id):
        self.id = task_id
        self.conditions = {c: "not-run" for c in CONDITIONS}
        self.failing = {"C1": [], "C3": []}
        self.outputs = {}
        self.error = None
        self.seconds = 0.0
        self.kept = None
        self.interrupted = False
        self.warnings = []

    @property
    def verdict(self):
        if self.error is not None:
            return "error"
        if all(state == "pass" for state in self.conditions.values()):
            return "valid"
        return "invalid"

    def lines(self):
        if self.verdict == "error":
            out = [f"ERROR: {self.id}: {self.error}"]
        elif self.verdict == "valid":
            out = [f"VALID: {self.id}"]
        else:
            out = []
            for cond in CONDITIONS:
                if self.conditions[cond] != "fail":
                    continue
                if cond in self.failing:
                    out.append(f"INVALID: {self.id}: {cond}: {', '.join(self.failing[cond])}")
                else:
                    out.append(f"INVALID: {self.id}: {cond}")
                out.extend(self.outputs.get(cond, "").splitlines()[-TAIL_LINES:])
        out.extend(self.warnings)
        if self.kept:
            out.append(f"KEPT: {self.id}: {self.kept}")
        return out

    def as_report(self):
        return {
            "id": self.id,
            "verdict": self.verdict,
            "conditions": dict(self.conditions),
            "failing_fail_to_pass": {key: list(ids) for key, ids in self.failing.items()},
            "error": self.error,
            "seconds": self.seconds,
        }


def _check_alone(ws, command, ids, broken):
    """Run each id on its own. Return the ids whose exit code satisfies broken, and the output
    of the first such run."""
    names, first = [], None
    for ident in ids:
        code, output = ws.run(command.replace(TESTS, shlex.quote(ident)))
        if broken(code):
            names.append(ident)
            if first is None:
                first = output
    return names, first


def _check_chunks(ws, command, ids):
    """Run pass-to-pass ids in chunks. Return (every chunk exited 0, output of the first failure)."""
    ok, first = True, None
    for chunk in chunk_ids(ids):
        code, output = ws.run(command.replace(TESTS, chunk))
        if code != 0:
            ok = False
            if first is None:
                first = output
    return ok, first


def _record(verdict, cond, passed, names, output):
    verdict.conditions[cond] = "pass" if passed else "fail"
    if names is not None:
        verdict.failing[cond] = names
    if not passed:
        verdict.outputs[cond] = output or ""


def run_conditions(task, ws, verdict):
    """Apply hidden_tests, check C1 and C2, apply reference_patch, check C3 and C4.

    Fills verdict. WorkspaceError and TimedOut propagate; the conditions not yet recorded stay
    not-run.
    """
    command = task["test_cmd"]
    ws.apply(_terminated(task["hidden_tests"]), "hidden_tests")

    names, output = _check_alone(ws, command, task["fail_to_pass"], lambda code: code == 0)
    _record(verdict, "C1", not names, names, output)
    ok, output = _check_chunks(ws, command, task["pass_to_pass"])
    _record(verdict, "C2", ok, None, output)

    ws.apply(_terminated(task["reference_patch"]), "reference_patch")

    names, output = _check_alone(ws, command, task["fail_to_pass"], lambda code: code != 0)
    _record(verdict, "C3", not names, names, output)
    ok, output = _check_chunks(ws, command, task["pass_to_pass"])
    _record(verdict, "C4", ok, None, output)
    return verdict


def finish_teardown(action):
    """Run action (a teardown or a removal) to completion. A KeyboardInterrupt that arrives while
    it runs is remembered and the action is retried, so the removal finishes; returns True when
    one arrived."""
    seen = False
    while True:
        try:
            action()
            return seen
        except KeyboardInterrupt:
            seen = True


def run_task(task, root, timeout, keep):
    """Validate one task with a fresh workspace and return its Verdict.

    A SIGINT during the task sets verdict.interrupted and error "interrupted"; a SIGINT during
    the workspace teardown keeps the verdict already decided, sets verdict.interrupted, and the
    removal still finishes. The workspace is torn down either way.
    """
    verdict = Verdict(task["id"])
    started = time.monotonic()
    ws = None
    try:
        ws = make_workspace(task, root, timeout, keep)
        ws.prepare()
        run_conditions(task, ws, verdict)
    except WorkspaceError as exc:
        verdict.error = exc.reason
    except TimedOut:
        verdict.error = "timed out"
    except KeyboardInterrupt:
        verdict.error = "interrupted"
        verdict.interrupted = True
    finally:
        if ws is not None:
            if finish_teardown(ws.teardown):
                verdict.interrupted = True
            verdict.kept = ws.kept
            if ws.leftover is not None:
                verdict.warnings.append(
                    f"WARN: {verdict.id}: container {ws.leftover} not removed")
        # a task that ran always reports a positive time, even when it failed at once
        verdict.seconds = max(round(time.monotonic() - started, 3), 0.001)
    return verdict
