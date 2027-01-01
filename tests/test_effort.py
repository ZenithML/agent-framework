"""effort.py: levels, resolution, round caps, the time limit and the Cost section."""
import base64
import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
        self.marks = None  # None: signs of work all the time
        self.addCleanup(setattr, effort, "work_times", effort.work_times)
        effort.work_times = lambda since, folder: (
            [since + 600 * n for n in range(1, int((self.clock - since) // 600) + 1)] if self.marks is None else self.marks)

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
            ([P, "strict"], None, None),
            ([P, "fast", E, "thorough"], None, None),
            ([P, "standard", E, "light"], None, None),
            ([P, "standard"], {"effort": "thorough"}, ("thorough", "standard")),
            ([P, "fast"], {"effort": "thorough"}, ("light", "fast")),
            ([], {"effort": "thorough"}, ("thorough", "standard")),
            ([], {"effort": "auto"}, ("standard", "standard")),
            ([K, "light"], None, ("light", "fast")),
            ([K, "light"], {"effort": "thorough"}, ("thorough", "standard")),
            ([K, "light", E, "thorough"], None, ("thorough", "standard")),
            ([], {"effort": "max"}, None),
            ([], {"effort": ["light"]}, None),
            ([], {"profile": "strict"}, ("standard", "standard")),
            ([K, "light"], {"profile": "standard"}, ("light", "fast")),
            ([K, "thorough"], {"profile": "fast"}, ("thorough", "standard")),
        ]:
            with self.subTest(args=args, pipeline=pipeline):
                self.config.unlink(missing_ok=True)
                self.check(args, pipeline, want)

    def test_a_strict_run_left_by_an_older_version_can_be_read(self):
        self.check(["--effort", "thorough"], None, ("thorough", "standard"))
        state = json.loads(self.state.read_text(encoding="utf-8"))
        state.update(profile="strict", rounds={"mutation-gate": 1, "boundary-gate:2": 1})
        self.state.write_text(json.dumps(state), encoding="utf-8")
        for command in ("show", "render"):
            with self.subTest(command=command):
                self.assertEqual(self.run_cli(command)[0], 0)

    def test_a_profile_setting_from_an_older_version_is_named_once(self):
        for old, level in (("fast", "light"), ("strict", "thorough")):
            out = self.check([], {"profile": old}, ("standard", "standard"))
            self.assertIn(f"NOTE: pipeline.profile is no longer read; set pipeline.effort to {level} to keep {old}", out)
            self.assertNotIn("NOTE", self.check([], {"profile": old, "effort": level}, (level, "fast" if level == "light" else "standard")))
        self.assertNotIn("NOTE", self.check([], {"profile": "standard"}, ("standard", "standard")))

    def test_broken_config_is_a_setup_problem(self):
        self.config.write_text("{")
        self.assertEqual(self.start()[0], 2)

class RiskCase(EffortCase):
    """A scratch repository: main has one commit, the run works on feat/a."""

    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.dir)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "T")
        (self.dir / ".gitignore").write_text(".review/\nconfig.json\nignored/\n")
        self.commit("old.txt", 1)
        self.git("checkout", "-q", "-b", "feat/a")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.dir, check=True, capture_output=True, text=True).stdout

    def write(self, name, lines):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"line {i}\n" for i in range(lines)))

    def commit(self, name, lines):
        self.write(name, lines)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", name)

    def configure(self, sensitive=("src/auth/**",), pipeline=None, **more):
        self.config.write_text(json.dumps({"pipeline": pipeline or {}, "review": {"sensitivePaths": sensitive},
                                           **more}))

    def fit(self, *args):
        return self.run_cli("fit", "--config", self.config, *args)


