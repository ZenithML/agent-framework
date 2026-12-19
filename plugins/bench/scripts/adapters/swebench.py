"""swebench adapter: SWE-bench instances (JSON array or JSONL) to sdd-bench/task@1 tasks."""
import json

from bench import taskfmt
from adapters import _common

NAME = "swebench"
DESCRIPTION = "SWE-bench instances; env and test_cmd come from --env-map, --test-cmd or the instance image"
DEFAULT_TEST_CMD = None
REQUIRED = ("instance_id", "repo", "base_commit", "problem_statement", "patch", "test_patch",
            "FAIL_TO_PASS", "PASS_TO_PASS")
LIST_FIELDS = ("FAIL_TO_PASS", "PASS_TO_PASS")


def _skip(ref, reason):
    return {"ref": ref, "reason": reason, "counts": True}


def _image(instance):
    for key in ("image_name", "docker_image"):
        value = instance.get(key)
        if isinstance(value, str) and value.strip() != "":
            return value
    return None


def _test_list(value):
    """Return the list for a SWE-bench test field, parsing a JSON string; None when not a list."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, list) else None


def convert(path, options):
    env_map = options.get("env_map") or {}
    dataset = options.get("dataset") or NAME
    tasks = []
    skipped = []
    for entry in _common.load_instances(path):
        ref = entry.ref
        if entry.obj is None:
            skipped.append(_skip(ref, "not a JSON object"))
            continue
        instance = entry.obj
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

        mapped = _common.map_entry(env_map, repo, instance.get("version"))
        env, test_cmd = _common.resolve_env(_image(instance), mapped, options.get("workdir"),
                                            options.get("test_cmd"), DEFAULT_TEST_CMD)
        task = {
            "schema": taskfmt.SCHEMA,
            "id": instance["instance_id"],
            "source": {"adapter": NAME, "dataset": dataset},
            "repo": f"https://github.com/{repo}.git",
            "base_commit": instance["base_commit"],
            "prompt": instance["problem_statement"],
            "prompt_kind": "issue",
        }
        if env is not None:
            task["env"] = env
        if test_cmd is not None:
            task["test_cmd"] = test_cmd
        task["hidden_tests"] = instance["test_patch"]
        task["reference_patch"] = instance["patch"]
        task["fail_to_pass"] = lists["FAIL_TO_PASS"]
        task["pass_to_pass"] = lists["PASS_TO_PASS"]
        if "repo_language" in instance:
            task["language"] = instance["repo_language"]
        if "created_at" in instance:
            task["created_at"] = instance["created_at"]
        if entry.line:
            task["_line"] = entry.pos
        else:
            task["_task"] = entry.pos
        tasks.append(task)
    return {"tasks": tasks, "skipped": skipped}
