"""Tests for plugins/sdd/scripts/gate-boundaries.py: import extraction, resolution, globs, baseline, output.

Every case runs the CLI in a temp repository with a fake .claude/sdd/config.json, so the tests pin
the observable contract (output lines and exit codes) rather than the script's internals.
"""
import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/sdd/scripts/gate-boundaries.py"
sys.dont_write_bytecode = True  # keep __pycache__ out of the plugin directory

UI_RULE = {"name": "ui-no-store", "from": ["src/ui/**"], "deny": ["src/store/**"], "message": "go through the API"}
PY_RULE = {
    "name": "ui-no-store",
    "from": ["src/ui/**"],
    "deny": ["src/store/**", "src/ui/x.py", "os.path"],
    "message": "go through the API",
}
FAIL_DB = "FAIL: src/ui/a.ts:1 imports src/store/db.ts (ui-no-store): go through the API"


def write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class RepoCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def repo(self, files, boundaries=(UI_RULE,), source=None):
        """Write a fake repo: config with the given rules (None = no key) and the given files."""
        cfg = {}
        if boundaries is not None:
            cfg["boundaries"] = list(boundaries)
        if source is not None:
            cfg["source"] = {"dir": source}
        write(self.root, ".claude/sdd/config.json", json.dumps(cfg))
        for rel, text in files.items():
            write(self.root, rel, text)

    def gate(self, *args):
        self.assertTrue(SCRIPT.is_file(), f"missing script: {SCRIPT}")
        cmd = [sys.executable, str(SCRIPT), "--root", str(self.root), *args]
        return subprocess.run(cmd, capture_output=True, text=True, cwd=self.root)

    def lines(self, proc):
        return proc.stdout.splitlines()


