import os
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRect, QRectF, QTranslator, Qt
from PyQt6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPixmap, QRegion, QWheelEvent
from PyQt6.QtWidgets import QDialog

from src.constants import (
    BRUSH_SHAPE_ROUND,
    BRUSH_SHAPE_SQUARE,
    CANVAS_TILE_CACHE_MAX_BYTES,
    CANVAS_TILE_SIZE,
    CUTTER_CONTROL_CURSOR,
    DEFAULT_EXPORT_FORMAT,
    DEFAULT_MASK_COLOR,
    DEFAULT_MASK_TRANSPARENT,
    DEFAULT_WIN_HEIGHT,
    DEFAULT_WIN_WIDTH,
    DEFAULT_WIN_X,
    DEFAULT_WIN_Y,
    EXPORT_FORMAT_ORIGINAL,
    EXPORT_FORMAT_PNG,
    LANG_EN,
    LANG_JA,
    LANG_ZH_TW,
    UI_MODE_STANDARD,
    ZOOM_MAX_SCALE,
)
from src.cutters import (
    ArcMaskItem,
    BrushMaskItem,
    BrushStroke,
    EllipseMaskItem,
    OneCutMaskItem,
    PolygonMaskItem,
    RectMaskItem,
    RegionMaskItem,
)
from src.cutters.one_cut import CropConfirmDialog, _default_one_cut_confirm
from src.exporter import _apply_masks_to_image, export_cropped_image
from src.i18n import install_qt_translations
from src.main_window import MainWindow
from src.widgets.canvas_cache import CanvasTileCache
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
        "cutter_control_mode": CUTTER_CONTROL_CURSOR,
        "ui_mode": UI_MODE_STANDARD,
        "suppress_low_res_prompt": True,
        "suppress_optional_dep_prompt": True,
        "language": LANG_ZH_TW,
    }
    base.update(overrides)
    return base


def _wheel_event(delta_y: int) -> QWheelEvent:
    return QWheelEvent(
        QPointF(100.0, 100.0),
        QPointF(100.0, 100.0),
        QPoint(0, 0),
        QPoint(0, delta_y),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )


def _left_click(widget, local_pt: QPointF):
    widget.mousePressEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            local_pt,
            local_pt,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    widget.mouseReleaseEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            local_pt,
            local_pt,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )


