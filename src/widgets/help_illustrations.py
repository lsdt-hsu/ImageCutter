from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Tuple

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PyQt6.QtWidgets import QSizePolicy, QWidget

from src.constants import CROP_BORDER_DASH_PATTERN, PAN_ORIGIN_DEADZONE_RADIUS
from src.i18n import t


# --- 共用色彩與繪圖原語 ---

_FONT_FAMILY = "Segoe UI"


def _make_font(size: float, *, bold: bool = False) -> QFont:
    font = QFont(_FONT_FAMILY)
    font.setPixelSize(max(8, int(round(size))))
    font.setBold(bold)
    return font


def draw_rounded_card(
    painter: QPainter,
    rect: QRectF,
    fill: str | QColor,
    border: str | QColor,
    radius: float = 12.0,
    border_width: float = 1.5,
) -> None:
    """繪製圓角卡片背景與邊框。"""
    painter.save()
    painter.setPen(QPen(QColor(border), border_width))
    painter.setBrush(QColor(fill))
    painter.drawRoundedRect(rect, radius, radius)
    painter.restore()


def draw_step_circle(
    painter: QPainter,
    center: QPointF,
    text: str,
    bg_color: str | QColor,
    radius: float = 12.0,
) -> None:
    """繪製圓形步驟編號徽章。"""
    painter.save()
    painter.setPen(QPen(QColor("#0f172a"), 1.6))
    painter.setBrush(QColor(bg_color))
    painter.drawEllipse(center, radius, radius)
    painter.setPen(QColor("#ffffff"))
    painter.setFont(_make_font(radius * 1.05, bold=True))
    box = QRectF(center.x() - radius, center.y() - radius, radius * 2.0, radius * 2.0)
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()


