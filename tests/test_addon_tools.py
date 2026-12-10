# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""The demo add-on and the add-on developer tools (tools/addon_new.py, addon_check.py, addon_pack.py)."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("PULSE_DATA", tempfile.mkdtemp(prefix="pulse-test-"))
os.environ.setdefault("PULSE_PORT", "5999")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from pulseos import addons  # noqa: E402
import addon_check  # noqa: E402
import addon_new  # noqa: E402
import addon_pack  # noqa: E402

DEMO = ROOT / "examples" / "addons" / "demo_addon"


def levels(report):
    return {i["level"] for i in report.items}


class Demo(unittest.TestCase):
    def test_the_demo_addon_is_healthy_without_warnings(self):
        report = addon_check.check(DEMO, "a")
        self.assertTrue(report.healthy, report.items)
        self.assertEqual(levels(report), {"ok"}, [i for i in report.items if i["level"] != "ok"])

    def test_its_search_follows_the_contract(self):
        report = addon_check.check(DEMO, "dragon")
        search = next(i for i in report.items if i["check"] == "search")
        self.assertIn('"dragon": 1 result(s)', search["message"])


class Tools(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pack_makes_an_installable_reproducible_file(self):
        first, _ = addon_pack.pack(DEMO, self.tmp / "a")
        second, _ = addon_pack.pack(DEMO, self.tmp / "b", check=False)
        self.assertEqual(first.name, "demo_addon-1.0.0.pulseaddon")
        self.assertEqual(first.read_bytes(), second.read_bytes())
        info = addons.inspect_package(first)
        self.assertEqual((info["manifest"]["id"], info["manifest"]["routes"]["search"]), ("demo_addon", "/api/search"))
        self.assertTrue(addon_check.check(first).healthy)

    def test_a_new_addon_starts_healthy_with_its_own_id(self):
        target = addon_new.create("my_movies", "My Movies", self.tmp)
        m = json.loads((target / "manifest.json").read_text())
        self.assertEqual((m["id"], m["mount_prefix"], m["data_subdir"], m["version"]), ("my_movies", "/addon/my_movies", "addons/my_movies", "0.1.0"))
        self.assertTrue(addon_check.check(target).healthy)
        with self.assertRaises(SystemExit):
            addon_new.create("Bad Id", "x", self.tmp)

    def test_problems_are_found(self):
        target = addon_new.create("broken_one", "Broken", self.tmp)
        code = (target / "addon.py").read_text()
        (target / "addon.py").write_text(code.replace("return jsonify(search(q, request.args.get(\"catalog\") or None, request.host_url))",
                                                     "return \"not json\", 500").replace('"search": search}', "}"))
        report = addon_check.check(target)
        self.assertFalse(report.healthy)
        self.assertIn("search", {i["check"] for i in report.items if i["level"] == "fail"})
        with self.assertRaises(SystemExit):
            addon_pack.pack(target, self.tmp / "out")

    def test_a_bad_manifest_is_reported(self):
        target = addon_new.create("bad_manifest", "Bad", self.tmp)
        m = json.loads((target / "manifest.json").read_text())
        m["mount_prefix"] = "/api"
        (target / "manifest.json").write_text(json.dumps(m))
        report = addon_check.check(target)
        self.assertEqual([i["check"] for i in report.items if i["level"] == "fail"], ["manifest"])

    def test_warnings_for_a_page_without_remote_support(self):
        target = addon_new.create("no_remote", "No Remote", self.tmp)
        page = target / "static" / "index.html"
        page.write_text(page.read_text().replace('<script src="/web/js/dpad.js"></script>', ""))
        js = target / "static" / "app.js"
        js.write_text(js.read_text().replace("keydown", "keyup").replace("pulseOnBack", "somethingElse"))
        report = addon_check.check(target)
        self.assertTrue(report.healthy)
        self.assertEqual(len([i for i in report.items if i["check"] == "remote" and i["level"] == "warn"]), 2)


if __name__ == "__main__":
    unittest.main()
