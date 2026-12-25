import unittest
from dataclasses import dataclass

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QPainter

from src.constants import DEFAULT_MASK_COLOR
from src.editor_state import EditorState, ToolMode
from src.cutters.base import CanvasContext, Cutter, MaskItem
from src.cutters.helpers import (
    BoxHandleHelper,
    configure_mask_painter,
    normalize_inclusive_rect,
    normalize_points,
)
from src.cutters.registry import CutterRegistry
from tests.helpers import FakeCanvasContext, create_solid_image, ensure_qapp


@dataclass(frozen=True)
class DummyCircleMaskItem(MaskItem):
    """驗證擴充性用的自訂假影像遮罩資料物件。"""

    center: tuple[int, int]
    radius: int

    def cache_key(self):
        return ('dummy_circle', self.center, self.radius, self.transparent, self.color)

    def draw(
        self,
        painter: QPainter,
        *,
        alpha: int = 255,
        scale: float = 1.0,
        margin_offset: float = 0.0,
        color=None,
        transparent=None,
    ) -> None:
        is_transparent = self.transparent if transparent is None else bool(transparent)
        mask_color = self.color if color is None else color
        painter.save()
        configure_mask_painter(painter, alpha=alpha, color=mask_color, transparent=is_transparent)
        painter.drawEllipse(
            QPointF(margin_offset + self.center[0] * scale, margin_offset + self.center[1] * scale),
            self.radius * scale,
            self.radius * scale,
        )
        painter.restore()


class DummyCircleCutter(Cutter):
    """驗證標準介面擴充性的自訂假裁切器。"""

    cutter_id = "dummy_circle"
    display_name = "圓形裁切"

    def __init__(self):
        self.reset_called = False

    def draw_menu_icon(self, painter: QPainter, cx: float, cy: float, color: QColor) -> None:
        painter.drawEllipse(QPointF(cx, cy), 8.0, 8.0)

    def reset(self) -> None:
        self.reset_called = True

    def get_hint(self) -> tuple[str, str, str]:
        return ("圓形裁切", "點擊圓心", "amber")

    def build_mask(self, ctx: CanvasContext):
        """根據裁切器生成遮罩。"""
        return DummyCircleMaskItem(center=(20, 20), radius=8)

    def get_preview_mask(self, ctx: CanvasContext):
        return None, 0

    def paint_overlay(self, painter: QPainter, ctx: CanvasContext) -> None:
        pass


