from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen

from src.constants import DEFAULT_MASK_COLOR

EDGE_HIT_TOLERANCE = 8.0

HANDLE_CURSORS: dict[str, Qt.CursorShape] = {
    'tl': Qt.CursorShape.SizeFDiagCursor,
    'br': Qt.CursorShape.SizeFDiagCursor,
    'tr': Qt.CursorShape.SizeBDiagCursor,
    'bl': Qt.CursorShape.SizeBDiagCursor,
    'left': Qt.CursorShape.SizeHorCursor,
    'right': Qt.CursorShape.SizeHorCursor,
    'top': Qt.CursorShape.SizeVerCursor,
    'bottom': Qt.CursorShape.SizeVerCursor,
}


def normalize_points(p1: QPoint, p2: QPoint) -> tuple[QPoint, QPoint]:
    """將任意兩角點正規化為 (topleft, bottomright)。"""
    return (
        QPoint(min(p1.x(), p2.x()), min(p1.y(), p2.y())),
        QPoint(max(p1.x(), p2.x()), max(p1.y(), p2.y())),
    )


def normalize_inclusive_rect(p1: QPoint, p2: QPoint) -> tuple[int, int, int, int]:
    """將兩角點正規化為含端點的 (left, top, width, height)。"""
    left, right = min(p1.x(), p2.x()), max(p1.x(), p2.x())
    top, bottom = min(p1.y(), p2.y()), max(p1.y(), p2.y())
    return left, top, right - left + 1, bottom - top + 1


def configure_mask_painter(
    painter: QPainter,
    *,
    alpha: int,
    color: QColor | str | None,
    transparent: bool,
) -> None:
    """依影像遮罩是否透明設定 QPainter 的混合模式與筆刷。"""
    painter.setPen(Qt.PenStyle.NoPen)
    clamped_alpha = max(0, min(255, alpha))
    if transparent:
        if clamped_alpha >= 255:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.setBrush(QColor(0, 0, 0, 0))
        else:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.setBrush(QColor(0, 0, 0, clamped_alpha))
    else:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        c = QColor(color) if color is not None else QColor(DEFAULT_MASK_COLOR)
        if not c.isValid():
            c = QColor(DEFAULT_MASK_COLOR)
        c.setAlpha(clamped_alpha)
        painter.setBrush(c)


def draw_cross_marker(painter: QPainter, cx: int, cy: int) -> None:
    """在畫布座標 (cx, cy) 繪製高對比黑外框＋黃內線十字起點標記。"""
    painter.save()
    pen_black = QPen(QColor("black"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen_black)
    painter.drawLine(cx - 10, cy, cx + 10, cy)
    painter.drawLine(cx, cy - 10, cx, cy + 10)

    pen_yellow = QPen(QColor("yellow"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen_yellow)
    painter.drawLine(cx - 10, cy, cx + 10, cy)
    painter.drawLine(cx, cy - 10, cx, cy + 10)
    painter.restore()


class BoxHandleHelper:
    """供矩形框（裁切黃框與方塊裁切器）共用的邊線／角落命中測試與縮放計算工具。"""

    @staticmethod
    def rect_widget_coords(
        p1: QPoint,
        p2: QPoint,
        scale: float,
        margin_offset: float = 8.0,
    ) -> tuple[float, float, float, float]:
        """將原始影像兩角座標轉換為 Widget 座標 (left, top, right, bottom)。"""
        tl, br = normalize_points(p1, p2)
        return (
            margin_offset + tl.x() * scale,
            margin_offset + tl.y() * scale,
            margin_offset + br.x() * scale,
            margin_offset + br.y() * scale,
        )

    @staticmethod
    def hit_test(
        pos: QPointF,
        p1: Optional[QPoint],
        p2: Optional[QPoint],
        scale: float,
        *,
        tolerance: float = EDGE_HIT_TOLERANCE,
        margin_offset: float = 8.0,
    ) -> Optional[str]:
        """檢測滑鼠是否落在矩形的 4 個角落或 4 條邊線上（四角優先）。"""
        if p1 is None or p2 is None:
            return None

        w_left, w_top, w_right, w_bottom = BoxHandleHelper.rect_widget_coords(
            p1, p2, scale, margin_offset=margin_offset
        )
        x, y = pos.x(), pos.y()

        # 先測四個角落
        if abs(x - w_left) <= tolerance and abs(y - w_top) <= tolerance:
            return 'tl'
        if abs(x - w_right) <= tolerance and abs(y - w_top) <= tolerance:
            return 'tr'
        if abs(x - w_left) <= tolerance and abs(y - w_bottom) <= tolerance:
            return 'bl'
        if abs(x - w_right) <= tolerance and abs(y - w_bottom) <= tolerance:
            return 'br'

        # 再測四條邊線
        if abs(x - w_left) <= tolerance and (w_top - tolerance) <= y <= (w_bottom + tolerance):
            return 'left'
        if abs(x - w_right) <= tolerance and (w_top - tolerance) <= y <= (w_bottom + tolerance):
            return 'right'
        if abs(y - w_top) <= tolerance and (w_left - tolerance) <= x <= (w_right + tolerance):
            return 'top'
        if abs(y - w_bottom) <= tolerance and (w_left - tolerance) <= x <= (w_right + tolerance):
            return 'bottom'

        return None

    @staticmethod
    def resize_box(
        tl: QPoint,
        br: QPoint,
        handle: str,
        img_pt: QPoint,
    ) -> tuple[QPoint, QPoint]:
        """依拖曳的 handle 名稱更新矩形角點，並保證 left <= right、top <= bottom。"""
        norm_tl, norm_br = normalize_points(tl, br)
        left, top = norm_tl.x(), norm_tl.y()
        right, bottom = norm_br.x(), norm_br.y()
        ox, oy = img_pt.x(), img_pt.y()

        if handle in ('left', 'tl', 'bl'):
            left = min(ox, right)
        if handle in ('right', 'tr', 'br'):
            right = max(ox, left)
        if handle in ('top', 'tl', 'tr'):
            top = min(oy, bottom)
        if handle in ('bottom', 'bl', 'br'):
            bottom = max(oy, top)

        return QPoint(left, top), QPoint(right, bottom)

    @staticmethod
    def cursor_for(handle: str) -> Qt.CursorShape:
        """取得 handle 對應的縮放游標。"""
        return HANDLE_CURSORS[handle]
