"""Tests for bench packaging: marketplace entry, plugin docs, the README, CI wiring and the opt-in installer."""
import hashlib
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_DIR = ROOT / "plugins/bench"
BENCH_SCRIPTS = BENCH_DIR / "scripts"
SDD_BENCH = BENCH_SCRIPTS / "sdd-bench"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import taskfmt  # noqa: E402

COMMANDS = ("check", "adapters", "convert", "validate")
PRS_FIELDS = ("schema", "repo", "since", "collected_at", "prs", "number", "title", "body", "created_at",
              "merged_at", "commits", "additions", "deletions", "ci_failed_commits")
RETRO_KEYS = ("schema", "repo", "since", "collected_at", "fix_window", "clone", "groups", "prs",
              "group", "median_hours_to_merge", "prs_with_red_ci", "prs_with_red_ci_known",
              "median_red_commits", "prs_with_followup_fix", "reverts", "median_lines_changed",
              "hours_to_merge", "red_commits", "followup_fixes", "lines_changed", "title", "number")


def read(relative):
    return (ROOT / relative).read_text(encoding="utf-8")


def bench_version():
    return json.loads(read("plugins/bench/.claude-plugin/plugin.json"))["version"]


def flat(text):
    """Collapse all whitespace (including line wraps) so a sentence can be matched as written."""
    return " ".join(text.split())


class MarketplaceEntryTest(unittest.TestCase):
    def entry(self):
        market = json.loads(read(".claude-plugin/marketplace.json"))
        matches = [p for p in market["plugins"] if p["name"] == "bench"]
        self.assertEqual(len(matches), 1, "marketplace.json must list bench exactly once")
        return matches[0]

    def test_bench_is_listed_at_its_manifest_version(self):
        self.assertEqual(self.entry()["version"], bench_version())

    def test_bench_is_at_0_4_0_in_manifest_and_marketplace(self):
        self.assertEqual(bench_version(), "0.4.0")
        self.assertEqual(self.entry()["version"], "0.4.0")

    def test_marketplace_description_mentions_the_retro_report(self):
        self.assertIn("retro report", flat(self.entry()["description"]))

    def test_marketplace_description_mentions_mining_and_curation(self):
        description = flat(self.entry()["description"])
        self.assertIn("mining", description)
        self.assertIn("curat", description)

    def test_manifest_description_mentions_mining_and_curation(self):
        description = flat(json.loads(read("plugins/bench/.claude-plugin/plugin.json"))["description"])
        self.assertIn("mining", description)
        self.assertIn("curat", description)

    def test_mining_is_a_keyword_in_both_manifests(self):
        self.assertIn("mining", self.entry()["keywords"])
        self.assertIn("mining", json.loads(read("plugins/bench/.claude-plugin/plugin.json"))["keywords"])

    def test_source_points_at_the_plugin_folder(self):
        self.assertEqual(self.entry()["source"], "./plugins/bench")

    def test_entry_has_category_description_and_keywords(self):
        entry = self.entry()
        self.assertEqual(entry["category"], "workflow")
        self.assertTrue(entry["description"].strip())
        self.assertTrue(entry["keywords"])

    def test_bench_is_listed_alongside_learn(self):
        names = [p["name"] for p in json.loads(read(".claude-plugin/marketplace.json"))["plugins"]]
        self.assertIn("learn", names)
        self.assertIn("bench", names)


class PluginsDocTest(unittest.TestCase):
    def test_intro_says_five_plugins(self):
        self.assertIn("ships five Claude Code plugins", read("docs/plugins.md"))

    def test_has_a_bench_section_linking_the_readme(self):
        doc = read("docs/plugins.md")
        self.assertRegex(doc, r"(?m)^## bench\b")
        self.assertIn("plugins/bench", doc)
        self.assertIn("../plugins/bench/README.md", doc)

    def test_bench_section_mentions_retro(self):
        doc = read("docs/plugins.md")
        self.assertIn("## bench: benchmarks for coding agents", doc)
        section = doc.split("## bench: benchmarks for coding agents", 1)[1].split("\n## ", 1)[0]
        self.assertIn("retro", section)

    def bench_section(self):
        doc = read("docs/plugins.md")
        self.assertIn("## bench: benchmarks for coding agents", doc)
        return doc.split("## bench: benchmarks for coding agents", 1)[1].split("\n## ", 1)[0]

    def test_bench_section_has_a_from_0_3_0_paragraph_about_mining(self):
        section = flat(self.bench_section())
        self.assertIn("From 0.3.0,", section)
        self.assertIn("sdd-bench mine", section)
        self.assertIn("sdd-bench curate", section)

    def test_bench_layout_lists_the_mining_modules(self):
        section = self.bench_section()
        for module in ("mine.py", "prompt.py", "review.py", "curate.py", "testfiles.py", "gitrepo.py"):
            with self.subTest(module=module):
                self.assertIn(module, section)


