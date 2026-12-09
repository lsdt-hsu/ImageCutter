import math
from PyQt6.QtWidgets import QWidget, QToolTip
from PyQt6.QtGui import QPainter, QPainterPath, QColor, QPen, QBrush, QCursor, QPolygonF
from PyQt6.QtCore import Qt, QPoint, QPointF, QRectF, pyqtSignal


class RadialMenuWidget(QWidget):
    """
    點擊式 5 格環形選單（僅顯示 Icon，游標停留時顯示浮動文字提示）：
    - 正上 (54°~126°)：框選範圍（虛線方框）
    - 右上 (-18°~54°)：一刀切（剪刀／斜切線）
    - 右下 (270°~342°)：多邊形裁切（多邊形＋頂點）
    - 左下 (198°~270°)：方塊遮罩（實心方塊）
    - 左上 (126°~198°)：復原 Undo（逆時針彎曲返回箭頭）
    - 中心圓：取消關閉
    """
    action_selected = pyqtSignal(str)

    OUTER_RADIUS = 88
    INNER_RADIUS = 26
    PADDING = 14

    SECTORS = [
        {
            'id': 'select_box',
            'label': '框選範圍',
            'start_deg': 54,
            'span_deg': 72,
            'mid_deg': 90,
            'accent': QColor('#4f46e5'),
        },
        {
            'id': 'one_cut',
            'label': '一刀切',
            'start_deg': -18,
            'span_deg': 72,
            'mid_deg': 18,
            'accent': QColor('#d97706'),
        },
        {
            'id': 'polygon_mask',
            'label': '多邊形裁切',
            'start_deg': 270,
            'span_deg': 72,
            'mid_deg': 306,
            'accent': QColor('#d97706'),
        },
        {
            'id': 'rect_mask',
            'label': '方塊遮罩',
            'start_deg': 198,
            'span_deg': 72,
            'mid_deg': 234,
            'accent': QColor('#d97706'),
        },
        {
            'id': 'undo',
            'label': '復原 (Undo)',
            'start_deg': 126,
            'span_deg': 72,
            'mid_deg': 162,
            'accent': QColor('#4f46e5'),
        },
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        size = (self.OUTER_RADIUS + self.PADDING) * 2
        self.setFixedSize(size, size)

        self._hovered_id = None  # sector id, 'center', or None
        self._disabled_ids = {}  # id -> reason string

    def show_at(self, global_pos: QPoint, bounds_rect=None, disabled_ids=None):
        """在指定全域座標彈出環形選單，並確保不超出 bounds_rect。"""
        self._disabled_ids = dict(disabled_ids) if disabled_ids else {}
        self._hovered_id = None
        QToolTip.hideText()

        half = self.width() // 2
        x = global_pos.x() - half
        y = global_pos.y() - half

        if bounds_rect is not None and bounds_rect.isValid():
            margin = 6
            min_x = bounds_rect.left() + margin
            max_x = bounds_rect.right() - self.width() - margin
            min_y = bounds_rect.top() + margin
            max_y = bounds_rect.bottom() - self.height() - margin
            if max_x >= min_x:
                x = max(min_x, min(x, max_x))
            if max_y >= min_y:
                y = max(min_y, min(y, max_y))

        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self._update_hover(self.mapFromGlobal(QCursor.pos()))

    def _hit_test(self, pos: QPointF):
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        dx = pos.x() - cx
        dy = -(pos.y() - cy)  # 轉為標準數學座標系（Y 向上為正）
        dist = math.hypot(dx, dy)

        if dist <= self.INNER_RADIUS:
            return 'center'
        if dist > self.OUTER_RADIUS:
            return None

        angle = math.degrees(math.atan2(dy, dx))
        if angle < 0:
            angle += 360.0

        for sector in self.SECTORS:
            rel = (angle - sector['start_deg']) % 360.0
            if rel < sector['span_deg']:
                return sector['id']
        return None

    def _get_tooltip_for(self, target_id):
        if target_id == 'center':
            return '關閉選單'
        for s in self.SECTORS:
            if s['id'] == target_id:
                if target_id in self._disabled_ids:
                    reason = self._disabled_ids[target_id]
                    return f"{s['label']}（{reason}）" if reason else s['label']
                return s['label']
        return ''

    def _update_hover(self, pos: QPointF):
        new_hover = self._hit_test(pos)
        if new_hover != self._hovered_id:
            self._hovered_id = new_hover
            if new_hover is None:
                self.setCursor(Qt.CursorShape.ArrowCursor)
                QToolTip.hideText()
            else:
                if new_hover in self._disabled_ids:
                    self.setCursor(Qt.CursorShape.ForbiddenCursor)
                else:
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                tip = self._get_tooltip_for(new_hover)
                if tip:
                    QToolTip.showText(QCursor.pos(), tip, self)
            self.update()
        elif new_hover is not None:
            tip = self._get_tooltip_for(new_hover)
            if tip:
                QToolTip.showText(QCursor.pos(), tip, self)

    def mouseMoveEvent(self, event):
        self._update_hover(event.position())
        event.accept()

    def leaveEvent(self, event):
        self._hovered_id = None
        QToolTip.hideText()
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            QToolTip.hideText()
            self.close()
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            target = self._hit_test(event.position())
            if target is None or target == 'center':
                QToolTip.hideText()
                self.close()
                event.accept()
                return
            if target in self._disabled_ids:
                event.accept()
                return
            QToolTip.hideText()
            self.close()
            self.action_selected.emit(target)
            event.accept()
            return

        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            QToolTip.hideText()
            self.close()
            event.accept()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event):
        QToolTip.hideText()
        super().hideEvent(event)

    # --- Painting ---

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r_out = float(self.OUTER_RADIUS)
        r_in = float(self.INNER_RADIUS)

        # 外層柔和陰影圈
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 95))
        painter.drawEllipse(QPointF(cx, cy + 2), r_out + 4, r_out + 4)

        outer_rect = QRectF(cx - r_out, cy - r_out, r_out * 2, r_out * 2)
        inner_rect = QRectF(cx - r_in, cy - r_in, r_in * 2, r_in * 2)

        # 繪製 4 個扇區
        for sector in self.SECTORS:
            sid = sector['id']
            is_disabled = sid in self._disabled_ids
            is_hovered = (self._hovered_id == sid) and not is_disabled

            start = sector['start_deg']
            span = sector['span_deg']

            path = QPainterPath()
            start_rad = math.radians(start)
            end_rad = math.radians(start + span)
            path.moveTo(cx + r_in * math.cos(start_rad), cy - r_in * math.sin(start_rad))
            path.lineTo(cx + r_out * math.cos(start_rad), cy - r_out * math.sin(start_rad))
            path.arcTo(outer_rect, start, span)
            path.lineTo(cx + r_in * math.cos(end_rad), cy - r_in * math.sin(end_rad))
            path.arcTo(inner_rect, start + span, -span)
            path.closeSubpath()

            if is_disabled:
                fill_color = QColor(15, 23, 42, 230)
                border_color = QColor(51, 65, 85, 200)
                icon_color = QColor(100, 116, 139, 170)
            elif is_hovered:
                fill_color = QColor(sector['accent'])
                fill_color.setAlpha(245)
                border_color = QColor(226, 232, 240, 220)
                icon_color = QColor(255, 255, 255)
            else:
                fill_color = QColor(30, 41, 59, 238)
                border_color = QColor(71, 85, 105, 220)
                icon_color = QColor(226, 232, 240)

            painter.setBrush(QBrush(fill_color))
            painter.setPen(QPen(border_color, 1.5))
            painter.drawPath(path)

            # 繪製扇區中央的矢量 Icon
            mid_rad = math.radians(sector['mid_deg'])
            icon_r = (r_in + r_out) / 2.0
            ix = cx + icon_r * math.cos(mid_rad)
            iy = cy - icon_r * math.sin(mid_rad)
            self._draw_sector_icon(painter, sid, ix, iy, icon_color)

        # 繪製中心取消圓
        center_hover = (self._hovered_id == 'center')
        painter.setBrush(QColor(51, 65, 85, 245) if center_hover else QColor(15, 23, 42, 245))
        painter.setPen(QPen(QColor(148, 163, 184, 220) if center_hover else QColor(71, 85, 105, 220), 1.5))
        painter.drawEllipse(QPointF(cx, cy), r_in - 1.5, r_in - 1.5)

        # 中心 X 符號
        x_pen = QPen(QColor(248, 250, 252) if center_hover else QColor(148, 163, 184), 2.0,
                     Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(x_pen)
        d = 6.5
        painter.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
        painter.drawLine(QPointF(cx + d, cy - d), QPointF(cx - d, cy + d))

        painter.end()

    def _draw_sector_icon(self, painter: QPainter, sid: str, cx: float, cy: float, color: QColor):
        painter.save()
        if sid == 'select_box':
            # 虛線方框
            pen = QPen(color, 2.2, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            pen.setDashPattern([3.5, 3.0])
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(cx - 11, cy - 9, 22, 18))

        elif sid == 'rect_mask':
            # 實心方塊
            painter.setPen(QPen(color, 1.5))
            painter.setBrush(QBrush(color))
            painter.drawRoundedRect(QRectF(cx - 10, cy - 10, 20, 20), 2.5, 2.5)

        elif sid == 'polygon_mask':
            # 多邊形輪廓＋頂點圓點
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

        elif sid == 'one_cut':
            # 剪刀／一刀切（雙環 + 交叉刀刃 + 虛線切痕）
            pen = QPen(color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            # 兩個指環（左下）
            painter.drawEllipse(QPointF(cx - 7.5, cy - 5.5), 3.6, 3.6)
            painter.drawEllipse(QPointF(cx - 7.5, cy + 5.5), 3.6, 3.6)
            # 交叉刀刃（向右延伸）
            painter.drawLine(QPointF(cx - 4.2, cy - 4.0), QPointF(cx + 10.5, cy + 5.5))
            painter.drawLine(QPointF(cx - 4.2, cy + 4.0), QPointF(cx + 10.5, cy - 5.5))

        elif sid == 'undo':
            # 常見的 Undo 圖示（逆時針彎曲返回箭頭）
            pen = QPen(color, 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)

            path = QPainterPath()
            # 從左上箭頭起點向右橫移，再順圓弧向下繞回左側
            path.moveTo(cx - 9.5, cy - 4.5)
            path.lineTo(cx + 2.5, cy - 4.5)
            # 右側半圓彎曲向下 (cx+2.5, cy-4.5) -> (cx+2.5, cy+8.5)
            arc_rect = QRectF(cx - 4.0, cy - 4.5, 13.0, 13.0)
            path.arcTo(arc_rect, 90, -180)
            path.lineTo(cx - 6.0, cy + 8.5)
            painter.drawPath(path)

            # 左上箭頭尖端
            arrow = QPolygonF([
                QPointF(cx - 11.5, cy - 4.5),
                QPointF(cx - 5.5, cy - 9.2),
                QPointF(cx - 5.5, cy + 0.2),
            ])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(color))
            painter.drawPolygon(arrow)

        painter.restore()
