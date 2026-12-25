from PyQt6.QtWidgets import QWidget, QHBoxLayout, QLabel, QSizePolicy
from PyQt6.QtGui import QPainter, QColor, QPen, QPainterPath
from PyQt6.QtCore import Qt, QRectF, QSize

from src.i18n import t


class MouseButtonIcon(QWidget):
    """繪製簡潔的滑鼠示意小圖示，可高亮左鍵或右鍵。"""

    def __init__(self, highlight='right', parent=None):
        super().__init__(parent)
        self._highlight = highlight  # 'left', 'right', or 'none'
        self._compact_mode = False
        self.setFixedSize(16, 22)

    def set_compact_mode(self, compact: bool) -> None:
        self._compact_mode = bool(compact)
        if self._compact_mode:
            self.setFixedSize(14, 18)
        else:
            self.setFixedSize(16, 22)
        self.update()

    def set_highlight(self, highlight: str):
        if self._highlight != highlight:
            self._highlight = highlight
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        sx = w / 16.0
        sy = h / 22.0

        body = QRectF(1.5 * sx, 1.5 * sy, 13.0 * sx, 19.0 * sy)
        radius = 6.2 * min(sx, sy)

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
                hi_rect = QRectF(1.5 * sx, 1.5 * sy, 6.5 * sx, 9.0 * sy)
            else:
                hi_rect = QRectF(8.0 * sx, 1.5 * sy, 6.5 * sx, 9.0 * sy)
            painter.fillRect(hi_rect, QColor('#f59e0b'))
            painter.restore()

        # 滑鼠外框與分線
        pen = QPen(QColor('#cbd5e1'), 1.3 * min(sx, sy))
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(body, radius, radius)
        # 水平按鍵分界線
        painter.drawLine(QRectF(2.0 * sx, 10.0 * sy, 12.0 * sx, 0.0).topLeft(),
                         QRectF(2.0 * sx, 10.0 * sy, 12.0 * sx, 0.0).topRight())
        # 垂直左右鍵分界線
        painter.drawLine(QRectF(8.0 * sx, 2.0 * sy, 0.0, 8.0 * sy).topLeft(),
                         QRectF(8.0 * sx, 2.0 * sy, 0.0, 8.0 * sy).bottomLeft())

        painter.end()


class _ElidedHintLabel(QLabel):
    """可依可用寬度安全省略文字、避免擠壓工具列按鈕的提示標籤。"""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._full_text = text

    def setText(self, text: str) -> None:
        self._full_text = text or ""
        super().setText(self._full_text)
        self.updateGeometry()
        self.update()

    def text(self) -> str:
        return self._full_text

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        m = self.contentsMargins()
        w = fm.horizontalAdvance(self._full_text) + m.left() + m.right() if self._full_text else 0
        h = fm.height() + m.top() + m.bottom()
        return QSize(w, h)

    def minimumSizeHint(self) -> QSize:
        sh = self.sizeHint()
        if not self._full_text:
            return QSize(0, sh.height())
        return QSize(min(24, sh.width()), sh.height())

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(self.foregroundRole()))
        rect = self.contentsRect()
        if rect.width() > 0 and self._full_text:
            elided = self.fontMetrics().elidedText(
                self._full_text, Qt.TextElideMode.ElideRight, rect.width()
            )
            painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)
        painter.end()


