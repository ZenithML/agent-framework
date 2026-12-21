"""End-to-end tests for `sdd-bench mine` (requirements Stories 1 to 4; design Test Scenarios for T4).

Every test runs the CLI in a subprocess against a temporary git repository built by the test. Fixture
repositories are shared per class (mine only reads them); squash-style commits end their subject in (#N).
"""
import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/bench/scripts"))
from bench import validate  # noqa: E402

CLI = ROOT / "plugins/bench/scripts/sdd-bench"
CMD = "python -m pytest {tests}"
REPO = "acme/widgets"


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                            check=True, capture_output=True, text=True)
    return result.stdout.strip()


class Repo:
    """A temporary git repository whose HEAD is main."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", str(self.path)], check=True)
        subprocess.run(["git", "-C", str(self.path), "symbolic-ref", "HEAD", "refs/heads/main"],
                       check=True)

    def commit(self, subject, files=None, delete=(), chmod=()):
        for rel, data in (files or {}).items():
            target = self.path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        for rel in delete:
            (self.path / rel).unlink()
        for rel in chmod:
            os.chmod(self.path / rel, 0o755)
        git(self.path, "add", "-A")
        git(self.path, "commit", "-q", "--allow-empty", "-m", subject)
        return git(self.path, "rev-parse", "HEAD")

    def head(self):
        return git(self.path, "rev-parse", "HEAD")

    def parent(self, rev="HEAD"):
        return git(self.path, "rev-parse", f"{rev}^1")


def ledger(profile):
    payload = base64.b64encode(json.dumps({"v": 1, "e": [{"p": profile}]}).encode()).decode()
    return f"<!-- sdd-ledger:v1:{payload} -->"


def pr(number, title="feat: t", body="", merged="2026-01-02T00:00:00Z"):
    return {"number": number, "title": title, "body": body, "created_at": "2026-01-01T00:00:00Z",
            "merged_at": merged, "commits": 1, "additions": 1, "deletions": 0,
            "ci_failed_commits": None}


def write_prs(path, prs, repo=REPO):
    obj = {"schema": "sdd-bench/prs@1", "repo": repo, "since": "2025-12-01T00:00:00Z",
           "collected_at": "2026-02-01T00:00:00Z", "prs": prs}
    Path(path).write_text(json.dumps(obj), encoding="utf-8")
    return str(path)


def cli(*args, cwd=None):
    result = subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True,
                            cwd=cwd)
    return result.returncode, result.stdout, result.stderr


class MineCase(unittest.TestCase):
    """A temp folder per test (self.tmp) and a helper that runs mine and reads its candidates."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def prs(self, prs, name="prs.json", repo=REPO):
        return write_prs(self.tmp / name, prs, repo)

    def mine(self, prs, clone, *extra, out="c.jsonl", test_cmd=CMD):
        out_path = str(self.tmp / out)
        args = ["mine", self.prs(prs), "--clone", str(clone), "--out", out_path]
        if test_cmd is not None:
            args += ["--test-cmd", test_cmd]
        code, stdout, stderr = cli(*args, *extra)
        return code, stdout, stderr, out_path

    def tasks(self, path):
        text = Path(path).read_text(encoding="utf-8")
        return [json.loads(line) for line in text.split("\n") if line]


class NonUtf8Tests(MineCase):
    """Bytes that are not utf-8 survive mine and then validate's patch application unchanged."""

    def test_hidden_tests_apply_with_the_original_bytes(self):
        repo = Repo(self.tmp / "r")
        repo.commit("init", {"src/x.py": "x = 0\n"})
        content = b"# caf\xe9\ndef test_x(): pass\n"
        repo.commit("feat: add x (#1)", {"src/x.py": "x = 1\n", "tests/test_x.py": content})
        code, _, err, path = self.mine([pr(1, "feat: add x")], repo.path)
        self.assertEqual(code, 0, err)
        task = self.tasks(path)[0]
        work = self.tmp / "w"
        subprocess.run(["git", "clone", "-q", str(repo.path), str(work)], check=True)
        git(work, "checkout", "-q", "--detach", task["base_commit"])
        code, out = validate.run_process(["git", "apply", "--whitespace=nowarn", "-"], cwd=work,
                                         timeout=30, stdin_text=task["hidden_tests"])
        self.assertEqual(code, 0, out)
        self.assertEqual((work / "tests/test_x.py").read_bytes(), content)

    def test_patch_bytes_helper(self):
        self.assertEqual(validate.patch_bytes("caf\udce9 \u00e9"), b"caf\xe9 \xc3\xa9")
        self.assertEqual(validate.patch_bytes("a\ud800b"), "a\ud800b".encode("utf-8", "surrogatepass"))
        self.assertEqual(validate.patch_bytes("\udce9\ud800"), b"\xe9\xed\xa0\x80")


