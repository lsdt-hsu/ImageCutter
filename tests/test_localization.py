import json
import os
import string
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QLocale, QPoint, QPointF
from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import QAbstractButton, QColorDialog, QLabel

from main import install_qt_translations
from src.constants import (
    CUTTER_CONTROL_PANEL,
    DEFAULT_EXPORT_FORMAT,
    DEFAULT_LANGUAGE,
    DEFAULT_MASK_COLOR,
    DEFAULT_MASK_TRANSPARENT,
    DEFAULT_UI_MODE,
    DEFAULT_WIN_HEIGHT,
    DEFAULT_WIN_WIDTH,
    DEFAULT_WIN_X,
    DEFAULT_WIN_Y,
    EXPORT_FORMAT_PNG,
    LANG_EN,
    LANG_JA,
    LANG_KO,
    LANG_ZH_CN,
    LANG_ZH_TW,
    LANGUAGE_DISPLAY_NAMES,
    LOCALES_DIR,
    SUPPORTED_LANGUAGES,
    UI_MODE_STANDARD,
)
from src.dialogs import SettingsDialog
from src.i18n import (
    detect_system_language,
    get_language,
    match_language_tag,
    resolve_and_persist_language,
    set_language,
    t,
)
from src.main_window import MainWindow
from src.settings_manager import SettingsManager
from tests.helpers import ensure_qapp


def _extract_format_fields(text: str) -> set[str]:
    formatter = string.Formatter()
    return {
        field_name
        for _, field_name, _, _ in formatter.parse(text)
        if field_name is not None
    }


def _make_settings(**overrides):
    base = {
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
        "magic_wand_tolerance": 28,
        "magic_wand_consider_alpha": False,
        "cutter_control_mode": CUTTER_CONTROL_PANEL,
        "ui_mode": UI_MODE_STANDARD,
        "suppress_low_res_prompt": False,
        "suppress_optional_dep_prompt": False,
        "language": DEFAULT_LANGUAGE,
    }
    base.update(overrides)
    return base


