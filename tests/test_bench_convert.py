"""Tests for the adapter registry, the jsonl adapter and the adapters and convert commands."""
import contextlib
import io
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

from adapters import _common  # noqa: E402
from bench import cli, registry, taskfmt  # noqa: E402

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


def run_cli(argv, adapters_dir=None):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(argv, adapters_dir=adapters_dir)
    return code, out.getvalue().splitlines()


def fake_adapter(name, body, description="test adapter", extra=""):
    """Source of a test adapter module: a valid TASK constant plus the given convert body."""
    return (f"NAME = {name!r}\nDESCRIPTION = {description!r}\n{extra}"
            f"TASK = {valid_task()!r}\n{body}")


CONVERT_TASK = """
def convert(path, options):
    return {"tasks": [dict(TASK)], "skipped": [], "problems": []}
"""


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.adapters = self.dir / "adapters"
        self.adapters.mkdir()

    def write(self, path, text):
        path.write_text(text, encoding="utf-8")
        return path

    def add_adapter(self, filename, source):
        return self.write(self.adapters / filename, source)

    def write_jsonl(self, name, objects_or_lines):
        lines = [o if isinstance(o, str) else json.dumps(o, ensure_ascii=False)
                 for o in objects_or_lines]
        return self.write(self.dir / name, "\n".join(lines) + "\n")


class RegistryTests(TempDirTestCase):
    def test_adapters_are_listed_in_sorted_order_and_helpers_are_skipped(self):
        self.add_adapter("zz_last.py", fake_adapter("zeta", CONVERT_TASK))
        self.add_adapter("aa_first.py", fake_adapter("alpha", CONVERT_TASK))
        self.add_adapter("_helper.py", "raise RuntimeError('helpers are never imported')\n")
        adapters, broken = registry.discover(self.adapters)
        self.assertEqual([a.name for a in adapters], ["alpha", "zeta"])
        self.assertEqual(broken, [])

    def test_module_without_convert_is_broken(self):
        self.add_adapter("nobody.py", "NAME = 'nobody'\nDESCRIPTION = 'x'\n")
        adapters, broken = registry.discover(self.adapters)
        self.assertEqual(adapters, [])
        self.assertEqual(broken, [registry.Broken("nobody.py", "no convert")])

    def test_module_without_name_is_broken(self):
        self.add_adapter("anon.py", "DESCRIPTION = 'x'\ndef convert(p, o):\n    return {}\n")
        _, broken = registry.discover(self.adapters)
        self.assertEqual(broken, [registry.Broken("anon.py", "no NAME")])

    def test_module_without_description_is_broken(self):
        self.add_adapter("quiet.py", "NAME = 'quiet'\ndef convert(p, o):\n    return {}\n")
        _, broken = registry.discover(self.adapters)
        self.assertEqual(broken, [registry.Broken("quiet.py", "no DESCRIPTION")])

    def test_import_error_is_broken_and_the_others_still_load(self):
        self.add_adapter("boom.py", "raise ImportError('missing dependency')\n")
        self.add_adapter("good.py", fake_adapter("good", CONVERT_TASK))
        adapters, broken = registry.discover(self.adapters)
        self.assertEqual([a.name for a in adapters], ["good"])
        self.assertEqual(len(broken), 1)
        self.assertEqual(broken[0].file, "boom.py")
        self.assertIn("import failed: ImportError: missing dependency", broken[0].reason)

    def test_duplicate_name_is_broken_on_the_later_file(self):
        self.add_adapter("a_first.py", fake_adapter("same", CONVERT_TASK))
        self.add_adapter("b_second.py", fake_adapter("same", CONVERT_TASK))
        adapters, broken = registry.discover(self.adapters)
        self.assertEqual([(a.name, a.file) for a in adapters], [("same", "a_first.py")])
        self.assertEqual(broken[0].file, "b_second.py")
        self.assertIn("duplicate NAME same", broken[0].reason)

    def test_problem_prefix_defaults_to_incomplete(self):
        self.add_adapter("plain.py", fake_adapter("plain", CONVERT_TASK))
        adapters, _ = registry.discover(self.adapters)
        self.assertEqual(adapters[0].problem_prefix, "INCOMPLETE")

    def test_missing_folder_has_no_adapters(self):
        self.assertEqual(registry.discover(self.dir / "absent"), ([], []))

    def test_shipped_folder_lists_jsonl_without_broken_modules(self):
        adapters, broken = registry.discover()
        self.assertIn("jsonl", [a.name for a in adapters])
        self.assertEqual(broken, [])


