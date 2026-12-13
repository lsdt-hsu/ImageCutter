from PyQt6.QtWidgets import QPushButton
from PyQt6.QtGui import QPainter, QPen, QColor, QBrush, QPainterPath
from PyQt6.QtCore import Qt, QPointF


class HelpButton(QPushButton):
    """工具列使用說明按鈕，以向量幾何繪製圓框問號圖示。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._compact_mode = False
        self.setObjectName("btn_help")
        self.setFixedSize(30, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_compact_mode(self, compact: bool) -> None:
        self._compact_mode = bool(compact)
        if self._compact_mode:
            self.setFixedSize(24, 24)
        else:
            self.setFixedSize(30, 30)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if not self.isEnabled():
            color = QColor("#64748b")
        elif self.underMouse():
            color = QColor("#ffffff")
        else:
            color = QColor("#e2e8f0")

        scale = 0.82 if self._compact_mode else 1.0
        painter.translate(self.width() / 2.0, self.height() / 2.0)
        painter.scale(scale, scale)

        # 圓形外框
        circle_pen = QPen(color, 1.65, Qt.PenStyle.SolidLine)
        painter.setPen(circle_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(0.0, 0.0), 8.5, 8.5)

        # 幾何問號弧線
        q_pen = QPen(
            color,
            1.95,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(q_pen)
        q_path = QPainterPath()
        q_path.moveTo(-2.6, -2.5)
        q_path.cubicTo(-2.6, -5.3, 2.9, -5.3, 2.9, -2.2)
        q_path.cubicTo(2.9, -0.3, 0.0, -0.1, 0.0, 1.9)
        painter.drawPath(q_path)

        # 問號圓點
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawEllipse(QPointF(0.0, 4.9), 1.2, 1.2)
        painter.end()
