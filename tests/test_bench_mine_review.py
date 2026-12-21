"""Tests for bench mine's review sheet (requirements Story 4; design Component Design row for review.py
and the "Sheet prompt with headings round-trips" scenario): bench/review.py.

The writer test pins the exact text; the parser tests build sheets by hand so each fault is explicit.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import review  # noqa: E402
from bench.review import ReviewError  # noqa: E402

USAGE = ("Set Status to approved or rejected and edit the prompt between the markers; "
         "curate uses the edited prompt.")


def write(folder, name, text):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


class WriterTests(unittest.TestCase):
    def test_two_tasks_are_written_exactly(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "new", "sheet.md")
            tasks = [{"id": "org/repo#1", "prompt": "Add x.\n\nDetails."},
                     {"id": "org/repo#2", "prompt": "Fix y."}]
            sources = {"org/repo#1": (1, "feat: add x"), "org/repo#2": (2, "fix: y")}
            review.write_sheet(path, "org/repo", tasks, sources)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        expected = (
            "# Review: org/repo\n"
            "\n"
            f"{USAGE}\n"
            "\n"
            "## org/repo#1\n"
            "Status: pending\n"
            "Source: #1 feat: add x\n"
            "<!-- prompt -->\n"
            "Add x.\n"
            "\n"
            "Details.\n"
            "<!-- /prompt -->\n"
            "\n"
            "## org/repo#2\n"
            "Status: pending\n"
            "Source: #2 fix: y\n"
            "<!-- prompt -->\n"
            "Fix y.\n"
            "<!-- /prompt -->\n"
        )
        self.assertEqual(text, expected)


class MarkerLikeLineTests(unittest.TestCase):
    """Design scenario "Marker-like prompt lines round-trip"."""

    def sheet_text(self, prompt):
        return review.render_sheet("org/repo", [{"id": "a", "prompt": prompt}], {"a": (1, "t")})

    def round_trip(self, prompt):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", self.sheet_text(prompt))
            return review.parse_sheet(path, {"a"})["a"][1]

    def test_closing_marker_line_is_escaped_and_round_trips(self):
        prompt = "Before\n<!-- /prompt -->\nAfter\n\n## Not a heading"
        self.assertIn("\\<!-- /prompt -->\n", self.sheet_text(prompt))
        self.assertEqual(self.round_trip(prompt), prompt)

    def test_indented_opening_marker_is_escaped_after_the_indent(self):
        prompt = "Before\n  <!-- prompt -->\nAfter"
        self.assertIn("\n  \\<!-- prompt -->\n", self.sheet_text(prompt))
        self.assertEqual(self.round_trip(prompt), prompt)

    def test_backslashed_marker_gets_one_more_backslash_and_loses_it_again(self):
        prompt = "Before\n\\<!-- /prompt -->\nAfter"
        self.assertIn("\n\\\\<!-- /prompt -->\n", self.sheet_text(prompt))
        self.assertEqual(self.round_trip(prompt), prompt)

    def test_opening_marker_with_trailing_spaces_starting_the_prompt(self):
        prompt = "<!-- prompt -->  \t\nAfter"
        self.assertEqual(self.round_trip(prompt), prompt)

    def test_marker_text_mid_line_is_untouched(self):
        prompt = "Write <!-- /prompt --> to close and <!-- prompt --> to open."
        self.assertIn("\n" + prompt + "\n", self.sheet_text(prompt))
        self.assertEqual(self.round_trip(prompt), prompt)

    def test_carriage_return_marker_line_is_escaped_and_keeps_all_text(self):
        prompt = "x\r\n<!-- /prompt -->\r\ny"
        self.assertIn("\n\\<!-- /prompt -->\r\n", self.sheet_text(prompt))
        self.assertEqual(self.round_trip(prompt), prompt.replace("\r\n", "\n"))

    def test_carriage_return_closing_marker_ends_the_prompt(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md",
                         "## a\r\nStatus: approved\r\n<!-- prompt -->\r\nText\r\n<!-- /prompt -->\r\n")
            self.assertEqual(review.parse_sheet(path, {"a"}), {"a": ("approved", "Text")})

    def test_line_ending_with_a_marker_stays_unescaped(self):
        for prompt in ("Write <!-- /prompt -->", "Write <!-- prompt -->"):
            with self.subTest(prompt=prompt):
                self.assertIn("\n" + prompt + "\n", self.sheet_text(prompt))
                self.assertEqual(self.round_trip(prompt), prompt)

    def test_hand_edited_zero_backslash_marker_like_line_is_kept_unchanged(self):
        for line in ("  <!-- prompt -->", "<!-- prompt -->  "):
            with self.subTest(line=line), tempfile.TemporaryDirectory() as folder:
                path = write(folder, "s.md",
                             f"## a\nStatus: approved\n<!-- prompt -->\nA\n{line}\nB\n<!-- /prompt -->\n")
                self.assertEqual(review.parse_sheet(path, {"a"})["a"][1], f"A\n{line}\nB")

    def test_closing_marker_with_trailing_whitespace_ends_the_prompt(self):
        for tail in ("  ", "\t", " \t "):
            with self.subTest(tail=repr(tail)), tempfile.TemporaryDirectory() as folder:
                path = write(folder, "s.md",
                             f"## a\nStatus: approved\n<!-- prompt -->\nText\n<!-- /prompt -->{tail}\n"
                             "## b\nStatus: approved\n<!-- prompt -->\nB\n<!-- /prompt -->\n")
                self.assertEqual(review.parse_sheet(path, {"a", "b"}),
                                 {"a": ("approved", "Text"), "b": ("approved", "B")})

    def test_indented_closing_marker_ends_the_prompt(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md",
                         "## a\nStatus: approved\n<!-- prompt -->\nText\n \t<!-- /prompt -->\n")
            self.assertEqual(review.parse_sheet(path, {"a"}), {"a": ("approved", "Text")})

    def test_opening_marker_with_surrounding_blanks_opens_the_prompt(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md",
                         "## a\nStatus: approved\n  <!-- prompt -->  \nText\n<!-- /prompt -->\n")
            self.assertEqual(review.parse_sheet(path, {"a"}), {"a": ("approved", "Text")})


class RoundTripTests(unittest.TestCase):
    def test_prompt_with_headings_and_status_line_round_trips(self):
        prompt = "## Goals\n\nShip the thing.\n\n## Out of Scope\n\nStatus: maybe later\n"
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sheet.md")
            review.write_sheet(path, "org/repo", [{"id": "org/repo#1", "prompt": prompt}],
                               {"org/repo#1": (1, "feat: x")})
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            # The person approves the section: only the Status line changes.
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text.replace("Status: pending", "Status:  Approved ", 1))
            result = review.parse_sheet(path, {"org/repo#1"})
        self.assertEqual(result, {"org/repo#1": ("approved", prompt.strip())})

    def test_status_is_trimmed_and_lower_cased(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md",
                         "# Review: org/repo\n\n## a\nStatus:  Approved \n<!-- prompt -->\nText\n"
                         "<!-- /prompt -->\n")
            self.assertEqual(review.parse_sheet(path, {"a"}), {"a": ("approved", "Text")})

    def test_edited_prompt_is_returned_trimmed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md",
                         "## a\nStatus: rejected\n<!-- prompt -->\n\n  Edited line.\n\n<!-- /prompt -->\n")
            self.assertEqual(review.parse_sheet(path, {"a"}), {"a": ("rejected", "Edited line.")})

    def test_text_before_first_section_is_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md",
                         "# Review: org/repo\n\nStatus: approved\n<!-- prompt -->\n<!-- /prompt -->\n"
                         "\n## a\nStatus: pending\n<!-- prompt -->\nP\n<!-- /prompt -->\n")
            self.assertEqual(review.parse_sheet(path, {"a"}), {"a": ("pending", "P")})

    def test_candidate_without_section_is_absent(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "## a\nStatus: approved\n<!-- prompt -->\nP\n<!-- /prompt -->\n")
            self.assertEqual(review.parse_sheet(path, {"a", "b"}), {"a": ("approved", "P")})


class CandidateErrorTests(unittest.TestCase):
    def assertReviewError(self, path, candidates, *names):
        with self.assertRaises(ReviewError) as caught:
            review.parse_sheet(path, candidates)
        message = str(caught.exception)
        self.assertIn(path, message)
        for name in names:
            self.assertIn(name, message)

    def test_missing_markers_name_the_id(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "## org/repo#7\nStatus: pending\nP\n")
            self.assertReviewError(path, {"org/repo#7"}, "org/repo#7")

    def test_missing_status_names_the_id(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "## a\n<!-- prompt -->\nP\n<!-- /prompt -->\n")
            self.assertReviewError(path, {"a"}, "a")

    def test_status_inside_prompt_does_not_count(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "## a\n<!-- prompt -->\nStatus: approved\n<!-- /prompt -->\n")
            self.assertReviewError(path, {"a"}, "a")

    def test_duplicate_section_names_the_id(self):
        with tempfile.TemporaryDirectory() as folder:
            section = "## a\nStatus: pending\n<!-- prompt -->\nP\n<!-- /prompt -->\n\n"
            path = write(folder, "s.md", section + section)
            self.assertReviewError(path, {"a"}, "a")

    def test_unclosed_prompt_marker_names_the_id(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "## a\nStatus: approved\n<!-- prompt -->\nP\n")
            self.assertReviewError(path, {"a"}, "a")

    def test_unreadable_file_is_a_review_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "missing.md")
            with self.assertRaises(ReviewError) as caught:
                review.parse_sheet(path, {"a"})
        self.assertTrue(str(caught.exception).startswith(f"{path}: cannot be read: "))


class NonCandidateTests(unittest.TestCase):
    def test_missing_markers_for_other_id_are_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md",
                         "## other\nno markers here\n\n## a\nStatus: approved\n<!-- prompt -->\nP\n"
                         "<!-- /prompt -->\n")
            self.assertEqual(review.parse_sheet(path, {"a"}), {"a": ("approved", "P")})

    def test_missing_status_for_other_id_is_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "## other\n<!-- prompt -->\nP\n<!-- /prompt -->\n")
            self.assertEqual(review.parse_sheet(path, set()), {})

    def test_duplicate_section_for_other_id_is_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            section = "## other\nStatus: x\n<!-- prompt -->\nP\n<!-- /prompt -->\n\n"
            path = write(folder, "s.md", section + section + "## a\nStatus: approved\n"
                         "<!-- prompt -->\nQ\n<!-- /prompt -->\n")
            self.assertEqual(review.parse_sheet(path, {"a"}), {"a": ("approved", "Q")})

    def test_unclosed_marker_for_other_id_swallows_later_sections(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "## other\nStatus: x\n<!-- prompt -->\nP\n\n## a\n"
                         "Status: approved\n<!-- prompt -->\nQ\n<!-- /prompt -->\n")
            # The unclosed marker is inside the other section, so "## a" is part of its prompt,
            # and the candidate has no section of its own.
            self.assertEqual(review.parse_sheet(path, {"a"}), {})


class ParsingDetailTests(unittest.TestCase):
    def test_first_status_outside_markers_wins(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "## a\nStatus: approved\nStatus: rejected\n"
                         "<!-- prompt -->\nP\n<!-- /prompt -->\n")
            self.assertEqual(review.parse_sheet(path, {"a"}), {"a": ("approved", "P")})

    def test_first_prompt_block_is_used(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "## a\nStatus: approved\n<!-- prompt -->\nFirst\n"
                         "<!-- /prompt -->\n<!-- prompt -->\nSecond\n<!-- /prompt -->\n")
            self.assertEqual(review.parse_sheet(path, {"a"}), {"a": ("approved", "First")})

    def test_heading_id_is_stripped_of_surrounding_spaces(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "##   a   \nStatus: approved\n<!-- prompt -->\nP\n"
                         "<!-- /prompt -->\n")
            self.assertEqual(review.parse_sheet(path, {"a"}), {"a": ("approved", "P")})

    def test_crlf_sheet_parses_like_lf_sheet(self):
        lf = ("# Review: org/repo\n\n## a\nStatus: approved\n<!-- prompt -->\nLine one\n\nLine two\n"
              "<!-- /prompt -->\n")
        expected = {"a": ("approved", "Line one\n\nLine two")}
        with tempfile.TemporaryDirectory() as folder:
            lf_path = os.path.join(folder, "lf.md")
            crlf_path = os.path.join(folder, "crlf.md")
            with open(lf_path, "wb") as handle:
                handle.write(lf.encode("utf-8"))
            with open(crlf_path, "wb") as handle:
                handle.write(lf.replace("\n", "\r\n").encode("utf-8"))
            self.assertEqual(review.parse_sheet(lf_path, {"a"}), expected)
            self.assertEqual(review.parse_sheet(crlf_path, {"a"}), expected)


if __name__ == "__main__":
    unittest.main()
