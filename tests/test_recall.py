"""Tests for plugins/sdd/scripts/recall.py: transcript readers, corrections, grouping and output."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/sdd/scripts/recall.py"
sys.dont_write_bytecode = True  # keep __pycache__ out of the plugin directory
spec = importlib.util.spec_from_file_location("recall", SCRIPT)
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)

# Similar pair: word sets {use, sed, config, file} and {use, sed, config, files}, Jaccard 0.6.
A_TEXT = "no, don't use sed -i on the config file"
B_TEXT = "no, don't use sed -i on the config files"
# Unrelated correction: shares no words with A or B.
U_TEXT = "stop rewriting the changelog entries by hand"


def hours_ago(hours):
    t = datetime.now(timezone.utc) - timedelta(hours=hours)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def days_ago(days):
    return hours_ago(days * 24)


def claude_line(content, ts=None, cwd=None, kind="user"):
    obj = {"type": kind, "sessionId": "s1", "message": {"role": kind, "content": content}}
    if ts:
        obj["timestamp"] = ts
    if cwd:
        obj["cwd"] = cwd
    return json.dumps(obj)


def codex_meta(cwd):
    return json.dumps({"type": "session_meta", "payload": {"cwd": cwd}})


def codex_line(text, ts=None, role="user"):
    obj = {"type": "response_item",
           "payload": {"type": "message", "role": role,
                       "content": [{"type": "input_text", "text": text}]}}
    if ts:
        obj["timestamp"] = ts
    return json.dumps(obj)


def write(path, *lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class RecallTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args],
                              capture_output=True, text=True, timeout=60)

    def scan_json(self, *args):
        res = self.run_cli("scan", "--format", "json", *args)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)


class CorrectionTests(unittest.TestCase):
    def test_cue_words_mark_a_correction(self):
        cues = ["no,", "no.", "don't", "do not", "never", "stop ", "instead", "wrong",
                "not what", "i said", "i told you", "again", "shouldn't", "should not"]
        for cue in cues:
            with self.subTest(cue=cue):
                self.assertTrue(rc.is_correction(f"Please keep the parser {cue} the rest of it"))
        self.assertTrue(rc.is_correction("NEVER DO THAT"))

    def test_ordinary_request_is_not_a_correction(self):
        self.assertFalse(rc.is_correction("please add a test for the parser"))

    def test_only_the_first_200_characters_count(self):
        self.assertTrue(rc.is_correction("x" * 150 + " never"))
        self.assertFalse(rc.is_correction("x" * 200 + " never"))

    def test_wrapper_messages_are_not_corrections(self):
        self.assertFalse(rc.is_correction("<command-name>/clear</command-name> no, don't"))

    def test_stopwords_do_not_count_towards_similarity(self):
        self.assertEqual(rc.similarity("no, don't use the sed", "use sed"), 1.0)
        self.assertEqual(rc.similarity("stop rewriting it", "entirely different words"), 0.0)

    def test_stopwords_command_prints_the_fixed_list(self):
        res = subprocess.run([sys.executable, str(SCRIPT), "stopwords"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        words = res.stdout.split()
        self.assertEqual(words, sorted(words))
        self.assertIn("the", words)
        self.assertIn("and", words)
        self.assertEqual(set(words), set(rc.STOPWORDS))


class ReadingTests(RecallTestCase):
    def test_claude_and_codex_user_text_is_read(self):  # AC6.1
        write(self.dir / "claude" / "s1.jsonl", claude_line(A_TEXT, ts=hours_ago(3)))
        parts = [{"type": "text", "text": "no, never run the formatter on vendor code"}]
        write(self.dir / "claude" / "s2.jsonl", claude_line(parts, ts=hours_ago(2)))
        write(self.dir / "codex" / "rollout.jsonl", codex_meta("/repo"),
              codex_line("stop using the old helper module entirely", ts=hours_ago(1)))
        data = self.scan_json(str(self.dir), "--threshold", "1.0", "--min-count", "1")
        samples = sorted(s for g in data["groups"] for s in g["samples"])
        self.assertEqual(samples, sorted([A_TEXT, "no, never run the formatter on vendor code",
                                          "stop using the old helper module entirely"]))

    def test_text_parts_are_joined_in_order(self):
        parts = [{"type": "text", "text": "no, don't use sed -i on the config file"},
                 {"type": "text", "text": "and check the other repos too"}]
        f = write(self.dir / "s.jsonl", claude_line(parts, ts=hours_ago(1)))
        data = self.scan_json(str(f), "--min-count", "1")
        sample = data["groups"][0]["samples"][0]
        self.assertIn("config file", sample)
        self.assertIn("and check the other repos too", sample)
        self.assertLess(sample.index("config file"), sample.index("and check"))

    def test_tool_results_wrappers_and_assistant_turns_are_ignored(self):  # AC6.1
        f = write(self.dir / "s.jsonl",
                  claude_line([{"type": "tool_result", "tool_use_id": "t1",
                                "content": "no, don't use sed -i here"}]),
                  claude_line("<command-name>/clear</command-name> no, don't use sed -i here"),
                  claude_line("please add a test for the parser"),
                  claude_line("no, don't use sed -i on the logs", kind="assistant"),
                  codex_line("no, don't use sed -i here", role="assistant"),
                  claude_line(A_TEXT, ts=hours_ago(1)))
        data = self.scan_json(str(f), "--min-count", "1", "--threshold", "1.0")
        self.assertEqual(len(data["groups"]), 1)
        self.assertEqual(data["groups"][0]["samples"], [A_TEXT])
        self.assertEqual(data["groups"][0]["refs"], [f"{f}#6"])


class GroupingTests(RecallTestCase):
    def test_similar_corrections_in_two_sessions_form_one_group(self):  # AC6.2
        a = write(self.dir / "a.jsonl", claude_line(A_TEXT, ts=hours_ago(3)))
        b = write(self.dir / "b.jsonl", codex_meta("/repo"), codex_line(B_TEXT, ts=hours_ago(2)))
        write(self.dir / "u.jsonl", claude_line(U_TEXT, ts=hours_ago(1)))
        data = self.scan_json(str(self.dir))
        self.assertEqual(len(data["groups"]), 1)
        group = data["groups"][0]
        self.assertEqual(group["count"], 2)
        self.assertEqual(sorted(group["samples"]), sorted([A_TEXT, B_TEXT]))
        self.assertEqual(group["refs"], [f"{a}#1", f"{b}#2"])
        self.assertNotIn(U_TEXT, json.dumps(data))

    def test_same_session_repeats_count_once(self):  # AC6.2
        s = write(self.dir / "s.jsonl", claude_line(A_TEXT, ts=hours_ago(3)),
                  claude_line(B_TEXT, ts=hours_ago(2)))
        self.assertEqual(self.scan_json(str(s))["groups"], [])
        data = self.scan_json(str(s), "--min-count", "1")
        self.assertEqual(len(data["groups"]), 1)
        self.assertEqual(data["groups"][0]["count"], 1)
        self.assertEqual(data["groups"][0]["refs"], [f"{s}#1", f"{s}#2"])

    def test_threshold_controls_grouping(self):
        write(self.dir / "a.jsonl", claude_line(A_TEXT, ts=hours_ago(3)))
        write(self.dir / "b.jsonl", claude_line(B_TEXT, ts=hours_ago(2)))
        self.assertEqual(len(self.scan_json(str(self.dir))["groups"]), 1)  # 0.6 >= 0.5
        self.assertEqual(self.scan_json(str(self.dir), "--threshold", "0.7")["groups"], [])

    def test_min_count_and_max_samples(self):
        write(self.dir / "a.jsonl", claude_line(A_TEXT, ts=hours_ago(3)))
        write(self.dir / "b.jsonl", claude_line(B_TEXT, ts=hours_ago(2)))
        write(self.dir / "c.jsonl", claude_line("no, don't use sed -i on the config file again",
                                                ts=hours_ago(1)))
        data = self.scan_json(str(self.dir), "--max-samples", "2")
        group = data["groups"][0]
        self.assertEqual(group["count"], 3)
        self.assertEqual(group["samples"], [A_TEXT, B_TEXT])
        self.assertEqual(len(group["refs"]), 3)
        self.assertEqual(self.scan_json(str(self.dir), "--min-count", "4")["groups"], [])

    def test_samples_follow_timestamp_order_not_line_order(self):
        o = write(self.dir / "o.jsonl", claude_line(B_TEXT, ts=hours_ago(1)),
                  claude_line(A_TEXT, ts=hours_ago(5)))
        p = write(self.dir / "p.jsonl", claude_line(B_TEXT, ts=hours_ago(2)))
        data = self.scan_json(str(self.dir), "--max-samples", "1")
        group = data["groups"][0]
        self.assertEqual(group["samples"], [A_TEXT])
        self.assertEqual(group["refs"], [f"{o}#2", f"{p}#1", f"{o}#1"])

    def test_samples_are_cut_to_300_characters(self):
        long_text = "no, don't use sed -i on the config file " + "z" * 400
        write(self.dir / "a.jsonl", claude_line(long_text, ts=hours_ago(2)))
        write(self.dir / "b.jsonl", claude_line(long_text, ts=hours_ago(1)))
        sample = self.scan_json(str(self.dir))["groups"][0]["samples"][0]
        self.assertEqual(sample, long_text[:300])

    def test_grouping_compares_against_the_seed_only(self):
        # Seed A {use, sed, config, file}; B {use, sed, config, files} joins it (0.6).
        # X {sed, config, files, repo, tree} is 0.5 from B but 0.29 from the seed, so it must not join.
        write(self.dir / "a.jsonl", claude_line(A_TEXT, ts=hours_ago(3)))
        write(self.dir / "b.jsonl", claude_line(B_TEXT, ts=hours_ago(2)))
        write(self.dir / "x.jsonl", claude_line("no, sed config files repo tree", ts=hours_ago(1)))
        data = self.scan_json(str(self.dir), "--min-count", "1")
        self.assertEqual(len(data["groups"]), 2)
        self.assertEqual(data["groups"][0]["count"], 2)
        self.assertEqual(sorted(data["groups"][0]["samples"]), sorted([A_TEXT, B_TEXT]))
        self.assertEqual(data["groups"][1]["samples"], ["no, sed config files repo tree"])

    def test_similar_to_two_seeds_joins_the_first_group(self):
        # Seeds {alpha, beta, gamma, delta} and {gamma, delta, epsilon, zeta} are 0.33 apart,
        # so they start two groups. Y {beta, gamma, delta, epsilon, zeta} is 0.5 from the first
        # seed and 0.8 from the second; first-match joins the first group.
        a = write(self.dir / "a.jsonl", claude_line("no, alpha beta gamma delta", ts=hours_ago(3)))
        b = write(self.dir / "b.jsonl", claude_line("no, gamma delta epsilon zeta", ts=hours_ago(2)))
        c = write(self.dir / "c.jsonl", claude_line("no, beta gamma delta epsilon zeta", ts=hours_ago(1)))
        data = self.scan_json(str(self.dir), "--min-count", "1")
        self.assertEqual(len(data["groups"]), 2)
        self.assertEqual(data["groups"][0]["count"], 2)
        self.assertEqual(data["groups"][0]["refs"], [f"{a}#1", f"{c}#1"])
        self.assertEqual(data["groups"][1]["refs"], [f"{b}#1"])

    def test_threshold_is_inclusive(self):
        write(self.dir / "a.jsonl", claude_line(A_TEXT, ts=hours_ago(2)))
        write(self.dir / "b.jsonl", claude_line(A_TEXT, ts=hours_ago(1)))
        data = self.scan_json(str(self.dir), "--threshold", "1.0")
        self.assertEqual(len(data["groups"]), 1)
        self.assertEqual(data["groups"][0]["count"], 2)

    def test_groups_are_sorted_by_count_descending(self):
        write(self.dir / "u.jsonl", claude_line(U_TEXT, ts=hours_ago(5)))  # starts the first group
        write(self.dir / "a.jsonl", claude_line(A_TEXT, ts=hours_ago(3)))
        write(self.dir / "b.jsonl", claude_line(B_TEXT, ts=hours_ago(2)))
        data = self.scan_json(str(self.dir), "--min-count", "1")
        self.assertEqual([g["count"] for g in data["groups"]], [2, 1])
        self.assertEqual(data["groups"][1]["samples"], [U_TEXT])


class TimeAndScopeTests(RecallTestCase):
    def test_since_filters_by_timestamp(self):  # AC6.3
        write(self.dir / "x.jsonl", claude_line(A_TEXT, ts=days_ago(10)))
        write(self.dir / "y.jsonl", claude_line(B_TEXT, ts=days_ago(10)))
        write(self.dir / "z.jsonl", claude_line(A_TEXT, ts=days_ago(40)))
        self.assertEqual(self.scan_json(str(self.dir), "--since", "5")["groups"], [])
        data = self.scan_json(str(self.dir))  # default 30 days
        self.assertEqual(len(data["groups"]), 1)
        self.assertEqual(data["groups"][0]["count"], 2)

    def test_since_uses_file_mtime_without_timestamp(self):  # AC6.3
        old = write(self.dir / "old.jsonl", claude_line(A_TEXT))
        write(self.dir / "new.jsonl", claude_line(B_TEXT))
        stamp = time.time() - 100 * 86400
        os.utime(old, (stamp, stamp))
        self.assertEqual(self.scan_json(str(self.dir))["groups"], [])
        data = self.scan_json(str(self.dir), "--since", "365")
        self.assertEqual(len(data["groups"]), 1)
        self.assertEqual(data["groups"][0]["count"], 2)

    def test_cwd_keeps_only_sessions_inside_the_folder(self):
        write(self.dir / "a.jsonl", codex_meta("/repo/app"), codex_line(A_TEXT))
        write(self.dir / "b.jsonl", claude_line(B_TEXT, cwd="/elsewhere"))
        write(self.dir / "c.jsonl", claude_line(A_TEXT, cwd="/repository"))
        write(self.dir / "d.jsonl", claude_line(B_TEXT))
        self.assertEqual(self.scan_json(str(self.dir), "--min-count", "1")["groups"][0]["count"], 4)
        data = self.scan_json(str(self.dir), "--cwd", "/repo", "--min-count", "1")
        self.assertEqual(len(data["groups"]), 1)
        self.assertEqual(data["groups"][0]["count"], 1)
        self.assertEqual(data["groups"][0]["refs"], [f"{self.dir / 'a.jsonl'}#2"])

    def test_cwd_is_read_from_codex_turn_context(self):
        write(self.dir / "a.jsonl", json.dumps({"type": "turn_context", "payload": {"cwd": "/repo/app"}}),
              codex_line(A_TEXT))
        write(self.dir / "b.jsonl", claude_line(B_TEXT, cwd="/elsewhere"))
        data = self.scan_json(str(self.dir), "--cwd", "/repo", "--min-count", "1")
        self.assertEqual(len(data["groups"]), 1)
        self.assertEqual(data["groups"][0]["refs"], [f"{self.dir / 'a.jsonl'}#2"])


class OutputTests(RecallTestCase):
    def test_json_has_the_documented_shape(self):  # AC6.4
        write(self.dir / "a.jsonl", claude_line(A_TEXT, ts=hours_ago(2)))
        write(self.dir / "b.jsonl", claude_line(B_TEXT, ts=hours_ago(1)))
        data = self.scan_json(str(self.dir))
        self.assertEqual(set(data), {"groups", "scanned", "skipped"})
        self.assertEqual(set(data["groups"][0]), {"count", "samples", "refs"})

    def test_md_is_the_default_with_one_section_per_group(self):  # AC6.4
        a = write(self.dir / "a.jsonl", claude_line(A_TEXT, ts=hours_ago(2)))
        b = write(self.dir / "b.jsonl", claude_line(B_TEXT, ts=hours_ago(1)))
        res = self.run_cli("scan", str(self.dir))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(res.stdout.lstrip().startswith("{"))
        headings = [line for line in res.stdout.splitlines() if line.startswith("## ")]
        self.assertEqual(len(headings), 1)
        self.assertIn("count 2", headings[0])
        self.assertIn(A_TEXT, res.stdout)
        self.assertIn(f"{a}#1", res.stdout)
        self.assertIn(f"{b}#1", res.stdout)

    def test_md_without_groups_says_so(self):
        write(self.dir / "a.jsonl", claude_line(A_TEXT))
        res = self.run_cli("scan", str(self.dir))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("No repeated corrections", res.stdout)

    def test_no_transcripts_found(self):
        res = self.run_cli("scan", str(self.dir / "missing"))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout.strip(), "No transcripts found.")

    def test_invalid_format_exits_2(self):
        res = self.run_cli("scan", "--format", "xml", str(self.dir))
        self.assertEqual(res.returncode, 2)

    def test_help_exits_0_and_docstring_has_usage(self):
        res = self.run_cli("--help")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("scan", res.stdout)
        self.assertIn("stopwords", rc.__doc__)
        self.assertEqual(self.run_cli("scan", "--help").returncode, 0)


class SkipTests(RecallTestCase):
    def test_unreadable_files_and_non_json_lines_are_skipped_and_counted(self):  # AC6.5
        write(self.dir / "good.jsonl", claude_line(A_TEXT, ts=hours_ago(2)),
              "this line is not json", claude_line(U_TEXT, ts=hours_ago(1)))
        write(self.dir / "other.jsonl", claude_line(B_TEXT, ts=hours_ago(1)))
        (self.dir / "broken.jsonl").mkdir()  # cannot be read as a file
        res = self.run_cli("scan", "--format", "json", str(self.dir))
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(len(data["groups"]), 1)
        self.assertEqual(data["groups"][0]["count"], 2)
        self.assertEqual(data["scanned"], 2)
        self.assertEqual(data["skipped"], 2)


if __name__ == "__main__":
    unittest.main()
