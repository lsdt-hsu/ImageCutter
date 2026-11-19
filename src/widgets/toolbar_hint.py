from PyQt6.QtWidgets import QWidget, QHBoxLayout, QLabel
from PyQt6.QtGui import QPainter, QColor, QPen, QBrush, QPainterPath
from PyQt6.QtCore import Qt, QRectF


class MouseButtonIcon(QWidget):
    """繪製簡潔的滑鼠示意小圖示，可高亮左鍵或右鍵。"""
    def __init__(self, highlight='right', parent=None):
        super().__init__(parent)
        self._highlight = highlight  # 'left', 'right', or 'none'
        self.setFixedSize(16, 22)

    def set_highlight(self, highlight: str):
        if self._highlight != highlight:
            self._highlight = highlight
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        body = QRectF(1.5, 1.5, 13.0, 19.0)
        radius = 6.2

        # 滑鼠底色
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#0f172a'))
        painter.drawRoundedRect(body, radius, radius)

        # 高亮左鍵或右鍵上半部
        if self._highlight in ('left', 'right'):
            clip_path = QPainterPath()
            clip_path.addRoundedRect(body, radius, radius)
            painter.save()
            painter.setClipPath(clip_path)
            if self._highlight == 'left':
                hi_rect = QRectF(1.5, 1.5, 6.5, 9.0)
                hi_color = QColor('#6366f1')
            else:
                hi_rect = QRectF(8.0, 1.5, 6.5, 9.0)
                hi_color = QColor('#f59e0b')
            painter.fillRect(hi_rect, hi_color)
            painter.restore()

        # 滑鼠外框與分線
        pen = QPen(QColor('#cbd5e1'), 1.3)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(body, radius, radius)
        # 水平按鍵分界線
        painter.drawLine(2, 10, 14, 10)
        # 垂直左右鍵分界線
        painter.drawLine(8, 2, 8, 10)

        painter.end()


class OperationHintWidget(QWidget):
    """工具列動態操作提示區：依當前模式與滑鼠位置即時顯示操作提示。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 0, 6, 0)
        layout.setSpacing(6)

        # 模式徽章（作業模式時顯示）
        self.lbl_badge = QLabel("")
        self.lbl_badge.setObjectName("ModeBadgeLabel")
        self.lbl_badge.hide()
        layout.addWidget(self.lbl_badge)

        # 第一組提示（左鍵提示，視模式顯示）
        self.icon_left = MouseButtonIcon(highlight='left')
        self.lbl_left = QLabel("")
        self.lbl_left.setObjectName("HintTextLabel")
        layout.addWidget(self.icon_left)
        layout.addWidget(self.lbl_left)

        # 分隔符
        self.lbl_sep = QLabel("｜")
        self.lbl_sep.setObjectName("HintSepLabel")
        layout.addWidget(self.lbl_sep)

        # 第二組提示（右鍵提示）
        self.icon_right = MouseButtonIcon(highlight='right')
        self.lbl_right = QLabel("")
        self.lbl_right.setObjectName("HintTextLabel")
        layout.addWidget(self.icon_right)
        layout.addWidget(self.lbl_right)

        self.set_normal_hint()

    def _set_left_group_visible(self, visible: bool):
        self.icon_left.setVisible(visible)
        self.lbl_left.setVisible(visible)
        self.lbl_sep.setVisible(visible)

    def set_normal_hint(self):
        self.lbl_badge.hide()
        self._set_left_group_visible(False)
        self.lbl_right.setText("→ 環形選單")

    def set_hover_yellow_edge_hint(self):
        self.lbl_badge.hide()
        self._set_left_group_visible(True)
        self.lbl_left.setText("拖曳微調")
        self.lbl_right.setText("→ 移除框選")

    def set_mode_hint(self, badge_text: str, left_text: str, right_text: str = "→ 返回", accent: str = "amber"):
        self.lbl_badge.setText(badge_text)
        if accent == "indigo":
            self.lbl_badge.setStyleSheet(
                "background-color: #4f46e5; color: #ffffff; border-radius: 4px;"
                "padding: 2px 8px; font-size: 12px; font-weight: 700;"
            )
        else:
            self.lbl_badge.setStyleSheet(
                "background-color: #d97706; color: #ffffff; border-radius: 4px;"
                "padding: 2px 8px; font-size: 12px; font-weight: 700;"
            )
        self.lbl_badge.show()
        self._set_left_group_visible(bool(left_text))
        self.lbl_left.setText(left_text)
        self.lbl_right.setText(right_text)