class IndexRowTest(unittest.TestCase):
    def row(self, name):
        rows = [line for line in read("docs/INDEX.md").splitlines() if line.startswith(f"| {name}:")]
        self.assertEqual(len(rows), 1, f"docs/INDEX.md needs exactly one {name} row")
        return rows[0]

    def bench_row(self):
        return self.row("bench")

    def retro_row(self):
        return self.row("bench-retro")

    def mine_row(self):
        return self.row("bench-mine")

    def test_row_is_a_bench_spec_with_version_and_status(self):
        row = self.bench_row()
        self.assertIn("(bench 0.1.0)", row)
        self.assertIn("Approved", row)

    def test_row_links_requirements_and_design_only(self):
        row = self.bench_row()
        self.assertIn("specs/bench/requirements.md", row)
        self.assertIn("specs/bench/design.md", row)
        self.assertNotIn("tasks.md", row)

    def test_retro_row_is_a_bench_retro_spec_at_0_2_0_and_approved(self):
        row = self.retro_row()
        self.assertIn("(bench 0.2.0)", row)
        self.assertIn("Approved", row)

    def test_retro_row_links_requirements_and_design_only(self):
        row = self.retro_row()
        self.assertIn("specs/bench-retro/requirements.md", row)
        self.assertIn("specs/bench-retro/design.md", row)
        self.assertNotIn("tasks.md", row)

    def test_retro_row_sits_directly_below_the_bench_row(self):
        lines = read("docs/INDEX.md").splitlines()
        self.assertEqual(lines.index(self.retro_row()), lines.index(self.bench_row()) + 1)

    def test_mine_row_is_the_exact_bench_mine_entry(self):
        self.assertEqual(
            self.mine_row(),
            "| bench-mine: mine merged PRs into candidate tasks, review sheet, curate (bench 0.3.0) | "
            "[requirements.md](specs/bench-mine/requirements.md), [design.md](specs/bench-mine/design.md) "
            "| Approved |",
        )

    def test_mine_row_links_requirements_and_design_only(self):
        row = self.mine_row()
        self.assertIn("specs/bench-mine/requirements.md", row)
        self.assertIn("specs/bench-mine/design.md", row)
        self.assertNotIn("tasks.md", row)

    def test_mine_row_sits_directly_below_the_retro_row(self):
        lines = read("docs/INDEX.md").splitlines()
        self.assertEqual(lines.index(self.mine_row()), lines.index(self.retro_row()) + 1)


