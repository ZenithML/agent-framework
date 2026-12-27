"""The ui-design plugin: manifests, what its three skills say, and that it stays apart
(docs/specs/ui-design, Stories 1, 2, 3, 6, 7 and 8).

The installer's part is in tests/install-paths.sh. No test needs Node or the network.
"""
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/ui-design"
SKILLS = ("icons", "look", "system")
ROOT_VAR = "${CLAUDE_PLUGIN_ROOT}"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def skill(name):
    return (PLUGIN / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


def flat(text):
    """One line, lower case, so that a statement may be wrapped anywhere."""
    return " ".join(text.split()).lower()


def description(name):
    return re.search(r"(?m)^description: (.+)$", skill(name)).group(1)


def bash_blocks(text):
    return re.findall(r"(?ms)^```bash\n(.*?)^```", text)


def ui_design_script():
    path = PLUGIN / "skills/system/scripts/ui_design.py"
    spec = importlib.util.spec_from_file_location("ui_design_script_for_plugin", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.market = read_json(ROOT / ".claude-plugin/marketplace.json")
        self.entries = {p["name"]: p for p in self.market["plugins"]}

    def test_the_plugin_is_listed_and_agrees_with_its_manifest(self):
        manifest = read_json(PLUGIN / ".claude-plugin/plugin.json")
        entry = self.entries["ui-design"]
        self.assertEqual(manifest["name"], "ui-design")
        self.assertEqual(entry["source"], "./plugins/ui-design")
        self.assertEqual(manifest["version"], "0.1.0")
        self.assertEqual(entry["version"], manifest["version"])
        self.assertEqual(entry["description"], manifest["description"])

    def test_sdd_and_the_marketplace_are_at_least_0_37_0(self):
        sdd = read_json(ROOT / "plugins/sdd/.claude-plugin/plugin.json")["version"]
        self.assertGreaterEqual(tuple(map(int, sdd.split("."))), (0, 37, 0))
        self.assertEqual(self.market["version"], sdd)
        self.assertEqual(self.entries["sdd"]["version"], sdd)

    def test_three_skills_no_agents_standards_or_config(self):
        self.assertEqual(sorted(p.name for p in (PLUGIN / "skills").iterdir() if p.is_dir()), list(SKILLS))
        for name in ("agents", "standards", "config"):
            self.assertFalse((PLUGIN / name).exists(), name)


class SkillShapeTests(unittest.TestCase):
    def test_frontmatter_name_and_boundaries(self):
        for name in SKILLS:
            with self.subTest(skill=name):
                self.assertRegex(skill(name), r"\A---\nname: %s\n" % name)
                self.assertIn("Does not trigger", description(name))
                for word in ("painted", "pixel art", "sprites", "3D"):
                    self.assertIn(word, description(name))
                self.assertIn("/ui-design:%s" % name, skill(name))

    def test_each_skill_has_baseline_evals(self):
        for name in SKILLS:
            with self.subTest(skill=name):
                data = read_json(PLUGIN / "skills" / name / "evaluations/baseline-evals.json")
                self.assertEqual(data["skill"], name)
                self.assertEqual(data["skill_version_at_eval_creation"], "0.1.0")
                ids = [s["id"] for s in data["scenarios"]]
                self.assertEqual(len(ids), 3)
                self.assertTrue(ids[0].startswith(name + "-001-happy-path"))
                self.assertTrue(ids[1].startswith(name + "-002-gate"))
                self.assertTrue(ids[2].startswith(name + "-003-"))

    def test_script_paths_exist_and_are_set_in_the_block_that_uses_them(self):
        for name in SKILLS:
            with self.subTest(skill=name):
                text = skill(name)
                paths = re.findall(r"\$\{CLAUDE_PLUGIN_ROOT\}/([\w./-]+)", text)
                self.assertTrue(paths)
                for path in paths:
                    self.assertTrue((PLUGIN / path).is_file(), path)
                blocks = bash_blocks(text)
                self.assertTrue(blocks)
                for block in blocks:
                    used = set(re.findall(r'\$([A-Z]+)\b', block)) - {"HOME", "PWD"}
                    for variable in used:
                        self.assertRegex(block, r'(?m)^%s=' % variable, block)
                    # one script per block
                    self.assertLessEqual(len(set(re.findall(r'CLAUDE_PLUGIN_ROOT\}/[\w./-]+', block))), 1, block)


class WhatTheSkillsSayTests(unittest.TestCase):
    def says(self, name, *patterns):
        text = flat(skill(name))
        for pattern in patterns:
            with self.subTest(skill=name, says=pattern):
                self.assertRegex(text, pattern)

    def test_system(self):
        self.says("system",
                  r"look before (you )?ask",
                  r"do not rewrite", r"diff", r"after a yes",
                  r"theme sources", r"css variables", r"tailwind",
                  r"at most three questions",
                  r"### chosen, not found in the code",
                  r"keep (the )?real values", r"passing value",
                  r"do not change (it|them) unasked",
                  r"ui_design\.py", r'"\$s" lint', r'"\$s" drift',
                  r"before ui work, read `design\.md`",
                  r"no other file",
                  r"https://github\.com/google-labs-code/design\.md", r"apache-2\.0", r"alpha")

    def test_icons(self):
        self.says("icons",
                  r"24 by 24", r"stroke", r"corner", r"`design\.md`", r"currentcolor",
                  r"no script", r"outside link", r"`icons/`", r"existing icon folder",
                  r"only after a yes",
                  r'"\$s" svg [^`]*--sheet', r"16, 24 and 48", r"light and dark",
                  r"not looked at")

    def test_look(self):
        self.says("look",
                  r"open every picture", r"picture and the (`design\.md` )?rule",
                  r"empty report is not a pass",
                  r"--dark-class", r"--dark-attr",
                  r"sign-in page", r"behind a sign-in (are|is) out of reach", r"say so",
                  r"exit 3", r"ask the user to install")


class ExampleTests(unittest.TestCase):
    """The filled DESIGN.md in the system skill has the shape that the skill asks for."""

    def setUp(self):
        blocks = re.findall(r"(?ms)^````markdown\n(.*?)^````", skill("system"))
        self.assertEqual(len(blocks), 1)
        self.example = blocks[0]
        front = re.match(r"(?s)---\n(.*?)\n---\n", self.example).group(1)
        self.tokens, stack = {}, []
        for line in front.splitlines():
            key, _, value = line.strip().partition(":")
            depth = (len(line) - len(line.lstrip())) // 2
            stack[depth:] = [key.strip("\"'")]
            if value.strip():
                self.tokens[".".join(stack)] = value.strip().strip("\"'")

    def value(self, text):
        reference = re.fullmatch(r"\{(.+)\}", text)
        return self.tokens[reference.group(1)] if reference else text

    def test_groups(self):
        for prefix in ("colors.light.", "colors.dark.", "typography.", "spacing.", "rounded.", "components."):
            self.assertTrue([k for k in self.tokens if k.startswith(prefix)], prefix)
        self.assertTrue([k for k in self.tokens if re.fullmatch(r"colors\.(\w+\.)?primary", k)])

    def test_text_pairs_of_both_themes_pass_wcag_aa(self):
        def luminance(colour):
            parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        themes = []
        names = sorted({k.split(".")[1] for k in self.tokens if k.startswith("components.")})
        for name in names:
            background = self.tokens["components.%s.backgroundColor" % name]
            text = self.tokens["components.%s.textColor" % name]
            themes.append(re.search(r"colors\.(light|dark)\.", background).group(1))
            high, low = sorted((luminance(self.value(background)), luminance(self.value(text))), reverse=True)
            self.assertGreaterEqual((high + 0.05) / (low + 0.05), 4.5, name)
        self.assertEqual(set(themes), {"light", "dark"})
        self.assertEqual(themes.count("light"), themes.count("dark"))
        self.assertEqual(ui_design_script().count_pairs(self.example), len(names))

    def test_sections_are_in_the_format_order(self):
        order = ["Overview", "Colors", "Typography", "Layout", "Elevation & Depth", "Shapes", "Components",
                 "Do's and Don'ts"]
        found = re.findall(r"(?m)^## (.+)$", self.example)
        self.assertEqual(found, order)
        overview = self.example.split("## Overview", 1)[1].split("## Colors", 1)[0]
        self.assertIn("### Chosen, not found in the code", overview)
        listed = flat(skill("system"))
        positions = [listed.index(name.lower(), listed.index("section order")) for name in order]
        self.assertEqual(positions, sorted(positions))


class ApartTests(unittest.TestCase):
    def files(self, folder):
        return [p for p in folder.rglob("*") if p.suffix in (".md", ".json", ".py", ".mjs")]

    def test_ui_design_names_no_other_plugin_skill_or_setting(self):
        for path in self.files(PLUGIN):
            text = path.read_text(encoding="utf-8")
            for other in (r"[/$]game-art", r"game-art:", r"[/$]sdd\b", r"\bsdd[:-]", r"\.claude/sdd", r"\bART\.md\b"):
                self.assertNotRegex(text, other, str(path))

    def test_game_art_and_sdd_do_not_name_ui_design(self):
        for plugin in ("game-art", "sdd"):
            for path in self.files(ROOT / "plugins" / plugin):
                self.assertNotIn("ui-design", path.read_text(encoding="utf-8"), str(path))


class DevScriptTests(unittest.TestCase):
    def test_dev_loads_the_plugin_with_the_flag_only(self):
        with tempfile.TemporaryDirectory() as fake_dir:
            fake = Path(fake_dir) / "claude"
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n', encoding="utf-8")
            fake.chmod(0o755)
            env = dict(os.environ, PATH=f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}")

            def dirs(*flags):
                run = subprocess.run(["bash", str(ROOT / "scripts/dev.sh"), *flags], env=env,
                                     capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stderr)
                return run.stdout.splitlines()

            wanted = f"{ROOT}/plugins/ui-design"
            self.assertNotIn(wanted, dirs())
            self.assertIn(wanted, dirs("--with-ui-design"))
            both = dirs("--with-ui-design", "--with-game-art")
            self.assertIn(wanted, both)
            self.assertIn(f"{ROOT}/plugins/game-art", both)

class ReviewTests(unittest.TestCase):
    def test_icons_covers_a_missing_node_beside_exit_3(self):
        self.assertIn("node: command not found", skill("icons"))

    def test_system_leaves_an_empty_chosen_list_out(self):
        self.assertIn("leave the `### chosen` list out when nothing was chosen", flat(skill("system")))

    def test_system_expects_some_linter_warnings_for_an_app(self):
        text = flat(skill("system"))
        for pattern in (r"is defined but never referenced by any component", r"no 'primary' color defined",
                        r"expected", r"do not invent"):
            self.assertRegex(text, pattern)

    def test_icons_allows_no_style_element(self):
        self.assertIn("no `<style>` element", flat(skill("icons")))

    def test_look_says_what_a_full_page_picture_gets_wrong(self):
        text = flat(skill("look"))
        for pattern in (r"fixed or sticky bar", r"middle of", r"not an overlap by itself",
                        r"inside a panel", r"first screen", r"not seen"):
            self.assertRegex(text, pattern)

    def test_contributing_names_the_dev_flag(self):
        self.assertIn("--with-ui-design", (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
