"""`sdd-bench retro gates`: windows and numbers (AC-7), missing findings (AC-8), unreadable records and
inputs (AC-11), nothing to measure. Expected values are computed by hand from the fixture below."""
import unittest

from bench_gates_support import (GatesCase, body, cost, crow, found, line, lrow, pr, repo, signals,
                                 stage)


def two_repositories(case):
    one = [
        pr(1, "03-20", body([lrow("test"), lrow("qa")], cost(
            [crow("critique", 20, 1, found(x=2)), crow("qa", 10, 0, found())],
            active=100, waited=10, stops=1, harness="0.31.0"))),
        pr(2, "03-25", body([lrow("test", exit_code=1), lrow("qa", "skipped", reason="no UI")], cost(
            [crow("critique", 40, 3, found(p=2, x=1, o=1, g=1, a=1))],
            active=60, waited=0, stops=3, harness="0.31.0"))),
        pr(3, "03-05", body(cost_obj=cost([crow("critique", 30, 0, found())], active=30, waited=5))),
        pr(4, "03-28"),
        pr(5, "02-01", body([lrow("test", "failed", 1)], cost([crow("critique", 999)], active=999))),
    ]
    two = [
        pr(1, "03-18", body([lrow("test"), lrow("lint", "skipped", reason="profile fast")])),
        pr(2, "03-10", body(cost_obj=cost(
            [crow("critique", 90, 2), crow("spec", 5, 0, found(d=3))],
            active=200, waited=20, stops=0))),
    ]
    return case.prs_file(one, "a/one"), case.prs_file(two, "b/two")


class TwoRepositoryTests(GatesCase):
    def setUp(self):
        super().setUp()
        self.md, self.data = self.gates(*two_repositories(self))

    def test_schema_and_top_level_keys(self):
        self.assertEqual(self.data["schema"], "sdd-bench/gates@1")
        for key in ("window", "rolling", "signals", "later_fixes", "harness_versions", "notes"):
            self.assertIn(key, self.data)

    def test_coverage_per_repository_and_window(self):
        def numbers(window, name):
            row = repo(self.data, window, name)
            return [row[k] for k in ("merged_prs", "ship_runs", "ledger", "cost", "findings",
                                     "unreadable")]
        self.assertEqual(numbers("window", "a/one"), [3, 2, 2, 2, 2, 0])
        self.assertEqual(numbers("window", "b/two"), [1, 1, 1, 0, 0, 0])
        self.assertEqual(numbers("rolling", "a/one"), [4, 3, 2, 3, 3, 0])
        self.assertEqual(numbers("rolling", "b/two"), [2, 2, 1, 1, 1, 0])

    def test_totals(self):
        window, rolling = self.data["window"]["totals"], self.data["rolling"]["totals"]
        self.assertEqual(window["ship_runs"], 3)
        self.assertEqual(window["median_active_minutes"], 80.0)
        self.assertEqual(window["median_stops"], 2.0)
        self.assertEqual(window["median_waited_minutes"], 5.0)
        self.assertEqual(rolling["ship_runs"], 5)
        self.assertEqual(rolling["median_active_minutes"], 80.0)
        self.assertEqual(rolling["median_stops"], 1.0)  # the record without stops is left out
        self.assertEqual(rolling["median_waited_minutes"], 7.5)

    def test_cost_and_findings_in_both_windows(self):
        rolling = stage(self.data, "rolling", "critique")
        self.assertEqual(rolling["cost"], {"runs": 4, "median_minutes": 35.0, "median_fix_rounds": 1.5})
        self.assertEqual(rolling["findings"], {
            "runs": 3, "passes": 4, "runs_with_bug": 2, "bugs": 4, "fixed": 3, "open": 1,
            "test_gaps": 1, "doc_points": 0, "false_alarms": 1, "minutes": 90.0,
            "minutes_per_bug": 22.5})
        window = stage(self.data, "window", "critique")
        self.assertEqual(window["cost"], {"runs": 2, "median_minutes": 30.0, "median_fix_rounds": 2.0})
        self.assertEqual(window["findings"]["runs"], 2)
        self.assertEqual(window["findings"]["bugs"], 4)
        self.assertEqual(window["findings"]["minutes_per_bug"], 15.0)
        self.assertIsNone(stage(self.data, "rolling", "qa")["findings"]["minutes_per_bug"])
        self.assertEqual(stage(self.data, "rolling", "spec")["findings"]["doc_points"], 3)

    def test_ledger_counts_and_rows(self):
        test = stage(self.data, "window", "test")["ledger"]
        self.assertEqual([test[k] for k in ("listed", "ran", "skipped", "failed")], [3, 2, 0, 1])
        self.assertEqual(test["rows"], [{"repo": "a/one", "pr": 2, "status": "failed", "reason": None}])
        qa = stage(self.data, "window", "qa")["ledger"]
        self.assertEqual([qa[k] for k in ("listed", "ran", "skipped", "failed")], [2, 1, 1, 0])
        self.assertEqual(qa["rows"],
                         [{"repo": "a/one", "pr": 2, "status": "skipped", "reason": "no UI"}])

    def test_signals_of_the_fixture(self):
        self.assertEqual(signals(self.data, "test"), ["fix"])
        self.assertEqual(signals(self.data, "lint"), [])
        for name in ("critique", "qa", "explore", "review"):
            self.assertEqual(signals(self.data, name), ["watch"], name)
        self.assertEqual(signals(self.data, "spec"), ["read"])
        self.assertEqual(signals(self.data, "plan"), [])

    def test_harness_versions_and_notes(self):
        self.assertEqual(self.data["harness_versions"],
                         [{"version": "0.31.0", "runs": 2}, {"version": None, "runs": 2}])
        notes = " ".join(self.data["notes"])
        self.assertIn("last result", notes)
        self.assertIn("Observational", notes)

    def test_markdown_sections_in_order(self):
        headings = ["## Coverage", "## Totals", "## Stages, last 14 days", "## Stages, last 28 days",
                    "## Reasons, last 28 days", "## Signals", "## Later fixes", "## Notes"]
        positions = [self.md.index(h) for h in headings]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("skipped: no UI (1)", self.md)
        self.assertIn("22.5", self.md)


