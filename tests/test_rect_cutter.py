import unittest

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QPainter

from src.cutters.rect_cutter import RectCutter, RectMaskItem
from tests.helpers import FakeCanvasContext, create_solid_image, ensure_qapp


class TestRectCutter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_qapp()

    def test_rect_mask_item_draw_solid_and_transparent(self):
        # 實色繪製 + scale + margin_offset
        img = create_solid_image(40, 40, "#ff0000")
        item = RectMaskItem(rect=(5, 5, 10, 10), transparent=False, color="#00ff00")
        p = QPainter(img)
        item.draw(p, alpha=255, scale=2.0, margin_offset=4.0)
        p.end()
        # 預期覆蓋範圍：[14, 34) x [14, 34)
        self.assertEqual(img.pixelColor(20, 20).name(), "#00ff00")
        self.assertEqual(img.pixelColor(10, 10).name(), "#ff0000")
        self.assertEqual(img.pixelColor(35, 35).name(), "#ff0000")

        # 透明擦除
        img_t = create_solid_image(40, 40, "#ff0000")
        item_t = item.with_style(transparent=True, color="#ffffff")
        p = QPainter(img_t)
        item_t.draw(p, alpha=255, scale=1.0, margin_offset=0.0)
        p.end()
        self.assertEqual(img_t.pixelColor(8, 8).alpha(), 0)
        self.assertEqual(img_t.pixelColor(20, 20).alpha(), 255)

        # 零尺寸安全忽略與 cache_key 差異
        zero_item = RectMaskItem(rect=(5, 5, 0, 10))
        img_z = create_solid_image(20, 20, "#ff0000")
        p = QPainter(img_z)
        zero_item.draw(p)
        p.end()
        self.assertEqual(img_z.pixelColor(5, 5).name(), "#ff0000")
        self.assertNotEqual(item.cache_key(), item_t.cache_key())

    def test_rect_cutter_flow_reverse_points_build_mask_and_apply(self):
        cutter = RectCutter()
        ctx = FakeCanvasContext(width=200, height=200, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)
        self.assertEqual(cutter.phase, 0)
        self.assertFalse(cutter.uses_hand_cursor())
        self.assertIsNone(cutter.build_mask(ctx))

        # Phase 0 -> Phase 1
        cutter.on_left_click(ctx, QPointF(108, 108), QPoint(100, 100))
        self.assertEqual(cutter.phase, 1)
        self.assertEqual(cutter.topleft, QPoint(100, 100))
        self.assertFalse(ctx.floating_visible)
        self.assertIsNone(cutter.build_mask(ctx))

        # Phase 1 移動產生半透明預覽 (alpha=110)
        ctx.set_hover_image_pos(QPoint(50, 40))
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(58, 48), QPoint(50, 40)))
        preview, alpha = cutter.get_preview_mask(ctx)
        self.assertIsInstance(preview, RectMaskItem)
        self.assertEqual(alpha, 110)
        self.assertEqual(preview.rect, (50, 40, 50, 60))

        # Phase 1 -> Phase 2（反向點擊應自動正規化並顯示浮動套用按鈕）
        cutter.on_left_click(ctx, QPointF(28, 38), QPoint(20, 30))
        self.assertEqual(cutter.phase, 2)
        self.assertTrue(cutter.uses_hand_cursor())
        self.assertEqual(cutter.topleft, QPoint(20, 30))
        self.assertEqual(cutter.bottomright, QPoint(100, 100))
        self.assertTrue(ctx.floating_visible)
        self.assertEqual(ctx.floating_text, "✓ 套用")

        # 根據裁切器生成遮罩（含端點寬高 right - left + 1）
        built = cutter.build_mask(ctx)
        self.assertIsInstance(built, RectMaskItem)
        self.assertEqual(built.rect, (20, 30, 81, 71))

        preview2, alpha2 = cutter.get_preview_mask(ctx)
        self.assertEqual(alpha2, 178)
        self.assertEqual(preview2.rect, (20, 30, 80, 70))

        # Phase 2 空白處點擊不誤套用
        cutter.on_left_click(ctx, QPointF(150, 150), QPoint(142, 142))
        self.assertEqual(len(ctx.committed_masks), 0)

        # 點擊浮動按鈕套用
        ctx.floating_callback()
        self.assertEqual(len(ctx.committed_masks), 1)
        committed = ctx.committed_masks[0]
        self.assertIsInstance(committed, RectMaskItem)
        self.assertEqual(committed.rect, (20, 30, 81, 71))

    def test_rect_cutter_resize_enter_and_back(self):
        cutter = RectCutter()
        ctx = FakeCanvasContext(width=200, height=200, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)
        cutter.on_left_click(ctx, QPointF(18, 18), QPoint(10, 10))
        cutter.on_left_click(ctx, QPointF(58, 58), QPoint(50, 50))
        self.assertEqual(cutter.phase, 2)

        # 未命中邊線時不攔截拖曳
        self.assertFalse(cutter.on_mouse_press(ctx, QPointF(38, 38)))

        # 命中右下角 (58, 58) 並拖曳至 (68, 78) -> 影像 (60, 70)
        self.assertTrue(cutter.on_mouse_press(ctx, QPointF(58, 58)))
        self.assertEqual(ctx.last_cursor, Qt.CursorShape.SizeFDiagCursor)
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(68, 78), QPoint(60, 70)))
        self.assertEqual(cutter.bottomright, QPoint(60, 70))
        self.assertTrue(cutter.on_mouse_release(ctx, QPointF(68, 78)))

        # Enter 快捷鍵確認套用
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Return))
        self.assertEqual(len(ctx.committed_masks), 1)
        self.assertEqual(ctx.committed_masks[0].rect, (10, 10, 51, 61))

        # 退回流程測試：2 -> 1 -> 0 -> False
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(cutter.phase, 1)
        self.assertFalse(ctx.floating_visible)
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(cutter.phase, 0)
        self.assertFalse(cutter.on_back_or_cancel(ctx))

    def test_rect_cutter_paint_overlay_and_icon_smoke(self):
        cutter = RectCutter()
        ctx = FakeCanvasContext(width=100, height=100)
        ctx.set_hover_image_pos(QPoint(30, 30))
        cutter.enter(ctx)

        img = create_solid_image(120, 120, "#000000")
        p = QPainter(img)
        cutter.on_left_click(ctx, QPointF(18, 18), QPoint(10, 10))
        cutter.paint_overlay(p, ctx)  # Phase 1 預覽虛線與起點標記
        cutter.on_left_click(ctx, QPointF(48, 48), QPoint(40, 40))
        cutter.paint_overlay(p, ctx)  # Phase 2 調整虛線框
        cutter.draw_menu_icon(p, 20.0, 20.0, QColor("#ffffff"))
        p.end()


if __name__ == "__main__":
    unittest.main()
