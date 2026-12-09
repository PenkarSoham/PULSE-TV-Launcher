# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("PULSE_DATA", tempfile.mkdtemp(prefix="pulse-test-"))
os.environ.setdefault("PULSE_PORT", "5999")

from pulseos.remote_input import Router  # noqa: E402


class PhoneHold(unittest.TestCase):
    def setUp(self):
        self.router = Router()
        self.calls = []
        patcher = mock.patch.object(Router, "_dispatch", lambda s, name, phase: self.calls.append((name, phase)))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_press_and_release_are_separate_so_a_hold_is_possible(self):
        self.router.press("ok")
        self.assertEqual(self.calls, [("ok", "down")])
        self.router.let_go("ok")
        self.assertEqual(self.calls, [("ok", "down"), ("ok", "up")])

    def test_releasing_a_different_key_does_nothing(self):
        self.router.press("ok")
        self.router.let_go("up")
        self.assertEqual(self.calls, [("ok", "down")])
        self.router.let_go("ok")

    def test_a_new_press_releases_the_old_one(self):
        self.router.press("ok")
        self.router.press("up")
        self.assertEqual(self.calls, [("ok", "down"), ("ok", "up"), ("up", "down")])
        self.router.let_go("up")

    def test_a_tap_is_still_down_then_up(self):
        self.router.tap("ok")
        self.assertEqual(self.calls, [("ok", "down"), ("ok", "up")])


if __name__ == "__main__":
    unittest.main()