def section(md, heading):
    """The lines under one "## " heading, up to the next one."""
    lines = md.splitlines()
    start = lines.index(heading) + 1
    end = next((n for n in range(start, len(lines)) if lines[n].startswith("## ")), len(lines))
    return [text for text in lines[start:end] if text]


LEDGER_HEADER = "| Stage | Ran | Skipped | Failed |"
COST_HEADER = ("| Stage | Median minutes | Median fix rounds | Runs with findings | Passes | "
               "Runs with a bug | Bugs | Test gaps | Document points | False alarms | Minutes per bug |")
REASONS = "## Reasons, last 28 days"


class MarkdownStageTests(GatesCase):
    def test_each_window_has_a_ledger_table_and_a_cost_table(self):
        md, _ = self.gates(*two_repositories(self))
        for days in (14, 28):
            lines = section(md, f"## Stages, last {days} days")
            ledger, costs = lines.index(LEDGER_HEADER), lines.index(COST_HEADER)
            ledger_rows = [text.split(" | ")[0] for text in lines[ledger + 2:costs]]
            cost_rows = [text.split(" | ")[0] for text in lines[costs + 2:]]
            self.assertEqual(ledger_rows, ["| test", "| lint", "| qa"])
            self.assertEqual(cost_rows,
                             ["| spec", "| critique", "| qa"] if days == 28 else ["| critique", "| qa"])
        self.assertIn("| test | 2 | 0 | 1 |", section(md, "## Stages, last 14 days"))
        self.assertIn("| critique | 30.0 | 2.0 | 2 | 3 | 2 | 4 | 1 | 0 | 1 | 15.0 |",
                      section(md, "## Stages, last 14 days"))

    def test_no_cost_or_findings_is_one_line(self):
        md, _ = self.gates(self.prs_file([pr(1, text=body([lrow("test")]))]))
        lines = section(md, "## Stages, last 14 days")
        self.assertNotIn(COST_HEADER, lines)
        self.assertEqual(lines[-1], "No stages with cost or findings.")

    def test_no_ledger_results_is_one_line(self):
        md, _ = self.gates(self.prs_file([pr(1, text=body(cost_obj=cost([crow("plan", 5)])))]))
        lines = section(md, "## Stages, last 14 days")
        self.assertNotIn(LEDGER_HEADER, lines)
        self.assertEqual(lines[0], "No ledger results.")


