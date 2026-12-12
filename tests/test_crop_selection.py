import os
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QKeySequence, QMouseEvent, QPixmap

from src.constants import (
    DEFAULT_EXPORT_FORMAT,
    DEFAULT_MASK_COLOR,
    DEFAULT_MASK_TRANSPARENT,
    DEFAULT_WIN_HEIGHT,
    DEFAULT_WIN_WIDTH,
    DEFAULT_WIN_X,
    DEFAULT_WIN_Y,
    EXPORT_FORMAT_PNG,
    LANG_ZH_TW,
    UI_MODE_STANDARD,
)
from src.editor_state import EditorState, ToolMode
from src.main_window import MainWindow
from tests.helpers import create_solid_image, ensure_qapp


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
        "ui_mode": UI_MODE_STANDARD,
        "suppress_low_res_prompt": True,
        "suppress_optional_dep_prompt": True,
        "language": LANG_ZH_TW,
    }
    base.update(overrides)
    return base


class TestCropSelectionFeatures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def _create_window(self, **settings_overrides):
        settings = _make_settings(**settings_overrides)
        with patch("src.main_window.SettingsManager.load_settings", return_value=settings), \
             patch("src.main_window.SettingsManager.save_settings"):
            win = MainWindow()
        win._has_checked_startup_resolution = True
        return win

    def test_editor_state_select_full_image_and_clear(self):
        state = EditorState()
        self.assertFalse(state.select_full_image(0, 100))
        self.assertFalse(state.select_full_image(100, 0))
        self.assertFalse(state.select_full_image(-10, 20))
        self.assertFalse(state.has_crop_selection)

        state.saved_crop_before_reselect = (QPoint(1, 2), QPoint(3, 4))
        state.hovering_yellow_edge = True
        self.assertTrue(state.select_full_image(120, 80))
        self.assertTrue(state.has_crop_selection)
        self.assertEqual(state.crop_topleft, QPoint(0, 0))
        self.assertEqual(state.crop_bottomright, QPoint(119, 79))
        self.assertIsNone(state.saved_crop_before_reselect)
        self.assertFalse(state.hovering_yellow_edge)

        state.saved_crop_before_reselect = (QPoint(5, 5), QPoint(10, 10))
        state.clear_crop_selection()
        self.assertFalse(state.has_crop_selection)
        self.assertIsNone(state.saved_crop_before_reselect)

    def test_default_full_selection_on_load_switch_and_export(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_dir = os.path.join(tmpdir, "src")
            export_dir = os.path.join(tmpdir, "out")
            os.makedirs(src_dir, exist_ok=True)
            os.makedirs(export_dir, exist_ok=True)

            img1_path = os.path.join(src_dir, "01.png")
            img2_path = os.path.join(src_dir, "02.png")
            self.assertTrue(create_solid_image(120, 80, "#ff0000").save(img1_path, "PNG"))
            self.assertTrue(create_solid_image(200, 150, "#00ff00").save(img2_path, "PNG"))

            win = self._create_window(export_format=EXPORT_FORMAT_PNG)
            try:
                win.resize(900, 650)
                win.show()
                self.app.processEvents()

                # 未載入圖片時不應有選取框也不應顯示導出按鈕
                self.assertFalse(win.state.has_crop_selection)
                self.assertFalse(win.btn_crop_export.isVisible())

                # 設定輸出資料夾並載入來源資料夾 -> 預設框選第 1 張整張圖片且顯示導出按鈕
                win.on_export_folder_changed(export_dir)
                win.load_folder(src_dir, show_empty_warning=False)
                self.assertEqual(win.selected_file_path, img1_path)
                self.assertTrue(win.state.has_crop_selection)
                self.assertEqual(win.state.crop_topleft, QPoint(0, 0))
                self.assertEqual(win.state.crop_bottomright, QPoint(119, 79))
                self.assertTrue(win.btn_crop_export.isVisible())

                # 直接點擊導出應輸出完整 120x80 圖片並清除選取框
                win.on_crop_export_clicked()
                exported = os.listdir(export_dir)
                self.assertEqual(len(exported), 1)
                exported_img = QImage(os.path.join(export_dir, exported[0]))
                self.assertEqual((exported_img.width(), exported_img.height()), (120, 80))
                self.assertEqual(exported_img.pixelColor(0, 0).name(), "#ff0000")
                self.assertEqual(exported_img.pixelColor(119, 79).name(), "#ff0000")
                self.assertFalse(win.state.has_crop_selection)
                self.assertFalse(win.btn_crop_export.isVisible())

                # 切換至第 2 張不同尺寸圖片 -> 自動預設框選 200x150 整張圖片
                win.select_source_image(1)
                self.assertEqual(win.selected_file_path, img2_path)
                self.assertTrue(win.state.has_crop_selection)
                self.assertEqual(win.state.crop_topleft, QPoint(0, 0))
                self.assertEqual(win.state.crop_bottomright, QPoint(199, 149))
                self.assertTrue(win.btn_crop_export.isVisible())

                # 設為空圖 / None 時應清除選取框與隱藏導出按鈕
                win.image_display.set_pixmap(None, sync_temp_image=False)
                self.assertFalse(win.state.has_crop_selection)
                self.assertFalse(win.btn_crop_export.isVisible())

                win.image_display.set_pixmap(QPixmap())
                self.assertFalse(win.state.has_crop_selection)
                self.assertFalse(win.btn_crop_export.isVisible())

                # 設為有效 QPixmap 時預設框選整張
                pm = QPixmap(64, 48)
                pm.fill(QColor("#123456"))
                win.image_display.set_pixmap(pm)
                self.assertTrue(win.state.has_crop_selection)
                self.assertEqual(win.state.crop_topleft, QPoint(0, 0))
                self.assertEqual(win.state.crop_bottomright, QPoint(63, 47))
                self.assertTrue(win.btn_crop_export.isVisible())
            finally:
                win.close()

    def test_ctrl_a_full_selection_in_normal_select_box_and_guards(self):
        with tempfile.TemporaryDirectory() as export_dir:
            win = self._create_window()
            try:
                win.resize(900, 650)
                win.show()
                win.on_export_folder_changed(export_dir)
                self.app.processEvents()

                self.assertEqual(win.shortcut_select_all.key(), QKeySequence("Ctrl+A"))

                # 1. 無圖片時 Ctrl+A 不應建立選取框
                self.assertFalse(win.select_all_crop_box())
                win.keyPressEvent(
                    QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
                )
                self.assertFalse(win.state.has_crop_selection)

                # 載入 160x100 圖片
                pm = QPixmap(160, 100)
                pm.fill(QColor("#224466"))
                win.image_display.set_pixmap(pm)
                self.assertTrue(win.state.has_crop_selection)

                # 2. Normal 模式無選取框時 -> shortcut_select_all 框選整張
                win._clear_crop_selection_and_sync()
                self.assertFalse(win.state.has_crop_selection)
                self.assertFalse(win.btn_crop_export.isVisible())
                win.shortcut_select_all.activated.emit()
                self.assertTrue(win.state.has_crop_selection)
                self.assertEqual(win.state.crop_topleft, QPoint(0, 0))
                self.assertEqual(win.state.crop_bottomright, QPoint(159, 99))
                self.assertTrue(win.btn_crop_export.isVisible())

                # 3. Normal 模式已有局部選取框時 -> keyPressEvent Ctrl+A 覆蓋為整張圖片
                win.state.crop_topleft = QPoint(10, 15)
                win.state.crop_bottomright = QPoint(80, 60)
                win.keyPressEvent(
                    QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
                )
                self.assertEqual(win.state.crop_topleft, QPoint(0, 0))
                self.assertEqual(win.state.crop_bottomright, QPoint(159, 99))

                # 4. SELECT_BOX Phase 0 -> Ctrl+A 直接框選整張並回到 NORMAL
                win.state.crop_topleft = QPoint(12, 12)
                win.state.crop_bottomright = QPoint(50, 50)
                win.enter_select_box_mode()
                self.assertEqual(win.state.mode, ToolMode.SELECT_BOX)
                self.assertEqual(win.state.phase, 0)
                self.assertIsNotNone(win.state.saved_crop_before_reselect)
                self.assertFalse(win.btn_settings.isEnabled())

                win.shortcut_select_all.activated.emit()
                self.assertEqual(win.state.mode, ToolMode.NORMAL)
                self.assertTrue(win.state.has_crop_selection)
                self.assertEqual(win.state.crop_topleft, QPoint(0, 0))
                self.assertEqual(win.state.crop_bottomright, QPoint(159, 99))
                self.assertIsNone(win.state.saved_crop_before_reselect)
                self.assertTrue(win.btn_settings.isEnabled())
                self.assertTrue(win.btn_crop_export.isVisible())

                # 5. SELECT_BOX Phase 1（已選第 1 角）-> Ctrl+A 直接框選整張並回到 NORMAL
                win.enter_select_box_mode()
                win.handle_tool_left_click(QPoint(25, 30))
                self.assertEqual(win.state.mode, ToolMode.SELECT_BOX)
                self.assertEqual(win.state.phase, 1)
                win.keyPressEvent(
                    QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
                )
                self.assertEqual(win.state.mode, ToolMode.NORMAL)
                self.assertEqual(win.state.crop_topleft, QPoint(0, 0))
                self.assertEqual(win.state.crop_bottomright, QPoint(159, 99))
                self.assertIsNone(win.state.saved_crop_before_reselect)

                # 6. CUTTER 模式（rect_cutter / brush_cutter）-> Ctrl+A 不影響裁切器也不改動黃框
                win.state.crop_topleft = QPoint(20, 20)
                win.state.crop_bottomright = QPoint(70, 70)
                for cutter_id in ("rect_cutter", "brush_cutter"):
                    win.on_radial_action(cutter_id)
                    self.assertTrue(win.state.is_cutter_mode)
                    self.assertFalse(win.select_all_crop_box())
                    win.keyPressEvent(
                        QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
                    )
                    self.assertTrue(win.state.is_cutter_mode)
                    self.assertEqual(win.state.active_cutter.cutter_id, cutter_id)
                    self.assertEqual(win.state.crop_topleft, QPoint(20, 20))
                    self.assertEqual(win.state.crop_bottomright, QPoint(70, 70))
                    win.exit_to_normal_mode()

                # 7. 中鍵原點平移模式 -> shortcut_select_all 停用且 select_all_crop_box 回傳 False
                win.state.crop_topleft = QPoint(20, 20)
                win.state.crop_bottomright = QPoint(70, 70)
                vp = win.image_scroll_area.viewport()
                self.assertTrue(
                    win.image_display.enter_middle_pan_mode(
                        QPointF(vp.width() / 2.0, vp.height() / 2.0)
                    )
                )
                self.assertFalse(win.shortcut_select_all.isEnabled())
                self.assertFalse(win.select_all_crop_box())
                self.assertEqual(win.state.crop_topleft, QPoint(20, 20))
                self.assertEqual(win.state.crop_bottomright, QPoint(70, 70))
                win.image_display.exit_middle_pan_mode(suppress_wheel_debounce=False)
                self.assertTrue(win.shortcut_select_all.isEnabled())
            finally:
                win.close()

    def _assert_outer_frame_render_and_hit_test(self, disp, img_w: int, img_h: int, disp_w: int, disp_h: int):
        render_pm = QPixmap(disp.size())
        render_pm.fill(QColor("#1e293b"))
        disp.render(render_pm)
        rendered = render_pm.toImage()

        # Widget 上影像實際佔用矩形：[8, 8 + disp_w - 1] x [8, 8 + disp_h - 1]
        img_left = 8
        img_top = 8
        img_right_in = 8 + disp_w - 1
        img_bottom_in = 8 + disp_h - 1

        # 圖片四個內緣角落像素應維持原圖顏色（不被黃框覆蓋）
        for ix, iy in (
            (img_left, img_top),
            (img_right_in, img_top),
            (img_left, img_bottom_in),
            (img_right_in, img_bottom_in),
        ):
            self.assertEqual(
                rendered.pixelColor(ix, iy).name(),
                "#ff0000",
                f"image edge pixel ({ix}, {iy}) was overwritten for {img_w}x{img_h} -> {disp_w}x{disp_h}",
            )

        # 圖片正外側 1px（8-2=6, 8+disp_w+1）應為黃框（#ffff00），更外側 5px（8-5=3, 8+disp_w+4）應為黑外框（#000000）
        mid_x = 8 + disp_w // 2
        mid_y = 8 + disp_h // 2
        yellow_samples = (
            (mid_x, 6),                 # 上緣黃線
            (mid_x, 8 + disp_h + 1),    # 下緣黃線
            (6, mid_y),                 # 左緣黃線
            (8 + disp_w + 1, mid_y),    # 右緣黃線
        )
        for sx, sy in yellow_samples:
            self.assertEqual(
                rendered.pixelColor(sx, sy).name(),
                "#ffff00",
                f"expected yellow outer edge at ({sx}, {sy}) for {img_w}x{img_h} -> {disp_w}x{disp_h}",
            )

        black_samples = (
            (mid_x, 3),                 # 上緣黑框
            (mid_x, 8 + disp_h + 4),    # 下緣黑框
            (3, mid_y),                 # 左緣黑框
            (8 + disp_w + 4, mid_y),    # 右緣黑框
        )
        for bx, by in black_samples:
            self.assertEqual(
                rendered.pixelColor(bx, by).name(),
                "#000000",
                f"expected black outer border at ({bx}, {by}) for {img_w}x{img_h} -> {disp_w}x{disp_h}",
            )

        # Hit-test 應可命中圖片外緣的 4 條邊與 4 個角，且影像內部不誤中
        self.assertEqual(disp._hit_test_crop_box(QPointF(8.0, 8.0)), 'tl')
        self.assertEqual(disp._hit_test_crop_box(QPointF(8.0 + disp_w, 8.0)), 'tr')
        self.assertEqual(disp._hit_test_crop_box(QPointF(8.0, 8.0 + disp_h)), 'bl')
        self.assertEqual(disp._hit_test_crop_box(QPointF(8.0 + disp_w, 8.0 + disp_h)), 'br')
        self.assertEqual(disp._hit_test_crop_box(QPointF(8.0 + disp_w / 2.0, 6.0)), 'top')
        self.assertEqual(disp._hit_test_crop_box(QPointF(8.0 + disp_w / 2.0, 8.0 + disp_h + 2.0)), 'bottom')
        self.assertEqual(disp._hit_test_crop_box(QPointF(6.0, 8.0 + disp_h / 2.0)), 'left')
        self.assertEqual(disp._hit_test_crop_box(QPointF(8.0 + disp_w + 2.0, 8.0 + disp_h / 2.0)), 'right')
        self.assertIsNone(disp._hit_test_crop_box(QPointF(8.0 + disp_w / 2.0, 8.0 + disp_h / 2.0)))

    def test_outer_edge_frame_rendering_hit_test_and_drag_resize(self):
        win = self._create_window()
        try:
            win.resize(900, 650)
            win.show()
            self.app.processEvents()

            disp = win.image_display
            scroll = win.image_scroll_area

            # 1) 1:1 比例 (100x100 -> 100x100)
            scroll.setFixedSize(116, 116)
            self.app.processEvents()
            pm_1 = QPixmap(100, 100)
            pm_1.fill(QColor("#ff0000"))
            disp.set_pixmap(pm_1)
            self.app.processEvents()
            self.assertEqual(disp._scaled_pixmap.size(), pm_1.size())
            self._assert_outer_frame_render_and_hit_test(disp, 100, 100, 100, 100)

            # 2) 放大比例 (40x40 -> 200x200, scale=5.0)
            scroll.setFixedSize(216, 216)
            self.app.processEvents()
            pm_zoom = QPixmap(40, 40)
            pm_zoom.fill(QColor("#ff0000"))
            disp.set_pixmap(pm_zoom)
            self.app.processEvents()
            self.assertEqual((disp._scaled_pixmap.width(), disp._scaled_pixmap.height()), (200, 200))
            self._assert_outer_frame_render_and_hit_test(disp, 40, 40, 200, 200)

            # 3) 縮小且非正方形 (200x100 -> 100x50, scale=0.5)
            scroll.setFixedSize(116, 116)
            self.app.processEvents()
            pm_down = QPixmap(200, 100)
            pm_down.fill(QColor("#ff0000"))
            disp.set_pixmap(pm_down)
            self.app.processEvents()
            self.assertEqual((disp._scaled_pixmap.width(), disp._scaled_pixmap.height()), (100, 50))
            self._assert_outer_frame_render_and_hit_test(disp, 200, 100, 100, 50)

            # 4) 從外緣拖曳右邊線往內縮放 (100x100 @ 1:1)
            scroll.setFixedSize(116, 116)
            self.app.processEvents()
            disp.set_pixmap(pm_1)
            self.app.processEvents()
            right_edge_pos = QPointF(108.0 + 1.0, 58.0)  # 外緣處（原為 108.0）
            disp.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    right_edge_pos,
                    right_edge_pos,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertEqual(disp._resizing_crop_handle, 'right')
            drag_pos = QPointF(8.0 + 60.0, 58.0)
            disp.mouseMoveEvent(
                QMouseEvent(
                    QEvent.Type.MouseMove,
                    drag_pos,
                    drag_pos,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            disp.mouseReleaseEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonRelease,
                    drag_pos,
                    drag_pos,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertIsNone(disp._resizing_crop_handle)
            self.assertEqual(win.state.crop_topleft, QPoint(0, 0))
            self.assertEqual(win.state.crop_bottomright, QPoint(60, 99))
        finally:
            win.close()


if __name__ == "__main__":
    unittest.main()
