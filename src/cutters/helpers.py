from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from src.constants import (
    DEFAULT_MASK_BLEND_MODE,
    DEFAULT_MASK_COLOR,
    MASK_BLEND_OVERLAY,
    MASK_BLEND_REPLACE,
)
from src.i18n import t
from src.mask_color import normalize_blend_mode, qcolor_from_argb_hex

EDGE_HIT_TOLERANCE = 8.0

HANDLE_CURSORS: dict[str, Qt.CursorShape] = {
    'tl': Qt.CursorShape.SizeFDiagCursor,
    'br': Qt.CursorShape.SizeFDiagCursor,
    'tr': Qt.CursorShape.SizeBDiagCursor,
    'bl': Qt.CursorShape.SizeBDiagCursor,
    'left': Qt.CursorShape.SizeHorCursor,
    'right': Qt.CursorShape.SizeHorCursor,
    'top': Qt.CursorShape.SizeVerCursor,
    'bottom': Qt.CursorShape.SizeVerCursor,
}


def normalize_points(p1: QPoint, p2: QPoint) -> tuple[QPoint, QPoint]:
    """將任意兩角點正規化為 (topleft, bottomright)。"""
    return (
        QPoint(min(p1.x(), p2.x()), min(p1.y(), p2.y())),
        QPoint(max(p1.x(), p2.x()), max(p1.y(), p2.y())),
    )


def normalize_inclusive_rect(p1: QPoint, p2: QPoint) -> tuple[int, int, int, int]:
    """將兩角點正規化為含端點的 (left, top, width, height)。"""
    left, right = min(p1.x(), p2.x()), max(p1.x(), p2.x())
    top, bottom = min(p1.y(), p2.y()), max(p1.y(), p2.y())
    return left, top, right - left + 1, bottom - top + 1


def resolve_mask_paint_params(
    *,
    color: QColor | str | None,
    transparent: bool,
    blend_mode: str = DEFAULT_MASK_BLEND_MODE,
) -> tuple[QColor, bool, str]:
    """
    統一解析遮罩繪製參數為 (rgba_color, is_fully_transparent, effective_blend_mode)。
    - transparent=True 或解析後 color.alpha()==0 -> 全透明挖空。
    - color.alpha()==255 -> 完全不透明實色。
    - 0 < color.alpha() < 255 -> 依 blend_mode 採 'replace' 或 'overlay'。
    """
    if transparent:
        return QColor(255, 255, 255, 0), True, MASK_BLEND_REPLACE
    c = qcolor_from_argb_hex(color, default=f"#ff{DEFAULT_MASK_COLOR.lstrip('#')}")
    if c.alpha() == 0:
        return c, True, MASK_BLEND_REPLACE
    if c.alpha() == 255:
        return c, False, MASK_BLEND_REPLACE
    mode = normalize_blend_mode(blend_mode)
    return c, False, mode


def configure_mask_painter(
    painter: QPainter,
    *,
    alpha: int,
    color: QColor | str | None,
    transparent: bool,
) -> None:
    """依影像遮罩是否透明設定 QPainter 的混合模式與筆刷。"""
    painter.setPen(Qt.PenStyle.NoPen)
    clamped_alpha = max(0, min(255, alpha))
    c, is_trans, _ = resolve_mask_paint_params(color=color, transparent=transparent)
    if is_trans:
        if clamped_alpha >= 255:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.setBrush(QColor(0, 0, 0, 0))
        else:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.setBrush(QColor(0, 0, 0, clamped_alpha))
    else:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        eff_a = max(0, min(255, int(round(c.alpha() * clamped_alpha / 255.0))))
        painter.setBrush(QColor(c.red(), c.green(), c.blue(), eff_a))


