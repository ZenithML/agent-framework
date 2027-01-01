"""Tests for plugins/sdd/scripts/affected.py: CI detection, picking and the commands of each runner.

Units, not the command: each test writes a small repository in a temporary folder (git init, so that
detect.Repo lists the files as git does) and calls the functions of the module directly.
"""
import importlib.util
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True  # keep __pycache__ out of the plugin directory
spec = importlib.util.spec_from_file_location("affected", ROOT / "plugins/sdd/scripts/affected.py")
affected = importlib.util.module_from_spec(spec)
spec.loader.exec_module(affected)
detect = affected.detect

PR_STEP = """\
on:
  pull_request:
    branches: [main]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: python3 -m unittest discover -s tests
"""


class RepoCase(unittest.TestCase):
    def repo(self, files):
        """A git repository with these files (path -> text), untracked, in a temporary folder."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(textwrap.dedent(text), encoding="utf-8")
        return detect.Repo(root)


class CiTests(RepoCase):
    def ci(self, workflow, base="main", commands=("python3 -m unittest discover -s tests",), extra=None,
           changed=("src/a.py",)):
        files = {".github/workflows/ci.yml": textwrap.dedent(workflow)}
        files.update(extra or {})
        return affected.ci_tests(self.repo(files), [base], list(commands), list(changed))

    def test_a_pull_request_step_counts(self):
        self.assertEqual(self.ci(PR_STEP), ".github/workflows/ci.yml")

    def test_trigger_forms(self):
        steps = PR_STEP.split("jobs:", 1)[1]
        for on in ("on: [push, pull_request]\n", '"on":\n  pull_request:\n', "on:\n  pull_request_target:\n",
                   "on:\n  - push\n  - pull_request\n"):
            with self.subTest(on=on):
                self.assertEqual(self.ci(on + "jobs:" + steps), ".github/workflows/ci.yml")

    def test_a_push_only_trigger_does_not_count(self):
        self.assertIsNone(self.ci("on: push\njobs:" + PR_STEP.split("jobs:", 1)[1]))

    def test_branch_filters(self):
        self.assertIsNone(self.ci(PR_STEP.replace("[main]", "[dev]")))
        self.assertIsNone(self.ci(PR_STEP.replace("branches: [main]", "branches-ignore: [main]")))
        self.assertEqual(self.ci(PR_STEP.replace("branches: [main]", "branches: ['rel/*', main]")),
                         ".github/workflows/ci.yml")

    def test_paths_count_only_with_a_changed_code_file(self):  # evaluated as GitHub does, on the real change
        paths = PR_STEP.replace("branches: [main]", "paths: ['src/**']")
        self.assertEqual(self.ci(paths, changed=["src/a.py"]), ".github/workflows/ci.yml")
        self.assertIsNone(self.ci(paths, changed=["lib/x.py"]))
        self.assertIsNone(self.ci(paths, changed=[]))

    def test_paths_star_stops_at_a_slash_and_double_star_does_not(self):
        self.assertIsNone(self.ci(PR_STEP.replace("branches: [main]", "paths: ['src/*.py']"), changed=["src/deep/x.py"]))
        self.assertEqual(self.ci(PR_STEP.replace("branches: [main]", "paths: ['**/*.py']"), changed=["pkg/sub/x.py"]),
                         ".github/workflows/ci.yml")

    def test_paths_negation(self):
        paths = PR_STEP.replace("branches: [main]", "paths: ['src/**', '!src/gen/**']")
        self.assertIsNone(self.ci(paths, changed=["src/gen/x.py"]))
        self.assertEqual(self.ci(paths, changed=["src/a.py"]), ".github/workflows/ci.yml")

    def test_paths_ignore_counts_when_a_code_file_is_not_ignored(self):
        ignore = PR_STEP.replace("branches: [main]", "paths-ignore: ['docs/**', '*.md']")
        self.assertEqual(self.ci(ignore, changed=["src/a.py"]), ".github/workflows/ci.yml")
        self.assertIsNone(self.ci(ignore, changed=["docs/x.md", "README.md"]))

    def test_types_must_include_opened_or_synchronize(self):
        types = PR_STEP.replace("branches: [main]", "types: [closed]")
        self.assertIsNone(self.ci(types))
        self.assertEqual(self.ci(PR_STEP.replace("branches: [main]", "types: [opened, labeled]")),
                         ".github/workflows/ci.yml")

    def test_commented_out_step_does_not_count(self):
        self.assertIsNone(self.ci(PR_STEP.replace("- run: python3", "# - run: python3")))

    def test_switched_off_and_allowed_to_fail_do_not_count(self):
        self.assertIsNone(self.ci(PR_STEP.replace("    runs-on:", "    if: false\n    runs-on:")))
        self.assertIsNone(self.ci(PR_STEP.replace("    runs-on:", "    continue-on-error: true\n    runs-on:")))
        self.assertIsNone(self.ci(PR_STEP.replace("    runs-on:", "    if: github.event_name == 'push'\n    runs-on:")))
        self.assertIsNone(self.ci(PR_STEP.replace("      - run:", "      - continue-on-error: true\n        run:")))
        self.assertIsNone(self.ci(PR_STEP.replace("      - run:", "      - if: github.ref == 'refs/heads/main'\n        run:")))

    def test_only_a_condition_known_to_hold_on_a_pull_request_counts(self):
        for cond, counts in (("${{ false }}", False), ("github.event_name == 'workflow_dispatch'", False),
                             ("vars.RUN_TESTS == 'true'", False), ("cancelled()", False), ("${{ !github.event.pull_request.draft }}", True),
                             ("${{ !cancelled() && needs.scope.outputs.kind != 'light' }}", True),
                             ("github.event_name == 'push' || github.event_name == 'pull_request'", True)):
            with self.subTest(cond=cond):
                found = self.ci(PR_STEP.replace("    runs-on:", f"    if: {cond}\n    runs-on:"))
                self.assertEqual(found is not None, counts)

    def test_filters_on_one_line_are_not_read_so_they_do_not_count(self):
        on = "on:\n  pull_request: {branches: [release]}\njobs:"
        self.assertIsNone(self.ci(on + PR_STEP.split("jobs:", 1)[1]))

    def test_commands_that_only_look_like_tests_do_not_count(self):
        for run in ("tox -e lint", "pipx install tox", "npm run test-types", "npm run test:types", "pytest || :"):
            with self.subTest(run=run):
                self.assertIsNone(self.ci(PR_STEP.replace("python3 -m unittest discover -s tests", run)))
        for run in ("tox", "npm run test:unit"):
            with self.subTest(run=run):
                self.assertIsNotNone(self.ci(PR_STEP.replace("python3 -m unittest discover -s tests", run)))

    def test_or_true_does_not_count(self):
        self.assertIsNone(self.ci(PR_STEP.replace("discover -s tests", "discover -s tests || true")))

    def test_install_steps_and_lint_do_not_count(self):
        self.assertIsNone(self.ci(PR_STEP.replace("python3 -m unittest discover -s tests", "pip install pytest")))
        self.assertIsNone(self.ci(PR_STEP.replace("python3 -m unittest discover -s tests", "npm install jest")))
        self.assertIsNone(self.ci(PR_STEP.replace("python3 -m unittest discover -s tests", "npm run lint")))

    def test_gradle_and_maven_wrappers_count_for_their_test_tasks(self):
        self.assertEqual(self.ci(PR_STEP.replace("python3 -m unittest discover -s tests", "./gradlew test")),
                         ".github/workflows/ci.yml")
        self.assertEqual(self.ci(PR_STEP.replace("python3 -m unittest discover -s tests", "./mvnw verify")),
                         ".github/workflows/ci.yml")
        self.assertIsNone(self.ci(PR_STEP.replace("python3 -m unittest discover -s tests", "./gradlew assemble")))

    def test_a_script_counts_when_it_runs_tests(self):
        run = PR_STEP.replace("python3 -m unittest discover -s tests", "./scripts/check.sh")
        self.assertEqual(self.ci(run, extra={"scripts/check.sh": "python3 -m unittest discover -s tests\n"}),
                         ".github/workflows/ci.yml")
        self.assertIsNone(self.ci(run, extra={"scripts/check.sh": "echo lint\n"}))
        self.assertIsNone(self.ci(run.replace("check.sh", "check-tests.sh")))  # a name alone is not enough

    def test_the_repositorys_own_command_counts(self):
        lint = PR_STEP.replace("python3 -m unittest discover -s tests", "make verify-all")
        self.assertEqual(self.ci(lint, commands=["make verify-all"]), ".github/workflows/ci.yml")

    def test_the_workflow_with_the_repositorys_command_is_named(self):
        other = {".github/workflows/a.yml": textwrap.dedent(PR_STEP.replace(
            "python3 -m unittest discover -s tests", "./scripts/check.sh")),
            "scripts/check.sh": "python3 -m unittest discover -s tests\n"}
        own = {".github/workflows/b.yml": textwrap.dedent(PR_STEP.replace(
            "python3 -m unittest discover -s tests", "make verify-all"))}
        self.assertEqual(self.ci(PR_STEP, extra={**other, **own}, commands=["make verify-all"]),
                         ".github/workflows/b.yml")

    def test_a_called_local_workflow_counts_when_it_tests(self):
        caller = """\
            on:
              pull_request:
            jobs:
              call:
                uses: ./.github/workflows/tests.yml
            """
        called = """\
            on: workflow_call
            jobs:
              unit:
                steps:
                  - run: python3 -m unittest discover -s tests
            """
        self.assertEqual(self.ci(caller, extra={".github/workflows/tests.yml": called}), ".github/workflows/ci.yml")
        self.assertIsNone(self.ci(caller, extra={".github/workflows/tests.yml": called.replace("unittest", "flake")}))

    def test_no_workflow_means_no_ci(self):
        self.assertIsNone(affected.ci_tests(self.repo({"README.md": "x\n"}), ["main"], [], []))

    def test_gitlab_jobs(self):
        job = "unit:\n  script:\n    - python3 -m unittest discover -s tests\n"

        def gitlab(text):
            return affected.ci_tests(self.repo({".gitlab-ci.yml": textwrap.dedent(text)}), ["main"], [], ["src/a.py"])

        self.assertEqual(gitlab(job), ".gitlab-ci.yml")
        self.assertEqual(gitlab(job + "  rules:\n    - if: $CI_PIPELINE_SOURCE == \"merge_request_event\"\n"),
                         ".gitlab-ci.yml")
        self.assertIsNone(gitlab(job + "  rules:\n    - if: $CI_PIPELINE_SOURCE == \"push\"\n"))
        self.assertIsNone(gitlab(job + "  allow_failure: true\n"))
        self.assertIsNone(gitlab(job + "  when: manual\n"))
        self.assertIsNone(gitlab(job + "  only: [main]\n"))
        self.assertIsNone(gitlab("." + job))
        self.assertIsNone(gitlab(job + "  rules:\n    - if: $CI_PIPELINE_SOURCE == \"merge_request_event\"\n"
                                 "      when: never\n    - when: always\n"))


class PickTests(RepoCase):
    def pick(self, files, changed, docs="docs", pattern=None):
        return affected.pick(self.repo(files), changed, pattern, docs)

    def test_a_python_import_over_several_lines_is_followed(self):
        files = {"pkg/__init__.py": "", "pkg/alpha.py": "A = 1\n", "pkg/beta.py": "B = 1\n", "pkg/gamma.py": "C = 1\n",
                 "tests/test_one.py": "from pkg import (  # the parts (all)\n    alpha,  # first, gamma\n    beta as b,\n)\n",
                 "tests/test_two.py": "from pkg import alpha, \\\n    beta\n"}
        for changed in ("pkg/alpha.py", "pkg/beta.py"):
            self.assertEqual(sorted(self.pick(files, [changed])[changed]), ["tests/test_one.py", "tests/test_two.py"])
        self.assertEqual(sorted(self.pick(files, ["pkg/gamma.py"])["pkg/gamma.py"]), [])

    def test_a_changed_test_is_its_own_test(self):
        self.assertEqual(self.pick({"tests/test_a.py": "x\n"}, ["tests/test_a.py"]), {"tests/test_a.py": ["tests/test_a.py"]})

    def test_an_import_picks_the_test(self):
        files = {"src/cart.py": "def total(): pass\n", "tests/test_totals.py": "from src.cart import total\n"}
        self.assertEqual(self.pick(files, ["src/cart.py"]), {"src/cart.py": ["tests/test_totals.py"]})

    def test_a_file_name_with_its_extension_is_a_mention(self):
        files = {"src/cart.py": "x\n", "tests/test_paths.py": "# reads cart.py and src/cart.py\n"}
        self.assertEqual(self.pick(files, ["src/cart.py"]), {"src/cart.py": ["tests/test_paths.py"]})

    def test_a_bare_word_is_not_a_mention(self):
        files = {"src/state.py": "x\n", "tests/test_other.py": "# the state of the app\n"}
        self.assertEqual(self.pick(files, ["src/state.py"]), {"src/state.py": []})

    def test_a_test_named_after_the_file_is_picked(self):
        files = {"src/cart.py": "x\n", "tests/test_cart.py": "def test_x(): pass\n"}
        self.assertEqual(self.pick(files, ["src/cart.py"]), {"src/cart.py": ["tests/test_cart.py"]})

    def test_two_steps_through_a_source_file(self):
        files = {"src/cart.py": "x\n", "src/checkout.py": "from src.cart import total\n",
                 "tests/test_checkout.py": "from src.checkout import pay\n"}
        self.assertEqual(self.pick(files, ["src/cart.py"]), {"src/cart.py": ["tests/test_checkout.py"]})

    def test_a_short_name_is_matched_only_in_its_folder(self):
        files = {"src/ui.py": "x\n", "tests/test_other.py": "# see ui.py\n"}
        self.assertEqual(self.pick(files, ["src/ui.py"]), {"src/ui.py": []})

    def test_a_deleted_file_is_followed_and_never_run(self):
        files = {"tests/test_gone.py": "from src.gone import x\n"}
        self.assertEqual(self.pick(files, ["src/gone.py"]), {"src/gone.py": ["tests/test_gone.py"]})

    def test_a_package_init_is_matched_by_the_package_import(self):
        files = {"src/pkg/__init__.py": "x\n", "tests/test_x.py": "from src.pkg import thing\n"}
        self.assertEqual(self.pick(files, ["src/pkg/__init__.py"]), {"src/pkg/__init__.py": ["tests/test_x.py"]})

    def test_a_javascript_import_with_a_dotted_name_matches_the_full_file(self):
        files = {"src/cart.service.ts": "x\n", "tests/cart.test.js": "import s from '../src/cart.service';\n"}
        self.assertEqual(self.pick(files, ["src/cart.service.ts"]), {"src/cart.service.ts": ["tests/cart.test.js"]})

    def test_a_helper_in_tests_picks_the_tests_that_import_it(self):
        files = {"tests/helpers.py": "def make(): pass\n", "tests/test_x.py": "from tests.helpers import make\n"}
        self.assertEqual(self.pick(files, ["tests/helpers.py"]), {"tests/helpers.py": ["tests/test_x.py"]})

    def test_documentation_is_left_out_and_is_not_a_user(self):
        self.assertEqual(self.pick({"docs/guide.md": "x\n", "README.md": "x\n"}, ["docs/guide.md", "README.md"]), {})
        self.assertEqual(self.pick({"src/cart.py": "x\n", "docs/guide.md": "see src/cart.py\n"}, ["src/cart.py"]),
                         {"src/cart.py": []})

    def test_a_changed_fixture_is_followed(self):
        files = {"tests/test_data.py": 'load("tests/fixtures/data.json")\n'}
        self.assertEqual(self.pick(files, ["tests/fixtures/data.json"]),
                         {"tests/fixtures/data.json": ["tests/test_data.py"]})

    def test_a_conftest_picks_every_test_below_it(self):
        files = {"tests/conftest.py": "x\n", "tests/test_a.py": "x\n", "tests/sub/test_b.py": "x\n"}
        self.assertEqual(self.pick(files, ["tests/conftest.py"]),
                         {"tests/conftest.py": ["tests/sub/test_b.py", "tests/test_a.py"]})

    def test_tests_in_a_skipped_folder_are_not_picked(self):
        files = {"src/a.py": "x\n", "examples/x_test.py": "from src.a import one\n"}
        self.assertEqual(self.pick(files, ["src/a.py"]), {"src/a.py": []})

    def test_the_configured_pattern_decides_what_a_test_is(self):
        files = {"tests/check_x.py": "x\n", "tests/test_y.py": "x\n"}
        self.assertEqual(self.pick(files, ["tests/check_x.py"], pattern="check_*.py, *_spec.py"),
                         {"tests/check_x.py": ["tests/check_x.py"]})
        self.assertTrue(affected.is_test("tests/test_y.py", "check_*.py"))  # the usual names still count
        self.assertFalse(affected.is_test("tests/helper.py", "check_*.py"))


def part(run, folder="", stack="any"):
    return {"run": run, "dir": folder, "source": "config", "stack": stack, "tool": None}


class PlanTests(RepoCase):
    def plan(self, files, run, tests=(), by_path=(), changed=(), base=None, test_one="", folder="", pattern=None):
        repo = self.repo(files)
        return affected.plan(repo, part(run, folder), list(tests), set(by_path), list(changed), base, test_one, pattern)

    def test_a_command_that_cannot_be_written_again_safely_runs_whole(self):
        script = '{"scripts": {"test": "webbuild && node --test"}}'
        for files, run in (({"Makefile": "test:\n\tcd backend && pytest\n"}, "make test"),
                           ({"Makefile": "test: build\n\tpytest\n"}, "make test"),
                           ({"package.json": script}, "npm run test"), ({}, "pytest tests/test_*.py")):
            with self.subTest(files=files, run=run):
                p = self.plan({**files, "tests/test_a.py": "x\n"}, run, tests=["tests/test_a.py"])
                self.assertEqual((p["kind"], p["runs"]), ("whole", [run]))

    def test_node_options_keep_their_values(self):
        p = self.plan({"test/a.test.js": "x\n"}, "node --test --test-reporter spec test/", tests=["test/a.test.js"])
        self.assertEqual(p["runs"], ["node --test --test-reporter spec test/a.test.js"])

    def test_unittest_without_a_start_folder_keeps_packages_importable(self):
        files = {"tests/__init__.py": "", "tests/test_a.py": "from .helper import x\n"}
        p = self.plan(files, "python3 -m unittest", tests=["tests/test_a.py"])
        self.assertEqual(p["runs"], ["python3 -m unittest discover -s . -p test_a.py"])

    def test_pytest_gets_the_files_and_loses_its_folder_argument(self):
        files = {"tests/test_a.py": "x\n", "tests/test_b.py": "x\n"}
        p = self.plan(files, "pytest -q tests", tests=["tests/test_b.py", "tests/test_a.py"])
        self.assertEqual((p["kind"], p["runs"]), ("files", ["pytest -q tests/test_a.py tests/test_b.py"]))
        self.assertEqual(p["files"], ["tests/test_a.py", "tests/test_b.py"])

    def test_an_option_value_that_is_a_path_is_kept(self):
        p = self.plan({"tests/test_a.py": "x\n"}, "pytest --rootdir tests -q", tests=["tests/test_a.py"])
        self.assertEqual(p["runs"], ["pytest --rootdir tests -q tests/test_a.py"])

    def test_pytest_quotes_a_file_with_a_space(self):
        p = self.plan({"tests/my test.py": "x\n"}, "pytest -q", tests=["tests/my test.py"])
        self.assertEqual(p["runs"], ["pytest -q 'tests/my test.py'"])

    def test_pytest_after_a_chain_keeps_the_chain_before_it(self):
        p = self.plan({"tests/test_a.py": "x\n"}, "pip --version && pytest -q", tests=["tests/test_a.py"])
        self.assertEqual(p["runs"], ["pip --version && pytest -q tests/test_a.py"])

    def test_pytest_with_cov_gets_no_cov(self):
        p = self.plan({"tests/test_a.py": "x\n"}, "pytest --cov=src -q", tests=["tests/test_a.py"])
        self.assertEqual(p["runs"], ["pytest --cov=src -q tests/test_a.py --no-cov"])

    def test_environment_settings_keep_the_runner_and_their_quoting(self):
        p = self.plan({"tests/test_a.py": "x\n"}, "A='b c' pytest -q", tests=["tests/test_a.py"])
        self.assertEqual(p["runs"], ["A='b c' pytest -q tests/test_a.py"])
        p = self.plan({"src/a.js": "x\n"}, "NODE_ENV=test npx jest", changed=["src/a.js"], base="abc")
        self.assertEqual(p["runs"], ["NODE_ENV=test npx jest --changedSince=abc --passWithNoTests --coverage=false"])
        p = self.plan({"src/a.js": "x\n"}, "cross-env A=1 jest", changed=["src/a.js"], base="abc")
        self.assertIn("jest --changedSince=abc", p["runs"][0])

    def test_no_picked_test_is_none(self):
        self.assertEqual(self.plan({"src/a.py": "x\n"}, "pytest -q")["kind"], "none")

    def test_a_runner_that_picks_by_itself_runs_as_it_is(self):
        for run in ("jest --changedSince origin/main", "nx affected -t test", "npx jest --changedSince=origin/main",
                    "vitest --changed=origin/main"):
            with self.subTest(run=run):
                p = self.plan({}, run, tests=["tests/x.test.js"])
                self.assertEqual((p["kind"], p["runs"]), ("own", [run]))

    def test_jest_follows_the_graph_of_changed_javascript(self):
        p = self.plan({"src/a.js": "x\n"}, "npx jest", changed=["src/a.js"], base="abc")
        self.assertEqual(p["runs"], ["npx jest --changedSince=abc --passWithNoTests --coverage=false"])
        self.assertIn("import the change", p["note"])

    def test_jest_by_path_for_what_the_graph_cannot_follow(self):
        p = self.plan({"src/a.test.js": "x\n"}, "npx jest", tests=["src/a.test.js"], by_path=["src/a.test.js"], base="abc")
        self.assertEqual(p["runs"], ["npx jest --passWithNoTests --coverage=false --runTestsByPath src/a.test.js"])

    def test_jest_without_changed_javascript_or_paths_is_none(self):
        self.assertEqual(self.plan({}, "npx jest", changed=["README.txt"], base="abc")["kind"], "none")

    def test_npm_script_gets_the_arguments_after_a_separator(self):
        files = {"package.json": '{"scripts": {"test": "jest"}}', "src/a.js": "x\n"}
        p = self.plan(files, "npm run test", changed=["src/a.js"], base="abc")
        self.assertEqual(p["runs"], ["npm run test -- --changedSince=abc --passWithNoTests --coverage=false"])

    def test_a_chain_before_jest_gets_the_arguments_at_its_end(self):
        p = self.plan({"src/a.js": "x\n"}, "tsc --noEmit && jest", changed=["src/a.js"], base="abc")
        self.assertEqual(p["runs"], ["tsc --noEmit && jest --changedSince=abc --passWithNoTests --coverage=false"])

    def test_vitest_uses_changed_and_no_coverage(self):
        p = self.plan({"src/a.js": "x\n"}, "npx vitest run", changed=["src/a.js"], base="abc")
        self.assertEqual(p["runs"], ["npx vitest run --changed=abc --passWithNoTests --coverage.enabled=false"])

    def test_unknown_runners_run_whole(self):
        for run in ("cargo test", "./run-tests.sh", "jest && echo done"):
            with self.subTest(run=run):
                p = self.plan({}, run, tests=["src/a.test.js"])
                self.assertEqual((p["kind"], p["runs"]), ("whole", [run]))

    def test_a_makefile_variable_in_the_recipe_runs_whole(self):
        files = {"Makefile": "test:\n\t$(BIN)/jest\n", "src/a.js": "x\n"}
        p = self.plan(files, "make test", changed=["src/a.js"], base="abc")
        self.assertEqual(p["kind"], "whole")

    def test_unittest_keeps_the_interpreter_and_the_folder_of_the_command(self):
        files = {"tests/test_a.py": "x\n", "tests/sub/__init__.py": "", "tests/sub/test_b.py": "x\n",
                 "tests/deep/test_c.py": "x\n"}
        tests = ["tests/test_a.py", "tests/sub/test_b.py", "tests/deep/test_c.py"]
        p = self.plan(files, ".venv/bin/python -m unittest discover -s tests -t .", tests=tests)
        self.assertEqual(p["runs"], [  # one per file, in path order
            ".venv/bin/python -m unittest discover -s tests/deep -p test_c.py -t .",
            ".venv/bin/python -m unittest discover -s tests -p test_b.py -t .",
            ".venv/bin/python -m unittest discover -s tests -p test_a.py -t .",
        ])

    def test_node_test_keeps_everything_up_to_its_flag(self):
        p = self.plan({"test/a.test.js": "x\n"}, "node --import tsx --test --test-reporter=spec", tests=["test/a.test.js"])
        self.assertEqual(p["runs"], ["node --import tsx --test --test-reporter=spec test/a.test.js"])

    def test_go_runs_the_changed_packages_and_their_importers(self):
        files = {"go.mod": "module example.com/m\n", "pkg/a/a.go": "package a\n",
                 "pkg/b/b.go": 'package b\nimport "example.com/m/pkg/a"\n'}
        p = self.plan(files, "go test ./...", changed=["pkg/a/a.go"])
        self.assertEqual(p["runs"], ["go test ./pkg/a ./pkg/b"])

    def test_go_importers_are_followed_to_a_fixpoint_and_the_root_package_counts(self):
        files = {"go.mod": "module example.com/m\n", "main.go": "package main\n",
                 "pkg/a/a.go": "package a\n", "pkg/b/b.go": 'package b\nimport "example.com/m/pkg/a"\n',
                 "cmd/c/c.go": 'package c\nimport "example.com/m/pkg/b"\n'}
        self.assertEqual(self.plan(files, "go test ./...", changed=["main.go"])["runs"], ["go test ."])
        self.assertEqual(self.plan(files, "go test ./...", changed=["pkg/a/a.go"])["runs"],
                         ["go test ./cmd/c ./pkg/a ./pkg/b"])

    def test_go_module_in_a_subfolder_and_deleted_or_data_files(self):
        files = {"svc/go.mod": "module example.com/m/svc\n", "svc/pkg/a/a.go": "package a\n",
                 "svc/cmd/main.go": 'package main\nimport "example.com/m/svc/pkg/a"\n',
                 "svc/pkg/b/b.go": 'package b\nimport "example.com/m/svc/pkg/gone"\n',
                 "svc/pkg/a/testdata/x.txt": "data\n"}
        self.assertEqual(self.plan(files, "go test ./...", changed=["svc/pkg/a/testdata/x.txt"])["runs"],
                         ["go test ./svc/cmd ./svc/pkg/a"])
        self.assertEqual(self.plan(files, "go test ./...", changed=["svc/pkg/gone/gone.go"])["runs"],
                         ["go test ./svc/pkg/b"])

    def test_go_without_a_wildcard_runs_whole(self):
        self.assertEqual(self.plan({"pkg/a/a.go": "x\n"}, "go test ./pkg/a", changed=["pkg/a/a.go"])["kind"], "whole")

    def test_the_test_one_command_runs_once_per_file_that_fits_the_pattern(self):
        p = self.plan({}, "pytest", tests=["tests/test_a.py", "tests/test_b.py"], test_one="python3 {file}")
        self.assertEqual(p["runs"], ["python3 tests/test_a.py", "python3 tests/test_b.py"])

    def test_tests_that_do_not_fit_the_pattern_use_the_runner_of_their_part(self):
        files = {"web/src/x.spec.ts": "x\n", "web/src/y.test.js": "x\n"}
        p = self.plan(files, "npx jest", tests=["web/src/x.spec.ts", "web/src/y.test.js"],
                      by_path=["web/src/y.test.js"], folder="web", test_one="npx vitest run {file}", pattern="*.spec.ts")
        self.assertEqual(p["runs"], ["cd .. && npx vitest run web/src/x.spec.ts", "npx jest --passWithNoTests --coverage=false --runTestsByPath src/y.test.js"])

    def test_a_test_with_no_runner_here_is_named_in_the_reason(self):
        p = self.plan({}, "npx jest", tests=["src/y.test.js"], test_one="npx vitest run {file}", pattern="*.spec.ts")
        self.assertEqual((p["kind"], p["runs"]), ("none", []))
        self.assertEqual(p["note"], "no runner here for 1 test files")

    def test_a_makefile_recipe_is_read(self):
        files = {"Makefile": "test:\n\tpytest -q\n", "tests/test_a.py": "x\n"}
        self.assertEqual(self.plan(files, "make test", tests=["tests/test_a.py"])["runs"], ["pytest -q tests/test_a.py"])

    def test_a_script_is_read_from_package_json(self):
        p = self.plan({"package.json": '{"scripts": {"test": "pytest -q"}}', "tests/test_a.py": "x\n"},
                      "npm run test", tests=["tests/test_a.py"])
        self.assertEqual(p["runs"], ["pytest -q tests/test_a.py"])


class HelperTests(RepoCase):
    def test_a_runner_is_found_after_its_wrappers(self):
        self.assertEqual(affected.runner_of("npx --no-install jest -w 2")[0], "jest")
        self.assertEqual(affected.runner_of("poetry run pytest -q")[0], "pytest")
        self.assertEqual(affected.runner_of("python3 -m unittest discover")[0], "unittest")
        self.assertEqual(affected.runner_of("go test ./...")[0], "go")
        self.assertIsNone(affected.runner_of("echo hi")[0])

    def test_the_last_command_of_a_chain_is_the_runner(self):
        self.assertEqual(affected.split_last("tsc && jest"), ("tsc", "jest"))

    def test_none_is_what_a_runner_reports_when_it_found_nothing(self):
        self.assertTrue(affected.reports_none("python3 -m unittest", 0, "Ran 0 tests in 0.0s\n\nOK", {"passed": 0, "failed": 0}))
        self.assertTrue(affected.reports_none("jest", 0, "No tests found, exiting with code 0", None))
        self.assertFalse(affected.reports_none("npm test", 1, "No tests found\nb: assertion failed", None))
        self.assertFalse(affected.reports_none("python3 -m unittest", 1, "Ran 0 tests in 0s\nFAILED (errors=1)",
                                               {"passed": 0, "failed": 1}))
        self.assertTrue(affected.reports_none("pytest", 5, "no tests ran", None))
        self.assertTrue(affected.reports_none("python3 -m unittest", 5, "", None))
        self.assertFalse(affected.reports_none("pytest", 0, "3 passed in 0.1s", {"passed": 3, "failed": 0}))
        self.assertFalse(affected.reports_none("go test", 1, "ok  \tpkg/a\nno test files\nFAIL\tpkg/b", None))
        self.assertFalse(affected.reports_none("pytest", 1, "no tests found\n1 failed", {"passed": 0, "failed": 1}))

    def test_a_single_file_runs_with_its_part_runner(self):
        repo = self.repo({"tests/test_a.py": "x\n"})
        self.assertEqual(affected.single_file(repo, [part("python3 -m unittest discover -s tests")], "tests/test_a.py"),
                         ("", "python3 -m unittest discover -s tests -p test_a.py", ""))
        folder, cmd, why = affected.single_file(repo, [part("cargo test")], "tests/test_a.py")
        self.assertIsNone(cmd)
        self.assertIn("cannot run one test file", why)

    def test_a_go_folder_name_is_quoted(self):
        repo = self.repo({"go.mod": "module m\n", "a;touch x;b/x_test.go": "package x\n"})
        self.assertEqual(affected.single_file(repo, [part("go test ./...")], "a;touch x;b/x_test.go")[1],
                         "go test -v './a;touch x;b'")

    def test_a_go_file_runs_its_own_package_verbosely(self):
        repo = self.repo({"go.mod": "module example.com/m\n", "pkg/a/a_test.go": "package a\n",
                          "pkg/b/b.go": 'package b\nimport "example.com/m/pkg/a"\n'})
        self.assertEqual(affected.single_file(repo, [part("go test ./...")], "pkg/a/a_test.go"),
                         ("", "go test -v ./pkg/a", ""))

    def test_dependency_files_are_named(self):
        self.assertEqual(affected.dependency_files(["package-lock.json", "src/a.py", "web/requirements-dev.txt"]),
                         ["package-lock.json", "web/requirements-dev.txt"])


if __name__ == "__main__":
    unittest.main()