class SensitiveStartTests(RiskCase):
    def test_a_sensitive_file_raises_a_level_no_flag_set(self):
        path = ["--paths", "README.md", "src/auth/a.ts"]
        for args, pipeline, want in [
            (["--pick", "light"], {}, ("thorough", "standard")),
            ([], {}, ("thorough", "standard")),
            ([], {"effort": "light"}, ("thorough", "standard")),
        ]:
            with self.subTest(args=args, pipeline=pipeline):
                self.configure(pipeline=pipeline)
                code, out = self.start("--new", *args, *path)
                self.assertEqual((code, self.level()), (0, want))
                self.assertIn("src/auth/a.ts matches review.sensitivePaths src/auth/**", out)

    def test_a_flag_stays_and_the_output_names_the_file(self):
        self.configure()
        for flag, want in [(["--effort", "light"], ("light", "fast")), (["--profile", "fast"], ("light", "fast")),
                           (["--effort", "standard"], ("standard", "standard"))]:
            code, out = self.start("--new", *flag, "--paths", "src/auth/a.ts")
            self.assertEqual((code, self.level()), (0, want))
            self.assertEqual(len([x for x in out.splitlines() if x.startswith("NOTE:")]), 1)
            self.assertIn("src/auth/a.ts", out)

    def test_other_files_and_no_setting_change_nothing(self):
        self.configure()
        self.start("--pick", "light", "--paths", "src/authors.ts")
        self.assertEqual(self.level(), ("light", "fast"))
        self.configure(sensitive=[])
        self.start("--new", "--pick", "light", "--paths", "src/auth/a.ts")
        self.assertEqual(self.level(), ("light", "fast"))

    def test_without_a_list_the_built_in_one_is_used(self):
        self.config.unlink(missing_ok=True)
        out = self.start("--pick", "light", "--paths", "src/auth/a.ts")[1]
        self.assertEqual(self.level(), ("thorough", "standard"))
        self.assertIn("matches the built-in list **/auth/**", out)
        for path in ("docs/auth.md", "src/auth.test.ts", "tests/auth/a.py", ".github/workflows/ci.yml", "src/authors.ts"):
            self.start("--new", "--pick", "light", "--paths", path)
            self.assertEqual(self.level(), ("light", "fast"), path)

    def test_how_a_path_is_written_does_not_matter(self):
        self.configure(sensitive=["src/auth/**", "**/secrets.*", "Dockerfile"])
        for path in ("./src/auth/a.ts", "src/x/../auth/a.ts", str(Path.cwd() / "src/auth/a.ts"), "src/auth", "src/auth/",
                     "secrets.json", "a/secrets.json", "deploy/Dockerfile"):
            with self.subTest(path=path):
                self.start("--new", "--pick", "light", "--paths", path)
                self.assertEqual(self.level(), ("thorough", "standard"))

    def test_bad_risk_settings_are_refused(self):
        self.start("--pick", "light")
        for sensitive, pipeline, key in [("src/**", {}, "review.sensitivePaths"), ([1], {}, "review.sensitivePaths"),
                                         ([], {"lightMaxLines": 0}, "pipeline.lightMaxLines"),
                                         ([], {"lightMaxLines": True}, "pipeline.lightMaxLines"),
                                         ([], {"lightMaxLines": "200"}, "pipeline.lightMaxLines")]:
            with self.subTest(sensitive=sensitive, pipeline=pipeline):
                self.configure(sensitive=sensitive, pipeline=pipeline)
                before = self.state.read_text()
                self.assertEqual(self.fit()[0], 2)
                self.assertIn(key, self.err)
                self.assertEqual(self.start("--new", "--paths", "a")[0], 2)
                self.assertIn(key, self.err)
                self.assertEqual(self.state.read_text(), before)


