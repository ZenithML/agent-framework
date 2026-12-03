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


def flat(text):
    return " ".join(text.split())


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

    def test_tester_never_mentions_feature_map(self):
        tester = (PLUGIN / "agents/tester.md").read_text()
        self.assertNotIn("featureMap", tester)
        self.assertNotIn("feature map", tester.lower())

    def test_tester_non_ui_path_records_command_output(self):
        tester = (PLUGIN / "agents/tester.md").read_text()
        non_ui = tester.split("## For Non-UI Features", 1)[1].split("## Constraints", 1)[0]
        self.assertIn('proof.py add --agent tester --kind output --scenario "<title>" --stdin', non_ui)

    def test_qa_engineer_records_before_and_after_per_bug(self):
        qa = (PLUGIN / "agents/qa-engineer.md").read_text()
        self.assertIn("proof.py add --agent qa-engineer --bug <id> --phase before", qa)
        self.assertIn("proof.py add --agent qa-engineer --bug <id> --phase after", qa)

    def test_qa_engineer_numbers_bugs_in_order_found(self):
        qa = flat((PLUGIN / "agents/qa-engineer.md").read_text())
        self.assertIn("number bugs B1, B2", qa)
        self.assertIn("in the order found", qa)
        self.assertIn("same id", qa)

    def test_qa_engineer_records_after_only_when_fix_stands(self):
        qa = flat((PLUGIN / "agents/qa-engineer.md").read_text())
        self.assertIn("Record `after` only after step 6.6 confirms the fix stays", qa)
        self.assertNotIn('--note "reverted: NOT FIXED"', qa)

    def test_qa_engineer_pairs_every_before_with_one_after(self):
        qa = flat((PLUGIN / "agents/qa-engineer.md").read_text())
        self.assertIn("Every bug that got a `before` always ends with exactly one `after`", qa)
        self.assertIn('proof.py add --agent qa-engineer --bug <id> --phase after --kind output --text "NOT FIXED: <reason>"', qa)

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

    def test_publisher_uses_full_list_command_and_exempts_proof_from_skipping(self):
        publisher = flat((PLUGIN / "agents/publisher.md").read_text())
        self.assertIn("python3 ${CLAUDE_PLUGIN_ROOT}/scripts/proof.py list --md", publisher)
        self.assertIn("under Testing", publisher)
        self.assertIn("no Proof heading", publisher)
        self.assertIn("always included", publisher)
        self.assertIn("`No proof recorded.`", publisher)
        self.assertIn("`Proof skipped: <reason>`", publisher)
        self.assertIn("When the template has no Proof heading, put the Proof section under Testing", publisher)


