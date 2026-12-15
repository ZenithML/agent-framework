"""Guard the Stage rules hooks: every stage reads the repository's own standards."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/sdd"


def text(rel):
    """The file's text with whitespace collapsed, so wrapped lines still match."""
    return " ".join((PLUGIN / rel).read_text().split())


class StageRulesTests(unittest.TestCase):
    def test_doc_structure_defines_the_convention(self):
        std = text("standards/doc-structure.md")
        for needle in ["### `docs/standards/`", "`## Stage rules`", "**Spec**", "**Plan**", "**Publish**",
                       "a repository does not edit the plugin to add one"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, std)

    def test_each_stage_reads_the_stage_rules(self):
        for rel, needles in {
            "agents/planner.md": ["## Repository standards", "Apply the **Spec** rules to requirements.md",
                                  "the **Plan** rules to tasks.md", "Every **Spec** rule", "Every **Plan** rule"],
            "agents/critic.md": ["Meets the **Spec** rules in the `## Stage rules` section"],
            "skills/prepare-docs/SKILL.md": ["### 2b. Apply the repository's standards", "follow the **Publish** rules"],
            "agents/publisher.md": ["| Lines the repository's standards ask for |"],
        }.items():
            body = text(rel)
            for needle in needles:
                with self.subTest(file=rel, needle=needle):
                    self.assertIn(needle, body)

    def test_no_standards_folder_changes_nothing(self):
        self.assertIn("no `standards/` folder, or no Stage rules in it, changes nothing", text("agents/planner.md"))
        self.assertIn("No standards folder, or no Stage rules in it: skip this step.", text("skills/prepare-docs/SKILL.md"))


if __name__ == "__main__":
    unittest.main()
