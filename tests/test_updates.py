# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("PULSE_DATA", tempfile.mkdtemp())
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from pulseos import updates  # noqa: E402
import release_meta  # noqa: E402


def release(tag, compulsory=None, prerelease=None, draft=False, notes="Fixes"):
    body = notes
    if compulsory is not None:
        body += f'\n\n<!-- pulse-update: {{"compulsory": {"true" if compulsory else "false"}}} -->'
    return {"tag_name": tag, "name": tag, "body": body, "draft": draft,
            "prerelease": "-debug." in tag if prerelease is None else prerelease}


class VersionTest(unittest.TestCase):
    def test_order(self):
        k = updates.version_key
        self.assertLess(k("v2.0.0"), k("v2.1.0-debug.3"))
        self.assertLess(k("v2.1.0-debug.3"), k("v2.1.0-debug.12"))
        self.assertLess(k("v2.1.0-debug.12"), k("v2.1.0"))
        self.assertLess(k("v2.1.0"), k("v2.10.0"))
        self.assertEqual(k("2.1.0"), k("v2.1.0"))

    def test_rejects_other_tags(self):
        for tag in ("", "latest", "v2.1", "v2.1.0-beta", "v2.1.0; rm", "../v2.1.0"):
            self.assertIsNone(updates.version_key(tag), tag)


class ReleaseTest(unittest.TestCase):
    def test_marker(self):
        info = updates.release_info(release("v2.2.0", compulsory=True, notes="Security fix"))
        self.assertTrue(info["compulsory"])
        self.assertEqual(info["notes"], "Security fix")
        self.assertFalse(updates.release_info(release("v2.2.0"))["compulsory"])
        self.assertFalse(updates.release_info(release("v2.2.0", compulsory=False))["compulsory"])

    def test_broken_marker_is_optional(self):
        raw = release("v2.2.0")
        raw["body"] = '<!-- pulse-update: {"compulsory": tru} -->'
        self.assertFalse(updates.release_info(raw)["compulsory"])
        raw["body"] = '<!-- pulse-update: {"compulsory": "yes"} -->'
        self.assertFalse(updates.release_info(raw)["compulsory"])

    def test_skips_drafts_and_foreign_tags(self):
        self.assertIsNone(updates.release_info(release("v2.2.0", draft=True)))
        self.assertIsNone(updates.release_info(release("nightly")))


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.all = [updates.release_info(r) for r in (
            release("v2.0.0"), release("v2.1.0-debug.4"), release("v2.1.0", compulsory=True),
            release("v2.2.0-debug.9"), release("v2.1.1", compulsory=False), release("v9.0.0", draft=True))]

    def test_stable_channel_ignores_debug(self):
        newer, compulsory = updates.plan(self.all, "v2.0.0", "releases")
        self.assertEqual([r["tag"] for r in newer], ["v2.1.1", "v2.1.0"])
        self.assertTrue(compulsory)   # v2.1.0 is compulsory even though v2.1.1 is not

    def test_debug_channel_gets_everything(self):
        newer, _ = updates.plan(self.all, "v2.1.0-debug.4", "debug-releases")
        self.assertEqual([r["tag"] for r in newer], ["v2.2.0-debug.9", "v2.1.1", "v2.1.0"])

    def test_compulsory_already_installed(self):
        newer, compulsory = updates.plan(self.all, "v2.1.0", "releases")
        self.assertEqual([r["tag"] for r in newer], ["v2.1.1"])
        self.assertFalse(compulsory)

    def test_up_to_date(self):
        self.assertEqual(updates.plan(self.all, "v2.1.1", "releases"), ([], False))
        self.assertEqual(updates.plan(self.all, "v3.0.0", "debug-releases"), ([], False))


class ReleaseMetaTest(unittest.TestCase):
    def test_tags(self):
        v = release_meta.version()
        self.assertEqual(release_meta.build("releases", 5, set()), (f"v{v}", f"PULSE {v}", False))
        self.assertEqual(release_meta.build("debug-releases", 5, {"v1.0.0"})[0], f"v{v}-debug.5")
        self.assertIsNotNone(updates.version_key(release_meta.build("debug-releases", 5, set())[0]))

    def test_refuses_existing_version_and_other_branches(self):
        v = release_meta.version()
        for branch in ("releases", "debug-releases"):
            with self.assertRaises(SystemExit):
                release_meta.build(branch, 5, {f"v{v}"})
        with self.assertRaises(SystemExit):
            release_meta.build("main", 5, set())

    def test_release_json(self):
        self.assertIsInstance(release_meta.meta()["compulsory"], bool)


if __name__ == "__main__":
    unittest.main()
