"""SDD_CONFIG and SDD_SPECS_DIR: a host runs the plugin on a repository that holds neither its
config nor its specs.

Each script, the SessionStart hook and the agents' `node -e` snippets run as subprocesses in a
temporary git repository. To see which file a script read, each candidate config is invalid JSON:
the script's error names the path it opened.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/sdd"
SCRIPTS = PLUGIN / "scripts"
HOOK = PLUGIN / "hooks/remote-session-start.sh"
sys.dont_write_bytecode = True  # keep __pycache__ out of the plugin directory

DEFAULT = ".claude/sdd/config.json"
FINDINGS = {"version": 1, "pass_mode": "audit", "verdict": "pass", "head": "h", "base": "b",
            "summary": "s", "findings": []}

# script -> arguments that make it read its config. All of these take --config.
WITH_FLAG = {
    "gate-readiness.py": [],
    "gate-tests.py": ["listed"],
    "ledger.py": ["check"],
    "evidence.py": ["snapshot", "--label", "t"],
    "second-opinion.py": ["run", "--base", "HEAD"],
    "escapes.py": [],
    "gate-boundaries.py": [],
}


def environ(**extra):
    env = {k: v for k, v in os.environ.items() if k not in ("SDD_CONFIG", "SDD_SPECS_DIR")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(extra)
    return env


def git(root, *args):
    r = subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c",
                        "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f"git {args} failed: {r.stderr}")
    return r.stdout.strip()


class RepoCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name).resolve()
        self.root = base / "repo"
        self.outside = base / "host"
        self.root.mkdir()
        self.outside.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        self.write(".review/findings.json", json.dumps(FINDINGS))
        self.write("README.md", "hello\n")
        (self.root / ".git/info/exclude").write_text(".review/\n", encoding="utf-8")
        git(self.root, "add", "README.md")
        git(self.root, "commit", "-q", "-m", "init")

    def write(self, path, text):
        p = self.root / path  # an absolute path stays absolute
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def script(self, name, *args, env=None, cwd=None):
        return subprocess.run([sys.executable, str(SCRIPTS / name), *args], cwd=cwd or self.root,
                              env=env or environ(), capture_output=True, text=True, timeout=120)

    def assertRead(self, result, path, *others):
        out = result.stdout + result.stderr
        self.assertIn(str(path), out)
        for other in others:
            self.assertNotIn(str(other), out)


class ScriptsReadSddConfig(RepoCase):
    def setUp(self):
        super().setUp()
        self.write(DEFAULT, "{default")
        self.env_config = self.write(self.outside / "from-env.json", "{env")
        self.flag_config = self.write(self.outside / "from-flag.json", "{flag")

    def test_env_names_the_config(self):
        for name, args in WITH_FLAG.items():
            with self.subTest(name):
                r = self.script(name, *args, env=environ(SDD_CONFIG=str(self.env_config)))
                self.assertRead(r, self.env_config, DEFAULT)

    def test_config_flag_beats_env(self):
        for name, args in WITH_FLAG.items():
            with self.subTest(name):
                r = self.script(name, *args, "--config", str(self.flag_config),
                                env=environ(SDD_CONFIG=str(self.env_config)))
                self.assertRead(r, self.flag_config, self.env_config, DEFAULT)

    def test_unset_and_empty_read_the_default(self):
        for name, args in WITH_FLAG.items():
            with self.subTest(name):
                unset = self.script(name, *args)
                empty = self.script(name, *args, env=environ(SDD_CONFIG=""))
                self.assertRead(unset, DEFAULT, self.env_config)
                self.assertEqual((unset.returncode, unset.stdout, unset.stderr),
                                 (empty.returncode, empty.stdout, empty.stderr))

    def test_relative_value_resolves_like_the_default(self):
        self.write("alt/relative.json", "{rel")
        for name, args in WITH_FLAG.items():
            with self.subTest(name):
                r = self.script(name, *args, env=environ(SDD_CONFIG="alt/relative.json"))
                self.assertRead(r, "alt/relative.json", DEFAULT)

    def test_root_relative_scripts_resolve_against_root(self):
        self.write("alt/relative.json", "{rel")
        for name, args in (("gate-boundaries.py", []), ("evidence.py", ["snapshot", "--label", "t"])):
            for value in ("alt/relative.json", str(self.env_config)):
                with self.subTest(name, value=value):
                    r = self.script(name, *args, "--root", str(self.root), cwd=self.outside,
                                    env=environ(SDD_CONFIG=value))
                    self.assertRead(r, Path(value).name, DEFAULT)

    def test_missing_env_file_acts_like_a_missing_default(self):
        (self.root / DEFAULT).unlink()
        missing = str(self.outside / "nope.json")
        for name, args in WITH_FLAG.items():
            with self.subTest(name):
                today = self.script(name, *args)
                now = self.script(name, *args, env=environ(SDD_CONFIG=missing))
                self.assertEqual(today.returncode, now.returncode, now.stdout + now.stderr)


class ScriptBehaviour(RepoCase):
    def test_feature_map_reads_the_key_from_sdd_config(self):
        self.write(DEFAULT, json.dumps({"verify": {"featureMap": "from-default.md"}}))
        config = self.write(self.outside / "c.json",
                            json.dumps({"verify": {"featureMap": "from-env.md"}}))
        self.write("alt/c.json", json.dumps({"verify": {"featureMap": "from-relative.md"}}))
        cases = (({"SDD_CONFIG": str(config)}, [], "from-env.md"),
                 ({"SDD_CONFIG": "alt/c.json"}, [], "from-relative.md"),
                 ({"SDD_CONFIG": ""}, [], "from-default.md"),
                 ({}, [], "from-default.md"),
                 ({"SDD_CONFIG": str(config)}, ["argument.md"], "argument.md"))
        for env, args, expected in cases:
            with self.subTest(env=env, args=args):
                r = self.script("feature-map.py", "check", *args, "--root", str(self.root),
                                env=environ(**env), cwd=self.outside)
                self.assertIn(expected, r.stdout + r.stderr)

    def test_ledger_takes_docs_root_from_sdd_config(self):
        config = self.write(self.outside / "c.json", json.dumps({"docs": {"root": "notes"}}))
        for stage in ("test", "review"):
            r = self.script("ledger.py", "record", "--stage", stage, "--status", "ran", "--exit", "0")
            self.assertEqual(r.returncode, 0, r.stderr)
        self.write("notes/a.txt", "x\n")
        git(self.root, "add", "notes/a.txt")
        git(self.root, "commit", "-q", "-m", "notes")
        check = ["check", "--profile", "fast"]
        self.assertEqual(self.script("ledger.py", *check).returncode, 1)
        r = self.script("ledger.py", *check, env=environ(SDD_CONFIG=str(config)))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class BoundariesBaseline(RepoCase):
    RULES = {"boundaries": [{"name": "ui-no-store", "from": ["src/ui/**"],
                             "deny": ["src/store/**"], "message": "no"}]}

    def setUp(self):
        super().setUp()
        self.write("src/ui/a.ts", "import x from '../store/x';\n")
        self.write("src/store/x.ts", "export default 1;\n")
        self.config = self.write(self.outside / "c.json", json.dumps(self.RULES))
        self.env = environ(SDD_CONFIG=str(self.config))
        self.beside = self.outside / "boundaries-baseline.json"
        self.in_repo = self.root / ".claude/sdd/boundaries-baseline.json"

    def run_gate(self, *args, env=None):
        return self.script("gate-boundaries.py", *args, env=env or self.env)

    def test_baseline_sits_beside_the_env_config(self):
        self.assertEqual(self.run_gate().returncode, 1)
        self.assertEqual(self.run_gate("--write-baseline").returncode, 0)
        self.assertTrue(self.beside.is_file())
        self.assertFalse((self.root / ".claude").exists())
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("ALLOWED", r.stdout)

    def test_baseline_flag_wins(self):
        other = self.outside / "mine.json"
        self.assertEqual(self.run_gate("--write-baseline", "--baseline", str(other)).returncode, 0)
        self.assertTrue(other.is_file())
        self.assertFalse(self.beside.exists())

    def test_baseline_stays_in_the_repo_when_config_flag_is_used(self):
        r = self.run_gate("--config", str(self.config), "--write-baseline")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.in_repo.is_file())
        self.assertFalse(self.beside.exists())


@unittest.skipUnless(shutil.which("node") and shutil.which("bash"), "needs node and bash")
class ShellReaders(RepoCase):
    def test_hook_reads_sdd_config(self):
        def commands(tag):
            return json.dumps({"commands": {"install": f"echo install-{tag}",
                                            "test": f"echo test-{tag}"}})

        self.write(DEFAULT, commands("default"))
        config = self.write(self.outside / "it's here/c.json", commands("env"))
        self.write("alt/c.json", commands("relative"))
        fake_bin = self.outside / "bin"  # a gh on PATH keeps the hook off the network
        gh = self.write(fake_bin / "gh", "#!/bin/sh\n")
        gh.chmod(0o755)
        for value, tag in ((str(config), "env"), ("alt/c.json", "relative"), ("", "default"),
                           (None, "default")):
            with self.subTest(value=value):
                env = environ(CLAUDE_CODE_REMOTE="true", CLAUDE_PROJECT_DIR=str(self.root),
                              PATH=f"{fake_bin}{os.pathsep}{os.environ['PATH']}")
                env.pop("GITHUB_PERSONAL_ACCESS_TOKEN", None)
                env.pop("CLAUDE_ENV_FILE", None)
                if value is not None:
                    env["SDD_CONFIG"] = value
                r = subprocess.run(["bash", str(HOOK)], cwd=self.outside, env=env,
                                   capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn(f"install-{tag}", r.stdout)
                self.assertIn(f"test-{tag}", r.stdout)

    def test_agent_node_snippets(self):
        def server(url):
            return json.dumps({"devServer": {"url": url}})

        self.write(DEFAULT, server("http://default"))
        config = self.write(self.outside / "c.json", server("http://env"))
        self.write("alt/c.json", server("http://relative"))
        for agent in ("qa-engineer.md", "tester.md"):
            text = (PLUGIN / "agents" / agent).read_text(encoding="utf-8")
            lines = [line for line in text.splitlines() if "node -e" in line]
            self.assertEqual(len(lines), 1, agent)
            for value, expected in ((str(config), "http://env"), ("alt/c.json", "http://relative"),
                                    ("", "http://default"), (None, "http://default")):
                with self.subTest(agent, value=value):
                    env = environ() if value is None else environ(SDD_CONFIG=value)
                    r = subprocess.run(["bash", "-c", f'DEV_URL=""\n{lines[0]}\necho "$DEV_URL"'],
                                       cwd=self.root, env=env, capture_output=True, text=True,
                                       timeout=60)
                    self.assertEqual(r.stdout.strip(), expected, r.stderr)


def read(rel):
    return (PLUGIN / rel).read_text(encoding="utf-8")


class ProseHooks(unittest.TestCase):
    def test_doc_structure_states_the_rule(self):
        text = read("standards/doc-structure.md")
        self.assertIn("## Config and specs outside the repository", text)
        section = text.split("## Config and specs outside the repository")[1].split("\n## ")[0]
        for phrase in ("SDD_CONFIG", "SDD_SPECS_DIR", "docs/INDEX.md", "do not commit specs",
                       "no shell", ".git/info/exclude"):
            self.assertIn(phrase, section)

    def test_files_that_act_on_specs_name_the_variable(self):
        for rel in ("standards/ship-runbook.md", "agents/planner.md", "agents/publisher.md",
                    "agents/archivist.md", "skills/create-pr/SKILL.md",
                    "skills/prepare-docs/SKILL.md", "skills/spec/SKILL.md", "skills/plan/SKILL.md",
                    "skills/tasks/SKILL.md", "skills/implement/SKILL.md", "skills/qa/SKILL.md",
                    "skills/publish/SKILL.md", "skills/audit/SKILL.md", "skills/critique/SKILL.md"):
            with self.subTest(rel):
                self.assertIn("SDD_SPECS_DIR", read(rel))

    def test_every_skill_that_spawns_an_agent_passes_the_paths(self):
        spawning = [f for f in sorted(PLUGIN.glob("skills/*/SKILL.md"))
                    if re.search(r"agents/[a-z-]+\.md|Spawn ", f.read_text(encoding="utf-8"))]
        self.assertGreater(len(spawning), 10)
        for f in spawning:
            with self.subTest(f.parent.name):
                text = f.read_text(encoding="utf-8")
                for phrase in ("SDD_CONFIG", "SDD_SPECS_DIR", "pass the resolved paths"):
                    self.assertIn(phrase, text)

    def test_skill_lines_that_list_spec_domains_name_the_variable(self):
        listing = re.compile(r"domains? under `docs/specs/|spec domain (?:when|under)|project specs")
        lines = [(f.parent.name, line) for f in sorted(PLUGIN.glob("skills/*/SKILL.md"))
                 for line in f.read_text(encoding="utf-8").splitlines() if listing.search(line)]
        self.assertGreaterEqual(len(lines), 5)
        for name, line in lines:
            with self.subTest(name, line=line):
                self.assertIn("$SDD_SPECS_DIR", line)

    def test_only_spec_entries_stay_out_of_the_index(self):
        for rel in ("standards/doc-structure.md", "agents/planner.md", "agents/publisher.md",
                    "skills/prepare-docs/SKILL.md"):
            with self.subTest(rel):
                text = " ".join(read(rel).split())
                self.assertIn("ADR and standards rows are still added", text)
                self.assertNotRegex(text, r"leave (`docs/)?INDEX\.md`? alone")
        self.assertNotIn("unless the specs are outside the repository", read("agents/planner.md"))

    def test_escapes_states_that_it_ignores_the_specs_dir(self):
        docstring = read("scripts/escapes.py").split('"""')[1]
        docs = (ROOT / "docs/advanced-configuration.md").read_text(encoding="utf-8")
        self.assertIn("SDD_SPECS_DIR", docstring)
        self.assertIn("escapes.py", docs.split("## Config and specs outside the repository")[1]
                      .split("\n## ")[0])

    def test_every_configuration_preamble_names_sdd_config(self):
        files = [*PLUGIN.glob("skills/*/SKILL.md"), *PLUGIN.glob("agents/*.md"),
                 PLUGIN / "standards/ship-runbook.md"]
        preamble = re.compile(r"^(?:> )?\*\*Configuration[.:]\*\*.*$", re.M)
        lines = [(f, m) for f in files for m in preamble.findall(f.read_text(encoding="utf-8"))]
        self.assertGreater(len(lines), 10)
        for f, line in lines:
            with self.subTest(str(f.relative_to(PLUGIN))):
                self.assertIn("$SDD_CONFIG", line)


if __name__ == "__main__":
    unittest.main()
