"""Guard the proof wiring in /sdd:ship: role files, ship runbook, config schema, and stdlib-only scripts."""
import ast
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/sdd"
SCRIPTS = PLUGIN / "scripts"
PROOF_SCRIPTS = ["proof.py", "gate-boundaries.py", "recall.py", "feature-map.py"]


def frontmatter_tools(text):
    head = text.split("---", 2)[1]
    line = next(l for l in head.splitlines() if l.startswith("tools:"))
    return [t.strip() for t in line.split(":", 1)[1].strip().strip("[]").split(",")]


class ProofPipelineRoleTests(unittest.TestCase):
    def test_tester_records_proof_per_scenario(self):
        tester = (PLUGIN / "agents/tester.md").read_text()
        self.assertIn('proof.py add --agent tester --scenario "<exact QA scenario title>"', tester)
        self.assertIn("--kind screenshot", tester)
        self.assertIn("--kind output", tester)

    def test_tester_uses_verify_cli_and_writes_no_scripts(self):
        tester = (PLUGIN / "agents/tester.md").read_text()
        self.assertIn("verify.cli", tester)
        self.assertIn("`<cli> up`", tester)
        self.assertIn("`<cli> down`", tester)
        self.assertIn("instead of writing new scripts", tester)

    def test_tester_has_no_file_read_tool(self):
        tools = frontmatter_tools((PLUGIN / "agents/tester.md").read_text())
        for banned in ["Read", "Grep", "Glob"]:
            self.assertNotIn(banned, tools)
        self.assertIn("Bash", tools)

    def test_qa_engineer_records_before_and_after_per_bug(self):
        qa = (PLUGIN / "agents/qa-engineer.md").read_text()
        self.assertIn("proof.py add --agent qa-engineer --bug <id> --phase before", qa)
        self.assertIn("--phase after", qa)

    def test_qa_engineer_uses_verify_cli_and_feature_map(self):
        qa = (PLUGIN / "agents/qa-engineer.md").read_text()
        self.assertIn("verify.cli", qa)
        self.assertIn("verify.featureMap", qa)
        self.assertIn(".claude/verify/feature-map.md", qa)

    def test_publisher_drafts_proof_section_from_list(self):
        publisher = (PLUGIN / "agents/publisher.md").read_text()
        self.assertIn("| Proof |", publisher)
        self.assertIn("proof.py list --md", publisher)
        self.assertIn("skip reason", publisher)


