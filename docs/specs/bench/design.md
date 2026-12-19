# bench — Design

**Status:** Approved
**Last Updated:** 2026-12-19

## Architecture

### Component / Hook Design

A new plugin, `plugins/bench/`, versioned on its own (0.1.0) and listed in
`.claude-plugin/marketplace.json`. It ships no skill or agent in this slice.

```
plugins/bench/
  .claude-plugin/plugin.json     name "bench", version 0.1.0
  README.md                      the task@1 table, every command, the trust warning
  scripts/sdd-bench              executable entry point (python3); puts scripts/ on sys.path, calls bench.cli.main
  scripts/bench/__init__.py
  scripts/bench/cli.py           argparse: check, convert, adapters, validate; maps results to output and exit codes
  scripts/bench/taskfmt.py       SCHEMA, check_task(obj) -> [Problem], check_lines(path) -> (tasks, problems), write_tasks(path, tasks)
  scripts/bench/registry.py      discover adapters in scripts/adapters/*.py (names starting "_" are helpers, not adapters)
  scripts/bench/validate.py      Workspace (LocalWorkspace, DockerWorkspace), run_conditions(task, ws, timeout) -> Verdict
  scripts/adapters/_common.py    load_instances(path), load_env_map(path), resolve_env(...), file_diffs_to_patch(...)
  scripts/adapters/swebench.py   NAME "swebench"
  scripts/adapters/featbench.py  NAME "featbench"
  scripts/adapters/jsonl.py      NAME "jsonl"
tests/test_bench.py              unittest suite, run by CI (added to .github/workflows/validate.yml)
```

