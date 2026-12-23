"""Tests for sdd-bench validate with the LocalWorkspace: conditions, chunking, quoting, timeouts,
interrupts, cleanup, the report and the exit codes. Every repository used here is a temporary
git repository built by setUpModule; no network is needed."""
import contextlib
import io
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
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
ENTRY = BENCH_SCRIPTS / "sdd-bench"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import cli, taskfmt, validate  # noqa: E402

SCHEMA = "sdd-bench/task@1"
REPORT_SCHEMA = "sdd-bench/validate-report@1"
TEST_CMD = "python3 -m unittest {tests}"
HIDDEN_ID = "test_widgets.TestWidgets.test_double"
IDENTITY_ID = "test_widgets.TestWidgets.test_identity"
CONDITIONS = ("C1", "C2", "C3", "C4")
TASK_KEYS = {"id", "verdict", "conditions", "failing_fail_to_pass", "error", "seconds"}

WIDGETS_BASE = "def identity(x):\n    return x\n\n\ndef double(x):\n    return x\n"
WIDGETS_REFERENCE = "def identity(x):\n    return x\n\n\ndef double(x):\n    return 2 * x\n"
WIDGETS_BREAKS_IDENTITY = "def identity(x):\n    return x + 1\n\n\ndef double(x):\n    return 2 * x\n"
TESTS_BASE = ("import unittest\n\nimport widgets\n\n\nclass TestWidgets(unittest.TestCase):\n"
              "    def test_identity(self):\n        self.assertEqual(widgets.identity(3), 3)\n")
TESTS_HIDDEN = TESTS_BASE + ("\n    def test_double(self):\n"
                             "        self.assertEqual(widgets.double(2), 4)\n")
MISSING_FILE_PATCH = "--- a/missing.py\n+++ b/missing.py\n@@ -1 +1 @@\n-a\n+b\n"
RECORDER = (
    "import json, sys\n"
    "log, code = sys.argv[1], int(sys.argv[2])\n"
    "with open(log, 'a', encoding='utf-8') as handle:\n"
    "    handle.write(json.dumps(sys.argv[3:]) + '\\n')\n"
    "sys.exit(code)\n")

FIXTURE = {}