class MarkdownReasonTests(GatesCase):
    def reasons(self, rows):
        md, data = self.gates(self.prs_file(
            [pr(n + 1, text=body([row])) for n, row in enumerate(rows)]))
        return md, section(md, REASONS), data

    def test_the_three_most_common_reasons_of_a_stage_then_how_many_more(self):
        counts = {"a": 1, "b": 4, "c": 3, "d": 2, "e": 1}
        rows = [lrow("qa", "skipped", reason=reason) for reason, n in counts.items()
                for _ in range(n)]
        md, lines, data = self.reasons(rows)
        self.assertEqual(lines, ["- qa", "  - skipped: b (4)", "  - skipped: c (3)",
                                 "  - skipped: d (2)", "  - and 2 more reasons in the `--json` report"])
        self.assertEqual(md.count("skipped: b (4)"), 1)  # the rolling window only
        self.assertEqual(len(stage(data, "rolling", "qa")["ledger"]["rows"]), 11)

    def test_one_more_reason_is_singular_and_three_have_no_more_line(self):
        _, lines, _ = self.reasons([lrow("qa", "skipped", reason=r) for r in "abcd"])
        self.assertEqual(lines[-1], "  - and 1 more reason in the `--json` report")
        _, lines, _ = self.reasons([lrow("qa", "skipped", reason=r) for r in "abc"])
        self.assertEqual(len(lines), 4)

    def test_a_long_reason_is_cut_to_120_characters(self):
        exact, long = "e" * 120, "l" * 121
        _, lines, data = self.reasons([lrow("lint", "skipped", reason=exact),
                                       lrow("qa", "failed", 1, reason=long)])
        self.assertIn(f"  - skipped: {exact} (1)", lines)
        self.assertIn(f"  - failed: {'l' * 117}... (1)", lines)
        self.assertEqual(stage(data, "rolling", "qa")["ledger"]["rows"][0]["reason"], long)

    def test_no_skips_or_failures(self):
        _, lines, _ = self.reasons([lrow("test")])
        self.assertEqual(lines, ["None."])


class WindowBoundaryTests(GatesCase):
    def test_start_of_each_window_is_inside_and_a_second_before_is_not(self):
        text = body([lrow("test")])
        path = self.prs_file([
            pr(1, merged_at="2026-03-16T12:00:00Z", text=text),
            pr(2, merged_at="2026-03-16T11:59:59Z", text=text),
            pr(3, merged_at="2026-03-02T12:00:00Z", text=text),
            pr(4, merged_at="2026-03-02T11:59:59Z", text=text)])
        _, data = self.gates(path)
        self.assertEqual(data["window"]["totals"]["ship_runs"], 1)
        self.assertEqual(data["rolling"]["totals"]["ship_runs"], 3)

    def test_window_options(self):
        path = self.prs_file([pr(1, "03-05", body([lrow("test")]))])
        md, data = self.gates(path, "--window", "26", "--rolling", "26")
        self.assertEqual(data["window"]["totals"]["ship_runs"], 1)
        self.assertIn("## Stages, last 26 days", md)

    def test_late_since_names_the_repository_and_date(self):
        path = self.prs_file([pr(1)], "a/one", since="2026-03-10T00:00:00Z")
        md, data = self.gates(path)
        note = [n for n in data["notes"] if "2026-03-10T00:00:00Z" in n]
        self.assertEqual(len(note), 1)
        self.assertIn("a/one", note[0])
        self.assertIn(note[0], md)

    def test_default_out_path(self):
        result = self.run_cli("gates", self.prs_file([pr(1)]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.dir / "bench-results" / "gates.md").is_file())


class MissingFindingsTests(GatesCase):
    def test_a_record_without_findings_is_left_out_not_zero(self):
        old = {"s": "critique", "m": 100, "r": 0, "k": None}  # a 0.30.0 row has no "f"
        path = self.prs_file([
            pr(1, text=body(cost_obj=cost([crow("critique", 10, 0, found(x=1))]))),
            pr(2, text=body(cost_obj=cost([crow("critique", 20, 0, found())]))),
            pr(3, text=body(cost_obj=cost([old])))])
        _, data = self.gates(path)
        row = stage(data, "rolling", "critique")
        self.assertEqual(row["cost"]["runs"], 3)
        self.assertEqual(row["findings"]["runs"], 2)
        self.assertEqual(row["findings"]["minutes"], 30.0)

    def test_no_findings_at_all_is_null(self):
        path = self.prs_file([pr(1, text=body(cost_obj=cost([crow("critique", 10)])))])
        md, data = self.gates(path)
        findings = stage(data, "rolling", "critique")["findings"]
        self.assertEqual(findings["runs"], 0)
        self.assertIsNone(findings["bugs"])
        self.assertIsNone(findings["passes"])

    def test_unknown_stage_names_are_ignored(self):
        path = self.prs_file([pr(1, text=body(
            [lrow("test"), lrow("shiny-new")], cost([crow("shiny-new", 1, 0, found(x=1))])))])
        _, data = self.gates(path)
        self.assertNotIn("shiny-new", [row["stage"] for row in data["rolling"]["stages"]])
        self.assertEqual(data["rolling"]["totals"]["ship_runs"], 1)


