import json
import os
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QStyle, QStyleOptionViewItem

from src.constants import (
    CUTTER_CONTROL_CURSOR,
    CUTTER_CONTROL_PANEL,
    DEFAULT_SUPPRESS_LOW_RES_PROMPT,
    DEFAULT_UI_MODE,
    DEFAULT_WIN_HEIGHT,
    DEFAULT_WIN_WIDTH,
    DEFAULT_WIN_X,
    DEFAULT_WIN_Y,
    EXPORT_FORMAT_PNG,
    UI_MODE_COMPACT,
    UI_MODE_STANDARD,
)
from src.dialogs import LowResolutionPromptDialog, SettingsDialog
from src.i18n import t
from src.main_window import MainWindow
from src.settings_manager import SettingsManager
from src.widgets.thumbnail import ThumbnailDelegate, ThumbnailListModel
from src.widgets.toolbar_hint import MouseButtonIcon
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
        "export_format": EXPORT_FORMAT_PNG,
        "mask_transparent": True,
        "mask_color": "#ffffff",
        "magic_wand_tolerance": 28,
        "magic_wand_consider_alpha": False,
        "cutter_control_mode": CUTTER_CONTROL_CURSOR,
        "ui_mode": UI_MODE_STANDARD,
        "suppress_low_res_prompt": False,
    }
    base.update(overrides)
    return base


