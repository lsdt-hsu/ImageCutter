import os
import json
from typing import Optional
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
    DEFAULT_MASK_COLOR_ARGB,
    DEFAULT_MASK_BLEND_MODE,
    MAGIC_WAND_MIN_TOLERANCE,
    MAGIC_WAND_MAX_TOLERANCE,
    DEFAULT_MAGIC_WAND_TOLERANCE,
    DEFAULT_MAGIC_WAND_CONSIDER_ALPHA,
    BRUSH_MIN_SIZE,
    BRUSH_MAX_SIZE,
    DEFAULT_BRUSH_SIZE,
    VALID_BRUSH_SHAPES,
    DEFAULT_BRUSH_SHAPE,
    MAGNETIC_LASSO_MIN_SENSITIVITY,
    MAGNETIC_LASSO_MAX_SENSITIVITY,
    DEFAULT_MAGNETIC_LASSO_SENSITIVITY,
    VALID_CUTTER_CONTROL_MODES,
    DEFAULT_CUTTER_CONTROL_MODE,
    VALID_UI_MODES,
    DEFAULT_UI_MODE,
    DEFAULT_SUPPRESS_LOW_RES_PROMPT,
    DEFAULT_SUPPRESS_OPTIONAL_DEP_PROMPT,
    DEFAULT_SUPPRESS_OPENCV_VERSION_PROMPT,
    DEFAULT_SUPPRESSED_VERSION_WARNINGS,
    DEFAULT_LANGUAGE,
)
from src.i18n import detect_system_language, normalize_language
from src.mask_color import (
    normalize_argb_hex,
    normalize_blend_mode,
    normalize_custom_colors,
    normalize_recent_colors,
    parse_hex_color,
    qcolor_from_argb_hex,
)


