"""effort.py: levels, resolution, round caps, the time limit and the Cost section."""
import base64
import contextlib
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/sdd"
spec = importlib.util.spec_from_file_location("effort", PLUGIN / "scripts/effort.py")
effort = importlib.util.module_from_spec(spec)
spec.loader.exec_module(effort)


class EffortCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.state = self.dir / ".review/effort.json"
        self.config = self.dir / "config.json"
        self.clock = 1_000_000.0
        real = effort.now
        effort.now = lambda: self.clock
        self.branch = "feat/a"
        self.addCleanup(setattr, effort, "branch", effort.branch)
        effort.branch = lambda: self.branch
        self.addCleanup(setattr, effort, "now", real)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = effort.main(["--state", str(self.state), *map(str, args)])
            except SystemExit as exc:
                code = exc.code
        self.err = err.getvalue()
        return code, out.getvalue()

    def start(self, *args, pipeline=None):
        if pipeline is not None:
            self.config.write_text(json.dumps({"pipeline": pipeline}))
        return self.run_cli("start", "--config", self.config, *args)

    def level(self):
        s = json.loads(self.state.read_text())
        return s["effort"], s["profile"]

    def wait(self, minutes):
        self.clock += minutes * 60


class ResolveTests(EffortCase):
    def check(self, args, pipeline, want):
        self.state.unlink(missing_ok=True)
        code, out = self.start(*args, pipeline=pipeline)
        if want is None:
            self.assertEqual(code, 2, (args, pipeline))
            self.assertFalse(self.state.exists())
        else:
            self.assertEqual((code, self.level()), (0, want), (args, pipeline))
        return out

    def test_every_rule(self):
        E, P, K = "--effort", "--profile", "--pick"
        for args, pipeline, want in [
            ([], None, ("standard", "standard")),
            ([E, "light"], None, ("light", "fast")),
            ([E, "standard"], None, ("standard", "standard")),
            ([E, "thorough"], None, ("thorough", "standard")),
            ([P, "fast"], None, ("light", "fast")),
            ([P, "standard"], None, ("standard", "standard")),
            ([P, "strict"], None, ("thorough", "strict")),
            ([P, "strict", E, "standard"], None, ("standard", "strict")),
            ([P, "strict", E, "light"], None, None),
            ([P, "fast", E, "thorough"], None, None),
            ([P, "standard", E, "light"], None, None),
            ([P, "standard"], {"effort": "thorough"}, ("thorough", "standard")),
            ([P, "fast"], {"effort": "thorough"}, ("light", "fast")),
            ([], {"effort": "thorough"}, ("thorough", "standard")),
            ([], {"effort": "auto"}, ("standard", "standard")),
            ([], {"profile": "fast"}, ("light", "fast")),
            ([], {"profile": "strict"}, ("thorough", "strict")),
            ([E, "standard"], {"profile": "strict"}, ("standard", "strict")),
            ([E, "light"], {"profile": "strict"}, None),
            ([], {"effort": "light", "profile": "strict"}, None),
            ([P, "fast"], {"profile": "strict"}, ("light", "fast")),
            ([E, "light"], {"profile": "standard"}, ("light", "fast")),
            ([K, "light"], None, ("light", "fast")),
            ([K, "thorough"], {"profile": "fast"}, ("light", "fast")),
            ([K, "light"], {"profile": "standard"}, ("standard", "standard")),
            ([K, "standard"], {"profile": "strict"}, ("thorough", "strict")),
            ([K, "light"], {"effort": "thorough"}, ("thorough", "standard")),
            ([K, "light", E, "thorough"], None, ("thorough", "standard")),
            ([], {"effort": "max"}, None),
            ([], {"effort": ["light"]}, None),
            ([], {"profile": "slow"}, None),
        ]:
            with self.subTest(args=args, pipeline=pipeline):
                self.config.unlink(missing_ok=True)
                self.check(args, pipeline, want)

    def test_a_raised_pick_says_so_and_keeps_the_reason(self):
        out = self.check(["--pick", "light", "--reason", "one file"], {"profile": "standard"},
                         ("standard", "standard"))
        self.assertIn("(picked): one file; changed from light by pipeline.profile standard", out)

    def test_broken_config_is_a_setup_problem(self):
        self.config.write_text("{")
        self.assertEqual(self.start()[0], 2)

    def test_strict_keeps_its_controls_at_standard_effort(self):
        self.start("--profile", "strict", "--effort", "standard")
        s = json.loads(self.run_cli("show")[1])
        self.assertEqual((s["critique_scope"], s["second_opinion"], s["minutes"]), ("per task", True, 180))


