# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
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

from pulseos import actions, addons, api, content, core  # noqa: E402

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

    def test_fractional_seconds_from_players_are_kept(self):
        core.report_addon_watch("demo", self.item(id="frac", position=20.7, duration="52.0"))
        entry = next(c for c in core.profile()["continue"] if c["key"] == "addon:demo:frac")
        self.assertEqual((entry["position"], entry["duration"]), (20, 52))
        core.report_addon_watch("demo", self.item(id="nan", position=float("nan"), duration=float("inf")))
        entry = next(c for c in core.profile()["continue"] if c["key"] == "addon:demo:nan")
        self.assertEqual((entry["position"], entry["duration"]), (0, 0))

    def test_an_item_without_an_id_is_refused(self):
        with self.assertRaises(ValueError):
            core.report_addon_watch("demo", {"title": "x"})
        with self.assertRaises(ValueError):
            core.report_addon_watch("BAD ID", self.item())


# ---------- search inside add-ons ----------

SEARCH_PY = """
from flask import Blueprint, jsonify, request
MODE = {mode!r}
def register(app, core=None, data_dir=None, url_prefix=None):
    bp = Blueprint({id!r}, __name__)
    @bp.route("/")
    def index(): return "ok"
    @bp.route("/api/find")
    def search():
        q = request.args.get("q", "")
        if MODE == "auth401":
            return jsonify(ok=False, error="Sign in please", auth_url=url_prefix + "/login"), 401
        if MODE == "authjson":
            return jsonify(ok=False, auth_required=True, error="Verify your session")
        if MODE == "broken":
            return "not json", 500
        items = [{{"id": "m1", "title": "Bunny " + q, "type": "movie", "catalog": request.args.get("catalog") or "main",
                   "desc": "A rabbit", "year": "2008", "poster": "https://img.example/p.jpg"}},
                 {{"id": "s1", "title": "A Series", "type": "series", "catalog": "tv"}},
                 {{"title": "no id and no url: dropped"}}]
        if MODE == "url":
            items[0]["url"] = f"http://127.0.0.1:{{core.PORT}}{{url_prefix}}/?play=m1&catalog=main&from=url"
        if MODE == "relative":
            items[0]["play_url"] = url_prefix + "/?play=m1&from=relative"
        if MODE == "foreign":
            items[0]["url"] = "https://elsewhere.example/watch?m1"
        return jsonify(ok=True, results=items)
    app.register_blueprint(bp, url_prefix=url_prefix)
    result = {{}}
    if MODE == "hook":
        result["search"] = lambda query, catalog=None, base_url=None: {{"ok": True, "results": [
            {{"id": "h1", "title": "From the hook: " + query, "catalog": catalog or "", "url": base_url + url_prefix + "/?play=h1"}}]}}
    return result
"""


def search_addon_package(addon_id, mode, caps=("direct_search", "direct_play"), version="1.0.0"):
    m = manifest(id=addon_id, name=addon_id.title(), version=version, mount_prefix=f"/addon/{addon_id}", data_subdir=f"addons/{addon_id}",
                 capabilities=list(caps), routes={"search": "/api/find"}, app_tile={"name": addon_id.title(), "tv_ui": True})
    return package({"manifest.json": json.dumps(m), "addon.py": SEARCH_PY.format(mode=mode, id=addon_id)})


