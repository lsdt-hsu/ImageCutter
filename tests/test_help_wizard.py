import unittest
from unittest.mock import patch

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QPixmap
from PyQt6.QtWidgets import QApplication, QDialog, QLabel

from src.constants import (
    CUTTER_CONTROL_CURSOR,
    DEFAULT_EXPORT_FORMAT,
    DEFAULT_MASK_COLOR,
    DEFAULT_MASK_TRANSPARENT,
    DEFAULT_WIN_HEIGHT,
    DEFAULT_WIN_WIDTH,
    DEFAULT_WIN_X,
    DEFAULT_WIN_Y,
    LANG_ZH_TW,
    SUPPORTED_LANGUAGES,
    UI_MODE_COMPACT,
    UI_MODE_STANDARD,
)
from src.cutters import create_default_cutter_registry
from src.i18n import get_language, set_language, t
from src.main_window import MainWindow
from src.widgets import HelpButton
from src.widgets.help_illustrations import (
    CutterOverviewIllustrationWidget,
    MagneticLassoBasicIllustrationWidget,
    MagneticLassoLimitsIllustrationWidget,
    MagneticLassoPrecisionIllustrationWidget,
    MaskColorAdvancedIllustrationWidget,
    MaskColorPaletteIllustrationWidget,
    PanOriginIllustrationWidget,
    RadialMenuIllustrationWidget,
    SelectBoxIllustrationWidget,
    UndoRedoIllustrationWidget,
)
from src.widgets.help_wizard import HelpWizardDialog, create_default_help_pages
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
        "mask_transparent": DEFAULT_MASK_TRANSPARENT,
        "mask_color": DEFAULT_MASK_COLOR,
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


