# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import time
import unittest

os.environ.setdefault("PULSE_DATA", tempfile.mkdtemp(prefix="pulse-test-"))
os.environ.setdefault("PULSE_PORT", "5999")

from pulseos import api, core  # noqa: E402
from pulseos.agent import Feedback, Speaker  # noqa: E402


class HoldingSpeech(unittest.TestCase):
    def test_speech_waits_while_the_user_talks_and_carries_on_after(self):
        s = Speaker()
        self.assertTrue(s.gate.is_set())
        s.hold("listening", 30)
        self.assertFalse(s.gate.is_set())
        s.release("listening")
        self.assertTrue(s.gate.is_set())

    def test_two_sources_must_both_finish(self):
        s = Speaker()
        s.hold("phone", 30)
        s.hold("wake", 30)
        s.release("phone")
        self.assertFalse(s.gate.is_set())
        s.release("wake")
        self.assertTrue(s.gate.is_set())

    def test_a_phone_that_goes_away_cannot_silence_the_agent_for_ever(self):
        s = Speaker()
        s.hold("phone", 0.2)
        time.sleep(0.7)
        self.assertTrue(s.gate.is_set())

    def test_stop_clears_what_is_waiting(self):
        s = Speaker()
        s.hold("x", 30)
        s.pending = 3
        s.stop()
        self.assertEqual(s.pending, 0)


class ScreenState(unittest.TestCase):
    def setUp(self):
        self.f = Feedback()

    def test_listening_beats_thinking_beats_speaking(self):
        self.f.speaking = True
        self.assertEqual(self.f.compute(), "speaking")
        self.f.thinking, self.f.think_since = 1, time.time() - 1
        self.assertEqual(self.f.compute(), "thinking")
        self.f.listen_until = time.time() + 30
        self.assertEqual(self.f.compute(), "listening")

    def test_quick_commands_do_not_flash_the_thinking_light(self):
        self.f.thinking, self.f.think_since = 1, time.time()
        self.assertEqual(self.f.compute(), "idle")

    def test_thinking_lasts_until_the_first_word(self):
        self.f.awaiting_voice = time.time() + 10
        self.assertEqual(self.f.compute(), "thinking")
        self.f.speech(True)
        self.assertEqual(self.f.compute(), "speaking")

    def test_listening_lapses_by_itself(self):
        self.f.listen_until = time.time() - 1
        self.assertEqual(self.f.compute(), "idle")


class Settings(unittest.TestCase):
    def test_new_keys_reach_people_with_an_older_settings_file(self):
        store = core.Store("old-settings", core.DEFAULT_SETTINGS)
        store.data = store._merge({"agent": {"speak": False, "voice": "x"}})
        self.assertFalse(store.data["agent"]["speak"])                       # their choice is kept
        self.assertEqual(store.data["agent"]["voice_gender"], "male")        # the new key arrives
        self.assertEqual(store.data["ambient"]["style"], "dynamic")

    def test_voice_and_effect_settings_are_validated(self):
        clean = api.clean_settings({"agent": {"voice_gender": "robot", "voice_engine": "magic", "effect_size": 9999}})["agent"]
        self.assertEqual((clean["voice_gender"], clean["voice_engine"], clean["effect_size"]), ("male", "natural", 120))
        self.assertEqual(api.clean_settings({"agent": {"voice_gender": "female"}})["agent"]["voice_gender"], "female")

    def test_ambient_style_must_be_known(self):
        self.assertNotIn("ambient", api.clean_settings({"ambient": {"style": "disco", "interval": 20}}))
        self.assertEqual(api.clean_settings({"ambient": {"style": "aurora", "interval": 1}})["ambient"], {"style": "aurora", "interval": 5})


if __name__ == "__main__":
    unittest.main()