**Adapter contract.** A module in `scripts/adapters/` whose file name does not start with `_` is an
adapter when it defines `NAME` (str), `DESCRIPTION` (str, one line) and
`convert(path: pathlib.Path, options: dict) -> dict`. `options` always has the keys `env_map`
(a dict, empty when `--env-map` was not given), `dataset` (str or None), `test_cmd` (str or None)
and `workdir` (str or None); an adapter ignores keys it does not use. The return value is
`{"tasks": [task dict, ...], "skipped": [{"ref": str, "reason": str, "counts": bool}, ...],
"problems": [taskfmt.Problem, ...]}`; `problems` is optional and carries file-level problems the
adapter found (the `jsonl` adapter returns non-object lines here as `line N: line: not a JSON object`).
An adapter may set `PROBLEM_PREFIX` (default `INCOMPLETE`; `jsonl` sets `FAIL`).
`counts: false` marks a deliberate skip (FeatBench `processed: false`) that does not affect the exit
code. An unreadable or unparseable input raises `adapters._common.InputError(message)`, which the
CLI turns into exit 2 with nothing written. Each task dict may carry a private key `_line` (its 1-based source
line in JSONL input) or `_task` (its 1-based position in the original JSON array, counted before
non-objects are dropped); adapters that read either form set the matching key. The CLI uses it as
the ref when a task has no usable `id` (`line N` or `task N`, and `task N` by list position when
neither key is present) and strips both keys before writing. Problems are printed sorted by source position (line or list position), the adapter's file-level
problems included, then by field in Story 1 table order. The CLI, not the adapter, checks the returned
tasks with `taskfmt.check_tasks(tasks)` (every Story 1 rule per task, plus duplicate ids across the
list) and prints those problems and the adapter's `problems` as `<PROBLEM_PREFIX>: <ref>: <field>:
<reason>` lines, so every adapter gets the same rules and a duplicate id from any adapter is reported. Discovery (`registry.py`) imports each module with `importlib`; a module that fails to
import, lacks `NAME` or `convert`, or repeats a `NAME` already seen (files are read in sorted order)
is listed by `sdd-bench adapters` as `<file>: broken: <reason>` and cannot be selected.

**Commands.**

| Command | Output | Exit |
|---|---|---|
| `sdd-bench check <file>` | `FAIL:` lines then `<k> problems in <n> lines` (`n` counts non-blank lines), or `OK: <n> tasks`; when there is no JSON-object line at all, `FAIL: no tasks` is printed as one more problem after any `line` problems | 0 ok, 1 problems, 2 unreadable |
| `sdd-bench adapters` | `<name>  <description>` per adapter, then any broken lines | 0 |
| `sdd-bench convert --adapter A --input F --output O [--env-map M] [--dataset D] [--test-cmd T] [--workdir W]` | `SKIPPED:` and `INCOMPLETE:` (or `FAIL:`) lines, then `Converted <n> tasks`, with ` (<s> skipped)` appended only when s > 0 | 0 clean, 1 any counted skip or incomplete, 2 unknown adapter or unreadable input / env map |
| `sdd-bench validate <file> [--task ID]... [--workdir DIR] [--keep] [--timeout S] [--report R]` | per task `VALID:` / `INVALID:` / `ERROR:` (and `KEPT:`), then `<v> valid, <i> invalid, <e> errors` | 0 all valid, 1 otherwise or check failed or zero tasks selected, 2 usage |

`convert` writes `--output` (overwriting it) only after the whole input was read; on exit 2 nothing
is written. Every command exits 2 with `error: <reason>` when an input file does not exist or cannot
be read. `validate` with zero selected tasks prints `0 valid, 0 invalid, 0 errors` and exits 1,
so an empty benchmark never passes silently.

### Data Model

`sdd-bench/task@1` is the table in requirements.md Story 1, written as JSONL with
`json.dumps(task, ensure_ascii=False, sort_keys=False)`, one task per line, field order as given by
the adapter.

**Env resolution (both adapters).** In order of precedence:
- `env.image`: the instance's own image (`image_name` or `docker_image`), else the env-map entry's
  `env.image`.
- `env.workdir` (image form only): the env-map entry's `env.workdir`, else `--workdir`, else `/testbed`;
  so an image task always has a workdir and the requirement's "image without a workdir" example can
  only come from a hand-written task (caught by `check`), never from conversion.
- `env.setup` (only when no image was found): the env-map entry's `env.setup`.
- `test_cmd`: the env-map entry's `test_cmd`, else `--test-cmd`, else the adapter default
  (`featbench`: `python -m pytest -q {tests}`; `swebench`: none).
- Env-map lookup: the key `<repo>@<version>` when the instance has `version` and that key exists,
  else `<repo>`. An entry that is not an object is an `InputError`. An entry's `test_cmd` without
  `{tests}` is not rejected at load; the resulting task fails `check_task` and is reported
  `INCOMPLETE`.

**Per-file diffs to one patch (featbench).** FeatBench's `patch` and `test_patch` are arrays of
`{filename, status, patch, previous_filename?}` as returned by the GitHub files API, whose `patch`
holds hunks only. Each entry becomes:
```
diff --git a/<old> b/<new>
new file mode 100644 (only when status is "added"; git apply needs it before /dev/null)
--- a/<old>          (/dev/null when status is "added")
+++ b/<new>          (/dev/null when status is "removed")
<entry.patch, with a trailing newline added when missing>
```
where `<old>` is `previous_filename` for `renamed`, else `filename`. An entry whose `patch` already
starts with `diff --git` or `--- ` is used as is (newline-terminated). Entries are concatenated in
array order. An entry without a `patch` string (binary files) is skipped and the instance's skip
list gets nothing; if no entry has a patch, the joined string is empty and the task is reported
`INCOMPLETE` by the check. A `patch`/`test_patch` that is a string is used as is; any other type
skips the instance with reason `patch is not a list of file diffs` (counted).

**Instance field mapping.**

| task@1 | swebench | featbench |
|---|---|---|
| `id` | `instance_id` | `instance_id` |
| `source` | `{"adapter":"swebench","dataset": --dataset or "swebench"}` | `{"adapter":"featbench","dataset": "featbench@<version>" (or "featbench")}`; `--dataset` replaces it when given |
| `repo` | `https://github.com/<repo>.git` | same |
| `base_commit`, `prompt` | `base_commit`, `problem_statement` | same |
| `prompt_kind` | `issue` | `feature` |
| `hidden_tests`, `reference_patch` | `test_patch`, `patch` (strings) | joined `test_patch`, joined `patch` |
| `fail_to_pass`, `pass_to_pass` | `FAIL_TO_PASS`, `PASS_TO_PASS`; a string is parsed with `json.loads` and must give a list, else the instance is skipped (counted) | same |
| `language` | `repo_language` when present | `python` |
| `created_at` | `created_at` when present | same |