class BadRecordTests(GatesCase):
    def test_one_undecodable_cost_line_is_counted_and_the_rest_reported(self):
        path = self.prs_file([
            pr(1, text="<!-- sdd-cost:v1:!!!notbase64 -->"),
            pr(2, text=body([lrow("test")], cost([])))])
        md, data = self.gates(path)
        row = repo(data, "rolling", "o/r")
        self.assertEqual([row["merged_prs"], row["ship_runs"], row["unreadable"]], [2, 1, 1])

    def test_wrongly_typed_records_are_unreadable_never_a_crash(self):
        good = crow("qa", 1, 0, found())
        bad_costs = [
            cost([dict(good, m="5")]),
            cost([dict(good, m=float("inf"))]),
            cost([dict(good, m=10 ** 400)]),
            cost([dict(good, r=1.5)]),
            cost([dict(good, s=["qa"])]),
            cost([dict(good, f=dict(found(), x=-1))]),
            cost([dict(good, f=dict(found(), x=True))]),
            cost([dict(good, f=[1])]),
            cost([dict(good, f=dict(found(), c="abc"))]),
            cost("none"),
            dict(cost([]), active=None),
            dict(cost([]), stops="2"),
            dict(cost([]), harness=3),
            dict(cost([]), v=2),
            [1],
        ]
        bad_ledgers = [
            [dict(lrow("test"), t="bogus")],
            [dict(lrow("test"), s=5)],
            [dict(lrow("test"), x="1")],
            [dict(lrow("test"), r=["a"])],
            [dict(lrow("test"), t=["ran"])],
        ]
        texts = [line("cost", obj) for obj in bad_costs]
        texts += [body(ledger=rows) for rows in bad_ledgers]
        path = self.prs_file([pr(n + 1, text=text) for n, text in enumerate(texts)])
        _, data = self.gates(path)
        row = repo(data, "rolling", "o/r")
        self.assertEqual([row["ship_runs"], row["unreadable"]], [0, len(texts)])

    def test_unreadable_ledger_with_a_readable_cost_line_is_a_ship_run(self):
        text = "<!-- sdd-ledger:v1:??? -->\n" + line("cost", cost([]))
        _, data = self.gates(self.prs_file([pr(1, text=text)]))
        row = repo(data, "rolling", "o/r")
        self.assertEqual([row["ship_runs"], row["ledger"], row["cost"], row["unreadable"]],
                         [1, 0, 1, 1])

    def test_titles_and_reasons_do_not_break_tables(self):
        path = self.prs_file([pr(1, text=body([lrow("qa", "skipped", reason="a | b\nc")]))])
        md, _ = self.gates(path)
        self.assertIn(r"skipped: a \| b c (1)", md)


class BadInputTests(GatesCase):
    def expect_error(self, *args, contains):
        out = self.dir / "gates.md"
        result = self.run_cli("gates", *args, "--out", out)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn(contains, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(out.exists())

    def test_unreadable_file(self):
        self.expect_error(self.dir / "missing.json", contains="cannot be read")

    def test_clone_that_is_no_work_tree(self):
        plain = self.dir / "plain"
        plain.mkdir()
        self.expect_error(self.prs_file([]), "--clone", f"o/r={plain}", contains="not a git work tree")

    def test_two_files_for_one_repository(self):
        self.expect_error(self.prs_file([], name="x.json"), self.prs_file([], name="y.json"),
                          contains="o/r")

    def test_clone_for_a_repository_in_no_file(self):
        self.expect_error(self.prs_file([]), "--clone", f"z/z={self.dir}", contains="z/z")

    def test_clone_value_without_a_path(self):
        self.expect_error(self.prs_file([]), "--clone", "o/r", contains="owner/name=path")

    def test_window_above_rolling(self):
        self.expect_error(self.prs_file([]), "--window", "29", contains="--window")


class NothingToMeasureTests(GatesCase):
    def test_only_prs_without_records(self):
        md, data = self.gates(self.prs_file([pr(1), pr(2)]))
        self.assertIn("No ship runs", md)
        self.assertEqual(data["signals"], [])
        self.assertEqual(data["rolling"]["totals"]["ship_runs"], 0)
        self.assertEqual(data["rolling"]["stages"], [])
        self.assertEqual(repo(data, "rolling", "o/r")["merged_prs"], 2)


if __name__ == "__main__":
    unittest.main()
