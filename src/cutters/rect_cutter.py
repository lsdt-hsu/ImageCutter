from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPen

from src.cutters.base import CanvasContext, Cutter, MaskItem
from src.cutters.helpers import (
    BoxHandleHelper,
    configure_mask_painter,
    draw_cross_marker,
    normalize_inclusive_rect,
    normalize_points,
)


@dataclass(frozen=True)
class RectMaskItem(MaskItem):
    """方塊影像遮罩資料與繪製實作。"""

    rect: tuple[int, int, int, int]  # (left, top, width, height)

    def cache_key(self) -> Hashable:
        return ('rect_mask', self.rect, self.transparent, self.color)

    def draw(
        self,
        painter: QPainter,
        *,
        alpha: int = 255,
        scale: float = 1.0,
        margin_offset: float = 0.0,
        color: QColor | str | None = None,
        transparent: bool | None = None,
    ) -> None:
        left, top, w, h = self.rect
        if w <= 0 or h <= 0:
            return

        r_left = margin_offset + left * scale
        r_top = margin_offset + top * scale
        r_w = w * scale
        r_h = h * scale

        is_transparent = self.transparent if transparent is None else bool(transparent)
        mask_color = self.color if color is None else color

        painter.save()
        configure_mask_painter(
            painter,
            alpha=alpha,
            color=mask_color,
            transparent=is_transparent,
        )
        painter.drawRect(QRectF(r_left, r_top, r_w, r_h))
        painter.restore()