class ProofPipelineRunbookTests(unittest.TestCase):
    def setUp(self):
        self.runbook = (PLUGIN / "standards/ship-runbook.md").read_text()

    def test_stage_3_runs_boundary_gate_when_configured(self):
        stage3 = flat(self.runbook.split("## Stage 3: Implement", 1)[1].split("## Code Critique", 1)[0])
        self.assertIn("gate-boundaries.py", stage3)
        self.assertIn("`boundaries`", stage3)
        self.assertIn("like a red test", stage3)
        self.assertIn("an exit 1 goes back to the executor, max 2 cycles, then escalate.", stage3)

    def test_stage_4b_skip_and_blocked_paths_go_to_proof_gate(self):
        stage4b = flat(self.runbook.split("## Stage 4b: Explore (optional)", 1)[1].split("### Proof Gate", 1)[0])
        self.assertIn("log `[Orchestrator] Explore: off` and go to the Proof Gate.", stage4b)
        self.assertIn("treat the stage as blocked: keep `Exploratory QA skipped: <its reason>` for the publisher and go to the Proof Gate.", stage4b)
        self.assertIn("Under `fast`, Stage 4c comes next.", stage4b)
        self.assertNotIn("go to Stage 4c", stage4b)

    def test_stage_4b_revert_records_not_fixed_after(self):
        stage4b = flat(self.runbook.split("## Stage 4b: Explore (optional)", 1)[1].split("### Proof Gate", 1)[0])
        self.assertIn('proof.py add --agent qa-engineer --bug <id> --phase after --kind output --text "NOT FIXED: <reason>"', stage4b)

    def test_proof_gate_sits_between_explore_and_review(self):
        self.assertIn("### Proof Gate", self.runbook)
        self.assertLess(self.runbook.index("## Stage 4b"), self.runbook.index("### Proof Gate"))
        self.assertLess(self.runbook.index("### Proof Gate"), self.runbook.index("## Stage 4c"))

    def test_proof_gate_skip_comes_before_check(self):
        gate = self.runbook.split("### Proof Gate", 1)[1].split("\n## Stage 4c", 1)[0]
        self.assertIn('proof.py skip --reason "<reason>"', gate)
        self.assertIn("proof.py check --design docs/specs/<domain>/design.md", gate)
        self.assertLess(gate.index('proof.py skip --reason "<reason>"'), gate.index("proof.py check --design"))
        self.assertIn("prints `SKIPPED: <reason>` and exits 0", gate)

    def test_proof_gate_routes_scenario_failures_to_tester(self):
        gate = self.runbook.split("### Proof Gate", 1)[1].split("\n## Stage 4c", 1)[0]
        bullet = flat(gate.split("- **Scenario failure**", 1)[1].split("\n- **", 1)[0])
        self.assertIn("back to the `tester`", bullet)
        self.assertIn('proof.py add --agent tester --scenario "<exact QA scenario title>"', bullet)
        self.assertNotIn("orchestrator", bullet)

    def test_proof_gate_routes_bug_pair_failures_to_orchestrator(self):
        gate = self.runbook.split("### Proof Gate", 1)[1].split("\n## Stage 4c", 1)[0]
        bullet = flat(gate.split("- **Bug-pair failure**", 1)[1].split("\n- **", 1)[0])
        self.assertIn("the orchestrator records the missing side", bullet)
        self.assertIn("--phase <side>", bullet)
        self.assertIn('--phase after --kind output --text "NOT FIXED: <reason>"', bullet)
        self.assertNotIn("tester", bullet)

    def test_proof_gate_retries_once_then_stops(self):
        gate = flat(self.runbook.split("### Proof Gate", 1)[1].split("\n## Stage 4c", 1)[0])
        self.assertIn("The gate gets one retry.", gate)
        self.assertIn("If the second run exits 1, stop the run", gate)
        self.assertIn("tell the user which scenarios lack proof", gate)
        self.assertIn("do not go to Stage 4c", gate)

    def test_proof_gate_under_fast_runs_only_after_explore_without_design(self):
        gate = flat(self.runbook.split("### Proof Gate", 1)[1].split("\n## Stage 4c", 1)[0])
        self.assertIn("Under `fast` it runs only when Stage 4b ran (`--explore`), without `--design`", gate)
        self.assertIn("only bug pairs and the manifest are checked", gate)
        self.assertIn("Under `fast` without `--explore` it is skipped", gate)
        self.assertIn("Under `fast`, run `check` with no `--design`", gate)

    def test_pipeline_diagram_shows_proof_gate(self):
        diagram = self.runbook.split("## Pipeline", 1)[1].split("## Profiles", 1)[0]
        self.assertIn("Proof Gate", diagram)

    def test_pipeline_diagram_matches_profiles_for_explore_and_proof_gate(self):
        diagram = self.runbook.split("## Pipeline", 1)[1].split("## Profiles", 1)[0]
        self.assertIn("Stage 4b: Explore → qa-engineer (once; standard and strict, fast only with --explore)", diagram)
        self.assertIn("Proof Gate → proof.py check (standard, strict: with --design; fast: only after 4b, without --design)", diagram)

    def test_profiles_table_proof_gate_under_fast_needs_explore_and_no_design(self):
        profiles = self.runbook.split("## Profiles", 1)[1].split("`fast` is existing tests", 1)[0]
        self.assertIn("| Proof Gate | only with `--explore`, no `--design` | yes | yes |", profiles)

    def test_boundary_gate_row_follows_implement_and_runs_under_fast(self):
        profiles = self.runbook.split("## Profiles", 1)[1].split("`fast` is existing tests", 1)[0]
        self.assertIn("| Boundary Gate | when `boundaries` is set, after `<TEST_CMD>` |", profiles)
        self.assertLess(profiles.index("| 3 Implement |"), profiles.index("| Boundary Gate |"))
        self.assertLess(profiles.index("| Boundary Gate |"), profiles.index("| Mutation Gate |"))
        fast_para = self.runbook.split("`fast` is existing tests", 1)[1].split("Explicit flags", 1)[0]
        self.assertIn("gate-boundaries.py", fast_para)

    def test_state_machine_routes_proof_gate(self):
        machine = self.runbook.split("## State Machine", 1)[1].split("## Context Engineering Rules", 1)[0]
        proof = machine.split("\nPROOF_GATE ", 1)[1].split("\n\n", 1)[0]
        self.assertIn("pass", proof)
        self.assertIn("FAIL (cycle < 2)", proof)
        self.assertIn("FAIL (cycle == 2)", proof)
        self.assertIn("ESCALATION", proof)
        exploring = machine.split("\nEXPLORING ", 1)[1].split("\n\n", 1)[0]
        self.assertIn("skipped / blocked → PROOF_GATE (skip reason attached)", exploring)
        self.assertIn("→ PROOF_GATE (report attached)", exploring)
        self.assertIn("REVIEWING (fast without explore)", machine)

    def test_state_machine_routes_boundary_gate(self):
        machine = self.runbook.split("## State Machine", 1)[1].split("## Context Engineering Rules", 1)[0]
        self.assertIn("IMPLEMENTATION   → COMPLETE         → BOUNDARY_GATE(task N)", machine)
        block = machine.split("\nBOUNDARY_GATE ", 1)[1].split("\n\n", 1)[0]
        self.assertIn("not set", block)
        self.assertIn("exit 0", block)
        self.assertIn("exit 1 (cycle < 2)", block)
        self.assertIn("IMPLEMENTATION(task N, retry)", block)
        self.assertIn("exit 1 (cycle == 2)", block)
        self.assertIn("exit 2", block)
        self.assertIn("ESCALATION", block)
        self.assertIn("BOUNDARY_GATE (standard, strict) → not set or exit 0 → CODE_CRITIQUE(task N)", machine)
        self.assertIn("BOUNDARY_GATE (fast) → not set or exit 0 → EXPLORING (--explore) | REVIEWING", machine)
        self.assertIn("(fast) → exit 1 (cycle < 2) → IMPLEMENTATION(task N, retry)", block)
        self.assertIn("(fast) → exit 1 (cycle == 2) or exit 2 → ESCALATION", block)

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
        if not hasattr(sys, "stdlib_module_names"):
            self.skipTest("sys.stdlib_module_names needs Python 3.10+")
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