class ProofPipelineRunbookTests(unittest.TestCase):
    def setUp(self):
        self.runbook = (PLUGIN / "standards/ship-runbook.md").read_text()

    def test_stage_3_runs_boundary_gate_when_configured(self):
        stage3 = self.runbook.split("## Stage 3: Implement", 1)[1].split("## Code Critique", 1)[0]
        self.assertIn("gate-boundaries.py", stage3)
        self.assertIn("`boundaries`", stage3)
        self.assertIn("like a red test", stage3)

    def test_proof_gate_sits_between_explore_and_review(self):
        self.assertIn("### Proof Gate", self.runbook)
        self.assertLess(self.runbook.index("## Stage 4b"), self.runbook.index("### Proof Gate"))
        self.assertLess(self.runbook.index("### Proof Gate"), self.runbook.index("## Stage 4c"))

    def test_proof_gate_routing_and_retry(self):
        gate = self.runbook.split("### Proof Gate", 1)[1].split("\n## Stage 4c", 1)[0]
        self.assertIn("proof.py check --design docs/specs/<domain>/design.md", gate)
        self.assertIn('proof.py skip --reason "<reason>"', gate)
        self.assertIn("QA Scenarios", gate)
        self.assertIn("tester", gate)
        self.assertIn("orchestrator", gate)
        self.assertIn("FAIL:", gate)
        self.assertIn("once", gate)
        self.assertIn("lack proof", gate)
        self.assertIn("fast", gate)

    def test_pipeline_diagram_shows_proof_gate(self):
        diagram = self.runbook.split("## Pipeline", 1)[1].split("## Profiles", 1)[0]
        self.assertIn("Proof Gate", diagram)

    def test_profiles_table_skips_proof_gate_under_fast(self):
        profiles = self.runbook.split("## Profiles", 1)[1].split("`fast` is existing tests", 1)[0]
        self.assertIn("| Proof Gate | - | yes | yes |", profiles)

    def test_state_machine_routes_proof_gate(self):
        machine = self.runbook.split("## State Machine", 1)[1].split("## Context Engineering Rules", 1)[0]
        proof = machine.split("\nPROOF_GATE ", 1)[1].split("\n\n", 1)[0]
        self.assertIn("pass", proof)
        self.assertIn("FAIL (cycle < 2)", proof)
        self.assertIn("FAIL (cycle == 2)", proof)
        self.assertIn("ESCALATION", proof)

    def test_stage_4_tester_receives_verify_cli_only(self):
        stage4 = self.runbook.split("## Stage 4: QA", 1)[1].split("## Stage 4b", 1)[0]
        self.assertIn("verify.cli", stage4)
        self.assertIn("command only", stage4)

    def test_stage_4b_qa_engineer_receives_verify_cli_and_feature_map_path(self):
        stage4b = self.runbook.split("## Stage 4b: Explore (optional)", 1)[1].split("### Proof Gate", 1)[0]
        self.assertIn("verify.cli", stage4b)
        self.assertIn("verify.featureMap", stage4b)
        self.assertIn(".claude/verify/feature-map.md", stage4b)

    def test_context_table_tester_gets_command_not_feature_map(self):
        rules = self.runbook.split("## Context Engineering Rules", 1)[1].split("\n## ", 1)[0]
        tester_row = next(l for l in rules.splitlines() if l.startswith("| tester |"))
        self.assertIn("verify.cli", tester_row)
        never = tester_row.rsplit("|", 2)[1]
        self.assertIn("feature map", never)


class ProofPipelineSchemaTests(unittest.TestCase):
    def setUp(self):
        self.schema = json.loads((PLUGIN / "config/config.schema.json").read_text())

    def test_boundaries_is_an_optional_array_of_rules(self):
        boundaries = self.schema["properties"]["boundaries"]
        self.assertEqual(boundaries["type"], "array")
        rule = boundaries["items"]
        self.assertEqual(rule["type"], "object")
        self.assertEqual(sorted(rule["required"]), sorted(["name", "from", "deny", "message"]))
        self.assertIs(rule["additionalProperties"], False)
        for key in ["from", "deny"]:
            self.assertEqual(rule["properties"][key]["type"], "array")
            self.assertEqual(rule["properties"][key]["items"]["type"], "string")
        self.assertEqual(rule["properties"]["message"]["type"], "string")
        self.assertEqual(rule["properties"]["name"]["type"], "string")
        self.assertNotIn("boundaries", self.schema.get("required", []))

    def test_verify_has_cli_and_feature_map(self):
        verify = self.schema["properties"]["verify"]
        self.assertEqual(verify["type"], "object")
        self.assertEqual(verify["properties"]["cli"]["type"], "string")
        self.assertEqual(verify["properties"]["featureMap"]["type"], "string")
        self.assertIs(verify["additionalProperties"], False)
        self.assertNotIn("verify", self.schema.get("required", []))


class ProofPipelineStdlibTests(unittest.TestCase):
    def test_proof_scripts_import_only_stdlib(self):
        for name in PROOF_SCRIPTS:
            path = SCRIPTS / name
            self.assertTrue(path.is_file(), f"missing script {name}")
            tree = ast.parse(path.read_text(), filename=str(path))
            for node in ast.walk(tree):
                modules = []
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    modules = [node.module]
                for module in modules:
                    top = module.split(".")[0]
                    self.assertIn(top, sys.stdlib_module_names, f"{name} imports non-stdlib {module}")


if __name__ == "__main__":
    unittest.main()