class LoadInstancesTests(TempDirTestCase):
    def test_jsonl_lines_keep_line_numbers_and_skip_blank_lines(self):
        path = self.write_jsonl("in.jsonl", [valid_task(id="a"), "", "nope", "[1]"])
        entries = _common.load_instances(path)
        self.assertEqual([(e.pos, e.line, e.ref) for e in entries],
                         [(1, True, "line 1"), (3, True, "line 3"), (4, True, "line 4")])
        self.assertIsNone(entries[1].obj)
        self.assertIsNone(entries[2].obj)

    def test_json_array_is_detected_after_leading_whitespace(self):
        path = self.write(self.dir / "in.json", "\n  [" + json.dumps(valid_task()) + ", 7]")
        entries = _common.load_instances(path)
        self.assertEqual([(e.pos, e.line, e.ref) for e in entries],
                         [(1, False, "task 1"), (2, False, "task 2")])
        self.assertEqual(entries[0].obj["id"], "demo-1")
        self.assertIsNone(entries[1].obj)

    def test_unparseable_array_is_an_input_error(self):
        path = self.write(self.dir / "bad.json", "[{\"id\": ")
        with self.assertRaises(_common.InputError) as ctx:
            _common.load_instances(path)
        self.assertIn("invalid JSON array", str(ctx.exception))

    def test_missing_file_is_an_input_error(self):
        with self.assertRaises(_common.InputError):
            _common.load_instances(self.dir / "absent.jsonl")

    def test_env_map_must_be_a_json_object(self):
        path = self.write(self.dir / "env.json", "[1, 2]")
        with self.assertRaises(_common.InputError):
            _common.load_env_map(path)
        bad = self.write(self.dir / "broken.json", "{")
        with self.assertRaises(_common.InputError):
            _common.load_env_map(bad)

    def test_env_map_object_is_loaded_as_dict(self):
        path = self.write(self.dir / "env.json", '{"acme/widgets": {"test_cmd": "x {tests}"}}')
        self.assertEqual(_common.load_env_map(path), {"acme/widgets": {"test_cmd": "x {tests}"}})