class BasicTests(MineCase):
    @classmethod
    def setUpClass(cls):
        cls._shared = tempfile.TemporaryDirectory()
        cls.repo = Repo(Path(cls._shared.name) / "r")
        cls.root_sha = cls.repo.commit("init", {"src/x.py": "x = 0\n", "tests/test_y.py": "y\n",
                                                "README.md": "readme\n"})
        cls.squash = cls.repo.commit("feat: add x (#1)", {"src/x.py": "x = 1\n",
                                                          "tests/test_x.py": "def test_x(): pass\n"})
        # renames are split: tests/test_a.py becomes tests/test_b.py
        cls.repo.commit("add a", {"src/a.py": "a = 0\n", "tests/test_a.py": "def test_a(): pass\n"})
        git(cls.repo.path, "mv", "tests/test_a.py", "tests/test_b.py")
        cls.rename = cls.repo.commit("fix: rename (#2)", {"src/a.py": "a = 1\n"})
        # a merge commit with two parents: the first parent is the base
        git(cls.repo.path, "checkout", "-q", "-b", "side")
        cls.repo.commit("side work", {"src/m.py": "m = 1\n", "tests/test_m.py": "def test_m(): pass\n"})
        git(cls.repo.path, "checkout", "-q", "main")
        cls.repo.commit("main work", {"src/other.py": "o = 1\n"})
        cls.merge_parent = cls.repo.head()
        git(cls.repo.path, "merge", "-q", "--no-ff", "-m", "feat: merged (#9)", "side")
        cls.merge = cls.repo.head()

    @classmethod
    def tearDownClass(cls):
        cls._shared.cleanup()

    def test_candidate_task_has_every_field(self):
        body = f"Add the x feature.\n\n{ledger('standard')}"
        code, out, _, path = self.mine([pr(1, "feat: add x", body)], self.repo.path)
        self.assertEqual((code, out), (0, "Mined 1 candidate tasks (0 skipped)\n"))
        (task,) = self.tasks(path)
        self.assertEqual(task["schema"], "sdd-bench/task@1")
        self.assertEqual(task["id"], "org/widgets#1")
        self.assertEqual(task["source"], {"adapter": "org", "dataset": REPO})
        self.assertEqual(task["repo"], "https://github.com/acme/widgets.git")
        self.assertEqual(task["base_commit"], self.root_sha)
        self.assertEqual(task["prompt"], "add x\n\nAdd the x feature.")
        self.assertEqual(task["prompt_kind"], "feature")
        self.assertEqual(task["env"], {"setup": "true"})
        self.assertEqual(task["test_cmd"], CMD)
        self.assertIn("tests/test_x.py", task["hidden_tests"])
        self.assertNotIn("src/x.py", task["hidden_tests"])
        self.assertIn("src/x.py", task["reference_patch"])
        self.assertEqual(task["fail_to_pass"], ["tests/test_x.py"])
        self.assertEqual(task["pass_to_pass"], ["tests/test_y.py"])
        self.assertEqual(task["tags"], ["org", "sdd-standard"])
        self.assertEqual(task["size"], "small")
        self.assertEqual(task["created_at"], "2026-01-02T00:00:00Z")
        self.assertEqual(task["review"], "pending")
        code, out, _ = cli("check", path)
        self.assertEqual((code, out), (0, "OK: 1 tasks\n"))

    def test_renames_are_split(self):
        _, _, _, path = self.mine([pr(2, "fix: rename")], self.repo.path)
        (task,) = self.tasks(path)
        self.assertEqual(task["fail_to_pass"], ["tests/test_b.py"])
        self.assertNotIn("tests/test_a.py", task["pass_to_pass"])
        self.assertIn("tests/test_x.py", task["pass_to_pass"])
        self.assertIn("tests/test_a.py", task["hidden_tests"])  # the deletion is in the patch

    def test_merge_commit_uses_its_first_parent(self):
        _, _, _, path = self.mine([pr(9, "feat: merged")], self.repo.path)
        (task,) = self.tasks(path)
        self.assertEqual(task["base_commit"], self.merge_parent)
        self.assertEqual(task["fail_to_pass"], ["tests/test_m.py"])

    def test_tasks_come_in_number_order(self):
        _, out, _, path = self.mine([pr(9, "feat: merged"), pr(1, "feat: add x")], self.repo.path)
        self.assertEqual([t["id"] for t in self.tasks(path)], ["org/widgets#1", "org/widgets#9"])

    def test_p2p_none_gives_an_empty_list(self):
        _, _, _, path = self.mine([pr(1, "feat: add x")], self.repo.path, "--p2p", "none")
        self.assertEqual(self.tasks(path)[0]["pass_to_pass"], [])

    def test_review_sheet_lists_the_candidates(self):
        sheet = self.tmp / "out" / "r.md"
        _, _, _, path = self.mine([pr(1, "feat: add x", "Add the x feature."), pr(2, "fix: rename")],
                                  self.repo.path, "--review", str(sheet))
        text = sheet.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Review: acme/widgets\n"))
        self.assertEqual(text.count("Status: pending\n"), 2)
        self.assertIn("## org/widgets#1\nStatus: pending\nSource: #1 feat: add x\n"
                      "<!-- prompt -->\nadd x\n\nAdd the x feature.\n<!-- /prompt -->\n", text)
        self.assertIn("## org/widgets#2\n", text)

    def test_mine_leaves_the_clone_untouched(self):
        (self.repo.path / "src" / "x.py").write_text("dirty\n")
        (self.repo.path / "untracked.txt").write_text("u\n")
        try:
            before = (git(self.repo.path, "status", "--porcelain"), self.repo.head())
            self.mine([pr(1, "feat: add x")], self.repo.path, "--review", str(self.tmp / "r.md"))
            after = (git(self.repo.path, "status", "--porcelain"), self.repo.head())
        finally:
            git(self.repo.path, "checkout", "--", "src/x.py")
            (self.repo.path / "untracked.txt").unlink()
        self.assertEqual(before, after)
        self.assertIn("src/x.py", before[0])

    def test_existing_files_are_replaced_and_parents_created(self):
        out = self.tmp / "new" / "dir" / "c.jsonl"
        out.parent.mkdir(parents=True)
        out.write_text("old\n")
        code, _, _, path = self.mine([pr(1, "feat: add x")], self.repo.path,
                                     out="new/dir/c.jsonl")
        self.assertEqual(code, 0)
        self.assertEqual(len(self.tasks(path)), 1)


