import json
import math
import os
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QKeySequence, QMouseEvent, QPixmap

from src.constants import (
    CUTTER_CONTROL_CURSOR,
    CUTTER_CONTROL_PANEL,
    DEFAULT_CUTTER_CONTROL_MODE,
    DEFAULT_WIN_HEIGHT,
    DEFAULT_WIN_WIDTH,
    DEFAULT_WIN_X,
    DEFAULT_WIN_Y,
    EXPORT_FORMAT_ORIGINAL,
    EXPORT_FORMAT_PNG,
    MAX_MASKS,
)
from src.settings_manager import SettingsManager
from src.i18n import t
from src.cutters import (
    ArcMaskItem,
    BrushMaskItem,
    BrushStroke,
    EllipseMaskItem,
    OneCutMaskItem,
    PolygonMaskItem,
    RectMaskItem,
    RegionMaskItem,
    create_default_cutter_registry,
)
from src.editor_state import EditorState, ToolMode
from src.exporter import export_cropped_image
from src.main_window import MainWindow
from src.widgets.radial_menu import RadialMenuWidget
from tests.helpers import create_solid_image, ensure_qapp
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
        self.assertEqual(state.applied_masks[0].color, "#ff112233")
        self.assertFalse(state.applied_masks[0].transparent)
        self.assertEqual(state.applied_masks[1].color, "#00445566")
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
                ArcMaskItem(p1=(18.0, 10.0), p2=(38.0, 10.0), arc1_ratio=(0.5, 0.5), transparent=True, color="#ffffff"),
                BrushMaskItem(
                    strokes=(BrushStroke(points=((5, 35), (15, 35)), size=6, shape="round"),),
                    image_size=(60, 60),
                    transparent=True,
                    color="#ffffff",
                ),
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
            self.assertEqual(loaded_png.pixelColor(28, 15).alpha(), 0)  # ArcMaskItem 弓型內部透明
            self.assertEqual(loaded_png.pixelColor(10, 35).alpha(), 0)  # BrushMaskItem 筆刷區域透明
            self.assertEqual(loaded_png.pixelColor(28, 5).name(), "#ff0000")  # 弦線上方不受影響
            self.assertEqual(loaded_png.pixelColor(40, 40).name(), "#00ff00")
            self.assertEqual(loaded_png.pixelColor(10, 58).name(), "#0000ff")

            # 2. JPEG 照原格式輸出：透明區（含 ArcMaskItem 與 BrushMaskItem）應合成 fallback_bg_color
            jpg_src = os.path.join(tmpdir, "source_photo.jpg")
            self.assertTrue(src_img.save(jpg_src, "JPEG", 100))
            out_jpg, _ = export_cropped_image(
                source_path=jpg_src,
                p1=QPoint(0, 0),
                p2=QPoint(59, 59),
                applied_masks=[
                    RectMaskItem(rect=(5, 5, 15, 15), transparent=True, color="#ffffff"),
                    ArcMaskItem(p1=(25.0, 20.0), p2=(55.0, 20.0), arc1_ratio=(0.5, 0.5), transparent=True),
                    BrushMaskItem(
                        strokes=(BrushStroke(points=((10, 45), (20, 45)), size=6, shape="square"),),
                        image_size=(60, 60),
                        transparent=True,
                    ),
                ],
                export_folder=export_dir,
                export_format=EXPORT_FORMAT_ORIGINAL,
                fallback_bg_color="#123456",
            )
            loaded_jpg = QImage(out_jpg)
            c = loaded_jpg.pixelColor(12, 12)
            self.assertGreater(c.blue(), c.red() + 20)
            c_arc = loaded_jpg.pixelColor(40, 28)
            self.assertGreater(c_arc.blue(), c_arc.red() + 20)
            c_brush = loaded_jpg.pixelColor(15, 45)
            self.assertGreater(c_brush.blue(), c_brush.red() + 20)

    def test_radial_menu_dynamic_sectors_and_hit_test(self):
        # 預設 8 種裁切器：內圈固定 3 鍵（120°）+ 外圈固定 8 格（45°，7 工具填滿第 1 頁 + magnetic_lasso 排入第 2 頁）
        menu = RadialMenuWidget()
        self.assertFalse(menu.is_toolbar_mode)
        self.assertEqual(menu.width(), 240)
        self.assertEqual(menu.height(), 240)
        self.assertEqual(len(menu.inner_sectors), 3)
        self.assertEqual(len(menu.outer_sectors), 8)
        self.assertEqual(len(menu.sectors), 11)
        self.assertEqual(menu.page_count, 2)
        self.assertEqual(menu.current_page, 0)

        self.assertEqual([s['id'] for s in menu.inner_sectors], ['select_box', 'undo', 'redo'])
        self.assertAlmostEqual(menu.inner_sectors[0]['mid_deg'], 90.0)
        self.assertAlmostEqual(menu.inner_sectors[1]['mid_deg'], 210.0)
        self.assertAlmostEqual(menu.inner_sectors[2]['mid_deg'], 330.0)
        self.assertAlmostEqual(menu.inner_sectors[0]['span_deg'], 120.0)

        self.assertEqual(
            [s['id'] for s in menu.outer_sectors],
            [
                'magic_wand',
                'one_cut',
                'polygon_cutter',
                'rect_cutter',
                'ellipse_cutter',
                'arc_cutter',
                'brush_cutter',
                'next_page',
            ],
        )
        self.assertAlmostEqual(menu.outer_sectors[0]['span_deg'], 45.0)
        self.assertAlmostEqual(menu.outer_sectors[0]['mid_deg'], 157.5)
        self.assertAlmostEqual(menu.outer_sectors[7]['mid_deg'], 202.5)
        self.assertFalse(menu._is_disabled_target('next_page'))

        # 僅傳入 7 個裁切器時為單頁，next_page 應為停用狀態
        menu_seven = RadialMenuWidget(cutters=create_default_cutter_registry().all_cutters()[:7])
        self.assertEqual(menu_seven.page_count, 1)
        self.assertTrue(menu_seven._is_disabled_target('next_page'))

        cx = menu.width() / 2.0
        cy = menu.height() / 2.0
        pt_at = lambda deg, r: QPointF(cx + r * math.cos(math.radians(deg)), cy - r * math.sin(math.radians(deg)))

        # 中心圓、內圈、間隙中線兩側、外圈與外部邊界命中測試
        self.assertEqual(menu._hit_test(QPointF(cx, cy)), 'center')
        self.assertEqual(menu._hit_test(pt_at(90.0, 40.0)), 'select_box')
        self.assertEqual(menu._hit_test(pt_at(210.0, 40.0)), 'undo')
        self.assertEqual(menu._hit_test(pt_at(330.0, 40.0)), 'redo')
        self.assertEqual(menu._hit_test(pt_at(90.0, 61.5)), 'select_box')
        self.assertEqual(menu._hit_test(pt_at(112.5, 62.5)), 'one_cut')
        self.assertEqual(menu._hit_test(pt_at(157.5, 87.0)), 'magic_wand')
        self.assertEqual(menu._hit_test(pt_at(112.5, 87.0)), 'one_cut')
        self.assertEqual(menu._hit_test(pt_at(67.5, 87.0)), 'polygon_cutter')
        self.assertEqual(menu._hit_test(pt_at(22.5, 87.0)), 'rect_cutter')
        self.assertEqual(menu._hit_test(pt_at(337.5, 87.0)), 'ellipse_cutter')
        self.assertEqual(menu._hit_test(pt_at(292.5, 87.0)), 'arc_cutter')
        self.assertEqual(menu._hit_test(pt_at(247.5, 87.0)), 'brush_cutter')
        self.assertEqual(menu._hit_test(pt_at(202.5, 87.0)), 'next_page')
        self.assertIsNone(menu._hit_test(QPointF(cx, cy - 115.0)))

        # 空位測試：傳入 6 個裁切器時第 7 格為空位，hover 不啟動 Tooltip 且保持箭頭游標
        menu_six = RadialMenuWidget(cutters=create_default_cutter_registry().all_cutters()[:6])
        self.assertTrue(menu_six._is_empty_target('__empty_6'))
        self.assertTrue(menu_six._is_disabled_target('__empty_6'))
        with patch("src.widgets.radial_menu.QToolTip.showText") as mock_tip:
            menu_six._update_hover(pt_at(90.0, 40.0))
            mock_tip.assert_not_called()
            self.assertTrue(menu_six._tooltip_timer.isActive())
            self.assertEqual(menu_six.cursor().shape(), Qt.CursorShape.PointingHandCursor)

            menu_six._update_hover(pt_at(247.5, 87.0))
            self.assertFalse(menu_six._tooltip_timer.isActive())
            self.assertEqual(menu_six._get_tooltip_for('__empty_6'), '')
            self.assertEqual(menu_six.cursor().shape(), Qt.CursorShape.ArrowCursor)

        # 擴充至 9 個裁切器 -> 啟用分頁（2 頁），支援換頁鍵與 Space 換頁
        class ExtraDummyCutter(DummyCircleCutter):
            def __init__(self, cid: str, name: str):
                super().__init__()
                self.cutter_id = cid
                self.display_name = name

        registry = create_default_cutter_registry()
        registry.register(DummyCircleCutter())
        registry.register(ExtraDummyCutter("dummy_hex", "六角裁切"))
        menu.set_cutters(registry.all_cutters())
        self.assertEqual(menu.page_count, 2)
        self.assertEqual(menu.current_page, 0)
        self.assertFalse(menu._is_disabled_target('next_page'))
        self.assertEqual(
            [s['id'] for s in menu.outer_sectors],
            [
                'magic_wand',
                'one_cut',
                'polygon_cutter',
                'rect_cutter',
                'ellipse_cutter',
                'arc_cutter',
                'brush_cutter',
                'next_page',
            ],
        )

        # 點擊 next_page 切換至第 2 頁且不關閉選單，並可再以 Space 切回第 1 頁
        emitted: list[str] = []
        menu.action_selected.connect(emitted.append)
        menu.show_at(QPoint(300, 300), disabled_ids={'redo': '無可重做'})
        try:
            next_pt = pt_at(202.5, 87.0)
            menu.mousePressEvent(QMouseEvent(
                QEvent.Type.MouseButtonPress, next_pt, next_pt, Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            ))
            self.assertTrue(menu.isVisible())
            self.assertEqual(menu.current_page, 1)
            self.assertEqual(
                [s['id'] for s in menu.outer_sectors],
                [
                    'magnetic_lasso',
                    'dummy_circle',
                    'dummy_hex',
                    '__empty_3',
                    '__empty_4',
                    '__empty_5',
                    '__empty_6',
                    'next_page',
                ],
            )
            self.assertEqual(emitted, [])

            # Offscreen 雙圈分頁繪製檢查
            pm_p2 = QPixmap(menu.size())
            pm_p2.fill(Qt.GlobalColor.transparent)
            menu.render(pm_p2)

            # 第 2 頁點擊空位不觸發訊號也不關閉
            empty_pt = pt_at(247.5, 87.0)
            menu.mousePressEvent(QMouseEvent(
                QEvent.Type.MouseButtonPress, empty_pt, empty_pt, Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            ))
            self.assertTrue(menu.isVisible())
            self.assertEqual(emitted, [])

            # Tab 換回第 1 頁，不關閉選單
            menu.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier))
            self.assertTrue(menu.isVisible())
            self.assertEqual(menu.current_page, 0)

            # 點擊停用的 redo 不觸發訊號也不關閉
            redo_pt = pt_at(330.0, 40.0)
            menu.mousePressEvent(QMouseEvent(
                QEvent.Type.MouseButtonPress, redo_pt, redo_pt, Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            ))
            self.assertTrue(menu.isVisible())
            self.assertEqual(emitted, [])

            # 點擊可用的 undo 會發射訊號並維持選單開啟，且可即時更新 disabled_ids
            undo_pt = pt_at(210.0, 40.0)
            menu.mousePressEvent(QMouseEvent(
                QEvent.Type.MouseButtonPress, undo_pt, undo_pt, Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            ))
            self.assertTrue(menu.isVisible())
            self.assertEqual(emitted, ['undo'])
            menu.update_disabled_ids({'undo': '無可復原'})
            self.assertTrue(menu._is_disabled_target('undo'))
            self.assertFalse(menu._is_disabled_target('redo'))

            # 點擊裁切器會發射訊號並關閉選單
            cutter_pt = pt_at(112.5, 87.0)
            menu.mousePressEvent(QMouseEvent(
                QEvent.Type.MouseButtonPress, cutter_pt, cutter_pt, Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
            ))
            self.assertFalse(menu.isVisible())
            self.assertEqual(emitted, ['undo', 'one_cut'])

            # 再次 show_at 應回到第 1 頁
            menu.next_page()
            self.assertEqual(menu.current_page, 1)
            menu.show_at(QPoint(300, 300))
            self.assertEqual(menu.current_page, 0)
        finally:
            menu.close()

        # 精簡模式兩列工具列 offscreen 繪製檢查
        menu.set_compact_mode(True)
        self.assertTrue(menu.is_toolbar_mode)
        pm_tb = QPixmap(menu.size())
        pm_tb.fill(Qt.GlobalColor.transparent)
        menu.render(pm_tb)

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

    def test_editor_state_temp_image_baking_and_undo_boundary(self):
        state = EditorState()
        state.set_temp_image(create_solid_image(100, 100, "#ff0000"))
        self.assertTrue(state.has_temp_image)
        self.assertTrue(state.can_add_mask)
        initial_version = state.temp_image_version

        # 前 MAX_MASKS (10) 層應只進 applied_masks，不觸發合併
        # 第 1 層：實色 #00ff00 於 (0,0)~(9,9)
        state.set_mask_style("#00ff00", False)
        self.assertTrue(state.add_mask(RectMaskItem(rect=(0, 0, 10, 10))))
        # 第 2 層：透明於 (10,0)~(19,9)
        state.set_mask_style("#ffffff", True)
        self.assertTrue(state.add_mask(RectMaskItem(rect=(10, 0, 10, 10))))
        # 第 3 層：實色多邊形於 (20,0)~(29,9)
        state.set_mask_style("#0000ff", False)
        self.assertTrue(
            state.add_mask(
                PolygonMaskItem(points=((20, 0), (29, 0), (29, 9), (20, 9)), invert=False)
            )
        )
        # 第 4 層：透明於 (30,0)~(39,9)
        state.set_mask_style("#ffffff", True)
        self.assertTrue(state.add_mask(RectMaskItem(rect=(30, 0, 10, 10))))
        # 第 5 層：實色一刀切於 y >= 90
        state.set_mask_style("#ffff00", False)
        self.assertTrue(
            state.add_mask(OneCutMaskItem(line=(0.0, 1.0, -90.0), side=1.0))
        )
        # 第 6~10 層：實色 #112233 於 (0, 20+i*5)~(9, 24+i*5)
        state.set_mask_style("#112233", False)
        for i in range(5):
            self.assertTrue(state.add_mask(RectMaskItem(rect=(0, 20 + i * 5, 10, 5))))

        self.assertEqual(len(state.applied_masks), MAX_MASKS)
        self.assertEqual(state.baked_mask_count, 0)
        self.assertEqual(state.temp_image_version, initial_version)
        self.assertEqual(state.temp_image.pixelColor(5, 5).name(), "#ff0000")

        # 新增第 11~15 層（涵蓋 Rect、Polygon、OneCut 與透明/實色混合）
        state.set_mask_style("#00ffff", False)
        self.assertTrue(state.add_mask(RectMaskItem(rect=(50, 0, 10, 10))))  # 第 11 層（擠出第 1 層）
        state.set_mask_style("#ffffff", True)
        self.assertTrue(state.add_mask(RectMaskItem(rect=(60, 0, 10, 10))))  # 第 12 層（擠出第 2 層）
        state.set_mask_style("#ff00ff", False)
        self.assertTrue(
            state.add_mask(
                PolygonMaskItem(points=((70, 0), (79, 0), (79, 9), (70, 9)), invert=False)
            )
        )  # 第 13 層（擠出第 3 層）
        state.set_mask_style("#ffffff", True)
        self.assertTrue(
            state.add_mask(OneCutMaskItem(line=(1.0, 0.0, -95.0), side=1.0))
        )  # 第 14 層（擠出第 4 層，x >= 95）
        state.set_mask_style("#224466", False)
        self.assertTrue(state.add_mask(RectMaskItem(rect=(80, 0, 10, 10))))  # 第 15 層（擠出第 5 層）

        self.assertEqual(len(state.applied_masks), MAX_MASKS)
        self.assertEqual(state.baked_mask_count, 5)
        self.assertTrue(state.can_add_mask)
        self.assertTrue(state.has_baked_masks)
        self.assertTrue(state.has_any_masks)

        # 驗證最舊第 1~5 層已合併進 temp_image，第 6~15 層尚未合併
        self.assertEqual(state.temp_image.pixelColor(5, 5).name(), "#00ff00")
        self.assertEqual(state.temp_image.pixelColor(15, 5).alpha(), 0)
        self.assertEqual(state.temp_image.pixelColor(25, 5).name(), "#0000ff")
        self.assertEqual(state.temp_image.pixelColor(35, 5).alpha(), 0)
        self.assertEqual(state.temp_image.pixelColor(5, 95).name(), "#ffff00")
        self.assertEqual(state.temp_image.pixelColor(55, 5).name(), "#ff0000")
        self.assertEqual(state.temp_image.pixelColor(85, 5).name(), "#ff0000")

        # 連續 Undo 10 次退到暫存圖片
        for _ in range(MAX_MASKS):
            self.assertTrue(state.undo_last_mask())
        self.assertEqual(len(state.applied_masks), 0)
        self.assertFalse(state.can_undo)
        # 第 11 次 Undo 應回傳 False（最多退到暫存圖片）
        self.assertFalse(state.undo_last_mask())
        self.assertEqual(state.baked_mask_count, 5)
        self.assertEqual(state.temp_image.pixelColor(5, 5).name(), "#00ff00")
        self.assertEqual(state.temp_image.pixelColor(15, 5).alpha(), 0)
        self.assertEqual(state.temp_image.pixelColor(5, 95).name(), "#ffff00")

        # Undo 清空後再新增 1 層，baked_mask_count 與 temp_image 內容維持不變
        version_before_add = state.temp_image_version
        state.set_mask_style("#abcdef", False)
        self.assertTrue(state.add_mask(RectMaskItem(rect=(40, 40, 10, 10))))
        self.assertEqual(len(state.applied_masks), 1)
        self.assertEqual(state.baked_mask_count, 5)
        self.assertEqual(state.temp_image_version, version_before_add)
        self.assertEqual(state.temp_image.pixelColor(45, 45).name(), "#ff0000")

    def test_exporter_with_base_image_preserves_baked_and_does_not_mutate(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_path = os.path.join(tmpdir, "source.png")
            jpg_src = os.path.join(tmpdir, "source.jpg")
            export_dir = os.path.join(tmpdir, "out")
            os.makedirs(export_dir, exist_ok=True)

            base = create_solid_image(60, 60, "#ff0000")
            self.assertTrue(base.save(src_path, "PNG"))
            self.assertTrue(base.save(jpg_src, "JPEG", 100))

            state = EditorState()
            state.set_temp_image(base)
            # 先透過 add_mask 加入 1 層實色與 1 層透明遮罩，再補滿並擠出這 2 層合併進 temp_image
            state.set_mask_style("#00ff00", False)
            self.assertTrue(state.add_mask(RectMaskItem(rect=(5, 5, 10, 10))))
            state.set_mask_style("#ffffff", True)
            self.assertTrue(state.add_mask(RectMaskItem(rect=(20, 5, 10, 10))))

            state.set_mask_style("#112233", False)
            for i in range(MAX_MASKS - 1):
                self.assertTrue(state.add_mask(RectMaskItem(rect=(0, 30 + i * 2, 5, 1))))

            # 新增第 MAX_MASKS + 2 層未合併遮罩，同時確保前 2 層皆已合併至 temp_image
            state.set_mask_style("#0000ff", False)
            self.assertTrue(state.add_mask(RectMaskItem(rect=(35, 5, 10, 10))))
            self.assertEqual(state.baked_mask_count, 2)

            out_png, thumb = export_cropped_image(
                source_path=src_path,
                p1=QPoint(0, 0),
                p2=QPoint(59, 59),
                applied_masks=state.applied_masks,
                export_folder=export_dir,
                export_format=EXPORT_FORMAT_PNG,
                base_image=state.temp_image,
            )
            self.assertFalse(thumb.isNull())
            loaded_png = QImage(out_png)
            self.assertEqual(loaded_png.pixelColor(10, 10).name(), "#00ff00")
            self.assertEqual(loaded_png.pixelColor(25, 10).alpha(), 0)
            self.assertEqual(loaded_png.pixelColor(40, 10).name(), "#0000ff")
            self.assertEqual(loaded_png.pixelColor(55, 55).name(), "#ff0000")

            # 驗證導出不修改 state.temp_image
            self.assertEqual(state.temp_image.pixelColor(40, 10).name(), "#ff0000")

            # JPEG 原格式導出應將已合併的透明區域合成 fallback_bg_color
            out_jpg, _ = export_cropped_image(
                source_path=jpg_src,
                p1=QPoint(0, 0),
                p2=QPoint(59, 59),
                applied_masks=state.applied_masks,
                export_folder=export_dir,
                export_format=EXPORT_FORMAT_ORIGINAL,
                fallback_bg_color="#123456",
                base_image=state.temp_image,
            )
            loaded_jpg = QImage(out_jpg)
            c = loaded_jpg.pixelColor(25, 10)
            self.assertGreater(c.blue(), c.red() + 20)
            # 再次確認 temp_image 未被污染
            self.assertEqual(state.temp_image.pixelColor(25, 10).alpha(), 0)
            self.assertEqual(state.temp_image.pixelColor(40, 10).name(), "#ff0000")

    def test_main_window_unlimited_layers_baking_undo_export_and_clear(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_dir = os.path.join(tmpdir, "src")
            export_dir = os.path.join(tmpdir, "out")
            os.makedirs(src_dir, exist_ok=True)
            os.makedirs(export_dir, exist_ok=True)

            img1_path = os.path.join(src_dir, "01.png")
            img2_path = os.path.join(src_dir, "02.png")
            self.assertTrue(create_solid_image(100, 100, "#ff0000").save(img1_path, "PNG"))
            self.assertTrue(create_solid_image(100, 100, "#00ff00").save(img2_path, "PNG"))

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
                    # 調整 viewport 尺寸讓 100x100 圖以 1:1 顯示，確保 _get_composited_image(1.0) 對應原圖座標
                    win.image_scroll_area.viewport().resize(116, 116)
                    win.load_folder(src_dir, show_empty_warning=False)
                    win.on_export_folder_changed(export_dir)
                    self.assertEqual(win.selected_file_path, img1_path)

                    # 設定自訂 zoom_progress 與黃色選取框 (0, 0) ~ (99, 99)
                    win.image_display.zoom_progress = 0.45
                    win.state.crop_topleft = QPoint(0, 0)
                    win.state.crop_bottomright = QPoint(99, 99)
                    win.update_crop_export_button_visibility()

                    # 連續套用 12 層遮罩：第 1 層實色、第 2 層透明、第 3~12 層其他區域
                    win.state.set_mask_style("#0000ff", False)
                    self.assertTrue(win.commit_mask(RectMaskItem(rect=(0, 0, 10, 10))))
                    win.state.set_mask_style("#ffffff", True)
                    self.assertTrue(win.commit_mask(RectMaskItem(rect=(15, 0, 10, 10))))
                    win.state.set_mask_style("#00ffff", False)
                    for i in range(10):
                        y = 20 + i * 7
                        self.assertTrue(win.commit_mask(RectMaskItem(rect=(0, y, 20, 5))))

                    self.assertEqual(len(win.state.applied_masks), MAX_MASKS)
                    self.assertEqual(win.state.baked_mask_count, 2)
                    self.assertTrue(win.state.can_add_mask)
                    # 合併觸發時保留縮放與黃框
                    self.assertAlmostEqual(win.image_display.zoom_progress, 0.45)
                    self.assertEqual(win.state.crop_topleft, QPoint(0, 0))
                    self.assertEqual(win.state.crop_bottomright, QPoint(99, 99))

                    # 畫布合成應同時呈現第 1、2 層已合併遮罩與第 12 層未合併遮罩
                    comp = win.image_display._get_composited_image(1.0)
                    self.assertEqual(comp.pixelColor(5, 5).name(), "#0000ff")
                    self.assertEqual(comp.pixelColor(20, 5).alpha(), 0)
                    self.assertEqual(comp.pixelColor(10, 85).name(), "#00ffff")

                    # 環形選單不應停用任何裁切器
                    with patch.object(win.radial_menu, "show_at") as mock_show_at:
                        win.show_radial_menu(QPoint(100, 100))
                        mock_show_at.assert_called_once()
                        disabled_ids = mock_show_at.call_args.kwargs["disabled_ids"]
                        for cid in win.cutter_registry.cutter_ids():
                            self.assertNotIn(cid, disabled_ids)
                        self.assertNotIn("undo", disabled_ids)

                    # 連續 Undo 10 次並多按 1 次，應退到暫存圖片
                    for _ in range(MAX_MASKS):
                        win.undo_last_mask()
                    win.undo_last_mask()
                    self.assertEqual(len(win.state.applied_masks), 0)
                    comp_after_undo = win.image_display._get_composited_image(1.0)
                    self.assertEqual(comp_after_undo.pixelColor(5, 5).name(), "#0000ff")
                    self.assertEqual(comp_after_undo.pixelColor(20, 5).alpha(), 0)
                    self.assertEqual(comp_after_undo.pixelColor(10, 85).name(), "#ff0000")

                    with patch.object(win.radial_menu, "show_at") as mock_show_at:
                        win.show_radial_menu(QPoint(100, 100))
                        disabled_ids = mock_show_at.call_args.kwargs["disabled_ids"]
                        self.assertEqual(disabled_ids["undo"], t("radial.undo_baked_disabled"))

                    # 導出應保有已合併的第 1、2 層遮罩
                    win.on_crop_export_clicked()
                    exported_files = os.listdir(export_dir)
                    self.assertEqual(len(exported_files), 1)
                    exported_img = QImage(os.path.join(export_dir, exported_files[0]))
                    self.assertEqual(exported_img.pixelColor(5, 5).name(), "#0000ff")
                    self.assertEqual(exported_img.pixelColor(20, 5).alpha(), 0)
                    self.assertEqual(exported_img.pixelColor(10, 85).name(), "#ff0000")

                    # 清除所有遮罩應重置暫存圖片回原圖紅底
                    with patch("src.main_window.ClearAllCropsConfirmDialog") as mock_dlg:
                        mock_dlg.return_value.result_code = "yes"
                        win.confirm_clear_all_masks()
                    self.assertEqual(len(win.state.applied_masks), 0)
                    self.assertEqual(win.state.baked_mask_count, 0)
                    self.assertEqual(win.state.temp_image.pixelColor(5, 5).name(), "#ff0000")
                    self.assertEqual(win.state.temp_image.pixelColor(20, 5).alpha(), 255)
                    comp_cleared = win.image_display._get_composited_image(1.0)
                    self.assertEqual(comp_cleared.pixelColor(5, 5).name(), "#ff0000")

                    # 切換至第 2 張圖應重置為第 2 張圖的暫存圖片
                    win.select_source_image(1)
                    self.assertEqual(win.selected_file_path, img2_path)
                    self.assertEqual(win.state.baked_mask_count, 0)
                    self.assertEqual(win.state.temp_image.pixelColor(5, 5).name(), "#00ff00")
                finally:
                    win.close()

    def test_editor_state_undo_redo_lifecycle_style_and_branching(self):
        state = EditorState()
        self.assertFalse(state.can_redo)
        self.assertFalse(state.redo_last_mask())

        # 新增 2 筆不同樣式遮罩後，切換成第 3 種樣式
        state.set_mask_style("#112233", False)
        self.assertTrue(state.add_mask(RectMaskItem(rect=(0, 0, 10, 10))))
        state.set_mask_style("#445566", True)
        self.assertTrue(state.add_mask(RectMaskItem(rect=(10, 10, 10, 10))))
        state.set_mask_style("#998877", False)

        # 連續 Undo 2 次
        self.assertTrue(state.undo_last_mask())
        self.assertTrue(state.undo_last_mask())
        self.assertFalse(state.undo_last_mask())
        self.assertTrue(state.can_redo)
        self.assertEqual(len(state.redo_stack), 2)

        # 僅 Normal 模式允許 redo_last_mask
        state.enter_cutter(create_default_cutter_registry().get("rect_cutter"))
        self.assertFalse(state.redo_last_mask())
        self.assertEqual(len(state.redo_stack), 2)
        state.exit_to_normal()

        # Redo 1 次應還原第 1 筆原本樣式快照（未被 #998877 覆蓋）
        self.assertTrue(state.redo_last_mask())
        self.assertEqual(len(state.applied_masks), 1)
        self.assertEqual(len(state.redo_stack), 1)
        self.assertEqual(state.applied_masks[0].color, "#ff112233")
        self.assertFalse(state.applied_masks[0].transparent)

        # 尚有可 Redo 紀錄時新增新遮罩，應清空 redo_stack（分支編輯語意）
        self.assertTrue(state.add_mask(RectMaskItem(rect=(20, 20, 10, 10))))
        self.assertFalse(state.can_redo)
        self.assertEqual(len(state.redo_stack), 0)
        self.assertEqual(state.applied_masks[1].color, "#ff998877")

        # Undo 後呼叫 clear_all_masks 與 set_temp_image 皆應清空 redo_stack
        self.assertTrue(state.undo_last_mask())
        self.assertTrue(state.can_redo)
        state.clear_all_masks()
        self.assertFalse(state.can_redo)

        self.assertTrue(state.add_mask(RectMaskItem(rect=(0, 0, 5, 5))))
        self.assertTrue(state.undo_last_mask())
        self.assertTrue(state.can_redo)
        state.set_temp_image(create_solid_image(40, 40, "#ff0000"))
        self.assertFalse(state.can_redo)

    def test_main_window_redo_flow_radial_menu_shortcuts_and_export(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_dir = os.path.join(tmpdir, "src")
            export_dir = os.path.join(tmpdir, "out")
            os.makedirs(src_dir, exist_ok=True)
            os.makedirs(export_dir, exist_ok=True)

            img1_path = os.path.join(src_dir, "01.png")
            img2_path = os.path.join(src_dir, "02.png")
            self.assertTrue(create_solid_image(100, 100, "#ff0000").save(img1_path, "PNG"))
            self.assertTrue(create_solid_image(100, 100, "#00ff00").save(img2_path, "PNG"))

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
                    win.image_scroll_area.viewport().resize(116, 116)
                    win.load_folder(src_dir, show_empty_warning=False)
                    win.on_export_folder_changed(export_dir)

                    # 驗證初始快捷鍵綁定與環形選單 Redo 停用狀態
                    self.assertEqual(win.shortcut_redo.key(), QKeySequence("Ctrl+Y"))
                    self.assertEqual(win.shortcut_redo_alt.key(), QKeySequence("Ctrl+Shift+Z"))
                    with patch.object(win.radial_menu, "show_at") as mock_show_at:
                        win.show_radial_menu(QPoint(100, 100))
                        disabled_ids = mock_show_at.call_args.kwargs["disabled_ids"]
                        self.assertEqual(disabled_ids["redo"], t("radial.redo_empty_disabled"))

                    # 連續套用 12 層遮罩（2 層合併至 temp_image，10 層位於 applied_masks）
                    win.state.set_mask_style("#0000ff", False)
                    self.assertTrue(win.commit_mask(RectMaskItem(rect=(0, 0, 10, 10))))
                    win.state.set_mask_style("#ffffff", True)
                    self.assertTrue(win.commit_mask(RectMaskItem(rect=(15, 0, 10, 10))))
                    win.state.set_mask_style("#00ffff", False)
                    for i in range(10):
                        y = 20 + i * 7
                        self.assertTrue(win.commit_mask(RectMaskItem(rect=(0, y, 20, 5))))

                    # 連續 Undo 10 次至暫存圖片
                    for _ in range(MAX_MASKS):
                        win.undo_last_mask()
                    self.assertFalse(win.state.can_undo)
                    self.assertTrue(win.state.can_redo)
                    with patch.object(win.radial_menu, "show_at") as mock_show_at:
                        win.show_radial_menu(QPoint(100, 100))
                        disabled_ids = mock_show_at.call_args.kwargs["disabled_ids"]
                        self.assertNotIn("redo", disabled_ids)

                    # 透過環形選單動作與主視窗方法逐步 Redo 全部 10 層
                    win.on_radial_action("redo")
                    comp_step1 = win.image_display._get_composited_image(1.0)
                    self.assertEqual(comp_step1.pixelColor(10, 22).name(), "#00ffff")
                    self.assertEqual(comp_step1.pixelColor(10, 85).name(), "#ff0000")

                    for _ in range(MAX_MASKS - 1):
                        win.redo_last_mask()
                    self.assertFalse(win.state.can_redo)
                    self.assertEqual(len(win.state.applied_masks), MAX_MASKS)
                    comp_full = win.image_display._get_composited_image(1.0)
                    self.assertEqual(comp_full.pixelColor(10, 85).name(), "#00ffff")

                    with patch.object(win.radial_menu, "show_at") as mock_show_at:
                        win.show_radial_menu(QPoint(100, 100))
                        disabled_ids = mock_show_at.call_args.kwargs["disabled_ids"]
                        self.assertEqual(disabled_ids["redo"], t("radial.redo_empty_disabled"))

                    # 驗證實際開啟選單時，點擊 Undo / Redo 會保持開啟並即時更新停用狀態
                    win.show_radial_menu(QPoint(150, 150))
                    self.assertTrue(win.radial_menu.isVisible())
                    self.assertNotIn("undo", win.radial_menu._disabled_ids)
                    self.assertEqual(win.radial_menu._disabled_ids["redo"], t("radial.redo_empty_disabled"))
                    cx_m = win.radial_menu.width() / 2.0
                    cy_m = win.radial_menu.height() / 2.0
                    undo_pt = QPointF(
                        cx_m + 40.0 * math.cos(math.radians(210.0)),
                        cy_m - 40.0 * math.sin(math.radians(210.0)),
                    )
                    redo_pt = QPointF(
                        cx_m + 40.0 * math.cos(math.radians(330.0)),
                        cy_m - 40.0 * math.sin(math.radians(330.0)),
                    )
                    win.radial_menu.mousePressEvent(QMouseEvent(
                        QEvent.Type.MouseButtonPress, undo_pt, undo_pt, Qt.MouseButton.LeftButton,
                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                    ))
                    self.assertTrue(win.radial_menu.isVisible())
                    self.assertEqual(len(win.state.applied_masks), MAX_MASKS - 1)
                    self.assertNotIn("redo", win.radial_menu._disabled_ids)
                    win.radial_menu.mousePressEvent(QMouseEvent(
                        QEvent.Type.MouseButtonPress, redo_pt, redo_pt, Qt.MouseButton.LeftButton,
                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                    ))
                    self.assertTrue(win.radial_menu.isVisible())
                    self.assertEqual(len(win.state.applied_masks), MAX_MASKS)
                    self.assertEqual(win.radial_menu._disabled_ids["redo"], t("radial.redo_empty_disabled"))
                    win.radial_menu.close()

                    # 重做後導出應包含重做恢復的遮罩
                    win.state.crop_topleft = QPoint(0, 0)
                    win.state.crop_bottomright = QPoint(99, 99)
                    win.update_crop_export_button_visibility()
                    win.on_crop_export_clicked()
                    exported_files = os.listdir(export_dir)
                    self.assertEqual(len(exported_files), 1)
                    exported_img = QImage(os.path.join(export_dir, exported_files[0]))
                    self.assertEqual(exported_img.pixelColor(10, 85).name(), "#00ffff")

                    # Undo 後清除所有遮罩與切換圖片皆應清空 redo_stack
                    win.undo_last_mask()
                    self.assertTrue(win.state.can_redo)
                    with patch("src.main_window.ClearAllCropsConfirmDialog") as mock_dlg:
                        mock_dlg.return_value.result_code = "yes"
                        win.confirm_clear_all_masks()
                    self.assertFalse(win.state.can_redo)

                    win.state.set_mask_style("#123456", False)
                    self.assertTrue(win.commit_mask(RectMaskItem(rect=(30, 30, 10, 10))))
                    win.undo_last_mask()
                    self.assertTrue(win.state.can_redo)
                    win.select_source_image(1)
                    self.assertFalse(win.state.can_redo)
                finally:
                    win.close()

    def test_main_window_magic_wand_flow_draggable_panel_persistence_and_export(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_dir = os.path.join(tmpdir, "src")
            export_dir = os.path.join(tmpdir, "out")
            os.makedirs(src_dir, exist_ok=True)
            os.makedirs(export_dir, exist_ok=True)

            img_path = os.path.join(src_dir, "01.png")
            src_img = create_solid_image(120, 120, "#ff0000")
            # 右側半塊塗為藍色區塊 (60..119, 0..119)
            for y in range(120):
                for x in range(60, 120):
                    src_img.setPixelColor(x, y, QColor("#2060e0"))
            self.assertTrue(src_img.save(img_path, "PNG"))

            saved_payloads: list[dict] = []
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
                "magic_wand_tolerance": 15,
                "magic_wand_consider_alpha": True,
            }
            with patch("src.main_window.SettingsManager.load_settings", return_value=dict(dummy_settings)), \
                 patch("src.main_window.SettingsManager.save_settings", side_effect=lambda s: saved_payloads.append(dict(s))):
                win = MainWindow()
                try:
                    win.resize(900, 700)
                    win.show()
                    win.image_scroll_area.viewport().resize(500, 500)
                    win.load_folder(src_dir, show_empty_warning=False)
                    win.on_export_folder_changed(export_dir)

                    # 先用 RectMaskItem 切一條縱線隔開藍色區右半 (90..94, 0..119)，驗證所見即所得取樣
                    win.state.set_mask_style("#00ff00", False)
                    self.assertTrue(win.commit_mask(RectMaskItem(rect=(90, 0, 5, 120))))

                    # 進入近似色裁切器（應載入設定記憶 tolerance=15, consider_alpha=True）
                    win.on_radial_action("magic_wand")
                    wand = win.state.active_cutter
                    self.assertEqual(wand.cutter_id, "magic_wand")
                    self.assertEqual(wand.tolerance, 15)
                    self.assertTrue(wand.consider_alpha)

                    # 點擊左側藍色區域 (75, 40) -> 浮動面板顯示於點擊點旁，且僅選中 (60..89, 0..119)
                    wand.on_left_click(win._canvas_context, QPointF(83, 48), QPoint(75, 40))
                    panel = win.image_scroll_area.floating_panel
                    self.assertTrue(panel.isVisible())
                    self.assertEqual(wand.build_mask(win._canvas_context).bbox, (60, 0, 30, 120))

                    # 模擬使用者拖曳浮動面板到自訂位置
                    header = panel._header
                    start_pos = panel.pos()
                    g0 = panel.mapToGlobal(QPoint(10, 8))
                    press = QMouseEvent(
                        QEvent.Type.MouseButtonPress, QPointF(10, 8), QPointF(g0),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                    )
                    move = QMouseEvent(
                        QEvent.Type.MouseMove, QPointF(60, 48), QPointF(g0 + QPoint(50, 40)),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                    )
                    release = QMouseEvent(
                        QEvent.Type.MouseButtonRelease, QPointF(60, 48), QPointF(g0 + QPoint(50, 40)),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                    )
                    panel.mousePressEvent(press)
                    panel.mouseMoveEvent(move)
                    panel.mouseReleaseEvent(release)
                    self.assertTrue(panel.has_user_moved)
                    dragged_pos = panel.pos()
                    self.assertNotEqual(dragged_pos, start_pos)
                    self.assertIsNotNone(header)

                    # 調整門檻與 Alpha 後，連點其他藍區點不跳回原位
                    opt_widget = wand._option_widget
                    opt_widget.spin_tolerance.setValue(42)
                    opt_widget.chk_consider_alpha.setChecked(False)
                    self.assertEqual(wand.tolerance, 42)
                    self.assertFalse(wand.consider_alpha)
                    wand.on_left_click(win._canvas_context, QPointF(80, 70), QPoint(72, 62))
                    self.assertEqual(panel.pos(), dragged_pos)

                    # 套用為透明遮罩並回到 Normal 模式
                    win.state.set_mask_style("#ffffff", True)
                    opt_widget.btn_apply.click()
                    self.assertTrue(win.state.is_normal)
                    self.assertFalse(panel.isVisible())
                    self.assertIsInstance(win.state.applied_masks[-1], RegionMaskItem)

                    # 驗證合成圖結果、Undo 與 Redo（依目前畫布縮放比例對應像素座標）
                    scale = win.image_display.get_current_scale()
                    comp = win.image_display._get_composited_image(scale)
                    self.assertEqual(comp.pixelColor(int(75 * scale), int(40 * scale)).alpha(), 0)
                    self.assertEqual(comp.pixelColor(int(92 * scale), int(40 * scale)).name(), "#00ff00")
                    self.assertEqual(comp.pixelColor(int(105 * scale), int(40 * scale)).name(), "#2060e0")
                    self.assertEqual(comp.pixelColor(int(20 * scale), int(40 * scale)).name(), "#ff0000")

                    win.undo_last_mask()
                    comp_undo = win.image_display._get_composited_image(scale)
                    self.assertEqual(comp_undo.pixelColor(int(75 * scale), int(40 * scale)).name(), "#2060e0")
                    win.redo_last_mask()
                    comp_redo = win.image_display._get_composited_image(scale)
                    self.assertEqual(comp_redo.pixelColor(int(75 * scale), int(40 * scale)).alpha(), 0)

                    # 導出 PNG 應保留透明區域
                    win.state.crop_topleft = QPoint(0, 0)
                    win.state.crop_bottomright = QPoint(119, 119)
                    win.on_crop_export_clicked()
                    exported_files = os.listdir(export_dir)
                    self.assertEqual(len(exported_files), 1)
                    exported_img = QImage(os.path.join(export_dir, exported_files[0]))
                    self.assertEqual(exported_img.pixelColor(75, 40).alpha(), 0)
                    self.assertEqual(exported_img.pixelColor(105, 40).name(), "#2060e0")
                finally:
                    win.close()

            # 驗證 settings.json 持久化內容與重啟還原
            self.assertTrue(saved_payloads)
            last_saved = saved_payloads[-1]
            self.assertEqual(last_saved["magic_wand_tolerance"], 42)
            self.assertFalse(last_saved["magic_wand_consider_alpha"])

            with patch("src.main_window.SettingsManager.load_settings", return_value=dict(last_saved)), \
                 patch("src.main_window.SettingsManager.save_settings"):
                win2 = MainWindow()
                try:
                    wand2 = win2.cutter_registry.get("magic_wand")
                    self.assertEqual(wand2.tolerance, 42)
                    self.assertFalse(wand2.consider_alpha)
                finally:
                    win2.close()

    def test_main_window_region_cutter_dual_modes_toolbar_space_persistence_and_rect_invert_export(self):
        # 1. SettingsManager 正規化與讀寫 cutter_control_mode
        with tempfile.TemporaryDirectory() as cfg_dir:
            cfg_path = os.path.join(cfg_dir, "settings.json")
            with patch("src.settings_manager.SETTINGS_FILE", cfg_path):
                loaded_default = SettingsManager.load_settings()
                self.assertEqual(loaded_default["cutter_control_mode"], DEFAULT_CUTTER_CONTROL_MODE)

                with open(cfg_path, "w", encoding="utf-8") as f:
                    json.dump({"cutter_control_mode": "invalid_mode"}, f)
                loaded_bad = SettingsManager.load_settings()
                self.assertEqual(loaded_bad["cutter_control_mode"], DEFAULT_CUTTER_CONTROL_MODE)

                loaded_bad["cutter_control_mode"] = CUTTER_CONTROL_PANEL
                SettingsManager.save_settings(loaded_bad)
                reloaded = SettingsManager.load_settings()
                self.assertEqual(reloaded["cutter_control_mode"], CUTTER_CONTROL_PANEL)

        # 2. RectMaskItem(invert=True) 在 PNG 與 JPEG 導出行為
        with tempfile.TemporaryDirectory() as tmpdir:
            src_dir = os.path.join(tmpdir, "src")
            export_dir = os.path.join(tmpdir, "out")
            os.makedirs(src_dir, exist_ok=True)
            os.makedirs(export_dir, exist_ok=True)

            png_path = os.path.join(src_dir, "01.png")
            jpg_path = os.path.join(src_dir, "02.jpg")
            src_img = create_solid_image(100, 100, "#ff0000")
            self.assertTrue(src_img.save(png_path, "PNG"))
            self.assertTrue(src_img.save(jpg_path, "JPEG", 100))

            inv_mask = RectMaskItem(rect=(20, 20, 40, 40), invert=True, transparent=True, color="#ffffff")
            out_png, _ = export_cropped_image(
                source_path=png_path,
                p1=QPoint(0, 0),
                p2=QPoint(99, 99),
                applied_masks=[inv_mask],
                export_folder=export_dir,
                export_format=EXPORT_FORMAT_PNG,
            )
            loaded_png = QImage(out_png)
            self.assertEqual(loaded_png.pixelColor(40, 40).name(), "#ff0000")
            self.assertEqual(loaded_png.pixelColor(5, 5).alpha(), 0)

            out_jpg, _ = export_cropped_image(
                source_path=jpg_path,
                p1=QPoint(0, 0),
                p2=QPoint(99, 99),
                applied_masks=[inv_mask],
                export_folder=export_dir,
                export_format=EXPORT_FORMAT_ORIGINAL,
                fallback_bg_color="#123456",
            )
            loaded_jpg = QImage(out_jpg)
            c_out = loaded_jpg.pixelColor(5, 5)
            c_in = loaded_jpg.pixelColor(40, 40)
            self.assertGreater(c_out.blue(), c_out.red() + 20)
            self.assertGreater(c_in.red(), c_in.blue() + 20)

            # 3. MainWindow 工具列按鈕顯示時機、Space 切換、跨裁切器同步與重啟持久化
            saved_payloads: list[dict] = []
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
                "cutter_control_mode": CUTTER_CONTROL_CURSOR,
            }
            with patch("src.main_window.SettingsManager.load_settings", return_value=dict(dummy_settings)), \
                 patch("src.main_window.SettingsManager.save_settings", side_effect=lambda s: saved_payloads.append(dict(s))):
                win = MainWindow()
                try:
                    win.resize(960, 680)
                    win.show()
                    win.image_scroll_area.viewport().resize(500, 500)
                    win.load_folder(src_dir, show_empty_warning=False)

                    # Normal 模式隱藏按鈕且停用 Space shortcut
                    self.assertFalse(win.btn_cutter_control_mode.isVisible())
                    self.assertFalse(win.shortcut_tab.isEnabled())

                    # 一刀切與魔術棒全階段皆不顯示
                    win.on_radial_action("one_cut")
                    self.assertFalse(win.btn_cutter_control_mode.isVisible())
                    win.exit_to_normal_mode()

                    win.on_radial_action("magic_wand")
                    win.state.active_cutter.on_left_click(win._canvas_context, QPointF(30, 30), QPoint(20, 20))
                    self.assertFalse(win.btn_cutter_control_mode.isVisible())
                    win.exit_to_normal_mode()

                    # 方塊裁切 Phase 0 / 1 隱藏，Phase 2 顯示並可點擊切換
                    win.on_radial_action("rect_cutter")
                    rect = win.state.active_cutter
                    self.assertFalse(win.btn_cutter_control_mode.isVisible())
                    rect.on_left_click(win._canvas_context, QPointF(28, 28), QPoint(20, 20))
                    self.assertFalse(win.btn_cutter_control_mode.isVisible())
                    rect.on_left_click(win._canvas_context, QPointF(68, 68), QPoint(60, 60))
                    self.assertTrue(win.btn_cutter_control_mode.isVisible())
                    self.assertTrue(win.shortcut_tab.isEnabled())
                    self.assertEqual(win.btn_cutter_control_mode.property("mode"), CUTTER_CONTROL_CURSOR)

                    # 點擊工具列按鈕切至浮動控制列
                    win.btn_cutter_control_mode.click()
                    self.assertEqual(win.cutter_control_mode, CUTTER_CONTROL_PANEL)
                    self.assertEqual(rect.get_control_mode(), CUTTER_CONTROL_PANEL)
                    self.assertTrue(win.image_scroll_area.floating_panel.isVisible())
                    self.assertEqual(win.btn_cutter_control_mode.property("mode"), CUTTER_CONTROL_PANEL)
                    # 同步更新至多邊形裁切器
                    poly = win.cutter_registry.get("polygon_cutter")
                    self.assertEqual(poly.get_control_mode(), CUTTER_CONTROL_PANEL)

                    # Space 鍵測試：可切回指哪切哪，長按 auto-repeat 應忽略
                    tab_repeat = QKeyEvent(
                        QKeyEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier, "", True
                    )
                    win.keyPressEvent(tab_repeat)
                    self.assertEqual(rect.get_control_mode(), CUTTER_CONTROL_PANEL)

                    tab_ev = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier)
                    win.keyPressEvent(tab_ev)
                    self.assertEqual(rect.get_control_mode(), CUTTER_CONTROL_CURSOR)
                    self.assertFalse(win.image_scroll_area.floating_panel.isVisible())

                    # 再按一次 Space 切回浮動控制列，點「切框外」並按 Enter 套用
                    win.keyPressEvent(tab_ev)
                    self.assertEqual(rect.get_control_mode(), CUTTER_CONTROL_PANEL)
                    rect._control_widget.btn_outside.click()
                    enter_ev = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
                    win.keyPressEvent(enter_ev)
                    self.assertTrue(win.state.is_normal)
                    self.assertFalse(win.btn_cutter_control_mode.isVisible())
                    self.assertFalse(win.shortcut_tab.isEnabled())
                    self.assertTrue(win.state.applied_masks[-1].invert)

                    # 進入多邊形裁切 Phase 1 應沿用記憶的 panel 模式並顯示控制列
                    win.on_radial_action("polygon_cutter")
                    poly_active = win.state.active_cutter
                    self.assertFalse(win.btn_cutter_control_mode.isVisible())
                    for pt in (QPointF(18, 18), QPointF(68, 18), QPointF(48, 68)):
                        poly_active.on_left_click(win._canvas_context, pt, QPoint(int(pt.x() - 8), int(pt.y() - 8)))
                    poly_active.close_draft(win._canvas_context)
                    self.assertTrue(win.btn_cutter_control_mode.isVisible())
                    self.assertTrue(win.image_scroll_area.floating_panel.isVisible())
                    win.exit_to_normal_mode()

                    # 進入圓形／橢圓裁切 Phase 2 亦應沿用 panel 模式、可切換並套用輸出
                    win.on_radial_action("ellipse_cutter")
                    ellipse_active = win.state.active_cutter
                    self.assertFalse(win.btn_cutter_control_mode.isVisible())
                    ellipse_active.on_left_click(win._canvas_context, QPointF(28, 28), QPoint(20, 20))
                    ellipse_active.on_left_click(win._canvas_context, QPointF(88, 88), QPoint(80, 80))
                    self.assertTrue(win.btn_cutter_control_mode.isVisible())
                    self.assertTrue(win.image_scroll_area.floating_panel.isVisible())
                    ellipse_active._control_widget.btn_outside.click()
                    ellipse_active._control_widget.btn_apply.click()
                    self.assertTrue(win.state.is_normal)
                    self.assertIsInstance(win.state.applied_masks[-1], EllipseMaskItem)
                    self.assertTrue(win.state.applied_masks[-1].invert)
                    # 進入弧形裁切 Phase 3 亦應沿用 panel 模式、可切換並套用輸出
                    win.on_radial_action("arc_cutter")
                    arc_active = win.state.active_cutter
                    self.assertFalse(win.btn_cutter_control_mode.isVisible())
                    arc_active.on_left_click(win._canvas_context, QPointF(28, 38), QPoint(20, 30))
                    arc_active.on_left_click(win._canvas_context, QPointF(88, 38), QPoint(80, 30))
                    arc_active.on_left_click(win._canvas_context, QPointF(58, 68), QPoint(50, 60))
                    self.assertTrue(win.btn_cutter_control_mode.isVisible())
                    self.assertTrue(win.image_scroll_area.floating_panel.isVisible())
                    arc_active._control_widget.btn_outside.click()
                    arc_active._control_widget.btn_apply.click()
                    self.assertTrue(win.state.is_normal)
                    self.assertIsInstance(win.state.applied_masks[-1], ArcMaskItem)
                    self.assertTrue(win.state.applied_masks[-1].invert)

                    # 驗證 ArcMaskItem 在 Undo / Redo 後狀態一致
                    win.undo_last_mask()
                    self.assertNotIsInstance(win.state.applied_masks[-1], ArcMaskItem)
                    win.redo_last_mask()
                    self.assertIsInstance(win.state.applied_masks[-1], ArcMaskItem)
                finally:
                    win.close()

            # 驗證 settings.json 記憶 cutter_control_mode 並於重啟後還原
            self.assertTrue(saved_payloads)
            last_saved = saved_payloads[-1]
            self.assertEqual(last_saved["cutter_control_mode"], CUTTER_CONTROL_PANEL)

            with patch("src.main_window.SettingsManager.load_settings", return_value=dict(last_saved)), \
                 patch("src.main_window.SettingsManager.save_settings"):
                win2 = MainWindow()
                try:
                    self.assertEqual(win2.cutter_control_mode, CUTTER_CONTROL_PANEL)
                    self.assertEqual(win2.cutter_registry.get("rect_cutter").get_control_mode(), CUTTER_CONTROL_PANEL)
                    self.assertEqual(win2.cutter_registry.get("ellipse_cutter").get_control_mode(), CUTTER_CONTROL_PANEL)
                    self.assertEqual(win2.cutter_registry.get("polygon_cutter").get_control_mode(), CUTTER_CONTROL_PANEL)
                    self.assertEqual(win2.cutter_registry.get("arc_cutter").get_control_mode(), CUTTER_CONTROL_PANEL)
                finally:
                    win2.close()


if __name__ == "__main__":
    unittest.main()
