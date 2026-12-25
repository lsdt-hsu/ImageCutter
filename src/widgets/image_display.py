import math
from collections.abc import Callable
from typing import Optional

from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRegion,
)
from PyQt6.QtCore import (
    QDateTime,
    QElapsedTimer,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    pyqtSignal,
)

from src.constants import (
    CANVAS_PREVIEW_SCRATCH_TILE_SIZE,
    CANVAS_SMOOTH_DOWNSCALE_MAX_PIXELS,
    CANVAS_TILE_CACHE_MAX_BYTES,
    CANVAS_TILE_SIZE,
    CHECKERBOARD_TILE_SIZE,
    CHECKERBOARD_COLOR_LIGHT,
    CHECKERBOARD_COLOR_DARK,
    MASK_BLEND_REPLACE,
    RIGHT_PAN_DRAG_THRESHOLD,
    PAN_ORIGIN_DEADZONE_RADIUS,
    PAN_ORIGIN_TIER_THRESHOLDS,
    PAN_ORIGIN_TIER_SPEEDS,
    PAN_ORIGIN_TICK_MS,
    PAN_ORIGIN_EXIT_WHEEL_DEBOUNCE_MS,
    CROP_BORDER_WIDTH,
    CROP_BORDER_DASH_PATTERN,
    CROP_BORDER_MARCH_STEP,
    CROP_BORDER_MARCH_INTERVAL_MS,
    CROP_BORDER_POST_DRAG_HOLD_MS,
    ZOOM_MAX_SCALE,
    ZOOM_PIXEL_SNAP_SCALE,
    ZOOM_SMALL_IMAGE_MIN_SCALE,
    ZOOM_WHEEL_STEP_FACTOR,
)
from src.editor_state import EditorState, ToolMode
from src.cutters.base import CanvasContext, MaskItem
from src.cutters.helpers import (
    BoxHandleHelper,
    EDGE_HIT_TOLERANCE,
    HANDLE_CURSORS,
    draw_cross_marker,
    normalize_points,
)
from src.i18n import t
from src.mask_color import format_argb_display, qcolor_from_argb_hex
from src.widgets.canvas_cache import CanvasTileCache
from src.widgets.mask_color_dialog import draw_split_alpha_swatch