class SkipTests(MineCase):
    @classmethod
    def setUpClass(cls):
        cls._shared = tempfile.TemporaryDirectory()
        cls.repo = Repo(Path(cls._shared.name) / "r")
        r = cls.repo
        r.commit("chore: root (#3)", {"tests/test_b.py": "b\n", "tests/test_d.py": "d1\n",
                                      "src/b.py": "b = 0\n", "src/d.sh": "echo d\n",
                                      "src/a.py": "a = 0\n", "src/c.py": "c = 0\n"})
        r.commit('Revert "feat: a (#9)" (#2)', {"src/a.py": "a = 2\n"})
        r.commit("fix: a (#4)", {"src/a.py": "a = 1\n"})
        r.commit("test: a (#5)", {"tests/test_a.py": "a\n", "README.md": "doc\n"})
        r.commit("fix: b (#6)", {"src/b.py": "b = 1\n"}, delete=["tests/test_b.py"])
        r.commit("feat: c (#7)", {"tests/test_c.py": b"\x00\x01\x02", "src/c.py": "c = 1\n"})
        r.commit("fix: d (#8)", {"tests/test_d.py": "d2\n"}, chmod=["src/d.sh"])
        r.commit("docs: readme (#10)", {"README.md": "changed\n"})

    @classmethod
    def tearDownClass(cls):
        cls._shared.cleanup()

    def test_ineligible_pull_requests_are_skipped_with_reasons(self):
        prs = [pr(n, "feat: t") for n in range(1, 9)]
        code, out, _, path = self.mine(prs, self.repo.path)
        self.assertEqual(code, 0)
        self.assertEqual(out, "".join(f"SKIPPED: #{n}: {reason}\n" for n, reason in [
            (1, "no squash commit"), (2, "revert"), (3, "root commit"), (4, "no test change"),
            (5, "tests only"), (6, "no test file left"), (7, "test patch has no text diff"),
            (8, "reference patch has no text diff")]) + "Mined 0 candidate tasks (8 skipped)\n")
        self.assertEqual(Path(path).read_text(), "")

    def test_docs_only_pull_request_is_no_test_change(self):
        code, out, _, _ = self.mine([pr(10, "docs: readme")], self.repo.path)
        self.assertEqual(out, "SKIPPED: #10: no test change\nMined 0 candidate tasks (1 skipped)\n")

    def test_revert_comes_before_root_commit(self):
        repo = Repo(self.tmp / "rev")
        repo.commit('Revert "feat: a (#9)" (#1)', {"src/a.py": "a\n", "tests/test_a.py": "t\n"})
        code, out, _, _ = self.mine([pr(1)], repo.path)
        self.assertEqual(out, "SKIPPED: #1: revert\nMined 0 candidate tasks (1 skipped)\n")

    def test_no_test_file_left_comes_before_no_text_diff(self):
        repo = Repo(self.tmp / "del")
        repo.commit("init", {"src/a.py": "a = 0\n", "tests/test_a.py": b"\x00\x01"})
        repo.commit("fix: a (#1)", {"src/a.py": "a = 1\n"}, delete=["tests/test_a.py"])
        code, out, _, _ = self.mine([pr(1)], repo.path)
        self.assertEqual(out, "SKIPPED: #1: no test file left\nMined 0 candidate tasks (1 skipped)\n")

    def test_zero_candidates_creates_folders_and_an_empty_file(self):
        code, out, _, path = self.mine([pr(4, "fix: a")], self.repo.path, out="new/dir/c.jsonl")
        self.assertEqual(code, 0)
        self.assertEqual(out, "SKIPPED: #4: no test change\nMined 0 candidate tasks (1 skipped)\n")
        self.assertEqual(Path(path).read_text(), "")

    def test_zero_candidates_writes_an_empty_sheet_when_asked(self):
        sheet = self.tmp / "r.md"
        self.mine([pr(4, "fix: a")], self.repo.path, "--review", str(sheet))
        self.assertNotIn("## ", sheet.read_text())