class TestUIModes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def test_settings_manager_ui_mode_and_prompt_normalization(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = os.path.join(tmpdir, "settings.json")
            with patch("src.settings_manager.SETTINGS_FILE", cfg_path):
                # 檔案不存在時回傳預設值
                loaded = SettingsManager.load_settings()
                self.assertEqual(loaded["ui_mode"], DEFAULT_UI_MODE)
                self.assertEqual(loaded["suppress_low_res_prompt"], DEFAULT_SUPPRESS_LOW_RES_PROMPT)

                # 無效值應正規化為預設值
                with open(cfg_path, "w", encoding="utf-8") as f:
                    json.dump(
                        {
                            "ui_mode": "unknown_mode",
                            "suppress_low_res_prompt": "not_a_bool",
                        },
                        f,
                    )
                loaded_bad = SettingsManager.load_settings()
                self.assertEqual(loaded_bad["ui_mode"], DEFAULT_UI_MODE)
                self.assertFalse(loaded_bad["suppress_low_res_prompt"])

                # 有效值應正確保留與持久化
                loaded_bad["ui_mode"] = UI_MODE_COMPACT
                loaded_bad["suppress_low_res_prompt"] = True
                SettingsManager.save_settings(loaded_bad)
                reloaded = SettingsManager.load_settings()
                self.assertEqual(reloaded["ui_mode"], UI_MODE_COMPACT)
                self.assertTrue(reloaded["suppress_low_res_prompt"])

    def _assert_toolbar_intact_across_all_modes(self, win: MainWindow):
        center = win._center_widget
        toolbar = center.layout().itemAt(0).widget()

        hint_actions = [
            ("normal", lambda: win.exit_to_normal_mode()),
            ("hover_yellow", lambda: (win.exit_to_normal_mode(), win.set_hovering_yellow_edge(True))),
            ("select_box", lambda: win.on_radial_action("select_box")),
            ("one_cut", lambda: win.on_radial_action("one_cut")),
            ("rect_cutter", lambda: win.on_radial_action("rect_cutter")),
            (
                "rect_2_cursor",
                lambda: (
                    win.set_cutter_control_mode(CUTTER_CONTROL_CURSOR, persist=False),
                    win.on_radial_action("rect_cutter"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 18), QPoint(10, 10)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(48, 48), QPoint(40, 40)),
                ),
            ),
            (
                "rect_2_panel",
                lambda: (
                    win.set_cutter_control_mode(CUTTER_CONTROL_PANEL, persist=False),
                    win.on_radial_action("rect_cutter"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 18), QPoint(10, 10)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(48, 48), QPoint(40, 40)),
                ),
            ),
            ("ellipse_0", lambda: win.on_radial_action("ellipse_cutter")),
            (
                "ellipse_2_cursor",
                lambda: (
                    win.set_cutter_control_mode(CUTTER_CONTROL_CURSOR, persist=False),
                    win.on_radial_action("ellipse_cutter"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 18), QPoint(10, 10)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(48, 48), QPoint(40, 40)),
                ),
            ),
            (
                "ellipse_2_panel",
                lambda: (
                    win.set_cutter_control_mode(CUTTER_CONTROL_PANEL, persist=False),
                    win.on_radial_action("ellipse_cutter"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 18), QPoint(10, 10)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(48, 48), QPoint(40, 40)),
                ),
            ),
            ("polygon_0", lambda: win.on_radial_action("polygon_cutter")),
            (
                "polygon_1_cursor",
                lambda: (
                    win.set_cutter_control_mode(CUTTER_CONTROL_CURSOR, persist=False),
                    win.on_radial_action("polygon_cutter"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 18), QPoint(10, 10)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(48, 18), QPoint(40, 10)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(28, 48), QPoint(20, 40)),
                    win.state.active_cutter.close_draft(win._canvas_context),
                ),
            ),
            (
                "polygon_1_panel",
                lambda: (
                    win.set_cutter_control_mode(CUTTER_CONTROL_PANEL, persist=False),
                    win.on_radial_action("polygon_cutter"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 18), QPoint(10, 10)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(48, 18), QPoint(40, 10)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(28, 48), QPoint(20, 40)),
                    win.state.active_cutter.close_draft(win._canvas_context),
                ),
            ),
            ("magic_wand_0", lambda: win.on_radial_action("magic_wand")),
            (
                "magic_wand_1",
                lambda: (
                    win.on_radial_action("magic_wand"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(28, 28), QPoint(20, 20)),
                ),
            ),
            ("arc_0", lambda: win.on_radial_action("arc_cutter")),
            (
                "arc_1",
                lambda: (
                    win.on_radial_action("arc_cutter"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 28), QPoint(10, 20)),
                ),
            ),
            (
                "arc_2",
                lambda: (
                    win.on_radial_action("arc_cutter"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 28), QPoint(10, 20)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(68, 28), QPoint(60, 20)),
                ),
            ),
            (
                "arc_3_cursor",
                lambda: (
                    win.set_cutter_control_mode(CUTTER_CONTROL_CURSOR, persist=False),
                    win.on_radial_action("arc_cutter"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 28), QPoint(10, 20)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(68, 28), QPoint(60, 20)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(43, 53), QPoint(35, 45)),
                ),
            ),
            (
                "arc_3_panel",
                lambda: (
                    win.set_cutter_control_mode(CUTTER_CONTROL_PANEL, persist=False),
                    win.on_radial_action("arc_cutter"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 28), QPoint(10, 20)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(68, 28), QPoint(60, 20)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(43, 53), QPoint(35, 45)),
                ),
            ),
            ("brush_0", lambda: win.on_radial_action("brush_cutter")),
            (
                "brush_1",
                lambda: (
                    win.on_radial_action("brush_cutter"),
                    win.state.active_cutter.on_mouse_press(win._canvas_context, QPointF(28, 28)),
                    win.state.active_cutter.on_mouse_release(win._canvas_context, QPointF(28, 28)),
                ),
            ),
            (
                "brush_eraser",
                lambda: (
                    win.on_radial_action("brush_cutter"),
                    win.state.active_cutter.set_eraser_mode(win._canvas_context, True),
                ),
            ),
            ("magnetic_lasso_0", lambda: win.on_radial_action("magnetic_lasso")),
            (
                "magnetic_lasso_1",
                lambda: (
                    win.on_radial_action("magnetic_lasso"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 18), QPoint(10, 10)),
                ),
            ),
            (
                "magnetic_lasso_2_cursor",
                lambda: (
                    win.set_cutter_control_mode(CUTTER_CONTROL_CURSOR, persist=False),
                    win.on_radial_action("magnetic_lasso"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 18), QPoint(10, 10)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(48, 18), QPoint(40, 10)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(28, 48), QPoint(20, 40)),
                    win.state.active_cutter.close_draft(win._canvas_context, force_straight=True),
                ),
            ),
            (
                "magnetic_lasso_2_panel",
                lambda: (
                    win.set_cutter_control_mode(CUTTER_CONTROL_PANEL, persist=False),
                    win.on_radial_action("magnetic_lasso"),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(18, 18), QPoint(10, 10)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(48, 18), QPoint(40, 10)),
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(28, 48), QPoint(20, 40)),
                    win.state.active_cutter.close_draft(win._canvas_context, force_straight=True),
                ),
            ),
        ]

        for name, action in hint_actions:
            action()
            win.btn_crop_export.setVisible(True)
            self.app.processEvents()
            self.app.processEvents()
            toolbar.layout().activate()

            tb_w = toolbar.width()
            # 工具列所有右側按鈕皆須完全位於工具列範圍內
            self.assertLessEqual(
                win.btn_toggle_export_sidebar.geometry().right(),
                tb_w,
                f"[{name}] right toggle overflow: {win.btn_toggle_export_sidebar.geometry()} in {tb_w}",
            )
            if win.btn_cutter_control_mode.isVisible():
                self.assertGreaterEqual(
                    win.btn_cutter_control_mode.width(),
                    win.btn_cutter_control_mode.sizeHint().width(),
                    f"[{name}] cutter control mode button shrunk",
                )
            self.assertGreaterEqual(
                win.btn_crop_export.width(),
                win.btn_crop_export.sizeHint().width(),
                f"[{name}] export button shrunk",
            )
            self.assertGreaterEqual(
                win.btn_settings.width(),
                win.btn_settings.sizeHint().width(),
                f"[{name}] settings button shrunk",
            )
            self.assertGreaterEqual(
                win.btn_help.width(),
                24,
                f"[{name}] help button shrunk",
            )
            self.assertLessEqual(
                win.btn_help.geometry().right(),
                tb_w,
                f"[{name}] help button overflow: {win.btn_help.geometry()} in {tb_w}",
            )
            # 模式徽章與右鍵提示不可被壓扁
            if win.op_hint.lbl_badge.isVisible():
                self.assertGreaterEqual(
                    win.op_hint.lbl_badge.width(),
                    win.op_hint.lbl_badge.sizeHint().width(),
                    f"[{name}] badge clipped",
                )
            self.assertGreaterEqual(
                win.op_hint.lbl_right.width(),
                win.op_hint.lbl_right.sizeHint().width(),
                f"[{name}] right hint clipped",
            )
            # 確認左鍵提示（若有顯示）亦未發生文字截斷
            if win.op_hint.lbl_left.isVisible():
                self.assertGreaterEqual(
                    win.op_hint.lbl_left.width(),
                    win.op_hint.lbl_left.sizeHint().width(),
                    f"[{name}] left hint elided at {win.width()}x{win.height()}: "
                    f"actual={win.op_hint.lbl_left.width()} < hint={win.op_hint.lbl_left.sizeHint().width()}",
                )
            win.exit_to_normal_mode()

    def test_compact_mode_full_integrity_at_960x540_800x600_and_720x480_single_sidebar(self):
        settings = _make_settings(
            ui_mode=UI_MODE_COMPACT,
            width=960,
            height=540,
            splitter_sizes=[130, 700, 130],
        )
        with patch("src.main_window.SettingsManager.load_settings", return_value=settings), \
             patch("src.main_window.SettingsManager.save_settings"):
            win = MainWindow()
            try:
                win.show()
                pm = QPixmap(200, 200)
                pm.fill(QColor("#336699"))
                win.image_display.set_pixmap(pm)

                # 1) 960 x 540 雙側邊欄開啟
                win.resize(960, 540)
                win.source_sidebar.setVisible(True)
                win.export_sidebar.setVisible(True)
                win.main_splitter.setSizes([130, 694, 130])
                self.app.processEvents()
                self._assert_toolbar_intact_across_all_modes(win)

                # 2) 800 x 600 雙側邊欄開啟
                win.resize(800, 600)
                win.main_splitter.setSizes([124, 546, 124])
                self.app.processEvents()
                self._assert_toolbar_intact_across_all_modes(win)

                # 3) 720 x 480 收起單側邊欄
                win.resize(720, 480)
                win.export_sidebar.setVisible(False)
                win.main_splitter.setSizes([124, 593, 0])
                self.app.processEvents()
                self._assert_toolbar_intact_across_all_modes(win)
            finally:
                win.close()

    def test_compact_mode_720x480_both_sidebars_adaptive_radial_and_magic_wand(self):
        settings = _make_settings(
            ui_mode=UI_MODE_COMPACT,
            width=720,
            height=480,
            splitter_sizes=[124, 466, 124],
        )
        with patch("src.main_window.SettingsManager.load_settings", return_value=settings), \
             patch("src.main_window.SettingsManager.save_settings"):
            win = MainWindow()
            try:
                win.show()
                win.resize(720, 480)
                win.source_sidebar.setVisible(True)
                win.export_sidebar.setVisible(True)
                win.main_splitter.setSizes([124, 466, 124])

                pm = QPixmap(240, 240)
                pm.fill(QColor("#224488"))
                win.image_display.set_pixmap(pm)
                self.app.processEvents()

                vp = win.image_scroll_area.viewport()
                vp_min = min(vp.width(), vp.height())
                vp_area = max(1, vp.width() * vp.height())

                # 精簡模式改為右鍵兩列浮動圖示工具列，面積小且可完整渲染與命中各動作
                bounds = QRect(vp.mapToGlobal(QPoint(0, 0)), vp.size())
                win.radial_menu.show_at(vp.mapToGlobal(QPoint(vp.width() // 2, vp.height() // 2)), bounds_rect=bounds)
                self.assertTrue(win.radial_menu.is_toolbar_mode)
                self.assertLess(win.radial_menu.width(), vp.width())
                self.assertLess(win.radial_menu.height(), vp.height())
                menu_area_ratio = (win.radial_menu.width() * win.radial_menu.height()) / vp_area
                self.assertLess(menu_area_ratio, 0.15)
                item_ids = [item['id'] for item in win.radial_menu._toolbar_items]
                self.assertEqual(item_ids[:4], ['select_box', 'undo', 'redo', 'center'])
                for cid in win.cutter_registry.cutter_ids():
                    self.assertIn(cid, item_ids)
                for item in win.radial_menu._toolbar_items:
                    self.assertEqual(win.radial_menu._hit_test(item['rect'].center()), item['id'])
                tb_pm = QPixmap(win.radial_menu.size())
                tb_pm.fill(Qt.GlobalColor.transparent)
                win.radial_menu.render(tb_pm)
                win.radial_menu.close()

                # 魔術棒浮動面板應自動切換為 mini 密度，佔比小
                win.on_radial_action("magic_wand")
                wand = win.state.active_cutter
                wand.on_left_click(win._canvas_context, QPointF(40, 40), QPoint(32, 32))
                self.app.processEvents()

                panel = win.image_scroll_area.floating_panel
                self.assertTrue(panel.isVisible())
                self.assertEqual(panel.density, "mini")
                self.assertLess(panel.width(), 200)
                panel_area_ratio = (panel.width() * panel.height()) / vp_area
                self.assertLess(panel_area_ratio, 0.15)
                win.exit_to_normal_mode()

                # 方塊裁切控制列面板在 720x480 亦應切換為 mini 密度且佔比 < 15%
                win.set_cutter_control_mode(CUTTER_CONTROL_PANEL, persist=False)
                win.on_radial_action("rect_cutter")
                rect = win.state.active_cutter
                rect.on_left_click(win._canvas_context, QPointF(20, 20), QPoint(12, 12))
                rect.on_left_click(win._canvas_context, QPointF(60, 60), QPoint(52, 52))
                self.app.processEvents()
                self.assertTrue(panel.isVisible())
                self.assertEqual(panel.density, "mini")
                self.assertLess(panel.width(), 200)
                rect_panel_ratio = (panel.width() * panel.height()) / vp_area
                self.assertLess(rect_panel_ratio, 0.15)
                win.exit_to_normal_mode()

                # 弧形裁切控制列面板在 720x480 亦應切換為 mini 密度、寬度 < 200 且佔比 < 15%
                win.on_radial_action("arc_cutter")
                arc = win.state.active_cutter
                arc.on_left_click(win._canvas_context, QPointF(20, 28), QPoint(12, 20))
                arc.on_left_click(win._canvas_context, QPointF(80, 28), QPoint(72, 20))
                arc.on_left_click(win._canvas_context, QPointF(50, 58), QPoint(42, 50))
                self.app.processEvents()
                self.assertTrue(panel.isVisible())
                self.assertEqual(panel.density, "mini")
                self.assertLess(panel.width(), 200)
                arc_panel_ratio = (panel.width() * panel.height()) / vp_area
                self.assertLess(arc_panel_ratio, 0.15)
                win.exit_to_normal_mode()

                # 筆刷裁切浮動面板在 720x480 亦應切換為 mini 密度、寬度 < 200 且佔比 < 15%
                win.on_radial_action("brush_cutter")
                self.app.processEvents()
                self.assertTrue(panel.isVisible())
                self.assertEqual(panel.density, "mini")
                self.assertLess(panel.width(), 200)
                brush_panel_ratio = (panel.width() * panel.height()) / vp_area
                self.assertLess(brush_panel_ratio, 0.15)
            finally:
                win.close()

    def test_compact_mode_high_resolution_keeps_full_radial_and_normal_panel(self):
        settings = _make_settings(
            ui_mode=UI_MODE_COMPACT,
            width=1280,
            height=720,
            splitter_sizes=[156, 962, 156],
        )
        with patch("src.main_window.SettingsManager.load_settings", return_value=settings), \
             patch("src.main_window.SettingsManager.save_settings"):
            win = MainWindow()
            try:
                win.resize(1280, 720)
                # 模擬高解析度大中央視區（viewport >= 620x500）
                win.image_scroll_area.viewport().resize(880, 620)
                pm = QPixmap(300, 300)
                pm.fill(QColor("#115577"))
                win.image_display.set_pixmap(pm)

                bounds = QRect(0, 0, 880, 620)
                win.radial_menu.show_at(QPoint(440, 310), bounds_rect=bounds)
                self.assertTrue(win.radial_menu.is_toolbar_mode)
                win.radial_menu.close()

                win.on_radial_action("magic_wand")
                wand = win.state.active_cutter
                wand.on_left_click(win._canvas_context, QPointF(40, 40), QPoint(32, 32))
                panel = win.image_scroll_area.floating_panel
                self.assertEqual(panel.density, "normal")
                self.assertEqual(wand._option_widget.slider_tolerance.width(), 120)
                win.exit_to_normal_mode()

                # 標準模式下恢復雙圈環形選單（240x240，外半徑 110）
                win.apply_ui_mode(UI_MODE_STANDARD, adjust_splitter=False)
                win.radial_menu.show_at(QPoint(440, 310), bounds_rect=bounds)
                self.assertFalse(win.radial_menu.is_toolbar_mode)
                self.assertEqual(win.radial_menu.width(), 240)
                self.assertEqual(win.radial_menu.height(), 240)
                self.assertEqual(win.radial_menu._outer_radius, 110)
                win.radial_menu.close()
            finally:
                win.close()

    def test_live_switch_between_standard_and_compact_modes(self):
        settings = _make_settings(ui_mode=UI_MODE_STANDARD, width=960, height=600)
        with patch("src.main_window.SettingsManager.load_settings", return_value=settings), \
             patch("src.main_window.SettingsManager.save_settings"):
            win = MainWindow()
            try:
                self.assertEqual(win.ui_mode, UI_MODE_STANDARD)
                self.assertEqual(win.source_sidebar.minimumWidth(), 180)
                self.assertEqual(win.btn_settings.text(), f"⚙ {t('toolbar.settings')}")
                margins_std = win._image_container_layout.contentsMargins()
                self.assertEqual((margins_std.left(), margins_std.top()), (24, 24))

                win.apply_ui_mode(UI_MODE_COMPACT, adjust_splitter=True)
                self.assertEqual(win.ui_mode, UI_MODE_COMPACT)
                self.assertEqual(win.source_sidebar.minimumWidth(), 124)
                self.assertEqual(win.export_sidebar.minimumWidth(), 124)
                self.assertEqual(win.btn_settings.text(), "⚙")
                self.assertEqual(win.btn_help.width(), 24)
                self.assertEqual(win.btn_toggle_source_sidebar.width(), 24)
                margins_cmp = win._image_container_layout.contentsMargins()
                self.assertEqual((margins_cmp.left(), margins_cmp.top()), (6, 6))

                win.apply_ui_mode(UI_MODE_STANDARD, adjust_splitter=True)
                self.assertEqual(win.ui_mode, UI_MODE_STANDARD)
                self.assertEqual(win.source_sidebar.minimumWidth(), 180)
                self.assertEqual(win.btn_settings.text(), f"⚙ {t('toolbar.settings')}")
                self.assertEqual(win.btn_help.width(), 30)
                self.assertEqual(win.btn_toggle_source_sidebar.width(), 30)
                margins_restored = win._image_container_layout.contentsMargins()
                self.assertEqual((margins_restored.left(), margins_restored.top()), (24, 24))
            finally:
                win.close()

    def test_startup_low_res_prompt_triggers_and_actions(self):
        # 1) 標準模式 + 低解析度 -> 彈窗並切換精簡模式
        saved_payloads = []
        settings = _make_settings(ui_mode=UI_MODE_STANDARD, suppress_low_res_prompt=False)
        with patch("src.main_window.SettingsManager.load_settings", return_value=dict(settings)), \
             patch("src.main_window.SettingsManager.save_settings", side_effect=lambda s: saved_payloads.append(dict(s))):
            win = MainWindow()
            try:
                win._has_checked_startup_resolution = True
                win.show()

                class FakeSwitchDialog:
                    def __init__(self, sw, sh, parent=None):
                        self.sw, self.sh = sw, sh
                        self.result_code = "switch"
                        self.dont_ask_again = False

                    def exec(self):
                        return 1

                with patch.object(win, "_get_current_screen_logical_size", return_value=(960, 540)), \
                     patch("src.main_window.LowResolutionPromptDialog", FakeSwitchDialog):
                    win._check_startup_low_resolution_prompt()

                self.assertEqual(win.ui_mode, UI_MODE_COMPACT)
                self.assertTrue(saved_payloads)
                self.assertEqual(saved_payloads[-1]["ui_mode"], UI_MODE_COMPACT)
                self.assertFalse(saved_payloads[-1]["suppress_low_res_prompt"])
            finally:
                win.close()

        # 2) 維持標準模式 + 勾選不再詢問 -> 持久化 suppress_low_res_prompt=True
        saved_payloads.clear()
        with patch("src.main_window.SettingsManager.load_settings", return_value=dict(settings)), \
             patch("src.main_window.SettingsManager.save_settings", side_effect=lambda s: saved_payloads.append(dict(s))):
            win = MainWindow()
            try:
                win._has_checked_startup_resolution = True
                win.show()

                class FakeKeepDontAskDialog:
                    def __init__(self, sw, sh, parent=None):
                        self.result_code = "keep"
                        self.dont_ask_again = True

                    def exec(self):
                        return 0

                with patch.object(win, "_get_current_screen_logical_size", return_value=(800, 600)), \
                     patch("src.main_window.LowResolutionPromptDialog", FakeKeepDontAskDialog):
                    win._check_startup_low_resolution_prompt()

                self.assertEqual(win.ui_mode, UI_MODE_STANDARD)
                self.assertTrue(win.suppress_low_res_prompt)
                self.assertTrue(saved_payloads)
                self.assertTrue(saved_payloads[-1]["suppress_low_res_prompt"])
            finally:
                win.close()

        # 3) 高解析度 / 已是精簡模式 / 已抑制不再詢問 -> 不彈窗
        for case_name, screen_sz, mode, suppressed in [
            ("high_res_1280x720", (1280, 720), UI_MODE_STANDARD, False),
            ("high_res_1920x1080", (1920, 1080), UI_MODE_STANDARD, False),
            ("already_compact", (960, 540), UI_MODE_COMPACT, False),
            ("suppressed", (720, 480), UI_MODE_STANDARD, True),
        ]:
            with self.subTest(case=case_name):
                s = _make_settings(ui_mode=mode, suppress_low_res_prompt=suppressed)
                with patch("src.main_window.SettingsManager.load_settings", return_value=s), \
                     patch("src.main_window.SettingsManager.save_settings"):
                    win = MainWindow()
                    try:
                        win._has_checked_startup_resolution = True
                        win.show()
                        with patch.object(win, "_get_current_screen_logical_size", return_value=screen_sz), \
                             patch("src.main_window.LowResolutionPromptDialog") as mock_dlg:
                            win._check_startup_low_resolution_prompt()
                            mock_dlg.assert_not_called()
                    finally:
                        win.close()

    def test_low_resolution_prompt_dialog_interactions_and_settings_dialog(self):
        dlg = LowResolutionPromptDialog(720, 480)
        dlg.chk_dont_ask.setChecked(True)
        dlg.btn_switch.click()
        self.assertEqual(dlg.result_code, "switch")
        self.assertTrue(dlg.dont_ask_again)

        dlg2 = LowResolutionPromptDialog(800, 600)
        esc_ev = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        dlg2.keyPressEvent(esc_ev)
        self.assertIsNone(dlg2.result_code)

        sdlg = SettingsDialog(
            EXPORT_FORMAT_PNG,
            True,
            "#ffffff",
            ui_mode=UI_MODE_STANDARD,
            suppress_low_res_prompt=False,
        )
        sdlg.adjustSize()
        self.assertLessEqual(sdlg.sizeHint().height(), 420)
        self.assertEqual(sdlg.get_ui_settings(), (UI_MODE_STANDARD, False))
        sdlg.rb_ui_compact.setChecked(True)
        sdlg.chk_low_res_prompt.setChecked(False)
        self.assertEqual(sdlg.get_ui_settings(), (UI_MODE_COMPACT, True))

    def test_compact_thumbnail_delegate_flat_style_divider_and_selection_bg(self):
        model = ThumbnailListModel()
        pm = QPixmap(120, 80)
        pm.fill(QColor("#22c55e"))
        model.append_file("C:/fake/img_a.png", pixmap=pm)
        model.append_file("C:/fake/img_b.png", pixmap=pm)

        delegate = ThumbnailDelegate(show_filename=True)
        delegate.set_compact_mode(True)
        self.assertEqual(delegate.outer_h_margin, 3)
        self.assertEqual(delegate.inner_padding, 0)

        w = 120
        item_h = delegate.item_height_for_width(w)
        canvas = QImage(w, item_h * 2, QImage.Format.Format_ARGB32_Premultiplied)
        bg = QColor("#0f172a")
        canvas.fill(bg)

        painter = QPainter(canvas)
        try:
            # Item 0: Selected
            opt0 = QStyleOptionViewItem()
            opt0.rect = QRect(0, 0, w, item_h)
            opt0.state = QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Selected
            delegate.paint(painter, opt0, model.index(0, 0))

            # Item 1: Unselected (last item)
            opt1 = QStyleOptionViewItem()
            opt1.rect = QRect(0, item_h, w, item_h)
            opt1.state = QStyle.StateFlag.State_Enabled
            delegate.paint(painter, opt1, model.index(1, 0))
        finally:
            painter.end()

        # Selected item's outer 3px gap shows COLOR_COMPACT_SELECTED_BG (#3730a3)
        self.assertEqual(canvas.pixelColor(1, 10).name(), "#3730a3")
        self.assertEqual(canvas.pixelColor(w - 2, 10).name(), "#3730a3")
        # Inside preview image area shows green pixmap
        self.assertEqual(canvas.pixelColor(w // 2, 10).name(), "#22c55e")
        # Divider line at bottom of item 0 (between item 0 and item 1)
        self.assertEqual(canvas.pixelColor(w // 2, item_h - 1).name(), "#334155")

        # Unselected item's outer 3px gap shows underlying sidebar background (#0f172a), no card border
        self.assertEqual(canvas.pixelColor(1, item_h + 10).name(), "#0f172a")
        self.assertEqual(canvas.pixelColor(w - 2, item_h + 10).name(), "#0f172a")
        # Last item has no trailing divider at bottom
        self.assertEqual(canvas.pixelColor(w // 2, item_h * 2 - 1).name(), "#0f172a")

        # Switching back to Standard Mode restores card margins & padding
        delegate.set_compact_mode(False)
        self.assertEqual(delegate.outer_h_margin, 8)
        self.assertEqual(delegate.inner_padding, 6)

    def test_mouse_button_icon_highlight_color(self):
        expected = QColor("#f59e0b").name()

        left_icon = MouseButtonIcon(highlight="left")
        left_img = QImage(left_icon.size(), QImage.Format.Format_ARGB32_Premultiplied)
        left_img.fill(Qt.GlobalColor.transparent)
        left_icon.render(left_img)
        self.assertEqual(left_img.pixelColor(5, 5).name(), expected)

        right_icon = MouseButtonIcon(highlight="right")
        right_img = QImage(right_icon.size(), QImage.Format.Format_ARGB32_Premultiplied)
        right_img.fill(Qt.GlobalColor.transparent)
        right_icon.render(right_img)
        self.assertEqual(right_img.pixelColor(11, 5).name(), expected)


if __name__ == "__main__":
    unittest.main()
