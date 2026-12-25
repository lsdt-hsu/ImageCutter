import unittest
from unittest.mock import patch

from PyQt6.QtCore import QDateTime, QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QKeyEvent, QMouseEvent, QPixmap, QWheelEvent
from PyQt6.QtWidgets import QApplication

from src.constants import (
    CUTTER_CONTROL_CURSOR,
    CUTTER_CONTROL_PANEL,
    DEFAULT_EXPORT_FORMAT,
    DEFAULT_MASK_COLOR,
    DEFAULT_MASK_TRANSPARENT,
    DEFAULT_WIN_HEIGHT,
    DEFAULT_WIN_WIDTH,
    DEFAULT_WIN_X,
    DEFAULT_WIN_Y,
    LANG_ZH_TW,
    PAN_ORIGIN_EXIT_WHEEL_DEBOUNCE_MS,
    UI_MODE_STANDARD,
)
from src.cutters import create_default_cutter_registry
from src.i18n import t
from src.main_window import MainWindow
from src.widgets.image_display import ImageDisplayLabel
from src.widgets.radial_menu import RadialMenuWidget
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


def _mouse_event(etype, local_pos, global_pos, button, buttons, mods=Qt.KeyboardModifier.NoModifier):
    return QMouseEvent(
        etype,
        QPointF(local_pos),
        QPointF(global_pos),
        button,
        buttons,
        mods,
    )


