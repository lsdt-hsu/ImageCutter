import unittest

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QPainter

from src.constants import CUTTER_CONTROL_CURSOR, CUTTER_CONTROL_PANEL
from src.cutters.helpers import RegionCutControlWidget
from src.cutters.rect_cutter import RectCutter, RectMaskItem
from tests.helpers import FakeCanvasContext, create_solid_image, ensure_qapp


class TestRectCutter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_qapp()

    def test_rect_mask_item_draw_solid_and_transparent(self):
        # 實色繪製 + scale + margin_offset
        img = create_solid_image(40, 40, "#ff0000")
        item = RectMaskItem(rect=(5, 5, 10, 10), invert=False, transparent=False, color="#00ff00")
        p = QPainter(img)
        item.draw(p, alpha=255, scale=2.0, margin_offset=4.0)
        p.end()
        # 預期覆蓋範圍：[14, 34) x [14, 34)
        self.assertEqual(img.pixelColor(20, 20).name(), "#00ff00")
        self.assertEqual(img.pixelColor(10, 10).name(), "#ff0000")
        self.assertEqual(img.pixelColor(35, 35).name(), "#ff0000")

        # 透明擦除（切框內）
        img_t = create_solid_image(40, 40, "#ff0000")
        item_t = item.with_style(transparent=True, color="#ffffff")
        p = QPainter(img_t)
        item_t.draw(p, alpha=255, scale=1.0, margin_offset=0.0)
        p.end()
        self.assertEqual(img_t.pixelColor(8, 8).alpha(), 0)
        self.assertEqual(img_t.pixelColor(20, 20).alpha(), 255)

        # 實色繪製（切框外 invert=True）
        item_out_solid = RectMaskItem(rect=(10, 10, 10, 10), invert=True, transparent=False, color="#0000ff")
        img_out_s = create_solid_image(40, 40, "#ff0000")
        p = QPainter(img_out_s)
        item_out_solid.draw(p, alpha=255, scale=1.0, margin_offset=0.0)
        p.end()
        self.assertEqual(img_out_s.pixelColor(15, 15).name(), "#ff0000")
        self.assertEqual(img_out_s.pixelColor(5, 5).name(), "#0000ff")

        # 透明擦除（切框外 invert=True + scale + margin_offset）
        item_out_trans = RectMaskItem(rect=(5, 5, 10, 10), invert=True, transparent=True)
        img_out_t = create_solid_image(40, 40, "#ff0000")
        p = QPainter(img_out_t)
        item_out_trans.draw(p, alpha=255, scale=2.0, margin_offset=4.0)
        p.end()
        self.assertEqual(img_out_t.pixelColor(20, 20).alpha(), 255)
        self.assertEqual(img_out_t.pixelColor(10, 10).alpha(), 0)

        # 零尺寸安全忽略與 cache_key 差異
        zero_item = RectMaskItem(rect=(5, 5, 0, 10))
        img_z = create_solid_image(20, 20, "#ff0000")
        p = QPainter(img_z)
        zero_item.draw(p)
        p.end()
        self.assertEqual(img_z.pixelColor(5, 5).name(), "#ff0000")
        self.assertNotEqual(item.cache_key(), item_t.cache_key())
        self.assertNotEqual(item.cache_key(), item_out_solid.cache_key())

    def test_rect_cutter_cursor_mode_follow_edge_parity_and_apply(self):
        cutter = RectCutter()
        ctx = FakeCanvasContext(width=200, height=200, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)
        self.assertEqual(cutter.phase, 0)
        self.assertEqual(cutter.get_control_mode(), CUTTER_CONTROL_CURSOR)
        self.assertFalse(cutter.can_toggle_control_mode())
        self.assertFalse(cutter.uses_hand_cursor())
        self.assertIsNone(cutter.build_mask(ctx))

        # Phase 0 -> Phase 1
        cutter.on_left_click(ctx, QPointF(108, 108), QPoint(100, 100))
        self.assertEqual(cutter.phase, 1)
        self.assertEqual(cutter.topleft, QPoint(100, 100))
        self.assertFalse(ctx.floating_visible)
        self.assertFalse(ctx.floating_panel_visible)
        self.assertIsNone(cutter.build_mask(ctx))

        # Phase 1 移動產生半透明預覽 (alpha=110，含端點寬高)
        ctx.set_hover_image_pos(QPoint(50, 40))
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(58, 48), QPoint(50, 40)))
        preview, alpha = cutter.get_preview_mask(ctx)
        self.assertIsInstance(preview, RectMaskItem)
        self.assertEqual(alpha, 110)
        self.assertEqual(preview.rect, (50, 40, 51, 61))
        self.assertFalse(preview.invert)

        # Phase 1 -> Phase 2（反向點擊應自動正規化，指哪切哪模式不顯示浮動按鈕或面板）
        cutter.on_left_click(ctx, QPointF(28, 38), QPoint(20, 30))
        self.assertEqual(cutter.phase, 2)
        self.assertTrue(cutter.can_toggle_control_mode())
        self.assertFalse(cutter.uses_hand_cursor())
        self.assertEqual(cutter.topleft, QPoint(20, 30))
        self.assertEqual(cutter.bottomright, QPoint(100, 100))
        self.assertFalse(cutter.invert)
        self.assertFalse(ctx.floating_visible)
        self.assertFalse(ctx.floating_panel_visible)

        # 根據裁切器生成遮罩與預覽遮罩尺寸完全一致（含端點寬高 right - left + 1）
        built = cutter.build_mask(ctx)
        self.assertIsInstance(built, RectMaskItem)
        self.assertEqual(built.rect, (20, 30, 81, 71))
        self.assertFalse(built.invert)

        preview2, alpha2 = cutter.get_preview_mask(ctx)
        self.assertEqual(alpha2, 178)
        self.assertEqual(preview2.rect, built.rect)
        self.assertFalse(preview2.invert)

        # 移到框外 (150, 150) 自動切換 invert=True
        cutter.on_mouse_move(ctx, QPointF(158, 158), QPoint(150, 150))
        self.assertTrue(cutter.invert)
        self.assertTrue(cutter.build_mask(ctx).invert)

        # 移回框內 (60, 60) 自動切回 invert=False
        cutter.on_mouse_move(ctx, QPointF(68, 68), QPoint(60, 60))
        self.assertFalse(cutter.invert)

        # 停留在邊線上 (68, 38) 不應切換 invert（維持切換前狀態）
        cutter.on_mouse_move(ctx, QPointF(158, 158), QPoint(150, 150))
        self.assertTrue(cutter.invert)
        cutter.on_mouse_move(ctx, QPointF(68, 38), QPoint(60, 30))
        self.assertTrue(cutter.invert)

        # 指哪切哪模式下點擊框外即套用 invert=True 遮罩
        cutter.on_left_click(ctx, QPointF(168, 168), QPoint(160, 160))
        self.assertEqual(len(ctx.committed_masks), 1)
        committed = ctx.committed_masks[0]
        self.assertIsInstance(committed, RectMaskItem)
        self.assertEqual(committed.rect, (20, 30, 81, 71))
        self.assertTrue(committed.invert)

    def test_rect_cutter_single_pixel_preview_build_parity(self):
        cutter = RectCutter()
        ctx = FakeCanvasContext(width=100, height=100, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)

        cutter.on_left_click(ctx, QPointF(28, 28), QPoint(20, 20))
        ctx.set_hover_image_pos(QPoint(20, 20))
        p1, _ = cutter.get_preview_mask(ctx)
        self.assertEqual(p1.rect, (20, 20, 1, 1))

        cutter.on_left_click(ctx, QPointF(28, 28), QPoint(20, 20))
        built = cutter.build_mask(ctx)
        p2, _ = cutter.get_preview_mask(ctx)
        self.assertEqual(built.rect, (20, 20, 1, 1))
        self.assertEqual(p2.rect, built.rect)

    def test_rect_cutter_panel_mode_space_toggle_and_buttons(self):
        mode_changes: list[str] = []
        cutter = RectCutter(
            control_mode=CUTTER_CONTROL_CURSOR,
            on_control_mode_changed=mode_changes.append,
        )
        ctx = FakeCanvasContext(width=200, height=200, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)
        cutter.on_left_click(ctx, QPointF(28, 28), QPoint(20, 20))
        cutter.on_left_click(ctx, QPointF(88, 88), QPoint(80, 80))
        self.assertEqual(cutter.phase, 2)
        self.assertFalse(ctx.floating_panel_visible)

        # Space 切換至浮動控制列模式
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Space))
        self.assertEqual(cutter.get_control_mode(), CUTTER_CONTROL_PANEL)
        self.assertEqual(mode_changes, [CUTTER_CONTROL_PANEL])
        self.assertTrue(cutter.uses_hand_cursor())
        self.assertTrue(ctx.floating_panel_visible)
        self.assertIsInstance(ctx.floating_panel_widget, RegionCutControlWidget)

        widget: RegionCutControlWidget = ctx.floating_panel_widget
        self.assertTrue(widget.btn_inside.isChecked())
        self.assertFalse(widget.btn_outside.isChecked())

        # 控制列模式下移動游標至框外不自動改變 invert，空白處點擊亦不誤套用
        cutter.on_mouse_move(ctx, QPointF(168, 168), QPoint(160, 160))
        self.assertFalse(cutter.invert)
        cutter.on_left_click(ctx, QPointF(168, 168), QPoint(160, 160))
        self.assertEqual(len(ctx.committed_masks), 0)

        # 點擊控制列「切框外」與「切框內」按鈕
        widget.btn_outside.click()
        self.assertTrue(cutter.invert)
        self.assertFalse(widget.btn_inside.isChecked())
        self.assertTrue(widget.btn_outside.isChecked())
        widget.btn_inside.click()
        self.assertFalse(cutter.invert)
        widget.btn_outside.click()
        self.assertTrue(cutter.invert)

        # 點擊控制列「指哪切哪」切回並隱藏面板，保留當前 invert=True 狀態
        widget.btn_cursor_mode.click()
        self.assertEqual(cutter.get_control_mode(), CUTTER_CONTROL_CURSOR)
        self.assertEqual(mode_changes, [CUTTER_CONTROL_PANEL, CUTTER_CONTROL_CURSOR])
        self.assertFalse(ctx.floating_panel_visible)
        self.assertFalse(cutter.uses_hand_cursor())

        # 再按 Space 切回控制列，面板按鈕應同步顯示切框外
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Space))
        self.assertTrue(ctx.floating_panel_visible)
        self.assertTrue(widget.btn_outside.isChecked())

        # 點擊控制列「✓ 套用」提交遮罩
        widget.btn_apply.click()
        self.assertEqual(len(ctx.committed_masks), 1)
        self.assertTrue(ctx.committed_masks[0].invert)

        # 退回 Phase 1 應隱藏面板並重設 invert
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(cutter.phase, 1)
        self.assertFalse(cutter.invert)
        self.assertFalse(ctx.floating_panel_visible)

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
        # 拖曳調整尺寸中按 Space 不應切換模式
        self.assertFalse(cutter.on_key_press(ctx, Qt.Key.Key_Space))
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
        self.assertFalse(ctx.floating_panel_visible)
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
        cutter.paint_overlay(p, ctx)  # Phase 2 調整虛線框與四角控制點
        cutter.draw_menu_icon(p, 20.0, 20.0, QColor("#ffffff"))
        p.end()


if __name__ == "__main__":
    unittest.main()