class TestLocalization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def setUp(self):
        self._orig_locale = QLocale()
        self._orig_language = get_language()
        self.addCleanup(self._cleanup_translations)

    def _cleanup_translations(self):
        for translator in getattr(self.app, "_qt_translators", []):
            self.app.removeTranslator(translator)
            if hasattr(translator, "deleteLater"):
                translator.deleteLater()
        self.app._qt_translators = []
        QLocale.setDefault(self._orig_locale)
        set_language(self._orig_language)

    def test_locale_catalogs_exist_with_matching_keys_and_placeholders(self):
        catalogs: dict[str, dict[str, str]] = {}
        for lang in SUPPORTED_LANGUAGES:
            path = os.path.join(LOCALES_DIR, f"{lang}.json")
            self.assertTrue(os.path.exists(path), f"Missing locale catalog: {path}")
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.assertIsInstance(data, dict)
            catalogs[lang] = data

        base_keys = set(catalogs[LANG_EN].keys())
        self.assertGreater(len(base_keys), 50)

        for lang, data in catalogs.items():
            self.assertEqual(set(data.keys()), base_keys, f"Key mismatch in {lang}")
            for key, val in data.items():
                self.assertIsInstance(val, str, f"{lang}:{key} must be str")
                self.assertTrue(val.strip(), f"{lang}:{key} must not be empty")
                self.assertEqual(
                    _extract_format_fields(val),
                    _extract_format_fields(catalogs[LANG_EN][key]),
                    f"Format field mismatch for {lang}:{key}",
                )

    def test_match_language_tag_and_detect_system_language(self):
        cases = [
            ("zh-TW", LANG_ZH_TW),
            ("zh_Hant_TW", LANG_ZH_TW),
            ("zh-HK", LANG_ZH_TW),
            ("zh-MO", LANG_ZH_TW),
            ("Chinese (Traditional)_Taiwan", LANG_ZH_TW),
            ("zh-CN", LANG_ZH_CN),
            ("zh_Hans_CN", LANG_ZH_CN),
            ("zh-SG", LANG_ZH_CN),
            ("zh", LANG_ZH_CN),
            ("ja-JP", LANG_JA),
            ("Japanese_Japan", LANG_JA),
            ("ko-KR", LANG_KO),
            ("Korean_Korea", LANG_KO),
            ("en-US", LANG_EN),
            ("en_GB.UTF-8", LANG_EN),
            ("fr-FR", None),
            ("de-DE", None),
            ("C", None),
            ("POSIX", None),
            ("", None),
        ]
        for raw, expected in cases:
            self.assertEqual(match_language_tag(raw), expected, f"Failed for {raw!r}")

        self.assertEqual(detect_system_language(["fr-FR", "de-DE"]), DEFAULT_LANGUAGE)
        self.assertEqual(detect_system_language([]), DEFAULT_LANGUAGE)
        self.assertEqual(detect_system_language(["fr-FR", "ja-JP"]), LANG_JA)

    def test_first_time_detection_and_persistence_in_resolve_and_settings_manager(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = os.path.join(tmpdir, "settings.json")

            # 1. settings.json 不存在 -> 自動偵測並立即寫入
            lang = resolve_and_persist_language(cfg_path, detect_fn=lambda: LANG_JA)
            self.assertEqual(lang, LANG_JA)
            self.assertEqual(get_language(), LANG_JA)
            with open(cfg_path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            self.assertEqual(saved["language"], LANG_JA)

            # 2. 已儲存語系時，直接採用已儲存值而不呼叫偵測函式
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"language": LANG_KO, "width": 900}, f)

            def _should_not_run():
                raise AssertionError("Detector should not be called when language is already saved")

            lang2 = resolve_and_persist_language(cfg_path, detect_fn=_should_not_run)
            self.assertEqual(lang2, LANG_KO)
            self.assertEqual(get_language(), LANG_KO)

        # 3. SettingsManager.load_settings 初次偵測（無 language 欄位）時立即儲存並保留既有設定
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = os.path.join(tmpdir, "settings.json")
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"width": 999, "ui_mode": "compact"}, f)

            with patch("src.settings_manager.SETTINGS_FILE", cfg_path), \
                 patch("src.settings_manager.detect_system_language", return_value=LANG_ZH_CN):
                loaded = SettingsManager.load_settings()

            self.assertEqual(loaded["language"], LANG_ZH_CN)
            self.assertEqual(loaded["width"], 999)
            self.assertEqual(loaded["ui_mode"], "compact")

            with open(cfg_path, "r", encoding="utf-8") as f:
                persisted = json.load(f)
            self.assertEqual(persisted["language"], LANG_ZH_CN)
            self.assertEqual(persisted["width"], 999)

            # 無論系統語系之後偵測為何，已有 language 時應保留使用者設定
            with patch("src.settings_manager.SETTINGS_FILE", cfg_path), \
                 patch("src.settings_manager.detect_system_language", return_value=LANG_EN):
                reloaded = SettingsManager.load_settings()
            self.assertEqual(reloaded["language"], LANG_ZH_CN)

    def test_install_qt_translations_for_all_supported_languages(self):
        expected_color_labels = {
            LANG_ZH_TW: ("基本顏色", "自訂顏色", "確定", "取消"),
            LANG_ZH_CN: ("基本颜色", "自定义颜色", "确定", "取消"),
            LANG_EN: ("Basic colors", "Custom colors", "OK", "Cancel"),
            LANG_JA: ("基本カラー", "カスタムカラー", "OK", "キャンセル"),
            LANG_KO: ("기본 색상", "사용자 정의 색상", "확인", "취소"),
        }

        for lang, expected_tokens in expected_color_labels.items():
            installed = install_qt_translations(self.app, lang)
            self.assertGreaterEqual(len(installed), 1, f"No translator installed for {lang}")
            self.assertEqual(self.app._qt_translators, installed)

            dlg = QColorDialog()
            self.addCleanup(dlg.deleteLater)
            label_texts = " ".join(w.text() for w in dlg.findChildren(QLabel) if w.text())
            button_texts = " ".join(
                w.text() for w in dlg.findChildren(QAbstractButton) if w.text()
            )
            all_texts = f"{label_texts} {button_texts}"
            for token in expected_tokens:
                self.assertIn(token, all_texts, f"Missing {token!r} in QColorDialog for {lang}")

        # Calling twice remains idempotent
        installed_zh_tw = install_qt_translations(self.app, LANG_ZH_TW)
        installed_again = install_qt_translations(self.app, LANG_ZH_TW)
        self.assertEqual(len(installed_again), len(installed_zh_tw))
        self.assertEqual(self.app._qt_translators, installed_again)
        self.assertEqual(self.app.translate("QPlatformTheme", "OK"), "確定")
        self.assertEqual(self.app.translate("QPlatformTheme", "Cancel"), "取消")
        self.assertIn("複製", self.app.translate("QWidgetTextControl", "&Copy"))

    def test_settings_dialog_language_selector(self):
        set_language(LANG_ZH_TW)
        dlg = SettingsDialog(
            export_format=EXPORT_FORMAT_PNG,
            mask_transparent=True,
            mask_color="#ffffff",
            language=LANG_JA,
        )
        self.addCleanup(dlg.deleteLater)

        self.assertEqual(dlg.combo_language.count(), len(SUPPORTED_LANGUAGES))
        for i, code in enumerate(SUPPORTED_LANGUAGES):
            self.assertEqual(dlg.combo_language.itemData(i), code)
            self.assertEqual(dlg.combo_language.itemText(i), LANGUAGE_DISPLAY_NAMES[code])

        self.assertEqual(dlg.get_language(), LANG_JA)

        ko_idx = dlg.combo_language.findData(LANG_KO)
        self.assertGreaterEqual(ko_idx, 0)
        dlg.combo_language.setCurrentIndex(ko_idx)
        self.assertEqual(dlg.get_language(), LANG_KO)

        for lang in SUPPORTED_LANGUAGES:
            set_language(lang)
            sdlg = SettingsDialog(
                export_format=EXPORT_FORMAT_PNG,
                mask_transparent=True,
                mask_color="#ffffff",
                language=lang,
            )
            self.addCleanup(sdlg.deleteLater)
            sdlg.adjustSize()
            self.assertLessEqual(
                sdlg.sizeHint().height(),
                420,
                f"SettingsDialog too tall ({sdlg.sizeHint().height()}px) in {lang}",
            )

    def test_main_window_live_language_switching_and_mini_panel_width(self):
        settings = _make_settings(
            language=LANG_ZH_TW,
            ui_mode=DEFAULT_UI_MODE,
            width=720,
            height=480,
            splitter_sizes=[124, 472, 124],
            suppress_low_res_prompt=True,
        )
        with patch("src.main_window.SettingsManager.load_settings", return_value=dict(settings)), \
             patch("src.main_window.SettingsManager.save_settings"):
            win = MainWindow()
            try:
                win._has_checked_startup_resolution = True
                win.show()
                pm = QPixmap(200, 200)
                pm.fill(QColor("#115577"))
                win.image_display.set_pixmap(pm)

                for lang in SUPPORTED_LANGUAGES:
                    win.apply_language(lang)
                    self.assertEqual(win.language, lang)
                    self.assertEqual(win.windowTitle(), t("app.title"))
                    self.assertEqual(win.btn_settings.text(), f"⚙ {t('toolbar.settings')}")
                    self.assertEqual(win.source_sidebar.btn_source.text(), t("sidebar.source.btn"))
                    self.assertEqual(win.export_sidebar.btn_export.text(), t("sidebar.export.btn"))
                    self.assertEqual(win.op_hint.lbl_right.text(), t("hint.normal_right"))

                    # 確認迷你密度浮動控制面板在所有語系（包含英文）下寬度均 < 200px
                    win.on_radial_action("arc_cutter")
                    arc = win.state.active_cutter
                    arc.on_left_click(win._canvas_context, QPointF(20, 28), QPoint(12, 20))
                    arc.on_left_click(win._canvas_context, QPointF(80, 28), QPoint(72, 20))
                    arc.on_left_click(win._canvas_context, QPointF(50, 58), QPoint(42, 50))
                    panel = win.image_scroll_area.floating_panel
                    panel.set_density("mini")
                    self.app.processEvents()
                    self.assertTrue(panel.isVisible())
                    self.assertLess(
                        panel.width(),
                        200,
                        f"Arc mini floating panel too wide ({panel.width()}px) in {lang}",
                    )
                    win.exit_to_normal_mode()

                    # 確認筆刷裁切迷你密度浮動面板在所有語系下寬度均 < 200px
                    win.on_radial_action("brush_cutter")
                    panel.set_density("mini")
                    self.app.processEvents()
                    self.assertTrue(panel.isVisible())
                    self.assertLess(
                        panel.width(),
                        200,
                        f"Brush mini floating panel too wide ({panel.width()}px) in {lang}",
                    )
                    win.exit_to_normal_mode()

                    # 確認磁性套索迷你密度浮動面板在所有語系下寬度均 < 200px
                    win.on_radial_action("magnetic_lasso")
                    panel.set_density("mini")
                    self.app.processEvents()
                    self.assertTrue(panel.isVisible())
                    self.assertLess(
                        panel.width(),
                        200,
                        f"MagneticLasso mini floating panel too wide ({panel.width()}px) in {lang}",
                    )
                    win.exit_to_normal_mode()
            finally:
                win.close()