class FitTests(RiskCase):
    def light(self, **config):
        self.configure(**config)
        self.start("--pick", "light")

    def test_the_size_limit_is_200_changed_lines(self):
        self.light()
        self.commit("a.txt", 200)
        self.assertEqual(self.fit(), (0, "FITS light: 200 changed lines\n"))
        self.commit("b.txt", 1)
        code, out = self.fit()
        self.assertEqual(code, 4)
        self.assertRegex(out, r"\ARAISE to standard: 201 changed lines.*200.*\n\Z")

    def test_the_limit_is_a_setting_and_only_light_has_one(self):
        self.light(pipeline={"lightMaxLines": 10})
        self.commit("a.txt", 11)
        self.assertEqual(self.fit()[0], 4)
        self.start("--new", "--pick", "standard")
        self.assertEqual(self.fit()[0], 0)

    def test_uncommitted_and_new_files_count_and_ignored_ones_do_not(self):
        self.light()
        self.write("old.txt", 101)
        self.write("new.txt", 100)
        self.write("ignored/big.txt", 999)
        (self.dir / "bin.dat").write_bytes(b"\0\n" * 500)
        self.assertEqual(self.fit()[1], "FITS light: 200 changed lines\n")
        self.write("new.txt", 101)
        self.assertEqual(self.fit()[0], 4)

    def test_a_moved_file_counts_only_its_edits(self):
        self.git("checkout", "-q", "main")
        self.commit("long.txt", 150)
        self.git("checkout", "-q", "-B", "feat/a")
        self.light()
        self.git("mv", "long.txt", "moved.txt")
        (self.dir / "moved.txt").write_text((self.dir / "moved.txt").read_text() + "more\n")
        self.assertEqual(self.fit()[1], "FITS light: 1 changed lines\n")

    def test_keep_covers_nothing_the_user_was_not_shown(self):
        self.light(sensitive=["src/auth/**", "db/**"])
        self.write("src/auth/a.ts", 300)
        self.write("db/1.sql", 1)
        for out in (self.fit()[1], self.fit("--keep")[1]):
            for shown in ("src/auth/a.ts", "db/1.sql", "301 changed lines"):
                self.assertIn(shown, out)
        self.assertEqual(self.fit()[0], 0)

    def test_a_change_keeps_what_the_user_chose_to_keep(self):
        self.light()
        self.commit("a.txt", 201)
        self.fit("--keep")
        self.start("--change", "--pick", "light")
        self.assertEqual(self.fit()[0], 0)

    def test_the_remote_branch_wins_over_a_stale_local_one(self):
        self.commit("merged.txt", 300)
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.commit("mine.txt", 5)
        self.light()
        self.assertEqual(self.fit()[1], "FITS light: 5 changed lines\n")

    def test_an_odd_file_name_is_printed_on_one_line_as_plain_text(self):
        self.light()
        folder = self.dir / "src/auth"
        folder.mkdir(parents=True)
        for name in (b"a\nb.ts", b"caf\xe9.ts"):
            with open(os.path.join(os.fsencode(folder), name), "wb"):
                pass
        code, out = self.fit()
        self.assertEqual((code, out.count("\n")), (4, 1))
        out.encode("utf-8")
        self.assertIn("a\\nb.ts", out)
        self.assertIn("caf\\udce9.ts", out)
        self.fit("--keep")
        self.assertEqual(self.fit()[0], 0)

    def test_works_from_a_subfolder(self):
        self.light()
        self.write("src/auth/a.ts", 3)
        os.chdir(self.dir / "src")
        self.assertIn("src/auth/a.ts", self.fit()[1])

    def test_a_sensitive_file_raises_to_thorough_and_wins_over_size(self):
        self.light()
        self.write("src/auth/new.ts", 300)
        code, out = self.fit()
        self.assertEqual(code, 4)
        self.assertTrue(out.startswith("RAISE to thorough: src/auth/new.ts matches"), out)
        self.start("--new", "--pick", "standard")
        self.assertEqual(self.fit()[0], 4)
        self.start("--new", "--pick", "thorough")
        self.assertEqual(self.fit()[0], 0)

    def test_a_deleted_or_moved_sensitive_file_counts(self):
        self.git("checkout", "-q", "main")
        self.commit("src/auth/a.ts", 5)
        self.git("checkout", "-q", "-B", "feat/a")
        self.light()
        self.git("mv", "src/auth/a.ts", "a.ts")
        self.assertEqual(self.fit()[0], 4)

    def test_a_flag_is_the_users_choice(self):
        self.configure()
        self.start("--effort", "light")
        self.write("src/auth/a.ts", 300)
        code, out = self.fit()
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("NOTE:"), out)
        self.assertIn("src/auth/a.ts", out)
        self.assertEqual(self.fit("--raise")[0], 0)
        self.assertEqual(self.level(), ("light", "fast"))

    def test_raise_keeps_what_was_used_and_a_granted_limit(self):
        self.light()
        self.run_cli("stage", "implement")
        self.wait(30)
        self.run_cli("found", "--stage", "review", "--none")
        self.run_cli("spend", "review")
        self.run_cli("extend", "--minutes", 200)
        self.commit("a.txt", 201)
        code, out = self.fit("--raise")
        self.assertEqual(code, 0)
        self.assertIn("[Ship] Effort: standard, profile standard (raised): 201 changed lines", out)
        s = json.loads(self.state.read_text())
        self.assertEqual((s["minutes"], s["active"], s["rounds"], s["stage"]),
                         (260, 1800, {"review": 1}, "implement"))
        self.assertIn("review", s["found"])
        self.assertEqual(self.fit()[0], 0)
        self.write("src/auth/a.ts", 1)
        self.assertEqual(self.fit()[0], 4)

    def test_raise_gives_the_higher_limit_and_does_nothing_when_it_fits(self):
        self.light()
        self.assertEqual(self.fit("--raise")[1], "FITS light: 0 changed lines\n")
        self.assertEqual(self.level(), ("light", "fast"))
        self.commit("a.txt", 201)
        self.fit("--raise")
        self.assertEqual(json.loads(self.state.read_text())["minutes"], 180)

    def test_keep_covers_only_what_held(self):
        self.light()
        self.commit("a.txt", 201)
        self.assertEqual(self.fit("--keep")[0], 0)
        self.assertEqual(self.level(), ("light", "fast"))
        self.commit("b.txt", 50)
        self.assertEqual(self.fit()[0], 0)
        self.write("src/auth/a.ts", 1)
        self.assertEqual(self.fit()[0], 4)
        self.assertEqual(self.fit("--keep")[0], 0)
        self.assertEqual(self.fit()[0], 0)
        self.write("src/auth/b.ts", 1)
        code, out = self.fit()
        self.assertEqual(code, 4)
        self.assertIn("src/auth/b.ts", out)

    def test_keep_of_a_sensitive_file_does_not_cover_a_later_size(self):
        self.light()
        self.write("src/auth/a.ts", 1)
        self.fit("--keep")
        self.commit("a.txt", 201)
        self.assertIn("RAISE to standard", self.fit()[1])

    def test_a_run_from_before_this_version_still_loads(self):
        self.light()
        s = json.loads(self.state.read_text())
        s.pop("kept", None)
        self.state.write_text(json.dumps(s))
        self.assertEqual(self.fit()[0], 0)

    def test_the_branch_it_merges_into(self):
        self.git("branch", "develop", "main")
        self.git("checkout", "-q", "develop")
        self.commit("others.txt", 500)
        self.git("checkout", "-q", "-B", "feat/a")
        self.commit("mine.txt", 5)
        self.light(branching={"mainBranch": "main", "devBranch": "develop"})
        self.assertEqual(self.fit()[1], "FITS light: 5 changed lines\n")
        self.assertEqual(self.fit("--base", "main")[0], 4)

    def test_no_base_to_compare_with(self):
        self.light(branching={"mainBranch": "trunk"})
        self.assertEqual(self.fit()[0], 2)
        self.assertIn("--base", self.err)
        self.git("checkout", "-q", "--orphan", "other")
        self.git("commit", "-q", "-m", "other")
        self.assertEqual(self.fit("--base", "main")[0], 2)
        self.assertIn("--base", self.err)
        self.assertEqual(self.fit("--base", "--output=x")[0], 2)

    def test_needs_an_open_run(self):
        self.configure()
        self.assertEqual(self.fit()[0], 2)


