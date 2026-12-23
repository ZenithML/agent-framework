"""Tests for the featbench adapter and the per-file diff joining in adapters/_common.py (T4, Story 4)."""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import cli, registry, taskfmt  # noqa: E402

DEFAULT_CMD = "python -m pytest -q {tests}"
MOD_HUNK = "@@ -1,2 +1,2 @@\n a = 1\n-b = 2\n+b = 3\n"
ADD_HUNK = "@@ -0,0 +1 @@\n+print(\"hi\")\n"
REMOVE_HUNK = "@@ -1 +0,0 @@\n-x = 1\n"
RENAME_HUNK = "@@ -1 +1 @@\n-z = 1\n+z = 2\n"
TEST_HUNK = "@@ -0,0 +1 @@\n+def test_new():\n+    pass\n"

MODIFIED = {"filename": "pkg/mod.py", "status": "modified", "patch": MOD_HUNK}
ADDED = {"filename": "pkg/new.py", "status": "added", "patch": ADD_HUNK}
REMOVED = {"filename": "pkg/gone.py", "status": "removed", "patch": REMOVE_HUNK}
RENAMED = {"filename": "pkg/renamed.py", "previous_filename": "pkg/old_name.py",
           "status": "renamed", "patch": RENAME_HUNK}
TEST_FILE = {"filename": "tests/test_x.py", "status": "modified", "patch": TEST_HUNK}

ORIGINALS = {
    "pkg/mod.py": "a = 1\nb = 2\n",
    "pkg/gone.py": "x = 1\n",
    "pkg/old_name.py": "z = 1\n",
}


def instance(**overrides):
    """A complete, processed FeatBench instance with per-file diffs and a docker image."""
    item = {
        "instance_id": "fb-1",
        "repo": "acme/widgets",
        "base_commit": "abc123",
        "problem_statement": "Add a greeting and tidy the module.",
        "patch": [MODIFIED, ADDED, REMOVED, RENAMED],
        "test_patch": [TEST_FILE],
        "FAIL_TO_PASS": ["tests/test_x.py::test_new"],
        "PASS_TO_PASS": ["tests/test_x.py::test_old"],
        "version": "2.0",
        "processed": True,
        "docker_image": "featbench/widgets:2.0",
    }
    item.update(overrides)
    return item


