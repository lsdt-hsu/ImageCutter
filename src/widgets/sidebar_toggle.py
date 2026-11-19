from PyQt6.QtWidgets import QPushButton
from PyQt6.QtGui import QPainter, QPen, QColor, QPainterPath
from PyQt6.QtCore import Qt, QRectF


class SidebarToggleButton(QPushButton):
    """工具列側邊欄開關按鈕，繪製類似 IDE 的左／右側邊欄向量圖示。"""

    def __init__(self, side: str = "left", parent=None):
        super().__init__(parent)
        self.side = side  # "left" or "right"
        self.setObjectName("SidebarToggleButton")
        self.setCheckable(True)
        self.setChecked(True)
        self.setFixedSize(30, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, event):
        super().paintEvent(event)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        checked = self.isChecked()
        hovered = self.underMouse()

        if checked:
            stroke_color = QColor("#e2e8f0") if hovered else QColor("#cbd5e1")
            fill_color = QColor("#e2e8f0") if hovered else QColor("#cbd5e1")
        else:
            stroke_color = QColor("#e2e8f0") if hovered else QColor("#94a3b8")
            fill_color = None

        # 外框尺寸 (18 x 14 置中於 30 x 30 按鈕內)
        icon_w = 18.0
        icon_h = 14.0
        x = (self.width() - icon_w) / 2.0
        y = (self.height() - icon_h) / 2.0
        outer_rect = QRectF(x, y, icon_w, icon_h)
        radius = 2.5
        pane_w = 6.0

        # 展開狀態時填滿對應側的窗格（裁切於圓角外框內）
        if fill_color is not None:
            clip_path = QPainterPath()
            clip_path.addRoundedRect(outer_rect, radius, radius)
            painter.save()
            painter.setClipPath(clip_path)
            if self.side == "left":
                pane_rect = QRectF(x, y, pane_w, icon_h)
            else:
                pane_rect = QRectF(x + icon_w - pane_w, y, pane_w, icon_h)
            painter.fillRect(pane_rect, fill_color)
            painter.restore()

        # 繪製外框與內部分隔線
        pen = QPen(stroke_color, 1.5)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(outer_rect, radius, radius)

        div_x = x + pane_w if self.side == "left" else x + icon_w - pane_w
        painter.drawLine(int(round(div_x)), int(round(y)), int(round(div_x)), int(round(y + icon_h)))
        painter.end()
