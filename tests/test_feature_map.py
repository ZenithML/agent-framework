"""Tests for plugins/sdd/scripts/feature-map.py: the `check` subcommand over a verify feature map."""
import ast
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/sdd/scripts/feature-map.py"
sys.dont_write_bytecode = True  # keep __pycache__ out of the plugin directory
spec = importlib.util.spec_from_file_location("feature_map", SCRIPT)
fm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fm)

HEADER = "| Feature | Reach | Drive | Code |\n|---|---|---|---|\n"


def row(feature, code, reach="/login", drive="`app open`"):
    return f"| {feature} | {reach} | {drive} | {code} |\n"


class FeatureMapCheckTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel, text=""):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def config(self, feature_map):
        self.write(".claude/sdd/config.json", json.dumps({"verify": {"featureMap": feature_map}}))

    def check(self, *extra):
        return subprocess.run([sys.executable, str(SCRIPT), "check", *extra], cwd=self.root,
                              capture_output=True, text=True)

    def fail_lines(self, proc):
        return [l for l in proc.stdout.splitlines() if l.strip()]

    def test_valid_map_passes(self):
        self.write("src/login.py", "x = 1\n")
        self.write(".claude/verify/feature-map.md", HEADER + row("Login", "`src/login.py`"))
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip(), "OK: 1 features")

    def test_folder_path_and_comma_separated_paths_pass(self):
        self.write("src/cart/total.py", "")
        self.write("src/cart/tax.py", "")
        self.write(".claude/verify/feature-map.md",
                   HEADER + row("Cart", "`src/cart/total.py`, `src/cart/tax.py`, `src/cart/`"))
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("OK: 1 features", proc.stdout)

    def test_renamed_code_file_fails_naming_the_row(self):
        self.write("src/login.py", "")
        self.write(".claude/verify/feature-map.md", HEADER + row("Login", "`src/login.py`"))
        self.assertEqual(self.check().returncode, 0)
        (self.root / "src/login.py").rename(self.root / "src/sign_in.py")
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        lines = self.fail_lines(proc)
        self.assertEqual(len(lines), 1, proc.stdout)
        self.assertTrue(lines[0].startswith("FAIL:"))
        self.assertIn("Login", lines[0])
        self.assertIn("src/login.py", lines[0])

    def test_one_fail_line_per_problem(self):
        self.write("src/a.py", "")
        self.write(".claude/verify/feature-map.md",
                   HEADER + row("Good", "`src/a.py`") + row("Gone one", "`src/gone1.py`")
                   + row("Gone two", "`src/gone2.py`"))
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        lines = self.fail_lines(proc)
        self.assertEqual(len(lines), 2, proc.stdout)
        self.assertTrue(all(l.startswith("FAIL:") for l in lines))
        self.assertIn("Gone one", lines[0])
        self.assertIn("Gone two", lines[1])

    def test_missing_path_among_several_is_named(self):
        self.write("src/a.py", "")
        self.write(".claude/verify/feature-map.md", HEADER + row("Pair", "`src/a.py`, `src/b.py`"))
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        lines = self.fail_lines(proc)
        self.assertEqual(len(lines), 1, proc.stdout)
        self.assertIn("src/b.py", lines[0])
        self.assertNotIn("src/a.py", lines[0])

    def test_code_cell_without_backticked_path_fails(self):
        self.write("src/a.py", "")
        self.write(".claude/verify/feature-map.md", HEADER + row("Bare", "src/a.py"))
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        lines = self.fail_lines(proc)
        self.assertEqual(len(lines), 1, proc.stdout)
        self.assertIn("Bare", lines[0])

    def test_glob_characters_are_not_a_path(self):
        self.write("src/a.py", "")
        self.write(".claude/verify/feature-map.md", HEADER + row("Globby", "`src/*.py`"))
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        lines = self.fail_lines(proc)
        self.assertEqual(len(lines), 1, proc.stdout)
        self.assertIn("Globby", lines[0])

    def test_wrong_header_fails(self):
        self.write("src/a.py", "")
        self.write(".claude/verify/feature-map.md",
                   "| Feature | Path | Drive | Code |\n|---|---|---|---|\n"
                   + row("Login", "`src/a.py`"))
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        lines = self.fail_lines(proc)
        self.assertEqual(len(lines), 1, proc.stdout)
        self.assertTrue(lines[0].startswith("FAIL:"))

    def test_map_without_table_fails(self):
        self.write(".claude/verify/feature-map.md", "# Feature map\n\nNothing here yet.\n")
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        lines = self.fail_lines(proc)
        self.assertEqual(len(lines), 1, proc.stdout)
        self.assertTrue(lines[0].startswith("FAIL:"))

    def test_row_with_wrong_cell_count_fails(self):
        self.write("src/a.py", "")
        self.write(".claude/verify/feature-map.md", HEADER + "| Login | /login | `app open` |\n")
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(len(self.fail_lines(proc)), 1, proc.stdout)

    def test_prose_around_the_table_is_ignored(self):
        self.write("src/a.py", "")
        self.write(".claude/verify/feature-map.md",
                   "# Map\n\nIntro text with `not a row`.\n\n" + HEADER + row("Login", "`src/a.py`")
                   + "\nTrailing notes.\n")
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("OK: 1 features", proc.stdout)

    def test_missing_map_fails_with_message(self):
        proc = self.check()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("FAIL: no feature map at", proc.stdout)

    def test_path_argument_overrides_config(self):
        self.write("src/a.py", "")
        self.config("docs/config-map.md")
        self.write("docs/config-map.md", HEADER + row("Wrong", "`src/missing.py`"))
        self.write("other/map.md", HEADER + row("Login", "`src/a.py`"))
        proc = self.check("other/map.md")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("OK: 1 features", proc.stdout)

    def test_config_feature_map_is_used_without_argument(self):
        self.write("src/a.py", "")
        self.config("docs/map.md")
        self.write("docs/map.md", HEADER + row("Login", "`src/a.py`"))
        self.write(".claude/verify/feature-map.md", HEADER + row("Default", "`src/missing.py`"))
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("OK: 1 features", proc.stdout)

    def test_default_location_when_config_has_no_key(self):
        self.write("src/a.py", "")
        self.write(".claude/sdd/config.json", json.dumps({"commands": {}}))
        self.write(".claude/verify/feature-map.md", HEADER + row("Login", "`src/a.py`"))
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("OK: 1 features", proc.stdout)

    def test_empty_feature_reach_or_drive_cell_fails(self):
        self.write("src/a.py", "")
        for column, bad in [("Feature", "|  | /login | `app open` | `src/a.py` |"),
                            ("Reach", "| Login |  | `app open` | `src/a.py` |"),
                            ("Drive", "| Login | /login |  | `src/a.py` |")]:
            with self.subTest(column=column):
                self.write(".claude/verify/feature-map.md", HEADER + bad + "\n")
                proc = self.check()
                self.assertEqual(proc.returncode, 1, proc.stdout)
                lines = self.fail_lines(proc)
                self.assertEqual(len(lines), 1, proc.stdout)
                self.assertIn(".claude/verify/feature-map.md:3", lines[0])

    def test_empty_backticked_path_fails(self):
        self.write("src/a.py", "")
        self.write(".claude/verify/feature-map.md", HEADER + row("Empty", "``"))
        proc = self.check()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        lines = self.fail_lines(proc)
        self.assertEqual(len(lines), 1, proc.stdout)
        self.assertIn("Empty", lines[0])

    def test_row_with_too_many_cells_fails_naming_the_row(self):
        self.write("src/a.py", "")
        self.write(".claude/verify/feature-map.md",
                   HEADER + "| Crowded | /login | `app open` | `src/a.py` | extra |\n")
        proc = self.check()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        lines = self.fail_lines(proc)
        self.assertEqual(len(lines), 1, proc.stdout)
        self.assertIn('feature "Crowded"', lines[0])
        self.assertIn(".claude/verify/feature-map.md:3", lines[0])

    def test_question_mark_and_bracket_paths_are_not_paths(self):
        self.write("src/a.py", "")
        for glob in ["src/a?.py", "src/[ab].py"]:
            with self.subTest(glob=glob):
                self.write(".claude/verify/feature-map.md", HEADER + row("Globby", f"`{glob}`"))
                proc = self.check()
                self.assertEqual(proc.returncode, 1, proc.stdout)
                lines = self.fail_lines(proc)
                self.assertEqual(len(lines), 1, proc.stdout)
                self.assertIn("is a glob, not a path", lines[0])

    def test_only_first_table_is_checked(self):
        self.write("src/a.py", "")
        self.write(".claude/verify/feature-map.md",
                   HEADER + row("Login", "`src/a.py`") + "\nNotes.\n\n"
                   + "| Other | Table | Here | `src/gone.py` |\n|---|---|---|---|\n")
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("OK: 1 features", proc.stdout)

    def test_no_subcommand_is_usage_error(self):
        proc = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)

    def test_help_exits_zero(self):
        proc = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("check", proc.stdout)

    def test_script_imports_only_standard_library(self):
        if not hasattr(sys, "stdlib_module_names"):
            self.skipTest("sys.stdlib_module_names needs Python 3.10+")
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names.add(node.module.split(".")[0])
        stdlib = set(sys.stdlib_module_names)
        self.assertTrue(names, "expected at least one import")
        self.assertEqual(sorted(n for n in names if n not in stdlib), [])


if __name__ == "__main__":
    unittest.main()
