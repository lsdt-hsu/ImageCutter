import os
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QPainter, QPixmap

from src.constants import (
    CUTTER_CONTROL_CURSOR,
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
    LANG_ZH_TW,
    MAGNETIC_LASSO_NORMAL_MAX_PIXELS,
    MAGNETIC_LASSO_PRECISION_MAX_PIXELS,
    UI_MODE_STANDARD,
)
from src.cutters import LassoSegment, MagneticLassoCutter, PolygonMaskItem, create_default_cutter_registry
from src.cutters.magnetic_lasso_cutter import (
    HAS_MAGNETIC_LASSO_DEPS,
    SEGMENT_MODE_NORMAL,
    SEGMENT_MODE_PRECISION,
    SEGMENT_MODE_STRAIGHT,
    _MagneticScissorsEngine,
    _extract_cv_contour_xy_pairs,
    compute_normal_work_size,
    compute_precision_roi,
    prepare_bgr_for_scissors,
    simplify_contour_points,
)
from src.editor_state import ToolMode
from src.exporter import export_cropped_image
from src.main_window import MainWindow
from src.settings_manager import SettingsManager
from tests.helpers import FakeCanvasContext, ensure_qapp

if HAS_MAGNETIC_LASSO_DEPS:
    import numpy as np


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
        "magnetic_lasso_sensitivity": 50,
        "cutter_control_mode": CUTTER_CONTROL_CURSOR,
        "ui_mode": UI_MODE_STANDARD,
        "suppress_low_res_prompt": True,
        "suppress_optional_dep_prompt": True,
        "language": LANG_ZH_TW,
    }
    base.update(overrides)
    return base


def _create_box_image(width: int = 160, height: int = 160) -> QImage:
    """建立黑底白色正方塊（30..129）測試影像，便於驗證邊緣吸附。"""
    img = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor("#101010"))
    p = QPainter(img)
    p.fillRect(30, 30, 100, 100, QColor("#f5f5f5"))
    p.end()
    return img