class BudgetTests(EffortCase):
    def test_minutes_per_level(self):
        for name, minutes in [("light", 60), ("standard", 180), ("thorough", 360)]:
            self.start("--effort", name, "--new")
            self.assertEqual(json.loads(self.run_cli("show")[1])["minutes"], minutes)

    def test_caps_count_per_task(self):
        self.start()
        self.assertEqual([self.run_cli("spend", "spec-critic")[0] for _ in range(3)], [0, 1, 1])
        self.assertEqual([self.run_cli("spend", "qa", "--key", 1)[0] for _ in range(3)], [0, 0, 1])
        self.assertEqual(self.run_cli("spend", "qa", "--key", 2)[0], 0)
        self.start("--effort", "thorough", "--new")
        self.assertEqual([self.run_cli("spend", "review")[0] for _ in range(2)], [0, 1])

    def test_time_limit_stops_rounds_without_counting_them(self):
        self.start()
        self.wait(179)
        self.assertEqual(self.run_cli("stage", "qa")[0], 0)
        self.wait(1)
        self.assertEqual(self.run_cli("spend", "qa")[0], 3)
        self.assertEqual(self.run_cli("stage", "review")[0], 3)
        self.assertEqual(json.loads(self.state.read_text())["stage"], "review")
        self.assertEqual(self.run_cli("extend", "--minutes", 60)[0], 0)
        self.assertIn("round 1 of 2", self.run_cli("spend", "qa")[1])

    def test_waiting_is_free(self):
        self.start()
        self.run_cli("stage", "spec")
        self.wait(10)
        self.run_cli("pause")
        self.wait(600)
        self.run_cli("resume")
        self.wait(5)
        code, out = self.run_cli("stage", "plan")
        self.assertEqual((code, out), (0, "plan: 15 of 180 minutes used\n"))
        self.assertIn("plus 600 waiting for the user", self.run_cli("render")[1])

    def test_clock_moving_backwards_removes_nothing(self):
        self.start()
        self.wait(10)
        self.run_cli("stage", "spec")
        self.wait(-500)
        self.assertIn("10 of 180", self.run_cli("stage", "plan")[1])
        self.wait(5)
        self.assertIn("15 of 180", self.run_cli("stage", "implement")[1])

    def test_an_open_run_is_not_reset_by_accident(self):
        self.start()
        self.run_cli("spend", "spec-critic")
        before = self.state.read_text()
        self.assertEqual(self.start()[0], 2)
        self.assertEqual(self.state.read_text(), before)
        self.run_cli("finish")
        self.assertEqual(self.run_cli("spend", "qa")[0], 2)
        self.assertEqual(self.start()[0], 0)

    def test_bad_values_and_broken_state(self):
        self.assertEqual(self.run_cli("spend", "qa")[0], 2)
        self.start()
        for bad in [("extend", "--minutes", "-5"), ("tokens", "0"), ("tokens", "x"), ("tokens", "5")]:
            self.assertEqual(self.run_cli(*bad)[0], 2, bad)
        good = json.loads(self.state.read_text())
        for broken in ["{", "[]", "{}", json.dumps({**good, "stages": {"spec": 1}}),
                       json.dumps({**good, "effort": []}), json.dumps({**good, "source": None}),
                       json.dumps({k: v for k, v in good.items() if k != "branch"}), json.dumps({**good, "active": "1"})]:
            self.state.write_text(broken)
            for cmd in (["spend", "qa"], ["render"], ["show"]):
                self.assertEqual(self.run_cli(*cmd)[0], 2, broken)
                self.assertIn("effort.json", self.err)

    def test_a_key_works_only_for_per_task_loops(self):
        self.start()
        for loop in effort.LOOP_STAGE:
            want = 0 if loop in effort.PER_TASK else 2
            self.assertEqual(self.run_cli("spend", loop, "--key", 1)[0], want, loop)
        self.assertEqual(self.run_cli("spend", "qa", "--key", "task-1")[0], 2)

    def test_extending_a_run_far_past_its_limit_gives_the_agreed_time(self):
        self.start()
        self.wait(600)
        self.run_cli("extend", "--minutes", 60)
        self.assertEqual(self.run_cli("spend", "qa")[0], 0)
        self.wait(60)
        self.assertEqual(self.run_cli("spend", "qa")[0], 3)

    def test_changing_the_level_keeps_what_was_used(self):
        self.assertEqual(self.start("--change", "--effort", "light")[0], 2)
        self.start()
        self.run_cli("stage", "review")
        self.run_cli("spend", "review")
        self.wait(170)
        self.assertEqual(self.start("--change", "--effort", "thorough")[0], 0)
        self.assertEqual(self.run_cli("spend", "review")[0], 1)
        self.assertIn("170 of 360", self.run_cli("render")[1])

    def test_no_round_while_paused(self):
        self.start()
        self.run_cli("pause")
        self.assertEqual(self.run_cli("spend", "qa")[0], 2)
        self.run_cli("resume")
        self.assertEqual(self.run_cli("spend", "qa")[0], 0)

    def test_state_is_ignored_by_git(self):
        self.start()
        self.assertEqual((self.dir / ".review/.gitignore").read_text(), "*\n")


