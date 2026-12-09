import unittest
from unittest.mock import patch

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QPainter

from src.constants import CUTTER_CONTROL_CURSOR, CUTTER_CONTROL_PANEL
from src.cutters.ellipse_cutter import EllipseCutter, EllipseMaskItem
from src.cutters.helpers import RegionCutControlWidget
from tests.helpers import FakeCanvasContext, create_solid_image, ensure_qapp


class TestEllipseCutter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_qapp()

    def test_ellipse_mask_item_draw_inside_and_outside(self):
        # 實色繪製 + scale + margin_offset：預期外接矩形 [14, 34) x [14, 34)
        img = create_solid_image(40, 40, "#ff0000")
        item = EllipseMaskItem(rect=(5, 5, 10, 10), invert=False, transparent=False, color="#00ff00")
        p = QPainter(img)
        item.draw(p, alpha=255, scale=2.0, margin_offset=4.0)
        p.end()
        self.assertEqual(img.pixelColor(24, 24).name(), "#00ff00")  # 圓心在橢圓內
        self.assertEqual(img.pixelColor(15, 15).name(), "#ff0000")  # 外接矩形角落不在橢圓內
        self.assertEqual(img.pixelColor(5, 5).name(), "#ff0000")

        # 透明擦除（切框內）
        img_t = create_solid_image(40, 40, "#ff0000")
        item_t = item.with_style(transparent=True, color="#ffffff")
        p = QPainter(img_t)
        item_t.draw(p, alpha=255, scale=1.0, margin_offset=0.0)
        p.end()
        self.assertEqual(img_t.pixelColor(10, 10).alpha(), 0)
        self.assertEqual(img_t.pixelColor(6, 6).alpha(), 255)

        # 實色繪製（切框外 invert=True）：外接矩形角落亦應被遮蔽
        item_out_solid = EllipseMaskItem(rect=(10, 10, 20, 20), invert=True, transparent=False, color="#0000ff")
        img_out_s = create_solid_image(40, 40, "#ff0000")
        p = QPainter(img_out_s)
        item_out_solid.draw(p, alpha=255, scale=1.0, margin_offset=0.0)
        p.end()
        self.assertEqual(img_out_s.pixelColor(20, 20).name(), "#ff0000")  # 橢圓內保留
        self.assertEqual(img_out_s.pixelColor(11, 11).name(), "#0000ff")  # 外接矩形角落被反選遮蔽
        self.assertEqual(img_out_s.pixelColor(4, 4).name(), "#0000ff")

        # 透明擦除（切框外 invert=True + scale + margin_offset）
        item_out_trans = EllipseMaskItem(rect=(5, 5, 10, 10), invert=True, transparent=True)
        img_out_t = create_solid_image(40, 40, "#ff0000")
        p = QPainter(img_out_t)
        item_out_trans.draw(p, alpha=255, scale=2.0, margin_offset=4.0)
        p.end()
        self.assertEqual(img_out_t.pixelColor(24, 24).alpha(), 255)
        self.assertEqual(img_out_t.pixelColor(10, 10).alpha(), 0)

        # 零尺寸安全忽略與 cache_key 差異
        zero_item = EllipseMaskItem(rect=(5, 5, 0, 10))
        img_z = create_solid_image(20, 20, "#ff0000")
        p = QPainter(img_z)
        zero_item.draw(p)
        p.end()
        self.assertEqual(img_z.pixelColor(5, 5).name(), "#ff0000")
        self.assertNotEqual(item.cache_key(), item_t.cache_key())
        self.assertNotEqual(item.cache_key(), item_out_solid.cache_key())

    def test_ellipse_cutter_cursor_mode_true_ellipse_hit_test_and_apply(self):
        cutter = EllipseCutter()
        ctx = FakeCanvasContext(width=200, height=200, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)
        self.assertEqual(cutter.phase, 0)
        self.assertEqual(cutter.get_control_mode(), CUTTER_CONTROL_CURSOR)
        self.assertFalse(cutter.can_toggle_control_mode())
        self.assertFalse(cutter.uses_hand_cursor())
        self.assertIsNone(cutter.build_mask(ctx))

        # Phase 0 -> Phase 1
        cutter.on_left_click(ctx, QPointF(128, 128), QPoint(120, 120))
        self.assertEqual(cutter.phase, 1)
        ctx.set_hover_image_pos(QPoint(40, 30))
        preview1, alpha1 = cutter.get_preview_mask(ctx)
        self.assertIsInstance(preview1, EllipseMaskItem)
        self.assertEqual(alpha1, 110)
        self.assertEqual(preview1.rect, (40, 30, 81, 91))
        self.assertFalse(preview1.invert)

        # Phase 1 -> Phase 2（反向點擊正規化為 (20, 20)~(120, 120)）
        cutter.on_left_click(ctx, QPointF(28, 28), QPoint(20, 20))
        self.assertEqual(cutter.phase, 2)
        self.assertTrue(cutter.can_toggle_control_mode())
        self.assertFalse(cutter.uses_hand_cursor())
        self.assertFalse(cutter.invert)
        self.assertFalse(ctx.floating_panel_visible)

        built = cutter.build_mask(ctx)
        self.assertIsInstance(built, EllipseMaskItem)
        self.assertEqual(built.rect, (20, 20, 101, 101))
        preview2, alpha2 = cutter.get_preview_mask(ctx)
        self.assertEqual(alpha2, 178)
        self.assertEqual(preview2.rect, built.rect)

        # 移到外接矩形角落 (32, 32)（Widget (40, 40)，距邊線 12px > 8px，但在橢圓曲線外）-> 應切換為 invert=True
        cutter.on_mouse_move(ctx, QPointF(40, 40), QPoint(32, 32))
        self.assertTrue(cutter.invert)

        # 移回橢圓內部 (70, 70)（Widget (78, 78)）-> 切回 invert=False
        cutter.on_mouse_move(ctx, QPointF(78, 78), QPoint(70, 70))
        self.assertFalse(cutter.invert)

        # 移到框外後再停留在上邊線 (78, 28) -> 維持當前 invert=True
        cutter.on_mouse_move(ctx, QPointF(168, 168), QPoint(160, 160))
        self.assertTrue(cutter.invert)
        cutter.on_mouse_move(ctx, QPointF(78, 28), QPoint(70, 20))
        self.assertTrue(cutter.invert)

        # 在外接矩形角落點擊直接套用 invert=True 的 EllipseMaskItem
        cutter.on_left_click(ctx, QPointF(40, 40), QPoint(32, 32))
        self.assertEqual(len(ctx.committed_masks), 1)
        committed = ctx.committed_masks[0]
        self.assertIsInstance(committed, EllipseMaskItem)
        self.assertEqual(committed.rect, (20, 20, 101, 101))
        self.assertTrue(committed.invert)

    def test_ellipse_cutter_shift_circle_lock_phase1_and_resize(self):
        # 幾何輔助函式：各方向約束與影像邊界夾限
        self.assertEqual(
            EllipseCutter.constrain_square_point(QPoint(50, 50), QPoint(90, 70), (200, 200)),
            QPoint(90, 90),
        )
        self.assertEqual(
            EllipseCutter.constrain_square_point(QPoint(50, 50), QPoint(10, 35), (200, 200)),
            QPoint(10, 10),
        )
        # X 方向僅剩 19px 空間（寬 100 -> max x=99），即使 dy=60 仍夾限成邊長 19 的正方形
        self.assertEqual(
            EllipseCutter.constrain_square_point(QPoint(80, 20), QPoint(95, 80), (100, 100)),
            QPoint(99, 39),
        )

        # resize_box_square：四角維持對角固定並等比例，邊線 handle 正常單軸調整
        tl, br = EllipseCutter.resize_box_square(
            QPoint(20, 20), QPoint(60, 60), 'br', QPoint(90, 70), (200, 200)
        )
        self.assertEqual((tl, br), (QPoint(20, 20), QPoint(90, 90)))

        tl_tl, br_tl = EllipseCutter.resize_box_square(
            QPoint(30, 30), QPoint(80, 80), 'tl', QPoint(10, 50), (200, 200)
        )
        self.assertEqual((tl_tl, br_tl), (QPoint(10, 10), QPoint(80, 80)))

        tl_edge, br_edge = EllipseCutter.resize_box_square(
            QPoint(20, 20), QPoint(60, 60), 'right', QPoint(90, 70), (200, 200)
        )
        self.assertEqual((tl_edge, br_edge), (QPoint(20, 20), QPoint(90, 60)))

        # Phase 1 與 Phase 2 按住 Shift 流程
        cutter = EllipseCutter()
        ctx = FakeCanvasContext(width=200, height=200, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)
        cutter.on_left_click(ctx, QPointF(28, 28), QPoint(20, 20))
        ctx.set_hover_image_pos(QPoint(70, 45))

        with patch.object(EllipseCutter, "_is_shift_pressed", return_value=True):
            self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Shift))
            prev, _ = cutter.get_preview_mask(ctx)
            self.assertEqual(prev.rect, (20, 20, 51, 51))  # w == h 正圓預覽

            cutter.on_left_click(ctx, QPointF(78, 53), QPoint(70, 45))
            self.assertEqual(cutter.phase, 2)
            self.assertEqual((cutter.topleft, cutter.bottomright), (QPoint(20, 20), QPoint(70, 70)))

            # Phase 2 拖曳右下角並按住 Shift 保持正圓
            self.assertTrue(cutter.on_mouse_press(ctx, QPointF(78, 78)))
            self.assertTrue(cutter.on_mouse_move(ctx, QPointF(108, 88), QPoint(100, 80)))
            self.assertEqual((cutter.topleft, cutter.bottomright), (QPoint(20, 20), QPoint(100, 100)))
            self.assertTrue(cutter.on_mouse_release(ctx, QPointF(108, 88)))

    def test_ellipse_cutter_panel_mode_space_toggle_and_buttons(self):
        mode_changes: list[str] = []
        cutter = EllipseCutter(
            control_mode=CUTTER_CONTROL_CURSOR,
            on_control_mode_changed=mode_changes.append,
        )
        ctx = FakeCanvasContext(width=200, height=200, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)
        cutter.on_left_click(ctx, QPointF(28, 28), QPoint(20, 20))
        cutter.on_left_click(ctx, QPointF(88, 88), QPoint(80, 80))

        # Space 切換至浮動控制列
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Space))
        self.assertEqual(cutter.get_control_mode(), CUTTER_CONTROL_PANEL)
        self.assertEqual(mode_changes, [CUTTER_CONTROL_PANEL])
        self.assertTrue(cutter.uses_hand_cursor())
        self.assertTrue(ctx.floating_panel_visible)
        self.assertIsInstance(ctx.floating_panel_widget, RegionCutControlWidget)

        widget: RegionCutControlWidget = ctx.floating_panel_widget
        # 游標移至框外不改變 invert，空白處點擊不誤套用
        cutter.on_mouse_move(ctx, QPointF(168, 168), QPoint(160, 160))
        self.assertFalse(cutter.invert)
        cutter.on_left_click(ctx, QPointF(168, 168), QPoint(160, 160))
        self.assertEqual(len(ctx.committed_masks), 0)

        # 控制列切換內外與模式並套用
        widget.btn_outside.click()
        self.assertTrue(cutter.invert)
        widget.btn_cursor_mode.click()
        self.assertEqual(cutter.get_control_mode(), CUTTER_CONTROL_CURSOR)
        self.assertFalse(ctx.floating_panel_visible)
        self.assertFalse(cutter.uses_hand_cursor())

        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Space))
        self.assertTrue(widget.btn_outside.isChecked())
        widget.btn_apply.click()
        self.assertEqual(len(ctx.committed_masks), 1)
        self.assertIsInstance(ctx.committed_masks[0], EllipseMaskItem)
        self.assertTrue(ctx.committed_masks[0].invert)

        # 退回 Phase 1 應隱藏控制列並重設 invert
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(cutter.phase, 1)
        self.assertFalse(cutter.invert)
        self.assertFalse(ctx.floating_panel_visible)

    def test_ellipse_cutter_single_pixel_parity_and_paint_smoke(self):
        cutter = EllipseCutter()
        ctx = FakeCanvasContext(width=120, height=120, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)

        cutter.on_left_click(ctx, QPointF(28, 28), QPoint(20, 20))
        ctx.set_hover_image_pos(QPoint(20, 20))
        p1, _ = cutter.get_preview_mask(ctx)
        self.assertEqual(p1.rect, (20, 20, 1, 1))

        img = create_solid_image(140, 140, "#000000")
        p = QPainter(img)
        cutter.paint_overlay(p, ctx)  # Phase 1 預覽

        cutter.on_left_click(ctx, QPointF(68, 88), QPoint(60, 80))
        built = cutter.build_mask(ctx)
        p2, _ = cutter.get_preview_mask(ctx)
        self.assertEqual(built.rect, (20, 20, 41, 61))
        self.assertEqual(p2.rect, built.rect)

        cutter.on_mouse_press(ctx, QPointF(68, 88))
        cutter.paint_overlay(p, ctx)  # Phase 2 含高亮控制點
        cutter.on_mouse_release(ctx, QPointF(68, 88))
        cutter.draw_menu_icon(p, 20.0, 20.0, QColor("#ffffff"))
        p.end()


if __name__ == "__main__":
    unittest.main()