class RectCutter(Cutter):
    """方塊裁切器：點選兩角 -> 拖曳邊線微調 -> 浮動按鈕或 Enter 套用。"""

    cutter_id = "rect_cutter"
    display_name = "方塊裁切"
    accent = "amber"
    menu_accent_hex = "#d97706"

    _HINTS: dict[int, tuple[str, str, str]] = {
        0: ("方塊裁切", "點選第 1 角", "amber"),
        1: ("方塊裁切", "點選第 2 角", "amber"),
        2: ("方塊裁切", "拖曳邊線微調", "amber"),
    }

    _COMPACT_HINTS: dict[int, tuple[str, str, str]] = {
        0: ("方塊", "點第 1 角", "amber"),
        1: ("方塊", "點第 2 角", "amber"),
        2: ("方塊", "拖曳邊線微調", "amber"),
    }

    def __init__(self):
        self.phase: int = 0
        self.topleft: Optional[QPoint] = None
        self.bottomright: Optional[QPoint] = None
        self._resizing_handle: Optional[str] = None

    @property
    def has_draft(self) -> bool:
        return self.topleft is not None and self.bottomright is not None

    @property
    def is_adjusting(self) -> bool:
        return self.phase == 2 and self.has_draft

    def reset(self) -> None:
        self.phase = 0
        self.topleft = None
        self.bottomright = None
        self._resizing_handle = None

    def get_hint(self) -> tuple[str, str, str]:
        return self._HINTS.get(self.phase, self._HINTS[0])

    def get_compact_hint(self) -> tuple[str, str, str]:
        return self._COMPACT_HINTS.get(self.phase, self._COMPACT_HINTS[0])

    def uses_hand_cursor(self) -> bool:
        return self.phase == 2

    def _show_apply_button(self, ctx: CanvasContext) -> None:
        if self.is_adjusting:
            ctx.show_floating_action(
                "✓ 套用",
                self.topleft,
                self.bottomright,
                lambda: self.apply_cut(ctx),
            )
        else:
            ctx.hide_floating_action()

    def build_mask(self, ctx: CanvasContext) -> Optional[MaskItem]:
        """根據裁切器生成遮罩。"""
        if not self.has_draft:
            return None
        left, top, w, h = normalize_inclusive_rect(self.topleft, self.bottomright)
        if w <= 0 or h <= 0:
            return None
        return RectMaskItem(rect=(left, top, w, h))

    def apply_cut(self, ctx: CanvasContext) -> bool:
        # 根據裁切器生成遮罩
        mask = self.build_mask(ctx)
        if mask is None:
            return False
        return ctx.commit_mask(mask)

    def get_preview_mask(self, ctx: CanvasContext) -> tuple[Optional[MaskItem], int]:
        """根據裁切器生成遮罩（供畫布即時預覽使用）。"""
        if self.has_draft:
            tl, br = self.topleft, self.bottomright
            left, top = min(tl.x(), br.x()), min(tl.y(), br.y())
            w, h = abs(br.x() - tl.x()), abs(br.y() - tl.y())
            return RectMaskItem(rect=(left, top, w, h)), 178

        hover_pt = ctx.hover_image_pos()
        if self.topleft is not None and hover_pt is not None:
            tl, br = self.topleft, hover_pt
            left, top = min(tl.x(), br.x()), min(tl.y(), br.y())
            w, h = abs(br.x() - tl.x()), abs(br.y() - tl.y())
            return RectMaskItem(rect=(left, top, w, h)), 110

        return None, 0

    def paint_overlay(self, painter: QPainter, ctx: CanvasContext) -> None:
        scale = ctx.scale()
        if self.has_draft:
            rw_left, rw_top, rw_right, rw_bottom = BoxHandleHelper.rect_widget_coords(
                self.topleft, self.bottomright, scale
            )
            rect_outline = QRectF(rw_left, rw_top, rw_right - rw_left, rw_bottom - rw_top)
            painter.save()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#0f172a"), 4, Qt.PenStyle.DashLine))
            painter.drawRect(rect_outline)
            painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.DashLine))
            painter.drawRect(rect_outline)
            painter.restore()
            return

        if self.topleft is not None:
            hover_pt = ctx.hover_image_pos()
            if hover_pt is not None:
                rw_left, rw_top, rw_right, rw_bottom = BoxHandleHelper.rect_widget_coords(
                    self.topleft, hover_pt, scale
                )
                rect_preview = QRectF(rw_left, rw_top, rw_right - rw_left, rw_bottom - rw_top)
                painter.save()
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor("#0f172a"), 4, Qt.PenStyle.DashLine))
                painter.drawRect(rect_preview)
                painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.DashLine))
                painter.drawRect(rect_preview)
                painter.restore()
            wtl = ctx.image_to_widget(self.topleft)
            draw_cross_marker(painter, int(round(wtl.x())), int(round(wtl.y())))

    def on_mouse_press(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        if not self.is_adjusting:
            return False
        handle = BoxHandleHelper.hit_test(local_pos, self.topleft, self.bottomright, ctx.scale())
        if not handle:
            return False
        self.topleft, self.bottomright = normalize_points(self.topleft, self.bottomright)
        self._resizing_handle = handle
        ctx.set_cursor(BoxHandleHelper.cursor_for(handle))
        return True

    def on_mouse_move(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> bool:
        if self._resizing_handle and self.has_draft:
            self.topleft, self.bottomright = BoxHandleHelper.resize_box(
                self.topleft, self.bottomright, self._resizing_handle, img_pt
            )
            self._show_apply_button(ctx)
            ctx.request_repaint()
            return True

        if self.phase == 1:
            ctx.request_repaint()
            return True

        if self.is_adjusting:
            handle = BoxHandleHelper.hit_test(local_pos, self.topleft, self.bottomright, ctx.scale())
            if handle:
                ctx.set_cursor(BoxHandleHelper.cursor_for(handle))
            else:
                ctx.restore_cursor()
            return True

        return False

    def on_mouse_release(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        if not self._resizing_handle:
            return False
        self._resizing_handle = None
        self._show_apply_button(ctx)
        handle = (
            BoxHandleHelper.hit_test(local_pos, self.topleft, self.bottomright, ctx.scale())
            if self.is_adjusting
            else None
        )
        if handle:
            ctx.set_cursor(BoxHandleHelper.cursor_for(handle))
        else:
            ctx.restore_cursor()
        return True

    def on_left_click(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> None:
        if self.phase == 0:
            self.topleft = img_pt
            self.phase = 1
            ctx.sync_hint()
            ctx.request_repaint()
        elif self.phase == 1:
            self.topleft, self.bottomright = normalize_points(self.topleft, img_pt)
            self.phase = 2
            ctx.sync_hint()
            ctx.restore_cursor()
            ctx.request_repaint()
            self._show_apply_button(ctx)

    def on_back_or_cancel(self, ctx: CanvasContext) -> bool:
        if self.phase == 2:
            self.bottomright = None
            self._resizing_handle = None
            self.phase = 1
            ctx.hide_floating_action()
            ctx.sync_hint()
            ctx.restore_cursor()
            ctx.request_repaint()
            return True
        if self.phase == 1:
            self.topleft = None
            self.phase = 0
            ctx.sync_hint()
            ctx.request_repaint()
            return True
        return False

    def on_key_press(self, ctx: CanvasContext, key: int) -> bool:
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.is_adjusting:
            self.apply_cut(ctx)
            return True
        return False

    def on_viewport_changed(self, ctx: CanvasContext) -> None:
        if self.is_adjusting:
            self._show_apply_button(ctx)

    def draw_menu_icon(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        color: QColor,
    ) -> None:
        painter.save()
        painter.setPen(QPen(color, 1.5))
        painter.setBrush(QBrush(color))
        painter.drawRoundedRect(QRectF(cx - 10, cy - 10, 20, 20), 2.5, 2.5)
        painter.restore()
