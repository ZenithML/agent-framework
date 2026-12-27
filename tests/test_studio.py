"""Guard the rename of the render plugin to studio (docs/specs/studio-art, Architecture 1, 4 and 5).

(a) The marketplace lists studio, maps the old name, and the plugin manifest agrees with its listing.
(b) No live document, skill, standard or script names the old invocation `/render:` or the old
    path `plugins/render/`. A line that names the former name (it says "former" or "renames") is allowed.
(c) The `render` config key stays: a config with a `render` section matches the schema's property names.
(d) scripts/dev.sh takes both the new flag and the alias.

The installer's migration of an installed render plugin is in tests/install-paths.sh.
"""
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKETPLACE = ROOT / ".claude-plugin/marketplace.json"
STUDIO = ROOT / "plugins/studio"
SDD = ROOT / "plugins/sdd"
SCHEMA = SDD / "config/config.schema.json"

OLD_INVOCATION = re.compile(r"/render:[a-z<]")
OLD_PATH = re.compile(r"plugins/render/")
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

    def test_renames_map_render_to_studio(self):
        self.assertEqual(self.market.get("renames", {}).get("render"), "studio")

    def test_studio_is_listed_and_render_is_not(self):
        self.assertIn("studio", self.entries)
        self.assertEqual(self.entries["studio"]["source"], "./plugins/studio")
        self.assertNotIn("render", self.entries)

    def test_studio_manifest_agrees_with_its_listing(self):
        manifest = json.loads((STUDIO / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "studio")
        self.assertEqual(manifest["version"], "0.4.0")
        self.assertEqual(self.entries["studio"]["version"], manifest["version"])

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

    def test_studio_skills_are_invoked_under_studio(self):
        names = sorted(p.parent.name for p in (STUDIO / "skills").glob("*/SKILL.md"))
        self.assertEqual(names, ["dcg", "frames", "studio-init", "tune", "trap"])
        init = (STUDIO / "skills/studio-init/SKILL.md").read_text(encoding="utf-8")
        self.assertRegex(init, r"(?m)^name: studio-init$")
        self.assertIn("/studio:frames", (STUDIO / "skills/frames/SKILL.md").read_text(encoding="utf-8"))


class ConfigKeyTests(unittest.TestCase):
    def setUp(self):
        self.schema = json.loads(SCHEMA.read_text(encoding="utf-8"))

    def test_render_key_stays_in_the_schema(self):
        self.assertIn("render", self.schema["properties"])
        self.assertEqual(self.schema["properties"]["render"]["type"], "object")

    def test_a_config_with_a_render_section_matches_the_schema(self):
        render = self.schema["properties"]["render"]
        props = render["properties"]
        self.assertTrue(props)
        config = {"render": {name: spec.get("default", "x") for name, spec in props.items()}}
        self.assertEqual(set(config["render"]) - set(props), set())
        self.assertIs(render.get("additionalProperties"), False)

    def test_descriptions_name_the_studio_plugin(self):
        text = SCHEMA.read_text(encoding="utf-8")
        self.assertIn("read by the studio plugin (formerly render)", text)
        self.assertNotIn("read by the render plugin", text)


class DevScriptTests(unittest.TestCase):
    def test_dev_takes_the_studio_flag_and_the_old_alias(self):
        with tempfile.TemporaryDirectory() as fake_dir:
            fake = Path(fake_dir) / "claude"
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n', encoding="utf-8")
            fake.chmod(0o755)
            env = dict(os.environ, PATH=f"{fake_dir}{os.pathsep}{os.environ.get('PATH', '')}")
            for flag in ("--with-studio", "--with-render"):
                run = subprocess.run(["bash", str(ROOT / "scripts/dev.sh"), flag], env=env,
                                     capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn(f"{ROOT}/plugins/studio", run.stdout.splitlines(), flag)


if __name__ == "__main__":
    unittest.main()