class _ColorPickLoupePopup(QWidget):
    """螢幕／畫布吸色模式跟隨游標的 5×5 像素放大鏡與 ARGB 色碼氣泡。"""

    GRID_SIZE = 5
    CELL_PX = 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._grid_img: Optional[QImage] = None
        self._center_color = QColor(255, 255, 255, 255)
        self._from_screen = False
        self.setFixedSize(166, 66)

    def update_sample(
        self,
        global_pos: QPoint,
        center_color: QColor,
        grid_img: Optional[QImage],
        *,
        from_screen: bool,
    ) -> None:
        self._center_color = QColor(center_color)
        self._grid_img = grid_img
        self._from_screen = bool(from_screen)

        # 避免氣泡遮擋目標像素或超出螢幕邊界
        target_x = global_pos.x() + 18
        target_y = global_pos.y() + 18
        screen = QGuiApplication.screenAt(global_pos) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if target_x + self.width() > avail.right() + 1:
                target_x = global_pos.x() - self.width() - 18
            if target_y + self.height() > avail.bottom() + 1:
                target_y = global_pos.y() - self.height() - 18
        self.move(target_x, target_y)
        if not self.isVisible():
            self.show()
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        card = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        painter.setPen(QPen(QColor("#475569"), 1.3))
        painter.setBrush(QColor(15, 23, 42, 238))
        painter.drawRoundedRect(card, 7.0, 7.0)

        # 左側 5×5 像素放大格（中心 1×1 加高亮框）
        gx, gy = 7.0, 8.0
        grid_px = float(self.GRID_SIZE * self.CELL_PX)
        grid_rect = QRectF(gx, gy, grid_px, grid_px)
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(grid_rect, 4.0, 4.0)
        painter.setClipPath(clip)
        painter.fillRect(grid_rect, QColor("#e2e8f0"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#cbd5e1"))
        tile = 5.0
        for r in range(int(math.ceil(grid_px / tile)) + 1):
            for c in range(int(math.ceil(grid_px / tile)) + 1):
                if (r + c) % 2 == 0:
                    painter.drawRect(QRectF(gx + c * tile, gy + r * tile, tile, tile))

        if self._grid_img is not None and not self._grid_img.isNull():
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            painter.drawImage(grid_rect, self._grid_img)
        else:
            painter.fillRect(grid_rect, self._center_color)
        painter.restore()

        painter.setPen(QPen(QColor("#64748b"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(grid_rect, 4.0, 4.0)

        # 中心 1×1 目標框
        mid_x = gx + 2 * self.CELL_PX
        mid_y = gy + 2 * self.CELL_PX
        painter.setPen(QPen(QColor("#0f172a"), 2.4))
        painter.drawRect(QRectF(mid_x, mid_y, float(self.CELL_PX), float(self.CELL_PX)))
        painter.setPen(QPen(QColor("#f8fafc"), 1.1))
        painter.drawRect(QRectF(mid_x, mid_y, float(self.CELL_PX), float(self.CELL_PX)))

        # 右側斜切色塊 + #AARRGGBB + 不透明度百分比
        draw_split_alpha_swatch(
            painter,
            QRectF(65.0, 9.0, 26.0, 22.0),
            self._center_color,
            split_alpha=True,
            corner_radius=3.5,
            tile=4.0,
        )
        painter.setPen(QPen(QColor("#94a3b8"), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(65.0, 9.0, 26.0, 22.0), 3.5, 3.5)

        font = painter.font()
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#f8fafc"))
        pct = int(round(self._center_color.alpha() * 100.0 / 255.0))
        painter.drawText(
            QRectF(96.0, 8.0, 62.0, 24.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            f"A {pct}%",
        )
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor("#cbd5e1"))
        painter.drawText(
            QRectF(65.0, 35.0, 94.0, 22.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            format_argb_display(self._center_color),
        )
        painter.end()


# Custom widget to hold and resize the main image dynamically
class ImageDisplayLabel(QLabel):
    EDGE_HIT_TOLERANCE = EDGE_HIT_TOLERANCE

    # 單向事件訊號（解除對 MainWindow 的反向參考）
    hovering_yellow_edge_changed = pyqtSignal(bool)
    pixmap_changed = pyqtSignal()
    overlay_layout_changed = pyqtSignal()
    pan_mode_changed = pyqtSignal(bool)
    tool_left_clicked = pyqtSignal(QPoint)
    back_or_cancel_requested = pyqtSignal()
    radial_menu_requested = pyqtSignal(QPoint)
    remove_selection_requested = pyqtSignal()
    color_picked = pyqtSignal(QColor)

    def __init__(self, editor_state: EditorState = None, parent=None):
        super().__init__(parent)
        self.setMinimumSize(100, 100)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.original_pixmap = None
        self._scaled_pixmap = None
        self._display_width: int = 0
        self._display_height: int = 0
        self.max_zoom_scale: float = ZOOM_MAX_SCALE
        self._min_zoom_scale_override: Optional[float] = None
        self._tile_cache = CanvasTileCache(
            tile_size=CANVAS_TILE_SIZE,
            max_bytes=CANVAS_TILE_CACHE_MAX_BYTES,
        )
        self._checkerboard_brush: QBrush | None = None
        self.zoom_progress = 0.0
        self.setText(t("canvas.empty_placeholder"))
        self.setStyleSheet("font-size: 16px; color: #64748b; font-weight: bold;")
        self.setCursor(Qt.CursorShape.ArrowCursor)

        # 與 MainWindow 共用的集中編輯狀態與畫布能力介面
        self.state = editor_state if editor_state is not None else EditorState()
        self.canvas_context: Optional[CanvasContext] = None
        self._synced_temp_image_version: int = self.state.temp_image_version

        # 滑鼠與平移互動狀態
        self._hover_img_pos: Optional[QPoint] = None
        self._left_press_local_pos: Optional[QPointF] = None
        self._resizing_crop_handle: Optional[str] = None
        self._cutter_drag_active = False
        self._is_hovering_yellow_edge = False
        self._color_pick_dragging = False
        self._color_pick_loupe: Optional[_ColorPickLoupePopup] = None

        # 右鍵拖曳平移（>= 8px 拖曳平移，< 8px 執行原右鍵點擊）
        self._right_press_global_pos: Optional[QPoint] = None
        self._right_press_local_pos: Optional[QPointF] = None
        self._last_right_pan_global_pos: Optional[QPoint] = None
        self._right_dragging_pan = False

        # Space + 左鍵拖曳平移
        self._space_pan_held = False
        self._space_dragging_pan = False
        self._last_space_pan_global_pos: Optional[QPoint] = None
        self._ignore_next_left_release = False

        # 中鍵原點平移模式
        self._middle_pan_active = False
        self._pan_origin_viewport_pos: Optional[QPointF] = None
        self._pan_accum_x = 0.0
        self._pan_accum_y = 0.0
        self._wheel_block_until_ms = 0
        self._pan_elapsed = QElapsedTimer()
        self._pan_timer = QTimer(self)
        self._pan_timer.setInterval(PAN_ORIGIN_TICK_MS)
        self._pan_timer.timeout.connect(self._on_pan_timer_tick)

        # 選取框黃黑交錯流動動畫（策略 A：互動時流動、平時靜止）
        self._crop_dash_offset: float = 0.0
        self._crop_march_timer = QTimer(self)
        self._crop_march_timer.setInterval(CROP_BORDER_MARCH_INTERVAL_MS)
        self._crop_march_timer.timeout.connect(self._on_crop_march_tick)
        self._crop_march_hold_timer = QTimer(self)
        self._crop_march_hold_timer.setSingleShot(True)
        self._crop_march_hold_timer.setInterval(CROP_BORDER_POST_DRAG_HOLD_MS)
        self._crop_march_hold_timer.timeout.connect(self._on_crop_march_hold_timeout)

        self.setContentsMargins(8, 8, 8, 8)
        self.setMouseTracking(True)

    @staticmethod
    def compute_origin_pan_speed(distance: float) -> float:
        """依游標與原點距離回傳螢幕平移速度（px/s）：原點區靜止，外圈分 2 段速。"""
        if distance <= PAN_ORIGIN_DEADZONE_RADIUS:
            return 0.0
        for threshold, speed in zip(PAN_ORIGIN_TIER_THRESHOLDS, PAN_ORIGIN_TIER_SPEEDS):
            if distance <= threshold:
                return speed
        return PAN_ORIGIN_TIER_SPEEDS[-1]

    @property
    def is_pan_mode_active(self) -> bool:
        return self._middle_pan_active

    @property
    def is_space_pan_held(self) -> bool:
        return self._space_pan_held

    @property
    def is_panning(self) -> bool:
        return self._right_dragging_pan or self._space_dragging_pan or self._middle_pan_active

    @property
    def is_left_interaction_active(self) -> bool:
        return self._cutter_drag_active or bool(self._resizing_crop_handle)

    @property
    def is_crop_march_active(self) -> bool:
        return self._crop_march_timer.isActive()

    def can_start_pan(self) -> bool:
        return bool(self.original_pixmap and not self.original_pixmap.isNull())

    def should_hide_hover_overlay(self) -> bool:
        return (
            self._space_pan_held
            or self._space_dragging_pan
            or self._right_dragging_pan
            or self._middle_pan_active
        )

    def retranslate_ui(self) -> None:
        if not self.original_pixmap or self.original_pixmap.isNull():
            self.setText(t("canvas.empty_placeholder"))

    def set_canvas_context(self, ctx: Optional[CanvasContext]) -> None:
        self.canvas_context = ctx

    @property
    def display_size(self) -> QSize:
        return QSize(self._display_width, self._display_height)

    def clear_caches(self) -> None:
        self._scaled_pixmap = None
        self._tile_cache.clear()

    def set_pixmap(self, pixmap, *, sync_temp_image: bool = True):
        if self.original_pixmap is not None:
            _old = self.original_pixmap
            self.original_pixmap = None
            del _old  # 強制觸發 C++ 端 pixel buffer 釋放
        self.clear_caches()
        self._display_width = 0
        self._display_height = 0
        self._min_zoom_scale_override = None
        self.original_pixmap = pixmap

        if sync_temp_image:
            if pixmap is None or pixmap.isNull():
                self.state.set_temp_image(None)
            else:
                self.state.set_temp_image(pixmap.toImage())
        self._synced_temp_image_version = self.state.temp_image_version

        # 切換影像時，清除舊互動狀態；若為有效影像則預設框選整張圖片
        if self.state.active_cutter is not None and self.canvas_context is not None:
            self.state.active_cutter.exit(self.canvas_context)
        self.state.clear_crop_selection()
        if pixmap is not None and not pixmap.isNull():
            self.state.select_full_image(pixmap.width(), pixmap.height())
        self._hover_img_pos = None
        self._reset_pointer_state()

        self.hovering_yellow_edge_changed.emit(False)
        self.pixmap_changed.emit()
        self.overlay_layout_changed.emit()

        if pixmap is None or pixmap.isNull():
            self.setText(t("canvas.empty_placeholder"))
            self.setStyleSheet("font-size: 16px; color: #64748b; font-weight: bold;")
            self.setMinimumSize(100, 100)
            self.setMaximumSize(16777215, 16777215)
            self.setFixedSize(QSize())
            super().setPixmap(QPixmap())
        else:
            self.setText("")
            super().setPixmap(QPixmap())
            self.reset_zoom()
            self.update_image()

    def _reset_pointer_state(self):
        if self._middle_pan_active:
            self.exit_middle_pan_mode(suppress_wheel_debounce=False)
        self._left_press_local_pos = None
        self._resizing_crop_handle = None
        self._cutter_drag_active = False
        self._is_hovering_yellow_edge = False
        self._right_press_global_pos = None
        self._right_press_local_pos = None
        self._last_right_pan_global_pos = None
        self._right_dragging_pan = False
        self._space_pan_held = False
        self._space_dragging_pan = False
        self._last_space_pan_global_pos = None
        self._ignore_next_left_release = False
        self._stop_crop_march_timers(reset_offset=True)

    def _get_viewport_content_size(self) -> tuple[int, int]:
        viewport = self.parent()
        if viewport:
            return viewport.width() - 16, viewport.height() - 16
        return 384, 284

    def get_zoom_bounds(self) -> tuple[float, float, float]:
        """回傳目前影像與可視畫布的 (R_min, S_min, S_max) 倍率邊界。"""
        max_s = max(ZOOM_SMALL_IMAGE_MIN_SCALE, float(self.max_zoom_scale))
        if not self.original_pixmap or self.original_pixmap.isNull():
            return 1.0, 1.0, max_s
        I_w = self.original_pixmap.width()
        I_h = self.original_pixmap.height()
        L_w, L_h = self._get_viewport_content_size()
        if L_w <= 0 or L_h <= 0 or I_w <= 0 or I_h <= 0:
            return 1.0, 1.0, max_s
        R_min = min(L_w / I_w, L_h / I_h)
        S_min = min(R_min, ZOOM_SMALL_IMAGE_MIN_SCALE)
        S_max = max(S_min, float(self.max_zoom_scale))
        if self._min_zoom_scale_override is not None:
            override = max(0.01, float(self._min_zoom_scale_override))
            S_min = max(S_min, min(override, S_max))
            S_max = max(S_min, S_max)
        return R_min, S_min, S_max

    def set_min_zoom_scale_override(self, min_scale: Optional[float]) -> None:
        """暫時覆寫畫布最小縮放倍率下限（解除時保持當前倍率與視窗捲動位置不變）。"""
        new_override = float(min_scale) if min_scale is not None else None
        if new_override == self._min_zoom_scale_override:
            return
        cur_scale = self.get_current_scale()
        self._min_zoom_scale_override = new_override
        if not self.original_pixmap or self.original_pixmap.isNull():
            return
        _, S_min, S_max = self.get_zoom_bounds()
        if cur_scale < S_min - 1e-9:
            self.zoom_progress = self.progress_for_scale(S_min, S_min, S_max)
            self.update_image()
        else:
            self.zoom_progress = self.progress_for_scale(cur_scale, S_min, S_max)

    @staticmethod
    def scale_for_progress(progress: float, s_min: float, s_max: float) -> float:
        if s_max <= s_min or s_min <= 0.0:
            return s_min
        p = max(0.0, min(1.0, float(progress)))
        if p <= 0.0:
            return s_min
        if p >= 1.0:
            return s_max
        return s_min * ((s_max / s_min) ** p)

    @staticmethod
    def progress_for_scale(scale: float, s_min: float, s_max: float) -> float:
        if s_max <= s_min or s_min <= 0.0:
            return 0.0
        if scale <= s_min:
            return 0.0
        if scale >= s_max:
            return 1.0
        return max(0.0, min(1.0, math.log(scale / s_min) / math.log(s_max / s_min)))

    def reset_zoom(self):
        if self.original_pixmap and not self.original_pixmap.isNull():
            R_min, S_min, S_max = self.get_zoom_bounds()
            init_scale = min(R_min, S_max)
            self.zoom_progress = self.progress_for_scale(init_scale, S_min, S_max)
        else:
            self.zoom_progress = 0.0

    def get_current_scale(self) -> float:
        if not self.original_pixmap or self.original_pixmap.isNull() or self.original_pixmap.width() <= 0:
            return 1.0
        if self._display_width > 0:
            return self._display_width / self.original_pixmap.width()
        return (self.width() - 16) / self.original_pixmap.width()

    def image_size(self) -> tuple[int, int]:
        if not self.original_pixmap or self.original_pixmap.isNull():
            return 0, 0
        return self.original_pixmap.width(), self.original_pixmap.height()

    def _widget_to_image_point(self, pos: QPointF) -> QPoint:
        scale_x, scale_y = self._get_display_scales()
        img_x = pos.x() - 8.0
        img_y = pos.y() - 8.0
        orig_x = int(math.floor(img_x / scale_x + 1e-9)) if scale_x > 0 else 0
        orig_y = int(math.floor(img_y / scale_y + 1e-9)) if scale_y > 0 else 0
        orig_x = max(0, min(orig_x, self.original_pixmap.width() - 1))
        orig_y = max(0, min(orig_y, self.original_pixmap.height() - 1))
        return QPoint(orig_x, orig_y)

    def get_rect_widget_coords(self, p1: QPoint, p2: QPoint):
        """將原始影像兩角座標轉換為 Widget 座標 (left, top, right, bottom)。"""
        return BoxHandleHelper.rect_widget_coords(p1, p2, self.get_current_scale())

    def _get_display_scales(self) -> tuple[float, float]:
        """取得目前實際繪製影像在 X / Y 軸上的 Widget 縮放比例。"""
        if (
            self.original_pixmap is not None
            and not self.original_pixmap.isNull()
            and self.original_pixmap.width() > 0
            and self.original_pixmap.height() > 0
            and self._display_width > 0
            and self._display_height > 0
        ):
            return (
                self._display_width / self.original_pixmap.width(),
                self._display_height / self.original_pixmap.height(),
            )
        scale = self.get_current_scale()
        return scale, scale

    def get_crop_box_widget_coords(self, p1: QPoint, p2: QPoint) -> tuple[float, float, float, float]:
        """將含端點影像選取框兩角轉換為覆蓋像素外緣的 Widget 邊界 (left, top, right, bottom)。"""
        tl, br = normalize_points(p1, p2)
        scale_x, scale_y = self._get_display_scales()
        return (
            8.0 + tl.x() * scale_x,
            8.0 + tl.y() * scale_y,
            8.0 + (br.x() + 1) * scale_x,
            8.0 + (br.y() + 1) * scale_y,
        )

    def _image_to_widget_point(self, pt: QPoint) -> QPointF:
        scale_x, scale_y = self._get_display_scales()
        return QPointF(8.0 + pt.x() * scale_x, 8.0 + pt.y() * scale_y)

    def _hit_test_crop_box(self, pos: QPointF) -> Optional[str]:
        if (
            not self.state.is_normal
            or not self.state.has_crop_selection
            or not self.original_pixmap
            or self.original_pixmap.isNull()
        ):
            return None
        w_left, w_top, w_right, w_bottom = self.get_crop_box_widget_coords(
            self.state.crop_topleft, self.state.crop_bottomright
        )
        return BoxHandleHelper.hit_test_rect(
            pos,
            w_left,
            w_top,
            w_right,
            w_bottom,
            tolerance=self.EDGE_HIT_TOLERANCE,
        )

    def sync_crop_box_hover_state(self) -> None:
        """依目前滑鼠位置重新同步裁切框外框懸停游標與提示狀態。"""
        handle: Optional[str] = None
        if (
            self.can_start_pan()
            and not self.should_hide_hover_overlay()
            and self.underMouse()
        ):
            local_pt = self.mapFromGlobal(QCursor.pos())
            if self.rect().contains(local_pt):
                handle = self._hit_test_crop_box(QPointF(local_pt))

        if handle:
            self.setCursor(HANDLE_CURSORS[handle])
        else:
            self.restore_default_cursor()

        hovering_yellow = bool(handle)
        if hovering_yellow != self._is_hovering_yellow_edge:
            self._is_hovering_yellow_edge = hovering_yellow
            self.hovering_yellow_edge_changed.emit(hovering_yellow)
        self.sync_crop_march_state()

    def _get_active_crop_box_widget_coords(self) -> Optional[tuple[float, float, float, float]]:
        if self.state.has_crop_selection:
            return self.get_crop_box_widget_coords(
                self.state.crop_topleft, self.state.crop_bottomright
            )
        if (
            self.state.mode == ToolMode.SELECT_BOX
            and self.state.phase == 1
            and self.state.crop_topleft is not None
            and self._hover_img_pos is not None
            and not self.should_hide_hover_overlay()
        ):
            return self.get_crop_box_widget_coords(
                self.state.crop_topleft, self._hover_img_pos
            )
        return None

    def _should_march_crop_border(self) -> bool:
        if not self.original_pixmap or self.original_pixmap.isNull():
            return False
        if self.should_hide_hover_overlay():
            return False
        if self.state.is_normal and self.state.has_crop_selection:
            return (
                self._is_hovering_yellow_edge
                or self._resizing_crop_handle is not None
                or self._crop_march_hold_timer.isActive()
            )
        if (
            self.state.mode == ToolMode.SELECT_BOX
            and self.state.phase == 1
            and self.state.crop_topleft is not None
            and self._hover_img_pos is not None
        ):
            return True
        return False

    def _stop_crop_march_timers(self, *, reset_offset: bool = False) -> None:
        self._crop_march_timer.stop()
        self._crop_march_hold_timer.stop()
        if reset_offset:
            self._crop_dash_offset = 0.0

    def sync_crop_march_state(self) -> None:
        if not (self.state.is_normal and self.state.has_crop_selection) and self._crop_march_hold_timer.isActive():
            self._crop_march_hold_timer.stop()
        if self._should_march_crop_border():
            if not self._crop_march_timer.isActive():
                self._crop_march_timer.start()
        elif self._crop_march_timer.isActive():
            self._crop_march_timer.stop()

    def start_crop_march_hold(self) -> None:
        if (
            self.state.is_normal
            and self.state.has_crop_selection
            and self.original_pixmap
            and not self.original_pixmap.isNull()
        ):
            self._crop_march_hold_timer.start(CROP_BORDER_POST_DRAG_HOLD_MS)
        self.sync_crop_march_state()

    def _on_crop_march_hold_timeout(self) -> None:
        if self._crop_march_hold_timer.isActive():
            self._crop_march_hold_timer.stop()
        self.sync_crop_march_state()

    def _crop_border_update_region(self) -> Optional[QRegion]:
        coords = self._get_active_crop_box_widget_coords()
        if coords is None:
            return None
        w_left, w_top, w_right, w_bottom = coords
        inner_left = int(round(w_left))
        inner_top = int(round(w_top))
        inner_right = max(inner_left + 1, int(round(w_right)))
        inner_bottom = max(inner_top + 1, int(round(w_bottom)))

        bw = int(CROP_BORDER_WIDTH)
        pad = 2
        outer_l = inner_left - bw - pad
        outer_t = inner_top - bw - pad
        outer_r = inner_right + bw + pad
        outer_b = inner_bottom + bw + pad

        region = QRegion(QRect(outer_l, outer_t, outer_r - outer_l, bw + 2 * pad))
        region = region.united(QRect(outer_l, inner_bottom - pad, outer_r - outer_l, bw + 2 * pad))
        region = region.united(QRect(outer_l, outer_t, bw + 2 * pad, outer_b - outer_t))
        region = region.united(QRect(inner_right - pad, outer_t, bw + 2 * pad, outer_b - outer_t))
        visible_bounds = QRect(self.rect())
        scroll_area = self._get_scroll_area()
        if scroll_area is not None:
            vp = scroll_area.viewport()
            if vp is not None and vp.width() > 0 and vp.height() > 0:
                vp_in_widget = QRect(self.mapFrom(vp, QPoint(0, 0)), vp.size())
                visible_bounds = visible_bounds.intersected(vp_in_widget)
        if visible_bounds.isEmpty():
            return QRegion()
        return region.intersected(QRegion(visible_bounds))

    def _on_crop_march_tick(self) -> None:
        if not self._should_march_crop_border():
            self._crop_march_timer.stop()
            return
        period = float(sum(CROP_BORDER_DASH_PATTERN))
        self._crop_dash_offset = (self._crop_dash_offset - CROP_BORDER_MARCH_STEP) % period
        region = self._crop_border_update_region()
        if region is not None:
            if not region.isEmpty():
                self.update(region)
        else:
            self.update()

    def _draw_crop_selection_border(
        self,
        painter: QPainter,
        w_left: float,
        w_top: float,
        w_right: float,
        w_bottom: float,
    ) -> None:
        """繪製緊貼選取內容正外側、1px 精準對齊的黃黑交錯邊框（關閉反鋸齒）。"""
        inner_left = int(round(w_left))
        inner_top = int(round(w_top))
        inner_right = max(inner_left + 1, int(round(w_right)))
        inner_bottom = max(inner_top + 1, int(round(w_bottom)))

        border_w = float(CROP_BORDER_WIDTH)
        half_w = border_w / 2.0
        border_rect = QRectF(
            inner_left - half_w,
            inner_top - half_w,
            (inner_right - inner_left) + border_w,
            (inner_bottom - inner_top) + border_w,
        )

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        pen_black = QPen(
            QColor("black"),
            border_w,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.FlatCap,
            Qt.PenJoinStyle.MiterJoin,
        )
        painter.setPen(pen_black)
        painter.drawRect(border_rect)

        pen_yellow = QPen(
            QColor("yellow"),
            border_w,
            Qt.PenStyle.CustomDashLine,
            Qt.PenCapStyle.FlatCap,
            Qt.PenJoinStyle.MiterJoin,
        )
        pen_yellow.setDashPattern(list(CROP_BORDER_DASH_PATTERN))
        pen_yellow.setDashOffset(self._crop_dash_offset)
        painter.setPen(pen_yellow)
        painter.drawRect(border_rect)

        painter.restore()

    def _get_crosshair_cursor(self) -> QCursor:
        if not hasattr(self, '_crosshair_cursor'):
            pixmap = QPixmap(32, 32)
            pixmap.fill(Qt.GlobalColor.transparent)

            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

            cx, cy = 16, 16
            pen_black = QPen(QColor("black"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen_black)
            painter.drawLine(cx - 8, cy, cx + 8, cy)
            painter.drawLine(cx, cy - 8, cx, cy + 8)

            pen_white = QPen(QColor("white"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen_white)
            painter.drawLine(cx - 8, cy, cx + 8, cy)
            painter.drawLine(cx, cy - 8, cx, cy + 8)

            painter.end()
            self._crosshair_cursor = QCursor(pixmap, cx, cy)
        return self._crosshair_cursor

    def _update_middle_pan_cursor(self, dx: float, dy: float) -> None:
        dist = math.hypot(dx, dy)
        if dist <= PAN_ORIGIN_DEADZONE_RADIUS:
            self.setCursor(Qt.CursorShape.SizeAllCursor)
            return
        angle = math.degrees(math.atan2(dy, dx))
        abs_angle = abs(angle)
        if abs_angle <= 22.5 or abs_angle >= 157.5:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif 67.5 <= abs_angle <= 112.5:
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        elif (22.5 < angle < 67.5) or (-157.5 < angle < -112.5):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        else:
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)

    def restore_default_cursor(self):
        if self._middle_pan_active:
            scroll_area = self._get_scroll_area()
            if scroll_area is not None and self._pan_origin_viewport_pos is not None:
                vp_cur = scroll_area.viewport().mapFromGlobal(QCursor.pos())
                dx = vp_cur.x() - self._pan_origin_viewport_pos.x()
                dy = vp_cur.y() - self._pan_origin_viewport_pos.y()
                self._update_middle_pan_cursor(dx, dy)
            else:
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            return
        if self._right_dragging_pan or self._space_dragging_pan:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if self._space_pan_held:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            return
        cutter = self.state.active_cutter
        if self.state.is_normal or (cutter is not None and cutter.uses_hand_cursor()):
            self.setCursor(Qt.CursorShape.ArrowCursor)
        else:
            self.setCursor(self._get_crosshair_cursor())

    def update_image(self):
        if self.original_pixmap and not self.original_pixmap.isNull():
            I_w = self.original_pixmap.width()
            I_h = self.original_pixmap.height()
            L_w, L_h = self._get_viewport_content_size()

            if L_w > 0 and L_h > 0 and I_w > 0 and I_h > 0:
                R_min, S_min, S_max = self.get_zoom_bounds()
                scale = self.scale_for_progress(self.zoom_progress, S_min, S_max)

                target_w = max(1, int(round(I_w * scale)))
                target_h = max(1, int(round(I_h * scale)))
                if scale <= R_min + 1e-9:
                    target_w = max(1, min(target_w, L_w))
                    target_h = max(1, min(target_h, L_h))
            else:
                scale = 1.0
                target_w = max(1, I_w)
                target_h = max(1, I_h)

            size_changed = (target_w != self._display_width) or (target_h != self._display_height)
            self._display_width = target_w
            self._display_height = target_h
            self.setFixedSize(target_w + 16, target_h + 16)

            use_downscale_cache = (
                scale < 1.0
                and (target_w < I_w or target_h < I_h)
                and (target_w * target_h) <= CANVAS_SMOOTH_DOWNSCALE_MAX_PIXELS
            )
            if use_downscale_cache:
                if (
                    self._scaled_pixmap is None
                    or self._scaled_pixmap.isNull()
                    or self._scaled_pixmap.width() != target_w
                    or self._scaled_pixmap.height() != target_h
                ):
                    self._scaled_pixmap = self.original_pixmap.scaled(
                        target_w,
                        target_h,
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
            else:
                self._scaled_pixmap = None

            if size_changed:
                self._tile_cache.clear()
            self.update()
            self.overlay_layout_changed.emit()

    def _sync_base_pixmap_from_temp_image(self) -> None:
        """從暫存圖片同步底圖與縮放快取（不重置縮放、捲動與選取框，亦不觸發 Layout 變更）。"""
        if not self.state.has_temp_image:
            return

        new_pm = QPixmap.fromImage(self.state.temp_image)
        if self.original_pixmap is not None:
            _old = self.original_pixmap
            self.original_pixmap = None
            del _old
        self.original_pixmap = new_pm

        target_w = self._display_width if self._display_width > 0 else new_pm.width()
        target_h = self._display_height if self._display_height > 0 else new_pm.height()
        scale = target_w / new_pm.width() if new_pm.width() > 0 else 1.0
        use_downscale_cache = (
            scale < 1.0
            and (target_w < new_pm.width() or target_h < new_pm.height())
            and (target_w * target_h) <= CANVAS_SMOOTH_DOWNSCALE_MAX_PIXELS
        )
        if use_downscale_cache and target_w > 0 and target_h > 0:
            self._scaled_pixmap = new_pm.scaled(
                target_w,
                target_h,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        else:
            self._scaled_pixmap = None

        self._tile_cache.clear()
        self._synced_temp_image_version = self.state.temp_image_version

    def refresh_base_from_temp_image(self) -> None:
        """從記憶體暫存圖片刷新畫布底圖並請求重繪（保留縮放與黃色選取框）。"""
        self._sync_base_pixmap_from_temp_image()
        self.update()

    def _get_checkerboard_brush(self) -> QBrush:
        if self._checkerboard_brush is None:
            tile = CHECKERBOARD_TILE_SIZE
            pm = QPixmap(tile * 2, tile * 2)
            p = QPainter(pm)
            light = QColor(CHECKERBOARD_COLOR_LIGHT)
            dark = QColor(CHECKERBOARD_COLOR_DARK)
            p.fillRect(0, 0, tile, tile, light)
            p.fillRect(tile, tile, tile, tile, light)
            p.fillRect(tile, 0, tile, tile, dark)
            p.fillRect(0, tile, tile, tile, dark)
            p.end()
            self._checkerboard_brush = QBrush(pm)
        return self._checkerboard_brush

    def _ensure_tile_cache_generation(self) -> None:
        if self.state.has_temp_image and self._synced_temp_image_version != self.state.temp_image_version:
            self._sync_base_pixmap_from_temp_image()
        mask_sig = tuple(m.cache_key() for m in self.state.applied_masks)
        gen_key = (
            id(self.original_pixmap),
            self._synced_temp_image_version,
            self._display_width,
            self._display_height,
            mask_sig,
        )
        self._tile_cache.set_generation(gen_key)

    def _render_tile(self, tile_rect: QRect, scale: float) -> QImage:
        """離屏合成單一畫布格塊（底圖切片 + 所有已套用遮罩）。"""
        tile_w = tile_rect.width()
        tile_h = tile_rect.height()
        tile = QImage(tile_w, tile_h, QImage.Format.Format_ARGB32_Premultiplied)
        tile.fill(Qt.GlobalColor.transparent)

        p = QPainter(tile)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self._scaled_pixmap is not None and not self._scaled_pixmap.isNull():
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
                p.drawPixmap(
                    QRectF(0.0, 0.0, float(tile_w), float(tile_h)),
                    self._scaled_pixmap,
                    QRectF(tile_rect),
                )
            elif self.original_pixmap is not None and not self.original_pixmap.isNull():
                scale_x, scale_y = self._get_display_scales()
                smooth = (scale < 1.0) or (1.0 < scale < ZOOM_PIXEL_SNAP_SCALE)
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, smooth)
                src_rect = QRectF(
                    tile_rect.x() / scale_x,
                    tile_rect.y() / scale_y,
                    tile_rect.width() / scale_x,
                    tile_rect.height() / scale_y,
                )
                p.drawPixmap(
                    QRectF(0.0, 0.0, float(tile_w), float(tile_h)),
                    self.original_pixmap,
                    src_rect,
                )

            if self.state.applied_masks:
                tx = float(tile_rect.x())
                ty = float(tile_rect.y())
                p.translate(-tx, -ty)
                p.setClipRect(QRectF(tx, ty, float(tile_w), float(tile_h)))
                for mask in self.state.applied_masks:
                    mask.draw(p, alpha=255, scale=scale, margin_offset=0.0)
        finally:
            p.end()
        return tile

    def _paint_composited_tiles(
        self,
        painter: QPainter,
        display_region: QRect,
        scale: float,
        *,
        dest_offset: QPointF,
    ) -> None:
        """僅渲染並繪製與 display_region 相交的快取格塊至 painter。"""
        self._ensure_tile_cache_generation()
        disp_w = self._display_width
        disp_h = self._display_height
        for col, row, tile_rect in self._tile_cache.iter_tile_rects(display_region, disp_w, disp_h):
            tile = self._tile_cache.get(col, row)
            if tile is None:
                tile = self._render_tile(tile_rect, scale)
                self._tile_cache.put(col, row, tile)
            inter = tile_rect.intersected(display_region)
            if inter.isEmpty():
                continue
            src_sub = QRectF(
                float(inter.x() - tile_rect.x()),
                float(inter.y() - tile_rect.y()),
                float(inter.width()),
                float(inter.height()),
            )
            dst_pos = QPointF(dest_offset.x() + inter.x(), dest_offset.y() + inter.y())
            painter.drawImage(dst_pos, tile, src_sub)

    def hide_color_pick_loupe(self, *, destroy: bool = False) -> None:
        self._color_pick_dragging = False
        if self._color_pick_loupe is not None:
            self._color_pick_loupe.hide()
            if destroy:
                loupe = self._color_pick_loupe
                self._color_pick_loupe = None
                loupe.close()
                loupe.deleteLater()

    def _ensure_color_pick_loupe(self) -> _ColorPickLoupePopup:
        if self._color_pick_loupe is None:
            self._color_pick_loupe = _ColorPickLoupePopup()
        return self._color_pick_loupe

    def _sample_color_at_canvas(self, local_pos: QPointF) -> tuple[Optional[QColor], Optional[QImage]]:
        """於畫布原圖範圍內精準取樣 1×1 合成像素（非預乘 ARGB，含完整 Alpha）與 5×5 鄰域。"""
        if not self.original_pixmap or self.original_pixmap.isNull() or self._display_width <= 0:
            return None, None
        img_bounds = QRect(8, 8, self._display_width, self._display_height)
        if not img_bounds.contains(local_pos.toPoint()):
            return None, None
        img_pt = self._widget_to_image_point(local_pos)
        iw, ih = self.original_pixmap.width(), self.original_pixmap.height()
        px = max(0, min(iw - 1, img_pt.x()))
        py = max(0, min(ih - 1, img_pt.y()))
        ctx = self.canvas_context
        if ctx is None:
            return None, None

        half = _ColorPickLoupePopup.GRID_SIZE // 2
        patch = ctx.sample_composited_region(
            QRect(px - half, py - half, _ColorPickLoupePopup.GRID_SIZE, _ColorPickLoupePopup.GRID_SIZE)
        )
        grid_img = QImage(
            _ColorPickLoupePopup.GRID_SIZE,
            _ColorPickLoupePopup.GRID_SIZE,
            QImage.Format.Format_ARGB32,
        )
        grid_img.fill(QColor(0, 0, 0, 0))
        if patch is not None and not patch.isNull():
            argb_patch = patch.convertToFormat(QImage.Format.Format_ARGB32)
            req_x0, req_y0 = px - half, py - half
            src_x0 = max(0, req_x0)
            src_y0 = max(0, req_y0)
            dst_x0 = src_x0 - req_x0
            dst_y0 = src_y0 - req_y0
            gp = QPainter(grid_img)
            gp.drawImage(dst_x0, dst_y0, argb_patch)
            gp.end()
            center_color = grid_img.pixelColor(half, half)
            return center_color, grid_img

        single = ctx.sample_composited_region(QRect(px, py, 1, 1))
        if single is None or single.isNull():
            return None, None
        argb_single = single.convertToFormat(QImage.Format.Format_ARGB32)
        c = argb_single.pixelColor(0, 0)
        grid_img.fill(c)
        return c, grid_img

    @staticmethod
    def _sample_color_at_screen(global_pos: QPoint) -> tuple[QColor, Optional[QImage]]:
        """透過螢幕截圖取樣游標所在像素 RGB（alpha=255）與 5×5 鄰域。"""
        screen = QGuiApplication.screenAt(global_pos) or QGuiApplication.primaryScreen()
        if screen is None:
            return QColor(255, 255, 255, 255), None
        geo = screen.geometry()
        half = _ColorPickLoupePopup.GRID_SIZE // 2
        lx = global_pos.x() - geo.x()
        ly = global_pos.y() - geo.y()
        pm = screen.grabWindow(
            0,
            lx - half,
            ly - half,
            _ColorPickLoupePopup.GRID_SIZE,
            _ColorPickLoupePopup.GRID_SIZE,
        )
        if pm.isNull():
            return QColor(255, 255, 255, 255), None
        img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
        c = img.pixelColor(min(half, img.width() - 1), min(half, img.height() - 1))
        c.setAlpha(255)
        return c, img

    def _update_color_pick_preview(self, local_pos: QPointF, global_pos: QPoint) -> QColor:
        c, grid = self._sample_color_at_canvas(local_pos)
        if c is not None:
            self._ensure_color_pick_loupe().update_sample(
                global_pos, c, grid, from_screen=False
            )
            return c
        sc, sgrid = self._sample_color_at_screen(global_pos)
        self._ensure_color_pick_loupe().update_sample(
            global_pos, sc, sgrid, from_screen=True
        )
        return sc

    def _paint_transparent_preview(
        self,
        painter: QPainter,
        display_region: QRect,
        scale: float,
        preview_mask: MaskItem,
        preview_alpha: int,
        *,
        use_mask_transparent: bool = True,
    ) -> None:
        """以有界暫存區塊合成透明／半透明取代預覽遮罩，避免高倍率縮放下配置整張圖層且不擦除棋盤格。"""
        chunk_step = max(1, int(CANVAS_PREVIEW_SCRATCH_TILE_SIZE))
        x0, y0 = display_region.left(), display_region.top()
        x1, y1 = x0 + display_region.width(), y0 + display_region.height()
        for cy0 in range(y0, y1, chunk_step):
            cy1 = min(y1, cy0 + chunk_step)
            ch = cy1 - cy0
            for cx0 in range(x0, x1, chunk_step):
                cx1 = min(x1, cx0 + chunk_step)
                cw = cx1 - cx0
                chunk_rect = QRect(cx0, cy0, cw, ch)
                scratch = QImage(cw, ch, QImage.Format.Format_ARGB32_Premultiplied)
                scratch.fill(Qt.GlobalColor.transparent)
                sp = QPainter(scratch)
                try:
                    sp.setRenderHint(QPainter.RenderHint.Antialiasing)
                    self._paint_composited_tiles(
                        sp,
                        chunk_rect,
                        scale,
                        dest_offset=QPointF(-float(cx0), -float(cy0)),
                    )
                    sp.translate(-float(cx0), -float(cy0))
                    sp.setClipRect(QRectF(float(cx0), float(cy0), float(cw), float(ch)))
                    preview_mask.draw(
                        sp,
                        alpha=preview_alpha,
                        scale=scale,
                        margin_offset=0.0,
                        transparent=use_mask_transparent,
                    )
                finally:
                    sp.end()
                painter.drawImage(QPointF(8.0 + cx0, 8.0 + cy0), scratch)

    def _get_composited_image(self, scale: float, region: Optional[QRect] = None) -> QImage:
        """取得離屏合成（縮放原圖 + 所有已套用遮罩）的 QImage（支援局部區域取樣與既有測試相容）。"""
        if self.state.has_temp_image and self._synced_temp_image_version != self.state.temp_image_version:
            self._sync_base_pixmap_from_temp_image()

        disp_w = self._display_width if self._display_width > 0 else (
            self.original_pixmap.width() if self.original_pixmap else 0
        )
        disp_h = self._display_height if self._display_height > 0 else (
            self.original_pixmap.height() if self.original_pixmap else 0
        )
        target_region = (
            QRect(0, 0, disp_w, disp_h)
            if region is None
            else region.intersected(QRect(0, 0, disp_w, disp_h))
        )
        if target_region.isEmpty():
            return QImage()

        img = QImage(target_region.size(), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._paint_composited_tiles(
                p,
                target_region,
                scale,
                dest_offset=QPointF(-float(target_region.x()), -float(target_region.y())),
            )
        finally:
            p.end()
        return img

    def paintEvent(self, event):
        if (
            not self.original_pixmap
            or self.original_pixmap.isNull()
            or self._display_width <= 0
            or self._display_height <= 0
        ):
            super().paintEvent(event)
            return

        scale = self.get_current_scale()
        img_w = self._display_width
        img_h = self._display_height
        full_img_widget_rect = QRect(8, 8, img_w, img_h)
        dirty_widget_rect = event.rect().intersected(full_img_widget_rect)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if not dirty_widget_rect.isEmpty():
            display_region = dirty_widget_rect.translated(-8, -8)
            vis_img_rect_f = QRectF(dirty_widget_rect)

            # 0~2 僅裁切在可視髒矩形內的影像區域繪製，保留外圍 8px 邊距供一般裁切外框顯示
            painter.save()
            painter.setClipRect(vis_img_rect_f)

            # 0. 圖片下方繪製淺灰棋盤格底色（用於辨識原圖與遮罩的透明區）
            painter.save()
            painter.setBrushOrigin(8, 8)
            painter.fillRect(vis_img_rect_f, self._get_checkerboard_brush())
            painter.restore()

            # 1. 準備已套用影像遮罩的格塊圖層（若當前裁切器預覽為透明遮罩，於有界暫存區塊上做半透明擦除預覽）
            cutter = self.state.active_cutter
            ctx = self.canvas_context
            preview_mask = None
            preview_alpha = 178
            if self.state.is_cutter_mode and cutter is not None and ctx is not None:
                # 根據裁切器生成遮罩（預覽）
                preview_mask, preview_alpha = cutter.get_preview_mask(ctx)

            if preview_mask is not None:
                eff_hex, eff_trans, eff_blend = self.state.effective_mask_style()
                styled_preview = preview_mask.with_style(
                    transparent=eff_trans,
                    color=eff_hex,
                    blend_mode=eff_blend,
                )
                eff_qcolor = qcolor_from_argb_hex(eff_hex)
                needs_scratch = eff_trans or (
                    0 < eff_qcolor.alpha() < 255 and eff_blend == MASK_BLEND_REPLACE
                )
            else:
                styled_preview = None
                eff_trans = False
                eff_hex = ""
                needs_scratch = False

            if styled_preview is not None and needs_scratch:
                self._paint_transparent_preview(
                    painter,
                    display_region,
                    scale,
                    styled_preview,
                    preview_alpha,
                    use_mask_transparent=eff_trans,
                )
            else:
                self._paint_composited_tiles(
                    painter,
                    display_region,
                    scale,
                    dest_offset=QPointF(8.0, 8.0),
                )
                if styled_preview is not None:
                    styled_preview.draw(
                        painter,
                        alpha=preview_alpha,
                        scale=scale,
                        margin_offset=8.0,
                        color=eff_hex,
                        transparent=False,
                    )

            # 2. 由活躍裁切器繪製專屬輔助線、邊框與控制點
            if self.state.is_cutter_mode and cutter is not None and ctx is not None:
                cutter.paint_overlay(painter, ctx)

            painter.restore()

        # 3. 一般選取框（黃黑交錯框，不受 img_rect 裁切，永遠繪製在圖片外緣與最上層）
        if self.state.has_crop_selection:
            w_left, w_top, w_right, w_bottom = self.get_crop_box_widget_coords(
                self.state.crop_topleft, self.state.crop_bottomright
            )
            self._draw_crop_selection_border(painter, w_left, w_top, w_right, w_bottom)
        elif self.state.crop_topleft is not None:
            if (
                self.state.mode == ToolMode.SELECT_BOX
                and self._hover_img_pos is not None
                and not self.should_hide_hover_overlay()
            ):
                w_left, w_top, w_right, w_bottom = self.get_crop_box_widget_coords(
                    self.state.crop_topleft, self._hover_img_pos
                )
                self._draw_crop_selection_border(painter, w_left, w_top, w_right, w_bottom)

            scale_x, scale_y = self._get_display_scales()
            tx = int(round(8 + self.state.crop_topleft.x() * scale_x))
            ty = int(round(8 + self.state.crop_topleft.y() * scale_y))
            draw_cross_marker(painter, tx, ty)

        painter.end()

    def _get_scroll_area(self) -> Optional["ImageScrollArea"]:
        viewport = self.parent()
        if viewport:
            parent_area = viewport.parent()
            if isinstance(parent_area, QScrollArea):
                return parent_area
        return None

    def _can_scroll(self) -> bool:
        scroll_area = self._get_scroll_area()
        if scroll_area is None:
            return False
        return (
            scroll_area.horizontalScrollBar().maximum() > 0
            or scroll_area.verticalScrollBar().maximum() > 0
        )

    def _scroll_by(self, dx: int, dy: int) -> bool:
        scroll_area = self._get_scroll_area()
        if scroll_area is None or (dx == 0 and dy == 0):
            return False
        h_bar = scroll_area.horizontalScrollBar()
        v_bar = scroll_area.verticalScrollBar()
        old_h, old_v = h_bar.value(), v_bar.value()
        if dx != 0:
            h_bar.setValue(old_h + dx)
        if dy != 0:
            v_bar.setValue(old_v + dy)
        return h_bar.value() != old_h or v_bar.value() != old_v

    def _pan_by(self, delta: QPoint):
        self._scroll_by(-delta.x(), -delta.y())

    def _sync_hover_from_cursor(self) -> None:
        if not self.can_start_pan() or self.should_hide_hover_overlay():
            return
        local_pt = self.mapFromGlobal(QCursor.pos())
        if self.rect().contains(local_pt):
            pos_f = QPointF(local_pt)
            img_pt = self._widget_to_image_point(pos_f)
            self._hover_img_pos = img_pt
            cutter = self.state.active_cutter
            ctx = self.canvas_context
            if self.state.is_cutter_mode and cutter is not None and ctx is not None:
                cutter.on_mouse_move(ctx, pos_f, img_pt)
        else:
            self._hover_img_pos = None

    def set_space_pan_held(self, held: bool) -> None:
        if held:
            if (
                self._space_pan_held
                or not self.can_start_pan()
                or self._middle_pan_active
                or self.is_left_interaction_active
                or self._right_press_global_pos is not None
            ):
                return
            self._space_pan_held = True
            self.restore_default_cursor()
            self.sync_crop_march_state()
            self.update()
            return

        if not self._space_pan_held and not self._space_dragging_pan:
            return
        if self._space_dragging_pan:
            self._space_dragging_pan = False
            self._last_space_pan_global_pos = None
            self._ignore_next_left_release = True
        self._space_pan_held = False
        self._sync_hover_from_cursor()
        self.restore_default_cursor()
        self.sync_crop_march_state()
        self.update()

    def enter_middle_pan_mode(self, viewport_pos: QPointF) -> bool:
        if (
            not self.can_start_pan()
            or self._middle_pan_active
            or self.is_left_interaction_active
            or self._right_dragging_pan
            or self._space_dragging_pan
        ):
            return False

        self._space_pan_held = False
        self._space_dragging_pan = False
        self._last_space_pan_global_pos = None
        self._right_press_global_pos = None
        self._right_press_local_pos = None
        self._last_right_pan_global_pos = None
        self._left_press_local_pos = None
        self._ignore_next_left_release = False

        self._middle_pan_active = True
        self._pan_origin_viewport_pos = QPointF(viewport_pos)
        self._pan_accum_x = 0.0
        self._pan_accum_y = 0.0
        self._pan_elapsed.start()
        self._pan_timer.start()

        scroll_area = self._get_scroll_area()
        if scroll_area is not None:
            scroll_area.show_pan_origin(self._pan_origin_viewport_pos, self._can_scroll())
            scroll_area.set_pan_mode_overlays_passthrough(True)

        self.restore_default_cursor()
        self.sync_crop_march_state()
        self.update()
        self.pan_mode_changed.emit(True)
        return True

    def exit_middle_pan_mode(self, *, suppress_wheel_debounce: bool = False) -> None:
        if not self._middle_pan_active:
            return
        self._pan_timer.stop()
        self._middle_pan_active = False
        self._pan_origin_viewport_pos = None
        self._pan_accum_x = 0.0
        self._pan_accum_y = 0.0
        if suppress_wheel_debounce:
            self._wheel_block_until_ms = (
                QDateTime.currentMSecsSinceEpoch() + PAN_ORIGIN_EXIT_WHEEL_DEBOUNCE_MS
            )

        scroll_area = self._get_scroll_area()
        if scroll_area is not None:
            scroll_area.hide_pan_origin()
            scroll_area.set_pan_mode_overlays_passthrough(False)

        self._sync_hover_from_cursor()
        self.restore_default_cursor()
        self.sync_crop_march_state()
        self.update()
        self.pan_mode_changed.emit(False)

    def _on_pan_timer_tick(
        self,
        dt_sec: Optional[float] = None,
        cursor_vp_pos: Optional[QPointF] = None,
    ) -> None:
        if not self._middle_pan_active or self._pan_origin_viewport_pos is None:
            return
        scroll_area = self._get_scroll_area()
        if scroll_area is None:
            return

        if dt_sec is None:
            elapsed_ms = self._pan_elapsed.restart()
            dt = min(0.05, max(0.0, elapsed_ms / 1000.0))
        else:
            dt = max(0.0, float(dt_sec))

        if cursor_vp_pos is None:
            cur_pt = QPointF(scroll_area.viewport().mapFromGlobal(QCursor.pos()))
        else:
            cur_pt = QPointF(cursor_vp_pos)

        dx = cur_pt.x() - self._pan_origin_viewport_pos.x()
        dy = cur_pt.y() - self._pan_origin_viewport_pos.y()
        dist = math.hypot(dx, dy)

        self._update_middle_pan_cursor(dx, dy)
        scroll_area.update_pan_origin_scrollable(self._can_scroll())

        speed = self.compute_origin_pan_speed(dist)
        if speed <= 0.0 or dist <= 0.0 or dt <= 0.0:
            return

        self._pan_accum_x += (dx / dist) * speed * dt
        self._pan_accum_y += (dy / dist) * speed * dt

        step_x = int(math.trunc(self._pan_accum_x))
        step_y = int(math.trunc(self._pan_accum_y))
        if step_x == 0 and step_y == 0:
            return

        self._pan_accum_x -= step_x
        self._pan_accum_y -= step_y
        if self._scroll_by(step_x, step_y):
            self.overlay_layout_changed.emit()

    def wheelEvent(self, event):
        if self._middle_pan_active or QDateTime.currentMSecsSinceEpoch() < self._wheel_block_until_ms:
            event.accept()
            return

        if self.original_pixmap and not self.original_pixmap.isNull():
            delta = event.angleDelta().y()
            if delta == 0:
                event.accept()
                return

            _, S_min, S_max = self.get_zoom_bounds()
            old_progress = self.zoom_progress
            cur_scale = self.scale_for_progress(old_progress, S_min, S_max)
            next_scale = cur_scale * (ZOOM_WHEEL_STEP_FACTOR ** (delta / 120.0))

            if delta > 0 and next_scale >= S_max * 0.995:
                new_progress = 1.0
            elif delta < 0 and next_scale <= S_min * 1.005:
                new_progress = 0.0
            else:
                new_progress = self.progress_for_scale(next_scale, S_min, S_max)

            if abs(new_progress - old_progress) < 1e-12:
                event.accept()
                return

            scroll_area = self._get_scroll_area()
            x_viewport = y_viewport = 0.0
            img_x = img_y = 0.0
            has_anchor = False

            if scroll_area:
                global_pos = QCursor.pos()
                pos_in_viewport = scroll_area.viewport().mapFromGlobal(global_pos)
                x_viewport = pos_in_viewport.x()
                y_viewport = pos_in_viewport.y()

                pos_global = scroll_area.viewport().mapToGlobal(pos_in_viewport)
                pos_in_widget = self.mapFromGlobal(pos_global)
                scale_x_before, scale_y_before = self._get_display_scales()
                if scale_x_before > 0 and scale_y_before > 0:
                    img_x = (pos_in_widget.x() - 8.0) / scale_x_before
                    img_y = (pos_in_widget.y() - 8.0) / scale_y_before
                    has_anchor = True

            self.zoom_progress = new_progress
            self.update_image()

            if scroll_area and has_anchor:
                scale_x_after, scale_y_after = self._get_display_scales()
                x_widget_after = 8.0 + img_x * scale_x_after
                y_widget_after = 8.0 + img_y * scale_y_after

                h_bar = scroll_area.horizontalScrollBar()
                v_bar = scroll_area.verticalScrollBar()

                h_bar.setValue(int(round(x_widget_after - x_viewport)))
                v_bar.setValue(int(round(y_widget_after - y_viewport)))

            self.overlay_layout_changed.emit()

            event.accept()
        else:
            super().wheelEvent(event)

    def mousePressEvent(self, event):
        if self.state.mode == ToolMode.COLOR_PICK:
            if event.button() == Qt.MouseButton.MiddleButton and self.original_pixmap and not self.original_pixmap.isNull():
                if self._middle_pan_active:
                    self.exit_middle_pan_mode(suppress_wheel_debounce=True)
                else:
                    scroll_area = self._get_scroll_area()
                    if scroll_area is not None:
                        vp_pos = scroll_area.viewport().mapFromGlobal(
                            event.globalPosition().toPoint()
                        )
                        self.enter_middle_pan_mode(QPointF(vp_pos))
                event.accept()
                return
            if self._middle_pan_active and event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
                if event.button() == Qt.MouseButton.LeftButton:
                    self._ignore_next_left_release = True
                self.exit_middle_pan_mode(suppress_wheel_debounce=False)
                event.accept()
                return
            if event.button() == Qt.MouseButton.RightButton:
                if self._space_dragging_pan:
                    event.accept()
                    return
                self._right_press_global_pos = event.globalPosition().toPoint()
                self._right_press_local_pos = event.position()
                self._last_right_pan_global_pos = self._right_press_global_pos
                self._right_dragging_pan = False
                event.accept()
                return
            if event.button() == Qt.MouseButton.LeftButton:
                if self._space_pan_held and self.original_pixmap and not self.original_pixmap.isNull():
                    self._space_dragging_pan = True
                    self._last_space_pan_global_pos = event.globalPosition().toPoint()
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                    event.accept()
                    return
                self._color_pick_dragging = True
                self._update_color_pick_preview(event.position(), event.globalPosition().toPoint())
                event.accept()
                return
            event.accept()
            return

        if not self.original_pixmap or self.original_pixmap.isNull():
            super().mousePressEvent(event)
            return

        if event.button() == Qt.MouseButton.MiddleButton:
            if self._middle_pan_active:
                self.exit_middle_pan_mode(suppress_wheel_debounce=True)
            else:
                scroll_area = self._get_scroll_area()
                if scroll_area is not None:
                    vp_pos = scroll_area.viewport().mapFromGlobal(
                        event.globalPosition().toPoint()
                    )
                    self.enter_middle_pan_mode(QPointF(vp_pos))
            event.accept()
            return

        if self._middle_pan_active:
            if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
                if event.button() == Qt.MouseButton.LeftButton:
                    self._ignore_next_left_release = True
                self.exit_middle_pan_mode(suppress_wheel_debounce=False)
            event.accept()
            return

        if event.button() == Qt.MouseButton.RightButton:
            if self._space_dragging_pan or self._resizing_crop_handle:
                event.accept()
                return
            if self._cutter_drag_active:
                self.back_or_cancel_requested.emit()
                event.accept()
                return
            self._right_press_global_pos = event.globalPosition().toPoint()
            self._right_press_local_pos = event.position()
            self._last_right_pan_global_pos = self._right_press_global_pos
            self._right_dragging_pan = False
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            if self._right_press_global_pos is not None:
                event.accept()
                return

            if self._space_pan_held:
                self._space_dragging_pan = True
                self._last_space_pan_global_pos = event.globalPosition().toPoint()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                event.accept()
                return

            # 0. 活躍裁切器優先攔截專屬拖曳（例如頂點或邊線微調）
            cutter = self.state.active_cutter
            ctx = self.canvas_context
            if self.state.is_cutter_mode and cutter is not None and ctx is not None:
                if cutter.on_mouse_press(ctx, event.position()):
                    self._cutter_drag_active = True
                    event.accept()
                    return

            # 1. Normal 模式檢查是否命中黃框邊線／角落
            handle = self._hit_test_crop_box(event.position())
            if handle:
                self.state.normalize_crop_box()
                self._resizing_crop_handle = handle
                self._crop_march_hold_timer.stop()
                self.sync_crop_march_state()
                self.setCursor(HANDLE_CURSORS[handle])
                event.accept()
                return

            # 2. 其他區域：記錄按下位置，放開時僅作為原地點擊（不啟動左鍵拖曳平移）
            self._left_press_local_pos = event.position()
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.state.mode == ToolMode.COLOR_PICK:
            if self._middle_pan_active:
                scroll_area = self._get_scroll_area()
                if scroll_area is not None and self._pan_origin_viewport_pos is not None:
                    vp_cur = scroll_area.viewport().mapFromGlobal(
                        event.globalPosition().toPoint()
                    )
                    self._update_middle_pan_cursor(
                        vp_cur.x() - self._pan_origin_viewport_pos.x(),
                        vp_cur.y() - self._pan_origin_viewport_pos.y(),
                    )
                event.accept()
                return
            if self._space_dragging_pan:
                current_global = event.globalPosition().toPoint()
                if self._last_space_pan_global_pos is not None:
                    self._pan_by(current_global - self._last_space_pan_global_pos)
                    self.overlay_layout_changed.emit()
                self._last_space_pan_global_pos = current_global
                event.accept()
                return
            if self._right_press_global_pos is not None and self.original_pixmap and not self.original_pixmap.isNull():
                current_global = event.globalPosition().toPoint()
                if not self._right_dragging_pan:
                    dx = current_global.x() - self._right_press_global_pos.x()
                    dy = current_global.y() - self._right_press_global_pos.y()
                    if math.hypot(dx, dy) >= RIGHT_PAN_DRAG_THRESHOLD:
                        self._right_dragging_pan = True
                        self.setCursor(Qt.CursorShape.ClosedHandCursor)
                        self._last_right_pan_global_pos = current_global
                        self._pan_by(current_global - self._right_press_global_pos)
                        self.overlay_layout_changed.emit()
                else:
                    self._pan_by(current_global - self._last_right_pan_global_pos)
                    self._last_right_pan_global_pos = current_global
                    self.overlay_layout_changed.emit()
                event.accept()
                return
            if self._space_pan_held:
                event.accept()
                return
            self._update_color_pick_preview(event.position(), event.globalPosition().toPoint())
            self.setCursor(self._get_crosshair_cursor())
            event.accept()
            return

        if not self.original_pixmap or self.original_pixmap.isNull():
            super().mouseMoveEvent(event)
            return

        if self._middle_pan_active:
            scroll_area = self._get_scroll_area()
            if scroll_area is not None and self._pan_origin_viewport_pos is not None:
                vp_cur = scroll_area.viewport().mapFromGlobal(
                    event.globalPosition().toPoint()
                )
                self._update_middle_pan_cursor(
                    vp_cur.x() - self._pan_origin_viewport_pos.x(),
                    vp_cur.y() - self._pan_origin_viewport_pos.y(),
                )
            event.accept()
            return

        if self._space_dragging_pan:
            current_global = event.globalPosition().toPoint()
            if self._last_space_pan_global_pos is not None:
                delta = current_global - self._last_space_pan_global_pos
                self._pan_by(delta)
                self.overlay_layout_changed.emit()
            self._last_space_pan_global_pos = current_global
            event.accept()
            return

        if self._space_pan_held:
            event.accept()
            return

        if self._right_press_global_pos is not None:
            current_global = event.globalPosition().toPoint()
            if not self._right_dragging_pan:
                dx = current_global.x() - self._right_press_global_pos.x()
                dy = current_global.y() - self._right_press_global_pos.y()
                if math.hypot(dx, dy) >= RIGHT_PAN_DRAG_THRESHOLD:
                    self._right_dragging_pan = True
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                    self._last_right_pan_global_pos = current_global
                    self._pan_by(current_global - self._right_press_global_pos)
                    self.overlay_layout_changed.emit()
                    self.sync_crop_march_state()
                    self.update()
            else:
                delta = current_global - self._last_right_pan_global_pos
                self._last_right_pan_global_pos = current_global
                self._pan_by(delta)
                self.overlay_layout_changed.emit()
            event.accept()
            return

        # 0. 裁切器專屬拖曳中
        cutter = self.state.active_cutter
        ctx = self.canvas_context
        if self._cutter_drag_active and self.state.is_cutter_mode and cutter is not None and ctx is not None:
            img_pt = self._widget_to_image_point(event.position())
            self._hover_img_pos = img_pt
            cutter.on_mouse_move(ctx, event.position(), img_pt)
            event.accept()
            return

        # 1. 正在拖曳微調黃框邊線／角落
        if self._resizing_crop_handle:
            pt = self._widget_to_image_point(event.position())
            if self.state.crop_topleft is not None and self.state.crop_bottomright is not None:
                new_tl, new_br = BoxHandleHelper.resize_box(
                    self.state.crop_topleft,
                    self.state.crop_bottomright,
                    self._resizing_crop_handle,
                    pt,
                )
                self.state.crop_topleft = new_tl
                self.state.crop_bottomright = new_br
                self.update()
            event.accept()
            return

        # 2. 游標懸停狀態更新
        img_pt = self._widget_to_image_point(event.position())
        self._hover_img_pos = img_pt

        if self.state.is_cutter_mode and cutter is not None and ctx is not None:
            cutter.on_mouse_move(ctx, event.position(), img_pt)
            event.accept()
            return

        if self.state.mode == ToolMode.SELECT_BOX and self.state.phase == 1:
            self.sync_crop_march_state()
            self.update()

        # 黃框邊線／角落懸停偵測與游標／工具列提示更新
        handle = self._hit_test_crop_box(event.position())
        if handle:
            self.setCursor(HANDLE_CURSORS[handle])
            hovering_yellow = True
        else:
            self.restore_default_cursor()
            hovering_yellow = False

        if hovering_yellow != self._is_hovering_yellow_edge:
            self._is_hovering_yellow_edge = hovering_yellow
            self.hovering_yellow_edge_changed.emit(hovering_yellow)
        self.sync_crop_march_state()

        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            if self._middle_pan_active:
                event.accept()
                return

        if event.button() == Qt.MouseButton.RightButton:
            if self._right_press_global_pos is not None:
                was_pan = self._right_dragging_pan
                press_local = self._right_press_local_pos
                press_global = self._right_press_global_pos
                self._right_press_global_pos = None
                self._right_press_local_pos = None
                self._last_right_pan_global_pos = None
                self._right_dragging_pan = False
                self._sync_hover_from_cursor()
                self.restore_default_cursor()
                self.sync_crop_march_state()
                self.update()

                if not was_pan:
                    if self.state.mode == ToolMode.COLOR_PICK:
                        self.hide_color_pick_loupe()
                        self.back_or_cancel_requested.emit()
                    elif self.original_pixmap and not self.original_pixmap.isNull():
                        if self.state.is_normal:
                            handle = self._hit_test_crop_box(press_local)
                            if handle:
                                self.remove_selection_requested.emit()
                            else:
                                self.radial_menu_requested.emit(press_global)
                        else:
                            self.back_or_cancel_requested.emit()
                event.accept()
                return

        if event.button() == Qt.MouseButton.LeftButton:
            if self._ignore_next_left_release:
                self._ignore_next_left_release = False
                self.restore_default_cursor()
                event.accept()
                return

            if self._color_pick_dragging and self.state.mode == ToolMode.COLOR_PICK:
                self._color_pick_dragging = False
                picked = self._update_color_pick_preview(
                    event.position(), event.globalPosition().toPoint()
                )
                self.hide_color_pick_loupe()
                self.color_picked.emit(picked)
                event.accept()
                return

            if self._space_dragging_pan:
                self._space_dragging_pan = False
                self._last_space_pan_global_pos = None
                self.restore_default_cursor()
                self.sync_crop_march_state()
                event.accept()
                return

            cutter = self.state.active_cutter
            ctx = self.canvas_context
            if self._cutter_drag_active:
                self._cutter_drag_active = False
                if self.state.is_cutter_mode and cutter is not None and ctx is not None:
                    cutter.on_mouse_release(ctx, event.position())
                event.accept()
                return

            if self._resizing_crop_handle:
                self._resizing_crop_handle = None
                self.overlay_layout_changed.emit()
                handle = self._hit_test_crop_box(event.position())
                if handle:
                    self.setCursor(HANDLE_CURSORS[handle])
                else:
                    self.restore_default_cursor()
                self.start_crop_march_hold()
                event.accept()
                return

            if self._left_press_local_pos is not None:
                press_local = self._left_press_local_pos
                self._left_press_local_pos = None

                if self.original_pixmap and not self.original_pixmap.isNull():
                    click_pt = self._widget_to_image_point(press_local)
                    if self.state.is_cutter_mode and cutter is not None and ctx is not None:
                        cutter.on_left_click(ctx, press_local, click_pt)
                    elif self.state.mode == ToolMode.SELECT_BOX:
                        self.tool_left_clicked.emit(click_pt)

                self.restore_default_cursor()
                event.accept()
                return

        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        # 放棄雙擊清除黃框機制；將雙擊事件轉發給 mousePressEvent，確保快速連點設兩角順暢不漏點
        self.mousePressEvent(event)

    def leaveEvent(self, event):
        if self.state.mode == ToolMode.COLOR_PICK and not self._color_pick_dragging:
            self.hide_color_pick_loupe()
        if self._is_hovering_yellow_edge:
            self._is_hovering_yellow_edge = False
            self.hovering_yellow_edge_changed.emit(False)
        if self.state.is_cutter_mode and self._hover_img_pos is not None:
            self._hover_img_pos = None
            self.update()
        self.sync_crop_march_state()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self.hide_color_pick_loupe()
        self._stop_crop_march_timers(reset_offset=False)
        super().hideEvent(event)

    def moveEvent(self, event):
        super().moveEvent(event)
        self.overlay_layout_changed.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.overlay_layout_changed.emit()


def _repolish_widget_tree(widget: QWidget) -> None:
    """重新套用樣式使動態屬性選擇器（例如 [density=...]）即時生效。"""
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    for child in widget.findChildren(QWidget):
        c_style = child.style()
        if c_style is not None:
            c_style.unpolish(child)
            c_style.polish(child)


class DraggableFloatingPanel(QFrame):
    """可拖曳的畫布浮動參數面板容器（事件隔離，不穿透觸發底層畫布）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("FloatingOptionPanel")
        self._density: str = "normal"
        self.setProperty("density", self._density)
        self.has_user_moved: bool = False
        self._dragging: bool = False
        self._drag_offset: QPoint = QPoint()
        self._content_widget: Optional[QWidget] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._header = QFrame(self)
        self._header.setObjectName("FloatingPanelHeader")
        self._header.setCursor(Qt.CursorShape.OpenHandCursor)
        self._header_layout = QVBoxLayout(self._header)
        self._header_layout.setContentsMargins(10, 4, 10, 4)
        self._header_layout.setSpacing(0)

        self._raw_title = ""
        self.lbl_title = QLabel(f"⋮⋮ {t('canvas.floating_panel_default_title')}", self._header)
        self.lbl_title.setObjectName("FloatingPanelTitle")
        self._header_layout.addWidget(self.lbl_title)
        root.addWidget(self._header)

        body = QWidget(self)
        self._body_layout = QVBoxLayout(body)
        self._body_layout.setContentsMargins(10, 8, 10, 10)
        self._body_layout.setSpacing(6)
        root.addWidget(body)

    @property
    def density(self) -> str:
        return self._density

    def set_density(self, density: str) -> None:
        if density not in ("normal", "compact", "mini"):
            density = "normal"
        self._density = density
        self.setProperty("density", density)
        if density == "mini":
            self._header_layout.setContentsMargins(6, 2, 6, 2)
            self._body_layout.setContentsMargins(6, 4, 6, 5)
            self._body_layout.setSpacing(4)
        elif density == "compact":
            self._header_layout.setContentsMargins(8, 3, 8, 3)
            self._body_layout.setContentsMargins(8, 6, 8, 6)
            self._body_layout.setSpacing(5)
        else:
            self._header_layout.setContentsMargins(10, 4, 10, 4)
            self._body_layout.setContentsMargins(10, 8, 10, 10)
            self._body_layout.setSpacing(6)

        if self._content_widget is not None and hasattr(self._content_widget, "set_density"):
            self._content_widget.set_density(density)
            if self._content_widget.layout() is not None:
                self._content_widget.layout().activate()

        _repolish_widget_tree(self)
        if self.layout() is not None:
            self.layout().activate()
        self.adjustSize()
        self.clamp_to_viewport()

    def set_title(self, title: str) -> None:
        self._raw_title = title or ""
        text = f"⋮⋮ {self._raw_title}" if self._raw_title else f"⋮⋮ {t('canvas.floating_panel_default_title')}"
        self.lbl_title.setText(text)

    def retranslate_ui(self) -> None:
        if not self._raw_title:
            self.lbl_title.setText(f"⋮⋮ {t('canvas.floating_panel_default_title')}")

    def set_content_widget(self, widget: QWidget) -> None:
        if self._content_widget is widget:
            if hasattr(widget, "set_density"):
                widget.set_density(self._density)
            widget.show()
            return
        self.clear_content()
        self._content_widget = widget
        self._body_layout.addWidget(widget)
        if hasattr(widget, "set_density"):
            widget.set_density(self._density)
        widget.show()

    def clear_content(self) -> None:
        if self._content_widget is not None:
            self._body_layout.removeWidget(self._content_widget)
            self._content_widget.hide()
            self._content_widget.setParent(None)
            self._content_widget = None

    def clamp_to_viewport(self, margin: int = 8) -> None:
        parent = self.parentWidget()
        if parent is None or not self.isVisible():
            return
        max_x = max(margin, parent.width() - self.width() - margin)
        max_y = max(margin, parent.height() - self.height() - margin)
        clamped_x = max(margin, min(self.x(), max_x))
        clamped_y = max(margin, min(self.y(), max_y))
        if clamped_x != self.x() or clamped_y != self.y():
            self.move(clamped_x, clamped_y)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_offset = event.globalPosition().toPoint() - self.pos()
            self._header.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging:
            target = event.globalPosition().toPoint() - self._drag_offset
            parent = self.parentWidget()
            margin = 8
            if parent is not None:
                max_x = max(margin, parent.width() - self.width() - margin)
                max_y = max(margin, parent.height() - self.height() - margin)
                target = QPoint(
                    max(margin, min(target.x(), max_x)),
                    max(margin, min(target.y(), max_y)),
                )
            self.move(target)
            self.has_user_moved = True
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._header.setCursor(Qt.CursorShape.OpenHandCursor)
            self.unsetCursor()
        event.accept()

    def wheelEvent(self, event):
        event.accept()


class _PanOriginOverlay(QWidget):
    """中鍵原點平移模式時顯示於 viewport 原點位置的可視化圖示（滑鼠穿透）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFixedSize(48, 48)
        self._scrollable = True

    def set_origin(self, vp_pos: QPointF, scrollable: bool) -> None:
        self._scrollable = bool(scrollable)
        x = int(round(vp_pos.x() - self.width() / 2.0))
        y = int(round(vp_pos.y() - self.height() / 2.0))
        self.move(x, y)
        self.update()
        self.show()
        self.raise_()

    def set_scrollable(self, scrollable: bool) -> None:
        val = bool(scrollable)
        if self._scrollable != val:
            self._scrollable = val
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self._scrollable:
            painter.setOpacity(0.45)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r = float(PAN_ORIGIN_DEADZONE_RADIUS)

        # 原點靜止區底圓與外環
        painter.setPen(QPen(QColor(248, 250, 252, 220), 1.6))
        painter.setBrush(QColor(15, 23, 42, 165))
        painter.drawEllipse(QPointF(cx, cy), r, r)

        # 內側虛線微環
        painter.setPen(QPen(QColor(56, 189, 248, 170), 1.0, Qt.PenStyle.DotLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), r - 4.0, r - 4.0)

        # 中心點
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#f8fafc"))
        painter.drawEllipse(QPointF(cx, cy), 2.5, 2.5)

        # 四向小箭頭（提示可 360° 平移）
        arrow_color = QColor("#38bdf8") if self._scrollable else QColor("#94a3b8")
        painter.setBrush(arrow_color)
        tip_dist = r - 4.5
        base_dist = r - 9.0
        half_w = 3.0
        for dx, dy in ((0.0, -1.0), (0.0, 1.0), (-1.0, 0.0), (1.0, 0.0)):
            px, py = -dy, dx
            poly = QPolygonF(
                [
                    QPointF(cx + dx * tip_dist, cy + dy * tip_dist),
                    QPointF(cx + dx * base_dist + px * half_w, cy + dy * base_dist + py * half_w),
                    QPointF(cx + dx * base_dist - px * half_w, cy + dy * base_dist - py * half_w),
                ]
            )
            painter.drawPolygon(poly)

        painter.end()


class _TransientNoticeOverlay(QLabel):
    """畫布頂部置中顯示之滑鼠穿透浮動提示訊息條。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("CanvasTransientNotice")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text: str, duration_ms: int = 3200) -> None:
        self._hide_timer.stop()
        if not text:
            self.hide()
            return
        self.setText(text)
        self.show()
        self.raise_()
        if duration_ms > 0:
            self._hide_timer.start(int(duration_ms))

    def hide_message(self) -> None:
        self._hide_timer.stop()
        self.hide()


# Custom QScrollArea to wrap the image display
class ImageScrollArea(QScrollArea):
    def __init__(self, display_label: ImageDisplayLabel, parent=None):
        super().__init__(parent)
        self.display_label = display_label
        self.setWidget(self.display_label)
        self.setWidgetResizable(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet("QScrollArea { background-color: transparent; border: none; }")

        # 裁切器通用浮動套用按鈕（掛於 viewport 上，樣式由 assets/style.qss 的 #btn_floating_apply 定義）
        self.btn_floating_action = QPushButton(t("common.apply"), self.viewport())
        self.btn_floating_action.setObjectName("btn_floating_apply")
        self.btn_floating_action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_floating_action.clicked.connect(self._on_floating_action_clicked)
        self.btn_floating_action.hide()

        self._floating_anchor: Optional[tuple[QPoint, QPoint]] = None
        self._floating_callback: Optional[Callable[[], None]] = None

        # 裁切器通用可拖曳浮動參數面板
        self._compact_mode = False
        self.floating_panel = DraggableFloatingPanel(self.viewport())
        self.floating_panel.hide()

        # 中鍵原點平移模式視覺圖示
        self.pan_origin_overlay = _PanOriginOverlay(self.viewport())
        self.pan_origin_overlay.hide()

        # 畫布頂部短暫／狀態浮動提示訊息條
        self.transient_notice = _TransientNoticeOverlay(self.viewport())

        self.horizontalScrollBar().valueChanged.connect(self._on_viewport_layout_changed)
        self.verticalScrollBar().valueChanged.connect(self._on_viewport_layout_changed)
        self.display_label.overlay_layout_changed.connect(self._on_viewport_layout_changed)

    def show_pan_origin(self, vp_pos: QPointF, scrollable: bool) -> None:
        self.pan_origin_overlay.set_origin(vp_pos, scrollable)

    def update_pan_origin_scrollable(self, scrollable: bool) -> None:
        if self.pan_origin_overlay.isVisible():
            self.pan_origin_overlay.set_scrollable(scrollable)

    def hide_pan_origin(self) -> None:
        self.pan_origin_overlay.hide()

    def set_pan_mode_overlays_passthrough(self, enabled: bool) -> None:
        for widget in (self.floating_panel, self.btn_floating_action):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, bool(enabled))
            if enabled:
                effect = QGraphicsOpacityEffect(widget)
                effect.setOpacity(0.45)
                widget.setGraphicsEffect(effect)
            else:
                widget.setGraphicsEffect(None)

    def retranslate_ui(self) -> None:
        self.floating_panel.retranslate_ui()
        if not self.btn_floating_action.isVisible():
            self.btn_floating_action.setText(t("common.apply"))

    def compute_floating_panel_density(self) -> str:
        if not self._compact_mode:
            return "normal"
        vp = self.viewport()
        vp_w, vp_h = vp.width(), vp.height()
        if vp_w >= 620 and vp_h >= 500:
            return "normal"
        if vp_w < 480 or vp_h < 400:
            return "mini"
        return "compact"

    def _sync_floating_panel_density(self) -> None:
        self.floating_panel.set_density(self.compute_floating_panel_density())

    def set_compact_mode(self, compact: bool) -> None:
        self._compact_mode = bool(compact)
        self._sync_floating_panel_density()
        if self.btn_floating_action.isVisible():
            self._update_floating_action_pos()

    def _on_floating_action_clicked(self):
        if self._floating_callback is not None:
            self._floating_callback()

    def show_floating_action(
        self,
        text: str,
        anchor_p1: QPoint,
        anchor_p2: QPoint,
        on_click: Callable[[], None],
    ) -> None:
        """顯示或更新裁切器預覽用的浮動動作按鈕。"""
        self._floating_anchor = (QPoint(anchor_p1), QPoint(anchor_p2))
        self._floating_callback = on_click
        if self.btn_floating_action.text() != text:
            self.btn_floating_action.setText(text)
        self._update_floating_action_pos()

    def hide_floating_action(self) -> None:
        self._floating_anchor = None
        self._floating_callback = None
        self.btn_floating_action.hide()

    def show_floating_panel(
        self,
        widget: QWidget,
        anchor_img_pt: QPoint,
        *,
        title: str = "",
        preserve_user_pos: bool = True,
    ) -> None:
        """在指定影像座標旁顯示可拖曳浮動參數面板。"""
        self.floating_panel.set_title(title)
        self.floating_panel.set_content_widget(widget)
        self._sync_floating_panel_density()
        self.floating_panel.adjustSize()

        if not (preserve_user_pos and self.floating_panel.has_user_moved):
            viewport = self.viewport()
            w_pt = self.display_label._image_to_widget_point(anchor_img_pt)
            vp_pt = self.display_label.mapTo(
                viewport, QPoint(int(round(w_pt.x())), int(round(w_pt.y())))
            )
            pw = self.floating_panel.width()
            ph = self.floating_panel.height()
            vp_w = viewport.width()
            vp_h = viewport.height()
            margin = 8
            offset = 18

            x = vp_pt.x() + offset
            if x + pw > vp_w - margin:
                x = vp_pt.x() - offset - pw
            y = vp_pt.y() + offset
            if y + ph > vp_h - margin:
                y = vp_pt.y() - offset - ph

            max_x = max(margin, vp_w - pw - margin)
            max_y = max(margin, vp_h - ph - margin)
            x = max(margin, min(x, max_x))
            y = max(margin, min(y, max_y))
            self.floating_panel.move(x, y)

        self.floating_panel.show()
        self.floating_panel.clamp_to_viewport()
        self.floating_panel.raise_()

    def hide_floating_panel(self) -> None:
        self.floating_panel.hide()
        self.floating_panel.clear_content()
        self.floating_panel.has_user_moved = False

    def _on_viewport_layout_changed(self):
        self._update_floating_action_pos()
        self._update_transient_notice_pos()
        self.floating_panel.clamp_to_viewport()
        cutter = self.display_label.state.active_cutter
        ctx = self.display_label.canvas_context
        if self.display_label.state.is_cutter_mode and cutter is not None and ctx is not None:
            cutter.on_viewport_changed(ctx)

    def visible_image_rect(self) -> QRect:
        """取得目前視窗可視範圍對應的原圖像素矩形（半開區間 [x0, x1) × [y0, y1)）。"""
        img_w, img_h = self.display_label.image_size()
        if img_w <= 0 or img_h <= 0:
            return QRect()
        vp = self.viewport()
        if vp is None or vp.width() <= 0 or vp.height() <= 0:
            return QRect()
        scale_x, scale_y = self.display_label._get_display_scales()
        if scale_x <= 0.0 or scale_y <= 0.0:
            return QRect()

        tl_in_label = self.display_label.mapFrom(vp, QPoint(0, 0))
        br_in_label = self.display_label.mapFrom(vp, QPoint(vp.width(), vp.height()))
        x0 = max(0, int(math.floor((tl_in_label.x() - 8.0) / scale_x)))
        y0 = max(0, int(math.floor((tl_in_label.y() - 8.0) / scale_y)))
        x1 = min(img_w, int(math.ceil((br_in_label.x() - 8.0) / scale_x)))
        y1 = min(img_h, int(math.ceil((br_in_label.y() - 8.0) / scale_y)))
        if x1 <= x0 or y1 <= y0:
            return QRect()
        return QRect(x0, y0, x1 - x0, y1 - y0)

    def center_viewport_on_image_point(self, img_pt: QPoint) -> None:
        """依圖片－視窗邊緣規則將視窗盡可能置中於指定原圖像素座標。"""
        img_w, img_h = self.display_label.image_size()
        if img_w <= 0 or img_h <= 0:
            return
        vp = self.viewport()
        if vp is None or vp.width() <= 0 or vp.height() <= 0:
            return
        scale_x, scale_y = self.display_label._get_display_scales()
        cx = max(0, min(int(img_pt.x()), img_w - 1))
        cy = max(0, min(int(img_pt.y()), img_h - 1))
        wx = 8.0 + (cx + 0.5) * scale_x
        wy = 8.0 + (cy + 0.5) * scale_y

        h_bar = self.horizontalScrollBar()
        v_bar = self.verticalScrollBar()
        target_h = int(round(wx - vp.width() / 2.0))
        target_v = int(round(wy - vp.height() / 2.0))
        h_bar.setValue(max(h_bar.minimum(), min(target_h, h_bar.maximum())))
        v_bar.setValue(max(v_bar.minimum(), min(target_v, v_bar.maximum())))

    def _update_transient_notice_pos(self) -> None:
        if not self.transient_notice.isVisible():
            return
        vp = self.viewport()
        if vp is None or vp.width() <= 0 or vp.height() <= 0:
            return
        max_w = max(120, vp.width() - 24)
        self.transient_notice.setMaximumWidth(max_w)
        self.transient_notice.adjustSize()
        nw = min(max_w, self.transient_notice.sizeHint().width() + 4)
        nh = self.transient_notice.sizeHint().height()
        self.transient_notice.resize(nw, nh)
        x = max(12, (vp.width() - nw) // 2)
        self.transient_notice.move(x, 12)
        self.transient_notice.raise_()

    def show_transient_message(self, text: str, duration_ms: int = 3200) -> None:
        self.transient_notice.show_message(text, duration_ms=duration_ms)
        self._update_transient_notice_pos()

    def hide_transient_message(self) -> None:
        self.transient_notice.hide_message()

    def _update_floating_action_pos(self):
        """更新浮動動作按鈕位置（置於錨點框中心；過小時退至框正下方，隨縮放與捲動動態跟隨）。"""
        if (
            self._floating_anchor is None
            or not self.display_label.original_pixmap
            or self.display_label.original_pixmap.isNull()
        ):
            self.btn_floating_action.hide()
            return

        anchor_p1, anchor_p2 = self._floating_anchor
        w_left, w_top, w_right, w_bottom = self.display_label.get_rect_widget_coords(
            anchor_p1, anchor_p2
        )
        viewport = self.viewport()
        tl_in_vp = self.display_label.mapTo(viewport, QPoint(int(round(w_left)), int(round(w_top))))
        br_in_vp = self.display_label.mapTo(viewport, QPoint(int(round(w_right)), int(round(w_bottom))))

        self.btn_floating_action.adjustSize()
        btn_w = self.btn_floating_action.width()
        btn_h = self.btn_floating_action.height()

        mask_w = br_in_vp.x() - tl_in_vp.x()
        mask_h = br_in_vp.y() - tl_in_vp.y()
        center_x = (tl_in_vp.x() + br_in_vp.x()) / 2.0
        center_y = (tl_in_vp.y() + br_in_vp.y()) / 2.0

        img_tl_vp = self.display_label.mapTo(viewport, QPoint(8, 8))
        img_br_vp = self.display_label.mapTo(
            viewport, QPoint(self.display_label.width() - 8, self.display_label.height() - 8)
        )

        x = int(round(center_x - btn_w / 2.0))
        if mask_w >= btn_w + 20 and mask_h >= btn_h + 20:
            y = int(round(center_y - btn_h / 2.0))
        else:
            y_below = br_in_vp.y() + 8
            if y_below + btn_h > img_br_vp.y():
                y = tl_in_vp.y() - btn_h - 8
            else:
                y = y_below
            if img_br_vp.x() - img_tl_vp.x() >= btn_w:
                x = max(img_tl_vp.x(), min(x, img_br_vp.x() - btn_w))

        self.btn_floating_action.move(x, y)
        self.btn_floating_action.show()
        self.btn_floating_action.raise_()

    def wheelEvent(self, event):
        self.display_label.wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.display_label.update_image()
        self._update_floating_action_pos()
        self._update_transient_notice_pos()
        self._sync_floating_panel_density()
        self.floating_panel.clamp_to_viewport()
