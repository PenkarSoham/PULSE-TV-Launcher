# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("PULSE_DATA", tempfile.mkdtemp(prefix="pulse-test-"))
os.environ.setdefault("PULSE_PORT", "5999")

from flask import Flask  # noqa: E402

from pulseos import actions, addons, core  # noqa: E402

ADDON_PY = '''
from flask import Blueprint, jsonify
def register(app, core=None, data_dir=None, url_prefix=None):
    bp = Blueprint("demo", __name__)
    @bp.route("/")
    def index(): return "ok"
    @bp.route("/api/status")
    def status(): return jsonify(attached=core is not None, hook=hasattr(core, "report_addon_watch"))
    app.register_blueprint(bp, url_prefix=url_prefix)
    return {"app_tile": {"id": "demo", "name": "Demo"}}
'''


def manifest(**over):
    m = {"id": "demo", "name": "Demo", "version": "1.0.0", "mount_prefix": "/addon/demo", "data_subdir": "addons/demo",
         "entrypoint": "addon.py", "tv_ui": True, "capabilities": ["tv_dpad", "direct_search", "direct_play"],
         "app_tile": {"id": "demo", "name": "Demo", "category": "media", "tv_ui": True}}
    m.update(over)
    return m


def package(files=None, **over):
    path = Path(tempfile.mkdtemp()) / "demo.pulseaddon"
    with zipfile.ZipFile(path, "w") as z:
        for name, data in (files or {"manifest.json": json.dumps(manifest(**over)), "addon.py": ADDON_PY}).items():
            z.writestr(name, data)
    return path


class Packages(unittest.TestCase):
    def test_inspect_reads_the_manifest_and_requirements(self):
        info = addons.inspect_package(package({"manifest.json": json.dumps(manifest()), "addon.py": ADDON_PY,
                                               "requirements.txt": "flask>=2.3.0\n# comment\n"}))
        self.assertEqual(info["manifest"]["id"], "demo")
        self.assertEqual(info["requirements"], ["flask>=2.3.0"])

    def test_paths_that_escape_the_folder_are_refused(self):
        with self.assertRaises(addons.AddonError):
            addons.inspect_package(package({"manifest.json": json.dumps(manifest()), "addon.py": ADDON_PY, "../evil.py": "x"}))

    def test_a_mount_prefix_outside_the_addon_area_is_refused(self):
        with self.assertRaises(addons.AddonError):
            addons.inspect_package(package(mount_prefix="/api"))

    def test_bad_ids_and_entry_points_are_refused(self):
        for bad in ({"id": "Bad ID"}, {"id": "../x"}, {"entrypoint": "../addon.py"}, {"entrypoint": "addon.txt"}):
            with self.assertRaises(addons.AddonError, msg=bad):
                addons.inspect_package(package(**bad))

    def test_requirements_may_not_carry_urls_or_pip_options(self):
        for line in ("--index-url http://evil", "git+https://x/y.git", "pkg @ http://x/y.whl", "-e ."):
            with self.assertRaises(addons.AddonError, msg=line):
                addons.inspect_package(package({"manifest.json": json.dumps(manifest()), "addon.py": ADDON_PY, "requirements.txt": line}))

    def test_a_file_that_is_not_a_zip_is_refused(self):
        path = Path(tempfile.mkdtemp()) / "x.pulseaddon"
        path.write_text("not a zip")
        with self.assertRaises(addons.AddonError):
            addons.inspect_package(path)