class TestPanning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def setUp(self):
        super().setUp()
        save_patcher = patch("src.main_window.SettingsManager.save_settings")
        save_patcher.start()
        self.addCleanup(save_patcher.stop)

    def _create_window_with_zoomed_image(self):
        settings = _make_settings()
        with patch("src.main_window.SettingsManager.load_settings", return_value=settings):
            win = MainWindow()
        win._has_checked_startup_resolution = True
        win.resize(900, 650)
        win.show()
        self.app.processEvents()

        pm = QPixmap(1400, 1000)
        pm.fill(QColor("#334455"))
        win.image_display.set_pixmap(pm)
        win.image_display.zoom_progress = 1.0
        win.image_display.update_image()
        self.app.processEvents()

        h_bar = win.image_scroll_area.horizontalScrollBar()
        v_bar = win.image_scroll_area.verticalScrollBar()
        h_bar.setValue(h_bar.maximum() // 2)
        v_bar.setValue(v_bar.maximum() // 2)
        self.app.processEvents()
        return win

    def test_single_left_drag_does_not_pan_and_normal_cursor_is_arrow(self):
        win = self._create_window_with_zoomed_image()
        try:
            disp = win.image_display
            h_bar = win.image_scroll_area.horizontalScrollBar()
            v_bar = win.image_scroll_area.verticalScrollBar()
            self.assertEqual(disp.cursor().shape(), Qt.CursorShape.ArrowCursor)

            start_h, start_v = h_bar.value(), v_bar.value()
            self.assertGreater(start_h, 0)
            self.assertGreater(start_v, 0)

            # Normal 模式：左鍵按住拖曳不應平移
            disp.mousePressEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonPress,
                    QPointF(100, 100),
                    QPointF(200, 200),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            disp.mouseMoveEvent(
                _mouse_event(
                    QEvent.Type.MouseMove,
                    QPointF(160, 150),
                    QPointF(260, 250),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            disp.mouseReleaseEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(160, 150),
                    QPointF(260, 250),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                )
            )
            self.assertEqual(h_bar.value(), start_h)
            self.assertEqual(v_bar.value(), start_v)

            # Select Box 模式：左鍵按住拖曳超過 8px 不應平移，放開後仍依按下點設點
            win.on_radial_action("select_box")
            disp.mousePressEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonPress,
                    QPointF(40, 40),
                    QPointF(140, 140),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            disp.mouseMoveEvent(
                _mouse_event(
                    QEvent.Type.MouseMove,
                    QPointF(90, 90),
                    QPointF(190, 190),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            disp.mouseReleaseEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(90, 90),
                    QPointF(190, 190),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                )
            )
            self.assertEqual(h_bar.value(), start_h)
            self.assertEqual(v_bar.value(), start_v)
            self.assertEqual(win.state.phase, 1)
            win.exit_to_normal_mode()

            # BrushCutter 模式：左鍵拖曳會畫出筆畫而不平移
            win.on_radial_action("brush_cutter")
            brush = win.state.active_cutter
            disp.mousePressEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonPress,
                    QPointF(50, 50),
                    QPointF(150, 150),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            disp.mouseMoveEvent(
                _mouse_event(
                    QEvent.Type.MouseMove,
                    QPointF(110, 110),
                    QPointF(210, 210),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            disp.mouseReleaseEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(110, 110),
                    QPointF(210, 210),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                )
            )
            self.assertEqual(h_bar.value(), start_h)
            self.assertEqual(v_bar.value(), start_v)
            self.assertTrue(brush.has_strokes)
        finally:
            win.close()

    def test_right_drag_threshold_8px_pans_without_menu_or_undo(self):
        win = self._create_window_with_zoomed_image()
        try:
            disp = win.image_display
            h_bar = win.image_scroll_area.horizontalScrollBar()
            v_bar = win.image_scroll_area.verticalScrollBar()

            radial_calls = []
            win.radial_menu_requested = None
            disp.radial_menu_requested.connect(lambda pt: radial_calls.append(pt))

            # 1. Normal 模式：右鍵位移 < 8px (6px) -> 觸發環形選單、不平移
            start_h, start_v = h_bar.value(), v_bar.value()
            disp.mousePressEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonPress,
                    QPointF(100, 100),
                    QPointF(300, 300),
                    Qt.MouseButton.RightButton,
                    Qt.MouseButton.RightButton,
                )
            )
            disp.mouseMoveEvent(
                _mouse_event(
                    QEvent.Type.MouseMove,
                    QPointF(106, 100),
                    QPointF(306, 300),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.RightButton,
                )
            )
            disp.mouseReleaseEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(106, 100),
                    QPointF(306, 300),
                    Qt.MouseButton.RightButton,
                    Qt.MouseButton.NoButton,
                )
            )
            self.assertEqual(h_bar.value(), start_h)
            self.assertEqual(v_bar.value(), start_v)
            self.assertEqual(len(radial_calls), 1)
            win.radial_menu.close()

            # 2. Normal 模式：右鍵位移 >= 8px -> 1:1 平移且不重開環形選單
            radial_calls.clear()
            disp.mousePressEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonPress,
                    QPointF(100, 100),
                    QPointF(300, 300),
                    Qt.MouseButton.RightButton,
                    Qt.MouseButton.RightButton,
                )
            )
            disp.mouseMoveEvent(
                _mouse_event(
                    QEvent.Type.MouseMove,
                    QPointF(120, 115),
                    QPointF(320, 315),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.RightButton,
                )
            )
            self.assertEqual(disp.cursor().shape(), Qt.CursorShape.ClosedHandCursor)
            disp.mouseReleaseEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(120, 115),
                    QPointF(320, 315),
                    Qt.MouseButton.RightButton,
                    Qt.MouseButton.NoButton,
                )
            )
            self.assertEqual(h_bar.value(), start_h - 20)
            self.assertEqual(v_bar.value(), start_v - 15)
            self.assertEqual(len(radial_calls), 0)
            self.assertEqual(disp.cursor().shape(), Qt.CursorShape.ArrowCursor)

            # 3. BrushCutter 模式：先畫一筆，再右鍵拖曳 >= 8px 平移，既不退回筆畫也不離開工具
            win.on_radial_action("brush_cutter")
            brush = win.state.active_cutter
            brush.on_mouse_press(win._canvas_context, QPointF(50, 50))
            brush.on_mouse_release(win._canvas_context, QPointF(50, 50))
            self.assertEqual(len(brush._strokes), 1)

            cur_h, cur_v = h_bar.value(), v_bar.value()
            disp.mousePressEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonPress,
                    QPointF(100, 100),
                    QPointF(300, 300),
                    Qt.MouseButton.RightButton,
                    Qt.MouseButton.RightButton,
                )
            )
            disp.mouseMoveEvent(
                _mouse_event(
                    QEvent.Type.MouseMove,
                    QPointF(75, 80),
                    QPointF(275, 280),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.RightButton,
                )
            )
            disp.mouseReleaseEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(75, 80),
                    QPointF(275, 280),
                    Qt.MouseButton.RightButton,
                    Qt.MouseButton.NoButton,
                )
            )
            self.assertEqual(h_bar.value(), cur_h + 25)
            self.assertEqual(v_bar.value(), cur_v + 20)
            self.assertEqual(len(brush._strokes), 1)
            self.assertTrue(win.state.is_cutter_mode)

            # 4. BrushCutter 模式：右鍵 < 8px 點擊放開 -> 退回上一筆筆畫
            disp.mousePressEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonPress,
                    QPointF(100, 100),
                    QPointF(300, 300),
                    Qt.MouseButton.RightButton,
                    Qt.MouseButton.RightButton,
                )
            )
            disp.mouseReleaseEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(103, 102),
                    QPointF(303, 302),
                    Qt.MouseButton.RightButton,
                    Qt.MouseButton.NoButton,
                )
            )
            self.assertEqual(len(brush._strokes), 0)
        finally:
            win.close()

    def test_space_plus_left_drag_pan_across_modes_and_release_guards(self):
        win = self._create_window_with_zoomed_image()
        try:
            disp = win.image_display
            h_bar = win.image_scroll_area.horizontalScrollBar()
            v_bar = win.image_scroll_area.verticalScrollBar()

            # Ctrl+Space 不應啟動 Space 平移
            ctrl_space = QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier
            )
            QApplication.sendEvent(disp, ctrl_space)
            self.assertFalse(disp.is_space_pan_held)

            # 進入筆刷模式，按住 Space -> 游標變 OpenHandCursor 且隱藏 hover 預覽
            win.on_radial_action("brush_cutter")
            brush = win.state.active_cutter
            disp._hover_img_pos = QPoint(40, 40)

            space_down = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(disp, space_down)
            self.assertTrue(disp.is_space_pan_held)
            self.assertEqual(disp.cursor().shape(), Qt.CursorShape.OpenHandCursor)
            self.assertIsNone(win._canvas_context.hover_image_pos())

            # Space + 左鍵拖曳：立即 1:1 平移，不會畫出筆刷筆畫
            start_h, start_v = h_bar.value(), v_bar.value()
            disp.mousePressEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonPress,
                    QPointF(120, 120),
                    QPointF(320, 320),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            self.assertEqual(disp.cursor().shape(), Qt.CursorShape.ClosedHandCursor)
            disp.mouseMoveEvent(
                _mouse_event(
                    QEvent.Type.MouseMove,
                    QPointF(90, 100),
                    QPointF(290, 300),
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                )
            )
            self.assertEqual(h_bar.value(), start_h + 30)
            self.assertEqual(v_bar.value(), start_v + 20)
            self.assertFalse(brush.has_strokes)

            # 拖曳途中先放開 Space，再放開左鍵 -> 絕不誤落一筆
            space_up = QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(disp, space_up)
            self.assertFalse(disp.is_space_pan_held)
            disp.mouseReleaseEvent(
                _mouse_event(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(90, 100),
                    QPointF(290, 300),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                )
            )
            self.assertFalse(brush.has_strokes)

            # WindowDeactivate 必須清除 Space 按住狀態
            QApplication.sendEvent(disp, space_down)
            self.assertTrue(disp.is_space_pan_held)
            QApplication.sendEvent(win, QEvent(QEvent.Type.WindowDeactivate))
            self.assertFalse(disp.is_space_pan_held)
        finally:
            win.close()

    def test_origin_pan_speed_tiers(self):
        self.assertEqual(ImageDisplayLabel.compute_origin_pan_speed(0.0), 0.0)
        self.assertEqual(ImageDisplayLabel.compute_origin_pan_speed(20.0), 0.0)
        self.assertEqual(ImageDisplayLabel.compute_origin_pan_speed(20.1), 300.0)
        self.assertEqual(ImageDisplayLabel.compute_origin_pan_speed(75.0), 300.0)
        self.assertEqual(ImageDisplayLabel.compute_origin_pan_speed(150.0), 300.0)
        self.assertEqual(ImageDisplayLabel.compute_origin_pan_speed(150.1), 600.0)

    def test_middle_click_origin_pan_mode_scrolling_locking_and_exits(self):
        win = self._create_window_with_zoomed_image()
        try:
            disp = win.image_display
            scroll = win.image_scroll_area
            h_bar = scroll.horizontalScrollBar()
            v_bar = scroll.verticalScrollBar()

            # 進入方塊裁切調整期並開啟浮動控制列，測試完整狀態保留與鎖定
            win.on_radial_action("rect_cutter")
            rect = win.state.active_cutter
            rect.on_left_click(win._canvas_context, QPointF(28, 28), QPoint(20, 20))
            rect.on_left_click(win._canvas_context, QPointF(88, 88), QPoint(80, 80))
            win.set_cutter_control_mode(CUTTER_CONTROL_PANEL, persist=False)
            self.assertTrue(scroll.floating_panel.isVisible())
            self.assertTrue(win.shortcut_tab.isEnabled())

            # 改在筆刷模式下並先畫一筆草稿
            win.exit_to_normal_mode()
            win.on_radial_action("brush_cutter")
            brush = win.state.active_cutter
            brush.on_mouse_press(win._canvas_context, QPointF(40, 40))
            brush.on_mouse_release(win._canvas_context, QPointF(40, 40))
            self.assertEqual(len(brush._strokes), 1)
            self.assertTrue(scroll.floating_panel.isVisible())

            # 中鍵點擊進入平移模式
            vp_center = QPointF(scroll.viewport().width() // 2, scroll.viewport().height() // 2)
            g_center = scroll.viewport().mapToGlobal(vp_center.toPoint())
            QApplication.sendEvent(
                disp,
                _mouse_event(
                    QEvent.Type.MouseButtonPress,
                    disp.mapFromGlobal(g_center),
                    g_center,
                    Qt.MouseButton.MiddleButton,
                    Qt.MouseButton.MiddleButton,
                ),
            )
            QApplication.sendEvent(
                disp,
                _mouse_event(
                    QEvent.Type.MouseButtonRelease,
                    disp.mapFromGlobal(g_center),
                    g_center,
                    Qt.MouseButton.MiddleButton,
                    Qt.MouseButton.NoButton,
                ),
            )
            self.assertTrue(disp.is_pan_mode_active)
            self.assertTrue(scroll.pan_origin_overlay.isVisible())
            self.assertEqual(win.op_hint.lbl_badge.text(), t("hint.pan_mode.badge"))
            self.assertTrue(scroll.floating_panel.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
            self.assertFalse(win.shortcut_undo.isEnabled())
            self.assertFalse(win.shortcut_tab.isEnabled())
            self.assertIsNone(win._canvas_context.hover_image_pos())

            # 1. 原點區內 (d <= 20) 不移動
            start_h, start_v = h_bar.value(), v_bar.value()
            disp._on_pan_timer_tick(dt_sec=0.05, cursor_vp_pos=vp_center + QPointF(10, 10))
            self.assertEqual(h_bar.value(), start_h)
            self.assertEqual(v_bar.value(), start_v)

            # 2. 第 1 段低速 (300 px/s, d <= 150) 浮點累積器驗證：12.5ms * 4 次 = 0.05s -> +15px（每 tick +3.75px，無誤差累積）
            for _ in range(4):
                disp._on_pan_timer_tick(dt_sec=0.0125, cursor_vp_pos=vp_center + QPointF(40, 0))
            self.assertEqual(h_bar.value(), start_h + 15)
            self.assertEqual(v_bar.value(), start_v)

            # 3. 第 1 段低速合併原第二段距離 (d = 100 <= 150, 300 px/s) 向下移動：0.05s * 300 = +15px
            cur_v = v_bar.value()
            disp._on_pan_timer_tick(dt_sec=0.05, cursor_vp_pos=vp_center + QPointF(0, 100))
            self.assertEqual(v_bar.value(), cur_v + 15)

            # 4. 第 2 段高速 (600 px/s, d > 150) 向左移動：0.05s * 600 = -30px
            cur_h = h_bar.value()
            disp._on_pan_timer_tick(dt_sec=0.05, cursor_vp_pos=vp_center + QPointF(-200, 0))
            self.assertEqual(h_bar.value(), cur_h - 30)

            # 4. 平移模式中禁止滾輪縮放
            zoom_before = disp.zoom_progress
            wheel_ev = QWheelEvent(
                QPointF(100, 100),
                QPointF(g_center),
                QPoint(0, 0),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            QApplication.sendEvent(disp, wheel_ev)
            self.assertEqual(disp.zoom_progress, zoom_before)

            # 5. 左鍵點擊退出平移模式且吞掉點擊（不會多畫筆畫），浮動面板恢復互動
            QApplication.sendEvent(
                disp,
                _mouse_event(
                    QEvent.Type.MouseButtonPress,
                    QPointF(80, 80),
                    g_center,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                ),
            )
            QApplication.sendEvent(
                disp,
                _mouse_event(
                    QEvent.Type.MouseButtonRelease,
                    QPointF(80, 80),
                    g_center,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                ),
            )
            self.assertFalse(disp.is_pan_mode_active)
            self.assertFalse(scroll.pan_origin_overlay.isVisible())
            self.assertEqual(len(brush._strokes), 1)
            self.assertIs(win.state.active_cutter, brush)
            self.assertFalse(scroll.floating_panel.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
            self.assertTrue(win.shortcut_undo.isEnabled())

            # 6. 再以中鍵進入並以中鍵退出：驗證退出防抖期間滾輪縮放被忽略，防抖過後恢復正常
            disp.enter_middle_pan_mode(vp_center)
            self.assertTrue(disp.is_pan_mode_active)
            QApplication.sendEvent(
                disp,
                _mouse_event(
                    QEvent.Type.MouseButtonPress,
                    disp.mapFromGlobal(g_center),
                    g_center,
                    Qt.MouseButton.MiddleButton,
                    Qt.MouseButton.MiddleButton,
                ),
            )
            self.assertFalse(disp.is_pan_mode_active)
            disp.wheelEvent(wheel_ev)
            self.assertEqual(disp.zoom_progress, zoom_before)

            disp._wheel_block_until_ms = QDateTime.currentMSecsSinceEpoch() - (
                PAN_ORIGIN_EXIT_WHEEL_DEBOUNCE_MS + 10
            )
            disp.wheelEvent(wheel_ev)
            self.assertNotEqual(disp.zoom_progress, zoom_before)

            # 7. Esc 退出平移模式：不退回筆畫且不退出筆刷模式
            disp.enter_middle_pan_mode(vp_center)
            QApplication.sendEvent(
                disp,
                QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
            )
            self.assertFalse(disp.is_pan_mode_active)
            self.assertEqual(len(brush._strokes), 1)
            self.assertIs(win.state.active_cutter, brush)

            # 8. 右鍵點擊在別的元件（例如工具列）也退出平移模式，且不退回筆畫
            disp.enter_middle_pan_mode(vp_center)
            QApplication.sendEvent(
                win.op_hint,
                _mouse_event(
                    QEvent.Type.MouseButtonPress,
                    QPointF(5, 5),
                    win.op_hint.mapToGlobal(QPoint(5, 5)),
                    Qt.MouseButton.RightButton,
                    Qt.MouseButton.RightButton,
                ),
            )
            self.assertFalse(disp.is_pan_mode_active)
            self.assertEqual(len(brush._strokes), 1)
        finally:
            win.close()

    def test_radial_menu_tab_event_switches_page_without_focus_swallow(self):
        menu = RadialMenuWidget(cutters=create_default_cutter_registry().all_cutters())
        try:
            menu.show_at(QPoint(250, 250))
            self.assertEqual(menu.current_page, 0)
            if menu.page_count > 1:
                ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier)
                self.assertTrue(menu.event(ev))
                self.assertEqual(menu.current_page, 1)
        finally:
            menu.close()
            menu.deleteLater()
