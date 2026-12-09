import unittest

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QPainter

from src.cutters.polygon_cutter import PolygonCutter, PolygonMaskItem
from tests.helpers import FakeCanvasContext, create_solid_image, ensure_qapp


class TestPolygonCutter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_qapp()

    def test_polygon_mask_item_inside_and_outside_draw(self):
        pts = ((10, 10), (30, 10), (30, 30), (10, 30))

        # invert=False：僅遮蔽框內（實色）
        item_in = PolygonMaskItem(points=pts, invert=False, transparent=False, color="#00ff00")
        img_in = create_solid_image(40, 40, "#ff0000")
        p = QPainter(img_in)
        item_in.draw(p)
        p.end()
        self.assertEqual(img_in.pixelColor(20, 20).name(), "#00ff00")
        self.assertEqual(img_in.pixelColor(5, 5).name(), "#ff0000")

        # invert=True：僅遮蔽框外（透明擦除）
        item_out = PolygonMaskItem(points=pts, invert=True, transparent=True)
        img_out = create_solid_image(40, 40, "#ff0000")
        p = QPainter(img_out)
        item_out.draw(p)
        p.end()
        self.assertEqual(img_out.pixelColor(20, 20).alpha(), 255)
        self.assertEqual(img_out.pixelColor(5, 5).alpha(), 0)

        # 少於 3 點安全忽略與 cache_key 差異
        item_bad = PolygonMaskItem(points=((0, 0), (10, 10)), invert=False)
        img_bad = create_solid_image(20, 20, "#ff0000")
        p = QPainter(img_bad)
        item_bad.draw(p)
        p.end()
        self.assertEqual(img_bad.pixelColor(5, 5).name(), "#ff0000")
        self.assertNotEqual(item_in.cache_key(), item_out.cache_key())

    def test_polygon_cutter_vertex_snapping_invert_drag_build_mask_and_apply(self):
        cutter = PolygonCutter()
        ctx = FakeCanvasContext(width=200, height=200, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)
        self.assertIsNone(cutter.build_mask(ctx))

        # Phase 0 描點（重複相鄰點會被過濾）
        cutter.on_left_click(ctx, QPointF(28, 28), QPoint(20, 20))
        cutter.on_left_click(ctx, QPointF(28, 28), QPoint(20, 20))
        self.assertEqual(len(cutter.points), 1)
        cutter.on_left_click(ctx, QPointF(108, 28), QPoint(100, 20))
        # < 3 點按 Enter 不應閉合
        self.assertFalse(cutter.on_key_press(ctx, Qt.Key.Key_Return))
        self.assertEqual(cutter.phase, 0)

        cutter.on_left_click(ctx, QPointF(108, 108), QPoint(100, 100))
        cutter.on_left_click(ctx, QPointF(28, 108), QPoint(20, 100))
        self.assertEqual(len(cutter.points), 4)
        self.assertIsNone(cutter.build_mask(ctx))

        # 移動靠近起點 (28, 28) 觸發吸附與 PointingHandCursor
        cutter.on_mouse_move(ctx, QPointF(30, 30), QPoint(22, 22))
        self.assertEqual(ctx.last_cursor, Qt.CursorShape.PointingHandCursor)

        # 點擊起點附近閉合進入 Phase 1（預設切框內 invert=False）
        cutter.on_left_click(ctx, QPointF(30, 30), QPoint(22, 22))
        self.assertEqual(cutter.phase, 1)
        self.assertFalse(cutter.invert)

        # 根據裁切器生成遮罩
        built_in = cutter.build_mask(ctx)
        self.assertIsInstance(built_in, PolygonMaskItem)
        self.assertFalse(built_in.invert)

        # 移到多邊形外部 (160, 160) 自動切換 invert=True
        cutter.on_mouse_move(ctx, QPointF(168, 168), QPoint(160, 160))
        self.assertTrue(cutter.invert)
        built_out = cutter.build_mask(ctx)
        self.assertTrue(built_out.invert)

        # 移回內部 (60, 60) 自動切回 invert=False
        cutter.on_mouse_move(ctx, QPointF(68, 68), QPoint(60, 60))
        self.assertFalse(cutter.invert)

        # 停留在邊線 (68, 28) 不應切換 invert（保持當前狀態）
        cutter.on_mouse_move(ctx, QPointF(168, 168), QPoint(160, 160))
        self.assertTrue(cutter.invert)
        cutter.on_mouse_move(ctx, QPointF(68, 28), QPoint(60, 20))
        self.assertTrue(cutter.invert)

        # 命中頂點 2 (108, 108) 並拖曳微調至影像 (120, 120)
        self.assertTrue(cutter.on_mouse_press(ctx, QPointF(108, 108)))
        self.assertEqual(ctx.last_cursor, Qt.CursorShape.SizeAllCursor)
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(128, 128), QPoint(120, 120)))
        self.assertEqual(cutter.points[2], QPoint(120, 120))
        self.assertTrue(cutter.on_mouse_release(ctx, QPointF(128, 128)))

        # 在外部點擊套用 -> 提交 invert=True 的 PolygonMaskItem
        cutter.on_left_click(ctx, QPointF(180, 180), QPoint(172, 172))
        self.assertEqual(len(ctx.committed_masks), 1)
        committed = ctx.committed_masks[0]
        self.assertIsInstance(committed, PolygonMaskItem)
        self.assertTrue(committed.invert)
        self.assertEqual(committed.points[2], (120, 120))

    def test_polygon_collinear_guard_enter_and_back(self):
        cutter = PolygonCutter()
        ctx = FakeCanvasContext(width=200, height=200)
        cutter.enter(ctx)

        # 三點共線（面積為 0）
        cutter.on_left_click(ctx, QPointF(18, 18), QPoint(10, 10))
        cutter.on_left_click(ctx, QPointF(38, 18), QPoint(30, 10))
        cutter.on_left_click(ctx, QPointF(58, 18), QPoint(50, 10))

        # Enter 閉合進 Phase 1，但面積為 0 時 build_mask 回傳 None 且 Enter 應拒絕提交
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Return))
        self.assertEqual(cutter.phase, 1)
        self.assertIsNone(cutter.build_mask(ctx))
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Return))
        self.assertEqual(len(ctx.committed_masks), 0)

        # 退步：Phase 1 -> Phase 0（保留頂點並重設 invert）
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(cutter.phase, 0)
        self.assertFalse(cutter.invert)
        self.assertEqual(len(cutter.points), 3)

        # 逐點彈出直到無點，再退一次回傳 False
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(len(cutter.points), 0)
        self.assertFalse(cutter.on_back_or_cancel(ctx))

    def test_polygon_paint_overlay_and_icon_smoke(self):
        cutter = PolygonCutter()
        ctx = FakeCanvasContext(width=120, height=120)
        ctx.set_hover_image_pos(QPoint(50, 50))
        cutter.enter(ctx)

        img = create_solid_image(140, 140, "#000000")
        p = QPainter(img)
        cutter.on_left_click(ctx, QPointF(18, 18), QPoint(10, 10))
        cutter.on_left_click(ctx, QPointF(68, 18), QPoint(60, 10))
        cutter.on_left_click(ctx, QPointF(48, 68), QPoint(40, 60))
        cutter.paint_overlay(p, ctx)  # Phase 0 折線與輔助線

        cutter.close_draft(ctx)
        cutter.paint_overlay(p, ctx)  # Phase 1 閉合虛線與頂點
        cutter.draw_menu_icon(p, 20.0, 20.0, QColor("#ffffff"))
        p.end()


if __name__ == "__main__":
    unittest.main()