class AddonSearch(unittest.TestCase):
    MODES = ("plain", "url", "relative", "foreign", "auth401", "authjson", "broken", "hook")

    @classmethod
    def setUpClass(cls):
        addons.loaded.clear()
        for mode in cls.MODES:
            addons.install(search_addon_package(f"s-{mode}", mode), run_pip=False)
        addons.install(search_addon_package("nosearch", "plain", caps=("direct_play",)), run_pip=False)
        cls.app = Flask("search")
        addons.load_all(cls.app)

    @classmethod
    def tearDownClass(cls):
        for mode in cls.MODES:
            addons.remove(f"s-{mode}")
        addons.remove("nosearch")

    def search(self, mode, query="bunny", **kw):
        return addons.search_addon(f"s-{mode}", query, app=self.app, **kw)

    def test_results_keep_their_own_url(self):
        r = self.search("url")
        self.assertTrue(r["ok"])
        first = r["results"][0]
        self.assertTrue(first["url"].endswith("/addon/s-url/?play=m1&catalog=main&from=url"))
        self.assertEqual(first["links"], [{"app": "s-url", "label": "Play on S-Url", "available": True, "url": first["url"]}])
        self.assertEqual((first["addon_id"], first["addon_name"], first["overview"], first["year"]), ("s-url", "S-Url", "A rabbit", "2008"))

    def test_results_without_url_fall_back_to_build_url(self):
        r = self.search("plain")
        self.assertEqual([x["id"] for x in r["results"]], ["m1", "s1"])     # the item with neither id nor url is dropped
        self.assertEqual(r["results"][0]["url"], addons.build_url("s-plain", play="m1", catalog="main"))
        self.assertEqual(r["results"][1]["type"], "series")

    def test_a_relative_play_url_is_made_absolute(self):
        self.assertEqual(self.search("relative")["results"][0]["url"], f"http://127.0.0.1:{core.PORT}/addon/s-relative/?play=m1&from=relative")

    def test_a_url_to_another_site_is_replaced(self):
        self.assertEqual(self.search("foreign")["results"][0]["url"], addons.build_url("s-foreign", play="m1", catalog="main"))

    def test_the_catalog_is_passed_on(self):
        self.assertEqual(self.search("plain", catalog="kids")["results"][0]["catalog"], "kids")

    def test_401_means_auth_required(self):
        r = self.search("auth401")
        self.assertEqual((r["ok"], r["auth_required"], r["error"], r["results"]), (False, True, "Sign in please", []))
        self.assertEqual(r["auth_url"], f"http://127.0.0.1:{core.PORT}/addon/s-auth401/login")

    def test_auth_required_in_json(self):
        r = self.search("authjson")
        self.assertTrue(r["auth_required"])
        self.assertEqual(r["auth_url"], addons.build_url("s-authjson"))

    def test_a_broken_addon_gives_an_error_not_an_exception(self):
        r = self.search("broken")
        self.assertFalse(r["ok"])
        self.assertEqual(r["results"], [])

    def test_the_python_hook_is_preferred(self):
        r = self.search("hook", "sintel", catalog="main")
        self.assertEqual([(x["title"], x["catalog"]) for x in r["results"]], [("From the hook: sintel", "main")])

    def test_only_direct_search_addons_can_be_searched(self):
        with self.assertRaises(addons.AddonError):
            addons.search_addon("nosearch", "x", app=self.app)
        with self.assertRaises(addons.AddonError):
            addons.search_addon("not-installed", "x", app=self.app)

    def test_an_empty_query_returns_no_results(self):
        r = self.search("plain", "  ")
        self.assertEqual((r["ok"], r["results"]), (True, []))

    def test_a_slow_addon_times_out(self):
        slow = {"manifest": {"name": "Slow", "capabilities": ["direct_search"], "routes": {"search": "/x"}}, "prefix": "/addon/slow",
                "search": lambda q, catalog=None, base_url=None: __import__("time").sleep(2) or {"results": []}, "error": ""}
        with mock.patch.dict(addons.loaded, {"slow": slow}), mock.patch.object(addons, "SEARCH_TIMEOUT", 0.3):
            r = addons.search_addon("slow", "x")
        self.assertFalse(r["ok"])
        self.assertIn("too long", r["error"])

    def test_the_search_api(self):
        client = api.app.test_client()
        headers = {"X-Pulse-Token": core.secrets_store.data["local_token"], "Host": f"127.0.0.1:{core.PORT}"}
        get = lambda path, **kw: client.get(path, headers=kw.get("headers", headers), environ_base={"REMOTE_ADDR": "127.0.0.1"})
        r = get("/api/addons/s-hook/search?q=bunny&catalog=main")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["results"][0]["title"], "From the hook: bunny")
        self.assertEqual(get("/api/addons/not-installed/search?q=x").status_code, 404)
        self.assertEqual(get("/api/addons/nosearch/search?q=x").status_code, 404)
        self.assertEqual(get("/api/addons/s-hook/search?q=x", headers={"Host": f"127.0.0.1:{core.PORT}"}).status_code, 401)

    def test_pulse_search_lists_searchable_addons(self):
        with mock.patch.object(content, "search_titles", return_value=[]), mock.patch.object(content, "youtube_search", return_value=[]), \
                mock.patch.object(content, "suggestions", return_value=[]):
            r = content.search("bunny")
        ids = [a["id"] for a in r["searchable_addons"]]
        self.assertIn("s-plain", ids)
        self.assertNotIn("nosearch", ids)
        self.assertIn("s-broken", ids)     # listed even though its search fails: its own row shows the error
        quick = {q["app"]: q for q in r["quick"] if q.get("addon")}
        self.assertEqual(quick["s-plain"]["url"], addons.build_url("s-plain", search="bunny"))
        self.assertEqual(quick["s-plain"]["label"], "S-Plain")

    def test_hidden_addons_are_not_offered(self):
        core.profiles.edit(lambda d: core.active_profile(d)["hidden"].append("s-plain"))
        try:
            with mock.patch.object(content, "search_titles", return_value=[]), mock.patch.object(content, "youtube_search", return_value=[]), \
                    mock.patch.object(content, "suggestions", return_value=[]):
                r = content.search("bunny")
            self.assertNotIn("s-plain", [a["id"] for a in r["searchable_addons"]])
        finally:
            core.profiles.edit(lambda d: core.active_profile(d)["hidden"].remove("s-plain"))


