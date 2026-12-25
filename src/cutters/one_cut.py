from __future__ import annotations

import math
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from src.cutters.base import CanvasContext, Cutter, MaskItem
from src.cutters.helpers import (
    draw_cross_marker,
    get_painter_visible_rect,
    paint_mask_shape,
)
from src.i18n import t
from src.utils import get_line_abc, get_line_intersections


class CropConfirmDialog(QDialog):
    """「一刀切」確認對話框（確定 / 還沒好 / 放棄）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("dialog.title.confirm"))
        self.setMinimumSize(340, 130)
        self.result_code: Optional[str] = None  # 'ok', 'not_ready', 'abandon'

        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        label = QLabel(t("cutter.one_cut.confirm_msg"), self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)
        label.setStyleSheet("font-size: 14px; font-weight: bold; color: #ffffff;")
        layout.addWidget(label)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self.btn_ok = QPushButton(t("common.ok"), self)
        self.btn_ok.setDefault(True)
        self.btn_ok.setStyleSheet("background-color: #10b981; border: 1px solid #34d399;")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.clicked.connect(self.on_ok_clicked)
        btn_layout.addWidget(self.btn_ok)

        self.btn_not_ready = QPushButton(t("cutter.one_cut.btn_not_ready"), self)
        self.btn_not_ready.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_not_ready.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_not_ready.clicked.connect(self.on_not_ready_clicked)
        btn_layout.addWidget(self.btn_not_ready)

        self.btn_abandon = QPushButton(t("cutter.one_cut.btn_abandon"), self)
        self.btn_abandon.setStyleSheet("background-color: #ef4444; border: 1px solid #f87171;")
        self.btn_abandon.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_abandon.clicked.connect(self.on_abandon_clicked)
        btn_layout.addWidget(self.btn_abandon)

        layout.addLayout(btn_layout)

        # 預設將 Focus 設在確定按鈕上
        self.btn_ok.setFocus()

    def on_ok_clicked(self):
        self.result_code = 'ok'
        self.accept()

    def on_not_ready_clicked(self):
        self.result_code = 'not_ready'
        self.reject()

    def on_abandon_clicked(self):
        self.result_code = 'abandon'
        self.reject()

    def keyPressEvent(self, event):
        focused = self.focusWidget()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if focused in (self.btn_ok, self.btn_not_ready, self.btn_abandon):
                focused.click()
            else:
                self.btn_ok.click()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Left:
            buttons = [self.btn_ok, self.btn_not_ready, self.btn_abandon]
            if focused in buttons:
                idx = buttons.index(focused)
                buttons[(idx - 1) % len(buttons)].setFocus()
            else:
                self.btn_ok.setFocus()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Right:
            buttons = [self.btn_ok, self.btn_not_ready, self.btn_abandon]
            if focused in buttons:
                idx = buttons.index(focused)
                buttons[(idx + 1) % len(buttons)].setFocus()
            else:
                self.btn_ok.setFocus()
            event.accept()
            return

        if event.key() == Qt.Key.Key_Escape:
            self.result_code = 'not_ready'
            self.reject()
        else:
            super().keyPressEvent(event)


def _default_one_cut_confirm(parent: Optional[QWidget]) -> Optional[str]:
    dialog = CropConfirmDialog(parent)
    try:
        dialog.exec()
        return dialog.result_code
    finally:
        if hasattr(dialog, "deleteLater"):
            dialog.deleteLater()


@dataclass(frozen=True)
class OneCutMaskItem(MaskItem):
    """一刀切半平面影像遮罩資料與繪製實作。"""

    line: tuple[float, float, float]
    side: float

    def cache_key(self) -> Hashable:
        return ('one_cut', self.line, self.side, self.transparent, self.color, self.blend_mode)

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
        A, B, C = self.line
        S = self.side

        length = math.sqrt(A * A + B * B)
        if length == 0:
            return

        nx = (A / length) * S
        ny = (B / length) * S

        ux = -ny
        uy = nx

        is_transparent = self.transparent if transparent is None else bool(transparent)
        mask_color = self.color if color is None else color

        vis = get_painter_visible_rect(painter)
        if vis is not None and not vis.isEmpty() and scale > 0.0:
            cx_img = (vis.center().x() - margin_offset) / scale
            cy_img = (vis.center().y() - margin_offset) / scale
            half_diag_img = (math.hypot(vis.width(), vis.height()) * 0.5 + 4.0) / scale
            d_center = (A * cx_img + B * cy_img + C) * S / length
            if d_center < -half_diag_img:
                return
            if d_center > half_diag_img:
                fill_rect = vis.adjusted(-2.0, -2.0, 2.0, 2.0)
                painter.save()
                paint_mask_shape(
                    painter,
                    lambda: painter.drawRect(fill_rect),
                    alpha=alpha,
                    color=mask_color,
                    transparent=is_transparent,
                    blend_mode=self.blend_mode,
                )
                painter.restore()
                return
            ref_x = cx_img - d_center * nx
            ref_y = cy_img - d_center * ny
            L = half_diag_img * 4.0 + 16.0 / scale
        else:
            if abs(A) > abs(B):
                ref_x = -C / A
                ref_y = 0.0
            else:
                ref_x = 0.0
                ref_y = -C / B
            L = 1000000.0 / max(1.0, scale)

        v1_x = ref_x - L * ux
        v1_y = ref_y - L * uy
        v2_x = ref_x + L * ux
        v2_y = ref_y + L * uy
        v3_x = v2_x + L * nx
        v3_y = v2_y + L * ny
        v4_x = v1_x + L * nx
        v4_y = v1_y + L * ny

        p1 = QPointF(margin_offset + v1_x * scale, margin_offset + v1_y * scale)
        p2 = QPointF(margin_offset + v2_x * scale, margin_offset + v2_y * scale)
        p3 = QPointF(margin_offset + v3_x * scale, margin_offset + v3_y * scale)
        p4 = QPointF(margin_offset + v4_x * scale, margin_offset + v4_y * scale)

        poly = QPolygonF([p1, p2, p3, p4])

        painter.save()
        paint_mask_shape(
            painter,
            lambda: painter.drawPolygon(poly),
            alpha=alpha,
            color=mask_color,
            transparent=is_transparent,
            blend_mode=self.blend_mode,
        )
        painter.restore()


class OneCutCutter(Cutter):
    """一刀切裁切器：起點 -> 切線方向 -> 選擇留白側並確認套用。"""

    cutter_id = "one_cut"
    display_name_key = "cutter.one_cut.name"
    accent = "amber"
    menu_accent_hex = "#d97706"

    _HINT_KEYS: dict[int, str] = {
        0: "cutter.one_cut.step0",
        1: "cutter.one_cut.step1",
        2: "cutter.one_cut.step2",
    }

    _COMPACT_HINT_KEYS: dict[int, str] = {
        0: "cutter.one_cut.step0_compact",
        1: "cutter.one_cut.step1_compact",
        2: "cutter.one_cut.step2_compact",
    }

    def __init__(
        self,
        confirm_handler: Optional[Callable[[Optional[QWidget]], Optional[str]]] = None,
    ):
        self._confirm_handler = confirm_handler or _default_one_cut_confirm
        self.phase: int = 0
        self.p1: Optional[QPoint] = None
        self.p2: Optional[QPoint] = None
        self.mouse_pos: Optional[QPoint] = None

    def reset(self) -> None:
        self.phase = 0
        self.p1 = None
        self.p2 = None
        self.mouse_pos = None

    def get_hint(self) -> tuple[str, str, str]:
        step_key = self._HINT_KEYS.get(self.phase, self._HINT_KEYS[0])
        return (t("cutter.one_cut.name"), t(step_key), "amber")

    def get_compact_hint(self) -> tuple[str, str, str]:
        step_key = self._COMPACT_HINT_KEYS.get(self.phase, self._COMPACT_HINT_KEYS[0])
        return (t("cutter.one_cut.name_compact"), t(step_key), "amber")

    def build_mask(self, ctx: CanvasContext) -> Optional[MaskItem]:
        """根據裁切器生成遮罩。"""
        if self.phase != 2:
            return None
        ref_pt = self.mouse_pos or ctx.hover_image_pos()
        if self.p1 is None or self.p2 is None or ref_pt is None:
            return None
        A, B, C = get_line_abc(self.p1, self.p2)
        xm, ym = ref_pt.x(), ref_pt.y()
        S = 1.0 if (A * xm + B * ym + C) >= 0 else -1.0
        return OneCutMaskItem(line=(A, B, C), side=S)

    def get_preview_mask(self, ctx: CanvasContext) -> tuple[Optional[MaskItem], int]:
        """根據裁切器生成遮罩（供畫布即時預覽使用）。"""
        item = self.build_mask(ctx)
        if item is None:
            return None, 0
        return item, 178

    def paint_overlay(self, painter: QPainter, ctx: CanvasContext) -> None:
        if self.p1 is None:
            return

        scale = ctx.scale()
        p1 = self.p1
        p2 = (self.mouse_pos or ctx.hover_image_pos()) if self.phase == 1 else self.p2

        if p2 is not None:
            A, B, C = get_line_abc(p1, p2)
            W, H = ctx.image_size()

            intersections = get_line_intersections(A, B, C, W, H)
            if len(intersections) >= 2:
                pt1 = intersections[0]
                pt2 = intersections[1]
            else:
                dx = -B
                dy = A
                length = math.sqrt(dx * dx + dy * dy)
                ux, uy = (dx / length, dy / length) if length > 0 else (1.0, 0.0)
                pt1 = QPointF(p1.x() - 100000 * ux, p1.y() - 100000 * uy)
                pt2 = QPointF(p1.x() + 100000 * ux, p1.y() + 100000 * uy)

            s_pt1 = QPointF(8.0 + pt1.x() * scale, 8.0 + pt1.y() * scale)
            s_pt2 = QPointF(8.0 + pt2.x() * scale, 8.0 + pt2.y() * scale)

            painter.save()
            pen = QPen(QColor("red"), 3)
            pen.setStyle(Qt.PenStyle.DashLine if self.phase == 1 else Qt.PenStyle.SolidLine)
            painter.setPen(pen)
            painter.drawLine(s_pt1, s_pt2)
            painter.restore()

        wp1 = ctx.image_to_widget(self.p1)
        draw_cross_marker(painter, int(round(wp1.x())), int(round(wp1.y())))

    def on_mouse_move(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> bool:
        self.mouse_pos = img_pt
        ctx.request_repaint()
        return True

    def on_left_click(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> None:
        if self.phase == 0:
            self.p1 = img_pt
            self.mouse_pos = img_pt
            self.phase = 1
            ctx.sync_hint()
            ctx.request_repaint()
        elif self.phase == 1:
            self.p2 = img_pt
            self.mouse_pos = img_pt
            self.phase = 2
            ctx.sync_hint()
            ctx.request_repaint()
        elif self.phase == 2:
            self.mouse_pos = img_pt
            result = self._confirm_handler(ctx.parent_widget)
            if result == 'ok':
                # 根據裁切器生成遮罩
                item = self.build_mask(ctx)
                if item is not None:
                    ctx.commit_mask(item)
            elif result == 'abandon':
                ctx.cancel_cutter()

    def on_back_or_cancel(self, ctx: CanvasContext) -> bool:
        if self.phase == 2:
            self.p2 = None
            self.phase = 1
            ctx.sync_hint()
            ctx.request_repaint()
            return True
        if self.phase == 1:
            self.p1 = None
            self.phase = 0
            ctx.sync_hint()
            ctx.request_repaint()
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

        # 保留側（左下半，實線外框）
        keep_poly = QPolygonF([
            QPointF(cx - 4.8, cy - 7.2),
            QPointF(cx - 8.8, cy - 7.2),
            QPointF(cx - 8.8, cy + 7.6),
            QPointF(cx + 3.2, cy + 7.6),
        ])
        keep_pen = QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(keep_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(keep_poly)

        # 切除側（右上半，錯位＋半透明底色＋虛線外框）
        cut_poly = QPolygonF([
            QPointF(cx - 2.4, cy - 8.6),
            QPointF(cx + 9.6, cy - 8.6),
            QPointF(cx + 9.6, cy + 6.2),
            QPointF(cx + 5.6, cy + 6.2),
        ])
        fill_color = QColor(color)
        fill_color.setAlpha(int(round(color.alpha() * 0.15)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(fill_color))
        painter.drawPolygon(cut_poly)

        dash_color = QColor(color)
        dash_color.setAlpha(int(round(color.alpha() * 0.60)))
        dash_pen = QPen(dash_color, 1.6, Qt.PenStyle.CustomDashLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        dash_pen.setDashPattern([1.5, 1.25])
        painter.setPen(dash_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(cut_poly)

        # 斜向貫穿主切線（\ 方向）
        line_pen = QPen(color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(line_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(QPointF(cx - 6.0, cy - 10.2), QPointF(cx + 6.0, cy + 10.2))

        # 線上 2 顆實心控制點
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawEllipse(QPointF(cx - 2.9, cy - 4.9), 2.15, 2.15)
        painter.drawEllipse(QPointF(cx + 2.9, cy + 4.9), 2.15, 2.15)

        painter.restore()