class PromptTests(MineCase):
    @classmethod
    def setUpClass(cls):
        cls._shared = tempfile.TemporaryDirectory()
        cls.repo = Repo(Path(cls._shared.name) / "r")
        r = cls.repo
        r.commit("init", {"src/x.py": "x = 0\n", "docs/old/requirements.md": "old\n"})
        r.commit("feat: desc (#10)", {"src/x.py": "x = 1\n", "tests/test_x.py": "t\n"})
        r.commit("feat: spec (#41)", {
            "docs/specs/x/requirements.md": "**Status:** Approved\n**Last Updated:** today\n"
                                            "# Spec x\n\nWant it.\n",
            "src/x.py": "x = 2\n", "tests/test_x.py": "t2\n"})
        r.commit("feat: two specs (#42)", {
            "docs/a/requirements.md": "a\n", "docs/b/requirements.md": "b\n",
            "src/x.py": "x = 3\n", "tests/test_x.py": "t3\n"})
        r.commit("feat: deleted spec (#43)", {"src/x.py": "x = 4\n", "tests/test_x.py": "t4\n"},
                 delete=["docs/old/requirements.md"])

    @classmethod
    def tearDownClass(cls):
        cls._shared.cleanup()

    def prompts(self, prs):
        _, _, _, path = self.mine(prs, self.repo.path)
        return {t["id"]: t["prompt"] for t in self.tasks(path)}

    def test_description_prompt_drops_code_and_paths(self):
        body = "\n".join([
            "Adds the greeting.", "", ledger("standard"), "```py", "print('secret')", "```",
            "Call `run()` to greet.", "Edit src/x.py to see.", "| a | b |", "",
            "## Verification", "- ran the tests", "_Requested by someone"])
        prompts = self.prompts([pr(10, "feat(ui)!: greet users", body)])
        self.assertEqual(prompts["org/widgets#10"],
                         "greet users\n\nAdds the greeting.\n\nCall to greet.\nEdit to see.")

    def test_empty_description_falls_back_to_the_title(self):
        self.assertEqual(self.prompts([pr(10, "feat: greet users", "")])["org/widgets#10"],
                         "greet users")

    def test_spec_prompt_is_used_when_one_requirements_file_changed(self):
        prompts = self.prompts([pr(41, "feat: spec", "Ignored body.")])
        self.assertEqual(prompts["org/widgets#41"], "# Spec x\n\nWant it.")

    def test_spec_branch_needs_exactly_one_added_or_modified_requirements_file(self):
        prompts = self.prompts([pr(42, "feat: two specs", "Two specs."),
                                pr(43, "feat: deleted spec", "Deleted one.")])
        self.assertEqual(prompts["org/widgets#42"], "two specs\n\nTwo specs.")
        self.assertEqual(prompts["org/widgets#43"], "deleted spec\n\nDeleted one.")


