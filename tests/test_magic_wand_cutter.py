import unittest

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap

from src.constants import DEFAULT_MASK_COLOR
from src.cutters.magic_wand_cutter import (
    HAS_CV2_ACCEL,
    MagicWandCutter,
    RegionMaskItem,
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


if __name__ == "__main__":
    unittest.main()
