import json
import os
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QDialog

from src.constants import (
    CUTTER_CONTROL_CURSOR,
    DEFAULT_EXPORT_FORMAT,
    DEFAULT_LANGUAGE,
    DEFAULT_MASK_BLEND_MODE,
    DEFAULT_MASK_COLOR_ARGB,
    DEFAULT_WIN_HEIGHT,
    DEFAULT_WIN_WIDTH,
    DEFAULT_WIN_X,
    DEFAULT_WIN_Y,
    EXPORT_FORMAT_ORIGINAL,
    EXPORT_FORMAT_PNG,
    LANG_ZH_TW,
    MASK_BASIC_PALETTE_20,
    MASK_BASIC_TRANSPARENT_COLOR,
    MASK_BLEND_OVERLAY,
    MASK_BLEND_REPLACE,
    MASK_CUSTOM_COLOR_COUNT,
    MASK_RECENT_COLOR_COUNT,
    SUPPORTED_LANGUAGES,
    UI_MODE_COMPACT,
    UI_MODE_STANDARD,
)
from src.cutters.brush_cutter import BrushMaskItem, BrushStroke
from src.cutters.magic_wand_cutter import RegionMaskItem
from src.cutters.rect_cutter import RectMaskItem
from src.exporter import export_cropped_image
from src.i18n import get_language, set_language, t
from src.main_window import MainWindow
from src.mask_color import (
    apply_recent_colors_on_confirm,
    assign_custom_color_slot,
    effective_mask_color_for_format,
    find_closest_similar_color,
    format_supports_alpha,
    normalize_argb_hex,
    normalize_custom_colors,
    qcolor_from_argb_hex,
)
from src.settings_manager import SettingsManager
from src.widgets.mask_color_dialog import MaskColorButton, MaskColorDialog
from tests.helpers import ensure_qapp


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
        "mask_transparent": True,
        "mask_color": DEFAULT_MASK_COLOR_ARGB,
        "mask_blend_mode": DEFAULT_MASK_BLEND_MODE,
        "mask_custom_colors": normalize_custom_colors([]),
        "mask_recent_colors": [],
        "magic_wand_tolerance": 28,
        "magic_wand_consider_alpha": False,
        "cutter_control_mode": CUTTER_CONTROL_CURSOR,
        "ui_mode": UI_MODE_STANDARD,
        "suppress_low_res_prompt": True,
        "suppress_optional_dep_prompt": True,
        "language": LANG_ZH_TW,
    }
    base.update(overrides)
    return base