class DetailTests(MineCase):
    @classmethod
    def setUpClass(cls):
        cls._shared = tempfile.TemporaryDirectory()
        cls.repo = Repo(Path(cls._shared.name) / "r")
        cls.repo.commit("init", {"README.md": "r\n"})
        for number, lines in ((21, 49), (22, 50), (23, 299), (24, 300)):
            cls.repo.commit(f"feat: size {number} (#{number})", {
                f"src/n{number}.txt": "".join(f"line {i}\n" for i in range(lines)),
                f"src/n{number}.bin": b"\x00\x01\x02\x03",
                f"tests/test_n{number}.py": "t\n"})

    @classmethod
    def tearDownClass(cls):
        cls._shared.cleanup()

    def test_size_kind_tags_and_created_at(self):
        prs = [pr(21, "fix: x", ledger("strict"), "2026-03-01T10:00:00Z"),
               pr(22, "feat(y)!: z", "<!-- sdd-ledger:v1:!!! -->", "2026-03-02T10:00:00+00:00"),
               pr(23, "fix: x", "", "2026-03-03T10:00:00Z"),
               pr(24, "feat(y)!: z", "", "2026-03-04T10:00:00Z")]
        code, _, _, path = self.mine(prs, self.repo.path)
        self.assertEqual(code, 0)
        tasks = self.tasks(path)
        self.assertEqual([t["size"] for t in tasks], ["small", "medium", "medium", "large"])
        self.assertEqual([t["prompt_kind"] for t in tasks], ["issue", "feature", "issue", "feature"])
        self.assertEqual([t["tags"] for t in tasks],
                         [["org", "sdd-strict"], ["org", "ledger-unreadable"], ["org"], ["org"]])
        self.assertEqual([t["created_at"] for t in tasks],
                         ["2026-03-01T10:00:00Z", "2026-03-02T10:00:00+00:00",
                          "2026-03-03T10:00:00Z", "2026-03-04T10:00:00Z"])
        self.assertEqual(cli("check", path)[0], 0)

    def test_p2p_default_lists_other_test_files_and_none_empties_it(self):
        _, _, _, path = self.mine([pr(24, "fix: x")], self.repo.path)
        self.assertEqual(self.tasks(path)[0]["pass_to_pass"],
                         ["tests/test_n21.py", "tests/test_n22.py", "tests/test_n23.py"])
        _, _, _, path = self.mine([pr(24, "fix: x")], self.repo.path, "--p2p", "none")
        self.assertEqual(self.tasks(path)[0]["pass_to_pass"], [])


class EnvTests(MineCase):
    @classmethod
    def setUpClass(cls):
        cls._shared = tempfile.TemporaryDirectory()
        cls.repo = Repo(Path(cls._shared.name) / "r")
        cls.repo.commit("init", {"src/x.py": "x = 0\n"})
        cls.repo.commit("feat: x (#1)", {"src/x.py": "x = 1\n", "tests/test_x.py": "t\n"})

    @classmethod
    def tearDownClass(cls):
        cls._shared.cleanup()

    def env_map(self, entry, name="env.json"):
        path = self.tmp / name
        path.write_text(json.dumps({REPO: entry}), encoding="utf-8")
        return str(path)

    def one(self, *extra, test_cmd=CMD):
        _, _, _, path = self.mine([pr(1)], self.repo.path, *extra, test_cmd=test_cmd)
        return self.tasks(path)[0]

    def test_map_only_environment(self):
        task = self.one("--env-map", self.env_map({"env": {"setup": "make"}, "test_cmd": "t {tests}"}),
                        test_cmd=None)
        self.assertEqual((task["env"], task["test_cmd"]), ({"setup": "make"}, "t {tests}"))

    def test_default_environment_is_setup_true(self):
        task = self.one()
        self.assertEqual((task["env"], task["test_cmd"]), ({"setup": "true"}, CMD))

    def test_map_entry_without_env_uses_the_default(self):
        task = self.one("--env-map", self.env_map({"test_cmd": "t {tests}"}), test_cmd=None)
        self.assertEqual(task["env"], {"setup": "true"})

    def test_flags_override_the_env_map(self):
        env_map = self.env_map({"env": {"setup": "make"}, "test_cmd": "t {tests}"})
        task = self.one("--env-map", env_map, "--image", "img", "--workdir", "/w",
                        test_cmd="run {tests}")
        self.assertEqual((task["env"], task["test_cmd"]),
                         ({"image": "img", "workdir": "/w"}, "run {tests}"))

    def test_setup_flag_overrides_the_map_env(self):
        task = self.one("--env-map", self.env_map({"env": {"setup": "make"}}), "--setup", "pip i")
        self.assertEqual(task["env"], {"setup": "pip i"})

    def test_empty_flag_values_are_refused(self):
        for flags in (["--setup", ""], ["--image", "", "--workdir", "/w"],
                      ["--image", "i", "--workdir", ""]):
            with self.subTest(flags=flags):
                code, out, _, path = self.mine([pr(1)], self.repo.path, *flags, test_cmd="run {tests}")
                self.assertEqual(code, 2)
                self.assertTrue(out.startswith("error: env "), out)
                self.assertFalse(os.path.exists(path))
        _, out, _, _ = self.mine([pr(1)], self.repo.path, "--setup", "", test_cmd="run {tests}")
        self.assertEqual(out, "error: env setup must be a non-empty string\n")


