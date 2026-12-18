"""Guard the short-lived docs pipeline text: tasks.md is a local, untracked working checklist.

Spec: docs/specs/short-lived-docs/design.md (Pipeline text, Test Scenarios). tasks.md is ignored by
the installer's managed block, so no pipeline step may commit it and INDEX may not link it. Skills
are executed by a model, so these tests pin the contract text by line, the way
tests/test_stage_rules.py does. Part (d) pins the installation guide's short-lived section.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/sdd"

NOT_COMMITTED_FILES = [
    "agents/executor.md",
    "standards/ship-runbook.md",
    "skills/prepare-docs/SKILL.md",
]
GAP_RULE_FILES = ["agents/archivist.md", "skills/audit/SKILL.md"]
GAP_RULE = "A domain without tasks.md is not a gap"
GAP_CHECKS = ["Task / issue linkage", "Status consistency"]
UNTRACKED_FILES = ["standards/doc-structure.md", "agents/planner.md"]
WHOLE_WORD_NEGATION = re.compile(r"\b(not|never|no)\b", re.IGNORECASE)
MARKDOWN_TASKS_LINK = re.compile(r"\]\([^)]*tasks\.md[^)]*\)")


def lines(rel):
    return (PLUGIN / rel).read_text(encoding="utf-8").splitlines()


def any_line(rel, *needles):
    """True when one physical line of the file holds every needle."""
    return any(all(n in line for n in needles) for line in lines(rel))


def check_blocks(rel, check):
    """Text blocks naming `check`: the line itself, or for a heading the lines up to the next heading."""
    src = lines(rel)
    blocks = []
    for i, line in enumerate(src):
        if check not in line:
            continue
        block = [line]
        if line.lstrip().startswith("#"):
            for nxt in src[i + 1:]:
                if nxt.lstrip().startswith("#"):
                    break
                block.append(nxt)
        blocks.append("\n".join(block))
    return blocks


class ShortLivedDocsTests(unittest.TestCase):
    def test_no_plugin_text_adds_or_commits_tasks_md(self):
        for path in sorted(PLUGIN.rglob("*.md")):
            rel = path.relative_to(PLUGIN).as_posix()
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                where = f"{rel}:{number}"
                if "tasks.md" not in line:
                    continue
                with self.subTest(where=where, check="git add"):
                    self.assertNotIn("git add", line, where)
                if "commit" in line.lower():
                    with self.subTest(where=where, check="negated commit"):
                        self.assertRegex(line, WHOLE_WORD_NEGATION, where)

    def test_steps_that_touch_tasks_md_say_it_is_not_committed(self):
        for rel in NOT_COMMITTED_FILES:
            with self.subTest(file=rel):
                self.assertTrue(any_line(rel, "tasks.md", "not committed"),
                                f"{rel} needs a line with `tasks.md` and `not committed`")

    def test_gap_checks_are_skipped_without_tasks_md(self):
        for rel in GAP_RULE_FILES:
            body = (PLUGIN / rel).read_text(encoding="utf-8")
            with self.subTest(file=rel):
                self.assertIn(GAP_RULE, body)
            for check in GAP_CHECKS:
                with self.subTest(file=rel, check=check):
                    blocks = check_blocks(rel, check)
                    self.assertTrue(blocks, f"{rel} has no line naming {check!r}")
                    self.assertTrue(
                        any("tasks.md" in b and re.search(r"skip", b, re.IGNORECASE) for b in blocks),
                        f"{rel}: the {check!r} check needs a line or section with `tasks.md` and `skip`")

    def test_checklist_is_described_as_untracked(self):
        for rel in UNTRACKED_FILES:
            with self.subTest(file=rel):
                self.assertTrue(any_line(rel, "tasks.md", "untracked"),
                                f"{rel} needs a line about tasks.md that says `untracked`")

    def test_installation_guide_documents_the_short_lived_block(self):
        body = (ROOT / "docs/installation.md").read_text(encoding="utf-8")
        for needle in [
            "# >>> sdd harness: short-lived files (managed by install-skills.sh) >>>",
            "# <<< sdd harness: short-lived files <<<",
            "docs/specs/*/tasks.md",
            ".review/",
            ".claude/sdd/upstream/",
            "info/exclude",
            "git rm -r --cached",
        ]:
            with self.subTest(needle=needle):
                self.assertIn(needle, body, f"docs/installation.md must mention {needle!r}")

    def test_index_never_links_tasks_md(self):
        body = (PLUGIN / "standards/doc-structure.md").read_text(encoding="utf-8")
        self.assertIsNone(MARKDOWN_TASKS_LINK.search(body),
                          "doc-structure.md must not link tasks.md from any INDEX example")


if __name__ == "__main__":
    unittest.main()
