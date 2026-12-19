"""Tests for sdd-bench validate with the DockerWorkspace (image tasks). There is no Docker daemon
here, so a fake `docker` executable is put first on PATH. It logs every call (argv and stdin) and
emulates image inspect, pull, run, exec, and rm: a container is a directory holding a copy of the
image's repository, and exec runs the command locally with the container's workdir path replaced
by that copy."""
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


def record(args, stdin):
    with open(CONF["log"], "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"argv": args, "stdin": stdin}) + "\\n")


def container_dir(name):
    return os.path.join(CONF["containers"], name)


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
        if os.path.exists(container_dir(name)):
            print('Conflict: the container name "%s" is already in use' % name, file=sys.stderr)
            return 125
        os.makedirs(container_dir(name))
        shutil.copytree(CONF["images"][image], os.path.join(container_dir(name), "fs"),
                        symlinks=True)
        print("id-" + name)
        return 0
    if args[:1] == ["exec"]:
        interactive = args[1] == "-i"
        rest = args[2:] if interactive else args[1:]
        name, command = rest[0], rest[1:]
        stdin = sys.stdin.buffer.read() if interactive else None
        record(args, None if stdin is None else stdin.decode("utf-8"))
        if not os.path.isdir(container_dir(name)):
            print("Error: No such container: " + name, file=sys.stderr)
            return 1
        fs = os.path.join(container_dir(name), "fs")
        command = [part.replace(CONF["root"], fs) for part in command]
        if interactive:
            result = subprocess.run(command, cwd=fs, input=stdin)
        else:
            result = subprocess.run(command, cwd=fs, stdin=subprocess.DEVNULL)
        return result.returncode
    if args[:1] == ["rm"]:
        record(args, None)
        name = args[-1]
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
               fail_to_pass=(HIDDEN_ID,), pass_to_pass=(IDENTITY_ID,)):
    return {
        "schema": SCHEMA,
        "id": task_id,
        # never cloned for an image task; an unreachable URL makes any clone attempt fail
        "source": {"adapter": "jsonl", "dataset": "fixture"},
        "repo": "https://example.invalid/never-cloned.git",
        "base_commit": FIXTURE["base"] if base is None else base,
        "prompt": "Make double return twice its input.",
        "prompt_kind": "feature",
        "env": {"image": IMAGE, "workdir": WORKDIR},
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

    def __init__(self, parent, *, present=(), pull=None):
        self.dir = tempfile.mkdtemp(prefix="bench-docker-fake-", dir=parent)
        self.log = os.path.join(self.dir, "calls.jsonl")
        self.containers = os.path.join(self.dir, "containers")
        bin_dir = os.path.join(self.dir, "bin")
        os.mkdir(self.containers)
        os.mkdir(bin_dir)
        conf = {"log": self.log, "containers": self.containers, "root": WORKDIR,
                "present": list(present), "pull": dict(pull or {}),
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
                      if argv[:2] == ["exec", name] and argv[2:4] == ["sh", "-c"]]
        self.assertEqual(len(shell_runs), 4)
        for argv in shell_runs:
            self.assertTrue(argv[-1].startswith(f"cd {WORKDIR} && python3 -m unittest "), argv)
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


if __name__ == "__main__":
    unittest.main()
