"""Tests for gate-readiness.py: the VI-1.2 readiness table per profile, strict refusals,
Markdown output and bad input. Each test runs the script as a subprocess on a temp config."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/sdd/scripts/gate-readiness.py"

GATES = ["test", "lint", "design", "boundaries", "mutation", "qa", "explore", "proof",
         "review", "review-second", "risk"]

BARE = {"commands": {"test": "npm test"}}

FULL = {
    "commands": {"test": "npm test", "lint": "npm run lint", "mutate": "npx stryker run",
                 "devHost": "npm run dev:host"},
    "boundaries": [{"name": "ui-no-store", "from": ["src/ui/**"], "deny": ["src/store/**"]}],
    "verify": {"cli": ".claude/verify/verify"},
    "devServer": {"url": "http://localhost:3000"},
    "review": {"sensitivePaths": ["src/auth/**"],
               "secondOpinion": {"command": "codex exec -"}},
}

# Expected status per gate for the bare config, as 'RUN', 'SKIP' or 'WARN <key>'.
BARE_FAST = {"test": "RUN", "lint": "SKIP", "design": "SKIP",
             "boundaries": "SKIP", "mutation": "SKIP", "qa": "SKIP",
             "explore": "SKIP", "proof": "SKIP", "review": "RUN", "review-second": "SKIP",
             "risk": "RUN"}
BARE_STANDARD = {"test": "RUN", "lint": "SKIP", "design": "RUN",
                 "boundaries": "SKIP", "mutation": "SKIP", "qa": "RUN",
                 "explore": "RUN", "proof": "RUN", "review": "RUN",
                 "review-second": "SKIP", "risk": "RUN"}
BARE_STRICT = {"test": "RUN", "lint": "SKIP", "design": "RUN",
               "boundaries": "SKIP", "mutation": "WARN commands.mutate",
               "qa": "RUN", "explore": "RUN", "proof": "RUN",
               "review": "RUN", "review-second": "SKIP",
               "risk": "RUN"}

FULL_FAST = {"test": "RUN", "lint": "RUN", "design": "SKIP", "boundaries": "RUN",
             "mutation": "SKIP", "qa": "SKIP", "explore": "SKIP", "proof": "SKIP",
             "review": "RUN", "review-second": "SKIP", "risk": "RUN"}
FULL_STANDARD = {"test": "RUN", "lint": "RUN", "design": "RUN", "boundaries": "RUN",
                 "mutation": "SKIP", "qa": "RUN", "explore": "RUN", "proof": "RUN",
                 "review": "RUN", "review-second": "SKIP", "risk": "RUN"}
FULL_STRICT = {gate: "RUN" for gate in GATES}

TABLE = {
    ("bare", "fast"): BARE_FAST,
    ("bare", "standard"): BARE_STANDARD,
    ("bare", "strict"): BARE_STRICT,
    ("full", "fast"): FULL_FAST,
    ("full", "standard"): FULL_STANDARD,
    ("full", "strict"): FULL_STRICT,
}
CONFIGS = {"bare": BARE, "full": FULL}


def shapes(out):
    """Map each gate line to 'RUN', 'SKIP' or 'WARN <key>' (the key from '(set <key>)')."""
    result = {}
    for line in out.splitlines():
        if line.startswith("RUN "):
            result[line[4:]] = "RUN"
        elif line.startswith("SKIP "):
            result[line[5:].split(":", 1)[0]] = "SKIP"
        elif line.startswith("WARN "):
            gate = line[5:].split(":", 1)[0]
            result[gate] = "WARN " + line.rsplit("(set ", 1)[1].rstrip(")")
    return result


def gate_lines(out):
    return [line for line in out.splitlines()
            if line.split(" ", 1)[0] in ("RUN", "SKIP", "WARN")]


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def write_config(self, data):
        path = self.dir / "config.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return path

    def run_script(self, *args, cwd=None):
        r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True,
                           text=True, encoding="utf-8", cwd=cwd or self.dir)
        return r.returncode, r.stdout, r.stderr

    def readiness(self, config, *args):
        return self.run_script("--config", self.write_config(config), *args)


class TableTests(ReadinessTests):
    def test_gate_order_is_fixed(self):
        _, out, _ = self.readiness(BARE, "--profile", "standard")
        self.assertEqual(list(shapes(out)), GATES)

    def test_every_row_for_every_profile(self):
        for (config_name, profile), expected in TABLE.items():
            with self.subTest(config=config_name, profile=profile):
                _, out, _ = self.readiness(CONFIGS[config_name], "--profile", profile)
                self.assertEqual(shapes(out), expected)

    def test_design_runs_only_for_standard_and_strict(self):
        _, out, _ = self.readiness(BARE, "--profile", "fast")
        self.assertIn("SKIP design: profile fast", out.splitlines())
        _, out, _ = self.readiness(BARE, "--profile", "standard")
        self.assertIn("RUN design", out.splitlines())

    def test_mutation_skipped_unless_strict_or_pipeline_mutate(self):
        _, out, _ = self.readiness(FULL, "--profile", "standard")
        self.assertEqual(shapes(out)["mutation"], "SKIP")

    def test_mutation_asked_by_pipeline_mutate_under_fast_with_command_runs(self):
        config = dict(FULL, pipeline={"mutate": True})
        _, out, _ = self.readiness(config, "--profile", "fast")
        self.assertEqual(shapes(out)["mutation"], "RUN")

    def test_mutation_asked_by_pipeline_mutate_without_command_warns(self):
        config = {"commands": {"test": "npm test"}, "pipeline": {"mutate": True}}
        code, out, _ = self.readiness(config, "--profile", "fast")
        self.assertEqual(shapes(out)["mutation"], "WARN commands.mutate")
        self.assertEqual(code, 0)

    def test_qa_skipped_under_fast_even_with_verify_cli(self):
        _, out, _ = self.readiness(FULL, "--profile", "fast")
        self.assertEqual(shapes(out)["qa"], "SKIP")

    def test_explore_runs_with_dev_server_url_alone(self):
        config = {"commands": {"test": "npm test"}, "devServer": {"url": "http://x"}}
        _, out, _ = self.readiness(config, "--profile", "standard")
        self.assertEqual(shapes(out)["explore"], "RUN")
        self.assertEqual(shapes(out)["qa"], "RUN")

    def test_explore_runs_with_dev_host_alone(self):
        config = {"commands": {"test": "npm test", "devHost": "npm run dev:host"}}
        _, out, _ = self.readiness(config, "--profile", "standard")
        self.assertEqual(shapes(out)["explore"], "RUN")

    def test_explore_off_by_pipeline_setting_skips_and_proof_still_runs(self):
        config = dict(FULL, pipeline={"explore": False})
        _, out, _ = self.readiness(config, "--profile", "standard")
        self.assertEqual(shapes(out)["explore"], "SKIP")
        self.assertEqual(shapes(out)["proof"], "RUN")
        self.assertIn("SKIP explore: explore is off", out.splitlines())

    def test_explore_on_by_pipeline_setting_under_fast_runs_proof(self):
        config = dict(FULL, pipeline={"explore": True})
        _, out, _ = self.readiness(config, "--profile", "fast")
        self.assertEqual(shapes(out)["explore"], "RUN")
        self.assertEqual(shapes(out)["proof"], "RUN")
        self.assertEqual(shapes(out)["qa"], "SKIP")

    def test_explore_on_under_fast_runs_without_a_driver(self):
        config = {"commands": {"test": "npm test"}, "pipeline": {"explore": True}}
        _, out, _ = self.readiness(config, "--profile", "fast")
        self.assertEqual(shapes(out)["explore"], "RUN")
        self.assertEqual(shapes(out)["proof"], "RUN")

    def test_proof_skipped_under_fast_without_explore(self):
        _, out, _ = self.readiness(FULL, "--profile", "fast")
        self.assertIn("SKIP proof: profile fast", out.splitlines())

    def test_review_second_skipped_outside_strict_even_when_set(self):
        _, out, _ = self.readiness(FULL, "--profile", "standard")
        self.assertEqual(shapes(out)["review-second"], "SKIP")

    def test_review_second_is_optional_under_strict(self):
        config = {"commands": {"test": "npm test"}, "review": {"sensitivePaths": ["a/**"]}}
        code, out, _ = self.readiness(config, "--profile", "strict")
        self.assertEqual(shapes(out)["review-second"], "SKIP")
        self.assertNotIn("FAIL: strict requires review-second", out)

    def test_boundaries_empty_list_is_not_set(self):
        config = dict(BARE, boundaries=[])
        _, out, _ = self.readiness(config, "--profile", "standard")
        self.assertEqual(shapes(out)["boundaries"], "SKIP")

    def test_risk_runs_with_an_empty_list(self):
        config = {"commands": {"test": "npm test"}, "review": {"sensitivePaths": []}}
        _, out, _ = self.readiness(config, "--profile", "standard")
        self.assertEqual(shapes(out)["risk"], "RUN")

    def test_review_always_runs(self):
        for profile in ("fast", "standard", "strict"):
            with self.subTest(profile=profile):
                _, out, _ = self.readiness(BARE, "--profile", profile)
                self.assertEqual(shapes(out)["review"], "RUN")


class StrictTests(ReadinessTests):
    def test_strict_refuses_inert_mutation_gate(self):
        code, out, _ = self.readiness(BARE, "--profile", "strict")
        self.assertIn("FAIL: strict requires mutation: set commands.mutate", out.splitlines())
        self.assertEqual(code, 1)

    def test_fail_lines_follow_the_last_gate_line(self):
        _, out, _ = self.readiness(BARE, "--profile", "strict")
        self.assertEqual(out.splitlines()[-1], "FAIL: strict requires mutation: set commands.mutate")
        self.assertEqual(len(gate_lines(out)), 11)

    def test_strict_refuses_missing_test_command(self):
        config = {"commands": {"mutate": "npx stryker run"}}
        code, out, _ = self.readiness(config, "--profile", "strict")
        self.assertIn("FAIL: strict requires test: set commands.test", out.splitlines())
        self.assertNotIn("FAIL: strict requires mutation", out)
        self.assertEqual(code, 1)

    def test_strict_reports_both_refusals_in_gate_order(self):
        code, out, _ = self.readiness({"commands": {}}, "--profile", "strict")
        fails = [line for line in out.splitlines() if line.startswith("FAIL:")]
        self.assertEqual(fails, ["FAIL: strict requires test: set commands.test",
                                 "FAIL: strict requires mutation: set commands.mutate"])
        self.assertEqual(code, 1)

    def test_strict_with_test_and_mutate_set_passes(self):
        code, out, _ = self.readiness(FULL, "--profile", "strict")
        self.assertNotIn("FAIL", out)
        self.assertEqual(code, 0)

    def test_no_linter_is_fine_under_strict(self):
        config = {"commands": {"test": "npm test", "mutate": "npx stryker run"}}
        code, out, _ = self.readiness(config, "--profile", "strict")
        self.assertEqual(shapes(out)["lint"], "SKIP")
        self.assertNotIn("FAIL", out)
        self.assertEqual(code, 0)

    def test_missing_test_command_is_only_a_warning_under_fast_and_standard(self):
        config = {"commands": {"mutate": "npx stryker run"}}
        for profile in ("fast", "standard"):
            with self.subTest(profile=profile):
                code, out, _ = self.readiness(config, "--profile", profile)
                self.assertEqual(shapes(out)["test"], "WARN commands.test")
                self.assertNotIn("FAIL", out)
                self.assertEqual(code, 0)

    def test_missing_mutate_is_only_a_warning_under_standard(self):
        code, out, _ = self.readiness(BARE, "--profile", "standard")
        self.assertEqual(code, 0)
        self.assertNotIn("FAIL", out)

    def test_a_missing_linter_is_no_warning(self):
        code, out, _ = self.readiness(BARE, "--profile", "standard")
        self.assertIn("SKIP lint: no linter in this repository", out.splitlines())
        self.assertEqual(code, 0)


class BddScenarioTests(ReadinessTests):
    def test_readiness_lists_every_gate(self):
        code, out, _ = self.readiness(BARE, "--profile", "standard")
        lines = out.splitlines()
        self.assertEqual(len(lines), 11)
        self.assertEqual(lines[0], "RUN test")
        self.assertEqual(lines[2], "RUN design")
        self.assertEqual(lines[-1], "RUN risk")
        self.assertEqual(code, 0)

    def test_every_line_has_single_spaces_and_a_known_shape(self):
        _, out, _ = self.readiness(BARE, "--profile", "strict")
        for line in gate_lines(out):
            with self.subTest(line=line):
                self.assertNotIn("  ", line)
                ok = (line.startswith("RUN ") and " " not in line[4:]) or \
                     (line.startswith("SKIP ") and ": " in line) or \
                     (line.startswith("WARN ") and line.endswith(")") and " (set " in line)
                self.assertTrue(ok, line)

    def test_readiness_renders_markdown(self):
        code, out, _ = self.readiness(BARE, "--profile", "standard")
        md_code, md, _ = self.readiness(BARE, "--profile", "standard", "--md")
        lines = md.splitlines()
        self.assertEqual(lines[0], "| Gate | Status | Note |")
        rows = [line for line in lines if line.startswith("| ") and not line.startswith("| Gate")]
        self.assertEqual(len(rows), 11)
        self.assertIn("| test | RUN |  |", rows)
        for row in rows:
            gate, status, note = [c.strip() for c in row.strip("|").split("|")]
            if status == "RUN":
                self.assertEqual(note, "")
            elif status == "WARN":
                self.assertTrue(note.endswith(")") and "(set " in note, row)
            else:
                self.assertEqual(status, "SKIP", row)
                self.assertTrue(note, row)
        self.assertEqual(md_code, code)

    def test_markdown_exit_code_matches_plain_for_every_profile(self):
        for config_name, config in CONFIGS.items():
            for profile in ("fast", "standard", "strict"):
                with self.subTest(config=config_name, profile=profile):
                    plain_code, _, _ = self.readiness(config, "--profile", profile)
                    md_code, md, _ = self.readiness(config, "--profile", profile, "--md")
                    self.assertEqual(md_code, plain_code)
                    self.assertEqual(len([l for l in md.splitlines() if l.startswith("| ")]), 12)

    def test_markdown_shapes_match_plain_shapes(self):
        for profile in ("fast", "standard", "strict"):
            with self.subTest(profile=profile):
                _, plain, _ = self.readiness(BARE, "--profile", profile)
                _, md, _ = self.readiness(BARE, "--profile", profile, "--md")
                rows = {}
                for line in md.splitlines()[2:]:
                    if not line.startswith("| "):
                        break
                    gate, status, note = [c.strip() for c in line.strip("|").split("|")]
                    rows[gate] = "WARN " + note.rsplit("(set ", 1)[1].rstrip(")") \
                        if status == "WARN" else status
                self.assertEqual(rows, shapes(plain))

    def test_markdown_fail_lines_follow_a_blank_line_after_the_table(self):
        code, md, _ = self.readiness(BARE, "--profile", "strict", "--md")
        lines = md.splitlines()
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 15)
        self.assertEqual(lines[12], "| risk | RUN |  |")
        self.assertEqual(lines[13], "")
        self.assertEqual(lines[14], "FAIL: strict requires mutation: set commands.mutate")

    def test_bad_config_json_exits_2(self):
        code, out, err = self.readiness("{not json", "--profile", "standard")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("config", err)

    def test_config_not_an_object_exits_2(self):
        code, _, err = self.readiness("[1, 2]", "--profile", "standard")
        self.assertEqual(code, 2)
        self.assertIn("config", err)

    def test_missing_config_exits_2(self):
        code, out, err = self.run_script("--config", self.dir / "absent.json")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("config", err)

    def test_default_config_path_is_read_from_the_working_directory(self):
        code, out, err = self.run_script(cwd=self.dir)
        self.assertEqual((code, shapes(out)["test"]), (0, "WARN commands.test"), err)
        (self.dir / ".claude/sdd").mkdir(parents=True)
        (self.dir / ".claude/sdd/config.json").write_text(json.dumps(BARE), encoding="utf-8")
        code, out, err = self.run_script(cwd=self.dir)
        self.assertEqual(code, 0, err)
        self.assertEqual(shapes(out)["test"], "RUN")

    def test_unknown_profile_flag_exits_2(self):
        code, out, err = self.readiness(BARE, "--profile", "turbo")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("turbo", err)

    def test_unknown_pipeline_profile_exits_2(self):
        code, _, err = self.readiness({"commands": {"test": "t"}, "pipeline": {"profile": "turbo"}})
        self.assertEqual(code, 2)
        self.assertIn("turbo", err)


def set_path(config, dotted, value):
    node = config
    *parents, leaf = dotted.split(".")
    for part in parents:
        node = node.setdefault(part, {})
    node[leaf] = value
    return config


class PinTests(ReadinessTests):
    def test_non_utf8_config_exits_2_without_traceback(self):
        path = self.dir / "config.json"
        path.write_bytes(b'{"commands": {"test": "\xff\xfe"}}')
        code, out, err = self.run_script("--config", path)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("config", err)
        self.assertNotIn("Traceback", err)

    def test_blank_string_values_are_not_set(self):
        cases = [
            ({"commands": {"test": "npm test"}}, "commands.lint", "standard", "lint",
             "SKIP"),
            ({"commands": {"test": "npm test"}}, "commands.mutate", "strict", "mutation",
             "WARN commands.mutate"),
            ({"commands": {"test": "npm test"}}, "verify.cli", "standard", "qa",
             "RUN"),
            ({"commands": {"test": "npm test"}}, "verify.cli", "standard", "explore",
             "RUN"),
            ({"commands": {"test": "npm test"}}, "review.secondOpinion.command", "strict",
             "review-second", "SKIP"),
            ({}, "commands.test", "standard", "test", "WARN commands.test"),
        ]
        for base, dotted, profile, gate, expected in cases:
            for value in ("", "   "):
                with self.subTest(key=dotted, value=value, profile=profile):
                    config = set_path(json.loads(json.dumps(base)), dotted, value)
                    _, out, _ = self.readiness(config, "--profile", profile)
                    self.assertEqual(shapes(out)[gate], expected)

    def test_verify_cli_alone_makes_explore_and_qa_run_under_standard(self):
        config = {"commands": {"test": "npm test"}, "verify": {"cli": ".claude/verify/verify"}}
        code, out, _ = self.readiness(config, "--profile", "standard")
        self.assertIn("RUN explore", out.splitlines())
        self.assertIn("RUN qa", out.splitlines())
        self.assertEqual(code, 0)

    def test_exact_plain_lines_for_named_rows(self):
        cases = [
            (BARE, "standard", "RUN test"),
            (BARE, "standard", "SKIP lint: no linter in this repository"),
            (BARE, "standard", "SKIP boundaries: no import rules, optional"),
            (BARE, "standard", "SKIP mutation: profile standard and pipeline.mutate not set"),
            (BARE, "standard", "RUN qa"),
            (BARE, "standard", "RUN explore"),
            (BARE, "standard", "SKIP review-second: profile standard"),
            (BARE, "fast", "SKIP mutation: profile fast and pipeline.mutate not set"),
            (BARE, "fast", "SKIP qa: profile fast"),
            (BARE, "strict", "WARN mutation: asked for but no mutate command (set commands.mutate)"),
            (BARE, "strict", "SKIP review-second: no second reviewer, optional"),
            (FULL, "standard", "RUN explore"),
            (FULL, "standard", "RUN qa"),
            (FULL, "strict", "RUN review-second"),
            (FULL, "strict", "RUN mutation"),
        ]
        for config, profile, expected in cases:
            with self.subTest(line=expected, profile=profile):
                _, out, _ = self.readiness(config, "--profile", profile)
                self.assertIn(expected, out.splitlines())

    def test_markdown_notes_equal_the_plain_reasons_for_every_row(self):
        for config_name, config in CONFIGS.items():
            for profile in ("fast", "standard", "strict"):
                with self.subTest(config=config_name, profile=profile):
                    _, plain, _ = self.readiness(config, "--profile", profile)
                    _, md, _ = self.readiness(config, "--profile", profile, "--md")
                    expected = {}
                    for line in gate_lines(plain):
                        gate = line.split(" ", 1)[1].split(":", 1)[0]
                        status = line.split(" ", 1)[0]
                        expected[gate] = (status, line.split(": ", 1)[1] if ": " in line else "")
                    actual = {}
                    for line in md.splitlines()[2:]:
                        if not line.startswith("| "):
                            break
                        gate, status, note = [c.strip() for c in line.strip("|").split("|")]
                        actual[gate] = (status, note)
                    self.assertEqual(actual, expected)


class NoSetupTests(ReadinessTests):
    def test_a_script_in_package_json_needs_no_config(self):
        (self.dir / "package.json").write_text(json.dumps({"scripts": {"test": "vitest run", "lint": "eslint ."}}))
        for profile in ("fast", "standard"):
            code, out, err = self.run_script("--profile", profile)
            self.assertEqual(code, 0, err)
            self.assertNotIn("WARN", out)
            self.assertIn("RUN lint", out.splitlines())

    def test_without_detect_beside_it_nothing_breaks(self):
        alone = self.dir / "gate-readiness.py"
        alone.write_text(SCRIPT.read_text())
        r = subprocess.run([sys.executable, "-I", str(alone)], capture_output=True, text=True, cwd=self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("WARN test: no test command found (set commands.test)", r.stdout)


class ProfileDefaultTests(ReadinessTests):
    def test_profile_defaults_to_standard(self):
        _, out, _ = self.readiness(BARE)
        self.assertEqual(shapes(out), BARE_STANDARD)

    def test_profile_defaults_to_pipeline_profile(self):
        config = dict(BARE, pipeline={"profile": "fast"})
        _, out, _ = self.readiness(config)
        self.assertEqual(shapes(out), BARE_FAST)

    def test_profile_flag_overrides_pipeline_profile(self):
        config = dict(BARE, pipeline={"profile": "strict"})
        code, out, _ = self.readiness(config, "--profile", "fast")
        self.assertEqual(shapes(out), BARE_FAST)
        self.assertEqual(code, 0)

    def test_strict_from_pipeline_profile_refuses(self):
        config = dict(BARE, pipeline={"profile": "strict"})
        code, out, _ = self.readiness(config)
        self.assertEqual(code, 1)
        self.assertIn("FAIL: strict requires mutation: set commands.mutate", out)


if __name__ == "__main__":
    unittest.main()
