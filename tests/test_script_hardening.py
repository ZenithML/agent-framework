"""Hardening of the harness scripts: explicit UTF-8 I/O, and paths that stay inside the repo."""
import ast
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "plugins/sdd/scripts"
sys.dont_write_bytecode = True


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ExplicitEncodingTests(unittest.TestCase):
    """Every text read, write and subprocess in the scripts names its encoding, so a non-UTF-8
    default (Windows, a C locale) never changes what they read or crashes them."""

    def calls(self, path):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                yield node

    def kw(self, call):
        return {k.arg for k in call.keywords}

    def test_read_text_and_write_text_name_an_encoding(self):
        for path in sorted(SCRIPTS.glob("*.py")):
            for call in self.calls(path):
                f = call.func
                if isinstance(f, ast.Attribute) and f.attr in ("read_text", "write_text"):
                    with self.subTest(file=path.name, line=call.lineno):
                        self.assertIn("encoding", self.kw(call))

    def test_text_mode_subprocesses_name_an_encoding(self):
        for path in sorted(SCRIPTS.glob("*.py")):
            for call in self.calls(path):
                f = call.func
                names = ("run", "check_output", "Popen")
                is_run = ((isinstance(f, ast.Attribute) and f.attr in names)
                          or (isinstance(f, ast.Name) and f.id in names))
                text_mode = any(k.arg == "text" and getattr(k.value, "value", False) is True
                                for k in call.keywords)
                if is_run and text_mode:
                    with self.subTest(file=path.name, line=call.lineno):
                        self.assertIn("encoding", self.kw(call))
                        self.assertIn("errors", self.kw(call))


class RecallInsideTests(unittest.TestCase):
    def test_relative_folder_matches_an_absolute_path_under_it(self):
        rc = load("recall_h", "recall.py")
        with tempfile.TemporaryDirectory() as tmp:
            here = os.getcwd()
            try:
                os.chdir(tmp)
                sub = Path(tmp).resolve() / "repo"
                sub.mkdir()
                self.assertTrue(rc.inside(sub, Path(".")))
                self.assertTrue(rc.inside(sub, Path("repo")))
                self.assertFalse(rc.inside(Path(tmp).resolve().parent, Path("repo")))
            finally:
                os.chdir(here)


class FeatureMapPathTests(unittest.TestCase):
    HEADER = "| Feature | Reach | Drive | Code |\n|---|---|---|---|\n"

    def check(self, root, code):
        (root / ".claude/verify").mkdir(parents=True, exist_ok=True)
        (root / ".claude/verify/feature-map.md").write_text(
            self.HEADER + f"| Login | /login | `app open` | {code} |\n", encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPTS / "feature-map.py"), "check"], cwd=root,
                              capture_output=True, text=True)

    def test_paths_outside_the_repository_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            (Path(tmp) / "outside.py").write_text("", encoding="utf-8")
            for code in ["`../outside.py`", f"`{Path(tmp) / 'outside.py'}`"]:
                with self.subTest(code=code):
                    proc = self.check(root, code)
                    self.assertEqual(proc.returncode, 1, proc.stdout)
                    self.assertIn("must be relative and inside the repository", proc.stdout)


class FeatureMapSymlinkTests(FeatureMapPathTests):
    def test_paths_outside_the_repository_fail(self):
        pass  # covered by the parent class

    def test_symlink_leading_out_of_the_repository_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            (Path(tmp) / "outside.py").write_text("", encoding="utf-8")
            os.symlink(Path(tmp) / "outside.py", root / "link.py")
            proc = self.check(root, "`link.py`")
            self.assertEqual(proc.returncode, 1, proc.stdout)
            self.assertIn("must be relative and inside the repository", proc.stdout)


class EvidenceSizeTests(unittest.TestCase):
    def test_broken_symlink_in_an_area_is_skipped(self):
        ev = load("evidence_h", "evidence.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "src/a.py").write_text("x = 1\n", encoding="utf-8")
            os.symlink(root / "missing", root / "src/link.py")
            self.assertEqual(ev.size_of(root, ["src"]), {"files": 1, "lines": 1})


if __name__ == "__main__":
    unittest.main()
