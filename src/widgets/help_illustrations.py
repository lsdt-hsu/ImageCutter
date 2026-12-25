from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence, Tuple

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

from src.constants import (
    CHECKERBOARD_COLOR_DARK,
    CHECKERBOARD_COLOR_LIGHT,
    CROP_BORDER_DASH_PATTERN,
    MASK_BASIC_PALETTE_20,
    PAN_ORIGIN_DEADZONE_RADIUS,
)
from src.cutters import create_default_cutter_registry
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


def draw_select_box_icon(
    painter: QPainter,
    center: QPointF,
    *,
    color: str | QColor = "#e2e8f0",
    scale: float = 1.0,
) -> None:
    """繪製與環形選單一致的虛線方框圖示。"""
    painter.save()
    painter.translate(center)
    painter.scale(scale, scale)
    pen = QPen(
        QColor(color),
        2.2,
        Qt.PenStyle.DashLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    pen.setDashPattern([3.5, 3.0])
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(QRectF(-10.0, -8.0, 20.0, 16.0))
    painter.restore()


def draw_undo_redo_icon(
    painter: QPainter,
    center: QPointF,
    *,
    is_redo: bool = False,
    color: str | QColor = "#e2e8f0",
    scale: float = 1.0,
) -> None:
    """繪製與環形選單一致的 Undo / Redo 彎曲箭頭圖示。"""
    painter.save()
    painter.translate(center)
    painter.scale(scale, scale)
    c = QColor(color)
    pen = QPen(c, 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    path = QPainterPath()
    if is_redo:
        path.moveTo(9.0, -4.0)
        path.lineTo(-2.0, -4.0)
        path.arcTo(QRectF(-8.5, -4.0, 12.0, 12.0), 90, 180)
        path.lineTo(5.5, 8.0)
        arrow = QPolygonF([QPointF(11.0, -4.0), QPointF(5.0, -8.7), QPointF(5.0, 0.7)])
    else:
        path.moveTo(-9.0, -4.0)
        path.lineTo(2.0, -4.0)
        path.arcTo(QRectF(-3.5, -4.0, 12.0, 12.0), 90, -180)
        path.lineTo(-5.5, 8.0)
        arrow = QPolygonF([QPointF(-11.0, -4.0), QPointF(-5.0, -8.7), QPointF(-5.0, 0.7)])

    painter.drawPath(path)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(c))
    painter.drawPolygon(arrow)
    painter.restore()


def draw_page_switch_icon(
    painter: QPainter,
    center: QPointF,
    *,
    color: str | QColor = "#e2e8f0",
    scale: float = 1.0,
) -> None:
    """繪製與環形選單一致的雙向換頁切換箭頭圖示。"""
    painter.save()
    painter.translate(center)
    painter.scale(scale, scale)
    c = QColor(color)
    pen = QPen(c, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    painter.drawLine(QPointF(-8.5, -3.0), QPointF(6.5, -3.0))
    painter.drawLine(QPointF(8.5, 3.5), QPointF(-6.5, 3.5))

    top_arrow = QPolygonF([QPointF(9.0, -3.0), QPointF(4.0, -6.5), QPointF(4.0, 0.5)])
    bot_arrow = QPolygonF([QPointF(-9.0, 3.5), QPointF(-4.0, 0.0), QPointF(-4.0, 7.0)])
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(c))
    painter.drawPolygon(top_arrow)
    painter.drawPolygon(bot_arrow)
    painter.restore()


def draw_ring_sector(
    painter: QPainter,
    cx: float,
    cy: float,
    r_in: float,
    r_out: float,
    start_deg: float,
    span_deg: float,
    fill: QColor,
    border: QColor,
    border_width: float = 1.5,
) -> None:
    """依標準數學角度（Y 向上）繪製環狀選單單一扇區。"""
    outer_rect = QRectF(cx - r_out, cy - r_out, r_out * 2.0, r_out * 2.0)
    inner_rect = QRectF(cx - r_in, cy - r_in, r_in * 2.0, r_in * 2.0)
    start_rad = math.radians(start_deg)
    end_rad = math.radians(start_deg + span_deg)

    path = QPainterPath()
    path.moveTo(cx + r_in * math.cos(start_rad), cy - r_in * math.sin(start_rad))
    path.lineTo(cx + r_out * math.cos(start_rad), cy - r_out * math.sin(start_rad))
    path.arcTo(outer_rect, start_deg, span_deg)
    path.lineTo(cx + r_in * math.cos(end_rad), cy - r_in * math.sin(end_rad))
    path.arcTo(inner_rect, start_deg + span_deg, -span_deg)
    path.closeSubpath()

    painter.save()
    painter.setBrush(QBrush(fill))
    painter.setPen(QPen(border, border_width))
    painter.drawPath(path)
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


# --- 環狀選單（框選範圍之前） ---


@dataclass(frozen=True)
class _RadialMenuAnimState:
    stage: int
    menu_scale: float
    hovered_target: str | None
    hovered_ring: str  # "none" | "inner" | "outer" | "center"
    cursor_offset: tuple[float, float]
    click_pulse: float


class RadialMenuIllustrationWidget(HelpIllustrationWidget):
    """環狀選單圖解：右鍵開啟 → 移動懸停內圈（框選／復原／重做）→ 外圈裁切工具 → 中心 × 關閉。"""

    _R_CENTER = 18.5
    _R_IN_OUT = 54.0
    _R_OUT_IN = 58.0
    _R_OUT_OUT = 98.0
    _INNER_TARGET = (0.0, -36.0)
    _OUTER_TARGET = (
        78.0 * math.cos(math.radians(22.5)),
        -78.0 * math.sin(math.radians(22.5)),
    )
    _PHASE_OFFSET = 0.64

    def __init__(self, parent=None):
        super().__init__(parent, cycle_sec=7.2)
        self._cutters = create_default_cutter_registry().all_cutters()

    @classmethod
    def sample_state_at_cycle(cls, t_cycle: float) -> _RadialMenuAnimState:
        """依正規化週期進度 [0, 1) 回傳環狀選單動畫狀態（純函式，便於單元測試）。"""
        t_val = float(t_cycle) % 1.0
        r_split = 0.5 * (cls._R_IN_OUT + cls._R_OUT_IN)
        ix, iy = cls._INNER_TARGET
        ox, oy = cls._OUTER_TARGET

        # Stage 0: 右鍵點擊開啟選單
        if t_val < 0.18:
            if t_val < 0.06:
                return _RadialMenuAnimState(
                    stage=0,
                    menu_scale=0.0,
                    hovered_target=None,
                    hovered_ring="none",
                    cursor_offset=(0.0, 0.0),
                    click_pulse=0.0,
                )
            if t_val < 0.15:
                s = _smoothstep((t_val - 0.06) / 0.09)
                pulse = (t_val - 0.06) / 0.06 if t_val < 0.12 else 0.0
                return _RadialMenuAnimState(
                    stage=0,
                    menu_scale=s,
                    hovered_target=None,
                    hovered_ring="none",
                    cursor_offset=(0.0, 0.0),
                    click_pulse=pulse,
                )
            return _RadialMenuAnimState(
                stage=0,
                menu_scale=1.0,
                hovered_target=None,
                hovered_ring="none",
                cursor_offset=(0.0, 0.0),
                click_pulse=0.0,
            )

        # Stage 1: 游標移至內圈（框選範圍）
        if t_val < 0.48:
            if t_val < 0.28:
                s = _smoothstep((t_val - 0.18) / 0.10)
                cur = (ix * s, iy * s)
                dist = math.hypot(cur[0], cur[1])
                hovered = "select_box" if dist > cls._R_CENTER else None
                ring = "inner" if hovered is not None else "none"
            else:
                cur = (ix, iy)
                hovered = "select_box"
                ring = "inner"
            return _RadialMenuAnimState(
                stage=1,
                menu_scale=1.0,
                hovered_target=hovered,
                hovered_ring=ring,
                cursor_offset=cur,
                click_pulse=0.0,
            )

        # Stage 2: 游標移至外圈（方塊裁切工具）
        if t_val < 0.78:
            if t_val < 0.58:
                s = _smoothstep((t_val - 0.48) / 0.10)
                cur = (ix + (ox - ix) * s, iy + (oy - iy) * s)
                dist = math.hypot(cur[0], cur[1])
                if dist > r_split:
                    hovered = "rect_cutter"
                    ring = "outer"
                else:
                    hovered = "select_box"
                    ring = "inner"
            else:
                cur = (ox, oy)
                hovered = "rect_cutter"
                ring = "outer"
            return _RadialMenuAnimState(
                stage=2,
                menu_scale=1.0,
                hovered_target=hovered,
                hovered_ring=ring,
                cursor_offset=cur,
                click_pulse=0.0,
            )

        # Stage 3: 游標移回中心 × 並關閉
        if t_val < 0.86:
            s = _smoothstep((t_val - 0.78) / 0.08)
            cur = (ox * (1.0 - s), oy * (1.0 - s))
            dist = math.hypot(cur[0], cur[1])
            if dist <= cls._R_CENTER:
                hovered = "center"
                ring = "center"
            elif dist > r_split:
                hovered = "rect_cutter"
                ring = "outer"
            else:
                hovered = "select_box"
                ring = "inner"
            return _RadialMenuAnimState(
                stage=3,
                menu_scale=1.0,
                hovered_target=hovered,
                hovered_ring=ring,
                cursor_offset=cur,
                click_pulse=0.0,
            )
        if t_val < 0.92:
            return _RadialMenuAnimState(
                stage=3,
                menu_scale=1.0,
                hovered_target="center",
                hovered_ring="center",
                cursor_offset=(0.0, 0.0),
                click_pulse=(t_val - 0.86) / 0.06,
            )
        if t_val < 0.98:
            s = _smoothstep((t_val - 0.92) / 0.06)
            return _RadialMenuAnimState(
                stage=3,
                menu_scale=1.0 - s,
                hovered_target=None,
                hovered_ring="none",
                cursor_offset=(0.0, 0.0),
                click_pulse=0.0,
            )
        return _RadialMenuAnimState(
            stage=3,
            menu_scale=0.0,
            hovered_target=None,
            hovered_ring="none",
            cursor_offset=(0.0, 0.0),
            click_pulse=0.0,
        )

    @classmethod
    def sample_state(cls, phase: float) -> _RadialMenuAnimState:
        """以預設起始關鍵幀偏移回傳動畫狀態（phase=0.0 落在外圈裁切工具高亮態）。"""
        return cls.sample_state_at_cycle((float(phase) + cls._PHASE_OFFSET) % 1.0)

    def _draw_mini_dual_ring_badge(self, painter: QPainter, center: QPointF) -> None:
        """於左側流程卡 Step 2 繪製迷你雙圈環形選單縮影。"""
        cx, cy = center.x(), center.y()
        for idx in range(8):
            start_deg = (157.5 - idx * 45.0 - 22.5) % 360.0
            fill = QColor("#d97706") if idx == 3 else QColor("#334155")
            draw_ring_sector(painter, cx, cy, 13.5, 21.0, start_deg, 45.0, fill, QColor("#0f172a"), 1.0)
        for idx in range(3):
            start_deg = 30.0 + idx * 120.0
            fill = QColor("#4f46e5") if idx == 0 else QColor("#1e293b")
            draw_ring_sector(painter, cx, cy, 5.5, 12.5, start_deg, 120.0, fill, QColor("#0f172a"), 1.0)
        painter.save()
        painter.setBrush(QColor("#0f172a"))
        painter.setPen(QPen(QColor("#94a3b8"), 1.0))
        painter.drawEllipse(center, 5.0, 5.0)
        painter.restore()

    def _draw_radial_menu_overlay(
        self,
        painter: QPainter,
        center: QPointF,
        state: _RadialMenuAnimState,
    ) -> None:
        """於畫布中繪製忠實還原 RadialMenuWidget 的雙圈環形選單。"""
        painter.save()
        painter.translate(center)
        painter.scale(state.menu_scale, state.menu_scale)

        r_center = self._R_CENTER
        r_in_out = self._R_IN_OUT
        r_out_in = self._R_OUT_IN
        r_out_out = self._R_OUT_OUT

        # 外層陰影圈
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 95))
        painter.drawEllipse(QPointF(0.0, 2.0), r_out_out + 4.0, r_out_out + 4.0)

        # 內外圈間隙環
        gap_path = QPainterPath()
        gap_path.addEllipse(QPointF(0.0, 0.0), r_out_in + 0.5, r_out_in + 0.5)
        gap_hole = QPainterPath()
        gap_hole.addEllipse(QPointF(0.0, 0.0), r_in_out - 0.5, r_in_out - 0.5)
        painter.setBrush(QColor(15, 23, 42, 220))
        painter.drawPath(gap_path.subtracted(gap_hole))

        # 外圈 8 格（7 個裁切器 + 第 8 格換頁鍵）
        span_outer = 45.0
        for idx in range(8):
            mid_deg = (157.5 - idx * span_outer) % 360.0
            start_deg = (mid_deg - span_outer * 0.5) % 360.0
            mid_rad = math.radians(mid_deg)
            icon_r = 0.5 * (r_out_in + r_out_out)
            ix = icon_r * math.cos(mid_rad)
            iy = -icon_r * math.sin(mid_rad)

            if idx < 7 and idx < len(self._cutters):
                cutter = self._cutters[idx]
                is_hovered = state.hovered_target == cutter.cutter_id
                fill = QColor(cutter.menu_accent_hex) if is_hovered else QColor(30, 41, 59, 238)
                if is_hovered:
                    fill.setAlpha(245)
                border = QColor(226, 232, 240, 220) if is_hovered else QColor(71, 85, 105, 220)
                icon_color = QColor("#ffffff") if is_hovered else QColor("#e2e8f0")
                draw_ring_sector(painter, 0.0, 0.0, r_out_in, r_out_out, start_deg, span_outer, fill, border, 1.5)
                painter.save()
                painter.translate(ix, iy)
                painter.scale(0.88, 0.88)
                cutter.draw_menu_icon(painter, 0.0, 0.0, icon_color)
                painter.restore()
            else:
                fill = QColor(15, 23, 42, 230)
                border = QColor(51, 65, 85, 200)
                icon_color = QColor(100, 116, 139, 190)
                draw_ring_sector(painter, 0.0, 0.0, r_out_in, r_out_out, start_deg, span_outer, fill, border, 1.5)
                draw_page_switch_icon(painter, QPointF(ix, iy), color=icon_color, scale=0.82)

        # 內圈 3 鍵（正上框選、左下復原、右下重做）
        inner_specs = [
            ("select_box", 90.0, 30.0, 120.0),
            ("undo", 210.0, 150.0, 120.0),
            ("redo", 330.0, 270.0, 120.0),
        ]
        for sid, mid_deg, start_deg, span_deg in inner_specs:
            is_hovered = state.hovered_target == sid
            fill = QColor("#4f46e5") if is_hovered else QColor(30, 41, 59, 238)
            if is_hovered:
                fill.setAlpha(245)
            border = QColor(226, 232, 240, 220) if is_hovered else QColor(71, 85, 105, 220)
            icon_color = QColor("#ffffff") if is_hovered else QColor("#e2e8f0")
            draw_ring_sector(painter, 0.0, 0.0, r_center, r_in_out, start_deg, span_deg, fill, border, 1.5)

            mid_rad = math.radians(mid_deg)
            icon_r = 0.5 * (r_center + r_in_out)
            pos = QPointF(icon_r * math.cos(mid_rad), -icon_r * math.sin(mid_rad))
            if sid == "select_box":
                draw_select_box_icon(painter, pos, color=icon_color, scale=0.88)
            elif sid == "undo":
                draw_undo_redo_icon(painter, pos, is_redo=False, color=icon_color, scale=0.88)
            else:
                draw_undo_redo_icon(painter, pos, is_redo=True, color=icon_color, scale=0.88)

        # 中心取消圓與 × 符號
        center_hover = state.hovered_target == "center"
        painter.setBrush(QColor(51, 65, 85, 245) if center_hover else QColor(15, 23, 42, 245))
        painter.setPen(QPen(QColor(148, 163, 184, 220) if center_hover else QColor(71, 85, 105, 220), 1.5))
        painter.drawEllipse(QPointF(0.0, 0.0), r_center - 1.0, r_center - 1.0)

        x_pen = QPen(
            QColor(248, 250, 252) if center_hover else QColor(148, 163, 184),
            2.0,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
        )
        painter.setPen(x_pen)
        d = 5.0
        painter.drawLine(QPointF(-d, -d), QPointF(d, d))
        painter.drawLine(QPointF(d, -d), QPointF(-d, d))
        painter.restore()

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        state = self.sample_state(phase)

        # 左側縱向 3 步流程卡
        left_card = QRectF(18.0, 18.0, 192.0, 304.0)
        draw_rounded_card(painter, left_card, "#111827", "#334155", radius=14.0, border_width=1.5)

        # Step 1: 右鍵開啟
        s1_active = state.stage == 0
        s1_box = QRectF(30.0, 30.0, 168.0, 74.0)
        draw_rounded_card(
            painter,
            s1_box,
            "#1e293b",
            "#fbbf24" if s1_active else "#475569",
            radius=10.0,
            border_width=1.6 if s1_active else 1.2,
        )
        draw_mouse_diagram(painter, QRectF(42.0, 39.0, 36.0, 56.0), highlight="right", accent="#f59e0b")
        draw_step_circle(painter, QPointF(34.0, 34.0), "1", "#f59e0b", radius=10.5)
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(12.0, bold=True))
        painter.drawText(
            QRectF(86.0, 36.0, 104.0, 62.0),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            t("help.page.radial_menu.step_open"),
        )

        draw_arrow(painter, QPointF(114.0, 108.0), QPointF(114.0, 128.0), "#818cf8", width=2.2, head_size=7.0)

        # Step 2: 點選內／外圈工具
        s2_active = state.stage in (1, 2)
        s2_border = "#818cf8" if state.stage == 1 else ("#fbbf24" if state.stage == 2 else "#475569")
        s2_box = QRectF(30.0, 132.0, 168.0, 74.0)
        draw_rounded_card(
            painter,
            s2_box,
            "#1e293b",
            s2_border,
            radius=10.0,
            border_width=1.6 if s2_active else 1.2,
        )
        self._draw_mini_dual_ring_badge(painter, QPointF(60.0, 169.0))
        draw_step_circle(painter, QPointF(34.0, 136.0), "2", "#6366f1", radius=10.5)
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(12.0, bold=True))
        painter.drawText(
            QRectF(86.0, 138.0, 104.0, 62.0),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            t("help.page.radial_menu.step_pick"),
        )

        draw_arrow(painter, QPointF(114.0, 210.0), QPointF(114.0, 230.0), "#34d399", width=2.2, head_size=7.0)

        # Step 3: 中心 × / Esc 關閉
        s3_active = state.stage == 3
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
        draw_keycap(
            painter,
            QRectF(42.0, 256.0, 38.0, 28.0),
            "Esc",
            pressed=(s3_active and state.click_pulse > 0.0),
            accent="#10b981",
        )
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(12.0, bold=True))
        painter.drawText(
            QRectF(86.0, 240.0, 104.0, 62.0),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            t("help.page.radial_menu.step_close"),
        )

        # 右側畫布區
        right_card = QRectF(224.0, 18.0, 398.0, 304.0)
        draw_rounded_card(painter, right_card, "#0b0f19", "#334155", radius=14.0, border_width=1.5)

        vp_rect = QRectF(238.0, 32.0, 370.0, 276.0)
        draw_mini_landscape_image(painter, vp_rect, zoom=1.0, pan_offset=(0.0, 0.0), theme="day")

        # 選單展開時微暗底圖以提高對比
        if state.menu_scale > 0.01:
            painter.save()
            clip = QPainterPath()
            clip.addRoundedRect(vp_rect, 8.0, 8.0)
            painter.setClipPath(clip)
            painter.fillRect(vp_rect, QColor(11, 15, 25, int(round(115 * state.menu_scale))))
            painter.restore()

        # 頂部即時說明膠囊
        pill_rect = QRectF(vp_rect.x() + 18.0, vp_rect.y() + 8.0, vp_rect.width() - 36.0, 26.0)
        if state.hovered_ring == "inner":
            pill_border, pill_text = "#818cf8", t("help.page.radial_menu.ring_inner")
        elif state.hovered_ring == "outer":
            pill_border, pill_text = "#fbbf24", t("help.page.radial_menu.ring_outer")
        elif state.hovered_ring == "center":
            pill_border, pill_text = "#34d399", t("help.page.radial_menu.ring_center")
        else:
            pill_border, pill_text = "#f59e0b", t("help.page.radial_menu.step_open")

        draw_rounded_card(painter, pill_rect, QColor(15, 23, 42, 232), pill_border, radius=13.0, border_width=1.4)
        painter.setPen(QColor("#f8fafc"))
        painter.setFont(_make_font(11.5, bold=True))
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, pill_text)

        # 中央雙圈環形選單
        menu_center = QPointF(vp_rect.center().x(), vp_rect.center().y() + 14.0)
        if state.menu_scale > 0.01:
            self._draw_radial_menu_overlay(painter, menu_center, state)

        cursor_pt = QPointF(
            menu_center.x() + state.cursor_offset[0],
            menu_center.y() + state.cursor_offset[1],
        )
        if state.click_pulse > 0.0:
            ring_r = 7.0 + 14.0 * state.click_pulse
            alpha = int(round(220 * (1.0 - state.click_pulse)))
            painter.save()
            painter.setPen(QPen(QColor(251, 191, 36, max(0, alpha)), 2.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(cursor_pt, ring_r, ring_r)
            painter.restore()

        draw_cursor_pointer(painter, cursor_pt, scale=1.05)


# --- Undo / Redo（框選範圍之後） ---


@dataclass(frozen=True)
class _UndoRedoAnimState:
    stage: int
    mask1_alpha: float
    mask2_alpha: float
    timeline_pos: float  # 0.0..2.0
    active_action: str   # "none" | "undo" | "redo"
    key_pressed: bool


class UndoRedoIllustrationWidget(HelpIllustrationWidget):
    """Undo / Redo 圖解：雙遮罩 → 連續兩次復原（Ctrl+Z）→ 連續兩次重做（Ctrl+Y / Ctrl+Shift+Z）。"""

    _PHASE_OFFSET = 0.21

    def __init__(self, parent=None):
        super().__init__(parent, cycle_sec=7.6)

    @classmethod
    def sample_state_at_cycle(cls, t_cycle: float) -> _UndoRedoAnimState:
        """依正規化週期進度 [0, 1) 回傳 Undo / Redo 動畫狀態（純函式，便於單元測試）。"""
        t_val = float(t_cycle) % 1.0

        # Stage 0: 已有 2 筆裁切遮罩
        if t_val < 0.14:
            return _UndoRedoAnimState(
                stage=0,
                mask1_alpha=1.0,
                mask2_alpha=1.0,
                timeline_pos=2.0,
                active_action="none",
                key_pressed=False,
            )

        # Stage 1: 第 1 次 Undo（2 -> 1）
        if t_val < 0.36:
            if t_val < 0.28:
                s = _smoothstep((t_val - 0.14) / 0.14)
                return _UndoRedoAnimState(
                    stage=1,
                    mask1_alpha=1.0,
                    mask2_alpha=1.0 - s,
                    timeline_pos=2.0 - s,
                    active_action="undo",
                    key_pressed=(t_val < 0.25),
                )
            return _UndoRedoAnimState(
                stage=1,
                mask1_alpha=1.0,
                mask2_alpha=0.0,
                timeline_pos=1.0,
                active_action="none",
                key_pressed=False,
            )

        # Stage 2: 第 2 次 Undo（1 -> 0）
        if t_val < 0.58:
            if t_val < 0.50:
                s = _smoothstep((t_val - 0.36) / 0.14)
                return _UndoRedoAnimState(
                    stage=2,
                    mask1_alpha=1.0 - s,
                    mask2_alpha=0.0,
                    timeline_pos=1.0 - s,
                    active_action="undo",
                    key_pressed=(t_val < 0.47),
                )
            return _UndoRedoAnimState(
                stage=2,
                mask1_alpha=0.0,
                mask2_alpha=0.0,
                timeline_pos=0.0,
                active_action="none",
                key_pressed=False,
            )

        # Stage 3: 第 1 次 Redo（0 -> 1）
        if t_val < 0.79:
            if t_val < 0.72:
                s = _smoothstep((t_val - 0.58) / 0.14)
                return _UndoRedoAnimState(
                    stage=3,
                    mask1_alpha=s,
                    mask2_alpha=0.0,
                    timeline_pos=s,
                    active_action="redo",
                    key_pressed=(t_val < 0.69),
                )
            return _UndoRedoAnimState(
                stage=3,
                mask1_alpha=1.0,
                mask2_alpha=0.0,
                timeline_pos=1.0,
                active_action="none",
                key_pressed=False,
            )

        # Stage 4: 第 2 次 Redo（1 -> 2）並於末段平順回到起始狀態
        if t_val < 0.93:
            s = _smoothstep((t_val - 0.79) / 0.14)
            return _UndoRedoAnimState(
                stage=4,
                mask1_alpha=1.0,
                mask2_alpha=s,
                timeline_pos=1.0 + s,
                active_action="redo",
                key_pressed=(t_val < 0.90),
            )
        return _UndoRedoAnimState(
            stage=4,
            mask1_alpha=1.0,
            mask2_alpha=1.0,
            timeline_pos=2.0,
            active_action="none",
            key_pressed=False,
        )

    @classmethod
    def sample_state(cls, phase: float) -> _UndoRedoAnimState:
        """以預設起始關鍵幀偏移回傳動畫狀態（phase=0.0 位於第 1 次復原中）。"""
        return cls.sample_state_at_cycle((float(phase) + cls._PHASE_OFFSET) % 1.0)

    def _draw_cutout_mask(
        self,
        painter: QPainter,
        img_rect: QRectF,
        mask_path: QPainterPath,
        *,
        alpha: float,
        badge_text: str,
        badge_center: QPointF,
        active_action: str,
    ) -> None:
        """在迷你畫布上繪製透明棋盤格裁切遮罩，清楚表達該區域已被裁除。"""
        if alpha <= 0.01:
            return

        painter.save()
        painter.setOpacity(max(0.0, min(1.0, alpha)))

        img_clip = QPainterPath()
        img_clip.addRoundedRect(img_rect, 4.0, 4.0)
        painter.setClipPath(img_clip)
        painter.setClipPath(mask_path, Qt.ClipOperation.IntersectClip)

        painter.fillRect(img_rect, QColor(CHECKERBOARD_COLOR_LIGHT))
        tile = 6.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(CHECKERBOARD_COLOR_DARK))
        cols = int(math.ceil(img_rect.width() / tile)) + 1
        rows = int(math.ceil(img_rect.height() / tile)) + 1
        for r in range(rows):
            for c in range(cols):
                if (r + c) % 2 == 0:
                    painter.drawRect(
                        QRectF(
                            img_rect.x() + c * tile,
                            img_rect.y() + r * tile,
                            tile,
                            tile,
                        )
                    )
        painter.restore()

        painter.save()
        painter.setOpacity(max(0.0, min(1.0, alpha)))
        painter.setClipPath(img_clip)
        edge_color = "#38bdf8" if active_action == "undo" else ("#34d399" if active_action == "redo" else "#e2e8f0")
        painter.setPen(QPen(QColor(edge_color), 1.8, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(mask_path)

        badge_bg = "#0284c7" if active_action == "undo" else ("#10b981" if active_action == "redo" else "#4f46e5")
        draw_step_circle(painter, badge_center, badge_text, badge_bg, radius=9.5)
        painter.restore()

    def _draw_mini_inner_ring(self, painter: QPainter, center: QPointF, active_action: str) -> None:
        """繪製環形選單內圈縮影（凸顯復原／重做扇區可直接連續點擊）。"""
        cx, cy = center.x(), center.y()
        specs = [
            ("select_box", 90.0, 30.0, 120.0, "#1e293b", "#64748b"),
            (
                "undo",
                210.0,
                150.0,
                120.0,
                "#0284c7" if active_action == "undo" else "#1e293b",
                "#ffffff" if active_action == "undo" else "#cbd5e1",
            ),
            (
                "redo",
                330.0,
                270.0,
                120.0,
                "#10b981" if active_action == "redo" else "#1e293b",
                "#ffffff" if active_action == "redo" else "#cbd5e1",
            ),
        ]
        for sid, mid_deg, start_deg, span_deg, fill_hex, icon_hex in specs:
            is_hi = sid == active_action
            border = QColor("#e2e8f0") if is_hi else QColor("#475569")
            draw_ring_sector(painter, cx, cy, 9.5, 29.0, start_deg, span_deg, QColor(fill_hex), border, 1.2)
            mid_rad = math.radians(mid_deg)
            pos = QPointF(cx + 19.2 * math.cos(mid_rad), cy - 19.2 * math.sin(mid_rad))
            if sid == "select_box":
                draw_select_box_icon(painter, pos, color=icon_hex, scale=0.52)
            elif sid == "undo":
                draw_undo_redo_icon(painter, pos, is_redo=False, color=icon_hex, scale=0.56)
            else:
                draw_undo_redo_icon(painter, pos, is_redo=True, color=icon_hex, scale=0.56)

        painter.save()
        painter.setBrush(QColor("#0f172a"))
        painter.setPen(QPen(QColor("#64748b"), 1.1))
        painter.drawEllipse(center, 9.0, 9.0)
        painter.setPen(QPen(QColor("#94a3b8"), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(cx - 2.8, cy - 2.8), QPointF(cx + 2.8, cy + 2.8))
        painter.drawLine(QPointF(cx + 2.8, cy - 2.8), QPointF(cx - 2.8, cy + 2.8))
        painter.restore()

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        state = self.sample_state(phase)

        # 左側控制卡（Undo / Redo 快捷鍵 + 環形選單內圈連續點擊）
        left_card = QRectF(18.0, 18.0, 198.0, 304.0)
        draw_rounded_card(painter, left_card, "#111827", "#334155", radius=14.0, border_width=1.5)

        # Box 1: Undo
        undo_active = state.active_action == "undo"
        b1_box = QRectF(30.0, 30.0, 174.0, 84.0)
        draw_rounded_card(
            painter,
            b1_box,
            "#1e293b",
            "#38bdf8" if undo_active else "#475569",
            radius=10.0,
            border_width=1.7 if undo_active else 1.2,
        )
        draw_undo_redo_icon(
            painter,
            QPointF(54.0, 52.0),
            is_redo=False,
            color="#38bdf8" if undo_active else "#e2e8f0",
            scale=0.95,
        )
        painter.setPen(QColor("#f8fafc"))
        painter.setFont(_make_font(12.5, bold=True))
        painter.drawText(QRectF(72.0, 38.0, 122.0, 26.0), Qt.AlignmentFlag.AlignCenter, t("help.page.undo_redo.undo_label"))

        draw_keycap(
            painter,
            QRectF(62.0, 74.0, 46.0, 26.0),
            "Ctrl",
            pressed=(undo_active and state.key_pressed),
            accent="#0284c7",
        )
        painter.setPen(QColor("#94a3b8"))
        painter.setFont(_make_font(14.0, bold=True))
        painter.drawText(QRectF(110.0, 74.0, 14.0, 26.0), Qt.AlignmentFlag.AlignCenter, "+")
        draw_keycap(
            painter,
            QRectF(126.0, 74.0, 30.0, 26.0),
            "Z",
            pressed=(undo_active and state.key_pressed),
            accent="#0284c7",
        )

        # Box 2: Redo
        redo_active = state.active_action == "redo"
        b2_box = QRectF(30.0, 126.0, 174.0, 84.0)
        draw_rounded_card(
            painter,
            b2_box,
            "#1e293b",
            "#34d399" if redo_active else "#475569",
            radius=10.0,
            border_width=1.7 if redo_active else 1.2,
        )
        draw_undo_redo_icon(
            painter,
            QPointF(54.0, 148.0),
            is_redo=True,
            color="#34d399" if redo_active else "#e2e8f0",
            scale=0.95,
        )
        painter.setPen(QColor("#f8fafc"))
        painter.setFont(_make_font(12.5, bold=True))
        painter.drawText(QRectF(72.0, 134.0, 122.0, 26.0), Qt.AlignmentFlag.AlignCenter, t("help.page.undo_redo.redo_label"))

        draw_keycap(
            painter,
            QRectF(62.0, 170.0, 46.0, 26.0),
            "Ctrl",
            pressed=(redo_active and state.key_pressed),
            accent="#10b981",
        )
        painter.setPen(QColor("#94a3b8"))
        painter.setFont(_make_font(14.0, bold=True))
        painter.drawText(QRectF(110.0, 170.0, 14.0, 26.0), Qt.AlignmentFlag.AlignCenter, "+")
        draw_keycap(
            painter,
            QRectF(126.0, 170.0, 30.0, 26.0),
            "Y",
            pressed=(redo_active and state.key_pressed),
            accent="#10b981",
        )

        # Box 3: 選單內圈連續點擊
        b3_box = QRectF(30.0, 222.0, 174.0, 88.0)
        draw_rounded_card(
            painter,
            b3_box,
            "#1e293b",
            "#6366f1" if state.active_action != "none" else "#475569",
            radius=10.0,
            border_width=1.5 if state.active_action != "none" else 1.2,
        )
        self._draw_mini_inner_ring(painter, QPointF(66.0, 266.0), state.active_action)
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(11.5, bold=True))
        painter.drawText(
            QRectF(100.0, 230.0, 96.0, 72.0),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            t("help.page.undo_redo.menu_stay"),
        )

        # 右側畫布與歷史步驟條
        right_card = QRectF(230.0, 18.0, 392.0, 304.0)
        draw_rounded_card(painter, right_card, "#0b0f19", "#334155", radius=14.0, border_width=1.5)

        vp_rect = QRectF(244.0, 30.0, 364.0, 206.0)
        draw_mini_landscape_image(painter, vp_rect, zoom=1.0, pan_offset=(0.0, 0.0), theme="day")

        margin_x = vp_rect.width() * 0.08
        margin_y = vp_rect.height() * 0.10
        img_rect = QRectF(
            vp_rect.x() + margin_x,
            vp_rect.y() + margin_y,
            vp_rect.width() - margin_x * 2.0,
            vp_rect.height() - margin_y * 2.0,
        )

        # 遮罩 1：左上斜切區域
        m1_path = QPainterPath()
        m1_path.moveTo(img_rect.x(), img_rect.y())
        m1_path.lineTo(img_rect.x() + img_rect.width() * 0.42, img_rect.y())
        m1_path.lineTo(img_rect.x(), img_rect.y() + img_rect.height() * 0.56)
        m1_path.closeSubpath()
        self._draw_cutout_mask(
            painter,
            img_rect,
            m1_path,
            alpha=state.mask1_alpha,
            badge_text="1",
            badge_center=QPointF(img_rect.x() + img_rect.width() * 0.14, img_rect.y() + img_rect.height() * 0.21),
            active_action=state.active_action if state.stage in (2, 3) else "none",
        )

        # 遮罩 2：右下矩形區域
        m2_rect = QRectF(
            img_rect.x() + img_rect.width() * 0.64,
            img_rect.y() + img_rect.height() * 0.44,
            img_rect.width() * 0.36,
            img_rect.height() * 0.56,
        )
        m2_path = QPainterPath()
        m2_path.addRect(m2_rect)
        self._draw_cutout_mask(
            painter,
            img_rect,
            m2_path,
            alpha=state.mask2_alpha,
            badge_text="2",
            badge_center=m2_rect.center(),
            active_action=state.active_action if state.stage in (1, 4) else "none",
        )

        # 底部歷史堆疊軌道（0 -> 1 -> 2）
        rail_card = QRectF(244.0, 246.0, 364.0, 64.0)
        draw_rounded_card(painter, rail_card, "#111827", "#334155", radius=10.0, border_width=1.4)

        node_xs = (298.0, 426.0, 554.0)
        rail_y = 269.0
        cur_x = node_xs[0] + state.timeline_pos * (node_xs[1] - node_xs[0])

        # 背景虛線軌道（代表可 Redo 堆疊）
        painter.save()
        painter.setPen(QPen(QColor("#475569"), 3.2, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(node_xs[0], rail_y), QPointF(node_xs[2], rail_y))

        # 已套用實線軌道
        if cur_x > node_xs[0] + 1.0:
            painter.setPen(QPen(QColor("#6366f1"), 3.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(node_xs[0], rail_y), QPointF(cur_x, rail_y))
        painter.restore()

        # 移動方向指示箭頭
        if state.active_action == "undo":
            seg_mid = 0.5 * (node_xs[1] + node_xs[2]) if state.stage == 1 else 0.5 * (node_xs[0] + node_xs[1])
            draw_arrow(painter, QPointF(seg_mid + 20.0, rail_y - 12.0), QPointF(seg_mid - 20.0, rail_y - 12.0), "#38bdf8", width=2.2, head_size=6.5)
        elif state.active_action == "redo":
            seg_mid = 0.5 * (node_xs[0] + node_xs[1]) if state.stage == 3 else 0.5 * (node_xs[1] + node_xs[2])
            draw_arrow(painter, QPointF(seg_mid - 20.0, rail_y - 12.0), QPointF(seg_mid + 20.0, rail_y - 12.0), "#34d399", width=2.2, head_size=6.5)

        node_labels = (
            t("help.page.undo_redo.step_orig"),
            t("help.page.undo_redo.step_cut1"),
            t("help.page.undo_redo.step_cut2"),
        )
        for idx, (nx, label) in enumerate(zip(node_xs, node_labels)):
            applied = state.timeline_pos >= idx - 0.05
            bg = "#4f46e5" if applied else "#1e293b"
            border = "#a5b4fc" if applied else "#475569"
            painter.save()
            painter.setBrush(QColor(bg))
            painter.setPen(QPen(QColor(border), 1.6))
            painter.drawEllipse(QPointF(nx, rail_y), 10.0, 10.0)
            painter.setPen(QColor("#ffffff") if applied else QColor("#64748b"))
            painter.setFont(_make_font(10.5, bold=True))
            painter.drawText(QRectF(nx - 10.0, rail_y - 10.0, 20.0, 20.0), Qt.AlignmentFlag.AlignCenter, str(idx))
            painter.setPen(QColor("#e2e8f0") if applied else QColor("#64748b"))
            painter.setFont(_make_font(10.5, bold=True))
            painter.drawText(QRectF(nx - 44.0, 285.0, 88.0, 20.0), Qt.AlignmentFlag.AlignCenter, label)
            painter.restore()

        # 當前歷史指標光環
        ind_color = "#38bdf8" if state.active_action == "undo" else ("#34d399" if state.active_action == "redo" else "#fbbf24")
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(ind_color), 2.4))
        painter.drawEllipse(QPointF(cur_x, rail_y), 13.5, 13.5)
        painter.restore()


# --- 裁切器總覽說明頁（每頁 2–3 個裁切器） ---


@dataclass(frozen=True)
class CutterGuideItem:
    """定義單張裁切器介紹卡片的識別碼與 i18n 鍵值。"""

    cutter_id: str
    desc_key: str
    flow_key: str


class CutterOverviewIllustrationWidget(HelpIllustrationWidget):
    """裁切器總覽圖解：以卡片呈現 2–3 個裁切器之真實圖示、功能簡述、操作順序與裁切預覽。"""

    def __init__(self, items: tuple[CutterGuideItem, ...] | list[CutterGuideItem], parent=None):
        super().__init__(parent, cycle_sec=max(3.6, 2.0 * len(items)))
        self._items = tuple(items)
        registry = create_default_cutter_registry()
        self._cutters = {item.cutter_id: registry.get(item.cutter_id) for item in self._items}

    @property
    def cutter_ids(self) -> tuple[str, ...]:
        return tuple(item.cutter_id for item in self._items)

    @staticmethod
    def sample_active_index(count: int, phase: float) -> int:
        """依正規化週期進度 [0, 1) 回傳目前高亮卡片索引（phase=0.0 為第 0 張）。"""
        if count <= 1:
            return 0
        return int((float(phase) % 1.0) * count) % count

    def _draw_cutter_mini_preview(
        self,
        painter: QPainter,
        rect: QRectF,
        cutter_id: str,
        *,
        active: bool,
    ) -> None:
        """於卡片右側繪製對應裁切器形狀的迷你透明棋盤格裁切預覽。"""
        draw_mini_landscape_image(painter, rect, zoom=1.0, pan_offset=(0.0, 0.0), theme="day")

        inner = QRectF(
            rect.x() + rect.width() * 0.08,
            rect.y() + rect.height() * 0.10,
            rect.width() * 0.84,
            rect.height() * 0.80,
        )
        ix, iy, iw, ih = inner.x(), inner.y(), inner.width(), inner.height()
        edge_color = QColor("#fbbf24" if active else "#cbd5e1")

        cut_path = QPainterPath()
        stroke_only = False
        if cutter_id == "one_cut":
            cut_path.moveTo(ix, iy)
            cut_path.lineTo(ix + iw * 0.64, iy)
            cut_path.lineTo(ix, iy + ih * 0.72)
            cut_path.closeSubpath()
        elif cutter_id == "rect_cutter":
            cut_path.addRect(QRectF(ix + iw * 0.18, iy + ih * 0.18, iw * 0.64, ih * 0.64))
        elif cutter_id == "ellipse_cutter":
            cut_path.addEllipse(QRectF(ix + iw * 0.16, iy + ih * 0.14, iw * 0.68, ih * 0.72))
        elif cutter_id == "polygon_cutter":
            poly = QPolygonF(
                [
                    QPointF(ix + iw * 0.22, iy + ih * 0.14),
                    QPointF(ix + iw * 0.78, iy + ih * 0.22),
                    QPointF(ix + iw * 0.86, iy + ih * 0.64),
                    QPointF(ix + iw * 0.44, iy + ih * 0.86),
                    QPointF(ix + iw * 0.14, iy + ih * 0.56),
                ]
            )
            cut_path.addPolygon(poly)
        elif cutter_id == "arc_cutter":
            p_start = QPointF(ix + iw * 0.14, iy + ih * 0.68)
            p_end = QPointF(ix + iw * 0.86, iy + ih * 0.28)
            ctrl_main = QPointF(ix + iw * 0.22, iy + ih * 0.08)
            ctrl_sub = QPointF(ix + iw * 0.56, iy + ih * 0.54)
            cut_path.moveTo(p_start)
            cut_path.quadTo(ctrl_main, p_end)
            cut_path.quadTo(ctrl_sub, p_start)
        elif cutter_id == "magic_wand":
            cut_path.moveTo(ix, iy)
            cut_path.lineTo(ix + iw, iy)
            cut_path.lineTo(ix + iw, iy + ih * 0.45)
            cut_path.lineTo(ix + iw * 0.80, iy + ih * 0.36)
            cut_path.lineTo(ix + iw * 0.56, iy + ih * 0.54)
            cut_path.lineTo(ix + iw * 0.28, iy + ih * 0.34)
            cut_path.lineTo(ix, iy + ih * 0.56)
            cut_path.closeSubpath()
        else:
            stroke_only = True
            cut_path.moveTo(ix + iw * 0.18, iy + ih * 0.68)
            cut_path.cubicTo(
                QPointF(ix + iw * 0.32, iy + ih * 0.12),
                QPointF(ix + iw * 0.66, iy + ih * 0.86),
                QPointF(ix + iw * 0.82, iy + ih * 0.26),
            )

        painter.save()
        inner_clip = QPainterPath()
        inner_clip.addRoundedRect(inner, 4.0, 4.0)
        painter.setClipPath(inner_clip)

        if stroke_only:
            # 筆刷塗抹採寬筆畫裁除路徑
            from PyQt6.QtGui import QPainterPathStroker

            stroker = QPainterPathStroker()
            stroker.setWidth(max(10.0, min(iw, ih) * 0.24))
            stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
            stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            fill_path = stroker.createStroke(cut_path)
        else:
            fill_path = cut_path

        painter.save()
        painter.setClipPath(fill_path, Qt.ClipOperation.IntersectClip)
        painter.fillRect(inner, QColor(CHECKERBOARD_COLOR_LIGHT))
        tile = 5.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(CHECKERBOARD_COLOR_DARK))
        cols = int(math.ceil(iw / tile)) + 1
        rows = int(math.ceil(ih / tile)) + 1
        for r in range(rows):
            for c in range(cols):
                if (r + c) % 2 == 0:
                    painter.drawRect(QRectF(ix + c * tile, iy + r * tile, tile, tile))
        painter.restore()

        # 裁切邊線與特徵點綴
        if cutter_id == "one_cut":
            painter.setPen(QPen(edge_color, 1.8, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(ix - 4.0, iy + ih * 0.76), QPointF(ix + iw * 0.72, iy - 4.0))
        elif stroke_only:
            painter.setPen(QPen(edge_color, 1.4, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(fill_path)
            end_pt = QPointF(ix + iw * 0.82, iy + ih * 0.26)
            painter.setPen(QPen(QColor("#ffffff"), 1.3))
            painter.drawEllipse(end_pt, max(4.5, min(iw, ih) * 0.11), max(4.5, min(iw, ih) * 0.11))
        else:
            painter.setPen(QPen(edge_color, 1.6, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(cut_path)
            if cutter_id == "ellipse_cutter":
                painter.setPen(QPen(QColor(148, 163, 184, 150), 1.0, Qt.PenStyle.DotLine))
                painter.drawRect(QRectF(ix + iw * 0.16, iy + ih * 0.14, iw * 0.68, ih * 0.72))
            elif cutter_id == "magic_wand":
                seed = QPointF(ix + iw * 0.42, iy + ih * 0.22)
                painter.setPen(QPen(QColor("#0f172a"), 1.2))
                painter.setBrush(QColor("#fbbf24"))
                painter.drawEllipse(seed, 3.2, 3.2)
            elif cutter_id == "arc_cutter":
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#fbbf24"))
                for pt in (
                    QPointF(ix + iw * 0.14, iy + ih * 0.68),
                    QPointF(ix + iw * 0.86, iy + ih * 0.28),
                ):
                    painter.drawEllipse(pt, 2.5, 2.5)
        painter.restore()

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        n = len(self._items)
        if n == 0:
            return

        if n >= 3:
            top_margin = 14.0
            gap = 10.0
            title_sz = 14.5
            desc_sz = 11.8
            flow_sz = 11.2
            icon_r = 22.0
            icon_scale = 1.18
            preview_h = 74.0
        else:
            top_margin = 26.0
            gap = 16.0
            title_sz = 16.0
            desc_sz = 13.0
            flow_sz = 12.0
            icon_r = 26.0
            icon_scale = 1.38
            preview_h = 94.0

        card_h = (self.VIRTUAL_H - 2.0 * top_margin - gap * (n - 1)) / n
        active_idx = self.sample_active_index(n, phase)

        for idx, item in enumerate(self._items):
            cy = top_margin + idx * (card_h + gap)
            card_rect = QRectF(18.0, cy, 604.0, card_h)
            active = idx == active_idx

            draw_rounded_card(
                painter,
                card_rect,
                "#111827",
                "#f59e0b" if active else "#334155",
                radius=12.0,
                border_width=1.8 if active else 1.4,
            )

            # 左側裁切器圖示圓徽章
            icon_center = QPointF(card_rect.x() + 42.0, card_rect.center().y())
            painter.save()
            painter.setBrush(QColor("#1e293b"))
            painter.setPen(QPen(QColor("#f59e0b" if active else "#475569"), 1.6))
            painter.drawEllipse(icon_center, icon_r, icon_r)
            cutter = self._cutters.get(item.cutter_id)
            if cutter is not None:
                painter.translate(icon_center)
                painter.scale(icon_scale, icon_scale)
                cutter.draw_menu_icon(painter, 0.0, 0.0, QColor("#fef3c7" if active else "#e2e8f0"))
            painter.restore()

            # 中央文字區（名稱、功能說明、操作順序膠囊）
            tx = card_rect.x() + 78.0
            preview_w = 94.0
            tw = card_rect.right() - 16.0 - preview_w - 14.0 - tx

            title_h = 22.0 if n >= 3 else 26.0
            flow_h = 26.0 if n >= 3 else 34.0
            inner_pad_y = 9.0 if n >= 3 else 14.0
            title_rect = QRectF(tx, card_rect.y() + inner_pad_y, tw, title_h)
            flow_rect = QRectF(tx, card_rect.bottom() - inner_pad_y - flow_h, tw, flow_h)
            desc_rect = QRectF(tx, title_rect.bottom() + 2.0, tw, max(20.0, flow_rect.top() - title_rect.bottom() - 5.0))

            painter.save()
            painter.setPen(QColor("#fbbf24" if active else "#f8fafc"))
            painter.setFont(_make_font(title_sz, bold=True))
            title_text = cutter.display_name if cutter is not None else item.cutter_id
            painter.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title_text)

            painter.setPen(QColor("#cbd5e1"))
            painter.setFont(_make_font(desc_sz, bold=False))
            painter.drawText(
                desc_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap,
                t(item.desc_key),
            )
            painter.restore()

            draw_rounded_card(
                painter,
                flow_rect,
                "#0f172a",
                "#b45309" if active else "#334155",
                radius=7.0,
                border_width=1.1,
            )
            painter.save()
            painter.setPen(QColor("#fde68a" if active else "#bae6fd"))
            painter.setFont(_make_font(flow_sz, bold=True))
            painter.drawText(
                flow_rect.adjusted(8.0, 1.0, -8.0, -1.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap,
                t(item.flow_key),
            )
            painter.restore()

            # 右側迷你裁切預覽
            preview_rect = QRectF(
                card_rect.right() - 14.0 - preview_w,
                card_rect.center().y() - preview_h * 0.5,
                preview_w,
                preview_h,
            )
            self._draw_cutter_mini_preview(painter, preview_rect, item.cutter_id, active=active)


class CuttersBasicIllustrationWidget(CutterOverviewIllustrationWidget):
    """裁切器總覽第 1 頁：一刀切、方塊裁切、圓形／橢圓裁切。"""

    def __init__(self, parent=None):
        super().__init__(
            (
                CutterGuideItem(
                    cutter_id="one_cut",
                    desc_key="help.page.cutters_basic.one_cut_desc",
                    flow_key="help.page.cutters_basic.one_cut_flow",
                ),
                CutterGuideItem(
                    cutter_id="rect_cutter",
                    desc_key="help.page.cutters_basic.rect_desc",
                    flow_key="help.page.cutters_basic.rect_flow",
                ),
                CutterGuideItem(
                    cutter_id="ellipse_cutter",
                    desc_key="help.page.cutters_basic.ellipse_desc",
                    flow_key="help.page.cutters_basic.ellipse_flow",
                ),
            ),
            parent=parent,
        )


class CuttersFreeformIllustrationWidget(CutterOverviewIllustrationWidget):
    """裁切器總覽第 2 頁：多邊形裁切、弧形裁切。"""

    def __init__(self, parent=None):
        super().__init__(
            (
                CutterGuideItem(
                    cutter_id="polygon_cutter",
                    desc_key="help.page.cutters_freeform.polygon_desc",
                    flow_key="help.page.cutters_freeform.polygon_flow",
                ),
                CutterGuideItem(
                    cutter_id="arc_cutter",
                    desc_key="help.page.cutters_freeform.arc_desc",
                    flow_key="help.page.cutters_freeform.arc_flow",
                ),
            ),
            parent=parent,
        )


class CuttersSmartIllustrationWidget(CutterOverviewIllustrationWidget):
    """裁切器總覽第 3 頁：近似色裁切、筆刷裁切。"""

    def __init__(self, parent=None):
        super().__init__(
            (
                CutterGuideItem(
                    cutter_id="magic_wand",
                    desc_key="help.page.cutters_smart.magic_wand_desc",
                    flow_key="help.page.cutters_smart.magic_wand_flow",
                ),
                CutterGuideItem(
                    cutter_id="brush_cutter",
                    desc_key="help.page.cutters_smart.brush_desc",
                    flow_key="help.page.cutters_smart.brush_flow",
                ),
            ),
            parent=parent,
        )


# --- 磁性套索專屬說明頁（一般模式操作、精確模式功能、精確模式規則與限制） ---


def _draw_lasso_polyline(
    painter: QPainter,
    pts: Sequence[QPointF],
    color_hex: str,
    *,
    dashed: bool = False,
    width: float = 2.2,
    opacity: float = 1.0,
) -> None:
    """以深底描邊＋高亮線條繪製磁性套索路徑（對齊 MagneticLassoCutter._draw_polyline_pair）。"""
    if len(pts) < 2 or opacity <= 0.01:
        return
    poly = QPolygonF(list(pts))
    style = Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine
    painter.save()
    painter.setOpacity(max(0.0, min(1.0, opacity)))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(
        QPen(
            QColor("#0f172a"),
            width + 2.0,
            style,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    painter.drawPolyline(poly)
    painter.setPen(
        QPen(
            QColor(color_hex),
            width,
            style,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
    )
    painter.drawPolyline(poly)
    painter.restore()


def _sample_polyline_prefix(pts: Sequence[QPointF], frac: float) -> list[QPointF]:
    """依弧長比例 [0, 1] 截取折線前綴並內插末端點。"""
    if not pts:
        return []
    f = _clamp(frac, 0.0, 1.0)
    if f <= 0.0 or len(pts) == 1:
        return [pts[0]]
    if f >= 1.0:
        return list(pts)

    seg_lens: list[float] = []
    total = 0.0
    for i in range(len(pts) - 1):
        d = math.hypot(pts[i + 1].x() - pts[i].x(), pts[i + 1].y() - pts[i].y())
        seg_lens.append(d)
        total += d

    if total <= 1e-6:
        return [pts[0]]

    target = total * f
    acc = 0.0
    out: list[QPointF] = [pts[0]]
    for i, sl in enumerate(seg_lens):
        if acc + sl >= target - 1e-6:
            rem = max(0.0, target - acc)
            t_seg = rem / sl if sl > 1e-6 else 1.0
            p1, p2 = pts[i], pts[i + 1]
            out.append(
                QPointF(
                    p1.x() + (p2.x() - p1.x()) * t_seg,
                    p1.y() + (p2.y() - p1.y()) * t_seg,
                )
            )
            return out
        out.append(pts[i + 1])
        acc += sl
    return out


def _draw_lasso_anchor(
    painter: QPainter,
    center: QPointF,
    *,
    is_start: bool = False,
    hovering_start: bool = False,
    radius: float | None = None,
) -> None:
    """繪製磁性套索錨點圓點（起點為琥珀黃，可閉合懸停時放大轉翠綠）。"""
    painter.save()
    if is_start and hovering_start:
        fill = "#10b981"
        r = radius if radius is not None else 6.8
    elif is_start:
        fill = "#fbbf24"
        r = radius if radius is not None else 5.0
    else:
        fill = "#f8fafc"
        r = radius if radius is not None else 3.8
    painter.setPen(QPen(QColor("#0f172a"), 1.8))
    painter.setBrush(QColor(fill))
    painter.drawEllipse(center, r, r)
    painter.restore()


def _draw_checkerboard_rect(painter: QPainter, rect: QRectF, *, tile: float = 6.0) -> None:
    """填滿透明示意棋盤格。"""
    painter.save()
    painter.fillRect(rect, QColor(CHECKERBOARD_COLOR_LIGHT))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(CHECKERBOARD_COLOR_DARK))
    cols = int(math.ceil(rect.width() / tile)) + 1
    rows = int(math.ceil(rect.height() / tile)) + 1
    for r in range(rows):
        for c in range(cols):
            if (r + c) % 2 == 0:
                painter.drawRect(
                    QRectF(rect.x() + c * tile, rect.y() + r * tile, tile, tile)
                )
    painter.restore()


@dataclass(frozen=True)
class _LassoBasicAnimState:
    stage: int
    amber_seg1_t: float
    amber_seg2_t: float
    straight_t: float
    closing_t: float
    shift_pressed: bool
    hovering_start: bool
    closed: bool
    cut_applied_alpha: float
    fade_alpha: float
    cursor_norm: Tuple[float, float]


class MagneticLassoBasicIllustrationWidget(HelpIllustrationWidget):
    """磁性套索說明第 1 頁：一般模式沿邊吸附、Shift 直線跨區、閉合與切內外。"""

    _PHASE_OFFSET = 0.44

    # 相對右側畫布區域的輪廓關鍵點 (norm x, norm y)
    _P0 = (0.20, 0.56)
    _P1 = (0.37, 0.22)
    _P2 = (0.68, 0.27)
    _P3 = (0.76, 0.66)

    _SEG1_NORM = (
        (0.20, 0.56),
        (0.19, 0.42),
        (0.24, 0.29),
        (0.31, 0.23),
        (0.37, 0.22),
    )
    _SEG2_NORM = (
        (0.37, 0.22),
        (0.46, 0.19),
        (0.56, 0.18),
        (0.63, 0.21),
        (0.68, 0.27),
    )
    _SEG_CLOSE_NORM = (
        (0.76, 0.66),
        (0.67, 0.78),
        (0.51, 0.82),
        (0.34, 0.76),
        (0.24, 0.67),
        (0.20, 0.56),
    )

    def __init__(self, parent=None):
        super().__init__(parent, cycle_sec=8.4)
        self._lasso_cutter = create_default_cutter_registry().get("magnetic_lasso")

    @staticmethod
    def _eval_norm_polyline(pts: Sequence[Tuple[float, float]], frac: float) -> Tuple[float, float]:
        qpts = [QPointF(x, y) for x, y in pts]
        sampled = _sample_polyline_prefix(qpts, frac)
        last = sampled[-1]
        return (last.x(), last.y())

    @classmethod
    def sample_state_at_cycle(cls, t_cycle: float) -> _LassoBasicAnimState:
        """依正規化週期進度 [0, 1) 回傳一般模式操作動畫狀態（純函式，便於單元測試）。"""
        t_val = float(t_cycle) % 1.0

        # Stage 0 (0.00..0.34): 沿高對比曲面自動吸附兩段
        if t_val < 0.34:
            if t_val < 0.04:
                return _LassoBasicAnimState(
                    stage=0,
                    amber_seg1_t=0.0,
                    amber_seg2_t=0.0,
                    straight_t=0.0,
                    closing_t=0.0,
                    shift_pressed=False,
                    hovering_start=False,
                    closed=False,
                    cut_applied_alpha=0.0,
                    fade_alpha=1.0,
                    cursor_norm=cls._P0,
                )
            if t_val < 0.18:
                s = _smoothstep((t_val - 0.04) / 0.14)
                return _LassoBasicAnimState(
                    stage=0,
                    amber_seg1_t=s,
                    amber_seg2_t=0.0,
                    straight_t=0.0,
                    closing_t=0.0,
                    shift_pressed=False,
                    hovering_start=False,
                    closed=False,
                    cut_applied_alpha=0.0,
                    fade_alpha=1.0,
                    cursor_norm=cls._eval_norm_polyline(cls._SEG1_NORM, s),
                )
            if t_val < 0.20:
                return _LassoBasicAnimState(
                    stage=0,
                    amber_seg1_t=1.0,
                    amber_seg2_t=0.0,
                    straight_t=0.0,
                    closing_t=0.0,
                    shift_pressed=False,
                    hovering_start=False,
                    closed=False,
                    cut_applied_alpha=0.0,
                    fade_alpha=1.0,
                    cursor_norm=cls._P1,
                )
            s = _smoothstep((t_val - 0.20) / 0.14)
            return _LassoBasicAnimState(
                stage=0,
                amber_seg1_t=1.0,
                amber_seg2_t=s,
                straight_t=0.0,
                closing_t=0.0,
                shift_pressed=False,
                hovering_start=False,
                closed=False,
                cut_applied_alpha=0.0,
                fade_alpha=1.0,
                cursor_norm=cls._eval_norm_polyline(cls._SEG2_NORM, s),
            )

        # Stage 1 (0.34..0.56): 按住 Shift 拉直線跨過低對比／模糊邊界
        if t_val < 0.56:
            if t_val < 0.38:
                s = 0.0
            elif t_val < 0.52:
                s = _smoothstep((t_val - 0.38) / 0.14)
            else:
                s = 1.0
            cur = (
                cls._P2[0] + (cls._P3[0] - cls._P2[0]) * s,
                cls._P2[1] + (cls._P3[1] - cls._P2[1]) * s,
            )
            return _LassoBasicAnimState(
                stage=1,
                amber_seg1_t=1.0,
                amber_seg2_t=1.0,
                straight_t=s,
                closing_t=0.0,
                shift_pressed=True,
                hovering_start=False,
                closed=False,
                cut_applied_alpha=0.0,
                fade_alpha=1.0,
                cursor_norm=cur,
            )

        # Stage 2 (0.56..0.74): 放開 Shift 沿下緣吸附並靠近起點閉合
        if t_val < 0.74:
            s = 1.0 if t_val >= 0.70 else _smoothstep((t_val - 0.56) / 0.14)
            return _LassoBasicAnimState(
                stage=2,
                amber_seg1_t=1.0,
                amber_seg2_t=1.0,
                straight_t=1.0,
                closing_t=s,
                shift_pressed=False,
                hovering_start=(s >= 0.72),
                closed=False,
                cut_applied_alpha=0.0,
                fade_alpha=1.0,
                cursor_norm=cls._eval_norm_polyline(cls._SEG_CLOSE_NORM, s),
            )

        # Stage 3 (0.74..0.94): 閉合並顯示裁切預覽（切框內／外）
        if t_val < 0.94:
            alpha = 1.0 if t_val >= 0.82 else _smoothstep((t_val - 0.74) / 0.08)
            in_t = _smoothstep(min(1.0, (t_val - 0.74) / 0.10))
            cur = (
                cls._P0[0] + (0.48 - cls._P0[0]) * in_t,
                cls._P0[1] + (0.50 - cls._P0[1]) * in_t,
            )
            return _LassoBasicAnimState(
                stage=3,
                amber_seg1_t=1.0,
                amber_seg2_t=1.0,
                straight_t=1.0,
                closing_t=1.0,
                shift_pressed=False,
                hovering_start=False,
                closed=True,
                cut_applied_alpha=alpha,
                fade_alpha=1.0,
                cursor_norm=cur,
            )

        # 0.94..1.00: 平滑淡出與游標歸位，確保週期首尾無跳動閉合
        if t_val < 0.992:
            s = _smoothstep((t_val - 0.94) / 0.052)
            cur = (
                0.48 + (cls._P0[0] - 0.48) * s,
                0.50 + (cls._P0[1] - 0.50) * s,
            )
            return _LassoBasicAnimState(
                stage=3,
                amber_seg1_t=1.0,
                amber_seg2_t=1.0,
                straight_t=1.0,
                closing_t=1.0,
                shift_pressed=False,
                hovering_start=False,
                closed=True,
                cut_applied_alpha=1.0 - s,
                fade_alpha=1.0 - s,
                cursor_norm=cur,
            )

        return _LassoBasicAnimState(
            stage=0,
            amber_seg1_t=0.0,
            amber_seg2_t=0.0,
            straight_t=0.0,
            closing_t=0.0,
            shift_pressed=False,
            hovering_start=False,
            closed=False,
            cut_applied_alpha=0.0,
            fade_alpha=1.0,
            cursor_norm=cls._P0,
        )

    @classmethod
    def sample_state(cls, phase: float) -> _LassoBasicAnimState:
        """以預設靜態關鍵幀偏移回傳狀態（phase=0.0 同時呈現吸附弧線與 Shift 直線跨區）。"""
        return cls.sample_state_at_cycle((float(phase) + cls._PHASE_OFFSET) % 1.0)

    def _draw_mini_option_bar(self, painter: QPainter, bar_rect: QRectF, state: _LassoBasicAnimState) -> None:
        """繪製對應 _MagneticLassoOptionWidget 的迷你浮動面板條。"""
        draw_rounded_card(painter, bar_rect, "#111827", "#334155", radius=9.0, border_width=1.2)
        bx, by, bw, bh = bar_rect.x(), bar_rect.y(), bar_rect.width(), bar_rect.height()

        btn_h = 26.0
        btn_y = by + (bh - btn_h) * 0.5
        specs = [
            (bx + 8.0, 68.0, t("cutter.magnetic_lasso.mode_magnetic_mini"), not state.shift_pressed, "#d97706"),
            (bx + 82.0, 56.0, t("cutter.magnetic_lasso.mode_straight_mini"), state.shift_pressed, "#8b5cf6"),
            (bx + 144.0, 56.0, t("cutter.magnetic_lasso.precision_mini"), False, "#0284c7"),
        ]
        for rx, rw, label, active, accent in specs:
            r = QRectF(rx, btn_y, rw, btn_h)
            draw_rounded_card(
                painter,
                r,
                accent if active else "#1e293b",
                "#f8fafc" if active else "#475569",
                radius=6.0,
                border_width=1.2,
            )
            painter.save()
            painter.setPen(QColor("#ffffff") if active else QColor("#cbd5e1"))
            painter.setFont(_make_font(10.5, bold=True))
            painter.drawText(r, Qt.AlignmentFlag.AlignCenter, label)
            painter.restore()

        # 敏感度滑桿視覺示意
        sens_x = bx + 210.0
        painter.save()
        painter.setPen(QColor("#94a3b8"))
        painter.setFont(_make_font(10.0, bold=True))
        painter.drawText(
            QRectF(sens_x, by, 56.0, bh),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t("cutter.magnetic_lasso.sensitivity_mini"),
        )
        track_x = sens_x + 42.0
        track_w = max(48.0, bx + bw - 14.0 - track_x)
        track_y = by + bh * 0.5
        painter.setPen(QPen(QColor("#334155"), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(track_x, track_y), QPointF(track_x + track_w, track_y))
        knob_x = track_x + track_w * 0.5
        painter.setPen(QPen(QColor("#f59e0b"), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(track_x, track_y), QPointF(knob_x, track_y))
        painter.setPen(QPen(QColor("#0f172a"), 1.5))
        painter.setBrush(QColor("#fbbf24"))
        painter.drawEllipse(QPointF(knob_x, track_y), 5.5, 5.5)
        painter.restore()

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        state = self.sample_state(phase)

        # 左側縱向 3 步流程卡
        left_card = QRectF(18.0, 18.0, 196.0, 304.0)
        draw_rounded_card(painter, left_card, "#111827", "#334155", radius=14.0, border_width=1.5)

        # Step 1: 沿邊滑動吸附
        s1_active = state.stage == 0
        s1_box = QRectF(30.0, 30.0, 172.0, 74.0)
        draw_rounded_card(
            painter,
            s1_box,
            "#1e293b",
            "#f59e0b" if s1_active else "#475569",
            radius=10.0,
            border_width=1.7 if s1_active else 1.2,
        )
        draw_step_circle(painter, QPointF(34.0, 34.0), "1", "#f59e0b", radius=10.5)
        if self._lasso_cutter is not None:
            painter.save()
            painter.translate(60.0, 67.0)
            painter.scale(1.35, 1.35)
            self._lasso_cutter.draw_menu_icon(
                painter, 0.0, 0.0, QColor("#fbbf24" if s1_active else "#e2e8f0")
            )
            painter.restore()
        painter.save()
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(11.5, bold=True))
        painter.drawText(
            QRectF(84.0, 34.0, 112.0, 66.0),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            t("help.page.magnetic_lasso_basic.step_snap"),
        )
        painter.restore()

        draw_arrow(painter, QPointF(116.0, 108.0), QPointF(116.0, 128.0), "#a78bfa", width=2.2, head_size=7.0)

        # Step 2: Shift 直線跨區
        s2_active = state.stage == 1
        s2_box = QRectF(30.0, 132.0, 172.0, 74.0)
        draw_rounded_card(
            painter,
            s2_box,
            "#1e293b",
            "#a78bfa" if s2_active else "#475569",
            radius=10.0,
            border_width=1.7 if s2_active else 1.2,
        )
        draw_step_circle(painter, QPointF(34.0, 136.0), "2", "#8b5cf6", radius=10.5)
        draw_keycap(
            painter,
            QRectF(42.0, 155.0, 44.0, 28.0),
            "Shift",
            pressed=state.shift_pressed,
            accent="#8b5cf6",
        )
        painter.save()
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(11.5, bold=True))
        painter.drawText(
            QRectF(90.0, 136.0, 106.0, 66.0),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            t("help.page.magnetic_lasso_basic.step_straight"),
        )
        painter.restore()

        draw_arrow(painter, QPointF(116.0, 210.0), QPointF(116.0, 230.0), "#34d399", width=2.2, head_size=7.0)

        # Step 3: 閉合並套用
        s3_active = state.stage in (2, 3)
        s3_box = QRectF(30.0, 234.0, 172.0, 74.0)
        draw_rounded_card(
            painter,
            s3_box,
            "#1e293b",
            "#34d399" if s3_active else "#475569",
            radius=10.0,
            border_width=1.7 if s3_active else 1.2,
        )
        draw_step_circle(painter, QPointF(34.0, 238.0), "3", "#10b981", radius=10.5)
        draw_keycap(
            painter,
            QRectF(40.0, 257.0, 48.0, 28.0),
            "Enter",
            pressed=(state.stage == 2 and state.hovering_start),
            accent="#10b981",
        )
        painter.save()
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(11.5, bold=True))
        painter.drawText(
            QRectF(92.0, 238.0, 104.0, 66.0),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            t("help.page.magnetic_lasso_basic.step_close"),
        )
        painter.restore()

        # 右側畫布卡片與模擬浮動控制列
        right_card = QRectF(226.0, 18.0, 396.0, 304.0)
        draw_rounded_card(painter, right_card, "#0b0f19", "#334155", radius=14.0, border_width=1.5)

        vp = QRectF(240.0, 30.0, 368.0, 226.0)
        painter.save()
        vp_clip = QPainterPath()
        vp_clip.addRoundedRect(vp, 9.0, 9.0)
        painter.setClipPath(vp_clip)

        # 深色場景底圖 + 有機曲面目標物
        bg_grad = QLinearGradient(vp.x(), vp.y(), vp.right(), vp.bottom())
        bg_grad.setColorAt(0.0, QColor("#0f172a"))
        bg_grad.setColorAt(0.7, QColor("#1e293b"))
        bg_grad.setColorAt(1.0, QColor("#111827"))
        painter.fillRect(vp, bg_grad)

        def _pt(nx: float, ny: float) -> QPointF:
            return QPointF(vp.x() + vp.width() * nx, vp.y() + vp.height() * ny)

        # 目標前景物件多邊平滑曲面輪廓
        obj_path = QPainterPath()
        obj_path.moveTo(_pt(*self._P0))
        obj_path.cubicTo(_pt(0.18, 0.34), _pt(0.27, 0.23), _pt(*self._P1))
        obj_path.cubicTo(_pt(0.49, 0.17), _pt(0.61, 0.18), _pt(*self._P2))
        obj_path.lineTo(_pt(*self._P3))
        obj_path.cubicTo(_pt(0.65, 0.80), _pt(0.36, 0.84), _pt(*self._P0))
        obj_path.closeSubpath()

        obj_grad = QLinearGradient(_pt(0.2, 0.2), _pt(0.75, 0.78))
        obj_grad.setColorAt(0.0, QColor("#14b8a6"))
        obj_grad.setColorAt(0.6, QColor("#0f766e"))
        obj_grad.setColorAt(1.0, QColor("#1e293b"))
        painter.setPen(QPen(QColor("#5eead4"), 1.6))
        painter.setBrush(obj_grad)
        painter.drawPath(obj_path)

        # 右下低對比／模糊陰影帶（對應 Shift 拉直線動機）
        fog_rect = QRectF(vp.x() + vp.width() * 0.62, vp.y() + vp.height() * 0.28, vp.width() * 0.34, vp.height() * 0.44)
        fog_grad = QLinearGradient(fog_rect.topLeft(), fog_rect.bottomRight())
        fog_grad.setColorAt(0.0, QColor(30, 41, 59, 60))
        fog_grad.setColorAt(0.5, QColor(30, 41, 59, 175))
        fog_grad.setColorAt(1.0, QColor(15, 23, 42, 40))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fog_grad)
        painter.drawEllipse(fog_rect)

        painter.setPen(QColor("#cbd5e1"))
        painter.setFont(_make_font(10.0, bold=True))
        painter.drawText(
            QRectF(vp.x() + vp.width() * 0.63, vp.y() + vp.height() * 0.42, vp.width() * 0.34, 24.0),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            t("help.page.magnetic_lasso_basic.low_contrast"),
        )

        # 閉合後顯示透明棋盤格裁切預覽（模擬切框內）
        if state.closed and state.cut_applied_alpha > 0.01:
            painter.save()
            painter.setOpacity(state.cut_applied_alpha * 0.9)
            painter.setClipPath(obj_path, Qt.ClipOperation.IntersectClip)
            _draw_checkerboard_rect(painter, vp, tile=7.0)
            painter.restore()

        # 右上角選單第 2 頁提示膠囊
        p2_pill = QRectF(vp.right() - 154.0, vp.y() + 8.0, 146.0, 22.0)
        draw_rounded_card(painter, p2_pill, QColor(15, 23, 42, 220), "#475569", radius=11.0, border_width=1.0)
        painter.setPen(QColor("#fde68a"))
        painter.setFont(_make_font(9.8, bold=True))
        painter.drawText(p2_pill, Qt.AlignmentFlag.AlignCenter, t("help.page.magnetic_lasso_basic.menu_page2"))

        # 繪製套索線段與錨點
        seg1_q = [_pt(*p) for p in self._SEG1_NORM]
        seg2_q = [_pt(*p) for p in self._SEG2_NORM]
        close_q = [_pt(*p) for p in self._SEG_CLOSE_NORM]
        p0_q = _pt(*self._P0)
        p1_q = _pt(*self._P1)
        p2_q = _pt(*self._P2)
        p3_q = _pt(*self._P3)

        op = state.fade_alpha
        if state.closed:
            full_poly = QPolygonF(seg1_q + seg2_q[1:] + [p3_q] + close_q[1:])
            painter.save()
            painter.setOpacity(op)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#0f172a"), 4.0, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap))
            painter.drawPolygon(full_poly)
            painter.setPen(QPen(QColor("#f59e0b"), 2.2, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap))
            painter.drawPolygon(full_poly)
            painter.restore()
        else:
            if state.amber_seg1_t > 0.01:
                is_done1 = state.amber_seg1_t >= 0.999
                _draw_lasso_polyline(
                    painter,
                    _sample_polyline_prefix(seg1_q, state.amber_seg1_t),
                    "#f59e0b" if is_done1 else "#fbbf24",
                    dashed=not is_done1,
                    opacity=op,
                )
            if state.amber_seg2_t > 0.01:
                is_done2 = state.amber_seg2_t >= 0.999
                _draw_lasso_polyline(
                    painter,
                    _sample_polyline_prefix(seg2_q, state.amber_seg2_t),
                    "#f59e0b" if is_done2 else "#fbbf24",
                    dashed=not is_done2,
                    opacity=op,
                )
            if state.straight_t > 0.01:
                is_done3 = state.straight_t >= 0.999 and state.stage >= 2
                cur_p3 = QPointF(
                    p2_q.x() + (p3_q.x() - p2_q.x()) * state.straight_t,
                    p2_q.y() + (p3_q.y() - p2_q.y()) * state.straight_t,
                )
                _draw_lasso_polyline(
                    painter,
                    [p2_q, cur_p3],
                    "#a78bfa" if is_done3 else "#c4b5fd",
                    dashed=not is_done3,
                    opacity=op,
                )
            if state.closing_t > 0.01:
                _draw_lasso_polyline(
                    painter,
                    _sample_polyline_prefix(close_q, state.closing_t),
                    "#fbbf24",
                    dashed=True,
                    opacity=op,
                )

        if op > 0.05:
            painter.save()
            painter.setOpacity(op)
            _draw_lasso_anchor(painter, p0_q, is_start=True, hovering_start=state.hovering_start)
            if state.amber_seg1_t >= 0.999:
                _draw_lasso_anchor(painter, p1_q)
            if state.amber_seg2_t >= 0.999:
                _draw_lasso_anchor(painter, p2_q)
            if state.stage >= 2:
                _draw_lasso_anchor(painter, p3_q)
            painter.restore()

        cur_q = _pt(*state.cursor_norm)
        draw_cursor_pointer(painter, cur_q, scale=0.98)
        painter.restore()

        # 畫布外框
        painter.save()
        painter.setPen(QPen(QColor("#334155"), 1.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(vp, 9.0, 9.0)
        painter.restore()

        # 下方迷你浮動面板條
        self._draw_mini_option_bar(painter, QRectF(240.0, 264.0, 368.0, 46.0), state)


@dataclass(frozen=True)
class _LassoPrecisionAnimState:
    stage: int
    zoom_level: float
    precision_on: bool
    zoom_locked: bool
    prec_trace_t: float
    straight_seg_t: float
    focus_pulse: float
    reset_blend: float


class MagneticLassoPrecisionIllustrationWidget(HelpIllustrationWidget):
    """磁性套索說明第 2 頁：精確模式 1:1 鎖定 ≥100%、原圖取線、三色混用與關閉行為。"""

    _PHASE_OFFSET = 0.48

    @classmethod
    def sample_state_at_cycle(cls, t_cycle: float) -> _LassoPrecisionAnimState:
        """依正規化週期進度 [0, 1) 回傳精確模式動畫狀態（純函式，便於單元測試）。"""
        t_val = float(t_cycle) % 1.0

        # Stage 0 (0.00..0.28): 尚未開啟 -> 點擊「精確 1:1」鎖定 >=100% 並聚焦前錨點
        if t_val < 0.08:
            return _LassoPrecisionAnimState(
                stage=0,
                zoom_level=1.0,
                precision_on=False,
                zoom_locked=False,
                prec_trace_t=0.0,
                straight_seg_t=0.0,
                focus_pulse=0.0,
                reset_blend=0.0,
            )
        if t_val < 0.28:
            s = _smoothstep((t_val - 0.08) / 0.20)
            return _LassoPrecisionAnimState(
                stage=0,
                zoom_level=1.0 + 1.15 * s,
                precision_on=True,
                zoom_locked=True,
                prec_trace_t=0.0,
                straight_seg_t=0.0,
                focus_pulse=math.sin(s * math.pi),
                reset_blend=0.0,
            )

        # Stage 1 (0.28..0.60): 當前視窗原圖 1:1 天藍精細吸附描邊
        if t_val < 0.60:
            s = 1.0 if t_val >= 0.56 else _smoothstep((t_val - 0.28) / 0.28)
            return _LassoPrecisionAnimState(
                stage=1,
                zoom_level=2.15,
                precision_on=True,
                zoom_locked=True,
                prec_trace_t=s,
                straight_seg_t=0.0,
                focus_pulse=0.0,
                reset_blend=0.0,
            )

        # Stage 2 (0.60..0.78): 同一次套索混用 Shift 直線（三色合併為同一遮罩）
        if t_val < 0.78:
            s = 1.0 if t_val >= 0.74 else _smoothstep((t_val - 0.60) / 0.14)
            return _LassoPrecisionAnimState(
                stage=2,
                zoom_level=2.15,
                precision_on=True,
                zoom_locked=True,
                prec_trace_t=1.0,
                straight_seg_t=s,
                focus_pulse=0.0,
                reset_blend=0.0,
            )

        # Stage 3 (0.78..0.90): 關閉精確僅解除縮放下限，畫面倍率與捲動維持不跳動
        if t_val < 0.90:
            return _LassoPrecisionAnimState(
                stage=3,
                zoom_level=2.15,
                precision_on=False,
                zoom_locked=False,
                prec_trace_t=1.0,
                straight_seg_t=1.0,
                focus_pulse=0.0,
                reset_blend=0.0,
            )

        # 0.90..1.00: 循環過渡回 1.0x，確保首尾閉合
        if t_val < 0.992:
            s = _smoothstep((t_val - 0.90) / 0.092)
            return _LassoPrecisionAnimState(
                stage=3,
                zoom_level=2.15 - 1.15 * s,
                precision_on=False,
                zoom_locked=False,
                prec_trace_t=1.0,
                straight_seg_t=1.0,
                focus_pulse=0.0,
                reset_blend=s,
            )

        return _LassoPrecisionAnimState(
            stage=0,
            zoom_level=1.0,
            precision_on=False,
            zoom_locked=False,
            prec_trace_t=0.0,
            straight_seg_t=0.0,
            focus_pulse=0.0,
            reset_blend=0.0,
        )

    @classmethod
    def sample_state(cls, phase: float) -> _LassoPrecisionAnimState:
        """以預設靜態關鍵幀偏移回傳狀態（phase=0.0 位於 1:1 放大天青藍取線中）。"""
        return cls.sample_state_at_cycle((float(phase) + cls._PHASE_OFFSET) % 1.0)

    def _draw_feature_card(
        self,
        painter: QPainter,
        rect: QRectF,
        *,
        badge: str,
        title_key: str,
        desc_key: str,
        accent: str,
        active: bool,
    ) -> None:
        draw_rounded_card(
            painter,
            rect,
            "#1e293b" if active else "#111827",
            accent if active else "#334155",
            radius=11.0,
            border_width=1.7 if active else 1.2,
        )
        badge_rect = QRectF(rect.x() + 10.0, rect.y() + 10.0, 56.0, 22.0)
        draw_rounded_card(painter, badge_rect, accent if active else "#1e293b", accent, radius=6.0, border_width=1.0)
        painter.save()
        painter.setPen(QColor("#0f172a") if active else QColor(accent))
        painter.setFont(_make_font(10.5, bold=True))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge)

        painter.setPen(QColor("#f8fafc"))
        painter.setFont(_make_font(12.0, bold=True))
        painter.drawText(
            QRectF(rect.x() + 74.0, rect.y() + 9.0, rect.width() - 82.0, 24.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t(title_key),
        )

        painter.setPen(QColor("#cbd5e1"))
        painter.setFont(_make_font(10.8, bold=False))
        painter.drawText(
            QRectF(rect.x() + 12.0, rect.y() + 36.0, rect.width() - 22.0, rect.height() - 42.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            t(desc_key),
        )
        painter.restore()

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        state = self.sample_state(phase)

        # 左欄三張精確模式重點卡
        self._draw_feature_card(
            painter,
            QRectF(18.0, 22.0, 204.0, 90.0),
            badge="≥100%",
            title_key="help.page.magnetic_lasso_precision.card_zoom_title",
            desc_key="help.page.magnetic_lasso_precision.card_zoom_desc",
            accent="#38bdf8",
            active=(state.stage in (0, 3)),
        )
        self._draw_feature_card(
            painter,
            QRectF(18.0, 124.0, 204.0, 90.0),
            badge="1:1 px",
            title_key="help.page.magnetic_lasso_precision.card_native_title",
            desc_key="help.page.magnetic_lasso_precision.card_native_desc",
            accent="#fbbf24",
            active=(state.stage == 1),
        )
        self._draw_feature_card(
            painter,
            QRectF(18.0, 226.0, 204.0, 92.0),
            badge="Mix",
            title_key="help.page.magnetic_lasso_precision.card_mix_title",
            desc_key="help.page.magnetic_lasso_precision.card_mix_desc",
            accent="#a78bfa",
            active=(state.stage == 2),
        )

        # 右欄視窗與三色線段示範
        right_card = QRectF(234.0, 18.0, 388.0, 304.0)
        draw_rounded_card(painter, right_card, "#0b0f19", "#334155", radius=14.0, border_width=1.5)

        vp = QRectF(248.0, 30.0, 360.0, 224.0)
        painter.save()
        vp_clip = QPainterPath()
        vp_clip.addRoundedRect(vp, 9.0, 9.0)
        painter.setClipPath(vp_clip)
        painter.fillRect(vp, QColor("#090d16"))

        # 以既有琥珀前錨點為縮放焦點放大呈現 1:1 像素細節
        focal_x = vp.x() + vp.width() * 0.34
        focal_y = vp.y() + vp.height() * 0.56
        painter.save()
        painter.translate(focal_x, focal_y)
        painter.scale(state.zoom_level, state.zoom_level)
        painter.translate(-focal_x, -focal_y)

        # 放大時淡入 1:1 細緻像素網格
        grid_alpha = int(round(_clamp((state.zoom_level - 1.1) / 1.05, 0.0, 1.0) * 38.0))
        if grid_alpha > 2:
            painter.setPen(QPen(QColor(148, 163, 184, grid_alpha), 0.7))
            step = 12.0
            gx = vp.x()
            while gx <= vp.right():
                painter.drawLine(QPointF(gx, vp.y()), QPointF(gx, vp.bottom()))
                gx += step
            gy = vp.y()
            while gy <= vp.bottom():
                painter.drawLine(QPointF(vp.x(), gy), QPointF(vp.right(), gy))
                gy += step

        # 精細鋸齒／波浪物體輪廓（表現一般降採樣易略過、1:1 精確模式能緊貼的細齒）
        def _p(nx: float, ny: float) -> QPointF:
            return QPointF(vp.x() + vp.width() * nx, vp.y() + vp.height() * ny)

        obj = QPainterPath()
        obj.moveTo(_p(0.06, 0.68))
        obj.lineTo(_p(0.20, 0.62))
        obj.lineTo(_p(0.34, 0.56))
        obj.lineTo(_p(0.41, 0.42))
        obj.lineTo(_p(0.46, 0.52))
        obj.lineTo(_p(0.52, 0.38))
        obj.lineTo(_p(0.58, 0.50))
        obj.lineTo(_p(0.65, 0.40))
        obj.lineTo(_p(0.79, 0.52))
        obj.lineTo(_p(0.88, 0.78))
        obj.lineTo(_p(0.06, 0.88))
        obj.closeSubpath()

        painter.setPen(QPen(QColor("#5eead4"), 1.4))
        painter.setBrush(QColor("#0f766e"))
        painter.drawPath(obj)

        # 既有一般模式段落（琥珀金）
        norm_pts = [_p(0.08, 0.67), _p(0.21, 0.61), _p(0.34, 0.56)]
        _draw_lasso_polyline(painter, norm_pts, "#f59e0b", dashed=False, width=2.1)

        # 精確模式段落（天青藍沿齒狀細邊貼合）
        prec_pts = [
            _p(0.34, 0.56),
            _p(0.41, 0.42),
            _p(0.46, 0.52),
            _p(0.52, 0.38),
            _p(0.58, 0.50),
            _p(0.65, 0.40),
        ]
        line_fade = 1.0 - state.reset_blend
        if state.prec_trace_t > 0.01 and line_fade > 0.01:
            is_prec_done = state.prec_trace_t >= 0.999
            _draw_lasso_polyline(
                painter,
                _sample_polyline_prefix(prec_pts, state.prec_trace_t),
                "#38bdf8" if is_prec_done else "#7dd3fc",
                dashed=not is_prec_done,
                width=2.1,
                opacity=line_fade,
            )

        # 混用直線段（淡紫）
        if state.straight_seg_t > 0.01 and line_fade > 0.01:
            p_s = _p(0.65, 0.40)
            p_e = _p(0.79, 0.52)
            cur_e = QPointF(
                p_s.x() + (p_e.x() - p_s.x()) * state.straight_seg_t,
                p_s.y() + (p_e.y() - p_s.y()) * state.straight_seg_t,
            )
            is_str_done = state.straight_seg_t >= 0.999
            _draw_lasso_polyline(
                painter,
                [p_s, cur_e],
                "#a78bfa" if is_str_done else "#c4b5fd",
                dashed=not is_str_done,
                width=2.1,
                opacity=line_fade,
            )

        # 錨點與聚焦光圈
        _draw_lasso_anchor(painter, _p(0.08, 0.67), is_start=True, radius=4.2)
        _draw_lasso_anchor(painter, _p(0.34, 0.56), radius=3.4)
        if state.prec_trace_t >= 0.999 and line_fade > 0.05:
            _draw_lasso_anchor(painter, _p(0.65, 0.40), radius=3.4)
        if state.straight_seg_t >= 0.999 and line_fade > 0.05:
            _draw_lasso_anchor(painter, _p(0.79, 0.52), radius=3.4)

        if state.focus_pulse > 0.02:
            r_pulse = 10.0 + 14.0 * state.focus_pulse
            painter.setPen(QPen(QColor(56, 189, 248, int(round(200 * state.focus_pulse))), 1.8))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(_p(0.34, 0.56), r_pulse, r_pulse)

        painter.restore()

        # 右上角「精確 1:1」狀態膠囊 ＋ 左上角「縮放下限鎖定」膠囊
        zoom_pct = int(round(60.0 + (state.zoom_level - 1.0) / 1.15 * 60.0))
        lock_txt = f"{zoom_pct}% {'🔒' if state.zoom_locked else '🔓'}"
        lock_pill = QRectF(vp.x() + 10.0, vp.y() + 10.0, 86.0, 24.0)
        draw_rounded_card(
            painter,
            lock_pill,
            QColor(15, 23, 42, 230),
            "#38bdf8" if state.zoom_locked else "#64748b",
            radius=12.0,
            border_width=1.3,
        )
        painter.setPen(QColor("#bae6fd") if state.zoom_locked else QColor("#cbd5e1"))
        painter.setFont(_make_font(11.0, bold=True))
        painter.drawText(lock_pill, Qt.AlignmentFlag.AlignCenter, lock_txt)

        prec_pill = QRectF(vp.right() - 108.0, vp.y() + 10.0, 98.0, 24.0)
        draw_rounded_card(
            painter,
            prec_pill,
            "#0284c7" if state.precision_on else "#1e293b",
            "#7dd3fc" if state.precision_on else "#475569",
            radius=12.0,
            border_width=1.3,
        )
        painter.setPen(QColor("#ffffff") if state.precision_on else QColor("#cbd5e1"))
        painter.setFont(_make_font(10.8, bold=True))
        painter.drawText(prec_pill, Qt.AlignmentFlag.AlignCenter, t("cutter.magnetic_lasso.precision"))

        painter.restore()

        painter.save()
        painter.setPen(QPen(QColor("#334155"), 1.4))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(vp, 9.0, 9.0)
        painter.restore()

        # 下方三色線條圖例條
        legend_bar = QRectF(248.0, 264.0, 360.0, 46.0)
        draw_rounded_card(painter, legend_bar, "#111827", "#334155", radius=9.0, border_width=1.2)
        items = [
            ("#f59e0b", t("help.page.magnetic_lasso_precision.legend_normal")),
            ("#38bdf8", t("help.page.magnetic_lasso_precision.legend_precision")),
            ("#a78bfa", t("help.page.magnetic_lasso_precision.legend_straight")),
        ]
        slot_w = legend_bar.width() / 3.0
        for idx, (col_hex, label) in enumerate(items):
            sx = legend_bar.x() + idx * slot_w
            cy = legend_bar.center().y()
            _draw_lasso_polyline(
                painter,
                [QPointF(sx + 10.0, cy), QPointF(sx + 32.0, cy)],
                col_hex,
                width=2.6,
            )
            painter.save()
            painter.setPen(QColor("#e2e8f0"))
            painter.setFont(_make_font(10.5, bold=True))
            painter.drawText(
                QRectF(sx + 36.0, legend_bar.y(), slot_w - 40.0, legend_bar.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                label,
            )
            painter.restore()


@dataclass(frozen=True)
class _LassoLimitsAnimState:
    stage: int
    viewport_x: float
    snapping_ok: bool
    paused_warning: bool
    close_blocked_warning: bool
    auto_recentering: bool
    key_pressed: str
    anchor_count: int
    trace_t: float


class MagneticLassoLimitsIllustrationWidget(HelpIllustrationWidget):
    """磁性套索說明第 3 頁：精確模式「同視窗規則」、出界暫停、禁吸附閉合與退回自動定位。"""

    _PHASE_OFFSET = 0.34

    IMG_X = 248.0
    IMG_W = 362.0
    VP_W = 176.0
    ANCHOR_XS = (272.0, 342.0, 414.0)
    ANCHOR_YS = (198.0, 146.0, 168.0)

    @classmethod
    def vp_bounds(cls, viewport_x: float) -> Tuple[float, float]:
        """依正規化視窗位置回傳視窗在虛擬座標中的左右邊界 (vp_left, vp_right)。"""
        vx = _clamp(viewport_x, 0.0, 1.0)
        left = cls.IMG_X + vx * (cls.IMG_W - cls.VP_W)
        return left, left + cls.VP_W

    @classmethod
    def sample_state_at_cycle(cls, t_cycle: float) -> _LassoLimitsAnimState:
        """依正規化週期進度 [0, 1) 回傳精確模式規則與限制動畫狀態（純函式）。"""
        t_val = float(t_cycle) % 1.0
        vx_ok = 0.42
        vx_out = 1.00
        vx_mid = 0.68
        vx_recenter = 0.04

        # Stage 0 (0.00..0.20): 兩錨點同在視窗內 -> 1:1 正常吸附
        if t_val < 0.20:
            trace_t = 1.0 if t_val >= 0.16 else _smoothstep(t_val / 0.16)
            return _LassoLimitsAnimState(
                stage=0,
                viewport_x=vx_ok,
                snapping_ok=True,
                paused_warning=False,
                close_blocked_warning=False,
                auto_recentering=False,
                key_pressed="",
                anchor_count=3,
                trace_t=trace_t,
            )

        # Stage 1 (0.20..0.50): 平移過遠使前錨點 A3 離開視窗左緣 -> 暫停吸附並警告
        if t_val < 0.50:
            if t_val < 0.32:
                s = _smoothstep((t_val - 0.20) / 0.12)
                vx = vx_ok + (vx_out - vx_ok) * s
            else:
                vx = vx_out
            vp_l, vp_r = cls.vp_bounds(vx)
            a3_in = vp_l <= cls.ANCHOR_XS[2] <= vp_r
            return _LassoLimitsAnimState(
                stage=1,
                viewport_x=vx,
                snapping_ok=a3_in,
                paused_warning=not a3_in,
                close_blocked_warning=False,
                auto_recentering=False,
                key_pressed="",
                anchor_count=3,
                trace_t=1.0 if a3_in else 0.0,
            )

        # Stage 2 (0.50..0.76): A3 仍在視窗內，但起點 S 在視窗外時按 Enter -> 拒絕吸附閉合並提示
        if t_val < 0.76:
            if t_val < 0.56:
                s = _smoothstep((t_val - 0.50) / 0.06)
                vx = vx_out + (vx_mid - vx_out) * s
            else:
                vx = vx_mid
            vp_l, vp_r = cls.vp_bounds(vx)
            a3_in = vp_l <= cls.ANCHOR_XS[2] <= vp_r
            enter_down = 0.58 <= t_val < 0.72
            return _LassoLimitsAnimState(
                stage=2,
                viewport_x=vx,
                snapping_ok=a3_in,
                paused_warning=False,
                close_blocked_warning=(t_val >= 0.58),
                auto_recentering=False,
                key_pressed="Enter" if enter_down else "",
                anchor_count=3,
                trace_t=0.45 if a3_in else 0.0,
            )

        # Stage 3 (0.76..0.94): 按 Backspace 退回至視窗外之 A2 -> 自動置中回視窗並恢復吸附
        if t_val < 0.94:
            if t_val < 0.81:
                return _LassoLimitsAnimState(
                    stage=3,
                    viewport_x=vx_mid,
                    snapping_ok=False,
                    paused_warning=False,
                    close_blocked_warning=False,
                    auto_recentering=False,
                    key_pressed="Backspace",
                    anchor_count=2,
                    trace_t=0.0,
                )
            if t_val < 0.91:
                s = _smoothstep((t_val - 0.81) / 0.10)
                vx = vx_mid + (vx_recenter - vx_mid) * s
                vp_l, vp_r = cls.vp_bounds(vx)
                a2_in = vp_l <= cls.ANCHOR_XS[1] <= vp_r
                return _LassoLimitsAnimState(
                    stage=3,
                    viewport_x=vx,
                    snapping_ok=a2_in,
                    paused_warning=False,
                    close_blocked_warning=False,
                    auto_recentering=True,
                    key_pressed="",
                    anchor_count=2,
                    trace_t=0.35 if a2_in else 0.0,
                )
            return _LassoLimitsAnimState(
                stage=3,
                viewport_x=vx_recenter,
                snapping_ok=True,
                paused_warning=False,
                close_blocked_warning=False,
                auto_recentering=False,
                key_pressed="",
                anchor_count=2,
                trace_t=0.85,
            )

        # 0.94..1.00: 平順歸位至 Stage 0 起始條件
        s = _smoothstep((t_val - 0.94) / 0.06)
        vx = vx_recenter + (vx_ok - vx_recenter) * s
        return _LassoLimitsAnimState(
            stage=0,
            viewport_x=vx,
            snapping_ok=True,
            paused_warning=False,
            close_blocked_warning=False,
            auto_recentering=False,
            key_pressed="",
            anchor_count=3,
            trace_t=0.0,
        )

    @classmethod
    def sample_state(cls, phase: float) -> _LassoLimitsAnimState:
        """以預設靜態關鍵幀偏移回傳狀態（phase=0.0 清晰呈現前錨點出界與暫停警示）。"""
        return cls.sample_state_at_cycle((float(phase) + cls._PHASE_OFFSET) % 1.0)

    def _draw_limit_card(
        self,
        painter: QPainter,
        rect: QRectF,
        *,
        num: str,
        title_key: str,
        desc_key: str,
        accent: str,
        active: bool,
    ) -> None:
        draw_rounded_card(
            painter,
            rect,
            "#1e293b" if active else "#111827",
            accent if active else "#334155",
            radius=10.0,
            border_width=1.7 if active else 1.2,
        )
        draw_step_circle(painter, QPointF(rect.x() + 18.0, rect.y() + 20.0), num, accent, radius=10.0)
        painter.save()
        painter.setPen(QColor("#f8fafc"))
        painter.setFont(_make_font(11.5, bold=True))
        painter.drawText(
            QRectF(rect.x() + 34.0, rect.y() + 8.0, rect.width() - 42.0, 24.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t(title_key),
        )
        painter.setPen(QColor("#cbd5e1"))
        painter.setFont(_make_font(10.4, bold=False))
        painter.drawText(
            QRectF(rect.x() + 12.0, rect.y() + 32.0, rect.width() - 22.0, rect.height() - 36.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            t(desc_key),
        )
        painter.restore()

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        state = self.sample_state(phase)

        # 頂部核心規則橫幅
        banner = QRectF(18.0, 14.0, 604.0, 40.0)
        draw_rounded_card(painter, banner, "#0f172a", "#38bdf8", radius=10.0, border_width=1.5)
        draw_step_circle(painter, QPointF(40.0, 34.0), "!", "#0284c7", radius=11.0)
        painter.save()
        painter.setPen(QColor("#e0f2fe"))
        painter.setFont(_make_font(11.5, bold=True))
        painter.drawText(
            QRectF(58.0, 16.0, 554.0, 36.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap,
            t("help.page.magnetic_lasso_limits.core_rule"),
        )
        painter.restore()

        # 左側 3 張規則與例外處理情境卡
        self._draw_limit_card(
            painter,
            QRectF(18.0, 64.0, 206.0, 80.0),
            num="1",
            title_key="help.page.magnetic_lasso_limits.card_pause_title",
            desc_key="help.page.magnetic_lasso_limits.card_pause_desc",
            accent="#f59e0b",
            active=(state.stage == 1),
        )
        self._draw_limit_card(
            painter,
            QRectF(18.0, 154.0, 206.0, 80.0),
            num="2",
            title_key="help.page.magnetic_lasso_limits.card_close_title",
            desc_key="help.page.magnetic_lasso_limits.card_close_desc",
            accent="#fb7185",
            active=(state.stage == 2),
        )
        self._draw_limit_card(
            painter,
            QRectF(18.0, 244.0, 206.0, 80.0),
            num="3",
            title_key="help.page.magnetic_lasso_limits.card_undo_title",
            desc_key="help.page.magnetic_lasso_limits.card_undo_desc",
            accent="#10b981",
            active=(state.stage == 3),
        )

        # 右側全圖＋移動視窗模擬器
        right_card = QRectF(236.0, 64.0, 386.0, 260.0)
        draw_rounded_card(painter, right_card, "#0b0f19", "#334155", radius=14.0, border_width=1.5)

        img_area = QRectF(self.IMG_X, 76.0, self.IMG_W, 192.0)
        painter.save()
        img_clip = QPainterPath()
        img_clip.addRoundedRect(img_area, 8.0, 8.0)
        painter.setClipPath(img_clip)
        painter.fillRect(img_area, QColor("#090d16"))

        # 大圖前景主體輪廓
        obj_poly = QPolygonF(
            [
                QPointF(264.0, 248.0),
                QPointF(272.0, 198.0),
                QPointF(306.0, 160.0),
                QPointF(342.0, 146.0),
                QPointF(378.0, 152.0),
                QPointF(414.0, 168.0),
                QPointF(476.0, 150.0),
                QPointF(548.0, 174.0),
                QPointF(584.0, 248.0),
            ]
        )
        painter.setPen(QPen(QColor("#2dd4bf"), 1.5))
        painter.setBrush(QColor("#0f766e"))
        painter.drawPolygon(obj_poly)

        # 已鎖定路徑（S -> A2，視 anchor_count 再繪 A2 -> A3）
        seg_s_a2 = [
            QPointF(self.ANCHOR_XS[0], self.ANCHOR_YS[0]),
            QPointF(306.0, 160.0),
            QPointF(self.ANCHOR_XS[1], self.ANCHOR_YS[1]),
        ]
        seg_a2_a3 = [
            QPointF(self.ANCHOR_XS[1], self.ANCHOR_YS[1]),
            QPointF(378.0, 152.0),
            QPointF(self.ANCHOR_XS[2], self.ANCHOR_YS[2]),
        ]
        _draw_lasso_polyline(painter, seg_s_a2, "#f59e0b", width=2.0)
        if state.anchor_count >= 3:
            _draw_lasso_polyline(painter, seg_a2_a3, "#38bdf8", width=2.0)

        # 活動預覽線（同視窗內天青藍吸附；起點外閉合被擋為紅虛線）
        vp_l, vp_r = self.vp_bounds(state.viewport_x)
        vp_rect = QRectF(vp_l, img_area.y() + 6.0, self.VP_W, img_area.height() - 12.0)

        if state.snapping_ok and state.trace_t > 0.02 and not state.close_blocked_warning:
            if state.anchor_count >= 3:
                active_pts = [
                    QPointF(self.ANCHOR_XS[2], self.ANCHOR_YS[2]),
                    QPointF(445.0, 158.0),
                    QPointF(476.0, 150.0),
                ]
            else:
                active_pts = [
                    QPointF(self.ANCHOR_XS[1], self.ANCHOR_YS[1]),
                    QPointF(378.0, 152.0),
                    QPointF(self.ANCHOR_XS[2], self.ANCHOR_YS[2]),
                ]
            _draw_lasso_polyline(
                painter,
                _sample_polyline_prefix(active_pts, state.trace_t),
                "#7dd3fc",
                dashed=True,
                width=2.0,
            )

        if state.close_blocked_warning:
            _draw_lasso_polyline(
                painter,
                [
                    QPointF(self.ANCHOR_XS[2], self.ANCHOR_YS[2]),
                    QPointF(self.ANCHOR_XS[0], self.ANCHOR_YS[0]),
                ],
                "#fb7185",
                dashed=True,
                width=2.0,
            )

        # 錨點 S, A2, A3
        s_pt = QPointF(self.ANCHOR_XS[0], self.ANCHOR_YS[0])
        a2_pt = QPointF(self.ANCHOR_XS[1], self.ANCHOR_YS[1])
        a3_pt = QPointF(self.ANCHOR_XS[2], self.ANCHOR_YS[2])
        _draw_lasso_anchor(painter, s_pt, is_start=True, radius=5.0)
        _draw_lasso_anchor(painter, a2_pt, radius=4.0)
        if state.anchor_count >= 3:
            _draw_lasso_anchor(painter, a3_pt, radius=4.2)

        # 視窗外暗化遮罩，凸顯精確模式只計算視窗內範圍
        full_path = QPainterPath()
        full_path.addRect(img_area)
        vp_hole = QPainterPath()
        vp_hole.addRoundedRect(vp_rect, 6.0, 6.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(2, 6, 23, 150))
        painter.drawPath(full_path.subtracted(vp_hole))

        # 視窗邊框高亮色
        if state.paused_warning:
            vp_border = "#f59e0b"
        elif state.close_blocked_warning:
            vp_border = "#fb7185"
        elif state.auto_recentering:
            vp_border = "#10b981"
        else:
            vp_border = "#38bdf8"

        painter.setPen(QPen(QColor(vp_border), 2.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(vp_rect, 6.0, 6.0)

        # 視窗標籤
        vp_tag = QRectF(vp_rect.right() - 78.0, vp_rect.bottom() - 22.0, 72.0, 18.0)
        draw_rounded_card(painter, vp_tag, QColor(15, 23, 42, 220), vp_border, radius=6.0, border_width=1.0)
        painter.setPen(QColor("#f8fafc"))
        painter.setFont(_make_font(9.5, bold=True))
        painter.drawText(vp_tag, Qt.AlignmentFlag.AlignCenter, t("help.page.magnetic_lasso_limits.view_label"))

        # 暫停／阻擋浮動訊息條（還原 _TransientNoticeOverlay）
        if state.paused_warning or state.close_blocked_warning:
            toast_rect = QRectF(img_area.x() + 14.0, img_area.y() + 10.0, img_area.width() - 28.0, 26.0)
            toast_border = "#f59e0b" if state.paused_warning else "#fb7185"
            toast_key = (
                "help.page.magnetic_lasso_limits.toast_paused"
                if state.paused_warning
                else "help.page.magnetic_lasso_limits.toast_close_blocked"
            )
            draw_rounded_card(painter, toast_rect, QColor(15, 23, 42, 240), toast_border, radius=13.0, border_width=1.4)
            painter.setPen(QColor("#fef3c7") if state.paused_warning else QColor("#fecdd3"))
            painter.setFont(_make_font(10.5, bold=True))
            painter.drawText(toast_rect, Qt.AlignmentFlag.AlignCenter, t(toast_key))

        # 若自動置中退回中，加上左移指示箭頭
        if state.auto_recentering:
            draw_arrow(
                painter,
                QPointF(vp_rect.left() - 8.0, vp_rect.center().y()),
                QPointF(a2_pt.x() + 10.0, vp_rect.center().y()),
                "#34d399",
                width=2.4,
                head_size=7.0,
            )

        # 出界錨點外圈警示光環
        if state.paused_warning:
            painter.setPen(QPen(QColor("#f59e0b"), 2.0, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(a3_pt, 9.0, 9.0)
        elif state.close_blocked_warning:
            painter.setPen(QPen(QColor("#fb7185"), 2.0, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(s_pt, 9.5, 9.5)

        painter.restore()

        # 圖片邊框
        painter.save()
        painter.setPen(QPen(QColor("#334155"), 1.3))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(img_area, 8.0, 8.0)
        painter.restore()

        # 底部即時狀態與按鍵顯示列
        status_bar = QRectF(248.0, 276.0, 362.0, 38.0)
        draw_rounded_card(painter, status_bar, "#111827", "#334155", radius=8.0, border_width=1.2)
        if state.paused_warning:
            st_text = t("help.page.magnetic_lasso_limits.toast_paused")
            st_color = "#fbbf24"
        elif state.close_blocked_warning:
            st_text = t("help.page.magnetic_lasso_limits.toast_close_blocked")
            st_color = "#fda4af"
        elif state.stage == 3:
            st_text = t("help.page.magnetic_lasso_limits.status_recenter")
            st_color = "#6ee7b7"
        else:
            st_text = t("help.page.magnetic_lasso_limits.status_ok")
            st_color = "#7dd3fc"

        key_w = 78.0 if state.key_pressed == "Backspace" else 58.0
        if state.key_pressed:
            draw_keycap(
                painter,
                QRectF(status_bar.right() - key_w - 8.0, status_bar.y() + 6.0, key_w, 26.0),
                state.key_pressed,
                pressed=True,
                accent="#fb7185" if state.key_pressed == "Enter" else "#10b981",
            )
            txt_w = status_bar.width() - key_w - 24.0
        else:
            txt_w = status_bar.width() - 20.0

        painter.save()
        painter.setPen(QColor(st_color))
        painter.setFont(_make_font(11.0, bold=True))
        painter.drawText(
            QRectF(status_bar.x() + 10.0, status_bar.y(), txt_w, status_bar.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            st_text,
        )
        painter.restore()


# --- 遮罩色對話框（第 1 頁：色盤、斜切預覽與近似色提醒；第 2 頁：取色、半透明合成與格式降級） ---


def _draw_mini_split_swatch(
    painter: QPainter,
    rect: QRectF,
    color: str | QColor,
    *,
    corner_radius: float = 3.0,
    tile: float = 4.0,
    selected: bool = False,
) -> None:
    """以左下至右上斜線繪製斜切雙半格（左上純色、右下棋盤格＋含 Alpha 色）。"""
    c = QColor(color)
    opaque = QColor(c.red(), c.green(), c.blue(), 255)

    painter.save()
    clip = QPainterPath()
    clip.addRoundedRect(rect, corner_radius, corner_radius)
    painter.setClipPath(clip)

    # 左上：不透明純色
    top_left = QPolygonF([rect.topLeft(), rect.topRight(), rect.bottomLeft()])
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(opaque)
    painter.drawPolygon(top_left)

    # 右下：棋盤格 + 含 Alpha 顏色
    bottom_right = QPolygonF([rect.topRight(), rect.bottomRight(), rect.bottomLeft()])
    br_clip = QPainterPath()
    br_clip.addPolygon(bottom_right)
    painter.setClipPath(br_clip, Qt.ClipOperation.IntersectClip)

    painter.fillRect(rect, QColor(CHECKERBOARD_COLOR_LIGHT))
    dark = QColor(CHECKERBOARD_COLOR_DARK)
    y = rect.y()
    row = 0
    while y < rect.bottom():
        x = rect.x()
        col = 0
        while x < rect.right():
            if (row + col) % 2 == 1:
                painter.fillRect(QRectF(x, y, tile, tile), dark)
            x += tile
            col += 1
        y += tile
        row += 1
    painter.fillRect(rect, c)
    painter.restore()

    painter.save()
    painter.setPen(QPen(QColor("#f8fafc" if selected else "#475569"), 1.6 if selected else 1.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(rect, corner_radius, corner_radius)
    painter.restore()


@dataclass(frozen=True)
class _MaskColorPaletteAnimState:
    stage: int
    alpha: int
    custom_slot0_saved: bool
    similar_visible: bool
    snapped_to_similar: bool
    cursor_pos: tuple[float, float]
    click_pulse: float
    mouse_highlight: str  # "none" | "left" | "right"


class MaskColorPaletteIllustrationWidget(HelpIllustrationWidget):
    """遮罩色說明第 1 頁：入口、斜切雙半格、自訂／最近使用色與近似色提醒。"""

    _PHASE_OFFSET = 0.72
    _SLIDER_X0 = 472.0
    _SLIDER_X1 = 602.0
    _SLIDER_Y = 178.0
    _CUSTOM_SLOT0_PT = (263.0, 179.0)
    _USE_SIMILAR_PT = (485.0, 294.0)

    def __init__(self, parent=None):
        super().__init__(parent, cycle_sec=8.4)

    @classmethod
    def sample_state_at_cycle(cls, t_cycle: float) -> _MaskColorPaletteAnimState:
        """依正規化週期進度 [0, 1) 回傳遮罩色色盤頁動畫狀態（純函式，便於單元測試）。"""
        t_val = float(t_cycle) % 1.0
        sx0, sx1, sy = cls._SLIDER_X0, cls._SLIDER_X1, cls._SLIDER_Y
        c0x, c0y = cls._CUSTOM_SLOT0_PT
        usx, usy = cls._USE_SIMILAR_PT

        # Stage 0 (0.00..0.34): 不透明度由 0 平順滑至 153 (#994F46E5)
        if t_val < 0.34:
            if t_val < 0.28:
                u = _smoothstep(t_val / 0.28)
            else:
                u = 1.0
            alpha = int(round(153.0 * u))
            cur_x = sx0 + (sx1 - sx0) * (alpha / 255.0)
            return _MaskColorPaletteAnimState(
                stage=0,
                alpha=alpha,
                custom_slot0_saved=False,
                similar_visible=False,
                snapped_to_similar=False,
                cursor_pos=(cur_x, sy),
                click_pulse=0.0,
                mouse_highlight="left" if t_val < 0.28 else "none",
            )

        # Stage 1 (0.34..0.64): 游標移至自訂色第 1 格並右鍵寫入 #994F46E5
        if t_val < 0.64:
            start_x = sx0 + (sx1 - sx0) * (153.0 / 255.0)
            if t_val < 0.44:
                s = _smoothstep((t_val - 0.34) / 0.10)
                cur = (start_x + (c0x - start_x) * s, sy + (c0y - sy) * s)
                return _MaskColorPaletteAnimState(
                    stage=1,
                    alpha=153,
                    custom_slot0_saved=False,
                    similar_visible=False,
                    snapped_to_similar=False,
                    cursor_pos=cur,
                    click_pulse=0.0,
                    mouse_highlight="none",
                )
            if t_val < 0.52:
                pulse = (t_val - 0.44) / 0.08
                return _MaskColorPaletteAnimState(
                    stage=1,
                    alpha=153,
                    custom_slot0_saved=(t_val >= 0.48),
                    similar_visible=False,
                    snapped_to_similar=False,
                    cursor_pos=(c0x, c0y),
                    click_pulse=pulse,
                    mouse_highlight="right",
                )
            return _MaskColorPaletteAnimState(
                stage=1,
                alpha=153,
                custom_slot0_saved=True,
                similar_visible=False,
                snapped_to_similar=False,
                cursor_pos=(c0x, c0y),
                click_pulse=0.0,
                mouse_highlight="none",
            )

        # Stage 2 (0.64..0.96): 微調至近似色 #9E534AE9 -> 底部提醒 -> 點擊改用此色還原 #994F46E5
        if t_val < 0.96:
            if t_val < 0.80:
                s = _smoothstep((t_val - 0.64) / 0.16)
                cur = (c0x + (usx - c0x) * s, c0y + (usy - c0y) * s)
                return _MaskColorPaletteAnimState(
                    stage=2,
                    alpha=158,
                    custom_slot0_saved=True,
                    similar_visible=True,
                    snapped_to_similar=False,
                    cursor_pos=cur,
                    click_pulse=0.0,
                    mouse_highlight="none",
                )
            if t_val < 0.86:
                pulse = (t_val - 0.80) / 0.06
                snapped = t_val >= 0.84
                return _MaskColorPaletteAnimState(
                    stage=2,
                    alpha=153 if snapped else 158,
                    custom_slot0_saved=True,
                    similar_visible=not snapped,
                    snapped_to_similar=snapped,
                    cursor_pos=(usx, usy),
                    click_pulse=pulse,
                    mouse_highlight="left",
                )
            return _MaskColorPaletteAnimState(
                stage=2,
                alpha=153,
                custom_slot0_saved=True,
                similar_visible=False,
                snapped_to_similar=True,
                cursor_pos=(usx, usy),
                click_pulse=0.0,
                mouse_highlight="none",
            )

        # 0.96..1.00: 平順歸零銜接回 Stage 0
        s = _smoothstep((t_val - 0.96) / 0.04)
        alpha = int(round(153.0 * (1.0 - s)))
        cur = (usx + (sx0 - usx) * s, usy + (sy - usy) * s)
        return _MaskColorPaletteAnimState(
            stage=0,
            alpha=alpha,
            custom_slot0_saved=False,
            similar_visible=False,
            snapped_to_similar=False,
            cursor_pos=cur,
            click_pulse=0.0,
            mouse_highlight="none",
        )

    @classmethod
    def sample_state(cls, phase: float) -> _MaskColorPaletteAnimState:
        """以預設靜態關鍵幀偏移回傳狀態（phase=0.0 清晰呈現已存自訂色與底部近似色提醒）。"""
        return cls.sample_state_at_cycle((float(phase) + cls._PHASE_OFFSET) % 1.0)

    def _draw_current_hex_color(self, state: _MaskColorPaletteAnimState) -> tuple[QColor, str]:
        if state.similar_visible:
            c = QColor(0x53, 0x4A, 0xE9, state.alpha)
        else:
            c = QColor(0x4F, 0x46, 0xE5, state.alpha)
        return c, f"#{c.alpha():02X}{c.red():02X}{c.green():02X}{c.blue():02X}"

    def _draw_info_card(
        self,
        painter: QPainter,
        rect: QRectF,
        *,
        title_key: str,
        desc_key: str,
        accent: str,
        active: bool,
    ) -> None:
        draw_rounded_card(
            painter,
            rect,
            "#1e293b" if active else "#111827",
            accent if active else "#334155",
            radius=11.0,
            border_width=1.7 if active else 1.2,
        )
        painter.save()
        painter.setPen(QColor("#f8fafc"))
        painter.setFont(_make_font(11.6, bold=True))
        painter.drawText(
            QRectF(rect.x() + 56.0, rect.y() + 10.0, rect.width() - 64.0, 24.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t(title_key),
        )
        painter.setPen(QColor("#cbd5e1"))
        painter.setFont(_make_font(10.0, bold=False))
        painter.drawText(
            QRectF(rect.x() + 56.0, rect.y() + 34.0, rect.width() - 64.0, rect.height() - 42.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            t(desc_key),
        )
        painter.restore()

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        state = self.sample_state(phase)
        cur_color, cur_hex = self._draw_current_hex_color(state)

        # === 左欄 3 張重點卡 ===
        c1 = QRectF(18.0, 16.0, 206.0, 96.0)
        self._draw_info_card(
            painter,
            c1,
            title_key="help.page.mask_color_palette.card_entry_title",
            desc_key="help.page.mask_color_palette.card_entry_desc",
            accent="#6366f1",
            active=(state.stage == 0),
        )
        # Card 1 圖示：迷你工具列縮影（斜切色塊 + ⚙ + ?）與放大斜切預覽
        _draw_mini_split_swatch(painter, QRectF(28.0, 28.0, 36.0, 36.0), cur_color, corner_radius=5.0, tile=5.0, selected=True)
        tb_rect = QRectF(26.0, 74.0, 42.0, 22.0)
        draw_rounded_card(painter, tb_rect, "#0f172a", "#475569", radius=5.0, border_width=1.0)
        _draw_mini_split_swatch(painter, QRectF(30.0, 78.0, 12.0, 14.0), cur_color, corner_radius=2.0, tile=2.5)
        painter.save()
        painter.setPen(QColor("#cbd5e1"))
        painter.setFont(_make_font(10.0, bold=True))
        painter.drawText(QRectF(43.0, 75.0, 11.0, 20.0), Qt.AlignmentFlag.AlignCenter, "⚙")
        painter.drawText(QRectF(55.0, 75.0, 11.0, 20.0), Qt.AlignmentFlag.AlignCenter, "?")
        painter.restore()

        c2 = QRectF(18.0, 122.0, 206.0, 96.0)
        self._draw_info_card(
            painter,
            c2,
            title_key="help.page.mask_color_palette.card_custom_title",
            desc_key="help.page.mask_color_palette.card_custom_desc",
            accent="#38bdf8",
            active=(state.stage == 1),
        )
        draw_mouse_diagram(
            painter,
            QRectF(29.0, 141.0, 34.0, 54.0),
            highlight=state.mouse_highlight if state.stage in (1, 2) else "none",
            accent="#38bdf8" if state.mouse_highlight == "right" else "#f59e0b",
        )

        c3 = QRectF(18.0, 228.0, 206.0, 96.0)
        self._draw_info_card(
            painter,
            c3,
            title_key="help.page.mask_color_palette.card_similar_title",
            desc_key="help.page.mask_color_palette.card_similar_desc",
            accent="#f59e0b",
            active=(state.stage == 2),
        )
        draw_step_circle(painter, QPointF(46.0, 276.0), "≈", "#d97706", radius=16.0)

        # === 右欄擬真迷你 MaskColorDialog ===
        dlg_rect = QRectF(236.0, 16.0, 386.0, 308.0)
        draw_rounded_card(painter, dlg_rect, "#0f172a", "#475569", radius=12.0, border_width=1.5)

        # 標題列
        title_bar = QRectF(237.0, 17.0, 384.0, 24.0)
        painter.save()
        title_clip = QPainterPath()
        title_clip.addRoundedRect(dlg_rect.adjusted(1.0, 1.0, -1.0, -1.0), 11.0, 11.0)
        painter.setClipPath(title_clip)
        painter.fillRect(title_bar, QColor("#1e293b"))
        painter.restore()
        _draw_mini_split_swatch(painter, QRectF(246.0, 22.0, 14.0, 14.0), cur_color, corner_radius=2.5, tile=3.0)
        painter.save()
        painter.setPen(QColor("#f1f5f9"))
        painter.setFont(_make_font(10.5, bold=True))
        painter.drawText(
            QRectF(266.0, 17.0, 280.0, 24.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t("mask_color.dialog_title"),
        )
        painter.setPen(QColor("#94a3b8"))
        painter.setFont(_make_font(11.0, bold=False))
        painter.drawText(QRectF(598.0, 17.0, 18.0, 24.0), Qt.AlignmentFlag.AlignCenter, "×")
        painter.restore()

        # 左半面板：基本色 / 自訂色 / 最近使用色
        left_p = QRectF(246.0, 48.0, 178.0, 218.0)
        draw_rounded_card(painter, left_p, "#1e293b", "#334155", radius=8.0, border_width=1.1)

        painter.save()
        painter.setPen(QColor("#e2e8f0"))
        painter.setFont(_make_font(9.5, bold=True))
        painter.drawText(QRectF(254.0, 54.0, 160.0, 16.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, t("mask_color.basic_colors"))
        painter.restore()

        # 全透明白高格 + 2×10 經典純色
        _draw_mini_split_swatch(painter, QRectF(254.0, 74.0, 18.0, 31.0), "#00ffffff", corner_radius=3.0, tile=3.0)
        for idx, hx in enumerate(MASK_BASIC_PALETTE_20):
            r, col = divmod(idx, 10)
            sw_r = QRectF(276.0 + col * 14.0, 74.0 + r * 16.0, 12.0, 14.0)
            painter.save()
            painter.setPen(QPen(QColor("#475569"), 0.8))
            painter.setBrush(QColor(hx))
            painter.drawRoundedRect(sw_r, 2.0, 2.0)
            painter.restore()

        # 自訂色 1×8
        painter.save()
        painter.setPen(QColor("#e2e8f0"))
        painter.setFont(_make_font(9.5, bold=True))
        painter.drawText(QRectF(254.0, 148.0, 100.0, 16.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, t("mask_color.custom_colors"))
        painter.restore()
        for idx in range(8):
            sw_r = QRectF(254.0 + idx * 20.5, 170.0, 18.0, 18.0)
            col_val = "#994f46e5" if (idx == 0 and state.custom_slot0_saved) else "#ffffffff"
            is_sel = (idx == 0 and (state.stage == 1 or state.snapped_to_similar))
            _draw_mini_split_swatch(painter, sw_r, col_val, corner_radius=3.0, tile=3.2, selected=is_sel)

        # 最近使用色 1×8
        painter.save()
        painter.setPen(QColor("#e2e8f0"))
        painter.setFont(_make_font(9.5, bold=True))
        painter.drawText(QRectF(254.0, 200.0, 120.0, 16.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, t("mask_color.recent_colors"))
        painter.restore()
        sample_recents = ("#80ef4444", "#cc10b981", "#66f59e0b")
        for idx in range(8):
            sw_r = QRectF(254.0 + idx * 20.5, 222.0, 18.0, 18.0)
            if idx < len(sample_recents):
                _draw_mini_split_swatch(painter, sw_r, sample_recents[idx], corner_radius=3.0, tile=3.2)
            else:
                draw_rounded_card(painter, sw_r, "#0f172a", "#334155", radius=3.0, border_width=0.9)

        # 右半面板：SV 方塊、色相條、放大斜切當前色、吸色按鈕、不透明度滑桿、#AARRGGBB
        right_p = QRectF(432.0, 48.0, 180.0, 218.0)
        draw_rounded_card(painter, right_p, "#1e293b", "#334155", radius=8.0, border_width=1.1)

        # 迷你 SV 方塊
        sv_rect = QRectF(442.0, 58.0, 74.0, 74.0)
        painter.save()
        sv_clip = QPainterPath()
        sv_clip.addRoundedRect(sv_rect, 4.0, 4.0)
        painter.setClipPath(sv_clip)
        grad_h = QLinearGradient(sv_rect.left(), 0.0, sv_rect.right(), 0.0)
        grad_h.setColorAt(0.0, QColor("#ffffff"))
        grad_h.setColorAt(1.0, QColor("#4f46e5"))
        painter.fillRect(sv_rect, QBrush(grad_h))
        grad_v = QLinearGradient(0.0, sv_rect.top(), 0.0, sv_rect.bottom())
        grad_v.setColorAt(0.0, QColor(0, 0, 0, 0))
        grad_v.setColorAt(1.0, QColor(0, 0, 0, 255))
        painter.fillRect(sv_rect, QBrush(grad_v))
        painter.restore()
        painter.save()
        painter.setPen(QPen(QColor("#ffffff"), 1.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(sv_rect.x() + 50.0, sv_rect.y() + 18.0), 4.0, 4.0)
        painter.setPen(QPen(QColor("#475569"), 1.0))
        painter.drawRoundedRect(sv_rect, 4.0, 4.0)
        painter.restore()

        # 迷你色相條
        hue_rect = QRectF(522.0, 58.0, 12.0, 74.0)
        painter.save()
        hue_clip = QPainterPath()
        hue_clip.addRoundedRect(hue_rect, 3.0, 3.0)
        painter.setClipPath(hue_clip)
        h_grad = QLinearGradient(0.0, hue_rect.top(), 0.0, hue_rect.bottom())
        for stop, col_h in (
            (0.0, "#ff0000"),
            (0.17, "#ffff00"),
            (0.33, "#00ff00"),
            (0.50, "#00ffff"),
            (0.67, "#0000ff"),
            (0.83, "#ff00ff"),
            (1.0, "#ff0000"),
        ):
            h_grad.setColorAt(stop, QColor(col_h))
        painter.fillRect(hue_rect, QBrush(h_grad))
        painter.restore()
        painter.save()
        painter.setPen(QPen(QColor("#ffffff"), 1.4))
        painter.drawLine(QPointF(hue_rect.left(), hue_rect.y() + 50.0), QPointF(hue_rect.right(), hue_rect.y() + 50.0))
        painter.restore()

        # 放大當前色斜切方格 + 「擷取顏色」按鈕
        _draw_mini_split_swatch(painter, QRectF(542.0, 58.0, 60.0, 44.0), cur_color, corner_radius=6.0, tile=5.5, selected=True)
        pick_btn = QRectF(542.0, 108.0, 60.0, 24.0)
        draw_rounded_card(painter, pick_btn, "#334155", "#475569", radius=5.0, border_width=1.0)
        painter.save()
        painter.setPen(QColor("#e2e8f0"))
        painter.setFont(_make_font(8.8, bold=True))
        painter.drawText(pick_btn, Qt.AlignmentFlag.AlignCenter, t("mask_color.pick_screen_btn"))
        painter.restore()

        # 不透明度滑桿
        painter.save()
        painter.setPen(QColor("#cbd5e1"))
        painter.setFont(_make_font(9.2, bold=True))
        painter.drawText(QRectF(442.0, 146.0, 120.0, 16.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, t("mask_color.opacity"))
        painter.setPen(QColor("#f8fafc"))
        painter.drawText(QRectF(560.0, 146.0, 42.0, 16.0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{state.alpha}")
        painter.restore()

        sl_rect = QRectF(self._SLIDER_X0 - 30.0, self._SLIDER_Y - 7.0, 160.0, 14.0)
        painter.save()
        sl_clip = QPainterPath()
        sl_clip.addRoundedRect(sl_rect, 4.0, 4.0)
        painter.setClipPath(sl_clip)
        painter.fillRect(sl_rect, QColor(CHECKERBOARD_COLOR_LIGHT))
        dark = QColor(CHECKERBOARD_COLOR_DARK)
        sx = sl_rect.x()
        ci = 0
        while sx < sl_rect.right():
            painter.fillRect(QRectF(sx, sl_rect.y() + (7.0 if ci % 2 else 0.0), 5.0, 7.0), dark)
            sx += 5.0
            ci += 1
        a_grad = QLinearGradient(sl_rect.left(), 0.0, sl_rect.right(), 0.0)
        a_grad.setColorAt(0.0, QColor(0x4F, 0x46, 0xE5, 0))
        a_grad.setColorAt(1.0, QColor(0x4F, 0x46, 0xE5, 255))
        painter.fillRect(sl_rect, QBrush(a_grad))
        painter.restore()
        painter.save()
        painter.setPen(QPen(QColor("#475569"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(sl_rect, 4.0, 4.0)
        knob_x = sl_rect.left() + (state.alpha / 255.0) * sl_rect.width()
        painter.setPen(QPen(QColor("#0f172a"), 3.0))
        painter.drawLine(QPointF(knob_x, sl_rect.top() - 1.0), QPointF(knob_x, sl_rect.bottom() + 1.0))
        painter.setPen(QPen(QColor("#ffffff"), 1.6))
        painter.drawLine(QPointF(knob_x, sl_rect.top() - 1.0), QPointF(knob_x, sl_rect.bottom() + 1.0))
        painter.restore()

        # ARGB 數值欄
        hex_box = QRectF(442.0, 206.0, 160.0, 24.0)
        draw_rounded_card(painter, hex_box, "#0f172a", "#6366f1" if state.stage == 2 else "#475569", radius=4.0, border_width=1.1)
        painter.save()
        painter.setPen(QColor("#94a3b8"))
        painter.setFont(_make_font(9.0, bold=True))
        painter.drawText(QRectF(448.0, 206.0, 38.0, 24.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "ARGB")
        painter.setPen(QColor("#fef3c7" if state.similar_visible else "#f8fafc"))
        painter.setFont(_make_font(10.0, bold=True))
        painter.drawText(QRectF(488.0, 206.0, 108.0, 24.0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, cur_hex)
        painter.restore()

        # 底部半透明模式小標籤（固定顯示避免錯位）
        m_rep = QRectF(442.0, 238.0, 77.0, 20.0)
        m_ovr = QRectF(525.0, 238.0, 77.0, 20.0)
        draw_rounded_card(painter, m_rep, "#4f46e5", "#818cf8", radius=4.0, border_width=1.0)
        draw_rounded_card(painter, m_ovr, "#0f172a", "#475569", radius=4.0, border_width=1.0)
        painter.save()
        painter.setPen(QColor("#ffffff"))
        painter.setFont(_make_font(8.8, bold=True))
        painter.drawText(m_rep, Qt.AlignmentFlag.AlignCenter, t("mask_color.blend_replace"))
        painter.setPen(QColor("#cbd5e1"))
        painter.drawText(m_ovr, Qt.AlignmentFlag.AlignCenter, t("mask_color.blend_overlay"))
        painter.restore()

        # === 底部固定預留區：左側近似色警告條 + 右側取消／確定 ===
        if state.similar_visible:
            sim_bar = QRectF(246.0, 276.0, 268.0, 36.0)
            draw_rounded_card(painter, sim_bar, "#451a03", "#f59e0b", radius=6.0, border_width=1.3)
            _draw_mini_split_swatch(painter, QRectF(254.0, 285.0, 18.0, 18.0), "#994f46e5", corner_radius=3.0, tile=3.0)
            painter.save()
            painter.setPen(QColor("#fef3c7"))
            painter.setFont(_make_font(9.5, bold=True))
            painter.drawText(
                QRectF(278.0, 278.0, 174.0, 32.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "≈ #994F46E5",
            )
            painter.restore()
            use_btn = QRectF(456.0, 282.0, 52.0, 24.0)
            draw_rounded_card(painter, use_btn, "#334155", "#fbbf24", radius=4.0, border_width=1.0)
            painter.save()
            painter.setPen(QColor("#f8fafc"))
            painter.setFont(_make_font(8.8, bold=True))
            painter.drawText(use_btn, Qt.AlignmentFlag.AlignCenter, t("mask_color.use_similar_btn"))
            painter.restore()

        cancel_btn = QRectF(522.0, 282.0, 42.0, 24.0)
        ok_btn = QRectF(570.0, 282.0, 42.0, 24.0)
        draw_rounded_card(painter, cancel_btn, "#4b5563", "#6b7280", radius=4.0, border_width=1.0)
        draw_rounded_card(painter, ok_btn, "#4f46e5", "#6366f1", radius=4.0, border_width=1.0)
        painter.save()
        painter.setPen(QColor("#ffffff"))
        painter.setFont(_make_font(8.8, bold=True))
        painter.drawText(cancel_btn, Qt.AlignmentFlag.AlignCenter, t("common.cancel"))
        painter.drawText(ok_btn, Qt.AlignmentFlag.AlignCenter, t("common.ok"))
        painter.restore()

        # 游標與點擊脈衝
        cpt = QPointF(state.cursor_pos[0], state.cursor_pos[1])
        if state.click_pulse > 0.0:
            ring_r = 6.0 + 13.0 * state.click_pulse
            ring_a = int(round(220 * (1.0 - state.click_pulse)))
            ring_col = QColor(56, 189, 248, max(0, ring_a)) if state.mouse_highlight == "right" else QColor(251, 191, 36, max(0, ring_a))
            painter.save()
            painter.setPen(QPen(ring_col, 2.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(cpt, ring_r, ring_r)
            painter.restore()
        draw_cursor_pointer(painter, cpt, scale=0.98)


@dataclass(frozen=True)
class _MaskColorAdvancedAnimState:
    stage: int
    pick_scope: str  # "canvas" | "screen"
    outside_window: bool
    cursor_pos: tuple[float, float]
    drag_origin: tuple[float, float] | None
    sampled_hex: str
    active_blend: str  # "replace" | "overlay"
    format_highlight: str  # "alpha" | "opaque"


class MaskColorAdvancedIllustrationWidget(HelpIllustrationWidget):
    """遮罩色說明第 2 頁：方案 A 畫布／全螢幕吸色、半透明合成比較與格式降級規則。"""

    _PHASE_OFFSET = 0.14
    _WIN_RIGHT = 244.0
    _CANVAS_START = (108.0, 168.0)
    _CANVAS_END = (166.0, 146.0)
    _DESKTOP_TARGET = (278.0, 158.0)

    def __init__(self, parent=None):
        super().__init__(parent, cycle_sec=8.4)

    @classmethod
    def sample_state_at_cycle(cls, t_cycle: float) -> _MaskColorAdvancedAnimState:
        """依正規化週期進度 [0, 1) 回傳進階遮罩色頁動畫狀態（純函式，便於單元測試）。"""
        t_val = float(t_cycle) % 1.0
        p0 = cls._CANVAS_START
        p1 = cls._CANVAS_END
        p2 = cls._DESKTOP_TARGET

        # Stage 0 (0.00..0.38): 畫布內 1×1 含透明取色
        if t_val < 0.38:
            u = _smoothstep(t_val / 0.30) if t_val < 0.30 else 1.0
            cur = (p0[0] + (p1[0] - p0[0]) * u, p0[1] + (p1[1] - p0[1]) * u)
            return _MaskColorAdvancedAnimState(
                stage=0,
                pick_scope="canvas",
                outside_window=False,
                cursor_pos=cur,
                drag_origin=None,
                sampled_hex="#a038bdf8",
                active_blend="replace",
                format_highlight="alpha",
            )

        # Stage 1 (0.38..0.70): 按住左鍵拖出視窗外取全螢幕 RGB
        if t_val < 0.70:
            if t_val < 0.58:
                u = _smoothstep((t_val - 0.38) / 0.20)
            else:
                u = 1.0
            cur = (p1[0] + (p2[0] - p1[0]) * u, p1[1] + (p2[1] - p1[1]) * u)
            outside = cur[0] > cls._WIN_RIGHT
            return _MaskColorAdvancedAnimState(
                stage=1,
                pick_scope="screen",
                outside_window=outside,
                cursor_pos=cur,
                drag_origin=p1,
                sampled_hex="#fff97316" if outside else "#a038bdf8",
                active_blend="overlay",
                format_highlight="alpha",
            )

        # Stage 2 (0.70..0.94): 右側比較取代／疊加原圖並強調 JPG / BMP 降級純色
        if t_val < 0.94:
            blend = "replace" if t_val < 0.82 else "overlay"
            return _MaskColorAdvancedAnimState(
                stage=2,
                pick_scope="canvas",
                outside_window=False,
                cursor_pos=p1,
                drag_origin=None,
                sampled_hex="#a038bdf8",
                active_blend=blend,
                format_highlight="opaque",
            )

        # 0.94..1.00: 平順歸位至 Stage 0 起點
        u = _smoothstep((t_val - 0.94) / 0.06)
        cur = (p1[0] + (p0[0] - p1[0]) * u, p1[1] + (p0[1] - p1[1]) * u)
        return _MaskColorAdvancedAnimState(
            stage=0,
            pick_scope="canvas",
            outside_window=False,
            cursor_pos=cur,
            drag_origin=None,
            sampled_hex="#a038bdf8",
            active_blend="replace",
            format_highlight="alpha",
        )

    @classmethod
    def sample_state(cls, phase: float) -> _MaskColorAdvancedAnimState:
        """以預設靜態關鍵幀偏移回傳狀態（phase=0.0 清晰呈現畫布 1×1 放大鏡取色與雙合成比較）。"""
        return cls.sample_state_at_cycle((float(phase) + cls._PHASE_OFFSET) % 1.0)

    def _draw_blend_preview_card(
        self,
        painter: QPainter,
        rect: QRectF,
        *,
        title: str,
        desc: str,
        mode: str,
        active: bool,
    ) -> None:
        draw_rounded_card(
            painter,
            rect,
            "#1e293b" if active else "#111827",
            "#818cf8" if active else "#334155",
            radius=10.0,
            border_width=1.7 if active else 1.2,
        )
        painter.save()
        painter.setPen(QColor("#f8fafc"))
        painter.setFont(_make_font(10.5, bold=True))
        painter.drawText(
            QRectF(rect.x() + 6.0, rect.y() + 6.0, rect.width() - 12.0, 20.0),
            Qt.AlignmentFlag.AlignCenter,
            title,
        )
        painter.restore()

        img_rect = QRectF(rect.x() + 10.0, rect.y() + 30.0, rect.width() - 20.0, 74.0)
        draw_mini_landscape_image(painter, img_rect, zoom=1.0, pan_offset=(0.0, 0.0), theme="day")

        mask_rect = QRectF(img_rect.center().x(), img_rect.y(), img_rect.width() * 0.5, img_rect.height())
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(img_rect, 6.0, 6.0)
        painter.setClipPath(clip)
        if mode == "replace":
            # 忠實呈現取代原圖：移除原圖像素 -> 棋盤格 + 50% 紅色
            painter.fillRect(mask_rect, QColor(CHECKERBOARD_COLOR_LIGHT))
            dark = QColor(CHECKERBOARD_COLOR_DARK)
            tile = 6.0
            y = mask_rect.y()
            row = 0
            while y < mask_rect.bottom():
                x = mask_rect.x()
                col = 0
                while x < mask_rect.right():
                    if (row + col) % 2 == 1:
                        painter.fillRect(QRectF(x, y, tile, tile), dark)
                    x += tile
                    col += 1
                y += tile
                row += 1
            painter.fillRect(mask_rect, QColor(239, 68, 68, 128))
        else:
            # 忠實呈現疊加原圖：保留底圖細節並疊加 50% 紅色膜
            painter.fillRect(mask_rect, QColor(239, 68, 68, 128))

        painter.setPen(QPen(QColor("#f8fafc"), 1.2, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(mask_rect.left(), img_rect.top()), QPointF(mask_rect.left(), img_rect.bottom()))
        painter.restore()

        painter.save()
        painter.setPen(QPen(QColor("#475569"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(img_rect, 6.0, 6.0)
        painter.setPen(QColor("#cbd5e1"))
        painter.setFont(_make_font(9.2, bold=False))
        painter.drawText(
            QRectF(rect.x() + 6.0, rect.y() + 108.0, rect.width() - 12.0, rect.height() - 114.0),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            desc,
        )
        painter.restore()

    def draw_scene(self, painter: QPainter, phase: float) -> None:
        state = self.sample_state(phase)

        # === 左欄：方案 A 擷取顏色（畫布 1×1 含透明 + 跨視窗全螢幕） ===
        left_card = QRectF(18.0, 16.0, 308.0, 308.0)
        draw_rounded_card(
            painter,
            left_card,
            "#111827",
            "#f59e0b" if state.outside_window else ("#38bdf8" if state.stage == 0 else "#334155"),
            radius=13.0,
            border_width=1.6,
        )
        draw_step_circle(painter, QPointF(40.0, 38.0), "1", "#0284c7", radius=11.0)
        painter.save()
        painter.setPen(QColor("#f8fafc"))
        painter.setFont(_make_font(12.2, bold=True))
        painter.drawText(
            QRectF(58.0, 24.0, 252.0, 20.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t("help.page.mask_color_advanced.pick_title"),
        )
        painter.setPen(QColor("#94a3b8"))
        painter.setFont(_make_font(9.8, bold=False))
        painter.drawText(
            QRectF(58.0, 44.0, 256.0, 18.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t("help.page.mask_color_advanced.pick_subtitle"),
        )
        painter.restore()

        # 外層桌面模擬框
        desk_rect = QRectF(28.0, 68.0, 288.0, 190.0)
        draw_rounded_card(painter, desk_rect, "#090d16", "#334155", radius=10.0, border_width=1.2)

        # 右側視窗外桌面色塊
        swatches = (
            (QRectF(258.0, 86.0, 44.0, 36.0), "#10b981"),
            (QRectF(258.0, 134.0, 44.0, 48.0), "#f97316"),
            (QRectF(258.0, 194.0, 44.0, 44.0), "#a855f7"),
        )
        for sw_r, sw_hex in swatches:
            is_hit = (sw_hex == "#f97316" and state.outside_window)
            draw_rounded_card(
                painter,
                sw_r,
                sw_hex,
                "#fef3c7" if is_hit else "#334155",
                radius=6.0,
                border_width=2.0 if is_hit else 1.0,
            )

        # 內層 App 視窗框
        win_rect = QRectF(36.0, 80.0, self._WIN_RIGHT - 36.0, 168.0)
        win_border = "#f59e0b" if state.outside_window else "#38bdf8"
        painter.save()
        painter.setPen(
            QPen(
                QColor(win_border),
                1.8,
                Qt.PenStyle.DashLine if state.outside_window else Qt.PenStyle.SolidLine,
            )
        )
        painter.setBrush(QColor("#0f172a"))
        painter.drawRoundedRect(win_rect, 8.0, 8.0)
        painter.restore()

        canvas_rect = QRectF(win_rect.x() + 8.0, win_rect.y() + 20.0, win_rect.width() - 16.0, win_rect.height() - 28.0)
        draw_mini_landscape_image(painter, canvas_rect, zoom=1.0, pan_offset=(0.0, 0.0), theme="day")

        # 視窗標題點點
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        for i, dc in enumerate(("#ef4444", "#f59e0b", "#22c55e")):
            painter.setBrush(QColor(dc))
            painter.drawEllipse(QPointF(win_rect.x() + 12.0 + i * 9.0, win_rect.y() + 10.0), 2.5, 2.5)
        painter.restore()

        # 跨窗拖曳軌跡箭頭
        cpt = QPointF(state.cursor_pos[0], state.cursor_pos[1])
        if state.drag_origin is not None:
            orig = QPointF(state.drag_origin[0], state.drag_origin[1])
            draw_arrow(painter, orig, cpt, "#fbbf24", width=2.2, head_size=7.0, dashed=True)
            painter.save()
            painter.setPen(QPen(QColor("#fbbf24"), 1.6))
            painter.setBrush(QColor("#0f172a"))
            painter.drawEllipse(orig, 4.0, 4.0)
            painter.restore()

        # 十字準星游標
        draw_crosshair_cursor(painter, cpt, scale=1.05)

        # 迷你 5×5 放大鏡氣泡（中心 1×1 白框 + 斜切色塊 + #AARRGGBB）
        pop_w, pop_h = 98.0, 50.0
        pop_x = cpt.x() + 12.0
        if pop_x + pop_w > desk_rect.right() - 4.0:
            pop_x = cpt.x() - pop_w - 12.0
        pop_y = max(desk_rect.top() + 4.0, min(cpt.y() - pop_h - 8.0, desk_rect.bottom() - pop_h - 4.0))
        pop_rect = QRectF(pop_x, pop_y, pop_w, pop_h)
        draw_rounded_card(painter, pop_rect, QColor(15, 23, 42, 240), win_border, radius=7.0, border_width=1.4)

        grid_x, grid_y, cell = pop_rect.x() + 6.0, pop_rect.y() + 6.0, 7.6
        sample_q = QColor(state.sampled_hex)
        for gy in range(5):
            for gx in range(5):
                cr = QRectF(grid_x + gx * cell, grid_y + gy * cell, cell, cell)
                if state.outside_window:
                    bg = QColor("#f97316") if gx >= 1 else QColor("#090d16")
                else:
                    bg = QColor("#38bdf8") if (gx + gy) >= 3 else QColor("#0ea5e9")
                painter.fillRect(cr, bg)
                if gx == 2 and gy == 2:
                    painter.save()
                    painter.setPen(QPen(QColor("#ffffff"), 1.3))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRect(cr)
                    painter.restore()
        _draw_mini_split_swatch(painter, QRectF(grid_x + 43.0, grid_y + 1.0, 18.0, 18.0), sample_q, corner_radius=3.0, tile=3.0)
        painter.save()
        painter.setPen(QColor("#f8fafc"))
        painter.setFont(_make_font(7.8, bold=True))
        painter.drawText(
            QRectF(grid_x + 41.0, grid_y + 21.0, 48.0, 16.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            state.sampled_hex.upper(),
        )
        painter.restore()

        # 左欄底部取色狀態條
        status_rect = QRectF(28.0, 266.0, 288.0, 48.0)
        draw_rounded_card(painter, status_rect, "#0f172a", win_border, radius=8.0, border_width=1.2)
        mode_key = (
            "help.page.mask_color_advanced.screen_mode"
            if state.outside_window
            else "help.page.mask_color_advanced.canvas_mode"
        )
        painter.save()
        painter.setPen(QColor("#fde68a" if state.outside_window else "#7dd3fc"))
        painter.setFont(_make_font(10.0, bold=True))
        painter.drawText(
            QRectF(status_rect.x() + 10.0, status_rect.y() + 6.0, status_rect.width() - 20.0, 20.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t(mode_key),
        )
        painter.setPen(QColor("#94a3b8"))
        painter.setFont(_make_font(9.2, bold=False))
        painter.drawText(
            QRectF(status_rect.x() + 10.0, status_rect.y() + 24.0, status_rect.width() - 20.0, 18.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t("help.page.mask_color_advanced.cancel_hint"),
        )
        painter.restore()

        # === 右欄：半透明合成比較 + 輸出格式規則 ===
        right_card = QRectF(338.0, 16.0, 284.0, 308.0)
        draw_rounded_card(painter, right_card, "#111827", "#334155", radius=13.0, border_width=1.5)
        draw_step_circle(painter, QPointF(360.0, 38.0), "2", "#4f46e5", radius=11.0)
        painter.save()
        painter.setPen(QColor("#f8fafc"))
        painter.setFont(_make_font(12.2, bold=True))
        painter.drawText(
            QRectF(378.0, 24.0, 232.0, 28.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t("help.page.mask_color_advanced.blend_title"),
        )
        painter.restore()

        self._draw_blend_preview_card(
            painter,
            QRectF(348.0, 66.0, 126.0, 148.0),
            title=t("mask_color.blend_replace"),
            desc=t("help.page.mask_color_advanced.replace_desc"),
            mode="replace",
            active=(state.active_blend == "replace"),
        )
        self._draw_blend_preview_card(
            painter,
            QRectF(486.0, 66.0, 126.0, 148.0),
            title=t("mask_color.blend_overlay"),
            desc=t("help.page.mask_color_advanced.overlay_desc"),
            mode="overlay",
            active=(state.active_blend == "overlay"),
        )

        # 下半部輸出格式規則卡
        fmt_card = QRectF(348.0, 224.0, 264.0, 90.0)
        draw_rounded_card(
            painter,
            fmt_card,
            "#0f172a",
            "#f59e0b" if state.format_highlight == "opaque" else "#10b981",
            radius=10.0,
            border_width=1.5,
        )

        # PNG / WEBP 列
        png_row = QRectF(356.0, 232.0, 248.0, 32.0)
        draw_rounded_card(painter, png_row, "#064e3b", "#10b981", radius=6.0, border_width=1.0)
        _draw_mini_split_swatch(painter, QRectF(363.0, 239.0, 18.0, 18.0), "#80ef4444", corner_radius=3.0, tile=3.0)
        painter.save()
        painter.setPen(QColor("#a7f3d0"))
        painter.setFont(_make_font(9.5, bold=True))
        painter.drawText(QRectF(387.0, 232.0, 68.0, 32.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "PNG / WEBP")
        painter.setPen(QColor("#ecfdf5"))
        painter.setFont(_make_font(9.5, bold=False))
        painter.drawText(
            QRectF(456.0, 232.0, 142.0, 32.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            t("help.page.mask_color_advanced.format_alpha"),
        )
        painter.restore()

        # JPG / BMP 列
        jpg_row = QRectF(356.0, 272.0, 248.0, 34.0)
        draw_rounded_card(
            painter,
            jpg_row,
            "#451a03" if state.format_highlight == "opaque" else "#1e293b",
            "#f59e0b" if state.format_highlight == "opaque" else "#475569",
            radius=6.0,
            border_width=1.2 if state.format_highlight == "opaque" else 1.0,
        )
        _draw_mini_split_swatch(painter, QRectF(363.0, 280.0, 14.0, 18.0), "#80ef4444", corner_radius=2.5, tile=2.6)
        draw_arrow(painter, QPointF(379.0, 289.0), QPointF(391.0, 289.0), "#fbbf24", width=1.6, head_size=5.0)
        painter.save()
        painter.setPen(QPen(QColor("#475569"), 0.9))
        painter.setBrush(QColor("#ef4444"))
        painter.drawRoundedRect(QRectF(393.0, 280.0, 14.0, 18.0), 2.5, 2.5)
        painter.setPen(QColor("#fde68a"))
        painter.setFont(_make_font(9.5, bold=True))
        painter.drawText(QRectF(411.0, 272.0, 62.0, 34.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "JPG / BMP")
        painter.setPen(QColor("#fef3c7"))
        painter.setFont(_make_font(9.0, bold=False))
        painter.drawText(
            QRectF(472.0, 272.0, 128.0, 34.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap,
            t("help.page.mask_color_advanced.format_opaque"),
        )
        painter.restore()