def git(repo, *args):
    cmd = ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.com",
           "-c", "commit.gpgsign=false", "-C", repo, *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def write_file(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_base(repo):
    write_file(os.path.join(repo, "widgets.py"), WIDGETS_BASE)
    write_file(os.path.join(repo, "test_widgets.py"), TESTS_BASE)


def diff_of(repo, relpath, text):
    """A unified diff that turns the committed relpath into text; the working tree is restored."""
    write_file(os.path.join(repo, relpath), text)
    try:
        return git(repo, "diff", "--no-color")
    finally:
        git(repo, "checkout", "--", relpath)


def setUpModule():
    base_dir = tempfile.mkdtemp(prefix="bench-validate-fixture-")
    FIXTURE["dir"] = base_dir
    upstream = os.path.join(base_dir, "upstream")
    os.mkdir(upstream)
    git(upstream, "init", "-q")
    write_base(upstream)
    git(upstream, "add", "-A")
    git(upstream, "commit", "-q", "-m", "base")
    FIXTURE["upstream"] = upstream
    FIXTURE["base"] = git(upstream, "rev-parse", "HEAD").strip()
    FIXTURE["hidden"] = diff_of(upstream, "test_widgets.py", TESTS_HIDDEN)
    FIXTURE["reference"] = diff_of(upstream, "widgets.py", WIDGETS_REFERENCE)
    FIXTURE["breaks"] = diff_of(upstream, "widgets.py", WIDGETS_BREAKS_IDENTITY)
    rec = os.path.join(base_dir, "recorder.py")
    write_file(rec, RECORDER)
    FIXTURE["rec"] = rec


def tearDownModule():
    shutil.rmtree(FIXTURE["dir"], ignore_errors=True)


def make_task(task_id, repo=None, base=None, *, fail_to_pass=(HIDDEN_ID,),
              pass_to_pass=(IDENTITY_ID,), hidden=None, reference=None, test_cmd=TEST_CMD,
              setup="true"):
    return {
        "schema": SCHEMA,
        "id": task_id,
        "source": {"adapter": "jsonl", "dataset": "fixture"},
        "repo": FIXTURE["upstream"] if repo is None else repo,
        "base_commit": FIXTURE["base"] if base is None else base,
        "prompt": "Make double return twice its input.",
        "prompt_kind": "feature",
        "env": {"setup": setup},
        "test_cmd": test_cmd,
        "hidden_tests": FIXTURE["hidden"] if hidden is None else hidden,
        "reference_patch": FIXTURE["reference"] if reference is None else reference,
        "fail_to_pass": list(fail_to_pass),
        "pass_to_pass": list(pass_to_pass),
    }


def recorder_cmd(log, code=0):
    return (f"python3 {shlex.quote(FIXTURE['rec'])} {shlex.quote(log)} {code} " + "{tests}")


def read_log(log):
    with open(log, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def proc_fields(pid):
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            data = handle.read()
    except OSError:
        return None
    return data.rsplit(")", 1)[1].split()


def pid_alive(pid):
    fields = proc_fields(pid)
    return fields is not None and fields[0] != "Z"


def group_alive(pgid):
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        fields = proc_fields(entry)
        if fields and fields[0] != "Z" and fields[2] == str(pgid):
            return True
    return False


def wait_for(predicate, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def run_validate(task_file, *extra, cwd=None, env=None, timeout=10):
    argv = [sys.executable, str(ENTRY), "validate", str(task_file), "--timeout", str(timeout),
            *extra]
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=300)


class FakeWorkspace:
    """Scripted workspace: an id exits non-zero at base when in fail_base, and after the
    reference patch when in fail_ref. timeout_on makes any command with that id time out."""

    def __init__(self, fail_base=(), fail_ref=(), refuse=None, timeout_on=None):
        self.fail_base = set(fail_base)
        self.fail_ref = set(fail_ref)
        self.refuse = refuse
        self.timeout_on = timeout_on
        self.reference = False
        self.commands = []

    def apply(self, patch, label):
        if label == self.refuse:
            raise validate.WorkspaceError(f"{label} does not apply")
        if label == "reference_patch":
            self.reference = True

    def run(self, command):
        self.commands.append(command)
        ids = shlex.split(command)[1:]
        if self.timeout_on is not None and self.timeout_on in ids:
            raise validate.TimedOut()
        broken = self.fail_ref if self.reference else self.fail_base
        code = 1 if any(ident in broken for ident in ids) else 0
        return code, f"ran {command}\nAssertionError: 4 != 3"


def fake_task(fail_to_pass, pass_to_pass):
    return {"id": "t", "fail_to_pass": list(fail_to_pass), "pass_to_pass": list(pass_to_pass),
            "test_cmd": "fake {tests}", "hidden_tests": "h", "reference_patch": "r"}


class ChunkingAndQuotingTests(unittest.TestCase):
    def test_chunks_stay_under_the_limit_and_keep_every_id(self):
        ids = [f"tests/test_mod.py::test_case_{i:05d}_" + "x" * 40 for i in range(5000)]
        chunks = validate.chunk_ids(ids)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLess(len(chunk), validate.CHUNK_LIMIT)
        self.assertEqual([item for chunk in chunks for item in shlex.split(chunk)], ids)

    def test_a_short_list_is_one_chunk(self):
        self.assertEqual(validate.chunk_ids(["a", "b"]), ["a b"])

    def test_an_empty_list_has_no_chunks(self):
        self.assertEqual(validate.chunk_ids([]), [])

    def test_a_single_id_longer_than_the_limit_gets_its_own_chunk(self):
        long_id = "x" * (validate.CHUNK_LIMIT + 10)
        chunks = validate.chunk_ids([long_id])
        self.assertEqual(chunks, [long_id])

    def test_a_long_id_between_short_ones_is_alone_and_no_chunk_is_empty(self):
        long_id = "x" * (validate.CHUNK_LIMIT + 10)
        chunks = validate.chunk_ids(["a", long_id, "b"])
        self.assertEqual(chunks, ["a", long_id, "b"])
        self.assertNotIn("", chunks)

    def test_joined_length_one_under_the_limit_stays_one_chunk(self):
        # "a"*(LIMIT-3) and "b" join to LIMIT-1 characters, which is under the limit
        ids = ["a" * (validate.CHUNK_LIMIT - 3), "b"]
        chunks = validate.chunk_ids(ids)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(len(chunks[0]), validate.CHUNK_LIMIT - 1)

    def test_joined_length_exactly_at_the_limit_splits(self):
        # "a"*(LIMIT-2) and "b" join to exactly LIMIT characters, which is not under the limit
        ids = ["a" * (validate.CHUNK_LIMIT - 2), "b"]
        chunks = validate.chunk_ids(ids)
        self.assertEqual(len(chunks), 2)
        for chunk in chunks:
            self.assertLess(len(chunk), validate.CHUNK_LIMIT)

    def test_ids_are_shell_quoted_as_one_word(self):
        ident = "test it's here"
        (chunk,) = validate.chunk_ids([ident])
        self.assertEqual(chunk, shlex.quote(ident))
        self.assertEqual(shlex.split(chunk), [ident])

    def test_relative_local_repo_resolves_against_the_task_directory(self):
        self.assertEqual(validate.resolve_repo("./repo", "/data/tasks"),
                         os.path.normpath("/data/tasks/repo"))

    def test_urls_absolute_paths_and_scp_forms_are_left_alone(self):
        for repo in ("https://example.com/a/b.git", "/srv/repo", "git@example.com:a/b.git"):
            self.assertEqual(validate.resolve_repo(repo, "/data/tasks"), repo)

    def test_default_timeout_is_1800_seconds(self):
        args = cli.build_parser().parse_args(["validate", "tasks.jsonl"])
        self.assertEqual(args.timeout, 1800)


class ConditionLogicTests(unittest.TestCase):
    def test_all_conditions_holding_is_valid(self):
        ws = FakeWorkspace(fail_base={"f1"})
        verdict = validate.Verdict("t")
        validate.run_conditions(fake_task(["f1"], ["p1"]), ws, verdict)
        self.assertEqual(verdict.verdict, "valid")
        self.assertEqual(verdict.conditions, {c: "pass" for c in CONDITIONS})
        self.assertEqual(verdict.failing, {"C1": [], "C3": []})

    def test_fail_to_pass_that_passes_at_base_breaks_c1_with_its_id(self):
        ws = FakeWorkspace(fail_base={"f1"})
        verdict = validate.Verdict("t")
        validate.run_conditions(fake_task(["f1", "f2"], ["p1"]), ws, verdict)
        self.assertEqual(verdict.conditions["C1"], "fail")
        self.assertEqual(verdict.failing["C1"], ["f2"])
        self.assertEqual(verdict.verdict, "invalid")
        self.assertEqual(verdict.conditions["C2"], "pass")

    def test_reference_breaking_pass_to_pass_breaks_c4_only(self):
        ws = FakeWorkspace(fail_base={"f1"}, fail_ref={"p1"})
        verdict = validate.Verdict("t")
        validate.run_conditions(fake_task(["f1"], ["p1"]), ws, verdict)
        self.assertEqual(verdict.conditions["C3"], "pass")
        self.assertEqual(verdict.conditions["C4"], "fail")
        self.assertEqual(verdict.verdict, "invalid")

    def test_fail_to_pass_still_failing_after_reference_breaks_c3_with_its_id(self):
        ws = FakeWorkspace(fail_base={"f1"}, fail_ref={"f1"})
        verdict = validate.Verdict("t")
        validate.run_conditions(fake_task(["f1"], []), ws, verdict)
        self.assertEqual(verdict.conditions["C3"], "fail")
        self.assertEqual(verdict.failing["C3"], ["f1"])

    def test_empty_pass_to_pass_passes_without_running(self):
        ws = FakeWorkspace(fail_base={"f1"})
        verdict = validate.Verdict("t")
        validate.run_conditions(fake_task(["f1"], []), ws, verdict)
        self.assertEqual(verdict.conditions["C2"], "pass")
        self.assertFalse(any("p1" in cmd for cmd in ws.commands))

    def test_reference_that_does_not_apply_leaves_c3_and_c4_not_run(self):
        ws = FakeWorkspace(fail_base={"f1"}, refuse="reference_patch")
        verdict = validate.Verdict("t")
        with self.assertRaises(validate.WorkspaceError):
            validate.run_conditions(fake_task(["f1"], ["p1"]), ws, verdict)
        self.assertEqual(verdict.conditions["C1"], "pass")
        self.assertEqual(verdict.conditions["C2"], "pass")
        self.assertEqual(verdict.conditions["C3"], "not-run")
        self.assertEqual(verdict.conditions["C4"], "not-run")

    def test_hidden_tests_that_do_not_apply_leave_every_condition_not_run(self):
        ws = FakeWorkspace(refuse="hidden_tests")
        verdict = validate.Verdict("t")
        with self.assertRaises(validate.WorkspaceError):
            validate.run_conditions(fake_task(["f1"], ["p1"]), ws, verdict)
        self.assertEqual(set(verdict.conditions.values()), {"not-run"})

    def test_timeout_leaves_the_running_condition_and_later_ones_not_run(self):
        ws = FakeWorkspace(fail_base={"f1"}, timeout_on="p1")
        verdict = validate.Verdict("t")
        with self.assertRaises(validate.TimedOut):
            validate.run_conditions(fake_task(["f1"], ["p1"]), ws, verdict)
        self.assertEqual(verdict.conditions["C1"], "pass")
        self.assertEqual(verdict.conditions["C2"], "not-run")
        self.assertEqual(verdict.conditions["C3"], "not-run")
        self.assertEqual(verdict.conditions["C4"], "not-run")

    def test_invalid_lines_name_the_ids_and_show_the_last_output_lines(self):
        verdict = validate.Verdict("t")
        verdict.conditions["C1"] = "fail"
        verdict.failing["C1"] = ["f2"]
        verdict.outputs["C1"] = "\n".join(f"line {n}" for n in range(1, 31))
        lines = verdict.lines()
        self.assertEqual(lines[0], "INVALID: t: C1: f2")
        self.assertEqual(lines[1:], [f"line {n}" for n in range(11, 31)])

    def test_report_entry_has_the_documented_keys(self):
        verdict = validate.Verdict("t")
        self.assertEqual(set(verdict.as_report()), TASK_KEYS)


class FixtureCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bench-validate-run-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.workdir = os.path.join(self.tmp, "work")
        os.mkdir(self.workdir)
        self._count = 0

    def write(self, tasks, directory=None):
        self._count += 1
        path = os.path.join(directory or self.tmp, f"tasks-{self._count}.jsonl")
        taskfmt.write_tasks(path, tasks)
        return path

    def validate(self, tasks, *extra, workdir=True, timeout=10):
        path = self.write(tasks)
        args = ["--workdir", self.workdir] if workdir else []
        return run_validate(path, *args, *extra, timeout=timeout)

    def marker_cmd(self, marker):
        return f"touch {shlex.quote(marker)}; {TEST_CMD}"


class ValidateRunTests(FixtureCase):
    def test_sound_task_is_valid(self):
        r = self.validate([make_task("demo-1")])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.splitlines()
        self.assertIn("VALID: demo-1", lines)
        self.assertIn("1 valid, 0 invalid, 0 errors", lines)

    def test_hidden_test_that_already_passes_is_invalid(self):
        r = self.validate([make_task("demo-1", fail_to_pass=[IDENTITY_ID], pass_to_pass=[])])
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"INVALID: demo-1: C1: {IDENTITY_ID}", r.stdout.splitlines())

    def test_reference_patch_that_breaks_pass_to_pass_is_invalid(self):
        task = make_task("demo-1", reference=FIXTURE["breaks"], pass_to_pass=[IDENTITY_ID])
        r = self.validate([task])
        self.assertEqual(r.returncode, 1)
        lines = r.stdout.splitlines()
        self.assertIn("INVALID: demo-1: C4", lines)
        self.assertNotIn("INVALID: demo-1: C1", lines)
        self.assertIn("AssertionError: 4 != 3", r.stdout)

    def test_unreachable_repo_is_an_error_and_the_run_goes_on(self):
        missing = os.path.join(self.tmp, "no-such-repo")
        r = self.validate([make_task("bad-1", repo=missing), make_task("good-1")])
        self.assertEqual(r.returncode, 1)
        lines = r.stdout.splitlines()
        self.assertTrue(any(line.startswith("ERROR: bad-1: clone failed") for line in lines), lines)
        self.assertIn("VALID: good-1", lines)
        self.assertIn("1 valid, 0 invalid, 1 errors", lines)

    def test_patch_that_does_not_apply_is_an_error(self):
        report = os.path.join(self.tmp, "report.json")
        task = make_task("demo-1", reference=MISSING_FILE_PATCH)
        r = self.validate([task], "--report", report)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ERROR: demo-1: reference_patch does not apply", r.stdout.splitlines())
        with open(report, encoding="utf-8") as handle:
            (entry,) = json.load(handle)["tasks"]
        self.assertEqual(entry["conditions"]["C1"], "pass")
        self.assertEqual(entry["conditions"]["C2"], "pass")
        self.assertEqual(entry["conditions"]["C3"], "not-run")
        self.assertEqual(entry["conditions"]["C4"], "not-run")

    def test_hanging_test_times_out(self):
        task = make_task("demo-1", test_cmd="sleep 30; true {tests}")
        started = time.monotonic()
        r = self.validate([task], timeout=2)
        self.assertLess(time.monotonic() - started, 60)
        self.assertEqual(r.returncode, 1)
        self.assertIn("ERROR: demo-1: timed out", r.stdout.splitlines())

    def test_hanging_setup_times_out_and_no_test_runs(self):
        marker = os.path.join(self.tmp, "ran")
        task = make_task("demo-1", setup="sleep 30", test_cmd=self.marker_cmd(marker))
        r = self.validate([task], timeout=2)
        self.assertIn("ERROR: demo-1: timed out", r.stdout.splitlines())
        self.assertFalse(os.path.exists(marker))

    @unittest.skipUnless(os.path.isdir("/proc"), "needs /proc to inspect processes")
    def test_grandchild_does_not_block_a_timeout(self):
        grand = os.path.join(self.tmp, "grand.pid")
        cmd = f"sleep 60 & echo $! > {shlex.quote(grand)}; sleep 30; true {{tests}}"
        task = make_task("demo-1", test_cmd=cmd)
        started = time.monotonic()
        r = self.validate([task], timeout=2)
        self.assertLess(time.monotonic() - started, 20)
        self.assertIn("ERROR: demo-1: timed out", r.stdout.splitlines())
        with open(grand, encoding="utf-8") as handle:
            grandchild = int(handle.read().strip())
        self.assertTrue(wait_for(lambda: not pid_alive(grandchild)))

    @unittest.skipUnless(os.path.isdir("/proc"), "needs /proc to inspect processes")
    def test_interrupted_run_kills_its_child(self):
        marker = os.path.join(self.tmp, "pid")
        cmd = f"echo $$ > {shlex.quote(marker)}; sleep 30; true {{tests}}"
        path = self.write([make_task("demo-1", test_cmd=cmd)])
        proc = subprocess.Popen([sys.executable, str(ENTRY), "validate", path,
                                 "--workdir", self.workdir, "--timeout", "20"],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        pgid = None

        def marker_ready():
            nonlocal pgid
            try:
                with open(marker, encoding="utf-8") as handle:
                    text = handle.read().strip()
                pgid = int(text)
                return True
            except (OSError, ValueError):
                return False

        self.assertTrue(wait_for(marker_ready, seconds=30), "the test command never started")
        proc.send_signal(signal.SIGINT)
        out, _ = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, 130)
        lines = out.splitlines()
        self.assertIn("ERROR: demo-1: interrupted", lines)
        self.assertIn("0 valid, 0 invalid, 1 errors", lines)
        self.assertEqual(os.listdir(self.workdir), [])
        self.assertTrue(wait_for(lambda: not group_alive(pgid)))

    def test_relative_local_repo_resolves_against_the_task_file(self):
        task_dir = os.path.join(self.tmp, "tasks")
        os.mkdir(task_dir)
        subprocess.run(["git", "clone", "-q", FIXTURE["upstream"], os.path.join(task_dir, "repo")],
                       check=True, capture_output=True)
        path = self.write([make_task("demo-1", repo="./repo")], directory=task_dir)
        r = run_validate(path, "--workdir", self.workdir, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("VALID: demo-1", r.stdout.splitlines())

    def test_two_runs_of_one_task_do_not_collide(self):
        path = self.write([make_task("demo-1")])
        argv = [sys.executable, str(ENTRY), "validate", path, "--workdir", self.workdir,
                "--keep", "--timeout", "20"]
        procs = [subprocess.Popen(argv, stdout=subprocess.PIPE, text=True) for _ in range(2)]
        outputs = [proc.communicate(timeout=120)[0] for proc in procs]
        kept = []
        for proc, out in zip(procs, outputs):
            self.assertEqual(proc.returncode, 0, out)
            kept += [line.split(": ", 2)[2] for line in out.splitlines()
                     if line.startswith("KEPT: demo-1: ")]
        self.assertEqual(len(kept), 2)
        self.assertNotEqual(kept[0], kept[1])
        for path_kept in kept:
            self.assertTrue(os.path.isdir(path_kept))

    def test_local_repo_is_untouched_after_validate(self):
        dirty = os.path.join(self.tmp, "dirty")
        subprocess.run(["git", "clone", "-q", FIXTURE["upstream"], dirty], check=True,
                       capture_output=True)
        git(dirty, "checkout", "-q", "-b", "feature")
        write_file(os.path.join(dirty, "widgets.py"), "# local edit\n")
        write_file(os.path.join(dirty, "scratch.txt"), "untracked\n")

        def snapshot():
            return (git(dirty, "rev-parse", "HEAD"), git(dirty, "branch", "--list"),
                    git(dirty, "status", "--porcelain"))

        before = snapshot()
        r = self.validate([make_task("demo-1", repo=dirty)])
        self.assertIn("VALID: demo-1", r.stdout.splitlines())
        self.assertEqual(snapshot(), before)

    def test_test_id_with_a_quote_runs_as_one_argument(self):
        log = os.path.join(self.tmp, "args.log")
        ident = "test it's here"
        task = make_task("demo-1", fail_to_pass=[ident], pass_to_pass=[],
                         test_cmd=recorder_cmd(log, 1))
        self.validate([task])
        self.assertIn([ident], read_log(log))

    def test_long_pass_to_pass_list_is_chunked(self):
        log = os.path.join(self.tmp, "args.log")
        report = os.path.join(self.tmp, "report.json")
        ids = [f"tests/test_mod.py::test_case_{i:05d}_" + "x" * 40 for i in range(5000)]
        task = make_task("demo-1", fail_to_pass=["one"], pass_to_pass=ids,
                         test_cmd=recorder_cmd(log, 0))
        self.validate([task], "--report", report)
        multi = [entry for entry in read_log(log) if len(entry) > 1]
        self.assertGreater(len(multi), 1)
        for entry in multi:
            joined = sum(len(shlex.quote(arg)) for arg in entry) + len(entry) - 1
            self.assertLess(joined, validate.CHUNK_LIMIT)
        # C2 runs the list at base and C4 runs it again after the reference patch
        self.assertEqual(sorted(arg for entry in multi for arg in entry), sorted(ids * 2))
        with open(report, encoding="utf-8") as handle:
            (entry,) = json.load(handle)["tasks"]
        self.assertEqual(entry["conditions"]["C2"], "pass")
        self.assertEqual(entry["conditions"]["C4"], "pass")

    def test_validate_refuses_a_broken_file_before_running(self):
        marker = os.path.join(self.tmp, "ran")
        task = make_task("demo-1", test_cmd=self.marker_cmd(marker))
        del task["prompt"]
        r = self.validate([task])
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL: demo-1: prompt: missing", r.stdout.splitlines())
        self.assertFalse(any(line.startswith(("VALID", "INVALID", "ERROR"))
                             for line in r.stdout.splitlines()))
        self.assertFalse(os.path.exists(marker))

    def test_missing_base_commit_is_an_error(self):
        r = self.validate([make_task("demo-1", base="f" * 40)])
        self.assertEqual(r.returncode, 1)
        self.assertIn("ERROR: demo-1: base_commit not found", r.stdout.splitlines())

    def test_failing_setup_is_an_error(self):
        marker = os.path.join(self.tmp, "ran")
        task = make_task("demo-1", setup="exit 3", test_cmd=self.marker_cmd(marker))
        r = self.validate([task])
        self.assertIn("ERROR: demo-1: setup failed (exit 3)", r.stdout.splitlines())
        self.assertFalse(os.path.exists(marker))

    def test_mixed_run_summary(self):
        tasks = [make_task("ok-1"), make_task("bad-1", fail_to_pass=[IDENTITY_ID],
                                              pass_to_pass=[]),
                 make_task("err-1", base="f" * 40)]
        r = self.validate(tasks)
        self.assertEqual(r.returncode, 1)
        self.assertIn("1 valid, 1 invalid, 1 errors", r.stdout.splitlines())

    def test_working_directories_are_removed_after_every_verdict(self):
        tasks = [make_task("ok-1"),
                 make_task("bad-1", fail_to_pass=[IDENTITY_ID], pass_to_pass=[]),
                 make_task("err-1", base="f" * 40),
                 make_task("slow-1", test_cmd="sleep 30; true {tests}")]
        r = self.validate(tasks, timeout=2)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(os.listdir(self.workdir), [])

    def test_keep_leaves_the_workspace(self):
        r = self.validate([make_task("demo-1")], "--keep")
        kept = [line.split(": ", 2)[2] for line in r.stdout.splitlines()
                if line.startswith("KEPT: demo-1: ")]
        self.assertEqual(len(kept), 1, r.stdout)
        self.assertTrue(kept[0].endswith(os.sep + "repo") or kept[0].endswith("/repo"))
        self.assertTrue(os.path.isdir(kept[0]))

    def test_default_workdir_is_removed_unless_kept(self):
        custom = os.path.join(self.tmp, "tmp")
        os.mkdir(custom)
        env = dict(os.environ, TMPDIR=custom)
        path = self.write([make_task("demo-1")])
        run_validate(path, env=env)
        self.assertEqual(os.listdir(custom), [])
        run_validate(path, "--keep", env=env)
        self.assertEqual(len(os.listdir(custom)), 1)

    def test_report_has_the_documented_keys(self):
        report = os.path.join(self.tmp, "report.json")
        self.validate([make_task("demo-1")], "--report", report)
        with open(report, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["schema"], REPORT_SCHEMA)
        (entry,) = data["tasks"]
        self.assertEqual(set(entry), TASK_KEYS)
        self.assertEqual(entry["id"], "demo-1")
        self.assertEqual(entry["verdict"], "valid")
        self.assertEqual(entry["conditions"], {c: "pass" for c in CONDITIONS})
        self.assertEqual(entry["failing_fail_to_pass"], {"C1": [], "C3": []})
        self.assertIsNone(entry["error"])
        self.assertIsInstance(entry["seconds"], (int, float))

    def test_unwritable_report_exits_2_after_printing_verdicts(self):
        report = os.path.join(self.tmp, "no-such-dir", "report.json")
        r = self.validate([make_task("demo-1")], "--report", report)
        self.assertEqual(r.returncode, 2)
        lines = r.stdout.splitlines()
        self.assertIn("VALID: demo-1", lines)
        self.assertTrue(any(line.startswith("error:") for line in lines), lines)

    def test_unknown_task_id_exits_2_and_runs_nothing(self):
        marker = os.path.join(self.tmp, "ran")
        r = self.validate([make_task("demo-1", test_cmd=self.marker_cmd(marker))],
                          "--task", "nope")
        self.assertEqual(r.returncode, 2)
        self.assertIn("nope", r.stdout)
        self.assertFalse(os.path.exists(marker))

    def test_repeated_task_id_runs_once(self):
        r = self.validate([make_task("demo-1")], "--task", "demo-1", "--task", "demo-1")
        lines = r.stdout.splitlines()
        self.assertEqual(sum(1 for line in lines if line.startswith("VALID: ")), 1)
        self.assertIn("1 valid, 0 invalid, 0 errors", lines)

    def test_missing_workdir_exits_2_and_runs_nothing(self):
        marker = os.path.join(self.tmp, "ran")
        path = self.write([make_task("demo-1", test_cmd=self.marker_cmd(marker))])
        r = run_validate(path, "--workdir", os.path.join(self.tmp, "absent"))
        self.assertEqual(r.returncode, 2)
        self.assertFalse(os.path.exists(marker))

    def test_workdir_that_is_a_file_exits_2(self):
        not_dir = os.path.join(self.tmp, "file")
        write_file(not_dir, "x")
        path = self.write([make_task("demo-1")])
        r = run_validate(path, "--workdir", not_dir)
        self.assertEqual(r.returncode, 2)

    def test_missing_input_file_exits_2(self):
        r = run_validate(os.path.join(self.tmp, "nope.jsonl"))
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stdout.startswith("error:"), r.stdout)


def kept_paths(out, task_id):
    return [line.split(": ", 2)[2] for line in out.splitlines()
            if line.startswith(f"KEPT: {task_id}: ")]


class ReasonsAndKeepTests(FixtureCase):
    def test_clone_failure_reason_carries_the_exit_code_and_git_first_line(self):
        missing = os.path.join(self.tmp, "no-such-repo")
        probe = subprocess.run(["git", "clone", "--quiet", missing,
                                os.path.join(self.tmp, "probe")],
                               capture_output=True, text=True)
        self.assertNotEqual(probe.returncode, 0)
        expected_first = next(line for line in (probe.stdout + probe.stderr).splitlines()
                              if line.strip())
        r = self.validate([make_task("bad-1", repo=missing)])
        self.assertIn(f"ERROR: bad-1: clone failed (exit {probe.returncode}): {expected_first}",
                      r.stdout.splitlines())

    def test_keep_after_a_failed_clone_prints_a_path_that_exists(self):
        missing = os.path.join(self.tmp, "no-such-repo")
        r = self.validate([make_task("bad-1", repo=missing)], "--keep")
        kept = kept_paths(r.stdout, "bad-1")
        self.assertEqual(len(kept), 1, r.stdout)
        self.assertTrue(os.path.isdir(kept[0]), kept[0])

    def test_keep_after_a_missing_base_commit_prints_a_path_that_exists(self):
        r = self.validate([make_task("bad-1", base="f" * 40)], "--keep")
        self.assertIn("ERROR: bad-1: base_commit not found", r.stdout.splitlines())
        kept = kept_paths(r.stdout, "bad-1")
        self.assertEqual(len(kept), 1, r.stdout)
        self.assertTrue(os.path.isdir(kept[0]), kept[0])

    def test_seconds_is_positive_for_tasks_that_ran(self):
        report = os.path.join(self.tmp, "report.json")
        missing = os.path.join(self.tmp, "no-such-repo")
        self.validate([make_task("bad-1", repo=missing),
                       make_task("slow-1", test_cmd="sleep 0.2; python3 -m unittest {tests}")],
                      "--report", report)
        with open(report, encoding="utf-8") as handle:
            by_id = {entry["id"]: entry for entry in json.load(handle)["tasks"]}
        self.assertGreater(by_id["bad-1"]["seconds"], 0)
        self.assertGreaterEqual(by_id["slow-1"]["seconds"], 0.2)


class InterruptReportTests(FixtureCase):
    def interrupted_validate(self, *extra):
        """Run ok-1 (valid) then hang-1, whose pass-to-pass test hangs after fail-to-pass
        passed. SIGINT is sent once the hang starts. Returns (exit code, stdout)."""
        marker = os.path.join(self.tmp, "hang-marker")
        hang_cmd = ("sh -c 'case \"$1\" in hang) touch " + marker + "; sleep 30;; esac; "
                    "[ \"$1\" = f1 ] && exit 1; exit 0' sh {tests}")
        path = self.write([make_task("ok-1"),
                           make_task("hang-1", fail_to_pass=["f1"], pass_to_pass=["hang"],
                                     test_cmd=hang_cmd)])
        proc = subprocess.Popen([sys.executable, str(ENTRY), "validate", path,
                                 "--workdir", self.workdir, "--timeout", "20", *extra],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertTrue(wait_for(lambda: os.path.exists(marker), seconds=30),
                        "the hanging test never started")
        proc.send_signal(signal.SIGINT)
        out, _ = proc.communicate(timeout=60)
        return proc.returncode, out

    def test_report_written_on_interrupt_has_finished_and_interrupted_tasks(self):
        report = os.path.join(self.tmp, "report.json")
        code, out = self.interrupted_validate("--report", report)
        self.assertEqual(code, 130)
        lines = out.splitlines()
        self.assertIn("VALID: ok-1", lines)
        self.assertIn("ERROR: hang-1: interrupted", lines)
        self.assertIn("1 valid, 0 invalid, 1 errors", lines)
        with open(report, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["schema"], REPORT_SCHEMA)
        finished, hung = data["tasks"]
        self.assertEqual((finished["id"], finished["verdict"]), ("ok-1", "valid"))
        self.assertEqual((hung["id"], hung["verdict"], hung["error"]),
                         ("hang-1", "error", "interrupted"))
        self.assertEqual(hung["conditions"],
                         {"C1": "pass", "C2": "not-run", "C3": "not-run", "C4": "not-run"})
        self.assertGreater(hung["seconds"], 0)
        self.assertEqual(os.listdir(self.workdir), [])

    def test_unwritable_report_on_interrupt_exits_2(self):
        report = os.path.join(self.tmp, "no-such-dir", "report.json")
        code, out = self.interrupted_validate("--report", report)
        self.assertEqual(code, 2)
        lines = out.splitlines()
        self.assertIn("VALID: ok-1", lines)
        self.assertIn("ERROR: hang-1: interrupted", lines)
        self.assertTrue(any(line.startswith("error:") for line in lines), lines)


class TeardownInterruptTests(FixtureCase):
    def run_in_process(self, tasks, *extra):
        """Run the CLI in this process with shutil.rmtree interrupted once, on its first call.
        Returns (exit code, stdout, rmtree calls)."""
        real_rmtree = shutil.rmtree
        calls = []

        def interrupted_once(path, *args, **kwargs):
            calls.append(path)
            if len(calls) == 1:
                raise KeyboardInterrupt()
            return real_rmtree(path, *args, **kwargs)

        path = self.write(tasks)
        out = io.StringIO()
        with mock.patch.object(validate.shutil, "rmtree", new=interrupted_once), \
                contextlib.redirect_stdout(out):
            code = cli.main(["validate", path, "--workdir", self.workdir, "--timeout", "10",
                             *extra])
        return code, out.getvalue(), calls

    def test_interrupt_during_teardown_keeps_a_decided_verdict_and_finishes_removal(self):
        report = os.path.join(self.tmp, "report.json")
        code, out, calls = self.run_in_process(
            [make_task("demo-1"), make_task("next-1")], "--report", report)
        lines = out.splitlines()
        self.assertEqual(code, 130)
        self.assertIn("VALID: demo-1", lines)
        self.assertIn("1 valid, 0 invalid, 0 errors", lines)
        self.assertFalse(any("next-1" in line for line in lines), lines)
        self.assertEqual(len(calls), 2)
        self.assertEqual(os.listdir(self.workdir), [])
        with open(report, encoding="utf-8") as handle:
            (entry,) = json.load(handle)["tasks"]
        self.assertEqual(entry["verdict"], "valid")
        self.assertGreater(entry["seconds"], 0)

    def test_interrupt_during_teardown_keeps_an_error_verdict(self):
        missing = os.path.join(self.tmp, "no-such-repo")
        code, out, calls = self.run_in_process([make_task("bad-1", repo=missing)])
        lines = out.splitlines()
        self.assertEqual(code, 130)
        self.assertTrue(any(line.startswith("ERROR: bad-1: clone failed (exit ")
                            for line in lines), lines)
        self.assertEqual(len(calls), 2)
        self.assertEqual(os.listdir(self.workdir), [])


class StartFailureTests(FixtureCase):
    def test_non_executable_git_on_path_is_an_error_not_a_traceback(self):
        bin_dir = os.path.join(self.tmp, "bin")
        os.mkdir(bin_dir)
        write_file(os.path.join(bin_dir, "git"), "#!/bin/sh\n")
        os.chmod(os.path.join(bin_dir, "git"), 0o644)
        env = dict(os.environ, PATH=bin_dir)
        path = self.write([make_task("demo-1")])
        r = run_validate(path, "--workdir", self.workdir, env=env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        lines = r.stdout.splitlines()
        self.assertTrue(any(line.startswith("ERROR: demo-1: cannot start git: ") for line in lines),
                        lines)

    def test_run_process_names_a_non_executable_path_it_cannot_start(self):
        target = os.path.join(self.tmp, "not-executable")
        write_file(target, "#!/bin/sh\n")
        os.chmod(target, 0o644)
        with self.assertRaises(validate.WorkspaceError) as caught:
            validate.run_process([target], cwd=self.tmp, timeout=5)
        self.assertEqual(str(caught.exception),
                         f"cannot start {target}: Permission denied")

    def test_missing_executable_keeps_the_not_found_message(self):
        missing = os.path.join(self.tmp, "no-such-binary")
        with self.assertRaises(validate.WorkspaceError) as caught:
            validate.run_process([missing], cwd=self.tmp, timeout=5)
        self.assertEqual(str(caught.exception), f"{missing} not found")


if __name__ == "__main__":
    unittest.main()