class ReadmeTest(unittest.TestCase):
    def setUp(self):
        self.readme = read("plugins/bench/README.md")

    def section(self, heading):
        """The text under an exact heading line, up to the next heading of the same or a higher level."""
        level = len(heading) - len(heading.lstrip("#"))
        lines = self.readme.splitlines()
        self.assertIn(heading, lines, f"README must have the heading {heading!r}")
        start = lines.index(heading)
        body = []
        for line in lines[start + 1:]:
            if re.match(rf"#{{1,{level}}} ", line):
                break
            body.append(line)
        return "\n".join(body)

    def test_every_task_field_is_documented(self):
        missing = [f for f in taskfmt.FIELDS if f"`{f}`" not in self.readme]
        self.assertEqual(missing, [], "README must name every task@1 field in backticks")

    def test_every_command_is_documented(self):
        for command in COMMANDS:
            with self.subTest(command=command):
                self.assertIn(f"### sdd-bench {command}", self.readme.splitlines())

    def test_trust_section_warns_that_validate_runs_shell_commands(self):
        trust = flat(self.section("## Trust"))
        self.assertIn("untrusted", trust.lower())
        self.assertIn(
            "`validate` runs `env.setup`, `test_cmd` and the `sh -c` commands the task names. "
            "These are shell commands",
            trust,
        )

    def test_env_map_section_states_the_precedence(self):
        env = flat(self.section("## Environment and the env map"))
        self.assertIn("The first one that gives a value wins.", env)
        self.assertIn("Its keys are `owner/name` or `owner/name@<version>`", env)

    def test_documents_the_env_map_and_adapter_contract(self):
        self.assertIn("--env-map", self.readme)
        self.assertIn("convert(path", self.readme)
        self.assertIn("NAME", self.readme)

    def test_worked_examples_for_both_public_formats(self):
        self.assertIn("swebench", self.readme)
        self.assertIn("featbench", self.readme)

    def test_validate_documents_unwritable_report_exit_code(self):
        validate = flat(self.section("### sdd-bench validate"))
        self.assertIn(
            "An unwritable `--report` file exits 2 after the verdicts and the summary are printed.",
            validate,
        )

    def test_validate_workdir_default_is_removed_unless_keep(self):
        validate = flat(self.section("### sdd-bench validate"))
        self.assertIn(
            "Without it, a temporary directory is made and removed at the end unless `--keep` is given.",
            validate,
        )

    def test_check_documents_the_empty_file_output(self):
        check = flat(self.section("### sdd-bench check"))
        self.assertIn("An empty file prints `FAIL: no tasks`, then `1 problems in 0 lines`.", check)

    def test_swebench_example_produces_the_documented_output(self):
        example = self.section("### SWE-bench-schema data (`swebench`)")
        blocks = re.findall(r"```(\w*)\n(.*?)```", example, re.S)
        json_blocks = [body for lang, body in blocks if lang == "json"]
        shell_blocks = [body for lang, body in blocks if lang == "sh"]
        output_blocks = [body for lang, body in blocks if lang == "text"]
        self.assertGreaterEqual(len(json_blocks), 2, "the example needs the instance and the env map")
        self.assertEqual(len(shell_blocks), 1, "the example needs one sh block of commands")
        self.assertEqual(len(output_blocks), 1, "the example needs one text block of output")

        instance = json.loads(json_blocks[0])
        env_map = json.loads(json_blocks[1])
        commands = [line for line in shell_blocks[0].splitlines()
                    if line.startswith("sdd-bench convert") or line.startswith("sdd-bench check")]
        self.assertEqual(len(commands), 2, "the example runs convert and check")

        with tempfile.TemporaryDirectory(prefix="bench-readme-") as tmp:
            Path(tmp, "swe.jsonl").write_text(json.dumps(instance) + "\n", encoding="utf-8")
            Path(tmp, "env-map.json").write_text(json.dumps(env_map), encoding="utf-8")
            outputs = []
            for command in commands:
                argv = shlex.split(command)[1:]
                result = subprocess.run(
                    [sys.executable, str(SDD_BENCH), *argv],
                    cwd=tmp, capture_output=True, text=True, timeout=120,
                )
                self.assertEqual(result.returncode, 0, f"{command!r} failed: {result.stdout}{result.stderr}")
                outputs.append(result.stdout)

        self.assertEqual("".join(outputs).strip(), output_blocks[0].strip())

    def test_swebench_example_instance_has_real_unified_diffs(self):
        example = self.section("### SWE-bench-schema data (`swebench`)")
        instance = json.loads(re.findall(r"```json\n(.*?)```", example, re.S)[0])
        for field in ("patch", "test_patch"):
            with self.subTest(field=field):
                lines = instance[field].split("\n")
                self.assertTrue(any(line.startswith("--- ") for line in lines))
                self.assertTrue(any(line.startswith("+++ ") for line in lines))
                self.assertTrue(any(line.startswith("@@") for line in lines))


