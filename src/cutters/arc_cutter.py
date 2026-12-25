from __future__ import annotations

import math
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
)
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from src.constants import (
    ARC_CURVE_BEZIER,
    ARC_CURVE_CIRCULAR,
    CUTTER_CONTROL_CURSOR,
    CUTTER_CONTROL_PANEL,
    DEFAULT_ARC_CURVE_MODE,
    DEFAULT_CUTTER_CONTROL_MODE,
    VALID_ARC_CURVE_MODES,
    VALID_CUTTER_CONTROL_MODES,
)
from src.cutters.base import CanvasContext, Cutter, MaskItem
from src.cutters.helpers import (
    EDGE_HIT_TOLERANCE,
    draw_cross_marker,
    get_invert_outer_rect,
    paint_mask_shape,
)
from src.i18n import t

# 正圓弧最大正規化弧高比例（0.5 為標準 180° 半月，1.5 允許深優弧且避免退化失控）
ARC_MAX_CIRCULAR_H = 1.5
# 弧高小於 0.5px 視為直線
ARC_STRAIGHT_PIXEL_EPS = 0.5
# 最小有效弦長
ARC_MIN_CHORD_LENGTH = 1.0
# 微調副邊時距弦線 Widget 距離 <= 6px 自動吸附歸零為直線
ARC_SECONDARY_SNAP_PX = 6.0


def _to_xy(pt: tuple[float, float] | QPoint | QPointF) -> tuple[float, float]:
    if isinstance(pt, (QPoint, QPointF)):
        return float(pt.x()), float(pt.y())
    return float(pt[0]), float(pt[1])


def world_to_chord_ratio(
    p1: tuple[float, float] | QPoint | QPointF,
    p2: tuple[float, float] | QPoint | QPointF,
    pt: tuple[float, float] | QPoint | QPointF,
) -> tuple[float, float]:
    """將世界／影像座標 pt 轉換為相對於弦向量 p1 -> p2 的局部正規化座標 (u, h)。"""
    x1, y1 = _to_xy(p1)
    x2, y2 = _to_xy(p2)
    px, py = _to_xy(pt)

    dx = x2 - x1
    dy = y2 - y1
    len_sq = dx * dx + dy * dy
    if len_sq < 1e-12:
        return (0.5, 0.0)

    rx = px - x1
    ry = py - y1
    u = (rx * dx + ry * dy) / len_sq
    h = (-rx * dy + ry * dx) / len_sq
    return (u, h)


def chord_ratio_to_world(
    p1: tuple[float, float] | QPoint | QPointF,
    p2: tuple[float, float] | QPoint | QPointF,
    ratio: tuple[float, float],
) -> QPointF:
    """將相對於弦向量 p1 -> p2 的局部正規化座標 (u, h) 還原為世界座標 QPointF。"""
    x1, y1 = _to_xy(p1)
    x2, y2 = _to_xy(p2)
    u, h = float(ratio[0]), float(ratio[1])

    dx = x2 - x1
    dy = y2 - y1
    return QPointF(x1 + u * dx - h * dy, y1 + u * dy + h * dx)


def clamp_circular_ratio(ratio: tuple[float, float]) -> tuple[float, float]:
    """將比例約束為正圓弧對稱中垂線比例 (0.5, h_clamped)。"""
    h = max(-ARC_MAX_CIRCULAR_H, min(ARC_MAX_CIRCULAR_H, float(ratio[1])))
    return (0.5, h)


def append_arc_edge_to_path(
    path: QPainterPath,
    start: QPointF,
    end: QPointF,
    mid_pt: QPointF,
    curve_mode: str,
) -> None:
    """從 start 至 end 沿指定 mid_pt 與曲線模式加入一段邊線（Quadratic Bézier 或 Circular Arc）。"""
    dx = end.x() - start.x()
    dy = end.y() - start.y()
    chord_len = math.hypot(dx, dy)
    if chord_len < 1e-6:
        path.lineTo(end)
        return

    ux, uy = dx / chord_len, dy / chord_len
    nx, ny = -uy, ux
    s = (mid_pt.x() - start.x()) * nx + (mid_pt.y() - start.y()) * ny
    if abs(s) < ARC_STRAIGHT_PIXEL_EPS:
        path.lineTo(end)
        return

    if curve_mode == ARC_CURVE_CIRCULAR:
        h_eff = max(-ARC_MAX_CIRCULAR_H, min(ARC_MAX_CIRCULAR_H, s / chord_len))
        if abs(h_eff) * chord_len < ARC_STRAIGHT_PIXEL_EPS:
            path.lineTo(end)
            return

        mx = (start.x() + end.x()) * 0.5
        my = (start.y() + end.y()) * 0.5
        sym_mid = QPointF(mx + h_eff * chord_len * nx, my + h_eff * chord_len * ny)

        dc = 0.5 * chord_len * (h_eff - 1.0 / (4.0 * h_eff))
        cx = mx + dc * nx
        cy = my + dc * ny
        radius = 0.5 * chord_len * (abs(h_eff) + 1.0 / (4.0 * abs(h_eff)))

        # Qt arcTo 使用 Y 向上為正的角度系統，因此 dy 取負號
        a1 = math.degrees(math.atan2(-(start.y() - cy), start.x() - cx)) % 360.0
        am = math.degrees(math.atan2(-(sym_mid.y() - cy), sym_mid.x() - cx)) % 360.0
        a2 = math.degrees(math.atan2(-(end.y() - cy), end.x() - cx)) % 360.0

        ccw_12 = (a2 - a1) % 360.0
        ccw_1m = (am - a1) % 360.0
        sweep = ccw_12 if (0.0 < ccw_1m < ccw_12) else (ccw_12 - 360.0)
        path.arcTo(QRectF(cx - radius, cy - radius, radius * 2.0, radius * 2.0), a1, sweep)
        return

    # 預設自由弓型：令 mid_pt 為 Quadratic Bézier t=0.5 通過點，反推控制點 C
    ctrl = QPointF(
        2.0 * mid_pt.x() - 0.5 * (start.x() + end.x()),
        2.0 * mid_pt.y() - 0.5 * (start.y() + end.y()),
    )
    path.quadTo(ctrl, end)


