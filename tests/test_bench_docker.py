"""Tests for sdd-bench validate with the DockerWorkspace (image tasks). There is no Docker daemon
here, so a fake `docker` executable is put first on PATH. It logs every call (argv and stdin) and
emulates image inspect, pull, run, exec, and rm: a container is a directory whose fs/ holds a copy
of the image's repository at the image's workdir. exec runs the command with cwd fs/ (the
container's default directory) unless -w gives one; only the value after -w and after git -C is
mapped into the container, every other argument is passed unchanged."""
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
ENTRY = BENCH_SCRIPTS / "sdd-bench"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import taskfmt  # noqa: E402

SCHEMA = "sdd-bench/task@1"
IMAGE = "fixture/widgets:1"
WORKDIR = "/testbed"
TEST_CMD = "python3 -m unittest {tests}"
HIDDEN_ID = "test_widgets.TestWidgets.test_double"
IDENTITY_ID = "test_widgets.TestWidgets.test_identity"
MISSING_FILE_PATCH = "--- a/missing.py\n+++ b/missing.py\n@@ -1 +1 @@\n-a\n+b\n"
WIDGETS_BASE = "def identity(x):\n    return x\n\n\ndef double(x):\n    return x\n"
WIDGETS_REFERENCE = "def identity(x):\n    return x\n\n\ndef double(x):\n    return 2 * x\n"
TESTS_BASE = ("import unittest\n\nimport widgets\n\n\nclass TestWidgets(unittest.TestCase):\n"
              "    def test_identity(self):\n        self.assertEqual(widgets.identity(3), 3)\n")
TESTS_HIDDEN = TESTS_BASE + ("\n    def test_double(self):\n"
                             "        self.assertEqual(widgets.double(2), 4)\n")

FAKE_DOCKER = '''#!@PYTHON@
"""Fake docker for the bench tests: logs every call and emulates a few subcommands locally."""
import json
import os
import shutil
import subprocess
import sys
import time

CONF = json.load(open(os.environ["FAKE_DOCKER_CONF"], encoding="utf-8"))
CONFLICT = ["docker: Error response from daemon: Conflict. The container name is already in use",
            'See "docker run --help".']


def record(args, stdin):
    with open(CONF["log"], "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"argv": args, "stdin": stdin}) + "\\n")


def container_dir(name):
    return os.path.join(CONF["containers"], name)


def inside(container_fs, path):
    return os.path.join(container_fs, path.lstrip("/"))


def main(args):
    if args[:2] == ["image", "inspect"]:
        record(args, None)
        return 0 if args[2] in CONF["present"] else 1
    if args[:1] == ["pull"]:
        record(args, None)
        mode = CONF["pull"].get(args[1], "ok")
        if mode == "sleep":
            time.sleep(600)
        return 0 if mode == "ok" else 1
    if args[:1] == ["run"]:
        record(args, None)
        name = args[args.index("--name") + 1]
        image = args[-2]
        if CONF["run"] == "conflict" or os.path.exists(container_dir(name)):
            for line in CONFLICT:
                print(line, file=sys.stderr)
            return 125
        fs = os.path.join(container_dir(name), "fs")
        shutil.copytree(CONF["images"][image], inside(fs, CONF["workdir"]), symlinks=True)
        print("id-" + name)
        return 0
    if args[:1] == ["exec"]:
        rest, interactive, workdir = args[1:], False, None
        while rest and rest[0] in ("-i", "-w"):
            if rest[0] == "-i":
                interactive, rest = True, rest[1:]
            else:
                workdir, rest = rest[1], rest[2:]
        name, command = rest[0], rest[1:]
        stdin = sys.stdin.buffer.read() if interactive else None
        record(args, None if stdin is None else stdin.decode("utf-8"))
        if not os.path.isdir(container_dir(name)):
            print("Error: No such container: " + name, file=sys.stderr)
            return 1
        fs = os.path.join(container_dir(name), "fs")
        cwd = fs if workdir is None else inside(fs, workdir)
        if not os.path.isdir(cwd):
            print("OCI runtime exec failed: chdir to cwd: no such directory", file=sys.stderr)
            return 126
        command = [inside(fs, part) if index and command[index - 1] == "-C" else part
                   for index, part in enumerate(command)]
        if interactive:
            result = subprocess.run(command, cwd=cwd, input=stdin)
        else:
            result = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL)
        return result.returncode
    if args[:1] == ["rm"]:
        record(args, None)
        name = args[-1]
        if CONF["rm"] == "sleep":
            time.sleep(600)
        if CONF["rm"] == "fail":
            print("Error response from daemon: removal of container %s failed" % name,
                  file=sys.stderr)
            return 1
        if not os.path.isdir(container_dir(name)):
            print("Error: No such container: " + name, file=sys.stderr)
            return 1
        shutil.rmtree(container_dir(name))
        return 0
    record(args, None)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
'''

