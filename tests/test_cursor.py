# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("PULSE_DATA", tempfile.mkdtemp())

from pulseos import cursor  # noqa: E402
from pulseos.api import clean_settings  # noqa: E402


class PointerSetting(unittest.TestCase):
    def test_hidden_unless_turned_on(self):
        with mock.patch.object(cursor, "hide") as hide, mock.patch.object(cursor, "show") as show:
            cursor.apply(False)
            hide.assert_called_once()
            show.assert_not_called()
            cursor.apply(True)
            show.assert_called_once()

    def test_setting_accepts_only_true_or_false(self):
        self.assertEqual(clean_settings({"show_pointer": True}), {"show_pointer": True})
        self.assertEqual(clean_settings({"show_pointer": "yes"}), {})


if __name__ == "__main__":
    unittest.main()