class PatternAndBranchTests(MineCase):
    @classmethod
    def setUpClass(cls):
        cls._shared = tempfile.TemporaryDirectory()
        cls.repo = Repo(Path(cls._shared.name) / "r")
        git(cls.repo.path, "symbolic-ref", "HEAD", "refs/heads/trunk")
        config = {"test": {"filePattern": " spec/** , "}, "branching": {"mainBranch": "trunk"}}
        cls.repo.commit("init", {".claude/sdd/config.json": json.dumps(config), "src/t.py": "t = 0\n"})
        cls.repo.commit("feat: t (#31)", {"src/t.py": "t = 1\n", "spec/t.rb": "spec\n"})
        git(cls.repo.path, "checkout", "-q", "-b", "main")
        cls.repo.commit("feat: u (#32)", {"src/u.py": "u = 1\n", "tests/check_u.py": "chk\n"})
        git(cls.repo.path, "checkout", "-q", "trunk")

    @classmethod
    def tearDownClass(cls):
        cls._shared.cleanup()

    def test_config_patterns_and_branch_are_used(self):
        code, out, _, path = self.mine([pr(31), pr(32)], self.repo.path)
        self.assertEqual(code, 0)
        self.assertEqual(out, "SKIPPED: #32: no squash commit\nMined 1 candidate tasks (1 skipped)\n")
        (task,) = self.tasks(path)
        self.assertEqual(task["fail_to_pass"], ["spec/t.rb"])

    def test_flags_win_over_the_config(self):
        code, out, _, path = self.mine([pr(31), pr(32)], self.repo.path,
                                       "--test-pattern", "check_*.py", "--branch", "main")
        self.assertEqual(out, "SKIPPED: #31: no test change\nMined 1 candidate tasks (1 skipped)\n")
        self.assertEqual(self.tasks(path)[0]["fail_to_pass"], ["tests/check_u.py"])