class RetroDocsTest(unittest.TestCase):
    section = ReadmeTest.section

    def setUp(self):
        self.readme = read("plugins/bench/README.md")

    def test_retro_commands_are_documented(self):
        for command in ("collect", "report"):
            with self.subTest(command=command):
                self.assertIn(f"### sdd-bench retro {command}", self.readme.splitlines())

    def test_readme_names_the_retro_formats_and_the_clock_override(self):
        for text in ("retro collect", "retro report", "sdd-bench/prs@1", "sdd-bench/retro@1", "SDD_BENCH_NOW"):
            with self.subTest(text=text):
                self.assertIn(text, self.readme)

    def test_every_prs_field_is_documented(self):
        missing = [f for f in PRS_FIELDS if f"`{f}`" not in self.readme]
        self.assertEqual(missing, [], "README must name every sdd-bench/prs@1 field in backticks")

    def test_every_retro_json_key_is_documented(self):
        missing = [k for k in RETRO_KEYS if f"`{k}`" not in self.readme]
        self.assertEqual(missing, [], "README must name every sdd-bench/retro@1 key in backticks")

    def test_both_retro_commands_state_exit_codes(self):
        for heading in ("### sdd-bench retro collect", "### sdd-bench retro report"):
            with self.subTest(heading=heading):
                self.assertIn("Exit codes", flat(self.section(heading)))

    def test_report_documents_the_observational_caveat_and_squash_limit(self):
        report = flat(self.section("### sdd-bench retro report"))
        self.assertIn("Observational", report)
        self.assertIn("(#N)", report)

    def test_report_documents_clone_and_the_escapes_lookup(self):
        report = flat(self.section("### sdd-bench retro report"))
        self.assertIn("--clone", report)
        self.assertIn("escapes.py", report)
        self.assertIn("--escapes", report)


class OrgDocsTest(unittest.TestCase):
    """The org dataset section: mine, the review sheet, curate and the workflow (bench-mine T6)."""

    def setUp(self):
        self.readme = read("plugins/bench/README.md")

    def section(self, heading):
        """The text under an exact heading, up to the next heading of the same or a higher level.
        Lines inside a fenced block (the sheet examples) are never headings."""
        level = len(heading) - len(heading.lstrip("#"))
        lines = self.readme.splitlines()
        self.assertIn(heading, lines, f"README must have the heading {heading!r}")
        body, fenced = [], False
        for line in lines[lines.index(heading) + 1:]:
            if line.startswith("```"):
                fenced = not fenced
            elif not fenced and re.match(rf"#{{1,{level}}} ", line):
                break
            body.append(line)
        return "\n".join(body)

    def test_org_section_sits_after_retro_and_before_environment(self):
        lines = self.readme.splitlines()
        retro = lines.index("## Retro: merged pull requests")
        org = lines.index("## Org dataset: mine and curate")
        environment = lines.index("## Environment and the env map")
        self.assertTrue(retro < org < environment)

    def test_org_subsections_are_headed(self):
        for heading in ("### sdd-bench mine", "### The review sheet", "### sdd-bench curate", "### The org workflow"):
            with self.subTest(heading=heading):
                self.assertIn(heading, self.readme.splitlines())

    def test_mine_documents_every_flag(self):
        mine = flat(self.section("### sdd-bench mine"))
        flags = ("--clone", "--out", "--review", "--test-cmd", "--env-map", "--setup", "--image",
                 "--workdir", "--branch", "--test-pattern", "--p2p")
        for flag in flags:
            with self.subTest(flag=flag):
                self.assertIn(f"`{flag}", mine)

    def test_curate_documents_every_flag(self):
        curate = flat(self.section("### sdd-bench curate"))
        for flag in ("--review", "--report", "--out"):
            with self.subTest(flag=flag):
                self.assertIn(f"`{flag}", curate)

    def test_mine_skip_reasons_are_listed_in_order(self):
        mine = self.section("### sdd-bench mine")
        reasons = ["no squash commit", "revert", "root commit", "no test change", "tests only",
                   "no test file left", "test patch has no text diff", "reference patch has no text diff"]
        positions = [mine.find(f"`{reason}`") for reason in reasons]
        self.assertTrue(all(p >= 0 for p in positions), f"missing skip reason in {positions}")
        self.assertEqual(positions, sorted(positions), "skip reasons must be in Story 2 order")

    def test_mine_states_the_output_and_summary_lines(self):
        mine = flat(self.section("### sdd-bench mine"))
        self.assertIn("SKIPPED: #<N>: <reason>", mine)
        self.assertIn("Mined <k> candidate tasks (<s> skipped)", mine)
        self.assertIn("left unchanged", mine)

    def test_mine_states_the_environment_precedence(self):
        mine = flat(self.section("### sdd-bench mine"))
        self.assertIn("`--setup`", mine)
        self.assertIn('{"setup": "true"}', mine)
        self.assertIn("Flags win over the env map", mine)

    def test_mine_names_the_error_texts(self):
        mine = flat(self.section("### sdd-bench mine"))
        for text in (
            "error: no test command: give --test-cmd or an --env-map entry with test_cmd",
            "error: test command must contain {tests}",
            "error: --clone <path>: not a git work tree",
            "error: branch <branch> not found",
            "error: git <subcommand> failed (exit <code>):",
        ):
            with self.subTest(text=text):
                self.assertIn(text, mine)

    def test_review_sheet_shows_the_format(self):
        sheet = flat(self.section("### The review sheet"))
        for text in ("# Review: <owner>/<name>", "## <id>", "Status: pending", "Source: #<N> <title>",
                     "<!-- prompt -->", "<!-- /prompt -->", "Status: approved", "Status: rejected"):
            with self.subTest(text=text):
                self.assertIn(text, sheet)

    def test_curate_drop_reasons_are_listed_in_order(self):
        curate = self.section("### sdd-bench curate")
        reasons = ["not in the review sheet", "status <status>", "not in the report",
                   "verdict <verdict>", "empty prompt", "Curated <k> of <n> candidates"]
        positions = [curate.find(reason) for reason in reasons]
        self.assertTrue(all(p >= 0 for p in positions), f"missing curate reason in {positions}")
        self.assertEqual(positions, sorted(positions), "curate reasons must be in Story 5 order")

    def test_org_workflow_runs_collect_mine_review_validate_curate_in_order(self):
        workflow = self.section("### The org workflow")
        positions = [workflow.find(step) for step in
                     ("retro collect", "sdd-bench mine", "review sheet", "sdd-bench validate", "sdd-bench curate")]
        self.assertTrue(all(p >= 0 for p in positions), f"missing workflow step in {positions}")
        self.assertEqual(positions, sorted(positions))

    def test_worked_example_uses_placeholder_names(self):
        org = self.section("## Org dataset: mine and curate")
        self.assertIn("example-org/example-repo", org)
        self.assertNotIn("zenithml", org)


