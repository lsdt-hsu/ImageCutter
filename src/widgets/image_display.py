import math
import weakref
from PyQt6.QtWidgets import QLabel, QScrollArea
from PyQt6.QtGui import QPixmap, QPen, QColor, QPainter, QPolygonF, QCursor
from PyQt6.QtCore import Qt, QSize, QRectF, QPointF, QPoint

from src.utils import get_line_abc, get_line_intersections


HANDLE_CURSORS = {
    'tl': Qt.CursorShape.SizeFDiagCursor,
    'br': Qt.CursorShape.SizeFDiagCursor,
    'tr': Qt.CursorShape.SizeBDiagCursor,
    'bl': Qt.CursorShape.SizeBDiagCursor,
    'left': Qt.CursorShape.SizeHorCursor,
    'right': Qt.CursorShape.SizeHorCursor,
    'top': Qt.CursorShape.SizeVerCursor,
    'bottom': Qt.CursorShape.SizeVerCursor,
}


# Custom widget to hold and resize the main image dynamically
class ImageDisplayLabel(QLabel):
    PAN_DRAG_THRESHOLD = 6.0   # 左鍵位移 >= 6px 視為拖曳平移，< 6px 視為原地點擊
    EDGE_HIT_TOLERANCE = 8.0   # 邊線／角落抓取感應寬度（螢幕像素）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(100, 100)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.original_pixmap = None
        self.zoom_progress = 0.0
        self.setText("請點擊「來源...」以載入影像")
        self.setStyleSheet("font-size: 16px; color: #64748b; font-weight: bold;")
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        # 使用 weakref 儲存 main_window 參考，避免強循環參考造成 Memory Leak
        self._main_window_ref = None

        # 一般選取框（黃框）與方塊遮罩選取框獨立儲存
        self.crop_topleft = None
        self.crop_bottomright = None
        self.rect_mask_topleft = None
        self.rect_mask_bottomright = None

        # 滑鼠互動狀態
        self._hover_img_pos = None
        self._left_press_global_pos = None
        self._left_press_local_pos = None
        self._last_pan_global_pos = None
        self._left_dragging_pan = False
        self._resizing_handle = None
        self._resizing_target = None  # 'crop' or 'rect_mask'
        self._is_hovering_yellow_edge = False

        self.setContentsMargins(8, 8, 8, 8)
        self.setMouseTracking(True)

    # --- main_window weakref property ---
    @property
    def main_window(self):
        """透過 weakref 存取 MainWindow，若已被回收則回傳 None。"""
        if self._main_window_ref is None:
            return None
        return self._main_window_ref()

    @main_window.setter
    def main_window(self, value):
        """以 weakref 儲存 MainWindow 參考，不增加其 refcount。"""
        if value is None:
            self._main_window_ref = None
        else:
            self._main_window_ref = weakref.ref(value)

    def set_pixmap(self, pixmap):
        if self.original_pixmap is not None:
            _old = self.original_pixmap
            self.original_pixmap = None
            del _old  # 強制觸發 C++ 端 pixel buffer 釋放
        self.original_pixmap = pixmap

        # 切換影像時，清除所有選取與互動狀態
        self.crop_topleft = None
        self.crop_bottomright = None
        self.rect_mask_topleft = None
        self.rect_mask_bottomright = None
        self._hover_img_pos = None
        self._reset_pointer_state()

        main_window = self.main_window
        if main_window:
            main_window.set_hovering_yellow_edge(False)
            main_window.update_crop_export_button_visibility()
            main_window.update_rect_mask_apply_button_pos()

        if pixmap is None or pixmap.isNull():
            self.setText("請點擊「來源...」以載入影像")
            self.setStyleSheet("font-size: 16px; color: #64748b; font-weight: bold;")
            self.setMinimumSize(100, 100)
            self.setMaximumSize(16777215, 16777215)
            self.setFixedSize(QSize())
            super().setPixmap(QPixmap())
        else:
            self.reset_zoom()
            self.update_image()

    def _reset_pointer_state(self):
        self._left_press_global_pos = None
        self._left_press_local_pos = None
        self._last_pan_global_pos = None
        self._left_dragging_pan = False
        self._resizing_handle = None
        self._resizing_target = None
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
        scale = self.get_current_scale()
        left = min(p1.x(), p2.x())
        right = max(p1.x(), p2.x())
        top = min(p1.y(), p2.y())
        bottom = max(p1.y(), p2.y())
        return (
            8.0 + left * scale,
            8.0 + top * scale,
            8.0 + right * scale,
            8.0 + bottom * scale,
        )

    def _hit_test_box(self, pos: QPointF, p1: QPoint, p2: QPoint):
        """檢測滑鼠是否落在矩形的 4 個角落或 4 條邊線上（感應寬度 ±EDGE_HIT_TOLERANCE）。"""
        if p1 is None or p2 is None or not self.original_pixmap or self.original_pixmap.isNull():
            return None

        w_left, w_top, w_right, w_bottom = self.get_rect_widget_coords(p1, p2)
        x, y = pos.x(), pos.y()
        tol = self.EDGE_HIT_TOLERANCE

        # 先測四個角落
        if abs(x - w_left) <= tol and abs(y - w_top) <= tol:
            return 'tl'
        if abs(x - w_right) <= tol and abs(y - w_top) <= tol:
            return 'tr'
        if abs(x - w_left) <= tol and abs(y - w_bottom) <= tol:
            return 'bl'
        if abs(x - w_right) <= tol and abs(y - w_bottom) <= tol:
            return 'br'

        # 再測四條邊線
        if abs(x - w_left) <= tol and (w_top - tol) <= y <= (w_bottom + tol):
            return 'left'
        if abs(x - w_right) <= tol and (w_top - tol) <= y <= (w_bottom + tol):
            return 'right'
        if abs(y - w_top) <= tol and (w_left - tol) <= x <= (w_right + tol):
            return 'top'
        if abs(y - w_bottom) <= tol and (w_left - tol) <= x <= (w_right + tol):
            return 'bottom'

        return None

    def _get_adjustable_hit(self, pos: QPointF):
        """
        依當前模式判斷滑鼠是否落在可微調的矩形邊線／角落上。
        回傳 (target, handle)，其中 target 為 'crop' 或 'rect_mask'，無命中回傳 (None, None)。
        """
        main_window = self.main_window
        if not main_window or not self.original_pixmap or self.original_pixmap.isNull():
            return None, None

        if main_window.mode == 'normal':
            if self.crop_topleft is not None and self.crop_bottomright is not None:
                handle = self._hit_test_box(pos, self.crop_topleft, self.crop_bottomright)
                if handle:
                    return 'crop', handle
        elif main_window.mode == 'rect_mask' and main_window.mode_phase == 2:
            if self.rect_mask_topleft is not None and self.rect_mask_bottomright is not None:
                handle = self._hit_test_box(pos, self.rect_mask_topleft, self.rect_mask_bottomright)
                if handle:
                    return 'rect_mask', handle

        return None, None

    def restore_default_cursor(self):
        main_window = self.main_window
        if not main_window:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            return

        if main_window.mode == 'normal':
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif main_window.mode == 'rect_mask' and main_window.mode_phase == 2:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(main_window.get_crosshair_cursor())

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
                super().setPixmap(scaled)
            else:
                super().setPixmap(self.original_pixmap)

            main_window = self.main_window
            if main_window:
                main_window.update_rect_mask_apply_button_pos()

    def paintEvent(self, event):
        super().paintEvent(event)

        if not self.original_pixmap or self.original_pixmap.isNull():
            return

        scale = self.get_current_scale()

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        img_w = self.original_pixmap.width() * scale
        img_h = self.original_pixmap.height() * scale
        painter.setClipRect(QRectF(8, 8, img_w, img_h))

        main_window = self.main_window

        # 1. 繪製已套用的遮罩 (不透明白 alpha = 255)
        if main_window and hasattr(main_window, 'applied_masks'):
            for mask in main_window.applied_masks:
                self.draw_mask_polygon(painter, mask, alpha=255, scale=scale, margin_offset=8)

        def draw_marker(cx, cy):
            pen_black = QPen(QColor("black"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen_black)
            painter.drawLine(cx - 10, cy, cx + 10, cy)
            painter.drawLine(cx, cy - 10, cx, cy + 10)

            pen_yellow = QPen(QColor("yellow"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen_yellow)
            painter.drawLine(cx - 10, cy, cx + 10, cy)
            painter.drawLine(cx, cy - 10, cx, cy + 10)

        # 2. 一刀切模式即時指示線與預覽遮罩
        if main_window and main_window.mode == 'one_cut':
            if main_window.mode_phase == 2 and main_window.crop_p1 and main_window.crop_p2 and main_window.crop_mouse_pos:
                A, B, C = get_line_abc(main_window.crop_p1, main_window.crop_p2)
                xm, ym = main_window.crop_mouse_pos.x(), main_window.crop_mouse_pos.y()
                S = 1.0 if (A * xm + B * ym + C) >= 0 else -1.0
                preview_mask = {'line': (A, B, C), 'side': S}
                self.draw_mask_polygon(painter, preview_mask, alpha=178, scale=scale, margin_offset=8)

            if main_window.crop_p1:
                p1 = main_window.crop_p1
                p2 = main_window.crop_mouse_pos if main_window.mode_phase == 1 else main_window.crop_p2

                if p2:
                    A, B, C = get_line_abc(p1, p2)
                    W = self.original_pixmap.width()
                    H = self.original_pixmap.height()

                    intersections = get_line_intersections(A, B, C, W, H)
                    if len(intersections) >= 2:
                        pt1 = intersections[0]
                        pt2 = intersections[1]
                    else:
                        dx = -B
                        dy = A
                        length = math.sqrt(dx * dx + dy * dy)
                        ux, uy = (dx / length, dy / length) if length > 0 else (1.0, 0.0)
                        pt1 = QPointF(p1.x() - 100000 * ux, p1.y() - 100000 * uy)
                        pt2 = QPointF(p1.x() + 100000 * ux, p1.y() + 100000 * uy)

                    s_pt1 = QPointF(8 + pt1.x() * scale, 8 + pt1.y() * scale)
                    s_pt2 = QPointF(8 + pt2.x() * scale, 8 + pt2.y() * scale)

                    painter.save()
                    pen = QPen(QColor("red"), 3)
                    pen.setStyle(Qt.PenStyle.DashLine if main_window.mode_phase == 1 else Qt.PenStyle.SolidLine)
                    painter.setPen(pen)
                    painter.drawLine(s_pt1, s_pt2)
                    painter.restore()

                cx = int(round(8 + main_window.crop_p1.x() * scale))
                cy = int(round(8 + main_window.crop_p1.y() * scale))
                draw_marker(cx, cy)

        # 3. 方塊遮罩模式預覽（半透明白色隱含白色覆蓋效果，搭配深淺雙色虛線邊框確保白底與深底皆可辨識邊界）
        if main_window and main_window.mode == 'rect_mask':
            if self.rect_mask_topleft is not None and self.rect_mask_bottomright is not None:
                rw_left, rw_top, rw_right, rw_bottom = self.get_rect_widget_coords(
                    self.rect_mask_topleft, self.rect_mask_bottomright
                )
                rect_mask = QRectF(rw_left, rw_top, rw_right - rw_left, rw_bottom - rw_top)
                painter.save()
                painter.setBrush(QColor(255, 255, 255, 178))
                painter.setPen(QPen(QColor("#0f172a"), 4, Qt.PenStyle.DashLine))
                painter.drawRect(rect_mask)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.DashLine))
                painter.drawRect(rect_mask)
                painter.restore()
            elif self.rect_mask_topleft is not None:
                if self._hover_img_pos is not None:
                    rw_left, rw_top, rw_right, rw_bottom = self.get_rect_widget_coords(
                        self.rect_mask_topleft, self._hover_img_pos
                    )
                    rect_preview = QRectF(rw_left, rw_top, rw_right - rw_left, rw_bottom - rw_top)
                    painter.save()
                    painter.setBrush(QColor(255, 255, 255, 110))
                    painter.setPen(QPen(QColor("#0f172a"), 4, Qt.PenStyle.DashLine))
                    painter.drawRect(rect_preview)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.DashLine))
                    painter.drawRect(rect_preview)
                    painter.restore()
                tx = int(round(8 + self.rect_mask_topleft.x() * scale))
                ty = int(round(8 + self.rect_mask_topleft.y() * scale))
                draw_marker(tx, ty)

        # 4. 一般選取框（黃框，永遠繪製在最上層）
        if self.crop_topleft is not None and self.crop_bottomright is not None:
            w_left, w_top, w_right, w_bottom = self.get_rect_widget_coords(
                self.crop_topleft, self.crop_bottomright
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
        elif self.crop_topleft is not None:
            if main_window and main_window.mode == 'select_box' and self._hover_img_pos is not None:
                w_left, w_top, w_right, w_bottom = self.get_rect_widget_coords(
                    self.crop_topleft, self._hover_img_pos
                )
                painter.save()
                painter.setPen(QPen(QColor("black"), 4, Qt.PenStyle.DashLine))
                painter.drawRect(QRectF(w_left, w_top, w_right - w_left, w_bottom - w_top))
                painter.setPen(QPen(QColor("yellow"), 2, Qt.PenStyle.DashLine))
                painter.drawRect(QRectF(w_left, w_top, w_right - w_left, w_bottom - w_top))
                painter.restore()

            tx = int(round(8 + self.crop_topleft.x() * scale))
            ty = int(round(8 + self.crop_topleft.y() * scale))
            draw_marker(tx, ty)

        painter.end()

    def draw_mask_polygon(self, painter, mask, alpha, scale, margin_offset=8):
        if 'rect' in mask:
            left, top, w, h = mask['rect']
            r_left = margin_offset + left * scale
            r_top = margin_offset + top * scale
            r_w = w * scale
            r_h = h * scale
            painter.save()
            painter.setBrush(QColor(255, 255, 255, alpha))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRect(QRectF(r_left, r_top, r_w, r_h))
            painter.restore()
            return

        A, B, C = mask['line']
        S = mask['side']

        length = math.sqrt(A * A + B * B)
        if length == 0:
            return

        nx = (A / length) * S
        ny = (B / length) * S

        ux = -ny
        uy = nx

        if abs(A) > abs(B):
            ref_x = -C / A
            ref_y = 0.0
        else:
            ref_x = 0.0
            ref_y = -C / B

        L = 1000000.0
        v1_x = ref_x - L * ux
        v1_y = ref_y - L * uy
        v2_x = ref_x + L * ux
        v2_y = ref_y + L * uy
        v3_x = v2_x + L * nx
        v3_y = v2_y + L * ny
        v4_x = v1_x + L * nx
        v4_y = v1_y + L * ny

        p1 = QPointF(margin_offset + v1_x * scale, margin_offset + v1_y * scale)
        p2 = QPointF(margin_offset + v2_x * scale, margin_offset + v2_y * scale)
        p3 = QPointF(margin_offset + v3_x * scale, margin_offset + v3_y * scale)
        p4 = QPointF(margin_offset + v4_x * scale, margin_offset + v4_y * scale)

        poly = QPolygonF([p1, p2, p3, p4])

        painter.save()
        painter.setBrush(QColor(255, 255, 255, alpha))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(poly)
        painter.restore()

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

            main_window = self.main_window
            if main_window:
                main_window.update_rect_mask_apply_button_pos()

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

    def _normalize_box(self, target: str):
        if target == 'crop' and self.crop_topleft and self.crop_bottomright:
            x1, y1 = self.crop_topleft.x(), self.crop_topleft.y()
            x2, y2 = self.crop_bottomright.x(), self.crop_bottomright.y()
            self.crop_topleft = QPoint(min(x1, x2), min(y1, y2))
            self.crop_bottomright = QPoint(max(x1, x2), max(y1, y2))
        elif target == 'rect_mask' and self.rect_mask_topleft and self.rect_mask_bottomright:
            x1, y1 = self.rect_mask_topleft.x(), self.rect_mask_topleft.y()
            x2, y2 = self.rect_mask_bottomright.x(), self.rect_mask_bottomright.y()
            self.rect_mask_topleft = QPoint(min(x1, x2), min(y1, y2))
            self.rect_mask_bottomright = QPoint(max(x1, x2), max(y1, y2))

    def mousePressEvent(self, event):
        main_window = self.main_window
        if not main_window or not self.original_pixmap or self.original_pixmap.isNull():
            super().mousePressEvent(event)
            return

        if event.button() == Qt.MouseButton.RightButton:
            if main_window.mode == 'normal':
                target, handle = self._get_adjustable_hit(event.position())
                if target == 'crop' and handle:
                    main_window.confirm_remove_selection()
                else:
                    main_window.show_radial_menu(event.globalPosition().toPoint())
            else:
                main_window.handle_back_or_cancel()
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            # 1. 優先檢查是否命中可拖曳微調的邊線或角落
            target, handle = self._get_adjustable_hit(event.position())
            if target and handle:
                self._normalize_box(target)
                self._resizing_target = target
                self._resizing_handle = handle
                self.setCursor(HANDLE_CURSORS[handle])
                event.accept()
                return

            # 2. 其他區域：記錄按下位置，後續依移動距離分流（< 6px 點擊設點，>= 6px 拖曳平移）
            self._left_press_global_pos = event.globalPosition().toPoint()
            self._left_press_local_pos = event.position()
            self._last_pan_global_pos = self._left_press_global_pos
            self._left_dragging_pan = False
            if main_window.mode == 'normal':
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        main_window = self.main_window
        if not main_window or not self.original_pixmap or self.original_pixmap.isNull():
            super().mouseMoveEvent(event)
            return

        # 1. 正在拖曳微調邊線／角落
        if self._resizing_handle and self._resizing_target:
            pt = self._widget_to_image_point(event.position())
            ox, oy = pt.x(), pt.y()

            if self._resizing_target == 'crop':
                tl, br = self.crop_topleft, self.crop_bottomright
            else:
                tl, br = self.rect_mask_topleft, self.rect_mask_bottomright

            if tl is not None and br is not None:
                left, top = tl.x(), tl.y()
                right, bottom = br.x(), br.y()
                h = self._resizing_handle

                if h in ('left', 'tl', 'bl'):
                    left = min(ox, right)
                if h in ('right', 'tr', 'br'):
                    right = max(ox, left)
                if h in ('top', 'tl', 'tr'):
                    top = min(oy, bottom)
                if h in ('bottom', 'bl', 'br'):
                    bottom = max(oy, top)

                new_tl = QPoint(left, top)
                new_br = QPoint(right, bottom)
                if self._resizing_target == 'crop':
                    self.crop_topleft = new_tl
                    self.crop_bottomright = new_br
                else:
                    self.rect_mask_topleft = new_tl
                    self.rect_mask_bottomright = new_br
                    main_window.update_rect_mask_apply_button_pos()

                self.update()
            event.accept()
            return

        # 2. 正在按住左鍵（判斷是否超過 6px 進入平移）
        if self._left_press_global_pos is not None:
            current_global = event.globalPosition().toPoint()
            if not self._left_dragging_pan:
                dx = current_global.x() - self._left_press_global_pos.x()
                dy = current_global.y() - self._left_press_global_pos.y()
                threshold = 2.0 if main_window.mode == 'normal' else self.PAN_DRAG_THRESHOLD
                if math.hypot(dx, dy) >= threshold:
                    self._left_dragging_pan = True
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                    self._last_pan_global_pos = current_global
                    # 先補上起點到目前位置的位移，手感更跟手
                    self._pan_by(current_global - self._left_press_global_pos)
                    main_window.update_rect_mask_apply_button_pos()
            else:
                delta = current_global - self._last_pan_global_pos
                self._last_pan_global_pos = current_global
                self._pan_by(delta)
                main_window.update_rect_mask_apply_button_pos()
            event.accept()
            return

        # 3. 游標懸停狀態更新
        img_pt = self._widget_to_image_point(event.position())
        self._hover_img_pos = img_pt

        if main_window.mode == 'one_cut':
            main_window.crop_mouse_pos = img_pt
            self.update()
        elif main_window.mode == 'select_box' and main_window.mode_phase == 1:
            self.update()
        elif main_window.mode == 'rect_mask' and main_window.mode_phase == 1:
            self.update()

        # 邊線／角落懸停偵測與游標／工具列提示更新
        target, handle = self._get_adjustable_hit(event.position())
        if target and handle:
            self.setCursor(HANDLE_CURSORS[handle])
            hovering_yellow = (target == 'crop')
        else:
            self.restore_default_cursor()
            hovering_yellow = False

        if hovering_yellow != self._is_hovering_yellow_edge:
            self._is_hovering_yellow_edge = hovering_yellow
            main_window.set_hovering_yellow_edge(hovering_yellow)

        event.accept()

    def mouseReleaseEvent(self, event):
        main_window = self.main_window
        if event.button() == Qt.MouseButton.LeftButton:
            if self._resizing_handle:
                self._resizing_handle = None
                self._resizing_target = None
                if main_window:
                    main_window.update_rect_mask_apply_button_pos()
                # 還原目前懸停游標
                target, handle = self._get_adjustable_hit(event.position())
                if target and handle:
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

                if not was_pan and main_window and self.original_pixmap and not self.original_pixmap.isNull():
                    # 位移 < 6px：視為原地點擊，執行當前作業模式的點擊動作
                    if main_window.mode != 'normal':
                        click_pt = self._widget_to_image_point(press_local)
                        main_window.handle_tool_left_click(click_pt)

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
            main_window = self.main_window
            if main_window:
                main_window.set_hovering_yellow_edge(False)
        super().leaveEvent(event)

    def moveEvent(self, event):
        super().moveEvent(event)
        main_window = self.main_window
        if main_window:
            main_window.update_rect_mask_apply_button_pos()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        main_window = self.main_window
        if main_window:
            main_window.update_rect_mask_apply_button_pos()


# Custom QScrollArea to wrap the image display
class ImageScrollArea(QScrollArea):
    def __init__(self, display_label, parent=None):
        super().__init__(parent)
        self.display_label = display_label
        self.setWidget(self.display_label)
        self.setWidgetResizable(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet("QScrollArea { background-color: transparent; border: none; }")

        self.horizontalScrollBar().valueChanged.connect(self._on_scroll_changed)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)

    def _on_scroll_changed(self):
        main_window = self.display_label.main_window
        if main_window:
            main_window.update_rect_mask_apply_button_pos()

    def wheelEvent(self, event):
        self.display_label.wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.display_label.update_image()
        main_window = self.display_label.main_window
        if main_window:
            main_window.update_rect_mask_apply_button_pos()