class RenderTests(EffortCase):
    def test_nothing_recorded_prints_nothing(self):
        self.assertEqual(self.run_cli("render"), (0, ""))

    def test_another_branch_gets_no_cost(self):
        self.start()
        self.branch = "feat/b"
        self.assertEqual(self.run_cli("render"), (0, ""))
        self.run_cli("stage", "spec")
        self.assertIn("### Cost", self.run_cli("render")[1])

    def test_cost_table_and_payload(self):
        self.start()
        self.run_cli("stage", "implement")
        self.wait(30)
        self.run_cli("tokens", 120000)
        self.run_cli("stage", "qa")
        self.run_cli("spend", "qa", "--key", 1)
        self.run_cli("spend", "qa", "--key", 2)
        self.wait(6)
        saved = self.state.read_text()
        code, out = self.run_cli("render")
        self.assertEqual((code, self.state.read_text()), (0, saved))
        self.assertIn("Effort `standard`, profile `standard`: 36 of 180 minutes used.", out)
        self.assertIn("| implement | 30.0 | 0 | 120,000 |", out)
        self.assertIn("| qa | 6.0 | 2 | not reported |", out)
        payload = json.loads(base64.b64decode(re.search(r"<!-- sdd-cost:v1:(\S+) -->", out)[1]))
        self.assertEqual(payload["stages"][1], {"s": "qa", "m": 6.0, "r": 2, "k": None, "f": None})
        self.run_cli("finish")
        self.wait(90)
        self.assertIn("36 of 180", self.run_cli("render")[1])


