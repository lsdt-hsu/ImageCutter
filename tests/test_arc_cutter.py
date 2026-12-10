import math
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QPainter

from src.constants import (
    ARC_CURVE_BEZIER,
    ARC_CURVE_CIRCULAR,
    CUTTER_CONTROL_CURSOR,
    CUTTER_CONTROL_PANEL,
)
from src.cutters.arc_cutter import (
    ArcCutControlWidget,
    ArcCutter,
    ArcMaskItem,
    arc_shape_has_valid_area,
    chord_ratio_to_world,
    world_to_chord_ratio,
)
from src.i18n import t
from tests.helpers import FakeCanvasContext, create_solid_image, ensure_qapp


class TestArcCutter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_qapp()

    def test_chord_ratio_round_trip_and_scale_invariance(self):
        p1 = (20.0, 40.0)
        p2 = (140.0, 100.0)
        pt = (65.0, 110.0)
        ratio = world_to_chord_ratio(p1, p2, pt)
        reconstructed = chord_ratio_to_world(p1, p2, ratio)
        self.assertAlmostEqual(reconstructed.x(), pt[0], places=6)
        self.assertAlmostEqual(reconstructed.y(), pt[1], places=6)

        # 縮放 + 平移後，相同比例應對應線性變換後的相同點
        scale = 2.5
        offset = 8.0
        sp1 = (offset + p1[0] * scale, offset + p1[1] * scale)
        sp2 = (offset + p2[0] * scale, offset + p2[1] * scale)
        scaled_pt = chord_ratio_to_world(sp1, sp2, ratio)
        self.assertAlmostEqual(scaled_pt.x(), offset + pt[0] * scale, places=6)
        self.assertAlmostEqual(scaled_pt.y(), offset + pt[1] * scale, places=6)

        # 端點重合退化不拋錯
        self.assertEqual(world_to_chord_ratio((10.0, 10.0), (10.0, 10.0), (50.0, 50.0)), (0.5, 0.0))

    def test_arc_mask_item_bezier_circular_crescent_lens_and_invert(self):
        # 1. 對稱自由弓型 (Bezier)：p1=(20, 40), p2=(120, 40), 下彎至 (70, 90) -> h=0.5
        img_bez = create_solid_image(140, 140, "#ff0000")
        m_bez = ArcMaskItem(
            p1=(20.0, 40.0),
            p2=(120.0, 40.0),
            arc1_ratio=(0.5, 0.5),
            arc2_ratio=(0.5, 0.0),
            curve_mode=ARC_CURVE_BEZIER,
            invert=False,
            transparent=False,
            color="#00ff00",
        )
        p = QPainter(img_bez)
        m_bez.draw(p, alpha=255, scale=1.0, margin_offset=0.0)
        p.end()
        # 弓型內部 (70, 65) 應被覆蓋；弧頂 (70, 88) 在內、(70, 94) 在外；弦上方 (70, 35) 在外
        self.assertEqual(img_bez.pixelColor(70, 65).name(), "#00ff00")
        self.assertEqual(img_bez.pixelColor(70, 88).name(), "#00ff00")
        self.assertEqual(img_bez.pixelColor(70, 94).name(), "#ff0000")
        self.assertEqual(img_bez.pixelColor(70, 35).name(), "#ff0000")

        # 偏斜自由弓型：左側斜拉 (u=0.2, h=0.5) -> 左側 (40, 75) 在內，右側對稱點 (105, 75) 在外
        img_skew = create_solid_image(140, 140, "#ff0000")
        m_skew = ArcMaskItem(
            p1=(20.0, 40.0),
            p2=(120.0, 40.0),
            arc1_ratio=(0.2, 0.5),
            curve_mode=ARC_CURVE_BEZIER,
            transparent=False,
            color="#00ff00",
        )
        p = QPainter(img_skew)
        m_skew.draw(p)
        p.end()
        self.assertEqual(img_skew.pixelColor(40, 75).name(), "#00ff00")
        self.assertEqual(img_skew.pixelColor(105, 75).name(), "#ff0000")

        # 2. 正圓弧半月型 (Circular)：p1=(20, 40), p2=(120, 40), h=0.5 -> 以 (70, 40) 為圓心、半徑 50 的下半圓
        img_circ = create_solid_image(140, 140, "#ff0000")
        m_circ = ArcMaskItem(
            p1=(20.0, 40.0),
            p2=(120.0, 40.0),
            arc1_ratio=(0.25, 0.5),  # circular 模式自動對稱取中垂線
            curve_mode=ARC_CURVE_CIRCULAR,
            transparent=False,
            color="#0000ff",
        )
        p = QPainter(img_circ)
        m_circ.draw(p)
        p.end()
        # 距離圓心 (70, 40) 距離約 45 < 50（在 45° 方向約 (101, 71)）應在半圓內；距離 55（(109, 79)）應在外
        self.assertEqual(img_circ.pixelColor(70, 86).name(), "#0000ff")
        self.assertEqual(img_circ.pixelColor(101, 71).name(), "#0000ff")
        self.assertEqual(img_circ.pixelColor(109, 79).name(), "#ff0000")
        self.assertEqual(img_circ.pixelColor(70, 35).name(), "#ff0000")

        # 3. 雙邊同側拉彎 -> 新月型 (Crescent)：arc1 h=0.6 (y=100), arc2 h=0.25 (y=65)
        img_cres = create_solid_image(140, 140, "#ff0000")
        m_cres = ArcMaskItem(
            p1=(20.0, 40.0),
            p2=(120.0, 40.0),
            arc1_ratio=(0.5, 0.6),
            arc2_ratio=(0.5, 0.25),
            curve_mode=ARC_CURVE_BEZIER,
            transparent=False,
            color="#00ff00",
        )
        p = QPainter(img_cres)
        m_cres.draw(p)
        p.end()
        self.assertEqual(img_cres.pixelColor(70, 55).name(), "#ff0000")  # 新月內凹處不遮罩
        self.assertEqual(img_cres.pixelColor(70, 82).name(), "#00ff00")  # 月身區域被遮罩

        # 4. 雙邊異側拉彎 -> 葉片／透鏡型 (Lens)：arc1 h=0.4 (下彎), arc2 h=-0.4 (上彎)
        img_lens = create_solid_image(140, 140, "#ff0000")
        m_lens = ArcMaskItem(
            p1=(20.0, 70.0),
            p2=(120.0, 70.0),
            arc1_ratio=(0.5, 0.4),
            arc2_ratio=(0.5, -0.4),
            curve_mode=ARC_CURVE_BEZIER,
            transparent=False,
            color="#00ff00",
        )
        p = QPainter(img_lens)
        m_lens.draw(p)
        p.end()
        self.assertEqual(img_lens.pixelColor(70, 45).name(), "#00ff00")  # 上半葉
        self.assertEqual(img_lens.pixelColor(70, 95).name(), "#00ff00")  # 下半葉
        self.assertEqual(img_lens.pixelColor(70, 18).name(), "#ff0000")

        # 5. Invert=True 透明擦除 + scale + margin_offset
        img_inv = create_solid_image(100, 100, "#ff0000")
        m_inv = ArcMaskItem(
            p1=(10.0, 20.0),
            p2=(40.0, 20.0),
            arc1_ratio=(0.5, 0.5),
            curve_mode=ARC_CURVE_CIRCULAR,
            invert=True,
            transparent=True,
        )
        p = QPainter(img_inv)
        m_inv.draw(p, alpha=255, scale=2.0, margin_offset=4.0)
        p.end()
        # 轉換後圓心 (4 + 25*2, 4 + 20*2) = (54, 44), 半徑 30 -> (54, 60) 在半圓內保留 alpha=255；(10, 10) 在外被擦除 alpha=0
        self.assertEqual(img_inv.pixelColor(54, 60).alpha(), 255)
        self.assertEqual(img_inv.pixelColor(10, 10).alpha(), 0)

        # 6. 退化零面積安全忽略與 cache_key 差異
        self.assertFalse(arc_shape_has_valid_area((10, 10), (10, 10), (0.5, 0.5), (0.5, 0.0), ARC_CURVE_BEZIER))
        self.assertFalse(arc_shape_has_valid_area((10, 10), (90, 10), (0.5, 0.0), (0.5, 0.0), ARC_CURVE_BEZIER))
        zero_item = ArcMaskItem(p1=(10.0, 10.0), p2=(90.0, 10.0), arc1_ratio=(0.5, 0.0))
        img_z = create_solid_image(100, 100, "#ff0000")
        p = QPainter(img_z)
        zero_item.draw(p)
        p.end()
        self.assertEqual(img_z.pixelColor(50, 10).name(), "#ff0000")
        self.assertNotEqual(m_bez.cache_key(), m_circ.cache_key())
        self.assertNotEqual(m_bez.cache_key(), m_bez.with_style(transparent=True, color="#123456").cache_key())

    def test_arc_cutter_phases_both_gestures_and_back_navigation(self):
        cutter = ArcCutter()
        ctx = FakeCanvasContext(width=240, height=240, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)
        self.assertEqual(cutter.phase, 0)
        self.assertFalse(cutter.can_toggle_control_mode())
        self.assertIsNone(cutter.build_mask(ctx))

        # Phase 0 -> 1
        cutter.on_left_click(ctx, QPointF(28, 68), QPoint(20, 60))
        self.assertEqual(cutter.phase, 1)

        # 重合點不應進入 Phase 2
        cutter.on_left_click(ctx, QPointF(28, 68), QPoint(20, 60))
        self.assertEqual(cutter.phase, 1)

        # Phase 1 -> 2
        cutter.on_left_click(ctx, QPointF(148, 68), QPoint(140, 60))
        self.assertEqual(cutter.phase, 2)

        # Phase 2 在線外按下應回傳 False（讓畫布保留平移能力）
        self.assertFalse(cutter.on_mouse_press(ctx, QPointF(88, 160)))

        # Phase 2 手勢 A：點擊弦線旁直接定點進入 Phase 3
        ctx.set_hover_image_pos(QPoint(80, 110))
        prev2, alpha2 = cutter.get_preview_mask(ctx)
        self.assertIsInstance(prev2, ArcMaskItem)
        self.assertEqual(alpha2, 110)
        cutter.on_left_click(ctx, QPointF(88, 118), QPoint(80, 110))
        self.assertEqual(cutter.phase, 3)
        self.assertTrue(cutter.can_toggle_control_mode())
        self.assertEqual(cutter.curve_mode, ARC_CURVE_BEZIER)

        # 逐階退回：Phase 3 -> 2 -> 1 -> 0 -> False
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(cutter.phase, 2)

        # Phase 2 手勢 B：點擊弦線上按下拖曳拉出弧度，放開進入 Phase 3
        self.assertTrue(cutter.on_mouse_press(ctx, QPointF(88, 68)))  # 弦中點 (80, 60) -> widget (88, 68)
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(68, 128), QPoint(60, 120)))
        self.assertTrue(cutter.on_mouse_release(ctx, QPointF(68, 128)))
        self.assertEqual(cutter.phase, 3)
        self.assertAlmostEqual(cutter.arc1_ratio[0], (60.0 - 20.0) / 120.0, places=5)
        self.assertAlmostEqual(cutter.arc1_ratio[1], 0.5, places=5)

        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(cutter.phase, 2)
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(cutter.phase, 1)
        self.assertTrue(cutter.on_back_or_cancel(ctx))
        self.assertEqual(cutter.phase, 0)
        self.assertFalse(cutter.on_back_or_cancel(ctx))

    def test_arc_cutter_endpoint_drag_preserves_ratio_and_handles_coincidence(self):
        cutter = ArcCutter()
        ctx = FakeCanvasContext(width=300, height=300, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)

        cutter.on_left_click(ctx, QPointF(48, 88), QPoint(40, 80))
        cutter.on_left_click(ctx, QPointF(148, 88), QPoint(140, 80))
        # 拉到 (65, 130) -> u = 0.25, h = 0.5
        cutter.on_left_click(ctx, QPointF(73, 138), QPoint(65, 130))
        self.assertEqual(cutter.phase, 3)
        orig_r1 = cutter.arc1_ratio

        # 順便把副邊也拉彎：弦中點 (90, 80) -> widget (98, 88)，拖到 (115, 55) -> u=0.75, h=-0.25
        self.assertTrue(cutter.on_mouse_press(ctx, QPointF(98, 88)))
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(123, 63), QPoint(115, 55)))
        self.assertTrue(cutter.on_mouse_release(ctx, QPointF(123, 63)))
        orig_r2 = cutter.arc2_ratio
        self.assertAlmostEqual(orig_r2[0], 0.75, places=5)
        self.assertAlmostEqual(orig_r2[1], -0.25, places=5)

        # 拖曳端點 p2 到 (140, 180)（旋轉 45° + 放大），兩個比例應精準保持不變
        self.assertTrue(cutter.on_mouse_press(ctx, QPointF(148, 88)))
        # 中途暫時重合到 p1 (40, 80) 再拉開到 (140, 180)
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(48, 88), QPoint(40, 80)))
        self.assertIsNone(cutter.build_mask(ctx))
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(148, 188), QPoint(140, 180)))
        self.assertTrue(cutter.on_mouse_release(ctx, QPointF(148, 188)))

        self.assertEqual(cutter.p2, QPoint(140, 180))
        self.assertEqual(cutter.arc1_ratio, orig_r1)
        self.assertEqual(cutter.arc2_ratio, orig_r2)

        built = cutter.build_mask(ctx)
        self.assertIsNotNone(built)
        expected_m1 = chord_ratio_to_world(QPoint(40, 80), QPoint(140, 180), orig_r1)
        handles = cutter._widget_handle_positions(ctx)
        self.assertAlmostEqual(handles['arc1'].x(), 8.0 + expected_m1.x(), places=4)
        self.assertAlmostEqual(handles['arc1'].y(), 8.0 + expected_m1.y(), places=4)

    def test_arc_cutter_shift_circular_lock_and_secondary_snap(self):
        cutter = ArcCutter()
        ctx = FakeCanvasContext(width=240, height=240, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)

        cutter.on_left_click(ctx, QPointF(28, 68), QPoint(20, 60))
        cutter.on_left_click(ctx, QPointF(128, 68), QPoint(120, 60))

        # Phase 2 按住 Shift 預覽與完成 -> 自動切換為 circular 正圓弧
        with patch.object(ArcCutter, "_is_shift_pressed", return_value=True):
            self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Shift))
            ctx.set_hover_image_pos(QPoint(40, 110))
            prev, _ = cutter.get_preview_mask(ctx)
            self.assertEqual(prev.curve_mode, ARC_CURVE_CIRCULAR)
            self.assertEqual(prev.arc1_ratio, (0.5, 0.5))

            cutter.on_left_click(ctx, QPointF(48, 118), QPoint(40, 110))
            self.assertEqual(cutter.phase, 3)
            self.assertEqual(cutter.curve_mode, ARC_CURVE_CIRCULAR)
            self.assertEqual(cutter.arc1_ratio, (0.5, 0.5))

        # 切回 bezier 後拖曳 arc1 並按住 Shift 放開 -> 應轉回 circular
        cutter.set_curve_mode(ctx, ARC_CURVE_BEZIER)
        self.assertEqual(cutter.curve_mode, ARC_CURVE_BEZIER)
        handles = cutter._widget_handle_positions(ctx)
        self.assertTrue(cutter.on_mouse_press(ctx, handles['arc1']))
        with patch.object(ArcCutter, "_is_shift_pressed", return_value=True):
            self.assertTrue(cutter.on_mouse_move(ctx, QPointF(48, 108), QPoint(40, 100)))
            self.assertEqual(cutter.arc1_ratio[0], 0.5)
            self.assertTrue(cutter.on_mouse_release(ctx, QPointF(48, 108)))
        self.assertEqual(cutter.curve_mode, ARC_CURVE_CIRCULAR)

        # 拖曳副邊 arc2 拉出彎曲後，拖回弦線 <= 6px 應自動吸附歸零回直線
        handles2 = cutter._widget_handle_positions(ctx)
        self.assertTrue(cutter.on_mouse_press(ctx, handles2['arc2']))
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(78, 43), QPoint(70, 35)))
        self.assertTrue(cutter.has_curved_secondary)
        # 移至距弦線 (y_widget = 68) 僅 4px 處 (78, 72) -> 吸附歸零
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(78, 72), QPoint(70, 64)))
        self.assertFalse(cutter.has_curved_secondary)
        self.assertEqual(cutter.arc2_ratio, (0.5, 0.0))
        self.assertTrue(cutter.on_mouse_release(ctx, QPointF(78, 72)))

    def test_arc_cutter_cursor_hit_test_panel_mode_and_paint_smoke(self):
        mode_changes: list[str] = []
        cutter = ArcCutter(
            control_mode=CUTTER_CONTROL_CURSOR,
            on_control_mode_changed=mode_changes.append,
        )
        ctx = FakeCanvasContext(width=240, height=240, scale_factor=1.0, margin=8.0)
        cutter.enter(ctx)

        cutter.on_left_click(ctx, QPointF(28, 68), QPoint(20, 60))
        img = create_solid_image(260, 260, "#000000")
        painter = QPainter(img)
        cutter.paint_overlay(painter, ctx)  # Phase 1

        cutter.on_left_click(ctx, QPointF(148, 68), QPoint(140, 60))
        ctx.set_hover_image_pos(QPoint(80, 120))
        cutter.paint_overlay(painter, ctx)  # Phase 2

        cutter.on_left_click(ctx, QPointF(88, 128), QPoint(80, 120))
        self.assertEqual(cutter.phase, 3)

        # 指哪切哪：移到圖外 (10, 10) -> widget (18, 18) 切換 invert=True
        cutter.on_mouse_move(ctx, QPointF(18, 18), QPoint(10, 10))
        self.assertTrue(cutter.invert)
        # 移到弓型內部 (80, 90) -> widget (88, 98) 切換 invert=False
        cutter.on_mouse_move(ctx, QPointF(88, 98), QPoint(80, 90))
        self.assertFalse(cutter.invert)
        # 移到圖外後再停留在弦線邊界 (88, 68) -> 維持當前 invert=True（防抖動）
        cutter.on_mouse_move(ctx, QPointF(18, 18), QPoint(10, 10))
        self.assertTrue(cutter.invert)
        cutter.on_mouse_move(ctx, QPointF(88, 68), QPoint(80, 60))
        self.assertTrue(cutter.invert)

        # Space 切換至浮動控制列
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Space))
        self.assertEqual(cutter.get_control_mode(), CUTTER_CONTROL_PANEL)
        self.assertEqual(mode_changes, [CUTTER_CONTROL_PANEL])
        self.assertTrue(cutter.uses_hand_cursor())
        self.assertTrue(ctx.floating_panel_visible)
        self.assertIsInstance(ctx.floating_panel_widget, ArcCutControlWidget)

        widget: ArcCutControlWidget = ctx.floating_panel_widget
        self.assertFalse(widget.btn_straighten.isEnabled())
        widget.btn_circular.click()
        self.assertEqual(cutter.curve_mode, ARC_CURVE_CIRCULAR)
        widget.btn_inside.click()
        self.assertFalse(cutter.invert)

        # 拉彎副邊後，直邊按鈕應啟用，點擊後立即拉直
        handles = cutter._widget_handle_positions(ctx)
        self.assertTrue(cutter.on_mouse_press(ctx, handles['arc2']))
        self.assertTrue(cutter.on_mouse_move(ctx, QPointF(88, 38), QPoint(80, 30)))
        self.assertTrue(cutter.on_mouse_release(ctx, QPointF(88, 38)))
        self.assertTrue(cutter.has_curved_secondary)
        self.assertTrue(widget.btn_straighten.isEnabled())
        cutter.paint_overlay(painter, ctx)  # Phase 3 含參考弦與高亮控點

        widget.btn_straighten.click()
        self.assertFalse(cutter.has_curved_secondary)
        self.assertFalse(widget.btn_straighten.isEnabled())

        # 三段密度切換驗證
        for density in ("normal", "compact", "mini"):
            widget.set_density(density)
        self.assertEqual(widget.btn_inside.text(), t("cutter.common.cut_inside_mini"))
        self.assertEqual(widget.btn_bezier.text(), t("cutter.arc.bezier_mini"))

        # Enter 套用遮罩
        self.assertTrue(cutter.on_key_press(ctx, Qt.Key.Key_Return))
        self.assertEqual(len(ctx.committed_masks), 1)
        self.assertIsInstance(ctx.committed_masks[0], ArcMaskItem)
        self.assertEqual(ctx.committed_masks[0].curve_mode, ARC_CURVE_CIRCULAR)
        self.assertFalse(ctx.committed_masks[0].invert)

        cutter.draw_menu_icon(painter, 20.0, 20.0, QColor("#ffffff"))
        painter.end()


if __name__ == "__main__":
    unittest.main()
