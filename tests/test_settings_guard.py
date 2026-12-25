from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import patch

from src.settings_manager import SettingsManager


class TestSettingsWriteGuard(unittest.TestCase):
    def test_unpatched_save_to_project_settings_raises(self):
        with self.assertRaises(AssertionError):
            SettingsManager.save_settings({})

    def test_save_to_temp_settings_file_succeeds(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = os.path.join(tmpdir, "settings.json")
            with patch("src.settings_manager.SETTINGS_FILE", tmp_path):
                SettingsManager.save_settings({"ui_mode": "compact"})
            self.assertTrue(os.path.exists(tmp_path))
            with open(tmp_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(data, {"ui_mode": "compact"})


if __name__ == "__main__":
    unittest.main()