class ChangeTests(EffortCase):
    def test_a_change_without_a_flag_does_not_lower(self):
        self.start("--pick", "thorough", "--reason", "risky")
        for args in (["--pick", "light", "--reason", "small"], []):
            self.assertIn("(picked): risky\n", self.start("--change", *args)[1])
            self.assertEqual(self.level(), ("thorough", "standard"))
        self.assertNotIn("NOTE:", self.start("--change", "--pick", "standard")[1])

    def test_a_flag_that_lowers_says_so(self):
        self.start("--pick", "thorough")
        out = self.start("--change", "--effort", "light")[1]
        self.assertEqual(self.level(), ("light", "fast"))
        self.assertIn("NOTE: lowered from thorough to light", out)

    def test_a_change_keeps_granted_time_unless_it_lowers(self):
        self.start("--pick", "light")
        self.run_cli("extend", "--minutes", 200)
        self.start("--change", "--pick", "standard")
        self.assertEqual(json.loads(self.state.read_text())["minutes"], 260)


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
        self.assertIn("**Cost:**", self.run_cli("render")[1])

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
        self.assertIn("**Cost:** `standard` effort, 36 of 180 minutes used, 120,000 tokens reported.", out)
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
        self.assertIn("with 3 tasks or fewer, run this once", critique)
        qa = runbook.split("## Stage 4: QA", 1)[1].split("## Stage 4b", 1)[0]
        self.assertIn("spawn one tester with every QA scenario", qa)
        explore = runbook.split("## Stage 4b", 1)[1].split("## Stage 4c", 1)[0]
        self.assertIn("at `standard` on only when the change affects a UI or a command", explore)
        self.assertIn("effort.py start --effort", self.read("skills/productionize/SKILL.md"))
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