def build_arc_shape_path(
    p1: QPointF,
    p2: QPointF,
    arc1_ratio: tuple[float, float],
    arc2_ratio: tuple[float, float],
    curve_mode: str,
) -> QPainterPath:
    """建立由主弧 (p1 -> p2) 與副邊 (p2 -> p1) 組成的連續閉合 QPainterPath。"""
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)

    if curve_mode == ARC_CURVE_CIRCULAR:
        r1 = clamp_circular_ratio(arc1_ratio)
        r2 = clamp_circular_ratio(arc2_ratio)
    else:
        r1 = (float(arc1_ratio[0]), float(arc1_ratio[1]))
        r2 = (float(arc2_ratio[0]), float(arc2_ratio[1]))

    m1 = chord_ratio_to_world(p1, p2, r1)
    m2 = chord_ratio_to_world(p1, p2, r2)

    path.moveTo(p1)
    append_arc_edge_to_path(path, p1, p2, m1, curve_mode)
    append_arc_edge_to_path(path, p2, p1, m2, curve_mode)
    path.closeSubpath()
    return path


def arc_shape_has_valid_area(
    p1: tuple[float, float] | QPoint | QPointF,
    p2: tuple[float, float] | QPoint | QPointF,
    arc1_ratio: tuple[float, float],
    arc2_ratio: tuple[float, float],
    curve_mode: str,
) -> bool:
    """檢查弧形閉合區域是否具有非退化的有效面積。"""
    x1, y1 = _to_xy(p1)
    x2, y2 = _to_xy(p2)
    chord_len = math.hypot(x2 - x1, y2 - y1)
    if chord_len < ARC_MIN_CHORD_LENGTH:
        return False

    if curve_mode == ARC_CURVE_CIRCULAR:
        u1, h1 = clamp_circular_ratio(arc1_ratio)
        u2, h2 = clamp_circular_ratio(arc2_ratio)
    else:
        u1, h1 = float(arc1_ratio[0]), float(arc1_ratio[1])
        u2, h2 = float(arc2_ratio[0]), float(arc2_ratio[1])

    if abs(h1) * chord_len < ARC_STRAIGHT_PIXEL_EPS:
        u1, h1 = 0.5, 0.0
    if abs(h2) * chord_len < ARC_STRAIGHT_PIXEL_EPS:
        u2, h2 = 0.5, 0.0

    if abs(h1 - h2) * chord_len >= ARC_STRAIGHT_PIXEL_EPS:
        return True

    if (
        curve_mode == ARC_CURVE_BEZIER
        and (
            abs(h1) * chord_len >= ARC_STRAIGHT_PIXEL_EPS
            or abs(h2) * chord_len >= ARC_STRAIGHT_PIXEL_EPS
        )
        and abs(u1 - u2) * chord_len >= ARC_STRAIGHT_PIXEL_EPS
    ):
        return True

    return False


@dataclass(frozen=True)
class ArcMaskItem(MaskItem):
    """弧形影像遮罩資料與繪製實作（支援自由弓型、正圓弧半月、雙邊新月／葉片與切內／切外反選）。"""

    p1: tuple[float, float]
    p2: tuple[float, float]
    arc1_ratio: tuple[float, float]
    arc2_ratio: tuple[float, float] = (0.5, 0.0)
    curve_mode: str = DEFAULT_ARC_CURVE_MODE
    invert: bool = False

    def cache_key(self) -> Hashable:
        return (
            'arc_mask',
            self.p1,
            self.p2,
            self.arc1_ratio,
            self.arc2_ratio,
            self.curve_mode,
            self.invert,
            self.transparent,
            self.color,
            self.blend_mode,
        )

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
        if scale <= 0.0 or not arc_shape_has_valid_area(
            self.p1,
            self.p2,
            self.arc1_ratio,
            self.arc2_ratio,
            self.curve_mode,
        ):
            return

        sp1 = QPointF(margin_offset + self.p1[0] * scale, margin_offset + self.p1[1] * scale)
        sp2 = QPointF(margin_offset + self.p2[0] * scale, margin_offset + self.p2[1] * scale)
        shape_path = build_arc_shape_path(
            sp1,
            sp2,
            self.arc1_ratio,
            self.arc2_ratio,
            self.curve_mode,
        )

        is_transparent = self.transparent if transparent is None else bool(transparent)
        mask_color = self.color if color is None else color

        painter.save()
        if self.invert:
            outer = QPainterPath()
            outer.setFillRule(Qt.FillRule.OddEvenFill)
            outer.addRect(get_invert_outer_rect(painter))
            outer.addPath(shape_path)
            paint_mask_shape(
                painter,
                lambda: painter.drawPath(outer),
                alpha=alpha,
                color=mask_color,
                transparent=is_transparent,
                blend_mode=self.blend_mode,
            )
        else:
            paint_mask_shape(
                painter,
                lambda: painter.drawPath(shape_path),
                alpha=alpha,
                color=mask_color,
                transparent=is_transparent,
                blend_mode=self.blend_mode,
            )
        painter.restore()