class TestHelpWizard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def setUp(self):
        self._orig_language = get_language()
        set_language(LANG_ZH_TW)
        self.addCleanup(lambda: set_language(self._orig_language))

    def test_compute_target_size_across_resolutions(self):
        cases = [
            (640, 480, True),
            (640, 432, True),
            (800, 600, False),
            (1280, 720, False),
            (1920, 1080, False),
            (3840, 2160, False),
        ]
        for avail_w, avail_h, is_small in cases:
            with self.subTest(avail_w=avail_w, avail_h=avail_h):
                w, h = HelpWizardDialog.compute_target_size(avail_w, avail_h)
                if is_small:
                    self.assertLessEqual(w, avail_w - 24)
                    self.assertLessEqual(h, avail_h - 44)
                else:
                    self.assertLessEqual(w, avail_w - 48)
                    self.assertLessEqual(h, avail_h - 64)
                self.assertGreaterEqual(w, 540)
                self.assertGreaterEqual(h, 360)
                self.assertLessEqual(w, 900)
                self.assertLessEqual(h, 620)

    def test_compact_density_at_640x480_and_normal_at_1080p(self):
        dlg = HelpWizardDialog()
        self.addCleanup(dlg.close)

        avail_640 = QRect(0, 0, 640, 432)
        dlg.fit_to_available_rect(avail_640)
        dlg.show()
        self.app.processEvents()

        self.assertEqual(dlg.density, "compact")
        self.assertLessEqual(dlg.width(), avail_640.width())
        self.assertLessEqual(dlg.height(), avail_640.height())
        self.assertGreaterEqual(dlg.x(), avail_640.left())
        self.assertGreaterEqual(dlg.y(), avail_640.top())
        self.assertLessEqual(dlg.geometry().right(), avail_640.right())
        self.assertLessEqual(dlg.geometry().bottom(), avail_640.bottom())

        # 核心介面元素在 640×480 下必須完整可見不溢位
        self.assertTrue(dlg.lbl_title.isVisible())
        self.assertTrue(dlg.lbl_step.isVisible())
        self.assertTrue(dlg.current_illustration().isVisible())
        self.assertGreaterEqual(dlg.current_illustration().height(), 220)
        self.assertTrue(dlg.btn_prev.isVisible())
        self.assertTrue(dlg.btn_next.isVisible())
        self.assertLessEqual(dlg.btn_next.geometry().right(), dlg._footer.width())

        # 跳至「遮罩色」「環狀選單」「框選範圍」「Undo / Redo」「裁切器總覽」與「磁性套索」分頁並驗證所有語系於 640×480 下皆完整不溢位
        for lang in SUPPORTED_LANGUAGES:
            set_language(lang)
            for page_idx in (4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14):
                with self.subTest(lang=lang, page_idx=page_idx):
                    dlg_pg = HelpWizardDialog(initial_page=page_idx)
                    dlg_pg.fit_to_available_rect(avail_640)
                    dlg_pg.show()
                    self.app.processEvents()
                    self.assertEqual(dlg_pg.density, "compact")
                    self.assertLessEqual(dlg_pg.width(), avail_640.width())
                    self.assertLessEqual(dlg_pg.height(), avail_640.height())
                    self.assertGreaterEqual(dlg_pg.current_illustration().height(), 220)
                    page_widget = dlg_pg.stack.currentWidget()
                    for badge in page_widget.findChildren(QLabel, "HelpWizardLegendBadge"):
                        self.assertGreaterEqual(badge.geometry().left(), 0)
                        self.assertLessEqual(badge.geometry().right(), page_widget.width())
                    dlg_pg.close()
        set_language(LANG_ZH_TW)

        # 切換至 1080p 應自動切換為 normal 密度
        dlg.fit_to_available_rect(QRect(0, 0, 1920, 1040))
        self.app.processEvents()
        self.assertEqual(dlg.density, "normal")

    def test_wizard_navigation_buttons_dots_and_keyboard(self):
        dlg = HelpWizardDialog()
        self.addCleanup(dlg.close)
        dlg.show()
        self.app.processEvents()

        self.assertEqual(dlg.page_count, 15)
        self.assertEqual(dlg.current_index, 0)
        self.assertFalse(dlg.btn_prev.isEnabled())
        self.assertEqual(dlg.btn_next.text(), t("help.btn_next"))
        self.assertEqual(dlg.lbl_step.text(), "1 / 15")
        self.assertTrue(dlg._illustrations[0].is_animation_active)
        self.assertFalse(dlg._illustrations[1].is_animation_active)

        # 按「下一步」逐頁前進至最後一頁
        for expected_idx in range(1, 15):
            dlg.btn_next.click()
            self.app.processEvents()
            self.assertEqual(dlg.current_index, expected_idx)
            self.assertTrue(dlg.btn_prev.isEnabled())
            for idx, ill in enumerate(dlg._illustrations):
                self.assertEqual(ill.is_animation_active, idx == expected_idx)

        self.assertEqual(dlg.lbl_step.text(), "15 / 15")
        self.assertEqual(dlg.btn_next.text(), t("help.btn_done"))
        self.assertTrue(dlg.btn_next.property("done"))

        # 點擊進度點跳頁
        dlg._dot_buttons[1].click()
        self.app.processEvents()
        self.assertEqual(dlg.current_index, 1)
        self.assertEqual(dlg.btn_next.text(), t("help.btn_next"))

        # 鍵盤 Right / Left / End / Home
        QApplication.sendEvent(
            dlg, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier)
        )
        self.assertEqual(dlg.current_index, 2)
        QApplication.sendEvent(
            dlg, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier)
        )
        self.assertEqual(dlg.current_index, 1)
        QApplication.sendEvent(
            dlg, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_End, Qt.KeyboardModifier.NoModifier)
        )
        self.assertEqual(dlg.current_index, 14)
        QApplication.sendEvent(
            dlg, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Home, Qt.KeyboardModifier.NoModifier)
        )
        self.assertEqual(dlg.current_index, 0)

        # 末頁按 Enter 完成關閉並停止全部動畫
        dlg.go_to_page(14)
        QApplication.sendEvent(
            dlg, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
        )
        self.app.processEvents()
        self.assertEqual(dlg.result(), QDialog.DialogCode.Accepted)
        for ill in dlg._illustrations:
            self.assertFalse(ill.is_animation_active)

        # Escape 關閉
        dlg2 = HelpWizardDialog()
        self.addCleanup(dlg2.close)
        dlg2.show()
        self.app.processEvents()
        QApplication.sendEvent(
            dlg2, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        )
        self.app.processEvents()
        self.assertEqual(dlg2.result(), QDialog.DialogCode.Rejected)
        for ill in dlg2._illustrations:
            self.assertFalse(ill.is_animation_active)

    def test_all_illustrations_render_cleanly_in_all_languages(self):
        pages = create_default_help_pages()
        self.assertEqual(
            [p.page_id for p in pages],
            [
                "folders",
                "zoom",
                "pan_drag",
                "pan_origin",
                "mask_color_palette",
                "mask_color_advanced",
                "radial_menu",
                "select_box",
                "undo_redo",
                "cutters_basic",
                "cutters_freeform",
                "cutters_smart",
                "magnetic_lasso_basic",
                "magnetic_lasso_precision",
                "magnetic_lasso_limits",
            ],
        )

        for lang in SUPPORTED_LANGUAGES:
            set_language(lang)
            for spec in pages:
                with self.subTest(lang=lang, page_id=spec.page_id):
                    widget = spec.illustration_factory()
                    self.addCleanup(widget.deleteLater)
                    widget.resize(560, 290)
                    for phase in (0.0, 0.5):
                        widget.set_phase(phase)
                        img = QImage(560, 290, QImage.Format.Format_ARGB32_Premultiplied)
                        img.fill(QColor("#0b0f19"))
                        widget.render(img)

                        # 確認實際繪製出多元向量色塊，而非全空白
                        colors = set()
                        for y in range(20, 270, 12):
                            for x in range(20, 540, 16):
                                colors.add(img.pixelColor(x, y).rgb())
                        self.assertGreater(len(colors), 5)

    def test_pan_origin_animation_direction_monotonicity_and_deadzone(self):
        ux, uy = PanOriginIllustrationWidget._UNIT_NE

        def _proj(pan_offset: tuple[float, float]) -> float:
            # pan_offset 沿 -u_ne 移動代表視窗往右上平移，此處取負內積代表視窗東北向座標
            return -(pan_offset[0] * ux + pan_offset[1] * uy)

        # 1. 原點靜止區 (0.00..0.06)：游標在原點且視窗座標完全不動
        s0, off0 = PanOriginIllustrationWidget.sample_motion_at_cycle(0.0)
        s_hold, off_hold = PanOriginIllustrationWidget.sample_motion_at_cycle(0.05)
        self.assertEqual(s0, 0.0)
        self.assertEqual(s_hold, 0.0)
        self.assertAlmostEqual(_proj(off0), _proj(off_hold), places=6)

        # 2. 游標在右上區間 (0.09..0.46，含從快速區退回原點途中)：視窗座標嚴格單調往右上移動（絕不倒退）
        prev_ne = _proj(PanOriginIllustrationWidget.sample_motion_at_cycle(0.09)[1])
        for step in range(10, 47):
            s_val, off = PanOriginIllustrationWidget.sample_motion_at_cycle(step / 100.0)
            self.assertGreater(s_val, PanOriginIllustrationWidget._R_STOP)
            cur_ne = _proj(off)
            self.assertGreater(cur_ne, prev_ne)
            prev_ne = cur_ne

        # 3. 中點靜止區 (0.50..0.56)：游標歸零且視窗維持不動
        s_mid0, off_mid0 = PanOriginIllustrationWidget.sample_motion_at_cycle(0.50)
        s_mid1, off_mid1 = PanOriginIllustrationWidget.sample_motion_at_cycle(0.55)
        self.assertEqual(s_mid0, 0.0)
        self.assertEqual(s_mid1, 0.0)
        self.assertAlmostEqual(_proj(off_mid0), _proj(off_mid1), places=6)

        # 4. 游標在左下區間 (0.59..0.96)：視窗座標嚴格單調往左下移動
        prev_ne = _proj(PanOriginIllustrationWidget.sample_motion_at_cycle(0.59)[1])
        for step in range(60, 97):
            s_val, off = PanOriginIllustrationWidget.sample_motion_at_cycle(step / 100.0)
            self.assertLess(s_val, -PanOriginIllustrationWidget._R_STOP)
            cur_ne = _proj(off)
            self.assertLess(cur_ne, prev_ne)
            prev_ne = cur_ne

        # 5. 週期首尾連續閉合（0.9999 -> 0.0000）
        _, off_end = PanOriginIllustrationWidget.sample_motion_at_cycle(0.9999)
        _, off_start = PanOriginIllustrationWidget.sample_motion_at_cycle(0.0)
        self.assertAlmostEqual(off_end[0], off_start[0], places=3)
        self.assertAlmostEqual(off_end[1], off_start[1], places=3)

    def test_select_box_animation_stages_and_cycle_closure(self):
        # 1. Stage 0: 預設全圖框選且靜止
        s0 = SelectBoxIllustrationWidget.sample_state_at_cycle(0.0)
        self.assertEqual(s0.stage, 0)
        self.assertEqual(s0.box_norm, (0.0, 0.0, 1.0, 1.0))
        self.assertFalse(s0.is_marching)
        self.assertEqual(s0.cursor_kind, "arrow")

        # 2. Stage 1: 第 1 角十字準星與拖拉第 2 角預覽（單調擴大且流動）
        s1_click = SelectBoxIllustrationWidget.sample_state_at_cycle(0.16)
        self.assertEqual(s1_click.stage, 1)
        self.assertIsNone(s1_click.box_norm)
        self.assertEqual(s1_click.corner1_norm, SelectBoxIllustrationWidget._P1)
        self.assertEqual(s1_click.cursor_kind, "crosshair")

        prev_r = SelectBoxIllustrationWidget._P1[0]
        prev_b = SelectBoxIllustrationWidget._P1[1]
        for step in range(21, 36):
            st = SelectBoxIllustrationWidget.sample_state_at_cycle(step / 100.0)
            self.assertEqual(st.stage, 1)
            self.assertTrue(st.is_marching)
            self.assertEqual(st.cursor_kind, "crosshair")
            self.assertIsNotNone(st.box_norm)
            self.assertGreater(st.box_norm[2], prev_r)
            self.assertGreater(st.box_norm[3], prev_b)
            prev_r = st.box_norm[2]
            prev_b = st.box_norm[3]

        # 3. Stage 2: 左邊線懸停與拖曳微調（單調內縮 + resize_h 游標 + 放開後延續流動檢視）
        prev_l = SelectBoxIllustrationWidget._P1[0]
        for step in range(53, 72):
            st = SelectBoxIllustrationWidget.sample_state_at_cycle(step / 100.0)
            self.assertEqual(st.stage, 2)
            self.assertTrue(st.is_marching)
            self.assertEqual(st.cursor_kind, "resize_h")
            self.assertIsNotNone(st.drag_from_norm)
            self.assertGreater(st.box_norm[0], prev_l)
            prev_l = st.box_norm[0]

        s2_hold = SelectBoxIllustrationWidget.sample_state_at_cycle(0.78)
        self.assertEqual(s2_hold.stage, 2)
        self.assertEqual(s2_hold.cursor_kind, "arrow")
        self.assertTrue(s2_hold.is_marching)
        s2_settled = SelectBoxIllustrationWidget.sample_state_at_cycle(0.83)
        self.assertFalse(s2_settled.is_marching)

        # 4. Stage 3: Ctrl+A 一鍵全選整張與週期首尾閉合
        s3_press = SelectBoxIllustrationWidget.sample_state_at_cycle(0.88)
        self.assertEqual(s3_press.stage, 3)
        self.assertTrue(s3_press.ctrl_a_pressed)

        s_end = SelectBoxIllustrationWidget.sample_state_at_cycle(0.9999)
        self.assertEqual(s_end.box_norm, s0.box_norm)
        self.assertEqual(s_end.cursor_norm, s0.cursor_norm)
        self.assertEqual(s_end.is_marching, s0.is_marching)
        self.assertFalse(s_end.ctrl_a_pressed)

        # 5. 預設靜態關鍵幀 (phase=0.0) 落在 Stage 2 邊線拖曳狀態
        s_default = SelectBoxIllustrationWidget.sample_state(0.0)
        self.assertEqual(s_default.stage, 2)
        self.assertEqual(s_default.cursor_kind, "resize_h")
        self.assertTrue(s_default.is_marching)

    def test_radial_menu_animation_stages_and_cycle_closure(self):
        # 1. Stage 0: 起始關閉後右鍵展開（menu_scale 單調 0 -> 1）
        s0 = RadialMenuIllustrationWidget.sample_state_at_cycle(0.0)
        self.assertEqual(s0.stage, 0)
        self.assertEqual(s0.menu_scale, 0.0)
        self.assertIsNone(s0.hovered_target)
        self.assertEqual(s0.hovered_ring, "none")

        prev_scale = 0.0
        for step in range(7, 15):
            st = RadialMenuIllustrationWidget.sample_state_at_cycle(step / 100.0)
            self.assertEqual(st.stage, 0)
            self.assertGreater(st.menu_scale, prev_scale)
            prev_scale = st.menu_scale

        # 2. Stage 1: 懸停內圈「框選範圍」
        s1_hold = RadialMenuIllustrationWidget.sample_state_at_cycle(0.35)
        self.assertEqual(s1_hold.stage, 1)
        self.assertEqual(s1_hold.menu_scale, 1.0)
        self.assertEqual(s1_hold.hovered_target, "select_box")
        self.assertEqual(s1_hold.hovered_ring, "inner")

        # 3. Stage 2: 懸停外圈「方塊裁切」
        s2_hold = RadialMenuIllustrationWidget.sample_state_at_cycle(0.64)
        self.assertEqual(s2_hold.stage, 2)
        self.assertEqual(s2_hold.menu_scale, 1.0)
        self.assertEqual(s2_hold.hovered_target, "rect_cutter")
        self.assertEqual(s2_hold.hovered_ring, "outer")

        # 4. Stage 3: 回到中心 × 關閉並與 t=0.0 首尾閉合
        s3_click = RadialMenuIllustrationWidget.sample_state_at_cycle(0.89)
        self.assertEqual(s3_click.stage, 3)
        self.assertEqual(s3_click.hovered_target, "center")
        self.assertEqual(s3_click.hovered_ring, "center")
        self.assertGreater(s3_click.click_pulse, 0.0)

        s_end = RadialMenuIllustrationWidget.sample_state_at_cycle(0.9999)
        self.assertEqual(s_end.menu_scale, s0.menu_scale)
        self.assertEqual(s_end.hovered_target, s0.hovered_target)
        self.assertEqual(s_end.cursor_offset, s0.cursor_offset)

        # 5. 預設靜態關鍵幀 (phase=0.0) 顯示展開中外圈高亮
        s_default = RadialMenuIllustrationWidget.sample_state(0.0)
        self.assertEqual(s_default.menu_scale, 1.0)
        self.assertEqual(s_default.hovered_target, "rect_cutter")

    def test_undo_redo_animation_stages_and_cycle_closure(self):
        # 1. Stage 0: 已有 2 筆遮罩
        s0 = UndoRedoIllustrationWidget.sample_state_at_cycle(0.0)
        self.assertEqual(s0.stage, 0)
        self.assertEqual(s0.mask1_alpha, 1.0)
        self.assertEqual(s0.mask2_alpha, 1.0)
        self.assertEqual(s0.timeline_pos, 2.0)

        # 2. Stage 1: 第 1 次 Undo（mask2 單調淡出，timeline 2 -> 1，mask1 保留）
        prev_m2 = 1.0
        prev_tl = 2.0
        for step in range(15, 28):
            st = UndoRedoIllustrationWidget.sample_state_at_cycle(step / 100.0)
            self.assertEqual(st.stage, 1)
            self.assertEqual(st.active_action, "undo")
            self.assertEqual(st.mask1_alpha, 1.0)
            self.assertLess(st.mask2_alpha, prev_m2)
            self.assertLess(st.timeline_pos, prev_tl)
            prev_m2 = st.mask2_alpha
            prev_tl = st.timeline_pos

        # 3. Stage 2: 第 2 次 Undo（mask1 單調淡出，timeline 1 -> 0，mask2 為 0）
        prev_m1 = 1.0
        prev_tl = 1.0
        for step in range(37, 50):
            st = UndoRedoIllustrationWidget.sample_state_at_cycle(step / 100.0)
            self.assertEqual(st.stage, 2)
            self.assertEqual(st.active_action, "undo")
            self.assertEqual(st.mask2_alpha, 0.0)
            self.assertLess(st.mask1_alpha, prev_m1)
            self.assertLess(st.timeline_pos, prev_tl)
            prev_m1 = st.mask1_alpha
            prev_tl = st.timeline_pos

        # 4. Stage 3: 第 1 次 Redo（mask1 單調恢復，timeline 0 -> 1）
        prev_m1 = 0.0
        prev_tl = 0.0
        for step in range(59, 72):
            st = UndoRedoIllustrationWidget.sample_state_at_cycle(step / 100.0)
            self.assertEqual(st.stage, 3)
            self.assertEqual(st.active_action, "redo")
            self.assertEqual(st.mask2_alpha, 0.0)
            self.assertGreater(st.mask1_alpha, prev_m1)
            self.assertGreater(st.timeline_pos, prev_tl)
            prev_m1 = st.mask1_alpha
            prev_tl = st.timeline_pos

        # 5. Stage 4: 第 2 次 Redo（mask2 單調恢復，timeline 1 -> 2）並首尾閉合
        prev_m2 = 0.0
        prev_tl = 1.0
        for step in range(80, 93):
            st = UndoRedoIllustrationWidget.sample_state_at_cycle(step / 100.0)
            self.assertEqual(st.stage, 4)
            self.assertEqual(st.active_action, "redo")
            self.assertEqual(st.mask1_alpha, 1.0)
            self.assertGreater(st.mask2_alpha, prev_m2)
            self.assertGreater(st.timeline_pos, prev_tl)
            prev_m2 = st.mask2_alpha
            prev_tl = st.timeline_pos

        s_end = UndoRedoIllustrationWidget.sample_state_at_cycle(0.9999)
        self.assertEqual(s_end.mask1_alpha, s0.mask1_alpha)
        self.assertEqual(s_end.mask2_alpha, s0.mask2_alpha)
        self.assertEqual(s_end.timeline_pos, s0.timeline_pos)
        self.assertEqual(s_end.active_action, s0.active_action)

        # 6. 預設靜態關鍵幀 (phase=0.0) 落在第 1 次復原進行中
        s_default = UndoRedoIllustrationWidget.sample_state(0.0)
        self.assertEqual(s_default.stage, 1)
        self.assertEqual(s_default.active_action, "undo")
        self.assertTrue(s_default.key_pressed)
        self.assertEqual(s_default.mask1_alpha, 1.0)
        self.assertGreater(s_default.mask2_alpha, 0.0)
        self.assertLess(s_default.mask2_alpha, 1.0)

    def test_cutter_overview_pages_cover_all_registered_cutters_and_spotlight_cycle(self):
        pages = [p for p in create_default_help_pages() if p.page_id.startswith("cutters_")]
        self.assertEqual(len(pages), 3)

        covered_ids: list[str] = []
        for spec in pages:
            widget = spec.illustration_factory()
            self.addCleanup(widget.deleteLater)
            self.assertIsInstance(widget, CutterOverviewIllustrationWidget)
            self.assertIn(len(widget.cutter_ids), (2, 3))
            covered_ids.extend(widget.cutter_ids)

        expected_ids = create_default_cutter_registry().cutter_ids()
        self.assertGreater(len(covered_ids), 0)
        self.assertEqual(len(covered_ids), len(set(covered_ids)))
        self.assertTrue(set(covered_ids).issubset(set(expected_ids)))

        # 加上磁性套索專屬說明頁後，應完整涵蓋預設註冊之所有裁切器
        all_pages = create_default_help_pages()
        if any(p.page_id.startswith("magnetic_lasso_") for p in all_pages):
            covered_with_lasso = set(covered_ids) | {"magnetic_lasso"}
            self.assertEqual(covered_with_lasso, set(expected_ids))

        self.assertEqual(CutterOverviewIllustrationWidget.sample_active_index(3, 0.0), 0)
        self.assertEqual(CutterOverviewIllustrationWidget.sample_active_index(3, 0.4), 1)
        self.assertEqual(CutterOverviewIllustrationWidget.sample_active_index(3, 0.8), 2)
        self.assertEqual(CutterOverviewIllustrationWidget.sample_active_index(2, 0.0), 0)
        self.assertEqual(CutterOverviewIllustrationWidget.sample_active_index(2, 0.6), 1)

    def test_magnetic_lasso_basic_animation_stages_and_cycle_closure(self):
        # 1. Stage 0: 沿邊自動吸附兩段單調推進
        s0 = MagneticLassoBasicIllustrationWidget.sample_state_at_cycle(0.0)
        self.assertEqual(s0.stage, 0)
        self.assertEqual(s0.amber_seg1_t, 0.0)
        self.assertFalse(s0.shift_pressed)
        self.assertFalse(s0.closed)

        prev_t1 = 0.0
        for step in range(5, 18):
            st = MagneticLassoBasicIllustrationWidget.sample_state_at_cycle(step / 100.0)
            self.assertEqual(st.stage, 0)
            self.assertGreater(st.amber_seg1_t, prev_t1)
            prev_t1 = st.amber_seg1_t

        # 2. Stage 1: Shift 按住並拉直線跨區
        prev_str = 0.0
        for step in range(39, 52):
            st = MagneticLassoBasicIllustrationWidget.sample_state_at_cycle(step / 100.0)
            self.assertEqual(st.stage, 1)
            self.assertTrue(st.shift_pressed)
            self.assertGreater(st.straight_t, prev_str)
            prev_str = st.straight_t

        # 3. Stage 2: 放開 Shift 靠近起點出現可閉合高亮
        s2_near = MagneticLassoBasicIllustrationWidget.sample_state_at_cycle(0.71)
        self.assertEqual(s2_near.stage, 2)
        self.assertFalse(s2_near.shift_pressed)
        self.assertTrue(s2_near.hovering_start)

        # 4. Stage 3: 閉合並套用裁切預覽，且週期首尾平滑閉合
        s3 = MagneticLassoBasicIllustrationWidget.sample_state_at_cycle(0.85)
        self.assertEqual(s3.stage, 3)
        self.assertTrue(s3.closed)
        self.assertGreater(s3.cut_applied_alpha, 0.9)

        s_end = MagneticLassoBasicIllustrationWidget.sample_state_at_cycle(0.9999)
        self.assertEqual(s_end.stage, s0.stage)
        self.assertEqual(s_end.closed, s0.closed)
        self.assertEqual(s_end.cut_applied_alpha, s0.cut_applied_alpha)
        self.assertEqual(s_end.cursor_norm, s0.cursor_norm)

        # 5. 靜態關鍵幀 (phase=0.0) 落在 Stage 1 同時展示吸附線與 Shift 直線
        s_default = MagneticLassoBasicIllustrationWidget.sample_state(0.0)
        self.assertEqual(s_default.stage, 1)
        self.assertTrue(s_default.shift_pressed)
        self.assertEqual(s_default.amber_seg2_t, 1.0)

    def test_magnetic_lasso_precision_animation_stages_and_cycle_closure(self):
        # 1. Stage 0: 開啟精確模式鎖定 >=100% 且倍率單調上升
        s0 = MagneticLassoPrecisionIllustrationWidget.sample_state_at_cycle(0.0)
        self.assertEqual(s0.stage, 0)
        self.assertFalse(s0.precision_on)
        self.assertFalse(s0.zoom_locked)
        self.assertEqual(s0.zoom_level, 1.0)

        prev_zoom = 1.0
        for step in range(9, 28):
            st = MagneticLassoPrecisionIllustrationWidget.sample_state_at_cycle(step / 100.0)
            self.assertEqual(st.stage, 0)
            self.assertTrue(st.precision_on)
            self.assertTrue(st.zoom_locked)
            self.assertGreater(st.zoom_level, prev_zoom)
            prev_zoom = st.zoom_level

        # 2. Stage 1: 1:1 精細天藍吸附推進
        prev_prec = 0.0
        for step in range(29, 56):
            st = MagneticLassoPrecisionIllustrationWidget.sample_state_at_cycle(step / 100.0)
            self.assertEqual(st.stage, 1)
            self.assertTrue(st.precision_on)
            self.assertGreater(st.prec_trace_t, prev_prec)
            prev_prec = st.prec_trace_t

        # 3. Stage 2: 同一次套索混用 Shift 直線
        s2 = MagneticLassoPrecisionIllustrationWidget.sample_state_at_cycle(0.70)
        self.assertEqual(s2.stage, 2)
        self.assertEqual(s2.prec_trace_t, 1.0)
        self.assertGreater(s2.straight_seg_t, 0.0)

        # 4. Stage 3: 關閉精確僅解除縮放下限，畫面倍率保持不跳動
        s3 = MagneticLassoPrecisionIllustrationWidget.sample_state_at_cycle(0.84)
        self.assertEqual(s3.stage, 3)
        self.assertFalse(s3.precision_on)
        self.assertFalse(s3.zoom_locked)
        self.assertAlmostEqual(s3.zoom_level, 2.15, places=5)

        # 5. 週期首尾閉合與靜態關鍵幀
        s_end = MagneticLassoPrecisionIllustrationWidget.sample_state_at_cycle(0.9999)
        self.assertEqual(s_end.zoom_level, s0.zoom_level)
        self.assertEqual(s_end.precision_on, s0.precision_on)
        self.assertEqual(s_end.prec_trace_t, s0.prec_trace_t)

        s_default = MagneticLassoPrecisionIllustrationWidget.sample_state(0.0)
        self.assertEqual(s_default.stage, 1)
        self.assertTrue(s_default.precision_on)
        self.assertTrue(s_default.zoom_locked)

    def test_magnetic_lasso_limits_animation_stages_and_cycle_closure(self):
        # 1. Stage 0: 錨點在視窗內正常吸附
        s0 = MagneticLassoLimitsIllustrationWidget.sample_state_at_cycle(0.0)
        self.assertEqual(s0.stage, 0)
        self.assertTrue(s0.snapping_ok)
        self.assertFalse(s0.paused_warning)

        # 2. Stage 1: 平移導致前錨點 A3 離開視窗左緣 -> 立即暫停並警告
        s1_paused = MagneticLassoLimitsIllustrationWidget.sample_state_at_cycle(0.38)
        self.assertEqual(s1_paused.stage, 1)
        vp_l, _ = MagneticLassoLimitsIllustrationWidget.vp_bounds(s1_paused.viewport_x)
        self.assertGreater(vp_l, MagneticLassoLimitsIllustrationWidget.ANCHOR_XS[2])
        self.assertFalse(s1_paused.snapping_ok)
        self.assertTrue(s1_paused.paused_warning)

        # 3. Stage 2: A3 在視窗內而起點在視窗外時按 Enter -> 拒絕閉合並提示
        s2_block = MagneticLassoLimitsIllustrationWidget.sample_state_at_cycle(0.64)
        self.assertEqual(s2_block.stage, 2)
        vp_l2, vp_r2 = MagneticLassoLimitsIllustrationWidget.vp_bounds(s2_block.viewport_x)
        self.assertGreater(vp_l2, MagneticLassoLimitsIllustrationWidget.ANCHOR_XS[0])
        self.assertTrue(vp_l2 <= MagneticLassoLimitsIllustrationWidget.ANCHOR_XS[2] <= vp_r2)
        self.assertEqual(s2_block.key_pressed, "Enter")
        self.assertTrue(s2_block.close_blocked_warning)

        # 4. Stage 3: 按 Backspace 退回至視窗外之 A2 -> 自動左移將 A2 置中回視窗並恢復吸附
        s3_back = MagneticLassoLimitsIllustrationWidget.sample_state_at_cycle(0.78)
        self.assertEqual(s3_back.stage, 3)
        self.assertEqual(s3_back.key_pressed, "Backspace")
        self.assertEqual(s3_back.anchor_count, 2)
        self.assertFalse(s3_back.snapping_ok)

        s3_centered = MagneticLassoLimitsIllustrationWidget.sample_state_at_cycle(0.92)
        self.assertEqual(s3_centered.stage, 3)
        vp_l3, vp_r3 = MagneticLassoLimitsIllustrationWidget.vp_bounds(s3_centered.viewport_x)
        self.assertTrue(vp_l3 <= MagneticLassoLimitsIllustrationWidget.ANCHOR_XS[1] <= vp_r3)
        self.assertTrue(s3_centered.snapping_ok)

        # 5. 週期首尾閉合與靜態關鍵幀 (phase=0.0 呈現前錨點出界暫停)
        s_end = MagneticLassoLimitsIllustrationWidget.sample_state_at_cycle(0.9999)
        self.assertAlmostEqual(s_end.viewport_x, s0.viewport_x, places=3)
        self.assertEqual(s_end.anchor_count, s0.anchor_count)
        self.assertEqual(s_end.snapping_ok, s0.snapping_ok)

        s_default = MagneticLassoLimitsIllustrationWidget.sample_state(0.0)
        self.assertEqual(s_default.stage, 1)
        self.assertTrue(s_default.paused_warning)

    def test_mask_color_palette_animation_stages_and_cycle_closure(self):
        # 1. Stage 0: 不透明度單調上升至 153，尚未存入自訂色
        prev_alpha = -1
        for step in range(0, 29):
            st = MaskColorPaletteIllustrationWidget.sample_state_at_cycle(step / 100.0)
            self.assertEqual(st.stage, 0)
            self.assertGreaterEqual(st.alpha, prev_alpha)
            self.assertFalse(st.custom_slot0_saved)
            self.assertFalse(st.similar_visible)
            prev_alpha = st.alpha
        self.assertEqual(prev_alpha, 153)

        # 2. Stage 1: 右鍵點擊寫入自訂色槽位 0
        s1_before = MaskColorPaletteIllustrationWidget.sample_state_at_cycle(0.45)
        self.assertEqual(s1_before.stage, 1)
        self.assertEqual(s1_before.mouse_highlight, "right")
        self.assertFalse(s1_before.custom_slot0_saved)
        s1_after = MaskColorPaletteIllustrationWidget.sample_state_at_cycle(0.50)
        self.assertEqual(s1_after.stage, 1)
        self.assertTrue(s1_after.custom_slot0_saved)

        # 3. Stage 2: 近似色提醒出現並於點擊改用後歸位
        s2_warn = MaskColorPaletteIllustrationWidget.sample_state_at_cycle(0.72)
        self.assertEqual(s2_warn.stage, 2)
        self.assertTrue(s2_warn.similar_visible)
        self.assertFalse(s2_warn.snapped_to_similar)
        s2_done = MaskColorPaletteIllustrationWidget.sample_state_at_cycle(0.88)
        self.assertEqual(s2_done.stage, 2)
        self.assertFalse(s2_done.similar_visible)
        self.assertTrue(s2_done.snapped_to_similar)
        self.assertEqual(s2_done.alpha, 153)

        # 4. 週期首尾閉合與 phase=0.0 靜態關鍵幀
        s0 = MaskColorPaletteIllustrationWidget.sample_state_at_cycle(0.0)
        s_end = MaskColorPaletteIllustrationWidget.sample_state_at_cycle(0.9999)
        self.assertEqual(s_end.alpha, s0.alpha)
        self.assertEqual(s_end.custom_slot0_saved, s0.custom_slot0_saved)
        self.assertEqual(s_end.similar_visible, s0.similar_visible)

        s_default = MaskColorPaletteIllustrationWidget.sample_state(0.0)
        self.assertTrue(s_default.custom_slot0_saved)
        self.assertTrue(s_default.similar_visible)

    def test_mask_color_advanced_animation_stages_and_cycle_closure(self):
        # 1. Stage 0: 畫布內 1×1 含透明取色
        s0 = MaskColorAdvancedIllustrationWidget.sample_state_at_cycle(0.0)
        self.assertEqual(s0.stage, 0)
        self.assertEqual(s0.pick_scope, "canvas")
        self.assertFalse(s0.outside_window)
        self.assertEqual(s0.sampled_hex, "#a038bdf8")

        # 2. Stage 1: 拖出視窗外取全螢幕 RGB 色
        s1_in = MaskColorAdvancedIllustrationWidget.sample_state_at_cycle(0.42)
        self.assertEqual(s1_in.stage, 1)
        self.assertEqual(s1_in.pick_scope, "screen")
        self.assertIsNotNone(s1_in.drag_origin)
        s1_out = MaskColorAdvancedIllustrationWidget.sample_state_at_cycle(0.62)
        self.assertEqual(s1_out.stage, 1)
        self.assertTrue(s1_out.outside_window)
        self.assertEqual(s1_out.sampled_hex, "#fff97316")

        # 3. Stage 2: 半透明合成切換並強調不支援透明格式降級
        s2_rep = MaskColorAdvancedIllustrationWidget.sample_state_at_cycle(0.76)
        self.assertEqual(s2_rep.stage, 2)
        self.assertEqual(s2_rep.active_blend, "replace")
        self.assertEqual(s2_rep.format_highlight, "opaque")
        s2_ovr = MaskColorAdvancedIllustrationWidget.sample_state_at_cycle(0.88)
        self.assertEqual(s2_ovr.stage, 2)
        self.assertEqual(s2_ovr.active_blend, "overlay")
        self.assertEqual(s2_ovr.format_highlight, "opaque")

        # 4. 週期首尾閉合與 phase=0.0 靜態關鍵幀
        s_end = MaskColorAdvancedIllustrationWidget.sample_state_at_cycle(0.9999)
        self.assertEqual(s_end.pick_scope, s0.pick_scope)
        self.assertEqual(s_end.outside_window, s0.outside_window)
        self.assertAlmostEqual(s_end.cursor_pos[0], s0.cursor_pos[0], places=1)
        self.assertAlmostEqual(s_end.cursor_pos[1], s0.cursor_pos[1], places=1)

        s_default = MaskColorAdvancedIllustrationWidget.sample_state(0.0)
        self.assertEqual(s_default.stage, 0)
        self.assertFalse(s_default.outside_window)

    def test_main_window_help_button_and_f1_preserve_tool_draft(self):
        settings = _make_settings(ui_mode=UI_MODE_STANDARD)
        with patch("src.main_window.SettingsManager.load_settings", return_value=settings), \
             patch("src.main_window.SettingsManager.save_settings"):
            win = MainWindow()
            try:
                win._has_checked_startup_resolution = True
                win.show()
                pm = QPixmap(300, 300)
                pm.fill(QColor("#224466"))
                win.image_display.set_pixmap(pm)
                self.app.processEvents()

                # 「？」按鈕位於設定按鈕右側，並依介面模式切換尺寸與向量繪製狀態
                tb_layout = win._center_toolbar_layout
                idx_settings = tb_layout.indexOf(win.btn_settings)
                idx_help = tb_layout.indexOf(win.btn_help)
                self.assertGreaterEqual(idx_settings, 0)
                self.assertEqual(idx_help, idx_settings + 1)
                self.assertIsInstance(win.btn_help, HelpButton)
                self.assertEqual(win.btn_help.text(), "")
                self.assertEqual(win.btn_help.size().width(), 30)
                self.assertEqual(win.btn_help.size().height(), 30)
                self.assertEqual(win.btn_help.toolTip(), t("toolbar.help_tooltip"))

                std_img = win.btn_help.grab().toImage()
                self.assertGreater(
                    sum(1 for y in range(std_img.height()) for x in range(std_img.width()) if std_img.pixelColor(x, y).alpha() > 0),
                    0,
                )

                win.apply_ui_mode(UI_MODE_COMPACT, adjust_splitter=True)
                self.assertEqual(win.btn_help.size().width(), 24)
                self.assertEqual(win.btn_help.size().height(), 24)
                cmp_img = win.btn_help.grab().toImage()
                self.assertGreater(
                    sum(1 for y in range(cmp_img.height()) for x in range(cmp_img.width()) if cmp_img.pixelColor(x, y).alpha() > 0),
                    0,
                )

                win.btn_help.setEnabled(False)
                dis_img = win.btn_help.grab().toImage()
                self.assertGreater(
                    sum(1 for y in range(dis_img.height()) for x in range(dis_img.width()) if dis_img.pixelColor(x, y).alpha() > 0),
                    0,
                )
                win.btn_help.setEnabled(True)

                # 進入筆刷裁切工具並畫一筆草稿：btn_help 仍可點擊且不清除草稿
                win.on_radial_action("brush_cutter")
                brush = win.state.active_cutter
                brush.on_mouse_press(win._canvas_context, QPointF(40, 40))
                brush.on_mouse_release(win._canvas_context, QPointF(40, 40))
                self.assertTrue(win.btn_help.isEnabled())
                self.assertEqual(len(brush._strokes), 1)

                with patch("src.main_window.HelpWizardDialog.exec", return_value=QDialog.DialogCode.Accepted) as mock_exec:
                    win.btn_help.click()
                    self.assertEqual(mock_exec.call_count, 1)
                    win.shortcut_help.activated.emit()
                    self.assertEqual(mock_exec.call_count, 2)

                self.assertTrue(win.state.is_cutter_mode)
                self.assertIs(win.state.active_cutter, brush)
                self.assertEqual(len(brush._strokes), 1)

                # 中鍵原點平移模式中應停用按鈕；直接呼叫 open_help_dialog 会安全退出平移模式
                vp_center = QPointF(
                    win.image_scroll_area.viewport().width() // 2,
                    win.image_scroll_area.viewport().height() // 2,
                )
                self.assertTrue(win.image_display.enter_middle_pan_mode(vp_center))
                self.assertFalse(win.btn_help.isEnabled())
                self.assertFalse(win.shortcut_help.isEnabled())

                with patch("src.main_window.HelpWizardDialog.exec", return_value=QDialog.DialogCode.Accepted):
                    win.open_help_dialog()
                self.assertFalse(win.image_display.is_pan_mode_active)
                self.assertTrue(win.btn_help.isEnabled())
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