class OperationHintWidget(QWidget):
    """工具列動態操作提示區：依當前模式與滑鼠位置即時顯示操作提示。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._compact_mode = False
        self._mode_state = "normal"  # "normal", "hover_yellow", "tool", "pan_mode"
        self._stored_tool = ("", "", t("hint.return"), "amber", "", "", "")

        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(6, 0, 6, 0)
        self._layout.setSpacing(6)

        # 模式徽章（作業模式時顯示）
        self.lbl_badge = QLabel("")
        self.lbl_badge.setObjectName("ModeBadgeLabel")
        self.lbl_badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.lbl_badge.hide()
        self._layout.addWidget(self.lbl_badge)

        # 第一組提示（左鍵提示，視模式顯示）
        self.icon_left = MouseButtonIcon(highlight='left')
        self.icon_left.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.lbl_left = _ElidedHintLabel("")
        self.lbl_left.setObjectName("HintTextLabel")
        self.lbl_left.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._layout.addWidget(self.icon_left)
        self._layout.addWidget(self.lbl_left)

        # 分隔符
        self.lbl_sep = QLabel("｜")
        self.lbl_sep.setObjectName("HintSepLabel")
        self.lbl_sep.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._layout.addWidget(self.lbl_sep)

        # 第二組提示（右鍵提示）
        self.icon_right = MouseButtonIcon(highlight='right')
        self.icon_right.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.lbl_right = QLabel("")
        self.lbl_right.setObjectName("HintTextLabel")
        self.lbl_right.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._layout.addWidget(self.icon_right)
        self._layout.addWidget(self.lbl_right)

        self.set_normal_hint()

    def set_compact_mode(self, compact: bool) -> None:
        self._compact_mode = bool(compact)
        if self._compact_mode:
            self._layout.setContentsMargins(2, 0, 2, 0)
            self._layout.setSpacing(3)
        else:
            self._layout.setContentsMargins(6, 0, 6, 0)
            self._layout.setSpacing(6)
        self.icon_left.set_compact_mode(self._compact_mode)
        self.icon_right.set_compact_mode(self._compact_mode)
        self._refresh_current_hint()

    def _refresh_current_hint(self) -> None:
        if self._mode_state == "normal":
            self.set_normal_hint()
        elif self._mode_state == "hover_yellow":
            self.set_hover_yellow_edge_hint()
        elif self._mode_state == "pan_mode":
            self.set_pan_mode_hint()
        else:
            badge, left, right, accent, c_badge, c_left, c_right = self._stored_tool
            self.set_mode_hint(
                badge,
                left,
                right,
                accent=accent,
                compact_badge_text=c_badge or None,
                compact_left_text=c_left or None,
                compact_right_text=c_right or None,
            )

    def retranslate_ui(self) -> None:
        self._refresh_current_hint()

    def _set_left_group_visible(self, visible: bool):
        self.icon_left.setVisible(visible)
        self.lbl_left.setVisible(visible)
        self.lbl_sep.setVisible(visible)

    def set_normal_hint(self):
        self._mode_state = "normal"
        self.lbl_badge.hide()
        self._set_left_group_visible(False)
        self.icon_right.setVisible(True)
        self.lbl_right.setText(t("hint.normal_right_compact") if self._compact_mode else t("hint.normal_right"))
        self.setToolTip(t("hint.normal_tooltip"))

    def set_hover_yellow_edge_hint(self):
        self._mode_state = "hover_yellow"
        self.lbl_badge.hide()
        self._set_left_group_visible(True)
        self.icon_right.setVisible(True)
        self.lbl_left.setText(t("hint.hover_yellow_left"))
        self.lbl_right.setText(
            t("hint.hover_yellow_right_compact") if self._compact_mode else t("hint.hover_yellow_right")
        )
        self.setToolTip(t("hint.hover_yellow_tooltip"))

    def set_pan_mode_hint(self):
        self._mode_state = "pan_mode"
        badge = t("hint.pan_mode.badge_compact") if self._compact_mode else t("hint.pan_mode.badge")
        left_text = t("hint.pan_mode.text_compact") if self._compact_mode else t("hint.pan_mode.text")
        right_text = t("hint.pan_mode.exit_compact") if self._compact_mode else t("hint.pan_mode.exit")

        self.lbl_badge.setText(badge)
        bg = "#0284c7"
        if self._compact_mode:
            self.lbl_badge.setStyleSheet(
                f"background-color: {bg}; color: #ffffff; border-radius: 4px;"
                "padding: 1px 6px; font-size: 11px; font-weight: 700;"
            )
        else:
            self.lbl_badge.setStyleSheet(
                f"background-color: {bg}; color: #ffffff; border-radius: 4px;"
                "padding: 2px 8px; font-size: 12px; font-weight: 700;"
            )
        self.lbl_badge.show()
        self.icon_left.setVisible(False)
        self.icon_right.setVisible(False)
        self.lbl_left.setVisible(True)
        self.lbl_sep.setVisible(True)
        self.lbl_left.setText(left_text)
        self.lbl_right.setText(right_text)
        self.setToolTip(t("hint.pan_mode.tooltip"))

    def set_mode_hint(
        self,
        badge_text: str,
        left_text: str,
        right_text: str | None = None,
        accent: str = "amber",
        *,
        compact_badge_text: str | None = None,
        compact_left_text: str | None = None,
        compact_right_text: str | None = None,
    ):
        if right_text is None:
            right_text = t("hint.return")
        self._mode_state = "tool"
        self._stored_tool = (
            badge_text,
            left_text,
            right_text,
            accent,
            compact_badge_text or "",
            compact_left_text or "",
            compact_right_text or "",
        )

        display_badge = (compact_badge_text or badge_text) if self._compact_mode else badge_text
        display_left = (compact_left_text or left_text) if self._compact_mode else left_text
        display_right = (compact_right_text or right_text) if self._compact_mode else right_text

        self.lbl_badge.setText(display_badge)
        if accent == "indigo":
            bg = "#4f46e5"
        elif accent == "sky":
            bg = "#0284c7"
        else:
            bg = "#d97706"
        if self._compact_mode:
            self.lbl_badge.setStyleSheet(
                f"background-color: {bg}; color: #ffffff; border-radius: 4px;"
                "padding: 1px 6px; font-size: 11px; font-weight: 700;"
            )
        else:
            self.lbl_badge.setStyleSheet(
                f"background-color: {bg}; color: #ffffff; border-radius: 4px;"
                "padding: 2px 8px; font-size: 12px; font-weight: 700;"
            )
        self.lbl_badge.show()
        self._set_left_group_visible(bool(display_left))
        self.icon_right.setVisible(True)
        self.lbl_left.setText(display_left)
        self.lbl_right.setText(display_right)

        full_parts = [p for p in (badge_text, left_text, right_text) if p]
        self.setToolTip("｜".join(full_parts))
