"""The signals of `sdd-bench retro gates` at each threshold and one step below it (AC-10)."""
import unittest

from bench_gates_support import GatesCase, body, cost, crow, found, lrow, pr, signals


class SignalCase(GatesCase):
    def judged(self, stage_name, runs, bug_runs=0, minutes=100, bugs=None, extra_args=(),
               false_alarms=0):
        """`runs` ship runs with findings for `stage_name`; the first `bug_runs` have one bug (or the
        counts in `bugs`); every run costs `minutes` (a list gives one value per run)."""
        each = minutes if isinstance(minutes, list) else [minutes] * runs
        counts = bugs or [1] * bug_runs + [0] * (runs - bug_runs)
        prs = [pr(n + 1, text=body(cost_obj=cost([crow(
            stage_name, each[n], 0, found(x=counts[n], a=false_alarms if n == 0 else 0))])))
            for n in range(runs)]
        _, data = self.gates(self.prs_file(prs), *extra_args)
        return signals(data, stage_name)

    def ledger(self, rows_per_run, name="lint"):
        prs = [pr(n + 1, text=body([row])) for n, row in enumerate(rows_per_run)]
        _, data = self.gates(self.prs_file(prs))
        return signals(data, name)


def skips(count, total, reason="tool missing"):
    return ([lrow("lint", "skipped", reason=reason)] * count) + [lrow("lint")] * (total - count)


class JudgedTests(SignalCase):
    def test_min_runs_minus_one_is_watch(self):
        self.assertEqual(self.judged("critique", 19, 19, minutes=1), ["watch"])

    def test_at_min_runs_it_is_judged(self):
        self.assertEqual(self.judged("critique", 20, 0), ["cut"])

    def test_min_runs_option(self):
        self.assertEqual(self.judged("critique", 19, 0, extra_args=("--min-runs", "19")), ["cut"])

    def test_half_of_the_runs_is_keep(self):
        self.assertEqual(self.judged("qa", 20, 10), ["keep"])

    def test_below_half_is_scale(self):
        self.assertEqual(self.judged("qa", 20, 9), ["scale"])

    def test_thirty_minutes_per_bug_is_keep(self):
        self.assertEqual(self.judged("explore", 20, minutes=3, bugs=[2] + [0] * 19), ["keep"])

    def test_above_thirty_minutes_per_bug_is_not_keep(self):
        self.assertEqual(self.judged("explore", 20, minutes=[4] + [3] * 19, bugs=[2] + [0] * 19),
                         ["cut"])

    def test_one_cheap_bug_in_twenty_runs_is_keep_only(self):
        self.assertEqual(self.judged("critique", 20, 1, minutes=1), ["keep"])

    def test_ten_percent_is_scale(self):
        self.assertEqual(self.judged("critique", 20, 2), ["scale"])

    def test_below_ten_percent_is_cut(self):
        self.assertEqual(self.judged("critique", 20, 1), ["cut"])

    def test_review_is_never_cut(self):
        self.assertEqual(self.judged("review", 20, 0), ["scale"])

    def test_open_bugs_count(self):
        prs = [pr(n + 1, text=body(cost_obj=cost([crow(
            "qa", 100, 0, found(o=1 if n < 10 else 0))]))) for n in range(20)]
        _, data = self.gates(self.prs_file(prs))
        self.assertEqual(signals(data, "qa"), ["keep"])

    def test_three_false_alarms_outnumbering_bugs_add_fix(self):
        self.assertEqual(self.judged("qa", 20, 2, false_alarms=3), ["fix", "scale"])

    def test_false_alarms_equal_to_bugs_do_not(self):
        self.assertEqual(self.judged("qa", 20, 3, false_alarms=3), ["scale"])

    def test_two_false_alarms_do_not(self):
        self.assertEqual(self.judged("qa", 20, 0, false_alarms=2), ["cut"])

    def test_signal_carries_its_numbers(self):
        prs = [pr(n + 1, text=body(cost_obj=cost([crow(
            "qa", 3, 0, found(x=1 if n < 4 else 0))]))) for n in range(20)]
        md, data = self.gates(self.prs_file(prs))
        row = [s for s in data["signals"] if s["stage"] == "qa"][0]
        self.assertEqual(row["numbers"]["runs"], 20)
        self.assertEqual(row["numbers"]["runs_with_bug"], 4)
        self.assertEqual(row["numbers"]["bugs"], 4)
        self.assertEqual(row["numbers"]["minutes_per_bug"], 15.0)
        self.assertIn("4 of 20 runs with a bug", md)


class MechanicalTests(SignalCase):
    def test_one_failed_status_is_fix(self):
        self.assertEqual(self.ledger([lrow("lint"), lrow("lint", "failed", 1)]), ["fix"])

    def test_ran_with_a_nonzero_exit_is_fix(self):
        self.assertEqual(self.ledger([lrow("lint", exit_code=2)]), ["fix"])

    def test_passing_stage_gets_nothing(self):
        self.assertEqual(self.ledger([lrow("lint")] * 30), [])

    def test_three_skips_in_a_quarter_of_the_runs_is_fix(self):
        self.assertEqual(self.ledger(skips(3, 12)), ["fix"])

    def test_three_skips_below_a_quarter_is_nothing(self):
        self.assertEqual(self.ledger(skips(3, 13)), [])

    def test_two_skips_are_nothing(self):
        self.assertEqual(self.ledger(skips(2, 2)), [])

    def test_skips_without_a_reason_count(self):
        self.assertEqual(self.ledger(skips(3, 3, None)), ["fix"])

    def test_legitimate_reasons_do_not_count(self):
        for reason in ("profile fast", "effort light: off", "LINT_CMD not set"):
            self.assertEqual(self.ledger(skips(3, 3, reason)), [], reason)

    def test_unset_and_not_configured_do_not_count_in_any_case(self):
        for reason in ("LINT_CMD unset", "LINT_CMD is Not Configured", "lint_cmd NOT SET",
                       "Unset: LINT_CMD"):
            self.assertEqual(self.ledger(skips(3, 3, reason)), [], reason)

    def test_a_suite_left_to_ci_does_not_count(self):
        self.assertEqual(self.ledger(skips(3, 3, "CI decides: machine overloaded; ran tests/a here")), [])

    def test_judged_stage_can_be_fix_and_watch(self):
        self.assertEqual(self.ledger([lrow("qa", "failed", 1)], "qa"), ["fix", "watch"])

    def test_failure_outside_the_rolling_window_is_not_a_signal(self):
        path = self.prs_file([pr(1, "02-01", body([lrow("lint", "failed", 1)])),
                              pr(2, text=body([lrow("lint")]))])
        _, data = self.gates(path)
        self.assertEqual(signals(data, "lint"), [])


class DocumentTests(SignalCase):
    def test_document_stage_with_findings_is_read(self):
        path = self.prs_file([pr(1, text=body(cost_obj=cost([crow("plan", 5, 0, found(d=2))])))])
        _, data = self.gates(path)
        self.assertEqual(signals(data, "plan"), ["read"])

    def test_document_stage_without_findings_gets_nothing(self):
        path = self.prs_file([pr(1, text=body(cost_obj=cost([crow("plan", 5)])))])
        _, data = self.gates(path)
        self.assertEqual(signals(data, "plan"), [])


if __name__ == "__main__":
    unittest.main()