class CliTests(RepoCase):
    def test_help_exits_zero(self):
        proc = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("usage", proc.stdout.lower())

    def test_script_is_executable_with_python_shebang(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        self.assertEqual(SCRIPT.read_text(encoding="utf-8").splitlines()[0], "#!/usr/bin/env python3")

    def test_module_docstring_documents_usage(self):
        spec = importlib.util.spec_from_file_location("gate_boundaries", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertIn("Usage:", mod.__doc__)

    def test_imports_only_standard_library(self):
        if not hasattr(sys, "stdlib_module_names"):
            self.skipTest("sys.stdlib_module_names needs Python 3.10+")
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names.add(node.module.split(".")[0])
        self.assertTrue(names)
        for name in names:
            self.assertIn(name, sys.stdlib_module_names)

    def test_no_boundaries_key_prints_note_and_exits_zero(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n'}, boundaries=None)
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("NOTE: no boundaries configured", self.lines(proc))

    def test_empty_boundaries_prints_note_and_exits_zero(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n'}, boundaries=[])
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("NOTE: no boundaries configured", self.lines(proc))

    def test_custom_config_path_is_used(self):
        write(self.root, "elsewhere/rules.json", json.dumps({"boundaries": [UI_RULE]}))
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""}, boundaries=None)
        proc = self.gate("--config", str(self.root / "elsewhere/rules.json"))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(FAIL_DB, self.lines(proc))


class ExtractionTests(RepoCase):
    def check_ts(self, content, expected_line, target="src/store/db.ts"):
        self.repo({"src/ui/a.ts": content, "src/store/db.ts": ""})
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(f"FAIL: src/ui/a.ts:{expected_line} imports {target} (ui-no-store): go through the API",
                      self.lines(proc))

    def test_es_import_from(self):
        self.check_ts('import x from "../store/db";\n', 1)

    def test_es_import_single_quotes(self):
        self.check_ts("import x from '../store/db';\n", 1)

    def test_es_import_multiline_reports_from_line(self):
        self.check_ts('import {\n  a,\n  b,\n} from "../store/db";\n', 4)

    def test_es_export_from(self):
        self.check_ts('export { a } from "../store/db";\n', 1)

    def test_es_export_star_from(self):
        self.check_ts('export * from "../store/db";\n', 1)

    def test_side_effect_import(self):
        self.check_ts('import "../store/db";\n', 1)

    def test_dynamic_import(self):
        self.check_ts('const m = await import("../store/db");\n', 1)

    def test_require(self):
        self.check_ts('const r = require("../store/db");\n', 1)

    def test_line_numbers_are_one_based(self):
        self.check_ts('const a = 1;\nimport x from "../store/db";\n', 2)

    def test_non_literal_require_does_not_match(self):
        self.repo({"src/ui/a.ts": "const r = require(name);\n", "src/store/db.ts": ""})
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_commented_out_imports_do_not_match(self):
        self.repo({
            "src/ui/a.ts": '// import x from "../store/db";\n/* import y from "../store/db"; */\n',
            "src/store/db.ts": "",
        })
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertNotIn("FAIL", proc.stdout)


class PythonExtractionTests(RepoCase):
    def check_py(self, content, expected_lines, target_files=None):
        files = {"src/ui/a.py": content, "src/store/db.py": "", "src/ui/x.py": ""}
        files.update(target_files or {})
        self.repo(files, boundaries=[PY_RULE], source="src")
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        for line, target in expected_lines:
            self.assertIn(f"FAIL: src/ui/a.py:{line} imports {target} (ui-no-store): go through the API",
                          self.lines(proc))

    def test_import_dotted_module(self):
        self.check_py("import store.db\n", [(1, "src/store/db.py")])

    def test_from_dotted_import(self):
        self.check_py("from store.db import x\n", [(1, "src/store/db.py")])

    def test_relative_from_dot_module(self):
        self.check_py("from .x import y\n", [(1, "src/ui/x.py")])

    def test_relative_from_parent_module(self):
        self.check_py("from ..store.db import x\n", [(1, "src/store/db.py")])

    def test_from_dot_import_name(self):
        self.check_py("from . import x\n", [(1, "src/ui/x.py")])

    def test_multiple_modules_on_one_import_line(self):
        self.check_py("import store.db as d, os.path\n",
                      [(1, "src/store/db.py"), (1, "os.path")])

    def test_multiline_from_import_reports_from_line(self):
        self.check_py("from store.db import (\n    a,\n    b,\n)\n", [(1, "src/store/db.py")])

    def test_unresolved_import_matches_dotted_name(self):
        self.check_py("import os.path\n", [(1, "os.path")], target_files={})

    def test_python_comment_does_not_match(self):
        files = {"src/ui/a.py": "# import store.db\n", "src/store/db.py": ""}
        self.repo(files, boundaries=[PY_RULE], source="src")
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stdout)


class ResolutionTests(RepoCase):
    def expect_target(self, files, specifier, target):
        all_files = {"src/ui/a.ts": f'import x from "{specifier}";\n', **files}
        self.repo(all_files)
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(f"FAIL: src/ui/a.ts:1 imports {target} (ui-no-store): go through the API",
                      self.lines(proc))

    def test_path_as_written_wins_over_extensions(self):
        self.expect_target({"src/store/lib": "", "src/store/lib.ts": ""}, "../store/lib", "src/store/lib")

    def test_ts_extension_wins_over_js(self):
        self.expect_target({"src/store/lib.js": "", "src/store/lib.ts": ""}, "../store/lib", "src/store/lib.ts")

    def test_extension_wins_over_index(self):
        self.expect_target({"src/store/lib.ts": "", "src/store/lib/index.ts": ""}, "../store/lib", "src/store/lib.ts")

    def test_index_file_is_used_when_no_file_matches(self):
        self.expect_target({"src/store/lib/index.js": ""}, "../store/lib", "src/store/lib/index.js")

    def test_unresolved_relative_target_is_normalised_path(self):
        self.expect_target({}, "./../store/missing", "src/store/missing")

    def test_python_init_file_resolves_package(self):
        files = {"src/ui/a.py": "from store.lib import x\n", "src/store/lib/__init__.py": ""}
        self.repo(files, boundaries=[PY_RULE], source="src")
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("FAIL: src/ui/a.py:1 imports src/store/lib/__init__.py (ui-no-store): go through the API",
                      self.lines(proc))

    def test_python_absolute_import_tries_root_before_source_dir(self):
        rule = {"name": "r", "from": ["src/ui/**"], "deny": ["store/**"], "message": "m"}
        files = {"src/ui/a.py": "import store.db\n", "store/db.py": "", "src/store/db.py": ""}
        self.repo(files, boundaries=[rule], source="src")
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("FAIL: src/ui/a.py:1 imports store/db.py (r): m", self.lines(proc))

    def test_python_absolute_import_falls_back_to_source_dir(self):
        rule = {"name": "r", "from": ["src/ui/**"], "deny": ["store/**"], "message": "m"}
        files = {"src/ui/a.py": "import store.db\n", "src/store/db.py": ""}
        self.repo(files, boundaries=[rule], source="src")
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stdout)


    def test_tsx_beats_js(self):
        self.expect_target({"src/store/lib.js": "", "src/store/lib.tsx": ""}, "../store/lib", "src/store/lib.tsx")

    def test_js_beats_mjs(self):
        self.expect_target({"src/store/lib.mjs": "", "src/store/lib.js": ""}, "../store/lib", "src/store/lib.js")

    def test_jsx_beats_mjs(self):
        self.expect_target({"src/store/lib.mjs": "", "src/store/lib.jsx": ""}, "../store/lib", "src/store/lib.jsx")

    def test_cjs_is_the_last_js_extension(self):
        self.expect_target({"src/store/lib.cjs": ""}, "../store/lib", "src/store/lib.cjs")

    def test_index_order_with_several_index_files(self):
        self.expect_target({"src/store/lib/index.mjs": "", "src/store/lib/index.cjs": "",
                            "src/store/lib/index.js": ""}, "../store/lib", "src/store/lib/index.js")
        self.expect_target({"src/store/lib/index.js": "", "src/store/lib/index.tsx": ""}, "../store/lib",
                           "src/store/lib/index.tsx")

    def test_python_index_file_beats_init(self):
        files = {"src/ui/a.py": "from store.lib import x\n", "src/store/lib/__init__.py": "",
                 "src/store/lib/index.py": ""}
        self.repo(files, boundaries=[PY_RULE], source="src")
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("FAIL: src/ui/a.py:1 imports src/store/lib/index.py (ui-no-store): go through the API",
                      self.lines(proc))