class ManifestRoutes(unittest.TestCase):
    def test_default_search_route(self):
        self.assertEqual(addons.validate_manifest(manifest())["routes"], {"search": "/api/search"})

    def test_custom_and_bad_routes(self):
        self.assertEqual(addons.validate_manifest(manifest(routes={"search": "/v2/find"}))["routes"]["search"], "/v2/find")
        for bad in ("api/search", "/../x", "http://x/y", 5):
            with self.assertRaises(addons.AddonError, msg=bad):
                addons.validate_manifest(manifest(routes={"search": bad}))
        self.assertNotIn("other", addons.validate_manifest(manifest(routes={"other": "no slash"}))["routes"])


# ---------- updating an installed add-on ----------

class Updates(unittest.TestCase):
    ID = "upd"

    def pkg(self, version, marker="v1"):
        m = manifest(id=self.ID, version=version, mount_prefix=f"/addon/{self.ID}", data_subdir=f"addons/{self.ID}")
        return package({"manifest.json": json.dumps(m), "addon.py": ADDON_PY, "marker.txt": marker})

    def tearDown(self):
        import shutil
        shutil.rmtree(addons.ADDONS / self.ID, ignore_errors=True)

    def test_version_order(self):
        k = addons.version_key
        self.assertLess(k("1.0.0"), k("1.0.1"))
        self.assertLess(k("1.9"), k("1.10"))
        self.assertEqual(k("1.0"), k("1.0.0"))

    def test_a_newer_version_replaces_the_addon_and_its_data(self):
        addons.install(self.pkg("1.0.0", "old"), run_pip=False)
        data = addons.ADDONS / self.ID / "history.json"
        data.write_text("{}")
        info = addons.inspect_package(self.pkg("1.0.1"))
        self.assertEqual((info["action"], info["installed_version"]), ("update", "1.0.0"))
        result = addons.install(self.pkg("1.0.1", "new"), run_pip=False)
        self.assertEqual((result["action"], result["previous_version"]), ("update", "1.0.0"))
        self.assertFalse(data.exists(), "the old version's data must not be carried over")
        self.assertEqual((addons.ADDONS / self.ID / "code" / "marker.txt").read_text(), "new")
        self.assertEqual(addons.installed_version(self.ID), "1.0.1")

    def test_the_same_or_an_older_version_is_refused(self):
        addons.install(self.pkg("1.2.0"), run_pip=False)
        self.assertEqual(addons.inspect_package(self.pkg("1.2.0"))["action"], "same")
        self.assertEqual(addons.inspect_package(self.pkg("1.1.9"))["action"], "older")
        for version in ("1.2.0", "1.1.9"):
            with self.assertRaises(addons.AddonError, msg=version):
                addons.install(self.pkg(version), run_pip=False)
        self.assertEqual(addons.installed_version(self.ID), "1.2.0")

    def test_a_first_install_is_an_install(self):
        self.assertEqual(addons.inspect_package(self.pkg("0.1.0"))["action"], "install")
        self.assertEqual(addons.install(self.pkg("0.1.0"), run_pip=False)["action"], "install")


# ---------- PULSE version range, kept files on update, complete removal, confirmation notices ----------