class TestMagneticLassoAlgorithms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def test_work_size_and_precision_roi_calculation(self):
        # 小圖不降採樣
        w, h, down = compute_normal_work_size(800, 600)
        self.assertEqual((w, h, down), (800, 600, False))

        # 超過 1.2MP 或長邊超過 1600 時等比例降採樣
        w2, h2, down2 = compute_normal_work_size(2400, 1800)
        self.assertTrue(down2)
        self.assertLessEqual(w2 * h2, MAGNETIC_LASSO_NORMAL_MAX_PIXELS + 2000)
        self.assertLessEqual(max(w2, h2), 1600)

        # 精確 ROI 外擴 Padding 並夾限至原圖範圍
        roi, rw, rh = compute_precision_roi(2000, 1500, QRect(10, 20, 200, 150), padding=32)
        self.assertEqual(roi, QRect(0, 0, 242, 202))
        self.assertEqual((rw, rh), (242, 202))

        # 超高解析度保護（超過 2MP 時縮小工作尺寸）
        roi_big, bw, bh = compute_precision_roi(4000, 3000, QRect(0, 0, 3500, 2500), padding=0)
        self.assertEqual(roi_big, QRect(0, 0, 3500, 2500))
        self.assertLessEqual(bw * bh, MAGNETIC_LASSO_PRECISION_MAX_PIXELS + 5000)

    def test_simplify_contour_points_preserves_endpoints(self):
        # 共線長線段應被有效簡化，但精確保留起點與終點
        pts = [(10, 10 + i) for i in range(50)]
        simplified = simplify_contour_points(pts, epsilon=0.75)
        self.assertEqual(simplified[0], (10, 10))
        self.assertEqual(simplified[-1], (10, 59))
        self.assertLess(len(simplified), len(pts))

        # 重複點與短點列不報錯
        self.assertEqual(simplify_contour_points([(5, 5), (5, 5), (8, 9)]), ((5, 5), (8, 9)))

    @unittest.skipUnless(HAS_MAGNETIC_LASSO_DEPS, "OpenCV IntelligentScissorsMB unavailable")
    def test_transparent_preprocessing_clears_alpha_zero_noise(self):
        # 建立透明背景中帶雜色 RGB（例如 (255, 0, 0, 0) 與 (0, 255, 0, 0)），中央為灰方塊
        rgba = np.zeros((80, 80, 4), dtype=np.uint8)
        rgba[:, :40, :3] = [255, 0, 0]  # alpha == 0 雜色
        rgba[:, 40:, :3] = [0, 255, 0]  # alpha == 0 雜色
        rgba[20:60, 20:60] = [128, 128, 128, 255]

        bgr = prepare_bgr_for_scissors(rgba)
        # 原本 alpha==0 左右兩側雜色應已全部被清除成統一的高對比底色
        self.assertTrue(np.array_equal(bgr[5, 5], bgr[5, 75]))
        # 中央不透明方塊與底色應有強烈對比
        diff = int(abs(int(bgr[40, 40, 0]) - int(bgr[5, 5, 0])))
        self.assertGreater(diff, 80)

    @unittest.skipUnless(HAS_MAGNETIC_LASSO_DEPS, "OpenCV IntelligentScissorsMB unavailable")
    def test_engine_boundary_clamp_and_tiny_images(self):
        # 1x1 與 2x2 極小影像不應拋出例外
        for sz in (1, 2):
            tiny = QImage(sz, sz, QImage.Format.Format_ARGB32_Premultiplied)
            tiny.fill(QColor("#336699"))
            eng = _MagneticScissorsEngine(50)
            self.assertTrue(eng.load_image(tiny))
            self.assertTrue(eng.build_normal_map((-10, 999)))
            c = eng.get_normal_contour((500, -5))
            self.assertGreaterEqual(len(c), 1)
            for x, y in c:
                self.assertTrue(0 <= x < sz and 0 <= y < sz)

        # 高對比方塊影像應沿邊界 (y=30) 吸附
        box_img = _create_box_image(160, 160)
        eng2 = _MagneticScissorsEngine(60)
        self.assertTrue(eng2.load_image(box_img))
        self.assertTrue(eng2.build_normal_map((30, 30)))
        c2 = eng2.get_normal_contour((129, 30))
        self.assertEqual(c2[0], (30, 30))
        self.assertEqual(c2[-1], (129, 30))
        # 中段點應貼近上邊緣 y=30
        mid_y = c2[len(c2) // 2][1]
        self.assertLessEqual(abs(mid_y - 30), 3)

    @unittest.skipUnless(HAS_MAGNETIC_LASSO_DEPS, "OpenCV IntelligentScissorsMB unavailable")
    def test_chunked_prepare_bgr_matches_float64_reference(self):
        import cv2

        # 奇數寬高 37x29，涵蓋全不透明、半透明漸層與全透明雜訊
        rng = np.random.default_rng(42)
        rgba_grad = rng.integers(0, 256, size=(29, 37, 4), dtype=np.uint8)
        rgba_grad[:, :10, 3] = 255
        rgba_grad[:, 10:20, 3] = 0
        rgba_opaque = rgba_grad.copy()
        rgba_opaque[:, :, 3] = 255
        rgba_all_trans = rgba_grad.copy()
        rgba_all_trans[:, :, 3] = 0

        def _ref_bgr(arr):
            alpha = arr[:, :, 3]
            if bool(np.all(alpha == 255)):
                return cv2.cvtColor(arr[:, :, :3], cv2.COLOR_RGB2BGR)
            opaque = alpha > 0
            mean_rgb = arr[:, :, :3][opaque].mean(axis=0) if np.any(opaque) else np.array([128.0, 128.0, 128.0])
            bg = np.array([240.0 if float(c) < 128.0 else 16.0 for c in mean_rgb], dtype=np.float64)
            a = (alpha.astype(np.float64) / 255.0)[:, :, None]
            blended = np.clip(np.round(arr[:, :, :3].astype(np.float64) * a + bg * (1.0 - a)), 0, 255).astype(np.uint8)
            return cv2.cvtColor(blended, cv2.COLOR_RGB2BGR)

        with patch("src.cutters.magnetic_lasso_cutter._LASSO_CHUNK_MAX_PIXELS", 64):
            for sample in (rgba_grad, rgba_opaque, rgba_all_trans):
                got = prepare_bgr_for_scissors(sample)
                expected = _ref_bgr(sample)
                self.assertTrue(np.array_equal(got, expected))

    @unittest.skipUnless(HAS_MAGNETIC_LASSO_DEPS, "OpenCV IntelligentScissorsMB unavailable")
    def test_engine_no_full_bgr_lazy_normal_rebuild_and_roi_sampler(self):
        # 2000x1400 觸發一般模式降採樣，驗證無 _full_bgr、精確模式釋放與延遲重建
        big = QImage(2000, 1400, QImage.Format.Format_ARGB32_Premultiplied)
        big.fill(QColor("#102030"))
        p = QPainter(big)
        p.fillRect(400, 300, 1000, 700, QColor("#f8fafc"))
        p.end()

        # 1. 有 roi_sampler（模擬主視窗局部取樣）
        sampled_rects: list[QRect] = []

        def _roi_sampler(rect: QRect) -> QImage:
            sampled_rects.append(QRect(rect))
            return big.copy(rect)

        eng = _MagneticScissorsEngine(50)
        self.assertTrue(eng.load_image(big, roi_sampler=_roi_sampler))
        self.assertFalse(hasattr(eng, "_full_bgr"))
        self.assertIsNone(eng._fallback_source_image)
        self.assertTrue(eng.normal_is_downscaled)
        self.assertIsNotNone(eng._normal_tool)
        self.assertTrue(eng.build_normal_map((400, 300)))

        # 進入精確模式 -> 應釋放 _normal_tool 並只透過 roi_sampler 取局部區域
        self.assertTrue(eng.prepare_precision_roi(QRect(350, 250, 400, 300)))
        self.assertEqual(len(sampled_rects), 1)
        self.assertIsNone(eng._normal_tool)
        self.assertIsNotNone(eng._prec_tool)
        self.assertTrue(eng.build_precision_map((400, 300)))
        eng.set_sensitivity(65)
        self.assertIsNone(eng._normal_tool)
        self.assertIsNotNone(eng._prec_tool)

        # 切回一般模式 -> 釋放精確緩衝並於 build_normal_map 時延遲重建 _normal_tool
        eng.clear_precision()
        self.assertIsNone(eng._prec_tool)
        self.assertIsNone(eng._prec_bgr)
        self.assertTrue(eng.build_normal_map((400, 300)))
        self.assertIsNotNone(eng._normal_tool)
        eng.set_sensitivity(75)
        self.assertIsNotNone(eng._normal_tool)

        # 2. 無 roi_sampler 獨立呼叫（相容路徑）
        eng_standalone = _MagneticScissorsEngine(50)
        self.assertTrue(eng_standalone.load_image(big))
        self.assertIsNotNone(eng_standalone._fallback_source_image)
        self.assertTrue(eng_standalone.prepare_precision_roi(QRect(350, 250, 400, 300)))
        self.assertTrue(eng_standalone.build_precision_map((400, 300)))
        eng_standalone.clear()
        self.assertIsNone(eng_standalone._fallback_source_image)

    @unittest.skipUnless(HAS_MAGNETIC_LASSO_DEPS, "OpenCV IntelligentScissorsMB unavailable")
    def test_extract_cv_contour_xy_pairs_handles_opencv4_and_opencv5_shapes(self):
        expected = np.array([[10, 20], [30, 40], [50, 60]], dtype=np.int32)
        for sample in (
            expected.reshape((-1, 1, 2)),  # OpenCV 4.x (N, 1, 2)
            expected,                      # OpenCV 5.x (N, 2)
            expected.reshape((1, -1, 2)),  # (1, N, 2)
        ):
            got = _extract_cv_contour_xy_pairs(sample)
            self.assertIsNotNone(got)
            self.assertEqual(got.shape, (3, 2))
            self.assertTrue(np.array_equal(got, expected))

        for single in (
            np.array([10, 20], dtype=np.int32),
            np.array([[10, 20]], dtype=np.int32),
        ):
            got_single = _extract_cv_contour_xy_pairs(single)
            self.assertIsNotNone(got_single)
            self.assertEqual(got_single.shape, (1, 2))
            self.assertTrue(np.array_equal(got_single, np.array([[10, 20]], dtype=np.int32)))

        for invalid in (
            None,
            np.empty((0,), dtype=np.int32),
            np.empty((0, 2), dtype=np.int32),
            np.empty((0, 1, 2), dtype=np.int32),
            np.array(1),
            np.zeros((3, 3), dtype=np.int32),
        ):
            self.assertIsNone(_extract_cv_contour_xy_pairs(invalid))

    @unittest.skipUnless(HAS_MAGNETIC_LASSO_DEPS, "OpenCV IntelligentScissorsMB unavailable")
    def test_simplify_contour_points_handles_opencv5_2d_output_and_errors(self):
        raw_pts = [(10, 10), (10, 20), (10, 30), (10, 40)]

        # OpenCV 5.x 2D (N, 2) float32 輸出
        with patch(
            "src.cutters.magnetic_lasso_cutter.cv2.approxPolyDP",
            return_value=np.array([[10.0, 10.0], [10.0, 40.0]], dtype=np.float32),
        ):
            self.assertEqual(simplify_contour_points(raw_pts, epsilon=0.75), ((10, 10), (10, 40)))

        # 回傳空陣列 (0, 2) -> 安全降級回傳原始去重點列
        with patch(
            "src.cutters.magnetic_lasso_cutter.cv2.approxPolyDP",
            return_value=np.empty((0, 2), dtype=np.float32),
        ):
            self.assertEqual(simplify_contour_points(raw_pts, epsilon=0.75), tuple(raw_pts))

        # approxPolyDP 拋出例外（含重試也失敗）-> 安全降級回傳原始去重點列
        with patch(
            "src.cutters.magnetic_lasso_cutter.cv2.approxPolyDP",
            side_effect=RuntimeError("boom"),
        ) as mock_approx:
            self.assertEqual(simplify_contour_points(raw_pts, epsilon=0.75), tuple(raw_pts))
            self.assertEqual(mock_approx.call_count, 2)

    @unittest.skipUnless(HAS_MAGNETIC_LASSO_DEPS, "OpenCV IntelligentScissorsMB unavailable")
    def test_engine_get_contour_handles_opencv5_2d_output(self):
        box_img = _create_box_image(120, 120)
        eng = _MagneticScissorsEngine(50)
        self.assertTrue(eng.load_image(box_img))

        class _FakeTool2D:
            def __init__(self, output):
                self._output = output

            def buildMap(self, pt):
                return None

            def getContour(self, pt):
                return self._output

        # 一般模式：2D (N, 2) int32
        eng._normal_tool = _FakeTool2D(
            np.array([[10, 20], [30, 20], [50, 20]], dtype=np.int32)
        )
        self.assertTrue(eng.build_normal_map((10, 20)))
        self.assertEqual(eng.get_normal_contour((50, 20)), ((10, 20), (30, 20), (50, 20)))

        # 一般模式：空 (0, 2) -> 退回 (seed, target)
        eng._normal_tool = _FakeTool2D(np.empty((0, 2), dtype=np.int32))
        self.assertEqual(eng.get_normal_contour((50, 20)), ((10, 20), (50, 20)))

        # 精確 ROI 模式：2D (N, 2) int32 並正確映射原圖座標
        eng._prec_roi = QRect(20, 15, 60, 60)
        eng._prec_work_w = 60
        eng._prec_work_h = 60
        eng._prec_tool = _FakeTool2D(
            np.array([[5, 5], [20, 5], [35, 5]], dtype=np.int32)
        )
        self.assertTrue(eng.build_precision_map((25, 20)))
        self.assertEqual(
            eng.get_precision_contour((55, 20)),
            ((25, 20), (40, 20), (55, 20)),
        )


@unittest.skipUnless(HAS_MAGNETIC_LASSO_DEPS, "OpenCV IntelligentScissorsMB unavailable")
class TestMagneticLassoCutterStateMachine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def test_three_phase_lifecycle_shift_straight_and_polygon_mask(self):
        cutter = MagneticLassoCutter()
        ctx = FakeCanvasContext(160, 160)
        ctx.set_sample_image(_create_box_image(160, 160))

        cutter.enter(ctx)
        self.assertTrue(ctx.floating_panel_visible)
        self.assertEqual(cutter.phase, 0)
        # 小圖未降採樣，精確模式按鈕應停用
        self.assertFalse(cutter._engine.normal_is_downscaled)
        self.assertFalse(cutter._option_widget.btn_precision.isEnabled())

        # Phase 0 -> Phase 1：建立第 1 個起點
        cutter.on_left_click(ctx, ctx.image_to_widget(QPoint(30, 30)), QPoint(30, 30))
        self.assertEqual(cutter.phase, 1)
        self.assertEqual(cutter.anchors, [(30, 30)])

        # 移動游標觸發即時吸附預覽
        ctx.set_hover_image_pos(QPoint(129, 30))
        cutter.on_mouse_move(ctx, ctx.image_to_widget(QPoint(129, 30)), QPoint(129, 30))
        self.assertGreaterEqual(len(cutter._preview_points), 2)

        # 第 2 錨點（一般吸附）
        cutter.on_left_click(ctx, ctx.image_to_widget(QPoint(129, 30)), QPoint(129, 30))
        self.assertEqual(len(cutter.segments), 1)
        self.assertEqual(cutter.segments[0].mode, SEGMENT_MODE_NORMAL)

        # 按住 Shift 建立第 3 錨點（直線段）並放開 Shift 復原
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Shift))
        self.assertTrue(cutter.effective_straight_mode)
        self.assertTrue(cutter._option_widget.btn_straight.isChecked())
        cutter.on_left_click(ctx, ctx.image_to_widget(QPoint(129, 129)), QPoint(129, 129))
        self.assertEqual(cutter.segments[1].mode, SEGMENT_MODE_STRAIGHT)
        self.assertEqual(cutter.segments[1].points, ((129, 30), (129, 129)))
        self.assertTrue(cutter.on_key_release(ctx, Qt.Key.Key_Shift))
        self.assertFalse(cutter.effective_straight_mode)
        self.assertTrue(cutter._option_widget.btn_magnetic.isChecked())

        # 第 4 錨點 + 點擊起點閉合進入 Phase 2
        cutter.on_left_click(ctx, ctx.image_to_widget(QPoint(30, 129)), QPoint(30, 129))
        start_w = ctx.image_to_widget(QPoint(30, 30))
        cutter.on_mouse_move(ctx, start_w, QPoint(30, 30))
        self.assertTrue(cutter._hovering_start)
        cutter.on_left_click(ctx, start_w, QPoint(30, 30))
        self.assertEqual(cutter.phase, 2)
        self.assertTrue(cutter.can_toggle_control_mode())

        # Offscreen 疊層繪製不報錯
        canvas_img = QImage(176, 176, QImage.Format.Format_ARGB32_Premultiplied)
        p = QPainter(canvas_img)
        cutter.paint_overlay(p, ctx)
        p.end()

        # Tab 切換為浮動控制列模式並切換切框外再提交
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Tab))
        self.assertEqual(cutter.get_control_mode(), CUTTER_CONTROL_PANEL)
        self.assertTrue(ctx.floating_panel_visible)
        cutter.set_invert(ctx, True)
        self.assertTrue(cutter.apply_cut(ctx))
        self.assertEqual(len(ctx.committed_masks), 1)
        mask = ctx.committed_masks[0]
        self.assertIsInstance(mask, PolygonMaskItem)
        self.assertTrue(mask.invert)
        self.assertGreaterEqual(len(mask.points), 4)
        cutter.exit(ctx)

    def test_precision_mode_full_specification_with_large_image(self):
        # 建立 1800x1200 大圖以觸發一般模式降採樣，進而啟用精確模式
        big_img = _create_box_image(1800, 1200)
        p = QPainter(big_img)
        p.fillRect(200, 200, 1400, 800, QColor("#e2e8f0"))
        p.end()

        cutter = MagneticLassoCutter()
        ctx = FakeCanvasContext(1800, 1200)
        ctx.set_sample_image(big_img)
        ctx.set_visible_image_rect(QRect(0, 0, 1800, 1200))

        cutter.enter(ctx)
        self.assertTrue(cutter._engine.normal_is_downscaled)
        self.assertTrue(cutter._option_widget.btn_precision.isEnabled())

        # 先於一般模式點起點 (200, 200) 與第 2 點 (600, 200)
        cutter.on_left_click(ctx, ctx.image_to_widget(QPoint(200, 200)), QPoint(200, 200))
        cutter.on_left_click(ctx, ctx.image_to_widget(QPoint(600, 200)), QPoint(600, 200))
        self.assertEqual(cutter.segments[0].mode, SEGMENT_MODE_NORMAL)

        # 模擬窄視窗（500x400）並開啟精確模式：鎖定 1.0 下限、置中前錨點 (600, 200)
        ctx.set_visible_image_rect(QRect(0, 0, 500, 400))
        cutter.set_precision_mode(ctx, True)
        self.assertTrue(cutter.precision_mode)
        self.assertEqual(ctx.min_zoom_scale_override, 1.0)
        self.assertEqual(ctx.centered_points[-1], QPoint(600, 200))
        self.assertTrue(ctx.visible_image_rect().contains(QPoint(600, 200)))

        # 在精確模式下加第 3 點 (700, 200)，並驗證混合段模式紀錄
        cutter.on_left_click(ctx, ctx.image_to_widget(QPoint(700, 200)), QPoint(700, 200))
        self.assertEqual(len(cutter.segments), 2)
        self.assertEqual(cutter.segments[1].mode, SEGMENT_MODE_PRECISION)
        self.assertEqual(cutter.anchors[-1], (700, 200))

        # 前錨點 (700, 200) 離開可視視窗 -> 立即暫停吸附並顯示持續警示
        ctx.set_visible_image_rect(QRect(1000, 700, 500, 400))
        cutter.on_viewport_changed(ctx)
        self.assertTrue(cutter._precision_paused)
        self.assertTrue(ctx.transient_message_visible)

        # 在暫停狀態下（無 Shift）點擊不應加入吸附段
        seg_count_before = len(cutter.segments)
        cutter.on_left_click(ctx, ctx.image_to_widget(QPoint(1100, 800)), QPoint(1100, 800))
        self.assertEqual(len(cutter.segments), seg_count_before)

        # 將視窗移回前錨點 -> 觸發 Debounce 並清除暫停與提示
        ctx.set_visible_image_rect(QRect(500, 50, 500, 400))
        cutter.on_viewport_changed(ctx)
        cutter._flush_precision_rebuild()
        self.assertFalse(cutter._precision_paused)
        self.assertFalse(ctx.transient_message_visible)

        # 起點 (200, 200) 目前不在視窗 [500..1000) 內，嘗試精確閉合 -> 拒絕閉合並跳出浮動訊息
        self.assertFalse(cutter.on_key_press(ctx, Qt.Key.Key_Return))
        self.assertEqual(cutter.phase, 1)
        self.assertTrue(ctx.transient_message_visible)

        # 移開視窗使第 2 點 (600, 200) 也在視窗外後，按 Backspace 退回 (700, 200) -> 應自動置中回 (600, 200)
        ctx.set_visible_image_rect(QRect(900, 50, 500, 400))
        centered_before = len(ctx.centered_points)
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Backspace))
        self.assertEqual(cutter.anchors[-1], (600, 200))
        self.assertEqual(len(ctx.centered_points), centered_before + 1)
        self.assertEqual(ctx.centered_points[-1], QPoint(600, 200))
        self.assertTrue(ctx.visible_image_rect().contains(QPoint(600, 200)))

        # 關閉精確模式 -> 解除縮放下限且不影響當前視窗
        vis_before_off = ctx.visible_image_rect()
        cutter.set_precision_mode(ctx, False)
        self.assertFalse(cutter.precision_mode)
        self.assertIsNone(ctx.min_zoom_scale_override)
        self.assertEqual(ctx.visible_image_rect(), vis_before_off)

        # 離開工具必定清除縮放下限與訊息
        cutter.exit(ctx)
        self.assertIsNone(ctx.min_zoom_scale_override)
        self.assertFalse(ctx.transient_message_visible)

    def test_cutter_flow_with_opencv5_2d_contour_and_approx_outputs(self):
        cutter = MagneticLassoCutter()
        ctx = FakeCanvasContext(160, 160)
        ctx.set_sample_image(_create_box_image(160, 160))
        cutter.enter(ctx)

        class _FakeTool2D:
            def __init__(self):
                self._anchor = (0, 0)

            def buildMap(self, pt):
                self._anchor = (int(pt[0]), int(pt[1]))

            def getContour(self, pt):
                ax, ay = self._anchor
                tx, ty = int(pt[0]), int(pt[1])
                mx, my = (ax + tx) // 2, (ay + ty) // 2
                return np.array([[ax, ay], [mx, my], [tx, ty]], dtype=np.int32)

        def _fake_approx_2d(curve, epsilon, closed):
            pts = np.asarray(curve, dtype=np.float32).reshape((-1, 2))
            if len(pts) <= 2:
                return pts
            return np.array([pts[0], pts[-1]], dtype=np.float32)

        cutter._engine._normal_tool = _FakeTool2D()
        with patch(
            "src.cutters.magnetic_lasso_cutter.cv2.approxPolyDP",
            side_effect=_fake_approx_2d,
        ):
            cutter.on_left_click(ctx, ctx.image_to_widget(QPoint(30, 30)), QPoint(30, 30))
            self.assertEqual(cutter.phase, 1)

            ctx.set_hover_image_pos(QPoint(129, 30))
            cutter.on_mouse_move(ctx, ctx.image_to_widget(QPoint(129, 30)), QPoint(129, 30))
            self.assertEqual(cutter._preview_points, ((30, 30), (129, 30)))

            cutter.on_left_click(ctx, ctx.image_to_widget(QPoint(129, 30)), QPoint(129, 30))
            cutter.on_left_click(ctx, ctx.image_to_widget(QPoint(80, 129)), QPoint(80, 129))
            self.assertEqual(len(cutter.segments), 2)

            start_w = ctx.image_to_widget(QPoint(30, 30))
            cutter.on_mouse_move(ctx, start_w, QPoint(30, 30))
            self.assertTrue(cutter._hovering_start)
            cutter.on_left_click(ctx, start_w, QPoint(30, 30))
            self.assertEqual(cutter.phase, 2)

            self.assertTrue(cutter.apply_cut(ctx))
            self.assertEqual(len(ctx.committed_masks), 1)
            mask = ctx.committed_masks[0]
            self.assertIsInstance(mask, PolygonMaskItem)
            self.assertGreaterEqual(len(mask.points), 3)
        cutter.exit(ctx)