class Mounting(unittest.TestCase):
    def setUp(self):
        addons.loaded.clear()
        core.apps_store.edit(lambda apps: apps.__setitem__(slice(None), [a for a in apps if a["id"] != "demo"]))
        addons.install(package(), run_pip=False)
        self.app = Flask("t")
        addons.load_all(self.app)
        self.client = self.app.test_client()

    def tearDown(self):
        addons.remove("demo")

    def test_mounted_under_its_prefix_with_a_tile_and_a_core_hook(self):
        self.assertEqual(self.client.get("/addon/demo/").data, b"ok")
        self.assertEqual(self.client.get("/addon/demo/api/status").get_json(), {"attached": True, "hook": True})
        tile = next(a for a in core.apps_store.get() if a["id"] == "demo")
        self.assertEqual(tile["url"], f"http://127.0.0.1:{core.PORT}/addon/demo/")
        self.assertTrue(tile["tv_ui"])

    def test_tv_ui_pages_pass_keys_straight_through(self):
        self.assertTrue(addons.tv_ui_url(f"http://127.0.0.1:{core.PORT}/addon/demo/?x=1"))
        self.assertTrue(actions.passes_keys(f"http://127.0.0.1:{core.PORT}/addon/demo/"))
        self.assertFalse(addons.tv_ui_url(f"http://127.0.0.1:{core.PORT}/"))
        self.assertFalse(addons.tv_ui_url("http://example.com/addon/demo/"))

    def test_an_addon_cannot_report_for_another_addon(self):
        facade = addons.AddonCore("demo")
        with self.assertRaises(ValueError):
            facade.report_addon_watch("someone-else", {"id": "1", "title": "x"})

    def test_a_failing_addon_does_not_stop_the_others(self):
        broken = Path(addons.ADDONS / "broken" / "code")
        broken.mkdir(parents=True)
        (broken / "manifest.json").write_text(json.dumps(manifest(id="broken", mount_prefix="/addon/broken", data_subdir="addons/broken")))
        (broken / "addon.py").write_text("raise RuntimeError('boom')")
        try:
            addons.loaded.clear()
            addons.load_all(Flask("t2"))
            self.assertIn("boom", addons.loaded["broken"]["error"])
            self.assertEqual(addons.loaded["demo"]["error"], "")
        finally:
            addons.remove("broken")

    def test_voice_commands_reach_the_addon(self):
        with mock.patch.object(actions, "addon_search") as search, mock.patch.object(actions, "addon_play") as play:
            self.assertEqual(addons.voice_command(None, "search for bunny in demo"), "Searching demo for bunny.")
            search.assert_called_once_with("demo", "bunny")
            self.assertEqual(addons.voice_command(None, "play big buck bunny on the demo app"), "Playing big buck bunny in demo.")
            play.assert_called_once_with("demo", "big buck bunny", by_title=True)
            self.assertIsNone(addons.voice_command(None, "play big buck bunny on netflix"))

    def test_agent_tools_list_only_installed_capabilities(self):
        names = {t["function"]["name"] for t in addons.agent_tools()}
        self.assertEqual(names, {"addon_search", "addon_play"})


class Addresses(unittest.TestCase):
    base = f"http://127.0.0.1:{core.PORT}/addon/demo/"

    def test_search_url(self):
        self.assertEqual(addons.build_url("demo", search="Bunny"), self.base + "?search=Bunny")
        self.assertEqual(addons.build_url("demo", search="big buck", catalog="alt"), self.base + "?search=big%20buck&catalog=alt")

    def test_play_by_id_and_episode(self):
        self.assertEqual(addons.build_url("demo", play="demo-movie-1", catalog="main"), self.base + "?play=demo-movie-1&catalog=main")
        self.assertEqual(addons.build_url("demo", play="s1", episode="e2"), self.base + "?play=s1&ep=e2")

    def test_play_by_title_is_escaped(self):
        self.assertEqual(addons.build_url("demo", play_query="Open Cinema & Co"), self.base + "?play_query=Open%20Cinema%20%26%20Co")

    def test_a_bad_id_gives_no_url(self):
        self.assertIsNone(addons.build_url("../x", search="a"))


class ContinueWatching(unittest.TestCase):
    def item(self, **over):
        return {"id": "m1", "title": "Big Buck Bunny", "position": 42, "duration": 596,
                "url": f"http://127.0.0.1:{core.PORT}/addon/demo/?play=m1", **over}

    def test_item_is_stored_and_replaced_not_duplicated(self):
        core.report_addon_watch("demo", self.item())
        core.report_addon_watch("demo", self.item(position=100))
        mine = [c for c in core.profile()["continue"] if c["key"] == "addon:demo:m1"]
        self.assertEqual(len(mine), 1)
        self.assertEqual((mine[0]["position"], mine[0]["app"]), (100, "demo"))

    def test_the_most_recent_item_comes_first(self):
        core.report_addon_watch("demo", self.item(id="a"))
        core.report_addon_watch("demo", self.item(id="b"))
        self.assertEqual(core.profile()["continue"][0]["key"], "addon:demo:b")

    def test_unsafe_urls_and_bad_numbers_are_dropped(self):
        core.report_addon_watch("demo", self.item(id="evil", url="javascript:alert(1)", position="abc"))
        entry = next(c for c in core.profile()["continue"] if c["key"] == "addon:demo:evil")
        self.assertNotIn("url", entry)
        self.assertEqual(entry["position"], 0)

    def test_an_item_without_an_id_is_refused(self):
        with self.assertRaises(ValueError):
            core.report_addon_watch("demo", {"title": "x"})
        with self.assertRaises(ValueError):
            core.report_addon_watch("BAD ID", self.item())


if __name__ == "__main__":
    unittest.main()
