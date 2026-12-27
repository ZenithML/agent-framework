"""`sdd-bench retro skills` (AC-12): skill uses in Claude Code session logs, without session text."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "plugins/bench/scripts/sdd-bench"
NOW = "2026-03-30T12:00:00Z"  # 28 days before is 03-02T12:00
SECRET = "SECRET-PROMPT-TEXT"


def call(skill, when="2026-03-20T10:00:00.123Z", session="s1"):
    line = {"type": "assistant", "timestamp": when, "message": {"role": "assistant", "content": [
        {"type": "text", "text": SECRET},
        {"type": "tool_use", "name": "Skill", "input": {"skill": skill, "args": SECRET}}]}}
    if session is not None:
        line["sessionId"] = session
    return line


def typed(command, when="2026-03-21T10:00:00Z", session="s2", as_blocks=False):
    text = (f"<command-message>x</command-message><command-name>{command}</command-name>"
            f"<command-args>{SECRET}</command-args>")
    content = [{"type": "text", "text": text}] if as_blocks else text
    return {"type": "user", "timestamp": when, "sessionId": session,
            "message": {"role": "user", "content": content}}


class SkillUseCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.skills = self.dir / "skills"
        for name in ("ship", "review-diff", "code-map", "unused"):
            (self.skills / name).mkdir(parents=True)
            (self.skills / name / "SKILL.md").write_text("x", encoding="utf-8")
        (self.skills / "not-a-skill").mkdir()
        self.logs = self.dir / "logs"

    def log(self, path, lines):
        target = self.logs / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("".join(
            (item if isinstance(item, str) else json.dumps(item)) + "\n" for item in lines),
            encoding="utf-8")

    def run_skills(self, *args, code=0):
        result = subprocess.run(
            [sys.executable, str(ENTRY), "retro", "skills", *map(str, args)], capture_output=True,
            text=True, cwd=self.dir, env=dict(os.environ, SDD_BENCH_NOW=NOW))
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def counts(self, *extra):
        out = self.dir / "skills.json"
        result = self.run_skills("--logs", self.logs, "--skills", self.skills, "--json", out, *extra)
        text = out.read_text(encoding="utf-8")
        self.assertNotIn(SECRET, text + result.stdout + result.stderr)
        data = json.loads(text)
        self.assertEqual(data["schema"], "sdd-bench/skills@1")
        return {row["name"]: (row["uses"], row["sessions"]) for row in data["skills"]}, result.stdout


class SkillUseTests(SkillUseCase):
    def test_call_typed_command_and_old_session(self):
        self.log("proj/a.jsonl", [call("sdd:ship")])
        self.log("proj/nested/deeper/b.jsonl", [typed("/sdd-ship")])
        self.log("proj/old.jsonl", [call("ship", "2026-01-01T00:00:00Z", "s9")])
        counts, stdout = self.counts()
        self.assertEqual(counts, {"ship": (2, 2), "review-diff": (0, 0), "code-map": (0, 0),
                                  "unused": (0, 0)})
        self.assertIn("| ship | 2 | 2 |", stdout)
        self.assertIn("| unused | 0 | 0 |", stdout)

    def test_prefixes_and_unknown_names(self):
        self.log("a.jsonl", [
            call("/bench:ship"), call("render-code-map"), typed("/render:code-map", as_blocks=True),
            typed("/code-review"), call("sdd-review-diff"), call("sdd:sdd-render-code-map"),
            call("other"), call("game-art-review-diff")])
        counts, _ = self.counts()
        self.assertEqual(counts["ship"], (1, 1))
        self.assertEqual(counts["code-map"], (2, 2))
        self.assertEqual(counts["review-diff"], (2, 1))

    def test_the_former_render_init_counts_for_game_art_init(self):
        (self.skills / "game-art-init").mkdir()
        (self.skills / "game-art-init" / "SKILL.md").write_text("x", encoding="utf-8")
        self.log("a.jsonl", [typed("/render-init"), call("render:render-init"),
                             call("/game-art-init"), typed("/render:render-init", session="s3")])
        counts, _ = self.counts()
        self.assertEqual(counts["game-art-init"], (4, 3))

    def test_bad_lines_and_quoted_text_are_ignored(self):
        quoted = {"type": "user", "timestamp": "2026-03-20T10:00:00Z", "sessionId": "s1",
                  "message": {"content": [{"type": "tool_result",
                                           "content": "<command-name>/ship</command-name>"}]}}
        self.log("a.jsonl", [
            "not json " + SECRET, "[1]", "{}", "",
            {"type": "assistant", "timestamp": "2026-03-20T10:00:00Z", "message": "x"},
            {"type": "assistant", "timestamp": 5, "message": {"content": []}},
            dict(call("ship"), timestamp="yesterday"), call(["ship"]), quoted,
            call("ship")])
        counts, _ = self.counts()
        self.assertEqual(counts["ship"], (1, 1))

    def test_window_start_is_inside(self):
        self.log("a.jsonl", [call("ship", "2026-03-02T12:00:00.000Z"),
                             call("ship", "2026-03-02T11:59:59.999Z")])
        counts, _ = self.counts()
        self.assertEqual(counts["ship"], (1, 1))
        counts, _ = self.counts("--since", "29")
        self.assertEqual(counts["ship"], (2, 1))

    def test_session_falls_back_to_the_file_name_and_several_log_folders(self):
        self.log("one.jsonl", [call("ship", session=None), call("ship", session=None)])
        self.log("two.jsonl", [call("ship", session=None)])
        other = self.dir / "more"
        other.mkdir()
        (other / "three.jsonl").write_text(json.dumps(call("ship", session="s7")) + "\n",
                                           encoding="utf-8")
        out = self.dir / "skills.json"
        self.run_skills("--logs", self.logs, other, "--skills", self.skills, "--json", out)
        rows = json.loads(out.read_text(encoding="utf-8"))["skills"]
        ship = [row for row in rows if row["name"] == "ship"][0]
        self.assertEqual((ship["uses"], ship["sessions"]), (4, 3))

    def test_no_log_file_exits_2_and_writes_nothing(self):
        self.logs.mkdir()
        (self.logs / "notes.txt").write_text("x", encoding="utf-8")
        (self.logs / "folder.jsonl").mkdir()
        other = self.dir / "more"
        other.mkdir()
        out = self.dir / "out" / "skills.json"
        result = self.run_skills("--logs", self.logs, other, "--skills", self.skills, "--json", out,
                                 code=2)
        self.assertEqual(result.stdout, f"error: no session logs (*.jsonl) under {self.logs}, {other}\n")
        self.assertFalse(out.parent.exists())

    def test_the_number_of_log_files_read_follows_the_table(self):
        self.log("proj/a.jsonl", [call("ship")])
        self.log("proj/nested/b.jsonl", ["not json"])
        out = self.dir / "skills.json"
        result = self.run_skills("--logs", self.logs, self.logs / "proj", "--skills", self.skills,
                                 "--json", out)
        self.assertTrue(result.stdout.endswith("| unused | 0 | 0 |\nRead 2 log files.\n"),
                        result.stdout)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["log_files"], 2)

    def test_missing_folders_exit_2(self):
        self.logs.mkdir()
        missing = self.dir / "nope"
        result = self.run_skills("--logs", missing, "--skills", self.skills, code=2)
        self.assertIn("nope", result.stdout)
        result = self.run_skills("--logs", self.logs, "--skills", missing, code=2)
        self.assertIn("nope", result.stdout)

    def test_a_skills_folder_with_no_skill_exits_2_and_writes_nothing(self):
        # One level too high (the plugin folder, not its skills folder) listed no skill and passed.
        self.log("proj/a.jsonl", [typed("/ship")])
        out = self.dir / "skills.json"
        result = self.run_skills("--logs", self.logs, "--skills", self.dir, "--json", out, code=2)
        self.assertIn(f"error: --skills {self.dir}: no <name>/SKILL.md folders", result.stdout)
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