class TestCutterInterface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_qapp()

    def test_abstract_interfaces_cannot_be_instantiated(self):
        with self.assertRaises(TypeError):
            MaskItem()  # type: ignore[abstract]

        with self.assertRaises(TypeError):
            Cutter()  # type: ignore[abstract]

        class IncompleteMaskItem(MaskItem):
            def cache_key(self):
                return ('incomplete',)

        with self.assertRaises(TypeError):
            IncompleteMaskItem()  # type: ignore[abstract]

        class IncompleteCutter(Cutter):
            cutter_id = "incomplete"
            display_name = "Incomplete"

        with self.assertRaises(TypeError):
            IncompleteCutter()  # type: ignore[abstract]

        # 驗證 build_mask 介面 docstring 含「根據裁切器生成遮罩」
        self.assertIn("根據裁切器生成遮罩", Cutter.build_mask.__doc__ or "")

    def test_mask_item_with_style_immutability(self):
        item = DummyCircleMaskItem(center=(50, 50), radius=10)
        self.assertFalse(item.transparent)
        self.assertEqual(item.color, DEFAULT_MASK_COLOR)

        styled = item.with_style(transparent=True, color="#123456")
        self.assertTrue(styled.transparent)
        self.assertEqual(styled.color, "#123456")
        self.assertFalse(item.transparent)
        self.assertEqual(item.color, DEFAULT_MASK_COLOR)
        self.assertNotEqual(item.cache_key(), styled.cache_key())

    def test_cutter_registry_and_custom_extension(self):
        registry = CutterRegistry()
        self.assertEqual(len(registry), 0)

        cutter = DummyCircleCutter()
        registry.register(cutter)
        self.assertEqual(len(registry), 1)
        self.assertIn("dummy_circle", registry)
        self.assertIs(registry.get("dummy_circle"), cutter)
        self.assertIsNone(registry.get("nonexistent"))
        self.assertEqual(registry.cutter_ids(), ["dummy_circle"])
        self.assertEqual(registry.all_cutters(), [cutter])

        # 重複與空白 cutter_id 檢核
        with self.assertRaises(ValueError):
            registry.register(DummyCircleCutter())

        blank_cutter = DummyCircleCutter()
        blank_cutter.cutter_id = "   "
        with self.assertRaises(ValueError):
            registry.register(blank_cutter)

        with self.assertRaises(TypeError):
            registry.register("not_a_cutter")  # type: ignore[arg-type]

        # 驗證自訂假裁切器可直接搭配 EditorState 生成遮罩並繪製
        state = EditorState()
        state.set_mask_style("#00ff00", False)
        state.enter_cutter(cutter)
        self.assertEqual(state.mode, ToolMode.CUTTER)
        self.assertIs(state.active_cutter, cutter)

        generated = cutter.build_mask(FakeCanvasContext())
        added = state.add_mask(generated)
        self.assertTrue(added)
        self.assertEqual(len(state.applied_masks), 1)
        self.assertEqual(state.applied_masks[0].color, "#ff00ff00")

        img = create_solid_image(40, 40, "#ff0000")
        p = QPainter(img)
        state.applied_masks[0].draw(p)
        p.end()
        self.assertEqual(img.pixelColor(20, 20).name(), "#00ff00")
        self.assertEqual(img.pixelColor(0, 0).name(), "#ff0000")

    def test_cutter_default_lifecycle_hooks(self):
        cutter = DummyCircleCutter()
        ctx = FakeCanvasContext()
        ctx.show_floating_action("Test", QPoint(0, 0), QPoint(10, 10), lambda: None)
        cutter.enter(ctx)
        self.assertTrue(cutter.reset_called)
        self.assertFalse(ctx.floating_visible)

        cutter.reset_called = False
        cutter.exit(ctx)
        self.assertTrue(cutter.reset_called)
        self.assertFalse(cutter.uses_hand_cursor())
        self.assertFalse(cutter.on_mouse_press(ctx, QPointF(10, 10)))
        self.assertFalse(cutter.on_mouse_move(ctx, QPointF(10, 10), QPoint(2, 2)))
        self.assertFalse(cutter.on_mouse_release(ctx, QPointF(10, 10)))
        self.assertFalse(cutter.on_back_or_cancel(ctx))
        self.assertFalse(cutter.on_key_press(ctx, Qt.Key.Key_Return))

    def test_box_handle_helper_hit_test_and_resize(self):
        p1, p2 = QPoint(10, 20), QPoint(50, 60)
        # Widget coords with margin=8, scale=1: (18, 28, 58, 68)
        self.assertEqual(BoxHandleHelper.hit_test(QPointF(18, 28), p1, p2, 1.0), 'tl')
        self.assertEqual(BoxHandleHelper.hit_test(QPointF(58, 28), p1, p2, 1.0), 'tr')
        self.assertEqual(BoxHandleHelper.hit_test(QPointF(18, 68), p1, p2, 1.0), 'bl')
        self.assertEqual(BoxHandleHelper.hit_test(QPointF(58, 68), p1, p2, 1.0), 'br')
        self.assertEqual(BoxHandleHelper.hit_test(QPointF(18, 45), p1, p2, 1.0), 'left')
        self.assertEqual(BoxHandleHelper.hit_test(QPointF(58, 45), p1, p2, 1.0), 'right')
        self.assertEqual(BoxHandleHelper.hit_test(QPointF(38, 28), p1, p2, 1.0), 'top')
        self.assertEqual(BoxHandleHelper.hit_test(QPointF(38, 68), p1, p2, 1.0), 'bottom')
        # 四角容差內優先於邊線
        self.assertEqual(BoxHandleHelper.hit_test(QPointF(24, 30), p1, p2, 1.0), 'tl')
        # 容差外未命中
        self.assertIsNone(BoxHandleHelper.hit_test(QPointF(38, 45), p1, p2, 1.0))

        # 拖曳縮放且不反轉
        new_tl, new_br = BoxHandleHelper.resize_box(p1, p2, 'tl', QPoint(70, 80))
        self.assertEqual(new_tl, QPoint(50, 60))
        self.assertEqual(new_br, QPoint(50, 60))

        new_tl2, new_br2 = BoxHandleHelper.resize_box(p1, p2, 'br', QPoint(80, 90))
        self.assertEqual(new_tl2, QPoint(10, 20))
        self.assertEqual(new_br2, QPoint(80, 90))

        # 正規化 helper 驗證
        self.assertEqual(normalize_points(QPoint(50, 60), QPoint(10, 20)), (QPoint(10, 20), QPoint(50, 60)))
        self.assertEqual(normalize_inclusive_rect(QPoint(10, 20), QPoint(10, 20)), (10, 20, 1, 1))

    def test_configure_mask_painter_modes(self):
        # 實色覆蓋（含非法色碼退回預設色）
        img_solid = create_solid_image(10, 10, "#ff0000")
        p = QPainter(img_solid)
        configure_mask_painter(p, alpha=255, color="not-a-color", transparent=False)
        p.drawRect(0, 0, 5, 5)
        p.end()
        self.assertEqual(img_solid.pixelColor(2, 2).name(), DEFAULT_MASK_COLOR)
        self.assertEqual(img_solid.pixelColor(8, 8).name(), "#ff0000")

        # 透明全擦除 (alpha=255)
        img_clear = create_solid_image(10, 10, "#ff0000")
        p = QPainter(img_clear)
        configure_mask_painter(p, alpha=255, color="#ffffff", transparent=True)
        p.drawRect(0, 0, 5, 5)
        p.end()
        self.assertEqual(img_clear.pixelColor(2, 2).alpha(), 0)
        self.assertEqual(img_clear.pixelColor(8, 8).alpha(), 255)

        # 透明半擦除預覽 (alpha=128)
        img_half = create_solid_image(10, 10, "#ff0000")
        p = QPainter(img_half)
        configure_mask_painter(p, alpha=128, color="#ffffff", transparent=True)
        p.drawRect(0, 0, 5, 5)
        p.end()
        self.assertTrue(0 < img_half.pixelColor(2, 2).alpha() < 255)
        self.assertEqual(img_half.pixelColor(8, 8).alpha(), 255)


if __name__ == "__main__":
    unittest.main()