class TestMagneticLassoIntegrationAndFallback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qapp()

    def test_optional_dependency_disabled_state_in_registry_and_main_window(self):
        with patch("src.cutters.magnetic_lasso_cutter.HAS_MAGNETIC_LASSO_DEPS", False):
            cutter = MagneticLassoCutter()
            self.assertFalse(cutter.is_available())
            self.assertTrue(cutter.unavailable_reason())

            settings = _make_settings()
            with patch("src.main_window.SettingsManager.load_settings", return_value=settings), \
                 patch("src.main_window.SettingsManager.save_settings"):
                win = MainWindow()
                try:
                    pm = QPixmap(120, 120)
                    pm.fill(QColor("#ff0000"))
                    win.image_display.set_pixmap(pm)

                    disabled_ids = win._build_radial_disabled_ids()
                    self.assertIn("magnetic_lasso", disabled_ids)

                    # 嘗試進入停用的裁切器應保持在 Normal 模式
                    with patch("src.main_window.QMessageBox.information") as mock_info:
                        win.on_radial_action("magnetic_lasso")
                        mock_info.assert_called_once()
                    self.assertTrue(win.state.is_normal)
                finally:
                    win.close()

    def test_settings_manager_sensitivity_normalization(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = os.path.join(tmpdir, "settings.json")
            with patch("src.settings_manager.SETTINGS_FILE", cfg):
                loaded = SettingsManager.load_settings()
                self.assertEqual(loaded["magnetic_lasso_sensitivity"], 50)
                self.assertEqual(SettingsManager._normalize_magnetic_lasso_sensitivity(999), 100)
                self.assertEqual(SettingsManager._normalize_magnetic_lasso_sensitivity(-5), 1)
                self.assertEqual(SettingsManager._normalize_magnetic_lasso_sensitivity(True), 50)

    @unittest.skipUnless(HAS_MAGNETIC_LASSO_DEPS, "OpenCV IntelligentScissorsMB unavailable")
    def test_canvas_zoom_override_viewport_centering_and_full_export_workflow(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_dir = os.path.join(tmpdir, "src")
            export_dir = os.path.join(tmpdir, "out")
            os.makedirs(src_dir, exist_ok=True)
            os.makedirs(export_dir, exist_ok=True)

            # 1800x1200 大圖以便驗證 < 100% 縮放強制拉回 100% 與解除時維持視窗位置不變
            big_img = _create_box_image(1800, 1200)
            src_path = os.path.join(src_dir, "big.png")
            self.assertTrue(big_img.save(src_path, "PNG"))

            settings = _make_settings()
            with patch("src.main_window.SettingsManager.load_settings", return_value=settings), \
                 patch("src.main_window.SettingsManager.save_settings"):
                win = MainWindow()
                try:
                    win.resize(900, 620)
                    win.show()
                    win.image_scroll_area.setFixedSize(420, 320)
                    win.load_folder(src_dir, show_empty_warning=False)
                    win.on_export_folder_changed(export_dir)
                    self.app.processEvents()

                    # 初始 Fit 倍率應小於 1.0
                    self.assertLess(win.image_display.get_current_scale(), 0.9)

                    # 進入磁性套索並開啟精確模式
                    win.on_radial_action("magnetic_lasso")
                    lasso = win.state.active_cutter
                    self.assertIsInstance(lasso, MagneticLassoCutter)
                    self.assertEqual(win.state.mode, ToolMode.CUTTER)

                    # 設起點於左上角 (20, 20)，並測試圖片－視窗邊緣規則置中
                    lasso.on_left_click(win._canvas_context, QPointF(0, 0), QPoint(20, 20))
                    lasso.set_precision_mode(win._canvas_context, True)
                    self.app.processEvents()

                    # 縮放下限已鎖定為 >= 1.0，且左上角邊緣點不會過捲
                    self.assertGreaterEqual(win.image_display.get_current_scale(), 0.999)
                    self.assertEqual(win.image_scroll_area.horizontalScrollBar().value(), 0)
                    self.assertEqual(win.image_scroll_area.verticalScrollBar().value(), 0)
                    self.assertTrue(win.image_scroll_area.visible_image_rect().contains(QPoint(20, 20)))

                    # 關閉精確模式：維持當前縮放倍率與捲軸位置不跳動
                    scale_before_off = win.image_display.get_current_scale()
                    h_before_off = win.image_scroll_area.horizontalScrollBar().value()
                    v_before_off = win.image_scroll_area.verticalScrollBar().value()
                    lasso.set_precision_mode(win._canvas_context, False)
                    self.app.processEvents()
                    self.assertAlmostEqual(win.image_display.get_current_scale(), scale_before_off, places=4)
                    self.assertEqual(win.image_scroll_area.horizontalScrollBar().value(), h_before_off)
                    self.assertEqual(win.image_scroll_area.verticalScrollBar().value(), v_before_off)

                    # 改用直線補完三角形並閉合、切框內提交遮罩
                    lasso.set_straight_mode(win._canvas_context, True)
                    lasso.on_left_click(win._canvas_context, QPointF(0, 0), QPoint(120, 20))
                    lasso.on_left_click(win._canvas_context, QPointF(0, 0), QPoint(70, 120))
                    self.assertTrue(lasso.close_draft(win._canvas_context, force_straight=True))
                    self.assertEqual(lasso.phase, 2)
                    self.assertTrue(lasso.apply_cut(win._canvas_context))
                    self.assertTrue(win.state.is_normal)
                    self.assertIsNone(win.image_display._min_zoom_scale_override)
                    self.assertEqual(len(win.state.applied_masks), 1)
                    self.assertIsInstance(win.state.applied_masks[0], PolygonMaskItem)

                    # Undo / Redo 與實際導出驗證
                    win.undo_last_mask()
                    self.assertEqual(len(win.state.applied_masks), 0)
                    win.redo_last_mask()
                    self.assertEqual(len(win.state.applied_masks), 1)

                    win.state.crop_topleft = QPoint(0, 0)
                    win.state.crop_bottomright = QPoint(199, 199)
                    win.on_crop_export_clicked()
                    exported_files = os.listdir(export_dir)
                    self.assertEqual(len(exported_files), 1)
                    out_img = QImage(os.path.join(export_dir, exported_files[0]))
                    # 三角形內部 (70, 50) 應已被裁除為全透明，外部 (180, 180) 維持不透明
                    self.assertEqual(out_img.pixelColor(70, 50).alpha(), 0)
                    self.assertEqual(out_img.pixelColor(180, 180).alpha(), 255)
                finally:
                    win.close()

    def test_draw_menu_icon_respects_color_and_alpha(self):
        cutter = MagneticLassoCutter()
        for color in (QColor("#e2e8f0"), QColor(100, 116, 139, 170)):
            img = QImage(40, 40, QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            cutter.draw_menu_icon(p, 20.0, 20.0, color)
            p.end()
            non_empty = sum(
                1
                for y in range(img.height())
                for x in range(img.width())
                if img.pixelColor(x, y).alpha() > 0
            )
            self.assertGreater(non_empty, 0)
            # 檢查右磁極與所有不重複筆畫區域：應依循傳入 color，不殘留寫死的 #fef3c7
            right_pole_pixels = [
                img.pixelColor(x, y)
                for y in range(21, 23)
                for x in range(28, 31)
                if img.pixelColor(x, y).alpha() > 20
            ]
            self.assertGreater(len(right_pole_pixels), 0)
            self.assertLessEqual(max(px.alpha() for px in right_pole_pixels), color.alpha())
            opaque_enough = [
                img.pixelColor(x, y)
                for y in range(img.height())
                for x in range(img.width())
                if img.pixelColor(x, y).alpha() >= 80
            ]
            self.assertGreater(len(opaque_enough), 0)
            self.assertLessEqual(max(px.red() for px in opaque_enough), color.red() + 10)


if __name__ == "__main__":
    unittest.main()
