"""Tests for plugins/sdd/scripts/proof.py: add, skip, check and list of the proof manifest."""
import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/sdd/scripts/proof.py"
sys.dont_write_bytecode = True  # keep __pycache__ out of the plugin directory
spec = importlib.util.spec_from_file_location("proof", SCRIPT)
proof = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proof)

try:
    import fcntl  # POSIX only; the killed-writer test needs it
except ImportError:  # pragma: no cover - Windows
    fcntl = None


def run(args, cwd, stdin=None, timeout=60):
    """Run the CLI as a subprocess in cwd."""
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, input=stdin,
                          capture_output=True, text=True, timeout=timeout)


def reset_store(root):
    shutil.rmtree(Path(root) / ".review", ignore_errors=True)


def manifest_path(root):
    return Path(root) / ".review/proof/manifest.json"


def read_manifest(root):
    return json.loads(manifest_path(root).read_text(encoding="utf-8"))


def write_manifest(root, data):
    p = manifest_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def entry(id_, scenario="Add an item", kind="output", phase="single", file=None, **extra):
    e = {"id": id_, "scenario": scenario, "kind": kind, "phase": phase,
         "file": file or f"{id_}-add-an-item-{phase}.txt", "created": "2026-12-02T10:00:00Z"}
    e.update(extra)
    return e


def manifest(*entries, skipped=None, version=1):
    return {"version": version, "skipped": skipped, "entries": list(entries)}


DESIGN = """# Design

## Architecture

### Component A

## QA Scenarios

### Scenario 1: Add an item

Steps.

### QA2: Remove an item

Steps.

## Edge Cases

### Not a scenario
"""


class ProofTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write_source(self, name="shot.png", data=b"fake-png-bytes"):
        p = self.root / name
        p.write_bytes(data)
        return p

    def write_design(self, text=DESIGN):
        p = self.root / "design.md"
        p.write_text(text, encoding="utf-8")
        return p

    def add(self, *args, scenario="Add an item", kind="output", text="200 OK", check=True, **fields):
        extra = [flag for k, v in fields.items() for flag in (f"--{k}", v)]
        r = run(["add", "--scenario", scenario, "--kind", kind, "--text", text, *extra, *args], self.root)
        if check:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def proof_dir_names(self):
        return sorted(p.name for p in (self.root / ".review/proof").iterdir())

    def touch_files(self, data):
        """Create the proof file each entry names, so only the defect under test can fail."""
        for e in data.get("entries", []) if isinstance(data, dict) else []:
            name = e.get("file") if isinstance(e, dict) else None
            if isinstance(name, str) and name and "/" not in name and "\\" not in name \
                    and name not in (".", ".."):
                folder = self.root / ".review/proof"
                folder.mkdir(parents=True, exist_ok=True)
                (folder / name).write_bytes(b"x")

    def check_fails(self, *extra):
        r = run(["check", *extra], self.root)
        return r.returncode, [line for line in r.stdout.splitlines() if line.startswith("FAIL:")]


