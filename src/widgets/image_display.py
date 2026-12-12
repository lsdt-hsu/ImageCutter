import math
from collections.abc import Callable
from typing import Optional

from PyQt6.QtWidgets import QFrame, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget
from PyQt6.QtGui import QBrush, QImage, QPixmap, QPen, QColor, QPainter, QCursor
from PyQt6.QtCore import Qt, QSize, QRectF, QPointF, QPoint, pyqtSignal

from src.constants import (
    CHECKERBOARD_TILE_SIZE,
    CHECKERBOARD_COLOR_LIGHT,
    CHECKERBOARD_COLOR_DARK,
)
from src.editor_state import EditorState, ToolMode
from src.cutters.base import CanvasContext
from src.cutters.helpers import (
    BoxHandleHelper,
    EDGE_HIT_TOLERANCE,
    HANDLE_CURSORS,
    draw_cross_marker,
)
from src.i18n import t


# Custom widget to hold and resize the main image dynamically
class ImageDisplayLabel(QLabel):
    PAN_DRAG_THRESHOLD = 6.0   # 左鍵位移 >= 6px 視為拖曳平移，< 6px 視為原地點擊
    EDGE_HIT_TOLERANCE = EDGE_HIT_TOLERANCE

    # 單向事件訊號（解除對 MainWindow 的反向參考）
    hovering_yellow_edge_changed = pyqtSignal(bool)
    pixmap_changed = pyqtSignal()
    overlay_layout_changed = pyqtSignal()
    tool_left_clicked = pyqtSignal(QPoint)
    back_or_cancel_requested = pyqtSignal()
    radial_menu_requested = pyqtSignal(QPoint)
    remove_selection_requested = pyqtSignal()

    def __init__(self, editor_state: EditorState = None, parent=None):
        super().__init__(parent)
        self.setMinimumSize(100, 100)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.original_pixmap = None
        self._scaled_pixmap = None
        self._composited_cache: QImage | None = None
        self._composited_cache_key = None
        self._checkerboard_brush: QBrush | None = None
        self.zoom_progress = 0.0
        self.setText(t("canvas.empty_placeholder"))
        self.setStyleSheet("font-size: 16px; color: #64748b; font-weight: bold;")
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        # 與 MainWindow 共用的集中編輯狀態與畫布能力介面
        self.state = editor_state if editor_state is not None else EditorState()
        self.canvas_context: Optional[CanvasContext] = None
        self._synced_temp_image_version: int = self.state.temp_image_version

        # 滑鼠互動狀態
        self._hover_img_pos: Optional[QPoint] = None
        self._left_press_global_pos: Optional[QPoint] = None
        self._left_press_local_pos: Optional[QPointF] = None
        self._last_pan_global_pos: Optional[QPoint] = None
        self._left_dragging_pan = False
        self._resizing_crop_handle: Optional[str] = None
        self._cutter_drag_active = False
        self._is_hovering_yellow_edge = False

        self.setContentsMargins(8, 8, 8, 8)
        self.setMouseTracking(True)

    def retranslate_ui(self) -> None:
        if not self.original_pixmap or self.original_pixmap.isNull():
            self.setText(t("canvas.empty_placeholder"))

    def set_canvas_context(self, ctx: Optional[CanvasContext]) -> None:
        self.canvas_context = ctx

    def set_pixmap(self, pixmap, *, sync_temp_image: bool = True):
        if self.original_pixmap is not None:
            _old = self.original_pixmap
            self.original_pixmap = None
            del _old  # 強制觸發 C++ 端 pixel buffer 釋放
        self._scaled_pixmap = None
        self._composited_cache = None
        self._composited_cache_key = None
        self.original_pixmap = pixmap

        if sync_temp_image:
            if pixmap is None or pixmap.isNull():
                self.state.set_temp_image(None)
            else:
                self.state.set_temp_image(pixmap.toImage())
        self._synced_temp_image_version = self.state.temp_image_version

        # 切換影像時，清除所有選取與互動狀態
        if self.state.active_cutter is not None and self.canvas_context is not None:
            self.state.active_cutter.exit(self.canvas_context)
        self.state.clear_crop_selection()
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
        self._left_press_global_pos = None
        self._left_press_local_pos = None
        self._last_pan_global_pos = None
        self._left_dragging_pan = False
        self._resizing_crop_handle = None
        self._cutter_drag_active = False
        self._is_hovering_yellow_edge = False

    def reset_zoom(self):
        if self.original_pixmap and not self.original_pixmap.isNull():
            viewport = self.parent()
            if viewport:
                L_w = viewport.width() - 16
                L_h = viewport.height() - 16
                I_w = self.original_pixmap.width()
                I_h = self.original_pixmap.height()
                if L_w > 0 and L_h > 0 and I_w > 0 and I_h > 0:
                    R_min = min(L_w / I_w, L_h / I_h)
                    self.zoom_progress = 0.0 if R_min < 1.0 else 1.0
                else:
                    self.zoom_progress = 0.0
            else:
                self.zoom_progress = 0.0
        else:
            self.zoom_progress = 0.0

    def get_current_scale(self) -> float:
        if not self.original_pixmap or self.original_pixmap.isNull() or self.original_pixmap.width() <= 0:
            return 1.0
        return (self.width() - 16) / self.original_pixmap.width()

    def image_size(self) -> tuple[int, int]:
        if not self.original_pixmap or self.original_pixmap.isNull():
            return 0, 0
        return self.original_pixmap.width(), self.original_pixmap.height()

    def _widget_to_image_point(self, pos: QPointF) -> QPoint:
        scale = self.get_current_scale()
        img_x = pos.x() - 8.0
        img_y = pos.y() - 8.0
        orig_x = int(round(img_x / scale))
        orig_y = int(round(img_y / scale))
        orig_x = max(0, min(orig_x, self.original_pixmap.width() - 1))
        orig_y = max(0, min(orig_y, self.original_pixmap.height() - 1))
        return QPoint(orig_x, orig_y)

    def get_rect_widget_coords(self, p1: QPoint, p2: QPoint):
        """將原始影像兩角座標轉換為 Widget 座標 (left, top, right, bottom)。"""
        return BoxHandleHelper.rect_widget_coords(p1, p2, self.get_current_scale())

    def _image_to_widget_point(self, pt: QPoint) -> QPointF:
        scale = self.get_current_scale()
        return QPointF(8.0 + pt.x() * scale, 8.0 + pt.y() * scale)

    def _hit_test_crop_box(self, pos: QPointF) -> Optional[str]:
        if (
            not self.state.is_normal
            or not self.state.has_crop_selection
            or not self.original_pixmap
            or self.original_pixmap.isNull()
        ):
            return None
        return BoxHandleHelper.hit_test(
            pos,
            self.state.crop_topleft,
            self.state.crop_bottomright,
            self.get_current_scale(),
            tolerance=self.EDGE_HIT_TOLERANCE,
        )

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

    def restore_default_cursor(self):
        cutter = self.state.active_cutter
        if self.state.is_normal or (cutter is not None and cutter.uses_hand_cursor()):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(self._get_crosshair_cursor())

    def update_image(self):
        if self.original_pixmap and not self.original_pixmap.isNull():
            viewport = self.parent()
            if viewport:
                L_w = viewport.width() - 16
                L_h = viewport.height() - 16
            else:
                L_w, L_h = 384, 284
            I_w = self.original_pixmap.width()
            I_h = self.original_pixmap.height()

            if L_w > 0 and L_h > 0 and I_w > 0 and I_h > 0:
                R_min = min(L_w / I_w, L_h / I_h)
                S_min = min(R_min, 1.0)
                S_max = max(R_min, 1.0)

                if S_max > S_min:
                    scale = S_min + self.zoom_progress * (S_max - S_min)
                else:
                    scale = S_min

                target_w = max(1, int(I_w * scale))
                target_h = max(1, int(I_h * scale))

                self.setFixedSize(target_w + 16, target_h + 16)

                scaled = self.original_pixmap.scaled(
                    target_w,
                    target_h,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation
                )
                self._scaled_pixmap = scaled
            else:
                self._scaled_pixmap = self.original_pixmap

            self._composited_cache = None
            self._composited_cache_key = None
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

        if self._scaled_pixmap is not None and not self._scaled_pixmap.isNull():
            target_w = self._scaled_pixmap.width()
            target_h = self._scaled_pixmap.height()
            if target_w == new_pm.width() and target_h == new_pm.height():
                self._scaled_pixmap = new_pm
            elif target_w > 0 and target_h > 0:
                self._scaled_pixmap = new_pm.scaled(
                    target_w,
                    target_h,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            else:
                self._scaled_pixmap = new_pm
        else:
            self._scaled_pixmap = new_pm

        self._composited_cache = None
        self._composited_cache_key = None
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

    def _get_composited_image(self, scale: float) -> QImage:
        """取得離屏合成（縮放原圖 + 所有已套用遮罩）的快取 QImage，確保透明遮罩可正確透出下方棋盤格。"""
        if self.state.has_temp_image and self._synced_temp_image_version != self.state.temp_image_version:
            self._sync_base_pixmap_from_temp_image()

        base_pm = self._scaled_pixmap
        mask_sig = tuple(m.cache_key() for m in self.state.applied_masks)
        cache_key = (id(base_pm), self._synced_temp_image_version, base_pm.width(), base_pm.height(), mask_sig)

        if self._composited_cache is not None and self._composited_cache_key == cache_key:
            return self._composited_cache

        img = QImage(base_pm.size(), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.drawPixmap(0, 0, base_pm)
        for mask in self.state.applied_masks:
            mask.draw(p, alpha=255, scale=scale, margin_offset=0.0)
        p.end()

        self._composited_cache = img
        self._composited_cache_key = cache_key
        return img

    def paintEvent(self, event):
        if not self.original_pixmap or self.original_pixmap.isNull() or not self._scaled_pixmap:
            super().paintEvent(event)
            return

        scale = self.get_current_scale()
        img_w = float(self._scaled_pixmap.width())
        img_h = float(self._scaled_pixmap.height())
        img_rect = QRectF(8.0, 8.0, img_w, img_h)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipRect(img_rect)

        # 0. 圖片下方繪製淺灰棋盤格底色（用於辨識原圖與遮罩的透明區）
        painter.save()
        painter.setBrushOrigin(8, 8)
        painter.fillRect(img_rect, self._get_checkerboard_brush())
        painter.restore()

        # 1. 準備已套用影像遮罩的離屏圖層（若當前裁切器預覽為透明遮罩，於離屏圖層上做半透明擦除預覽）
        base_img = self._get_composited_image(scale)
        cutter = self.state.active_cutter
        ctx = self.canvas_context
        preview_mask = None
        preview_alpha = 178
        if self.state.is_cutter_mode and cutter is not None and ctx is not None:
            # 根據裁切器生成遮罩（預覽）
            preview_mask, preview_alpha = cutter.get_preview_mask(ctx)

        if preview_mask is not None and self.state.mask_transparent:
            display_img = base_img.copy()
            p_prev = QPainter(display_img)
            p_prev.setRenderHint(QPainter.RenderHint.Antialiasing)
            preview_mask.draw(
                p_prev,
                alpha=preview_alpha,
                scale=scale,
                margin_offset=0.0,
                transparent=True,
            )
            p_prev.end()
            painter.drawImage(QPointF(8.0, 8.0), display_img)
        else:
            painter.drawImage(QPointF(8.0, 8.0), base_img)
            if preview_mask is not None:
                preview_mask.draw(
                    painter,
                    alpha=preview_alpha,
                    scale=scale,
                    margin_offset=8.0,
                    color=self.state.mask_color,
                    transparent=False,
                )

        # 2. 由活躍裁切器繪製專屬輔助線、邊框與控制點
        if self.state.is_cutter_mode and cutter is not None and ctx is not None:
            cutter.paint_overlay(painter, ctx)

        # 3. 一般選取框（黃框，永遠繪製在最上層）
        if self.state.has_crop_selection:
            w_left, w_top, w_right, w_bottom = self.get_rect_widget_coords(
                self.state.crop_topleft, self.state.crop_bottomright
            )

            pen_black_box = QPen(QColor("black"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
            painter.save()
            painter.setPen(pen_black_box)
            painter.drawRect(QRectF(w_left - 6, w_top - 6, w_right - w_left + 12, w_bottom - w_top + 12))
            painter.restore()

            pen_yellow_box = QPen(QColor("yellow"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
            painter.save()
            painter.setPen(pen_yellow_box)
            painter.drawRect(QRectF(w_left - 2, w_top - 2, w_right - w_left + 4, w_bottom - w_top + 4))
            painter.restore()
        elif self.state.crop_topleft is not None:
            if self.state.mode == ToolMode.SELECT_BOX and self._hover_img_pos is not None:
                w_left, w_top, w_right, w_bottom = self.get_rect_widget_coords(
                    self.state.crop_topleft, self._hover_img_pos
                )
                painter.save()
                painter.setPen(QPen(QColor("black"), 4, Qt.PenStyle.DashLine))
                painter.drawRect(QRectF(w_left, w_top, w_right - w_left, w_bottom - w_top))
                painter.setPen(QPen(QColor("yellow"), 2, Qt.PenStyle.DashLine))
                painter.drawRect(QRectF(w_left, w_top, w_right - w_left, w_bottom - w_top))
                painter.restore()

            tx = int(round(8 + self.state.crop_topleft.x() * scale))
            ty = int(round(8 + self.state.crop_topleft.y() * scale))
            draw_cross_marker(painter, tx, ty)

        painter.end()

    def wheelEvent(self, event):
        if self.original_pixmap and not self.original_pixmap.isNull():
            viewport = self.parent()
            scroll_area = None
            if viewport:
                parent_area = viewport.parent()
                if isinstance(parent_area, QScrollArea):
                    scroll_area = parent_area

            if scroll_area:
                global_pos = QCursor.pos()
                pos_in_viewport = scroll_area.viewport().mapFromGlobal(global_pos)
                x_viewport = pos_in_viewport.x()
                y_viewport = pos_in_viewport.y()

                pos_global = scroll_area.viewport().mapToGlobal(pos_in_viewport)
                pos_in_widget = self.mapFromGlobal(pos_global)
                x_widget_before = pos_in_widget.x()
                y_widget_before = pos_in_widget.y()

                w_before = self.width()
                h_before = self.height()

            delta = event.angleDelta().y()
            if delta > 0:
                self.zoom_progress = min(1.0, self.zoom_progress + 0.05)
            elif delta < 0:
                self.zoom_progress = max(0.0, self.zoom_progress - 0.05)
            self.update_image()

            if scroll_area and w_before > 0 and h_before > 0:
                w_after = self.width()
                h_after = self.height()

                x_widget_after = x_widget_before * (w_after / w_before)
                y_widget_after = y_widget_before * (h_after / h_before)

                h_bar = scroll_area.horizontalScrollBar()
                v_bar = scroll_area.verticalScrollBar()

                h_bar.setValue(int(round(x_widget_after - x_viewport)))
                v_bar.setValue(int(round(y_widget_after - y_viewport)))

            self.overlay_layout_changed.emit()

            event.accept()
        else:
            super().wheelEvent(event)

    def _pan_by(self, delta: QPoint):
        viewport = self.parent()
        if viewport:
            scroll_area = viewport.parent()
            if isinstance(scroll_area, QScrollArea):
                h_bar = scroll_area.horizontalScrollBar()
                v_bar = scroll_area.verticalScrollBar()
                h_bar.setValue(h_bar.value() - delta.x())
                v_bar.setValue(v_bar.value() - delta.y())

    def mousePressEvent(self, event):
        if not self.original_pixmap or self.original_pixmap.isNull():
            super().mousePressEvent(event)
            return

        if event.button() == Qt.MouseButton.RightButton:
            if self.state.is_normal:
                handle = self._hit_test_crop_box(event.position())
                if handle:
                    self.remove_selection_requested.emit()
                else:
                    self.radial_menu_requested.emit(event.globalPosition().toPoint())
            else:
                self.back_or_cancel_requested.emit()
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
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
                self.setCursor(HANDLE_CURSORS[handle])
                event.accept()
                return

            # 2. 其他區域：記錄按下位置，後續依移動距離分流（< 6px 點擊設點，>= 6px 拖曳平移）
            self._left_press_global_pos = event.globalPosition().toPoint()
            self._left_press_local_pos = event.position()
            self._last_pan_global_pos = self._left_press_global_pos
            self._left_dragging_pan = False
            if self.state.is_normal:
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not self.original_pixmap or self.original_pixmap.isNull():
            super().mouseMoveEvent(event)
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

        # 2. 正在按住左鍵（判斷是否超過 6px 進入平移）
        if self._left_press_global_pos is not None:
            current_global = event.globalPosition().toPoint()
            if not self._left_dragging_pan:
                dx = current_global.x() - self._left_press_global_pos.x()
                dy = current_global.y() - self._left_press_global_pos.y()
                threshold = 2.0 if self.state.is_normal else self.PAN_DRAG_THRESHOLD
                if math.hypot(dx, dy) >= threshold:
                    self._left_dragging_pan = True
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                    self._last_pan_global_pos = current_global
                    # 先補上起點到目前位置的位移，手感更跟手
                    self._pan_by(current_global - self._left_press_global_pos)
                    self.overlay_layout_changed.emit()
            else:
                delta = current_global - self._last_pan_global_pos
                self._last_pan_global_pos = current_global
                self._pan_by(delta)
                self.overlay_layout_changed.emit()
            event.accept()
            return

        # 3. 游標懸停狀態更新
        img_pt = self._widget_to_image_point(event.position())
        self._hover_img_pos = img_pt

        if self.state.is_cutter_mode and cutter is not None and ctx is not None:
            cutter.on_mouse_move(ctx, event.position(), img_pt)
            event.accept()
            return

        if self.state.mode == ToolMode.SELECT_BOX and self.state.phase == 1:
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

        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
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
                event.accept()
                return

            if self._left_press_global_pos is not None:
                was_pan = self._left_dragging_pan
                press_local = self._left_press_local_pos
                self._left_press_global_pos = None
                self._left_press_local_pos = None
                self._last_pan_global_pos = None
                self._left_dragging_pan = False

                if not was_pan and self.original_pixmap and not self.original_pixmap.isNull():
                    # 位移 < 6px：視為原地點擊，執行當前作業模式的點擊動作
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
        if self._is_hovering_yellow_edge:
            self._is_hovering_yellow_edge = False
            self.hovering_yellow_edge_changed.emit(False)
        if self.state.is_cutter_mode and self._hover_img_pos is not None:
            self._hover_img_pos = None
            self.update()
        super().leaveEvent(event)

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

        self.horizontalScrollBar().valueChanged.connect(self._on_viewport_layout_changed)
        self.verticalScrollBar().valueChanged.connect(self._on_viewport_layout_changed)
        self.display_label.overlay_layout_changed.connect(self._on_viewport_layout_changed)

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
        self.floating_panel.clamp_to_viewport()
        cutter = self.display_label.state.active_cutter
        ctx = self.display_label.canvas_context
        if self.display_label.state.is_cutter_mode and cutter is not None and ctx is not None:
            cutter.on_viewport_changed(ctx)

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
        self._sync_floating_panel_density()
        self.floating_panel.clamp_to_viewport()
