import math
from typing import Optional
from PyQt6.QtWidgets import QWidget, QToolTip
from PyQt6.QtGui import QPainter, QPainterPath, QColor, QPen, QBrush, QCursor, QPolygonF
from PyQt6.QtCore import Qt, QPoint, QPointF, QRectF, pyqtSignal

from src.cutters import create_default_cutter_registry
from src.cutters.base import Cutter


class RadialMenuWidget(QWidget):
    """
    點擊式動態環形選單（僅顯示 Icon，游標停留時顯示浮動文字提示）：
    - 正上固定為「框選範圍 (`select_box`)」
    - 依註冊順序順時針排列各裁切器
    - 左下（緊鄰復原下方）為「重做 (`redo`)」
    - 左上固定為「復原 (`undo`)」
    - 中心圓：取消關閉
    """
    action_selected = pyqtSignal(str)

    OUTER_RADIUS = 88
    INNER_RADIUS = 26
    PADDING = 14

    def __init__(self, cutters: Optional[list[Cutter]] = None, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        self._compact_mode = False
        self._outer_radius = self.OUTER_RADIUS
        self._inner_radius = self.INNER_RADIUS
        self._padding = self.PADDING
        self._icon_scale = 1.0

        size = (self._outer_radius + self._padding) * 2
        self.setFixedSize(size, size)

        self._hovered_id = None  # sector id, 'center', or None
        self._disabled_ids = {}  # id -> reason string
        self.sectors: list[dict] = []

        cutter_list = cutters if cutters is not None else create_default_cutter_registry().all_cutters()
        self.set_cutters(cutter_list)

    def set_cutters(self, cutters: list[Cutter]):
        """依目前裁切器清單動態重建扇區幾何與 Icon 繪製器。"""
        entries: list[dict] = [
            {
                'id': 'select_box',
                'label': '框選範圍',
                'accent': QColor('#4f46e5'),
                'cutter': None,
            }
        ]
        for cutter in cutters:
            entries.append(
                {
                    'id': cutter.cutter_id,
                    'label': cutter.display_name,
                    'accent': QColor(cutter.menu_accent_hex),
                    'cutter': cutter,
                }
            )
        entries.append(
            {
                'id': 'redo',
                'label': '重做 (Redo)',
                'accent': QColor('#4f46e5'),
                'cutter': None,
            }
        )
        entries.append(
            {
                'id': 'undo',
                'label': '復原 (Undo)',
                'accent': QColor('#4f46e5'),
                'cutter': None,
            }
        )

        count = len(entries)
        span_deg = 360.0 / count
        built: list[dict] = []
        for idx, entry in enumerate(entries):
            mid_deg = (90.0 - idx * span_deg) % 360.0
            start_deg = (mid_deg - span_deg / 2.0) % 360.0
            built.append(
                {
                    **entry,
                    'start_deg': start_deg,
                    'span_deg': span_deg,
                    'mid_deg': mid_deg,
                }
            )
        self.sectors = built
        self._hovered_id = None
        self.update()

    def set_compact_mode(self, compact: bool) -> None:
        self._compact_mode = bool(compact)
        if not self._compact_mode:
            self._apply_geometry_for_bounds(None)

    def _apply_geometry_for_bounds(self, bounds_rect) -> None:
        if self._compact_mode and bounds_rect is not None and bounds_rect.isValid():
            min_dim = min(bounds_rect.width(), bounds_rect.height())
            scale = max(0.66, min(1.0, min_dim / 560.0))
        else:
            scale = 1.0

        self._outer_radius = int(round(self.OUTER_RADIUS * scale))
        self._inner_radius = max(16, int(round(self.INNER_RADIUS * scale)))
        self._padding = max(8, int(round(self.PADDING * scale)))
        self._icon_scale = scale

        size = (self._outer_radius + self._padding) * 2
        self.setFixedSize(size, size)

    def show_at(self, global_pos: QPoint, bounds_rect=None, disabled_ids=None):
        """在指定全域座標彈出環形選單，並確保不超出 bounds_rect。"""
        self._apply_geometry_for_bounds(bounds_rect)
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

        if dist <= self._inner_radius:
            return 'center'
        if dist > self._outer_radius:
            return None

        angle = math.degrees(math.atan2(dy, dx))
        if angle < 0:
            angle += 360.0

        for sector in self.sectors:
            rel = (angle - sector['start_deg']) % 360.0
            if rel < sector['span_deg']:
                return sector['id']
        return None

    def _get_tooltip_for(self, target_id):
        if target_id == 'center':
            return '關閉選單'
        for s in self.sectors:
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
        r_out = float(self._outer_radius)
        r_in = float(self._inner_radius)

        # 外層柔和陰影圈
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 95))
        painter.drawEllipse(QPointF(cx, cy + 2), r_out + 4, r_out + 4)

        outer_rect = QRectF(cx - r_out, cy - r_out, r_out * 2, r_out * 2)
        inner_rect = QRectF(cx - r_in, cy - r_in, r_in * 2, r_in * 2)

        # 繪製各扇區
        for sector in self.sectors:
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

            # 繪製扇區中央的向量 Icon
            mid_rad = math.radians(sector['mid_deg'])
            icon_r = (r_in + r_out) / 2.0
            ix = cx + icon_r * math.cos(mid_rad)
            iy = cy - icon_r * math.sin(mid_rad)
            painter.save()
            painter.translate(ix, iy)
            painter.scale(self._icon_scale, self._icon_scale)
            self._draw_sector_icon(painter, sector, 0.0, 0.0, icon_color)
            painter.restore()

        # 繪製中心取消圓
        center_hover = (self._hovered_id == 'center')
        painter.setBrush(QColor(51, 65, 85, 245) if center_hover else QColor(15, 23, 42, 245))
        painter.setPen(QPen(QColor(148, 163, 184, 220) if center_hover else QColor(71, 85, 105, 220), 1.5))
        painter.drawEllipse(QPointF(cx, cy), r_in - 1.5, r_in - 1.5)

        # 中心 X 符號
        x_pen = QPen(QColor(248, 250, 252) if center_hover else QColor(148, 163, 184), 2.0,
                     Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(x_pen)
        d = 6.5 * self._icon_scale
        painter.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
        painter.drawLine(QPointF(cx + d, cy - d), QPointF(cx - d, cy + d))

        painter.end()

    def _draw_sector_icon(self, painter: QPainter, sector: dict, cx: float, cy: float, color: QColor):
        cutter: Optional[Cutter] = sector.get('cutter')
        if cutter is not None:
            cutter.draw_menu_icon(painter, cx, cy, color)
            return

        sid = sector['id']
        painter.save()
        if sid == 'select_box':
            # 虛線方框
            pen = QPen(color, 2.2, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            pen.setDashPattern([3.5, 3.0])
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(cx - 11, cy - 9, 22, 18))

        elif sid == 'redo':
            # 常見的 Redo 圖示（順時針彎曲前進箭頭，與 Undo 水平鏡像）
            pen = QPen(color, 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)

            path = QPainterPath()
            path.moveTo(cx + 9.5, cy - 4.5)
            path.lineTo(cx - 2.5, cy - 4.5)
            arc_rect = QRectF(cx - 9.0, cy - 4.5, 13.0, 13.0)
            path.arcTo(arc_rect, 90, 180)
            path.lineTo(cx + 6.0, cy + 8.5)
            painter.drawPath(path)

            arrow = QPolygonF([
                QPointF(cx + 11.5, cy - 4.5),
                QPointF(cx + 5.5, cy - 9.2),
                QPointF(cx + 5.5, cy + 0.2),
            ])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(color))
            painter.drawPolygon(arrow)

        elif sid == 'undo':
            # 常見的 Undo 圖示（逆時針彎曲返回箭頭）
            pen = QPen(color, 2.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)

            path = QPainterPath()
            path.moveTo(cx - 9.5, cy - 4.5)
            path.lineTo(cx + 2.5, cy - 4.5)
            arc_rect = QRectF(cx - 4.0, cy - 4.5, 13.0, 13.0)
            path.arcTo(arc_rect, 90, -180)
            path.lineTo(cx - 6.0, cy + 8.5)
            painter.drawPath(path)

            arrow = QPolygonF([
                QPointF(cx - 11.5, cy - 4.5),
                QPointF(cx - 5.5, cy - 9.2),
                QPointF(cx - 5.5, cy + 0.2),
            ])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(color))
            painter.drawPolygon(arrow)

        painter.restore()