class ArcCutControlWidget(QWidget):
    """弧形裁切器專用浮動控制列（切框內／外、自由弧／圓弧、拉直副邊、切回指哪切哪、套用）。"""

    invert_changed = pyqtSignal(bool)
    curve_mode_changed = pyqtSignal(str)
    straighten_secondary_requested = pyqtSignal()
    apply_requested = pyqtSignal()
    switch_to_cursor_requested = pyqtSignal()

    def __init__(
        self,
        invert: bool = False,
        curve_mode: str = DEFAULT_ARC_CURVE_MODE,
        can_straighten: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self._syncing = False
        self._invert = bool(invert)
        self._curve_mode = (
            curve_mode if curve_mode in VALID_ARC_CURVE_MODES else DEFAULT_ARC_CURVE_MODE
        )
        self._can_straighten = bool(can_straighten)
        self._density = "normal"

        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(6)

        # Row 1: 切框內 / 切框外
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

        # Row 2: 自由弧 / 圓弧 / 直邊
        self._curve_row = QHBoxLayout()
        self._curve_row.setContentsMargins(0, 0, 0, 0)
        self._curve_row.setSpacing(6)

        self.btn_bezier = QPushButton(t("cutter.arc.bezier"), self)
        self.btn_bezier.setObjectName("RegionCutModeButton")
        self.btn_bezier.setCheckable(True)
        self.btn_bezier.setToolTip(t("cutter.arc.bezier_tooltip"))
        self.btn_bezier.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_bezier.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._curve_row.addWidget(self.btn_bezier)

        self.btn_circular = QPushButton(t("cutter.arc.circular"), self)
        self.btn_circular.setObjectName("RegionCutModeButton")
        self.btn_circular.setCheckable(True)
        self.btn_circular.setToolTip(t("cutter.arc.circular_tooltip"))
        self.btn_circular.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_circular.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._curve_row.addWidget(self.btn_circular)

        self.btn_straighten = QPushButton(t("cutter.arc.straighten"), self)
        self.btn_straighten.setObjectName("RegionCutSwitchButton")
        self.btn_straighten.setToolTip(t("cutter.arc.straighten_tooltip"))
        self.btn_straighten.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_straighten.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._curve_row.addWidget(self.btn_straighten)

        self._root_layout.addLayout(self._curve_row)

        # Row 3: 指哪切哪 + ✓ 套用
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

        self.sync_state(self._invert, self._curve_mode, self._can_straighten)

        self.btn_inside.clicked.connect(self._on_inside_clicked)
        self.btn_outside.clicked.connect(self._on_outside_clicked)
        self.btn_bezier.clicked.connect(self._on_bezier_clicked)
        self.btn_circular.clicked.connect(self._on_circular_clicked)
        self.btn_straighten.clicked.connect(self.straighten_secondary_requested)
        self.btn_cursor_mode.clicked.connect(self.switch_to_cursor_requested)
        self.btn_apply.clicked.connect(self.apply_requested)

    def retranslate_ui(self) -> None:
        self.btn_bezier.setToolTip(t("cutter.arc.bezier_tooltip"))
        self.btn_circular.setToolTip(t("cutter.arc.circular_tooltip"))
        self.btn_straighten.setToolTip(t("cutter.arc.straighten_tooltip"))
        self.btn_cursor_mode.setToolTip(t("cutter.common.cursor_mode_tooltip"))
        self.set_density(self._density)

    def set_density(self, density: str) -> None:
        if density not in ("normal", "compact", "mini"):
            density = "normal"
        self._density = density
        if density == "mini":
            self._root_layout.setSpacing(4)
            self._mode_row.setSpacing(4)
            self._curve_row.setSpacing(4)
            self._action_row.setSpacing(4)
            self.btn_inside.setText(t("cutter.common.cut_inside_mini"))
            self.btn_outside.setText(t("cutter.common.cut_outside_mini"))
            self.btn_bezier.setText(t("cutter.arc.bezier_mini"))
            self.btn_circular.setText(t("cutter.arc.circular_mini"))
            self.btn_straighten.setText(t("cutter.arc.straighten_mini"))
            self.btn_cursor_mode.setText(t("cutter.common.cursor_mode_mini"))
            self.btn_apply.setText(t("cutter.common.apply_mini"))
        elif density == "compact":
            self._root_layout.setSpacing(5)
            self._mode_row.setSpacing(5)
            self._curve_row.setSpacing(5)
            self._action_row.setSpacing(5)
            self.btn_inside.setText(t("cutter.common.cut_inside"))
            self.btn_outside.setText(t("cutter.common.cut_outside"))
            self.btn_bezier.setText(t("cutter.arc.bezier"))
            self.btn_circular.setText(t("cutter.arc.circular"))
            self.btn_straighten.setText(t("cutter.arc.straighten"))
            self.btn_cursor_mode.setText(t("cutter.common.cursor_mode"))
            self.btn_apply.setText(t("cutter.common.apply"))
        else:
            self._root_layout.setSpacing(6)
            self._mode_row.setSpacing(6)
            self._curve_row.setSpacing(6)
            self._action_row.setSpacing(6)
            self.btn_inside.setText(t("cutter.common.cut_inside"))
            self.btn_outside.setText(t("cutter.common.cut_outside"))
            self.btn_bezier.setText(t("cutter.arc.bezier"))
            self.btn_circular.setText(t("cutter.arc.circular"))
            self.btn_straighten.setText(t("cutter.arc.straighten"))
            self.btn_cursor_mode.setText(t("cutter.common.cursor_mode"))
            self.btn_apply.setText(t("cutter.common.apply"))
        self.updateGeometry()

    def sync_state(self, invert: bool, curve_mode: str, can_straighten: bool) -> None:
        self._invert = bool(invert)
        self._curve_mode = (
            curve_mode if curve_mode in VALID_ARC_CURVE_MODES else DEFAULT_ARC_CURVE_MODE
        )
        self._can_straighten = bool(can_straighten)
        self._syncing = True
        try:
            self.btn_inside.setChecked(not self._invert)
            self.btn_outside.setChecked(self._invert)
            self.btn_bezier.setChecked(self._curve_mode == ARC_CURVE_BEZIER)
            self.btn_circular.setChecked(self._curve_mode == ARC_CURVE_CIRCULAR)
            self.btn_straighten.setEnabled(self._can_straighten)
        finally:
            self._syncing = False

    def _on_inside_clicked(self) -> None:
        if self._syncing:
            return
        changed = self._invert
        self.sync_state(False, self._curve_mode, self._can_straighten)
        if changed:
            self.invert_changed.emit(False)

    def _on_outside_clicked(self) -> None:
        if self._syncing:
            return
        changed = not self._invert
        self.sync_state(True, self._curve_mode, self._can_straighten)
        if changed:
            self.invert_changed.emit(True)

    def _on_bezier_clicked(self) -> None:
        if self._syncing:
            return
        changed = self._curve_mode != ARC_CURVE_BEZIER
        self.sync_state(self._invert, ARC_CURVE_BEZIER, self._can_straighten)
        if changed:
            self.curve_mode_changed.emit(ARC_CURVE_BEZIER)

    def _on_circular_clicked(self) -> None:
        if self._syncing:
            return
        changed = self._curve_mode != ARC_CURVE_CIRCULAR
        self.sync_state(self._invert, ARC_CURVE_CIRCULAR, self._can_straighten)
        if changed:
            self.curve_mode_changed.emit(ARC_CURVE_CIRCULAR)


class ArcCutter(Cutter):
    """弧形裁切器：起點 -> 終點 -> 拉出主弧 -> 拖曳 4 控制點微調（預設自由弓型，Shift/面板切換圓弧，副邊可拉彎成新月／葉片）。"""

    cutter_id = "arc_cutter"
    display_name_key = "cutter.arc.name"
    accent = "amber"
    menu_accent_hex = "#d97706"

    VERTEX_HIT_TOLERANCE = 9.0
    EDGE_HIT_TOLERANCE = EDGE_HIT_TOLERANCE

    _BASE_HINT_KEYS: dict[int, str] = {
        0: "cutter.arc.step0",
        1: "cutter.arc.step1",
        2: "cutter.arc.step2",
    }

    _BASE_COMPACT_HINT_KEYS: dict[int, str] = {
        0: "cutter.arc.step0_compact",
        1: "cutter.arc.step1_compact",
        2: "cutter.arc.step2_compact",
    }

    def __init__(
        self,
        *,
        control_mode: str = DEFAULT_CUTTER_CONTROL_MODE,
        on_control_mode_changed: Optional[Callable[[str], None]] = None,
    ):
        self.phase: int = 0
        self.p1: Optional[QPoint] = None
        self.p2: Optional[QPoint] = None
        self.arc1_ratio: tuple[float, float] = (0.5, 0.0)
        self.arc2_ratio: tuple[float, float] = (0.5, 0.0)
        self.curve_mode: str = DEFAULT_ARC_CURVE_MODE
        self.invert: bool = False
        self._dragging_handle: Optional[str] = None
        self._hovered_handle: Optional[str] = None
        self._phase2_drag_pt: Optional[QPoint] = None
        self._control_mode: str = (
            control_mode
            if control_mode in VALID_CUTTER_CONTROL_MODES
            else DEFAULT_CUTTER_CONTROL_MODE
        )
        self._on_control_mode_changed = on_control_mode_changed
        self._active_ctx: Optional[CanvasContext] = None
        self._control_widget: Optional[ArcCutControlWidget] = None

    @property
    def has_chord(self) -> bool:
        return self.p1 is not None and self.p2 is not None

    @property
    def is_adjusting(self) -> bool:
        return self.phase == 3 and self.has_chord

    @property
    def has_curved_secondary(self) -> bool:
        if not self.has_chord:
            return False
        chord_len = math.hypot(self.p2.x() - self.p1.x(), self.p2.y() - self.p1.y())
        if chord_len < ARC_MIN_CHORD_LENGTH:
            return False
        return abs(self.arc2_ratio[1]) * chord_len >= ARC_STRAIGHT_PIXEL_EPS

    def configure_control_mode(
        self,
        *,
        control_mode: Optional[str] = None,
        on_control_mode_changed: Optional[Callable[[str], None]] = None,
    ) -> None:
        """從主程式設定注入記憶的操作模式與持久化 Callback。"""
        if control_mode is not None and control_mode in VALID_CUTTER_CONTROL_MODES:
            self._control_mode = control_mode
        if on_control_mode_changed is not None:
            self._on_control_mode_changed = on_control_mode_changed

    def supports_control_mode_switch(self) -> bool:
        return True

    def can_toggle_control_mode(self) -> bool:
        return self.is_adjusting

    def get_control_mode(self) -> str:
        return self._control_mode

    def set_control_mode(
        self,
        mode: str,
        ctx: Optional[CanvasContext] = None,
        *,
        notify: bool = True,
    ) -> None:
        if mode not in VALID_CUTTER_CONTROL_MODES:
            mode = DEFAULT_CUTTER_CONTROL_MODE
        changed = mode != self._control_mode
        self._control_mode = mode
        active_ctx = ctx if ctx is not None else self._active_ctx
        if active_ctx is not None:
            self._sync_control_panel(active_ctx, preserve_user_pos=True)
            active_ctx.sync_hint()
            active_ctx.restore_cursor()
            active_ctx.request_repaint()
        if changed and notify and self._on_control_mode_changed is not None:
            self._on_control_mode_changed(self._control_mode)

    def toggle_control_mode(self, ctx: Optional[CanvasContext] = None) -> None:
        if not self.can_toggle_control_mode():
            return
        next_mode = (
            CUTTER_CONTROL_PANEL
            if self._control_mode == CUTTER_CONTROL_CURSOR
            else CUTTER_CONTROL_CURSOR
        )
        self.set_control_mode(next_mode, ctx=ctx, notify=True)

    def reset(self) -> None:
        self.phase = 0
        self.p1 = None
        self.p2 = None
        self.arc1_ratio = (0.5, 0.0)
        self.arc2_ratio = (0.5, 0.0)
        self.curve_mode = DEFAULT_ARC_CURVE_MODE
        self.invert = False
        self._dragging_handle = None
        self._hovered_handle = None
        self._phase2_drag_pt = None

    def enter(self, ctx: CanvasContext) -> None:
        super().enter(ctx)
        self._active_ctx = ctx

    def exit(self, ctx: CanvasContext) -> None:
        self._active_ctx = None
        super().exit(ctx)

    def get_hint(self) -> tuple[str, str, str]:
        title = t("cutter.arc.name")
        if self.phase == 3:
            if self._control_mode == CUTTER_CONTROL_PANEL:
                return (title, t("cutter.arc.step3_panel"), "amber")
            return (title, t("cutter.arc.step3_cursor"), "amber")
        step_key = self._BASE_HINT_KEYS.get(self.phase, self._BASE_HINT_KEYS[0])
        return (title, t(step_key), "amber")

    def get_compact_hint(self) -> tuple[str, str, str]:
        title = t("cutter.arc.name_compact")
        if self.phase == 3:
            if self._control_mode == CUTTER_CONTROL_PANEL:
                return (title, t("cutter.arc.step3_panel_compact"), "amber")
            return (title, t("cutter.arc.step3_cursor_compact"), "amber")
        step_key = self._BASE_COMPACT_HINT_KEYS.get(self.phase, self._BASE_COMPACT_HINT_KEYS[0])
        return (title, t(step_key), "amber")

    def retranslate_ui(self) -> None:
        if self._control_widget is not None:
            self._control_widget.retranslate_ui()

    def uses_hand_cursor(self) -> bool:
        return self.is_adjusting and self._control_mode == CUTTER_CONTROL_PANEL

    @staticmethod
    def _is_shift_pressed() -> bool:
        return bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)

    def _effective_curve_mode(self, *, is_dragging_arc: bool = False) -> str:
        if (self.phase == 2 or is_dragging_arc) and self._is_shift_pressed():
            return ARC_CURVE_CIRCULAR
        return self.curve_mode

    def _effective_ratios(self, curve_mode: str) -> tuple[tuple[float, float], tuple[float, float]]:
        if curve_mode == ARC_CURVE_CIRCULAR:
            return clamp_circular_ratio(self.arc1_ratio), clamp_circular_ratio(self.arc2_ratio)
        return self.arc1_ratio, self.arc2_ratio

    def _sync_widget_state(self) -> None:
        if self._control_widget is not None:
            self._control_widget.sync_state(
                self.invert,
                self.curve_mode,
                self.has_curved_secondary,
            )

    def _ensure_control_widget(self) -> ArcCutControlWidget:
        if self._control_widget is None:
            widget = ArcCutControlWidget(
                invert=self.invert,
                curve_mode=self.curve_mode,
                can_straighten=self.has_curved_secondary,
            )
            widget.invert_changed.connect(self._on_panel_invert_changed)
            widget.curve_mode_changed.connect(self._on_panel_curve_mode_changed)
            widget.straighten_secondary_requested.connect(self._on_panel_straighten_requested)
            widget.apply_requested.connect(self._on_panel_apply_requested)
            widget.switch_to_cursor_requested.connect(self._on_panel_switch_to_cursor)
            self._control_widget = widget
        else:
            self._sync_widget_state()
        return self._control_widget

    def _on_panel_invert_changed(self, invert: bool) -> None:
        if self._active_ctx is not None:
            self.set_invert(self._active_ctx, invert)

    def _on_panel_curve_mode_changed(self, curve_mode: str) -> None:
        if self._active_ctx is not None:
            self.set_curve_mode(self._active_ctx, curve_mode)

    def _on_panel_straighten_requested(self) -> None:
        if self._active_ctx is not None:
            self.straighten_secondary(self._active_ctx)

    def _on_panel_apply_requested(self) -> None:
        if self._active_ctx is not None:
            self.apply_cut(self._active_ctx)

    def _on_panel_switch_to_cursor(self) -> None:
        if self._active_ctx is not None:
            self.set_control_mode(CUTTER_CONTROL_CURSOR, ctx=self._active_ctx, notify=True)

    def set_invert(self, ctx: CanvasContext, invert: bool) -> None:
        new_invert = bool(invert)
        changed = new_invert != self.invert
        self.invert = new_invert
        self._sync_widget_state()
        if changed:
            ctx.request_repaint()

    def set_curve_mode(self, ctx: CanvasContext, curve_mode: str) -> None:
        if curve_mode not in VALID_ARC_CURVE_MODES:
            return
        changed = curve_mode != self.curve_mode
        self.curve_mode = curve_mode
        self._sync_widget_state()
        if changed:
            ctx.request_repaint()

    def straighten_secondary(self, ctx: CanvasContext) -> None:
        changed = self.arc2_ratio != (0.5, 0.0)
        self.arc2_ratio = (0.5, 0.0)
        self._sync_widget_state()
        if changed:
            ctx.request_repaint()

    def _panel_anchor_point(self) -> QPoint:
        if not self.has_chord:
            return QPoint(0, 0)
        r1, r2 = self._effective_ratios(self.curve_mode)
        m1 = chord_ratio_to_world(self.p1, self.p2, r1)
        m2 = chord_ratio_to_world(self.p1, self.p2, r2)
        xs = (float(self.p1.x()), float(self.p2.x()), m1.x(), m2.x())
        ys = (float(self.p1.y()), float(self.p2.y()), m1.y(), m2.y())
        return QPoint(int(round(max(xs))), int(round(max(ys))))

    def _sync_control_panel(
        self,
        ctx: CanvasContext,
        *,
        preserve_user_pos: bool = True,
    ) -> None:
        if self.is_adjusting and self._control_mode == CUTTER_CONTROL_PANEL:
            widget = self._ensure_control_widget()
            ctx.show_floating_panel(
                widget,
                self._panel_anchor_point(),
                title=self.display_name,
                preserve_user_pos=preserve_user_pos,
            )
        else:
            ctx.hide_floating_panel()

    @staticmethod
    def _point_to_segment_dist(
        px: float,
        py: float,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
    ) -> float:
        dx = x2 - x1
        dy = y2 - y1
        seg_len_sq = dx * dx + dy * dy
        if seg_len_sq == 0.0:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg_len_sq))
        proj_x = x1 + t * dx
        proj_y = y1 + t * dy
        return math.hypot(px - proj_x, py - proj_y)

    def _is_near_chord_widget(self, ctx: CanvasContext, pos: QPointF) -> bool:
        if not self.has_chord:
            return False
        wp1 = ctx.image_to_widget(self.p1)
        wp2 = ctx.image_to_widget(self.p2)
        dist = self._point_to_segment_dist(
            pos.x(), pos.y(), wp1.x(), wp1.y(), wp2.x(), wp2.y()
        )
        return dist <= self.VERTEX_HIT_TOLERANCE

    def _widget_handle_positions(
        self,
        ctx: CanvasContext,
        curve_mode: Optional[str] = None,
    ) -> dict[str, QPointF]:
        if not self.has_chord:
            return {}
        mode = curve_mode or self._effective_curve_mode(
            is_dragging_arc=(self._dragging_handle in ('arc1', 'arc2'))
        )
        r1, r2 = self._effective_ratios(mode)
        wp1 = ctx.image_to_widget(self.p1)
        wp2 = ctx.image_to_widget(self.p2)
        w_arc1 = chord_ratio_to_world(wp1, wp2, r1)
        w_arc2 = chord_ratio_to_world(wp1, wp2, r2)
        return {
            'arc1': w_arc1,
            'arc2': w_arc2,
            'p1': wp1,
            'p2': wp2,
        }

    def _hit_test_handle(self, ctx: CanvasContext, pos: QPointF) -> Optional[str]:
        if not self.is_adjusting:
            return None
        handles = self._widget_handle_positions(ctx)
        # 優先順序：arc1 -> arc2 -> p1 -> p2
        for key in ('arc1', 'arc2', 'p1', 'p2'):
            hp = handles.get(key)
            if hp is None:
                continue
            if math.hypot(pos.x() - hp.x(), pos.y() - hp.y()) <= self.VERTEX_HIT_TOLERANCE:
                return key
        return None

    def _widget_shape_path(
        self,
        ctx: CanvasContext,
        curve_mode: Optional[str] = None,
    ) -> Optional[QPainterPath]:
        if not self.has_chord:
            return None
        mode = curve_mode or self._effective_curve_mode(
            is_dragging_arc=(self._dragging_handle in ('arc1', 'arc2'))
        )
        wp1 = ctx.image_to_widget(self.p1)
        wp2 = ctx.image_to_widget(self.p2)
        r1, r2 = self._effective_ratios(mode)
        return build_arc_shape_path(wp1, wp2, r1, r2, mode)

    def _hit_test_edge(self, ctx: CanvasContext, pos: QPointF) -> bool:
        shape_path = self._widget_shape_path(ctx)
        if shape_path is None:
            return False
        stroker = QPainterPathStroker()
        stroker.setWidth(self.EDGE_HIT_TOLERANCE * 2.0)
        stroke_area = stroker.createStroke(shape_path)
        return stroke_area.contains(pos)

    def _is_point_in_shape(self, ctx: CanvasContext, pos: QPointF) -> bool:
        shape_path = self._widget_shape_path(ctx)
        if shape_path is None:
            return False
        return shape_path.contains(pos)

    def _update_invert_from_pos(self, ctx: CanvasContext, pos: QPointF) -> bool:
        """Phase 3 在指哪切哪模式下依游標位置切換切框內／外；若位於控制點或邊線上則維持現況。"""
        if not self.is_adjusting or self._control_mode != CUTTER_CONTROL_CURSOR:
            return False
        if self._hit_test_handle(ctx, pos) is not None or self._hit_test_edge(ctx, pos):
            return False
        new_invert = not self._is_point_in_shape(ctx, pos)
        if new_invert != self.invert:
            self.invert = new_invert
            self._sync_widget_state()
            return True
        return False

    def _try_finalize_phase2(self, ctx: CanvasContext, target_pt: QPoint) -> bool:
        if self.phase != 2 or not self.has_chord:
            return False
        chord_len = math.hypot(self.p2.x() - self.p1.x(), self.p2.y() - self.p1.y())
        if chord_len < ARC_MIN_CHORD_LENGTH:
            return False

        u, h = world_to_chord_ratio(self.p1, self.p2, target_pt)
        if abs(h) * chord_len < 1.0:
            return False

        if self._is_shift_pressed():
            self.curve_mode = ARC_CURVE_CIRCULAR
            self.arc1_ratio = clamp_circular_ratio((u, h))
        else:
            if self.curve_mode not in VALID_ARC_CURVE_MODES:
                self.curve_mode = DEFAULT_ARC_CURVE_MODE
            self.arc1_ratio = (
                clamp_circular_ratio((u, h))
                if self.curve_mode == ARC_CURVE_CIRCULAR
                else (u, h)
            )
        self.arc2_ratio = (0.5, 0.0)
        self.invert = False
        self._dragging_handle = None
        self._hovered_handle = None
        self._phase2_drag_pt = None
        self.phase = 3
        self._sync_control_panel(ctx, preserve_user_pos=False)
        ctx.sync_hint()
        ctx.restore_cursor()
        ctx.request_repaint()
        return True

    def build_mask(self, ctx: CanvasContext) -> Optional[MaskItem]:
        """根據裁切器生成遮罩。"""
        if not self.is_adjusting:
            return None
        r1, r2 = self._effective_ratios(self.curve_mode)
        p1_t = (float(self.p1.x()), float(self.p1.y()))
        p2_t = (float(self.p2.x()), float(self.p2.y()))
        if not arc_shape_has_valid_area(p1_t, p2_t, r1, r2, self.curve_mode):
            return None
        return ArcMaskItem(
            p1=p1_t,
            p2=p2_t,
            arc1_ratio=r1,
            arc2_ratio=r2,
            curve_mode=self.curve_mode,
            invert=bool(self.invert),
        )

    def apply_cut(self, ctx: CanvasContext) -> bool:
        mask = self.build_mask(ctx)
        if mask is None:
            return False
        return ctx.commit_mask(mask)

    def get_preview_mask(self, ctx: CanvasContext) -> tuple[Optional[MaskItem], int]:
        """根據裁切器生成遮罩（供畫布即時預覽使用）。"""
        if self.is_adjusting:
            mode = self._effective_curve_mode(
                is_dragging_arc=(self._dragging_handle in ('arc1', 'arc2'))
            )
            r1, r2 = self._effective_ratios(mode)
            p1_t = (float(self.p1.x()), float(self.p1.y()))
            p2_t = (float(self.p2.x()), float(self.p2.y()))
            if not arc_shape_has_valid_area(p1_t, p2_t, r1, r2, mode):
                return None, 0
            return (
                ArcMaskItem(
                    p1=p1_t,
                    p2=p2_t,
                    arc1_ratio=r1,
                    arc2_ratio=r2,
                    curve_mode=mode,
                    invert=bool(self.invert),
                ),
                178,
            )

        if self.phase == 2 and self.has_chord:
            target_pt = self._phase2_drag_pt or ctx.hover_image_pos()
            if target_pt is None:
                return None, 0
            chord_len = math.hypot(self.p2.x() - self.p1.x(), self.p2.y() - self.p1.y())
            if chord_len < ARC_MIN_CHORD_LENGTH:
                return None, 0
            u, h = world_to_chord_ratio(self.p1, self.p2, target_pt)
            if abs(h) * chord_len < 1.0:
                return None, 0
            mode = self._effective_curve_mode()
            r1 = clamp_circular_ratio((u, h)) if mode == ARC_CURVE_CIRCULAR else (u, h)
            p1_t = (float(self.p1.x()), float(self.p1.y()))
            p2_t = (float(self.p2.x()), float(self.p2.y()))
            if not arc_shape_has_valid_area(p1_t, p2_t, r1, (0.5, 0.0), mode):
                return None, 0
            return (
                ArcMaskItem(
                    p1=p1_t,
                    p2=p2_t,
                    arc1_ratio=r1,
                    arc2_ratio=(0.5, 0.0),
                    curve_mode=mode,
                    invert=False,
                ),
                110,
            )

        return None, 0

    @staticmethod
    def _draw_handle_circle(
        painter: QPainter,
        pt: QPointF,
        *,
        radius: float,
        fill: QColor,
        stroke: QColor,
        stroke_width: float = 2.0,
    ) -> None:
        painter.setPen(QPen(stroke, stroke_width))
        painter.setBrush(QBrush(fill))
        painter.drawEllipse(pt, radius, radius)

    def paint_overlay(self, painter: QPainter, ctx: CanvasContext) -> None:
        if self.p1 is None:
            return

        wp1 = ctx.image_to_widget(self.p1)

        if self.phase == 1:
            hover_pt = ctx.hover_image_pos()
            if hover_pt is not None:
                w_hover = ctx.image_to_widget(hover_pt)
                painter.save()
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor("#0f172a"), 4, Qt.PenStyle.DashLine))
                painter.drawLine(wp1, w_hover)
                painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.DashLine))
                painter.drawLine(wp1, w_hover)
                painter.restore()
            draw_cross_marker(painter, int(round(wp1.x())), int(round(wp1.y())))
            return

        if not self.has_chord:
            return

        wp2 = ctx.image_to_widget(self.p2)
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)

        if self.phase == 2:
            # 基準弦線虛線
            painter.setPen(QPen(QColor("#0f172a"), 3.5, Qt.PenStyle.DashLine))
            painter.drawLine(wp1, wp2)
            painter.setPen(QPen(QColor("#f59e0b"), 1.8, Qt.PenStyle.DashLine))
            painter.drawLine(wp1, wp2)

            mid_w = QPointF((wp1.x() + wp2.x()) * 0.5, (wp1.y() + wp2.y()) * 0.5)
            target_pt = self._phase2_drag_pt or ctx.hover_image_pos()
            if target_pt is not None:
                chord_len = math.hypot(self.p2.x() - self.p1.x(), self.p2.y() - self.p1.y())
                u, h = world_to_chord_ratio(self.p1, self.p2, target_pt)
                if chord_len >= ARC_MIN_CHORD_LENGTH and abs(h) * chord_len >= 1.0:
                    mode = self._effective_curve_mode()
                    r1 = clamp_circular_ratio((u, h)) if mode == ARC_CURVE_CIRCULAR else (u, h)
                    preview_path = build_arc_shape_path(wp1, wp2, r1, (0.5, 0.0), mode)
                    painter.setPen(QPen(QColor("#0f172a"), 4, Qt.PenStyle.DashLine))
                    painter.drawPath(preview_path)
                    painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.DashLine))
                    painter.drawPath(preview_path)

                    w_arc_pt = chord_ratio_to_world(wp1, wp2, r1)
                    self._draw_handle_circle(
                        painter,
                        w_arc_pt,
                        radius=5.2,
                        fill=QColor("#fde047"),
                        stroke=QColor("#0f172a"),
                    )

            self._draw_handle_circle(
                painter,
                mid_w,
                radius=4.5,
                fill=QColor("#fbbf24"),
                stroke=QColor("#0f172a"),
            )
            self._draw_handle_circle(
                painter,
                wp1,
                radius=4.5,
                fill=QColor("#f8fafc"),
                stroke=QColor("#0f172a"),
            )
            self._draw_handle_circle(
                painter,
                wp2,
                radius=4.5,
                fill=QColor("#f8fafc"),
                stroke=QColor("#0f172a"),
            )
            painter.restore()
            return

        # Phase 3：繪製閉合弧形、參考弦與 4 個控制點
        mode = self._effective_curve_mode(
            is_dragging_arc=(self._dragging_handle in ('arc1', 'arc2'))
        )
        shape_path = self._widget_shape_path(ctx, curve_mode=mode)
        if shape_path is not None:
            if self.has_curved_secondary:
                painter.setPen(QPen(QColor(15, 23, 42, 130), 2.5, Qt.PenStyle.DotLine))
                painter.drawLine(wp1, wp2)
                painter.setPen(QPen(QColor(251, 191, 36, 140), 1.2, Qt.PenStyle.DotLine))
                painter.drawLine(wp1, wp2)

            painter.setPen(
                QPen(
                    QColor("#0f172a"),
                    4,
                    Qt.PenStyle.DashLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            painter.drawPath(shape_path)
            painter.setPen(
                QPen(
                    QColor("#f59e0b"),
                    2,
                    Qt.PenStyle.DashLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            painter.drawPath(shape_path)

        handles = self._widget_handle_positions(ctx, curve_mode=mode)
        active = self._dragging_handle if self._dragging_handle is not None else self._hovered_handle

        for key in ('p1', 'p2'):
            hp = handles[key]
            is_active = key == active
            self._draw_handle_circle(
                painter,
                hp,
                radius=6.5 if is_active else 4.8,
                fill=QColor("#f59e0b") if is_active else QColor("#f8fafc"),
                stroke=QColor("#0f172a"),
                stroke_width=2.2 if is_active else 2.0,
            )

        # 副邊中點把手（直線時低調顯示，拉彎後為一般把手）
        hp2 = handles['arc2']
        is_arc2_active = active == 'arc2'
        if self.has_curved_secondary or is_arc2_active:
            self._draw_handle_circle(
                painter,
                hp2,
                radius=6.5 if is_arc2_active else 4.8,
                fill=QColor("#f59e0b") if is_arc2_active else QColor("#cbd5e1"),
                stroke=QColor("#0f172a"),
                stroke_width=2.2 if is_arc2_active else 2.0,
            )
        else:
            self._draw_handle_circle(
                painter,
                hp2,
                radius=4.0,
                fill=QColor(15, 23, 42, 110),
                stroke=QColor("#f8fafc"),
                stroke_width=1.6,
            )

        # 主弧拉扯點（醒目亮黃／琥珀）
        hp1 = handles['arc1']
        is_arc1_active = active == 'arc1'
        self._draw_handle_circle(
            painter,
            hp1,
            radius=6.8 if is_arc1_active else 5.4,
            fill=QColor("#f59e0b") if is_arc1_active else QColor("#fde047"),
            stroke=QColor("#0f172a"),
            stroke_width=2.2 if is_arc1_active else 2.0,
        )

        painter.restore()

    def on_mouse_press(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        if self.phase == 2 and self.has_chord:
            if self._is_near_chord_widget(ctx, local_pos):
                self._dragging_handle = 'phase2_arc1'
                self._phase2_drag_pt = ctx.widget_to_image(local_pos)
                ctx.set_cursor(Qt.CursorShape.SizeAllCursor)
                ctx.request_repaint()
                return True
            return False

        if not self.is_adjusting:
            return False

        handle = self._hit_test_handle(ctx, local_pos)
        if handle is None:
            return False
        self._dragging_handle = handle
        self._hovered_handle = handle
        ctx.set_cursor(Qt.CursorShape.SizeAllCursor)
        ctx.request_repaint()
        return True

    def on_mouse_move(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> bool:
        if self.phase == 2 and self.has_chord:
            if self._dragging_handle == 'phase2_arc1':
                self._phase2_drag_pt = img_pt
                ctx.request_repaint()
                return True
            if self._is_near_chord_widget(ctx, local_pos):
                ctx.set_cursor(Qt.CursorShape.SizeAllCursor)
            else:
                ctx.restore_cursor()
            ctx.request_repaint()
            return True

        if self._dragging_handle is not None and self.is_adjusting:
            if self._dragging_handle == 'p1':
                self.p1 = img_pt
            elif self._dragging_handle == 'p2':
                self.p2 = img_pt
            elif self._dragging_handle == 'arc1':
                u, h = world_to_chord_ratio(self.p1, self.p2, img_pt)
                if self.curve_mode == ARC_CURVE_CIRCULAR or self._is_shift_pressed():
                    self.arc1_ratio = clamp_circular_ratio((u, h))
                else:
                    self.arc1_ratio = (u, h)
            elif self._dragging_handle == 'arc2':
                wp1 = ctx.image_to_widget(self.p1)
                wp2 = ctx.image_to_widget(self.p2)
                dist_to_chord = self._point_to_segment_dist(
                    local_pos.x(), local_pos.y(), wp1.x(), wp1.y(), wp2.x(), wp2.y()
                )
                if dist_to_chord <= ARC_SECONDARY_SNAP_PX:
                    self.arc2_ratio = (0.5, 0.0)
                else:
                    u, h = world_to_chord_ratio(self.p1, self.p2, img_pt)
                    if self.curve_mode == ARC_CURVE_CIRCULAR or self._is_shift_pressed():
                        self.arc2_ratio = clamp_circular_ratio((u, h))
                    else:
                        self.arc2_ratio = (u, h)
                self._sync_widget_state()
            ctx.request_repaint()
            return True

        if self.phase == 1:
            ctx.request_repaint()
            return True

        if self.is_adjusting:
            new_hover = self._hit_test_handle(ctx, local_pos)
            invert_changed = self._update_invert_from_pos(ctx, local_pos)
            if new_hover is not None:
                ctx.set_cursor(Qt.CursorShape.SizeAllCursor)
            else:
                ctx.restore_cursor()
            if new_hover != self._hovered_handle or invert_changed:
                self._hovered_handle = new_hover
                ctx.request_repaint()
            return True

        return False

    def on_mouse_release(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        if self._dragging_handle == 'phase2_arc1':
            target_pt = self._phase2_drag_pt or ctx.widget_to_image(local_pos)
            self._dragging_handle = None
            self._phase2_drag_pt = None
            if not self._try_finalize_phase2(ctx, target_pt):
                ctx.restore_cursor()
                ctx.request_repaint()
            return True

        if self._dragging_handle is None:
            return False

        dragged = self._dragging_handle
        self._dragging_handle = None
        if dragged in ('arc1', 'arc2') and self._is_shift_pressed():
            self.curve_mode = ARC_CURVE_CIRCULAR
            self.arc1_ratio = clamp_circular_ratio(self.arc1_ratio)
            if self.has_curved_secondary:
                self.arc2_ratio = clamp_circular_ratio(self.arc2_ratio)
            self._sync_widget_state()

        self._hovered_handle = self._hit_test_handle(ctx, local_pos)
        if self._hovered_handle is not None:
            ctx.set_cursor(Qt.CursorShape.SizeAllCursor)
        else:
            ctx.restore_cursor()
        ctx.request_repaint()
        return True

    def on_left_click(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> None:
        if self.phase == 0:
            self.p1 = img_pt
            self.phase = 1
            ctx.sync_hint()
            ctx.request_repaint()
        elif self.phase == 1:
            if img_pt == self.p1:
                return
            self.p2 = img_pt
            self.phase = 2
            ctx.sync_hint()
            ctx.request_repaint()
        elif self.phase == 2:
            self._try_finalize_phase2(ctx, img_pt)
        elif self.is_adjusting:
            if self._control_mode == CUTTER_CONTROL_CURSOR:
                self._update_invert_from_pos(ctx, local_pos)
                self.apply_cut(ctx)

    def on_back_or_cancel(self, ctx: CanvasContext) -> bool:
        if self.phase == 3:
            self.phase = 2
            self.invert = False
            self._dragging_handle = None
            self._hovered_handle = None
            self._phase2_drag_pt = None
            self.arc1_ratio = (0.5, 0.0)
            self.arc2_ratio = (0.5, 0.0)
            self.curve_mode = DEFAULT_ARC_CURVE_MODE
            ctx.hide_floating_panel()
            ctx.sync_hint()
            ctx.restore_cursor()
            ctx.request_repaint()
            return True
        if self.phase == 2:
            self.p2 = None
            self._dragging_handle = None
            self._hovered_handle = None
            self._phase2_drag_pt = None
            self.phase = 1
            ctx.sync_hint()
            ctx.restore_cursor()
            ctx.request_repaint()
            return True
        if self.phase == 1:
            self.p1 = None
            self.phase = 0
            ctx.sync_hint()
            ctx.request_repaint()
            return True
        return False

    def on_key_press(self, ctx: CanvasContext, key: int) -> bool:
        if key == Qt.Key.Key_Shift and (
            self.phase == 2 or self._dragging_handle in ('arc1', 'arc2')
        ):
            ctx.request_repaint()
            return True
        if key == Qt.Key.Key_Tab and self.is_adjusting and self._dragging_handle is None:
            self.toggle_control_mode(ctx)
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.is_adjusting:
            self.apply_cut(ctx)
            return True
        return False

    def draw_menu_icon(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        color: QColor,
    ) -> None:
        painter.save()
        p1 = QPointF(cx - 7.7, cy + 5.7)
        p2 = QPointF(cx + 7.3, cy - 6.9)
        arc_ratio = (0.5, 0.47)
        apex = chord_ratio_to_world(p1, p2, arc_ratio)
        path = build_arc_shape_path(p1, p2, arc_ratio, (0.5, 0.0), ARC_CURVE_CIRCULAR)

        pen = QPen(color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(color))
        for pt in (p1, p2, apex):
            painter.drawEllipse(pt, 2.3, 2.3)
        painter.restore()