class WiringTests(unittest.TestCase):
    def read(self, rel):
        return " ".join((PLUGIN / rel).read_text().split())

    def test_schema(self):
        prop = json.loads((PLUGIN / "config/config.schema.json").read_text())[
            "properties"]["pipeline"]["properties"]["effort"]
        self.assertEqual((prop["enum"], prop["default"]), (["auto", *effort.LEVELS], "auto"))

    def test_runbook_names_every_loop_and_every_exit(self):
        runbook = self.read("standards/ship-runbook.md")
        section = runbook.split("## Effort", 1)[1].split("## Stage 0", 1)[0]
        for loop in effort.LOOP_STAGE:
            self.assertIn(f"`{loop}`", section)
        for level in effort.LEVELS.values():
            self.assertIn(str(level["minutes"]), section)
        for command in ("start", "stage", "spend", "pause", "resume", "extend", "tokens", "finish"):
            self.assertIn(f"effort.py {command}", section)

    def test_standard_effort_batches_critique_and_limits_explore(self):
        level = effort.LEVELS["standard"]
        self.assertIn("up to 3 tasks", level["critique_scope"])
        self.assertIn("UI or a command", level["explore"])
        runbook = self.read("standards/ship-runbook.md")
        critique = runbook.split("## Code Critique", 1)[1].split("## Stage 4: QA", 1)[0]
        self.assertIn("with 3 tasks or fewer (never under `strict`), run this once", critique)
        qa = runbook.split("## Stage 4: QA", 1)[1].split("## Stage 4b", 1)[0]
        self.assertIn("spawn one tester with every QA scenario", qa)
        explore = runbook.split("## Stage 4b", 1)[1].split("## Stage 4c", 1)[0]
        self.assertIn("at `standard` on only when the change affects a UI or a command", explore)
        self.assertIn("effort.py start --profile", self.read("skills/productionize/SKILL.md"))
        self.assertIn("effort.py spend pre-pr", self.read("skills/create-pr/SKILL.md"))

    def test_runbook_says_when_to_record_findings(self):
        runbook = self.read("standards/ship-runbook.md")
        section = runbook.split("## Effort", 1)[1].split("## Stage 0", 1)[0]
        findings = section.split("**Findings.**", 1)[1].split("**Time.**", 1)[0]
        self.assertIn("effort.py found", findings)
        self.assertIn("--none", findings)
        self.assertIn("one call per pass", findings)
        self.assertIn("never leave it out", findings)
        self.assertIn("`--fix`", findings)
        self.assertIn("effort.py found", self.read("standards/ship-runbook.md"))
        self.assertIn("effort.py found", effort.__doc__)

    def test_ship_offers_the_flag_and_pr_shows_the_cost(self):
        self.assertIn("[--effort light|standard|thorough]", self.read("skills/ship/SKILL.md"))
        for rel in ("agents/publisher.md", "skills/create-pr/SKILL.md"):
            self.assertIn("effort.py render", self.read(rel), rel)


class FoundCase(EffortCase):
    def setUp(self):
        super().setUp()
        self.commits = {"a1b2c3d": "a1b2c3d" + "e" * 33, "b2c3d4e": "b2c3d4e" + "f" * 33}
        real = effort.commit_sha
        self.addCleanup(setattr, effort, "commit_sha", real)
        effort.commit_sha = lambda ref: self.commits.get(ref)

    def found(self, *args):
        return self.run_cli("found", *args)

    def saved(self):
        return json.loads(self.state.read_text())