class GlobTests(RepoCase):
    def exit_code(self, from_glob, importer, deny=("src/store/**",)):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)  # each probe gets its own repo so earlier files cannot leak in
        rule = {"name": "r", "from": [from_glob], "deny": list(deny), "message": "m"}
        self.repo({importer: 'import x from "src/store/db";\n'}, boundaries=[rule])
        return self.gate().returncode

    def assert_flagged(self, from_glob, importer):
        self.assertEqual(self.exit_code(from_glob, importer), 1)

    def assert_clean(self, from_glob, importer):
        self.assertEqual(self.exit_code(from_glob, importer), 0)

    def test_star_matches_within_one_segment(self):
        self.assert_flagged("src/*/a.ts", "src/ui/a.ts")
        self.assert_clean("src/*/a.ts", "src/ui/deep/a.ts")

    def test_double_star_slash_matches_zero_segments(self):
        self.assert_flagged("src/**/a.ts", "src/a.ts")
        self.assert_flagged("src/**/a.ts", "src/ui/a.ts")
        self.assert_flagged("src/**/a.ts", "src/ui/deep/a.ts")

    def test_trailing_double_star_matches_any_depth(self):
        self.assert_flagged("src/ui/**", "src/ui/deep/x/a.ts")

    def test_question_mark_matches_one_character(self):
        self.assert_flagged("src/u?/a.ts", "src/ui/a.ts")
        self.assert_clean("src/u?/a.ts", "src/uii/a.ts")

    def test_globs_are_anchored_at_both_ends(self):
        self.assert_clean("ui/**", "src/ui/a.ts")

    def test_deny_star_matches_within_one_segment(self):
        rule = {"name": "r", "from": ["src/ui/**"], "deny": ["src/store/*"], "message": "m"}
        self.repo({"src/ui/a.ts": 'import x from "../store/sub/db";\n', "src/store/sub/db.ts": ""}, boundaries=[rule])
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_scanned_extensions_and_skipped_folders(self):
        bad = 'import x from "../store/db";\n'
        self.repo({
            "src/ui/a.txt": bad,
            "src/ui/b.md": bad,
            "node_modules/pkg/c.ts": bad,
            "dist/d.ts": bad,
            "build/e.ts": bad,
            ".review/f.ts": bad,
            "src/store/db.ts": "",
        })
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("boundaries: 1 files, 0 failing, 0 allowed, 0 fixed, 0 unreadable", self.lines(proc))


