from __future__ import annotations

import math
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.constants import (
    BRUSH_MAX_SIZE,
    BRUSH_MASK_TILE_SIZE,
    BRUSH_MIN_SIZE,
    BRUSH_SHAPE_ROUND,
    BRUSH_SHAPE_SQUARE,
    DEFAULT_BRUSH_SHAPE,
    DEFAULT_BRUSH_SIZE,
    DEFAULT_MASK_COLOR,
    MASK_BLEND_OVERLAY,
    VALID_BRUSH_SHAPES,
)
from src.cutters.base import CanvasContext, Cutter, MaskItem
from src.cutters.helpers import get_painter_visible_rect, resolve_mask_paint_params
from src.i18n import t


def _clamp_brush_size(value: int) -> int:
    return max(BRUSH_MIN_SIZE, min(BRUSH_MAX_SIZE, int(value)))


def _normalize_brush_shape(shape: str) -> str:
    return shape if shape in VALID_BRUSH_SHAPES else DEFAULT_BRUSH_SHAPE


def _brush_size_step(current: int, direction: int) -> int:
    """依目前筆刷尺寸計算微調步進（放大／縮小對稱）。"""
    cur = _clamp_brush_size(current)
    ref = cur if direction > 0 else max(BRUSH_MIN_SIZE, cur - 1)
    if ref <= 10:
        step = 1
    elif ref <= 30:
        step = 2
    elif ref <= 100:
        step = 5
    else:
        step = 10
    return _clamp_brush_size(cur + (step if direction > 0 else -step))


def _square_segment_polygon(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    half: float,
) -> QPolygonF:
    """回傳線段與軸對齊正方形 [-half, half]^2 之 Minkowski Sum 凸多邊形。"""
    if x0 == x1 and y0 == y1:
        return QPolygonF(
            [
                QPointF(x0 - half, y0 - half),
                QPointF(x0 + half, y0 - half),
                QPointF(x0 + half, y0 + half),
                QPointF(x0 - half, y0 + half),
            ]
        )

    if x0 == x1:
        top = min(y0, y1) - half
        bottom = max(y0, y1) + half
        return QPolygonF(
            [
                QPointF(x0 - half, top),
                QPointF(x0 + half, top),
                QPointF(x0 + half, bottom),
                QPointF(x0 - half, bottom),
            ]
        )

    if y0 == y1:
        left = min(x0, x1) - half
        right = max(x0, x1) + half
        return QPolygonF(
            [
                QPointF(left, y0 - half),
                QPointF(right, y0 - half),
                QPointF(right, y0 + half),
                QPointF(left, y0 + half),
            ]
        )

    if x1 < x0:
        x0, y0, x1, y1 = x1, y1, x0, y0

    if y1 > y0:
        return QPolygonF(
            [
                QPointF(x0 - half, y0 - half),
                QPointF(x0 + half, y0 - half),
                QPointF(x1 + half, y1 - half),
                QPointF(x1 + half, y1 + half),
                QPointF(x1 - half, y1 + half),
                QPointF(x0 - half, y0 + half),
            ]
        )

    return QPolygonF(
        [
            QPointF(x0 - half, y0 + half),
            QPointF(x0 - half, y0 - half),
            QPointF(x1 - half, y1 - half),
            QPointF(x1 + half, y1 - half),
            QPointF(x1 + half, y1 + half),
            QPointF(x0 + half, y0 + half),
        ]
    )


@dataclass(frozen=True)
class BrushStroke:
    """單一筆刷筆畫資料（支援圓形／方形與塗抹／擦除模式）。"""

    points: tuple[tuple[int, int], ...]
    size: int
    shape: str = BRUSH_SHAPE_ROUND
    eraser: bool = False


