"""Tests for the swebench adapter and the shared env resolution in adapters/_common.py (T3, Story 3)."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
sys.path.insert(0, str(BENCH_SCRIPTS))

from adapters import _common  # noqa: E402
from bench import cli, registry, taskfmt  # noqa: E402

PATCH = "--- a/tests/test_x.py\n+++ b/tests/test_x.py\n@@ -1 +1 @@\n-old\n+new\n"


def instance(**overrides):
    """A complete SWE-bench instance with its test lists as real lists."""
    item = {
        "instance_id": "acme__widgets-1",
        "repo": "acme/widgets",
        "base_commit": "abc123",
        "problem_statement": "Counting widgets is wrong.",
        "patch": PATCH,
        "test_patch": PATCH,
        "FAIL_TO_PASS": ["tests/test_x.py::test_count"],
        "PASS_TO_PASS": ["tests/test_x.py::test_other"],
        "version": "1.2",
    }
    item.update(overrides)
    return item


def as_export(item):
    """The shape of a SWE-bench export: test lists are JSON-encoded strings."""
    row = dict(item)
    for key in ("FAIL_TO_PASS", "PASS_TO_PASS"):
        if isinstance(row.get(key), list):
            row[key] = json.dumps(row[key])
    return row


def run_cli(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(argv)
    return code, out.getvalue().splitlines()


class SwebenchTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def write_jsonl(self, name, objects_or_lines):
        lines = [o if isinstance(o, str) else json.dumps(o, ensure_ascii=False)
                 for o in objects_or_lines]
        path = self.dir / name
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def write_env_map(self, entries):
        path = self.dir / "env.json"
        path.write_text(json.dumps(entries), encoding="utf-8")
        return path

    def convert(self, rows, env_map=None, extra=()):
        source = self.write_jsonl("in.jsonl", rows)
        output = self.dir / "out.jsonl"
        argv = ["convert", "--adapter", "swebench", "--input", str(source),
                "--output", str(output), *extra]
        if env_map is not None:
            argv += ["--env-map", str(self.write_env_map(env_map))]
        code, lines = run_cli(argv)
        tasks = []
        if output.exists():
            tasks = [json.loads(row) for row in output.read_text(encoding="utf-8").splitlines()]
        return code, lines, tasks, output

    def test_swebench_adapter_is_registered_with_a_one_line_description(self):
        adapters, broken = registry.discover()
        found = registry.find(adapters, "swebench")
        self.assertIsNotNone(found)
        self.assertEqual(broken, [])
        self.assertTrue(found.description.strip())
        self.assertNotIn("\n", found.description)


class SwebenchConvertTests(SwebenchTests):
    def test_swebench_export_with_string_lists_converts_and_passes_check(self):
        env_map = {"acme/widgets": {"env": {"setup": "pip install -e ."},
                                    "test_cmd": "python -m pytest -q {tests}"}}
        code, lines, tasks, _ = self.convert(
            [as_export(instance()), as_export(instance(instance_id="acme__widgets-2"))],
            env_map=env_map)
        self.assertEqual((code, lines), (0, ["Converted 2 tasks"]))
        self.assertEqual(taskfmt.check_tasks([dict(t) for t in tasks]), [])
        first = tasks[0]
        self.assertEqual(first["schema"], taskfmt.SCHEMA)
        self.assertEqual(first["id"], "acme__widgets-1")
        self.assertEqual(first["source"], {"adapter": "swebench", "dataset": "swebench"})
        self.assertEqual(first["repo"], "https://github.com/acme/widgets.git")
        self.assertEqual(first["base_commit"], "abc123")
        self.assertEqual(first["prompt"], "Counting widgets is wrong.")
        self.assertEqual(first["prompt_kind"], "issue")
        self.assertEqual(first["hidden_tests"], PATCH)
        self.assertEqual(first["reference_patch"], PATCH)
        self.assertEqual(first["fail_to_pass"], ["tests/test_x.py::test_count"])
        self.assertEqual(first["pass_to_pass"], ["tests/test_x.py::test_other"])
        self.assertEqual(first["env"], {"setup": "pip install -e ."})
        self.assertEqual(first["test_cmd"], "python -m pytest -q {tests}")
        self.assertNotIn("_line", first)
        self.assertNotIn("_task", first)

    def test_list_and_string_test_fields_convert_to_the_same_task(self):
        env_map = {"acme/widgets": {"env": {"setup": "make"}, "test_cmd": "t {tests}"}}
        _, _, from_strings, _ = self.convert([as_export(instance())], env_map=env_map)
        _, _, from_lists, _ = self.convert([instance()], env_map=env_map)
        self.assertEqual(from_strings, from_lists)

    def test_dataset_flag_and_optional_fields_are_carried_when_present(self):
        env_map = {"acme/widgets": {"env": {"setup": "make"}, "test_cmd": "t {tests}"}}
        row = instance(repo_language="Python", created_at="2024-01-02T03:04:05Z")
        _, _, tasks, _ = self.convert([row], env_map=env_map, extra=("--dataset", "mine"))
        self.assertEqual(tasks[0]["source"], {"adapter": "swebench", "dataset": "mine"})
        self.assertEqual(tasks[0]["language"], "Python")
        self.assertEqual(tasks[0]["created_at"], "2024-01-02T03:04:05Z")

    def test_unmapped_instance_is_written_and_incomplete_on_env_and_test_cmd(self):
        code, lines, tasks, _ = self.convert([as_export(instance(instance_id="sw-1"))])
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "INCOMPLETE: sw-1: env: missing",
            "INCOMPLETE: sw-1: test_cmd: missing",
            "Converted 1 tasks",
        ])
        self.assertNotIn("env", tasks[0])
        self.assertNotIn("test_cmd", tasks[0])

    def test_flags_fill_test_cmd_and_setup_only_when_the_map_is_silent(self):
        env_map = {"acme/widgets": {"env": {"setup": "make"}}}
        code, lines, tasks, _ = self.convert(
            [instance(instance_id="sw-1")], env_map=env_map,
            extra=("--test-cmd", "pytest {tests}"))
        self.assertEqual((code, lines), (0, ["Converted 1 tasks"]))
        self.assertEqual(tasks[0]["test_cmd"], "pytest {tests}")
        self.assertEqual(tasks[0]["env"], {"setup": "make"})

    def test_map_test_cmd_beats_the_flag(self):
        env_map = {"acme/widgets": {"env": {"setup": "make"}, "test_cmd": "map {tests}"}}
        _, _, tasks, _ = self.convert([instance()], env_map=env_map,
                                      extra=("--test-cmd", "flag {tests}"))
        self.assertEqual(tasks[0]["test_cmd"], "map {tests}")

    def test_versioned_env_map_key_wins_over_the_repo_key(self):
        env_map = {
            "acme/widgets": {"env": {"setup": "make"}, "test_cmd": "plain {tests}"},
            "acme/widgets@1.2": {"env": {"setup": "make"}, "test_cmd": "versioned {tests}"},
        }
        rows = [instance(instance_id="v12", version="1.2"),
                instance(instance_id="v20", version="2.0")]
        code, lines, tasks, _ = self.convert(rows, env_map=env_map)
        self.assertEqual((code, lines), (0, ["Converted 2 tasks"]))
        by_id = {task["id"]: task for task in tasks}
        self.assertEqual(by_id["v12"]["test_cmd"], "versioned {tests}")
        self.assertEqual(by_id["v20"]["test_cmd"], "plain {tests}")

    def test_instance_image_replaces_the_map_image_and_keeps_the_map_workdir(self):
        env_map = {"acme/widgets": {"env": {"image": "map/img:1", "workdir": "/app"},
                                    "test_cmd": "t {tests}"}}
        row = instance(image_name="inst/img:2")
        _, _, tasks, _ = self.convert([row], env_map=env_map, extra=("--workdir", "/src"))
        self.assertEqual(tasks[0]["env"], {"image": "inst/img:2", "workdir": "/app"})

    def test_docker_image_key_is_used_when_image_name_is_absent(self):
        row = instance(docker_image="inst/docker:3")
        code, _, tasks, _ = self.convert([row], extra=("--test-cmd", "t {tests}"))
        self.assertEqual(code, 0)
        self.assertEqual(tasks[0]["env"], {"image": "inst/docker:3", "workdir": "/testbed"})

    def test_instance_image_without_map_workdir_uses_flag_then_testbed(self):
        env_map = {"acme/widgets": {"test_cmd": "t {tests}"}}
        row = instance(image_name="inst/img:2")
        _, _, with_flag, _ = self.convert([row], env_map=env_map, extra=("--workdir", "/src"))
        self.assertEqual(with_flag[0]["env"], {"image": "inst/img:2", "workdir": "/src"})
        _, _, default, _ = self.convert([row], env_map=env_map)
        self.assertEqual(default[0]["env"], {"image": "inst/img:2", "workdir": "/testbed"})

    def test_map_image_is_used_when_the_instance_has_none(self):
        env_map = {"acme/widgets": {"env": {"image": "map/img:1"}, "test_cmd": "t {tests}"}}
        _, _, tasks, _ = self.convert([instance()], env_map=env_map)
        self.assertEqual(tasks[0]["env"], {"image": "map/img:1", "workdir": "/testbed"})

    def test_setup_from_the_map_is_not_used_when_an_image_is_found(self):
        env_map = {"acme/widgets": {"env": {"setup": "make", "image": "map/img:1"},
                                    "test_cmd": "t {tests}"}}
        row = instance(image_name="inst/img:2")
        _, _, tasks, _ = self.convert([row], env_map=env_map)
        self.assertEqual(tasks[0]["env"], {"image": "inst/img:2", "workdir": "/testbed"})

    def test_bad_instances_are_skipped_with_reasons_and_the_rest_written(self):
        missing = as_export(instance(instance_id="bad-1"))
        del missing["base_commit"]
        bad_list = as_export(instance(instance_id="bad-2"))
        bad_list["FAIL_TO_PASS"] = "not json"
        env_map = {"acme/widgets": {"env": {"setup": "make"}, "test_cmd": "t {tests}"}}
        code, lines, tasks, _ = self.convert(
            [as_export(instance(instance_id="good-1")), missing, "not json", bad_list],
            env_map=env_map)
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "SKIPPED: line 2: missing base_commit",
            "SKIPPED: line 3: not a JSON object",
            "SKIPPED: line 4: FAIL_TO_PASS is not a JSON list",
            "Converted 1 tasks (3 skipped)",
        ])
        self.assertEqual([task["id"] for task in tasks], ["good-1"])

    def test_test_list_string_that_parses_to_a_non_list_is_skipped(self):
        row = as_export(instance(instance_id="bad-3"))
        row["PASS_TO_PASS"] = json.dumps({"not": "a list"})
        env_map = {"acme/widgets": {"env": {"setup": "make"}, "test_cmd": "t {tests}"}}
        code, lines, tasks, _ = self.convert([row], env_map=env_map)
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["SKIPPED: line 1: PASS_TO_PASS is not a JSON list",
                                 "Converted 0 tasks (1 skipped)"])
        self.assertEqual(tasks, [])

    def test_json_array_input_reports_skips_by_task_position(self):
        source = self.dir / "in.json"
        broken = instance(instance_id="bad-4")
        del broken["patch"]
        source.write_text(json.dumps([instance(instance_id="ok"), 7, broken]), encoding="utf-8")
        env_map = {"acme/widgets": {"env": {"setup": "make"}, "test_cmd": "t {tests}"}}
        self.write_env_map(env_map)
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "swebench", "--input", str(source),
                               "--output", str(output),
                               "--env-map", str(self.dir / "env.json")])
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "SKIPPED: task 2: not a JSON object",
            "SKIPPED: task 3: missing patch",
            "Converted 1 tasks (2 skipped)",
        ])

    def test_non_object_env_map_entry_exits_2_and_writes_nothing(self):
        code, lines, _, output = self.convert(
            [instance()], env_map={"acme/widgets": ["not", "an", "object"]})
        self.assertEqual(code, 2)
        self.assertTrue(lines[0].startswith("error: "), lines)
        self.assertFalse(output.exists())

    def test_non_object_versioned_env_map_entry_exits_2(self):
        code, lines, _, output = self.convert(
            [instance()], env_map={"acme/widgets@1.2": "pytest {tests}"})
        self.assertEqual(code, 2)
        self.assertFalse(output.exists())

    def test_env_map_env_that_is_not_an_object_exits_2_and_writes_nothing(self):
        code, lines, _, output = self.convert(
            [instance()], env_map={"acme/widgets": {"env": "make"}})
        self.assertEqual(code, 2)
        self.assertTrue(lines[0].startswith("error: "), lines)
        self.assertFalse(output.exists())

    def test_env_map_test_cmd_that_is_not_a_string_exits_2_and_writes_nothing(self):
        code, lines, _, output = self.convert(
            [instance()], env_map={"acme/widgets": {"test_cmd": ["python", "-m", "pytest"]}})
        self.assertEqual(code, 2)
        self.assertTrue(lines[0].startswith("error: "), lines)
        self.assertFalse(output.exists())

    def test_instance_image_name_wins_over_docker_image(self):
        row = instance(image_name="inst/name:1", docker_image="inst/docker:2")
        code, _, tasks, _ = self.convert([row], extra=("--test-cmd", "t {tests}"))
        self.assertEqual(code, 0)
        self.assertEqual(tasks[0]["env"], {"image": "inst/name:1", "workdir": "/testbed"})

    def test_blank_image_name_does_not_hide_docker_image(self):
        row = instance(image_name="   ", docker_image="inst/docker:3")
        code, _, tasks, _ = self.convert([row], extra=("--test-cmd", "t {tests}"))
        self.assertEqual(code, 0)
        self.assertEqual(tasks[0]["env"], {"image": "inst/docker:3", "workdir": "/testbed"})

    def test_empty_blank_or_non_string_image_keys_fall_back_to_the_map(self):
        bad_values = ["", "   ", 7, None, ["inst/img:2"]]
        for key in ("image_name", "docker_image"):
            for value in bad_values:
                with self.subTest(key=key, value=value):
                    row = instance(**{key: value})
                    env_map = {"acme/widgets": {"env": {"setup": "make"},
                                                "test_cmd": "t {tests}"}}
                    _, _, tasks, _ = self.convert([row], env_map=env_map)
                    self.assertEqual(tasks[0]["env"], {"setup": "make"})
                    map_image = {"acme/widgets": {"env": {"image": "map/img:1"},
                                                  "test_cmd": "t {tests}"}}
                    _, _, tasks, _ = self.convert([row], env_map=map_image)
                    self.assertEqual(tasks[0]["env"],
                                     {"image": "map/img:1", "workdir": "/testbed"})

    def test_jsonl_instance_with_blank_or_non_string_id_is_incomplete_by_line(self):
        env_map = {"acme/widgets": {"env": {"setup": "make"}, "test_cmd": "t {tests}"}}
        code, lines, tasks, _ = self.convert(
            [instance(instance_id=""), instance(instance_id=42)], env_map=env_map)
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "INCOMPLETE: line 1: id: must be a non-empty string",
            "INCOMPLETE: line 2: id: must be a non-empty string",
            "Converted 2 tasks",
        ])
        self.assertEqual(len(tasks), 2)

    def test_json_array_instance_with_blank_or_non_string_id_is_incomplete_by_task(self):
        env_map = {"acme/widgets": {"env": {"setup": "make"}, "test_cmd": "t {tests}"}}
        source = self.dir / "in.json"
        source.write_text(json.dumps([instance(instance_id=""), instance(instance_id=42)]),
                          encoding="utf-8")
        self.write_env_map(env_map)
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "swebench", "--input", str(source),
                               "--output", str(output),
                               "--env-map", str(self.dir / "env.json")])
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "INCOMPLETE: task 1: id: must be a non-empty string",
            "INCOMPLETE: task 2: id: must be a non-empty string",
            "Converted 2 tasks",
        ])

    def test_non_string_repo_is_skipped_with_a_reason_and_the_rest_written(self):
        env_map = {"acme/widgets": {"env": {"setup": "make"}, "test_cmd": "t {tests}"}}
        for bad in (["acme", "widgets"], 5):
            with self.subTest(repo=bad):
                code, lines, tasks, _ = self.convert(
                    [instance(instance_id="good"), instance(instance_id="bad", repo=bad)],
                    env_map=env_map)
                self.assertEqual(code, 1)
                self.assertEqual(lines, ["SKIPPED: line 2: repo is not a string",
                                         "Converted 1 tasks (1 skipped)"])
                self.assertEqual([task["id"] for task in tasks], ["good"])

    def test_missing_base_commit_and_patch_are_named_together(self):
        row = as_export(instance(instance_id="bad-m"))
        del row["base_commit"]
        del row["patch"]
        env_map = {"acme/widgets": {"env": {"setup": "make"}, "test_cmd": "t {tests}"}}
        code, lines, tasks, _ = self.convert([row], env_map=env_map)
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["SKIPPED: line 1: missing base_commit, patch",
                                 "Converted 0 tasks (1 skipped)"])
        self.assertEqual(tasks, [])


class ResolveEnvTests(unittest.TestCase):
    def test_map_entry_lookup_prefers_the_versioned_key(self):
        env_map = {"a/b": {"test_cmd": "plain"}, "a/b@1.0": {"test_cmd": "versioned"}}
        self.assertEqual(_common.map_entry(env_map, "a/b", "1.0"), {"test_cmd": "versioned"})
        self.assertEqual(_common.map_entry(env_map, "a/b", "9"), {"test_cmd": "plain"})
        self.assertEqual(_common.map_entry(env_map, "a/b", None), {"test_cmd": "plain"})
        self.assertIsNone(_common.map_entry(env_map, "x/y", "1.0"))

    def test_instance_image_takes_precedence_and_drops_setup(self):
        entry = {"env": {"setup": "make", "workdir": "/app"}}
        env, test_cmd = _common.resolve_env("inst:1", entry, "/src", None, None)
        self.assertEqual(env, {"image": "inst:1", "workdir": "/app"})
        self.assertIsNone(test_cmd)

    def test_setup_is_used_only_without_an_image(self):
        env, _ = _common.resolve_env(None, {"env": {"setup": "make"}}, "/src", None, None)
        self.assertEqual(env, {"setup": "make"})

    def test_image_workdir_falls_back_to_flag_then_testbed(self):
        env, _ = _common.resolve_env("inst:1", {}, "/src", None, None)
        self.assertEqual(env, {"image": "inst:1", "workdir": "/src"})
        env, _ = _common.resolve_env("inst:1", None, None, None, None)
        self.assertEqual(env, {"image": "inst:1", "workdir": "/testbed"})

    def test_no_image_and_no_setup_gives_no_env(self):
        env, _ = _common.resolve_env(None, {"test_cmd": "t {tests}"}, "/src", None, None)
        self.assertIsNone(env)

    def test_test_cmd_precedence_is_map_then_flag_then_default(self):
        self.assertEqual(_common.resolve_env(None, {"test_cmd": "m"}, None, "f", "d")[1], "m")
        self.assertEqual(_common.resolve_env(None, {}, None, "f", "d")[1], "f")
        self.assertEqual(_common.resolve_env(None, {}, None, None, "d")[1], "d")
        self.assertIsNone(_common.resolve_env(None, {}, None, None, None)[1])


class LoadEnvMapEntryTests(unittest.TestCase):
    def test_every_entry_must_be_an_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "env.json"
            path.write_text('{"a/b": {"test_cmd": "x {tests}"}, "c/d": 3}', encoding="utf-8")
            with self.assertRaises(_common.InputError):
                _common.load_env_map(path)

    def test_env_that_is_not_an_object_is_an_input_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "env.json"
            path.write_text('{"a/b": {"env": "make"}}', encoding="utf-8")
            with self.assertRaises(_common.InputError):
                _common.load_env_map(path)

    def test_test_cmd_that_is_not_a_string_is_an_input_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "env.json"
            for bad in ('{"a/b": {"test_cmd": 3}}', '{"a/b": {"test_cmd": ["pytest"]}}'):
                with self.subTest(entry=bad):
                    path.write_text(bad, encoding="utf-8")
                    with self.assertRaises(_common.InputError):
                        _common.load_env_map(path)

    def test_well_formed_entries_without_env_or_test_cmd_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "env.json"
            path.write_text('{"a/b": {}, "c/d": {"env": {"setup": "make"}, "test_cmd": "t {tests}"}}',
                            encoding="utf-8")
            self.assertEqual(sorted(_common.load_env_map(path)), ["a/b", "c/d"])


if __name__ == "__main__":
    unittest.main()