class SilenceTests(EffortCase):
    """A long time without a sign of work is not work (a session that slept overnight)."""

    def after(self, minutes, marks=()):
        self.start("--effort", "standard")
        self.run_cli("stage", "explore")
        begin = self.clock
        self.marks = [begin + m * 60 for m in marks]
        self.wait(minutes)
        self.run_cli("resume")
        return json.loads(self.state.read_text())

    def test_only_the_first_hour_of_a_silence_counts(self):
        s = self.after(460)
        self.assertEqual((s["active"], s["idle"], s["stages"]["explore"]["seconds"]), (3600, 400 * 60, 3600))

    def test_an_hour_or_less_counts_in_full(self):
        s = self.after(60)
        self.assertEqual((s["active"], s["idle"]), (3600, 0))

    def test_commits_and_ledger_entries_are_signs_of_work(self):
        s = self.after(150, marks=(50, 100))
        self.assertEqual((s["active"], s["idle"]), (150 * 60, 0))

    def test_a_silence_beside_a_sign_of_work(self):
        s = self.after(200, marks=(20,))
        self.assertEqual((s["active"], s["idle"]), (80 * 60, 120 * 60))

    def test_it_is_shown_and_does_not_use_up_the_limit(self):
        self.after(460)
        code, _ = self.run_cli("stage", "review")
        self.assertEqual(code, 0)
        out = self.run_cli("render")[1]
        self.assertIn("60 of 180 minutes used, plus 400 with no sign of work (not counted)", out)
        payload = json.loads(base64.b64decode(re.search(r"sdd-cost:v1:(\S+)", out).group(1)))
        self.assertEqual(payload["idle"], 400)

    def test_a_pause_stays_waiting_time(self):
        self.start("--effort", "standard")
        self.run_cli("pause")
        self.marks = []
        self.wait(300)
        self.run_cli("resume")
        s = json.loads(self.state.read_text())
        self.assertEqual((s["waited"], s["idle"]), (300 * 60, 0))

    def test_a_state_from_before_loads(self):
        self.start("--effort", "standard")
        s = json.loads(self.state.read_text())
        del s["idle"]
        self.state.write_text(json.dumps(s))
        self.assertEqual(self.run_cli("stage", "spec")[0], 0)


class WorkTimesTests(unittest.TestCase):
    def test_reads_own_commits_and_the_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args, at="2027-01-01T00:00:00Z"):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=tmp, check=True,
                               capture_output=True, env={**os.environ, "GIT_COMMITTER_DATE": at, "GIT_AUTHOR_DATE": at})
            git("init", "-q", "-b", "main")
            git("commit", "-q", "--allow-empty", "-m", "a")
            git("switch", "-q", "-c", "work")
            git("commit", "-q", "--allow-empty", "-m", "b", at="2027-01-01T01:00:00Z")
            git("switch", "-q", "main")
            git("commit", "-q", "--allow-empty", "-m", "someone else", at="2027-01-01T02:00:00Z")
            git("switch", "-q", "work")
            git("merge", "-q", "--no-ff", "-m", "m", "main", at="2027-01-01T03:00:00Z")
            folder = Path(tmp, ".review")
            folder.mkdir()
            (folder / "ledger.json").write_text(json.dumps({"version": 1, "entries": [
                {"created": "2027-01-01T04:00:00Z"}, {"created": "no date"}, {}, 3]}))
            midnight = 1798761600
            old = os.getcwd()
            os.chdir(tmp)
            try:
                found = effort.work_times(midnight + 60, folder)
                (folder / "ledger.json").write_text("{")
                broken = effort.work_times(midnight + 60, folder)
                real = effort.subprocess.run  # log.showSignature puts text and numbers of its own in the log
                with mock.patch.object(effort.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
                        a, 0, "gpg: Signature made 1 Jan 2027\n" + real(*a, **k).stdout)):
                    signed = effort.work_times(midnight + 60, folder)
            finally:
                os.chdir(old)
        self.assertEqual(sorted((t - midnight) / 3600 for t in found), [1, 3, 4])
        self.assertEqual(sorted((t - midnight) / 3600 for t in broken), [1, 3])
        self.assertEqual(sorted(signed), sorted(broken))


if __name__ == "__main__":
    unittest.main()