Required instance keys (missing one skips the instance, counted): `instance_id`, `repo`,
`base_commit`, `problem_statement`, `patch`, `test_patch`, `FAIL_TO_PASS`, `PASS_TO_PASS`. Input
format: first non-blank character `[` means a JSON array; otherwise JSONL. A JSONL line that is not a
JSON object skips as `line N` (counted); a JSON array that does not parse is an `InputError`.

**Validate report (`--report`).**
```json
{"schema": "sdd-bench/validate-report@1",
 "tasks": [{"id": "x", "verdict": "valid|invalid|error",
            "conditions": {"C1": "pass|fail|not-run", "C2": "...", "C3": "...", "C4": "..."},
            "failing_fail_to_pass": {"C1": ["id"], "C3": ["id"]},
            "error": null, "seconds": 12.3}]}
```
Written once at the end of a run that got past the start checks. If it cannot be written, the
verdict lines are still printed, the reason is printed, and the exit code is 2.

### Data Flow

**validate, start**, in this order: parse options; a `--workdir` that is missing or not writable
exits 2. Read the file (unreadable: exit 2). Run `check_lines` on the whole file; any problem prints
the `FAIL:` lines and exits 1. Only then is each `--task` id looked up; an unknown id exits 2. Repeated `--task` ids are de-duplicated keeping first order. A local `repo` that is relative is
resolved against the task file's directory here, before any workspace exists. When `--workdir` is
not given, the run directory is `tempfile.mkdtemp(prefix="sdd-bench-")`, removed at the end of the
run unless `--keep` was given.

**validate, per task:**
1. Prepare a workspace (`LocalWorkspace` or `DockerWorkspace`, chosen by `env`). Any failure here is
   an ERROR with the reason; later conditions are `not-run`.
2. Apply `hidden_tests` to the base checkout (`git apply --whitespace=nowarn`, patch on stdin).
   Failure: ERROR `hidden_tests does not apply`.
3. C1: run `test_cmd` once per `fail_to_pass` id; record the ids that exit 0 (they should fail).
4. C2: run `test_cmd` with the `pass_to_pass` ids in chunks whose joined, quoted ids stay under
   100,000 characters; the condition passes only if every chunk exits 0. An empty list passes
   without running.
5. Apply `reference_patch`. Failure: ERROR `reference_patch does not apply` (C3, C4 `not-run`).
6. C3: as C1, recording the ids that exit non-zero (they should pass).
7. C4: as C2.
8. Verdict: `valid` when C1-C4 pass, else `invalid`. Tear the workspace down unless `--keep`.

