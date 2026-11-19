import math
from PyQt6.QtGui import QColor, QPolygonF
from PyQt6.QtCore import Qt, QRectF, QPointF


def draw_mask_polygon(painter, mask: dict, alpha: int, scale: float, margin_offset: float = 8.0):
    """在指定的 QPainter 上繪製方塊遮罩或半平面（一刀切）白色遮罩。"""
    if 'rect' in mask:
        left, top, w, h = mask['rect']
        r_left = margin_offset + left * scale
        r_top = margin_offset + top * scale
        r_w = w * scale
        r_h = h * scale
        painter.save()
        painter.setBrush(QColor(255, 255, 255, alpha))
        painter.setPen(Qt.PenStyle.NoPen)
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
    painter.setBrush(QColor(255, 255, 255, alpha))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPolygon(poly)
    painter.restore()
