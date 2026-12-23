"""Tests for bench mine's prompt drafting (requirements Story 3; design Component Design row for
prompt.py and the "Description prompt drops code and paths" scenario): bench/prompt.py.

Step tests call draft() with the title "feat: T" so the expected text starts with "T" and a blank line;
the fallback tests pin the empty cases.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH_SCRIPTS = ROOT / "plugins/bench/scripts"
sys.path.insert(0, str(BENCH_SCRIPTS))

from bench import prompt  # noqa: E402


def desc(body):
    """The description-branch prompt for a body under the title "feat: T"."""
    return prompt.draft("feat: T", body, None)


class PrefixTests(unittest.TestCase):
    def test_feat_prefix_is_stripped(self):
        self.assertEqual(prompt.strip_prefix("feat: add x"), "add x")

    def test_scoped_prefix_is_stripped(self):
        self.assertEqual(prompt.strip_prefix("fix(x): add x"), "add x")

    def test_breaking_prefix_is_stripped(self):
        self.assertEqual(prompt.strip_prefix("feat!: add x"), "add x")

    def test_scoped_breaking_prefix_is_stripped(self):
        self.assertEqual(prompt.strip_prefix("feat(x)!: add x"), "add x")

    def test_title_without_prefix_is_unchanged(self):
        self.assertEqual(prompt.strip_prefix("add x"), "add x")

    def test_capitalised_prefix_is_not_stripped(self):
        self.assertEqual(prompt.strip_prefix("Feat: add x"), "Feat: add x")

    def test_prefix_without_space_is_not_stripped(self):
        self.assertEqual(prompt.strip_prefix("feat:add x"), "feat:add x")


class SpecTests(unittest.TestCase):
    def test_status_and_last_updated_lines_are_removed(self):
        text = "# Spec\n**Status:** Approved\n**Last Updated:** 2026-01-01\n\nBody **Status:** keeps"
        self.assertEqual(prompt.from_spec(text), "# Spec\n\nBody **Status:** keeps")

    def test_spec_prompt_is_stripped_and_used_instead_of_body(self):
        text = "\n# Spec\n**Status:** Approved\n\nText\n"
        self.assertEqual(prompt.draft("feat: x", "ignored body", text), "# Spec\n\nText")

    def test_empty_spec_falls_back_to_title_without_prefix(self):
        self.assertEqual(prompt.draft("feat: add x", "body", "**Status:** Approved\n"), "add x")


class DescriptionFromTests(unittest.TestCase):
    def test_title_then_blank_line_then_body(self):
        self.assertEqual(prompt.from_description("feat: T", "Keep"), "T\n\nKeep")


class StepTests(unittest.TestCase):
    # Step 1: HTML comments, across lines.
    def test_step1_comment_across_lines_is_removed(self):
        self.assertEqual(desc("Keep <!-- hidden\nacross lines -->this text."), "T\n\nKeep this text.")

    def test_step1_ledger_comment_is_removed(self):
        self.assertEqual(desc('Summary.\n<!-- sdd-ledger: {"group":"x"} -->\n'), "T\n\nSummary.")

    def test_step1_unclosed_comment_is_kept_with_the_text_after_it(self):
        self.assertEqual(desc("Keep <!-- open\nmore text"), "T\n\nKeep <!-- open\nmore text")

    # Step 2: fenced blocks.
    def test_step2_backtick_fence_is_removed(self):
        self.assertEqual(desc("Before\n```\nsrc/x.py\n```\nAfter"), "T\n\nBefore\nAfter")

    def test_step2_tilde_fence_is_removed(self):
        self.assertEqual(desc("Before\n~~~\ncode\n~~~\nAfter"), "T\n\nBefore\nAfter")

    def test_step2_fence_closes_only_on_the_same_fence(self):
        self.assertEqual(desc("```\n~~~\nstill code\n```\nAfter"), "T\n\nAfter")

    def test_step2_unclosed_fence_runs_to_the_end(self):
        self.assertEqual(desc("Keep\n```\ncode\nmore"), "T\n\nKeep")

    # Step 3: everything from the exact Verification line.
    def test_step3_verification_section_and_after_are_removed(self):
        self.assertEqual(desc("Intro\n## Verification\nRan tests.\n_Requested by x_"), "T\n\nIntro")

    def test_step3_only_the_exact_line_cuts(self):
        self.assertEqual(desc("## Verification notes\nkept"), "T\n\n## Verification notes\nkept")

    def test_step3_verification_line_with_trailing_spaces_cuts(self):
        self.assertEqual(desc("Intro\n## Verification   \nRan tests."), "T\n\nIntro")

    def test_step3_verification_line_with_trailing_tab_cuts(self):
        self.assertEqual(desc("Intro\n## Verification\t\nRan tests."), "T\n\nIntro")

    # Step 4: attribution, generated lines, bare URLs, table lines.
    def test_step4_requested_by_and_generated_lines_are_removed(self):
        self.assertEqual(desc("_Requested by a maintainer_\n🤖 Generated with [Tool](https://x.dev)\nKeep"),
                         "T\n\nKeep")

    def test_step4_bare_url_line_is_removed(self):
        self.assertEqual(desc("Keep\n  https://example.com/b  \nAlso"), "T\n\nKeep\nAlso")

    def test_step4_bare_http_url_line_is_removed(self):
        self.assertEqual(desc("Keep\nhttp://example.com/x\nAlso"), "T\n\nKeep\nAlso")

    def test_step4_bare_http_url_without_a_dot_is_removed(self):
        # Step 6 cannot catch this one (no dot), so only step 4 removes it.
        self.assertEqual(desc("Keep\nhttp://localhost/x\nAlso"), "T\n\nKeep\nAlso")

    def test_step4_table_lines_are_removed(self):
        self.assertEqual(desc("Keep\n| a | b |\n|---|---|\n  | c |  \nAlso"), "T\n\nKeep\nAlso")

    def test_step4_line_that_starts_but_does_not_end_with_pipe_is_kept(self):
        self.assertEqual(desc("| a | b"), "T\n\n| a | b")

    # Step 5: inline code spans on one line.
    def test_step5_code_span_is_removed_and_line_rebuilt(self):
        self.assertEqual(desc("Use `x = 1` to start."), "T\n\nUse to start.")

    def test_step5_unclosed_backtick_is_kept(self):
        self.assertEqual(desc("a ` b"), "T\n\na ` b")

    def test_step5_span_does_not_cross_lines(self):
        self.assertEqual(desc("Run `one\ntwo` now"), "T\n\nRun `one\ntwo` now")

    # Step 6: whitespace tokens that are a path or URL after stripping punctuation.
    def test_step6_path_wrapped_in_punctuation_is_removed(self):
        for token in ("[src/a.py]", "{x/y.z}", "<a/b.c>", "src/a.py;", "src/a.py:", "src/a.py!",
                      "src/a.py?", "'src/a.py'"):
            with self.subTest(token=token):
                self.assertEqual(desc(f"Keep {token} here"), "T\n\nKeep here")

    def test_step6_dot_held_only_by_a_wrapper_does_not_make_a_path(self):
        # Stripping both ends leaves "src/a" with no dot, so the token is kept as written.
        # Removing any wrapper from PUNCT would leave its dot in the core and remove the token.
        for wrapper in "[]{}<>;:!?'":
            token = f"{wrapper}.src/a{wrapper}"
            with self.subTest(wrapper=wrapper):
                self.assertEqual(desc(f"Keep {token} here"), f"T\n\nKeep {token} here")

    def test_step6_path_in_parentheses_with_comma_is_removed(self):
        self.assertEqual(desc("See (src/a.py), then go."), "T\n\nSee then go.")

    def test_step6_quoted_path_with_period_is_removed(self):
        self.assertEqual(desc('Open "lib/x.ts". Done'), "T\n\nOpen Done")

    def test_step6_url_token_is_removed(self):
        self.assertEqual(desc("Visit https://x.io/docs now"), "T\n\nVisit now")

    def test_step6_tokens_without_both_slash_and_dot_are_kept(self):
        self.assertEqual(desc("Compare and/or e.g. v1.2 now"), "T\n\nCompare and/or e.g. v1.2 now")

    def test_step6_line_without_removal_keeps_its_spacing(self):
        self.assertEqual(desc("Keep   this   spacing"), "T\n\nKeep   this   spacing")

    def test_step6_line_that_loses_a_token_is_rebuilt_with_single_spaces(self):
        self.assertEqual(desc("a   (src/x.py)   b"), "T\n\na b")

    # Step 7: blank-line runs collapse to one.
    def test_step7_blank_runs_collapse_to_one(self):
        self.assertEqual(desc("a\n\n\n\nb"), "T\n\na\n\nb")

    def test_step7_whitespace_only_lines_count_as_blank(self):
        self.assertEqual(desc("a\n  \n\t\nb"), "T\n\na\n\nb")


class OrderTests(unittest.TestCase):
    def test_path_inside_code_span_is_removed_with_the_span(self):
        # Step 5 before step 6: the span goes whole, so no stray backtick is left behind.
        self.assertEqual(desc("Run `ls src/a.py` now"), "T\n\nRun now")

    def test_verification_heading_inside_a_fence_does_not_cut(self):
        # Step 2 before step 3.
        self.assertEqual(desc("```\n| a | b |\n## Verification\n```\nKeep this"), "T\n\nKeep this")

    def test_comment_holding_a_verification_line_is_removed_first(self):
        # Step 1 before step 3.
        self.assertEqual(desc("Keep\n<!--\n## Verification\n-->\nAlso keep"), "T\n\nKeep\n\nAlso keep")

    def test_unclosed_fence_hides_a_later_table(self):
        self.assertEqual(desc("Keep\n```\n| a |\n| b |"), "T\n\nKeep")


class FallbackTests(unittest.TestCase):
    def test_empty_body_falls_back_to_title_without_prefix(self):
        self.assertEqual(prompt.draft("feat: add x", "", None), "add x")

    def test_none_body_falls_back_to_title_without_prefix(self):
        self.assertEqual(prompt.draft("feat: add x", None, None), "add x")

    def test_body_removed_entirely_falls_back_to_title_without_prefix(self):
        self.assertEqual(prompt.draft("feat: add x", "<!-- c -->\n## Verification\nx", None), "add x")

    def test_empty_title_without_prefix_falls_back_to_full_title(self):
        self.assertEqual(prompt.draft("feat: ", "", None), "feat:")


class RealisticBodyTests(unittest.TestCase):
    """The design scenario "Description prompt drops code and paths" with a body in this repo's PR shape."""

    TITLE = "feat(bench): draft task prompts from pull requests and specs (T2)"
    BODY = (
        "<!-- sdd-attribution: pr-by-agent -->\n"
        "_Requested by a maintainer in a session_\n"
        "\n"
        "## Summary\n"
        "\n"
        "Lets `sdd-bench retro` read merged pull requests offline.\n"
        "The collector keeps the prs file in src/retro.py and reads nothing else.\n"
        "Read the guide (docs/guide.md), then ship.\n"
        "\n"
        "```sh\n"
        "python3 -m unittest\n"
        "```\n"
        "\n"
        "- Reads the prs file\n"
        "- Keeps tables out of prompts\n"
        "\n"
        "| Field | Value |\n"
        "|---|---|\n"
        "| id | 42 |\n"
        "\n"
        "## Verification\n"
        "\n"
        "Ran the unit tests and the gate script.\n"
        '<!-- sdd-ledger: {"group":"sdd-standard"} -->\n'
        "\n"
        "🤖 Generated with [Claude Code](https://claude.com/claude-code)\n"
    )

    def test_prompt_is_title_and_remaining_prose_only(self):
        expected = (
            "draft task prompts from pull requests and specs (T2)\n"
            "\n"
            "## Summary\n"
            "\n"
            "Lets read merged pull requests offline.\n"
            "The collector keeps the prs file in and reads nothing else.\n"
            "Read the guide then ship.\n"
            "\n"
            "- Reads the prs file\n"
            "- Keeps tables out of prompts"
        )
        self.assertEqual(prompt.draft(self.TITLE, self.BODY, None), expected)

    def test_prompt_has_no_code_paths_tables_or_ledger(self):
        drafted = prompt.draft(self.TITLE, self.BODY, None)
        for leaked in ("src/", "docs/", "```", "|", "python3", "sdd-ledger", "sdd-attribution",
                       "Requested by", "Generated with", "Verification", "https://"):
            self.assertNotIn(leaked, drafted)


if __name__ == "__main__":
    unittest.main()
