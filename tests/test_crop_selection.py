import os
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QKeySequence, QMouseEvent, QPixmap

from src.constants import (
    CROP_BORDER_DASH_PATTERN,
    CROP_BORDER_MARCH_STEP,
    CROP_BORDER_WIDTH,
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

    def setUp(self):
        super().setUp()
        save_patcher = patch("src.main_window.SettingsManager.save_settings")
        save_patcher.start()
        self.addCleanup(save_patcher.stop)

    def _create_window(self, **settings_overrides):
        settings = _make_settings(**settings_overrides)
        with patch("src.main_window.SettingsManager.load_settings", return_value=settings):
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

        # 圖片四個內緣角落與邊線中點像素應維持原圖顏色（0px 侵蝕）
        mid_x = 8 + disp_w // 2
        mid_y = 8 + disp_h // 2
        for ix, iy in (
            (img_left, img_top),
            (img_right_in, img_top),
            (img_left, img_bottom_in),
            (img_right_in, img_bottom_in),
            (mid_x, img_top),
            (mid_x, img_bottom_in),
            (img_left, mid_y),
            (img_right_in, mid_y),
        ):
            self.assertEqual(
                rendered.pixelColor(ix, iy).name(),
                "#ff0000",
                f"image edge pixel ({ix}, {iy}) was overwritten for {img_w}x{img_h} -> {disp_w}x{disp_h}",
            )

        # 圖片正外側 CROP_BORDER_WIDTH (4px) 區域應僅由黃 (#ffff00) 與黑 (#000000) 組成，且貼邊 1px 處兩色皆出現
        bw = CROP_BORDER_WIDTH
        allowed_border_colors = {"#000000", "#ffff00"}
        top_adj_colors = {rendered.pixelColor(x, 8 - 1).name() for x in range(8, 8 + disp_w)}
        bottom_adj_colors = {rendered.pixelColor(x, 8 + disp_h).name() for x in range(8, 8 + disp_w)}
        left_adj_colors = {rendered.pixelColor(8 - 1, y).name() for y in range(8, 8 + disp_h)}
        right_adj_colors = {rendered.pixelColor(8 + disp_w, y).name() for y in range(8, 8 + disp_h)}

        for label, color_set in (
            ("top", top_adj_colors),
            ("bottom", bottom_adj_colors),
            ("left", left_adj_colors),
            ("right", right_adj_colors),
        ):
            self.assertEqual(
                color_set,
                allowed_border_colors,
                f"expected alternating black/yellow on 1px-adjacent {label} edge for {img_w}x{img_h} -> {disp_w}x{disp_h}",
            )

        # 驗證 4px 框線完整寬度內無雜色、且 4px 外側立即恢復背景色 (#1e293b)
        for offset in range(1, bw + 1):
            self.assertIn(rendered.pixelColor(mid_x, 8 - offset).name(), allowed_border_colors)
            self.assertIn(rendered.pixelColor(mid_x, 8 + disp_h - 1 + offset).name(), allowed_border_colors)
            self.assertIn(rendered.pixelColor(8 - offset, mid_y).name(), allowed_border_colors)
            self.assertIn(rendered.pixelColor(8 + disp_w - 1 + offset, mid_y).name(), allowed_border_colors)

        outside_bg = rendered.pixelColor(0, 0).name()
        self.assertNotIn(outside_bg, allowed_border_colors)
        outside_samples = (
            (mid_x, 8 - bw - 1),
            (mid_x, 8 + disp_h + bw),
            (8 - bw - 1, mid_y),
            (8 + disp_w + bw, mid_y),
        )
        for ox, oy in outside_samples:
            self.assertEqual(
                rendered.pixelColor(ox, oy).name(),
                outside_bg,
                f"expected clean background outside {bw}px border at ({ox}, {oy}) for {img_w}x{img_h} -> {disp_w}x{disp_h}",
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
            self.assertIsNone(disp._scaled_pixmap)
            self.assertEqual(disp.display_size, pm_1.size())
            self._assert_outer_frame_render_and_hit_test(disp, 100, 100, 100, 100)

            # 2) 放大比例 (40x40 -> 160x160, 受最大 400% 上限限制)
            scroll.setFixedSize(216, 216)
            self.app.processEvents()
            pm_zoom = QPixmap(40, 40)
            pm_zoom.fill(QColor("#ff0000"))
            disp.set_pixmap(pm_zoom)
            self.app.processEvents()
            self.assertIsNone(disp._scaled_pixmap)
            self.assertEqual((disp.display_size.width(), disp.display_size.height()), (160, 160))
            self._assert_outer_frame_render_and_hit_test(disp, 40, 40, 160, 160)

            # 3) 縮小且非正方形 (200x100 -> 100x50, scale=0.5)
            scroll.setFixedSize(116, 116)
            self.app.processEvents()
            pm_down = QPixmap(200, 100)
            pm_down.fill(QColor("#ff0000"))
            disp.set_pixmap(pm_down)
            self.app.processEvents()
            self.assertEqual((disp.display_size.width(), disp.display_size.height()), (100, 50))
            self.assertIsNotNone(disp._scaled_pixmap)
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

    def test_crop_border_1px_accuracy_and_marching_alternation(self):
        win = self._create_window()
        try:
            win.resize(900, 650)
            win.show()
            self.app.processEvents()

            disp = win.image_display
            scroll = win.image_scroll_area
            scroll.setFixedSize(116, 116)
            self.app.processEvents()

            half_period_ticks = int((sum(CROP_BORDER_DASH_PATTERN) / 2.0) / CROP_BORDER_MARCH_STEP)

            for bg_hex in ("#ffff00", "#000000"):
                pm = QPixmap(100, 100)
                pm.fill(QColor(bg_hex))
                disp.set_pixmap(pm)
                win.state.crop_topleft = QPoint(10, 10)
                win.state.crop_bottomright = QPoint(79, 59)
                self.app.processEvents()

                # 模擬懸停在選取框邊線以允許推進流動動畫
                disp._is_hovering_yellow_edge = True
                disp.sync_crop_march_state()

                render_0 = QPixmap(disp.size())
                render_0.fill(QColor("#1e293b"))
                disp.render(render_0)
                img_0 = render_0.toImage()

                for _ in range(half_period_ticks):
                    disp._on_crop_march_tick()

                render_1 = QPixmap(disp.size())
                render_1.fill(QColor("#1e293b"))
                disp.render(render_1)
                img_1 = render_1.toImage()

                # 框內區域 (18..87, 18..67) 四條內緣像素在兩階段都維持原圖色（0px 侵蝕）
                for x in range(18, 88):
                    self.assertEqual(img_0.pixelColor(x, 18).name(), bg_hex)
                    self.assertEqual(img_0.pixelColor(x, 67).name(), bg_hex)
                    self.assertEqual(img_1.pixelColor(x, 18).name(), bg_hex)
                    self.assertEqual(img_1.pixelColor(x, 67).name(), bg_hex)
                for y in range(18, 68):
                    self.assertEqual(img_0.pixelColor(18, y).name(), bg_hex)
                    self.assertEqual(img_0.pixelColor(87, y).name(), bg_hex)
                    self.assertEqual(img_1.pixelColor(18, y).name(), bg_hex)
                    self.assertEqual(img_1.pixelColor(87, y).name(), bg_hex)

                # 貼邊正外側 1px 在半週期後應完全黑黃互換
                for x in range(18, 88):
                    for py in (17, 68):
                        c0 = img_0.pixelColor(x, py).name()
                        c1 = img_1.pixelColor(x, py).name()
                        self.assertIn(c0, ("#000000", "#ffff00"))
                        self.assertEqual(c1, "#ffff00" if c0 == "#000000" else "#000000")
                for y in range(18, 68):
                    for px in (17, 88):
                        c0 = img_0.pixelColor(px, y).name()
                        c1 = img_1.pixelColor(px, y).name()
                        self.assertIn(c0, ("#000000", "#ffff00"))
                        self.assertEqual(c1, "#ffff00" if c0 == "#000000" else "#000000")
        finally:
            win.close()

    def test_crop_border_strategy_a_marching_triggers(self):
        win = self._create_window()
        try:
            win.resize(900, 650)
            win.show()
            self.app.processEvents()

            disp = win.image_display
            scroll = win.image_scroll_area
            scroll.setFixedSize(116, 116)
            self.app.processEvents()

            pm = QPixmap(100, 100)
            pm.fill(QColor("#ffff00"))
            disp.set_pixmap(pm)
            self.app.processEvents()

            # 1. 載入後平時靜止
            self.assertFalse(disp.is_crop_march_active)

            # 2. 滑鼠懸停在框線 -> 啟動流動；移開 -> 停止流動
            top_edge = QPointF(58.0, 7.0)
            disp.mouseMoveEvent(
                QMouseEvent(
                    QEvent.Type.MouseMove,
                    top_edge,
                    top_edge,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertTrue(disp.is_crop_march_active)

            inside = QPointF(58.0, 58.0)
            disp.mouseMoveEvent(
                QMouseEvent(
                    QEvent.Type.MouseMove,
                    inside,
                    inside,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertFalse(disp.is_crop_march_active)

            # 3. 拖曳微調 -> 拖曳中流動、放開後進入短暫延續檢視、移開游標仍維持流動、超時後停止
            right_edge = QPointF(109.0, 58.0)
            disp.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    right_edge,
                    right_edge,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertTrue(disp.is_crop_march_active)

            drag_pt = QPointF(78.0, 58.0)
            disp.mouseMoveEvent(
                QMouseEvent(
                    QEvent.Type.MouseMove,
                    drag_pt,
                    drag_pt,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertTrue(disp.is_crop_march_active)

            disp.mouseReleaseEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonRelease,
                    drag_pt,
                    drag_pt,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertTrue(disp.is_crop_march_active)
            self.assertTrue(disp._crop_march_hold_timer.isActive())

            far_inside = QPointF(30.0, 30.0)
            disp.mouseMoveEvent(
                QMouseEvent(
                    QEvent.Type.MouseMove,
                    far_inside,
                    far_inside,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertTrue(disp.is_crop_march_active)

            disp._on_crop_march_hold_timeout()
            self.assertFalse(disp.is_crop_march_active)

            # 4. SELECT_BOX 第 1 角後預覽第 2 角時流動，選完第 2 角後進入延續檢視
            win.enter_select_box_mode()
            disp._hover_img_pos = None
            self.assertFalse(disp.is_crop_march_active)
            win.handle_tool_left_click(QPoint(10, 10))
            self.assertFalse(disp.is_crop_march_active)

            preview_pt = QPointF(68.0, 68.0)
            disp.mouseMoveEvent(
                QMouseEvent(
                    QEvent.Type.MouseMove,
                    preview_pt,
                    preview_pt,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                )
            )
            self.assertTrue(disp.is_crop_march_active)

            win.handle_tool_left_click(QPoint(60, 60))
            self.assertEqual(win.state.mode, ToolMode.NORMAL)
            self.assertTrue(disp.is_crop_march_active)
            self.assertTrue(disp._crop_march_hold_timer.isActive())

            # 5. 進入裁切器模式、清除框選、清空底圖皆應立即停止流動
            win.on_radial_action("rect_cutter")
            self.assertFalse(disp.is_crop_march_active)
            self.assertFalse(disp._crop_march_hold_timer.isActive())
            win.exit_to_normal_mode()

            disp.start_crop_march_hold()
            self.assertTrue(disp.is_crop_march_active)
            win._clear_crop_selection_and_sync()
            self.assertFalse(disp.is_crop_march_active)
            self.assertFalse(disp._crop_march_hold_timer.isActive())

            win.select_all_crop_box()
            disp.start_crop_march_hold()
            self.assertTrue(disp.is_crop_march_active)
            disp.set_pixmap(None)
            self.assertFalse(disp.is_crop_march_active)
            self.assertFalse(disp._crop_march_hold_timer.isActive())
        finally:
            win.close()


if __name__ == "__main__":
    unittest.main()