FIXTURE = {}


def git(repo, *args):
    cmd = ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.com",
           "-c", "commit.gpgsign=false", "-C", repo, *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def write_file(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def diff_of(repo, relpath, text):
    """A unified diff that turns the committed relpath into text; the working tree is restored."""
    write_file(os.path.join(repo, relpath), text)
    try:
        return git(repo, "diff", "--no-color")
    finally:
        git(repo, "checkout", "--", relpath)


def setUpModule():
    base_dir = tempfile.mkdtemp(prefix="bench-docker-fixture-")
    FIXTURE["dir"] = base_dir
    upstream = os.path.join(base_dir, "image-repo")
    os.mkdir(upstream)
    git(upstream, "init", "-q")
    write_file(os.path.join(upstream, "widgets.py"), WIDGETS_BASE)
    write_file(os.path.join(upstream, "test_widgets.py"), TESTS_BASE)
    git(upstream, "add", "-A")
    git(upstream, "commit", "-q", "-m", "base")
    FIXTURE["upstream"] = upstream
    FIXTURE["base"] = git(upstream, "rev-parse", "HEAD").strip()
    FIXTURE["hidden"] = diff_of(upstream, "test_widgets.py", TESTS_HIDDEN)
    FIXTURE["reference"] = diff_of(upstream, "widgets.py", WIDGETS_REFERENCE)


def tearDownModule():
    shutil.rmtree(FIXTURE["dir"], ignore_errors=True)


def image_task(task_id, *, base=None, hidden=None, reference=None, test_cmd=TEST_CMD,
               fail_to_pass=(HIDDEN_ID,), pass_to_pass=(IDENTITY_ID,), workdir=WORKDIR):
    return {
        "schema": SCHEMA,
        "id": task_id,
        # never cloned for an image task; an unreachable URL makes any clone attempt fail
        "source": {"adapter": "jsonl", "dataset": "fixture"},
        "repo": "https://example.invalid/never-cloned.git",
        "base_commit": FIXTURE["base"] if base is None else base,
        "prompt": "Make double return twice its input.",
        "prompt_kind": "feature",
        "env": {"image": IMAGE, "workdir": workdir},
        "test_cmd": test_cmd,
        "hidden_tests": FIXTURE["hidden"] if hidden is None else hidden,
        "reference_patch": FIXTURE["reference"] if reference is None else reference,
        "fail_to_pass": list(fail_to_pass),
        "pass_to_pass": list(pass_to_pass),
    }


def wait_for(predicate, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


class FakeDocker:
    """A fake docker directory: bin/docker, its config, its call log and its containers."""

    def __init__(self, parent, *, present=(), pull=None, workdir=WORKDIR, rm="ok", run="ok"):
        self.dir = tempfile.mkdtemp(prefix="bench-docker-fake-", dir=parent)
        self.log = os.path.join(self.dir, "calls.jsonl")
        self.containers = os.path.join(self.dir, "containers")
        bin_dir = os.path.join(self.dir, "bin")
        os.mkdir(self.containers)
        os.mkdir(bin_dir)
        conf = {"log": self.log, "containers": self.containers, "workdir": workdir,
                "present": list(present), "pull": dict(pull or {}), "rm": rm, "run": run,
                "images": {IMAGE: FIXTURE["upstream"]}}
        conf_path = os.path.join(self.dir, "conf.json")
        write_file(conf_path, json.dumps(conf))
        script = os.path.join(bin_dir, "docker")
        write_file(script, FAKE_DOCKER.replace("@PYTHON@", sys.executable))
        os.chmod(script, 0o755)
        self.env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ.get("PATH", ""),
                        FAKE_DOCKER_CONF=conf_path)
        empty = os.path.join(self.dir, "no-docker")
        os.mkdir(empty)
        self.env_without_docker = dict(os.environ, PATH=empty)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def argvs(self):
        return [call["argv"] for call in self.calls()]

    def containers_left(self):
        return sorted(os.listdir(self.containers))


def container_name(argvs):
    for argv in argvs:
        if argv[:1] == ["run"]:
            return argv[argv.index("--name") + 1]
    raise AssertionError("docker run was never called")


class DockerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bench-docker-run-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.workdir = os.path.join(self.tmp, "work")
        os.mkdir(self.workdir)
        self._count = 0

    def make_fake(self, **kwargs):
        return FakeDocker(self.tmp, **kwargs)

    def write(self, tasks):
        self._count += 1
        path = os.path.join(self.tmp, f"tasks-{self._count}.jsonl")
        taskfmt.write_tasks(path, tasks)
        return path

    def validate(self, fake, tasks, *extra, env=None, timeout=20):
        path = self.write(tasks)
        argv = [sys.executable, str(ENTRY), "validate", path, "--workdir", self.workdir,
                "--timeout", str(timeout), *extra]
        return subprocess.run(argv, env=fake.env if env is None else env, capture_output=True,
                              text=True, timeout=300)

    def assert_removed(self, fake, name):
        """The last docker call removed the named container and none is left behind."""
        self.assertEqual(fake.argvs()[-1], ["rm", "-f", name])
        self.assertEqual(fake.containers_left(), [])


class ImageRunTests(DockerCase):
    def test_image_task_runs_inside_its_container(self):
        fake = self.make_fake(present=[IMAGE])
        result = self.validate(fake, [image_task("demo-1")])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VALID: demo-1", result.stdout.splitlines())
        self.assertIn("1 valid, 0 invalid, 0 errors", result.stdout.splitlines())
        argvs = fake.argvs()
        name = container_name(argvs)
        self.assertEqual(argvs[0], ["image", "inspect", IMAGE])
        self.assertIn(["run", "-d", "--name", name, "--entrypoint", "sleep", IMAGE, "infinity"],
                      argvs)
        self.assertIn(["exec", name, "git", "-C", WORKDIR, "checkout", "--quiet", "--detach",
                       FIXTURE["base"]], argvs)
        applies = [call["stdin"] for call in fake.calls()
                   if call["argv"][:3] == ["exec", "-i", name] and "apply" in call["argv"]]
        self.assertEqual(applies, [FIXTURE["hidden"], FIXTURE["reference"]])
        shell_runs = [argv for argv in argvs
                      if argv[:3] == ["exec", "-w", WORKDIR] and argv[3] == name
                      and argv[4:6] == ["sh", "-c"]]
        self.assertEqual(len(shell_runs), 4)
        for argv in shell_runs:
            self.assertTrue(argv[6].startswith("python3 -m unittest "), argv)
        self.assert_removed(fake, name)

    def test_missing_image_is_an_error_and_leaves_no_container(self):
        fake = self.make_fake(present=[], pull={IMAGE: "fail"})
        result = self.validate(fake, [image_task("demo-1")])
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR: demo-1: image unavailable", result.stdout.splitlines())
        self.assertIn("0 valid, 0 invalid, 1 errors", result.stdout.splitlines())
        self.assertEqual(fake.argvs(), [["image", "inspect", IMAGE], ["pull", IMAGE]])
        self.assertEqual(fake.containers_left(), [])

    def test_missing_docker_is_an_error(self):
        fake = self.make_fake(present=[IMAGE])
        result = self.validate(fake, [image_task("demo-1")], env=fake.env_without_docker)
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR: demo-1: docker not found", result.stdout.splitlines())
        self.assertEqual(fake.calls(), [])

    def test_hanging_image_pull_times_out(self):
        fake = self.make_fake(present=[], pull={IMAGE: "sleep"})
        started = time.monotonic()
        result = self.validate(fake, [image_task("demo-1")], timeout=2)
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR: demo-1: timed out", result.stdout.splitlines())
        self.assertLess(time.monotonic() - started, 60)
        self.assertEqual(fake.argvs(), [["image", "inspect", IMAGE], ["pull", IMAGE]])
        self.assertEqual(fake.containers_left(), [])

    def test_missing_base_commit_is_an_error_and_the_container_is_removed(self):
        fake = self.make_fake(present=[IMAGE])
        result = self.validate(fake, [image_task("demo-1", base="0" * 40)])
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR: demo-1: base_commit not found", result.stdout.splitlines())
        self.assert_removed(fake, container_name(fake.argvs()))

    def test_hidden_tests_that_do_not_apply_are_an_error(self):
        fake = self.make_fake(present=[IMAGE])
        result = self.validate(fake, [image_task("demo-1", hidden=MISSING_FILE_PATCH)])
        self.assertIn("ERROR: demo-1: hidden_tests does not apply", result.stdout.splitlines())
        self.assert_removed(fake, container_name(fake.argvs()))

    def test_reference_patch_that_does_not_apply_is_an_error(self):
        fake = self.make_fake(present=[IMAGE])
        result = self.validate(fake, [image_task("demo-1", reference=MISSING_FILE_PATCH)])
        self.assertIn("ERROR: demo-1: reference_patch does not apply",
                      result.stdout.splitlines())
        self.assert_removed(fake, container_name(fake.argvs()))


class ImageLifecycleTests(DockerCase):
    def test_interrupted_run_cleans_up_its_container(self):
        fake = self.make_fake(present=[IMAGE])
        marker = os.path.join(self.tmp, "started")
        cmd = f"touch {shlex.quote(marker)}; sleep 30; python3 -m unittest {{tests}}"
        path = self.write([image_task("demo-1", test_cmd=cmd)])
        proc = subprocess.Popen([sys.executable, str(ENTRY), "validate", path,
                                 "--workdir", self.workdir, "--timeout", "60"],
                                env=fake.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
        self.assertTrue(wait_for(lambda: os.path.exists(marker), seconds=30),
                        "the test command never started in the container")
        name = container_name(fake.argvs())
        proc.send_signal(signal.SIGINT)
        out, _ = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, 130)
        self.assertIn("ERROR: demo-1: interrupted", out.splitlines())
        self.assertIn(["rm", "-f", name], fake.argvs())
        self.assertEqual(fake.containers_left(), [])

    def test_two_runs_of_one_task_do_not_collide(self):
        fake = self.make_fake(present=[IMAGE])
        path = self.write([image_task("demo-1")])
        argv = [sys.executable, str(ENTRY), "validate", path, "--workdir", self.workdir,
                "--keep", "--timeout", "60"]
        procs = [subprocess.Popen(argv, env=fake.env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) for _ in range(2)]
        outs = [proc.communicate(timeout=300)[0] for proc in procs]
        self.assertEqual([proc.returncode for proc in procs], [0, 0])
        kept = [line.split("container ", 1)[1] for out in outs for line in out.splitlines()
                if line.startswith("KEPT: demo-1: container ")]
        self.assertEqual(len(kept), 2)
        self.assertNotEqual(kept[0], kept[1])
        self.assertEqual(sorted(fake.containers_left()), sorted(kept))

    def test_keep_prints_the_container_name_and_removes_nothing(self):
        fake = self.make_fake(present=[IMAGE])
        result = self.validate(fake, [image_task("demo-1")], "--keep")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VALID: demo-1", result.stdout.splitlines())
        name = container_name(fake.argvs())
        self.assertRegex(name, r"^sdd-bench-demo-1-[0-9a-f]{4}$")
        self.assertIn(f"KEPT: demo-1: container {name}", result.stdout.splitlines())
        self.assertEqual(fake.containers_left(), [name])
        self.assertFalse(any(argv[:1] == ["rm"] for argv in fake.argvs()))

class ImageExecTests(DockerCase):
    def test_test_cmd_with_semicolon_runs_entirely_in_workdir(self):
        fake = self.make_fake(present=[IMAGE])
        cmd = "true; python3 -m unittest {tests}"
        result = self.validate(fake, [image_task("demo-1", test_cmd=cmd)])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VALID: demo-1", result.stdout.splitlines())
        name = container_name(fake.argvs())
        self.assertIn(["exec", "-w", WORKDIR, name, "sh", "-c",
                       "true; python3 -m unittest " + shlex.quote(HIDDEN_ID)], fake.argvs())
        self.assert_removed(fake, name)

    def test_workdir_with_a_space_is_used_as_is(self):
        fake = self.make_fake(present=[IMAGE], workdir="/my work")
        result = self.validate(fake, [image_task("demo-1", workdir="/my work")])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VALID: demo-1", result.stdout.splitlines())
        name = container_name(fake.argvs())
        self.assertIn(["exec", name, "git", "-C", "/my work", "checkout", "--quiet", "--detach",
                       FIXTURE["base"]], fake.argvs())
        self.assertIn(["exec", "-w", "/my work", name, "sh", "-c",
                       "python3 -m unittest " + shlex.quote(HIDDEN_ID)], fake.argvs())
        self.assert_removed(fake, name)

    def test_present_image_is_not_pulled(self):
        fake = self.make_fake(present=[IMAGE])
        result = self.validate(fake, [image_task("demo-1")])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(any(argv[:1] == ["pull"] for argv in fake.argvs()), fake.argvs())

    def test_absent_image_is_pulled_then_the_run_proceeds(self):
        fake = self.make_fake(present=[], pull={IMAGE: "ok"})
        result = self.validate(fake, [image_task("demo-1")])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VALID: demo-1", result.stdout.splitlines())
        argvs = fake.argvs()
        self.assertEqual(argvs[:2], [["image", "inspect", IMAGE], ["pull", IMAGE]])
        self.assert_removed(fake, container_name(argvs))

    def test_container_start_conflict_is_an_error_and_nothing_is_removed(self):
        fake = self.make_fake(present=[IMAGE], run="conflict")
        result = self.validate(fake, [image_task("demo-1")])
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR: demo-1: container start failed: docker: Error response from "
                      "daemon: Conflict. The container name is already in use",
                      result.stdout.splitlines())
        self.assertFalse(any(argv[:1] == ["rm"] for argv in fake.argvs()), fake.argvs())
        self.assertEqual(fake.containers_left(), [])


