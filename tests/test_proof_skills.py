"""Guard the codify and verify-kit skills, their evals, their version and their routing."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/sdd"
NEW_SKILLS = ["codify", "verify-kit"]
PROJECT_WORDS = ["agent-anywhere", "zenith-", "Mimir", "supabase", "npm test"]


def skill(name):
    """The skill's text with whitespace collapsed, so wrapped lines still match."""
    return " ".join((PLUGIN / f"skills/{name}/SKILL.md").read_text().split())


def frontmatter(name):
    """The YAML block between the first two --- lines: top-level keys, with indented lines folded in."""
    lines = (PLUGIN / f"skills/{name}/SKILL.md").read_text().splitlines()
    end = lines.index("---", 1)
    keys, current = {}, None
    for line in lines[1:end]:
        m = re.match(r"^([a-z_]+):\s*(.*)$", line)
        if m:
            current = m.group(1)
            value = m.group(2).strip()
            keys[current] = "" if value in (">", "|", ">-", "|-") else value
        elif current and line.startswith(" "):
            keys[current] = (keys[current] + " " + line.strip()).strip()
    return keys


def section(name, number):
    """The raw text of one '## Step N' section of a skill, up to the next '## ' heading."""
    lines = (PLUGIN / f"skills/{name}/SKILL.md").read_text().splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith(f"## Step {number}:"))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start:end])


class FrontmatterTests(unittest.TestCase):
    def test_strict_schema_on_both_skills(self):
        expected = {"version": "1.0.0", "owner": "zenithml", "updated": "2026-12-02",
                    "source": "docs/specs/proof-and-checks/design.md"}
        bumped = {"codify": {"version": "1.1.0", "updated": "2026-12-03"}}
        for name in NEW_SKILLS:
            fm = frontmatter(name)
            with self.subTest(skill=name):
                self.assertEqual(fm.get("name"), name)
                for key, value in {**expected, **bumped.get(name, {})}.items():
                    self.assertEqual(fm.get(key), value, key)
                self.assertIn("changelog", fm)

    def test_description_is_short_and_plain(self):
        for name in NEW_SKILLS:
            desc = frontmatter(name)["description"]
            with self.subTest(skill=name):
                self.assertLess(len(desc), 1024)
                self.assertNotIn("<", desc)
                self.assertNotIn(">", desc)
                self.assertIn("Does not trigger", desc)


