"""Tests for bench mine's test-file matcher and git layer (requirements Definitions; design Component
Design rows for testfiles.py and gitrepo.py): bench/testfiles.py and bench/gitrepo.py."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import gitrepo, testfiles  # noqa: E402
from bench.gitrepo import Git, GitError  # noqa: E402

DEFAULTS = ["**/*.test.*", "**/*.spec.*", "**/*_test.*", "**/test_*.py"]


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                            check=True, capture_output=True, text=True)
    return result.stdout.strip()


def make_repo(path):
    """An empty git repository whose HEAD is main."""
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
    return path


def write(repo, rel, data):
    target = Path(repo) / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


def commit(repo, subject, body=None):
    """Stage everything, commit, and return the new HEAD sha."""
    git(repo, "add", "-A")
    args = ["commit", "-q", "--allow-empty", "-m", subject]
    if body is not None:
        args += ["-m", body]
    git(repo, *args)
    return git(repo, "rev-parse", "HEAD")


class TempCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def repo(self, name="r"):
        return make_repo(self.root / name)


class MatcherTests(TempCase):
    def test_double_star_prefix_also_matches_at_the_root(self):
        self.assertTrue(testfiles.is_test("test_x.py", DEFAULTS))
        self.assertTrue(testfiles.is_test("x.test.ts", DEFAULTS))
        self.assertTrue(testfiles.is_test("src/lib/x.test.ts", DEFAULTS))
        self.assertFalse(testfiles.is_test("src/lib/x.ts", DEFAULTS))

    def test_basename_pattern_matches_in_any_directory(self):
        self.assertTrue(testfiles.is_test("pkg/deep/x.spec.ts", ["*.spec.ts"]))
        self.assertTrue(testfiles.is_test("x.spec.ts", ["*.spec.ts"]))
        self.assertFalse(testfiles.is_test("pkg/x.ts", ["*.spec.ts"]))

    def test_pattern_with_a_slash_is_anchored(self):
        self.assertTrue(testfiles.is_test("tests/a.py", ["tests/*.py"]))
        self.assertFalse(testfiles.is_test("other/tests/a.py", ["tests/*.py"]))

    def test_pycache_paths_are_never_tests(self):
        self.assertFalse(testfiles.is_test("pkg/__pycache__/x_test.py", DEFAULTS))
        self.assertFalse(testfiles.is_test("__pycache__/test_a.py", DEFAULTS))

    def test_test_md_is_a_test_and_not_a_doc(self):
        self.assertTrue(testfiles.is_test("docs/a.test.md", DEFAULTS))
        self.assertFalse(testfiles.is_doc("docs/a.test.md", DEFAULTS))
        self.assertTrue(testfiles.is_doc("docs/guide.md", DEFAULTS))
        self.assertFalse(testfiles.is_doc("docs/guide.txt", DEFAULTS))
        self.assertFalse(testfiles.is_doc("src/app.ts", DEFAULTS))

    def test_config_patterns_are_split_and_trimmed(self):
        clone = self.repo()
        write(clone, ".claude/sdd/config.json",
              json.dumps({"test": {"filePattern": " **/*.test.* ,  , **/*_spec.rb "}}))
        patterns = testfiles.patterns(clone, None)
        self.assertEqual(patterns, ["**/*.test.*", "**/*_spec.rb"])
        self.assertTrue(testfiles.is_test("lib/a_spec.rb", patterns))

    def test_explicit_patterns_win_over_config(self):
        clone = self.repo()
        write(clone, ".claude/sdd/config.json", json.dumps({"test": {"filePattern": "**/*.rb"}}))
        self.assertEqual(testfiles.patterns(clone, ["*.zig"]), ["*.zig"])

    def test_missing_config_uses_the_defaults(self):
        self.assertEqual(testfiles.patterns(self.repo(), None), DEFAULTS)

    def test_config_with_no_entries_uses_the_defaults(self):
        clone = self.repo()
        write(clone, ".claude/sdd/config.json", json.dumps({"test": {"filePattern": " , "}}))
        self.assertEqual(testfiles.patterns(clone, None), DEFAULTS)


class GitTests(TempCase):
    def test_first_parent_subjects_newest_first(self):
        repo = self.repo()
        first = commit(repo, "one")
        write(repo, "a.txt", "b\n")
        second = commit(repo, "two (#2)")
        write(repo, "a.txt", "c\n")
        third = commit(repo, "three")
        self.assertEqual(Git(repo).first_parent_subjects("main"),
                         [(third, "three"), (second, "two (#2)"), (first, "one")])

    def test_first_parent_subjects_follows_the_first_parent_of_a_merge(self):
        repo = self.repo()
        base = commit(repo, "base")
        git(repo, "checkout", "-q", "-b", "feature")
        write(repo, "f.txt", "f\n")
        feature = commit(repo, "feature work")
        git(repo, "checkout", "-q", "main")
        write(repo, "m.txt", "m\n")
        main_work = commit(repo, "main work")
        git(repo, "merge", "-q", "--no-ff", "-m", "Merge feature", "feature")
        merge = git(repo, "rev-parse", "HEAD")
        subjects = Git(repo).first_parent_subjects("main")
        self.assertEqual([subject for _, subject in subjects], ["Merge feature", "main work", "base"])
        self.assertEqual(subjects[0][0], merge)
        self.assertNotIn(feature, [sha for sha, _ in subjects])
        self.assertEqual(subjects[2][0], base)
        self.assertEqual(subjects[1][0], main_work)

    def test_parents_of_a_merge_list_the_first_parent_first(self):
        repo = self.repo()
        commit(repo, "base")
        git(repo, "checkout", "-q", "-b", "feature")
        write(repo, "f.txt", "f\n")
        feature = commit(repo, "feature work")
        git(repo, "checkout", "-q", "main")
        write(repo, "m.txt", "m\n")
        main_work = commit(repo, "main work")
        git(repo, "merge", "-q", "--no-ff", "-m", "Merge feature", "feature")
        merge = git(repo, "rev-parse", "HEAD")
        self.assertEqual(Git(repo).parents(merge), [main_work, feature])

    def test_parents_of_a_root_commit_is_empty(self):
        repo = self.repo()
        root = commit(repo, "root")
        self.assertEqual(Git(repo).parents(root), [])

    def test_parents_ignores_parent_text_in_the_message(self):
        repo = self.repo()
        first = commit(repo, "first")
        write(repo, "a.txt", "x\n")
        second = commit(repo, "second", body="parent 1234567890abcdef1234567890abcdef12345678")
        self.assertEqual(Git(repo).parents(second), [first])

    def test_changed_reports_a_rename_as_a_delete_and_an_add(self):
        repo = self.repo()
        write(repo, "old.txt", "same content\n" * 5)
        before = commit(repo, "add")
        git(repo, "mv", "old.txt", "new.txt")
        after = commit(repo, "rename")
        self.assertCountEqual(Git(repo).changed(before, after),
                              [("D", "old.txt"), ("A", "new.txt")])

    def test_changed_returns_raw_unquoted_paths(self):
        repo = self.repo()
        before = commit(repo, "base")
        write(repo, "my file [id].ts", "x\n")
        write(repo, "a*b.py", "x\n")
        write(repo, "caf\u00e9.txt", "x\n")
        after = commit(repo, "add odd names")
        self.assertCountEqual(Git(repo).changed(before, after),
                              [("A", "my file [id].ts"), ("A", "a*b.py"), ("A", "caf\u00e9.txt")])

    def test_patch_returns_only_the_named_paths_literally(self):
        repo = self.repo()
        for name in ["my file [id].ts", "a*b.py", "ab.py", "other.txt"]:
            write(repo, name, "one\n")
        before = commit(repo, "base")
        for name in ["my file [id].ts", "a*b.py", "ab.py", "other.txt"]:
            write(repo, name, "two\n")
        after = commit(repo, "change")
        out = Git(repo).patch(before, after, ["my file [id].ts", "a*b.py"])
        self.assertIn("diff --git a/my file [id].ts b/my file [id].ts", out)
        self.assertIn("diff --git a/a*b.py b/a*b.py", out)
        self.assertNotIn("ab.py", out)
        self.assertNotIn("other.txt", out)

    def test_patch_with_no_paths_is_empty(self):
        repo = self.repo()
        before = commit(repo, "base")
        write(repo, "a.txt", "x\n")
        after = commit(repo, "change")
        self.assertEqual(Git(repo).patch(before, after, []), "")

    def test_patch_batches_join_to_the_one_shot_output(self):
        repo = self.repo()
        names = [f"src/file_{i:02d}.ts" for i in range(40)]
        for name in names:
            write(repo, name, "v1\n")
        before = commit(repo, "base")
        for name in names:
            write(repo, name, "v2\n")
        after = commit(repo, "change")
        git_obj = Git(repo)
        one_shot = git_obj.patch(before, after, names)
        one_shot_stats = git_obj.numstat(before, after, names)
        with mock.patch.object(gitrepo, "ARG_LIMIT", 400), \
                mock.patch.object(Git, "run", autospec=True, side_effect=Git.run) as run:
            batched = git_obj.patch(before, after, names)
            patch_calls = run.call_count
        with mock.patch.object(gitrepo, "ARG_LIMIT", 400), \
                mock.patch.object(Git, "run", autospec=True, side_effect=Git.run) as run:
            batched_stats = git_obj.numstat(before, after, names)
            stat_calls = run.call_count
        self.assertGreater(patch_calls, 1)
        self.assertGreater(stat_calls, 1)
        self.assertEqual(batched, one_shot)
        self.assertEqual(batched_stats, one_shot_stats)
        self.assertEqual(len(one_shot_stats), 40)

    def test_binary_file_patch_has_no_hunk_lines(self):
        repo = self.repo()
        write(repo, "blob.bin", b"\x00\x01\x02" * 20)
        before = commit(repo, "base")
        write(repo, "blob.bin", b"\x00\x09\x02" * 20)
        after = commit(repo, "binary change")
        out = Git(repo).patch(before, after, ["blob.bin"])
        self.assertIn("GIT binary patch", out)
        self.assertNotIn("@@", out)

    def test_mode_only_change_patch_has_mode_lines_and_no_hunks(self):
        repo = self.repo()
        write(repo, "run.sh", "echo hi\n")
        before = commit(repo, "base")
        (repo / "run.sh").chmod(0o755)
        after = commit(repo, "make executable")
        self.assertEqual(Git(repo).changed(before, after), [("M", "run.sh")])
        out = Git(repo).patch(before, after, ["run.sh"])
        self.assertIn("old mode 100644", out)
        self.assertIn("new mode 100755", out)
        self.assertNotIn("@@", out)
        self.assertEqual(Git(repo).numstat(before, after, ["run.sh"]), [(0, 0, "run.sh")])

    def test_numstat_counts_lines_and_reports_binary_as_none(self):
        repo = self.repo()
        write(repo, "text.txt", "a\nb\nc\n")
        write(repo, "blob.bin", b"\x00\x01" * 10)
        before = commit(repo, "base")
        write(repo, "text.txt", "a\nB\nc\nd\ne\n")
        write(repo, "blob.bin", b"\x00\x02" * 10)
        after = commit(repo, "change")
        stats = Git(repo).numstat(before, after, ["text.txt", "blob.bin"])
        self.assertCountEqual(stats, [(3, 1, "text.txt"), (None, None, "blob.bin")])

    def test_ls_tree_lists_nested_files(self):
        repo = self.repo()
        write(repo, "a.txt", "x\n")
        write(repo, "src/x.ts", "y\n")
        sha = commit(repo, "tree")
        self.assertCountEqual(Git(repo).ls_tree(sha), ["a.txt", "src/x.ts"])

    def test_show_returns_the_blob_text(self):
        repo = self.repo()
        write(repo, "src/x.ts", "hello\n")
        sha = commit(repo, "tree")
        self.assertEqual(Git(repo).show(sha, "src/x.ts"), "hello\n")

    def test_branch_exists(self):
        repo = self.repo()
        commit(repo, "base")
        self.assertTrue(Git(repo).branch_exists("main"))
        self.assertFalse(Git(repo).branch_exists("nope"))

    def test_failed_command_raises_git_error_with_the_first_stderr_line(self):
        repo = self.repo()
        commit(repo, "base")
        with self.assertRaises(GitError) as raised:
            Git(repo).run(["show", "no-such-rev:file"])
        self.assertRegex(raised.exception.message,
                         r"^git show failed \(exit 128\): fatal: ")

    def test_silent_failure_is_reported_as_no_error_output(self):
        repo = self.repo()
        commit(repo, "base")
        with self.assertRaises(GitError) as raised:
            Git(repo).run(["rev-parse", "--verify", "--quiet", "refs/heads/nope"])
        self.assertEqual(raised.exception.message,
                         "git rev-parse failed (exit 1): no error output")

    def test_shallow_clone_parents_work_but_changed_raises(self):
        origin = self.repo("origin")
        write(origin, "a.txt", "one\n")
        parent = commit(origin, "one")
        write(origin, "a.txt", "two\n")
        head = commit(origin, "two")
        clone = self.root / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{origin}", str(clone)],
                       check=True, capture_output=True)
        git_obj = Git(clone)
        self.assertEqual(git_obj.parents(head), [parent])
        with self.assertRaises(GitError) as raised:
            git_obj.changed(parent, head)
        self.assertRegex(raised.exception.message, r"^git diff failed \(exit 128\): ")

    def test_user_diff_noprefix_does_not_change_patch_prefixes(self):
        repo = self.repo()
        write(repo, "a.txt", "one\n")
        before = commit(repo, "base")
        write(repo, "a.txt", "two\n")
        after = commit(repo, "change")
        git(repo, "config", "diff.noprefix", "true")
        out = Git(repo).patch(before, after, ["a.txt"])
        self.assertIn("diff --git a/a.txt b/a.txt", out)
        self.assertIn("--- a/a.txt", out)

    def test_pinned_flags_override_user_config(self):
        repo = self.repo()
        write(repo, "a.txt", "one\n")
        before = commit(repo, "base")
        write(repo, "caf\u00e9.txt", "two\n")
        write(repo, "a.txt", "three\n")
        after = commit(repo, "change")
        git(repo, "config", "core.quotePath", "true")
        git(repo, "config", "color.ui", "always")
        self.assertIn(("A", "caf\u00e9.txt"), Git(repo).changed(before, after))
        self.assertNotIn("\x1b[", Git(repo).patch(before, after, ["a.txt"]))

    def test_literal_pathspecs_environment_is_set(self):
        repo = self.repo()
        write(repo, "a.txt", "one\n")
        before = commit(repo, "base")
        write(repo, "a.txt", "two\n")
        write(repo, "ab.txt", "two\n")
        after = commit(repo, "change")
        with mock.patch.object(gitrepo.subprocess, "run", wraps=gitrepo.subprocess.run) as spy:
            Git(repo).patch(before, after, ["a*.txt"])
        env = spy.call_args.kwargs["env"]
        self.assertEqual(env.get("GIT_LITERAL_PATHSPECS"), "1")


if __name__ == "__main__":
    unittest.main()