class TestMaskColorLogic(unittest.TestCase):
    def test_normalize_and_legacy_settings_migration(self):
        self.assertEqual(normalize_argb_hex("#00ffffff"), "#00ffffff")
        self.assertEqual(normalize_argb_hex("#123456"), "#ff123456")
        self.assertEqual(normalize_argb_hex("80AABBCC"), "#80aabbcc")
        self.assertEqual(normalize_argb_hex("invalid", default="#ff010203"), "#ff010203")

        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = os.path.join(tmpdir, "settings.json")
            # 舊版 7 碼 + mask_transparent=True + export_format=original -> 保留全透明不洗掉
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "export_format": EXPORT_FORMAT_ORIGINAL,
                        "mask_transparent": True,
                        "mask_color": "#abcdef",
                        "language": LANG_ZH_TW,
                    },
                    f,
                )
            with patch("src.settings_manager.SETTINGS_FILE", cfg_path):
                loaded = SettingsManager.load_settings()
            self.assertEqual(loaded["mask_color"], "#00abcdef")
            self.assertTrue(loaded["mask_transparent"])
            self.assertEqual(len(loaded["mask_custom_colors"]), MASK_CUSTOM_COLOR_COUNT)
            self.assertTrue(all(c == "#ffffffff" for c in loaded["mask_custom_colors"]))

            # 舊版 7 碼 + mask_transparent=False -> #ffrrggbb
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "mask_transparent": False,
                        "mask_color": "#112233",
                        "language": LANG_ZH_TW,
                    },
                    f,
                )
            with patch("src.settings_manager.SETTINGS_FILE", cfg_path):
                loaded2 = SettingsManager.load_settings()
            self.assertEqual(loaded2["mask_color"], "#ff112233")
            self.assertFalse(loaded2["mask_transparent"])

    def test_recent_colors_confirm_rules_and_custom_assignment(self):
        custom = normalize_custom_colors(["#ff112233"])
        recent = ["#ffaa0000", "#80bb0000", "#ffcc0000"]

        # 1. 已在最近使用色中 -> 移到第 1 格（即使 picked_from_basic=True，仍依第一優先判斷）
        r1 = apply_recent_colors_on_confirm(
            "#80bb0000", custom, recent, picked_from_basic=True
        )
        self.assertEqual(r1, ["#80bb0000", "#ffaa0000", "#ffcc0000"])

        # Alpha 不同不算同色
        r_diff_alpha = apply_recent_colors_on_confirm(
            "#ffbb0000", custom, recent, picked_from_basic=False
        )
        self.assertEqual(r_diff_alpha[0], "#ffbb0000")
        self.assertIn("#80bb0000", r_diff_alpha)

        # 2. 不在最近使用色，但是自訂色 -> 不加入最近使用色
        r2 = apply_recent_colors_on_confirm(
            "#ff112233", custom, recent, picked_from_basic=False
        )
        self.assertEqual(r2, recent)

        # 3. 直接從基本色選的（且不在最近使用色）-> 不加入最近使用色
        r3 = apply_recent_colors_on_confirm(
            MASK_BASIC_PALETTE_20[0], custom, recent, picked_from_basic=True
        )
        self.assertEqual(r3, recent)

        # 4. 與基本色同色碼，但非直接從基本色選的 -> 必須加入最近使用色
        r4 = apply_recent_colors_on_confirm(
            MASK_BASIC_PALETTE_20[0], custom, recent, picked_from_basic=False
        )
        self.assertEqual(r4[0], MASK_BASIC_PALETTE_20[0])

        # 5. 右鍵覆寫自訂色時，若該色碼存在於最近使用色中，必須自最近使用色移除
        new_custom, new_recent = assign_custom_color_slot(
            2, "#80bb0000", custom, recent
        )
        self.assertEqual(new_custom[2], "#80bb0000")
        self.assertNotIn("#80bb0000", new_recent)
        self.assertEqual(new_recent, ["#ffaa0000", "#ffcc0000"])

        # 6. 上限 8 筆（MASK_RECENT_COLOR_COUNT）
        self.assertEqual(MASK_CUSTOM_COLOR_COUNT, 8)
        self.assertEqual(MASK_RECENT_COLOR_COUNT, 8)
        full_recent = [f"#ff0000{i:02x}" for i in range(MASK_RECENT_COLOR_COUNT)]
        r_cap = apply_recent_colors_on_confirm(
            "#ff998877", custom, full_recent, picked_from_basic=False
        )
        self.assertEqual(len(r_cap), MASK_RECENT_COLOR_COUNT)
        self.assertEqual(r_cap[0], "#ff998877")
        self.assertNotIn(full_recent[-1], r_cap)

    def test_similar_color_detection_and_format_downgrade(self):
        custom = normalize_custom_colors(["#ff102030"])
        recent = ["#80506070"]

        # 完全相等回傳 None
        self.assertIsNone(find_closest_similar_color("#ff102030", custom, recent))
        # 相近但不同 -> 命中
        self.assertEqual(
            find_closest_similar_color("#ff142434", custom, recent),
            ("#ff102030", "custom"),
        )
        self.assertEqual(
            find_closest_similar_color("#84506070", custom, recent),
            ("#80506070", "recent"),
        )
        # 差異過大 -> None
        self.assertIsNone(find_closest_similar_color("#ffff0000", custom, recent))

        # 格式支援判定
        self.assertTrue(format_supports_alpha("PNG"))
        self.assertTrue(format_supports_alpha("WEBP"))
        self.assertFalse(format_supports_alpha("JPEG"))
        self.assertFalse(format_supports_alpha("BMP"))

        self.assertEqual(
            effective_mask_color_for_format("#00ffffff", MASK_BLEND_REPLACE, format_supports_transparent=True),
            ("#00ffffff", True, MASK_BLEND_REPLACE),
        )
        self.assertEqual(
            effective_mask_color_for_format("#00112233", MASK_BLEND_OVERLAY, format_supports_transparent=False),
            ("#ff112233", False, MASK_BLEND_REPLACE),
        )
        self.assertEqual(
            effective_mask_color_for_format("#80112233", MASK_BLEND_OVERLAY, format_supports_transparent=True),
            ("#80112233", False, MASK_BLEND_OVERLAY),
        )
        self.assertEqual(
            effective_mask_color_for_format("#80112233", MASK_BLEND_OVERLAY, format_supports_transparent=False),
            ("#ff112233", False, MASK_BLEND_REPLACE),
        )


class TestMaskColorRenderingAndDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def setUp(self):
        self._orig_lang = get_language()
        set_language(LANG_ZH_TW)
        self.addCleanup(lambda: set_language(self._orig_lang))

    def test_semi_transparent_replace_vs_overlay_across_mask_types(self):
        def _render_with_mask(mask) -> QImage:
            img = QImage(20, 20, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(QColor(0, 0, 255, 255))  # 原圖純藍
            p = QPainter(img)
            mask.draw(p, alpha=255, scale=1.0, margin_offset=0.0)
            p.end()
            return img.convertToFormat(QImage.Format.Format_ARGB32)

        # 1. RectMaskItem
        r_rep = RectMaskItem(rect=(4, 4, 10, 10), transparent=False, color="#80ff0000", blend_mode=MASK_BLEND_REPLACE)
        r_ovr = RectMaskItem(rect=(4, 4, 10, 10), transparent=False, color="#80ff0000", blend_mode=MASK_BLEND_OVERLAY)
        self.assertNotEqual(r_rep.cache_key(), r_ovr.cache_key())
        img_rep = _render_with_mask(r_rep)
        img_ovr = _render_with_mask(r_ovr)
        c_rep = img_rep.pixelColor(8, 8)
        c_ovr = img_ovr.pixelColor(8, 8)
        # replace：移除原圖藍像素，僅剩約 50% alpha 紅色
        self.assertLessEqual(abs(c_rep.alpha() - 128), 2)
        self.assertGreater(c_rep.red(), 240)
        self.assertLess(c_rep.blue(), 15)
        # overlay：保留原圖不透明並疊加紅色成紫色
        self.assertEqual(c_ovr.alpha(), 255)
        self.assertGreater(c_ovr.red(), 110)
        self.assertGreater(c_ovr.blue(), 110)
        # 範圍外保持原藍
        self.assertEqual(img_rep.pixelColor(1, 1), QColor(0, 0, 255, 255))

        # 2. RegionMaskItem
        mask_arr = bytes([1] * (8 * 8))
        reg_rep = RegionMaskItem(bbox=(5, 5, 8, 8), mask_data=mask_arr, transparent=False, color="#80ff0000", blend_mode=MASK_BLEND_REPLACE)
        reg_ovr = RegionMaskItem(bbox=(5, 5, 8, 8), mask_data=mask_arr, transparent=False, color="#80ff0000", blend_mode=MASK_BLEND_OVERLAY)
        self.assertNotEqual(reg_rep.cache_key(), reg_ovr.cache_key())
        rc_rep = _render_with_mask(reg_rep).pixelColor(8, 8)
        rc_ovr = _render_with_mask(reg_ovr).pixelColor(8, 8)
        self.assertLessEqual(abs(rc_rep.alpha() - 128), 2)
        self.assertLess(rc_rep.blue(), 15)
        self.assertEqual(rc_ovr.alpha(), 255)
        self.assertGreater(rc_ovr.blue(), 110)

        # 3. BrushMaskItem
        stroke = BrushStroke(points=((10, 10),), size=10, shape="square")
        b_rep = BrushMaskItem(strokes=(stroke,), image_size=(20, 20), transparent=False, color="#80ff0000", blend_mode=MASK_BLEND_REPLACE)
        b_ovr = BrushMaskItem(strokes=(stroke,), image_size=(20, 20), transparent=False, color="#80ff0000", blend_mode=MASK_BLEND_OVERLAY)
        self.assertNotEqual(b_rep.cache_key(), b_ovr.cache_key())
        bc_rep = _render_with_mask(b_rep).pixelColor(10, 10)
        bc_ovr = _render_with_mask(b_ovr).pixelColor(10, 10)
        self.assertLessEqual(abs(bc_rep.alpha() - 128), 2)
        self.assertLess(bc_rep.blue(), 15)
        self.assertEqual(bc_ovr.alpha(), 255)
        self.assertGreater(bc_ovr.blue(), 110)

    def test_dialog_interactions_and_multilang_fit_640x480(self):
        # 驗證 5 國語系下對話框高度皆 <= 420px
        for lang in SUPPORTED_LANGUAGES:
            set_language(lang)
            dlg = MaskColorDialog(
                current_color="#80112233",
                format_supports_alpha=False,
                target_format_name="JPEG",
                custom_colors=normalize_custom_colors(["#80112238"]),
            )
            dlg.adjustSize()
            self.assertLessEqual(
                dlg.sizeHint().height(),
                420,
                f"MaskColorDialog too tall ({dlg.sizeHint().height()}px) in {lang}",
            )
            self.assertFalse(dlg.format_notice_bar.isHidden())
            self.assertFalse(dlg.similar_bar.isHidden())
            dlg.deleteLater()
        set_language(LANG_ZH_TW)

        # 互動測試
        dlg = MaskColorDialog(
            current_color="#00ffffff",
            recent_colors=["#80ff0000"],
            format_supports_alpha=False,
            target_format_name="JPEG",
        )
        self.addCleanup(dlg.deleteLater)

        # alpha=0 時不支援透明提示顯示、半透明切換按鈕停用
        self.assertFalse(dlg.format_notice_bar.isHidden())
        self.assertFalse(dlg.btn_blend_replace.isEnabled())
        self.assertFalse(dlg.btn_blend_overlay.isEnabled())

        # 點擊基本純色：提示隱藏、_picked_from_basic=True
        dlg._basic_buttons[1].click()
        self.assertTrue(dlg.picked_from_basic)
        self.assertTrue(dlg.format_notice_bar.isHidden())

        # 手動改 A 通道到 128：_picked_from_basic 變 False、半透明切換啟用、提示重新出現
        dlg.spin_a.setValue(128)
        self.assertFalse(dlg.picked_from_basic)
        self.assertTrue(dlg.btn_blend_replace.isEnabled())
        self.assertTrue(dlg.btn_blend_overlay.isEnabled())
        self.assertFalse(dlg.format_notice_bar.isHidden())

        # 切換疊加並將目前色右鍵寫入自訂色槽位 0
        dlg.btn_blend_overlay.click()
        cur_hex = dlg.current_color_hex
        dlg._custom_buttons[0].right_clicked.emit()
        self.assertEqual(dlg.custom_colors[0], cur_hex)

        # 透過吸色結果套用已在最近使用色中的 #80ff0000，再右鍵存入自訂色槽位 1 -> 必須自最近使用色移除
        dlg.apply_picked_color(qcolor_from_argb_hex("#80ff0000"))
        self.assertFalse(dlg.picked_from_basic)
        dlg._custom_buttons[1].right_clicked.emit()
        self.assertEqual(dlg.custom_colors[1], "#80ff0000")
        self.assertNotIn("#80ff0000", dlg.recent_colors)

        # 點擊「擷取顏色」應以 RESULT_PICK_SCREEN 結束
        dlg.btn_pick_screen.click()
        self.assertEqual(dlg.result(), MaskColorDialog.RESULT_PICK_SCREEN)

        # 直接點確定：若是純基本色不加入最近使用色
        dlg2 = MaskColorDialog(current_color="#ff123456", recent_colors=[])
        self.addCleanup(dlg2.deleteLater)
        dlg2._basic_buttons[0].click()  # 全透明白
        dlg2._on_ok_clicked()
        self.assertEqual(dlg2.recent_colors, [])

        # 若點基本色後手動改回同色碼 -> 必須加入最近使用色
        dlg3 = MaskColorDialog(current_color=MASK_BASIC_TRANSPARENT_COLOR, recent_colors=[])
        self.addCleanup(dlg3.deleteLater)
        dlg3._basic_buttons[1].click()  # #ff000000
        dlg3.spin_a.setValue(254)
        dlg3.spin_a.setValue(255)
        self.assertFalse(dlg3.picked_from_basic)
        dlg3._on_ok_clicked()
        self.assertEqual(dlg3.recent_colors, ["#ff000000"])

    def test_dialog_no_layout_jump_and_spinbox_fit(self):
        qss_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "style.qss")
        with open(qss_path, "r", encoding="utf-8") as f:
            qss = f.read()

        app = ensure_qapp()
        prev_qss = app.styleSheet()
        prev_lang = get_language()
        app.setStyleSheet(qss)
        try:
            # 1. 驗證 5 國語系下對話框高度 <= 420px 且兩提示列同時顯示時文字未被裁切
            for lang in SUPPORTED_LANGUAGES:
                set_language(lang)
                dlg_lang = MaskColorDialog(
                    current_color="#80112233",
                    format_supports_alpha=False,
                    target_format_name="JPEG",
                    custom_colors=normalize_custom_colors(["#80112238"]),
                )
                try:
                    dlg_lang.show()
                    app.processEvents()
                    self.assertLessEqual(
                        dlg_lang.sizeHint().height(),
                        420,
                        f"MaskColorDialog too tall ({dlg_lang.sizeHint().height()}px) in {lang}",
                    )
                    self.assertFalse(dlg_lang.format_notice_bar.isHidden())
                    self.assertFalse(dlg_lang.similar_bar.isHidden())
                    # 確認換行文字高度不超過 label 可用高度
                    fmt_needed = dlg_lang.lbl_format_notice.heightForWidth(
                        dlg_lang.lbl_format_notice.width()
                    )
                    self.assertLessEqual(
                        fmt_needed,
                        dlg_lang.lbl_format_notice.height() + 2,
                        f"format_notice clipped ({fmt_needed} > {dlg_lang.lbl_format_notice.height()}) in {lang}",
                    )
                    sim_needed = dlg_lang.lbl_similar.heightForWidth(
                        dlg_lang.lbl_similar.width()
                    )
                    self.assertLessEqual(
                        sim_needed,
                        dlg_lang.lbl_similar.height() + 2,
                        f"similar_notice clipped ({sim_needed} > {dlg_lang.lbl_similar.height()}) in {lang}",
                    )
                finally:
                    dlg_lang.close()
                    dlg_lang.deleteLater()
                    app.processEvents()

            set_language(LANG_ZH_TW)

            # 2. 驗證 4 種提示組合切換過程中 0px 幾何跳動
            dlg = MaskColorDialog(
                current_color="#ff000000",
                format_supports_alpha=False,
                target_format_name="JPEG",
                custom_colors=normalize_custom_colors(["#ff102030", "#80112238"]),
            )
            try:
                dlg.show()
                app.processEvents()

                # 基準狀態：兩者皆隱藏
                self.assertTrue(dlg.format_notice_bar.isHidden())
                self.assertTrue(dlg.similar_bar.isHidden())
                base_size = dlg.size()
                base_left = dlg.left_panel.geometry()
                base_right = dlg.right_panel.geometry()
                base_cancel = dlg.btn_cancel.geometry()
                base_ok = dlg.btn_ok.geometry()

                # 驗證自訂色與最近使用色皆為 1×8 且每格尺寸為 30×30
                self.assertEqual(len(dlg._custom_buttons), 8)
                self.assertEqual(len(dlg._recent_buttons), 8)
                for btn in (*dlg._custom_buttons, *dlg._recent_buttons):
                    self.assertEqual((btn.width(), btn.height()), (30, 30))

                # 驗證 RGBA SpinBox 內部輸入區足夠顯示 "255"
                for name, spin in (
                    ("spin_r", dlg.spin_r),
                    ("spin_g", dlg.spin_g),
                    ("spin_b", dlg.spin_b),
                    ("spin_a", dlg.spin_a),
                ):
                    le = spin.lineEdit()
                    needed_w = le.fontMetrics().horizontalAdvance("255") + 4
                    self.assertGreaterEqual(
                        le.width(),
                        needed_w,
                        f"{name} lineEdit too narrow ({le.width()} < {needed_w})",
                    )

                states = [
                    ("#ff102034", True, False),   # 僅 similar_bar
                    ("#808822aa", False, True),   # 僅 format_notice_bar
                    ("#80112233", False, False),  # 兩者同時顯示
                    ("#ff000000", True, True),    # 回到兩者皆隱藏
                ]
                for color_hex, fmt_hidden, sim_hidden in states:
                    dlg._set_current_color(color_hex, picked_from_basic=False)
                    app.processEvents()
                    self.assertEqual(dlg.format_notice_bar.isHidden(), fmt_hidden, color_hex)
                    self.assertEqual(dlg.similar_bar.isHidden(), sim_hidden, color_hex)
                    self.assertEqual(dlg.size(), base_size, color_hex)
                    self.assertEqual(dlg.left_panel.geometry(), base_left, color_hex)
                    self.assertEqual(dlg.right_panel.geometry(), base_right, color_hex)
                    self.assertEqual(dlg.btn_cancel.geometry(), base_cancel, color_hex)
                    self.assertEqual(dlg.btn_ok.geometry(), base_ok, color_hex)
            finally:
                dlg.close()
                dlg.deleteLater()
                app.processEvents()
        finally:
            app.setStyleSheet(prev_qss)
            set_language(prev_lang)

    def test_export_jpeg_uses_opaque_fallback_for_transparent_argb(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_path = os.path.join(tmpdir, "src.jpg")
            img = QImage(16, 16, QImage.Format.Format_RGB32)
            img.fill(QColor(0, 0, 255))
            img.save(src_path, "JPEG", 95)

            out_path, _ = export_cropped_image(
                src_path,
                QPoint(0, 0),
                QPoint(15, 15),
                [RectMaskItem(rect=(0, 0, 8, 8), transparent=True, color="#00ffffff")],
                tmpdir,
                export_format=EXPORT_FORMAT_ORIGINAL,
                fallback_bg_color="#00ff8800",
            )
            out_img = QImage(out_path)
            px = out_img.pixelColor(2, 2)
            # 強制轉為不透明純色橘（非黑色）
            self.assertGreater(px.red(), 200)
            self.assertGreater(px.green(), 100)
            self.assertLess(px.blue(), 40)


class TestMainWindowMaskColorIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def test_toolbar_button_order_format_support_and_pick_round_trip(self):
        settings = _make_settings(
            export_format=EXPORT_FORMAT_ORIGINAL,
            mask_color="#80ff0000",
            mask_blend_mode=MASK_BLEND_REPLACE,
        )
        with patch("src.main_window.SettingsManager.load_settings", return_value=settings), \
             patch("src.main_window.SettingsManager.save_settings"):
            win = MainWindow()
            try:
                win._has_checked_startup_resolution = True
                win.show()
                self.app.processEvents()

                # 1. btn_mask_color 緊鄰 btn_settings 左側，btn_help 維持在 btn_settings 右側
                tb = win._center_toolbar_layout
                idx_mask = tb.indexOf(win.btn_mask_color)
                idx_settings = tb.indexOf(win.btn_settings)
                idx_help = tb.indexOf(win.btn_help)
                self.assertIsInstance(win.btn_mask_color, MaskColorButton)
                self.assertEqual(idx_mask + 1, idx_settings)
                self.assertEqual(idx_help, idx_settings + 1)
                self.assertEqual(win.btn_mask_color.width(), 30)

                win.apply_ui_mode(UI_MODE_COMPACT, adjust_splitter=True)
                self.assertEqual(win.btn_mask_color.width(), 24)
                win.apply_ui_mode(UI_MODE_STANDARD, adjust_splitter=True)

                # 2. 實際輸出格式判定：JPG -> 不支援透明（強制不透明純色）；PNG -> 保留半透明
                with tempfile.TemporaryDirectory() as tmpdir:
                    jpg_path = os.path.join(tmpdir, "a.jpg")
                    png_path = os.path.join(tmpdir, "b.png")
                    sample = QImage(20, 20, QImage.Format.Format_ARGB32)
                    sample.fill(QColor(10, 200, 120, 180))
                    sample.save(png_path, "PNG")
                    QImage(20, 20, QImage.Format.Format_RGB32).save(jpg_path, "JPEG", 95)

                    win.source_images = [jpg_path, png_path]
                    win.select_source_image(0, scroll_sidebar=False)
                    self.assertEqual(win._current_target_format_info(), ("JPEG", False))
                    self.assertEqual(win.state.effective_mask_style(), ("#ffff0000", False, MASK_BLEND_REPLACE))

                    win.select_source_image(1, scroll_sidebar=False)
                    self.assertEqual(win._current_target_format_info(), ("PNG", True))
                    self.assertEqual(win.state.effective_mask_style(), ("#80ff0000", False, MASK_BLEND_REPLACE))

                    # 3. 1×1 原圖含 Alpha 精準取樣與吸色模式往返保留對話框草稿
                    c_sampled, _ = win.image_display._sample_color_at_canvas(QPointF(12, 12))
                    self.assertIsNotNone(c_sampled)
                    self.assertLessEqual(abs(c_sampled.alpha() - 180), 2)
                    self.assertLessEqual(abs(c_sampled.green() - 200), 2)

                    dlg = MaskColorDialog(
                        current_color="#80ff0000",
                        format_supports_alpha=True,
                        target_format_name="PNG",
                        parent=win,
                    )
                    dlg.btn_blend_overlay.click()
                    with patch.object(
                        MaskColorDialog,
                        "exec",
                        side_effect=[MaskColorDialog.RESULT_PICK_SCREEN, QDialog.DialogCode.Accepted],
                    ):
                        win._run_mask_color_dialog(dlg)
                        # 模擬吸色模式狀態
                        self.assertTrue(win.state.mode.value == "color_pick")
                        self.assertFalse(win.btn_mask_color.isEnabled())
                        # 模擬放開左鍵吸取到半透明青色
                        win._on_color_picked(QColor(0, 200, 255, 160))

                    self.assertTrue(win.state.is_normal)
                    self.assertTrue(win.btn_mask_color.isEnabled())
                    self.assertEqual(win.mask_color, "#a000c8ff")
                    self.assertEqual(win.mask_blend_mode, MASK_BLEND_OVERLAY)
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
