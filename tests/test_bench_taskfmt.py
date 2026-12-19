"""Tests for the bench task format (sdd-bench/task@1): field rules, check output and the CLI."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
ENTRY = BENCH_SCRIPTS / "sdd-bench"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import taskfmt  # noqa: E402

DIFF = "--- a/test_widgets.py\n+++ b/test_widgets.py\n@@ -1 +1 @@\n-old\n+new\n"


def valid_task(**overrides):
    task = {
        "schema": "sdd-bench/task@1",
        "id": "demo-1",
        "source": {"adapter": "jsonl", "dataset": "demo"},
        "repo": "https://example.com/acme/widgets.git",
        "base_commit": "abc123",
        "prompt": "Add a widget counter.",
        "prompt_kind": "feature",
        "env": {"setup": "pip install -e ."},
        "test_cmd": "python -m pytest -q {tests}",
        "hidden_tests": DIFF,
        "reference_patch": DIFF,
        "fail_to_pass": ["tests/test_widgets.py::test_count"],
        "pass_to_pass": [],
    }
    task.update(overrides)
    return task


def fields_of(problems):
    return [p.field for p in problems]


class CheckTaskTests(unittest.TestCase):
    def test_complete_task_has_no_problems(self):
        self.assertEqual(taskfmt.check_task(valid_task()), [])

    def test_unknown_extra_fields_are_allowed(self):
        self.assertEqual(taskfmt.check_task(valid_task(notes={"anything": 1})), [])

    def test_each_required_field_is_reported_when_missing(self):
        required = ["schema", "id", "source", "repo", "base_commit", "prompt", "prompt_kind",
                    "env", "test_cmd", "hidden_tests", "reference_patch", "fail_to_pass",
                    "pass_to_pass"]
        for field in required:
            with self.subTest(field=field):
                task = valid_task()
                del task[field]
                self.assertEqual(fields_of(taskfmt.check_task(task)), [field])

    def test_wrong_schema_is_reported(self):
        problems = taskfmt.check_task(valid_task(schema="sdd-bench/task@2"))
        self.assertEqual(fields_of(problems), ["schema"])

    def test_empty_or_blank_id_is_reported(self):
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(id=""))), ["id"])
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(id="  "))), ["id"])

    def test_source_needs_non_empty_adapter_and_dataset(self):
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(source={"adapter": "x"}))),
                         ["source"])
        self.assertEqual(
            fields_of(taskfmt.check_task(valid_task(source={"adapter": "", "dataset": "d"}))),
            ["source"])

    def test_prompt_kind_must_be_one_of_the_three_kinds(self):
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(prompt_kind="bug"))),
                         ["prompt_kind"])
        for kind in ("feature", "issue", "doc-diff"):
            with self.subTest(kind=kind):
                self.assertEqual(taskfmt.check_task(valid_task(prompt_kind=kind)), [])

    def test_env_image_and_workdir_form_is_accepted(self):
        task = valid_task(env={"image": "registry/img:1", "workdir": "/testbed"})
        self.assertEqual(taskfmt.check_task(task), [])

    def test_env_setup_form_is_accepted(self):
        self.assertEqual(taskfmt.check_task(valid_task(env={"setup": "make"})), [])

    def test_env_rejects_bad_forms(self):
        bad = [
            {},
            {"image": "registry/img:1"},
            {"setup": ""},
            {"image": "", "workdir": "/testbed"},
            {"setup": "make", "image": "registry/img:1", "workdir": "/testbed"},
            {"image": "registry/img:1", "workdir": "/testbed", "extra": 1},
            "make",
        ]
        for env in bad:
            with self.subTest(env=env):
                self.assertEqual(fields_of(taskfmt.check_task(valid_task(env=env))), ["env"])

    def test_test_cmd_must_contain_tests_placeholder(self):
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(test_cmd="pytest -q"))),
                         ["test_cmd"])

    def test_patches_must_be_unified_diffs(self):
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(hidden_tests="just text"))),
                         ["hidden_tests"])
        no_hunk = "--- a/x\n+++ b/x\n"
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(reference_patch=no_hunk))),
                         ["reference_patch"])

    def test_each_diff_marker_is_required_on_its_own(self):
        without = {
            "--- ": "+++ b/x\n@@ -1 +1 @@\n-old\n+new\n",
            "+++ ": "--- a/x\n@@ -1 +1 @@\n-old\n+new\n",
            "@@": "--- a/x\n+++ b/x\n-old\n+new\n",
        }
        for field in ("hidden_tests", "reference_patch"):
            for marker, patch in without.items():
                with self.subTest(field=field, missing=marker):
                    self.assertEqual(fields_of(taskfmt.check_task(valid_task(**{field: patch}))),
                                     [field])

    def test_fail_to_pass_needs_at_least_one_non_empty_entry(self):
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(fail_to_pass=[]))),
                         ["fail_to_pass"])
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(fail_to_pass=["", "t"]))),
                         ["fail_to_pass"])

    def test_pass_to_pass_may_be_empty_but_entries_must_be_non_empty(self):
        self.assertEqual(taskfmt.check_task(valid_task(pass_to_pass=[])), [])
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(pass_to_pass=[""]))),
                         ["pass_to_pass"])

    def test_test_lists_must_be_lists_of_strings(self):
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(fail_to_pass="tests/x"))),
                         ["fail_to_pass"])
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(pass_to_pass=[1]))),
                         ["pass_to_pass"])

    def test_optional_fields_are_checked_only_when_present(self):
        self.assertEqual(taskfmt.check_task(valid_task()), [])
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(language=3))), ["language"])
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(tags="python"))), ["tags"])
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(tags=["a", 2]))), ["tags"])
        self.assertEqual(fields_of(taskfmt.check_task(valid_task(size="huge"))), ["size"])
        self.assertEqual(taskfmt.check_task(valid_task(size="medium")), [])

    def test_created_at_matches_the_documented_pattern(self):
        for value in ("2026-12-19", "2026-12-19T10:30", "2026-12-19 10:30:05.123Z",
                      "2026-12-19T10:30:00+02:00", "2026-12-19T10:30:00-0530"):
            with self.subTest(value=value):
                self.assertEqual(taskfmt.check_task(valid_task(created_at=value)), [])
        for value in ("yesterday", "2026-12-19T", "2026-12-19\n", "2026/12/19"):
            with self.subTest(value=value):
                self.assertEqual(fields_of(taskfmt.check_task(valid_task(created_at=value))),
                                 ["created_at"])

    def test_problems_follow_story_one_table_order(self):
        task = valid_task(prompt="", schema="sdd-bench/task@9", prompt_kind="bug")
        self.assertEqual(fields_of(taskfmt.check_task(task)),
                         ["schema", "prompt", "prompt_kind"])


class CheckTasksTests(unittest.TestCase):
    def test_duplicate_id_is_reported_on_the_second_task(self):
        first = dict(valid_task(), _line=1)
        second = dict(valid_task(), _line=4)
        problems = taskfmt.check_tasks([first, second])
        self.assertEqual(len(problems), 1)
        self.assertEqual((problems[0].ref, problems[0].field, problems[0].pos),
                         ("demo-1", "id", 4))
        self.assertIn("line 1", problems[0].reason)

    def test_task_without_usable_id_is_referenced_by_its_line(self):
        task = valid_task(id="", _line=7)
        problems = taskfmt.check_tasks([task])
        self.assertEqual([(p.ref, p.field) for p in problems], [("line 7", "id")])

    def test_task_without_usable_id_and_no_line_is_referenced_by_position(self):
        problems = taskfmt.check_tasks([valid_task(), valid_task(id="")])
        self.assertEqual([(p.ref, p.field) for p in problems], [("task 2", "id")])


class CheckLinesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, lines, name="tasks.jsonl"):
        path = self.dir / name
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_non_object_lines_are_reported_as_line_and_blank_lines_ignored(self):
        path = self.write([json.dumps(valid_task()), "", "not json", "[1, 2]"])
        tasks, problems = taskfmt.check_lines(path)
        self.assertEqual(len(tasks), 1)
        self.assertEqual([(p.ref, p.field) for p in problems],
                         [("line 3", "line"), ("line 4", "line")])

    def test_empty_file_has_no_tasks(self):
        path = self.write([""])
        tasks, problems = taskfmt.check_lines(path)
        self.assertEqual(tasks, [])
        self.assertEqual([p.reason for p in problems], ["no tasks"])

    def test_problems_come_back_in_file_order(self):
        good = json.dumps(valid_task(id="a"))
        bad = json.dumps(valid_task(id="b", prompt=""))
        path = self.write([good, bad, "junk", good])
        _, problems = taskfmt.check_lines(path)
        self.assertEqual([(p.ref, p.field) for p in problems],
                         [("b", "prompt"), ("line 3", "line"), ("a", "id")])

    def test_each_task_keeps_its_source_line(self):
        path = self.write(["", json.dumps(valid_task(id="x"))])
        tasks, _ = taskfmt.check_lines(path)
        self.assertEqual(tasks[0]["_line"], 2)

    def test_missing_file_raises_os_error(self):
        with self.assertRaises(OSError):
            taskfmt.check_lines(self.dir / "absent.jsonl")

    def test_write_tasks_strips_line_marker_and_keeps_unicode(self):
        path = self.dir / "out.jsonl"
        taskfmt.write_tasks(path, [dict(valid_task(prompt="café"), _line=3)])
        text = path.read_text(encoding="utf-8")
        self.assertIn("café", text)
        self.assertNotIn("_line", text)
        self.assertEqual(json.loads(text.splitlines()[0])["id"], "demo-1")
        self.assertEqual(len(text.splitlines()), 1)


class CheckCliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_check(self, lines):
        path = self.dir / "tasks.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return subprocess.run([sys.executable, str(ENTRY), "check", str(path)],
                              capture_output=True, text=True)

    def test_entry_point_is_an_executable_script(self):
        self.assertTrue(os.access(ENTRY, os.X_OK))

    def test_clean_file_prints_ok_and_exits_0(self):
        result = self.run_check([json.dumps(valid_task(id="a")), json.dumps(valid_task(id="b"))])
        self.assertEqual((result.returncode, result.stdout), (0, "OK: 2 tasks\n"))

    def test_broken_file_is_reported_field_by_field(self):
        lines = [
            json.dumps(valid_task(id="a")),
            "",
            json.dumps({k: v for k, v in valid_task(id="b").items() if k != "prompt"}),
            "{not json",
            json.dumps(valid_task(id="c", env={"setup": "x", "image": "i", "workdir": "/w"})),
            json.dumps(valid_task(id="d", test_cmd="pytest -q")),
            json.dumps(valid_task(id="a")),
        ]
        result = self.run_check(lines)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.splitlines(), [
            "FAIL: b: prompt: missing",
            "FAIL: line 4: line: not a JSON object",
            "FAIL: c: env: must have exactly one form: image and workdir, or setup",
            "FAIL: d: test_cmd: must be a string containing {tests}",
            "FAIL: a: id: duplicate id, first used at line 1",
            "5 problems in 6 lines",
        ])

    def test_file_without_tasks_prints_no_tasks_and_exits_1(self):
        result = self.run_check([""])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "FAIL: no tasks\n1 problems in 0 lines\n")

    def test_file_with_only_non_object_lines_lists_line_problems_then_no_tasks(self):
        result = self.run_check(["not json", "[1, 2]"])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.splitlines(), [
            "FAIL: line 1: line: not a JSON object",
            "FAIL: line 2: line: not a JSON object",
            "FAIL: no tasks",
            "3 problems in 2 lines",
        ])

    def test_missing_file_exits_2_with_error(self):
        missing = self.dir / "absent.jsonl"
        result = subprocess.run([sys.executable, str(ENTRY), "check", str(missing)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stdout.startswith("error: "), result.stdout)
        self.assertIn("absent.jsonl", result.stdout)

    def test_invalid_utf8_file_exits_2_with_error(self):
        path = self.dir / "bad.jsonl"
        path.write_bytes(b'{"id": "\xff\xfe"}\n')
        result = subprocess.run([sys.executable, str(ENTRY), "check", str(path)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stdout.startswith("error: "), result.stdout)
        self.assertIn("bad.jsonl", result.stdout)

    def test_directory_given_as_file_exits_2_with_error(self):
        result = subprocess.run([sys.executable, str(ENTRY), "check", str(self.dir)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stdout.startswith("error: "), result.stdout)
        self.assertIn(str(self.dir), result.stdout)


if __name__ == "__main__":
    unittest.main()
