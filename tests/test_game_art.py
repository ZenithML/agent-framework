"""Guard the rename of the render plugin to game-art (docs/specs/game-art, Architecture 1, 4 and 5).

(a) The marketplace lists game-art, maps the old name, and the plugin manifest agrees with its listing.
(b) No live document, skill, standard or script names the old invocation `/render:` or the old
    path `plugins/render/`. A line that names the former name (it says "former" or "renames") is allowed.
(c) The sdd config holds no art settings (`render`, `commands.shoot`), and no game-art file reads the sdd
    config or tells the sdd skills what to do.
(d) scripts/dev.sh takes both the new flag and the alias.

The installer's migration of an installed render plugin is in tests/install-paths.sh.

(e) The director script, game_art.py (Architecture 2, the failure matrix and the test scenarios). Its
    upstream tools are fakes on a temporary PATH that record their arguments and environment; a local
    git repository stands in for the pinned skill sets. No test needs the network.
"""
import contextlib
import datetime
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKETPLACE = ROOT / ".claude-plugin/marketplace.json"
GAME_ART = ROOT / "plugins/game-art"
SDD = ROOT / "plugins/sdd"
SCHEMA = SDD / "config/config.schema.json"

OLD_INVOCATION = re.compile(r"/(?:render|studio):[a-z<]")
OLD_PATH = re.compile(r"plugins/(?:render|studio)/")
FORMER = re.compile(r"former|formerly|renames", re.IGNORECASE)
LIVE_DIRS = {"docs", "plugins", "scripts", ".claude-plugin", ".github"}
LIVE_FILES = {"README.md", "CONTRIBUTING.md"}
LIVE_SUFFIXES = (".md", ".sh", ".py", ".json", ".yml", ".yaml", ".toml")
NOT_LIVE = ("docs/specs/", "docs/research/")


def version_tuple(text):
    return tuple(int(part) for part in text.split("."))


def tracked_live_files():
    """Tracked text files a consumer or a contributor reads as current guidance."""
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True,
                            text=True, check=True).stdout.splitlines()
    for rel in listed:
        if rel.startswith(NOT_LIVE) or not rel.endswith(LIVE_SUFFIXES):
            continue
        if rel in LIVE_FILES or rel.split("/")[0] in LIVE_DIRS:
            yield rel