@dataclass(frozen=True)
class BrushMaskItem(MaskItem):
    """筆刷塗抹影像遮罩資料與無重疊色偏離屏單次合成繪製實作。"""

    strokes: tuple[BrushStroke, ...]
    image_size: tuple[int, int] = (0, 0)

    def cache_key(self) -> Hashable:
        return (
            "brush_mask",
            self.strokes,
            self.image_size,
            self.transparent,
            self.color,
            self.blend_mode,
        )

    def _compute_bounds(self) -> Optional[tuple[float, float, float, float]]:
        has_positive = False
        min_x = math.inf
        min_y = math.inf
        max_x = -math.inf
        max_y = -math.inf

        for stroke in self.strokes:
            if stroke.eraser or not stroke.points:
                continue
            has_positive = True
            pad = max(1.0, _clamp_brush_size(stroke.size) / 2.0) + 2.0
            xs = [p[0] for p in stroke.points]
            ys = [p[1] for p in stroke.points]
            min_x = min(min_x, min(xs) - pad)
            min_y = min(min_y, min(ys) - pad)
            max_x = max(max_x, max(xs) + 1.0 + pad)
            max_y = max(max_y, max(ys) + 1.0 + pad)

        if not has_positive:
            return None

        img_w, img_h = self.image_size
        if img_w > 0 and img_h > 0:
            min_x = max(0.0, min_x)
            min_y = max(0.0, min_y)
            max_x = min(float(img_w), max_x)
            max_y = min(float(img_h), max_y)

        if max_x <= min_x or max_y <= min_y:
            return None
        return (min_x, min_y, max_x, max_y)

    def draw(
        self,
        painter: QPainter,
        *,
        alpha: int = 255,
        scale: float = 1.0,
        margin_offset: float = 0.0,
        color: QColor | str | None = None,
        transparent: bool | None = None,
    ) -> None:
        clamped_alpha = max(0, min(255, int(alpha)))
        if scale <= 0.0 or clamped_alpha <= 0:
            return

        bounds = self._compute_bounds()
        if bounds is None:
            return

        min_x, min_y, max_x, max_y = bounds
        lx0 = math.floor(min_x * scale)
        ly0 = math.floor(min_y * scale)
        lx1 = math.ceil(max_x * scale)
        ly1 = math.ceil(max_y * scale)

        vis = get_painter_visible_rect(painter)
        if vis is not None:
            if vis.isEmpty():
                return
            vis_x0 = math.floor(vis.left() - margin_offset)
            vis_y0 = math.floor(vis.top() - margin_offset)
            vis_x1 = math.ceil(vis.right() - margin_offset)
            vis_y1 = math.ceil(vis.bottom() - margin_offset)
            lx0 = max(lx0, vis_x0)
            ly0 = max(ly0, vis_y0)
            lx1 = min(lx1, vis_x1)
            ly1 = min(ly1, vis_y1)

        if lx1 <= lx0 or ly1 <= ly0:
            return

        is_transparent = self.transparent if transparent is None else bool(transparent)
        mask_color = self.color if color is None else color
        c_rgba, is_trans, eff_blend = resolve_mask_paint_params(
            color=mask_color,
            transparent=is_transparent,
            blend_mode=self.blend_mode,
        )
        c = QColor(c_rgba.red(), c_rgba.green(), c_rgba.blue(), 255)
        draw_color = QColor(0, 0, 0, 255) if is_trans else c

        stroke_entries: list[
            tuple[BrushStroke, str, float, float, float, float, float, float]
        ] = []
        for stroke in self.strokes:
            if not stroke.points:
                continue
            size = _clamp_brush_size(stroke.size)
            shape = _normalize_brush_shape(stroke.shape)
            diameter = size * scale
            radius = diameter / 2.0
            pad = radius + 2.0
            xs = [p[0] for p in stroke.points]
            ys = [p[1] for p in stroke.points]
            sx0 = (min(xs) + 0.5) * scale - pad
            sy0 = (min(ys) + 0.5) * scale - pad
            sx1 = (max(xs) + 0.5) * scale + pad
            sy1 = (max(ys) + 0.5) * scale + pad
            stroke_entries.append((stroke, shape, diameter, radius, sx0, sy0, sx1, sy1))

        if not stroke_entries:
            return

        tile_step = max(1, int(BRUSH_MASK_TILE_SIZE))
        painter.save()
        if is_trans:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.setOpacity(clamped_alpha / 255.0)
        elif c_rgba.alpha() == 255 or eff_blend == MASK_BLEND_OVERLAY:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setOpacity((c_rgba.alpha() / 255.0) * (clamped_alpha / 255.0))
        else:
            painter.setOpacity(clamped_alpha / 255.0)

        try:
            for ty0 in range(ly0, ly1, tile_step):
                ty1 = min(ly1, ty0 + tile_step)
                tile_h = ty1 - ty0
                if tile_h <= 0:
                    continue
                for tx0 in range(lx0, lx1, tile_step):
                    tx1 = min(lx1, tx0 + tile_step)
                    tile_w = tx1 - tx0
                    if tile_w <= 0:
                        continue

                    overlapping = [
                        entry
                        for entry in stroke_entries
                        if entry[6] >= tx0 and entry[4] <= tx1 and entry[7] >= ty0 and entry[5] <= ty1
                    ]
                    if not any(not entry[0].eraser for entry in overlapping):
                        continue

                    layer = QImage(tile_w, tile_h, QImage.Format.Format_ARGB32_Premultiplied)
                    layer.fill(Qt.GlobalColor.transparent)

                    lp = QPainter(layer)
                    try:
                        for stroke, shape, diameter, radius, _sx0, _sy0, _sx1, _sy1 in overlapping:
                            pts = [
                                QPointF((px + 0.5) * scale - tx0, (py + 0.5) * scale - ty0)
                                for px, py in stroke.points
                            ]

                            if stroke.eraser:
                                lp.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
                                stroke_color = QColor(0, 0, 0, 0)
                            else:
                                lp.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
                                stroke_color = draw_color

                            if shape == BRUSH_SHAPE_SQUARE:
                                lp.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                                lp.setPen(Qt.PenStyle.NoPen)
                                lp.setBrush(QBrush(stroke_color))
                                if len(pts) == 1:
                                    pt = pts[0]
                                    lp.drawRect(
                                        QRectF(
                                            pt.x() - radius,
                                            pt.y() - radius,
                                            diameter,
                                            diameter,
                                        )
                                    )
                                else:
                                    for i in range(len(pts) - 1):
                                        p0, p1 = pts[i], pts[i + 1]
                                        poly = _square_segment_polygon(
                                            p0.x(), p0.y(), p1.x(), p1.y(), radius
                                        )
                                        lp.drawPolygon(poly)
                            else:
                                use_aa = diameter > 1.5
                                lp.setRenderHint(QPainter.RenderHint.Antialiasing, use_aa)
                                if len(pts) == 1:
                                    lp.setPen(Qt.PenStyle.NoPen)
                                    lp.setBrush(QBrush(stroke_color))
                                    if not use_aa:
                                        pt = pts[0]
                                        lp.drawRect(
                                            QRectF(
                                                pt.x() - radius,
                                                pt.y() - radius,
                                                diameter,
                                                diameter,
                                            )
                                        )
                                    else:
                                        lp.drawEllipse(pts[0], radius, radius)
                                else:
                                    pen = QPen(
                                        stroke_color,
                                        diameter,
                                        Qt.PenStyle.SolidLine,
                                        Qt.PenCapStyle.RoundCap,
                                        Qt.PenJoinStyle.RoundJoin,
                                    )
                                    lp.setPen(pen)
                                    lp.setBrush(Qt.BrushStyle.NoBrush)
                                    path = QPainterPath(pts[0])
                                    for pt in pts[1:]:
                                        path.lineTo(pt)
                                    lp.drawPath(path)
                    finally:
                        lp.end()

                    dest_pt = QPointF(margin_offset + tx0, margin_offset + ty0)
                    if not is_trans and 0 < c_rgba.alpha() < 255 and eff_blend != MASK_BLEND_OVERLAY:
                        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
                        painter.setOpacity(clamped_alpha / 255.0)
                        painter.drawImage(dest_pt, layer)
                        plus_op = (c_rgba.alpha() / 255.0) * (clamped_alpha / 255.0)
                        if plus_op > 0.0:
                            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
                            painter.setOpacity(plus_op)
                            painter.drawImage(dest_pt, layer)
                    else:
                        painter.drawImage(dest_pt, layer)
        finally:
            painter.restore()


