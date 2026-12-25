from __future__ import annotations

import math
from typing import Optional

from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.constants import (
    DEFAULT_MASK_BLEND_MODE,
    DEFAULT_MASK_COLOR_ARGB,
    MASK_BASIC_PALETTE_20,
    MASK_BASIC_TRANSPARENT_COLOR,
    MASK_BLEND_OVERLAY,
    MASK_BLEND_REPLACE,
    MASK_CUSTOM_COLOR_COUNT,
    MASK_RECENT_COLOR_COUNT,
)
from src.i18n import t
from src.mask_color import (
    apply_recent_colors_on_confirm,
    assign_custom_color_slot,
    find_closest_similar_color,
    format_argb_display,
    normalize_argb_hex,
    normalize_blend_mode,
    normalize_custom_colors,
    normalize_recent_colors,
    parse_hex_color,
    qcolor_from_argb_hex,
)


def _draw_checkerboard(painter: QPainter, rect: QRectF, tile: float = 5.0) -> None:
    """於指定矩形內繪製辨識透明度用的灰白棋盤格。"""
    painter.save()
    painter.fillRect(rect, QColor("#e2e8f0"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#94a3b8"))
    cols = int(math.ceil(rect.width() / tile)) + 1
    rows = int(math.ceil(rect.height() / tile)) + 1
    for r in range(rows):
        for c in range(cols):
            if (r + c) % 2 == 0:
                painter.drawRect(
                    QRectF(rect.x() + c * tile, rect.y() + r * tile, tile, tile)
                )
    painter.restore()


def draw_split_alpha_swatch(
    painter: QPainter,
    rect: QRectF,
    color: QColor,
    *,
    split_alpha: bool = True,
    corner_radius: float = 4.0,
    tile: float = 5.0,
) -> None:
    """
    繪製色塊預覽：
    - split_alpha=True：以左下→右上斜線分割，左上顯示完全不透明純色 (alpha=255)，
      右下於灰白棋盤格上顯示完整含 alpha 的結果。
    - split_alpha=False：直接填滿實色。
    """
    painter.save()
    clip = QPainterPath()
    clip.addRoundedRect(rect, corner_radius, corner_radius)
    painter.setClipPath(clip)

    opaque = QColor(color.red(), color.green(), color.blue(), 255)
    if not split_alpha:
        painter.fillRect(rect, opaque)
    else:
        # 右下：棋盤格 + 含 alpha 色彩
        _draw_checkerboard(painter, rect, tile=tile)
        painter.fillRect(rect, color)

        # 左上三角形：純色（alpha = 255）
        tri = QPolygonF(
            [
                rect.topLeft(),
                rect.topRight(),
                rect.bottomLeft(),
            ]
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(opaque)
        painter.drawPolygon(tri)

        # 斜向細分隔線增強辨識度
        painter.setPen(QPen(QColor(15, 23, 42, 130), 1.0))
        painter.drawLine(rect.bottomLeft(), rect.topRight())

    painter.restore()


class SplitColorSwatchButton(QPushButton):
    """支援斜切透明度顯示、選取高亮框與右鍵點擊訊號的色塊按鈕。"""

    right_clicked = pyqtSignal()

    def __init__(
        self,
        color: QColor | str = "#ffffffff",
        *,
        split_alpha: bool = True,
        size: tuple[int, int] = (24, 24),
        corner_radius: float = 4.0,
        checker_tile: float = 5.0,
        parent: Optional[QWidget] = None,
    ):
        super().__init__("", parent)
        self._color = qcolor_from_argb_hex(color)
        self._split_alpha = bool(split_alpha)
        self._selected = False
        self._hovered = False
        self._corner_radius = float(corner_radius)
        self._checker_tile = float(checker_tile)
        self.setFixedSize(int(size[0]), int(size[1]))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def color(self) -> QColor:
        return QColor(self._color)

    def color_hex(self) -> str:
        return normalize_argb_hex(self._color)

    def set_color(self, color: QColor | str) -> None:
        self._color = qcolor_from_argb_hex(color)
        self.update()

    def is_selected(self) -> bool:
        return self._selected

    def set_selected(self, selected: bool) -> None:
        val = bool(selected)
        if val != self._selected:
            self._selected = val
            self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton and self.isEnabled():
            if self.rect().contains(event.position().toPoint()):
                self.right_clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        inner = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)

        draw_split_alpha_swatch(
            painter,
            inner,
            self._color,
            split_alpha=self._split_alpha,
            corner_radius=self._corner_radius,
            tile=self._checker_tile,
        )

        if not self.isEnabled():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(15, 23, 42, 130))
            painter.drawRoundedRect(inner, self._corner_radius, self._corner_radius)
            border_color = QColor("#334155")
            border_w = 1.2
        elif self._selected:
            border_color = QColor("#818cf8")
            border_w = 2.2
        elif self._hovered:
            border_color = QColor("#f8fafc")
            border_w = 1.8
        else:
            border_color = QColor("#64748b")
            border_w = 1.3

        painter.setPen(QPen(border_color, border_w))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(inner, self._corner_radius, self._corner_radius)
        painter.end()


class MaskColorButton(SplitColorSwatchButton):
    """主視窗中央工具列的獨立「遮罩色」入口按鈕（斜切顯示目前 ARGB 遮罩色）。"""

    def __init__(self, color: QColor | str = DEFAULT_MASK_COLOR_ARGB, parent: Optional[QWidget] = None):
        super().__init__(
            color,
            split_alpha=True,
            size=(30, 30),
            corner_radius=5.0,
            checker_tile=5.0,
            parent=parent,
        )
        self.setObjectName("btn_mask_color")

    def set_compact_mode(self, compact: bool) -> None:
        sz = 24 if compact else 30
        self.setFixedSize(sz, sz)
        self._corner_radius = 4.0 if compact else 5.0
        self._checker_tile = 4.0 if compact else 5.0
        self.update()


class ColorSquarePickerWidget(QWidget):
    """2D 飽和度／明度（SV）漸層選色方塊。"""

    sv_changed = pyqtSignal(float, float)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._hue = 0.0
        self._sat = 0.0
        self._val = 1.0
        self._dragging = False
        self._cached_hue = -1.0
        self._cached_size = QSize()
        self._cache_img: Optional[QImage] = None
        self.setMinimumSize(110, 96)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(112)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set_hsv(self, hue: float, sat: float, val: float) -> None:
        self._hue = max(0.0, min(1.0, float(hue)))
        self._sat = max(0.0, min(1.0, float(sat)))
        self._val = max(0.0, min(1.0, float(val)))
        self.update()

    def _rebuild_cache_if_needed(self) -> None:
        sz = self.size()
        if (
            self._cache_img is not None
            and abs(self._cached_hue - self._hue) < 1e-4
            and self._cached_size == sz
        ):
            return
        w, h = max(1, sz.width()), max(1, sz.height())
        img = QImage(w, h, QImage.Format.Format_RGB32)
        p = QPainter(img)
        hue_color = QColor.fromHsvF(self._hue, 1.0, 1.0)
        sat_grad = QLinearGradient(0.0, 0.0, float(w), 0.0)
        sat_grad.setColorAt(0.0, QColor("#ffffff"))
        sat_grad.setColorAt(1.0, hue_color)
        p.fillRect(0, 0, w, h, QBrush(sat_grad))
        val_grad = QLinearGradient(0.0, 0.0, 0.0, float(h))
        val_grad.setColorAt(0.0, QColor(0, 0, 0, 0))
        val_grad.setColorAt(1.0, QColor(0, 0, 0, 255))
        p.fillRect(0, 0, w, h, QBrush(val_grad))
        p.end()
        self._cache_img = img
        self._cached_hue = self._hue
        self._cached_size = sz

    def _update_from_pos(self, pos: QPointF) -> None:
        w = max(1.0, float(self.width() - 1))
        h = max(1.0, float(self.height() - 1))
        self._sat = max(0.0, min(1.0, pos.x() / w))
        self._val = max(0.0, min(1.0, 1.0 - pos.y() / h))
        self.update()
        self.sv_changed.emit(self._sat, self._val)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._update_from_pos(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self._update_from_pos(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        self._rebuild_cache_if_needed()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._cache_img is not None:
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(self.rect()), 4.0, 4.0)
            painter.setClipPath(clip)
            painter.drawImage(0, 0, self._cache_img)
        painter.setClipping(False)
        painter.setPen(QPen(QColor("#475569"), 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.6, 0.6, -0.6, -0.6), 4.0, 4.0)

        cx = self._sat * max(1.0, float(self.width() - 1))
        cy = (1.0 - self._val) * max(1.0, float(self.height() - 1))
        painter.setPen(QPen(QColor("#0f172a"), 2.4))
        painter.drawEllipse(QPointF(cx, cy), 5.0, 5.0)
        painter.setPen(QPen(QColor("#ffffff"), 1.3))
        painter.drawEllipse(QPointF(cx, cy), 5.0, 5.0)
        painter.end()


class HueBarWidget(QWidget):
    """直向色相（Hue）選擇條。"""

    hue_changed = pyqtSignal(float)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._hue = 0.0
        self._dragging = False
        self.setFixedSize(16, 112)
        self.setCursor(Qt.CursorShape.SizeVerCursor)

    def set_hue(self, hue: float) -> None:
        self._hue = max(0.0, min(1.0, float(hue)))
        self.update()

    def _update_from_pos(self, pos: QPointF) -> None:
        h = max(1.0, float(self.height() - 1))
        self._hue = max(0.0, min(1.0, pos.y() / h))
        self.update()
        self.hue_changed.emit(self._hue)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._update_from_pos(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self._update_from_pos(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect())
        grad = QLinearGradient(0.0, 0.0, 0.0, r.height())
        for i, stop in enumerate((0.0, 1/6, 2/6, 3/6, 4/6, 5/6, 1.0)):
            grad.setColorAt(stop, QColor.fromHsvF(min(0.9999, stop), 1.0, 1.0))
        clip = QPainterPath()
        clip.addRoundedRect(r, 4.0, 4.0)
        painter.setClipPath(clip)
        painter.fillRect(r, QBrush(grad))
        painter.setClipping(False)
        painter.setPen(QPen(QColor("#475569"), 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(r.adjusted(0.6, 0.6, -0.6, -0.6), 4.0, 4.0)

        cy = self._hue * max(1.0, float(self.height() - 1))
        painter.setPen(QPen(QColor("#0f172a"), 2.4))
        painter.drawLine(QPointF(1.0, cy), QPointF(r.width() - 1.0, cy))
        painter.setPen(QPen(QColor("#f8fafc"), 1.2))
        painter.drawLine(QPointF(1.0, cy), QPointF(r.width() - 1.0, cy))
        painter.end()


class AlphaSliderWidget(QWidget):
    """附灰白棋盤格底層的不透明度（Alpha 0..255）漸層滑桿。"""

    alpha_changed = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._color = QColor(255, 255, 255, 255)
        self._dragging = False
        self.setFixedHeight(18)
        self.setMinimumWidth(90)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.SizeHorCursor)

    def set_color(self, color: QColor) -> None:
        self._color = QColor(color)
        self.update()

    def _update_from_pos(self, pos: QPointF) -> None:
        w = max(1.0, float(self.width() - 1))
        a = int(round(max(0.0, min(1.0, pos.x() / w)) * 255.0))
        self._color.setAlpha(a)
        self.update()
        self.alpha_changed.emit(a)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._update_from_pos(event.position())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self._update_from_pos(event.position())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(r, 4.0, 4.0)
        painter.setClipPath(clip)
        _draw_checkerboard(painter, r, tile=4.5)
        grad = QLinearGradient(0.0, 0.0, r.width(), 0.0)
        grad.setColorAt(0.0, QColor(self._color.red(), self._color.green(), self._color.blue(), 0))
        grad.setColorAt(1.0, QColor(self._color.red(), self._color.green(), self._color.blue(), 255))
        painter.fillRect(r, QBrush(grad))
        painter.setClipping(False)
        painter.setPen(QPen(QColor("#475569"), 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(r.adjusted(0.6, 0.6, -0.6, -0.6), 4.0, 4.0)

        cx = (self._color.alpha() / 255.0) * max(1.0, float(self.width() - 1))
        painter.setPen(QPen(QColor("#0f172a"), 2.8))
        painter.drawLine(QPointF(cx, 1.5), QPointF(cx, r.height() - 1.5))
        painter.setPen(QPen(QColor("#ffffff"), 1.4))
        painter.drawLine(QPointF(cx, 1.5), QPointF(cx, r.height() - 1.5))
        painter.end()


class MaskColorDialog(QDialog):
    """
    獨立「遮罩色」對話框：
    - 完整 ARGB（00=全透明、FF=不透明）選色與數值輸入。
    - Windows 小畫家經典 20 純色 (2×10) + 獨立全透明白 (#00FFFFFF)。
    - 8 格自訂色（預設純白，左鍵選色、右鍵以當前色覆寫並自最近使用色移除）。
    - 8 格最近使用色（確定時依兩階段規則更新）。
    - 近似色提示與一鍵改用；實際輸出格式不支援透明時於當前色 alpha < 255 顯示提示。
    - 半透明合成模式切換（取代原圖 / 疊加原圖），僅在 0 < alpha < 255 時啟用。
    - 支援「擷取顏色」暫時隱藏對話框並保留所有未存草稿。
    """

    RESULT_PICK_SCREEN = 2

    def __init__(
        self,
        *,
        current_color: str = DEFAULT_MASK_COLOR_ARGB,
        blend_mode: str = DEFAULT_MASK_BLEND_MODE,
        custom_colors: Optional[list[str]] = None,
        recent_colors: Optional[list[str]] = None,
        format_supports_alpha: bool = True,
        target_format_name: str = "PNG",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setObjectName("MaskColorDialog")
        self.setWindowTitle(t("mask_color.dialog_title"))
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self._current_color = qcolor_from_argb_hex(current_color)
        self._blend_mode = normalize_blend_mode(blend_mode)
        self._custom_colors = normalize_custom_colors(custom_colors or [])
        self._recent_colors = normalize_recent_colors(recent_colors or [])
        self._format_supports_alpha = bool(format_supports_alpha)
        self._target_format_name = str(target_format_name or "PNG").upper()

        self._picked_from_basic = False
        self._hue = max(0.0, self._current_color.hsvHueF())
        self._sat = max(0.0, self._current_color.hsvSaturationF())
        self._val = max(0.0, self._current_color.valueF())
        self._syncing = False
        self._similar_match_hex: Optional[str] = None

        self._basic_buttons: list[SplitColorSwatchButton] = []
        self._custom_buttons: list[SplitColorSwatchButton] = []
        self._recent_buttons: list[SplitColorSwatchButton] = []

        self._setup_ui()
        self._sync_all_controls()
        self._fit_to_screen()

    def _fit_to_screen(self) -> None:
        self.adjustSize()
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        if not avail.isValid():
            return
        target_w = min(self.sizeHint().width(), max(520, avail.width() - 24))
        target_h = min(self.sizeHint().height(), max(320, avail.height() - 40))
        self.setFixedSize(target_w, target_h)
        parent = self.parentWidget()
        center = parent.frameGeometry().center() if (parent is not None and parent.isVisible()) else avail.center()
        x = max(avail.left(), min(center.x() - target_w // 2, avail.right() - target_w + 1))
        y = max(avail.top(), min(center.y() - target_h // 2, avail.bottom() - target_h + 1))
        self.move(x, y)

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        main_row = QHBoxLayout()
        main_row.setContentsMargins(0, 0, 0, 0)
        main_row.setSpacing(10)

        # === 左欄：基本顏色 / 自訂顏色 / 最近使用色 ===
        self.left_panel = QFrame(self)
        self.left_panel.setObjectName("MaskColorSection")
        left_layout = QVBoxLayout(self.left_panel)
        left_layout.setContentsMargins(10, 8, 10, 8)
        left_layout.setSpacing(6)

        # 1. 基本顏色（獨立全透明白 + 小畫家 2×10）
        lbl_basic = QLabel(t("mask_color.basic_colors"), self.left_panel)
        lbl_basic.setObjectName("MaskColorSectionTitle")
        left_layout.addWidget(lbl_basic)

        basic_row = QHBoxLayout()
        basic_row.setContentsMargins(0, 0, 0, 0)
        basic_row.setSpacing(6)

        self.btn_basic_transparent = SplitColorSwatchButton(
            MASK_BASIC_TRANSPARENT_COLOR,
            split_alpha=True,
            size=(28, 47),
            corner_radius=4.0,
            checker_tile=4.5,
            parent=self.left_panel,
        )
        self.btn_basic_transparent.setToolTip(
            f"{t('mask_color.transparent_white')} ({MASK_BASIC_TRANSPARENT_COLOR.upper()})"
        )
        self.btn_basic_transparent.clicked.connect(
            lambda _checked=False, hx=MASK_BASIC_TRANSPARENT_COLOR: self._on_basic_color_clicked(hx)
        )
        self._basic_buttons.append(self.btn_basic_transparent)
        basic_row.addWidget(self.btn_basic_transparent, 0, Qt.AlignmentFlag.AlignTop)

        basic_grid = QGridLayout()
        basic_grid.setContentsMargins(0, 0, 0, 0)
        basic_grid.setSpacing(3)
        for idx, hx in enumerate(MASK_BASIC_PALETTE_20):
            row, col = divmod(idx, 10)
            btn = SplitColorSwatchButton(
                hx,
                split_alpha=False,
                size=(22, 22),
                corner_radius=3.0,
                parent=self.left_panel,
            )
            btn.setToolTip(hx.upper())
            btn.clicked.connect(
                lambda _checked=False, color_hex=hx: self._on_basic_color_clicked(color_hex)
            )
            self._basic_buttons.append(btn)
            basic_grid.addWidget(btn, row, col)
        basic_row.addLayout(basic_grid)
        left_layout.addLayout(basic_row)

        # 2. 自訂顏色（1×8，左鍵選色、右鍵寫入當前色）
        custom_hdr = QHBoxLayout()
        custom_hdr.setContentsMargins(0, 2, 0, 0)
        lbl_custom = QLabel(t("mask_color.custom_colors"), self.left_panel)
        lbl_custom.setObjectName("MaskColorSectionTitle")
        custom_hdr.addWidget(lbl_custom)
        custom_hdr.addStretch()
        lbl_custom_hint = QLabel(t("mask_color.custom_hint"), self.left_panel)
        lbl_custom_hint.setObjectName("MaskColorHintLabel")
        custom_hdr.addWidget(lbl_custom_hint)
        left_layout.addLayout(custom_hdr)

        custom_row = QHBoxLayout()
        custom_row.setContentsMargins(0, 0, 0, 0)
        custom_row.setSpacing(6)
        for idx in range(MASK_CUSTOM_COLOR_COUNT):
            btn = SplitColorSwatchButton(
                self._custom_colors[idx],
                split_alpha=True,
                size=(30, 30),
                corner_radius=5.0,
                checker_tile=5.0,
                parent=self.left_panel,
            )
            btn.clicked.connect(lambda _checked=False, i=idx: self._on_custom_left_clicked(i))
            btn.right_clicked.connect(lambda i=idx: self._on_custom_right_clicked(i))
            self._custom_buttons.append(btn)
            custom_row.addWidget(btn)
        left_layout.addLayout(custom_row)

        # 3. 最近使用色（1×8）
        lbl_recent = QLabel(t("mask_color.recent_colors"), self.left_panel)
        lbl_recent.setObjectName("MaskColorSectionTitle")
        left_layout.addWidget(lbl_recent)

        recent_row = QHBoxLayout()
        recent_row.setContentsMargins(0, 0, 0, 0)
        recent_row.setSpacing(6)
        for idx in range(MASK_RECENT_COLOR_COUNT):
            btn = SplitColorSwatchButton(
                "#00000000",
                split_alpha=True,
                size=(30, 30),
                corner_radius=5.0,
                checker_tile=5.0,
                parent=self.left_panel,
            )
            btn.clicked.connect(lambda _checked=False, i=idx: self._on_recent_clicked(i))
            self._recent_buttons.append(btn)
            recent_row.addWidget(btn)
        left_layout.addLayout(recent_row)
        left_layout.addStretch(1)

        # 不支援透明格式提示（固定預留於左欄底部空白區，避免畫面跳動）
        self.format_notice_bar = QFrame(self.left_panel)
        self.format_notice_bar.setObjectName("MaskColorNoticeBar")
        self.format_notice_bar.setFixedHeight(48)
        fmt_sp = self.format_notice_bar.sizePolicy()
        fmt_sp.setRetainSizeWhenHidden(True)
        self.format_notice_bar.setSizePolicy(fmt_sp)
        fmt_bar_layout = QHBoxLayout(self.format_notice_bar)
        fmt_bar_layout.setContentsMargins(8, 4, 8, 4)
        fmt_bar_layout.setSpacing(6)
        self.lbl_format_notice = QLabel("", self.format_notice_bar)
        self.lbl_format_notice.setObjectName("MaskColorNoticeLabel")
        self.lbl_format_notice.setWordWrap(True)
        self.lbl_format_notice.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        fmt_bar_layout.addWidget(self.lbl_format_notice, 1)
        self.format_notice_bar.hide()
        left_layout.addWidget(self.format_notice_bar)

        main_row.addWidget(self.left_panel, 0)

        # === 右欄：自由色盤 / 當前色大格 / 吸色按鈕 / 透明度 / RGBA & Hex / 半透明模式 ===
        self.right_panel = QFrame(self)
        self.right_panel.setObjectName("MaskColorSection")
        right_layout = QVBoxLayout(self.right_panel)
        right_layout.setContentsMargins(10, 8, 10, 8)
        right_layout.setSpacing(6)

        picker_row = QHBoxLayout()
        picker_row.setContentsMargins(0, 0, 0, 0)
        picker_row.setSpacing(6)

        self.sv_picker = ColorSquarePickerWidget(self.right_panel)
        self.sv_picker.sv_changed.connect(self._on_sv_changed)
        picker_row.addWidget(self.sv_picker, 1)

        self.hue_bar = HueBarWidget(self.right_panel)
        self.hue_bar.hue_changed.connect(self._on_hue_changed)
        picker_row.addWidget(self.hue_bar, 0)

        side_col = QVBoxLayout()
        side_col.setContentsMargins(0, 0, 0, 0)
        side_col.setSpacing(6)

        self.current_swatch = SplitColorSwatchButton(
            self._current_color,
            split_alpha=True,
            size=(56, 52),
            corner_radius=6.0,
            checker_tile=6.0,
            parent=self.right_panel,
        )
        self.current_swatch.setCursor(Qt.CursorShape.ArrowCursor)
        self.current_swatch.setToolTip(t("mask_color.current_color_tooltip"))
        side_col.addWidget(self.current_swatch, 0, Qt.AlignmentFlag.AlignHCenter)

        self.btn_pick_screen = QPushButton(t("mask_color.pick_screen_btn"), self.right_panel)
        self.btn_pick_screen.setObjectName("MaskColorActionButton")
        self.btn_pick_screen.setToolTip(t("mask_color.pick_screen_tooltip"))
        self.btn_pick_screen.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pick_screen.clicked.connect(self._on_pick_screen_clicked)
        side_col.addWidget(self.btn_pick_screen)
        side_col.addStretch()

        picker_row.addLayout(side_col)
        right_layout.addLayout(picker_row)

        # 不透明度滑桿 + SpinBox
        alpha_row = QHBoxLayout()
        alpha_row.setContentsMargins(0, 0, 0, 0)
        alpha_row.setSpacing(6)
        lbl_alpha = QLabel(t("mask_color.opacity"), self.right_panel)
        lbl_alpha.setObjectName("MaskColorFieldLabel")
        alpha_row.addWidget(lbl_alpha)
        self.alpha_slider = AlphaSliderWidget(self.right_panel)
        self.alpha_slider.alpha_changed.connect(self._on_alpha_slider_changed)
        alpha_row.addWidget(self.alpha_slider, 1)
        self.spin_a = QSpinBox(self.right_panel)
        self.spin_a.setObjectName("MaskColorSpinBox")
        self.spin_a.setRange(0, 255)
        self.spin_a.setFixedWidth(64)
        self.spin_a.setFixedHeight(24)
        self.spin_a.valueChanged.connect(self._on_rgba_spin_changed)
        alpha_row.addWidget(self.spin_a)
        right_layout.addLayout(alpha_row)

        # R / G / B 數值框
        rgb_row = QHBoxLayout()
        rgb_row.setContentsMargins(0, 0, 0, 0)
        rgb_row.setSpacing(4)
        self.spin_r = self._make_channel_spin(self.right_panel, "R", rgb_row)
        self.spin_g = self._make_channel_spin(self.right_panel, "G", rgb_row)
        self.spin_b = self._make_channel_spin(self.right_panel, "B", rgb_row)
        right_layout.addLayout(rgb_row)

        # Hex 輸入列 (#AARRGGBB)
        hex_row = QHBoxLayout()
        hex_row.setContentsMargins(0, 0, 0, 0)
        hex_row.setSpacing(6)
        lbl_hex = QLabel("ARGB", self.right_panel)
        lbl_hex.setObjectName("MaskColorFieldLabel")
        hex_row.addWidget(lbl_hex)
        self.edit_hex = QLineEdit(self.right_panel)
        self.edit_hex.setObjectName("MaskColorHexEdit")
        self.edit_hex.setMaxLength(9)
        self.edit_hex.setPlaceholderText("#AARRGGBB")
        self.edit_hex.editingFinished.connect(self._on_hex_edited)
        hex_row.addWidget(self.edit_hex, 1)
        right_layout.addLayout(hex_row)

        # 半透明遮罩合成模式切換列（僅於 0 < alpha < 255 啟用）
        blend_row = QHBoxLayout()
        blend_row.setContentsMargins(0, 0, 0, 0)
        blend_row.setSpacing(5)
        lbl_blend = QLabel(t("mask_color.blend_label"), self.right_panel)
        lbl_blend.setObjectName("MaskColorFieldLabel")
        blend_row.addWidget(lbl_blend)

        self.btn_blend_replace = QPushButton(t("mask_color.blend_replace"), self.right_panel)
        self.btn_blend_replace.setObjectName("MaskColorModeButton")
        self.btn_blend_replace.setCheckable(True)
        self.btn_blend_replace.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_blend_replace.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_blend_replace.clicked.connect(
            lambda _checked=False: self._set_blend_mode(MASK_BLEND_REPLACE)
        )
        blend_row.addWidget(self.btn_blend_replace, 1)

        self.btn_blend_overlay = QPushButton(t("mask_color.blend_overlay"), self.right_panel)
        self.btn_blend_overlay.setObjectName("MaskColorModeButton")
        self.btn_blend_overlay.setCheckable(True)
        self.btn_blend_overlay.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_blend_overlay.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_blend_overlay.clicked.connect(
            lambda _checked=False: self._set_blend_mode(MASK_BLEND_OVERLAY)
        )
        blend_row.addWidget(self.btn_blend_overlay, 1)
        right_layout.addLayout(blend_row)

        main_row.addWidget(self.right_panel, 1)
        root.addLayout(main_row)

        # === 底部列：左側固定預留近似色提示區 + 右側取消／確定按鈕 ===
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(10)

        self.similar_bar = QFrame(self)
        self.similar_bar.setObjectName("MaskColorSimilarBar")
        self.similar_bar.setFixedHeight(38)
        sim_sp = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        sim_sp.setRetainSizeWhenHidden(True)
        self.similar_bar.setSizePolicy(sim_sp)
        sim_layout = QHBoxLayout(self.similar_bar)
        sim_layout.setContentsMargins(8, 3, 6, 3)
        sim_layout.setSpacing(6)
        self.similar_swatch = SplitColorSwatchButton(
            "#ffffffff",
            split_alpha=True,
            size=(18, 18),
            corner_radius=3.0,
            checker_tile=3.5,
            parent=self.similar_bar,
        )
        self.similar_swatch.setCursor(Qt.CursorShape.ArrowCursor)
        sim_layout.addWidget(self.similar_swatch)
        self.lbl_similar = QLabel("", self.similar_bar)
        self.lbl_similar.setObjectName("MaskColorSimilarLabel")
        self.lbl_similar.setWordWrap(True)
        self.lbl_similar.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        sim_layout.addWidget(self.lbl_similar, 1)
        self.btn_use_similar = QPushButton(t("mask_color.use_similar_btn"), self.similar_bar)
        self.btn_use_similar.setObjectName("MaskColorActionButton")
        self.btn_use_similar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_use_similar.clicked.connect(self._on_use_similar_clicked)
        sim_layout.addWidget(self.btn_use_similar)
        self.similar_bar.hide()
        btn_row.addWidget(self.similar_bar, 1, Qt.AlignmentFlag.AlignVCenter)

        self.btn_cancel = QPushButton(t("common.cancel"), self)
        self.btn_cancel.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_cancel, 0, Qt.AlignmentFlag.AlignVCenter)

        self.btn_ok = QPushButton(t("common.ok"), self)
        self.btn_ok.setDefault(True)
        self.btn_ok.setStyleSheet("background-color: #4f46e5; border: 1px solid #6366f1;")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.clicked.connect(self._on_ok_clicked)
        btn_row.addWidget(self.btn_ok, 0, Qt.AlignmentFlag.AlignVCenter)

        root.addLayout(btn_row)

    def _make_channel_spin(self, parent: QWidget, label_text: str, layout: QHBoxLayout) -> QSpinBox:
        lbl = QLabel(label_text, parent)
        lbl.setObjectName("MaskColorFieldLabel")
        layout.addWidget(lbl)
        spin = QSpinBox(parent)
        spin.setObjectName("MaskColorSpinBox")
        spin.setRange(0, 255)
        spin.setFixedWidth(64)
        spin.setFixedHeight(24)
        spin.valueChanged.connect(self._on_rgba_spin_changed)
        layout.addWidget(spin)
        return spin

    # --- 狀態同步 ---

    def _set_current_color(
        self,
        color: QColor | str,
        *,
        picked_from_basic: bool,
        sync_hsv_from_color: bool = True,
    ) -> None:
        c = qcolor_from_argb_hex(color)
        self._current_color = c
        self._picked_from_basic = bool(picked_from_basic)
        if sync_hsv_from_color:
            h = c.hsvHueF()
            if h >= 0.0:
                self._hue = h
            self._sat = max(0.0, c.hsvSaturationF())
            self._val = max(0.0, c.valueF())
        self._sync_all_controls()

    def _sync_all_controls(self) -> None:
        self._syncing = True
        try:
            c = self._current_color
            cur_hex = normalize_argb_hex(c)
            self.current_swatch.set_color(c)
            self.sv_picker.set_hsv(self._hue, self._sat, self._val)
            self.hue_bar.set_hue(self._hue)
            self.alpha_slider.set_color(c)
            self.spin_r.setValue(c.red())
            self.spin_g.setValue(c.green())
            self.spin_b.setValue(c.blue())
            self.spin_a.setValue(c.alpha())
            self.edit_hex.setText(format_argb_display(c))

            # 基本色高亮（僅在確實直接點擊基本色時標示）
            for btn in self._basic_buttons:
                btn.set_selected(self._picked_from_basic and btn.color_hex() == cur_hex)

            # 自訂色槽位
            for idx, btn in enumerate(self._custom_buttons):
                hx = self._custom_colors[idx]
                btn.set_color(hx)
                btn.set_selected(not self._picked_from_basic and hx == cur_hex)
                btn.setToolTip(f"{hx.upper()}\n{t('mask_color.custom_slot_tooltip')}")

            # 最近使用色槽位
            for idx, btn in enumerate(self._recent_buttons):
                if idx < len(self._recent_colors):
                    hx = self._recent_colors[idx]
                    btn.setEnabled(True)
                    btn.set_color(hx)
                    btn.set_selected(not self._picked_from_basic and hx == cur_hex)
                    btn.setToolTip(hx.upper())
                else:
                    btn.setEnabled(False)
                    btn.set_color("#00000000")
                    btn.set_selected(False)
                    btn.setToolTip(t("mask_color.recent_empty_tooltip"))

            # 半透明模式按鈕僅在 0 < alpha < 255 啟用
            is_semi = 0 < c.alpha() < 255
            self.btn_blend_replace.setEnabled(is_semi)
            self.btn_blend_overlay.setEnabled(is_semi)
            self.btn_blend_replace.setChecked(self._blend_mode == MASK_BLEND_REPLACE)
            self.btn_blend_overlay.setChecked(self._blend_mode == MASK_BLEND_OVERLAY)
            blend_tip = (
                t("mask_color.blend_replace_tooltip")
                if is_semi
                else t("mask_color.blend_disabled_tooltip")
            )
            self.btn_blend_replace.setToolTip(blend_tip)
            self.btn_blend_overlay.setToolTip(
                t("mask_color.blend_overlay_tooltip")
                if is_semi
                else t("mask_color.blend_disabled_tooltip")
            )

            # 不支援透明格式提示：僅在格式不支援透明且當前色不是純色時顯示
            if (not self._format_supports_alpha) and c.alpha() < 255:
                opaque_rgb = QColor(c.red(), c.green(), c.blue(), 255).name(QColor.NameFormat.HexRgb).upper()
                self.lbl_format_notice.setText(
                    t(
                        "mask_color.format_opaque_notice",
                        fmt=self._target_format_name,
                        rgb=opaque_rgb,
                    )
                )
                self.format_notice_bar.show()
            else:
                self.format_notice_bar.hide()

            # 近似色提示
            match = find_closest_similar_color(
                cur_hex, self._custom_colors, self._recent_colors
            )
            if match is not None:
                m_hex, m_src = match
                self._similar_match_hex = m_hex
                src_label = (
                    t("mask_color.source_custom")
                    if m_src == "custom"
                    else t("mask_color.source_recent")
                )
                self.similar_swatch.set_color(m_hex)
                self.lbl_similar.setText(
                    t(
                        "mask_color.similar_notice",
                        source=src_label,
                        color=m_hex.upper(),
                    )
                )
                self.btn_use_similar.setText(t("mask_color.use_similar_btn"))
                self.similar_bar.show()
            else:
                self._similar_match_hex = None
                self.similar_bar.hide()
        finally:
            self._syncing = False

    # --- 使用者事件 ---

    def _on_basic_color_clicked(self, hex_code: str) -> None:
        self._set_current_color(hex_code, picked_from_basic=True)

    def _on_custom_left_clicked(self, slot_idx: int) -> None:
        if 0 <= slot_idx < len(self._custom_colors):
            self._set_current_color(self._custom_colors[slot_idx], picked_from_basic=False)

    def _on_custom_right_clicked(self, slot_idx: int) -> None:
        cur_hex = normalize_argb_hex(self._current_color)
        self._custom_colors, self._recent_colors = assign_custom_color_slot(
            slot_idx, cur_hex, self._custom_colors, self._recent_colors
        )
        # 右鍵存入自訂色後不再視為純基本色選取，並即時同步提示狀態
        self._picked_from_basic = False
        self._sync_all_controls()

    def _on_recent_clicked(self, slot_idx: int) -> None:
        if 0 <= slot_idx < len(self._recent_colors):
            self._set_current_color(self._recent_colors[slot_idx], picked_from_basic=False)

    def _on_sv_changed(self, sat: float, val: float) -> None:
        if self._syncing:
            return
        self._sat = sat
        self._val = val
        c = QColor.fromHsvF(self._hue, self._sat, self._val)
        c.setAlpha(self._current_color.alpha())
        self._set_current_color(c, picked_from_basic=False, sync_hsv_from_color=False)

    def _on_hue_changed(self, hue: float) -> None:
        if self._syncing:
            return
        self._hue = hue
        c = QColor.fromHsvF(self._hue, self._sat, self._val)
        c.setAlpha(self._current_color.alpha())
        self._set_current_color(c, picked_from_basic=False, sync_hsv_from_color=False)

    def _on_alpha_slider_changed(self, alpha_val: int) -> None:
        if self._syncing:
            return
        c = QColor(self._current_color)
        c.setAlpha(max(0, min(255, int(alpha_val))))
        self._set_current_color(c, picked_from_basic=False, sync_hsv_from_color=False)

    def _on_rgba_spin_changed(self) -> None:
        if self._syncing:
            return
        c = QColor(
            self.spin_r.value(),
            self.spin_g.value(),
            self.spin_b.value(),
            self.spin_a.value(),
        )
        self._set_current_color(c, picked_from_basic=False)

    def _on_hex_edited(self) -> None:
        if self._syncing:
            return
        parsed = parse_hex_color(self.edit_hex.text())
        if parsed is not None:
            self._set_current_color(parsed, picked_from_basic=False)
        else:
            self._sync_all_controls()

    def _set_blend_mode(self, mode: str) -> None:
        self._blend_mode = normalize_blend_mode(mode)
        self._sync_all_controls()

    def _on_use_similar_clicked(self) -> None:
        if self._similar_match_hex:
            self._set_current_color(self._similar_match_hex, picked_from_basic=False)

    def _on_pick_screen_clicked(self) -> None:
        self.done(self.RESULT_PICK_SCREEN)

    def _on_ok_clicked(self) -> None:
        cur_hex = normalize_argb_hex(self._current_color)
        self._recent_colors = apply_recent_colors_on_confirm(
            cur_hex,
            self._custom_colors,
            self._recent_colors,
            picked_from_basic=self._picked_from_basic,
        )
        self.accept()

    # --- 對外介面 ---

    def apply_picked_color(self, color: QColor | str) -> None:
        """從畫布／全螢幕吸色返回後套用取樣顏色（不視為基本色）。"""
        self._set_current_color(color, picked_from_basic=False)

    def set_format_info(self, *, format_supports_alpha: bool, target_format_name: str) -> None:
        self._format_supports_alpha = bool(format_supports_alpha)
        self._target_format_name = str(target_format_name or "PNG").upper()
        self._sync_all_controls()

    @property
    def picked_from_basic(self) -> bool:
        return self._picked_from_basic

    @property
    def current_color_hex(self) -> str:
        return normalize_argb_hex(self._current_color)

    @property
    def custom_colors(self) -> list[str]:
        return list(self._custom_colors)

    @property
    def recent_colors(self) -> list[str]:
        return list(self._recent_colors)

    @property
    def blend_mode(self) -> str:
        return self._blend_mode

    def get_result(self) -> tuple[str, str, list[str], list[str]]:
        """回傳 (mask_color_argb_hex, blend_mode, custom_colors, recent_colors)。"""
        return (
            normalize_argb_hex(self._current_color),
            self._blend_mode,
            list(self._custom_colors),
            list(self._recent_colors),
        )