def draw_keycap(
    painter: QPainter,
    rect: QRectF,
    text: str,
    *,
    pressed: bool = False,
    accent: str = "#6366f1",
) -> None:
    """繪製具備立體底緣的鍵盤按鍵帽。"""
    painter.save()
    shadow_rect = QRectF(rect.x(), rect.y() + 2.5, rect.width(), rect.height())
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#020617"))
    painter.drawRoundedRect(shadow_rect, 6.0, 6.0)

    top_rect = QRectF(rect.x(), rect.y() + (1.5 if pressed else 0.0), rect.width(), rect.height())
    fill = QColor(accent) if pressed else QColor("#1e293b")
    border = QColor("#a5b4fc") if pressed else QColor("#64748b")
    painter.setPen(QPen(border, 1.6))
    painter.setBrush(fill)
    painter.drawRoundedRect(top_rect, 6.0, 6.0)

    painter.setPen(QColor("#ffffff") if pressed else QColor("#f1f5f9"))
    painter.setFont(_make_font(min(13.0, rect.height() * 0.48), bold=True))
    painter.drawText(top_rect, Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()


def draw_arrow(
    painter: QPainter,
    p1: QPointF,
    p2: QPointF,
    color: str | QColor,
    *,
    width: float = 2.4,
    head_size: float = 9.0,
    dashed: bool = False,
) -> None:
    """繪製帶實心箭頭的直線指示向量。"""
    dx = p2.x() - p1.x()
    dy = p2.y() - p1.y()
    length = math.hypot(dx, dy)
    if length < 1e-3:
        return
    ux = dx / length
    uy = dy / length
    px = -uy
    py = ux

    line_end = QPointF(p2.x() - ux * (head_size * 0.72), p2.y() - uy * (head_size * 0.72))

    painter.save()
    pen = QPen(
        QColor(color),
        width,
        Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    painter.setPen(pen)
    painter.drawLine(p1, line_end)

    base = QPointF(p2.x() - ux * head_size, p2.y() - uy * head_size)
    half_w = head_size * 0.48
    head = QPolygonF(
        [
            p2,
            QPointF(base.x() + px * half_w, base.y() + py * half_w),
            QPointF(base.x() - px * half_w, base.y() - py * half_w),
        ]
    )
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawPolygon(head)
    painter.restore()


def draw_mouse_diagram(
    painter: QPainter,
    rect: QRectF,
    *,
    highlight: str = "none",
    accent: str = "#f59e0b",
    wheel_dir: int = 0,
) -> None:
    """
    繪製向量滑鼠圖示。
    highlight: 'none' | 'left' | 'right' | 'middle' | 'wheel'
    wheel_dir: >0 顯示向上滾動提示、<0 顯示向下、0 不額外繪製單向高亮（wheel 時繪雙向箭頭）
    """
    painter.save()
    w = rect.width()
    h = rect.height()
    cx = rect.center().x()
    radius = min(w * 0.44, h * 0.34)

    body_path = QPainterPath()
    body_path.addRoundedRect(rect, radius, radius)

    # 陰影與本體底色
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(2, 6, 23, 140))
    painter.drawRoundedRect(rect.translated(0.0, 3.0), radius, radius)

    painter.setBrush(QColor("#1e293b"))
    painter.drawPath(body_path)

    split_y = rect.y() + h * 0.44
    left_rect = QRectF(rect.x(), rect.y(), w * 0.5, split_y - rect.y())
    right_rect = QRectF(cx, rect.y(), w * 0.5, split_y - rect.y())

    # 左／右鍵高亮
    if highlight == "left":
        painter.save()
        painter.setClipPath(body_path)
        painter.fillRect(left_rect, QColor(accent))
        painter.restore()
    elif highlight == "right":
        painter.save()
        painter.setClipPath(body_path)
        painter.fillRect(right_rect, QColor(accent))
        painter.restore()

    # 下半部掌托深色區
    lower_rect = QRectF(rect.x(), split_y, w, rect.bottom() - split_y)
    painter.save()
    painter.setClipPath(body_path)
    painter.fillRect(lower_rect, QColor("#0f172a"))
    painter.restore()

    # 外框與按鍵分界線
    painter.setPen(QPen(QColor("#cbd5e1"), 2.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(body_path)
    painter.drawLine(QPointF(rect.x() + 2.0, split_y), QPointF(rect.right() - 2.0, split_y))
    painter.drawLine(QPointF(cx, rect.y() + 2.0), QPointF(cx, split_y))

    # 中央滾輪槽
    wheel_w = max(8.0, w * 0.17)
    wheel_h = max(16.0, h * 0.24)
    wheel_rect = QRectF(
        cx - wheel_w * 0.5,
        rect.y() + h * 0.13,
        wheel_w,
        wheel_h,
    )
    if highlight in ("middle", "wheel"):
        wheel_fill = QColor(accent)
        wheel_border = QColor("#f8fafc")
        # 柔和光暈
        glow = QColor(accent)
        glow.setAlpha(75)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawRoundedRect(wheel_rect.adjusted(-4.0, -4.0, 4.0, 4.0), 7.0, 7.0)
    else:
        wheel_fill = QColor("#334155")
        wheel_border = QColor("#94a3b8")

    painter.setPen(QPen(wheel_border, 1.6))
    painter.setBrush(wheel_fill)
    painter.drawRoundedRect(wheel_rect, wheel_w * 0.45, wheel_w * 0.45)

    # 滾輪刻痕
    painter.setPen(QPen(QColor("#0f172a"), 1.2))
    for frac in (0.33, 0.5, 0.67):
        ly = wheel_rect.y() + wheel_rect.height() * frac
        painter.drawLine(
            QPointF(wheel_rect.x() + 2.0, ly),
            QPointF(wheel_rect.right() - 2.0, ly),
        )

    # 滾輪上下方向小箭頭
    if highlight == "wheel":
        if wheel_dir == 0:
            up_color = QColor("#94a3b8")
            dn_color = QColor("#94a3b8")
        else:
            up_color = QColor("#fbbf24") if wheel_dir > 0 else QColor("#64748b")
            dn_color = QColor("#fbbf24") if wheel_dir < 0 else QColor("#64748b")
        aw = wheel_w * 0.55
        ah = 5.5
        up_y = wheel_rect.y() - 5.0
        dn_y = wheel_rect.bottom() + 5.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(up_color)
        painter.drawPolygon(
            QPolygonF([QPointF(cx, up_y - ah), QPointF(cx - aw, up_y), QPointF(cx + aw, up_y)])
        )
        painter.setBrush(dn_color)
        painter.drawPolygon(
            QPolygonF([QPointF(cx, dn_y + ah), QPointF(cx - aw, dn_y), QPointF(cx + aw, dn_y)])
        )

    painter.restore()


def draw_cursor_pointer(
    painter: QPainter,
    tip: QPointF,
    *,
    color: str = "#f8fafc",
    outline: str = "#0f172a",
    scale: float = 1.0,
) -> None:
    """繪製清晰高對比箭頭游標。"""
    pts = [
        QPointF(0.0, 0.0),
        QPointF(0.0, 17.0),
        QPointF(4.2, 13.0),
        QPointF(7.6, 20.0),
        QPointF(10.2, 18.8),
        QPointF(6.8, 12.0),
        QPointF(12.2, 12.0),
    ]
    poly = QPolygonF([QPointF(tip.x() + p.x() * scale, tip.y() + p.y() * scale) for p in pts])
    painter.save()
    painter.setPen(QPen(QColor(outline), 1.8 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(QColor(color))
    painter.drawPolygon(poly)
    painter.restore()


def draw_crosshair_cursor(
    painter: QPainter,
    center: QPointF,
    *,
    scale: float = 1.0,
) -> None:
    """繪製高對比黑外框＋白內線十字準星游標（對應框選兩角模式的準星游標）。"""
    arm = 8.0 * scale
    cx, cy = center.x(), center.y()
    painter.save()
    painter.setPen(QPen(QColor("black"), 4.0 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(QPointF(cx - arm, cy), QPointF(cx + arm, cy))
    painter.drawLine(QPointF(cx, cy - arm), QPointF(cx, cy + arm))

    painter.setPen(QPen(QColor("white"), 2.0 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(QPointF(cx - arm, cy), QPointF(cx + arm, cy))
    painter.drawLine(QPointF(cx, cy - arm), QPointF(cx, cy + arm))
    painter.restore()


def draw_resize_h_cursor(
    painter: QPainter,
    center: QPointF,
    *,
    scale: float = 1.0,
) -> None:
    """繪製左右雙向縮放箭頭游標（對應 SizeHorCursor）。"""
    pts = [
        QPointF(-11.0, 0.0),
        QPointF(-5.5, -5.0),
        QPointF(-5.5, -1.8),
        QPointF(5.5, -1.8),
        QPointF(5.5, -5.0),
        QPointF(11.0, 0.0),
        QPointF(5.5, 5.0),
        QPointF(5.5, 1.8),
        QPointF(-5.5, 1.8),
        QPointF(-5.5, 5.0),
    ]
    poly = QPolygonF([QPointF(center.x() + p.x() * scale, center.y() + p.y() * scale) for p in pts])
    painter.save()
    painter.setPen(
        QPen(
            QColor("#0f172a"),
            1.8 * scale,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    painter.setBrush(QColor("#f8fafc"))
    painter.drawPolygon(poly)
    painter.restore()


def draw_crop_marching_border(
    painter: QPainter,
    rect: QRectF,
    *,
    width: float = 3.6,
    dash_offset: float = 0.0,
) -> None:
    """於矩形正外側繪製黑底＋黃虛線交錯選取框。"""
    half_w = width * 0.5
    border_rect = QRectF(
        rect.x() - half_w,
        rect.y() - half_w,
        rect.width() + width,
        rect.height() + width,
    )
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)

    pen_black = QPen(
        QColor("#000000"),
        width,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.FlatCap,
        Qt.PenJoinStyle.MiterJoin,
    )
    painter.setPen(pen_black)
    painter.drawRect(border_rect)

    pen_yellow = QPen(
        QColor("#ffff00"),
        width,
        Qt.PenStyle.CustomDashLine,
        Qt.PenCapStyle.FlatCap,
        Qt.PenJoinStyle.MiterJoin,
    )
    pen_yellow.setDashPattern(list(CROP_BORDER_DASH_PATTERN))
    pen_yellow.setDashOffset(dash_offset)
    painter.setPen(pen_yellow)
    painter.drawRect(border_rect)
    painter.restore()


def draw_hand_cursor(
    painter: QPainter,
    center: QPointF,
    *,
    closed: bool = True,
    scale: float = 1.0,
) -> None:
    """繪製簡潔向量抓手（ClosedHand / OpenHand）游標。"""
    painter.save()
    painter.translate(center)
    painter.scale(scale, scale)

    path = QPainterPath()
    if closed:
        # 握拳抓握示意（類似 Qt ClosedHandCursor）
        path.addRoundedRect(QRectF(-8.0, -5.0, 16.0, 13.0), 5.0, 5.0)
        # 四指關節弧頂
        for fx in (-6.0, -2.5, 1.0, 4.5):
            path.addRoundedRect(QRectF(fx, -8.0, 3.2, 5.5), 1.5, 1.5)
        # 拇指
        path.addRoundedRect(QRectF(-10.5, -1.5, 4.0, 7.0), 2.0, 2.0)
    else:
        path.addRoundedRect(QRectF(-7.5, -3.0, 15.0, 12.0), 5.0, 5.0)
        for fx in (-6.5, -3.0, 0.5, 4.0):
            path.addRoundedRect(QRectF(fx, -11.0, 2.8, 9.5), 1.4, 1.4)
        path.addRoundedRect(QRectF(-10.5, -1.0, 4.0, 7.0), 2.0, 2.0)

    painter.setPen(QPen(QColor("#0f172a"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(QColor("#f8fafc"))
    painter.drawPath(path)

    if closed:
        painter.setPen(QPen(QColor("#475569"), 1.1))
        for fx in (-2.5, 1.0, 4.5):
            painter.drawLine(QPointF(fx, -6.5), QPointF(fx, -2.5))

    painter.restore()


def draw_pan_origin_ring(painter: QPainter, center: QPointF, radius: float = float(PAN_ORIGIN_DEADZONE_RADIUS)) -> None:
    """重現 ImageScrollArea._PanOriginOverlay 的中鍵原點四向控制環。"""
    painter.save()
    cx, cy = center.x(), center.y()
    painter.setPen(QPen(QColor(248, 250, 252, 230), 1.8))
    painter.setBrush(QColor(15, 23, 42, 185))
    painter.drawEllipse(center, radius, radius)

    painter.setPen(QPen(QColor(56, 189, 248, 185), 1.1, Qt.PenStyle.DotLine))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(center, radius - 4.0, radius - 4.0)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#f8fafc"))
    painter.drawEllipse(center, 2.6, 2.6)

    painter.setBrush(QColor("#38bdf8"))
    tip_dist = radius - 4.5
    base_dist = radius - 9.0
    half_w = 3.2
    for dx, dy in ((0.0, -1.0), (0.0, 1.0), (-1.0, 0.0), (1.0, 0.0)):
        px, py = -dy, dx
        poly = QPolygonF(
            [
                QPointF(cx + dx * tip_dist, cy + dy * tip_dist),
                QPointF(cx + dx * base_dist + px * half_w, cy + dy * base_dist + py * half_w),
                QPointF(cx + dx * base_dist - px * half_w, cy + dy * base_dist - py * half_w),
            ]
        )
        painter.drawPolygon(poly)
    painter.restore()


def draw_mini_landscape_image(
    painter: QPainter,
    viewport_rect: QRectF,
    *,
    zoom: float = 1.0,
    pan_offset: Tuple[float, float] = (0.0, 0.0),
    focal_norm: Tuple[float, float] = (0.5, 0.5),
    theme: str = "day",
) -> None:
    """
    在裁切視窗內繪製迷你影像（含棋盤格背景、漸層天空、太陽、山巒、幾何焦點屋舍），
    以清楚呈現縮放錨點與平移位移效果。
    """
    painter.save()
    clip_path = QPainterPath()
    clip_path.addRoundedRect(viewport_rect, 8.0, 8.0)
    painter.setClipPath(clip_path)

    # 畫布深色棋盤底
    painter.fillRect(viewport_rect, QColor("#090d16"))
    tile = 10.0
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#111827"))
    cols = int(math.ceil(viewport_rect.width() / tile)) + 1
    rows = int(math.ceil(viewport_rect.height() / tile)) + 1
    for r in range(rows):
        for c in range(cols):
            if (r + c) % 2 == 0:
                painter.drawRect(
                    QRectF(
                        viewport_rect.x() + c * tile,
                        viewport_rect.y() + r * tile,
                        tile,
                        tile,
                    )
                )

    # 套用影像縮放與平移轉換（以 focal_norm 為縮放固定點）
    w = viewport_rect.width()
    h = viewport_rect.height()
    fx, fy = focal_norm
    anchor_x = viewport_rect.x() + w * fx
    anchor_y = viewport_rect.y() + h * fy

    painter.translate(anchor_x + pan_offset[0], anchor_y + pan_offset[1])
    painter.scale(zoom, zoom)
    painter.translate(-w * fx, -h * fy)

    # 內縮顯示整張圖片外框，讓 Fit 與平移邊界一目了然
    margin_x = w * 0.08
    margin_y = h * 0.10
    img_rect = QRectF(margin_x, margin_y, w - margin_x * 2.0, h - margin_y * 2.0)
    iw = img_rect.width()
    ih = img_rect.height()
    ix = img_rect.x()
    iy = img_rect.y()

    # 天空漸層
    grad = QLinearGradient(ix, iy, ix, iy + ih)
    if theme == "sunset":
        grad.setColorAt(0.0, QColor("#312e81"))
        grad.setColorAt(0.55, QColor("#be185d"))
        grad.setColorAt(1.0, QColor("#f59e0b"))
    elif theme == "mint":
        grad.setColorAt(0.0, QColor("#0f766e"))
        grad.setColorAt(1.0, QColor("#6ee7b7"))
    else:
        grad.setColorAt(0.0, QColor("#1d4ed8"))
        grad.setColorAt(0.65, QColor("#38bdf8"))
        grad.setColorAt(1.0, QColor("#bae6fd"))

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(grad))
    painter.drawRoundedRect(img_rect, 4.0, 4.0)

    # 太陽
    sun_center = QPointF(ix + iw * 0.74, iy + ih * 0.28)
    painter.setBrush(QColor("#fde047") if theme != "mint" else QColor("#fef9c3"))
    painter.drawEllipse(sun_center, min(iw, ih) * 0.11, min(iw, ih) * 0.11)

    # 遠山
    far_mtn = QPolygonF(
        [
            QPointF(ix, iy + ih),
            QPointF(ix, iy + ih * 0.66),
            QPointF(ix + iw * 0.28, iy + ih * 0.42),
            QPointF(ix + iw * 0.56, iy + ih * 0.64),
            QPointF(ix + iw * 0.80, iy + ih * 0.45),
            QPointF(ix + iw, iy + ih * 0.62),
            QPointF(ix + iw, iy + ih),
        ]
    )
    painter.setBrush(QColor("#1e293b") if theme == "sunset" else QColor("#334155"))
    painter.drawPolygon(far_mtn)

    # 近山與草地
    near_mtn = QPolygonF(
        [
            QPointF(ix, iy + ih),
            QPointF(ix, iy + ih * 0.76),
            QPointF(ix + iw * 0.36, iy + ih * 0.58),
            QPointF(ix + iw * 0.70, iy + ih * 0.78),
            QPointF(ix + iw, iy + ih * 0.68),
            QPointF(ix + iw, iy + ih),
        ]
    )
    painter.setBrush(QColor("#065f46") if theme == "day" else QColor("#0f172a"))
    painter.drawPolygon(near_mtn)

    # 焦點小屋（作為縮放／平移的明顯視覺參考物件）
    hx = ix + iw * 0.56
    hy = iy + ih * 0.54
    hw = iw * 0.14
    hh = ih * 0.16
    painter.setBrush(QColor("#f8fafc"))
    painter.drawRect(QRectF(hx, hy, hw, hh))
    roof = QPolygonF(
        [
            QPointF(hx - hw * 0.15, hy),
            QPointF(hx + hw * 0.5, hy - hh * 0.62),
            QPointF(hx + hw * 1.15, hy),
        ]
    )
    painter.setBrush(QColor("#ef4444"))
    painter.drawPolygon(roof)
    painter.setBrush(QColor("#f59e0b"))
    painter.drawRect(QRectF(hx + hw * 0.36, hy + hh * 0.42, hw * 0.28, hh * 0.58))

    # 圖片白邊框
    painter.setPen(QPen(QColor("#94a3b8"), 1.2 / max(0.5, zoom)))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(img_rect, 4.0, 4.0)
    painter.restore()

    # 視窗外框
    painter.save()
    painter.setPen(QPen(QColor("#334155"), 1.5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(viewport_rect, 8.0, 8.0)
    painter.restore()


def draw_scissors_icon(
    painter: QPainter,
    center: QPointF,
    *,
    scale: float = 1.0,
    open_deg: float = 22.0,
) -> None:
    """繪製高對比向量剪刀圖示（樞軸置中，雙刃水平朝右張開）。"""
    painter.save()
    painter.translate(center)
    painter.scale(scale, scale)

    half_ang = max(6.0, min(20.0, float(open_deg) * 0.5))

    def _draw_half(mirror_y: float, blade_fill: str, blade_edge: str) -> None:
        painter.save()
        # 上刃張開為負角度、下刃鏡像張開為正角度
        painter.rotate(-half_ang * mirror_y)
        painter.scale(1.0, mirror_y)

        # 刀柄連桿與刀刃（樞軸位於 (0, 0)）
        arm = QPolygonF(
            [
                QPointF(-15.0, 6.8),
                QPointF(-2.0, 2.2),
                QPointF(26.5, 1.4),
                QPointF(29.0, -1.6),
                QPointF(1.0, -3.2),
                QPointF(-13.0, 2.4),
            ]
        )
        painter.setPen(QPen(QColor("#0f172a"), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(QColor(blade_fill))
        painter.drawPolygon(arm)

        # 刀刃金屬反光線
        painter.setPen(QPen(QColor(blade_edge), 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(2.5, -1.5), QPointF(25.5, -0.8))

        # 中空圓形握把指環
        ring_center = QPointF(-19.0, 9.0)
        ring_r = 6.8
        painter.setPen(QPen(QColor("#0f172a"), 5.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(ring_center, ring_r, ring_r)
        painter.setPen(QPen(QColor("#f59e0b"), 3.2))
        painter.drawEllipse(ring_center, ring_r, ring_r)
        painter.setPen(QPen(QColor("#fde68a"), 1.0))
        painter.drawArc(
            QRectF(ring_center.x() - ring_r, ring_center.y() - ring_r, ring_r * 2.0, ring_r * 2.0),
            35 * 16,
            110 * 16,
        )
        painter.restore()

    # 下刃（暗銀）在底層，上刃（亮銀）在頂層
    _draw_half(-1.0, "#94a3b8", "#cbd5e1")
    _draw_half(1.0, "#e2e8f0", "#ffffff")

    # 中央鉚釘
    painter.setPen(QPen(QColor("#0f172a"), 1.3))
    painter.setBrush(QColor("#fbbf24"))
    painter.drawEllipse(QPointF(0.0, 0.0), 2.8, 2.8)

    # 刀尖前方裁切示意虛線
    painter.setPen(QPen(QColor("#94a3b8"), 1.5, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap))
    painter.drawLine(QPointF(31.5, 0.0), QPointF(44.5, 0.0))

    painter.restore()


def draw_cropped_landscape_thumbnail(
    painter: QPainter,
    rect: QRectF,
    *,
    variant: int = 0,
) -> None:
    """繪製具明顯缺邊、缺角且底層透出透明棋盤格的裁切後縮圖。"""
    painter.save()

    # 1. 底層透明棋盤格（外框圓角裁切）
    outer_clip = QPainterPath()
    outer_clip.addRoundedRect(rect, 6.0, 6.0)
    painter.setClipPath(outer_clip)

    painter.fillRect(rect, QColor("#1e293b"))
    tile = 6.0
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#334155"))
    cols = int(math.ceil(rect.width() / tile)) + 1
    rows = int(math.ceil(rect.height() / tile)) + 1
    for r in range(rows):
        for c in range(cols):
            if (r + c) % 2 == 0:
                painter.drawRect(QRectF(rect.x() + c * tile, rect.y() + r * tile, tile, tile))

    # 2. 構建明顯缺邊與缺角之裁切輪廓
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    cut_path = QPainterPath()
    if variant % 2 == 0:
        # 左上斜切缺角 + 右側內縮缺邊 + 右下矩形缺角
        cut_path.moveTo(x + w * 0.28, y)
        cut_path.lineTo(x + w * 0.90, y)
        cut_path.lineTo(x + w * 0.90, y + h * 0.56)
        cut_path.lineTo(x + w * 0.66, y + h * 0.56)
        cut_path.lineTo(x + w * 0.66, y + h)
        cut_path.lineTo(x, y + h)
        cut_path.lineTo(x, y + h * 0.58)
        cut_path.closeSubpath()
    else:
        # 左側斜邊內縮 + 右上弧形缺角 + 左下／右下缺角
        cut_path.moveTo(x + w * 0.14, y)
        cut_path.lineTo(x + w * 0.64, y)
        cut_path.quadTo(x + w * 0.72, y + h * 0.44, x + w, y + h * 0.44)
        cut_path.lineTo(x + w, y + h * 0.78)
        cut_path.lineTo(x + w * 0.78, y + h)
        cut_path.lineTo(x + w * 0.22, y + h)
        cut_path.lineTo(x, y + h * 0.62)
        cut_path.closeSubpath()

    # 3. 僅於保留區域繪製風景影像
    painter.save()
    painter.setClipPath(cut_path, Qt.ClipOperation.IntersectClip)

    grad = QLinearGradient(x, y, x, y + h)
    grad.setColorAt(0.0, QColor("#1d4ed8"))
    grad.setColorAt(0.65, QColor("#38bdf8"))
    grad.setColorAt(1.0, QColor("#bae6fd"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(grad))
    painter.drawRect(rect)

    # 太陽
    painter.setBrush(QColor("#fde047"))
    painter.drawEllipse(QPointF(x + w * 0.62, y + h * 0.30), h * 0.13, h * 0.13)

    # 遠山
    far_mtn = QPolygonF(
        [
            QPointF(x, y + h),
            QPointF(x, y + h * 0.65),
            QPointF(x + w * 0.28, y + h * 0.40),
            QPointF(x + w * 0.56, y + h * 0.64),
            QPointF(x + w * 0.80, y + h * 0.44),
            QPointF(x + w, y + h * 0.62),
            QPointF(x + w, y + h),
        ]
    )
    painter.setBrush(QColor("#334155"))
    painter.drawPolygon(far_mtn)

    # 近山草地
    near_mtn = QPolygonF(
        [
            QPointF(x, y + h),
            QPointF(x, y + h * 0.76),
            QPointF(x + w * 0.36, y + h * 0.58),
            QPointF(x + w * 0.72, y + h * 0.78),
            QPointF(x + w, y + h * 0.68),
            QPointF(x + w, y + h),
        ]
    )
    painter.setBrush(QColor("#065f46"))
    painter.drawPolygon(near_mtn)

    # 小屋主體（位於保留區內）
    hx = x + w * 0.40
    hy = y + h * 0.52
    hw = w * 0.15
    hh = h * 0.22
    painter.setBrush(QColor("#f8fafc"))
    painter.drawRect(QRectF(hx, hy, hw, hh))
    roof = QPolygonF(
        [
            QPointF(hx - hw * 0.16, hy),
            QPointF(hx + hw * 0.5, hy - hh * 0.62),
            QPointF(hx + hw * 1.16, hy),
        ]
    )
    painter.setBrush(QColor("#ef4444"))
    painter.drawPolygon(roof)
    painter.setBrush(QColor("#f59e0b"))
    painter.drawRect(QRectF(hx + hw * 0.35, hy + hh * 0.42, hw * 0.30, hh * 0.58))
    painter.restore()

    # 4. 描繪裁切邊緣輪廓與縮圖外框
    painter.setPen(QPen(QColor("#e2e8f0"), 1.3))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(cut_path)

    painter.setClipRect(rect.adjusted(-2.0, -2.0, 2.0, 2.0))
    painter.setPen(QPen(QColor("#475569"), 1.2))
    painter.drawRoundedRect(rect, 6.0, 6.0)
    painter.restore()


# --- 基底向量圖解 Widget ---


class HelpIllustrationWidget(QWidget):
    """使用說明向量圖解基底類：統一虛擬畫布縮放與低負載微動畫控制。"""

    VIRTUAL_W = 640.0
    VIRTUAL_H = 340.0

    def __init__(self, parent=None, *, cycle_sec: float = 4.2):
        super().__init__(parent)
        self._phase = 0.0
        self._cycle_sec = max(0.5, float(cycle_sec))
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._on_tick)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:
        return QSize(int(self.VIRTUAL_W), int(self.VIRTUAL_H))

    def minimumSizeHint(self) -> QSize:
        return QSize(320, 170)

    @property
    def phase(self) -> float:
        return self._phase

    @property
    def is_animation_active(self) -> bool:
        return self._timer.isActive()

    def set_phase(self, phase: float) -> None:
        self._phase = float(phase) % 1.0
        self.update()

    def set_animation_active(self, active: bool) -> None:
        if active:
            if not self._timer.isActive():
                self._timer.start()
        else:
            if self._timer.isActive():
                self._timer.stop()

    def _on_tick(self) -> None:
        self._phase = (self._phase + 0.033 / self._cycle_sec) % 1.0
        self.update()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        w = float(self.width())
        h = float(self.height())
        if w <= 0.0 or h <= 0.0:
            painter.end()
            return

        scale = min(w / self.VIRTUAL_W, h / self.VIRTUAL_H)
        ox = (w - self.VIRTUAL_W * scale) * 0.5
        oy = (h - self.VIRTUAL_H * scale) * 0.5

        painter.translate(ox, oy)
        painter.scale(scale, scale)
        self.draw_scene(painter, self._phase)
        painter.end()

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        """子類別於虛擬座標系 (0..640, 0..340) 繪製圖解內容。"""
        raise NotImplementedError


# --- 第 1 頁：來源與輸出資料夾 ---


class FoldersIllustrationWidget(HelpIllustrationWidget):
    """第 1 頁圖解：左側來源資料夾 → 中央畫布（剪刀裁切）→ 右側輸出資料夾（裁切後缺邊缺角縮圖）。"""

    def __init__(self, parent=None):
        super().__init__(parent, cycle_sec=4.0)

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        # 外層模擬主視窗框架
        win_rect = QRectF(24.0, 20.0, 592.0, 296.0)
        draw_rounded_card(painter, win_rect, "#0f172a", "#334155", radius=14.0, border_width=1.8)

        # 視窗頂部列
        title_bar = QRectF(24.0, 20.0, 592.0, 26.0)
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(win_rect, 14.0, 14.0)
        painter.setClipPath(clip)
        painter.fillRect(title_bar, QColor("#1e293b"))
        painter.restore()
        for idx, c in enumerate(("#ef4444", "#f59e0b", "#10b981")):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c))
            painter.drawEllipse(QPointF(44.0 + idx * 14.0, 33.0), 4.2, 4.2)

        # 三欄區域座標
        left_col = QRectF(36.0, 56.0, 152.0, 246.0)
        center_col = QRectF(204.0, 56.0, 232.0, 246.0)
        right_col = QRectF(452.0, 56.0, 152.0, 246.0)

        # 1. 左欄（來源資料夾，Indigo 高亮）
        draw_rounded_card(painter, left_col, "#111827", "#6366f1", radius=10.0, border_width=2.0)
        src_btn = QRectF(46.0, 66.0, 132.0, 28.0)
        draw_rounded_card(painter, src_btn, "#4f46e5", "#818cf8", radius=6.0, border_width=1.2)
        painter.setPen(QColor("#ffffff"))
        painter.setFont(_make_font(11.5, bold=True))
        painter.drawText(src_btn, Qt.AlignmentFlag.AlignCenter, t("sidebar.source.btn_compact"))

        # 左欄縮圖卡片
        thumb_specs = [
            (0, "day", True),
            (1, "sunset", False),
            (2, "mint", False),
        ]
        for idx, theme, selected in thumb_specs:
            ty = 104.0 + idx * 62.0
            t_rect = QRectF(50.0, ty, 124.0, 52.0)
            border = "#818cf8" if selected else "#334155"
            fill = "#1e1b4b" if selected else "#1e293b"
            draw_rounded_card(painter, t_rect, fill, border, radius=7.0, border_width=1.8 if selected else 1.0)
            preview = QRectF(t_rect.x() + 6.0, t_rect.y() + 6.0, 54.0, 40.0)
            draw_mini_landscape_image(painter, preview, theme=theme)
            # 假檔名線條
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#cbd5e1" if selected else "#64748b"))
            painter.drawRoundedRect(QRectF(t_rect.x() + 68.0, t_rect.y() + 14.0, 46.0, 6.0), 3.0, 3.0)
            painter.setBrush(QColor("#475569"))
            painter.drawRoundedRect(QRectF(t_rect.x() + 68.0, t_rect.y() + 26.0, 32.0, 5.0), 2.5, 2.5)

        draw_step_circle(painter, QPointF(42.0, 58.0), "1", "#6366f1", radius=13.0)

        # 2. 中央畫布與剪刀裁切示意圖示
        draw_rounded_card(painter, center_col, "#05070c", "#334155", radius=10.0, border_width=1.4)
        canvas_img = QRectF(218.0, 76.0, 204.0, 162.0)
        draw_mini_landscape_image(painter, canvas_img, zoom=1.08, theme="day")

        # 中央畫布標籤
        painter.setPen(QColor("#94a3b8"))
        painter.setFont(_make_font(11.0, bold=True))
        painter.drawText(QRectF(204.0, 58.0, 232.0, 20.0), Qt.AlignmentFlag.AlignCenter, t("help.page.folders.canvas_label"))

        # 稍大向量剪刀（微幅開合動畫）
        open_deg = 22.0 - 7.0 * math.sin(phase * 2.0 * math.pi)
        draw_scissors_icon(painter, QPointF(314.0, 270.0), scale=1.22, open_deg=open_deg)

        # 3. 右欄（輸出資料夾，Emerald 高亮）
        draw_rounded_card(painter, right_col, "#111827", "#10b981", radius=10.0, border_width=2.0)
        exp_btn = QRectF(462.0, 66.0, 132.0, 28.0)
        draw_rounded_card(painter, exp_btn, "#059669", "#34d399", radius=6.0, border_width=1.2)
        painter.setPen(QColor("#ffffff"))
        painter.setFont(_make_font(11.5, bold=True))
        painter.drawText(exp_btn, Qt.AlignmentFlag.AlignCenter, t("sidebar.export.btn_compact"))

        for idx in range(2):
            ty = 104.0 + idx * 64.0
            e_rect = QRectF(466.0, ty, 124.0, 54.0)
            draw_rounded_card(painter, e_rect, "#064e3b" if idx == 1 else "#1e293b", "#34d399" if idx == 1 else "#334155", radius=7.0, border_width=1.5)
            preview = QRectF(e_rect.x() + 10.0, e_rect.y() + 6.0, 104.0, 42.0)
            draw_cropped_landscape_thumbnail(painter, preview, variant=idx)

        draw_step_circle(painter, QPointF(458.0, 58.0), "2", "#10b981", radius=13.0)

        # 資料流指示箭頭
        shift = 3.0 * math.sin(phase * 2.0 * math.pi)
        draw_arrow(
            painter,
            QPointF(182.0 + shift, 132.0),
            QPointF(214.0 + shift, 132.0),
            "#818cf8",
            width=3.2,
            head_size=10.0,
        )
        draw_arrow(
            painter,
            QPointF(426.0 + shift, 196.0),
            QPointF(458.0 + shift, 196.0),
            "#34d399",
            width=3.2,
            head_size=10.0,
        )


# --- 第 2 頁：滾輪縮放圖片 ---


def _smoothstep(t_val: float) -> float:
    x = max(0.0, min(1.0, float(t_val)))
    return x * x * (3.0 - 2.0 * x)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


class ZoomIllustrationWidget(HelpIllustrationWidget):
    """第 2 頁圖解：滾輪於 A 點放大 → 游標移至 B 點 → 滾輪縮小 → 游標移回 A 點循環示意。"""

    def __init__(self, parent=None):
        super().__init__(parent, cycle_sec=5.6)

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        # 讓 phase=0.0 預設落在 Stage 1 放大途中，靜態關鍵幀即清楚呈現放大對焦
        t_cycle = (phase + 0.14) % 1.0

        vp_rect = QRectF(230.0, 38.0, 370.0, 264.0)
        w = vp_rect.width()
        h = vp_rect.height()
        ax, ay = 0.61 * w, 0.59 * h  # 紅頂小屋焦點 A
        bx, by = 0.34 * w, 0.36 * h  # 左上山景焦點 B
        z_hi = 2.15

        ox_1 = (1.0 - z_hi) * ax
        oy_1 = (1.0 - z_hi) * ay
        u_b = (bx - ox_1) / z_hi
        v_b = (by - oy_1) / z_hi

        trail_from: QPointF | None = None
        if t_cycle < 0.30:
            # Stage 1: Zoom In at A
            s = _smoothstep(t_cycle / 0.30)
            zoom = 1.0 + (z_hi - 1.0) * s
            ox = (1.0 - zoom) * ax
            oy = (1.0 - zoom) * ay
            cx, cy = ax, ay
            wheel_dir = 1
        elif t_cycle < 0.50:
            # Stage 2: Move Cursor A -> B
            s = _smoothstep((t_cycle - 0.30) / 0.20)
            zoom = z_hi
            ox, oy = ox_1, oy_1
            cx = ax + (bx - ax) * s
            cy = ay + (by - ay) * s
            wheel_dir = 0
            trail_from = QPointF(vp_rect.x() + ax, vp_rect.y() + ay)
        elif t_cycle < 0.80:
            # Stage 3: Zoom Out at B
            s = _smoothstep((t_cycle - 0.50) / 0.30)
            zoom = z_hi - (z_hi - 1.0) * s
            ox = _clamp(bx - zoom * u_b, -(zoom - 1.0) * w, 0.0)
            oy = _clamp(by - zoom * v_b, -(zoom - 1.0) * h, 0.0)
            cx, cy = bx, by
            wheel_dir = -1
        else:
            # Stage 4: Move Cursor B -> A
            s = _smoothstep((t_cycle - 0.80) / 0.20)
            zoom = 1.0
            ox, oy = 0.0, 0.0
            cx = bx + (ax - bx) * s
            cy = by + (ay - by) * s
            wheel_dir = 0
            trail_from = QPointF(vp_rect.x() + bx, vp_rect.y() + by)

        # 左側滑鼠卡片
        left_card = QRectF(24.0, 22.0, 174.0, 296.0)
        draw_rounded_card(painter, left_card, "#111827", "#334155", radius=14.0, border_width=1.5)

        mouse_rect = QRectF(63.0, 86.0, 96.0, 152.0)
        draw_mouse_diagram(
            painter,
            mouse_rect,
            highlight="wheel",
            accent="#38bdf8",
            wheel_dir=wheel_dir,
        )

        # 上下動態放大縮小徽章 (+ / -)
        plus_rect = QRectF(95.0, 40.0, 32.0, 24.0)
        minus_rect = QRectF(95.0, 266.0, 32.0, 24.0)
        draw_rounded_card(
            painter,
            plus_rect,
            "#0284c7" if wheel_dir > 0 else "#1e293b",
            "#38bdf8" if wheel_dir > 0 else "#475569",
            radius=6.0,
        )
        draw_rounded_card(
            painter,
            minus_rect,
            "#0284c7" if wheel_dir < 0 else "#1e293b",
            "#38bdf8" if wheel_dir < 0 else "#475569",
            radius=6.0,
        )
        painter.setPen(QColor("#ffffff") if wheel_dir != 0 else QColor("#94a3b8"))
        painter.setFont(_make_font(15.0, bold=True))
        painter.drawText(plus_rect, Qt.AlignmentFlag.AlignCenter, "+")
        painter.drawText(minus_rect, Qt.AlignmentFlag.AlignCenter, "−")

        # 右側畫布卡片（無 Slider 與百分比，對稱填滿右側區域）
        right_card = QRectF(214.0, 22.0, 402.0, 296.0)
        draw_rounded_card(painter, right_card, "#0b0f19", "#334155", radius=14.0, border_width=1.5)

        draw_mini_landscape_image(
            painter,
            vp_rect,
            zoom=zoom,
            pan_offset=(ox, oy),
            focal_norm=(0.0, 0.0),
            theme="day",
        )

        anchor = QPointF(vp_rect.x() + cx, vp_rect.y() + cy)

        # 游標移動軌跡（Stage 2 / Stage 4）或縮放對焦環（Stage 1 / Stage 3）
        painter.save()
        if wheel_dir == 0 and trail_from is not None:
            if math.hypot(anchor.x() - trail_from.x(), anchor.y() - trail_from.y()) > 8.0:
                draw_arrow(painter, trail_from, anchor, "#94a3b8", width=2.0, head_size=6.5, dashed=True)
            painter.setPen(QPen(QColor("#e2e8f0"), 1.6))
            painter.drawLine(QPointF(anchor.x() - 6.0, anchor.y()), QPointF(anchor.x() + 6.0, anchor.y()))
            painter.drawLine(QPointF(anchor.x(), anchor.y() - 6.0), QPointF(anchor.x(), anchor.y() + 6.0))
        else:
            ring_r = 26.0 + (zoom - 1.0) * 24.0
            ring_color = "#fbbf24" if wheel_dir > 0 else "#38bdf8"
            painter.setPen(QPen(QColor(ring_color), 2.0, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(anchor, ring_r, ring_r)

            for dx, dy in ((-1.0, -1.0), (1.0, -1.0), (-1.0, 1.0), (1.0, 1.0)):
                inv = 0.7071
                p_start = QPointF(anchor.x() + dx * inv * (ring_r + 4.0), anchor.y() + dy * inv * (ring_r + 4.0))
                p_end = QPointF(anchor.x() + dx * inv * (ring_r + 18.0), anchor.y() + dy * inv * (ring_r + 18.0))
                if wheel_dir > 0:
                    draw_arrow(painter, p_start, p_end, "#fbbf24", width=2.0, head_size=6.5)
                else:
                    draw_arrow(painter, p_end, p_start, "#38bdf8", width=2.0, head_size=6.5)

            painter.setPen(QPen(QColor(ring_color), 2.0))
            painter.drawLine(QPointF(anchor.x() - 8.0, anchor.y()), QPointF(anchor.x() + 8.0, anchor.y()))
            painter.drawLine(QPointF(anchor.x(), anchor.y() - 8.0), QPointF(anchor.x(), anchor.y() + 8.0))
        painter.restore()

        draw_cursor_pointer(painter, anchor, scale=1.05)


# --- 第 3 頁：平移圖片（拖曳平移：右鍵拖曳 / Space + 左鍵） ---


class PanDragIllustrationWidget(HelpIllustrationWidget):
    """第 3 頁圖解：雙卡片對比「右鍵拖曳」與「Space + 左鍵拖曳」1:1 平移。"""

    def __init__(self, parent=None):
        super().__init__(parent, cycle_sec=3.6)

    def _draw_pan_card(
        self,
        painter: QPainter,
        card_rect: QRectF,
        title: str,
        *,
        is_space_mode: bool,
        phase: float,
    ) -> None:
        draw_rounded_card(painter, card_rect, "#111827", "#334155", radius=14.0, border_width=1.6)

        # 標題膠囊
        pill_rect = QRectF(card_rect.x() + 26.0, card_rect.y() + 14.0, card_rect.width() - 52.0, 28.0)
        draw_rounded_card(painter, pill_rect, "#1e293b", "#f59e0b", radius=14.0, border_width=1.4)
        painter.setPen(QColor("#fef3c7"))
        painter.setFont(_make_font(12.5, bold=True))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, title)

        # 操作組合區（上方）
        op_cy = card_rect.y() + 86.0
        if is_space_mode:
            key_rect = QRectF(card_rect.x() + 34.0, op_cy - 18.0, 88.0, 34.0)
            draw_keycap(painter, key_rect, "Space", pressed=True, accent="#4f46e5")
            painter.setPen(QColor("#94a3b8"))
            painter.setFont(_make_font(18.0, bold=True))
            painter.drawText(QRectF(key_rect.right() + 4.0, op_cy - 18.0, 24.0, 34.0), Qt.AlignmentFlag.AlignCenter, "+")
            mouse_rect = QRectF(key_rect.right() + 34.0, op_cy - 34.0, 50.0, 74.0)
            draw_mouse_diagram(painter, mouse_rect, highlight="left", accent="#f59e0b")
        else:
            mouse_rect = QRectF(card_rect.center().x() - 28.0, op_cy - 36.0, 56.0, 78.0)
            draw_mouse_diagram(painter, mouse_rect, highlight="right", accent="#f59e0b")

        # 下方畫布展示 1:1 拖曳平移
        vp_rect = QRectF(card_rect.x() + 18.0, card_rect.y() + 142.0, card_rect.width() - 36.0, 144.0)
        # 往返拖曳位移
        t_drag = 0.35 + 0.65 * (0.5 - 0.5 * math.cos(phase * 2.0 * math.pi))
        dx = -24.0 + 48.0 * t_drag
        dy = -12.0 + 24.0 * t_drag
        draw_mini_landscape_image(
            painter,
            vp_rect,
            zoom=1.55,
            pan_offset=(dx, dy),
            focal_norm=(0.5, 0.5),
            theme="sunset" if is_space_mode else "day",
        )

        p_start = QPointF(vp_rect.center().x() - 24.0, vp_rect.center().y() - 12.0)
        p_cur = QPointF(vp_rect.center().x() + dx, vp_rect.center().y() + dy)
        draw_arrow(painter, p_start, p_cur, "#fbbf24", width=2.2, head_size=7.5, dashed=True)
        draw_hand_cursor(painter, p_cur, closed=True, scale=1.05)

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        left_card = QRectF(18.0, 18.0, 294.0, 304.0)
        right_card = QRectF(328.0, 18.0, 294.0, 304.0)

        self._draw_pan_card(
            painter,
            left_card,
            t("help.page.pan_drag.card_right"),
            is_space_mode=False,
            phase=phase,
        )
        self._draw_pan_card(
            painter,
            right_card,
            t("help.page.pan_drag.card_space"),
            is_space_mode=True,
            phase=phase,
        )


# --- 第 4 頁：平移圖片（中鍵原點平移） ---


class PanOriginIllustrationWidget(HelpIllustrationWidget):
    """第 4 頁圖解：中鍵點擊啟動原點平移，依游標方向與離原點距離分級控速。"""

    _R_STOP = 22.0
    _R_SLOW = 72.0
    _R_FAST = 122.0
    _MAX_PAN = 66.0
    _ANGLE_RAD = math.radians(32.0)
    _UNIT_NE = (math.cos(_ANGLE_RAD), -math.sin(_ANGLE_RAD))
    _LUT_STEPS = 400
    _CYCLE_DISP_LUT: tuple[float, ...] = ()

    def __init__(self, parent=None):
        super().__init__(parent, cycle_sec=7.2)

    @classmethod
    def _cursor_signed_dist(cls, t_cycle: float) -> float:
        """對稱 12 段游標軌跡：>0 位於原點右上、<0 位於原點左下、|s|<=22 為靜止區。"""
        t_val = float(t_cycle) % 1.0
        if t_val < 0.50:
            sign = 1.0
            local = t_val
        else:
            sign = -1.0
            local = t_val - 0.50

        if local < 0.06:
            mag = 0.0
        elif local < 0.12:
            mag = 48.0 * _smoothstep((local - 0.06) / 0.06)
        elif local < 0.24:
            mag = 48.0
        elif local < 0.29:
            mag = 48.0 + (102.0 - 48.0) * _smoothstep((local - 0.24) / 0.05)
        elif local < 0.43:
            mag = 102.0
        else:
            mag = 102.0 * (1.0 - _smoothstep((local - 0.43) / 0.07))
        return sign * mag

    @classmethod
    def _speed_for_signed_dist(cls, s: float) -> float:
        mag = abs(s)
        if mag <= cls._R_STOP:
            return 0.0
        speed = 1.0 if mag <= cls._R_SLOW else 2.0
        return speed if s > 0.0 else -speed

    @classmethod
    def _ensure_disp_lut(cls) -> tuple[float, ...]:
        if cls._CYCLE_DISP_LUT:
            return cls._CYCLE_DISP_LUT

        n = cls._LUT_STEPS
        raw = [0.0] * (n + 1)
        acc = 0.0
        for i in range(n):
            t_mid = (i + 0.5) / n
            acc -= cls._speed_for_signed_dist(cls._cursor_signed_dist(t_mid))
            raw[i + 1] = acc

        min_val = min(raw)
        max_val = max(raw)
        span = max_val - min_val
        if span <= 1e-9:
            lut = tuple(0.0 for _ in raw)
        else:
            scale = (2.0 * cls._MAX_PAN) / span
            mid = 0.5 * (max_val + min_val)
            lut = tuple((val - mid) * scale for val in raw)
        cls._CYCLE_DISP_LUT = lut
        return lut

    @classmethod
    def sample_motion_at_cycle(cls, t_cycle: float) -> tuple[float, tuple[float, float]]:
        """回傳指定週期進度 [0, 1) 的游標有號距離 s 與影像 pan_offset (dx, dy)。"""
        t_val = float(t_cycle) % 1.0
        lut = cls._ensure_disp_lut()
        f_idx = t_val * cls._LUT_STEPS
        i0 = int(math.floor(f_idx))
        frac = f_idx - i0
        i1 = min(cls._LUT_STEPS, i0 + 1)
        disp = lut[i0] + (lut[i1] - lut[i0]) * frac
        s = cls._cursor_signed_dist(t_val)
        ux, uy = cls._UNIT_NE
        return s, (disp * ux, disp * uy)

    @classmethod
    def sample_motion(cls, phase: float) -> tuple[float, tuple[float, float]]:
        """以預設起始關鍵幀偏移回傳游標有號距離 s 與 pan_offset（phase=0.0 位於右上快速區）。"""
        return cls.sample_motion_at_cycle((float(phase) + 0.34) % 1.0)

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        # 左側縱向 3 步流程卡
        left_card = QRectF(18.0, 18.0, 188.0, 304.0)
        draw_rounded_card(painter, left_card, "#111827", "#334155", radius=14.0, border_width=1.5)

        # Step 1: 中鍵點擊
        s1_box = QRectF(30.0, 30.0, 164.0, 74.0)
        draw_rounded_card(painter, s1_box, "#1e293b", "#38bdf8", radius=10.0, border_width=1.4)
        draw_mouse_diagram(painter, QRectF(42.0, 39.0, 36.0, 56.0), highlight="middle", accent="#38bdf8")
        draw_step_circle(painter, QPointF(34.0, 34.0), "1", "#0284c7", radius=10.5)
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(12.0, bold=True))
        painter.drawText(QRectF(86.0, 36.0, 100.0, 62.0), Qt.AlignmentFlag.AlignCenter, t("help.page.pan_origin.step_click"))

        draw_arrow(painter, QPointF(112.0, 108.0), QPointF(112.0, 128.0), "#38bdf8", width=2.2, head_size=7.0)

        # Step 2: 移動游標
        s2_box = QRectF(30.0, 132.0, 164.0, 74.0)
        draw_rounded_card(painter, s2_box, "#1e293b", "#475569", radius=10.0, border_width=1.2)
        draw_step_circle(painter, QPointF(34.0, 136.0), "2", "#4f46e5", radius=10.5)
        draw_pan_origin_ring(painter, QPointF(60.0, 169.0), radius=15.0)
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(12.0, bold=True))
        painter.drawText(QRectF(86.0, 138.0, 100.0, 62.0), Qt.AlignmentFlag.AlignCenter, t("help.page.pan_origin.step_move"))

        draw_arrow(painter, QPointF(112.0, 210.0), QPointF(112.0, 230.0), "#38bdf8", width=2.2, head_size=7.0)

        # Step 3: 點擊 / Esc 結束
        s3_box = QRectF(30.0, 234.0, 164.0, 74.0)
        draw_rounded_card(painter, s3_box, "#1e293b", "#475569", radius=10.0, border_width=1.2)
        draw_step_circle(painter, QPointF(34.0, 238.0), "3", "#10b981", radius=10.5)
        draw_keycap(painter, QRectF(42.0, 256.0, 38.0, 28.0), "Esc", pressed=False)
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(12.0, bold=True))
        painter.drawText(QRectF(86.0, 240.0, 100.0, 62.0), Qt.AlignmentFlag.AlignCenter, t("help.page.pan_origin.step_exit"))

        # 右側速度分級雷達畫布
        right_card = QRectF(220.0, 18.0, 402.0, 304.0)
        draw_rounded_card(painter, right_card, "#0b0f19", "#334155", radius=14.0, border_width=1.5)

        vp_rect = QRectF(234.0, 32.0, 374.0, 276.0)
        s_dist, pan_shift = self.sample_motion(phase)

        draw_mini_landscape_image(
            painter,
            vp_rect,
            zoom=1.9,
            pan_offset=pan_shift,
            focal_norm=(0.5, 0.5),
            theme="day",
        )

        # 半透明暗層讓速度同心環更清晰
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(vp_rect, 8.0, 8.0)
        painter.setClipPath(clip)
        painter.fillRect(vp_rect, QColor(11, 15, 25, 115))

        origin = vp_rect.center()
        r_stop = self._R_STOP
        r_slow = self._R_SLOW
        r_fast = self._R_FAST
        mag = abs(s_dist)
        in_slow = r_stop < mag <= r_slow
        in_fast = mag > r_slow

        # 外圈（快速區）
        painter.setPen(
            QPen(QColor(251, 191, 36, 235 if in_fast else 160), 2.1 if in_fast else 1.5, Qt.PenStyle.DashLine)
        )
        painter.setBrush(QColor(245, 158, 11, 42 if in_fast else 20))
        painter.drawEllipse(origin, r_fast, r_fast)

        # 中圈（慢速區）
        painter.setPen(
            QPen(QColor(56, 189, 248, 240 if in_slow else 175), 2.1 if in_slow else 1.5, Qt.PenStyle.DashLine)
        )
        painter.setBrush(QColor(56, 189, 248, 46 if in_slow else 24))
        painter.drawEllipse(origin, r_slow, r_slow)

        # 速度標籤
        painter.setFont(_make_font(11.0, bold=True))
        painter.setPen(QColor("#7dd3fc"))
        painter.drawText(
            QRectF(origin.x() - 50.0, origin.y() + r_stop + 14.0, 100.0, 20.0),
            Qt.AlignmentFlag.AlignCenter,
            f"▸ {t('help.page.pan_origin.zone_slow')}",
        )
        painter.setPen(QColor("#fcd34d"))
        painter.drawText(
            QRectF(origin.x() - 60.0, origin.y() + r_slow + 14.0, 120.0, 20.0),
            Qt.AlignmentFlag.AlignCenter,
            f"▸▸ {t('help.page.pan_origin.zone_fast')}",
        )

        # 原點靜止環
        draw_pan_origin_ring(painter, origin, radius=r_stop)
        painter.setPen(QColor("#e2e8f0"))
        painter.setFont(_make_font(10.0, bold=True))
        painter.drawText(
            QRectF(origin.x() - 40.0, origin.y() - r_stop - 22.0, 80.0, 18.0),
            Qt.AlignmentFlag.AlignCenter,
            t("help.page.pan_origin.zone_stop"),
        )

        # 動態游標與方向向量
        ux, uy = self._UNIT_NE
        tip = QPointF(origin.x() + s_dist * ux, origin.y() + s_dist * uy)
        if mag <= r_stop:
            draw_cursor_pointer(painter, tip, color="#f8fafc", scale=1.05)
        else:
            vec_color = "#fbbf24" if in_fast else "#38bdf8"
            draw_arrow(painter, origin, tip, vec_color, width=2.8, head_size=9.0, dashed=True)
            draw_cursor_pointer(painter, tip, color=vec_color, scale=1.05)

        painter.restore()


# --- 第 5 頁：框選範圍 ---


@dataclass(frozen=True)
class _SelectBoxAnimState:
    stage: int
    box_norm: tuple[float, float, float, float] | None
    corner1_norm: tuple[float, float] | None
    cursor_norm: tuple[float, float]
    cursor_kind: str  # "arrow" | "crosshair" | "resize_h"
    is_marching: bool
    dash_offset: float
    drag_from_norm: tuple[float, float] | None
    click_pulse: float
    ctrl_a_pressed: bool


class SelectBoxIllustrationWidget(HelpIllustrationWidget):
    """第 5 頁圖解：預設全圖框選 → 點選兩角框選 → 拖曳邊線微調（含流動檢視）→ Ctrl+A 全選循環。"""

    _P1 = (0.20, 0.14)
    _P2 = (0.90, 0.86)
    _RESIZED_LEFT = 0.46
    _EDGE_Y = 0.50
    _DASH_PERIOD = float(sum(CROP_BORDER_DASH_PATTERN))
    _PHASE_OFFSET = 0.62

    def __init__(self, parent=None):
        super().__init__(parent, cycle_sec=7.6)

    @classmethod
    def sample_state_at_cycle(cls, t_cycle: float) -> _SelectBoxAnimState:
        """依正規化週期進度 [0, 1) 回傳框選範圍動畫狀態（純函式，便於單元測試）。"""
        t_val = float(t_cycle) % 1.0
        p1x, p1y = cls._P1
        p2x, p2y = cls._P2

        # Stage 0: 預設全圖框選（靜止態）
        if t_val < 0.14:
            if t_val < 0.06:
                cur = (0.50, 0.50)
            else:
                s = _smoothstep((t_val - 0.06) / 0.08)
                cur = (0.50 + (p1x - 0.50) * s, 0.50 + (p1y - 0.50) * s)
            return _SelectBoxAnimState(
                stage=0,
                box_norm=(0.0, 0.0, 1.0, 1.0),
                corner1_norm=None,
                cursor_norm=cur,
                cursor_kind="arrow",
                is_marching=False,
                dash_offset=0.0,
                drag_from_norm=None,
                click_pulse=0.0,
                ctrl_a_pressed=False,
            )

        # Stage 1: 點選兩角框選
        if t_val < 0.44:
            if t_val < 0.20:
                return _SelectBoxAnimState(
                    stage=1,
                    box_norm=None,
                    corner1_norm=cls._P1,
                    cursor_norm=cls._P1,
                    cursor_kind="crosshair",
                    is_marching=False,
                    dash_offset=0.0,
                    drag_from_norm=None,
                    click_pulse=(t_val - 0.14) / 0.06,
                    ctrl_a_pressed=False,
                )
            dash_off = (-(t_val - 0.20) * 18.0) % cls._DASH_PERIOD
            if t_val < 0.36:
                s = _smoothstep((t_val - 0.20) / 0.16)
                cur = (p1x + (p2x - p1x) * s, p1y + (p2y - p1y) * s)
                return _SelectBoxAnimState(
                    stage=1,
                    box_norm=(p1x, p1y, cur[0], cur[1]),
                    corner1_norm=cls._P1,
                    cursor_norm=cur,
                    cursor_kind="crosshair",
                    is_marching=True,
                    dash_offset=dash_off,
                    drag_from_norm=None,
                    click_pulse=0.0,
                    ctrl_a_pressed=False,
                )
            pulse = (t_val - 0.36) / 0.06 if t_val < 0.42 else 0.0
            return _SelectBoxAnimState(
                stage=1,
                box_norm=(p1x, p1y, p2x, p2y),
                corner1_norm=None,
                cursor_norm=cls._P2,
                cursor_kind="arrow",
                is_marching=True,
                dash_offset=dash_off,
                drag_from_norm=None,
                click_pulse=pulse,
                ctrl_a_pressed=False,
            )

        # Stage 2: 懸停邊線、拖曳微調與放開後延續流動檢視
        if t_val < 0.84:
            march_active = t_val < 0.82
            dash_t = min(t_val, 0.82)
            dash_off = (-(dash_t - 0.20) * 18.0) % cls._DASH_PERIOD
            if t_val < 0.52:
                s = _smoothstep((t_val - 0.44) / 0.08)
                cur = (p2x + (p1x - p2x) * s, p2y + (cls._EDGE_Y - p2y) * s)
                return _SelectBoxAnimState(
                    stage=2,
                    box_norm=(p1x, p1y, p2x, p2y),
                    corner1_norm=None,
                    cursor_norm=cur,
                    cursor_kind="resize_h" if t_val >= 0.49 else "arrow",
                    is_marching=True,
                    dash_offset=dash_off,
                    drag_from_norm=None,
                    click_pulse=0.0,
                    ctrl_a_pressed=False,
                )
            if t_val < 0.72:
                s = _smoothstep((t_val - 0.52) / 0.20)
                cur_left = p1x + (cls._RESIZED_LEFT - p1x) * s
                return _SelectBoxAnimState(
                    stage=2,
                    box_norm=(cur_left, p1y, p2x, p2y),
                    corner1_norm=None,
                    cursor_norm=(cur_left, cls._EDGE_Y),
                    cursor_kind="resize_h",
                    is_marching=True,
                    dash_offset=dash_off,
                    drag_from_norm=(p1x, cls._EDGE_Y),
                    click_pulse=0.0,
                    ctrl_a_pressed=False,
                )
            s = _smoothstep((t_val - 0.72) / 0.12)
            cur = (
                cls._RESIZED_LEFT + (0.30 - cls._RESIZED_LEFT) * s,
                cls._EDGE_Y + (0.72 - cls._EDGE_Y) * s,
            )
            return _SelectBoxAnimState(
                stage=2,
                box_norm=(cls._RESIZED_LEFT, p1y, p2x, p2y),
                corner1_norm=None,
                cursor_norm=cur,
                cursor_kind="arrow",
                is_marching=march_active,
                dash_offset=dash_off,
                drag_from_norm=None,
                click_pulse=0.0,
                ctrl_a_pressed=False,
            )

        # Stage 3: Ctrl+A 一鍵全選整張並回到靜止起點
        if t_val < 0.94:
            s_box = _smoothstep((t_val - 0.84) / 0.08)
            s_cur = _smoothstep((t_val - 0.84) / 0.10)
            return _SelectBoxAnimState(
                stage=3,
                box_norm=(
                    cls._RESIZED_LEFT * (1.0 - s_box),
                    p1y * (1.0 - s_box),
                    p2x + (1.0 - p2x) * s_box,
                    p2y + (1.0 - p2y) * s_box,
                ),
                corner1_norm=None,
                cursor_norm=(
                    0.30 + (0.50 - 0.30) * s_cur,
                    0.72 + (0.50 - 0.72) * s_cur,
                ),
                cursor_kind="arrow",
                is_marching=False,
                dash_offset=0.0,
                drag_from_norm=None,
                click_pulse=0.0,
                ctrl_a_pressed=True,
            )

        return _SelectBoxAnimState(
            stage=3,
            box_norm=(0.0, 0.0, 1.0, 1.0),
            corner1_norm=None,
            cursor_norm=(0.50, 0.50),
            cursor_kind="arrow",
            is_marching=False,
            dash_offset=0.0,
            drag_from_norm=None,
            click_pulse=0.0,
            ctrl_a_pressed=False,
        )

    @classmethod
    def sample_state(cls, phase: float) -> _SelectBoxAnimState:
        """以預設起始關鍵幀偏移回傳動畫狀態（phase=0.0 位於拖曳邊線微調中）。"""
        return cls.sample_state_at_cycle((float(phase) + cls._PHASE_OFFSET) % 1.0)

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        state = self.sample_state(phase)

        # 左側縱向 3 步流程卡
        left_card = QRectF(18.0, 18.0, 192.0, 304.0)
        draw_rounded_card(painter, left_card, "#111827", "#334155", radius=14.0, border_width=1.5)

        # Step 1: 點選兩角
        s1_active = (state.stage == 1)
        s1_box = QRectF(30.0, 30.0, 168.0, 74.0)
        draw_rounded_card(
            painter,
            s1_box,
            "#1e293b",
            "#818cf8" if s1_active else "#475569",
            radius=10.0,
            border_width=1.6 if s1_active else 1.2,
        )
        draw_mouse_diagram(painter, QRectF(42.0, 39.0, 36.0, 56.0), highlight="left", accent="#f59e0b")
        draw_step_circle(painter, QPointF(34.0, 34.0), "1", "#6366f1", radius=10.5)
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(12.0, bold=True))
        painter.drawText(
            QRectF(86.0, 36.0, 104.0, 62.0),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            t("help.page.select_box.step_corners"),
        )

        draw_arrow(painter, QPointF(114.0, 108.0), QPointF(114.0, 128.0), "#818cf8", width=2.2, head_size=7.0)

        # Step 2: 拖曳邊線
        s2_active = (state.stage == 2)
        s2_box = QRectF(30.0, 132.0, 168.0, 74.0)
        draw_rounded_card(
            painter,
            s2_box,
            "#1e293b",
            "#fbbf24" if s2_active else "#475569",
            radius=10.0,
            border_width=1.6 if s2_active else 1.2,
        )
        draw_step_circle(painter, QPointF(34.0, 136.0), "2", "#f59e0b", radius=10.5)
        # 迷你黃黑邊線角＋雙向調整游標示意
        mini_rect = QRectF(44.0, 154.0, 32.0, 32.0)
        draw_crop_marching_border(painter, mini_rect, width=3.0, dash_offset=state.dash_offset)
        draw_resize_h_cursor(painter, QPointF(44.0, 170.0), scale=0.95)
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(12.0, bold=True))
        painter.drawText(
            QRectF(86.0, 138.0, 104.0, 62.0),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            t("help.page.select_box.step_resize"),
        )

        draw_arrow(painter, QPointF(114.0, 210.0), QPointF(114.0, 230.0), "#34d399", width=2.2, head_size=7.0)

        # Step 3: Ctrl+A 全選整張
        s3_active = (state.stage == 3 or state.ctrl_a_pressed)
        s3_box = QRectF(30.0, 234.0, 168.0, 74.0)
        draw_rounded_card(
            painter,
            s3_box,
            "#1e293b",
            "#34d399" if s3_active else "#475569",
            radius=10.0,
            border_width=1.6 if s3_active else 1.2,
        )
        draw_step_circle(painter, QPointF(34.0, 238.0), "3", "#10b981", radius=10.5)
        draw_keycap(painter, QRectF(66.0, 245.0, 44.0, 24.0), "Ctrl", pressed=state.ctrl_a_pressed, accent="#10b981")
        painter.setPen(QColor("#94a3b8"))
        painter.setFont(_make_font(14.0, bold=True))
        painter.drawText(QRectF(112.0, 245.0, 14.0, 24.0), Qt.AlignmentFlag.AlignCenter, "+")
        draw_keycap(painter, QRectF(128.0, 245.0, 30.0, 24.0), "A", pressed=state.ctrl_a_pressed, accent="#10b981")
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(12.0, bold=True))
        painter.drawText(
            QRectF(42.0, 276.0, 144.0, 24.0),
            Qt.AlignmentFlag.AlignCenter,
            t("help.page.select_box.step_full"),
        )

        # 右側畫布區
        right_card = QRectF(224.0, 18.0, 398.0, 304.0)
        draw_rounded_card(painter, right_card, "#0b0f19", "#334155", radius=14.0, border_width=1.5)

        vp_rect = QRectF(238.0, 32.0, 370.0, 276.0)
        draw_mini_landscape_image(painter, vp_rect, zoom=1.0, pan_offset=(0.0, 0.0), theme="day")

        margin_x = vp_rect.width() * 0.08
        margin_y = vp_rect.height() * 0.10
        img_rect = QRectF(
            vp_rect.x() + margin_x,
            vp_rect.y() + margin_y,
            vp_rect.width() - margin_x * 2.0,
            vp_rect.height() - margin_y * 2.0,
        )

        def _to_canvas(pt: tuple[float, float]) -> QPointF:
            return QPointF(
                img_rect.x() + pt[0] * img_rect.width(),
                img_rect.y() + pt[1] * img_rect.height(),
            )

        if state.box_norm is not None:
            l_n, t_n, r_n, b_n = state.box_norm
            tl = _to_canvas((l_n, t_n))
            br = _to_canvas((r_n, b_n))
            box_rect = QRectF(tl, br).normalized()
            if box_rect.width() >= 2.0 and box_rect.height() >= 2.0:
                draw_crop_marching_border(
                    painter,
                    box_rect,
                    width=3.6,
                    dash_offset=state.dash_offset,
                )

        if state.corner1_norm is not None:
            c1 = _to_canvas(state.corner1_norm)
            painter.save()
            painter.setPen(QPen(QColor("#000000"), 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(c1.x() - 7.0, c1.y()), QPointF(c1.x() + 7.0, c1.y()))
            painter.drawLine(QPointF(c1.x(), c1.y() - 7.0), QPointF(c1.x(), c1.y() + 7.0))
            painter.setPen(QPen(QColor("#ffff00"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(c1.x() - 7.0, c1.y()), QPointF(c1.x() + 7.0, c1.y()))
            painter.drawLine(QPointF(c1.x(), c1.y() - 7.0), QPointF(c1.x(), c1.y() + 7.0))
            painter.restore()

        cursor_pt = _to_canvas(state.cursor_norm)
        if state.drag_from_norm is not None:
            drag_from_pt = _to_canvas(state.drag_from_norm)
            if math.hypot(cursor_pt.x() - drag_from_pt.x(), cursor_pt.y() - drag_from_pt.y()) > 8.0:
                draw_arrow(
                    painter,
                    drag_from_pt,
                    cursor_pt,
                    "#fbbf24",
                    width=2.2,
                    head_size=7.0,
                    dashed=True,
                )

        if state.click_pulse > 0.0:
            ring_r = 7.0 + 13.0 * state.click_pulse
            alpha = int(round(220 * (1.0 - state.click_pulse)))
            painter.save()
            painter.setPen(QPen(QColor(251, 191, 36, max(0, alpha)), 2.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(cursor_pt, ring_r, ring_r)
            painter.restore()

        if state.cursor_kind == "crosshair":
            draw_crosshair_cursor(painter, cursor_pt, scale=1.05)
        elif state.cursor_kind == "resize_h":
            draw_resize_h_cursor(painter, cursor_pt, scale=1.05)
        else:
            draw_cursor_pointer(painter, cursor_pt, scale=1.05)