class _BrushSizeSpinBox(QSpinBox):
    """支援於數字框內直接按 Enter 套用與 Esc 退回／退出的筆刷大小數值框。"""

    apply_requested = pyqtSignal()
    cancel_requested = pyqtSignal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.interpretText()
            self.apply_requested.emit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.cancel_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _BrushOptionWidget(QWidget):
    """筆刷裁切器浮動參數面板內容（筆刷大小、圓形／方形、擦除模式、清除與套用）。"""

    size_changed = pyqtSignal(int)
    shape_changed = pyqtSignal(str)
    eraser_toggled = pyqtSignal(bool)
    clear_requested = pyqtSignal()
    apply_requested = pyqtSignal()
    cancel_requested = pyqtSignal()

    def __init__(self, brush_size: int, brush_shape: str, eraser: bool = False, parent=None):
        super().__init__(parent)
        self._syncing = False
        self._density = "normal"
        self._shape = _normalize_brush_shape(brush_shape)

        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(6)

        # 第 1 列：筆刷大小滑桿 + SpinBox
        self._size_row = QHBoxLayout()
        self._size_row.setContentsMargins(0, 0, 0, 0)
        self._size_row.setSpacing(8)

        self.lbl_size = QLabel(t("cutter.brush.size"), self)
        self.lbl_size.setObjectName("MagicWandLabel")
        self._size_row.addWidget(self.lbl_size)

        self.slider_size = QSlider(Qt.Orientation.Horizontal, self)
        self.slider_size.setObjectName("MagicWandSlider")
        self.slider_size.setRange(BRUSH_MIN_SIZE, BRUSH_MAX_SIZE)
        self.slider_size.setFixedWidth(120)
        self.slider_size.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._size_row.addWidget(self.slider_size)

        self.spin_size = _BrushSizeSpinBox(self)
        self.spin_size.setObjectName("MagicWandSpinBox")
        self.spin_size.setRange(BRUSH_MIN_SIZE, BRUSH_MAX_SIZE)
        self.spin_size.setFixedSize(74, 26)
        self._size_row.addWidget(self.spin_size)

        self._root_layout.addLayout(self._size_row)

        # 第 2 列：圓形 / 方形 + 擦除模式
        self._shape_row = QHBoxLayout()
        self._shape_row.setContentsMargins(0, 0, 0, 0)
        self._shape_row.setSpacing(6)

        self.btn_round = QPushButton(t("cutter.brush.round"), self)
        self.btn_round.setObjectName("RegionCutModeButton")
        self.btn_round.setCheckable(True)
        self.btn_round.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_round.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._shape_row.addWidget(self.btn_round)

        self.btn_square = QPushButton(t("cutter.brush.square"), self)
        self.btn_square.setObjectName("RegionCutModeButton")
        self.btn_square.setCheckable(True)
        self.btn_square.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_square.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._shape_row.addWidget(self.btn_square)

        self.btn_eraser = QPushButton(t("cutter.brush.eraser"), self)
        self.btn_eraser.setObjectName("BrushEraserButton")
        self.btn_eraser.setCheckable(True)
        self.btn_eraser.setToolTip(t("cutter.brush.eraser_tooltip"))
        self.btn_eraser.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_eraser.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._shape_row.addWidget(self.btn_eraser)

        self._root_layout.addLayout(self._shape_row)

        # 第 3 列：清除 + 套用
        self._action_row = QHBoxLayout()
        self._action_row.setContentsMargins(0, 0, 0, 0)
        self._action_row.setSpacing(6)

        self.btn_clear = QPushButton(t("cutter.brush.clear"), self)
        self.btn_clear.setObjectName("RegionCutSwitchButton")
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._action_row.addWidget(self.btn_clear)

        self._action_row.addStretch()

        self.btn_apply = QPushButton(t("cutter.common.apply"), self)
        self.btn_apply.setObjectName("MagicWandApplyButton")
        self.btn_apply.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._action_row.addWidget(self.btn_apply)

        self._root_layout.addLayout(self._action_row)

        self.sync_state(
            brush_size,
            brush_shape,
            eraser,
            has_strokes=False,
            has_positive_strokes=False,
        )

        self.slider_size.valueChanged.connect(self._on_slider_value_changed)
        self.spin_size.valueChanged.connect(self._on_spin_value_changed)
        self.spin_size.apply_requested.connect(self.apply_requested)
        self.spin_size.cancel_requested.connect(self.cancel_requested)
        self.btn_round.clicked.connect(self._on_round_clicked)
        self.btn_square.clicked.connect(self._on_square_clicked)
        self.btn_eraser.toggled.connect(self._on_eraser_toggled)
        self.btn_clear.clicked.connect(self.clear_requested)
        self.btn_apply.clicked.connect(self.apply_requested)

    def retranslate_ui(self) -> None:
        self.btn_eraser.setToolTip(t("cutter.brush.eraser_tooltip"))
        self.set_density(self._density)

    def set_density(self, density: str) -> None:
        if density not in ("normal", "compact", "mini"):
            density = "normal"
        self._density = density
        if density == "mini":
            self._root_layout.setSpacing(4)
            self._size_row.setSpacing(5)
            self._shape_row.setSpacing(4)
            self._action_row.setSpacing(4)
            self.lbl_size.setText(t("cutter.brush.size_mini"))
            self.slider_size.setFixedWidth(68)
            self.spin_size.setFixedSize(52, 21)
            self.btn_round.setText(t("cutter.brush.round_mini"))
            self.btn_square.setText(t("cutter.brush.square_mini"))
            self.btn_eraser.setText(t("cutter.brush.eraser_mini"))
            self.btn_clear.setText(t("cutter.brush.clear_mini"))
            self.btn_apply.setText(t("cutter.common.apply_mini"))
        elif density == "compact":
            self._root_layout.setSpacing(5)
            self._size_row.setSpacing(6)
            self._shape_row.setSpacing(5)
            self._action_row.setSpacing(5)
            self.lbl_size.setText(t("cutter.brush.size"))
            self.slider_size.setFixedWidth(92)
            self.spin_size.setFixedSize(58, 22)
            self.btn_round.setText(t("cutter.brush.round"))
            self.btn_square.setText(t("cutter.brush.square"))
            self.btn_eraser.setText(t("cutter.brush.eraser"))
            self.btn_clear.setText(t("cutter.brush.clear"))
            self.btn_apply.setText(t("cutter.common.apply"))
        else:
            self._root_layout.setSpacing(6)
            self._size_row.setSpacing(8)
            self._shape_row.setSpacing(6)
            self._action_row.setSpacing(6)
            self.lbl_size.setText(t("cutter.brush.size"))
            self.slider_size.setFixedWidth(120)
            self.spin_size.setFixedSize(74, 26)
            self.btn_round.setText(t("cutter.brush.round"))
            self.btn_square.setText(t("cutter.brush.square"))
            self.btn_eraser.setText(t("cutter.brush.eraser"))
            self.btn_clear.setText(t("cutter.brush.clear"))
            self.btn_apply.setText(t("cutter.common.apply"))
        self.updateGeometry()

    def sync_state(
        self,
        brush_size: int,
        brush_shape: str,
        eraser: bool,
        *,
        has_strokes: bool,
        has_positive_strokes: bool,
    ) -> None:
        self._syncing = True
        try:
            clamped = _clamp_brush_size(brush_size)
            shape = _normalize_brush_shape(brush_shape)
            self._shape = shape
            self.slider_size.setValue(clamped)
            self.spin_size.setValue(clamped)
            self.btn_round.setChecked(shape == BRUSH_SHAPE_ROUND)
            self.btn_square.setChecked(shape == BRUSH_SHAPE_SQUARE)
            self.btn_eraser.setChecked(bool(eraser))
            self.btn_clear.setEnabled(bool(has_strokes))
            self.btn_apply.setEnabled(bool(has_positive_strokes))
        finally:
            self._syncing = False

    def _on_slider_value_changed(self, value: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.spin_size.setValue(value)
        finally:
            self._syncing = False
        self.size_changed.emit(value)

    def _on_spin_value_changed(self, value: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.slider_size.setValue(value)
        finally:
            self._syncing = False
        self.size_changed.emit(value)

    def _on_round_clicked(self) -> None:
        if self._syncing:
            return
        changed = self._shape != BRUSH_SHAPE_ROUND
        self._shape = BRUSH_SHAPE_ROUND
        self._syncing = True
        try:
            self.btn_round.setChecked(True)
            self.btn_square.setChecked(False)
        finally:
            self._syncing = False
        if changed:
            self.shape_changed.emit(BRUSH_SHAPE_ROUND)

    def _on_square_clicked(self) -> None:
        if self._syncing:
            return
        changed = self._shape != BRUSH_SHAPE_SQUARE
        self._shape = BRUSH_SHAPE_SQUARE
        self._syncing = True
        try:
            self.btn_round.setChecked(False)
            self.btn_square.setChecked(True)
        finally:
            self._syncing = False
        if changed:
            self.shape_changed.emit(BRUSH_SHAPE_SQUARE)

    def _on_eraser_toggled(self, checked: bool) -> None:
        if not self._syncing:
            self.eraser_toggled.emit(bool(checked))


class BrushCutter(Cutter):
    """筆刷塗抹裁切器：左鍵自由塗抹／局部擦除草稿 -> 調整大小形狀 -> Enter 或套用合併提交遮罩。"""

    cutter_id = "brush_cutter"
    display_name_key = "cutter.brush.name"
    accent = "amber"
    menu_accent_hex = "#d97706"

    def __init__(
        self,
        *,
        brush_size: int = DEFAULT_BRUSH_SIZE,
        brush_shape: str = DEFAULT_BRUSH_SHAPE,
        on_settings_changed: Optional[Callable[[int, str], None]] = None,
    ):
        self.brush_size: int = _clamp_brush_size(brush_size)
        self.brush_shape: str = _normalize_brush_shape(brush_shape)
        self._on_settings_changed = on_settings_changed

        self.eraser_mode: bool = False
        self._strokes: list[BrushStroke] = []
        self._current_points: list[tuple[int, int]] = []
        self._is_drawing: bool = False

        self._active_ctx: Optional[CanvasContext] = None
        self._option_widget: Optional[_BrushOptionWidget] = None

    def configure_settings(
        self,
        *,
        brush_size: Optional[int] = None,
        brush_shape: Optional[str] = None,
        on_settings_changed: Optional[Callable[[int, str], None]] = None,
    ) -> None:
        """從主程式設定注入記憶的筆刷尺寸／形狀與持久化 Callback。"""
        if brush_size is not None:
            self.brush_size = _clamp_brush_size(brush_size)
        if brush_shape is not None:
            self.brush_shape = _normalize_brush_shape(brush_shape)
        if on_settings_changed is not None:
            self._on_settings_changed = on_settings_changed
        self._sync_option_widget()

    @property
    def has_strokes(self) -> bool:
        return bool(self._strokes or (self._is_drawing and self._current_points))

    @property
    def has_positive_strokes(self) -> bool:
        if any((not s.eraser) and s.points for s in self._strokes):
            return True
        return bool(self._is_drawing and (not self.eraser_mode) and self._current_points)

    def reset(self) -> None:
        self.eraser_mode = False
        self._strokes.clear()
        self._current_points.clear()
        self._is_drawing = False
        self._sync_option_widget()

    def enter(self, ctx: CanvasContext) -> None:
        super().enter(ctx)
        self._active_ctx = ctx
        self._show_panel(ctx, preserve_user_pos=False)

    def exit(self, ctx: CanvasContext) -> None:
        self._active_ctx = None
        super().exit(ctx)

    def retranslate_ui(self) -> None:
        if self._option_widget is not None:
            self._option_widget.retranslate_ui()

    def get_hint(self) -> tuple[str, str, str]:
        if self.eraser_mode:
            step = t("cutter.brush.step_eraser")
        elif self.has_positive_strokes:
            step = t("cutter.brush.step1")
        else:
            step = t("cutter.brush.step0")
        return (t("cutter.brush.name"), step, self.accent)

    def get_compact_hint(self) -> tuple[str, str, str]:
        if self.eraser_mode:
            step = t("cutter.brush.step_eraser_compact")
        elif self.has_positive_strokes:
            step = t("cutter.brush.step1_compact")
        else:
            step = t("cutter.brush.step0_compact")
        return (t("cutter.brush.name_compact"), step, self.accent)

    def _notify_settings_changed(self) -> None:
        if self._on_settings_changed is not None:
            self._on_settings_changed(self.brush_size, self.brush_shape)

    def _ensure_option_widget(self) -> _BrushOptionWidget:
        if self._option_widget is None:
            widget = _BrushOptionWidget(
                self.brush_size,
                self.brush_shape,
                self.eraser_mode,
            )
            widget.size_changed.connect(self._on_panel_size_changed)
            widget.shape_changed.connect(self._on_panel_shape_changed)
            widget.eraser_toggled.connect(self._on_panel_eraser_toggled)
            widget.clear_requested.connect(self._on_panel_clear_requested)
            widget.apply_requested.connect(self._on_panel_apply_requested)
            widget.cancel_requested.connect(self._on_panel_cancel_requested)
            self._option_widget = widget
        self._sync_option_widget()
        return self._option_widget

    def _sync_option_widget(self) -> None:
        if self._option_widget is not None:
            self._option_widget.sync_state(
                self.brush_size,
                self.brush_shape,
                self.eraser_mode,
                has_strokes=self.has_strokes,
                has_positive_strokes=self.has_positive_strokes,
            )

    def _show_panel(self, ctx: CanvasContext, *, preserve_user_pos: bool = True) -> None:
        widget = self._ensure_option_widget()
        ctx.show_floating_panel(
            widget,
            QPoint(0, 0),
            title=self.display_name,
            preserve_user_pos=preserve_user_pos,
        )

    def _on_panel_size_changed(self, size: int) -> None:
        self.set_brush_size(self._active_ctx, size)

    def _on_panel_shape_changed(self, shape: str) -> None:
        self.set_brush_shape(self._active_ctx, shape)

    def _on_panel_eraser_toggled(self, eraser: bool) -> None:
        self.set_eraser_mode(self._active_ctx, eraser)

    def _on_panel_clear_requested(self) -> None:
        if self._active_ctx is not None:
            self.clear_strokes(self._active_ctx)

    def _on_panel_apply_requested(self) -> None:
        if self._active_ctx is not None:
            self.apply_cut(self._active_ctx)

    def _on_panel_cancel_requested(self) -> None:
        if self._active_ctx is not None:
            if not self.on_back_or_cancel(self._active_ctx):
                self._active_ctx.cancel_cutter()

    def set_brush_size(self, ctx: Optional[CanvasContext], size: int) -> None:
        clamped = _clamp_brush_size(size)
        if clamped != self.brush_size:
            self.brush_size = clamped
            self._notify_settings_changed()
        self._sync_option_widget()
        if ctx is not None:
            ctx.request_repaint()

    def set_brush_shape(self, ctx: Optional[CanvasContext], shape: str) -> None:
        normalized = _normalize_brush_shape(shape)
        if normalized != self.brush_shape:
            self.brush_shape = normalized
            self._notify_settings_changed()
        self._sync_option_widget()
        if ctx is not None:
            ctx.request_repaint()

    def set_eraser_mode(self, ctx: Optional[CanvasContext], eraser: bool) -> None:
        self.eraser_mode = bool(eraser)
        self._sync_option_widget()
        if ctx is not None:
            ctx.sync_hint()
            ctx.request_repaint()

    def clear_strokes(self, ctx: CanvasContext) -> None:
        self._strokes.clear()
        self._current_points.clear()
        self._is_drawing = False
        self._sync_option_widget()
        ctx.sync_hint()
        ctx.request_repaint()

    def _collect_all_strokes(self) -> list[BrushStroke]:
        all_strokes = list(self._strokes)
        if self._is_drawing and self._current_points:
            all_strokes.append(
                BrushStroke(
                    points=tuple(self._current_points),
                    size=self.brush_size,
                    shape=self.brush_shape,
                    eraser=self.eraser_mode,
                )
            )
        return all_strokes

    def _finalize_active_stroke(self) -> None:
        if self._is_drawing and self._current_points:
            self._strokes.append(
                BrushStroke(
                    points=tuple(self._current_points),
                    size=self.brush_size,
                    shape=self.brush_shape,
                    eraser=self.eraser_mode,
                )
            )
        self._current_points.clear()
        self._is_drawing = False

    def build_mask(self, ctx: CanvasContext) -> Optional[BrushMaskItem]:
        """根據裁切器生成遮罩。"""
        all_strokes = self._collect_all_strokes()
        if not any((not s.eraser) and s.points for s in all_strokes):
            return None
        return BrushMaskItem(
            strokes=tuple(all_strokes),
            image_size=ctx.image_size(),
        )

    def get_preview_mask(self, ctx: CanvasContext) -> tuple[Optional[MaskItem], int]:
        mask = self.build_mask(ctx)
        if mask is None:
            return None, 0
        return mask, 178

    def apply_cut(self, ctx: CanvasContext) -> bool:
        self._finalize_active_stroke()
        mask = self.build_mask(ctx)
        if mask is None:
            self._sync_option_widget()
            ctx.sync_hint()
            return False
        return ctx.commit_mask(mask)

    def on_mouse_press(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        img_pt = ctx.widget_to_image(local_pos)
        self._is_drawing = True
        self._current_points = [(img_pt.x(), img_pt.y())]
        self._sync_option_widget()
        ctx.sync_hint()
        ctx.request_repaint()
        return True

    def on_mouse_move(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> bool:
        if self._is_drawing:
            pt = (img_pt.x(), img_pt.y())
            if not self._current_points or self._current_points[-1] != pt:
                self._current_points.append(pt)
        ctx.request_repaint()
        return True

    def on_mouse_release(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        if self._is_drawing:
            self._finalize_active_stroke()
            self._sync_option_widget()
            ctx.sync_hint()
            ctx.request_repaint()
            return True
        return False

    def on_back_or_cancel(self, ctx: CanvasContext) -> bool:
        if self._is_drawing:
            self._current_points.clear()
            self._is_drawing = False
            self._sync_option_widget()
            ctx.sync_hint()
            ctx.request_repaint()
            return True
        if self._strokes:
            self._strokes.pop()
            self._sync_option_widget()
            ctx.sync_hint()
            ctx.request_repaint()
            return True
        return False

    def on_key_press(self, ctx: CanvasContext, key: int) -> bool:
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.has_positive_strokes:
                self.apply_cut(ctx)
            return True
        if key == Qt.Key.Key_BracketLeft:
            self.set_brush_size(ctx, _brush_size_step(self.brush_size, -1))
            return True
        if key == Qt.Key.Key_BracketRight:
            self.set_brush_size(ctx, _brush_size_step(self.brush_size, 1))
            return True
        return False

    def paint_overlay(self, painter: QPainter, ctx: CanvasContext) -> None:
        hover_pt = ctx.hover_image_pos()
        if hover_pt is None:
            return

        scale = ctx.scale()
        if scale <= 0.0:
            return

        w_pt = ctx.image_to_widget(hover_pt)
        cx = w_pt.x() + 0.5 * scale
        cy = w_pt.y() + 0.5 * scale
        diameter = max(1.0, self.brush_size * scale)
        half = diameter / 2.0
        outline_rect = QRectF(cx - half, cy - half, diameter, diameter)

        outer_pen = QPen(QColor("#0f172a"), 3.0, Qt.PenStyle.SolidLine)
        inner_color = QColor("#38bdf8") if self.eraser_mode else QColor("#fbbf24")
        inner_style = Qt.PenStyle.DashLine if self.eraser_mode else Qt.PenStyle.SolidLine
        inner_pen = QPen(inner_color, 1.5, inner_style)

        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.brush_shape == BRUSH_SHAPE_SQUARE:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            painter.setPen(outer_pen)
            painter.drawRect(outline_rect)
            painter.setPen(inner_pen)
            painter.drawRect(outline_rect)
        else:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(outer_pen)
            painter.drawEllipse(outline_rect)
            painter.setPen(inner_pen)
            painter.drawEllipse(outline_rect)

        if diameter < 8.0:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor("#0f172a")))
            painter.drawEllipse(QPointF(cx, cy), 2.2, 2.2)
            painter.setBrush(QBrush(inner_color))
            painter.drawEllipse(QPointF(cx, cy), 1.3, 1.3)

        painter.restore()

    def draw_menu_icon(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        color: QColor,
    ) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(color))

        # 斜向漸細畫筆筆桿（右上圓鈍尾端向中段金屬套圈處收窄）
        handle = QPainterPath()
        handle.moveTo(cx + 6.3, cy - 9.1)
        handle.quadTo(cx + 9.4, cy - 10.2, cx + 9.8, cy - 7.7)
        handle.quadTo(cx + 10.0, cy - 6.4, cx + 8.7, cy - 5.1)
        handle.lineTo(cx + 1.6, cy + 0.8)
        handle.lineTo(cx - 0.8, cy - 1.6)
        handle.closeSubpath()
        painter.drawPath(handle)

        # 飽滿彎曲毛筆頭（與筆桿間保留清晰負空間套圈分界，向左下自然收尖）
        tip = QPainterPath()
        tip.moveTo(cx - 2.0, cy - 0.4)
        tip.lineTo(cx + 0.4, cy + 2.0)
        tip.cubicTo(cx + 0.1, cy + 6.6, cx - 3.3, cy + 9.4, cx - 9.6, cy + 9.0)
        tip.cubicTo(cx - 6.6, cy + 6.9, cx - 6.8, cy + 1.0, cx - 2.0, cy - 0.4)
        tip.closeSubpath()
        painter.drawPath(tip)

        painter.restore()
