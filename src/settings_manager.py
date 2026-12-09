import os
import json
from PyQt6.QtGui import QColor
from src.constants import (
    SETTINGS_FILE,
    DEFAULT_WIN_WIDTH,
    DEFAULT_WIN_HEIGHT,
    DEFAULT_WIN_X,
    DEFAULT_WIN_Y,
    EXPORT_FORMAT_PNG,
    VALID_EXPORT_FORMATS,
    DEFAULT_EXPORT_FORMAT,
    DEFAULT_MASK_TRANSPARENT,
    DEFAULT_MASK_COLOR,
)


class SettingsManager:
    @staticmethod
    def _normalize_export_format(fmt) -> str:
        if isinstance(fmt, str) and fmt in VALID_EXPORT_FORMATS:
            return fmt
        return DEFAULT_EXPORT_FORMAT

    @staticmethod
    def _normalize_mask_color(color_str) -> str:
        if isinstance(color_str, str):
            c = QColor(color_str)
            if c.isValid():
                return c.name(QColor.NameFormat.HexRgb)
        return DEFAULT_MASK_COLOR

    @staticmethod
    def _normalize_mask_transparent(transparent, export_format: str) -> bool:
        if export_format != EXPORT_FORMAT_PNG:
            return False
        return bool(transparent)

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
            "export_folder": "",
            "export_format": DEFAULT_EXPORT_FORMAT,
            "mask_transparent": DEFAULT_MASK_TRANSPARENT,
            "mask_color": DEFAULT_MASK_COLOR,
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
        defaults["export_format"] = SettingsManager._normalize_export_format(
            defaults.get("export_format")
        )
        defaults["mask_color"] = SettingsManager._normalize_mask_color(
            defaults.get("mask_color")
        )
        defaults["mask_transparent"] = SettingsManager._normalize_mask_transparent(
            defaults.get("mask_transparent"),
            defaults["export_format"],
        )
        return defaults

    @staticmethod
    def save_settings(settings):
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(settings, f, ensure_ascii=False, indent=4)
        except Exception as e:
            print(f"Error saving settings: {e}")