def run_cli(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(argv)
    return code, out.getvalue().splitlines()


class FeatbenchTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def write_jsonl(self, rows):
        lines = [row if isinstance(row, str) else json.dumps(row, ensure_ascii=False)
                 for row in rows]
        path = self.dir / "in.jsonl"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def write_env_map(self, entries):
        path = self.dir / "env.json"
        path.write_text(json.dumps(entries), encoding="utf-8")
        return path

    def convert(self, rows, env_map=None, extra=()):
        source = self.write_jsonl(rows)
        output = self.dir / "out.jsonl"
        argv = ["convert", "--adapter", "featbench", "--input", str(source),
                "--output", str(output), *extra]
        if env_map is not None:
            argv += ["--env-map", str(self.write_env_map(env_map))]
        code, lines = run_cli(argv)
        tasks = []
        if output.exists():
            tasks = [json.loads(row) for row in output.read_text(encoding="utf-8").splitlines()]
        return code, lines, tasks, output

    def convert_one(self, row, **kwargs):
        code, lines, tasks, _ = self.convert([row], **kwargs)
        self.assertEqual(len(tasks), 1, lines)
        return code, lines, tasks[0]


class FeatbenchRegistrationTests(FeatbenchTests):
    def test_featbench_adapter_is_registered_with_a_one_line_description(self):
        adapters, broken = registry.discover()
        found = registry.find(adapters, "featbench")
        self.assertIsNotNone(found)
        self.assertEqual(broken, [])
        self.assertTrue(found.description.strip())
        self.assertNotIn("\n", found.description)


class FeatbenchConvertTests(FeatbenchTests):
    def test_featbench_instance_converts_to_a_feature_task(self):
        code, lines, task = self.convert_one(instance(created_at="2024-05-06T07:08:09Z"))
        self.assertEqual((code, lines), (0, ["Converted 1 tasks"]))
        self.assertEqual(taskfmt.check_tasks([dict(task)]), [])
        self.assertEqual(task["schema"], taskfmt.SCHEMA)
        self.assertEqual(task["id"], "fb-1")
        self.assertEqual(task["source"], {"adapter": "featbench", "dataset": "featbench@2.0"})
        self.assertEqual(task["repo"], "https://github.com/acme/widgets.git")
        self.assertEqual(task["base_commit"], "abc123")
        self.assertEqual(task["prompt"], "Add a greeting and tidy the module.")
        self.assertEqual(task["prompt_kind"], "feature")
        self.assertEqual(task["language"], "python")
        self.assertEqual(task["env"], {"image": "featbench/widgets:2.0", "workdir": "/testbed"})
        self.assertEqual(task["test_cmd"], DEFAULT_CMD)
        self.assertEqual(task["fail_to_pass"], ["tests/test_x.py::test_new"])
        self.assertEqual(task["pass_to_pass"], ["tests/test_x.py::test_old"])
        self.assertEqual(task["created_at"], "2024-05-06T07:08:09Z")
        self.assertIn("diff --git a/tests/test_x.py b/tests/test_x.py\n", task["hidden_tests"])
        self.assertNotIn("_line", task)
        self.assertNotIn("_task", task)

    def test_joined_diffs_have_the_documented_headers_in_array_order(self):
        expected = (
            "diff --git a/pkg/mod.py b/pkg/mod.py\n--- a/pkg/mod.py\n+++ b/pkg/mod.py\n" + MOD_HUNK
            + "diff --git a/pkg/new.py b/pkg/new.py\nnew file mode 100644\n"
            + "--- /dev/null\n+++ b/pkg/new.py\n" + ADD_HUNK
            + "diff --git a/pkg/gone.py b/pkg/gone.py\n--- a/pkg/gone.py\n+++ /dev/null\n"
            + REMOVE_HUNK
            + "diff --git a/pkg/old_name.py b/pkg/renamed.py\n"
            + "--- a/pkg/old_name.py\n+++ b/pkg/renamed.py\n" + RENAME_HUNK)
        _, _, task = self.convert_one(instance())
        self.assertEqual(task["reference_patch"], expected)

    def test_joined_reference_patch_applies_with_git_apply_check(self):
        repo = self.dir / "repo"
        for name, text in ORIGINALS.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(text, encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        _, _, task = self.convert_one(instance())
        patch_file = self.dir / "reference.diff"
        patch_file.write_text(task["reference_patch"], encoding="utf-8")
        result = subprocess.run(["git", "apply", "--check", str(patch_file)], cwd=repo,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unprocessed_instance_is_skipped_not_written_and_not_counted_as_a_failure(self):
        rows = [instance(instance_id="fb-ok"), instance(instance_id="fb-off", processed=False)]
        code, lines, tasks, _ = self.convert(rows)
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["SKIPPED: fb-off: not processed", "Converted 1 tasks (1 skipped)"])
        self.assertEqual([task["id"] for task in tasks], ["fb-ok"])

    def test_missing_processed_key_converts(self):
        row = instance()
        del row["processed"]
        code, lines, task = self.convert_one(row)
        self.assertEqual((code, lines), (0, ["Converted 1 tasks"]))
        self.assertEqual(task["id"], "fb-1")

    def test_instance_without_image_uses_the_map_setup(self):
        row = instance()
        del row["docker_image"]
        env_map = {"acme/widgets@2.0": {"env": {"setup": "pip install -e ."}}}
        code, lines, task = self.convert_one(row, env_map=env_map)
        self.assertEqual((code, lines), (0, ["Converted 1 tasks"]))
        self.assertEqual(task["env"], {"setup": "pip install -e ."})

    def test_instance_without_image_and_without_map_entry_is_incomplete_on_env(self):
        row = instance()
        del row["docker_image"]
        code, lines, task = self.convert_one(row)
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["INCOMPLETE: fb-1: env: missing", "Converted 1 tasks"])
        self.assertNotIn("env", task)
        self.assertEqual(task["test_cmd"], DEFAULT_CMD)

    def test_flags_fill_test_cmd_and_workdir_when_the_map_is_silent(self):
        code, lines, task = self.convert_one(
            instance(), extra=("--test-cmd", "pytest {tests}", "--workdir", "/src"))
        self.assertEqual((code, lines), (0, ["Converted 1 tasks"]))
        self.assertEqual(task["test_cmd"], "pytest {tests}")
        self.assertEqual(task["env"], {"image": "featbench/widgets:2.0", "workdir": "/src"})

    def test_map_test_cmd_beats_the_flag(self):
        env_map = {"acme/widgets": {"test_cmd": "map {tests}"}}
        _, _, task = self.convert_one(instance(), env_map=env_map,
                                      extra=("--test-cmd", "flag {tests}"))
        self.assertEqual(task["test_cmd"], "map {tests}")

    def test_dataset_flag_replaces_the_source_dataset(self):
        _, _, task = self.convert_one(instance(), extra=("--dataset", "mine"))
        self.assertEqual(task["source"], {"adapter": "featbench", "dataset": "mine"})

    def test_source_dataset_is_plain_featbench_without_a_version(self):
        row = instance()
        del row["version"]
        _, _, task = self.convert_one(row)
        self.assertEqual(task["source"], {"adapter": "featbench", "dataset": "featbench"})
        self.assertNotIn("created_at", task)

    def test_string_patch_and_test_patch_are_used_as_is(self):
        patch = "--- a/pkg/mod.py\n+++ b/pkg/mod.py\n" + MOD_HUNK
        hidden = "--- a/tests/t.py\n+++ b/tests/t.py\n" + TEST_HUNK
        _, _, task = self.convert_one(instance(patch=patch, test_patch=hidden))
        self.assertEqual(task["reference_patch"], patch)
        self.assertEqual(task["hidden_tests"], hidden)

    def test_entry_patch_with_a_git_or_plain_header_is_used_as_is_with_a_newline(self):
        git_style = "diff --git a/pkg/a.py b/pkg/a.py\n--- a/pkg/a.py\n+++ b/pkg/a.py\n" + MOD_HUNK
        plain = "--- a/pkg/b.py\n+++ b/pkg/b.py\n@@ -1 +1 @@\n-a\n+b"
        row = instance(patch=[
            {"filename": "pkg/a.py", "status": "modified", "patch": git_style},
            {"filename": "pkg/b.py", "status": "modified", "patch": plain},
        ])
        _, _, task = self.convert_one(row)
        self.assertEqual(task["reference_patch"], git_style + plain + "\n")

    def test_entry_without_a_patch_string_is_left_out(self):
        binary = {"filename": "pkg/logo.png", "status": "added"}
        none = {"filename": "pkg/pic.png", "status": "modified", "patch": None}
        row = instance(patch=[binary, MODIFIED, none])
        code, lines, task = self.convert_one(row)
        self.assertEqual((code, lines), (0, ["Converted 1 tasks"]))
        self.assertEqual(task["reference_patch"], MODIFIED_HEADERED)

    def test_patch_that_is_not_a_list_of_file_diffs_skips_the_instance(self):
        bad_values = [
            ("patch", 42),
            ("patch", {"filename": "pkg/mod.py"}),
            ("patch", [MODIFIED, 7]),
            ("test_patch", 42),
            ("test_patch", ["not a file diff"]),
        ]
        for field, value in bad_values:
            with self.subTest(field=field, value=value):
                rows = [instance(instance_id="fb-good"),
                        instance(instance_id="fb-bad", **{field: value})]
                code, lines, tasks, _ = self.convert(rows)
                self.assertEqual(code, 1)
                self.assertEqual(lines[-2:], ["SKIPPED: line 2: patch is not a list of file diffs",
                                              "Converted 1 tasks (1 skipped)"])
                self.assertEqual([task["id"] for task in tasks], ["fb-good"])

    def test_json_array_skips_are_named_by_task_position(self):
        source = self.dir / "in.json"
        bad = instance(instance_id="fb-bad", patch=5)
        source.write_text(json.dumps([instance(instance_id="ok"), 7, bad]), encoding="utf-8")
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "featbench", "--input", str(source),
                               "--output", str(output)])
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "SKIPPED: task 2: not a JSON object",
            "SKIPPED: task 3: patch is not a list of file diffs",
            "Converted 1 tasks (2 skipped)",
        ])

    def test_missing_required_key_and_non_string_repo_are_skipped_with_reasons(self):
        missing = instance(instance_id="fb-m")
        del missing["base_commit"]
        code, lines, tasks, _ = self.convert([
            instance(instance_id="fb-ok"), missing, instance(instance_id="fb-r", repo=["a", "b"]),
        ])
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "SKIPPED: line 2: missing base_commit",
            "SKIPPED: line 3: repo is not a string",
            "Converted 1 tasks (2 skipped)",
        ])
        self.assertEqual([task["id"] for task in tasks], ["fb-ok"])