class BareSpecifierTests(RepoCase):
    def test_bare_package_matched_as_written(self):
        rule = {"name": "no-react", "from": ["src/ui/**"], "deny": ["react"], "message": "m"}
        self.repo({"src/ui/a.ts": 'import R from "react";\n'}, boundaries=[rule])
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("FAIL: src/ui/a.ts:1 imports react (no-react): m", self.lines(proc))

    def test_scoped_package_subpath_matched_as_written(self):
        rule = {"name": "r", "from": ["src/ui/**"], "deny": ["@scope/**"], "message": "m"}
        self.repo({"src/ui/a.ts": 'import x from "@scope/pkg/sub";\n'}, boundaries=[rule])
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("FAIL: src/ui/a.ts:1 imports @scope/pkg/sub (r): m", self.lines(proc))

    def test_bare_specifier_is_not_resolved_against_files(self):
        rule = {"name": "r", "from": ["src/ui/**"], "deny": ["src/store/**"], "message": "m"}
        self.repo({"src/ui/a.ts": 'import x from "src/store/db";\n'}, boundaries=[rule])
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("FAIL: src/ui/a.ts:1 imports src/store/db (r): m", self.lines(proc))


class OutputTests(RepoCase):
    def test_fail_and_summary_lines_for_a_denied_import(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertEqual(self.lines(proc), [
            FAIL_DB,
            "boundaries: 2 files, 1 failing, 0 allowed, 0 fixed, 0 unreadable",
        ])

    def test_json_output_shape(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        proc = self.gate("--json")
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertEqual(json.loads(proc.stdout), {
            "violations": [{
                "rule": "ui-no-store", "file": "src/ui/a.ts", "line": 1, "target": "src/store/db.ts",
                "message": "go through the API", "allowed": False,
            }],
            "fixed": [],
            "files": 2,
            "unreadable": 0,
        })


class MalformedRuleTests(RepoCase):
    def check_rejected(self, boundaries, name_in_stderr=None):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""}, boundaries=boundaries)
        proc = self.gate()
        self.assertEqual(proc.returncode, 2, proc.stdout)
        if name_in_stderr:
            self.assertIn(name_in_stderr, proc.stderr)

    def test_rules_that_are_not_objects(self):
        self.check_rejected(["ui-no-store"])

    def test_missing_name(self):
        self.check_rejected([{"from": ["src/ui/**"], "deny": ["src/store/**"], "message": "m"}])

    def test_missing_from(self):
        self.check_rejected([{"name": "r1", "deny": ["src/store/**"], "message": "m"}], "r1")

    def test_missing_deny(self):
        self.check_rejected([{"name": "r2", "from": ["src/ui/**"], "message": "m"}], "r2")

    def test_missing_message(self):
        self.check_rejected([{"name": "r3", "from": ["src/ui/**"], "deny": ["src/store/**"]}], "r3")

    def test_from_not_a_list(self):
        self.check_rejected([{"name": "r4", "from": "src/ui/**", "deny": ["src/store/**"], "message": "m"}], "r4")

    def test_empty_deny_list(self):
        self.check_rejected([{"name": "r5", "from": ["src/ui/**"], "deny": [], "message": "m"}], "r5")

    def test_deny_with_non_string(self):
        self.check_rejected([{"name": "r6", "from": ["src/ui/**"], "deny": [1], "message": "m"}], "r6")

    def test_duplicate_name(self):
        rule = {"name": "dup", "from": ["src/ui/**"], "deny": ["src/store/**"], "message": "m"}
        self.check_rejected([rule, dict(rule)], "dup")

    def test_boundaries_not_a_list(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""}, boundaries=None)
        write(self.root, ".claude/sdd/config.json", json.dumps({"boundaries": {"name": "r7"}}))
        proc = self.gate()
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertIn("boundaries must be a list", proc.stderr)


