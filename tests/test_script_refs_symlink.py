"""script_refs must not crash on a file that resolves outside the repository."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("script_refs", ROOT / "scripts/checks/script_refs.py")
script_refs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script_refs)


class PluginRootOutsideRepo(unittest.TestCase):
    def test_symlink_outside_root_has_no_plugin(self):
        with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as outside:
            target = Path(outside) / "SKILL.md"
            target.write_text("x", encoding="utf-8")
            link_dir = Path(repo) / "plugins" / "p" / "skills" / "s"
            link_dir.mkdir(parents=True)
            link = link_dir / "SKILL.md"
            os.symlink(target, link)
            self.assertIsNone(script_refs.plugin_root(link, repo))

    def test_file_inside_plugin_maps_to_plugin(self):
        with tempfile.TemporaryDirectory() as repo:
            f = Path(repo) / "plugins" / "p" / "skills" / "s" / "SKILL.md"
            f.parent.mkdir(parents=True)
            f.write_text("x", encoding="utf-8")
            self.assertEqual(script_refs.plugin_root(f, repo), Path(repo).resolve() / "plugins" / "p")


if __name__ == "__main__":
    unittest.main()