class FoundTests(FoundCase):
    def test_passes_add_up_and_a_fix_names_its_commit(self):
        self.start()
        self.run_cli("stage", "critique")
        self.assertEqual(self.found("--fixed", 2, "--fix", "a1b2c3d", "--test-gaps", 1)[0], 0)
        self.assertEqual(self.found("--none")[0], 0)
        entry = self.saved()["found"]["critique"]
        self.assertEqual((entry["passes"], entry["fixed"], entry["test_gaps"]), (2, 2, 1))
        self.assertEqual(entry["fixes"], [self.commits["a1b2c3d"]])

    def test_open_bugs_need_no_commit_and_a_second_pass_adds_to_the_first(self):
        self.start()
        self.run_cli("stage", "qa")
        self.assertEqual(self.found("--open", 1)[0], 0)
        self.assertEqual(self.found("--fixed", 2, "--fix", "a1b2c3d", "--fix", "b2c3d4e")[0], 0)
        self.assertEqual(self.found("--fixed", 1, "--fix", "a1b2c3d")[0], 0)
        entry = self.saved()["found"]["qa"]
        self.assertEqual((entry["passes"], entry["open"], entry["fixed"]), (3, 1, 3))
        self.assertEqual(entry["fixes"], [self.commits["a1b2c3d"], self.commits["b2c3d4e"]])

    def test_fixed_needs_a_commit_that_exists(self):
        self.start()
        self.run_cli("stage", "critique")
        before = self.state.read_text()
        for args in [("--fixed", 1), ("--fixed", 1, "--fix", "0000000"), ("--fix", "a1b2c3d"),
                     ("--fixed", 0, "--fix", "a1b2c3d")]:
            with self.subTest(args=args):
                self.assertEqual(self.found(*args)[0], 2)
                self.assertEqual(self.state.read_text(), before)

    def test_empty_and_contradictory_calls_are_refused(self):
        self.start()
        self.run_cli("stage", "critique")
        before = self.state.read_text()
        for args in [(), ("--fixed", 0), ("--none", "--open", 1), ("--none", "--fixed", 1, "--fix", "a1b2c3d"),
                     ("--open", -1), ("--stage", "implement", "--none")]:
            with self.subTest(args=args):
                self.assertEqual(self.found(*args)[0], 2)
                self.assertEqual(self.state.read_text(), before)
        self.assertEqual(self.found("--none")[0], 0)
        self.assertEqual(self.saved()["found"]["critique"]["passes"], 1)

    def test_a_stage_must_be_open_or_named(self):
        self.start()
        self.assertEqual(self.found("--none")[0], 2)
        self.assertEqual(self.found("--stage", "explore", "--none")[0], 0)

    def test_pauses_count_stops_and_pausing_a_paused_run_adds_none(self):
        self.start()
        self.run_cli("pause")
        self.assertEqual(self.saved()["stops"], 1)
        self.run_cli("pause")
        self.run_cli("resume")
        self.run_cli("pause")
        self.assertEqual(self.saved()["stops"], 2)

    def test_a_level_change_keeps_findings_and_stops(self):
        self.start()
        self.run_cli("stage", "critique")
        self.found("--fixed", 1, "--fix", "a1b2c3d")
        for cmd in ("pause", "resume", "pause", "resume"):
            self.run_cli(cmd)
        self.assertEqual(self.start("--change", "--effort", "thorough")[0], 0)
        state = self.saved()
        self.assertEqual((state["stops"], state["found"]["critique"]["fixed"]), (2, 1))

    def test_a_state_from_0_30_0_still_works(self):
        self.start()
        self.run_cli("stage", "critique")
        old = self.saved()
        del old["stops"], old["found"]
        self.state.write_text(json.dumps(old))
        self.assertEqual(self.run_cli("stage", "qa")[0], 0)
        self.assertEqual(self.run_cli("show")[0], 0)
        code, out = self.run_cli("render")
        self.assertEqual(code, 0)
        self.assertIn("| critique | 0.0 | 0 | not reported | not recorded |", out)
        self.assertEqual(self.start("--change", "--effort", "thorough")[0], 0)

    def test_a_bad_found_or_stops_value_is_refused(self):
        self.start()
        good = self.saved()
        counts = {"passes": 1, "fixed": 0, "open": 0, "test_gaps": 0, "doc_points": 0, "false_alarms": 0}
        for bad in [{"stops": -1}, {"stops": "2"}, {"found": []}, {"found": {"implement": {**counts, "fixes": []}}},
                    {"found": {"critique": {**counts, "fixes": "a1b2c3d"}}}]:
            with self.subTest(bad=bad):
                self.state.write_text(json.dumps({**good, **bad}))
                self.assertEqual(self.run_cli("show")[0], 2)