Test ids are joined with `shlex.quote` and substituted for `{tests}` with `str.replace`; no other
formatting is applied to `test_cmd`. Every subprocess is started with `start_new_session=True` and
waited on with `timeout=--timeout` (default 1800); on timeout the tool kills the whole process group
(`os.killpg(pgid, SIGKILL)`), so a hanging grandchild cannot block it, and for an image task the
teardown's `docker rm -f` stops whatever still runs in the container. A timeout is an ERROR `timed
out`. The condition that was running when an ERROR or timeout hit, and every later one, is recorded
`not-run`. On SIGINT the tool kills the running child's process group (`os.killpg(pgid, SIGKILL)`; the child
is in its own session, so Ctrl-C does not reach it), tears down the current task's workspace
(`finally`), prints `ERROR: <id>: interrupted`, prints the summary for the tasks finished so far plus
this one, writes `--report` with them when given, and exits 130. For each failed condition the
`INVALID:` output shows the last 20 lines of combined stdout and stderr of the first run that made
it fail (for C1, the first id whose run exited 0; for C3, the first id that exited non-zero; for C2
and C4, the first chunk that exited non-zero).

**LocalWorkspace (`env.setup`).** `git clone --quiet <repo> <dir>/repo` where `<dir>` is a fresh
directory under the run's workdir (`--workdir`, else `tempfile.mkdtemp(prefix="sdd-bench-")`),
named `<id with every character outside [A-Za-z0-9._-] replaced by "_">-<4 random hex>`. Then
`git -C repo checkout --quiet --detach <base_commit>`; if that fails, `git fetch --quiet origin
<base_commit>` and retry once; still failing is ERROR `base_commit not found`. Then `sh -c <setup>`
with `cwd=repo`; non-zero is ERROR `setup failed (exit N)`. Commands run with `cwd=repo`. Teardown
removes `<dir>`. A local `repo` is only ever read by `git clone`, so the user's repository is
untouched. `--keep` prints `KEPT: <id>: <dir>/repo`.

**DockerWorkspace (`env.image` + `env.workdir`).** The image is expected to contain the repository
at `workdir`, with its dependencies installed, as FeatBench and SWE-bench images do; nothing is
mounted, so files the image installed inside `workdir` stay visible. Steps: `docker image inspect
<image>`, and `docker pull <image>` if absent (failure: ERROR `image unavailable`). Start
`docker run -d --name sdd-bench-<safe id>-<4 hex> --entrypoint sleep <image> infinity`. Inside the
container (`docker exec`): `git -C <workdir> checkout --quiet --detach <base_commit>` (failure:
ERROR `base_commit not found`); patches are applied with `docker exec -i <name> git -C <workdir>
apply --whitespace=nowarn -` with the patch on stdin; test commands run as `docker exec -w <workdir> <name>
sh -c <cmd>`, so the whole command, including any `;` parts, runs in `workdir` without shell quoting
of the path. Teardown is `docker rm -f <name>`, also on ERROR, timeout and Ctrl-C
(`try/finally`). `docker` missing from PATH is ERROR `docker not found`. `--keep` prints
`KEPT: <id>: container <name>`. `repo` is not cloned for an image task.

## Decisions

| # | Question | Options Considered | Decision | Rationale |
|---|----------|--------------------|----------|-----------|
| 1 | Where the tool lives | sdd plugin scripts; new plugin; agent-anywhere | New opt-in `bench` plugin in agent-framework | Approved design: engine in agent-framework, not installed into every consumer |
| 2 | How pass/fail is decided | Exit code; JUnit XML; per-repo log parsers | Exit code: each F2P id alone, P2P ids as one group | Works for every language and test runner with no parser; F2P lists are short; per-test regressions come later |
| 3 | Image tasks: mount a fresh clone or use the repo inside the image | Mount clone at workdir; work inside the image's repo | Work inside the image's repo with `docker exec` | Mounting hides dependencies the image installed inside workdir (node_modules, .venv); SWE-bench's harness does the same |
| 4 | Where env defaults come from | Hard-coded per dataset; env map file; flags | Instance image, then env map, then flags, then adapter default | SWE-bench instances carry no test command; one map file covers a dataset's repos and versions |
| 5 | Who checks converted tasks | Each adapter; the CLI | The CLI runs `check_task` on every adapter result | One rule set; an adapter cannot forget a rule |
| 6 | Version bump | Bump sdd; new plugin version | `bench` starts at 0.1.0; sdd unchanged | Release standard: each plugin versions independently |
| 7 | Long P2P lists | One command; one per test; chunks | Chunks under 100,000 characters | FeatBench averages about 1,700 P2P tests per task; one per test is too slow, one command can pass ARG_MAX |

## Failure Modes & Degradation Matrix

| Category | Failure Condition | Expected System Behavior | Test Scenario |
|---|---|---|---|
| Transport/Network | `git clone` of a URL repo fails or the base commit cannot be fetched | Task is ERROR with the reason; other tasks still run; exit 1 | Unreachable repo is an error and the run goes on |
| Transport/Network | `docker pull` fails or the image does not exist | Task is ERROR `image unavailable`; no container is left behind | Missing image is an error |
| Transport/Network | Setup, pull or a test command hangs past `--timeout` | Process is killed, task is ERROR `timed out`, container removed | Hanging test times out |
| Concurrency/State | Two validate runs at once, or a rerun of the same task | Each task gets a fresh directory and a uniquely named container, so runs never share state | Two runs of one task do not collide |
| Concurrency/State | Run interrupted (Ctrl-C) mid-task | `finally` removes the container and the task directory | Interrupted run cleans up its container |
| Concurrency/State | Local `repo` is the user's working repository | Only `git clone` reads it; its HEAD, branches and working tree are unchanged | Local repo is untouched after validate |
| Boundary & Payloads | Task file empty, blank lines only, non-object lines, duplicate ids, wrong types | `check` lists each problem with its line or id and exits 1; `FAIL: no tasks` when empty | Broken task file is reported field by field |
| Boundary & Payloads | Test ids with spaces or shell metacharacters | Ids are `shlex.quote`d; no shell injection through an id | Test id with a quote runs as one argument |
| Boundary & Payloads | Very long `pass_to_pass` list | Run in chunks under 100,000 characters; all chunks must pass | Long pass-to-pass list is chunked |
| Boundary & Payloads | `hidden_tests` or `reference_patch` does not apply | Task is ERROR naming the patch; later conditions `not-run` | Patch that does not apply is an error |
| Boundary & Payloads | Dataset with JSON-encoded test lists, missing keys, unparseable lines | Lists parsed; bad instances SKIPPED and counted; unreadable file exit 2, nothing written | SWE-bench export with string lists converts |

## Test Scenarios

### Unit Tests

- `check_task` accepts a complete task and reports each rule break in the Story 1 table with the right field name.
- `check_lines` reports non-object lines as `line`, duplicate ids as `id`, and counts lines; an empty file is `no tasks`.
- `swebench` converts string-encoded and list test fields alike; uses `image_name`; keeps the env-map workdir or `/testbed`; prefers `repo@version` keys.
- `featbench` joins per-file diffs with headers for modified, added, removed and renamed files; skips `processed: false` without counting it; uses the pytest default and `--test-cmd`.
- `jsonl` passes tasks through unchanged and reports format problems.
- The registry lists adapters in sorted order and marks a module without `convert`, a duplicate `NAME`, or an import error as broken.
- `{tests}` substitution quotes each id and chunks long lists under the limit.
- Validate verdict logic: all four outcomes of C1-C4 map to valid or invalid with the right failing ids, and an ERROR leaves later conditions `not-run`.

### BDD Scenarios

- **Scenario:** Broken task file is reported field by field. Given a task file with a missing `prompt`, an `env` with both forms, a `test_cmd` without `{tests}`, a duplicate id and a non-JSON line, When `sdd-bench check` runs, Then one FAIL line per problem is printed and the exit code is 1.
- **Scenario:** Valid task file passes check. Given a file of complete tasks, When `sdd-bench check` runs, Then it prints `OK: <n> tasks` and exits 0.
- **Scenario:** SWE-bench export with string lists converts. Given a JSONL export whose test lists are JSON strings and an env map for its repo, When converting with `--adapter swebench`, Then every task passes `check` and the command exits 0.
- **Scenario:** Unmapped SWE-bench instance is incomplete. Given an instance with no env-map entry, When converting, Then the task is written, `INCOMPLETE: <id>: test_cmd` is printed and the exit code is 1.
- **Scenario:** FeatBench instance converts to a feature task. Given a FeatBench instance with per-file diffs and a docker image, When converting with `--adapter featbench`, Then the task has `prompt_kind` feature, joined diffs that `git apply --check` accepts, the image as env, and the pytest test command.
- **Scenario:** Unprocessed FeatBench instance is skipped. Given `processed: false`, When converting, Then it is listed SKIPPED, not written, and alone does not cause exit 1.
- **Scenario:** Unknown adapter is refused. Given `--adapter nope`, When converting, Then the known adapters are listed and the exit code is 2.
- **Scenario:** New adapter is picked up. Given a new module in the adapters folder, When `sdd-bench adapters` runs, Then it is listed and `convert --adapter` uses it.
- **Scenario:** Sound task is valid. Given a local repo whose hidden test fails at base and passes with the reference patch, When validating, Then it prints `VALID: <id>` and exits 0.
- **Scenario:** Hidden test that already passes is invalid. Given a fail-to-pass test that passes at base, When validating, Then `INVALID: <id>: C1` names the test and the exit code is 1.
- **Scenario:** Reference patch that breaks a pass-to-pass test is invalid. Given a reference patch that breaks an existing test, When validating, Then `INVALID: <id>: C4` is printed with the last output lines.
- **Scenario:** Unreachable repo is an error and the run goes on. Given two tasks, one with a repo that does not exist, When validating, Then the first is ERROR, the second is VALID and the exit code is 1.
- **Scenario:** Patch that does not apply is an error. Given a reference patch that does not apply, When validating, Then the task is ERROR `reference_patch does not apply` and the report shows C3 and C4 `not-run`.
- **Scenario:** Hanging test times out. Given a test command that sleeps past `--timeout`, When validating, Then the task is ERROR `timed out`.
- **Scenario:** Hanging setup times out. Given `env.setup` that sleeps past `--timeout`, When validating, Then the task is ERROR `timed out` and no test command runs.
- **Scenario:** Hanging image pull times out. Given a fake `docker` whose `pull` sleeps past `--timeout`, When validating an image task, Then the task is ERROR `timed out`.
- **Scenario:** Grandchild does not block a timeout. Given a test command that starts a background grandchild holding the output open and sleeping, When the timeout hits, Then validation returns within a few seconds of the timeout and the grandchild is gone.
- **Scenario:** Interrupted local run kills its child. Given a local task whose test command writes a marker and sleeps, When SIGINT is sent after the marker appears, Then the sleeping process is gone, the task directory is removed, the summary is printed and the exit code is 130.
- **Scenario:** Relative local repo resolves against the task file. Given a task file in directory D whose `repo` is `./repo`, When validating from another working directory, Then the repo in D is cloned and the task is VALID.
- **Scenario:** Image task runs inside its container. Given an image task and a docker on PATH, When validating, Then patches are applied and tests run inside the container and the container is removed afterwards.
- **Scenario:** Missing image is an error. Given an image that cannot be pulled, When validating, Then the task is ERROR `image unavailable` and no container remains.
- **Scenario:** Interrupted run cleans up its container. Given an image task whose test command (through a fake `docker` on PATH) writes a marker and sleeps, When SIGINT is sent to the tool after the marker appears, Then `docker rm -f <name>` is called, `ERROR: <id>: interrupted` is printed and the exit code is 130.
- **Scenario:** Two runs of one task do not collide. Given the same task validated twice in one run directory, When both run, Then each uses its own directory or container name.
- **Scenario:** Local repo is untouched after validate. Given a local git repo with a dirty working tree on a branch, When a task pointing at it is validated, Then its HEAD, branch list and status are unchanged.
- **Scenario:** Test id with a quote runs as one argument. Given a fail-to-pass id containing a space and a quote, When validating, Then the test command receives it as one argument.
- **Scenario:** Long pass-to-pass list is chunked. Given 5,000 pass-to-pass ids, When validating, Then the test command runs in more than one chunk, each under the limit, and C2 passes only if all pass.
- **Scenario:** Missing input file exits 2. Given a path that does not exist, When `check`, `convert` or `validate` runs on it, Then it prints `error: <reason>` and exits 2.
- **Scenario:** Versioned env-map key wins. Given an env map with `owner/name` and `owner/name@1.2` entries and an instance with version 1.2, When converting with `--adapter swebench`, Then the task takes the versioned entry's `test_cmd`.
- **Scenario:** Instance image replaces the map image and keeps its workdir. Given an instance with `image_name` and a map entry with another image and workdir `/app`, When converting, Then the task's env is the instance image with workdir `/app`; without a map workdir it is `/testbed`.
- **Scenario:** Bad instances are skipped and the rest written. Given a JSONL file with one good instance, one missing `base_commit` and one non-JSON line, When converting, Then two SKIPPED lines are printed, one task is written, and the exit code is 1.
- **Scenario:** Unreadable env map writes nothing. Given an env map that is not a JSON object, When converting, Then the exit code is 2 and the output file is not created.
- **Scenario:** FeatBench instance without an image uses the env map. Given an instance without `docker_image` and a map entry with `env.setup`, When converting, Then the task has that setup; with no entry it is INCOMPLETE on `env`.
- **Scenario:** Flags fill what the map does not. Given `--test-cmd 'pytest {tests}'` and `--workdir /src` and no map entry for them, When converting a FeatBench instance with an image, Then the task uses that command and workdir.
- **Scenario:** jsonl pass-through reports problems. Given a task@1 file with one broken task and one non-object line, When converting with `--adapter jsonl`, Then FAIL lines name both, the broken task is written unchanged, and the exit code is 1.
- **Scenario:** Duplicate ids from an adapter are reported. Given a dataset with two instances sharing an `instance_id`, When converting, Then a problem on field `id` is printed and the exit code is 1.
- **Scenario:** Broken adapter module is listed as broken. Given a module in the adapters folder without `convert`, and one that raises on import, When `sdd-bench adapters` runs, Then each is listed as broken with its reason and the working adapters are still listed.
- **Scenario:** Validate refuses a broken file before running. Given a task file with a format problem, When validating, Then FAIL lines are printed, no test command runs, and the exit code is 1.
- **Scenario:** Missing base commit is an error. Given a task whose base commit is not in the repo, When validating, Then the task is ERROR `base_commit not found`.
- **Scenario:** Failing setup is an error. Given `env.setup` that exits 3, When validating, Then the task is ERROR `setup failed (exit 3)`.
- **Scenario:** Missing docker is an error. Given an image task and no `docker` on PATH, When validating, Then the task is ERROR `docker not found`.
- **Scenario:** Mixed run summary. Given one valid, one invalid and one error task, When validating, Then the summary is `1 valid, 1 invalid, 1 errors` and the exit code is 1.
- **Scenario:** Working directories are removed after every verdict. Given a valid, an invalid, an error and a timed-out task and an explicit `--workdir`, When validation ends, Then the workdir is empty.
- **Scenario:** Keep leaves the workspace. Given `--keep`, When a task finishes, Then `KEPT: <id>: <path>` is printed and the path exists.
- **Scenario:** Report has the documented keys. Given `--report r.json`, When validation ends, Then r.json has `schema` and, per task, `id`, `verdict`, `conditions` C1-C4, `failing_fail_to_pass`, `error` and `seconds`.
- **Scenario:** Unknown task id exits 2. Given `--task nope`, When validating, Then the unknown id is printed, nothing runs, and the exit code is 2.
- **Scenario:** Repeated task id runs once. Given `--task a --task a`, When validating, Then task a is reported once.
- **Scenario:** Missing workdir exits 2. Given `--workdir` pointing at a path that does not exist, When validating, Then the exit code is 2 and nothing runs.
- **Scenario:** Default timeout is 1800 seconds. Given no `--timeout`, When validate parses its options, Then the timeout is 1800.
- **Scenario:** The plugin is opt-in and listed. Given the repository, When the sdd flat installer runs into a fresh project, Then nothing from `plugins/bench` is copied; and marketplace.json lists `bench` at its manifest's version, `docs/plugins.md` lists it, and its README documents every Story 1 field and every command.

### BDD Traceability

| BDD Scenario | Component(s) / Module(s) | Notes |
|---|---|---|
| Broken task file is reported field by field; Valid task file passes check | taskfmt.py, cli.py | Stories 1, 2 |
| SWE-bench export with string lists converts; Unmapped SWE-bench instance is incomplete | adapters/swebench.py, _common.py, cli.py | Story 3 |
| FeatBench instance converts to a feature task; Unprocessed FeatBench instance is skipped | adapters/featbench.py, _common.py | Story 4 |
| Unknown adapter is refused; New adapter is picked up | registry.py, adapters/jsonl.py, cli.py | Story 5 |
| Sound task is valid; Hidden test that already passes is invalid; Reference patch that breaks a pass-to-pass test is invalid | validate.py (LocalWorkspace) | Story 6 conditions |
| Unreachable repo is an error and the run goes on; Patch that does not apply is an error; Hanging test times out | validate.py | Story 6 errors |
| Image task runs inside its container; Missing image is an error; Interrupted run cleans up its container | validate.py (DockerWorkspace), tested with a fake `docker` on PATH | Story 6 env image |
| Two runs of one task do not collide; Local repo is untouched after validate | validate.py | Story 6 cleanup |
| Test id with a quote runs as one argument; Long pass-to-pass list is chunked | validate.py | Story 1 test_cmd |
| Missing input file exits 2 | cli.py | Story 2 |
| Versioned env-map key wins; Instance image replaces the map image and keeps its workdir; Bad instances are skipped and the rest written; Unreadable env map writes nothing | adapters/_common.py, swebench.py, cli.py | Story 3 |
| FeatBench instance without an image uses the env map; Flags fill what the map does not | adapters/featbench.py, _common.py | Story 4 |
| jsonl pass-through reports problems; Duplicate ids from an adapter are reported; Broken adapter module is listed as broken | adapters/jsonl.py, taskfmt.py, registry.py, cli.py | Story 5 |
| Validate refuses a broken file before running; Missing base commit is an error; Failing setup is an error; Missing docker is an error | cli.py, validate.py | Story 6 |
| Hanging setup times out; Hanging image pull times out; Grandchild does not block a timeout; Interrupted local run kills its child; Relative local repo resolves against the task file | cli.py, validate.py | Story 6 timeout, cleanup; Story 1 repo |
| Mixed run summary; Working directories are removed after every verdict; Keep leaves the workspace; Report has the documented keys | cli.py, validate.py | Story 6 output |
| Unknown task id exits 2; Repeated task id runs once; Missing workdir exits 2; Default timeout is 1800 seconds | cli.py | Story 6 options |
| The plugin is opt-in and listed | plugin.json, marketplace.json, README.md, docs/plugins.md | G5, Constraints |

## QA Scenarios

Run from the repository root with `plugins/bench/scripts/sdd-bench`.

### Adapters are listed

`sdd-bench adapters` lists `featbench`, `jsonl` and `swebench`, each with a one-line description, and exits 0.

### Check reports a broken hand-written task

A hand-written task file with a missing `prompt` and an `env` holding both forms makes `sdd-bench check` print a FAIL line naming each field and exit 1; fixing both makes it print `OK: 1 tasks` and exit 0. A path that does not exist prints `error:` and exits 2.

### SWE-bench sample converts with one incomplete

A small SWE-bench-style JSONL (two instances, string-encoded test lists, one repo covered by an env map and one not) converts with `--adapter swebench`: INCOMPLETE lines (one per missing field) for the unmapped instance only, exit 1, and the output file has two tasks; the mapped one passes `sdd-bench check` on its own.

### FeatBench sample converts with one skipped

A small FeatBench-style JSON array (one processed instance with per-file diffs and a docker image, one `processed: false`) converts with `--adapter featbench`: one task written, one SKIPPED line, exit 0; the task's `reference_patch` applies with `git apply --check` to a repo holding the original files.

### Local task validates and the repo is untouched

A throwaway local git repo with a tiny Python module and a unittest test, packaged as one task whose hidden test fails before and passes after the reference patch, validates `VALID` with exit 0; a second task whose reference patch does not fix the test gives `INVALID: <id>: C3` and exit 1; the local repo's `git status` and `HEAD` are unchanged afterwards.

### Validate writes the report

`validate --report r.json` writes a JSON file whose tasks have `id`, `verdict`, `conditions` with C1-C4, `failing_fail_to_pass`, `error` and `seconds`.

### Plugin is packaged as opt-in

`plugins/bench/README.md` documents every task@1 field and every command, `.claude-plugin/marketplace.json` lists `bench` at the version in its `plugin.json`, `docs/plugins.md` lists the plugin, and installing the sdd harness into a scratch directory with `scripts/install-skills.sh` copies nothing from `plugins/bench`.

## Edge Cases & Error Handling

- A FeatBench file entry without a `patch` string (binary) is left out of the joined diff.
- A `docker run` that exits non-zero is ERROR `container start failed: <first output line>`, and no
  `docker rm` is sent for a name the tool did not create.
- A `docker rm -f` that hangs past `--timeout` is abandoned so the verdict still prints; the
  container name is printed as `WARN: <id>: container <name> not removed` for manual cleanup; a
  `docker rm -f` that exits non-zero prints the same warning.
- `created_at` is copied as given; `check` accepts it when it matches
  `^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$`, a regular
  expression rather than `datetime.fromisoformat`, so the result is the same on every Python 3.
- `convert --adapter jsonl` never alters tasks, even ones with problems, so a broken hand-written
  file can be fixed in place and re-checked.
- The README warns that `test_cmd` and `env.setup` run as shell commands on the machine (or in the
  image), so a task file from an untrusted source must be read before validating it.
