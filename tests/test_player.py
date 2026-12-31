# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Player info and control, skipping the integrity check, and restoring files left empty by a power cut."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("PULSE_DATA", tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pulseos.integrity import IntegrityCheck, restore_empty_files  # noqa: E402
from pulseos.player import Player, clean  # noqa: E402

INFO = {"title": "Pilot", "show": "Show", "season": 1, "episode": 2, "position": 10, "duration": 100, "playing": False,
        "speeds": [1, 2], "audios": ["en", "hi"], "audio": "en"}


class PlayerInfo(unittest.TestCase):
    def test_cleaning(self):
        info = clean({**INFO, "position": "nan", "poster": "http://evil.example/x.png"}, "/addon/a")
        self.assertEqual((info["kind"], info["position"], info["poster"]), ("episode", 0, ""))
        self.assertEqual(clean({**INFO, "poster": "http://127.0.0.1:5000/addon/a/p.svg"}, "/addon/a")["poster"], "/addon/a/p.svg")
        self.assertEqual(clean({**INFO, "poster": "/addon/b/p.svg"}, "/addon/a")["poster"], "")
        with self.assertRaises(ValueError):
            clean({}, "/addon/a")

    def test_report_clear_and_ownership(self):
        p = Player()
        p.report("a", INFO)
        self.assertEqual(p.current()["source"], "a")
        p.clear("b")
        self.assertIsNotNone(p.current())
        p.clear("a")
        self.assertIsNone(p.current())

    def test_stale_report_is_forgotten(self):
        p = Player()
        p.report("a", INFO)
        p.state = (p.state[0], p.state[1], p.state[2] - 60)
        self.assertIsNone(p.current())

    def test_control_reaches_the_hook_only_with_offered_values(self):
        sent = []
        p = Player()
        p.register("a", "/addon/a", lambda *args: sent.append(args) or True)
        p.report("a", INFO)
        self.assertTrue(p.control("audio", "hi", browser=object()))
        self.assertTrue(p.control("speed", 2, browser=object()))
        self.assertFalse(p.control("audio", "fr", browser=object()))
        self.assertFalse(p.control("speed", 9, browser=object()))
        self.assertFalse(p.control("seek", "x", browser=object()))
        self.assertFalse(p.control("delete", None, browser=object()))
        self.assertEqual(sent, [("audio", "hi"), ("speed", 2.0)])


class SkipAndRestore(unittest.TestCase):
    def test_skip_is_remembered_until_a_check_starts(self):
        check = IntegrityCheck()
        self.assertTrue(check.skip())
        self.assertTrue(check.status()["skipped"])

    def test_only_empty_files_are_restored(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            git = lambda *a: subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a],
                                            check=True, capture_output=True)
            git("init", "-q")
            (root / "lost.js").write_text("one")
            (root / "edited.js").write_text("two")
            git("add", "-A")
            git("commit", "-qm", "x")
            (root / "lost.js").write_text("")
            (root / "edited.js").write_text("my change")
            self.assertEqual(restore_empty_files(root), ["lost.js"])
            self.assertEqual((root / "lost.js").read_text(), "one")
            self.assertEqual((root / "edited.js").read_text(), "my change")


if __name__ == "__main__":
    unittest.main()