class JsonlAdapterCliTests(TempDirTestCase):
    def test_clean_task_file_passes_through_unchanged(self):
        source = self.write_jsonl("in.jsonl", [valid_task(id="a"), valid_task(id="b")])
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "jsonl", "--input", str(source),
                               "--output", str(output)], adapters_dir=None)
        self.assertEqual((code, lines), (0, ["Converted 2 tasks"]))
        self.assertEqual(output.read_text(encoding="utf-8"), source.read_text(encoding="utf-8"))

    def test_jsonl_pass_through_reports_problems(self):
        broken = valid_task(id="demo-2")
        del broken["prompt"]
        source = self.write_jsonl("in.jsonl", [valid_task(id="demo-1"), "not json", broken])
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "jsonl", "--input", str(source),
                               "--output", str(output)])
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "FAIL: line 2: line: not a JSON object",
            "FAIL: demo-2: prompt: missing",
            "Converted 2 tasks",
        ])
        written = [json.loads(row) for row in output.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(written, [valid_task(id="demo-1"), broken])
        self.assertNotIn("_line", written[0])

    def test_duplicate_ids_in_a_jsonl_file_are_reported_on_field_id(self):
        source = self.write_jsonl("in.jsonl", [valid_task(id="same"), valid_task(id="same")])
        code, lines = run_cli(["convert", "--adapter", "jsonl", "--input", str(source),
                               "--output", str(self.dir / "out.jsonl")])
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["FAIL: same: id: duplicate id, first used at line 1",
                                 "Converted 2 tasks"])

    def test_json_array_input_is_read_and_non_objects_are_reported_by_position(self):
        source = self.write(self.dir / "in.json",
                            json.dumps([valid_task(id="a"), 5, valid_task(id="b")]))
        code, lines = run_cli(["convert", "--adapter", "jsonl", "--input", str(source),
                               "--output", str(self.dir / "out.jsonl")])
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["FAIL: task 2: line: not a JSON object", "Converted 2 tasks"])

    def test_input_without_tasks_writes_empty_output_and_exits_0(self):
        source = self.write(self.dir / "empty.jsonl", "\n\n")
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "jsonl", "--input", str(source),
                               "--output", str(output)])
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["Converted 0 tasks"])
        self.assertEqual(output.read_text(encoding="utf-8"), "")

    def test_missing_input_exits_2_and_writes_nothing(self):
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "jsonl", "--input",
                               str(self.dir / "absent.jsonl"), "--output", str(output)])
        self.assertEqual(code, 2)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("error: "), lines)
        self.assertIn("absent.jsonl", lines[0])
        self.assertFalse(output.exists())

    def test_unreadable_env_map_exits_2_and_writes_nothing(self):
        source = self.write_jsonl("in.jsonl", [valid_task(id="a")])
        env_map = self.write(self.dir / "env.json", "[1, 2]")
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "jsonl", "--input", str(source),
                               "--output", str(output), "--env-map", str(env_map)])
        self.assertEqual(code, 2)
        self.assertTrue(lines[0].startswith("error: "), lines)
        self.assertFalse(output.exists())

    def test_env_map_that_is_missing_exits_2_and_writes_nothing(self):
        source = self.write_jsonl("in.jsonl", [valid_task(id="a")])
        output = self.dir / "out.jsonl"
        code, _ = run_cli(["convert", "--adapter", "jsonl", "--input", str(source),
                           "--output", str(output),
                           "--env-map", str(self.dir / "absent.json")])
        self.assertEqual(code, 2)
        self.assertFalse(output.exists())

    def test_unknown_adapter_is_refused_and_lists_known_names(self):
        source = self.write_jsonl("in.jsonl", [valid_task(id="a")])
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "nope", "--input", str(source),
                               "--output", str(output)])
        self.assertEqual(code, 2)
        self.assertEqual(len(lines), 1)
        self.assertIn("unknown adapter: nope", lines[0])
        self.assertIn("jsonl", lines[0])
        self.assertFalse(output.exists())

    def test_broken_adapter_cannot_be_selected(self):
        self.add_adapter("nobody.py", "NAME = 'nobody'\nDESCRIPTION = 'x'\n")
        source = self.write_jsonl("in.jsonl", [valid_task(id="a")])
        code, lines = run_cli(["convert", "--adapter", "nobody", "--input", str(source),
                               "--output", str(self.dir / "out.jsonl")], adapters_dir=self.adapters)
        self.assertEqual(code, 2)
        self.assertIn("unknown adapter: nobody", lines[0])