class MarketplaceTests(unittest.TestCase):
    def setUp(self):
        self.market = json.loads(MARKETPLACE.read_text(encoding="utf-8"))
        self.entries = {p["name"]: p for p in self.market["plugins"]}

    def test_renames_map_render_to_game_art(self):
        self.assertEqual(self.market.get("renames", {}).get("render"), "game-art")

    def test_game_art_is_listed_and_render_is_not(self):
        self.assertIn("game-art", self.entries)
        self.assertEqual(self.entries["game-art"]["source"], "./plugins/game-art")
        self.assertNotIn("render", self.entries)

    def test_game_art_manifest_agrees_with_its_listing(self):
        manifest = json.loads((GAME_ART / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "game-art")
        self.assertEqual(manifest["version"], "0.9.0")
        self.assertEqual(self.entries["game-art"]["version"], manifest["version"])

    def test_sdd_is_0_36_0_everywhere(self):
        sdd = json.loads((SDD / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(version_tuple(sdd["version"]), (0, 36, 0))
        self.assertEqual(self.market["version"], sdd["version"])
        self.assertEqual(self.entries["sdd"]["version"], sdd["version"])


class NoOldNameTests(unittest.TestCase):
    def test_no_live_file_names_the_old_invocation_or_path(self):
        hits = []
        for rel in tracked_live_files():
            text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
            for number, line in enumerate(text.splitlines(), 1):
                if (OLD_INVOCATION.search(line) or OLD_PATH.search(line)) and not FORMER.search(line):
                    hits.append(f"{rel}:{number}: {line.strip()[:120]}")
        self.assertEqual(hits, [], "\n".join(hits[:20]))

    def test_game_art_skills_are_invoked_under_game_art(self):
        names = sorted(p.parent.name for p in (GAME_ART / "skills").glob("*/SKILL.md"))
        self.assertEqual(names, ["art-review", "dcg", "director", "draw-2d", "frames", "game-art-init", "level", "model-3d",
                                 "pixel-character", "scene-look", "trap", "tune"])
        init = (GAME_ART / "skills/game-art-init/SKILL.md").read_text(encoding="utf-8")
        self.assertRegex(init, r"(?m)^name: game-art-init$")
        self.assertIn("/game-art:frames", (GAME_ART / "skills/frames/SKILL.md").read_text(encoding="utf-8"))


class ConfigKeyTests(unittest.TestCase):
    def setUp(self):
        self.schema = json.loads(SCHEMA.read_text(encoding="utf-8"))

    def test_the_sdd_config_has_no_art_settings(self):
        self.assertNotIn("render", self.schema["properties"])
        self.assertNotIn("shoot", self.schema["properties"]["commands"]["properties"])
        for path in sorted(SCHEMA.parent.glob("config.example*.json")):
            config = json.loads(path.read_text(encoding="utf-8"))
            self.assertNotIn("render", config, path.name)
            self.assertNotIn("shoot", config.get("commands", {}), path.name)

    def test_game_art_does_not_read_the_sdd_config_or_name_its_skills(self):
        for path in sorted(GAME_ART.rglob("*.md")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn(".claude/sdd", text, path)
            self.assertNotIn("/sdd:", text, path)

    def test_screenshot_settings_live_in_the_look_standard(self):
        for skill in ("frames", "game-art-init"):
            text = (GAME_ART / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("docs/standards/art-direction/design.md", text)
            self.assertIn("## Screenshots", text)


class DevScriptTests(unittest.TestCase):
    def test_dev_takes_the_game_art_flag_and_the_old_alias(self):
        with tempfile.TemporaryDirectory() as fake_dir:
            fake = Path(fake_dir) / "claude"
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n', encoding="utf-8")
            fake.chmod(0o755)
            env = dict(os.environ, PATH=f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}")
            for flag in ("--with-game-art", "--with-render"):
                run = subprocess.run(["bash", str(ROOT / "scripts/dev.sh"), flag], env=env,
                                     capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn(f"{ROOT}/plugins/game-art", run.stdout.splitlines(), flag)


SCRIPT = GAME_ART / "skills/director/scripts/game_art.py"
ART = GAME_ART / "standards/art.md"
MAC_BLENDER = "/Applications/Blender.app/Contents/MacOS/Blender"
BASE = ("https://raw.githubusercontent.com/gamedev-skills/awesome-gamedev-agent-skills/"
        "2edd54a2af7234030770e862b155057df79988be/skills/disciplines/create-game-assets/scripts")
SPRITE = ["--from", "git+https://github.com/aldegad/sprite-gen@927b393b3a105346d21c9feff90345974e3d4d62",
          "sprite-gen"]

# One program plays every upstream tool: it records the call and answers as the FAKE_* variables say.
FAKE = """
import json, os, sys, time
name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({"prog": name, "argv": args, "env": dict(os.environ)}) + "\\n")
if os.environ.get("FAKE_HANG") == name:
    time.sleep(30)
if name == "claude":
    print(os.environ.get("FAKE_CLAUDE", '{"loggedIn": true, "authMethod": "claude.ai"}'))
elif name == "node" and args == ["--version"]:
    print(os.environ.get("FAKE_NODE", "v22.24.0"))
    sys.exit(0)
elif args == ["--version"]:
    print(os.environ.get("FAKE_BLENDER", "Blender 5.2.0") if name.lower() == "blender" else name + " 0.9.0")
elif name == "agy":
    sys.exit(int(os.environ.get("FAKE_AGY", "0")))
if name == "node":
    print(os.environ.get("FAKE_REPORT", "upstream report: 0 problems"))
    if os.environ.get("FAKE_PAGE") and args[0].endswith("blockout.mjs"):
        os.makedirs(args[2])
        with open(os.path.join(args[2], "index.html"), "w", encoding="utf-8") as page:
            page.write(os.environ["FAKE_PAGE"])
code = int(os.environ.get("FAKE_EXIT", "0"))
if code:
    print(name + ": upstream says no", file=sys.stderr)
sys.exit(code)
"""


def load_game_art():
    spec = importlib.util.spec_from_file_location("game_art_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ScriptCase(unittest.TestCase):
    """A temporary folder with a PATH that holds only the fakes a test asks for."""

    TOOLS = ("uvx", "uv", "agy", "claude")

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.log = self.tmp / "calls.jsonl"
        self.env = {"PATH": str(self.bin), "HOME": str(self.tmp), "FAKE_LOG": str(self.log),
                    "XDG_CACHE_HOME": str(self.tmp / "cache")}
        for tool in self.TOOLS:
            self.fake(tool)

    def fake(self, name, folder=None):
        path = (folder or self.bin) / name
        path.write_text(f"#!{sys.executable}\n{FAKE}", encoding="utf-8")
        path.chmod(0o755)
        return path

    def remove(self, name):
        (self.bin / name).unlink()

    def run_game_art(self, *args, **env):
        return subprocess.run([sys.executable, str(SCRIPT), *args], env=dict(self.env, **env),
                              cwd=str(self.tmp), capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def only_call(self):
        calls = self.calls()
        self.assertEqual(len(calls), 1, calls)
        return calls[0]

    def assert_refused(self, run, option):
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn(option, run.stderr)
        self.assertEqual(self.calls(), [])


class PassThroughTests(ScriptCase):
    def test_pixel_grid_goes_to_the_pinned_sprite_gen(self):
        run = self.run_game_art("pixel", "--grid", "p.txt", "--out-dir", "out")
        self.assertEqual(run.returncode, 0, run.stderr)
        call = self.only_call()
        self.assertEqual(call["prog"], "uvx")
        self.assertEqual(call["argv"], SPRITE + ["pixel-draw", "--grid", "p.txt", "--out-dir", "out"])

    def test_pixel_subject_passes_through(self):
        run = self.run_game_art("pixel", "--subject", "a red potion", "--size", "16", "--out-dir", "out")
        self.assertEqual(run.returncode, 0, run.stderr)
        calls = self.calls()
        self.assertEqual([(c["prog"], c["argv"]) for c in calls], [
            ("claude", ["auth", "status", "--json"]),
            ("uvx", SPRITE + ["pixel-draw", "--subject", "a red potion", "--size", "16", "--out-dir", "out"])])

    def test_pixel_subject_takes_a_token_sign_in(self):
        run = self.run_game_art("pixel", "--subject", "x", "--out-dir", "o",
                              FAKE_CLAUDE='{"loggedIn": true, "authMethod": "oauth_token"}')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual([c["prog"] for c in self.calls()], ["claude", "uvx"])

    def test_pixel_subject_starts_nothing_without_a_subscription_sign_in(self):
        for answer in ('{"loggedIn": false, "authMethod": "none"}', '{"loggedIn": true, "authMethod": "console"}',
                       '{"loggedIn": true, "authMethod": "api_key_helper"}', "not json"):
            with self.subTest(answer):
                self.log.unlink() if self.log.exists() else None
                run = self.run_game_art("pixel", "--subject", "x", "--out-dir", "o", FAKE_CLAUDE=answer,
                                      ANTHROPIC_API_KEY="secret")
                self.assertEqual(run.returncode, 1, run.stderr)
                self.assertIn("subscription", run.stderr)
                self.assertIn("--grid", run.stderr)
                call = self.only_call()
                self.assertEqual(call["prog"], "claude")
                self.assertNotIn("ANTHROPIC_API_KEY", call["env"])

    def test_pixel_subject_without_claude_starts_nothing(self):
        self.remove("claude")
        run = self.run_game_art("pixel", "--subject", "x", "--out-dir", "o")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("--grid", run.stderr)
        self.assertEqual(self.calls(), [])

    def test_pixel_subject_dry_run_starts_nothing(self):
        run = self.run_game_art("--dry-run", "pixel", "--subject", "x", "--out-dir", "o")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("pixel-draw", run.stdout)
        self.assertEqual(self.calls(), [])

    def test_pixel_needs_exactly_one_of_grid_and_subject(self):
        for args in (["--out-dir", "out"], ["--grid", "p.txt", "--subject", "x", "--out-dir", "out"],
                     ["--grid=p.txt", "--subject=x", "--out-dir", "out"]):
            run = self.run_game_art("pixel", *args)
            self.assertEqual(run.returncode, 2, args)
            self.assertIn("--grid", run.stderr)
            self.assertIn("--subject", run.stderr)
        self.assertEqual(self.calls(), [])

    def test_paint_names_antigravity_and_writes_the_report_beside_the_output(self):
        run = self.run_game_art("paint", "--prompt", "a sword", "--out", "art/sword.png", "--transparent")
        self.assertEqual(run.returncode, 0, run.stderr)
        call = self.only_call()
        self.assertEqual(call["prog"], "uvx")
        self.assertEqual(call["argv"], SPRITE + [
            "gen", "--provider", "antigravity", "--report", "art/sword.report.json",
            "--prompt", "a sword", "--out", "art/sword.png", "--transparent"])

    def test_paint_takes_the_output_in_the_equals_form(self):
        self.run_game_art("paint", "--prompt=a sword", "--out=sword.png")
        self.assertIn("sword.report.json", self.only_call()["argv"])

    def test_paint_without_out_exits_2(self):
        run = self.run_game_art("paint", "--prompt", "a sword")
        self.assertEqual(run.returncode, 2)
        self.assertIn("--out", run.stderr)
        self.assertEqual(self.calls(), [])

    def test_paint_without_agy_says_how_to_get_it_and_starts_nothing(self):
        self.remove("agy")
        run = self.run_game_art("paint", "--prompt", "a sword", "--out", "a.png")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("antigravity.google", run.stderr)
        self.assertIn("sign in", run.stderr)
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.tmp / "a.png").exists())

    def test_prompts_pass_unchanged(self):
        prompt = "a \"red\" knight's sword\n$(touch owned) ; `id` | cat"
        self.run_game_art("paint", "--prompt", prompt, "--out", "a.png")
        argv = self.only_call()["argv"]
        self.assertEqual(argv[argv.index("--prompt") + 1], prompt)
        self.assertFalse((self.tmp / "owned").exists())

    def test_a_value_with_a_leading_dash_is_joined_to_its_option(self):
        for prompt in ("-glowing", "--yes", "--provider=openai"):
            self.log.unlink() if self.log.exists() else None
            run = self.run_game_art("paint", "--prompt", prompt, "--out", "a.png")
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn(f"--prompt={prompt}", self.only_call()["argv"])

    def test_edit_runs_each_local_verb(self):
        for verb in ("cutout", "slice-sheet", "recolor", "recolor-palette", "background-tile", "shadow"):
            self.log.unlink() if self.log.exists() else None
            run = self.run_game_art("edit", verb, "in.png", "--out", "out.png")
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(self.only_call()["argv"], SPRITE + [verb, "in.png", "--out", "out.png"])

    def test_edit_refuses_a_verb_that_generates_or_is_unknown(self):
        for args in (["gen"], ["pixel-draw"], ["video"], ["nonsense"], []):
            run = self.run_game_art("edit", *args)
            self.assertEqual(run.returncode, 2, args)
            self.assertIn("cutout", run.stderr)
        self.assertEqual(self.calls(), [])

    def test_check_and_sheet_run_the_pinned_scripts(self):
        check = ["a.png", "b.png", "--expect-size", "16x16", "--require-alpha", "--max-colors", "8", "--json"]
        self.assertEqual(self.run_game_art("check", *check).returncode, 0)
        self.assertEqual(self.only_call()["prog"], "uv")
        self.assertEqual(self.only_call()["argv"], ["run", f"{BASE}/asset_report.py", *check])
        self.log.unlink()
        sheet = ["a.png", "b.png", "--out", "sheet.png"]
        self.assertEqual(self.run_game_art("sheet", *sheet).returncode, 0)
        self.assertEqual(self.only_call()["argv"], ["run", f"{BASE}/build_preview_sheet.py", *sheet])

    def test_an_upstream_failure_is_passed_on_after_one_call(self):
        for args in (["pixel", "--grid", "p.txt", "--out-dir", "o"], ["paint", "--prompt", "x", "--out", "a.png"],
                     ["edit", "cutout", "a.png"], ["check", "a.png"], ["sheet", "a.png", "--out", "s.png"]):
            self.log.unlink() if self.log.exists() else None
            run = self.run_game_art(*args, FAKE_EXIT="7")
            self.assertEqual(run.returncode, 7, args)
            self.assertIn("upstream says no", run.stderr)
            self.only_call()

    def test_without_uv_the_commands_say_how_to_get_it(self):
        self.remove("uv")
        self.remove("uvx")
        (self.tmp / "s.py").write_text("", encoding="utf-8")
        for args in (["pixel", "--grid", "p.txt", "--out-dir", "o"], ["paint", "--prompt", "x", "--out", "a.png"],
                     ["edit", "cutout", "a.png"], ["check", "a.png"], ["sheet", "a.png", "--out", "s.png"],
                     ["blend", "s.py"], ["character", "cut", "p.png", "--body", "studio_64", "--out", "o.png"],
                     ["character", "sheet", "--view", "top", "--body", "studio_64", "--strips", "d", "--name", "n",
                      "--out", "o.png"]):
            if args[0] == "blend" and os.path.exists(MAC_BLENDER):
                continue
            run = self.run_game_art(*args)
            self.assertEqual(run.returncode, 1, args)
            self.assertIn("astral.sh/uv", run.stderr)

    def test_dry_run_prints_one_shell_line_and_runs_nothing(self):
        prompt = "two\nwords 'quoted'"
        run = self.run_game_art("--dry-run", "paint", "--prompt", prompt, "--out", "a.png")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(shlex.split(run.stdout), ["uvx", *SPRITE, "gen", "--provider", "antigravity", "--report",
                                                   "a.report.json", "--prompt", prompt, "--out", "a.png"])
        for args in (["pixel", "--grid", "p.txt", "--out-dir", "o"], ["check", "a.png"], ["doctor"],
                     ["upstream", "blender-skills"], ["level", "check", "w.json"],
                     ["level", "walk", "s.blend", "w.json", "r.json"],
                     ["character", "cut", "p.png", "--body", "studio_64", "--out", "o.png"]):
            run = self.run_game_art("--dry-run", *args)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertTrue(run.stdout.strip(), args)
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.tmp / "cache").exists())

    def test_help_is_given_for_every_command_and_starts_nothing(self):
        for command in ("doctor", "pixel", "paint", "edit", "check", "sheet", "glb", "upstream", "blend", "level",
                        "character"):
            run = self.run_game_art(command, "--help")
            self.assertEqual(run.returncode, 0, command)
            self.assertIn(f"game_art.py {command}", run.stdout)
        self.assertEqual(self.calls(), [])

    def test_no_command_prints_help_and_exits_2(self):
        run = self.run_game_art()
        self.assertEqual(run.returncode, 2)
        self.assertIn("doctor", run.stdout + run.stderr)
        self.assertEqual(self.run_game_art("nonsense").returncode, 2)


class ChildEnvTests(unittest.TestCase):
    def test_provider_keys_are_cleared_whatever_the_case(self):
        game_art = load_game_art()
        cleared = ("REPLICATE_API_TOKEN", "replicate_api_token", "Replicate_Api_Token", "OPENAI_API_KEY",
                   "openai_api_key", "HF_API_KEY_SECRET", "ANTHROPIC_AUTH_TOKEN", "anthropic_auth_token",
                   "sprite_gen_provider", "claude_code_use_bedrock", "aws_bearer_token_bedrock", "agy_adc_auth")
        kept = ("CLAUDE_CODE_OAUTH_TOKEN", "GH_TOKEN", "UNRELATED", "PATH")
        environ = {name: "value" for name in cleared + kept}
        with mock.patch.dict(os.environ, environ, clear=True):
            env = game_art.child_env()
        self.assertEqual([name for name in cleared if name in env], [])
        self.assertEqual(sorted(name for name in kept if name in env), sorted(kept))


class NoPaidRouteTests(ScriptCase):
    SECRETS = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "XAI_API_KEY", "HF_API_KEY_ID",
               "HF_API_KEY_SECRET", "ANTHROPIC_AUTH_TOKEN", "SPRITE_GEN_PROVIDER", "SPRITE_GEN_LOGINS",
               "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "AWS_BEARER_TOKEN_BEDROCK", "AGY_ADC_AUTH")

    def test_keys_are_not_passed_to_any_upstream_tool(self):
        env = {name: "secret" for name in self.SECRETS}
        env.update(CLAUDE_CODE_OAUTH_TOKEN="login", UNRELATED="kept")
        self.fake("blender")
        (self.tmp / "s.py").write_text("", encoding="utf-8")
        for args in (["pixel", "--grid", "p.txt", "--out-dir", "o"], ["paint", "--prompt", "x", "--out", "a.png"],
                     ["edit", "cutout", "a.png"], ["check", "a.png"], ["sheet", "a.png", "--out", "s.png"],
                     ["blend", "s.py"], ["doctor"]):
            self.assertEqual(self.run_game_art(*args, **env).returncode, 0, args)
        calls = self.calls()
        self.assertEqual({c["prog"] for c in calls}, {"uvx", "uv", "agy", "claude", "blender"})
        for call in calls:
            self.assertEqual([n for n in self.SECRETS if n in call["env"]], [], call["prog"])
            self.assertEqual(call["env"].get("CLAUDE_CODE_OAUTH_TOKEN"), "login")
            self.assertEqual(call["env"].get("UNRELATED"), "kept")

    def test_paid_options_are_refused_in_each_form(self):
        forms = (["--provider", "openai"], ["--provider=openai"], ["--prov", "openai"], ["--batch"], ["--bat"],
                 ["--batch-wait", "0"], ["--batch-wait=0"], ["--yes"], ["--ye"], ["--character", "x"],
                 ["--idempotency-key", "k"], ["--resume"], ["--resum"])
        commands = (["paint", "--prompt", "x", "--out", "a.png"], ["pixel", "--subject", "x", "--out-dir", "o"],
                    ["edit", "cutout", "a.png"])
        for command in commands:
            for form in forms:
                with self.subTest(command=command[0], form=form):
                    self.assert_refused(self.run_game_art(*command, *form), form[0].split("=")[0])

    def test_a_short_prefix_of_only_a_refused_option_is_refused(self):
        cases = ((["pixel", "--grid", "p.txt", "--out-dir", "o"], "--r"),
                 (["pixel", "--grid", "p.txt", "--out-dir", "o"], "--y"),
                 (["paint", "--prompt", "x", "--out", "a.png"], "--y"),
                 (["edit", "cutout", "a.png"], "--r"), (["edit", "cutout", "a.png"], "--y"))
        for command, option in cases:
            with self.subTest(command=command[0], option=option):
                self.assert_refused(self.run_game_art(*command, option), option)
                self.assert_refused(self.run_game_art(*command, f"{option}=v"), option)

    def test_a_short_prefix_that_an_allowed_option_shares_is_left_to_upstream(self):
        run = self.run_game_art("paint", "--prompt", "x", "--out", "a.png", "--r", "ref.png")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--r", self.only_call()["argv"])

    def test_a_refused_option_is_refused_in_a_dry_run_too(self):
        self.assert_refused(self.run_game_art("--dry-run", "paint", "--out", "a.png", "--provider", "x"), "--provider")

    def test_a_flag_before_a_paid_option_does_not_hide_it(self):
        self.assert_refused(self.run_game_art("paint", "--transparent", "--yes", "--out", "a.png"), "--yes")

    def test_a_prefix_of_an_allowed_option_is_left_to_upstream(self):
        for command, option in (("paint", "--pro"), ("paint", "--ch"), ("paint", "--re"), ("pixel", "--p")):
            self.log.unlink() if self.log.exists() else None
            base = ["--out", "a.png"] if command == "paint" else ["--grid", "p.txt", "--out-dir", "o"]
            run = self.run_game_art(command, *base, option, "v")
            self.assertEqual(run.returncode, 0, (option, run.stderr))
            self.assertIn(option, self.only_call()["argv"])

    def test_script_arguments_of_blend_are_never_refused(self):
        self.fake("blender")
        (self.tmp / "s.py").write_text("", encoding="utf-8")
        run = self.run_game_art("blend", "s.py", "--", "--provider", "x", "--yes")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.only_call()["argv"][-4:], ["--", "--provider", "x", "--yes"])


class DoctorTests(ScriptCase):
    def lines(self, run):
        lines = run.stdout.strip().splitlines()
        self.assertEqual(len(lines), 5, run.stdout)
        return dict(zip(("local", "blender", "claude", "antigravity", "levels"), lines))

    def test_all_routes_ready(self):
        self.fake("blender")
        self.fake("node")
        run = self.run_game_art("doctor")
        self.assertEqual(run.returncode, 0, run.stderr)
        lines = self.lines(run)
        for line in lines.values():
            self.assertIn("ready", line)
        self.assertIn("5.2.0", lines["blender"])
        self.assertIn("credits", lines["antigravity"])
        self.assertIn("22.24.0", lines["levels"])
        argv = sorted((c["prog"], " ".join(c["argv"])) for c in self.calls())
        self.assertEqual(argv, [("agy", "models"), ("blender", "--version"), ("claude", "auth status --json"),
                                ("node", "--version"), ("uv", "--version")])

    def test_levels_without_node_or_with_node_17_say_what_to_do(self):
        lines = self.lines(self.run_game_art("doctor"))
        self.assertIn("install", lines["levels"].lower())
        self.assertIn("18", lines["levels"])
        self.fake("node")
        lines = self.lines(self.run_game_art("doctor", FAKE_NODE="v17.9.1"))
        self.assertIn("17.9.1", lines["levels"])
        self.assertNotIn("ready", lines["levels"])
        self.assertEqual(self.run_game_art("doctor", FAKE_NODE="v17.9.1").returncode, 0)

    @unittest.skipIf(os.path.exists(MAC_BLENDER), "a real Blender is installed")
    def test_missing_routes_say_what_to_do(self):
        self.remove("agy")
        self.remove("claude")
        run = self.run_game_art("doctor")
        self.assertEqual(run.returncode, 0, run.stderr)
        lines = self.lines(run)
        self.assertIn("5.2", lines["blender"])
        self.assertIn("install", lines["blender"].lower())
        self.assertIn("install", lines["claude"].lower())
        self.assertIn("antigravity.google", lines["antigravity"])
        self.assertIn("sign in", lines["antigravity"])

    def test_signed_out_routes_say_sign_in(self):
        for claude in ('{"loggedIn": false, "authMethod": "none"}', '{"loggedIn": true, "authMethod": "api_key"}',
                       "not json"):
            lines = self.lines(self.run_game_art("doctor", FAKE_CLAUDE=claude, FAKE_AGY="1"))
            self.assertIn("sign in", lines["claude"], claude)
            self.assertNotIn("ready", lines["claude"])
            self.assertIn("open `agy` once to sign in", lines["antigravity"])

    def test_a_token_sign_in_is_ready(self):
        lines = self.lines(self.run_game_art("doctor", FAKE_CLAUDE='{"loggedIn": true, "authMethod": "oauth_token"}'))
        self.assertIn("ready", lines["claude"])

    def test_an_old_blender_is_asked_for_5_2(self):
        self.fake("blender")
        lines = self.lines(self.run_game_art("doctor", FAKE_BLENDER="Blender 4.5.1 LTS"))
        self.assertIn("4.5.1", lines["blender"])
        self.assertIn("5.2 or newer", lines["blender"])
        self.assertNotIn("ready", lines["blender"])

    def test_without_uv_it_exits_1(self):
        self.remove("uv")
        run = self.run_game_art("doctor")
        self.assertEqual(run.returncode, 1)
        self.assertIn("astral.sh/uv", self.lines(run)["local"])

    def test_a_hanging_check_is_cut_off_and_reported(self):
        game_art = load_game_art()
        out = io.StringIO()
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        os.environ.clear()
        os.environ.update(self.env, FAKE_HANG="agy")
        start = time.monotonic()
        with contextlib.redirect_stdout(out):
            code = game_art.doctor(timeout=1)
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(code, 0)
        self.assertIn("no answer, try again", out.getvalue().splitlines()[3])


class BlendTests(ScriptCase):
    def setUp(self):
        super().setUp()
        (self.tmp / "s.py").write_text("", encoding="utf-8")

    def blender_argv(self, *args):
        return ["-b", "--factory-startup", "--python-exit-code", "1", "-P", "s.py", "--", *args]

    def test_blender_on_path_runs_the_script_and_passes_the_exit_code(self):
        self.fake("blender")
        run = self.run_game_art("blend", "s.py", "--", "out.glb", "two words", FAKE_EXIT="3")
        self.assertEqual(run.returncode, 3)
        self.assertIn("Blender", run.stderr)
        call = self.only_call()
        self.assertEqual(call["prog"], "blender")
        self.assertEqual(call["argv"], self.blender_argv("out.glb", "two words"))

    def test_blender_bin_comes_first(self):
        self.fake("blender")
        other = self.tmp / "other"
        other.mkdir()
        chosen = self.fake("Blender", other)
        run = self.run_game_art("blend", "s.py", BLENDER_BIN=str(chosen))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.only_call()["prog"], "Blender")
        self.assertIn(str(chosen), run.stderr)

    def test_a_blender_bin_that_is_not_there_is_named(self):
        run = self.run_game_art("blend", "s.py", BLENDER_BIN=str(self.tmp / "gone"))
        self.assertEqual(run.returncode, 1)
        self.assertIn("BLENDER_BIN", run.stderr)
        self.assertEqual(self.calls(), [])

    @unittest.skipIf(os.path.exists(MAC_BLENDER), "a real Blender is installed")
    def test_without_blender_the_bpy_package_runs_it(self):
        run = self.run_game_art("blend", "s.py", "--", "out.glb")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("bpy", run.stderr)
        call = self.only_call()
        self.assertEqual(call["prog"], "uv")
        self.assertEqual(call["argv"], ["run", "--no-project", "--python", "3.13", "--with", "bpy==5.3.1",
                                        "s.py", "--", "out.glb"])

    @unittest.skipIf(os.path.exists(MAC_BLENDER), "a real Blender is installed")
    def test_the_bpy_run_ignores_the_project_in_the_working_folder(self):
        run = self.run_game_art("blend", "s.py")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--no-project", self.only_call()["argv"])

    def test_no_uv_run_with_a_package_builds_the_project(self):
        # uv run --with installs the packages and, without --no-project, builds and installs the
        # project in the working folder (a .venv appears there). Every instruction and script must say so.
        paths = [*GAME_ART.rglob("*.md"), *GAME_ART.rglob("*.py"), ROOT / "docs/specs/game-art/design.md"]
        offenders = []
        for path in paths:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"\buv\b[ \",]+run\b.*--with\b", line) and "--no-project" not in line:
                    offenders.append(f"{path.relative_to(ROOT)}:{number}")
        self.assertTrue(paths)
        self.assertEqual(offenders, [])

    def test_a_missing_script_starts_nothing(self):
        run = self.run_game_art("blend", "gone.py")
        self.assertEqual(run.returncode, 1)
        self.assertIn("gone.py", run.stderr)
        self.assertEqual(self.calls(), [])


# Runs game_art.py with its table of skill sets pointed at a local repository.
def pinned(name):
    return load_game_art().UPSTREAM[name][1]


def cache_upstream(case, name, *files):
    """A folder in the test's cache that stands for a fetched pin, so that no test needs the network."""
    folder = case.tmp / "cache/game-art" / name / pinned(name)
    for file in files:
        (folder / file).parent.mkdir(parents=True, exist_ok=True)
        (folder / file).write_text("", encoding="utf-8")
    return folder


HD2D_SCRIPTS = "skills/hd2d-world-builder/scripts"


class LevelTests(ScriptCase):
    def setUp(self):
        super().setUp()
        self.fake("node")
        self.folder = cache_upstream(self, "hd2d-world-builder", *(
            f"{HD2D_SCRIPTS}/{name}" for name in ("check-world.mjs", "blockout.mjs", "check-views.mjs",
                                                  "check-stage.mjs", "check-modeling.mjs", "check-clearance.py")))
        (self.tmp / "world.json").write_text("{}", encoding="utf-8")
        # one route that must work: its last point has no `false`
        (self.tmp / "routes.json").write_text("[[[0,0,0],[1,0,0]]]", encoding="utf-8")

    def script(self, name):
        return str(self.folder / HD2D_SCRIPTS / name)

    def node_calls(self):
        return [c for c in self.calls() if c["prog"] == "node" and c["argv"] != ["--version"]]

    def node_argv(self):
        calls = self.node_calls()
        self.assertEqual(len(calls), 1, calls)
        return calls[0]["argv"]

    def test_check_runs_check_world_with_the_world_and_routes(self):
        run = self.run_game_art("level", "check", "world.json", "routes.json")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.node_argv(), [self.script("check-world.mjs"), "world.json", "routes.json"])

    def test_the_exit_code_of_the_script_is_passed_on(self):
        run = self.run_game_art("level", "check", "world.json", FAKE_EXIT="2")
        self.assertEqual(run.returncode, 2, run.stderr)

    def test_preview_runs_blockout_into_a_new_folder(self):
        self.run_game_art("level", "preview", "world.json", "preview-1", "routes.json")
        self.assertEqual(self.node_argv(), [self.script("blockout.mjs"), "world.json", "preview-1", "routes.json"])

    def test_views_passes_its_options_on(self):
        self.run_game_art("level", "views", "world.json", "--model", "m.glb", "--route", "all")
        self.assertEqual(self.node_argv(), [self.script("check-views.mjs"), "world.json", "--model", "m.glb",
                                            "--route", "all"])

    def test_finished_picks_the_script_by_the_glb_images(self):
        (self.tmp / "approved.json").write_text("{}", encoding="utf-8")
        (self.tmp / "with.glb").write_bytes(pack_glb({"images": [{"uri": "x.png"}]}))
        (self.tmp / "without.glb").write_bytes(pack_glb({"nodes": []}))
        self.run_game_art("level", "finished", "approved.json", "world.json", "with.glb")
        self.assertEqual(self.node_argv(), [self.script("check-stage.mjs"), "approved.json", "world.json", "with.glb"])
        self.log.unlink()
        self.run_game_art("level", "finished", "approved.json", "world.json", "without.glb")
        self.assertEqual(self.node_argv(), [self.script("check-modeling.mjs"), "approved.json", "world.json",
                                            "without.glb"])

    def test_an_unreadable_glb_exits_2_and_is_named(self):
        (self.tmp / "approved.json").write_text("{}", encoding="utf-8")
        (self.tmp / "bad.glb").write_bytes(b"not a glb file")
        run = self.run_game_art("level", "finished", "approved.json", "world.json", "bad.glb")
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("bad.glb", run.stderr)
        self.assertEqual(self.node_calls(), [])

    def test_walk_runs_the_clearance_check_in_an_installed_blender(self):
        self.fake("blender")
        (self.tmp / "scene.blend").write_bytes(b"BLENDER")
        run = self.run_game_art("level", "walk", "scene.blend", "world.json", "routes.json", FAKE_EXIT="4")
        self.assertEqual(run.returncode, 4, run.stderr)
        call = self.only_call()
        self.assertEqual(call["prog"], "blender")
        self.assertEqual(call["argv"], ["-b", "--factory-startup", "scene.blend", "--python-exit-code", "1", "-P",
                                        self.script("check-clearance.py"), "--", "world.json", "routes.json"])

    @unittest.skipIf(os.path.exists(MAC_BLENDER), "a real Blender is installed")
    def test_walk_without_blender_exits_1_and_starts_nothing(self):
        (self.tmp / "scene.blend").write_bytes(b"BLENDER")
        run = self.run_game_art("level", "walk", "scene.blend", "world.json", "routes.json")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("Blender", run.stderr)
        self.assertEqual(self.calls(), [])

    def test_without_node_exit_1_with_the_install_words_and_fetch_nothing(self):
        self.remove("node")
        empty = self.tmp / "empty-cache"
        run = self.run_game_art("level", "check", "world.json", XDG_CACHE_HOME=str(empty))
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("Node.js 18", run.stderr)
        self.assertFalse(empty.exists())

    def test_node_17_exits_1_and_node_18_passes(self):
        run = self.run_game_art("level", "check", "world.json", FAKE_NODE="v17.9.1")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("17.9.1", run.stderr)
        self.assertEqual(self.node_calls(), [])
        self.log.unlink()
        self.assertEqual(self.run_game_art("level", "check", "world.json", FAKE_NODE="v18.0.0").returncode, 0)

    def test_provider_keys_are_not_passed_to_node(self):
        self.run_game_art("level", "check", "world.json", OPENAI_API_KEY="x")
        calls = self.node_calls()
        self.assertEqual(len(calls), 1)
        self.assertNotIn("OPENAI_API_KEY", calls[0]["env"])

    def test_a_dry_run_prints_the_command_and_fetches_nothing(self):
        empty = self.tmp / "empty-cache"
        run = self.run_game_art("--dry-run", "level", "check", "world.json", XDG_CACHE_HOME=str(empty))
        self.assertEqual(run.returncode, 0, run.stderr)
        where = empty / "game-art/hd2d-world-builder" / pinned("hd2d-world-builder")
        self.assertEqual(shlex.split(run.stdout), ["node", str(where / HD2D_SCRIPTS / "check-world.mjs"),
                                                   "world.json"])
        self.assertFalse(empty.exists())
        self.assertEqual(self.calls(), [])

    def test_an_unknown_verb_exits_2_and_starts_nothing(self):
        run = self.run_game_art("level", "nonsense")
        self.assertEqual(run.returncode, 2)
        self.assertEqual(self.calls(), [])

    def routes_file(self, text):
        (self.tmp / "routes.json").write_text(text, encoding="utf-8")

    def test_check_without_a_routes_file_exits_1_and_says_what_is_needed(self):
        (self.tmp / "routes.json").unlink()
        run = self.run_game_art("level", "check", "world.json")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("at least one route that must work", run.stderr)
        self.assertEqual(self.node_calls(), [])

    def test_preview_with_only_blocked_routes_exits_1_and_says_what_is_needed(self):
        self.routes_file("[[[0,0,0],[1,0,0,false]]]")
        run = self.run_game_art("level", "preview", "world.json", "preview-1")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("at least one route that must work", run.stderr)
        self.assertEqual(self.node_calls(), [])

    def test_a_routes_file_that_is_not_json_is_named(self):
        self.routes_file("[[[0,0,0]")
        run = self.run_game_art("level", "check", "world.json")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("routes.json", run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(self.node_calls(), [])

    def test_a_world_file_that_is_not_json_is_named(self):
        (self.tmp / "world.json").write_text("{nope", encoding="utf-8")
        run = self.run_game_art("level", "preview", "world.json", "preview-1")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("world.json", run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(self.node_calls(), [])

    def test_each_level_verb_prints_its_command_on_a_dry_run(self):
        cases = {
            "check": (["level", "check", "world.json"], "check-world.mjs"),
            "preview": (["level", "preview", "world.json", "preview-1"], "blockout.mjs"),
            "views": (["level", "views", "world.json", "--route", "all"], "check-views.mjs"),
            "finished": (["level", "finished", "approved.json", "world.json", "untextured-or-missing.glb"],
                         "check-modeling.mjs"),
            "walk": (["level", "walk", "scene.blend", "world.json", "routes.json"], "check-clearance.py"),
        }
        for verb, (args, script) in cases.items():
            with self.subTest(verb=verb):
                run = self.run_game_art("--dry-run", *args, XDG_CACHE_HOME=str(self.tmp / "dry-cache"))
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn(script, run.stdout)
                self.assertFalse((self.tmp / "dry-cache").exists())
                self.assertEqual(self.calls(), [])

    def test_a_missing_glb_in_finished_exits_2_and_is_named_and_starts_nothing(self):
        (self.tmp / "approved.json").write_text("{}", encoding="utf-8")
        run = self.run_game_art("level", "finished", "approved.json", "world.json", "missing.glb")
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("missing.glb", run.stderr)
        self.assertEqual(self.node_calls(), [])

    def test_walk_without_the_scene_file_exits_1_and_starts_nothing(self):
        self.fake("blender")
        run = self.run_game_art("level", "walk", "missing.blend", "world.json", "routes.json")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("missing.blend", run.stderr)
        self.assertEqual(self.calls(), [])

    @unittest.skipIf(os.path.exists(MAC_BLENDER), "a real Blender is installed")
    def test_walk_with_a_missing_scene_and_no_blender_names_both_and_starts_nothing(self):
        run = self.run_game_art("level", "walk", "missing.blend", "world.json", "routes.json")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("missing.blend", run.stderr)
        self.assertIn("Blender 5.2", run.stderr)
        self.assertEqual(self.calls(), [])

    def test_walk_without_its_routes_file_names_it_and_starts_nothing(self):
        self.fake("blender")
        (self.tmp / "scene.blend").write_bytes(b"BLENDER")
        (self.tmp / "routes.json").unlink()
        run = self.run_game_art("level", "walk", "scene.blend", "world.json", "routes.json")
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("routes.json", run.stderr)
        self.assertEqual(self.calls(), [])


CHARACTER_PATH = "pixel-character/scripts/character.py"


class CharacterCommandTests(ScriptCase):
    def setUp(self):
        super().setUp()
        self.folder = cache_upstream(self, "nb3-pixel-craft", "tools/extract_nb3_strip.py",
                                     "tools/assemble_sheet.py")

    def test_the_uv_command_line_runs_the_script_with_pinned_pillow_and_numpy(self):
        run = self.run_game_art("character", "cut", "p.png", "--body", "studio_64", "--out", "o.png")
        self.assertEqual(run.returncode, 0, run.stderr)
        call = self.only_call()
        self.assertEqual(call["prog"], "uv")
        self.assertEqual(call["argv"], ["run", "--no-project", "--python", "3.13", "--with", "pillow==13.0.0",
                                        "--with", "numpy==2.5.3", str(GAME_ART / "skills" / CHARACTER_PATH),
                                        "--tools", str(self.folder / "tools"), "cut", "p.png", "--body",
                                        "studio_64", "--out", "o.png"])

    def test_without_uv_it_exits_1_before_any_fetch(self):
        self.remove("uv")
        empty = self.tmp / "empty-cache"
        run = self.run_game_art("character", "cut", "p.png", "--body", "studio_64", "--out", "o.png",
                                XDG_CACHE_HOME=str(empty))
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("astral.sh/uv", run.stderr)
        self.assertFalse(empty.exists())

    def test_a_verb_other_than_cut_or_sheet_exits_2(self):
        run = self.run_game_art("character", "paint")
        self.assertEqual(run.returncode, 2)
        self.assertEqual(self.calls(), [])

    def test_a_flat_install_finds_its_pixel_character_folder(self):
        flat = self.tmp / "flat/skills"
        (flat / "game-art-director/scripts").mkdir(parents=True)
        (flat / "game-art-pixel-character/scripts").mkdir(parents=True)
        (flat / "game-art-director/scripts/game_art.py").write_text(SCRIPT.read_text(encoding="utf-8"),
                                                                    encoding="utf-8")
        (flat / "game-art-pixel-character/scripts/character.py").write_text("", encoding="utf-8")
        run = subprocess.run([sys.executable, str(flat / "game-art-director/scripts/game_art.py"), "--dry-run",
                              "character", "cut", "p.png", "--body", "studio_64", "--out", "o.png"],
                             env=self.env, cwd=str(self.tmp), capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("game-art-pixel-character/scripts/character.py", run.stdout)


class ArtStandardTests(unittest.TestCase):
    def setUp(self):
        self.text = ART.read_text(encoding="utf-8")

    def test_the_route_table_names_level_and_pixel_character(self):
        routes = {row[1] for row in table_rows(self.text, ["need", "route"])}
        self.assertIn("`/game-art:level`", routes)
        self.assertIn("`/game-art:pixel-character`", routes)

    def test_the_level_prefix_and_the_quota_exception_are_named(self):
        self.assertIn("`LV_`", self.text)
        self.assertIn("three images", self.text)
        self.assertIn("128 px", self.text)

    def test_the_checks_name_the_new_commands(self):
        checks = self.text.split("## Checks", 1)[1].split("## Source record", 1)[0]
        self.assertIn("level check", checks)
        self.assertIn("level walk", checks)
        self.assertIn("character sheet", checks)
        self.assertIn("--require-alpha", checks)


UPSTREAM_RUNNER = """
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("game_art_script", sys.argv[1])
game_art = importlib.util.module_from_spec(spec)
spec.loader.exec_module(game_art)
game_art.UPSTREAM.clear()
game_art.UPSTREAM.update(json.loads(sys.argv[2]))
game_art.SPARSE.clear()
game_art.SPARSE.update(json.loads(sys.argv[3]))
game_art.ROOT_FOLDER.clear()
game_art.ROOT_FOLDER.update(json.loads(sys.argv[4]))
sys.exit(game_art.main(["upstream", *sys.argv[5:]]))
"""


class UpstreamTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name).resolve()
        self.repo = self.tmp / "repo"
        (self.repo / "skills/blender-image-to-3d").mkdir(parents=True)
        (self.repo / "skills/blender-image-to-3d/SKILL.md").write_text("pinned\n", encoding="utf-8")
        self.env = dict(os.environ, HOME=str(self.tmp), XDG_CACHE_HOME=str(self.tmp / "cache"),
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "one")
        self.commit = self.git("rev-parse", "HEAD")
        (self.repo / "skills/blender-image-to-3d/SKILL.md").write_text("newer\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "two")
        self.folder = self.tmp / "cache/game-art/demo" / self.commit

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def start(self, *names, url=None, commit=None, sparse=None, root=False):
        table = {"demo": [url or self.repo.as_uri(), commit or self.commit]}
        sparse_table = {"demo": sparse} if sparse else {}
        root_names = ["demo"] if root else []
        return subprocess.Popen([sys.executable, "-c", UPSTREAM_RUNNER, str(SCRIPT), json.dumps(table),
                                 json.dumps(sparse_table), json.dumps(root_names), *names],
                                env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def upstream(self, *names, url=None, commit=None, sparse=None, root=False):
        process = self.start(*names, url=url, commit=commit, sparse=sparse, root=root)
        out, err = process.communicate(timeout=60)
        return process.returncode, out.strip(), err

    def git_in(self, folder, *args):
        return subprocess.run(["git", "-C", str(folder), *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def test_a_sparse_fetch_holds_only_the_listed_paths_and_prints_the_root(self):
        wide = self.tmp / "wide"
        for path, text in {"tools/x.py": "x\n", "samples/big.bin": "big\n", "SKILL.md": "s\n"}.items():
            (wide / path).parent.mkdir(parents=True, exist_ok=True)
            (wide / path).write_text(text, encoding="utf-8")
        self.git_in(wide, "init", "-q")
        # A server that allows partial clones, as GitHub does.
        self.git_in(wide, "config", "uploadpack.allowFilter", "true")
        self.git_in(wide, "config", "uploadpack.allowAnySHA1InWant", "true")
        self.git_in(wide, "add", ".")
        self.git_in(wide, "commit", "-q", "-m", "wide")
        commit = self.git_in(wide, "rev-parse", "HEAD")
        cache = self.tmp / "cache/game-art/demo" / commit
        code, out, err = self.upstream("demo", url=wide.as_uri(), commit=commit, sparse=["/tools/", "/SKILL.md"],
                                       root=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(out, str(cache))
        self.assertTrue((cache / "tools/x.py").is_file())
        self.assertTrue((cache / "SKILL.md").is_file())
        self.assertFalse((cache / "samples").exists())

    def test_the_folder_holds_the_pinned_commit_and_is_fetched_once(self):
        code, out, err = self.upstream("demo")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, str(self.folder / "skills"))
        self.assertEqual((Path(out) / "blender-image-to-3d/SKILL.md").read_text(), "pinned\n")
        # A second run does not need the repository at all.
        shutil.rmtree(self.repo)
        self.assertEqual(self.upstream("demo")[:2], (0, out))
        self.assertEqual(os.listdir(self.folder.parent), [self.commit])

    def test_a_fetch_that_fails_leaves_nothing_and_the_next_run_starts_again(self):
        code, out, err = self.upstream("demo", url=(self.tmp / "no-such-repo").as_uri())
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("fatal", err)
        self.assertEqual(os.listdir(self.folder.parent), [])
        self.assertEqual(self.upstream("demo")[0], 0)

    def test_two_fetches_agree(self):
        processes = [self.start("demo"), self.start("demo")]
        results = [(p.communicate(timeout=60), p.returncode) for p in processes]
        for (out, err), code in results:
            self.assertEqual(code, 0, err)
            self.assertEqual(out.strip(), str(self.folder / "skills"))
        self.assertEqual(os.listdir(self.folder.parent), [self.commit])

    def test_an_unknown_name_lists_the_known_ones(self):
        code, _, err = self.upstream("nope")
        self.assertEqual(code, 2)
        self.assertIn("demo", err)
        self.assertFalse((self.tmp / "cache").exists())


class PinTests(unittest.TestCase):
    def test_the_upstream_sets_are_pinned(self):
        table = load_game_art().UPSTREAM
        self.assertEqual({name: tuple(pin) for name, pin in table.items()}, {
            "blender-game-skills": ("https://github.com/majidmanzarpour/blender-game-skills",
                                    "f5a1a73aad4a75911185df76dcafd60b1a506c6d"),
            "blender-skills": ("https://github.com/EL4CTEO/blender-skills",
                               "d26a1324ab74b5e1b952b1f7d5e776231d3aae8e"),
            "hd2d-world-builder": ("https://github.com/Return7-T/hd2d-world-builder",
                                   "8d5004738401c7059b8a307de8f759d4f049c888"),
            "nb3-pixel-craft": ("https://github.com/cayden970207/nb3-pixel-craft",
                                "4735224b41d8a8e888bca3c7c32e063b5e872add")})

    def test_the_sparse_paths_are_the_listed_ones_and_the_root_is_printed(self):
        game_art = load_game_art()
        self.assertEqual(game_art.SPARSE, {"nb3-pixel-craft": ("/tools/", "/mannequins/", "/starters/",
                                                               "/references/", "/SKILL.md", "/LICENSE")})
        self.assertEqual(game_art.ROOT_FOLDER, {"nb3-pixel-craft"})

    def test_every_pin_in_the_script_is_cited_in_the_art_standard(self):
        section = ART.read_text(encoding="utf-8").split("Upstream", 1)[-1]
        pins = set(re.findall(r"\b[0-9a-f]{40}\b", SCRIPT.read_text(encoding="utf-8")))
        self.assertEqual(len(pins), 6)
        self.assertEqual(pins - set(re.findall(r"\b[0-9a-f]{40}\b", section)), set())


# --- GLB fixtures, packed by hand -------------------------------------------------------------

def pack_glb(doc, binary=b""):
    body = json.dumps(dict({"asset": {"version": "2.0"}}, **doc)).encode()
    body += b" " * (-len(body) % 4)
    chunks = struct.pack("<II", len(body), 0x4E4F534A) + body
    if binary:
        binary += b"\0" * (-len(binary) % 4)
        chunks += struct.pack("<II", len(binary), 0x004E4942) + binary
    return struct.pack("<III", 0x46546C67, 2, 12 + len(chunks)) + chunks


def model(*tris, **extra):
    """One root node and mesh per entry of `tris`, each an indexed triangle list of that many triangles."""
    doc = {"accessors": [{"count": n * 3} for n in tris],
           "meshes": [{"primitives": [{"indices": i, "attributes": {"POSITION": i}}]} for i in range(len(tris))],
           "nodes": [{"name": f"part{i}", "mesh": i} for i in range(len(tris))],
           "scenes": [{"nodes": list(range(len(tris)))}], "scene": 0}
    doc.update(extra)
    return doc


def png(width, height):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height) + b"\x08\x06\0\0\0"


def jpeg(width, height):
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0" + b"\0" * 9
    sof = b"\xff\xc2" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\0"
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def webp(kind, width, height):
    if kind == b"VP8X":
        payload = b"\0\0\0\0" + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    elif kind == b"VP8L":
        payload = b"\x2f" + struct.pack("<I", (width - 1) | (height - 1) << 14)
    else:
        payload = b"\0\0\0\x9d\x01\x2a" + struct.pack("<HH", width, height)
    chunk = kind + struct.pack("<I", len(payload)) + payload
    return b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WEBP" + chunk


def textured(image):
    """A one-triangle model whose material uses `image`, stored in the binary chunk."""
    doc = model(1, materials=[{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
                textures=[{"source": 0}], images=[{"bufferView": 0, "mimeType": "image/png"}],
                bufferViews=[{"buffer": 0, "byteOffset": 0, "byteLength": len(image)}],
                buffers=[{"byteLength": len(image)}])
    doc["meshes"][0]["primitives"][0]["material"] = 0
    return pack_glb(doc, image)


class GlbTests(ScriptCase):
    TOOLS = ()

    def write(self, data, name="a.glb"):
        (self.tmp / name).write_bytes(data if isinstance(data, bytes) else pack_glb(data))
        return name

    def glb(self, data, profile="vr", kind="prop"):
        run = self.run_game_art("glb", self.write(data), "--profile", profile, "--kind", kind, "--json")
        self.assertIn(run.returncode, (0, 1), run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["ok"], run.returncode == 0)
        return run.returncode, report["files"][0]

    def test_triangles_are_counted_by_mode(self):
        primitives = [{"indices": 0}, {"mode": 4, "attributes": {"POSITION": 1}}, {"mode": 5, "indices": 2},
                      {"mode": 6, "indices": 3}, {"mode": 1, "indices": 0}, {"mode": 0, "indices": 0}]
        doc = model(1, accessors=[{"count": 30}, {"count": 9}, {"count": 7}, {"count": 5}])
        doc["meshes"] = [{"primitives": primitives}]
        _, report = self.glb(doc)
        self.assertEqual(report["triangles"], 10 + 3 + 5 + 3)
        self.assertEqual(report["draw_calls"], 4)

    def test_instances_count_and_only_the_default_scene(self):
        doc = model(5, 100)
        doc["nodes"] = [{"mesh": 0, "children": [1]}, {"mesh": 0}, {"mesh": 1}]
        doc["scenes"] = [{"nodes": [2]}, {"nodes": [0]}]
        doc["scene"] = 1
        self.assertEqual(self.glb(doc)[1]["triangles"], 10)
        del doc["scene"]
        self.assertEqual(self.glb(doc)[1]["triangles"], 110)

    def test_gpu_instances_count_too(self):
        doc = model(5, accessors=[{"count": 15}, {"count": 4}])
        doc["nodes"][0]["extensions"] = {"EXT_mesh_gpu_instancing": {"attributes": {"TRANSLATION": 1}}}
        report = self.glb(doc)[1]
        self.assertEqual((report["triangles"], report["draw_calls"]), (20, 1))

    def test_only_lod0_counts_and_colliders_are_left_out(self):
        doc = model(1, 2, 4, 8, 16, 32, 64, 128)
        for node, name in zip(doc["nodes"], ["Sword_LOD0", "Sword_LOD1", "Sword_LOD2", "COL_box", "UCX_sword",
                                             "sword-colonly", "Guard", "Lod_child"]):
            node["name"] = name
        doc["nodes"][1]["children"] = [7]
        doc["scenes"] = [{"nodes": [0, 1, 2, 3, 4, 5, 6]}]
        self.assertEqual(self.glb(doc)[1]["triangles"], 1 + 64)

    def test_the_lowest_lod_in_the_file_counts_when_there_is_no_lod0(self):
        doc = model(1, 2, 4, 8)
        for node, name in zip(doc["nodes"], ["Sword_LOD1", "Sword_LOD2", "COL_Sword_LOD0", "Guard"]):
            node["name"] = name
        doc["scenes"] = [{"nodes": [0, 1, 2, 3]}]
        self.assertEqual(self.glb(doc)[1]["triangles"], 1 + 8)

    def test_a_blender_copy_suffix_is_ignored_in_names(self):
        doc = model(1, 2, 4, 8, 16, 32)
        for node, name in zip(doc["nodes"], ["Sword_LOD0.001", "Sword_LOD1.001", "sword-colonly.001",
                                             "COL_box.002", "Guard.001", "Sword_LOD2.012"]):
            node["name"] = name
        self.assertEqual(self.glb(doc)[1]["triangles"], 1 + 16)

    def test_triangle_limits_at_the_edge_and_past_it(self):
        for profile, kind, limit in (("vr", "prop", 10000), ("vr", "character", 40000), ("pc", "prop", 50000),
                                     ("pc", "character", 150000)):
            with self.subTest(profile=profile, kind=kind):
                code, report = self.glb(model(limit), profile, kind)
                self.assertEqual((code, report["failures"]), (0, []))
                code, report = self.glb(model(limit + 1), profile, kind)
                self.assertEqual(code, 1)
                self.assertEqual(len(report["failures"]), 1)
                self.assertIn("triangles", report["failures"][0])

    def test_material_limits_count_only_used_materials(self):
        for profile, limit in (("vr", 3), ("pc", 6)):
            for used in (limit, limit + 1):
                doc = model(*[1] * used, materials=[{} for _ in range(used + 5)])
                for index, mesh in enumerate(doc["meshes"]):
                    mesh["primitives"][0]["material"] = index
                code, report = self.glb(doc, profile)
                self.assertEqual(report["materials"], used)
                self.assertEqual(code, int(used > limit))
                if code:
                    self.assertIn("materials", report["failures"][0])

    def test_texture_sizes_are_read_from_png_jpeg_and_webp(self):
        images = [png(2048, 16), jpeg(16, 2048), webp(b"VP8X", 2048, 4), webp(b"VP8L", 4, 2048),
                  webp(b"VP8 ", 2048, 2048)]
        for image in images:
            code, report = self.glb(textured(image))
            self.assertEqual((code, report["largest_texture"]), (0, 2048), image[:16])

    def test_a_texture_past_the_limit_fails(self):
        for profile, limit in (("vr", 2048), ("pc", 4096)):
            code, report = self.glb(textured(png(limit, limit)), profile)
            self.assertEqual(code, 0)
            code, report = self.glb(textured(png(8, limit + 1)), profile)
            self.assertEqual(code, 1)
            self.assertIn("texture", report["failures"][0])

    def test_a_texture_that_cannot_be_read_is_unknown_and_passes(self):
        code, report = self.glb(textured(b"\xabKTX 20\xbb\r\n\x1a\n" + b"\0" * 40))
        self.assertEqual((code, report["largest_texture"], report["unknown_textures"]), (0, None, 1))
        run = self.run_game_art("glb", "a.glb", "--profile", "vr", "--kind", "prop")
        self.assertIn("unknown", run.stdout)

    def test_bones_are_distinct_joints_and_clips_are_named_animations(self):
        doc = model(1, skins=[{"joints": [1, 2, 3]}, {"joints": [3, 4]}],
                    animations=[{"name": "idle"}, {}, {"name": "walk"}])
        doc["nodes"] += [{}, {}, {}, {}]
        report = self.glb(doc)[1]
        self.assertEqual(report["bones"], 4)
        self.assertEqual(report["clips"], ["idle", "walk"])

    def test_the_plain_report_names_each_passed_limit(self):
        doc = model(10001, 1, 1, 1, materials=[{}, {}, {}, {}])
        for index, mesh in enumerate(doc["meshes"]):
            mesh["primitives"][0]["material"] = index
        run = self.run_game_art("glb", self.write(doc), "--profile", "vr", "--kind", "prop")
        self.assertEqual(run.returncode, 1)
        self.assertIn("10,004", run.stdout)
        failures = [line for line in run.stdout.splitlines() if "over the limit" in line]
        self.assertEqual(len(failures), 2, run.stdout)

    def test_a_scene_is_summed_with_counts(self):
        self.write(model(1300), "a.glb")
        self.write(model(100000), "b.glb")
        run = self.run_game_art("glb", "--scene", "a.glb:199", "b.glb", "--profile", "vr", "--json")
        report = json.loads(run.stdout)
        self.assertEqual((run.returncode, report["scene"]), (0, {"triangles": 358700, "draw_calls": 200}), run.stderr)
        self.write(model(1300000), "c.glb")
        self.assertEqual(self.run_game_art("glb", "--scene", "c.glb", "--profile", "vr").returncode, 0)
        self.write(model(1300001), "c.glb")
        run = self.run_game_art("glb", "--scene", "c.glb", "--profile", "vr")
        self.assertEqual(run.returncode, 1)
        self.assertIn("triangles", [l for l in run.stdout.splitlines() if "over the limit" in l][0])
        run = self.run_game_art("glb", "--scene", "a.glb:201", "--profile", "vr", "--json")
        failures = json.loads(run.stdout)["failures"]
        self.assertEqual(run.returncode, 1)
        self.assertEqual(len(failures), 1)
        self.assertIn("draw calls", failures[0])

    def test_a_repeated_scene_option_counts_every_file(self):
        self.write(model(1), "a.glb")
        self.write(model(10), "b.glb")
        run = self.run_game_art("glb", "--scene", "a.glb:2", "--scene", "b.glb", "--profile", "vr", "--json")
        report = json.loads(run.stdout)
        self.assertEqual(report["scene"], {"triangles": 12, "draw_calls": 3}, run.stderr)
        self.assertEqual([entry["path"] for entry in report["files"]], ["a.glb", "b.glb"])

    def test_the_report_names_the_lod_levels_in_the_file(self):
        doc = model(1, 2, 4, 8, 16)
        for node, name in zip(doc["nodes"], ["Sword_LOD2", "Sword_LOD0", "Sword_LOD1.001", "COL_Sword_LOD3",
                                             "Guard"]):
            node["name"] = name
        self.assertEqual(self.glb(doc)[1]["lods"], [0, 1, 2])
        run = self.run_game_art("glb", "a.glb", "--profile", "vr", "--kind", "prop")
        self.assertIn("lods: 0, 1, 2", run.stdout)
        self.assertEqual(self.glb(model(1))[1]["lods"], [])
        run = self.run_game_art("glb", "a.glb", "--profile", "vr", "--kind", "prop")
        self.assertIn("lods: none", run.stdout)

    def test_a_scene_has_no_material_or_texture_limit(self):
        self.write(textured(png(8192, 8192)), "a.glb")
        self.assertEqual(self.run_game_art("glb", "--scene", "a.glb", "--profile", "vr").returncode, 0)

    def test_wrong_arguments_exit_2(self):
        self.write(model(1))
        for args in (["--scene", "a.glb", "--profile", "pc"], ["a.glb", "--profile", "vr"],
                     ["--profile", "vr", "--kind", "prop"], ["a.glb", "--kind", "prop"],
                     ["--scene", "a.glb:0", "--profile", "vr"],
                     ["a.glb", "--scene", "a.glb", "--profile", "vr", "--kind", "prop"]):
            self.assertEqual(self.run_game_art("glb", *args).returncode, 2, args)

    def test_a_broken_glb_is_refused_by_name(self):
        good = pack_glb(model(1))
        bad_index = model(1)
        bad_index["meshes"][0]["primitives"][0]["indices"] = 9
        looped = model(1)
        looped["nodes"][0]["children"] = [0]
        broken = {"empty": b"", "truncated": good[:-8], "header": good[:10], "text": b"not a model at all",
                  "json": good[:20] + b"}" + good[21:], "index": pack_glb(bad_index), "loop": pack_glb(looped),
                  "shape": pack_glb({"nodes": 3}), "version": good[:4] + struct.pack("<I", 1) + good[8:]}
        for label, data in broken.items():
            with self.subTest(label):
                name = self.write(data, f"{label}.glb")
                for args in ([name, "--kind", "prop"], ["--scene", name]):
                    run = self.run_game_art("glb", *args, "--profile", "vr")
                    self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
                    self.assertIn(name, run.stderr)
                    self.assertNotIn("Traceback", run.stderr)

    def test_a_missing_file_is_named(self):
        run = self.run_game_art("glb", "gone.glb", "--profile", "vr", "--kind", "prop")
        self.assertEqual(run.returncode, 2)
        self.assertIn("gone.glb", run.stderr)


# --- the director, model-3d and draw-2d skills, and the art standard ---------------------------------

SKILLS = GAME_ART / "skills"
NEW_SKILLS = ("director", "model-3d", "draw-2d")
SCRIPT_PY = "${CLAUDE_PLUGIN_ROOT}/skills/director/scripts/game_art.py"
KINDS = ("hero character", "creature", "weapon", "prop", "environment kit", "animation set", "texture",
         "icon", "UI frame")
ASSET_HEADER = ["name", "kind", "route", "platform", "status"]


def skill_text(name):
    return (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")


def table_rows(text, header):
    """The cells of each row of the markdown tables whose header is `header`."""
    rows, inside = [], False
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not line.strip().startswith("|"):
            inside = False
        elif [cell.lower() for cell in cells] == header:
            inside = True
        elif inside and not set(line) <= set("|-: "):
            rows.append(cells)
    return rows


class SkillTests(unittest.TestCase):
    def assert_says(self, text, *phrases):
        plain = " ".join(text.split()).lower()
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase.lower(), plain)

    def test_each_new_skill_runs_the_script_from_the_plugin_root(self):
        for name in NEW_SKILLS:
            with self.subTest(name):
                self.assertRegex(skill_text(name), rf"(?m)^name: {name}$")
                self.assertIn(SCRIPT_PY, skill_text(name))

    def test_each_new_skill_has_three_scenarios(self):
        for name in NEW_SKILLS:
            with self.subTest(name):
                data = json.loads((SKILLS / name / "evaluations/baseline-evals.json").read_text(encoding="utf-8"))
                self.assertEqual(data["skill"], name)
                ids = [scenario["id"] for scenario in data["scenarios"]]
                self.assertEqual(len(ids), 3)
                for scenario, suffix in zip(ids, ("-001-happy-path", "-002-gate", "-003-")):
                    self.assertIn(name + suffix, scenario)
                for scenario in data["scenarios"]:
                    self.assertTrue(scenario["query"] and scenario["expected_behavior"])

    def test_the_director_skill_covers_its_steps(self):
        text = skill_text("director")
        self.assert_says(text, "ART.md", "docs/art/assets.md", "one finished asset of each kind",
                         "stop", "`planned`", "`concept`", "`built`", "`checked`", "`approved`", "VR version",
                         "/game-art:model-3d", "/game-art:draw-2d", "/game-art:dcg", "art director", "final approval", "scale", "camera", "budget", "skeleton",
                         "naming", "palette", "defaults", "doctor")

    def test_the_asset_list_has_an_example_row_for_every_kind(self):
        rows = table_rows(skill_text("director"), ASSET_HEADER)
        self.assertEqual([kind for kind in KINDS if kind not in {row[1] for row in rows}], [])

    def test_every_3d_example_row_has_a_vr_version(self):
        rows = table_rows(skill_text("director"), ASSET_HEADER)
        solid = [row for row in rows if row[2] in ("model-3d", "dcg")]
        self.assertGreaterEqual(len(solid), 5)
        self.assertEqual([row for row in solid if "VR" not in row[3]], [])

    def test_the_model_3d_skill_covers_its_steps(self):
        self.assert_says(skill_text("model-3d"), "concept", "art direction", "blender-game-skills", "blender-skills",
                         "blender-image-to-3d", "blender-character-rigging", "blender-animation",
                         "blender-environment-kits", "blender-game-optimization", "blender-texture-baking",
                         "blender-export-pipelines", "retarget", "kit_check", "make_lods",
                         "art/rig/humanoid.blend", "Rigify", "_LOD0", "GLB", "render", "glb", "--profile vr",
                         "ASSETS.md", "install Blender")

    def test_the_draw_2d_skill_does_not_promise_one_preview_scale(self):
        # pixel-draw picks the scale from the size: x16 for 16 px, x10 for 24, x5 for 48
        text = skill_text("draw-2d")
        self.assertNotIn("`preview-x16.png`", text)
        self.assertRegex(text, r"preview-x<\w+>\.png")

    def test_the_draw_2d_skill_covers_its_steps(self):
        self.assert_says(skill_text("draw-2d"), "style brief", "SVG", "pixel", "paint", "at most two images",
                         "edit", "check", "sheet", "1.1.1", "1.4.5", "1.4.11", "real screen", "ASSETS.md",
                         "Antigravity is the agent", "PALETTE", "FRAME", "END", "seamless", "icon", "sprite")


def bash_blocks(name):
    return re.findall(r"(?ms)^```bash\n(.*?)^```", skill_text(name))


def vr_version_script():
    """The bpy script the model-3d skill tells the user to save as art/build/vr_version.py."""
    after = skill_text("model-3d").split("save this as `art/build/vr_version.py`")[1]
    return re.search(r"(?ms)^```python\n(.*?)^```", after).group(1)


ENV_FILE = "art/build/env.sh"
ASSIGNED = re.compile(r"(?:^|;|&&)[ \t]*(?:export[ \t]+)?([A-Za-z_]\w*)=", re.MULTILINE)
USED = re.compile(r"(?<!\\)\$\{?([A-Za-z_]\w*)")
FROM_OUTSIDE = {"CLAUDE_PLUGIN_ROOT", "PWD", "HOME"}


def env_file_block():
    """The block of the model-3d skill that writes the file the other blocks source."""
    blocks = [block for block in bash_blocks("model-3d") if f"cat > {ENV_FILE}" in block]
    assert len(blocks) == 1, "one block of the model-3d skill writes " + ENV_FILE
    return blocks[0]


class ShellBlockTests(unittest.TestCase):
    """Shell variables do not survive between tool calls, so every block stands on its own."""

    def test_every_block_defines_or_sources_what_it_uses(self):
        missing = []
        for name in NEW_SKILLS:
            for number, block in enumerate(bash_blocks(name), 1):
                defined, shared = set(FROM_OUTSIDE), set()
                if name == "model-3d" and f"cat > {ENV_FILE}" in "".join(bash_blocks(name)):
                    body = env_file_block().split("<<EOF\n", 1)[1].split("\nEOF", 1)[0]
                    shared = set(ASSIGNED.findall(body))
                for line in block.splitlines():
                    defined |= set(ASSIGNED.findall(line))
                    if re.match(rf"\. {ENV_FILE}$", line):
                        defined |= shared
                    missing += [f"{name} block {number}: ${used}: {line}" for used in USED.findall(line)
                                if used not in defined]
        self.assertEqual(missing, [], "\n".join(missing[:20]))

    def test_the_setup_block_writes_a_file_that_gives_the_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / "python3"
            fake.write_text('#!/bin/sh\n[ "$2" = upstream ] && echo "/cache dir/$3/skills"\nexit 0\n',
                            encoding="utf-8")
            fake.chmod(0o755)
            env = {"PATH": f"{folder}{os.pathsep}{os.environ['PATH']}", "CLAUDE_PLUGIN_ROOT": "/plugin"}
            script = env_file_block() + (f'unset S I3D RUN BS BLENDER_BIN BLENDER_EXE\n. {ENV_FILE}\n'
                                         'printf "%s\\n" "$S" "$I3D" "$RUN" "$BS" "$BLENDER_BIN" "$BLENDER_EXE"\n')
            run = subprocess.run(["bash", "-eu", "-c", script], cwd=folder, env=env, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            values = run.stdout.splitlines()[-6:]
            self.assertEqual(values[:4], [
                "/plugin/skills/director/scripts/game_art.py",
                "/cache dir/blender-game-skills/skills/blender-image-to-3d",
                "/cache dir/blender-skills/skills/blender-core/scripts/run_in_blender.py",
                "/cache dir/blender-skills/skills"])
            self.assertEqual(values[4], values[5])
            self.assertTrue(values[4])


class EnvFileWithoutFetchTests(unittest.TestCase):
    """art/build/env.sh is written even when an upstream set cannot be fetched (offline)."""

    def test_the_env_file_is_written_and_empty_where_a_set_is_missing(self):
        cases = {"both fetched": (), "game skills missing": ("blender-game-skills",),
                 "skills missing": ("blender-skills",), "both missing": ("blender-game-skills", "blender-skills")}
        for label, failing in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as folder:
                fake = Path(folder) / "python3"
                fake.write_text("#!/bin/sh\n" + "".join(f'[ "$3" = {name} ] && exit 1\n' for name in failing)
                                + 'echo "/cache dir/$3/skills"\nexit 0\n', encoding="utf-8")
                fake.chmod(0o755)
                env = {"PATH": f"{folder}{os.pathsep}{os.environ['PATH']}", "CLAUDE_PLUGIN_ROOT": "/plugin"}
                script = env_file_block() + (f"unset S I3D RUN BS VIEWS\n. {ENV_FILE}\n"
                                             'printf "%s\\n" "S=$S" "I3D=${I3D-}" "RUN=${RUN-}" "BS=${BS-}" '
                                             '"VIEWS=$VIEWS"\n')
                run = subprocess.run(["bash", "-eu", "-c", script], cwd=folder, env=env, capture_output=True,
                                     text=True)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertTrue((Path(folder) / ENV_FILE).is_file())
                skills = "/cache dir/blender-skills/skills"
                game = "/cache dir/blender-game-skills/skills"
                has_game = "blender-game-skills" not in failing
                has_skills = "blender-skills" not in failing
                self.assertEqual(run.stdout.splitlines()[-5:], [
                    "S=/plugin/skills/director/scripts/game_art.py",
                    f"I3D={game + '/blender-image-to-3d' if has_game else ''}",
                    f"RUN={skills + '/blender-core/scripts/run_in_blender.py' if has_skills else ''}",
                    f"BS={skills if has_skills else ''}",
                    "VIEWS=/plugin/skills/model-3d/scripts/render_views.py"])


class ModelCommandTests(unittest.TestCase):
    """The model-3d skill's commands against what the pinned upstream scripts do."""

    def commands(self, tool):
        joined = [line for block in bash_blocks("model-3d") for line in block.replace("\\\n", " ").splitlines()]
        return [line for line in joined if f"--tool {tool} " in line]

    def test_loop_check_names_the_action_as_retarget_does(self):
        check = self.commands("loop_check")
        self.assertEqual(len(check), 1)
        self.assertIn('--action "Rig|CH_Knight_Walk_loop"', check[0])

    def test_rigify_commands_carry_the_arguments_the_script_requires(self):
        commands = self.commands("rigify_build")
        self.assertGreaterEqual(len(commands), 2)
        for line in commands:
            with self.subTest(line):
                self.assertIn(" --save ", line)
                if "--generate" in line:
                    self.assertIn("--metarig META_", line)
                if "--game-skeleton" in line:
                    self.assertTrue("--generate" in line or "--rig " in line)
        self.assertTrue(any("--game-skeleton" in line for line in commands))

    def test_hidden_lods_are_shown_before_the_export(self):
        export = [block for block in bash_blocks("model-3d") if "export_delivery.py" in block and "--split-lods" in block]
        self.assertTrue(export)
        for block in export:
            if "-vr" not in block:
                self.assertIn("show_lods.py", block.split("export_delivery.py")[0])
        self.assertIn("lods: 0, 1, 2", skill_text("model-3d"))


ART_SECTIONS = ["World", "Style", "Scale", "Camera", "Palette", "Lighting", "Silhouettes", "Materials", "Animation",
                "Platforms and budgets", "Naming", "Folders"]
# The word the user does not want, spelled apart so that a search for it over the repository stays empty.
UNWANTED = "bib" + "le"


def art_direction_skeleton():
    """The markdown block the director skill gives for ART.md."""
    after = skill_text("director").split("`ART.md`:")[1]
    return re.search(r"(?ms)^```markdown\n(.*?)^```", after).group(1)


class ArtDirectionTests(unittest.TestCase):
    """ART.md holds the world, DESIGN.md holds the screens; one home per fact."""

    def section(self, title):
        return " ".join(art_direction_skeleton().split(f"\n## {title}\n")[1].split("\n## ")[0].split())

    def test_no_document_is_called_by_the_unwanted_word(self):
        named = [rel for rel in tracked_live_files() if UNWANTED in (ROOT / rel).read_text(encoding="utf-8").lower()]
        named += [str(p.relative_to(ROOT)) for p in (ROOT / "docs/specs/game-art").glob("*.md")
                  if UNWANTED in p.read_text(encoding="utf-8").lower()]
        self.assertEqual(named, [])

    def test_the_skeleton_has_the_sections_in_order(self):
        self.assertEqual(re.findall(r"(?m)^## (.+)$", art_direction_skeleton()), ART_SECTIONS)

    def test_each_section_says_what_to_fill_in(self):
        wanted = {"World": ("3d", "2d", "pixel characters in a 3d world"),
                  "Style": ("mood", "references", "realistic", "do", "never"), "Scale": ("1 unit = 1 m",),
                  "Camera": ("eye height",), "Palette": ("token name", "DESIGN.md", "never copied"),
                  "Lighting": ("light", "fog", "time of day"), "Silhouettes": ("hero", "enemy", "loot", "afar"),
                  "Materials": ("metal", "roughness", "wear", "texel density"),
                  "Animation": ("style", "art/rig/humanoid.blend"), "Platforms and budgets": ("| vr | 10,000 |",),
                  "Naming": ("SOCKET_<role>",), "Folders": ("ASSETS.md",)}
        for title, phrases in wanted.items():
            text = self.section(title).lower()
            for phrase in phrases:
                with self.subTest(section=title, phrase=phrase):
                    self.assertIn(phrase.lower(), text)

    def test_the_standard_states_the_split_once(self):
        plain = " ".join(ART.read_text(encoding="utf-8").split())
        for phrase in ("drawn flat on the screen", "in the world and lit", "one home per fact"):
            with self.subTest(phrase):
                self.assertEqual(plain.lower().count(phrase), 1)
        for phrase in ("DESIGN.md", "ART.md", "https://github.com/google-labs-code/design.md", "alpha",
                       "exact in UI", "base colour", "running game"):
            with self.subTest(phrase):
                self.assertIn(phrase, plain)

    def test_draw_2d_reads_design_md_for_ui_and_icons_else_the_art_direction(self):
        step = " ".join(section_of("draw-2d", "## Step 1", "## Step 2").split())
        self.assertRegex(step, r"UI and icons[^.]*`DESIGN\.md`[^.]*when it exists[^.]*otherwise[^.]*ART\.md")

    def test_the_director_knows_design_md_but_does_not_require_or_create_it(self):
        steps = " ".join(section_of("director", "## Step 1", "## Step 3").split())
        for phrase in ("DESIGN.md", "not required", "unless the user asks"):
            with self.subTest(phrase):
                self.assertIn(phrase, steps)


UPSTREAM_HEADER = ["project", "author", "licence", "commit", "commit date", "added", "use", "what we use"]
IDEAS_HEADER = ["source", "author", "page date", "read", "what we took"]
HEX40 = r"[0-9a-f]{40}"
LINK = r"\[[^\]]+\]\(https://[^)]+\)"


def real_date(text):
    """True for a whole YYYY-MM-DD that is a calendar date (no leading or trailing text)."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


class UpstreamTableTests(unittest.TestCase):
    """The form of every row: the table may grow without a change to this test."""

    def setUp(self):
        self.rows = table_rows(ART.read_text(encoding="utf-8"), UPSTREAM_HEADER)
        self.assertTrue(self.rows)

    def test_each_row_has_every_field_in_its_form(self):
        for row in self.rows:
            with self.subTest(project=row[0]):
                self.assertEqual(len(row), 8, row)
                self.assertTrue(all(row), row)
                self.assertTrue(re.match(LINK, row[0]), row[0])
                self.assertTrue(real_date(row[4]), row[4])
                self.assertTrue(real_date(row[5]), row[5])
                self.assertIn(row[6], ("run", "idea"))
                self.assertRegex(row[3].strip("`"), HEX40)

    def test_the_run_commits_are_the_pins_of_the_script(self):
        pins = set(re.findall(r"\b[0-9a-f]{40}\b", SCRIPT.read_text(encoding="utf-8")))
        run = {row[3].strip("`") for row in self.rows if row[6] == "run"}
        self.assertTrue(run)
        self.assertEqual(run, pins)


class IdeasTableTests(unittest.TestCase):
    """The form of every row. A new idea needs no change to this test."""

    def setUp(self):
        self.rows = table_rows(ART.read_text(encoding="utf-8"), IDEAS_HEADER)

    def test_each_idea_row_has_every_field_in_its_form(self):
        for row in self.rows:
            with self.subTest(source=row[0]):
                self.assertEqual(len(row), 5, row)
                self.assertTrue(all(row), row)
                self.assertTrue(re.match(LINK, row[0]), row[0])
                self.assertTrue(row[2] == "undated" or real_date(row[2]), row[2])
                self.assertTrue(real_date(row[3]), row[3])


class GameArtDocsTests(unittest.TestCase):
    def test_plugins_page_lists_the_new_skills(self):
        text = (ROOT / "docs/plugins.md").read_text(encoding="utf-8")
        for name in NEW_SKILLS:
            self.assertIn(f"`/game-art:{name}`", text)
        self.assertNotIn("ships no rendering code", text)

    def test_the_plugins_tree_uses_the_same_dash_as_its_lines(self):
        section = (ROOT / "docs/plugins.md").read_text(encoding="utf-8").split("## game-art:", 1)[1]
        tree = section.split("```", 2)[1]
        skills_line = next(line for line in tree.splitlines() if line.strip().startswith("skills/<name>/SKILL.md"))
        self.assertIn("\u2014 12 slash commands", skills_line)
        self.assertNotIn(": 10", skills_line)
        for line in tree.splitlines():
            if line.startswith("  "):
                self.assertIn("\u2014", line)


RENDER_VIEWS = SKILLS / "model-3d/scripts/render_views.py"


def load_render_views():
    spec = importlib.util.spec_from_file_location("render_views_script", RENDER_VIEWS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RenderViewsTests(unittest.TestCase):
    """The parts of render_views.py that need no bpy."""

    def test_it_loads_without_bpy(self):
        load_render_views()
        self.assertNotIn("bpy", sys.modules)

    def test_arguments_are_those_after_the_double_dash(self):
        views = load_render_views()
        for argv in (["blender", "-b", "-P", "render_views.py", "--", "a.glb", "out"],
                     ["render_views.py", "--", "a.glb", "out"]):
            args = views.parse_args(argv)
            self.assertEqual((args.file, args.out_dir, args.size), ("a.glb", "out", 768))
        self.assertEqual(views.parse_args(["x", "--", "a.glb", "out", "--size", "512"]).size, 512)

    def test_wrong_arguments_exit_2(self):
        views = load_render_views()
        for argv in (["x"], ["x", "--", "a.glb"], ["x", "--", "a.glb", "out", "--size", "0"],
                     ["x", "--", "a.glb", "out", "--size", "big"]):
            with self.subTest(argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    views.parse_args(argv)
                self.assertEqual(raised.exception.code, 2)

    def test_higher_lods_colliders_and_their_children_are_left_out(self):
        views = load_render_views()
        parents = {"Body_LOD0": None, "Body_LOD1": None, "Body_LOD2.001": None, "Hat": "Body_LOD1", "Gem": None,
                   "COL_body": None, "UCX_box": None, "wall-colonly": None, "Lamp": "COL_body",
                   "Strap": "Body_LOD0"}
        self.assertEqual(views.left_out(parents), {"Body_LOD1", "Body_LOD2.001", "Hat", "COL_body", "UCX_box",
                                                   "wall-colonly", "Lamp"})
        self.assertEqual(views.left_out({"A_LOD1": None, "A_LOD2": None}), {"A_LOD2"})

    def test_the_camera_distance_puts_the_outermost_point_on_the_edge(self):
        views = load_render_views()
        # points are (right, up, away from the camera) from the centre of the bounds
        self.assertAlmostEqual(views.camera_distance([(1, 0, 0), (0, -2, 0)], 0.5), 4.0)
        self.assertAlmostEqual(views.camera_distance([(1, 0, -3), (0, 0, 3)], 0.5), 5.0)

    def test_the_pictures_of_two_assets_have_different_names(self):
        # a contact sheet labels each picture with its file name only
        views = load_render_views()

        class Vec(list):
            z = 0.0
            def __add__(self, other): return self
            def __sub__(self, other): return Vec([1.0, 1.0, 1.0])
            def __truediv__(self, other): return self
            def dot(self, other): return 0.0

        bpy, mathutils = mock.MagicMock(), mock.MagicMock()
        mathutils.Vector = Vec
        names = []
        with mock.patch.dict(sys.modules, {"bpy": bpy, "mathutils": mathutils}), \
                mock.patch.multiple(views, load=mock.DEFAULT, direction=mock.DEFAULT,
                                    camera_distance=mock.Mock(return_value=1.0),
                                    world_points=mock.Mock(return_value=[Vec([0.0, 0.0, 0.0])]),
                                    studio_scene=mock.Mock(return_value=(mock.MagicMock(), mock.MagicMock()))), \
                tempfile.TemporaryDirectory() as folder:
            for glb in ("assets/PR_Chest.glb", "assets/WP_Sword_VR.glb"):
                printed = io.StringIO()
                with contextlib.redirect_stdout(printed):
                    views.render(glb, folder, 64)
                names += [os.path.basename(line) for line in printed.getvalue().splitlines()]
        self.assertEqual(len(set(names)), 6, names)
        self.assertIn("PR_Chest-front.png", names)
        self.assertIn("WP_Sword_VR-three_quarter.png", names)

    def test_the_three_views(self):
        self.assertEqual(list(load_render_views().VIEWS), ["front", "side", "three_quarter"])

    def test_a_missing_or_unreadable_file_is_said_plainly(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "text.glb").write_text("not a model", encoding="utf-8")
            for name in ("gone.glb", "text.glb"):
                with self.subTest(name):
                    run = subprocess.run([sys.executable, str(RENDER_VIEWS), "--", name, "out"], cwd=folder,
                                         capture_output=True, text=True, timeout=60)
                    self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
                    self.assertIn(name, run.stderr)
                    self.assertNotIn("Traceback", run.stderr)
                    self.assertFalse((Path(folder) / "out").exists())


def section_of(name, start, end):
    """The words of one part of a skill, from `start` up to `end` (whitespace collapsed)."""
    return " ".join(skill_text(name).split(start, 1)[1].split(end, 1)[0].split())


class NoPaintedConceptTests(unittest.TestCase):
    """Without agy there is no painted concept: a written brief or the user's own picture stands in."""

    def test_model_3d_step_one_takes_a_brief_or_a_picture_without_agy(self):
        step = section_of("model-3d", "## Step 1", "## Step 2")
        for phrase in ("art/<Name>/ref/brief.md", "silhouette", "parts", "sizes", "materials", "colours",
                       "reference picture", "agy", "yes"):
            self.assertIn(phrase, step)

    def test_director_step_four_takes_the_brief_or_a_picture_without_agy(self):
        step = section_of("director", "## Step 4", "## Step 5")
        for phrase in ("art/<Name>/ref/brief.md", "silhouette", "reference picture", "agy", "yes"):
            self.assertIn(phrase, step)

    def test_the_vr_version_looks_at_hard_surface_edges_after_a_reduction(self):
        step = section_of("model-3d", "**VR version.**", "```python")
        sentences = re.split(r"(?<=\.) ", step)
        self.assertTrue(any("hard-surface" in s and "tear" in s and "by hand" in s for s in sentences), step)


def alive(pid):
    """True for a process that runs, or is stopped; a zombie that has exited does not count."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


# A long-running upstream tool that starts a child of its own and writes both pids to FAKE_MARK.
LONG = """
import os, signal, subprocess, sys, time
if os.environ.get("FAKE_IGNORE_TERM"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
with open(os.environ["FAKE_MARK"], "w") as mark:
    mark.write(f"{os.getpid()} {child.pid}\\n")
time.sleep(600)
"""


class StopTests(ScriptCase):
    """SIGTERM and Ctrl-C stop the upstream tool game_art started, and the tool's children, then exit 143 or 130."""

    def setUp(self):
        super().setUp()
        self.mark = self.tmp / "mark.txt"
        path = self.bin / "uvx"
        path.write_text(f"#!{sys.executable}\n{LONG}", encoding="utf-8")
        path.chmod(0o755)
        self.addCleanup(self.kill_leftovers)

    def kill_leftovers(self):
        if self.mark.exists():
            for pid in self.mark.read_text(encoding="utf-8").split():
                with contextlib.suppress(OSError):
                    os.kill(int(pid), signal.SIGKILL)

    def tool_pids(self):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self.mark.exists() and self.mark.read_text(encoding="utf-8").endswith("\n"):
                return [int(pid) for pid in self.mark.read_text(encoding="utf-8").split()]
            time.sleep(0.05)
        self.fail("the fake tool never started")

    def launch(self, ignore=(), **env):
        """Start game_art on the fake tool; `ignore` lists the signals it starts with ignored, as nohup does."""
        def ignore_signals():
            for number in ignore:
                signal.signal(number, signal.SIG_IGN)
        process = subprocess.Popen([sys.executable, str(SCRIPT), "pixel", "--grid", "p.txt", "--out-dir", "o"],
                                   env=dict(self.env, FAKE_MARK=str(self.mark), **env), cwd=str(self.tmp),
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, preexec_fn=ignore_signals)
        tool, child = self.tool_pids()
        return process, tool, child

    def stop(self, number, **env):
        process, tool, child = self.launch(**env)
        process.send_signal(number)
        _, err = process.communicate(timeout=60)
        return process.returncode, tool, child, err

    def assert_stays_ignored(self, number):
        """A signal game_art was started with ignored does not stop the tool; SIGTERM still does."""
        process, tool, child = self.launch(ignore=(number,))
        try:
            process.send_signal(number)
            time.sleep(1)
            self.assertIsNone(process.poll(), f"game_art stopped on signal {number}, which it started with ignored")
            self.assertTrue(alive(tool), "the tool stopped on a signal game_art should ignore")
        finally:
            process.send_signal(signal.SIGTERM)
            process.communicate(timeout=60)
        self.assert_gone(tool, child)

    def assert_gone(self, *pids):
        for pid in pids:
            deadline = time.monotonic() + 5
            while alive(pid) and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertFalse(alive(pid), f"process {pid} is still running")

    def test_sigterm_stops_the_tool_and_its_children_and_exits_143(self):
        code, tool, child, err = self.stop(signal.SIGTERM)
        self.assertEqual(code, 143, err)
        self.assertNotIn("Traceback", err)
        self.assert_gone(tool, child)

    def test_ctrl_c_stops_the_tool_and_its_children_and_exits_130(self):
        code, tool, child, err = self.stop(signal.SIGINT)
        self.assertEqual(code, 130, err)
        # The fake tool prints its own KeyboardInterrupt traceback on the shared stderr; game_art's file must not appear.
        self.assertNotIn(str(SCRIPT), err)
        self.assert_gone(tool, child)

    def test_a_tool_that_ignores_sigterm_is_killed_after_a_grace_period(self):
        code, tool, child, err = self.stop(signal.SIGTERM, FAKE_IGNORE_TERM="1")
        self.assertEqual(code, 143, err)
        self.assert_gone(tool, child)

    def test_sighup_stops_the_tool_and_its_children_and_exits_129(self):
        # The children have a session of their own, so a closed terminal reaches only game_art: it must stop them.
        code, tool, child, err = self.stop(signal.SIGHUP)
        self.assertEqual(code, 129, err)
        self.assertNotIn("Traceback", err)
        self.assert_gone(tool, child)

    def test_sighup_left_ignored_at_start_does_not_stop_the_tool(self):
        self.assert_stays_ignored(signal.SIGHUP)

    def test_ctrl_c_left_ignored_at_start_does_not_stop_the_tool(self):
        self.assert_stays_ignored(signal.SIGINT)


class GroupSignalTests(unittest.TestCase):
    """On macOS killpg answers EPERM for a group that holds only zombies: that group is gone, not an error."""

    def setUp(self):
        self.game_art = load_game_art()

    def test_group_alive_treats_permission_denied_as_gone(self):
        denied = PermissionError(1, "Operation not permitted")
        with mock.patch.object(self.game_art.os, "killpg", side_effect=denied):
            self.assertFalse(self.game_art.group_alive(4242))

    def test_send_to_group_ignores_permission_denied(self):
        denied = PermissionError(1, "Operation not permitted")
        with mock.patch.object(self.game_art.os, "killpg", side_effect=denied) as killpg:
            self.game_art.send_to_group(4242, signal.SIGTERM)
        killpg.assert_called_once_with(4242, signal.SIGTERM)

    def test_probe_treats_permission_denied_on_timeout_as_no_answer(self):
        real_killpg = os.killpg

        def denied(group, number):
            real_killpg(group, number)  # really kill the probe, so that no process is left behind
            raise PermissionError(1, "Operation not permitted")

        with mock.patch.object(self.game_art.os, "killpg", side_effect=denied):
            answer = self.game_art.probe([sys.executable, "-c", "import time; time.sleep(60)"], 0.5)
        self.assertIsNone(answer)


class WithoutBlenderTests(unittest.TestCase):
    """The model-3d and director skills when only the bpy package is there."""

    def test_the_env_file_names_the_render_script(self):
        body = env_file_block()
        self.assertIn('VIEWS="${CLAUDE_PLUGIN_ROOT}/skills/model-3d/scripts/render_views.py"', body)
        self.assertIn('VIEWS="$VIEWS"', body)

    def test_the_sample_script_saves_a_blend_file_for_the_vr_step(self):
        text = skill_text("model-3d")
        step = text.split("## Step 4")[1].split("## Step 5")[0]
        self.assertIn("save_as_mainfile", step)
        self.assertNotIn("LOW", step)
        self.assertIn('"$PWD/art/WP_Sword/WP_Sword.blend"', step)
        self.assertNotIn("Renders need Blender", text)
        self.assertIn('blend "$VIEWS" -- assets/WP_Sword.glb', step)

    def test_the_vr_version_is_exported_and_rendered_without_blender(self):
        blocks = [block for block in bash_blocks("model-3d")
                  if "vr_version.py" in block and "art/WP_Sword/WP_Sword.blend" in block]
        self.assertEqual(len(blocks), 1)
        self.assertNotIn("BLENDER_BIN", blocks[0])
        self.assertNotIn("export_delivery.py", blocks[0])
        for phrase in ('"$PWD/assets/WP_Sword_VR.glb"', 'blend "$VIEWS" -- assets/WP_Sword_VR.glb'):
            self.assertIn(phrase, blocks[0])

    def test_no_upstream_script_is_given_to_blend(self):
        lines = [line for block in bash_blocks("model-3d") for line in block.replace("\\\n", " ").splitlines()]
        via_blend = [line for line in lines if re.search(r'"\$S" blend ', line)]
        self.assertTrue(via_blend)
        for line in via_blend:
            with self.subTest(line):
                for upstream in ("$I3D", "$BS", "$RUN", "$BGS", "export_delivery", "roundtrip", "init_master"):
                    self.assertNotIn(upstream, line)

    def test_the_skill_says_upstream_scripts_need_an_installed_blender(self):
        plain = " ".join(skill_text("model-3d").split())
        self.assertIn("upstream scripts need an installed Blender", plain)

    def test_the_bpy_exporter_writes_the_glb_with_animations_and_visible_objects(self):
        text = skill_text("model-3d")
        step = text.split("## Step 5")[1].split("**Look.**")[0]
        self.assertIn("export_scene.gltf", step)
        self.assertIn("export_animations=True", step)
        self.assertIn("use_visible=True", step)

    def test_the_vr_version_reduces_the_low_collection_or_all_scene_meshes(self):
        script = vr_version_script()
        self.assertIn('low = bpy.data.collections.get("LOW")', script)
        self.assertIn("low.all_objects", script)
        self.assertIn("bpy.context.scene.objects", script)
        self.assertNotIn("visible_get", script)

    def test_the_vr_version_unhides_each_mesh_it_reduces(self):
        script = vr_version_script()
        self.assertIn("hide_set(False)", script)
        self.assertIn("obj.hide_viewport = False", script)
        self.assertIn("obj.hide_render = False", script)
        self.assertLess(script.index("hide_set(False)"), script.index("modifier_apply"))

    def test_the_vr_glb_keeps_only_low_meshes_and_armatures_when_low_exists(self):
        script = vr_version_script()
        glb = script.split("if glb:")[1]
        self.assertIn('"ARMATURE"', glb)
        self.assertIn("hide_set(True)", glb)
        self.assertIn("use_visible=True", glb)
        self.assertLess(glb.index("hide_set(True)"), glb.index("export_scene.gltf"))

    def test_the_director_marks_blocked_rows_and_goes_on(self):
        plain = " ".join(skill_text("director").split())
        self.assertIn("`blocked`", plain)
        self.assertRegex(plain, r"`blocked[^`]*`[^.]*reason|reason[^.]*`blocked")
        self.assertIn("go on with the next kind", plain)


def connect_step(text):
    return text.split("\n## Step 8: Connect the pipeline (optional)\n")[1].split("\n## ")[0]


def standard_block(text):
    """The one markdown block of step 8, without the indent of its fence."""
    blocks = re.findall(r"(?ms)^([ \t]*)```markdown\n(.*?)^\1```[ \t]*$", connect_step(text))
    assert len(blocks) == 1, f"{len(blocks)} markdown blocks in step 8"
    indent, body = blocks[0]
    return "\n".join(line[len(indent):] for line in body.splitlines())


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.text = skill_text("game-art-init")

    def test_the_step_holds_a_standard_with_three_stage_rules(self):
        standard = standard_block(self.text)
        self.assertRegex(standard, r"(?m)^# Game art$")
        rules = standard.split("\n## Stage rules\n")[1]
        self.assertEqual(re.findall(r"(?m)^- \*\*(\w+)\*\*:", rules), ["Spec", "Plan", "Publish"])
        for phrase in ("no new art", "one task per asset", "placeholder", "picture"):
            self.assertIn(phrase, " ".join(rules.split()))

    def test_it_writes_only_after_a_yes_and_changes_only_after_a_yes(self):
        step = " ".join(connect_step(self.text).split())
        for phrase in ("`docs/standards/`", "`game-art.md`", "`## Stage rules`", "full text",
                       "Write it only after a yes", "show a diff", "Change nothing without a yes",
                       "docs index", "Deleting the file disconnects"):
            self.assertIn(phrase, step)

    def test_an_identical_file_is_up_to_date_and_nothing_is_asked(self):
        step = " ".join(connect_step(self.text).split())
        self.assertRegex(step, r"(?i)identical[^.]*up to date[^.]*stop")
        self.assertLess(step.index("up to date"), step.index("Write it only after a yes"))

    def test_the_kind_of_the_check_is_given_for_creatures(self):
        standard = " ".join(standard_block(self.text).split())
        self.assertIn("any other living thing a creature", standard)
        self.assertIn("--kind <kind>", standard)
        self.assertIn("`--kind` is `character` for characters and creatures, `prop` for the rest.", standard)

    def test_a_kind_without_an_approved_example_gets_a_blocked_row_and_no_task(self):
        standard = " ".join(standard_block(self.text).split())
        self.assertIn("gets no task, only a row `blocked: needs an approved first example`", standard)

    def test_an_animation_task_lists_its_clips(self):
        standard = " ".join(standard_block(self.text).split())
        self.assertIn("For animations the task lists the clips that the report must name.", standard)

    def test_every_route_of_the_asset_list_has_a_skill_file(self):
        standard = standard_block(self.text)
        for route in ("model-3d", "draw-2d", "dcg"):
            self.assertIn("${CLAUDE_PLUGIN_ROOT}/skills/%s/SKILL.md" % route, standard)

    def test_a_plugin_install_says_where_the_files_are_in_the_plugin(self):
        step = " ".join(connect_step(self.text).split())
        self.assertIn("`skills/<name>/SKILL.md`", step)
        self.assertIn("`skills/director/scripts/game_art.py`", step)

    def test_it_names_no_pipeline(self):
        self.assertNotRegex(self.text, r"(?i)sdd")

    def test_a_plugin_install_does_not_write_a_path_outside_the_repository(self):
        step = " ".join(connect_step(self.text).split())
        self.assertIn("outside the repository", step)
        self.assertIn("full path", step)

    def test_the_flag_and_the_description_cover_the_step_alone(self):
        self.assertIn("/game-art:game-art-init --connect", self.text)
        description = re.search(r"(?m)^description: (.*)$", self.text).group(1)
        self.assertIn("pipeline", description)
        self.assertIn("--connect", description)
        self.assertNotIn("Does not trigger on a project that already has the sensor", description)
        self.assertIn("steps 1 to 7", " ".join(self.text.split()).lower())


class FlatInstallTests(unittest.TestCase):
    def test_the_installed_skills_name_a_script_that_is_there(self):
        with tempfile.TemporaryDirectory() as target:
            subprocess.run(["git", "init", "-q", target], check=True)
            run = subprocess.run(["bash", str(ROOT / "scripts/install-skills.sh"), "--with-game-art", target],
                                 capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            for name in NEW_SKILLS:
                with self.subTest(name):
                    skill = Path(target) / f".claude/skills/game-art-{name}/SKILL.md"
                    text = skill.read_text(encoding="utf-8")
                    paths = set(re.findall(r"[\w./-]*game_art\.py", text)) - {"game_art.py"}
                    self.assertEqual(paths, {".claude/skills/game-art-director/scripts/game_art.py"})
                    self.assertTrue((Path(target) / paths.pop()).is_file())
            model = (Path(target) / ".claude/skills/game-art-model-3d/SKILL.md").read_text(encoding="utf-8")
            paths = set(re.findall(r"[\w./-]*render_views\.py", model)) - {"render_views.py"}
            self.assertEqual(paths, {".claude/skills/game-art-model-3d/scripts/render_views.py"})
            self.assertTrue((Path(target) / paths.pop()).is_file())

    def test_every_path_in_the_installed_standard_is_there(self):
        with tempfile.TemporaryDirectory() as target:
            subprocess.run(["git", "init", "-q", target], check=True)
            run = subprocess.run(["bash", str(ROOT / "scripts/install-skills.sh"), "--with-game-art", target],
                                 capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            text = (Path(target) / ".claude/skills/game-art-init/SKILL.md").read_text(encoding="utf-8")
            self.assertNotIn("${CLAUDE_PLUGIN_ROOT}", text)
            paths = {p.rstrip(".") for p in re.findall(r"\.claude/[\w./-]+", standard_block(text))}
            self.assertEqual(paths, {".claude/skills/game-art-dcg/SKILL.md",
                                     ".claude/skills/game-art-director/SKILL.md",
                                     ".claude/skills/game-art-director/scripts/game_art.py",
                                     ".claude/skills/game-art-draw-2d/SKILL.md",
                                     ".claude/skills/game-art-level/SKILL.md",
                                     ".claude/skills/game-art-model-3d/SKILL.md",
                                     ".claude/skills/game-art-pixel-character/SKILL.md",
                                     ".claude/skills/game-art-scene-look/SKILL.md"})
            for path in sorted(paths):
                self.assertTrue((Path(target) / path).is_file(), path)

    def test_the_pixel_character_script_is_found_in_a_flat_install(self):
        with tempfile.TemporaryDirectory() as target, tempfile.TemporaryDirectory() as cache:
            subprocess.run(["git", "init", "-q", target], check=True)
            run = subprocess.run(["bash", str(ROOT / "scripts/install-skills.sh"), "--with-game-art", target],
                                 capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            flat = Path(target)
            script = flat / ".claude/skills/game-art-pixel-character/scripts/character.py"
            self.assertTrue(script.is_file())
            run = subprocess.run([sys.executable, str(flat / ".claude/skills/game-art-director/scripts/game_art.py"),
                                  "--dry-run", "character", "cut", "p.png", "--body", "studio_64", "--out", "o.png"],
                                 cwd=target, env=dict(os.environ, XDG_CACHE_HOME=cache, HOME=cache),
                                 capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn(f"{script} --tools", run.stdout)


CHINESE = r"[\u3000-\u303f\u3400-\u9fff\uf900-\ufaff\uff00-\uffef]"


def upstream_page(payload):
    """The parts of upstream's viewer page that hold text, each with a Chinese character, around a map payload."""
    return """<html lang="zh-CN"><head><title>HD-2D \u6587</title></head><body>
<nav><button id="overview">\u6587</button><button id="walk">\u6587</button><button id="route">\u6587</button>\
<select id="places" aria-label="\u6587"></select><button id="home">\u6587</button></nav>
<footer><span>WASD / \u6587</span><span>Shift \u6587</span></footer>
<div id="message">\u6587</div>
<script type="application/json" id="payload">PAYLOAD</script><script type="module">
document.title=w.name+' \u6587'
try{render()}catch(e){$('message').textContent='\u6587 WebGL 2';throw e}
tour=null;$('route').classList.remove('on');$('route').textContent='\u6587'
$('places').add(new Option('\u6587',''))
$('route').textContent='\u6587 '+(which+1)+'/'+routes.length;$('route').classList.add('on')
if(!next){stop();$('message').textContent='\u6587';$('message').hidden=false;break}
</script></body></html>
""".replace("PAYLOAD", payload)


class LevelRegressionTests(ScriptCase):
    def setUp(self):
        super().setUp()
        self.fake("node")
        self.folder = cache_upstream(self, "hd2d-world-builder", *(
            f"{HD2D_SCRIPTS}/{name}" for name in ("check-world.mjs", "check-views.mjs")))
        (self.tmp / "world.json").write_text("{}", encoding="utf-8")
        (self.tmp / "routes.json").write_text("[[[0,0,0],[1,0,0]]]", encoding="utf-8")

    def script(self, name):
        return str(self.folder / HD2D_SCRIPTS / name)

    def node_argv(self):
        calls = [c for c in self.calls() if c["prog"] == "node" and c["argv"] != ["--version"]]
        self.assertEqual(len(calls), 1, calls)
        return calls[0]["argv"]

    def test_check_runs_upstream_when_the_cache_is_reached_through_a_symlink(self):
        link = self.tmp / "linked-cache"
        link.symlink_to(self.tmp / "cache")
        run = self.run_game_art("level", "check", "world.json", "routes.json", XDG_CACHE_HOME=str(link))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.node_argv(), [self.script("check-world.mjs"), "world.json", "routes.json"])
        self.assertIn("upstream report", run.stdout)

    def test_views_runs_upstream_when_the_cache_is_reached_through_a_symlink(self):
        link = self.tmp / "linked-cache"
        link.symlink_to(self.tmp / "cache")
        run = self.run_game_art("level", "views", "world.json", XDG_CACHE_HOME=str(link))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.node_argv(), [self.script("check-views.mjs"), "world.json"])

    def test_check_fails_when_upstream_prints_nothing(self):
        run = self.run_game_art("level", "check", "world.json", "routes.json", FAKE_REPORT="")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertIn("printed no report", run.stderr)
        self.assertIn("not checked", run.stderr)

    def test_check_reads_a_world_and_routes_saved_with_a_byte_order_mark(self):
        (self.tmp / "world.json").write_bytes(b"\xef\xbb\xbf{}")
        (self.tmp / "routes.json").write_bytes(b"\xef\xbb\xbf[[[0,0,0],[1,0,0]]]")
        run = self.run_game_art("level", "check", "world.json", "routes.json")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.node_argv(), [self.script("check-world.mjs"), "world.json", "routes.json"])

    def preview(self, page):
        cache_upstream(self, "hd2d-world-builder", f"{HD2D_SCRIPTS}/blockout.mjs")
        run = self.run_game_art("level", "preview", "world.json", "preview-1", FAKE_PAGE=page)
        return run, (self.tmp / "preview-1/index.html").read_text(encoding="utf-8")

    def test_the_preview_page_is_in_english_and_keeps_the_games_own_names(self):
        names = '{"name":"\u6d77\u6e2f","spots":[["\u5cb8",0,0,0]]}'
        run, page = self.preview(upstream_page(names))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('<html lang="en">', page)
        self.assertIn('<button id="walk">Walk</button>', page)
        self.assertIn(names, page)
        self.assertNotRegex(page.replace(names, ""), CHINESE)

    def test_a_preview_page_with_other_texts_than_the_pinned_ones_fails(self):
        run, _ = self.preview(upstream_page("{}").replace('id="walk">', 'id="walk2">'))
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn("English", run.stderr)
        self.assertNotIn("Traceback", run.stderr)


if __name__ == "__main__":
    unittest.main()