class BaselineTests(RepoCase):
    def baseline_path(self):
        return self.root / ".claude/sdd/boundaries-baseline.json"

    def test_write_baseline_writes_entries_without_line_numbers(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        proc = self.gate("--write-baseline")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(self.baseline_path().read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["violations"], [
            {"rule": "ui-no-store", "file": "src/ui/a.ts", "target": "src/store/db.ts"},
        ])

    def test_write_baseline_honours_baseline_path(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        custom = self.root / "custom-baseline.json"
        proc = self.gate("--write-baseline", "--baseline", str(custom))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(custom.is_file())
        self.assertFalse(self.baseline_path().exists())

    def test_baselined_violation_prints_allowed_and_exits_zero(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        self.assertEqual(self.gate("--write-baseline").returncode, 0)
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(self.lines(proc), [
            "ALLOWED: src/ui/a.ts:1 imports src/store/db.ts (ui-no-store)",
            "boundaries: 2 files, 0 failing, 1 allowed, 0 fixed, 0 unreadable",
        ])

    def test_new_violation_still_fails_beside_baselined_one(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        self.assertEqual(self.gate("--write-baseline").returncode, 0)
        write(self.root, "src/ui/b.ts", 'import y from "../store/other";\n')
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("ALLOWED: src/ui/a.ts:1 imports src/store/db.ts (ui-no-store)", self.lines(proc))
        self.assertIn("FAIL: src/ui/b.ts:1 imports src/store/other (ui-no-store): go through the API",
                      self.lines(proc))

    def test_baseline_matches_by_rule_file_and_target_not_line(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        self.assertEqual(self.gate("--write-baseline").returncode, 0)
        write(self.root, "src/ui/a.ts", '// moved\n\nimport x from "../store/db";\n')
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("ALLOWED: src/ui/a.ts:3 imports src/store/db.ts (ui-no-store)", self.lines(proc))

    def test_fixed_baseline_entry_is_reported(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        self.assertEqual(self.gate("--write-baseline").returncode, 0)
        write(self.root, "src/ui/a.ts", "export const a = 1;\n")
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("FIXED: src/ui/a.ts no longer imports src/store/db.ts (ui-no-store)", self.lines(proc))
        self.assertIn("boundaries: 2 files, 0 failing, 0 allowed, 1 fixed, 0 unreadable", self.lines(proc))

    def test_repeated_lines_are_each_reported_and_one_entry_allows_them(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\nimport y from "../store/db";\n',
                   "src/store/db.ts": ""})
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("FAIL: src/ui/a.ts:1 imports src/store/db.ts (ui-no-store): go through the API", self.lines(proc))
        self.assertIn("FAIL: src/ui/a.ts:2 imports src/store/db.ts (ui-no-store): go through the API", self.lines(proc))
        self.assertEqual(self.gate("--write-baseline").returncode, 0)
        self.assertEqual(len(json.loads(self.baseline_path().read_text(encoding="utf-8"))["violations"]), 1)
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("ALLOWED: src/ui/a.ts:1 imports src/store/db.ts (ui-no-store)", self.lines(proc))
        self.assertIn("ALLOWED: src/ui/a.ts:2 imports src/store/db.ts (ui-no-store)", self.lines(proc))

    def test_missing_baseline_counts_as_empty(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        proc = self.gate("--baseline", str(self.root / "does-not-exist.json"))
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(FAIL_DB, self.lines(proc))

    def test_baseline_that_is_not_json_exits_two(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        write(self.root, ".claude/sdd/boundaries-baseline.json", "{not json")
        proc = self.gate()
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertIn("baseline", proc.stderr.lower())

    def test_baseline_entry_without_target_exits_two(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        write(self.root, ".claude/sdd/boundaries-baseline.json",
              json.dumps({"version": 1, "violations": [{"rule": "ui-no-store", "file": "src/ui/a.ts"}]}))
        proc = self.gate()
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertIn("baseline", proc.stderr.lower())


class DiscoveryTests(RepoCase):
    def test_jsx_mjs_cjs_tsx_are_scanned(self):
        bad = 'import x from "../store/db";\n'
        self.repo({"src/ui/a.jsx": bad, "src/ui/b.mjs": bad, "src/ui/c.cjs": bad, "src/ui/d.tsx": bad,
                   "src/store/db.ts": ""})
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        for name in ("a.jsx", "b.mjs", "c.cjs", "d.tsx"):
            self.assertIn(f"FAIL: src/ui/{name}:1 imports src/store/db.ts (ui-no-store): go through the API",
                          self.lines(proc))
        self.assertIn("boundaries: 5 files, 4 failing, 0 allowed, 0 fixed, 0 unreadable", self.lines(proc))

    def test_git_venv_and_venv_folders_are_skipped(self):
        bad = 'import x from "src/store/db";\n'
        self.repo({"src/ui/a.ts": bad, "src/store/db.ts": "", ".git/x.ts": bad, ".venv/x.py": bad,
                   "venv/x.ts": bad})
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertEqual([l for l in self.lines(proc) if l.startswith("FAIL")],
                         ["FAIL: src/ui/a.ts:1 imports src/store/db (ui-no-store): go through the API"])
        self.assertIn("boundaries: 2 files, 1 failing, 0 allowed, 0 fixed, 0 unreadable", self.lines(proc))

    def test_non_utf8_file_is_skipped_and_counted_as_unreadable(self):
        self.repo({"src/store/db.ts": ""})
        (self.root / "src/ui").mkdir(parents=True)
        (self.root / "src/ui/a.ts").write_bytes(b'\xff\xfe import x from "../store/db";\n')
        proc = self.gate()
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("boundaries: 2 files, 0 failing, 0 allowed, 0 fixed, 1 unreadable", self.lines(proc))
        proc = self.gate("--json")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        report = json.loads(proc.stdout)
        self.assertEqual(report["unreadable"], 1)
        self.assertEqual(report["violations"], [])


class ConfigErrorTests(RepoCase):
    def check_config(self, text, message):
        write(self.root, ".claude/sdd/config.json", text)
        write(self.root, "src/ui/a.ts", 'import x from "../store/db";\n')
        proc = self.gate()
        self.assertEqual(proc.returncode, 2, proc.stdout)
        self.assertIn(message, proc.stderr)

    def test_config_not_json(self):
        self.check_config("{not json", "cannot read config")

    def test_config_not_an_object(self):
        self.check_config("[]", "must be a JSON object")

    def test_source_dir_not_a_string(self):
        self.check_config(json.dumps({"boundaries": [UI_RULE], "source": {"dir": 5}}), "source.dir must be a string")


class CommentAndStringTests(RepoCase):
    def test_trailing_js_comment_after_import_still_reads_import(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db" // note\n', "src/store/db.ts": ""})
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(FAIL_DB, self.lines(proc))

    def test_double_slash_inside_string_is_not_a_comment(self):
        rule = {"name": "r", "from": ["src/ui/**"], "deny": ["http://*"], "message": "m"}
        self.repo({"src/ui/a.ts": 'import x from "http://x";\n'}, boundaries=[rule])
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("FAIL: src/ui/a.ts:1 imports http://x (r): m", self.lines(proc))

    def test_trailing_python_comment_after_import_still_reads_import(self):
        files = {"src/ui/a.py": "import os.path  # note\n", "src/store/db.py": "", "src/ui/x.py": ""}
        self.repo(files, boundaries=[PY_RULE], source="src")
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn("FAIL: src/ui/a.py:1 imports os.path (ui-no-store): go through the API", self.lines(proc))


class JsonReportTests(RepoCase):
    def test_no_rules_json_payload(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n'}, boundaries=None)
        proc = self.gate("--json")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(json.loads(proc.stdout), {"violations": [], "fixed": [], "files": 0, "unreadable": 0})

    def test_allowed_violation_has_allowed_true(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        self.assertEqual(self.gate("--write-baseline").returncode, 0)
        proc = self.gate("--json")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        report = json.loads(proc.stdout)
        self.assertEqual(report["violations"], [{
            "rule": "ui-no-store", "file": "src/ui/a.ts", "line": 1, "target": "src/store/db.ts",
            "message": "go through the API", "allowed": True,
        }])
        self.assertEqual(report["fixed"], [])

    def test_fixed_list_shape_in_json(self):
        self.repo({"src/ui/a.ts": 'import x from "../store/db";\n', "src/store/db.ts": ""})
        self.assertEqual(self.gate("--write-baseline").returncode, 0)
        write(self.root, "src/ui/a.ts", "export const a = 1;\n")
        proc = self.gate("--json")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(json.loads(proc.stdout), {
            "violations": [],
            "fixed": [{"rule": "ui-no-store", "file": "src/ui/a.ts", "target": "src/store/db.ts"}],
            "files": 2,
            "unreadable": 0,
        })


class RelativePythonDepthTests(RepoCase):
    RULE = {"name": "r", "from": ["pkg/sub/**", "pkg/sub/deep/**"], "deny": ["pkg/store**"], "message": "m"}

    def check(self, importer, text, files, expected_line):
        self.repo({importer: text, **files}, boundaries=[self.RULE])
        proc = self.gate()
        self.assertEqual(proc.returncode, 1, proc.stdout)
        self.assertIn(expected_line, self.lines(proc))

    def test_two_dots_resolves_to_module_file(self):
        self.check("pkg/sub/a.py", "from ..store import x\n", {"pkg/store.py": ""},
                   "FAIL: pkg/sub/a.py:1 imports pkg/store.py (r): m")

    def test_two_dots_resolves_to_package_init(self):
        self.check("pkg/sub/a.py", "from ..store import x\n", {"pkg/store/__init__.py": ""},
                   "FAIL: pkg/sub/a.py:1 imports pkg/store/__init__.py (r): m")

    def test_two_dots_unresolved_keeps_normalised_path(self):
        self.check("pkg/sub/a.py", "from ..store import x\n", {}, "FAIL: pkg/sub/a.py:1 imports pkg/store (r): m")

    def test_three_dots_resolves_to_module_file(self):
        self.check("pkg/sub/deep/a.py", "from ...store import x\n", {"pkg/store.py": ""},
                   "FAIL: pkg/sub/deep/a.py:1 imports pkg/store.py (r): m")

    def test_three_dots_resolves_to_package_init(self):
        self.check("pkg/sub/deep/a.py", "from ...store import x\n", {"pkg/store/__init__.py": ""},
                   "FAIL: pkg/sub/deep/a.py:1 imports pkg/store/__init__.py (r): m")

    def test_three_dots_unresolved_keeps_normalised_path(self):
        self.check("pkg/sub/deep/a.py", "from ...store import x\n", {}, "FAIL: pkg/sub/deep/a.py:1 imports pkg/store (r): m")

    def test_two_dots_module_with_submodule_path(self):
        self.check("pkg/sub/a.py", "from ..store.db import x\n", {"pkg/store/db.py": ""},
                   "FAIL: pkg/sub/a.py:1 imports pkg/store/db.py (r): m")


if __name__ == "__main__":
    unittest.main()