class AdapterCommandTests(TempDirTestCase):
    def test_adapters_lists_working_then_broken_modules_and_exits_0(self):
        self.add_adapter("good.py", fake_adapter("good", CONVERT_TASK, description="works"))
        self.add_adapter("nobody.py", "NAME = 'nobody'\nDESCRIPTION = 'x'\n")
        self.add_adapter("boom.py", "raise ImportError('missing dependency')\n")
        code, lines = run_cli(["adapters"], adapters_dir=self.adapters)
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "good  works")
        self.assertIn("boom.py: broken: import failed: ImportError: missing dependency", lines)
        self.assertIn("nobody.py: broken: no convert", lines)
        self.assertEqual(len(lines), 3)

    def test_new_adapter_is_listed_and_used_by_convert(self):
        self.add_adapter("fake.py", fake_adapter("fake", CONVERT_TASK, description="a new format"))
        code, lines = run_cli(["adapters"], adapters_dir=self.adapters)
        self.assertEqual((code, lines), (0, ["fake  a new format"]))

        source = self.write(self.dir / "in.dat", "ignored by the fake adapter\n")
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "fake", "--input", str(source),
                               "--output", str(output)], adapters_dir=self.adapters)
        self.assertEqual((code, lines), (0, ["Converted 1 tasks"]))
        self.assertEqual(json.loads(output.read_text(encoding="utf-8")), valid_task())

    def test_counted_skip_prints_skipped_and_exits_1(self):
        body = """
def convert(path, options):
    return {"tasks": [], "skipped": [{"ref": "x1", "reason": "bad", "counts": True}]}
"""
        self.add_adapter("skips.py", fake_adapter("skips", body))
        code, lines = run_cli(["convert", "--adapter", "skips", "--input", __file__,
                               "--output", str(self.dir / "out.jsonl")], adapters_dir=self.adapters)
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["SKIPPED: x1: bad", "Converted 0 tasks (1 skipped)"])

    def test_uncounted_skip_is_listed_but_does_not_fail(self):
        body = """
def convert(path, options):
    return {"tasks": [dict(TASK)], "skipped": [
        {"ref": "x1", "reason": "processed is false", "counts": False}]}
"""
        self.add_adapter("skips.py", fake_adapter("skips", body))
        code, lines = run_cli(["convert", "--adapter", "skips", "--input", __file__,
                               "--output", str(self.dir / "out.jsonl")], adapters_dir=self.adapters)
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["SKIPPED: x1: processed is false",
                                 "Converted 1 tasks (1 skipped)"])

    def test_incomplete_task_uses_the_adapter_prefix_and_exits_1(self):
        body = """
def convert(path, options):
    return {"tasks": [dict(TASK, test_cmd="pytest -q")], "skipped": []}
"""
        self.add_adapter("partial.py", fake_adapter("partial", body))
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "partial", "--input", __file__,
                               "--output", str(output)], adapters_dir=self.adapters)
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "INCOMPLETE: demo-1: test_cmd: must be a string containing {tests}",
            "Converted 1 tasks",
        ])
        self.assertTrue(output.exists())

    def test_duplicate_ids_from_an_adapter_are_reported_on_field_id(self):
        body = """
def convert(path, options):
    return {"tasks": [dict(TASK), dict(TASK)], "skipped": []}
"""
        self.add_adapter("dups.py", fake_adapter("dups", body))
        code, lines = run_cli(["convert", "--adapter", "dups", "--input", __file__,
                               "--output", str(self.dir / "out.jsonl")], adapters_dir=self.adapters)
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["INCOMPLETE: demo-1: id: duplicate id, first used at task 1",
                                 "Converted 2 tasks"])

    def test_adapter_problems_and_task_problems_are_sorted_by_position(self):
        body = """
from bench.taskfmt import Problem
def convert(path, options):
    late = dict(TASK, id="late")
    del late["prompt"]
    late["_line"] = 3
    early = dict(TASK, id="early")
    del early["repo"]
    early["_line"] = 1
    return {"tasks": [late, early], "skipped": [],
            "problems": [Problem(9, "line 9", "line", "adapter says so")]}
"""
        self.add_adapter("ordered.py", fake_adapter("ordered", body))
        code, lines = run_cli(["convert", "--adapter", "ordered", "--input", __file__,
                               "--output", str(self.dir / "out.jsonl")], adapters_dir=self.adapters)
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "INCOMPLETE: early: repo: missing",
            "INCOMPLETE: late: prompt: missing",
            "INCOMPLETE: line 9: line: adapter says so",
            "Converted 2 tasks",
        ])

    def test_options_carry_env_map_dataset_test_cmd_and_workdir(self):
        body = """
import json
def convert(path, options):
    task = dict(TASK, prompt=json.dumps(options, sort_keys=True))
    return {"tasks": [task], "skipped": []}
"""
        self.add_adapter("echo.py", fake_adapter("echo", body))
        env_map = self.write(self.dir / "env.json", '{"acme/widgets": {"test_cmd": "x {tests}"}}')
        output = self.dir / "out.jsonl"
        code, _ = run_cli(["convert", "--adapter", "echo", "--input", __file__,
                           "--output", str(output), "--env-map", str(env_map),
                           "--dataset", "mine", "--test-cmd", "pytest {tests}",
                           "--workdir", "/src"], adapters_dir=self.adapters)
        self.assertEqual(code, 0)
        got = json.loads(json.loads(output.read_text(encoding="utf-8"))["prompt"])
        self.assertEqual(got, {"dataset": "mine", "env_map": {"acme/widgets": {"test_cmd": "x {tests}"}},
                               "test_cmd": "pytest {tests}", "workdir": "/src"})

    def test_options_default_to_empty_env_map_and_none(self):
        body = """
import json
def convert(path, options):
    return {"tasks": [dict(TASK, prompt=json.dumps(options, sort_keys=True))], "skipped": []}
"""
        self.add_adapter("echo.py", fake_adapter("echo", body))
        output = self.dir / "out.jsonl"
        run_cli(["convert", "--adapter", "echo", "--input", __file__, "--output", str(output)],
                adapters_dir=self.adapters)
        got = json.loads(json.loads(output.read_text(encoding="utf-8"))["prompt"])
        self.assertEqual(got, {"dataset": None, "env_map": {}, "test_cmd": None, "workdir": None})


