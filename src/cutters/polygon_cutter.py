from __future__ import annotations

import math
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF

from src.constants import (
    CUTTER_CONTROL_CURSOR,
    CUTTER_CONTROL_PANEL,
    DEFAULT_CUTTER_CONTROL_MODE,
    VALID_CUTTER_CONTROL_MODES,
)
from src.cutters.base import CanvasContext, Cutter, MaskItem
from src.cutters.helpers import (
    EDGE_HIT_TOLERANCE,
    RegionCutControlWidget,
    get_invert_outer_rect,
    paint_mask_shape,
)
from src.i18n import t


@dataclass(frozen=True)
class PolygonMaskItem(MaskItem):
    """多邊形影像遮罩資料與繪製實作（支援切框內與切框外反選）。"""

    points: tuple[tuple[int, int], ...]
    invert: bool = False

    def cache_key(self) -> Hashable:
        return ('polygon_mask', self.points, self.invert, self.transparent, self.color, self.blend_mode)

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
        if not self.points or len(self.points) < 3:
            return

        poly = QPolygonF([
            QPointF(margin_offset + x * scale, margin_offset + y * scale)
            for x, y in self.points
        ])

        is_transparent = self.transparent if transparent is None else bool(transparent)
        mask_color = self.color if color is None else color

        painter.save()
        if self.invert:
            path = QPainterPath()
            path.setFillRule(Qt.FillRule.OddEvenFill)
            path.addRect(get_invert_outer_rect(painter))
            path.addPolygon(poly)
            path.closeSubpath()
            paint_mask_shape(
                painter,
                lambda: painter.drawPath(path),
                alpha=alpha,
                color=mask_color,
                transparent=is_transparent,
                blend_mode=self.blend_mode,
            )
        else:
            paint_mask_shape(
                painter,
                lambda: painter.drawPolygon(poly, Qt.FillRule.OddEvenFill),
                alpha=alpha,
                color=mask_color,
                transparent=is_transparent,
                blend_mode=self.blend_mode,
            )
        painter.restore()