def paint_mask_shape(
    painter: QPainter,
    draw_fn: Callable[[], None],
    *,
    alpha: int,
    color: QColor | str | None,
    transparent: bool,
    blend_mode: str = DEFAULT_MASK_BLEND_MODE,
) -> None:
    """
    繪製任意幾何遮罩形狀，精確支援全透明、不透明實色與半透明「取代／疊加」。
    半透明 replace 採 Pass 1 (DestinationOut) + Pass 2 (Plus) 雙階段合成，確保抗鋸齒精準且不傷及範圍外像素。
    """
    clamped_alpha = max(0, min(255, int(alpha)))
    if clamped_alpha <= 0:
        return
    c, is_trans, eff_blend = resolve_mask_paint_params(
        color=color, transparent=transparent, blend_mode=blend_mode
    )
    painter.setPen(Qt.PenStyle.NoPen)
    if is_trans:
        if clamped_alpha >= 255:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            painter.setBrush(QColor(0, 0, 0, 0))
        else:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.setBrush(QColor(0, 0, 0, clamped_alpha))
        draw_fn()
        return

    if c.alpha() == 255 or eff_blend == MASK_BLEND_OVERLAY:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        eff_a = max(0, min(255, int(round(c.alpha() * clamped_alpha / 255.0))))
        if eff_a > 0:
            painter.setBrush(QColor(c.red(), c.green(), c.blue(), eff_a))
            draw_fn()
        return

    # 半透明 replace：清除原圖比例後補入預乘半透明色
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
    painter.setBrush(QColor(0, 0, 0, clamped_alpha))
    draw_fn()
    eff_a = max(0, min(255, int(round(c.alpha() * clamped_alpha / 255.0))))
    if eff_a > 0:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        painter.setBrush(QColor(c.red(), c.green(), c.blue(), eff_a))
        draw_fn()