class FeatbenchPinningTests(FeatbenchTests):
    """Edge-case pins: test list fields, per-file entries, image, processed, version, patch-less."""

    def test_json_encoded_test_list_strings_are_parsed(self):
        row = instance(FAIL_TO_PASS=json.dumps(["tests/test_x.py::test_new"]),
                       PASS_TO_PASS=json.dumps(["tests/test_x.py::test_old"]))
        code, lines, task = self.convert_one(row)
        self.assertEqual((code, lines), (0, ["Converted 1 tasks"]))
        self.assertEqual(task["fail_to_pass"], ["tests/test_x.py::test_new"])
        self.assertEqual(task["pass_to_pass"], ["tests/test_x.py::test_old"])

    def test_unparseable_test_list_string_skips_the_instance(self):
        for field in ("FAIL_TO_PASS", "PASS_TO_PASS"):
            with self.subTest(field=field):
                rows = [instance(instance_id="fb-ok"),
                        instance(instance_id="fb-bad", **{field: "[not json"})]
                code, lines, tasks, _ = self.convert(rows)
                self.assertEqual(code, 1)
                self.assertEqual(lines[-2:], [f"SKIPPED: line 2: {field} is not a JSON list",
                                              "Converted 1 tasks (1 skipped)"])
                self.assertEqual([task["id"] for task in tasks], ["fb-ok"])

    def test_non_list_test_list_values_skip_the_instance(self):
        bad_values = [5, True, None, {"name": "tests/test_x.py::test_new"},
                      '"tests/test_x.py::test_new"', '{"a": 1}']
        for field in ("FAIL_TO_PASS", "PASS_TO_PASS"):
            for value in bad_values:
                with self.subTest(field=field, value=value):
                    rows = [instance(instance_id="fb-ok"),
                            instance(instance_id="fb-bad", **{field: value})]
                    code, lines, tasks, _ = self.convert(rows)
                    self.assertEqual(code, 1)
                    self.assertEqual(lines[-2:], [f"SKIPPED: line 2: {field} is not a JSON list",
                                                  "Converted 1 tasks (1 skipped)"])
                    self.assertEqual([task["id"] for task in tasks], ["fb-ok"])

    def test_file_entry_without_a_usable_filename_skips_the_instance(self):
        bad_entries = [
            {"status": "modified", "patch": MOD_HUNK},
            {"filename": "", "status": "modified", "patch": MOD_HUNK},
            {"filename": 7, "status": "modified", "patch": MOD_HUNK},
        ]
        for field in ("patch", "test_patch"):
            for entry in bad_entries:
                with self.subTest(field=field, entry=entry):
                    rows = [instance(instance_id="fb-ok"),
                            instance(instance_id="fb-bad", **{field: [entry]})]
                    code, lines, tasks, _ = self.convert(rows)
                    self.assertEqual(code, 1)
                    self.assertEqual(lines[-2:], [
                        "SKIPPED: line 2: patch is not a list of file diffs",
                        "Converted 1 tasks (1 skipped)"])
                    self.assertEqual([task["id"] for task in tasks], ["fb-ok"])

    def test_renamed_entry_without_previous_filename_uses_the_new_path_as_old(self):
        renamed = {"filename": "pkg/renamed.py", "status": "renamed", "patch": RENAME_HUNK}
        _, _, task = self.convert_one(instance(patch=[renamed]))
        self.assertEqual(
            task["reference_patch"],
            "diff --git a/pkg/renamed.py b/pkg/renamed.py\n--- a/pkg/renamed.py\n"
            + "+++ b/pkg/renamed.py\n" + RENAME_HUNK)

    def test_modified_entry_with_a_stray_previous_filename_ignores_it(self):
        stray = {"filename": "pkg/mod.py", "previous_filename": "pkg/other.py",
                 "status": "modified", "patch": MOD_HUNK}
        _, _, task = self.convert_one(instance(patch=[stray]))
        self.assertEqual(task["reference_patch"], MODIFIED_HEADERED)

    def test_blank_or_non_string_docker_image_falls_through_to_the_env_map(self):
        env_map = {"acme/widgets@2.0": {"env": {"setup": "pip install -e ."}}}
        for image in ("", "   ", None, 42, ["featbench/widgets:2.0"]):
            with self.subTest(image=image):
                code, lines, task = self.convert_one(instance(docker_image=image),
                                                     env_map=env_map)
                self.assertEqual((code, lines), (0, ["Converted 1 tasks"]))
                self.assertEqual(task["env"], {"setup": "pip install -e ."})

    def test_blank_docker_image_without_a_map_entry_is_incomplete_on_env(self):
        code, lines, task = self.convert_one(instance(docker_image="  "))
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["INCOMPLETE: fb-1: env: missing", "Converted 1 tasks"])
        self.assertNotIn("env", task)

    def test_only_boolean_false_processed_skips(self):
        for value in (0, "false", None):
            with self.subTest(processed=value):
                code, lines, _ = self.convert_one(instance(processed=value))
                self.assertEqual((code, lines), (0, ["Converted 1 tasks"]))

    def test_unprocessed_instance_without_an_id_is_named_by_its_line(self):
        unnamed = instance(processed=False)
        del unnamed["instance_id"]
        for ident in ("", "  ", None):
            with self.subTest(instance_id=ident):
                rows = [instance(instance_id="fb-ok"),
                        instance(processed=False, instance_id=ident)]
                code, lines, tasks, _ = self.convert(rows)
                self.assertEqual(code, 0)
                self.assertEqual(lines, ["SKIPPED: line 2: not processed",
                                         "Converted 1 tasks (1 skipped)"])
                self.assertEqual([task["id"] for task in tasks], ["fb-ok"])
        code, lines, tasks, _ = self.convert([instance(instance_id="fb-ok"), unnamed])
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["SKIPPED: line 2: not processed", "Converted 1 tasks (1 skipped)"])

    def test_unprocessed_array_entry_without_an_id_is_named_by_its_position(self):
        source = self.dir / "in.json"
        unnamed = instance(processed=False, instance_id="")
        source.write_text(json.dumps([instance(instance_id="ok"), unnamed]), encoding="utf-8")
        output = self.dir / "out.jsonl"
        code, lines = run_cli(["convert", "--adapter", "featbench", "--input", str(source),
                               "--output", str(output)])
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["SKIPPED: task 2: not processed", "Converted 1 tasks (1 skipped)"])

    def test_version_forms_name_the_dataset(self):
        cases = [(2, "featbench@2"), (2.0, "featbench@2.0"), (2.5, "featbench@2.5"),
                 ("   ", "featbench"), ("", "featbench")]
        for version, dataset in cases:
            with self.subTest(version=version):
                _, _, task = self.convert_one(instance(version=version))
                self.assertEqual(task["source"], {"adapter": "featbench", "dataset": dataset})

    def test_all_patch_less_entries_write_an_incomplete_task_not_a_skip(self):
        binary = {"filename": "pkg/logo.png", "status": "added"}
        for patch in ([binary], []):
            with self.subTest(patch=patch):
                code, lines, tasks, _ = self.convert([instance(patch=patch)])
                self.assertEqual(code, 1)
                self.assertEqual(lines, [
                    "INCOMPLETE: fb-1: reference_patch: must be a unified diff "
                    "(needs ---, +++ and @@ lines)",
                    "Converted 1 tasks"])
                self.assertEqual(len(tasks), 1)
                self.assertEqual(tasks[0]["reference_patch"], "")


# The MODIFIED entry alone, as it appears in a joined patch.
MODIFIED_HEADERED = ("diff --git a/pkg/mod.py b/pkg/mod.py\n--- a/pkg/mod.py\n+++ b/pkg/mod.py\n"
                     + MOD_HUNK)


if __name__ == "__main__":
    unittest.main()