class CiWiringTest(unittest.TestCase):
    def test_validate_workflow_runs_the_bench_tests(self):
        self.assertIn("python3 -m unittest discover -s tests -p 'test_bench*.py'", read(".github/workflows/validate.yml"))


def _digests(folder):
    digests = set()
    for path in folder.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts:
            digests.add(hashlib.sha256(path.read_bytes()).hexdigest())
    return digests


class InstallerOptInTest(unittest.TestCase):
    def test_flat_install_copies_nothing_from_bench(self):
        if not (shutil.which("git") and shutil.which("bash")):
            self.fail("git and bash are required for the installer opt-in check")
        installer = ROOT / "scripts/install-skills.sh"
        with tempfile.TemporaryDirectory(prefix="bench-install-") as tmp:
            target = Path(tmp) / "project"
            target.mkdir()
            subprocess.run(["git", "-C", str(target), "init", "-q"], check=True)
            result = subprocess.run(
                ["bash", str(installer), str(target)],
                capture_output=True, text=True, timeout=300,
            )
            output = (result.stdout + result.stderr).strip()[-1000:]
            self.assertEqual(result.returncode, 0,
                             f"the flat installer must run; it exited {result.returncode}:\n{output}")

            installed = [p for p in target.rglob("*") if p.is_file() and ".git" not in p.relative_to(target).parts]
            self.assertTrue(installed, "the installer should have copied the sdd harness")

            names = {p.name for p in installed} | {p.parent.name for p in installed}
            self.assertNotIn("sdd-bench", names)
            self.assertFalse(any("bench" in p.relative_to(target).as_posix() for p in installed),
                             "no installed path may come from plugins/bench")

            bench_digests = _digests(BENCH_DIR)
            installed_digests = {hashlib.sha256(p.read_bytes()).hexdigest() for p in installed}
            self.assertEqual(bench_digests & installed_digests, set(),
                             "no installed file may have the content of a plugins/bench file")


if __name__ == "__main__":
    unittest.main()