class TestZoomAndMemory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def setUp(self):
        super().setUp()
        save_patcher = patch("src.main_window.SettingsManager.save_settings")
        save_patcher.start()
        self.addCleanup(save_patcher.stop)

    def _create_window(self, vp_w: int = 516, vp_h: int = 416):
        settings = _make_settings()
        with patch("src.main_window.SettingsManager.load_settings", return_value=settings):
            win = MainWindow()
        win._has_checked_startup_resolution = True
        win.resize(900, 650)
        win.show()
        self.app.processEvents()
        win.image_scroll_area.setFixedSize(vp_w, vp_h)
        self.app.processEvents()
        return win

    def test_canvas_tile_cache_lru_eviction_generation_and_iter_rects(self):
        # 每個 16x16 ARGB32 tile = 1024 bytes；上限 2500 bytes 最多容納 2 塊
        cache = CanvasTileCache(tile_size=16, max_bytes=2500)
        self.assertEqual(cache.tile_size, 16)
        self.assertEqual(cache.max_bytes, 2500)
        self.assertEqual(cache.total_bytes, 0)

        t0 = QImage(16, 16, QImage.Format.Format_ARGB32_Premultiplied)
        t1 = QImage(16, 16, QImage.Format.Format_ARGB32_Premultiplied)
        t2 = QImage(16, 16, QImage.Format.Format_ARGB32_Premultiplied)
        self.assertEqual(t0.sizeInBytes(), 1024)

        self.assertTrue(cache.set_generation(("gen", 1)))
        self.assertFalse(cache.set_generation(("gen", 1)))

        cache.put(0, 0, t0)
        cache.put(1, 0, t1)
        self.assertEqual(cache.tile_count, 2)
        self.assertEqual(cache.total_bytes, 2048)

        # 讀取 (0, 0) 使其成為 MRU，再存入 (2, 0) 應逐出 (1, 0)
        self.assertIsNotNone(cache.get(0, 0))
        self.assertEqual(cache.hits, 1)
        cache.put(2, 0, t2)
        self.assertEqual(cache.tile_count, 2)
        self.assertLessEqual(cache.total_bytes, 2500)
        self.assertEqual(cache.evictions, 1)
        self.assertIsNotNone(cache.get(0, 0))
        self.assertIsNone(cache.get(1, 0))
        self.assertEqual(cache.misses, 1)

        # 單塊超過 max_bytes 不應存入快取
        oversize = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
        cache.put(9, 9, oversize)
        self.assertIsNone(cache.get(9, 9))
        self.assertLessEqual(cache.total_bytes, 2500)

        # 世代切換清空快取
        self.assertTrue(cache.set_generation(("gen", 2)))
        self.assertEqual(cache.tile_count, 0)
        self.assertEqual(cache.total_bytes, 0)

        # iter_tile_rects 邊界裁切檢查
        rects = list(cache.iter_tile_rects(QRect(10, 10, 20, 20), bounds_w=25, bounds_h=25))
        self.assertEqual(
            [(c, r, (rc.x(), rc.y(), rc.width(), rc.height())) for c, r, rc in rects],
            [
                (0, 0, (0, 0, 16, 16)),
                (1, 0, (16, 0, 9, 16)),
                (0, 1, (0, 16, 16, 9)),
                (1, 1, (16, 16, 9, 9)),
            ],
        )

    def test_zoom_limits_large_small_tiny_wheel_and_future_max(self):
        win = self._create_window(vp_w=516, vp_h=416)  # L_w=500, L_h=400
        try:
            disp = win.image_display

            # 1. 大於視窗的圖片 (2000x1500)：最小 = 符合視窗 (0.25)，最大 = 400% (4.0)，載入預設符合視窗
            pm_large = QPixmap(2000, 1500)
            pm_large.fill(QColor("#112233"))
            disp.set_pixmap(pm_large)
            self.app.processEvents()
            r_min, s_min, s_max = disp.get_zoom_bounds()
            self.assertAlmostEqual(r_min, 0.25, places=6)
            self.assertAlmostEqual(s_min, 0.25, places=6)
            self.assertAlmostEqual(s_max, ZOOM_MAX_SCALE, places=6)
            self.assertAlmostEqual(disp.zoom_progress, 0.0, places=6)
            self.assertEqual((disp.display_size.width(), disp.display_size.height()), (500, 375))
            self.assertAlmostEqual(disp.get_current_scale(), 0.25, places=6)

            # 滾輪放大到極限 400%，再繼續滾輪應維持 1.0 且短路線不超過上限
            for _ in range(40):
                disp.wheelEvent(_wheel_event(120))
            self.assertAlmostEqual(disp.zoom_progress, 1.0, places=6)
            self.assertAlmostEqual(disp.get_current_scale(), 4.0, places=6)
            self.assertEqual((disp.display_size.width(), disp.display_size.height()), (8000, 6000))
            self.assertIsNone(disp._scaled_pixmap)
            disp.wheelEvent(_wheel_event(120))
            self.assertAlmostEqual(disp.zoom_progress, 1.0, places=6)

            # 滾輪縮小回最小符合視窗 (0.25)
            for _ in range(40):
                disp.wheelEvent(_wheel_event(-120))
            self.assertAlmostEqual(disp.zoom_progress, 0.0, places=6)
            self.assertAlmostEqual(disp.get_current_scale(), 0.25, places=6)
            disp.wheelEvent(_wheel_event(-120))
            self.assertAlmostEqual(disp.zoom_progress, 0.0, places=6)

            # 2. 小於視窗的圖片 (200x150 in 500x400)：最小 = 100% (1.0)，最大 = 400% (4.0)，載入預設為符合視窗 (2.5)
            pm_small = QPixmap(200, 150)
            pm_small.fill(QColor("#224466"))
            disp.set_pixmap(pm_small)
            self.app.processEvents()
            r_min, s_min, s_max = disp.get_zoom_bounds()
            self.assertAlmostEqual(r_min, 2.5, places=6)
            self.assertAlmostEqual(s_min, 1.0, places=6)
            self.assertAlmostEqual(s_max, 4.0, places=6)
            self.assertAlmostEqual(disp.get_current_scale(), 2.5, places=4)

            for _ in range(30):
                disp.wheelEvent(_wheel_event(-120))
            self.assertAlmostEqual(disp.zoom_progress, 0.0, places=6)
            self.assertAlmostEqual(disp.get_current_scale(), 1.0, places=6)
            self.assertEqual((disp.display_size.width(), disp.display_size.height()), (200, 150))

            for _ in range(30):
                disp.wheelEvent(_wheel_event(120))
            self.assertAlmostEqual(disp.zoom_progress, 1.0, places=6)
            self.assertAlmostEqual(disp.get_current_scale(), 4.0, places=6)
            self.assertEqual((disp.display_size.width(), disp.display_size.height()), (800, 600))

            # 3. 極小圖 (40x40 in 500x400, R_min=10.0 > 4.0)：初始自動限制在 400% (160x160)，最小為 100% (40x40)
            pm_tiny = QPixmap(40, 40)
            pm_tiny.fill(QColor("#446688"))
            disp.set_pixmap(pm_tiny)
            self.app.processEvents()
            self.assertAlmostEqual(disp.zoom_progress, 1.0, places=6)
            self.assertAlmostEqual(disp.get_current_scale(), 4.0, places=6)
            self.assertEqual((disp.display_size.width(), disp.display_size.height()), (160, 160))

            # 4. 預留未來 800% / 1600% 擴充能力
            for future_max in (8.0, 16.0):
                disp.max_zoom_scale = future_max
                disp.zoom_progress = 1.0
                disp.update_image()
                self.assertAlmostEqual(disp.get_current_scale(), future_max, places=6)
                self.assertEqual(
                    (disp.display_size.width(), disp.display_size.height()),
                    (int(40 * future_max), int(40 * future_max)),
                )
        finally:
            win.close()

    def test_original_image_coordinates_and_cutters_at_400_and_1600_percent(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_path = os.path.join(tmpdir, "grid.png")
            export_dir = os.path.join(tmpdir, "out")
            os.makedirs(export_dir, exist_ok=True)

            # 建立 30x30 圖片並在 (5, 7) ~ (12, 14) 填入不同像素色，驗證高倍率下精準點擊與導出
            img = create_solid_image(30, 30, "#102030")
            img.setPixelColor(5, 7, QColor("#ff0000"))
            img.setPixelColor(12, 14, QColor("#00ff00"))
            self.assertTrue(img.save(src_path, "PNG"))

            win = self._create_window(vp_w=216, vp_h=216)
            try:
                disp = win.image_display
                win.load_folder(tmpdir, show_empty_warning=False)
                win.on_export_folder_changed(export_dir)
                disp.zoom_progress = 1.0
                disp.update_image()
                self.app.processEvents()
                self.assertAlmostEqual(disp.get_current_scale(), 4.0, places=6)

                # 1. 同一原圖像素 (5, 7) 在 400% 下佔 [28, 32) x [36, 40)，內部各角點擊皆對應 (5, 7)
                for offset_x, offset_y in ((0.1, 0.1), (2.0, 2.0), (3.9, 3.9)):
                    pt = disp._widget_to_image_point(QPointF(8.0 + 5 * 4.0 + offset_x, 8.0 + 7 * 4.0 + offset_y))
                    self.assertEqual(pt, QPoint(5, 7))

                # 2. SELECT_BOX 在 400% 下點擊並導出，應精準輸出 8x8 原圖像素區域
                win.on_radial_action("select_box")
                _left_click(disp, QPointF(8.0 + 5 * 4.0 + 3.5, 8.0 + 7 * 4.0 + 3.5))   # (5, 7)
                _left_click(disp, QPointF(8.0 + 12 * 4.0 + 0.5, 8.0 + 14 * 4.0 + 0.5)) # (12, 14)
                self.assertTrue(win.state.is_normal)
                self.assertEqual(win.state.crop_topleft, QPoint(5, 7))
                self.assertEqual(win.state.crop_bottomright, QPoint(12, 14))

                win.on_crop_export_clicked()
                exported = os.listdir(export_dir)
                self.assertEqual(len(exported), 1)
                out_img = QImage(os.path.join(export_dir, exported[0]))
                self.assertEqual((out_img.width(), out_img.height()), (8, 8))
                self.assertEqual(out_img.pixelColor(0, 0).name(), "#ff0000")
                self.assertEqual(out_img.pixelColor(7, 7).name(), "#00ff00")

                # 3. 各裁切器於 400% 操作皆以原圖片座標記錄
                # RectCutter
                win.on_radial_action("rect_cutter")
                rect_c = win.state.active_cutter
                _left_click(disp, QPointF(8.0 + 2 * 4.0 + 2.0, 8.0 + 3 * 4.0 + 2.0))
                _left_click(disp, QPointF(8.0 + 6 * 4.0 + 2.0, 8.0 + 8 * 4.0 + 2.0))
                self.assertEqual(rect_c.build_mask(win._canvas_context).rect, (2, 3, 5, 6))
                win.exit_to_normal_mode()

                # EllipseCutter
                win.on_radial_action("ellipse_cutter")
                ell_c = win.state.active_cutter
                _left_click(disp, QPointF(8.0 + 4 * 4.0 + 1.0, 8.0 + 4 * 4.0 + 1.0))
                _left_click(disp, QPointF(8.0 + 10 * 4.0 + 3.0, 8.0 + 12 * 4.0 + 3.0))
                self.assertEqual(ell_c.build_mask(win._canvas_context).rect, (4, 4, 7, 9))
                win.exit_to_normal_mode()

                # PolygonCutter
                win.on_radial_action("polygon_cutter")
                poly_c = win.state.active_cutter
                for ix, iy in ((1, 1), (9, 1), (9, 9)):
                    _left_click(disp, QPointF(8.0 + ix * 4.0 + 2.0, 8.0 + iy * 4.0 + 2.0))
                poly_c.close_draft(win._canvas_context)
                self.assertEqual(poly_c.build_mask(win._canvas_context).points, ((1, 1), (9, 1), (9, 9)))
                win.exit_to_normal_mode()

                # OneCutCutter
                win.on_radial_action("one_cut")
                one_c = win.state.active_cutter
                _left_click(disp, QPointF(8.0 + 0 * 4.0 + 1.0, 8.0 + 10 * 4.0 + 1.0))
                _left_click(disp, QPointF(8.0 + 20 * 4.0 + 1.0, 8.0 + 10 * 4.0 + 1.0))
                self.assertEqual(one_c.p1, QPoint(0, 10))
                self.assertEqual(one_c.p2, QPoint(20, 10))
                one_c.mouse_pos = QPoint(10, 20)
                self.assertIsNotNone(one_c.build_mask(win._canvas_context))
                win.exit_to_normal_mode()

                # ArcCutter
                win.on_radial_action("arc_cutter")
                arc_c = win.state.active_cutter
                _left_click(disp, QPointF(8.0 + 2 * 4.0 + 1.0, 8.0 + 15 * 4.0 + 1.0))
                _left_click(disp, QPointF(8.0 + 20 * 4.0 + 1.0, 8.0 + 15 * 4.0 + 1.0))
                _left_click(disp, QPointF(8.0 + 11 * 4.0 + 1.0, 8.0 + 22 * 4.0 + 1.0))
                arc_mask = arc_c.build_mask(win._canvas_context)
                self.assertIsNotNone(arc_mask)
                self.assertEqual(arc_mask.p1, (2.0, 15.0))
                self.assertEqual(arc_mask.p2, (20.0, 15.0))
                win.exit_to_normal_mode()

                # BrushCutter
                win.on_radial_action("brush_cutter")
                brush_c = win.state.active_cutter
                _left_click(disp, QPointF(8.0 + 14 * 4.0 + 3.5, 8.0 + 16 * 4.0 + 3.5))
                brush_mask = brush_c.build_mask(win._canvas_context)
                self.assertEqual(brush_mask.strokes[0].points, ((14, 16),))
                win.exit_to_normal_mode()

                # MagicWandCutter（點選原圖 (5, 7) 紅點，即使放大至 400% 仍僅選中該單像素）
                win.on_radial_action("magic_wand")
                wand_c = win.state.active_cutter
                _left_click(disp, QPointF(8.0 + 5 * 4.0 + 3.8, 8.0 + 7 * 4.0 + 3.8))
                wand_mask = wand_c.build_mask(win._canvas_context)
                self.assertEqual(wand_mask.bbox, (5, 7, 1, 1))
                win.exit_to_normal_mode()

                # 4. 1600% 驗證：單像素 (5, 7) 佔 16x16 區塊內仍精準映射
                disp.max_zoom_scale = 16.0
                disp.zoom_progress = 1.0
                disp.update_image()
                self.assertAlmostEqual(disp.get_current_scale(), 16.0, places=6)
                self.assertEqual(
                    disp._widget_to_image_point(QPointF(8.0 + 5 * 16.0 + 15.9, 8.0 + 7 * 16.0 + 15.9)),
                    QPoint(5, 7),
                )
            finally:
                win.close()

    def test_large_image_memory_budget_at_400_800_1600_percent_and_all_masks(self):
        win = self._create_window(vp_w=516, vp_h=416)
        try:
            disp = win.image_display
            # 4000x3000 圖片（400% = 16000x12000，1600% = 64000x48000，未分塊將佔用數 GB）
            large_pm = QPixmap(4000, 3000)
            large_pm.fill(QColor("#225588"))
            disp.set_pixmap(large_pm)
            self.app.processEvents()

            # 套用涵蓋所有裁切器的遮罩（含反選 invert=True 與跨全圖大筆刷）
            masks = [
                RectMaskItem(rect=(100, 100, 500, 500), invert=False, transparent=True, color="#ffffff"),
                RectMaskItem(rect=(20, 20, 3960, 2960), invert=True, transparent=False, color="#111111"),
                EllipseMaskItem(rect=(800, 600, 400, 400), invert=True, transparent=True, color="#ffffff"),
                PolygonMaskItem(
                    points=((200, 200), (3800, 200), (3800, 2800), (200, 2800)),
                    invert=True,
                    transparent=False,
                    color="#334455",
                ),
                OneCutMaskItem(line=(1.0, -1.0, 0.0), side=1.0, transparent=False, color="#445566"),
                ArcMaskItem(p1=(300.0, 300.0), p2=(1200.0, 300.0), arc1_ratio=(0.5, 0.6), invert=True, transparent=True),
                BrushMaskItem(
                    strokes=(
                        BrushStroke(points=((50, 50), (3950, 2950)), size=40, shape=BRUSH_SHAPE_ROUND),
                    ),
                    image_size=(4000, 3000),
                    transparent=True,
                ),
                RegionMaskItem(bbox=(10, 10, 4, 4), mask_data=b"\x01" * 16, transparent=False, color="#ff00ff"),
            ]
            win.state.applied_masks.extend(masks)

            for target_max, expected_w, expected_h in (
                (4.0, 16000, 12000),
                (8.0, 32000, 24000),
                (16.0, 64000, 48000),
            ):
                disp.max_zoom_scale = target_max
                disp.zoom_progress = 1.0
                disp.update_image()
                self.assertEqual((disp.display_size.width(), disp.display_size.height()), (expected_w, expected_h))
                self.assertIsNone(disp._scaled_pixmap)

            # 在 1600% 下啟用透明預覽遮罩並平移渲染超過 40 塊不同位置，確認快取嚴格維持有界並觸發 LRU 逐出
            win.on_radial_action("rect_cutter")
            rect_c = win.state.active_cutter
            rect_c.topleft = QPoint(1000, 1000)
            rect_c.bottomright = QPoint(2500, 2000)
            rect_c.phase = 2
            win.state.set_mask_style("#ffffff", True)

            vp_target = QImage(500, 400, QImage.Format.Format_ARGB32_Premultiplied)
            for idx in range(45):
                col_offset = (idx % 9) * CANVAS_TILE_SIZE
                row_offset = (idx // 9) * CANVAS_TILE_SIZE
                vp_target.fill(Qt.GlobalColor.transparent)
                p = QPainter(vp_target)
                p.translate(-float(col_offset), -float(row_offset))
                dirty = QRect(col_offset, row_offset, 500, 400)
                p.setClipRect(QRectF(dirty))
                disp._paint_transparent_preview(p, dirty, 16.0, rect_c.build_mask(win._canvas_context), 178)
                p.end()
                self.assertLessEqual(disp._tile_cache.total_bytes, CANVAS_TILE_CACHE_MAX_BYTES)

            self.assertGreater(disp._tile_cache.evictions, 0)
            self.assertLessEqual(disp._tile_cache.total_bytes, CANVAS_TILE_CACHE_MAX_BYTES)

            # 實際對 widget 執行局部 repaint（模擬 viewport 顯示），確認快速完成且無記憶體爆增
            render_pm = QPixmap(516, 416)
            disp.render(render_pm, QPoint(0, 0), QRegion(disp.rect().intersected(QRect(16000, 12000, 516, 416))))
            self.assertLessEqual(disp._tile_cache.total_bytes, CANVAS_TILE_CACHE_MAX_BYTES)
        finally:
            win.close()

    def test_brush_mask_tiling_parity_and_large_span_at_1600_percent(self):
        # 1. 小圖分塊渲染與單次渲染像素結果完全一致
        mask_small = BrushMaskItem(
            strokes=(
                BrushStroke(points=((2, 2), (24, 18), (40, 8)), size=7, shape=BRUSH_SHAPE_ROUND),
                BrushStroke(points=((10, 12), (28, 12)), size=6, shape=BRUSH_SHAPE_SQUARE),
                BrushStroke(points=((18, 12), (22, 16)), size=4, shape=BRUSH_SHAPE_ROUND, eraser=True),
            ),
            image_size=(48, 32),
            transparent=False,
            color="#10b981",
        )

        img_single = create_solid_image(110, 80, "#1e293b")
        p1 = QPainter(img_single)
        mask_small.draw(p1, alpha=180, scale=2.0, margin_offset=4.0)
        p1.end()

        img_tiled = create_solid_image(110, 80, "#1e293b")
        with patch("src.cutters.brush_cutter.BRUSH_MASK_TILE_SIZE", 17):
            p2 = QPainter(img_tiled)
            mask_small.draw(p2, alpha=180, scale=2.0, margin_offset=4.0)
            p2.end()

        self.assertEqual(img_single, img_tiled)

        # 2. 4000x3000 跨全圖筆刷於 scale=16.0 下僅繪製 512x512 裁切視口，能快速精準完成
        huge_brush = BrushMaskItem(
            strokes=(
                BrushStroke(points=((0, 0), (3999, 2999)), size=20, shape=BRUSH_SHAPE_SQUARE),
            ),
            image_size=(4000, 3000),
            transparent=False,
            color="#ef4444",
        )
        vp = create_solid_image(512, 512, "#000000")
        pv = QPainter(vp)
        # 對準 (2000, 1500) 附近（斜線經過點），在 scale=16.0 下位於 (32000, 24000)
        pv.translate(-31744.0, -23744.0)
        pv.setClipRect(QRectF(31744.0, 23744.0, 512.0, 512.0))
        huge_brush.draw(pv, alpha=255, scale=16.0, margin_offset=0.0)
        pv.end()
        # 斜線上點 (2000, 1500) 在 vp 中位於 (32008 - 31744, 24008 - 23744) = (264, 264)
        self.assertEqual(vp.pixelColor(264, 264).name(), "#ef4444")
        # 遠離斜線角落 (0, 500) 應保持未繪製
        self.assertEqual(vp.pixelColor(0, 500).name(), "#000000")

    def test_dialogs_translators_and_close_cleanup_do_not_leak(self):
        win = self._create_window(vp_w=516, vp_h=416)
        try:
            self.app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            base_children = len(win.children())

            # 1. 重複開啟並關閉各類 Modal QDialog，不應在 MainWindow.children() 累積殘留
            with patch("src.main_window.HelpWizardDialog.exec", return_value=QDialog.DialogCode.Rejected):
                for _ in range(5):
                    win.open_help_dialog()
            with patch("src.main_window.SettingsDialog.exec", return_value=QDialog.DialogCode.Rejected):
                for _ in range(5):
                    win.open_settings_dialog()
            win.state.select_full_image(100, 100)
            with patch("src.main_window.RemoveSelectionConfirmDialog.exec", return_value=QDialog.DialogCode.Rejected):
                for _ in range(5):
                    win.confirm_remove_selection()
            with patch("src.main_window.ClearAllCropsConfirmDialog.exec", return_value=QDialog.DialogCode.Rejected):
                for _ in range(5):
                    win.confirm_clear_all_masks()
            with patch.object(win, "_get_current_screen_logical_size", return_value=(800, 600)), \
                 patch("src.main_window.LowResolutionPromptDialog.exec", return_value=QDialog.DialogCode.Rejected):
                for _ in range(5):
                    win._check_startup_low_resolution_prompt()
            with patch("src.cutters.one_cut.CropConfirmDialog.exec", return_value=QDialog.DialogCode.Rejected):
                for _ in range(5):
                    _default_one_cut_confirm(win)

            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.app.processEvents()
            self.assertEqual(len(win.children()), base_children)

            # 2. 重複切換語系不應累積 QTranslator
            for lang in (LANG_ZH_TW, LANG_EN, LANG_JA) * 4:
                install_qt_translations(self.app, lang)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.app.processEvents()
            self.assertLessEqual(len(self.app.findChildren(QTranslator)), 1)

            # 3. 關閉視窗時應完整清理活躍裁切器、計時器、浮動面板與畫布快取
            pm = QPixmap(120, 120)
            pm.fill(QColor("#334455"))
            win.image_display.set_pixmap(pm)
            win.state.add_mask(RectMaskItem(rect=(10, 10, 20, 20)))

            wand = win.cutter_registry.get("magic_wand")
            win.enter_cutter(wand)
            wand.on_left_click(win._canvas_context, QPointF(20.0, 20.0), QPoint(20, 20))
            self.assertIsNotNone(wand._option_widget)

            lasso = win.cutter_registry.get("magnetic_lasso")
            if lasso is not None and lasso.is_available():
                win.exit_to_normal_mode()
                win.enter_cutter(lasso)
                self.assertIsNotNone(lasso._viewport_debounce_timer)
                self.assertIsNotNone(lasso._option_widget)
        finally:
            win.close()

        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

        self.assertIsNone(win.state.active_cutter)
        self.assertEqual(len(win.state.applied_masks), 0)
        self.assertEqual(len(win.state.redo_stack), 0)
        self.assertIsNone(win.state.temp_image)
        self.assertIsNone(win.image_display.original_pixmap)
        for cutter in win.cutter_registry.all_cutters():
            self.assertIsNone(getattr(cutter, "_debounce_timer", None))
            self.assertIsNone(getattr(cutter, "_viewport_debounce_timer", None))
            self.assertIsNone(getattr(cutter, "_option_widget", None))
            self.assertIsNone(getattr(cutter, "_control_widget", None))

    def test_canvas_context_sample_composited_image_and_region_parity(self):
        win = self._create_window(vp_w=320, vp_h=240)
        try:
            # 基底圖含漸層色塊
            base = create_solid_image(120, 90, "#1e293b")
            p = QPainter(base)
            p.fillRect(10, 10, 60, 50, QColor("#38bdf8"))
            p.fillRect(70, 30, 40, 45, QColor("#f59e0b"))
            p.end()

            win.state.set_temp_image(base)
            ctx = win._canvas_context

            # 1. 無遮罩時：sample_composited_image() 淺層共用不修改原 temp_image，sample_composited_region() 精準一致
            full_no_mask = ctx.sample_composited_image()
            self.assertEqual(full_no_mask, base)
            full_no_mask.setPixelColor(0, 0, QColor("#00ff00"))
            self.assertEqual(win.state.temp_image.pixelColor(0, 0).name(), "#1e293b")

            roi = QRect(25, 15, 70, 55)
            self.assertEqual(ctx.sample_composited_region(roi), base.copy(roi))
            self.assertEqual(
                ctx.sample_composited_region(QRect(-10, -5, 40, 30)),
                base.copy(QRect(0, 0, 30, 25)),
            )
            self.assertIsNone(ctx.sample_composited_region(QRect(500, 500, 20, 20)))

            # 2. 混合各類遮罩（含 invert=True、BrushMaskItem、RegionMaskItem）後，局部與全圖裁切逐像素完全一致
            region_raw = bytearray(12 * 10)
            for y in range(10):
                for x in range(12):
                    if (x + y) % 2 == 0:
                        region_raw[y * 12 + x] = 1
            win.state.applied_masks.extend(
                [
                    RectMaskItem(rect=(15, 15, 50, 40), invert=False, transparent=True),
                    PolygonMaskItem(
                        points=((30, 10), (105, 10), (105, 75), (30, 75)),
                        invert=True,
                        transparent=False,
                        color="#0f172a",
                    ),
                    BrushMaskItem(
                        strokes=(BrushStroke(points=((20, 40), (95, 45)), size=8, shape=BRUSH_SHAPE_ROUND),),
                        image_size=(120, 90),
                        transparent=True,
                    ),
                    RegionMaskItem(bbox=(50, 35, 12, 10), mask_data=bytes(region_raw), transparent=False, color="#10b981"),
                ]
            )

            full_masked = ctx.sample_composited_image()
            for test_rect in (
                QRect(0, 0, 120, 90),
                QRect(20, 18, 65, 50),
                QRect(60, 40, 80, 60),
            ):
                clipped = test_rect.intersected(QRect(0, 0, 120, 90))
                self.assertEqual(ctx.sample_composited_region(test_rect), full_masked.copy(clipped))
        finally:
            win.close()

    def test_export_cropped_image_applies_masks_on_local_crop_only(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_img = create_solid_image(160, 120, "#1e293b")
            p = QPainter(src_img)
            p.fillRect(20, 20, 100, 70, QColor("#38bdf8"))
            p.end()
            png_src = os.path.join(tmpdir, "src.png")
            jpg_src = os.path.join(tmpdir, "src.jpg")
            self.assertTrue(src_img.save(png_src, "PNG"))
            self.assertTrue(src_img.save(jpg_src, "JPEG", 100))

            region_raw = bytearray(24 * 18)
            for y in range(18):
                for x in range(24):
                    if (x + y) % 2 == 0:
                        region_raw[y * 24 + x] = 1

            # 1. 含 6 類遮罩 + 軸對齊 OneCut（應與全圖合成後裁切逐像素 100% 一致）
            exact_masks = [
                RectMaskItem(rect=(10, 10, 40, 30), invert=False, transparent=True),
                RectMaskItem(rect=(15, 15, 120, 90), invert=True, transparent=False, color="#0f172a"),
                EllipseMaskItem(rect=(30, 25, 60, 45), invert=False, transparent=False, color="#ef4444"),
                EllipseMaskItem(rect=(12, 12, 130, 95), invert=True, transparent=True),
                PolygonMaskItem(
                    points=((35, 30), (115, 35), (100, 95), (30, 85)),
                    invert=False,
                    transparent=False,
                    color="#22c55e",
                ),
                OneCutMaskItem(line=(0.0, -1.0, 90.0), side=-1.0, transparent=False, color="#3b82f6"),  # y > 90
                ArcMaskItem(p1=(30.0, 40.0), p2=(120.0, 55.0), arc1_ratio=(0.5, 0.4), transparent=True),
                ArcMaskItem(
                    p1=(25.0, 25.0),
                    p2=(130.0, 90.0),
                    arc1_ratio=(0.5, 0.3),
                    curve_mode="circular",
                    invert=True,
                    transparent=False,
                    color="#a855f7",
                ),
                BrushMaskItem(
                    strokes=(BrushStroke(points=((20, 20), (135, 95)), size=10, shape=BRUSH_SHAPE_ROUND),),
                    image_size=(160, 120),
                    transparent=True,
                ),
                RegionMaskItem(
                    bbox=(55, 45, 24, 18),
                    mask_data=bytes(region_raw),
                    transparent=False,
                    color="#f59e0b",
                ),
            ]

            export_dir = os.path.join(tmpdir, "out")
            os.makedirs(export_dir, exist_ok=True)
            crop_p1 = QPoint(25, 20)
            crop_p2 = QPoint(99, 74)  # 75 x 55
            crop_rect = QRect(25, 20, 75, 55)

            seen_sizes: list[tuple[int, int]] = []

            def _spy_apply(image, applied_masks, *, offset=None):
                seen_sizes.append((image.width(), image.height()))
                return _apply_masks_to_image(image, applied_masks, offset=offset)

            with patch("src.exporter._apply_masks_to_image", side_effect=_spy_apply):
                # base_image + PNG 局部裁切
                out_base_png, _ = export_cropped_image(
                    source_path=png_src,
                    p1=crop_p1,
                    p2=crop_p2,
                    applied_masks=exact_masks,
                    export_folder=export_dir,
                    export_format=EXPORT_FORMAT_PNG,
                    base_image=src_img,
                )
                # source_path + PNG 局部裁切
                out_disk_png, _ = export_cropped_image(
                    source_path=png_src,
                    p1=crop_p1,
                    p2=crop_p2,
                    applied_masks=exact_masks,
                    export_folder=export_dir,
                    export_format=EXPORT_FORMAT_PNG,
                    base_image=None,
                )
                # JPEG 原格式（含透明遮罩合成 fallback_bg_color）
                out_jpg, _ = export_cropped_image(
                    source_path=jpg_src,
                    p1=crop_p1,
                    p2=crop_p2,
                    applied_masks=exact_masks,
                    export_folder=export_dir,
                    export_format=EXPORT_FORMAT_ORIGINAL,
                    fallback_bg_color="#123456",
                    base_image=None,
                )

            # 驗證每次 _apply_masks_to_image 僅收到局部裁切尺寸 (75, 55) 而非全圖 (160, 120)
            self.assertEqual(seen_sizes, [(75, 55), (75, 55), (75, 55)])

            expected_full = _apply_masks_to_image(src_img.copy(), exact_masks)
            expected_crop = expected_full.copy(crop_rect)
            self.assertEqual(QImage(out_base_png).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied), expected_crop)
            self.assertEqual(QImage(out_disk_png).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied), expected_crop)
            self.assertFalse(QImage(out_jpg).hasAlphaChannel())

            # 2. 斜線 OneCutMaskItem 局部與全圖裁切（僅允許斜線反鋸齒覆蓋度差異 <= 2）
            diag_masks = [OneCutMaskItem(line=(1.0, -1.3, 15.0), side=1.0, transparent=False, color="#3b82f6")]
            out_diag, _ = export_cropped_image(
                source_path=png_src,
                p1=crop_p1,
                p2=crop_p2,
                applied_masks=diag_masks,
                export_folder=export_dir,
                export_format=EXPORT_FORMAT_PNG,
                base_image=src_img,
            )
            diag_expected = _apply_masks_to_image(src_img.copy(), diag_masks).copy(crop_rect)
            diag_actual = QImage(out_diag).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            max_diff = 0
            for y in range(crop_rect.height()):
                for x in range(crop_rect.width()):
                    c1 = diag_expected.pixelColor(x, y)
                    c2 = diag_actual.pixelColor(x, y)
                    d = max(
                        abs(c1.red() - c2.red()),
                        abs(c1.green() - c2.green()),
                        abs(c1.blue() - c2.blue()),
                        abs(c1.alpha() - c2.alpha()),
                    )
                    if d > max_diff:
                        max_diff = d
            self.assertLessEqual(max_diff, 2)

    def test_ten_layer_large_region_masks_undo_redo_stay_compressed(self):
        win = self._create_window(vp_w=320, vp_h=240)
        try:
            # 建立 10 筆 4000x3000 區域遮罩並執行 Undo/Redo，驗證總壓縮儲存極小
            raw_size = 4000 * 3000
            if hasattr(RegionMaskItem, "from_mask_array"):
                try:
                    import numpy as np

                    arr = np.zeros((3000, 4000), dtype=np.uint8)
                    for i in range(10):
                        arr.fill(0)
                        arr[200 + i * 50 : 1800 + i * 50, 300 + i * 40 : 2800 + i * 40] = 1
                        win.state.add_mask(RegionMaskItem.from_mask_array(bbox=(0, 0, 4000, 3000), mask_arr=arr))
                except ImportError:
                    win.state.add_mask(RegionMaskItem(bbox=(0, 0, 4000, 3000), mask_data=b"\x01" * raw_size))

            for _ in range(5):
                self.assertTrue(win.state.undo_last_mask())
            for _ in range(3):
                self.assertTrue(win.state.redo_last_mask())

            all_items = list(win.state.applied_masks) + list(win.state.redo_stack)
            total_compressed = sum(m.compressed_nbytes for m in all_items if isinstance(m, RegionMaskItem))
            self.assertGreater(len(all_items), 0)
            self.assertLess(total_compressed, 5 * 1024 * 1024)
        finally:
            win.close()


if __name__ == "__main__":
    unittest.main()
