from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication

from src.constants import (
    CUTTER_CONTROL_CURSOR,
    CUTTER_CONTROL_PANEL,
    DEFAULT_CUTTER_CONTROL_MODE,
    VALID_CUTTER_CONTROL_MODES,
)
from src.cutters.base import CanvasContext, Cutter, MaskItem
from src.cutters.helpers import (
    BoxHandleHelper,
    RegionCutControlWidget,
    draw_cross_marker,
    get_invert_outer_rect,
    normalize_inclusive_rect,
    normalize_points,
    paint_mask_shape,
)
from src.i18n import t


@dataclass(frozen=True)
class EllipseMaskItem(MaskItem):
    """圓形／橢圓影像遮罩資料與繪製實作（支援切框內與切框外反選）。"""

    rect: tuple[int, int, int, int]  # (left, top, width, height)
    invert: bool = False

    def cache_key(self) -> Hashable:
        return ('ellipse_mask', self.rect, self.invert, self.transparent, self.color, self.blend_mode)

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

        bounds = QRectF(
            margin_offset + left * scale,
            margin_offset + top * scale,
            w * scale,
            h * scale,
        )

        is_transparent = self.transparent if transparent is None else bool(transparent)
        mask_color = self.color if color is None else color

        painter.save()
        if self.invert:
            path = QPainterPath()
            path.setFillRule(Qt.FillRule.OddEvenFill)
            path.addRect(get_invert_outer_rect(painter))
            path.addEllipse(bounds)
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
                lambda: painter.drawEllipse(bounds),
                alpha=alpha,
                color=mask_color,
                transparent=is_transparent,
                blend_mode=self.blend_mode,
            )
        painter.restore()