class VersionsKeepAndPurge(unittest.TestCase):
    ID = "kp"

    def pkg(self, version, keep=None, pulse=None, extra=None):
        over = {"keep": keep} if keep is not None else {}
        if pulse is not None:
            over["pulse"] = pulse
        m = manifest(id=self.ID, version=version, mount_prefix=f"/addon/{self.ID}", data_subdir=f"addons/{self.ID}", **over)
        return package({"manifest.json": json.dumps(m), "addon.py": ADDON_PY, **(extra or {})})

    def tearDown(self):
        import shutil
        shutil.rmtree(addons.ADDONS / self.ID, ignore_errors=True)
        addons.clear_notices()

    def test_compatibility_ranges(self):
        fit = lambda low, high, v: addons.compatibility({"pulse": {"min": low, "max": high}}, v)["status"]
        self.assertEqual(fit("2.4.0", "2.9", "2.5.0"), "ok")
        self.assertEqual(fit("2.6.0", "", "2.5.0"), "pulse_too_old")
        self.assertEqual(fit("", "2.9", "3.0.0"), "pulse_too_new")
        self.assertEqual(fit("", "2.9", "2.9.7"), "ok", "a max of 2.9 covers every 2.9.x")
        self.assertEqual(fit("", "2.9.3", "2.9.4"), "pulse_too_new")
        self.assertEqual(fit("", "", "9.9.9"), "ok")

    def test_bad_ranges_and_keep_paths_are_refused(self):
        for over in ({"pulse": {"min": "x"}}, {"pulse": {"min": "3.0", "max": "2.0"}}, {"pulse": "2.5"},
                     {"keep": "config.json"}, {"keep": ["../etc"]}, {"keep": ["/abs"]}, {"keep": ["code/addon.py"]}):
            with self.assertRaises(addons.AddonError, msg=over):
                addons.validate_manifest(manifest(**over))
        self.assertEqual(addons.validate_manifest(manifest(keep=["config.json", "accounts/"]))["keep"], ["config.json", "accounts"])

    def test_an_addon_that_needs_a_newer_pulse_is_refused_and_one_for_an_older_pulse_is_not(self):
        with self.assertRaises(addons.AddonError):
            addons.install(self.pkg("1.0.0", pulse={"min": "99.0.0"}), run_pip=False)
        self.assertIsNone(addons.installed_version(self.ID))
        info = addons.inspect_package(self.pkg("1.0.0", pulse={"max": "0.1"}))
        self.assertEqual(info["compat"]["status"], "pulse_too_new")
        addons.install(self.pkg("1.0.0", pulse={"max": "0.1"}), run_pip=False)
        self.assertEqual(addons.installed_version(self.ID), "1.0.0")

    def test_the_addon_can_read_the_pulse_version(self):
        from pulseos import __version__
        c = addons.AddonCore(self.ID)
        self.assertEqual(c.PULSE_VERSION, __version__)
        self.assertEqual(c.pulse_version, __version__)
        self.assertTrue(c.is_compatible("0.1"))
        self.assertFalse(c.is_compatible("99.0"))
        self.assertEqual(len(c.program_hash()), 64)

    def test_an_update_keeps_only_the_files_the_manifest_lists(self):
        addons.install(self.pkg("1.0.0"), run_pip=False)
        base = addons.ADDONS / self.ID
        (base / "config.json").write_text('{"user": "me"}')
        (base / "accounts").mkdir()
        (base / "accounts" / "a.json").write_text("token")
        (base / "cache.bin").write_text("junk")
        addons.install(self.pkg("1.1.0", keep=["config.json", "accounts/", "missing.txt"]), run_pip=False)
        self.assertEqual((base / "config.json").read_text(), '{"user": "me"}')
        self.assertEqual((base / "accounts" / "a.json").read_text(), "token")
        self.assertFalse((base / "cache.bin").exists())
        self.assertTrue((base / "code" / "addon.py").is_file())

    def test_removing_deletes_everything_that_belongs_to_the_addon(self):
        addons.install(self.pkg("1.0.0"), run_pip=False)
        base = addons.ADDONS / self.ID
        (base / "data.json").write_text("{}")
        core.apps_store.edit(lambda apps: apps.append({"id": self.ID, "name": "Kp", "url": "x", "addon": self.ID}))
        core.add_continue({"key": f"addon:{self.ID}:1", "app": self.ID, "title": "T", "addon": self.ID})
        core.profiles.edit(lambda d: d["profiles"][0].update(order=[self.ID, "youtube"], recents=[self.ID], names={self.ID: "X"}))
        addons.remove(self.ID)
        self.assertFalse(base.exists())
        self.assertFalse(any(a["id"] == self.ID for a in core.apps_store.get()))
        p = core.profiles.get()["profiles"][0]
        self.assertEqual((p["order"], p["recents"], p["names"]), (["youtube"], [], {}))
        self.assertFalse([c for c in p["continue"] if c.get("addon") == self.ID])
        self.assertFalse([n for n in addons.notices() if n["id"] == self.ID])

    def test_installs_and_updates_leave_a_notice_until_it_is_cleared(self):
        addons.install(self.pkg("1.0.0"), run_pip=False)
        addons.install(self.pkg("1.0.1"), run_pip=False)
        notes = [n for n in addons.notices() if n["id"] == self.ID]
        self.assertEqual([(n["action"], n["version"]) for n in notes], [("update", "1.0.1")])
        addons.clear_notices()
        self.assertEqual(addons.notices(), [])


if __name__ == "__main__":
    unittest.main()
