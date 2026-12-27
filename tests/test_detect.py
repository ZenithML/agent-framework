"""detect.py: which commands a repository uses, without a config, and which files are sensitive."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "plugins/sdd/scripts/detect.py"
RUFF = "[tool.ruff]\n"


class DetectCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.dir, check=True)

    def write(self, name, text=""):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if isinstance(text, str) else json.dumps(text))

    def run_cli(self, *args):
        env = {k: v for k, v in os.environ.items() if k != "SDD_CONFIG"}
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.dir, capture_output=True, text=True,
                              env={**env, "PATH": "/usr/bin:/bin"})

    def found(self, name, files, config=None):
        for old in self.dir.iterdir():
            if old.name != ".git":
                subprocess.run(["rm", "-rf", str(old)], check=True)
        for path, text in files.items():
            self.write(path, text)
        if config is not None:
            self.write(".claude/sdd/config.json", config)
        r = self.run_cli("show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        return [(c["dir"], c["run"]) for c in json.loads(r.stdout)["parts"][name]]


class CommandTests(DetectCase):
    def check(self, name, rows):
        for files, want in rows:
            with self.subTest(files=files):
                self.assertEqual(self.found(name, files), want)

    def test_declared_commands_and_package_managers(self):
        pkg = {"scripts": {"lint": "eslint .", "test": "vitest run", "typecheck": "tsc", "build": "vite build", "start": "vite"}}
        self.check("lint", [
            ({"package.json": pkg}, [("", "npm run lint")]),
            ({"package.json": pkg, "pnpm-lock.yaml": ""}, [("", "pnpm run lint")]),
            ({"package.json": pkg, "yarn.lock": ""}, [("", "yarn run lint")]),
            ({"package.json": pkg, "bun.lock": ""}, [("", "bun run lint")]),
            ({"app/package.json": pkg, "pnpm-lock.yaml": ""}, [("app", "pnpm run lint")]),
            ({"package.json": pkg, "Makefile": "lint:\n\ttrue\n"}, [("", "make lint")]),
            ({"justfile": "lint arg='x':\n  true\n"}, [("", "just lint")]),
            ({"justfile": "lint-fix:\n  true\n"}, []),
            ({"Makefile": "lint := x\nlinter:\n"}, []),
        ])
        for name, run in (("test", "npm run test"), ("typecheck", "npm run typecheck"), ("build", "npm run build"),
                          ("dev", "npm run start"), ("install", "npm install")):
            self.check(name, [({"package.json": pkg}, [("", run)])])
        self.check("install", [({"package.json": pkg, "package-lock.json": "{}"}, [("", "npm ci")])])

    def test_a_test_script_that_is_a_placeholder_or_watches_does_not_count(self):
        def pkg(script):
            return {"package.json": {"scripts": {"test": script}}}
        self.check("test", [(pkg('echo "Error: no test specified" && exit 1'), []), (pkg("jest --watch"), []),
                            (pkg("jest --watchAll"), []), (pkg("jest --watchAll=false"), [("", "npm run test")])])

    def test_every_linter_with_a_config(self):
        self.check("lint", [
            ({"package.json": {}, "eslint.config.mjs": ""}, [("", "npx --no-install eslint .")]),
            ({"package.json": {}, ".eslintrc.json": "", "pnpm-lock.yaml": ""}, [("", "pnpm exec eslint .")]),
            ({"package.json": {"eslintConfig": {}}}, [("", "npx --no-install eslint .")]),
            ({"biome.json": "{}"}, [("", "npx --no-install biome lint .")]),
            ({"pyproject.toml": RUFF}, [("", "ruff check --output-format concise .")]),
            ({"pyproject.toml": "[tool.ruff.lint]\n"}, [("", "ruff check --output-format concise .")]),
            ({"ruff.toml": "", "poetry.lock": ""}, [("", "poetry run ruff check --output-format concise .")]),
            ({"setup.cfg": "[flake8]\n"}, [("", "flake8 .")]),
            ({".golangci.yml": "", "a/go.mod": "", "b/go.mod": ""}, [("a", "golangci-lint run ./..."), ("b", "golangci-lint run ./...")]),
            ({"Cargo.toml": "[lints.clippy]\n"}, [("", "cargo clippy")]),
            ({".rubocop.yml": ""}, [("", "rubocop")]),
            ({".rubocop.yml": "", "Gemfile": ""}, [("", "bundle exec rubocop")]),
        ])

    def test_no_linter(self):
        self.check("lint", [
            ({"package.json": {"devDependencies": {"eslint": "9"}}, "a.js": ""}, []),
            ({"pyproject.toml": "[project]\n", "Cargo.toml": "[package]\n", "go.mod": ""}, []),
            ({".pre-commit-config.yaml": "repos: []\n"}, []),
            ({"examples/app/eslint.config.js": "", "node_modules/x/.eslintrc": "", "tests/fixtures/ruff.toml": ""}, []),
        ])

    def test_parts_of_a_mixed_repository(self):
        lint = {"scripts": {"lint": "eslint"}}
        self.check("lint", [
            ({"package.json": lint, "eslint.config.mjs": "", "api/pyproject.toml": RUFF},
             [("", "npm run lint"), ("api", "ruff check --output-format concise .")]),
            ({"package.json": lint, "ext/package.json": lint, "ext/.eslintrc": ""},
             [("", "npm run lint"), ("ext", "npm run lint")]),
            ({"package.json": {"scripts": {"lint": "turbo run lint"}}, "ext/package.json": lint}, [("", "npm run lint")]),
            ({"package.json": {"scripts": {"lint": "eslint . && ruff check api"}}, "api/pyproject.toml": RUFF},
             [("", "npm run lint")]),
            ({"Makefile": "lint:\n", "package.json": lint, "api/pyproject.toml": RUFF}, [("", "make lint")]),
            ({"ruff.toml": "", "a/ruff.toml": ""}, [("", "ruff check --output-format concise .")]),
        ])

    def test_test_runners(self):
        self.check("test", [
            ({"pyproject.toml": "[tool.pytest.ini_options]\n"}, [("", "pytest")]),
            ({"requirements-dev.txt": "pytest==8\n", "tests/test_a.py": ""}, [("", "pytest")]),
            ({"tests/test_a.py": ""}, [("", "python3 -m unittest discover -s tests")]),
            ({"tests/conftest.py": "", "tests/test_a.py": ""}, [("", "pytest")]),
            ({"requirements.txt": "pytest-cov-extra-not\n"}, [("", "pytest")]),
            ({"go.mod": ""}, [("", "go test ./...")]),
            ({"Cargo.toml": "", "a/Cargo.toml": ""}, [("", "cargo test")]),
            ({"package.json": {"scripts": {"test": "vitest run"}}, "ext/package.json": {"scripts": {"test": "x"}}},
             [("", "npm run test")]),
        ])

    def test_a_program_in_the_project_folder_is_used(self):
        self.write(".gitignore", ".venv\n")
        self.write(".venv/bin/ruff")
        self.write("api/ruff.toml")
        r = json.loads(self.run_cli("show", "--json").stdout)
        self.assertEqual(r["commands"]["lint"], "(cd api && ../.venv/bin/ruff check --output-format concise .)")

    def test_the_config_wins_and_an_empty_string_means_none(self):
        files = {"package.json": {"scripts": {"lint": "eslint"}}}
        self.assertEqual(self.found("lint", files, {"commands": {"lint": "mylint"}}), [("", "mylint")])
        self.assertEqual(self.found("lint", files, {"commands": {"lint": ""}}), [])
        self.write(".claude/sdd/config.json", {"commands": {"lint": 1}})
        r = self.run_cli("show")
        self.assertEqual(r.returncode, 2)
        self.assertIn("commands.lint", r.stderr)

    def test_a_broken_manifest_is_named(self):
        self.write("package.json", "{")
        r = self.run_cli("show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("package.json is not valid JSON", r.stdout)

    def test_an_empty_repository_and_a_missing_named_config(self):
        r = self.run_cli("show")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("lint: none found", r.stdout)
        self.assertEqual(self.run_cli("show", "--config", "nope.json").returncode, 2)


class SensitiveTests(DetectCase):
    def setUp(self):
        super().setUp()
        for args in (["config", "user.email", "t@example.com"], ["config", "user.name", "T"],
                     ["commit", "-q", "--allow-empty", "-m", "x"], ["checkout", "-q", "-b", "feat"]):
            subprocess.run(["git", *args], cwd=self.dir, check=True)

    def hits(self):
        r = self.run_cli("sensitive")
        self.assertEqual(r.returncode, 0, r.stderr)
        return [line.split(": ")[0] for line in r.stdout.splitlines()]

    def test_the_built_in_list(self):
        yes = ["src/auth/a.ts", "auth.py", "app/login.tsx", "db/migrations/1.sql", ".env.example", "billing/x.go",
               ".github/workflows/release.yml", ".github/workflows/deploy-api.yml"]
        no = ["docs/auth/a.ts", "auth.md", "src/auth.test.ts", "tests/auth/a.py", ".github/workflows/ci.yml",
              "src/authors.ts", "src/author/a.ts", "src/payments_test.go"]
        for name in yes + no:
            self.write(name)
        self.assertEqual(sorted(self.hits()), sorted(yes))

    def test_a_list_replaces_it_and_an_empty_one_turns_it_off(self):
        self.write("src/auth/a.ts")
        self.write("core/a.ts")
        self.write(".claude/sdd/config.json", {"review": {"sensitivePaths": ["core/**"]}})
        self.assertEqual(self.hits(), ["core/a.ts"])
        self.write(".claude/sdd/config.json", {"review": {"sensitivePaths": []}})
        self.assertEqual(self.hits(), [])


if __name__ == "__main__":
    unittest.main()
