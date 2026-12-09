import unittest

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QKeyEvent, QPainter

from src.cutters.one_cut import CropConfirmDialog, OneCutCutter, OneCutMaskItem
from src.utils import get_line_abc
from tests.helpers import FakeCanvasContext, create_solid_image, ensure_qapp


class TestOneCutCutter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_qapp()

    def test_one_cut_mask_item_horizontal_vertical_diagonal(self):
        # 1. 水平線 y = 20 -> A=0, B=-10, C=200 (p1=(0,20), p2=(10,20))
        A, B, C = get_line_abc(QPoint(0, 20), QPoint(10, 20))
        # side=-1 遮蔽 A*x + B*y + C < 0 => -10*y + 200 < 0 => y > 20（下半部）
        item_h = OneCutMaskItem(line=(A, B, C), side=-1.0, transparent=False, color="#00ff00")
        img = create_solid_image(40, 40, "#ff0000")
        p = QPainter(img)
        item_h.draw(p)
        p.end()
        self.assertEqual(img.pixelColor(20, 30).name(), "#00ff00")
        self.assertEqual(img.pixelColor(20, 10).name(), "#ff0000")

        # 2. 垂直線 x = 15，透明擦除左側
        Av, Bv, Cv = get_line_abc(QPoint(15, 0), QPoint(15, 10))
        side_left = 1.0 if (Av * 5 + Bv * 20 + Cv) >= 0 else -1.0
        item_v = OneCutMaskItem(line=(Av, Bv, Cv), side=side_left, transparent=True)
        img_v = create_solid_image(40, 40, "#ff0000")
        p = QPainter(img_v)
        item_v.draw(p)
        p.end()
        self.assertEqual(img_v.pixelColor(5, 20).alpha(), 0)
        self.assertEqual(img_v.pixelColor(30, 20).alpha(), 255)

        # 3. 斜線 x = y
        Ad, Bd, Cd = get_line_abc(QPoint(0, 0), QPoint(20, 20))
        side_above = 1.0 if (Ad * 30 + Bd * 5 + Cd) >= 0 else -1.0
        item_d = OneCutMaskItem(line=(Ad, Bd, Cd), side=side_above, transparent=False, color="#0000ff")
        img_d = create_solid_image(40, 40, "#ff0000")
        p = QPainter(img_d)
        item_d.draw(p)
        p.end()
        self.assertEqual(img_d.pixelColor(30, 5).name(), "#0000ff")
        self.assertEqual(img_d.pixelColor(5, 30).name(), "#ff0000")

        # 4. 退化線 (A=0, B=0) 安全忽略與 cache_key 差異
        item_bad = OneCutMaskItem(line=(0.0, 0.0, 0.0), side=1.0)
        img_bad = create_solid_image(20, 20, "#ff0000")
        p = QPainter(img_bad)
        item_bad.draw(p)
        p.end()
        self.assertEqual(img_bad.pixelColor(10, 10).name(), "#ff0000")
        self.assertNotEqual(
            OneCutMaskItem(line=(A, B, C), side=1.0).cache_key(),
            OneCutMaskItem(line=(A, B, C), side=-1.0).cache_key(),
        )

    def test_one_cut_cutter_three_phases_build_mask_and_confirm_outcomes(self):
        outcome = ['ok']
        cutter = OneCutCutter(confirm_handler=lambda _parent: outcome[0])
        ctx = FakeCanvasContext(width=200, height=200)
        cutter.enter(ctx)
        self.assertEqual(cutter.phase, 0)
        self.assertIsNone(cutter.build_mask(ctx))

        # Phase 0 -> 1
        cutter.on_left_click(ctx, QPointF(28, 58), QPoint(20, 50))
        self.assertEqual(cutter.phase, 1)
        self.assertIsNone(cutter.build_mask(ctx))
        self.assertIsNone(cutter.get_preview_mask(ctx)[0])

        # Phase 1 移動同步游標並重繪
        cutter.on_mouse_move(ctx, QPointF(108, 58), QPoint(100, 50))
        self.assertEqual(cutter.mouse_pos, QPoint(100, 50))

        # Phase 1 -> 2
        cutter.on_left_click(ctx, QPointF(108, 58), QPoint(100, 50))
        self.assertEqual(cutter.phase, 2)

        # Phase 2 移動滑鼠，根據裁切器生成遮罩與預覽半平面方向
        cutter.on_mouse_move(ctx, QPointF(58, 18), QPoint(50, 10))
        built_top = cutter.build_mask(ctx)
        preview_top, alpha_top = cutter.get_preview_mask(ctx)
        self.assertIsInstance(built_top, OneCutMaskItem)
        self.assertEqual(built_top, preview_top)
        self.assertEqual(alpha_top, 178)

        cutter.on_mouse_move(ctx, QPointF(58, 108), QPoint(50, 100))
        preview_bottom, _ = cutter.get_preview_mask(ctx)
        self.assertNotEqual(preview_top.side, preview_bottom.side)

        # 'not_ready' 應留在 Phase 2
        outcome[0] = 'not_ready'
        cutter.on_left_click(ctx, QPointF(58, 108), QPoint(50, 100))
        self.assertEqual(cutter.phase, 2)
        self.assertEqual(len(ctx.committed_masks), 0)

        # 'abandon' 應呼叫 cancel_cutter()
        outcome[0] = 'abandon'
        cutter.on_left_click(ctx, QPointF(58, 108), QPoint(50, 100))
        self.assertEqual(ctx.cancelled_count, 1)
        self.assertEqual(len(ctx.committed_masks), 0)

        # 'ok' 應提交 OneCutMaskItem
        outcome[0] = 'ok'
        cutter.on_left_click(ctx, QPointF(58, 108), QPoint(50, 100))
        self.assertEqual(len(ctx.committed_masks), 1)
        self.assertIsInstance(ctx.committed_masks[0], OneCutMaskItem)

    def test_one_cut_cutter_back_and_overlay_smoke(self):
        cutter = OneCutCutter(confirm_handler=lambda _p: 'ok')
        ctx = FakeCanvasContext(width=100, height=100)
        cutter.enter(ctx)

        img = create_solid_image(120, 120, "#000000")
        p = QPainter(img)
        cutter.on_left_click(ctx, QPointF(18, 28), QPoint(10, 20))
        cutter.on_mouse_move(ctx, QPointF(68, 28), QPoint(60, 20))
        cutter.paint_overlay(p, ctx)  # Phase 1 虛線

        cutter.on_left_click(ctx, QPointF(68, 28), QPoint(60, 20))
        cutter.paint_overlay(p, ctx)  # Phase 2 實線
        cutter.draw_menu_icon(p, 20.0, 20.0, QColor("#ffffff"))
        p.end()

        # 退步：2 -> 1 -> 0 -> False
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(cutter.phase, 1)
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(cutter.phase, 0)
        self.assertFalse(cutter.on_back_or_cancel(ctx))

    def test_crop_confirm_dialog_actions(self):
        dlg = CropConfirmDialog()
        dlg.btn_ok.click()
        self.assertEqual(dlg.result_code, 'ok')

        dlg2 = CropConfirmDialog()
        dlg2.btn_abandon.click()
        self.assertEqual(dlg2.result_code, 'abandon')

        dlg3 = CropConfirmDialog()
        esc_ev = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        dlg3.keyPressEvent(esc_ev)
        self.assertEqual(dlg3.result_code, 'not_ready')


if __name__ == "__main__":
    unittest.main()
