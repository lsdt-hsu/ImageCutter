import os
import json
from src.constants import (
    SETTINGS_FILE,
    DEFAULT_WIN_WIDTH,
    DEFAULT_WIN_HEIGHT,
    DEFAULT_WIN_X,
    DEFAULT_WIN_Y,
)


class SettingsManager:
    @staticmethod
    def load_settings():
        defaults = {
            "width": DEFAULT_WIN_WIDTH,
            "height": DEFAULT_WIN_HEIGHT,
            "x": DEFAULT_WIN_X,
            "y": DEFAULT_WIN_Y,
            "is_maximized": False,
            "splitter_sizes": [770, 330],
            "source_folder": "",
            "export_folder": ""
        }
        if os.path.exists(SETTINGS_FILE):
            try:
                with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    defaults.update(data)
            except Exception as e:
                print(f"Error loading settings: {e}")
        return defaults

    @staticmethod
    def save_settings(settings):
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(settings, f, ensure_ascii=False, indent=4)
        except Exception as e:
            print(f"Error saving settings: {e}")
