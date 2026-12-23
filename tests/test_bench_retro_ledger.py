"""Tests for bench retro's ledger classification (requirements Story 3): classify(body)."""
import base64
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import ledger_group  # noqa: E402


def payload_text(obj):
    """A ledger payload as ledger.py writes it: compact JSON, then strict base64."""
    return base64.b64encode(json.dumps(obj, separators=(",", ":")).encode("utf-8")).decode("ascii")


def line(payload):
    return f"<!-- sdd-ledger:v1:{payload} -->"


def entry(profile=None, **overrides):
    row = {"s": "readiness", "t": "ran", "x": 0, "h": "abc", "d": False, "r": None}
    if profile is not None:
        row["p"] = profile
    row.update(overrides)
    return row


def ledger(*rows, v=1):
    return {"v": v, "e": list(rows)}


class ClassifyTests(unittest.TestCase):
    def test_no_line_is_none(self):
        self.assertEqual(ledger_group.classify(""), "none")
        self.assertEqual(ledger_group.classify("Fixes the thing.\n\nNo ledger here."), "none")

    def test_other_ledger_version_is_not_a_match(self):
        body = f"<!-- sdd-ledger:v2:{payload_text(ledger(entry('fast')))} -->"
        self.assertEqual(ledger_group.classify(body), "none")

    def test_two_lines_last_wins(self):
        first = line(payload_text(ledger(entry("fast"))))
        last = line(payload_text(ledger(entry("strict"))))
        self.assertEqual(ledger_group.classify(f"{first}\n{last}"), "sdd-strict")
        self.assertEqual(ledger_group.classify(f"{last}\n{first}"), "sdd-fast")

    def test_two_lines_first_valid_last_broken_is_unreadable(self):
        good = line(payload_text(ledger(entry("fast"))))
        broken = line("%%%not-base64%%%")
        self.assertEqual(ledger_group.classify(f"{good}\n{broken}"), "ledger-unreadable")

    def test_bad_base64_is_unreadable(self):
        self.assertEqual(ledger_group.classify(line("%%%")), "ledger-unreadable")

    def test_base64_without_padding_is_unreadable(self):
        padded = payload_text(ledger())  # 13 bytes of JSON, so the base64 ends in "=="
        unpadded = padded.rstrip("=")
        self.assertNotEqual(padded, unpadded, "payload must need padding for this test")
        self.assertEqual(ledger_group.classify(line(unpadded)), "ledger-unreadable")

    def test_empty_payload_is_unreadable(self):
        self.assertEqual(ledger_group.classify("<!-- sdd-ledger:v1: -->"), "ledger-unreadable")

    def test_non_json_is_unreadable(self):
        self.assertEqual(ledger_group.classify(line(base64.b64encode(b"not json").decode())),
                         "ledger-unreadable")

    def test_non_utf8_is_unreadable(self):
        self.assertEqual(ledger_group.classify(line(base64.b64encode(b"\xff\xfe\xfd").decode())),
                         "ledger-unreadable")

    def test_version_must_be_integer_one(self):
        for v in ["1", True, 1.0, 2, None]:
            with self.subTest(v=v):
                body = line(payload_text({"v": v, "e": [entry("fast")]}))
                self.assertEqual(ledger_group.classify(body), "ledger-unreadable")

    def test_missing_version_is_unreadable(self):
        body = line(payload_text({"e": [entry("fast")]}))
        self.assertEqual(ledger_group.classify(body), "ledger-unreadable")

    def test_payload_not_an_object_is_unreadable(self):
        body = line(payload_text([1, 2]))
        self.assertEqual(ledger_group.classify(body), "ledger-unreadable")

    def test_e_not_a_list_is_unreadable(self):
        for e in [{"s": "readiness"}, "readiness", None, 3]:
            with self.subTest(e=e):
                body = line(payload_text({"v": 1, "e": e}))
                self.assertEqual(ledger_group.classify(body), "ledger-unreadable")

    def test_entry_not_an_object_is_unreadable(self):
        for bad in ["fast", 1, None, ["p", "fast"]]:
            with self.subTest(entry=bad):
                body = line(payload_text({"v": 1, "e": [entry("fast"), bad]}))
                self.assertEqual(ledger_group.classify(body), "ledger-unreadable")

    def test_profiles_fast_standard_strict(self):
        for profile in ["fast", "standard", "strict"]:
            with self.subTest(profile=profile):
                body = line(payload_text(ledger(entry(profile))))
                self.assertEqual(ledger_group.classify(body), f"sdd-{profile}")

    def test_other_profile_is_plain_sdd(self):
        body = line(payload_text(ledger(entry("experimental"))))
        self.assertEqual(ledger_group.classify(body), "sdd")

    def test_no_profile_is_plain_sdd(self):
        body = line(payload_text(ledger({"s": "readiness", "t": "ran"})))
        self.assertEqual(ledger_group.classify(body), "sdd")
        self.assertEqual(ledger_group.classify(line(payload_text(ledger()))), "sdd")

    def test_crlf_body(self):
        body = f"Summary of the change.\r\n\r\n{line(payload_text(ledger(entry('standard'))))}\r\n"
        self.assertEqual(ledger_group.classify(body), "sdd-standard")

    def test_profile_that_is_a_number_is_ignored(self):
        body = line(payload_text(ledger(entry(5))))
        self.assertEqual(ledger_group.classify(body), "sdd")

    def test_number_profile_after_fast_leaves_fast(self):
        body = line(payload_text(ledger(entry("fast"), entry(5))))
        self.assertEqual(ledger_group.classify(body), "sdd-fast")

    def test_null_profile_after_fast_leaves_fast(self):
        body = line(payload_text(ledger(entry("fast"), entry(None, p=None))))
        self.assertEqual(ledger_group.classify(body), "sdd-fast")

    def test_empty_profile_after_fast_leaves_fast(self):
        body = line(payload_text(ledger(entry("fast"), entry(""))))
        self.assertEqual(ledger_group.classify(body), "sdd-fast")

    def test_last_profile_wins_among_entries(self):
        body = line(payload_text(ledger(entry("strict"), entry("fast"))))
        self.assertEqual(ledger_group.classify(body), "sdd-fast")

    def test_last_profile_wins_even_when_unknown(self):
        body = line(payload_text(ledger(entry("fast"), entry("experimental"))))
        self.assertEqual(ledger_group.classify(body), "sdd")

    def test_non_alphabet_character_in_payload_is_unreadable(self):
        # Without validate=True, b64decode would drop the '!' and the rest would decode to valid JSON.
        payload = payload_text(ledger(entry("fast")))
        middle = len(payload) // 2
        corrupted = payload[:middle] + "!" + payload[middle:]
        self.assertEqual(ledger_group.classify(line(corrupted)), "ledger-unreadable")

    def test_deeply_nested_payload_is_unreadable(self):
        # json.loads raises RecursionError on this; it must not escape classify.
        nested = base64.b64encode(b"[" * 100000).decode("ascii")
        self.assertEqual(ledger_group.classify(line(nested)), "ledger-unreadable")


if __name__ == "__main__":
    unittest.main()