class AddTests(ProofTestCase):
    def test_add_copies_file_and_appends_entry(self):
        src = self.write_source()
        r = run(["add", "--scenario", "Add an item", "--kind", "screenshot", "--file", str(src)], self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        dest = self.root / ".review/proof/P001-add-an-item-single.png"
        self.assertEqual(dest.read_bytes(), b"fake-png-bytes")
        gitignore = (self.root / ".review/.gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("*", [line.strip() for line in gitignore])
        m = read_manifest(self.root)
        self.assertEqual(m["version"], 1)
        self.assertIsNone(m["skipped"])
        self.assertEqual(len(m["entries"]), 1)
        e = m["entries"][0]
        self.assertEqual(e["id"], "P001")
        self.assertEqual(e["scenario"], "Add an item")
        self.assertEqual(e["kind"], "screenshot")
        self.assertEqual(e["phase"], "single")
        self.assertEqual(e["file"], "P001-add-an-item-single.png")
        datetime.fromisoformat(e["created"].replace("Z", "+00:00"))

    def test_optional_fields_are_stored(self):
        src = self.write_source()
        r = run(["add", "--scenario", "Add an item", "--kind", "screenshot", "--phase", "before",
                 "--file", str(src), "--note", "cart empty", "--agent", "qa-engineer",
                 "--command", "npm test", "--bug", "B1"], self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        e = read_manifest(self.root)["entries"][0]
        self.assertEqual(e["phase"], "before")
        self.assertEqual(e["file"], "P001-add-an-item-before.png")
        self.assertEqual(e["note"], "cart empty")
        self.assertEqual(e["agent"], "qa-engineer")
        self.assertEqual(e["command"], "npm test")
        self.assertEqual(e["bug"], "B1")

    def test_next_id_follows_highest_existing(self):
        write_manifest(self.root, manifest(entry("P002"), entry("P005")))
        self.add()
        ids = [e["id"] for e in read_manifest(self.root)["entries"]]
        self.assertEqual(ids, ["P002", "P005", "P006"])

    def test_text_or_stdin_requires_kind_output(self):
        self.add()
        before = manifest_path(self.root).read_bytes()
        for kind in ("screenshot", "recording", "trace"):
            for source in (["--text", "x"], ["--stdin"]):
                with self.subTest(kind=kind, source=source):
                    r = run(["add", "--scenario", "Add an item", "--kind", kind, *source], self.root,
                            stdin="x")
                    self.assertEqual(r.returncode, 2)
                    self.assertEqual(manifest_path(self.root).read_bytes(), before)

    def test_blank_scenario_and_optional_fields_are_rejected(self):
        cases = [["--scenario", ""], ["--scenario", "   "],
                 ["--note", ""], ["--note", "  "], ["--bug", ""], ["--agent", " "],
                 ["--command", ""]]
        for extra in cases:
            with self.subTest(extra=extra):
                args = ["add", "--scenario", "Add an item", "--kind", "output", "--text", "x"]
                if extra[0] == "--scenario":
                    args[2] = extra[1]
                else:
                    args += extra
                r = run(args, self.root)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertFalse(manifest_path(self.root).exists())

    def test_unwritable_store_exits_2_with_message(self):
        (self.root / ".review").write_text("not a folder", encoding="utf-8")  # blocks mkdir, even as root
        for args in (["add", "--scenario", "Add an item", "--kind", "output", "--text", "x"],
                     ["skip", "--reason", "docs only"]):
            with self.subTest(cmd=args[0]):
                r = run(args, self.root)
                self.assertEqual(r.returncode, 2)
                self.assertIn("cannot write", r.stderr)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores directory permissions")
    def test_read_only_root_exits_2_with_message(self):
        os.chmod(self.root, 0o555)
        self.addCleanup(os.chmod, self.root, 0o755)
        r = run(["skip", "--reason", "docs only"], self.root)
        self.assertEqual(r.returncode, 2)
        self.assertIn("cannot write", r.stderr)

    def test_text_and_stdin_write_txt_for_output(self):
        self.add(scenario="Login works", text="200 OK")
        r = run(["add", "--scenario", "Login works", "--kind", "output", "--stdin"], self.root,
                stdin="hello\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        m = read_manifest(self.root)
        self.assertEqual([e["file"] for e in m["entries"]],
                         ["P001-login-works-single.txt", "P002-login-works-single.txt"])
        self.assertEqual((self.root / ".review/proof/P001-login-works-single.txt").read_text(encoding="utf-8").strip(),
                         "200 OK")
        self.assertEqual((self.root / ".review/proof/P002-login-works-single.txt").read_text(encoding="utf-8").strip(),
                         "hello")

    def test_extension_is_last_suffix_lower_cased_or_none(self):
        for name, expected in [("a.tar.gz", "P001-add-an-item-single.gz"),
                               ("X.PNG", "P002-add-an-item-single.png"),
                               ("README", "P003-add-an-item-single")]:
            with self.subTest(name=name):
                src = self.write_source(name=name)
                r = run(["add", "--scenario", "Add an item", "--kind", "trace", "--file", str(src)], self.root)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue((self.root / ".review/proof" / expected).is_file())

    def test_empty_slug_becomes_entry(self):
        src = self.write_source()
        r = run(["add", "--scenario", "!!!", "--kind", "screenshot", "--file", str(src)], self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(read_manifest(self.root)["entries"][0]["file"], "P001-entry-single.png")

    def test_slug_is_lower_case_dash_separated_and_cut_to_40(self):
        self.add(scenario="  Add   an item!!  ")
        self.add(scenario="x" * 45)
        files = [e["file"] for e in read_manifest(self.root)["entries"]]
        self.assertEqual(files[0], "P001-add-an-item-single.txt")
        self.assertEqual(files[1], "P002-" + "x" * 40 + "-single.txt")

    def test_invalid_kind_or_phase_is_rejected_and_manifest_unchanged(self):
        self.add()
        before = manifest_path(self.root).read_bytes()
        names = self.proof_dir_names()
        for args in (["--kind", "video"], ["--kind", "output", "--phase", "during"]):
            with self.subTest(args=args):
                r = run(["add", "--scenario", "Add an item", "--text", "x", *args], self.root)
                self.assertEqual(r.returncode, 2)
                self.assertEqual(manifest_path(self.root).read_bytes(), before)
                self.assertEqual(self.proof_dir_names(), names)

    def test_bad_add_input_is_rejected_and_manifest_unchanged(self):
        self.add()
        before = manifest_path(self.root).read_bytes()
        empty = self.root / "empty.png"
        empty.write_bytes(b"")
        cases = {
            "no source": ["--kind", "output"],
            "two sources": ["--kind", "output", "--text", "x", "--file", "shot.png"],
            "missing file": ["--kind", "screenshot", "--file", "nope.png"],
            "empty file": ["--kind", "screenshot", "--file", str(empty)],
            "empty text": ["--kind", "output", "--text", ""],
        }
        for label, args in cases.items():
            with self.subTest(label=label):
                r = run(["add", "--scenario", "Add an item", *args], self.root)
                self.assertEqual(r.returncode, 2)
                self.assertEqual(manifest_path(self.root).read_bytes(), before)
        r = run(["add", "--scenario", "Add an item", "--kind", "output", "--stdin"], self.root, stdin="")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(manifest_path(self.root).read_bytes(), before)

    def test_unreadable_manifest_blocks_add_and_skip(self):
        variants = {
            "not json": "{ not json",
            "other version": json.dumps(manifest(entry("P001"), version=2)),
            "no entries": json.dumps({"version": 1, "skipped": None}),
        }
        for label, text in variants.items():
            with self.subTest(label=label):
                write_manifest(self.root, text)
                r = self.add(check=False)
                self.assertEqual(r.returncode, 2)
                self.assertEqual(manifest_path(self.root).read_text(encoding="utf-8"), text)
                r = run(["skip", "--reason", "docs only"], self.root)
                self.assertEqual(r.returncode, 2)
                self.assertEqual(manifest_path(self.root).read_text(encoding="utf-8"), text)

    def test_existing_gitignore_is_kept_or_extended(self):
        gi = self.root / ".review/.gitignore"
        gi.parent.mkdir(parents=True)
        gi.write_text("*\n", encoding="utf-8")
        self.add()
        self.assertEqual(gi.read_text(encoding="utf-8"), "*\n")
        gi.write_text("foo\n", encoding="utf-8")
        self.add()
        lines = [line.strip() for line in gi.read_text(encoding="utf-8").splitlines()]
        self.assertIn("foo", lines)
        self.assertIn("*", lines)

    def test_add_after_skip_clears_skipped(self):
        self.assertEqual(run(["skip", "--reason", "docs only"], self.root).returncode, 0)
        self.add()
        m = read_manifest(self.root)
        self.assertIsNone(m["skipped"])
        self.assertEqual(len(m["entries"]), 1)


class SkipTests(ProofTestCase):
    def test_skip_creates_folder_gitignore_and_manifest(self):
        r = run(["skip", "--reason", "docs only"], self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        m = read_manifest(self.root)
        self.assertEqual(m["skipped"], "docs only")
        self.assertEqual(m["entries"], [])
        self.assertTrue((self.root / ".review/.gitignore").is_file())

    def test_empty_reason_is_rejected(self):
        r = run(["skip", "--reason", ""], self.root)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(manifest_path(self.root).exists())


class CheckTests(ProofTestCase):
    def test_check_without_manifest_fails(self):
        rc, fails = self.check_fails()
        self.assertEqual(rc, 1)
        self.assertEqual(len(fails), 1, fails)

    def test_empty_proof_file_fails(self):
        self.add()
        (self.root / ".review/proof/P001-add-an-item-single.txt").write_bytes(b"")
        rc, fails = self.check_fails()
        self.assertEqual(rc, 1)
        self.assertEqual(len(fails), 1, fails)
        self.assertIn("file is empty", fails[0])

    def test_valid_manifest_without_design_passes(self):
        self.add()
        r = run(["check"], self.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK: 1 entries", r.stdout)

    def test_missing_scenario_proof_fails_naming_it(self):
        self.add(scenario="Add an item")
        design = self.write_design()
        r = run(["check", "--design", str(design)], self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn('FAIL: no proof for QA scenario "Remove an item"', r.stdout.splitlines())
        self.assertEqual(r.stdout.count("FAIL:"), 1)
        self.assertNotIn("Component A", r.stdout)
        self.assertNotIn("Not a scenario", r.stdout)

    def test_scenario_titles_match_ignoring_prefix_case_and_space(self):
        self.add(scenario=" ADD AN ITEM ")
        self.add(scenario="Remove an item")
        r = run(["check", "--design", str(self.write_design())], self.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK:", r.stdout)

    def test_entry_side_prefix_is_ignored_when_matching(self):
        self.add(scenario="Scenario 1: Checkout")
        self.add(scenario="QA2: Remove an item")
        design = self.write_design("## QA Scenarios\n\n### Checkout\n\n### Remove an item\n")
        r = run(["check", "--design", str(design)], self.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK: 2 entries", r.stdout)

    def test_internal_whitespace_runs_are_collapsed_when_matching(self):
        self.add(scenario="Add an item")
        self.add(scenario="Remove   an  item")
        design = self.write_design("## QA Scenarios\n\n### Add  an   item\n\n### Remove an item\n")
        r = run(["check", "--design", str(design)], self.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_design_without_qa_scenarios_requires_nothing(self):
        self.add()
        design = self.write_design("# Design\n\n## QA Scenarios\n\nNone.\n")
        r = run(["check", "--design", str(design)], self.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_heading_level_of_the_design_template_is_read(self):
        self.add(scenario="Checkout")
        text = ("# D\n\n## Test Scenarios\n\n### QA Scenarios\n\n#### Checkout\n\nsteps\n\n"
                "#### Remove an item\n\n## Edge Cases\n\n#### Not a scenario\n")
        r = run(["check", "--design", str(self.write_design(text))], self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn('no proof for QA scenario "Remove an item"', r.stdout)
        self.assertNotIn("Checkout", r.stdout)
        self.assertNotIn("Not a scenario", r.stdout)

    def test_a_sibling_heading_ends_the_template_section(self):
        self.add(scenario="Checkout")
        text = "### QA Scenarios\n\n#### Checkout\n\n### Notes\n\n#### Other\n"
        r = run(["check", "--design", str(self.write_design(text))], self.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_scenarios_written_as_bullets_only_fail_instead_of_passing_unread(self):
        self.add()
        for level in ("##", "###"):
            design = self.write_design(f"{level} QA Scenarios\n\n- open the cart and check out\n")
            r = run(["check", "--design", str(design)], self.root)
            self.assertEqual(r.returncode, 1, level)
            self.assertIn("give each QA scenario its own heading", r.stdout)

    def test_indented_and_numbered_lists_fail_like_plain_bullets(self):
        self.add()
        for item in ("  - open the cart", "+ open the cart", "1. open the cart"):
            with self.subTest(item=item):
                r = run(["check", "--design", str(self.write_design(f"### QA Scenarios\n\n{item}\n"))], self.root)
                self.assertEqual(r.returncode, 1, r.stdout)

    def test_the_shipped_template_has_a_titled_scenario(self):
        text = (Path(__file__).resolve().parents[1] / "plugins/sdd/templates/docs/design.md").read_text("utf-8")
        self.add()
        r = run(["check", "--design", str(self.write_design(text))], self.root)
        self.assertIn("no proof for QA scenario", r.stdout)

    def test_design_without_qa_heading_fails(self):
        self.add()
        design = self.write_design("# Design\n\n## Architecture\n\n### Thing\n")
        r = run(["check", "--design", str(design)], self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL:", r.stdout)

    def test_missing_design_file_fails(self):
        self.add()
        r = run(["check", "--design", str(self.root / "absent.md")], self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL:", r.stdout)

    def test_unpaired_bug_proof_fails_naming_bug(self):
        self.add(phase="before", bug="B1")
        r = run(["check"], self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL:", r.stdout)
        self.assertIn("B1", r.stdout)

    def test_bug_with_after_only_also_fails(self):
        self.add(phase="after", bug="B2")
        r = run(["check"], self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("B2", r.stdout)

    def test_paired_bug_proof_passes(self):
        self.add(phase="before", bug="B1")
        self.add(phase="after", bug="B1")
        r = run(["check"], self.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_skipped_proof_passes_with_reason(self):
        self.assertEqual(run(["skip", "--reason", "docs only"], self.root).returncode, 0)
        r = run(["check", "--design", str(self.write_design())], self.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SKIPPED: docs only", r.stdout)

    def test_skip_still_runs_manifest_checks(self):
        write_manifest(self.root, {"version": 1, "skipped": "docs only",
                                   "entries": [entry("P001"), entry("P001", scenario="Other")]})
        r = run(["check", "--design", str(self.write_design())], self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL:", r.stdout)

    def expect_single_fail(self, data, expected):
        """Only the targeted defect may fail: the proof files exist, so exactly one FAIL line."""
        self.touch_files(data)
        write_manifest(self.root, data)
        rc, fails = self.check_fails()
        self.assertEqual(rc, 1)
        self.assertEqual(len(fails), 1, fails)
        self.assertIn(expected, fails[0])

    def test_unknown_version_fails(self):
        self.expect_single_fail(manifest(entry("P001"), version=2), "unknown manifest version")

    def test_duplicate_id_fails(self):
        self.expect_single_fail(manifest(entry("P001"), entry("P001", scenario="Other")),
                                "duplicate id P001")

    def test_missing_field_fails(self):
        e = entry("P001")
        del e["kind"]
        self.expect_single_fail(manifest(e), "missing field kind")

    def test_file_outside_proof_folder_fails(self):
        for name in ("sub/P001.txt", "../P001.txt", "..", "/etc/passwd"):
            with self.subTest(name=name):
                reset_store(self.root)
                self.expect_single_fail(manifest(entry("P001", file=name)),
                                        "file must be a name inside .review/proof/")

    def test_missing_proof_file_fails(self):
        write_manifest(self.root, manifest(entry("P001")))
        rc, fails = self.check_fails()
        self.assertEqual(rc, 1)
        self.assertEqual(len(fails), 1, fails)
        self.assertIn("file is missing", fails[0])

    def test_empty_proof_file_in_manifest_fails(self):
        write_manifest(self.root, manifest(entry("P001")))
        folder = self.root / ".review/proof"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "P001-add-an-item-single.txt").write_bytes(b"")
        rc, fails = self.check_fails()
        self.assertEqual(rc, 1)
        self.assertEqual(len(fails), 1, fails)
        self.assertIn("file is empty", fails[0])

    def test_unknown_kind_fails(self):
        self.expect_single_fail(manifest(entry("P001", kind="video")), "unknown kind 'video'")

    def test_unknown_phase_fails(self):
        self.expect_single_fail(manifest(entry("P001", phase="during")), "unknown phase 'during'")

    def test_non_iso_created_fails(self):
        self.expect_single_fail(manifest(entry("P001", created="yesterday")),
                                "created is not an ISO-8601 time")

    def test_empty_or_non_string_scenario_fails(self):
        for scenario in ("", "   ", 5):
            with self.subTest(scenario=scenario):
                reset_store(self.root)
                self.expect_single_fail(manifest(entry("P001", scenario=scenario)),
                                        "scenario must not be empty")

    def test_empty_bug_fails(self):
        self.expect_single_fail(manifest(entry("P001", bug="")), "bug must not be empty")

    def test_malformed_id_fails(self):
        for bad in ("P12", "X001", "p001", "P1a"):
            with self.subTest(id=bad):
                reset_store(self.root)
                self.expect_single_fail(manifest(entry(bad, file=f"{bad}-x-single.txt")),
                                        "id must be P followed by three or more digits")

    def test_non_string_id_fails(self):
        self.expect_single_fail(manifest(entry(1, file="P001-x-single.txt")),
                                "id must be a string")

    def test_each_manifest_problem_gets_its_own_fail_line(self):
        self.touch_files(manifest(entry("P001"), entry("P001", scenario="Other")))
        write_manifest(self.root, manifest(entry("P001"), entry("P001", scenario="Other"), version=2))
        rc, fails = self.check_fails()
        self.assertEqual(rc, 1)
        self.assertEqual(len(fails), 2, fails)

    def test_non_json_manifest_prints_one_fail(self):
        write_manifest(self.root, "{ not json")
        r = run(["check"], self.root)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.count("FAIL:"), 1)


class ListTests(ProofTestCase):
    def test_list_prints_markdown_table_for_entries(self):
        self.add(scenario="Add an item")
        self.add(scenario="Remove an item")
        r = run(["list", "--md"], self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = [line for line in r.stdout.splitlines() if line.startswith("|")]
        self.assertGreaterEqual(len(rows), 4)  # header, separator, two entries
        self.assertEqual(rows[0], "| Scenario | Kind | Phase | Bug | File | Commit | Note |")
        self.assertIn("Add an item", r.stdout)
        self.assertIn("Remove an item", r.stdout)
        self.assertTrue(r.stdout.startswith("2 records for 2 scenarios.\n\n<details>"), r.stdout)
        self.assertTrue(r.stdout.endswith("|\n\n</details>\n"), r.stdout)

    def test_empty_list_prints_no_proof_recorded(self):
        for args in (["list"], ["list", "--md"]):
            with self.subTest(args=args):
                r = run(args, self.root)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("No proof recorded.", r.stdout)

    def test_bug_entries_show_their_bug(self):
        self.add(phase="before", bug="B1")
        self.add(phase="after", bug="B1")
        md = run(["list", "--md"], self.root).stdout.splitlines()
        self.assertEqual(sum(1 for line in md if line.startswith("|") and "B1" in line), 2)
        plain = run(["list"], self.root).stdout.splitlines()
        self.assertEqual(sum(1 for line in plain if "B1" in line), 2)

    def test_skip_reason_is_printed_first(self):
        run(["skip", "--reason", "docs only"], self.root)
        for args in (["list"], ["list", "--md"]):
            with self.subTest(args=args):
                r = run(args, self.root)
                self.assertEqual(r.stdout.splitlines()[0], "Proof skipped: docs only")


class HeadTests(ProofTestCase):
    """VI-3.3: each new entry records the commit it was made on (empty outside git)."""

    def git(self, *args):
        r = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def commit(self, message):
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                 "commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def test_add_records_head_of_the_repository(self):
        self.git("init", "-q")
        head = self.commit("init")
        self.add()
        self.assertEqual(read_manifest(self.root)["entries"][0]["head"], head)

    def test_head_follows_new_commits(self):
        self.git("init", "-q")
        self.commit("init")
        self.add(scenario="First")
        second = self.commit("second")
        self.add(scenario="Second")
        heads = [e["head"] for e in read_manifest(self.root)["entries"]]
        self.assertEqual(heads[1], second)
        self.assertNotEqual(heads[0], heads[1])

    def test_add_outside_git_records_empty_head(self):
        self.add()
        self.assertEqual(read_manifest(self.root)["entries"][0]["head"], "")

    def test_list_md_commit_column_shows_first_seven_characters(self):
        self.git("init", "-q")
        head = self.commit("init")
        self.add()
        md = run(["list", "--md"], self.root).stdout
        rows = [line for line in md.splitlines() if line.startswith("|")]
        self.assertIn("Commit", rows[0])
        self.assertIn(f" {head[:7]} ", rows[2])
        self.assertNotIn(head, md)

    def test_list_md_commit_column_is_blank_for_entries_without_head(self):
        write_manifest(self.root, manifest(entry("P001")))
        md = run(["list", "--md"], self.root).stdout
        rows = [line for line in md.splitlines() if line.startswith("|")]
        self.assertEqual(rows[2].count("|"), rows[0].count("|"))


class ConcurrencyTests(ProofTestCase):
    def test_ten_concurrent_adds_get_distinct_ids(self):
        procs = [subprocess.Popen([sys.executable, str(SCRIPT), "add", "--scenario", "Load page",
                                   "--kind", "output", "--text", f"run {i}"],
                                  cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for i in range(10)]
        for p in procs:
            out, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err)
        entries = read_manifest(self.root)["entries"]
        ids = [e["id"] for e in entries]
        self.assertEqual(len(entries), 10)
        self.assertEqual(len(set(ids)), 10)
        self.assertEqual(sorted(ids), [f"P{i:03d}" for i in range(1, 11)])

    def test_reader_never_sees_partial_manifest(self):
        self.add(scenario="Load page")
        procs = [subprocess.Popen([sys.executable, str(SCRIPT), "add", "--scenario", "Load page",
                                   "--kind", "output", "--text", f"run {i}"],
                                  cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for i in range(20)]
        reads = 0
        deadline = time.monotonic() + 120
        path = manifest_path(self.root)
        while True:  # read at least once, then keep reading until every add has exited
            self.assertLess(time.monotonic(), deadline, "adds did not finish")
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:  # a partial write would land here
                self.fail(f"manifest read while adds ran was not valid JSON: {exc}")
            self.assertIsInstance(data["entries"], list)
            reads += 1
            if all(p.poll() is not None for p in procs):
                break
        for p in procs:
            _, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err)
        self.assertGreater(reads, 0)
        self.assertEqual(len(read_manifest(self.root)["entries"]), 21)

    @unittest.skipIf(fcntl is None, "needs fcntl.flock (POSIX)")
    def test_killed_writer_does_not_block_later_adds(self):
        holder = (
            "import fcntl, os, time\n"
            "os.makedirs('.review/proof', exist_ok=True)\n"
            "f = open('.review/proof/.lock', 'a+')\n"
            "fcntl.flock(f, fcntl.LOCK_EX)\n"
            "print('locked', flush=True)\n"
            "time.sleep(120)\n"
        )
        p = subprocess.Popen([sys.executable, "-c", holder], cwd=self.root,
                             stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(p.stdout.readline().strip(), "locked")
            p.kill()
            p.wait(timeout=30)
        finally:
            if p.poll() is None:
                p.kill()
            p.stdout.close()
        r = self.add()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(read_manifest(self.root)["entries"]), 1)


class ScriptTests(ProofTestCase):
    def test_help_exits_zero(self):
        r = run(["--help"], self.root)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_script_is_executable_with_python_shebang(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        self.assertTrue(SCRIPT.read_text(encoding="utf-8").startswith("#!/usr/bin/env python3"))

    def test_module_docstring_describes_each_subcommand(self):
        doc = proof.__doc__ or ""
        self.assertIn("Usage", doc)
        for sub in ("add", "skip", "check", "list"):
            self.assertIn(sub, doc)

    def test_imports_only_standard_library(self):
        names = getattr(sys, "stdlib_module_names", None)
        if names is None:
            self.skipTest("sys.stdlib_module_names needs Python 3.10+")
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                modules.add(node.module.split(".")[0])
        for m in modules:
            with self.subTest(module=m):
                self.assertIn(m, names)


if __name__ == "__main__":
    unittest.main()
