# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["PULSE_DATA"] = tempfile.mkdtemp(prefix="pulse-test-")
os.environ["PULSE_PORT"] = "5999"
for name in ("GROQ_API_KEY", "TMDB_API_KEY", "YOUTUBE_API_KEY"):
    os.environ.pop(name, None)

from pulseos import actions, api, core, security, services  # noqa: E402
from pulseos.agent import agent, normalise  # noqa: E402
from pulseos.cec import CecBridge, keyboard_ids, parse_traffic  # noqa: E402
from pulseos.integrity import SessionGuard, parse_verify  # noqa: E402
from pulseos.remote_input import Overlay, router  # noqa: E402
from pulseos.updates import parse_status, parse_upgradable  # noqa: E402


class Shutdown(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "session.json"

    def guard(self, boot):
        return SessionGuard(self.path, boot)

    def test_first_start_is_clean(self):
        self.assertFalse(self.guard("a").start())

    def test_power_cut_is_detected_until_acknowledged(self):
        self.guard("a").start()
        second = self.guard("b")
        self.assertTrue(second.start())
        second.mark_clean()  # even a clean restart keeps the check owed
        third = self.guard("c")
        self.assertTrue(third.start())
        third.resolve()
        third.mark_clean()
        self.assertFalse(self.guard("d").start())

    def test_button_shutdown_is_clean(self):
        first = self.guard("a")
        first.start()
        first.mark_clean()
        self.assertFalse(self.guard("b").start())

    def test_app_restart_in_same_boot_is_not_a_power_cut(self):
        self.guard("a").start()
        self.assertFalse(self.guard("a").start())

    def test_torn_marker_counts_as_unclean(self):
        self.path.write_text("{")
        self.assertTrue(self.guard("a").start())

    def test_verify_ignores_config_files(self):
        here = __file__
        out = f"??5??????   {here}\n??5?????? c /etc/hosts\n??5??????   /usr/share/doc/x\nmissing     /usr/lib/pulse-none\n"
        self.assertEqual([p["state"] for p in parse_verify(out)], ["changed", "missing"])


class Storage(unittest.TestCase):
    def test_corrupt_file_falls_back_to_backup(self):
        store = core.Store("probe", {"n": 0})
        store.update({"n": 1})
        store.update({"n": 2})
        store.path.write_text("garbage")
        again = core.Store("probe", {"n": 0})
        self.assertEqual(again.get()["n"], 1)
        self.assertTrue(again.recovered)

    def test_placeholder_keys_are_ignored(self):
        os.environ["GROQ_API_KEY"] = "gsk_your_key_here"
        self.assertEqual(core.api_key("groq"), "")
        del os.environ["GROQ_API_KEY"]


class Cec(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_traffic("TRAFFIC: [ 12]\t>> 04:44:01"), (0, 0x44, [1]))
        self.assertIsNone(parse_traffic("TRAFFIC: [ 12]\t<< 40:44:01"))
        self.assertIsNone(parse_traffic(">> 04"))

    def test_keyboard_is_found_enabled_or_disabled(self):
        pointer = "    vc4-hdmi-0    id=7    [slave  pointer  (2)]\n"
        for keyboard in ("    vc4-hdmi-0    id=9    [slave  keyboard (3)]\n", "~ vc4-hdmi-0    id=9    [floating slave]\n"):
            self.assertEqual(keyboard_ids(pointer + keyboard, "vc4-hdmi-0"), ["9"])

    def test_press_and_release(self):
        bridge, seen = CecBridge(), []
        bridge.on_key = lambda *a: seen.append(a)
        bridge.handle_line(">> 04:44:00")
        bridge.handle_line(">> 04:45")
        bridge.handle_line(">> 04:45")
        self.assertEqual(seen, [("ok", 0, True), ("ok", 0, False)])

    def test_default_mapping_can_be_overridden(self):
        self.assertEqual(router.mapping("home")["2"], "recents")
        core.settings.update({"button_map": {"home": {"2": "default", "1": "search"}}})
        self.assertEqual(router.mapping("home"), {"1": "search", "3": "panel"})
        core.settings.update({"button_map": {}})


class ControlPanel(unittest.TestCase):
    def setUp(self):
        self.panel = Overlay()
        self.panel.render = lambda: None  # nothing to draw on
        self.volume = {"available": True, "level": 40, "muted": False}
        self.panel._read_status = lambda: {"volume": dict(self.volume), "outputs": [],
                                           "wifi": {"enabled": True, "ip": "", "connections": []},
                                           "bluetooth": {"powered": False, "devices": []}}
        patches = [mock.patch("pulseos.widgets.weather_line", return_value=""),
                   mock.patch("pulseos.remote_input.system.set_volume", self.set_volume)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.panel.show("panel")

    def set_volume(self, level=None, delta=None, mute=None):
        self.volume["level"] += delta or 0
        return dict(self.volume)

    def press(self, *keys):
        for key in keys:
            self.panel.key(key)
        return self.panel.items[self.panel.focus]["id"]

    def test_column_is_kept_through_single_item_rows(self):
        self.assertEqual(self.press("right", "right", "right"), "settings")
        self.assertEqual(self.press("down"), "volume")
        self.assertEqual(self.press("up"), "settings")

    def test_left_and_right_change_volume_on_the_slider(self):
        self.assertEqual(self.press("down", "right", "right"), "volume")
        self.assertEqual(self.panel.items[self.panel.focus]["level"], 50)

    def test_focus_stops_at_the_ends(self):
        self.assertEqual(self.press("up", "left"), "home")
        self.assertEqual(self.press(*["down"] * 20), "ambient")  # still on the left side

    def test_back_returns_to_the_panel_then_closes(self):
        self.panel.select("view:sleep")
        self.assertEqual(self.panel.view, "sleep")
        self.panel.key("back")
        self.assertEqual(self.panel.view, "panel")
        self.panel.key("back")
        self.assertFalse(self.panel.open)

    def test_power_view_starts_on_cancel(self):
        self.panel.show("power")
        self.assertEqual(self.panel.items[self.panel.focus]["id"], "close")


class Icons(unittest.TestCase):
    def test_every_used_icon_exists(self):
        root = Path(__file__).resolve().parent.parent
        known = set(re.findall(r"^  (\w+): '", (root / "remote/www/icons.js").read_text(), re.M))
        used = set()
        for path in [*root.glob("web/js/*.js"), root / "web/overlay.js", root / "remote/www/app.js"]:
            used |= set(re.findall(r"icon\('(\w+)'", path.read_text()))
            used |= set(re.findall(r"glyph: '(\w+)'", path.read_text()))
        used |= set(re.findall(r'data-icon="(\w+)"', (root / "remote/www/index.html").read_text()))
        used |= set(re.findall(r'"icon": "(\w+)"', (root / "pulseos/remote_input.py").read_text()))
        used |= set(re.findall(r"category\('(\w+)'", (root / "web/js/views.js").read_text()))
        self.assertGreater(len(used), 40)
        self.assertEqual(used - known, set())


class Updates(unittest.TestCase):
    def test_upgradable(self):
        out = "Listing...\nchromium/stable 2.0 arm64 [upgradable from: 1.0]\n"
        self.assertEqual(parse_upgradable(out), [{"name": "chromium", "new": "2.0", "old": "1.0"}])

    def test_progress(self):
        text = "dlstatus:1:50.0:Downloading\npmstatus:vim:50.0:Installing vim\n"
        self.assertEqual(parse_status(text), {"state": "running", "percent": 65, "message": "Installing vim"})
        self.assertEqual(parse_status(text + "pulse:done:0\n")["state"], "done")
        self.assertEqual(parse_status("pulse:done:100\n")["state"], "failed")


class Agent(unittest.TestCase):
    def setUp(self):
        agent.pending = None

    def test_wake_word_and_politeness_are_removed(self):
        self.assertEqual(normalise("Hey Pulse, can you open YouTube please?"), "open youtube")

    def test_common_commands_match_locally(self):
        for text in ("go home", "volume up", "set volume to twenty", "pause", "search for dune on prime video",
                     "play lofi on youtube", "set a sleep timer for 30 minutes", "open netflix", "turn off the tv",
                     "what is the weather", "shut down", "remind me to call in 5 minutes"):
            command = normalise(text)
            self.assertTrue(any(p.match(command) for p, _ in agent.rules.table), text)

    def test_power_needs_confirmation(self):
        calls, original = [], actions.power
        actions.power = lambda kind: calls.append(kind)
        try:
            self.assertIn("Say yes", agent.rules.match("shut down"))
            self.assertEqual(agent._confirmation("no"), "Cancelled.")
            self.assertIsNone(agent._confirmation("yes"))
            self.assertEqual(calls, [])
        finally:
            actions.power = original


class History(unittest.TestCase):
    def test_identify(self):
        self.assertEqual(services.identify("https://www.youtube.com/tv#/watch?v=abcdefghijk"), ("youtube", "yt:abcdefghijk"))
        self.assertEqual(services.identify("https://www.primevideo.com/detail/0ABCDEF123/ref=x"), ("prime", "prime:0ABCDEF123"))
        self.assertIsNone(services.identify("http://127.0.0.1:5999/"))


class Api(unittest.TestCase):
    def setUp(self):
        self.client = api.app.test_client()
        self.token = core.secrets_store.data["local_token"]

    def get(self, path, token=None, host="127.0.0.1:5999", addr="127.0.0.1"):
        return self.client.get(path, headers={"X-Pulse-Token": token or "", "Host": host},
                               environ_base={"REMOTE_ADDR": addr})

    def test_token_required(self):
        self.assertEqual(self.get("/api/apps").status_code, 401)
        self.assertEqual(self.get("/api/apps", self.token).status_code, 200)

    def test_local_token_is_useless_remotely(self):
        self.assertEqual(self.get("/api/apps", self.token, addr="192.168.1.9").status_code, 401)
        self.assertNotIn(self.token.encode(), self.get("/", addr="192.168.1.9").data)

    def test_dns_rebinding_blocked(self):
        self.assertEqual(self.get("/", host="attacker.example").status_code, 403)

    def test_pairing_locks_after_wrong_codes(self):
        code, _ = security.start_pairing()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(security.MAX_ATTEMPTS):
            self.assertIsNone(security.pair(wrong, "x")[0])
        self.assertIsNone(security.pair(code, "x")[0])

    def test_media_cannot_escape(self):
        self.assertEqual(self.get(f"/media/file?path=/etc/passwd&t={self.token}").status_code, 404)

    def test_settings_are_validated(self):
        clean = api.clean_settings({"dock_scale": 900, "appearance": "x", "nope": 1, "caffeine": "yes", "dnd": True})
        self.assertEqual(clean, {"dock_scale": 150, "dnd": True})

    def test_only_web_addresses_become_apps(self):
        self.assertIsNone(api.new_app({"name": "x", "url": "file:///etc/passwd"}))
        self.assertEqual(api.new_app({"name": "x", "url": "example.com"})["url"], "https://example.com")

    def test_backup_round_trip(self):
        self.assertTrue(api.valid_backup(json.loads(json.dumps(api.backup_data()))))
        self.assertFalse(api.valid_backup({"pulse_backup": 1}))


if __name__ == "__main__":
    unittest.main()