class ErrorTests(MineCase):
    def run_mine(self, *args):
        return cli("mine", *args)

    def assert_no_files(self, *names):
        for name in names:
            self.assertFalse((self.tmp / name).exists(), name)

    def test_usage_errors_exit_2_and_write_nothing(self):
        prs = self.prs([pr(1)])
        out = str(self.tmp / "c.jsonl")
        clone = str(self.tmp)
        cases = {
            "no clone": [prs, "--out", out, "--test-cmd", CMD],
            "no out": [prs, "--clone", clone, "--test-cmd", CMD],
            "bad p2p": [prs, "--clone", clone, "--out", out, "--test-cmd", CMD, "--p2p", "some"],
            "image without workdir": [prs, "--clone", clone, "--out", out, "--image", "i"],
            "workdir without image": [prs, "--clone", clone, "--out", out, "--workdir", "/w"],
            "setup with image": [prs, "--clone", clone, "--out", out, "--setup", "s", "--image", "i",
                                 "--workdir", "/w"],
        }
        for name, args in cases.items():
            with self.subTest(name):
                code, stdout, stderr = self.run_mine(*args)
                self.assertEqual(code, 2)
                self.assertEqual(stdout, "")
                self.assertIn("usage:", stderr)
                self.assert_no_files("c.jsonl")

    def test_checks_come_in_order(self):
        out = str(self.tmp / "c.jsonl")
        bad_prs = self.tmp / "bad.json"
        bad_prs.write_text("{}")
        code, stdout, _ = self.run_mine(str(bad_prs), "--clone", str(self.tmp), "--out", out)
        self.assertEqual(code, 2)
        self.assertTrue(stdout.startswith(f"error: {bad_prs}: "), stdout)
        good = self.prs([pr(1)])
        missing = str(self.tmp / "nope.json")
        code, stdout, _ = self.run_mine(good, "--clone", str(self.tmp), "--out", out,
                                        "--env-map", missing)
        self.assertEqual(code, 2)
        self.assertTrue(stdout.startswith(f"error: {missing}: "), stdout)
        code, stdout, _ = self.run_mine(good, "--clone", str(self.tmp), "--out", out,
                                        "--test-cmd", "pytest")
        self.assertEqual((code, stdout), (2, "error: test command must contain {tests}\n"))
        self.assert_no_files("c.jsonl")

    def test_environment_errors_come_in_order(self):
        good = self.prs([pr(1)])
        out = str(self.tmp / "c.jsonl")
        clone = str(self.tmp)
        env_map = self.tmp / "env.json"
        env_map.write_text(json.dumps({REPO: {"env": {"foo": "bar"}}}))
        cases = [
            ([], "error: no test command: give --test-cmd or an --env-map entry with test_cmd\n"),
            (["--test-cmd", "pytest"], "error: test command must contain {tests}\n"),
            (["--test-cmd", CMD, "--env-map", str(env_map)],
             f'error: env map entry for {REPO}: env must be {{"setup"}} or {{"image", "workdir"}}\n'),
            (["--test-cmd", CMD, "--env-map", str(env_map), "--setup", "make"],
             f"error: --clone {clone}: not a git work tree\n"),
        ]
        for extra, expected in cases:
            with self.subTest(extra):
                code, stdout, _ = self.run_mine(good, "--clone", clone, "--out", out, *extra)
                self.assertEqual((code, stdout), (2, expected))
                self.assert_no_files("c.jsonl")

    def test_map_test_cmd_is_checked_for_tests_marker(self):
        env_map = self.tmp / "env.json"
        env_map.write_text(json.dumps({REPO: {"test_cmd": "pytest"}}))
        code, stdout, _ = self.run_mine(self.prs([pr(1)]), "--clone", str(self.tmp), "--out",
                                        str(self.tmp / "c.jsonl"), "--env-map", str(env_map))
        self.assertEqual((code, stdout), (2, "error: test command must contain {tests}\n"))

    def test_bad_map_env_with_bad_or_missing_test_cmd_reports_the_command_first(self):
        good = self.prs([pr(1)])
        out = str(self.tmp / "c.jsonl")
        bad_env = {"env": {"foo": "bar"}}
        cases = [
            ({**bad_env, "test_cmd": "pytest"}, "error: test command must contain {tests}\n"),
            (bad_env, "error: no test command: give --test-cmd or an --env-map entry with test_cmd\n"),
        ]
        for entry, expected in cases:
            with self.subTest(entry):
                env_map = self.tmp / "env.json"
                env_map.write_text(json.dumps({REPO: entry}))
                code, stdout, _ = self.run_mine(good, "--clone", str(self.tmp), "--out", out,
                                                "--env-map", str(env_map))
                self.assertEqual((code, stdout), (2, expected))

    def test_valid_test_cmd_flag_overrides_a_map_command_without_the_marker(self):
        env_map = self.tmp / "env.json"
        env_map.write_text(json.dumps({REPO: {"test_cmd": "pytest"}}))
        code, stdout, _ = self.run_mine(self.prs([pr(1)]), "--clone", str(self.tmp), "--out",
                                        str(self.tmp / "c.jsonl"), "--env-map", str(env_map),
                                        "--test-cmd", CMD)
        self.assertEqual((code, stdout), (2, f"error: --clone {self.tmp}: not a git work tree\n"))

    def test_clone_and_branch_errors(self):
        out = str(self.tmp / "c.jsonl")
        good = self.prs([pr(1)])
        plain = self.tmp / "plain"
        plain.mkdir()
        code, stdout, _ = self.run_mine(good, "--clone", str(plain), "--out", out, "--test-cmd", CMD)
        self.assertEqual((code, stdout), (2, f"error: --clone {plain}: not a git work tree\n"))
        repo = Repo(self.tmp / "repo")
        repo.commit("init", {"a": "a\n"})
        code, stdout, _ = self.run_mine(good, "--clone", str(repo.path), "--out", out,
                                        "--test-cmd", CMD, "--branch", "nope")
        self.assertEqual((code, stdout), (2, "error: branch nope not found\n"))
        self.assert_no_files("c.jsonl")

    def test_git_failure_leaves_outputs_unchanged(self):
        source = Repo(self.tmp / "src")
        source.commit("init", {"src/x.py": "x = 0\n"})
        source.commit("feat: x (#1)", {"src/x.py": "x = 1\n", "tests/test_x.py": "t\n"})
        shallow = self.tmp / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{source.path}", str(shallow)],
                       check=True, capture_output=True)
        out = self.tmp / "c.jsonl"
        sheet = self.tmp / "r.md"
        out.write_text("old candidates\n")
        sheet.write_text("old sheet\n")
        code, stdout, _ = self.run_mine(self.prs([pr(1)]), "--clone", str(shallow), "--out", str(out),
                                        "--review", str(sheet), "--test-cmd", CMD)
        self.assertEqual(code, 2)
        self.assertRegex(stdout, r"^error: git diff failed \(exit \d+\): \S")
        self.assertEqual((out.read_text(), sheet.read_text()), ("old candidates\n", "old sheet\n"))

    def test_error_in_a_later_pull_request_writes_nothing(self):
        # PR 1 is the newest commit and builds a candidate; PR 2 is the oldest commit kept by a
        # depth 2 clone, so its parent is missing and its diff fails after PR 1 succeeded.
        source = Repo(self.tmp / "src")
        source.commit("init", {"src/x.py": "x = 0\n"})
        source.commit("feat: y (#2)", {"src/y.py": "y = 1\n", "tests/test_y.py": "t\n"})
        source.commit("feat: x (#1)", {"src/x.py": "x = 1\n", "tests/test_x.py": "t\n"})
        shallow = self.tmp / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "2", f"file://{source.path}", str(shallow)],
                       check=True, capture_output=True)
        first = self.mine([pr(1)], shallow, out="only1.jsonl")
        self.assertEqual(first[0], 0)
        self.assertEqual(len(self.tasks(first[3])), 1)  # PR 1 alone is a candidate
        out = self.tmp / "c.jsonl"
        sheet = self.tmp / "r.md"
        out.write_text("old\n")
        sheet.write_text("old sheet\n")
        code, stdout, _ = self.run_mine(self.prs([pr(1), pr(2)]), "--clone", str(shallow), "--out",
                                        str(out), "--review", str(sheet), "--test-cmd", CMD)
        self.assertEqual(code, 2)
        self.assertRegex(stdout, r"^error: git diff failed \(exit \d+\): \S")
        self.assertEqual((out.read_text(), sheet.read_text()), ("old\n", "old sheet\n"))