class EllipseCutter(Cutter):
    """圓形／橢圓裁切器：點選兩角（Shift 鎖定正圓）-> 拖曳外框邊線／控制點微調，支援指哪切哪與浮動控制列雙模式切換內外並套用。"""

    cutter_id = "ellipse_cutter"
    display_name_key = "cutter.ellipse.name"
    accent = "amber"
    menu_accent_hex = "#d97706"

    _BASE_HINT_KEYS: dict[int, str] = {
        0: "cutter.ellipse.step0",
        1: "cutter.ellipse.step1",
    }

    _BASE_COMPACT_HINT_KEYS: dict[int, str] = {
        0: "cutter.ellipse.step0_compact",
        1: "cutter.ellipse.step1_compact",
    }

    def __init__(
        self,
        *,
        control_mode: str = DEFAULT_CUTTER_CONTROL_MODE,
        on_control_mode_changed: Optional[Callable[[str], None]] = None,
    ):
        self.phase: int = 0
        self.topleft: Optional[QPoint] = None
        self.bottomright: Optional[QPoint] = None
        self.invert: bool = False
        self._resizing_handle: Optional[str] = None
        self._control_mode: str = (
            control_mode
            if control_mode in VALID_CUTTER_CONTROL_MODES
            else DEFAULT_CUTTER_CONTROL_MODE
        )
        self._on_control_mode_changed = on_control_mode_changed
        self._active_ctx: Optional[CanvasContext] = None
        self._control_widget: Optional[RegionCutControlWidget] = None

    @property
    def has_draft(self) -> bool:
        return self.topleft is not None and self.bottomright is not None

    @property
    def is_adjusting(self) -> bool:
        return self.phase == 2 and self.has_draft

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
        self.topleft = None
        self.bottomright = None
        self.invert = False
        self._resizing_handle = None

    def enter(self, ctx: CanvasContext) -> None:
        super().enter(ctx)
        self._active_ctx = ctx

    def exit(self, ctx: CanvasContext) -> None:
        self._active_ctx = None
        super().exit(ctx)

    def get_hint(self) -> tuple[str, str, str]:
        title = t("cutter.ellipse.name")
        if self.phase == 2:
            if self._control_mode == CUTTER_CONTROL_PANEL:
                return (title, t("cutter.ellipse.step2_panel"), "amber")
            return (title, t("cutter.ellipse.step2_cursor"), "amber")
        step_key = self._BASE_HINT_KEYS.get(self.phase, self._BASE_HINT_KEYS[0])
        return (title, t(step_key), "amber")

    def get_compact_hint(self) -> tuple[str, str, str]:
        title = t("cutter.ellipse.name_compact")
        if self.phase == 2:
            if self._control_mode == CUTTER_CONTROL_PANEL:
                return (title, t("cutter.ellipse.step2_panel_compact"), "amber")
            return (title, t("cutter.ellipse.step2_cursor_compact"), "amber")
        step_key = self._BASE_COMPACT_HINT_KEYS.get(self.phase, self._BASE_COMPACT_HINT_KEYS[0])
        return (title, t(step_key), "amber")

    def retranslate_ui(self) -> None:
        if self._control_widget is not None:
            self._control_widget.retranslate_ui()

    def uses_hand_cursor(self) -> bool:
        return self.is_adjusting and self._control_mode == CUTTER_CONTROL_PANEL

    @staticmethod
    def _is_shift_pressed() -> bool:
        return bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)

    @staticmethod
    def _clamp_square_side(
        anchor: QPoint,
        sx: int,
        sy: int,
        side: int,
        image_size: tuple[int, int],
    ) -> int:
        w, h = image_size
        if w > 0 and h > 0:
            max_x_side = (w - 1 - anchor.x()) if sx > 0 else anchor.x()
            max_y_side = (h - 1 - anchor.y()) if sy > 0 else anchor.y()
            side = min(side, max(0, max_x_side), max(0, max_y_side))
        return max(0, side)

    @classmethod
    def constrain_square_point(
        cls,
        anchor: QPoint,
        target: QPoint,
        image_size: tuple[int, int],
    ) -> QPoint:
        """將目標點約束為相對於 anchor 的正方形對角點（供 Shift 鎖定正圓使用）。"""
        dx = target.x() - anchor.x()
        dy = target.y() - anchor.y()
        sx = 1 if dx >= 0 else -1
        sy = 1 if dy >= 0 else -1
        side = cls._clamp_square_side(anchor, sx, sy, max(abs(dx), abs(dy)), image_size)
        return QPoint(anchor.x() + sx * side, anchor.y() + sy * side)

    @classmethod
    def resize_box_square(
        cls,
        tl: QPoint,
        br: QPoint,
        handle: str,
        img_pt: QPoint,
        image_size: tuple[int, int],
    ) -> tuple[QPoint, QPoint]:
        """在按住 Shift 拖曳角落控制點時，保持對角固定並等比例縮放為正圓外接正方形。"""
        if handle not in ('tl', 'tr', 'bl', 'br'):
            return BoxHandleHelper.resize_box(tl, br, handle, img_pt)

        norm_tl, norm_br = normalize_points(tl, br)
        left, top = norm_tl.x(), norm_tl.y()
        right, bottom = norm_br.x(), norm_br.y()

        if handle == 'tl':
            anchor = QPoint(right, bottom)
            sx, sy = -1, -1
            dx = max(0, right - img_pt.x())
            dy = max(0, bottom - img_pt.y())
        elif handle == 'tr':
            anchor = QPoint(left, bottom)
            sx, sy = 1, -1
            dx = max(0, img_pt.x() - left)
            dy = max(0, bottom - img_pt.y())
        elif handle == 'bl':
            anchor = QPoint(right, top)
            sx, sy = -1, 1
            dx = max(0, right - img_pt.x())
            dy = max(0, img_pt.y() - top)
        else:  # 'br'
            anchor = QPoint(left, top)
            sx, sy = 1, 1
            dx = max(0, img_pt.x() - left)
            dy = max(0, img_pt.y() - top)

        side = cls._clamp_square_side(anchor, sx, sy, max(dx, dy), image_size)
        moved = QPoint(anchor.x() + sx * side, anchor.y() + sy * side)
        return normalize_points(anchor, moved)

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

    def _sync_control_panel(
        self,
        ctx: CanvasContext,
        *,
        preserve_user_pos: bool = True,
    ) -> None:
        if self.is_adjusting and self._control_mode == CUTTER_CONTROL_PANEL:
            widget = self._ensure_control_widget()
            anchor = self.bottomright if self.bottomright is not None else QPoint(0, 0)
            ctx.show_floating_panel(
                widget,
                anchor,
                title=self.display_name,
                preserve_user_pos=preserve_user_pos,
            )
        else:
            ctx.hide_floating_panel()

    def _is_point_in_ellipse(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        if not self.has_draft:
            return False
        rw_left, rw_top, rw_right, rw_bottom = BoxHandleHelper.rect_widget_coords(
            self.topleft, self.bottomright, ctx.scale()
        )
        cx = (rw_left + rw_right) / 2.0
        cy = (rw_top + rw_bottom) / 2.0
        rx = (rw_right - rw_left) / 2.0
        ry = (rw_bottom - rw_top) / 2.0
        if rx <= 0.0 or ry <= 0.0:
            return abs(local_pos.x() - cx) <= 0.5 and abs(local_pos.y() - cy) <= 0.5
        nx = (local_pos.x() - cx) / rx
        ny = (local_pos.y() - cy) / ry
        return (nx * nx + ny * ny) <= 1.0

    def _update_invert_from_pos(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        """在指哪切哪模式下依游標是否位於橢圓內切換切框內／外；位於邊線或角落控制點時維持現況。"""
        if not self.is_adjusting or self._control_mode != CUTTER_CONTROL_CURSOR:
            return False
        if BoxHandleHelper.hit_test(local_pos, self.topleft, self.bottomright, ctx.scale()) is not None:
            return False
        new_invert = not self._is_point_in_ellipse(ctx, local_pos)
        if new_invert != self.invert:
            self.invert = new_invert
            if self._control_widget is not None:
                self._control_widget.sync_invert(self.invert)
            return True
        return False

    def build_mask(self, ctx: CanvasContext) -> Optional[MaskItem]:
        """根據裁切器生成遮罩。"""
        if not self.has_draft:
            return None
        left, top, w, h = normalize_inclusive_rect(self.topleft, self.bottomright)
        if w <= 0 or h <= 0:
            return None
        return EllipseMaskItem(rect=(left, top, w, h), invert=bool(self.invert))

    def apply_cut(self, ctx: CanvasContext) -> bool:
        mask = self.build_mask(ctx)
        if mask is None:
            return False
        return ctx.commit_mask(mask)

    def get_preview_mask(self, ctx: CanvasContext) -> tuple[Optional[MaskItem], int]:
        """根據裁切器生成遮罩（供畫布即時預覽使用）。"""
        if self.has_draft:
            mask = self.build_mask(ctx)
            if mask is None:
                return None, 0
            return mask, 178

        hover_pt = ctx.hover_image_pos()
        if self.topleft is not None and hover_pt is not None:
            target_pt = (
                self.constrain_square_point(self.topleft, hover_pt, ctx.image_size())
                if self._is_shift_pressed()
                else hover_pt
            )
            left, top, w, h = normalize_inclusive_rect(self.topleft, target_pt)
            return EllipseMaskItem(rect=(left, top, w, h), invert=False), 110

        return None, 0

    def paint_overlay(self, painter: QPainter, ctx: CanvasContext) -> None:
        scale = ctx.scale()
        if self.has_draft:
            rw_left, rw_top, rw_right, rw_bottom = BoxHandleHelper.rect_widget_coords(
                self.topleft, self.bottomright, scale
            )
            bounds = QRectF(rw_left, rw_top, rw_right - rw_left, rw_bottom - rw_top)
            painter.save()
            painter.setBrush(Qt.BrushStyle.NoBrush)

            # 外接矩形參考虛線（提示可拖曳邊線與控制點位置）
            painter.setPen(QPen(QColor(15, 23, 42, 140), 2.5, Qt.PenStyle.DotLine))
            painter.drawRect(bounds)
            painter.setPen(QPen(QColor(251, 191, 36, 150), 1.2, Qt.PenStyle.DotLine))
            painter.drawRect(bounds)

            # 橢圓主外框
            painter.setPen(QPen(QColor("#0f172a"), 4, Qt.PenStyle.DashLine))
            painter.drawEllipse(bounds)
            painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.DashLine))
            painter.drawEllipse(bounds)

            # 8 個可拖曳控制點（四角 + 四邊中點）
            mid_x = (rw_left + rw_right) / 2.0
            mid_y = (rw_top + rw_bottom) / 2.0
            handles = (
                ("tl", QPointF(rw_left, rw_top)),
                ("top", QPointF(mid_x, rw_top)),
                ("tr", QPointF(rw_right, rw_top)),
                ("right", QPointF(rw_right, mid_y)),
                ("br", QPointF(rw_right, rw_bottom)),
                ("bottom", QPointF(mid_x, rw_bottom)),
                ("bl", QPointF(rw_left, rw_bottom)),
                ("left", QPointF(rw_left, mid_y)),
            )
            for key, hpt in handles:
                if key == self._resizing_handle:
                    painter.setPen(QPen(QColor("#0f172a"), 2.2))
                    painter.setBrush(QBrush(QColor("#f59e0b")))
                    painter.drawEllipse(hpt, 5.5, 5.5)
                else:
                    painter.setPen(QPen(QColor("#0f172a"), 2.0))
                    painter.setBrush(QBrush(QColor("#f8fafc")))
                    painter.drawEllipse(hpt, 4.2, 4.2)

            painter.restore()
            return

        if self.topleft is not None:
            hover_pt = ctx.hover_image_pos()
            if hover_pt is not None:
                target_pt = (
                    self.constrain_square_point(self.topleft, hover_pt, ctx.image_size())
                    if self._is_shift_pressed()
                    else hover_pt
                )
                rw_left, rw_top, rw_right, rw_bottom = BoxHandleHelper.rect_widget_coords(
                    self.topleft, target_pt, scale
                )
                bounds_preview = QRectF(rw_left, rw_top, rw_right - rw_left, rw_bottom - rw_top)
                painter.save()
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(15, 23, 42, 140), 2.5, Qt.PenStyle.DotLine))
                painter.drawRect(bounds_preview)
                painter.setPen(QPen(QColor(251, 191, 36, 150), 1.2, Qt.PenStyle.DotLine))
                painter.drawRect(bounds_preview)
                painter.setPen(QPen(QColor("#0f172a"), 4, Qt.PenStyle.DashLine))
                painter.drawEllipse(bounds_preview)
                painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.DashLine))
                painter.drawEllipse(bounds_preview)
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
        ctx.request_repaint()
        return True

    def on_mouse_move(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> bool:
        if self._resizing_handle and self.has_draft:
            if self._is_shift_pressed():
                self.topleft, self.bottomright = self.resize_box_square(
                    self.topleft,
                    self.bottomright,
                    self._resizing_handle,
                    img_pt,
                    ctx.image_size(),
                )
            else:
                self.topleft, self.bottomright = BoxHandleHelper.resize_box(
                    self.topleft, self.bottomright, self._resizing_handle, img_pt
                )
            ctx.request_repaint()
            return True

        if self.phase == 1:
            ctx.request_repaint()
            return True

        if self.is_adjusting:
            handle = BoxHandleHelper.hit_test(local_pos, self.topleft, self.bottomright, ctx.scale())
            invert_changed = self._update_invert_from_pos(ctx, local_pos)
            if handle:
                ctx.set_cursor(BoxHandleHelper.cursor_for(handle))
            else:
                ctx.restore_cursor()
            if invert_changed:
                ctx.request_repaint()
            return True

        return False

    def on_mouse_release(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        if not self._resizing_handle:
            return False
        self._resizing_handle = None
        handle = (
            BoxHandleHelper.hit_test(local_pos, self.topleft, self.bottomright, ctx.scale())
            if self.is_adjusting
            else None
        )
        if handle:
            ctx.set_cursor(BoxHandleHelper.cursor_for(handle))
        else:
            ctx.restore_cursor()
        ctx.request_repaint()
        return True

    def on_left_click(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> None:
        if self.phase == 0:
            self.topleft = img_pt
            self.phase = 1
            ctx.sync_hint()
            ctx.request_repaint()
        elif self.phase == 1:
            target_pt = (
                self.constrain_square_point(self.topleft, img_pt, ctx.image_size())
                if self._is_shift_pressed()
                else img_pt
            )
            self.topleft, self.bottomright = normalize_points(self.topleft, target_pt)
            self.invert = False
            self.phase = 2
            self._sync_control_panel(ctx, preserve_user_pos=False)
            ctx.sync_hint()
            ctx.restore_cursor()
            ctx.request_repaint()
        elif self.is_adjusting:
            if self._control_mode == CUTTER_CONTROL_CURSOR:
                self._update_invert_from_pos(ctx, local_pos)
                self.apply_cut(ctx)

    def on_back_or_cancel(self, ctx: CanvasContext) -> bool:
        if self.phase == 2:
            self.bottomright = None
            self._resizing_handle = None
            self.invert = False
            self.phase = 1
            ctx.hide_floating_panel()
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
        if key == Qt.Key.Key_Shift and self.phase == 1:
            ctx.request_repaint()
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.is_adjusting:
            self.apply_cut(ctx)
            return True
        if key == Qt.Key.Key_Tab and self.is_adjusting and self._resizing_handle is None:
            self.toggle_control_mode(ctx)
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
        rect = QRectF(cx - 10.0, cy - 7.5, 20.0, 15.0)
        pen = QPen(color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(rect)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(color))
        for pt in (
            QPointF(cx, rect.top()),
            QPointF(rect.right(), cy),
            QPointF(cx, rect.bottom()),
            QPointF(rect.left(), cy),
        ):
            painter.drawEllipse(pt, 2.2, 2.2)
        painter.restore()