class CodifySkillTests(unittest.TestCase):
    def test_usage_line(self):
        self.assertIn('/sdd:codify "<correction>" | --recall [--since N] [--report-only] [--autonomous]',
                      skill("codify"))

    def test_description_names_neighbours_it_does_not_trigger_for(self):
        desc = frontmatter("codify")["description"]
        self.assertIn("Does not trigger", desc)
        for neighbour in ["bug-hunt", "review-diff", "lint-harness"]:
            with self.subTest(neighbour=neighbour):
                self.assertIn(neighbour, desc)

    def test_layers_are_walked_strongest_first(self):
        text = skill("codify")
        order = [text.index(f"`{layer}`") for layer in ["structure", "lint", "boundary", "test", "prose"]]
        self.assertEqual(order, sorted(order))
        self.assertIn("one line", text)
        self.assertIn("rejected", text)

    def test_states_rule_and_counts_violations(self):
        text = skill("codify")
        self.assertIn("one testable sentence", text)
        self.assertIn("count", text)

    def test_report_only_mode_comes_first(self):
        raw = (PLUGIN / "skills/codify/SKILL.md").read_text()
        self.assertIn("## Report-only mode", raw)
        self.assertLess(raw.index("## Report-only mode"), raw.index("## Step 1:"))

    def test_every_step_states_report_only_behaviour(self):
        for number in range(1, 10):
            with self.subTest(step=number):
                self.assertIn("report-only", section("codify", number).lower())

    def test_report_only_writes_proposal_and_scratch_not_project(self):
        self.assertIn(".review/codify/<slug>/", section("codify", 4))
        five = section("codify", 5)
        self.assertIn(".review/codify/scratch/", five)
        self.assertIn("--root .review/codify/scratch", five)
        self.assertIn("the project is never planted", five)
        self.assertIn("write no baseline", section("codify", 6).lower())

    def test_report_only_covers_every_layer(self):
        five = section("codify", 5)
        for needle in ["`boundary`:", "`lint`:", "`test`:", "`structure`:", "`prose`:",
                       "copy the proposed test and the files it needs", "`<TEST_CMD>` with the scratch path",
                       "proof deferred: structure change", "no executable check exists",
                       "which is why prose is the last resort", "the project is never planted"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, five)

    def test_codify_001_eval_gate_order(self):
        data = json.loads((PLUGIN / "skills/codify/evaluations/baseline-evals.json").read_text())
        text = " ".join(data["scenarios"][0]["expected_behavior"])
        self.assertIn("stops at the Human gate after Step 3 and before any write", text)
        self.assertIn("there is no second gate", text)
        self.assertLess(text.index("Human gate"), text.index("opens the change"))

    def test_human_gate_runs_before_any_write(self):
        raw = (PLUGIN / "skills/codify/SKILL.md").read_text()
        self.assertLess(raw.index("## Step 3:"), raw.index("## Human gate"))
        self.assertLess(raw.index("## Human gate"), raw.index("## Step 4:"))
        gate = " ".join(raw[raw.index("## Human gate"):raw.index("## Step 4:")].split())
        self.assertIn("rule, the violation count, the chosen layer and any new tool", gate)
        self.assertIn("even under `--autonomous`", gate)

    def test_plant_and_remove_proof(self):
        text = skill("codify")
        for needle in ["plant a violation", "must fail", "remove the plant", "must pass",
                       "paste both outputs into the report"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_never_installs_a_tool_without_a_yes(self):
        self.assertIn("Never install a linter or tool the project does not run without the person's yes",
                      skill("codify"))

    def test_boundary_rules_and_baseline(self):
        text = skill("codify")
        for needle in ["`boundaries` in `.claude/sdd/config.json`",
                       "${CLAUDE_PLUGIN_ROOT}/scripts/gate-boundaries.py",
                       "--write-baseline", "follow-up cleanup"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_report_and_ship_profiles(self):
        text = skill("codify")
        self.assertIn(".review/codify/<slug>.md", text)
        self.assertIn("/sdd:ship --profile fast", text)
        self.assertIn("/sdd:ship --profile standard", text)
        self.assertIn("when the layer is `structure`", text)

    def test_report_only_writes_only_review_codify(self):
        text = skill("codify")
        self.assertIn("--report-only", text)
        self.assertIn("only `.review/codify/`", text)

    def test_recall_mode(self):
        text = skill("codify")
        for needle in ["recall.py scan --cwd <repo root> ~/.claude/projects ~/.codex/sessions",
                       "${CLAUDE_PLUGIN_ROOT}/scripts/recall.py",
                       ".review/codify/findings.md", "stops for the person to pick",
                       "picks every group", "Transcript text never leaves `.review/`"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_human_gate_and_constraints(self):
        text = skill("codify")
        self.assertIn("Human gate", text)
        self.assertIn("## Constraints", text)

    def test_delegation_paragraph(self):
        text = skill("codify")
        self.assertIn("Cross-harness delegation contract", text)
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/standards/agent-pipeline.md", text)


class VerifyKitSkillTests(unittest.TestCase):
    def test_usage_line(self):
        self.assertIn("/sdd:verify-kit [--refresh]", skill("verify-kit"))

    def test_description_has_boundary(self):
        self.assertIn("Does not trigger", frontmatter("verify-kit")["description"])

    def test_map_and_command_paths(self):
        text = skill("verify-kit")
        for needle in [".claude/verify/feature-map.md", "Feature | Reach | Drive | Code",
                       ".claude/verify/verify"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_verify_command_subcommands(self):
        text = skill("verify-kit")
        for needle in ["POSIX sh or python3", "no GNU-only flags", "`up`", "`down`", "`open <reach>`",
                       "`shot <name> [--scenario S]`", "proof.py add", "`run <command>`"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_shot_finds_proof_py_explicitly(self):
        text = skill("verify-kit")
        self.assertIn(".claude/scripts/proof.py", text)
        self.assertIn("writes the resolved path into the script as a literal string", text)
        self.assertIn("never searches for it at run time", text)

    def test_config_keys_and_checks(self):
        text = skill("verify-kit")
        for needle in ["verify.cli", "verify.featureMap", ".claude/sdd/config.json",
                       "`<cli> up`", "`<cli> down`",
                       "python3 ${CLAUDE_PLUGIN_ROOT}/scripts/feature-map.py check"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_refresh_mode(self):
        text = skill("verify-kit")
        self.assertIn("--refresh", text)
        self.assertIn("git diff --name-only <DEV_BRANCH>...HEAD", text)
        self.assertIn("say so and review every row", text)

    def test_human_gate_and_constraints(self):
        text = skill("verify-kit")
        self.assertIn("Human gate", text)
        self.assertIn("## Constraints", text)

    def test_delegation_paragraph(self):
        text = skill("verify-kit")
        self.assertIn("Cross-harness delegation contract", text)
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/standards/agent-pipeline.md", text)


class NoProjectSpecificsTests(unittest.TestCase):
    def test_no_project_names_in_new_skills(self):
        for name in NEW_SKILLS:
            text = skill(name)
            for word in PROJECT_WORDS:
                with self.subTest(skill=name, word=word):
                    self.assertNotIn(word, text)
            with self.subTest(skill=name, word="zenith"):
                self.assertIsNone(re.search(r"\bzenith\b", text, re.I))


class EvalsAndRegistrationTests(unittest.TestCase):
    def test_evals_have_three_real_scenarios(self):
        for name in NEW_SKILLS:
            data = json.loads((PLUGIN / f"skills/{name}/evaluations/baseline-evals.json").read_text())
            with self.subTest(skill=name):
                self.assertEqual(data["skill"], name)
                self.assertEqual(len(data["scenarios"]), 3)
                ids = [s["id"] for s in data["scenarios"]]
                self.assertTrue(ids[0].startswith(f"{name}-001-happy-path"))
                self.assertTrue(ids[1].startswith(f"{name}-002-"))
                self.assertTrue(ids[2].startswith(f"{name}-003-"))
                self.assertIn("signature", ids[2])
                for sc in data["scenarios"]:
                    self.assertTrue(sc["expected_behavior"])

    def test_registered_as_strict_with_evals(self):
        cfg = json.loads((ROOT / "scripts/checks/harness-config.json").read_text())
        original_strict = ["triage-pr", "qa-explore", "bug-hunt", "productionize", "migrate"]
        original_evals = original_strict + ["learn-eval"]
        for name in original_strict:
            with self.subTest(list="strict_skills", skill=name):
                self.assertIn(name, cfg["strict_skills"])
        for name in original_evals:
            with self.subTest(list="evals_required", skill=name):
                self.assertIn(name, cfg["evals_required"])
        for name in NEW_SKILLS:
            with self.subTest(skill=name):
                self.assertIn(name, cfg["strict_skills"])
                self.assertIn(name, cfg["evals_required"])

    def test_version_is_at_least_0_22_0(self):
        """These skills shipped in 0.22.0; later releases keep the three version keys in step."""
        plugin = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())
        market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
        sdd = [p for p in market["plugins"] if p["name"] == "sdd"][0]
        as_tuple = lambda v: tuple(int(x) for x in v.split("."))
        self.assertGreaterEqual(as_tuple(plugin["version"]), (0, 22, 0))
        self.assertEqual(market["version"], plugin["version"])
        self.assertEqual(sdd["version"], plugin["version"])


class RoutingTests(unittest.TestCase):
    def test_routing_names_both_skills(self):
        files = ["AGENTS.md", "plugins/sdd/templates/agent-routing.md",
                 "plugins/sdd/skills/sdd-init/SKILL.md", "plugins/sdd/standards/agent-pipeline.md",
                 "docs/plugins.md"]
        for f in files:
            text = (ROOT / f).read_text()
            for name in ["/sdd:codify", "/sdd:verify-kit"]:
                with self.subTest(file=f, skill=name):
                    self.assertIn(name, text)

    def test_lint_harness_reference_regex_knows_both_skills(self):
        text = (PLUGIN / "skills/lint-harness/SKILL.md").read_text()
        self.assertIn("branching-model|codify|", text)
        self.assertIn("triage-pr|verify-kit)", text)

    def test_plugins_doc_names_the_scripts(self):
        text = (ROOT / "docs/plugins.md").read_text()
        self.assertIn("proof.py", text)
        self.assertIn("gate-boundaries.py", text)

    def test_ci_runs_the_proof_tests(self):
        text = (ROOT / ".github/workflows/validate.yml").read_text()
        for name in ["test_proof.py", "test_boundaries.py", "test_recall.py", "test_feature_map.py",
                     "test_proof_pipeline.py", "test_proof_skills.py"]:
            with self.subTest(test=name):
                self.assertIn(f"python3 -m unittest discover -s tests -p {name}", text)


if __name__ == "__main__":
    unittest.main()
