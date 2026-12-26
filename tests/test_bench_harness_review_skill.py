"""The harness-review skill: the commands it names exist in the CLI, and its settings example parses."""
import argparse
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/bench/scripts"))

from bench.cli import build_parser  # noqa: E402

SKILL = ROOT / "plugins/bench/skills/harness-review/SKILL.md"
SKILL_OWN_FLAGS = {"--config", "--report-only"}
FLAG = re.compile(r"(?<![\w-])--[a-z][\w-]*")
FENCE = re.compile(r"^```(\w*)\n(.*?)^```", re.M | re.S)


def subcommands(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices
    return {}


def all_flags(parser):
    flags = set(parser._option_string_actions)
    for child in subcommands(parser).values():
        flags |= all_flags(child)
    return flags


def commands(text):
    """The argument lists of every sdd-bench call, in fenced blocks and inline code."""
    spans = []
    for _, body in FENCE.findall(text):
        spans += body.replace("\\\n", " ").splitlines()
    spans += re.findall(r"`([^`\n]+)`", FENCE.sub("", text))
    for span in spans:
        tokens = [token.strip("[]\"'.") for token in span.split()]
        for index, token in enumerate(tokens):
            if token.endswith("sdd-bench"):
                if tokens[index + 1:]:
                    yield tokens[index + 1:]
                break
        else:
            if tokens[:1] == ["retro"]:
                yield tokens


class HarnessReviewSkillTest(unittest.TestCase):
    def setUp(self):
        self.text = SKILL.read_text(encoding="utf-8")

    def test_every_named_subcommand_and_flag_exists(self):
        seen = set()
        for tokens in commands(self.text):
            with self.subTest(command=" ".join(tokens)):
                parser, path = build_parser(), []
                while len(path) < len(tokens) and tokens[len(path)] in subcommands(parser):
                    parser = subcommands(parser)[tokens[len(path)]]
                    path.append(tokens[len(path)])
                self.assertTrue(path, "unknown subcommand")
                self.assertEqual(subcommands(parser), {}, "incomplete or unknown subcommand")
                for token in tokens[len(path):]:
                    if token.startswith("--"):
                        self.assertIn(token.split("=")[0], parser._option_string_actions)
                seen.add(tuple(path))
        for path in (("retro", "collect"), ("retro", "gates"), ("retro", "skills")):
            self.assertIn(path, seen)

    def test_no_unknown_flag_anywhere(self):
        unknown = set(FLAG.findall(self.text)) - all_flags(build_parser()) - SKILL_OWN_FLAGS
        self.assertEqual(unknown, set())

    def test_settings_example_parses(self):
        examples = [json.loads(body) for lang, body in FENCE.findall(self.text) if lang == "json"]
        settings = [example for example in examples if "repos" in example]
        self.assertEqual(len(settings), 1)
        self.assertEqual(set(settings[0]), {"repos", "harness", "results", "skills", "logs"})
        for repo in [*settings[0]["repos"], settings[0]["harness"]]:
            self.assertRegex(repo, r"^acme/[\w.-]+$")


if __name__ == "__main__":
    unittest.main()