class OutputErrorTests(MineCase):
    def setUp(self):
        super().setUp()
        self.repo = Repo(self.tmp / "repo")
        self.repo.commit("init", {"src/x.py": "x = 0\n"})
        self.repo.commit("feat: x (#1)", {"src/x.py": "x = 1\n", "tests/test_x.py": "t\n"})
        self.out = self.tmp / "c.jsonl"
        self.out.write_bytes(b"old candidates\n")

    def run_with(self, review, out=None):
        return cli("mine", self.prs([pr(1)]), "--clone", str(self.repo.path), "--out",
                   str(out or self.out), "--review", str(review), "--test-cmd", CMD)

    def assert_refused(self, review, sheet_bytes=None):
        code, stdout, _ = self.run_with(review)
        self.assertEqual(code, 2)
        self.assertTrue(stdout.startswith(f"error: {review}: "), stdout)
        self.assertNotIn(".sdd-bench-", stdout)
        self.assertEqual(self.out.read_bytes(), b"old candidates\n")
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name.startswith(".sdd-bench-")], [])

    def test_review_path_that_is_a_folder_leaves_both_outputs(self):
        sheet = self.tmp / "sheet"
        sheet.mkdir()
        self.assert_refused(sheet)

    def test_review_path_under_a_regular_file_leaves_both_outputs(self):
        (self.tmp / "afile").write_text("x")
        self.assert_refused(self.tmp / "afile" / "sheet.md")

    def test_existing_sheet_is_unchanged_when_the_out_path_is_a_folder(self):
        sheet = self.tmp / "r.md"
        sheet.write_bytes(b"old sheet\n")
        folder = self.tmp / "outdir"
        folder.mkdir()
        code, stdout, _ = self.run_with(sheet, out=folder)
        self.assertEqual(code, 2)
        self.assertTrue(stdout.startswith(f"error: {folder}: "), stdout)
        self.assertEqual(sheet.read_bytes(), b"old sheet\n")

    @unittest.skipIf(os.geteuid() == 0, "root ignores permissions")
    def test_read_only_sheet_folder_leaves_both_outputs(self):
        folder = self.tmp / "ro"
        folder.mkdir()
        sheet = folder / "sheet.md"
        folder.chmod(0o555)
        try:
            self.assert_refused(sheet)
        finally:
            folder.chmod(0o755)


class CloneRootAndBranchTests(MineCase):
    def make(self):
        repo = Repo(self.tmp / "repo")
        repo.commit("init", {"src/x.py": "x = 0\n"})
        repo.commit("feat: x (#1)", {"src/x.py": "x = 1\n", "tests/test_x.py": "t\n"})
        return repo

    def test_clone_at_a_subfolder_gives_the_same_candidates_as_the_root(self):
        repo = self.make()
        _, out_root, _, path_root = self.mine([pr(1)], repo.path, out="root.jsonl")
        code, out_sub, _, path_sub = self.mine([pr(1)], repo.path / "src", out="sub.jsonl")
        self.assertEqual(code, 0)
        self.assertEqual(out_sub, out_root)
        self.assertEqual(len(self.tasks(path_sub)), 1)
        self.assertEqual(self.tasks(path_sub), self.tasks(path_root))

    def test_subfolder_clone_reads_the_root_config(self):
        repo = self.make()
        (repo.path / ".claude" / "sdd").mkdir(parents=True)
        (repo.path / ".claude" / "sdd" / "config.json").write_text(
            json.dumps({"test": {"filePattern": "nomatch/**"}}))
        _, out_root, _, _ = self.mine([pr(1)], repo.path, out="root.jsonl")
        _, out_sub, _, _ = self.mine([pr(1)], repo.path / "src", out="sub.jsonl")
        self.assertEqual(out_root, "SKIPPED: #1: no test change\nMined 0 candidate tasks (1 skipped)\n")
        self.assertEqual(out_sub, out_root)

    def test_a_file_named_like_the_branch_does_not_confuse_git(self):
        repo = Repo(self.tmp / "repo")
        repo.commit("init", {"src/x.py": "x = 0\n", "main": "a file\n"})
        repo.commit("feat: x (#1)", {"src/x.py": "x = 1\n", "tests/test_x.py": "t\n"})
        code, out, _, path = self.mine([pr(1)], repo.path, "--branch", "main")
        self.assertEqual((code, out), (0, "Mined 1 candidate tasks (0 skipped)\n"))
        self.assertEqual(len(self.tasks(path)), 1)


if __name__ == "__main__":
    unittest.main()