class PolygonCutter(Cutter):
    """多邊形裁切器：描點 -> 起點／Enter 閉合 -> 拖曳頂點微調並依內外切換套用。"""

    cutter_id = "polygon_cutter"
    display_name_key = "cutter.polygon.name"
    accent = "amber"
    menu_accent_hex = "#d97706"

    VERTEX_HIT_TOLERANCE = 9.0
    EDGE_HIT_TOLERANCE = EDGE_HIT_TOLERANCE

    _BASE_HINT_KEYS: dict[int, str] = {
        0: "cutter.polygon.step0",
    }

    _BASE_COMPACT_HINT_KEYS: dict[int, str] = {
        0: "cutter.polygon.step0_compact",
    }

    def __init__(
        self,
        *,
        control_mode: str = DEFAULT_CUTTER_CONTROL_MODE,
        on_control_mode_changed: Optional[Callable[[str], None]] = None,
    ):
        self.phase: int = 0
        self.points: list[QPoint] = []
        self.invert: bool = False
        self._dragging_vertex_idx: Optional[int] = None
        self._hovered_vertex_idx: Optional[int] = None
        self._hovering_start: bool = False
        self._control_mode: str = (
            control_mode
            if control_mode in VALID_CUTTER_CONTROL_MODES
            else DEFAULT_CUTTER_CONTROL_MODE
        )
        self._on_control_mode_changed = on_control_mode_changed
        self._active_ctx: Optional[CanvasContext] = None
        self._control_widget: Optional[RegionCutControlWidget] = None

    @property
    def has_valid_draft(self) -> bool:
        return len(self.points) >= 3

    @property
    def is_adjusting(self) -> bool:
        return self.phase == 1 and self.has_valid_draft

    def configure_control_mode(
        self,
        *,
        control_mode: Optional[str] = None,
        on_control_mode_changed: Optional[Callable[[str], None]] = None,
    ) -> None:
        """從主程式設定注入記憶的操作模式與持久化 Callback。"""
        if control_mode is not None and control_mode in VALID_CUTTER_CONTROL_MODES:
            self._control_mode = control_mode
        if on_control_mode_changed is not None:
            self._on_control_mode_changed = on_control_mode_changed

    def supports_control_mode_switch(self) -> bool:
        return True

    def can_toggle_control_mode(self) -> bool:
        return self.is_adjusting

    def get_control_mode(self) -> str:
        return self._control_mode

    def set_control_mode(
        self,
        mode: str,
        ctx: Optional[CanvasContext] = None,
        *,
        notify: bool = True,
    ) -> None:
        if mode not in VALID_CUTTER_CONTROL_MODES:
            mode = DEFAULT_CUTTER_CONTROL_MODE
        changed = (mode != self._control_mode)
        self._control_mode = mode
        active_ctx = ctx if ctx is not None else self._active_ctx
        if active_ctx is not None:
            self._sync_control_panel(active_ctx, preserve_user_pos=True)
            active_ctx.sync_hint()
            active_ctx.restore_cursor()
            active_ctx.request_repaint()
        if changed and notify and self._on_control_mode_changed is not None:
            self._on_control_mode_changed(self._control_mode)

    def toggle_control_mode(self, ctx: Optional[CanvasContext] = None) -> None:
        if not self.can_toggle_control_mode():
            return
        next_mode = (
            CUTTER_CONTROL_PANEL
            if self._control_mode == CUTTER_CONTROL_CURSOR
            else CUTTER_CONTROL_CURSOR
        )
        self.set_control_mode(next_mode, ctx=ctx, notify=True)

    def reset(self) -> None:
        self.phase = 0
        self.points.clear()
        self.invert = False
        self._dragging_vertex_idx = None
        self._hovered_vertex_idx = None
        self._hovering_start = False

    def enter(self, ctx: CanvasContext) -> None:
        super().enter(ctx)
        self._active_ctx = ctx

    def exit(self, ctx: CanvasContext) -> None:
        self._active_ctx = None
        super().exit(ctx)

    def get_hint(self) -> tuple[str, str, str]:
        title = t("cutter.polygon.name")
        if self.phase == 1:
            if self._control_mode == CUTTER_CONTROL_PANEL:
                return (title, t("cutter.polygon.step1_panel"), "amber")
            return (title, t("cutter.polygon.step1_cursor"), "amber")
        step_key = self._BASE_HINT_KEYS.get(self.phase, self._BASE_HINT_KEYS[0])
        return (title, t(step_key), "amber")

    def get_compact_hint(self) -> tuple[str, str, str]:
        title = t("cutter.polygon.name_compact")
        if self.phase == 1:
            if self._control_mode == CUTTER_CONTROL_PANEL:
                return (title, t("cutter.polygon.step1_panel_compact"), "amber")
            return (title, t("cutter.polygon.step1_cursor_compact"), "amber")
        step_key = self._BASE_COMPACT_HINT_KEYS.get(self.phase, self._BASE_COMPACT_HINT_KEYS[0])
        return (title, t(step_key), "amber")

    def retranslate_ui(self) -> None:
        if self._control_widget is not None:
            self._control_widget.retranslate_ui()

    def uses_hand_cursor(self) -> bool:
        return self.is_adjusting and self._control_mode == CUTTER_CONTROL_PANEL

    def _ensure_control_widget(self) -> RegionCutControlWidget:
        if self._control_widget is None:
            widget = RegionCutControlWidget(self.invert)
            widget.invert_changed.connect(self._on_panel_invert_changed)
            widget.apply_requested.connect(self._on_panel_apply_requested)
            widget.switch_to_cursor_requested.connect(self._on_panel_switch_to_cursor)
            self._control_widget = widget
        else:
            self._control_widget.sync_invert(self.invert)
        return self._control_widget

    def _on_panel_invert_changed(self, invert: bool) -> None:
        if self._active_ctx is not None:
            self.set_invert(self._active_ctx, invert)

    def _on_panel_apply_requested(self) -> None:
        if self._active_ctx is not None:
            self.apply_cut(self._active_ctx)

    def _on_panel_switch_to_cursor(self) -> None:
        if self._active_ctx is not None:
            self.set_control_mode(CUTTER_CONTROL_CURSOR, ctx=self._active_ctx, notify=True)

    def set_invert(self, ctx: CanvasContext, invert: bool) -> None:
        new_invert = bool(invert)
        changed = (new_invert != self.invert)
        self.invert = new_invert
        if self._control_widget is not None:
            self._control_widget.sync_invert(self.invert)
        if changed:
            ctx.request_repaint()

    def _panel_anchor_point(self) -> QPoint:
        if not self.points:
            return QPoint(0, 0)
        return QPoint(max(p.x() for p in self.points), max(p.y() for p in self.points))

    def _sync_control_panel(
        self,
        ctx: CanvasContext,
        *,
        preserve_user_pos: bool = True,
    ) -> None:
        if self.is_adjusting and self._control_mode == CUTTER_CONTROL_PANEL:
            widget = self._ensure_control_widget()
            ctx.show_floating_panel(
                widget,
                self._panel_anchor_point(),
                title=self.display_name,
                preserve_user_pos=preserve_user_pos,
            )
        else:
            ctx.hide_floating_panel()

    @staticmethod
    def shoelace_area2(pts: tuple[tuple[int, int], ...] | list[tuple[int, int]]) -> int:
        """以鞋帶公式計算多邊形兩倍有向面積，面積為 0 代表退化無效。"""
        area2 = 0
        n = len(pts)
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            area2 += x1 * y2 - x2 * y1
        return area2

    @staticmethod
    def _point_to_segment_dist(
        px: float, py: float, x1: float, y1: float, x2: float, y2: float
    ) -> float:
        dx = x2 - x1
        dy = y2 - y1
        seg_len_sq = dx * dx + dy * dy
        if seg_len_sq == 0.0:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg_len_sq))
        proj_x = x1 + t * dx
        proj_y = y1 + t * dy
        return math.hypot(px - proj_x, py - proj_y)

    def _hit_test_vertex(self, ctx: CanvasContext, pos: QPointF) -> Optional[int]:
        if not self.points:
            return None
        best_idx: Optional[int] = None
        best_dist = self.VERTEX_HIT_TOLERANCE
        for idx, pt in enumerate(self.points):
            wp = ctx.image_to_widget(pt)
            dist = math.hypot(pos.x() - wp.x(), pos.y() - wp.y())
            if dist <= best_dist:
                best_dist = dist
                best_idx = idx
        return best_idx

    def _is_near_start(self, ctx: CanvasContext, pos: QPointF) -> bool:
        if len(self.points) < 3:
            return False
        wp0 = ctx.image_to_widget(self.points[0])
        return math.hypot(pos.x() - wp0.x(), pos.y() - wp0.y()) <= self.VERTEX_HIT_TOLERANCE + 1.0

    def _hit_test_edge(self, ctx: CanvasContext, pos: QPointF) -> bool:
        n = len(self.points)
        if n < 3:
            return False
        w_pts = [ctx.image_to_widget(p) for p in self.points]
        px, py = pos.x(), pos.y()
        for i in range(n):
            p1 = w_pts[i]
            p2 = w_pts[(i + 1) % n]
            if self._point_to_segment_dist(px, py, p1.x(), p1.y(), p2.x(), p2.y()) <= self.EDGE_HIT_TOLERANCE:
                return True
        return False

    def _is_point_in_polygon(self, ctx: CanvasContext, pos: QPointF) -> bool:
        if len(self.points) < 3:
            return False
        poly = QPolygonF([ctx.image_to_widget(p) for p in self.points])
        return poly.containsPoint(pos, Qt.FillRule.OddEvenFill)

    def _update_invert_from_pos(self, ctx: CanvasContext, pos: QPointF) -> bool:
        """Phase 1 在指哪切哪模式下依游標位置切換切框內／外；若位於頂點或邊線上則維持現況。"""
        if not self.is_adjusting or self._control_mode != CUTTER_CONTROL_CURSOR:
            return False
        if self._hit_test_vertex(ctx, pos) is not None or self._hit_test_edge(ctx, pos):
            return False
        new_invert = not self._is_point_in_polygon(ctx, pos)
        if new_invert != self.invert:
            self.invert = new_invert
            if self._control_widget is not None:
                self._control_widget.sync_invert(self.invert)
            return True
        return False

    def close_draft(self, ctx: CanvasContext) -> bool:
        if self.phase != 0 or not self.has_valid_draft:
            return False
        self.invert = False
        self.phase = 1
        self._hovering_start = False
        self._sync_control_panel(ctx, preserve_user_pos=False)
        ctx.sync_hint()
        ctx.restore_cursor()
        ctx.request_repaint()
        return True

    def build_mask(self, ctx: CanvasContext) -> Optional[MaskItem]:
        """根據裁切器生成遮罩。"""
        if not self.is_adjusting:
            return None
        pts = tuple((p.x(), p.y()) for p in self.points)
        if self.shoelace_area2(pts) == 0:
            return None
        return PolygonMaskItem(points=pts, invert=bool(self.invert))

    def apply_cut(self, ctx: CanvasContext) -> bool:
        # 根據裁切器生成遮罩
        mask = self.build_mask(ctx)
        if mask is None:
            return False
        return ctx.commit_mask(mask)

    def get_preview_mask(self, ctx: CanvasContext) -> tuple[Optional[MaskItem], int]:
        """根據裁切器生成遮罩（供畫布即時預覽使用）。"""
        if not self.is_adjusting:
            return None, 0
        pts = tuple((p.x(), p.y()) for p in self.points)
        return PolygonMaskItem(points=pts, invert=bool(self.invert)), 178

    def paint_overlay(self, painter: QPainter, ctx: CanvasContext) -> None:
        if not self.points:
            return

        w_pts = [ctx.image_to_widget(p) for p in self.points]
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)

        if self.phase == 0:
            if len(w_pts) >= 2:
                poly_line = QPolygonF(w_pts)
                painter.setPen(
                    QPen(
                        QColor("#0f172a"),
                        4,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                )
                painter.drawPolyline(poly_line)
                painter.setPen(
                    QPen(
                        QColor("#f59e0b"),
                        2,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                )
                painter.drawPolyline(poly_line)

            can_snap_start = self._hovering_start and len(w_pts) >= 3
            hover_pt = ctx.hover_image_pos()
            if hover_pt is not None:
                target_pt = w_pts[0] if can_snap_start else ctx.image_to_widget(hover_pt)
                painter.setPen(QPen(QColor("#0f172a"), 3.5, Qt.PenStyle.DashLine))
                painter.drawLine(w_pts[-1], target_pt)
                painter.setPen(QPen(QColor("#f59e0b"), 1.8, Qt.PenStyle.DashLine))
                painter.drawLine(w_pts[-1], target_pt)

            for idx, wp in enumerate(w_pts):
                if idx == 0 and can_snap_start:
                    painter.setPen(QPen(QColor("#0f172a"), 2.2))
                    painter.setBrush(QBrush(QColor("#10b981")))
                    painter.drawEllipse(wp, 7.0, 7.0)
                elif idx == 0:
                    painter.setPen(QPen(QColor("#0f172a"), 2.0))
                    painter.setBrush(QBrush(QColor("#fbbf24")))
                    painter.drawEllipse(wp, 5.2, 5.2)
                else:
                    painter.setPen(QPen(QColor("#0f172a"), 2.0))
                    painter.setBrush(QBrush(QColor("#f8fafc")))
                    painter.drawEllipse(wp, 4.2, 4.2)
        else:
            poly_closed = QPolygonF(w_pts)
            painter.setPen(
                QPen(
                    QColor("#0f172a"),
                    4,
                    Qt.PenStyle.DashLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            painter.drawPolygon(poly_closed)
            painter.setPen(
                QPen(
                    QColor("#f59e0b"),
                    2,
                    Qt.PenStyle.DashLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            painter.drawPolygon(poly_closed)

            active_idx = (
                self._dragging_vertex_idx
                if self._dragging_vertex_idx is not None
                else self._hovered_vertex_idx
            )
            for idx, wp in enumerate(w_pts):
                if idx == active_idx:
                    painter.setPen(QPen(QColor("#0f172a"), 2.2))
                    painter.setBrush(QBrush(QColor("#f59e0b")))
                    painter.drawEllipse(wp, 6.5, 6.5)
                else:
                    painter.setPen(QPen(QColor("#0f172a"), 2.0))
                    painter.setBrush(QBrush(QColor("#f8fafc")))
                    painter.drawEllipse(wp, 4.8, 4.8)

        painter.restore()

    def on_mouse_press(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        if not self.is_adjusting:
            return False
        v_idx = self._hit_test_vertex(ctx, local_pos)
        if v_idx is None:
            return False
        self._dragging_vertex_idx = v_idx
        self._hovered_vertex_idx = v_idx
        ctx.set_cursor(Qt.CursorShape.SizeAllCursor)
        ctx.request_repaint()
        return True

    def on_mouse_move(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> bool:
        if self._dragging_vertex_idx is not None:
            if 0 <= self._dragging_vertex_idx < len(self.points):
                self.points[self._dragging_vertex_idx] = img_pt
                ctx.request_repaint()
            return True

        if self.phase == 0:
            self._hovering_start = self._is_near_start(ctx, local_pos)
            self._hovered_vertex_idx = None
            if self._hovering_start:
                ctx.set_cursor(Qt.CursorShape.PointingHandCursor)
            else:
                ctx.restore_cursor()
            ctx.request_repaint()
            return True

        if self.is_adjusting:
            self._hovering_start = False
            new_hover_idx = self._hit_test_vertex(ctx, local_pos)
            invert_changed = self._update_invert_from_pos(ctx, local_pos)
            if new_hover_idx is not None:
                ctx.set_cursor(Qt.CursorShape.SizeAllCursor)
            else:
                ctx.restore_cursor()
            if new_hover_idx != self._hovered_vertex_idx or invert_changed:
                self._hovered_vertex_idx = new_hover_idx
                ctx.request_repaint()
            return True

        return False

    def on_mouse_release(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        if self._dragging_vertex_idx is None:
            return False
        self._dragging_vertex_idx = None
        self._hovered_vertex_idx = self._hit_test_vertex(ctx, local_pos)
        if self._hovered_vertex_idx is not None:
            ctx.set_cursor(Qt.CursorShape.SizeAllCursor)
        else:
            ctx.restore_cursor()
        ctx.request_repaint()
        return True

    def on_left_click(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> None:
        if self.phase == 0:
            if self._is_near_start(ctx, local_pos):
                self.close_draft(ctx)
                return
            if not self.points or self.points[-1] != img_pt:
                self.points.append(img_pt)
                ctx.request_repaint()
        elif self.is_adjusting:
            if self._control_mode == CUTTER_CONTROL_CURSOR:
                self._update_invert_from_pos(ctx, local_pos)
                self.apply_cut(ctx)

    def on_back_or_cancel(self, ctx: CanvasContext) -> bool:
        if self.phase == 1:
            self.phase = 0
            self.invert = False
            self._dragging_vertex_idx = None
            self._hovered_vertex_idx = None
            ctx.hide_floating_panel()
            ctx.sync_hint()
            ctx.restore_cursor()
            ctx.request_repaint()
            return True
        if self.points:
            self.points.pop()
            self._hovering_start = False
            ctx.request_repaint()
            return True
        return False

    def on_key_press(self, ctx: CanvasContext, key: int) -> bool:
        if key == Qt.Key.Key_Tab and self.is_adjusting and self._dragging_vertex_idx is None:
            self.toggle_control_mode(ctx)
            return True
        if key not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return False
        if self.phase == 0 and self.has_valid_draft:
            return self.close_draft(ctx)
        if self.is_adjusting:
            self.apply_cut(ctx)
            return True
        return False

    def draw_menu_icon(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        color: QColor,
    ) -> None:
        painter.save()
        pts = [
            QPointF(cx - 2.0, cy - 10.5),
            QPointF(cx + 10.0, cy - 3.5),
            QPointF(cx + 6.5, cy + 9.5),
            QPointF(cx - 8.5, cy + 7.5),
            QPointF(cx - 10.5, cy - 4.0),
        ]
        pen = QPen(color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolygon(QPolygonF(pts))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(color))
        for pt in pts:
            painter.drawEllipse(pt, 2.4, 2.4)
        painter.restore()