class ImageRemovalTests(DockerCase):
    def test_hung_container_removal_prints_a_warning_and_the_verdict(self):
        fake = self.make_fake(present=[IMAGE], rm="sleep")
        started = time.monotonic()
        result = self.validate(fake, [image_task("demo-1")], timeout=3)
        self.assertLess(time.monotonic() - started, 120)
        name = container_name(fake.argvs())
        lines = result.stdout.splitlines()
        self.assertIn("VALID: demo-1", lines)
        self.assertIn(f"WARN: demo-1: container {name} not removed", lines)
        self.assertIn("1 valid, 0 invalid, 0 errors", lines)
        self.assertEqual(fake.argvs()[-1], ["rm", "-f", name])
        self.assertEqual(fake.containers_left(), [name])

    def test_failing_container_removal_prints_a_warning_and_the_verdict(self):
        fake = self.make_fake(present=[IMAGE], rm="fail")
        result = self.validate(fake, [image_task("demo-1")])
        name = container_name(fake.argvs())
        lines = result.stdout.splitlines()
        self.assertIn("VALID: demo-1", lines)
        self.assertIn(f"WARN: demo-1: container {name} not removed", lines)
        self.assertEqual(fake.argvs()[-1], ["rm", "-f", name])
        self.assertEqual(fake.containers_left(), [name])


if __name__ == "__main__":
    unittest.main()
