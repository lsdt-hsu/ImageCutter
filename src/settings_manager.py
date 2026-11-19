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
    def _normalize_splitter_sizes(sizes):
        default_sizes = [220, 660, 220]
        if not isinstance(sizes, list):
            return default_sizes
        if len(sizes) == 3 and all(isinstance(v, (int, float)) for v in sizes):
            return [int(v) for v in sizes]
        if len(sizes) == 2 and all(isinstance(v, (int, float)) for v in sizes):
            left_w = 220
            right_w = max(180, int(sizes[1]))
            center_w = max(340, int(sizes[0]) - left_w)
            return [left_w, center_w, right_w]
        return default_sizes

    @staticmethod
    def load_settings():
        defaults = {
            "width": DEFAULT_WIN_WIDTH,
            "height": DEFAULT_WIN_HEIGHT,
            "x": DEFAULT_WIN_X,
            "y": DEFAULT_WIN_Y,
            "is_maximized": False,
            "splitter_sizes": [220, 660, 220],
            "show_source_sidebar": True,
            "show_export_sidebar": True,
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
        defaults["splitter_sizes"] = SettingsManager._normalize_splitter_sizes(
            defaults.get("splitter_sizes")
        )
        return defaults

    @staticmethod
    def save_settings(settings):
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(settings, f, ensure_ascii=False, indent=4)
        except Exception as e:
            print(f"Error saving settings: {e}")
