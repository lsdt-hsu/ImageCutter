import math
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPolygonF
from PyQt6.QtCore import Qt, QRectF, QPointF

from src.constants import DEFAULT_MASK_COLOR


def _configure_mask_painter(
    painter: QPainter,
    *,
    alpha: int,
    color: QColor | str | None,
    transparent: bool,
):
    """依遮罩是否透明設定 QPainter 的混合模式與筆刷。"""
    painter.setPen(Qt.PenStyle.NoPen)
    if transparent:
        if alpha >= 255:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.setBrush(QColor(0, 0, 0, 0))
        else:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.setBrush(QColor(0, 0, 0, max(0, min(255, alpha))))
    else:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        c = QColor(color) if color is not None else QColor(DEFAULT_MASK_COLOR)
        if not c.isValid():
            c = QColor(DEFAULT_MASK_COLOR)
        c.setAlpha(max(0, min(255, alpha)))
        painter.setBrush(c)


def draw_mask_polygon(
    painter: QPainter,
    mask: dict,
    alpha: int = 255,
    scale: float = 1.0,
    margin_offset: float = 8.0,
    color: QColor | str | None = None,
    transparent: bool | None = None,
):
    """在指定的 QPainter 上繪製方塊遮罩、多邊形遮罩或半平面（一刀切）遮罩（支援實色與全透明）。"""
    is_transparent = bool(mask.get('transparent', False)) if transparent is None else bool(transparent)
    mask_color = mask.get('color', DEFAULT_MASK_COLOR) if color is None else color

    if 'polygon' in mask:
        raw_pts = mask['polygon']
        if not raw_pts or len(raw_pts) < 3:
            return
        poly = QPolygonF([
            QPointF(margin_offset + x * scale, margin_offset + y * scale)
            for x, y in raw_pts
        ])
        invert = bool(mask.get('invert', False))
        painter.save()
        _configure_mask_painter(
            painter,
            alpha=alpha,
            color=mask_color,
            transparent=is_transparent,
        )
        if invert:
            path = QPainterPath()
            path.setFillRule(Qt.FillRule.OddEvenFill)
            path.addRect(QRectF(-1000000.0, -1000000.0, 2000000.0, 2000000.0))
            path.addPolygon(poly)
            path.closeSubpath()
            painter.drawPath(path)
        else:
            painter.drawPolygon(poly, Qt.FillRule.OddEvenFill)
        painter.restore()
        return

    if 'rect' in mask:
        left, top, w, h = mask['rect']
        r_left = margin_offset + left * scale
        r_top = margin_offset + top * scale
        r_w = w * scale
        r_h = h * scale
        painter.save()
        _configure_mask_painter(
            painter,
            alpha=alpha,
            color=mask_color,
            transparent=is_transparent,
        )
        painter.drawRect(QRectF(r_left, r_top, r_w, r_h))
        painter.restore()
        return

    A, B, C = mask['line']
    S = mask['side']

    length = math.sqrt(A * A + B * B)
    if length == 0:
        return

    nx = (A / length) * S
    ny = (B / length) * S

    ux = -ny
    uy = nx

    if abs(A) > abs(B):
        ref_x = -C / A
        ref_y = 0.0
    else:
        ref_x = 0.0
        ref_y = -C / B

    L = 1000000.0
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
    _configure_mask_painter(
        painter,
        alpha=alpha,
        color=mask_color,
        transparent=is_transparent,
    )
    painter.drawPolygon(poly)
    painter.restore()