class FoundCostTests(FoundCase):
    def test_the_cost_table_and_payload_show_what_each_stage_found(self):
        self.start()
        self.run_cli("stage", "implement")
        self.wait(30)
        self.run_cli("tokens", 120000)
        self.run_cli("stage", "critique")
        self.found("--fixed", 2, "--fix", "a1b2c3d", "--test-gaps", 1)
        self.found("--none")
        self.run_cli("stage", "qa")
        self.wait(6)
        self.found("--stage", "explore", "--none")
        self.run_cli("finish")
        code, out = self.run_cli("render")
        self.assertEqual(code, 0)
        self.assertIn("| Stage | Minutes | Fix rounds | Tokens | Found |", out)
        self.assertIn("| implement | 30.0 | 0 | 120,000 | - |", out)
        self.assertIn("| critique | 0.0 | 0 | not reported | 2 fixed, 1 test gap (2 passes) |", out)
        self.assertIn("| qa | 6.0 | 0 | not reported | not recorded |", out)
        self.assertIn("| explore | 0.0 | 0 | not reported | nothing (1 pass) |", out)
        payload = json.loads(base64.b64decode(re.search(r"<!-- sdd-cost:v1:(\S+) -->", out)[1]))
        rows = {row["s"]: row for row in payload["stages"]}
        self.assertEqual(rows["critique"]["f"], {"p": 2, "x": 2, "o": 0, "g": 1, "d": 0, "a": 0, "c": ["a1b2c3d"]})
        self.assertEqual(rows["explore"]["f"]["p"], 1)
        self.assertIsNone(rows["implement"]["f"])
        self.assertIsNone(rows["qa"]["f"])
        self.assertEqual(payload["stops"], 0)
        self.assertEqual(payload["harness"], json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())["version"])


class FoundCountKeyTests(FoundCase):
    def test_open_doc_points_and_false_alarms_each_keep_their_own_key(self):
        self.start()
        self.run_cli("stage", "spec")
        code, out = self.found("--open", 2, "--doc-points", 3, "--false-alarms", 4)
        self.assertEqual(code, 0)
        self.assertEqual(out, "spec: 2 open, 3 doc points, 4 false alarms (1 pass)\n")
        self.run_cli("finish")
        out = self.run_cli("render")[1]
        self.assertIn("| 2 open, 3 doc points, 4 false alarms (1 pass) |", out)
        payload = json.loads(base64.b64decode(re.search(r"<!-- sdd-cost:v1:(\S+) -->", out)[1]))
        rows = {row["s"]: row for row in payload["stages"]}
        self.assertEqual(rows["spec"]["f"], {"p": 1, "x": 0, "o": 2, "g": 0, "d": 3, "a": 4, "c": []})


class HarnessVersionTests(EffortCase):
    def test_flat_install_then_plugin_then_nothing(self):
        flat = self.dir / "flat/.claude"
        (flat / "scripts").mkdir(parents=True)
        (flat / "sdd").mkdir()
        (flat / "sdd/.harness-version").write_text("0.30.0\n")
        (flat / ".claude-plugin").mkdir()
        (flat / ".claude-plugin/plugin.json").write_text(json.dumps({"version": "9.9.9"}))
        plugin = self.dir / "plugin"
        (plugin / "scripts").mkdir(parents=True)
        (plugin / ".claude-plugin").mkdir()
        (plugin / ".claude-plugin/plugin.json").write_text(json.dumps({"version": "0.31.0"}))
        bare = self.dir / "bare"
        (bare / "scripts").mkdir(parents=True)
        self.assertEqual(effort.harness_version(flat / "scripts"), "0.30.0")
        self.assertEqual(effort.harness_version(plugin / "scripts"), "0.31.0")
        self.assertIsNone(effort.harness_version(bare / "scripts"))
        (bare / ".claude-plugin").mkdir()
        (bare / ".claude-plugin/plugin.json").write_text("{")
        self.assertIsNone(effort.harness_version(bare / "scripts"))


if __name__ == "__main__":
    unittest.main()
