"""Guard the pre-PR verification contract: config schema, create-pr Step 2 and the shared Risk block.

Spec: docs/specs/pre-pr-verification/design.md. Skills are executed by a model, so these tests
pin the contract text (order, caps, rules, template sections) the way tests/test_refactoring.py does.
"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/sdd"
SCHEMA = PLUGIN / "config/config.schema.json"


class SchemaTests(unittest.TestCase):
    def setUp(self):
        self.schema = json.loads(SCHEMA.read_text())
        self.props = self.schema["properties"]

    def test_commands_verify_is_a_string_described_as_verify_cmd(self):
        verify = self.props["commands"]["properties"]["verify"]
        self.assertEqual(verify["type"], "string")
        self.assertIn("<VERIFY_CMD>", verify["description"])

    def test_review_sensitive_paths_is_an_array_of_strings(self):
        review = self.props["review"]
        self.assertEqual(review["type"], "object")
        paths = review["properties"]["sensitivePaths"]
        self.assertEqual(paths["type"], "array")
        self.assertEqual(paths["items"], {"type": "string"})

    def test_unknown_review_keys_are_refused(self):
        self.assertIs(self.props["review"]["additionalProperties"], False)
        self.assertIs(self.schema["additionalProperties"], False)


if __name__ == "__main__":
    unittest.main()