def draw_cross_marker(painter: QPainter, cx: int, cy: int) -> None:
    """在畫布座標 (cx, cy) 繪製高對比黑外框＋黃內線十字起點標記。"""
    painter.save()
    pen_black = QPen(QColor("black"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen_black)
    painter.drawLine(cx - 10, cy, cx + 10, cy)
    painter.drawLine(cx, cy - 10, cx, cy + 10)

    pen_yellow = QPen(QColor("yellow"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen_yellow)
    painter.drawLine(cx - 10, cy, cx + 10, cy)
    painter.drawLine(cx, cy - 10, cx, cy + 10)
    painter.restore()


def get_painter_visible_rect(painter: QPainter) -> Optional[QRectF]:
    """取得目前 QPainter 邏輯座標系下的實際可視／裁切矩形（用於避免超大虛擬矩形或離屏分配）。"""
    vis_rect: Optional[QRectF] = None
    dev = painter.device()
    if dev is not None and dev.width() > 0 and dev.height() > 0:
        if isinstance(dev, (QImage, QPixmap)):
            dpr = dev.devicePixelRatio() or 1.0
            dev_w = dev.width() / dpr
            dev_h = dev.height() / dpr
        else:
            dev_w = float(dev.width())
            dev_h = float(dev.height())
        inv, ok = painter.combinedTransform().inverted()
        if ok:
            vis_rect = inv.mapRect(QRectF(0.0, 0.0, dev_w, dev_h))

    if painter.hasClipping():
        clip_rect = painter.clipBoundingRect()
        if vis_rect is None:
            vis_rect = clip_rect
        else:
            vis_rect = vis_rect.intersected(clip_rect)

    return vis_rect


def get_invert_outer_rect(painter: QPainter, pad: float = 16.0) -> QRectF:
    """取得反選（切框外）遮罩使用的外框矩形，優先貼合可視區域以避免高倍率縮放下座標溢位。"""
    vis = get_painter_visible_rect(painter)
    if vis is not None and not vis.isEmpty():
        return vis.adjusted(-pad, -pad, pad, pad)
    return QRectF(-1000000.0, -1000000.0, 2000000.0, 2000000.0)


class BoxHandleHelper:
    """供矩形框（裁切黃框與方塊裁切器）共用的邊線／角落命中測試與縮放計算工具。"""

    @staticmethod
    def rect_widget_coords(
        p1: QPoint,
        p2: QPoint,
        scale: float,
        margin_offset: float = 8.0,
    ) -> tuple[float, float, float, float]:
        """將原始影像兩角座標轉換為 Widget 座標 (left, top, right, bottom)。"""
        tl, br = normalize_points(p1, p2)
        return (
            margin_offset + tl.x() * scale,
            margin_offset + tl.y() * scale,
            margin_offset + br.x() * scale,
            margin_offset + br.y() * scale,
        )

    @staticmethod
    def hit_test_rect(
        pos: QPointF,
        w_left: float,
        w_top: float,
        w_right: float,
        w_bottom: float,
        *,
        tolerance: float = EDGE_HIT_TOLERANCE,
    ) -> Optional[str]:
        """依已正規化的 Widget 座標邊界檢測滑鼠是否落在 4 個角落或 4 條邊線上（四角優先）。"""
        x, y = pos.x(), pos.y()

        # 先測四個角落
        if abs(x - w_left) <= tolerance and abs(y - w_top) <= tolerance:
            return 'tl'
        if abs(x - w_right) <= tolerance and abs(y - w_top) <= tolerance:
            return 'tr'
        if abs(x - w_left) <= tolerance and abs(y - w_bottom) <= tolerance:
            return 'bl'
        if abs(x - w_right) <= tolerance and abs(y - w_bottom) <= tolerance:
            return 'br'

        # 再測四條邊線
        if abs(x - w_left) <= tolerance and (w_top - tolerance) <= y <= (w_bottom + tolerance):
            return 'left'
        if abs(x - w_right) <= tolerance and (w_top - tolerance) <= y <= (w_bottom + tolerance):
            return 'right'
        if abs(y - w_top) <= tolerance and (w_left - tolerance) <= x <= (w_right + tolerance):
            return 'top'
        if abs(y - w_bottom) <= tolerance and (w_left - tolerance) <= x <= (w_right + tolerance):
            return 'bottom'

        return None

    @staticmethod
    def hit_test(
        pos: QPointF,
        p1: Optional[QPoint],
        p2: Optional[QPoint],
        scale: float,
        *,
        tolerance: float = EDGE_HIT_TOLERANCE,
        margin_offset: float = 8.0,
    ) -> Optional[str]:
        """檢測滑鼠是否落在矩形的 4 個角落或 4 條邊線上（四角優先）。"""
        if p1 is None or p2 is None:
            return None

        w_left, w_top, w_right, w_bottom = BoxHandleHelper.rect_widget_coords(
            p1, p2, scale, margin_offset=margin_offset
        )
        return BoxHandleHelper.hit_test_rect(
            pos, w_left, w_top, w_right, w_bottom, tolerance=tolerance
        )

    @staticmethod
    def resize_box(
        tl: QPoint,
        br: QPoint,
        handle: str,
        img_pt: QPoint,
    ) -> tuple[QPoint, QPoint]:
        """依拖曳的 handle 名稱更新矩形角點，並保證 left <= right、top <= bottom。"""
        norm_tl, norm_br = normalize_points(tl, br)
        left, top = norm_tl.x(), norm_tl.y()
        right, bottom = norm_br.x(), norm_br.y()
        ox, oy = img_pt.x(), img_pt.y()

        if handle in ('left', 'tl', 'bl'):
            left = min(ox, right)
        if handle in ('right', 'tr', 'br'):
            right = max(ox, left)
        if handle in ('top', 'tl', 'tr'):
            top = min(oy, bottom)
        if handle in ('bottom', 'bl', 'br'):
            bottom = max(oy, top)

        return QPoint(left, top), QPoint(right, bottom)

    @staticmethod
    def cursor_for(handle: str) -> Qt.CursorShape:
        """取得 handle 對應的縮放游標。"""
        return HANDLE_CURSORS[handle]


class RegionCutControlWidget(QWidget):
    """供方塊與多邊形裁切器共用的浮動控制列內容（切框內／外、切回指哪切哪、套用）。"""

    invert_changed = pyqtSignal(bool)
    apply_requested = pyqtSignal()
    switch_to_cursor_requested = pyqtSignal()

    def __init__(self, invert: bool = False, parent=None):
        super().__init__(parent)
        self._syncing = False
        self._invert = bool(invert)
        self._density = "normal"

        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(6)

        self._mode_row = QHBoxLayout()
        self._mode_row.setContentsMargins(0, 0, 0, 0)
        self._mode_row.setSpacing(6)

        self.btn_inside = QPushButton(t("cutter.common.cut_inside"), self)
        self.btn_inside.setObjectName("RegionCutModeButton")
        self.btn_inside.setCheckable(True)
        self.btn_inside.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_inside.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._mode_row.addWidget(self.btn_inside)

        self.btn_outside = QPushButton(t("cutter.common.cut_outside"), self)
        self.btn_outside.setObjectName("RegionCutModeButton")
        self.btn_outside.setCheckable(True)
        self.btn_outside.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_outside.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._mode_row.addWidget(self.btn_outside)

        self._root_layout.addLayout(self._mode_row)

        self._action_row = QHBoxLayout()
        self._action_row.setContentsMargins(0, 0, 0, 0)
        self._action_row.setSpacing(6)

        self.btn_cursor_mode = QPushButton(t("cutter.common.cursor_mode"), self)
        self.btn_cursor_mode.setObjectName("RegionCutSwitchButton")
        self.btn_cursor_mode.setToolTip(t("cutter.common.cursor_mode_tooltip"))
        self.btn_cursor_mode.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cursor_mode.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._action_row.addWidget(self.btn_cursor_mode)

        self._action_row.addStretch()

        self.btn_apply = QPushButton(t("cutter.common.apply"), self)
        self.btn_apply.setObjectName("RegionCutApplyButton")
        self.btn_apply.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._action_row.addWidget(self.btn_apply)

        self._root_layout.addLayout(self._action_row)

        self.sync_invert(self._invert)

        self.btn_inside.clicked.connect(self._on_inside_clicked)
        self.btn_outside.clicked.connect(self._on_outside_clicked)
        self.btn_cursor_mode.clicked.connect(self.switch_to_cursor_requested)
        self.btn_apply.clicked.connect(self.apply_requested)

    def retranslate_ui(self) -> None:
        self.btn_cursor_mode.setToolTip(t("cutter.common.cursor_mode_tooltip"))
        self.set_density(self._density)

    def set_density(self, density: str) -> None:
        if density not in ("normal", "compact", "mini"):
            density = "normal"
        self._density = density
        if density == "mini":
            self._root_layout.setSpacing(4)
            self._mode_row.setSpacing(4)
            self._action_row.setSpacing(4)
            self.btn_inside.setText(t("cutter.common.cut_inside_mini"))
            self.btn_outside.setText(t("cutter.common.cut_outside_mini"))
            self.btn_cursor_mode.setText(t("cutter.common.cursor_mode_mini"))
            self.btn_apply.setText(t("cutter.common.apply_mini"))
        elif density == "compact":
            self._root_layout.setSpacing(5)
            self._mode_row.setSpacing(5)
            self._action_row.setSpacing(5)
            self.btn_inside.setText(t("cutter.common.cut_inside"))
            self.btn_outside.setText(t("cutter.common.cut_outside"))
            self.btn_cursor_mode.setText(t("cutter.common.cursor_mode"))
            self.btn_apply.setText(t("cutter.common.apply"))
        else:
            self._root_layout.setSpacing(6)
            self._mode_row.setSpacing(6)
            self._action_row.setSpacing(6)
            self.btn_inside.setText(t("cutter.common.cut_inside"))
            self.btn_outside.setText(t("cutter.common.cut_outside"))
            self.btn_cursor_mode.setText(t("cutter.common.cursor_mode"))
            self.btn_apply.setText(t("cutter.common.apply"))
        self.updateGeometry()

    def sync_invert(self, invert: bool) -> None:
        self._invert = bool(invert)
        self._syncing = True
        try:
            self.btn_inside.setChecked(not self._invert)
            self.btn_outside.setChecked(self._invert)
        finally:
            self._syncing = False

    def _on_inside_clicked(self) -> None:
        if self._syncing:
            return
        changed = self._invert
        self.sync_invert(False)
        if changed:
            self.invert_changed.emit(False)

    def _on_outside_clicked(self) -> None:
        if self._syncing:
            return
        changed = not self._invert
        self.sync_invert(True)
        if changed:
            self.invert_changed.emit(True)
