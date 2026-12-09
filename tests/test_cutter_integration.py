import os
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QMouseEvent, QPixmap

from src.constants import (
    DEFAULT_WIN_HEIGHT,
    DEFAULT_WIN_WIDTH,
    DEFAULT_WIN_X,
    DEFAULT_WIN_Y,
    EXPORT_FORMAT_ORIGINAL,
    EXPORT_FORMAT_PNG,
    MAX_MASKS,
)
from src.cutters import OneCutMaskItem, PolygonMaskItem, RectMaskItem, create_default_cutter_registry
from src.editor_state import EditorState, ToolMode
from src.exporter import export_cropped_image
from src.main_window import MainWindow
from src.widgets.radial_menu import RadialMenuWidget
from tests.helpers import ensure_qapp
from tests.test_cutter_interface import DummyCircleCutter


class TestCutterIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_qapp()

    def test_editor_state_mask_limit_style_snapshot_and_undo(self):
        state = EditorState()
        state.set_mask_style("#112233", False)

        # 第一筆為實色 #112233
        self.assertTrue(state.add_mask(RectMaskItem(rect=(0, 0, 10, 10))))

        # 變更底色設定不影響已套用的影像遮罩
        state.set_mask_style("#445566", True)
        self.assertTrue(state.add_mask(RectMaskItem(rect=(10, 10, 10, 10))))
        self.assertEqual(state.applied_masks[0].color, "#112233")
        self.assertFalse(state.applied_masks[0].transparent)
        self.assertEqual(state.applied_masks[1].color, "#445566")
        self.assertTrue(state.applied_masks[1].transparent)

        # 填滿至 MAX_MASKS 上限
        while state.can_add_mask:
            self.assertTrue(state.add_mask(RectMaskItem(rect=(0, 0, 5, 5))))
        self.assertEqual(len(state.applied_masks), MAX_MASKS)
        self.assertFalse(state.add_mask(RectMaskItem(rect=(0, 0, 5, 5))))

        # 僅 Normal 模式允許 undo_last_mask
        state.enter_cutter(create_default_cutter_registry().get("rect_cutter"))
        self.assertEqual(state.mode, ToolMode.CUTTER)
        self.assertTrue(state.is_cutter_mode)
        self.assertFalse(state.undo_last_mask())
        state.exit_to_normal()
        self.assertTrue(state.undo_last_mask())
        self.assertEqual(len(state.applied_masks), MAX_MASKS - 1)

        state.clear_all_masks()
        self.assertEqual(len(state.applied_masks), 0)

    def test_exporter_mixed_mask_items_png_and_jpg(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_path = os.path.join(tmpdir, "source.png")
            export_dir = os.path.join(tmpdir, "out")
            os.makedirs(export_dir, exist_ok=True)

            src_img = QImage(60, 60, QImage.Format.Format_ARGB32_Premultiplied)
            src_img.fill(QColor("#ff0000"))
            self.assertTrue(src_img.save(src_path, "PNG"))

            masks = [
                RectMaskItem(rect=(5, 5, 10, 10), transparent=True, color="#ffffff"),
                PolygonMaskItem(points=((35, 35), (50, 35), (50, 50), (35, 50)), invert=False, transparent=False, color="#00ff00"),
                OneCutMaskItem(line=(0.0, -10.0, 550.0), side=-1.0, transparent=False, color="#0000ff"),  # y > 55
            ]

            # 1. PNG 輸出：應保留透明遮罩 Alpha=0 與實色遮罩
            out_png, thumb = export_cropped_image(
                source_path=src_path,
                p1=QPoint(0, 0),
                p2=QPoint(59, 59),
                applied_masks=masks,
                export_folder=export_dir,
                export_format=EXPORT_FORMAT_PNG,
            )
            self.assertFalse(thumb.isNull())
            loaded_png = QImage(out_png)
            self.assertEqual(loaded_png.pixelColor(8, 8).alpha(), 0)
            self.assertEqual(loaded_png.pixelColor(40, 40).name(), "#00ff00")
            self.assertEqual(loaded_png.pixelColor(10, 58).name(), "#0000ff")

            # 2. JPEG 照原格式輸出：透明區應合成 fallback_bg_color
            jpg_src = os.path.join(tmpdir, "source_photo.jpg")
            self.assertTrue(src_img.save(jpg_src, "JPEG", 100))
            out_jpg, _ = export_cropped_image(
                source_path=jpg_src,
                p1=QPoint(0, 0),
                p2=QPoint(59, 59),
                applied_masks=[RectMaskItem(rect=(5, 5, 15, 15), transparent=True, color="#ffffff")],
                export_folder=export_dir,
                export_format=EXPORT_FORMAT_ORIGINAL,
                fallback_bg_color="#123456",
            )
            loaded_jpg = QImage(out_jpg)
            c = loaded_jpg.pixelColor(12, 12)
            self.assertGreater(c.blue(), c.red() + 20)

    def test_radial_menu_dynamic_sectors_and_hit_test(self):
        # 預設 3 種裁切器 -> 5 格各 72°
        menu = RadialMenuWidget()
        self.assertEqual(len(menu.sectors), 5)
        self.assertEqual(
            [s['id'] for s in menu.sectors],
            ['select_box', 'one_cut', 'polygon_cutter', 'rect_cutter', 'undo'],
        )
        cx = menu.width() / 2.0
        cy = menu.height() / 2.0
        self.assertEqual(menu._hit_test(QPointF(cx, cy - 55)), 'select_box')
        self.assertEqual(menu._hit_test(QPointF(cx, cy)), 'center')
        self.assertIsNone(menu._hit_test(QPointF(cx, cy - 100)))

        # 動態加入第 4 種假裁切器 -> 6 格各 60°
        registry = create_default_cutter_registry()
        registry.register(DummyCircleCutter())
        menu.set_cutters(registry.all_cutters())
        self.assertEqual(len(menu.sectors), 6)
        self.assertAlmostEqual(menu.sectors[0]['span_deg'], 60.0)
        self.assertIn('dummy_circle', [s['id'] for s in menu.sectors])

        pm = QPixmap(menu.size())
        pm.fill(Qt.GlobalColor.transparent)
        menu.render(pm)

    def test_image_display_and_main_window_offscreen_smoke(self):
        dummy_settings = {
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
        }
        with patch("src.main_window.SettingsManager.load_settings", return_value=dummy_settings), \
             patch("src.main_window.SettingsManager.save_settings"):
            win = MainWindow()
            try:
                pm = QPixmap(120, 120)
                pm.fill(QColor("#ff0000"))
                win.image_display.set_pixmap(pm)
                win.image_display.resize(136, 136)

                # 透過 on_radial_action 進入方塊裁切器並點擊兩角
                win.on_radial_action("rect_cutter")
                self.assertEqual(win.state.mode, ToolMode.CUTTER)
                self.assertEqual(win.state.active_cutter.cutter_id, "rect_cutter")

                cutter = win.state.active_cutter
                cutter.on_left_click(win._canvas_context, QPointF(18, 18), QPoint(10, 10))
                cutter.on_left_click(win._canvas_context, QPointF(58, 58), QPoint(50, 50))
                self.assertEqual(cutter.phase, 2)

                # Offscreen 繪製不報錯
                render_pm = QPixmap(win.image_display.size())
                win.image_display.render(render_pm)

                # 根據裁切器生成遮罩並套用，應自動回到 Normal 並新增至 applied_masks
                cutter.apply_cut(win._canvas_context)
                self.assertTrue(win.state.is_normal)
                self.assertEqual(len(win.state.applied_masks), 1)
                self.assertIsInstance(win.state.applied_masks[0], RectMaskItem)

                # 驗證離屏快取在套用與復原前後皆可正確重新繪製
                win.image_display.render(render_pm)
                win.undo_last_mask()
                self.assertEqual(len(win.state.applied_masks), 0)
                win.image_display.render(render_pm)

                # 驗證浮動按鈕多次更新位置後點擊僅觸發一次（不重複 connect）
                click_count = [0]
                win.image_scroll_area.show_floating_action(
                    "✓ 套用", QPoint(10, 10), QPoint(80, 80), lambda: click_count.__setitem__(0, click_count[0] + 1)
                )
                win.image_scroll_area.show_floating_action(
                    "✓ 套用", QPoint(12, 12), QPoint(85, 85), lambda: click_count.__setitem__(0, click_count[0] + 1)
                )
                win.image_scroll_area.btn_floating_action.click()
                self.assertEqual(click_count[0], 1)
                win.image_scroll_area.hide_floating_action()

                # 驗證實際滑鼠事件分派至 PolygonCutter + Enter 閉合 + back_or_cancel
                win.on_radial_action("polygon_cutter")
                for pt in (QPointF(18, 18), QPointF(68, 18), QPointF(48, 68)):
                    press = QMouseEvent(
                        QEvent.Type.MouseButtonPress, pt, pt, Qt.MouseButton.LeftButton,
                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                    )
                    release = QMouseEvent(
                        QEvent.Type.MouseButtonRelease, pt, pt, Qt.MouseButton.LeftButton,
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                    )
                    win.image_display.mousePressEvent(press)
                    win.image_display.mouseReleaseEvent(release)

                enter_ev = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
                win.keyPressEvent(enter_ev)  # 閉合進入 Phase 1
                self.assertEqual(win.state.active_cutter.phase, 1)
                win.handle_back_or_cancel()  # 退回 Phase 0
                self.assertEqual(win.state.active_cutter.phase, 0)
                win.exit_to_normal_mode()

                # 驗證 SELECT_BOX 仍可在主程式正常設定黃框
                win.on_radial_action("select_box")
                win.handle_tool_left_click(QPoint(5, 5))
                win.handle_tool_left_click(QPoint(55, 55))
                self.assertTrue(win.state.is_normal)
                self.assertTrue(win.state.has_crop_selection)
                self.assertEqual(win.state.crop_topleft, QPoint(5, 5))
                self.assertEqual(win.state.crop_bottomright, QPoint(55, 55))
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