class SettingsManager:
    @staticmethod
    def _normalize_export_format(fmt) -> str:
        if isinstance(fmt, str) and fmt in VALID_EXPORT_FORMATS:
            return fmt
        return DEFAULT_EXPORT_FORMAT

    @staticmethod
    def _normalize_mask_color(color_str, legacy_transparent: Optional[bool] = None) -> str:
        """支援 #aarrggbb；若讀取舊版 7 碼 #rrggbb 則依 legacy_transparent 遷移 Alpha。"""
        if isinstance(color_str, str):
            raw = color_str.strip()
            bare = raw.lstrip("#")
            if len(bare) == 8:
                return normalize_argb_hex(raw, default=DEFAULT_MASK_COLOR_ARGB)
            if len(bare) == 6:
                parsed = parse_hex_color(raw)
                if parsed is not None:
                    if legacy_transparent is True:
                        parsed.setAlpha(0)
                    else:
                        parsed.setAlpha(255)
                    return parsed.name(QColor.NameFormat.HexArgb).lower()
            c = QColor(raw)
            if c.isValid():
                if legacy_transparent is True:
                    c.setAlpha(0)
                return c.name(QColor.NameFormat.HexArgb).lower()
        if legacy_transparent is False:
            return normalize_argb_hex(DEFAULT_MASK_COLOR, default="#ffffffff")
        return DEFAULT_MASK_COLOR_ARGB

    @staticmethod
    def _normalize_mask_transparent(transparent, export_format: str | None = None) -> bool:
        """相容舊介面：保留透明旗標（不再因輸出格式洗掉使用者的透明色設定）。"""
        return bool(transparent)

    @staticmethod
    def _normalize_magic_wand_tolerance(val) -> int:
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return max(MAGIC_WAND_MIN_TOLERANCE, min(MAGIC_WAND_MAX_TOLERANCE, int(val)))
        return DEFAULT_MAGIC_WAND_TOLERANCE

    @staticmethod
    def _normalize_magic_wand_consider_alpha(val) -> bool:
        if isinstance(val, bool):
            return val
        return DEFAULT_MAGIC_WAND_CONSIDER_ALPHA

    @staticmethod
    def _normalize_brush_size(val) -> int:
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return max(BRUSH_MIN_SIZE, min(BRUSH_MAX_SIZE, int(val)))
        return DEFAULT_BRUSH_SIZE

    @staticmethod
    def _normalize_brush_shape(val) -> str:
        if isinstance(val, str) and val in VALID_BRUSH_SHAPES:
            return val
        return DEFAULT_BRUSH_SHAPE

    @staticmethod
    def _normalize_magnetic_lasso_sensitivity(val) -> int:
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return max(
                MAGNETIC_LASSO_MIN_SENSITIVITY,
                min(MAGNETIC_LASSO_MAX_SENSITIVITY, int(val)),
            )
        return DEFAULT_MAGNETIC_LASSO_SENSITIVITY

    @staticmethod
    def _normalize_cutter_control_mode(val) -> str:
        if isinstance(val, str) and val in VALID_CUTTER_CONTROL_MODES:
            return val
        return DEFAULT_CUTTER_CONTROL_MODE

    @staticmethod
    def _normalize_ui_mode(val) -> str:
        if isinstance(val, str) and val in VALID_UI_MODES:
            return val
        return DEFAULT_UI_MODE

    @staticmethod
    def _normalize_suppress_low_res_prompt(val) -> bool:
        if isinstance(val, bool):
            return val
        return DEFAULT_SUPPRESS_LOW_RES_PROMPT

    @staticmethod
    def _normalize_suppress_optional_dep_prompt(val) -> bool:
        if isinstance(val, bool):
            return val
        return DEFAULT_SUPPRESS_OPTIONAL_DEP_PROMPT

    @staticmethod
    def _normalize_suppress_opencv_version_prompt(val) -> bool:
        if isinstance(val, bool):
            return val
        return DEFAULT_SUPPRESS_OPENCV_VERSION_PROMPT

    @staticmethod
    def _normalize_suppressed_version_warnings(val) -> dict[str, str]:
        if not isinstance(val, dict):
            return {}
        normalized: dict[str, str] = {}
        for k, v in val.items():
            if isinstance(k, str) and isinstance(v, str):
                nk = k.strip().lower()
                nv = v.strip()
                if nk and nv:
                    normalized[nk] = nv
        return normalized

    @staticmethod
    def _normalize_language(val) -> Optional[str]:
        return normalize_language(val)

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
            "mask_color": DEFAULT_MASK_COLOR_ARGB,
            "mask_blend_mode": DEFAULT_MASK_BLEND_MODE,
            "mask_custom_colors": normalize_custom_colors([]),
            "mask_recent_colors": [],
            "magic_wand_tolerance": DEFAULT_MAGIC_WAND_TOLERANCE,
            "magic_wand_consider_alpha": DEFAULT_MAGIC_WAND_CONSIDER_ALPHA,
            "brush_size": DEFAULT_BRUSH_SIZE,
            "brush_shape": DEFAULT_BRUSH_SHAPE,
            "magnetic_lasso_sensitivity": DEFAULT_MAGNETIC_LASSO_SENSITIVITY,
            "cutter_control_mode": DEFAULT_CUTTER_CONTROL_MODE,
            "ui_mode": DEFAULT_UI_MODE,
            "suppress_low_res_prompt": DEFAULT_SUPPRESS_LOW_RES_PROMPT,
            "suppress_optional_dep_prompt": DEFAULT_SUPPRESS_OPTIONAL_DEP_PROMPT,
            "suppress_opencv_version_prompt": DEFAULT_SUPPRESS_OPENCV_VERSION_PROMPT,
            "suppressed_version_warnings": dict(DEFAULT_SUPPRESSED_VERSION_WARNINGS),
            "language": DEFAULT_LANGUAGE,
        }
        raw_data = None
        if os.path.exists(SETTINGS_FILE):
            try:
                with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict):
                        raw_data = loaded
                        defaults.update(loaded)
            except Exception as e:
                print(f"Error loading settings: {e}")
        defaults["splitter_sizes"] = SettingsManager._normalize_splitter_sizes(
            defaults.get("splitter_sizes")
        )
        defaults["export_format"] = SettingsManager._normalize_export_format(
            defaults.get("export_format")
        )
        legacy_transparent = (
            raw_data.get("mask_transparent")
            if isinstance(raw_data, dict) and "mask_transparent" in raw_data
            else DEFAULT_MASK_TRANSPARENT
        )
        raw_color = (
            raw_data.get("mask_color")
            if isinstance(raw_data, dict) and "mask_color" in raw_data
            else DEFAULT_MASK_COLOR_ARGB
        )
        defaults["mask_color"] = SettingsManager._normalize_mask_color(
            raw_color, legacy_transparent=bool(legacy_transparent)
        )
        defaults["mask_transparent"] = (
            qcolor_from_argb_hex(defaults["mask_color"]).alpha() == 0
        )
        defaults["mask_blend_mode"] = normalize_blend_mode(
            defaults.get("mask_blend_mode")
        )
        defaults["mask_custom_colors"] = normalize_custom_colors(
            defaults.get("mask_custom_colors")
        )
        defaults["mask_recent_colors"] = normalize_recent_colors(
            defaults.get("mask_recent_colors")
        )
        defaults["magic_wand_tolerance"] = SettingsManager._normalize_magic_wand_tolerance(
            defaults.get("magic_wand_tolerance")
        )
        defaults["magic_wand_consider_alpha"] = SettingsManager._normalize_magic_wand_consider_alpha(
            defaults.get("magic_wand_consider_alpha")
        )
        defaults["brush_size"] = SettingsManager._normalize_brush_size(
            defaults.get("brush_size")
        )
        defaults["brush_shape"] = SettingsManager._normalize_brush_shape(
            defaults.get("brush_shape")
        )
        defaults["magnetic_lasso_sensitivity"] = (
            SettingsManager._normalize_magnetic_lasso_sensitivity(
                defaults.get("magnetic_lasso_sensitivity")
            )
        )
        defaults["cutter_control_mode"] = SettingsManager._normalize_cutter_control_mode(
            defaults.get("cutter_control_mode")
        )
        defaults["ui_mode"] = SettingsManager._normalize_ui_mode(
            defaults.get("ui_mode")
        )
        defaults["suppress_low_res_prompt"] = SettingsManager._normalize_suppress_low_res_prompt(
            defaults.get("suppress_low_res_prompt")
        )
        defaults["suppress_optional_dep_prompt"] = (
            SettingsManager._normalize_suppress_optional_dep_prompt(
                defaults.get("suppress_optional_dep_prompt")
            )
        )
        defaults["suppress_opencv_version_prompt"] = (
            SettingsManager._normalize_suppress_opencv_version_prompt(
                defaults.get("suppress_opencv_version_prompt")
            )
        )
        defaults["suppressed_version_warnings"] = (
            SettingsManager._normalize_suppressed_version_warnings(
                defaults.get("suppressed_version_warnings")
            )
        )
        saved_lang = SettingsManager._normalize_language(
            raw_data.get("language") if isinstance(raw_data, dict) else None
        )
        if saved_lang is not None:
            defaults["language"] = saved_lang
        else:
            defaults["language"] = detect_system_language()
            SettingsManager.save_settings(defaults)
        return defaults

    @staticmethod
    def save_settings(settings):
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(settings, f, ensure_ascii=False, indent=4)
        except Exception as e:
            print(f"Error saving settings: {e}")
