import dataclasses
import unittest
import zlib
from unittest.mock import patch

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap, qRgba

from src.constants import DEFAULT_MASK_COLOR
from src.cutters.magic_wand_cutter import (
    HAS_CV2_ACCEL,
    MagicWandCutter,
    RegionMaskItem,
    build_outline_image,
    compute_distance_map_np,
    flood_fill_region,
)
from tests.helpers import FakeCanvasContext, create_solid_image, ensure_qapp


def _mask_coords(bbox: tuple[int, int, int, int], mask_data: bytes) -> set[tuple[int, int]]:
    left, top, w, h = bbox
    coords: set[tuple[int, int]] = set()
    for y in range(h):
        for x in range(w):
            if mask_data[y * w + x]:
                coords.add((left + x, top + y))
    return coords


class TestMagicWandCutter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_qapp()

    def test_flood_fill_basic_gradient_connectivity_and_hole(self):
        # 1. 環狀色塊（含中心孔洞）與對角線阻隔（驗證 4-連通不穿透）
        img = create_solid_image(12, 12, "#000000")
        for y in range(2, 10):
            for x in range(2, 10):
                img.setPixelColor(x, y, QColor("#dc3232"))
        # 中心 4x4 設為不同色（孔洞）
        for y in range(4, 8):
            for x in range(4, 8):
                img.setPixelColor(x, y, QColor("#2080e0"))
        # 右下角孤立對角像素（與主體僅斜角相連）
        img.setPixelColor(10, 10, QColor("#dc3232"))

        res = flood_fill_region(img, (2, 2), tolerance=5, consider_alpha=True, engine="python")
        self.assertIsNotNone(res)
        bbox, data = res
        self.assertEqual(bbox, (2, 2, 8, 8))
        coords = _mask_coords(bbox, data)
        self.assertEqual(len(coords), 64 - 16)
        self.assertNotIn((5, 5), coords)
        self.assertNotIn((10, 10), coords)

        # 2. 漸層色門檻單調擴張
        grad = create_solid_image(10, 1, "#000000")
        for x in range(10):
            v = x * 20
            grad.setPixelColor(x, 0, QColor(v, v, v, 255))
        r_low = flood_fill_region(grad, (0, 0), tolerance=25, engine="python")
        r_high = flood_fill_region(grad, (0, 0), tolerance=85, engine="python")
        self.assertIsNotNone(r_low)
        self.assertIsNotNone(r_high)
        self.assertEqual(len(_mask_coords(*r_low)), 2)   # x = 0, 1 (0, 20)
        self.assertEqual(len(_mask_coords(*r_high)), 5)  # x = 0..4 (0..80)

        # 3. 1x1 邊界影像
        tiny = create_solid_image(1, 1, "#123456")
        r_tiny = flood_fill_region(tiny, (0, 0), tolerance=0, engine="python")
        self.assertEqual(r_tiny, ((0, 0, 1, 1), b"\x01"))
        self.assertIsNone(flood_fill_region(tiny, (5, 5), tolerance=10, engine="python"))

    def test_flood_fill_cv2_and_python_parity(self):
        if not HAS_CV2_ACCEL:
            self.skipTest("numpy/cv2 未安裝，跳過雙引擎一致性測試。")

        # 建立 15x13（奇數寬高）多區域 + 漸層 + 半透明測試圖
        img = QImage(15, 13, QImage.Format.Format_RGBA8888)
        for y in range(13):
            for x in range(15):
                if x < 7:
                    img.setPixelColor(x, y, QColor(100 + x * 6, 120 + y * 3, 200, 255))
                elif x < 11:
                    img.setPixelColor(x, y, QColor(100 + x * 6, 120 + y * 3, 200, 150))
                else:
                    img.setPixelColor(x, y, QColor((x * 37) % 255, (y * 53) % 255, 80, 0))

        cases = [
            ((3, 5), 0, True),
            ((3, 5), 25, True),
            ((3, 5), 60, True),
            ((3, 5), 60, False),
            ((12, 6), 10, True),
            ((12, 6), 10, False),
        ]
        for seed, tol, consider_alpha in cases:
            res_cv2 = flood_fill_region(img, seed, tol, consider_alpha=consider_alpha, engine="cv2")
            res_py = flood_fill_region(img, seed, tol, consider_alpha=consider_alpha, engine="python")
            self.assertEqual(res_cv2, res_py, f"Mismatch for seed={seed}, tol={tol}, alpha={consider_alpha}")

    def test_flood_fill_consider_alpha_toggle_and_transparent_seed(self):
        # 左半部不透明紅、右半部全透明但 RGB 相同為紅
        img = QImage(10, 6, QImage.Format.Format_RGBA8888)
        for y in range(6):
            for x in range(10):
                if x < 5:
                    img.setPixelColor(x, y, QColor(220, 40, 40, 255))
                elif x < 8:
                    img.setPixelColor(x, y, QColor(220, 40, 40, 0))
                else:
                    # 也是全透明但藏著完全不同的 RGB
                    img.setPixelColor(x, y, QColor(10, 240, 120, 0))

        # consider_alpha=True：不跨入透明區
        res_alpha_on = flood_fill_region(img, (2, 3), tolerance=10, consider_alpha=True)
        self.assertEqual(res_alpha_on[0], (0, 0, 5, 6))

        # consider_alpha=False：忽略 Alpha，將同 RGB 的右半部也一併選取
        res_alpha_off = flood_fill_region(img, (2, 3), tolerance=10, consider_alpha=False)
        self.assertEqual(res_alpha_off[0], (0, 0, 8, 6))

        # 點擊全透明區且 consider_alpha=True：應穩定選取整個連通全透明區（含隱藏 RGB 差異）
        res_trans_seed = flood_fill_region(img, (6, 3), tolerance=10, consider_alpha=True)
        self.assertEqual(res_trans_seed[0], (5, 0, 5, 6))

    def test_region_mask_item_draw_solid_transparent_preview_scale_and_style(self):
        # 5x5 L 字型遮罩（奇數寬度驗證 Format_Indexed8 記憶體對齊），bbox=(2, 2, 5, 5)
        raw = bytearray(25)
        for y in range(5):
            raw[y * 5 + 0] = 1
        for x in range(5):
            raw[4 * 5 + x] = 1
        item = RegionMaskItem(bbox=(2, 2, 5, 5), mask_data=bytes(raw))

        self.assertFalse(item.transparent)
        self.assertEqual(item.color, DEFAULT_MASK_COLOR)
        styled = item.with_style(transparent=True, color="#00ff00")
        self.assertTrue(styled.transparent)
        self.assertEqual(styled.color, "#00ff00")
        self.assertFalse(item.transparent)
        self.assertNotEqual(item.cache_key(), styled.cache_key())

        # 1. 實色繪製
        img_solid = create_solid_image(12, 12, "#ff0000")
        p = QPainter(img_solid)
        item.with_style(transparent=False, color="#00ff00").draw(p)
        p.end()
        self.assertEqual(img_solid.pixelColor(2, 2).name(), "#00ff00")  # L 字縱邊
        self.assertEqual(img_solid.pixelColor(6, 6).name(), "#00ff00")  # L 字橫邊
        self.assertEqual(img_solid.pixelColor(5, 3).name(), "#ff0000")  # bbox 內未選取像素不受影響
        self.assertEqual(img_solid.pixelColor(0, 0).name(), "#ff0000")

        # 2. 透明全擦除 (alpha=255)
        img_clear = create_solid_image(12, 12, "#ff0000")
        p = QPainter(img_clear)
        styled.draw(p, alpha=255)
        p.end()
        self.assertEqual(img_clear.pixelColor(2, 2).alpha(), 0)
        self.assertEqual(img_clear.pixelColor(6, 6).alpha(), 0)
        self.assertEqual(img_clear.pixelColor(5, 3).alpha(), 255)
        self.assertEqual(img_clear.pixelColor(5, 3).name(), "#ff0000")

        # 3. 透明半擦除預覽 (alpha=178)
        img_preview = create_solid_image(12, 12, "#ff0000")
        p = QPainter(img_preview)
        styled.draw(p, alpha=178)
        p.end()
        self.assertTrue(0 < img_preview.pixelColor(2, 2).alpha() < 255)
        self.assertEqual(img_preview.pixelColor(5, 3).alpha(), 255)

        # 4. 縮放與 margin_offset
        img_scaled = create_solid_image(32, 32, "#ff0000")
        p = QPainter(img_scaled)
        item.with_style(transparent=False, color="#0000ff").draw(
            p, scale=2.0, margin_offset=4.0
        )
        p.end()
        # (2, 2) * 2 + 4 -> (8, 8) ~ (9, 9)
        self.assertEqual(img_scaled.pixelColor(9, 9).name(), "#0000ff")
        self.assertEqual(img_scaled.pixelColor(3, 3).name(), "#ff0000")

    def test_magic_wand_cutter_lifecycle_panel_settings_and_render(self):
        sample = create_solid_image(40, 40, "#ffffff")
        for y in range(8, 28):
            for x in range(8, 28):
                sample.setPixelColor(x, y, QColor(40 + (x - 8), 80, 200, 255))

        recorded_settings: list[tuple[int, bool]] = []
        cutter = MagicWandCutter(
            tolerance=5,
            consider_alpha=True,
            on_settings_changed=lambda t, a: recorded_settings.append((t, a)),
        )
        ctx = FakeCanvasContext(width=40, height=40)
        ctx.set_sample_image(sample)

        cutter.enter(ctx)
        self.assertEqual(cutter.phase, 0)
        self.assertFalse(cutter.uses_hand_cursor())
        self.assertFalse(ctx.floating_panel_visible)
        self.assertIsNone(cutter.build_mask(ctx))
        self.assertEqual(cutter.get_preview_mask(ctx), (None, 0))

        # Phase 0 點擊：進入 Phase 1、顯示浮動參數列於點擊點旁
        cutter.on_left_click(ctx, QPointF(20, 20), QPoint(12, 12))
        self.assertEqual(cutter.phase, 1)
        self.assertTrue(ctx.floating_panel_visible)
        self.assertEqual(ctx.floating_panel_anchor, QPoint(12, 12))
        self.assertIsNotNone(cutter.build_mask(ctx))
        prev_mask, prev_alpha = cutter.get_preview_mask(ctx)
        self.assertIsInstance(prev_mask, RegionMaskItem)
        self.assertEqual(prev_alpha, 178)
        small_area = sum(prev_mask.mask_data)

        # 調整門檻：即時重算擴大選取，並通知設定記憶回呼
        cutter.set_tolerance(ctx, 25)
        self.assertEqual(cutter.tolerance, 25)
        self.assertEqual(recorded_settings[-1], (25, True))
        larger_area = sum(cutter.build_mask(ctx).mask_data)
        self.assertGreater(larger_area, small_area)

        # 切換考量 Alpha 通道
        cutter.set_consider_alpha(ctx, False)
        self.assertFalse(cutter.consider_alpha)
        self.assertEqual(recorded_settings[-1], (25, False))

        # Offscreen overlay 與 icon 繪製不報錯
        canvas_pm = QPixmap(60, 60)
        canvas_pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(canvas_pm)
        cutter.paint_overlay(p, ctx)
        cutter.draw_menu_icon(p, 30.0, 30.0, QColor("#ffffff"))
        p.end()

        # Phase 1 右鍵/Esc：退回 Phase 0、隱藏浮動面板、保留門檻與 Alpha 設定
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(cutter.phase, 0)
        self.assertFalse(ctx.floating_panel_visible)
        self.assertEqual(cutter.tolerance, 25)
        self.assertFalse(cutter.consider_alpha)
        self.assertFalse(cutter.on_back_or_cancel(ctx))

        # 再次點擊並透過 Enter 套用
        cutter.on_left_click(ctx, QPointF(18, 18), QPoint(10, 10))
        self.assertEqual(cutter.phase, 1)
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Return))
        self.assertEqual(len(ctx.committed_masks), 1)
        self.assertIsInstance(ctx.committed_masks[0], RegionMaskItem)

        cutter.exit(ctx)
        self.assertFalse(ctx.floating_panel_visible)

    def test_chunked_distance_lut_and_outline_parity(self):
        if not HAS_CV2_ACCEL:
            self.skipTest("numpy/cv2 未安裝，跳過加速路徑等價測試。")
        import numpy as np

        # 1. 驗證 sq_sum 精確門檻邊界 3k^2 - 1, 3k^2, 3k^2 + 1 與分塊運算一致
        # seed=(0, 0, 0, 255) -> (10, 10, 10) sq=300 (d=10), (10, 10, 9) sq=299 (d=10), (10, 10, 11) sq=321 (d=11)
        # tol=10 時 max_sq = 300：像素 (0,1)->299 應納入、(0,2)->300 應納入、(0,3)->301(例如10,10,10 vs 1,10,14 -> 1+100+196=297; 14,10,2 -> 196+100+4=300; 17,3,1 -> 289+9+1=299; 17,3,3 -> 289+9+9=307; 11,12,6 -> 121+144+36=301)
        rgba = np.zeros((6, 5, 4), dtype=np.uint8)
        rgba[:, :, 3] = 255
        rgba[0, 0] = [0, 0, 0, 255]
        rgba[0, 1] = [17, 3, 1, 255]    # sq = 299 <= 300
        rgba[0, 2] = [14, 10, 2, 255]   # sq = 300 <= 300
        rgba[0, 3] = [11, 12, 6, 255]   # sq = 301 > 300
        rgba[1, 0] = [10, 10, 10, 255]  # sq = 300 <= 300
        rgba[1, 1] = [10, 10, 10, 244]  # da = 11 > 10

        with patch("src.cutters.magic_wand_cutter._DIST_CHUNK_MAX_PIXELS", 7):
            dist_on = compute_distance_map_np(rgba, 0, 0, consider_alpha=True)
            dist_off = compute_distance_map_np(rgba, 0, 0, consider_alpha=False)

        self.assertEqual(int(dist_on[0, 1]), 10)
        self.assertEqual(int(dist_on[0, 2]), 10)
        self.assertEqual(int(dist_on[0, 3]), 11)
        self.assertEqual(int(dist_on[1, 0]), 10)
        self.assertEqual(int(dist_on[1, 1]), 11)
        self.assertEqual(int(dist_off[1, 1]), 10)

        # 與 Python fallback 逐像素比對
        img = QImage(rgba.data, 5, 6, 5 * 4, QImage.Format.Format_RGBA8888).copy()
        with patch("src.cutters.magic_wand_cutter._DIST_CHUNK_MAX_PIXELS", 7):
            for ca in (True, False):
                for tol in (9, 10, 11):
                    self.assertEqual(
                        flood_fill_region(img, (0, 0), tol, consider_alpha=ca, engine="cv2"),
                        flood_fill_region(img, (0, 0), tol, consider_alpha=ca, engine="python"),
                    )

        # 2. 驗證 build_outline_image 分塊加速路徑與純 Python fallback 逐像素完全一致
        patterns = [
            ((0, 0, 1, 1), b"\x01"),
            ((3, 4, 7, 9), bytes(1 if ((x + y) % 2 == 0 or (1 <= x <= 5 and 1 <= y <= 7)) and not (x == 3 and y == 4) else 0 for y in range(9) for x in range(7))),
        ]
        for bbox, mask_bytes in patterns:
            with patch("src.cutters.magic_wand_cutter._OUTLINE_CHUNK_MAX_PIXELS", 15):
                img_cv2 = build_outline_image(bbox, mask_bytes)
            with patch("src.cutters.magic_wand_cutter.HAS_CV2_ACCEL", False):
                img_py = build_outline_image(bbox, mask_bytes)
            self.assertIsNotNone(img_cv2)
            self.assertIsNotNone(img_py)
            self.assertEqual(img_cv2, img_py)

    def test_cv2_mode_releases_sampled_rgba_and_debounces_large_images(self):
        if not HAS_CV2_ACCEL:
            self.skipTest("numpy/cv2 未安裝，跳過 CV2 快取測試。")

        sample = create_solid_image(30, 20, "#ffffff")
        for y in range(4, 10):
            for x in range(4, 10):
                sample.setPixelColor(x, y, QColor("#ff0000"))

        cutter = MagicWandCutter(tolerance=5, consider_alpha=True, engine="cv2")
        ctx = FakeCanvasContext(width=30, height=20)
        ctx.set_sample_image(sample)
        cutter.enter(ctx)

        cutter.on_left_click(ctx, QPointF(6, 6), QPoint(6, 6))
        self.assertIsNone(cutter._sampled_rgba)
        self.assertIsNotNone(cutter._cached_rgba_arr)
        self.assertEqual(cutter._sampled_size, (30, 20))
        self.assertEqual(cutter.build_mask(ctx).bbox, (4, 4, 6, 6))
        self.assertFalse(cutter._should_debounce())

        # 換點重新選取仍可正確運算且不殘留 _sampled_rgba
        cutter.on_left_click(ctx, QPointF(1, 1), QPoint(1, 1))
        self.assertIsNone(cutter._sampled_rgba)
        self.assertEqual(cutter.build_mask(ctx).bbox, (0, 0, 30, 20))

        # 超過 4MP 門檻應啟用防抖，低於門檻維持即時
        cutter._sampled_size = (2500, 2000)  # 5 MP > 4 MP
        self.assertTrue(cutter._should_debounce())
        cutter.exit(ctx)

    def test_region_mask_compression_parity_style_reuse_and_safety(self):
        # 1. NumPy 與純 Python 編解碼在各式寬度與 strip_rows=3 下位元完全一致
        for w in (1, 5, 7, 8, 9, 31, 32, 33, 65):
            h = 11
            raw = bytes(
                (1 if ((x * 3 + y * 5) % 4 == 0) else 0)
                for y in range(h)
                for x in range(w)
            )
            item_np = RegionMaskItem(bbox=(4, 7, w, h), mask_data=raw, strip_rows=3)
            with patch("src.cutters.magic_wand_cutter.HAS_CV2_ACCEL", False):
                item_py = RegionMaskItem(bbox=(4, 7, w, h), mask_data=raw, strip_rows=3)
                decoded_py = item_py.mask_data

            self.assertEqual(item_np.compressed_strips, item_py.compressed_strips)
            self.assertEqual(item_np.mask_digest, item_py.mask_digest)
            self.assertEqual(item_np.cache_key(), item_py.cache_key())
            self.assertEqual(item_np.mask_data, raw)
            self.assertEqual(decoded_py, raw)

        # 2. 不同 strip_rows 應產生完全一致的標準化 mask_digest 與 cache_key()
        sample_raw = bytes(1 if (x + y) % 3 == 0 else 0 for y in range(17) for x in range(29))
        item_s3 = RegionMaskItem(bbox=(0, 0, 29, 17), mask_data=sample_raw, strip_rows=3)
        item_s256 = RegionMaskItem(bbox=(0, 0, 29, 17), mask_data=sample_raw, strip_rows=256)
        self.assertEqual(item_s3.mask_digest, item_s256.mask_digest)
        self.assertEqual(item_s3.cache_key(), item_s256.cache_key())

        # 3. with_style() 與 dataclasses.replace() 應 O(1) 複用 compressed_strips
        styled = item_s3.with_style(transparent=True, color="#10b981")
        self.assertIs(styled.compressed_strips, item_s3.compressed_strips)
        self.assertEqual(styled.mask_digest, item_s3.mask_digest)
        replaced = dataclasses.replace(item_s3, transparent=True, color="#38bdf8")
        self.assertIs(replaced.compressed_strips, item_s3.compressed_strips)

        # 4. 無效或長度不足的 mask_data 不應拋出例外，且 draw() 安全略過
        for bad_item in (
            RegionMaskItem(bbox=(0, 0, 0, 5), mask_data=b""),
            RegionMaskItem(bbox=(0, 0, 5, 5), mask_data=b"\x01\x00"),
            RegionMaskItem(bbox=(0, 0, 5, 5), mask_data=None),
        ):
            self.assertEqual(bad_item.compressed_strips, ())
            self.assertEqual(bad_item.compressed_nbytes, 0)
            self.assertEqual(bad_item.mask_data, b"")
            canvas = create_solid_image(12, 12, "#000000")
            p = QPainter(canvas)
            bad_item.draw(p)
            p.end()

        # 5. 大型遮罩壓縮比驗證（4000x3000 單色區塊壓縮後應遠小於 12 MB 原尺寸）
        if HAS_CV2_ACCEL:
            import numpy as np

            big_arr = np.zeros((3000, 4000), dtype=np.uint8)
            big_arr[500:2500, 800:3200] = 1
            big_item = RegionMaskItem.from_mask_array(bbox=(0, 0, 4000, 3000), mask_arr=big_arr)
            self.assertLess(big_item.compressed_nbytes, 512 * 1024)
            big_bytes = big_arr.tobytes()
            big_from_bytes = RegionMaskItem(bbox=(0, 0, 4000, 3000), mask_data=big_bytes)
            self.assertEqual(big_item.mask_digest, big_from_bytes.mask_digest)

            # build_outline_image 直接接收 ndarray 與 bytes 結果完全一致
            small_arr = (np.arange(15 * 11, dtype=np.uint8).reshape((11, 15)) % 3 == 0).astype(np.uint8)
            self.assertEqual(
                build_outline_image((2, 3, 15, 11), small_arr),
                build_outline_image((2, 3, 15, 11), small_arr.tobytes()),
            )

    def test_region_mask_draw_strip_parity_and_partial_decompression(self):
        # 建立含不規則邊緣與孔洞的 23x19 遮罩，故意切成 strip_rows=3（共 7 帶）
        w, h = 23, 19
        raw = bytearray(w * h)
        for y in range(h):
            for x in range(w):
                if (2 <= x <= 20 and 1 <= y <= 17) and not (8 <= x <= 14 and 6 <= y <= 12):
                    if (x + y) % 2 == 0 or (x % 5 == 0):
                        raw[y * w + x] = 1
        raw_bytes = bytes(raw)
        item = RegionMaskItem(bbox=(10, 12, w, h), mask_data=raw_bytes, strip_rows=3)
        self.assertEqual(len(item.compressed_strips), 7)

        def _draw_indexed8_ref(target_img, *, scale, alpha, transparent, clip_rect=None):
            color_hex = "#10b981"
            ref_img = QImage(raw_bytes, w, h, w, QImage.Format.Format_Indexed8)
            p = QPainter(target_img)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            if clip_rect is not None:
                p.translate(-float(clip_rect.x()), -float(clip_rect.y()))
                p.setClipRect(QRectF(clip_rect))
            if transparent:
                ref_img.setColorTable([qRgba(0, 0, 0, 0), qRgba(0, 0, 0, alpha)])
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            else:
                c = QColor(color_hex)
                ref_img.setColorTable([qRgba(0, 0, 0, 0), qRgba(c.red(), c.green(), c.blue(), alpha)])
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            p.drawImage(
                QRectF(4.0 + 10 * scale, 4.0 + 12 * scale, w * scale, h * scale),
                ref_img,
                QRectF(0.0, 0.0, float(w), float(h)),
            )
            p.end()

        # 1. 多種非整數／整數縮放倍率、alpha 與透明／實色與 Format_Indexed8 參考圖逐像素一致
        for scale in (0.5, 1.0, 1.75, 3.0):
            for alpha in (178, 255):
                for transparent in (False, True):
                    styled = item.with_style(transparent=transparent, color="#10b981")
                    actual = create_solid_image(120, 110, "#ff3366")
                    p_act = QPainter(actual)
                    styled.draw(p_act, alpha=alpha, scale=scale, margin_offset=4.0)
                    p_act.end()

                    expected = create_solid_image(120, 110, "#ff3366")
                    _draw_indexed8_ref(expected, scale=scale, alpha=alpha, transparent=transparent)
                    self.assertEqual(
                        actual,
                        expected,
                        f"Format_Mono draw mismatch for scale={scale}, alpha={alpha}, transparent={transparent}",
                    )

        # 2. 局部裁切視口僅解壓重疊列帶，且繪製結果與參考一致
        clip_rect = QRectF(14.0, 12.0 + 10.0, 30.0, 6.0)  # margin=4 + top=12 -> y=16 起點，對應影像列 6..11 (帶 2..3)
        actual_clip = create_solid_image(30, 6, "#1e293b")
        with patch("src.cutters.magic_wand_cutter.zlib.decompress", wraps=zlib.decompress) as spy_dec:
            p_clip = QPainter(actual_clip)
            p_clip.translate(-clip_rect.x(), -clip_rect.y())
            p_clip.setClipRect(clip_rect)
            item.with_style(transparent=False, color="#10b981").draw(
                p_clip, alpha=200, scale=1.0, margin_offset=4.0
            )
            p_clip.end()
            self.assertEqual(spy_dec.call_count, 2)  # 僅解壓重疊的 2 個 strip，而非全部 7 個

        expected_clip = create_solid_image(30, 6, "#1e293b")
        _draw_indexed8_ref(
            expected_clip,
            scale=1.0,
            alpha=200,
            transparent=False,
            clip_rect=clip_rect,
        )
        self.assertEqual(actual_clip, expected_clip)


if __name__ == "__main__":
    unittest.main()