class ConvertExitAndOrderingTests(TempDirTestCase):
    def convert_with(self, name, body, input_name="in.dat", extra_args=()):
        self.add_adapter(f"{name}.py", fake_adapter(name, body))
        source = self.write(self.dir / input_name, "ignored by the fake adapter\n")
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", name, "--input", str(source),
                               "--output", str(output), *extra_args],
                              adapters_dir=self.adapters)
        return code, lines, output

    def test_counted_skip_beside_a_valid_task_and_no_problems_exits_1(self):
        body = """
def convert(path, options):
    return {"tasks": [dict(TASK)], "skipped": [
        {"ref": "x1", "reason": "bad", "counts": True}]}
"""
        code, lines, _ = self.convert_with("counted", body)
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["SKIPPED: x1: bad", "Converted 1 tasks (1 skipped)"])

    def test_skip_without_counts_key_counts_by_default_and_exits_1(self):
        body = """
def convert(path, options):
    return {"tasks": [dict(TASK)], "skipped": [{"ref": "x1", "reason": "bad"}]}
"""
        code, lines, _ = self.convert_with("default_counts", body)
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["SKIPPED: x1: bad", "Converted 1 tasks (1 skipped)"])

    def test_zero_tasks_with_only_uncounted_skips_exits_0_and_writes_empty_output(self):
        body = """
def convert(path, options):
    return {"tasks": [], "skipped": [
        {"ref": "x1", "reason": "processed is false", "counts": False}]}
"""
        code, lines, output = self.convert_with("none_kept", body)
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["SKIPPED: x1: processed is false",
                                 "Converted 0 tasks (1 skipped)"])
        self.assertEqual(output.read_text(encoding="utf-8"), "")

    def test_problems_at_one_position_follow_story_one_table_order(self):
        body = """
from bench.taskfmt import Problem
def convert(path, options):
    task = dict(TASK, id="one")
    del task["prompt"]
    task["_line"] = 2
    return {"tasks": [task], "skipped": [], "problems": [
        Problem(2, "line 2", "test_cmd", "adapter test_cmd problem"),
        Problem(2, "line 2", "repo", "adapter repo problem")]}
"""
        code, lines, _ = self.convert_with("tie", body)
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "INCOMPLETE: line 2: repo: adapter repo problem",
            "INCOMPLETE: one: prompt: missing",
            "INCOMPLETE: line 2: test_cmd: adapter test_cmd problem",
            "Converted 1 tasks",
        ])

    def test_file_level_problem_without_position_sorts_before_positioned_problems(self):
        body = """
from bench.taskfmt import Problem
def convert(path, options):
    return {"tasks": [dict(TASK, test_cmd="pytest -q")], "skipped": [], "problems": [
        Problem(None, "in.dat", None, "bad header")]}
"""
        code, lines, _ = self.convert_with("filelevel", body)
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "INCOMPLETE: in.dat: bad header",
            "INCOMPLETE: demo-1: test_cmd: must be a string containing {tests}",
            "Converted 1 tasks",
        ])

    def test_problem_without_ref_renders_reason_only(self):
        body = """
from bench.taskfmt import Problem
def convert(path, options):
    return {"tasks": [dict(TASK)], "skipped": [], "problems": [
        Problem(None, None, "repo", "whole file is wrong")]}
"""
        code, lines, _ = self.convert_with("noref", body)
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], "INCOMPLETE: whole file is wrong")

    def test_problem_without_field_renders_ref_and_reason(self):
        body = """
from bench.taskfmt import Problem
def convert(path, options):
    return {"tasks": [dict(TASK)], "skipped": [], "problems": [
        Problem(3, "demo-1", None, "the whole task is broken")]}
"""
        code, lines, _ = self.convert_with("nofield", body)
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], "INCOMPLETE: demo-1: the whole task is broken")

    def test_unwritable_output_exits_2_with_error(self):
        source = self.write_jsonl("in.jsonl", [valid_task(id="a")])
        output = self.dir / "missing-dir" / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "jsonl", "--input", str(source),
                               "--output", str(output)])
        self.assertEqual(code, 2)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("error: "), lines)
        self.assertFalse(output.exists())

    def test_non_utf8_input_exits_2_with_error_and_writes_nothing(self):
        source = self.dir / "in.jsonl"
        source.write_bytes(b'{"id": "\xff"}\n')
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "jsonl", "--input", str(source),
                               "--output", str(output)])
        self.assertEqual(code, 2)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("error: "), lines)
        self.assertFalse(output.exists())

    def test_non_utf8_env_map_exits_2_with_error_and_writes_nothing(self):
        source = self.write_jsonl("in.jsonl", [valid_task(id="a")])
        env_map = self.dir / "env.json"
        env_map.write_bytes(b'{"acme/\xff": {}}')
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "jsonl", "--input", str(source),
                               "--output", str(output), "--env-map", str(env_map)])
        self.assertEqual(code, 2)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("error: "), lines)
        self.assertFalse(output.exists())

    def test_json_array_refs_use_original_positions_when_non_objects_are_dropped(self):
        broken = valid_task()
        del broken["id"]
        del broken["prompt"]
        source = self.write(self.dir / "in.json",
                            json.dumps([valid_task(id="a"), 5, broken]))
        code, lines = run_cli(["convert", "--adapter", "jsonl", "--input", str(source),
                               "--output", str(self.dir / "out.jsonl")])
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "FAIL: task 2: line: not a JSON object",
            "FAIL: task 3: id: missing",
            "FAIL: task 3: prompt: missing",
            "Converted 2 tasks",
        ])

    def test_jsonl_refs_stay_line_numbers_when_a_blank_line_is_skipped(self):
        broken = valid_task()
        del broken["id"]
        source = self.write(self.dir / "in.jsonl",
                            "\n" + json.dumps(valid_task(id="a")) + "\n"
                            + json.dumps(broken) + "\n")
        code, lines = run_cli(["convert", "--adapter", "jsonl", "--input", str(source),
                               "--output", str(self.dir / "out.jsonl")])
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], "FAIL: line 3: id: missing")


