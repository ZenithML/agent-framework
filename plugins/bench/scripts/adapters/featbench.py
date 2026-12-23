"""featbench adapter: FeatBench instances (JSON array or JSONL) to sdd-bench/task@1 tasks."""
import json

from bench import taskfmt
from adapters import _common

NAME = "featbench"
DESCRIPTION = "FeatBench instances; per-file diffs joined; env and test_cmd from the image, --env-map or flags"
DEFAULT_TEST_CMD = "python -m pytest -q {tests}"
REQUIRED = ("instance_id", "repo", "base_commit", "problem_statement", "patch", "test_patch",
            "FAIL_TO_PASS", "PASS_TO_PASS")
LIST_FIELDS = ("FAIL_TO_PASS", "PASS_TO_PASS")
NOT_A_LIST_OF_DIFFS = "patch is not a list of file diffs"


def _skip(ref, reason, counts=True):
    return {"ref": ref, "reason": reason, "counts": counts}


def _image(instance):
    value = instance.get("docker_image")
    if isinstance(value, str) and value.strip() != "":
        return value
    return None


def _test_list(value):
    """Return the list for a test field, parsing a JSON string; None when not a list."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, list) else None


def _dataset(instance):
    version = instance.get("version")
    if isinstance(version, (str, int, float)) and str(version).strip() != "":
        return f"{NAME}@{version}"
    return NAME


def _diff_text(value):
    """A patch string is used as is; a list is joined per file; anything else is None."""
    if isinstance(value, str):
        return value
    return _common.file_diffs_to_patch(value)


def convert(path, options):
    env_map = options.get("env_map") or {}
    dataset = options.get("dataset")
    tasks = []
    skipped = []
    for entry in _common.load_instances(path):
        ref = entry.ref
        if entry.obj is None:
            skipped.append(_skip(ref, "not a JSON object"))
            continue
        instance = entry.obj
        if instance.get("processed") is False:
            ident = instance.get("instance_id")
            label = ident if isinstance(ident, str) and ident.strip() != "" else ref
            skipped.append(_skip(label, "not processed", counts=False))
            continue
        missing = [key for key in REQUIRED if key not in instance]
        if missing:
            skipped.append(_skip(ref, "missing " + ", ".join(missing)))
            continue
        repo = instance["repo"]
        if not isinstance(repo, str):
            skipped.append(_skip(ref, "repo is not a string"))
            continue
        lists = {key: _test_list(instance[key]) for key in LIST_FIELDS}
        bad = [key for key in LIST_FIELDS if lists[key] is None]
        if bad:
            skipped.append(_skip(ref, f"{bad[0]} is not a JSON list"))
            continue
        hidden = _diff_text(instance["test_patch"])
        reference = _diff_text(instance["patch"])
        if hidden is None or reference is None:
            skipped.append(_skip(ref, NOT_A_LIST_OF_DIFFS))
            continue

        mapped = _common.map_entry(env_map, repo, instance.get("version"))
        env, test_cmd = _common.resolve_env(_image(instance), mapped, options.get("workdir"),
                                            options.get("test_cmd"), DEFAULT_TEST_CMD)
        task = {
            "schema": taskfmt.SCHEMA,
            "id": instance["instance_id"],
            "source": {"adapter": NAME, "dataset": dataset or _dataset(instance)},
            "repo": f"https://github.com/{repo}.git",
            "base_commit": instance["base_commit"],
            "prompt": instance["problem_statement"],
            "prompt_kind": "feature",
        }
        if env is not None:
            task["env"] = env
        if test_cmd is not None:
            task["test_cmd"] = test_cmd
        task["hidden_tests"] = hidden
        task["reference_patch"] = reference
        task["fail_to_pass"] = lists["FAIL_TO_PASS"]
        task["pass_to_pass"] = lists["PASS_TO_PASS"]
        task["language"] = "python"
        if "created_at" in instance:
            task["created_at"] = instance["created_at"]
        if entry.line:
            task["_line"] = entry.pos
        else:
            task["_task"] = entry.pos
        tasks.append(task)
    return {"tasks": tasks, "skipped": skipped}