class RegistryOrderingTests(TempDirTestCase):
    def test_blank_name_and_blank_description_are_broken(self):
        self.add_adapter("blank_name.py",
                         "NAME = '   '\nDESCRIPTION = 'x'\ndef convert(p, o):\n    return {}\n")
        self.add_adapter("blank_desc.py",
                         "NAME = 'blank'\nDESCRIPTION = ''\ndef convert(p, o):\n    return {}\n")
        adapters, broken = registry.discover(self.adapters)
        self.assertEqual(adapters, [])
        self.assertEqual(broken, [registry.Broken("blank_desc.py", "no DESCRIPTION"),
                                  registry.Broken("blank_name.py", "no NAME")])

    def test_several_broken_modules_are_listed_in_file_order(self):
        self.add_adapter("e_ok.py", fake_adapter("ok", CONVERT_TASK))
        self.add_adapter("d_anon.py", "DESCRIPTION = 'x'\ndef convert(p, o):\n    return {}\n")
        self.add_adapter("c_quiet.py", "NAME = 'quiet'\ndef convert(p, o):\n    return {}\n")
        self.add_adapter("b_boom.py", "raise ImportError('x')\n")
        self.add_adapter("a_nobody.py", "NAME = 'nobody'\nDESCRIPTION = 'x'\n")
        adapters, broken = registry.discover(self.adapters)
        self.assertEqual([a.name for a in adapters], ["ok"])
        self.assertEqual(broken, [
            registry.Broken("a_nobody.py", "no convert"),
            registry.Broken("b_boom.py", "import failed: ImportError: x"),
            registry.Broken("c_quiet.py", "no DESCRIPTION"),
            registry.Broken("d_anon.py", "no NAME"),
        ])


class EntryPointTests(unittest.TestCase):
    def test_adapters_command_lists_jsonl_from_the_shipped_folder(self):
        result = subprocess.run([sys.executable, str(ENTRY), "adapters"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("jsonl  ", result.stdout)

    def test_convert_end_to_end_with_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "in.jsonl"
            source.write_text(json.dumps(valid_task(id="a")) + "\n", encoding="utf-8")
            output = Path(tmp) / "out.jsonl"
            result = subprocess.run([sys.executable, str(ENTRY), "convert", "--adapter", "jsonl",
                                     "--input", str(source), "--output", str(output)],
                                    capture_output=True, text=True)
            self.assertEqual((result.returncode, result.stdout), (0, "Converted 1 tasks\n"))
            self.assertTrue(os.path.exists(output))


if __name__ == "__main__":
    unittest.main()
