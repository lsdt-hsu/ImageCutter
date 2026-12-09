import math
from PyQt6.QtWidgets import QLabel, QScrollArea, QPushButton
from PyQt6.QtGui import QBrush, QImage, QPixmap, QPen, QColor, QPainter, QCursor, QPolygonF
from PyQt6.QtCore import Qt, QSize, QRectF, QPointF, QPoint, pyqtSignal

from src.constants import (
    CHECKERBOARD_TILE_SIZE,
    CHECKERBOARD_COLOR_LIGHT,
    CHECKERBOARD_COLOR_DARK,
)
from src.utils import get_line_abc, get_line_intersections
from src.mask_renderer import draw_mask_polygon
from src.editor_state import EditorState, ToolMode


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
    VERTEX_HIT_TOLERANCE = 9.0 # 多邊形頂點抓取與起點吸附感應半徑（螢幕像素）

    # 單向事件訊號（解除對 MainWindow 的反向參考）
    hovering_yellow_edge_changed = pyqtSignal(bool)
    pixmap_changed = pyqtSignal()
    overlay_layout_changed = pyqtSignal()
    tool_left_clicked = pyqtSignal(QPoint)
    polygon_close_requested = pyqtSignal()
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
        self.setText("請點擊「來源...」以載入影像")
        self.setStyleSheet("font-size: 16px; color: #64748b; font-weight: bold;")
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        # 與 MainWindow 共用的集中編輯狀態
        self.state = editor_state if editor_state is not None else EditorState()

        # 滑鼠互動狀態
        self._hover_img_pos = None
        self._left_press_global_pos = None
        self._left_press_local_pos = None
        self._last_pan_global_pos = None
        self._left_dragging_pan = False
        self._resizing_handle = None
        self._resizing_target = None  # 'crop' or 'rect_mask'
        self._dragging_polygon_vertex_idx = None
        self._hovered_polygon_vertex_idx = None
        self._hovering_polygon_start = False
        self._is_hovering_yellow_edge = False

        self.setContentsMargins(8, 8, 8, 8)
        self.setMouseTracking(True)

    def set_pixmap(self, pixmap):
        if self.original_pixmap is not None:
            _old = self.original_pixmap
            self.original_pixmap = None
            del _old  # 強制觸發 C++ 端 pixel buffer 釋放
        self._scaled_pixmap = None
        self._composited_cache = None
        self._composited_cache_key = None
        self.original_pixmap = pixmap

        # 切換影像時，清除所有選取與互動狀態
        self.state.clear_crop_selection()
        self.state.clear_rect_mask_draft()
        self.state.clear_polygon_draft()
        self._hover_img_pos = None
        self._reset_pointer_state()

        self.hovering_yellow_edge_changed.emit(False)
        self.pixmap_changed.emit()
        self.overlay_layout_changed.emit()

        if pixmap is None or pixmap.isNull():
            self.setText("請點擊「來源...」以載入影像")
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
        self._resizing_handle = None
        self._resizing_target = None
        self._dragging_polygon_vertex_idx = None
        self._hovered_polygon_vertex_idx = None
        self._hovering_polygon_start = False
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

    def _image_to_widget_point(self, pt: QPoint) -> QPointF:
        scale = self.get_current_scale()
        return QPointF(8.0 + pt.x() * scale, 8.0 + pt.y() * scale)

    def _hit_test_polygon_vertex(self, pos: QPointF) -> int | None:
        """檢測滑鼠是否落在多邊形任一頂點上，回傳最近頂點索引或 None。"""
        if not self.state.polygon_points or not self.original_pixmap or self.original_pixmap.isNull():
            return None
        best_idx = None
        best_dist = self.VERTEX_HIT_TOLERANCE
        for idx, pt in enumerate(self.state.polygon_points):
            wp = self._image_to_widget_point(pt)
            dist = math.hypot(pos.x() - wp.x(), pos.y() - wp.y())
            if dist <= best_dist:
                best_dist = dist
                best_idx = idx
        return best_idx

    def _is_near_polygon_start(self, pos: QPointF) -> bool:
        """Phase 0 描點數 >= 3 時，判斷滑鼠是否靠近起點（用於吸附閉合）。"""
        if len(self.state.polygon_points) < 3 or not self.original_pixmap or self.original_pixmap.isNull():
            return False
        wp0 = self._image_to_widget_point(self.state.polygon_points[0])
        return math.hypot(pos.x() - wp0.x(), pos.y() - wp0.y()) <= self.VERTEX_HIT_TOLERANCE + 1.0

    @staticmethod
    def _point_to_segment_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
        dx = x2 - x1
        dy = y2 - y1
        seg_len_sq = dx * dx + dy * dy
        if seg_len_sq == 0.0:
            return math.hypot(px - x1, py - y1)
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / seg_len_sq))
        proj_x = x1 + t * dx
        proj_y = y1 + t * dy
        return math.hypot(px - proj_x, py - proj_y)

    def _hit_test_polygon_edge(self, pos: QPointF) -> bool:
        """檢測滑鼠是否落在閉合多邊形的任一邊線上（感應寬度 ±EDGE_HIT_TOLERANCE）。"""
        pts = self.state.polygon_points
        n = len(pts)
        if n < 3 or not self.original_pixmap or self.original_pixmap.isNull():
            return False
        w_pts = [self._image_to_widget_point(p) for p in pts]
        px, py = pos.x(), pos.y()
        for i in range(n):
            p1 = w_pts[i]
            p2 = w_pts[(i + 1) % n]
            if self._point_to_segment_dist(px, py, p1.x(), p1.y(), p2.x(), p2.y()) <= self.EDGE_HIT_TOLERANCE:
                return True
        return False

    def _is_point_in_polygon(self, pos: QPointF) -> bool:
        """檢測滑鼠位置是否位於閉合多邊形內部。"""
        if len(self.state.polygon_points) < 3:
            return False
        poly = QPolygonF([self._image_to_widget_point(p) for p in self.state.polygon_points])
        return poly.containsPoint(pos, Qt.FillRule.OddEvenFill)

    def _update_polygon_invert_from_pos(self, pos: QPointF) -> bool:
        """
        Phase 1 依游標位置自動切換切框內／切框外；若游標位於頂點或邊線上則保持當前狀態不切換。
        回傳狀態是否有變更。
        """
        if not self.state.is_polygon_adjusting:
            return False
        if self._hit_test_polygon_vertex(pos) is not None or self._hit_test_polygon_edge(pos):
            return False
        new_invert = not self._is_point_in_polygon(pos)
        if new_invert != self.state.polygon_invert:
            self.state.polygon_invert = new_invert
            return True
        return False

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
        if not self.original_pixmap or self.original_pixmap.isNull():
            return None, None

        if self.state.is_normal:
            if self.state.has_crop_selection:
                handle = self._hit_test_box(pos, self.state.crop_topleft, self.state.crop_bottomright)
                if handle:
                    return 'crop', handle
        elif self.state.is_rect_mask_adjusting:
            handle = self._hit_test_box(pos, self.state.rect_mask_topleft, self.state.rect_mask_bottomright)
            if handle:
                return 'rect_mask', handle

        return None, None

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
        if self.state.is_normal or (self.state.mode == ToolMode.RECT_MASK and self.state.phase == 2):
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
        base_pm = self._scaled_pixmap
        mask_sig = tuple(
            (
                m.get('rect'),
                m.get('line'),
                m.get('side'),
                m.get('polygon'),
                m.get('invert'),
                m.get('transparent'),
                m.get('color'),
            )
            for m in self.state.applied_masks
        )
        cache_key = (id(base_pm), base_pm.width(), base_pm.height(), mask_sig)

        if self._composited_cache is not None and self._composited_cache_key == cache_key:
            return self._composited_cache

        img = QImage(base_pm.size(), QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.drawPixmap(0, 0, base_pm)
        for mask in self.state.applied_masks:
            draw_mask_polygon(p, mask, alpha=255, scale=scale, margin_offset=0.0)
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

        # 1. 準備已套用遮罩的離屏圖層（若當前草稿為透明遮罩，於離屏圖層上做半透明擦除預覽）
        base_img = self._get_composited_image(scale)
        preview_mask = None
        preview_alpha = 178
        if self.state.mode == ToolMode.ONE_CUT:
            if (
                self.state.phase == 2
                and self.state.one_cut_p1
                and self.state.one_cut_p2
                and self.state.one_cut_mouse_pos
            ):
                A, B, C = get_line_abc(self.state.one_cut_p1, self.state.one_cut_p2)
                xm, ym = self.state.one_cut_mouse_pos.x(), self.state.one_cut_mouse_pos.y()
                S = 1.0 if (A * xm + B * ym + C) >= 0 else -1.0
                preview_mask = {'line': (A, B, C), 'side': S}
                preview_alpha = 178
        elif self.state.mode == ToolMode.RECT_MASK:
            if self.state.has_rect_mask_draft:
                tl, br = self.state.rect_mask_topleft, self.state.rect_mask_bottomright
                left, top = min(tl.x(), br.x()), min(tl.y(), br.y())
                w, h = abs(br.x() - tl.x()), abs(br.y() - tl.y())
                preview_mask = {'rect': (left, top, w, h)}
                preview_alpha = 178
            elif self.state.rect_mask_topleft is not None and self._hover_img_pos is not None:
                tl, br = self.state.rect_mask_topleft, self._hover_img_pos
                left, top = min(tl.x(), br.x()), min(tl.y(), br.y())
                w, h = abs(br.x() - tl.x()), abs(br.y() - tl.y())
                preview_mask = {'rect': (left, top, w, h)}
                preview_alpha = 110
        elif self.state.is_polygon_adjusting:
            preview_mask = {
                'polygon': tuple((p.x(), p.y()) for p in self.state.polygon_points),
                'invert': self.state.polygon_invert,
            }
            preview_alpha = 178

        if preview_mask is not None and self.state.mask_transparent:
            display_img = base_img.copy()
            p_prev = QPainter(display_img)
            p_prev.setRenderHint(QPainter.RenderHint.Antialiasing)
            draw_mask_polygon(
                p_prev,
                preview_mask,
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
                draw_mask_polygon(
                    painter,
                    preview_mask,
                    alpha=preview_alpha,
                    scale=scale,
                    margin_offset=8.0,
                    color=self.state.mask_color,
                    transparent=False,
                )

        def draw_marker(cx, cy):
            pen_black = QPen(QColor("black"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen_black)
            painter.drawLine(cx - 10, cy, cx + 10, cy)
            painter.drawLine(cx, cy - 10, cx, cy + 10)

            pen_yellow = QPen(QColor("yellow"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen_yellow)
            painter.drawLine(cx - 10, cy, cx + 10, cy)
            painter.drawLine(cx, cy - 10, cx, cy + 10)

        # 2. 一刀切模式即時指示線與起點標記
        if self.state.mode == ToolMode.ONE_CUT:
            if self.state.one_cut_p1:
                p1 = self.state.one_cut_p1
                p2 = self.state.one_cut_mouse_pos if self.state.phase == 1 else self.state.one_cut_p2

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
                    pen.setStyle(Qt.PenStyle.DashLine if self.state.phase == 1 else Qt.PenStyle.SolidLine)
                    painter.setPen(pen)
                    painter.drawLine(s_pt1, s_pt2)
                    painter.restore()

                cx = int(round(8 + self.state.one_cut_p1.x() * scale))
                cy = int(round(8 + self.state.one_cut_p1.y() * scale))
                draw_marker(cx, cy)

        # 3. 方塊遮罩模式邊框與起點標記（深淺雙色虛線邊框確保白底、深底與棋盤格皆可辨識邊界）
        if self.state.mode == ToolMode.RECT_MASK:
            if self.state.has_rect_mask_draft:
                rw_left, rw_top, rw_right, rw_bottom = self.get_rect_widget_coords(
                    self.state.rect_mask_topleft, self.state.rect_mask_bottomright
                )
                rect_mask = QRectF(rw_left, rw_top, rw_right - rw_left, rw_bottom - rw_top)
                painter.save()
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor("#0f172a"), 4, Qt.PenStyle.DashLine))
                painter.drawRect(rect_mask)
                painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.DashLine))
                painter.drawRect(rect_mask)
                painter.restore()
            elif self.state.rect_mask_topleft is not None:
                if self._hover_img_pos is not None:
                    rw_left, rw_top, rw_right, rw_bottom = self.get_rect_widget_coords(
                        self.state.rect_mask_topleft, self._hover_img_pos
                    )
                    rect_preview = QRectF(rw_left, rw_top, rw_right - rw_left, rw_bottom - rw_top)
                    painter.save()
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(QPen(QColor("#0f172a"), 4, Qt.PenStyle.DashLine))
                    painter.drawRect(rect_preview)
                    painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.DashLine))
                    painter.drawRect(rect_preview)
                    painter.restore()
                tx = int(round(8 + self.state.rect_mask_topleft.x() * scale))
                ty = int(round(8 + self.state.rect_mask_topleft.y() * scale))
                draw_marker(tx, ty)

        # 3.5 多邊形裁切模式輪廓、橡皮筋輔助線與頂點標記
        if self.state.mode == ToolMode.POLYGON_MASK and self.state.polygon_points:
            w_pts = [QPointF(8.0 + p.x() * scale, 8.0 + p.y() * scale) for p in self.state.polygon_points]
            painter.save()
            painter.setBrush(Qt.BrushStyle.NoBrush)

            if self.state.phase == 0:
                # 已標記折線
                if len(w_pts) >= 2:
                    poly_line = QPolygonF(w_pts)
                    painter.setPen(QPen(QColor("#0f172a"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                    painter.drawPolyline(poly_line)
                    painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                    painter.drawPolyline(poly_line)

                # 最後一點至游標的虛線輔助線（靠近起點且 >= 3 點時吸附至起點）
                can_snap_start = self._hovering_polygon_start and len(w_pts) >= 3
                if self._hover_img_pos is not None:
                    target_pt = (
                        w_pts[0]
                        if can_snap_start
                        else QPointF(8.0 + self._hover_img_pos.x() * scale, 8.0 + self._hover_img_pos.y() * scale)
                    )
                    painter.setPen(QPen(QColor("#0f172a"), 3.5, Qt.PenStyle.DashLine))
                    painter.drawLine(w_pts[-1], target_pt)
                    painter.setPen(QPen(QColor("#f59e0b"), 1.8, Qt.PenStyle.DashLine))
                    painter.drawLine(w_pts[-1], target_pt)

                # 繪製頂點圓點
                for idx, wp in enumerate(w_pts):
                    if idx == 0 and can_snap_start:
                        painter.setPen(QPen(QColor("#0f172a"), 2.2))
                        painter.setBrush(QBrush(QColor("#10b981")))
                        painter.drawEllipse(wp, 7.0, 7.0)
                    elif idx == 0:
                        painter.setPen(QPen(QColor("#0f172a"), 2.0))
                        painter.setBrush(QBrush(QColor("#fbbf24")))
                        painter.drawEllipse(wp, 5.2, 5.2)
                    else:
                        painter.setPen(QPen(QColor("#0f172a"), 2.0))
                        painter.setBrush(QBrush(QColor("#f8fafc")))
                        painter.drawEllipse(wp, 4.2, 4.2)
            else:
                # Phase 1：閉合多邊形邊框與可拖曳頂點
                poly_closed = QPolygonF(w_pts)
                painter.setPen(QPen(QColor("#0f172a"), 4, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                painter.drawPolygon(poly_closed)
                painter.setPen(QPen(QColor("#f59e0b"), 2, Qt.PenStyle.DashLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                painter.drawPolygon(poly_closed)

                active_idx = (
                    self._dragging_polygon_vertex_idx
                    if self._dragging_polygon_vertex_idx is not None
                    else self._hovered_polygon_vertex_idx
                )
                for idx, wp in enumerate(w_pts):
                    if idx == active_idx:
                        painter.setPen(QPen(QColor("#0f172a"), 2.2))
                        painter.setBrush(QBrush(QColor("#f59e0b")))
                        painter.drawEllipse(wp, 6.5, 6.5)
                    else:
                        painter.setPen(QPen(QColor("#0f172a"), 2.0))
                        painter.setBrush(QBrush(QColor("#f8fafc")))
                        painter.drawEllipse(wp, 4.8, 4.8)

            painter.restore()

        # 4. 一般選取框（黃框，永遠繪製在最上層）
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
            draw_marker(tx, ty)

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

    def _normalize_box(self, target: str):
        if target == 'crop':
            self.state.normalize_crop_box()
        elif target == 'rect_mask':
            self.state.normalize_rect_mask_box()

    def mousePressEvent(self, event):
        if not self.original_pixmap or self.original_pixmap.isNull():
            super().mousePressEvent(event)
            return

        if event.button() == Qt.MouseButton.RightButton:
            if self.state.is_normal:
                target, handle = self._get_adjustable_hit(event.position())
                if target == 'crop' and handle:
                    self.remove_selection_requested.emit()
                else:
                    self.radial_menu_requested.emit(event.globalPosition().toPoint())
            else:
                self.back_or_cancel_requested.emit()
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            # 0. 多邊形 Phase 1：優先檢查是否命中可拖曳微調的頂點
            if self.state.is_polygon_adjusting:
                v_idx = self._hit_test_polygon_vertex(event.position())
                if v_idx is not None:
                    self._dragging_polygon_vertex_idx = v_idx
                    self._hovered_polygon_vertex_idx = v_idx
                    self.setCursor(Qt.CursorShape.SizeAllCursor)
                    self.update()
                    event.accept()
                    return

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
            if self.state.is_normal:
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not self.original_pixmap or self.original_pixmap.isNull():
            super().mouseMoveEvent(event)
            return

        # 0. 正在拖曳微調多邊形頂點
        if self._dragging_polygon_vertex_idx is not None:
            if 0 <= self._dragging_polygon_vertex_idx < len(self.state.polygon_points):
                pt = self._widget_to_image_point(event.position())
                self.state.polygon_points[self._dragging_polygon_vertex_idx] = pt
                self.update()
            event.accept()
            return

        # 1. 正在拖曳微調邊線／角落
        if self._resizing_handle and self._resizing_target:
            pt = self._widget_to_image_point(event.position())
            ox, oy = pt.x(), pt.y()

            if self._resizing_target == 'crop':
                tl, br = self.state.crop_topleft, self.state.crop_bottomright
            else:
                tl, br = self.state.rect_mask_topleft, self.state.rect_mask_bottomright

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
                    self.state.crop_topleft = new_tl
                    self.state.crop_bottomright = new_br
                else:
                    self.state.rect_mask_topleft = new_tl
                    self.state.rect_mask_bottomright = new_br
                    self.overlay_layout_changed.emit()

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

        if self.state.mode == ToolMode.ONE_CUT:
            self.state.one_cut_mouse_pos = img_pt
            self.update()
        elif self.state.mode == ToolMode.SELECT_BOX and self.state.phase == 1:
            self.update()
        elif self.state.mode == ToolMode.RECT_MASK and self.state.phase == 1:
            self.update()
        elif self.state.mode == ToolMode.POLYGON_MASK:
            if self.state.phase == 0:
                self._hovering_polygon_start = self._is_near_polygon_start(event.position())
                self._hovered_polygon_vertex_idx = None
                if self._hovering_polygon_start:
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                else:
                    self.restore_default_cursor()
                self.update()
                event.accept()
                return
            elif self.state.is_polygon_adjusting:
                self._hovering_polygon_start = False
                new_hover_idx = self._hit_test_polygon_vertex(event.position())
                invert_changed = self._update_polygon_invert_from_pos(event.position())
                if new_hover_idx is not None:
                    self.setCursor(Qt.CursorShape.SizeAllCursor)
                else:
                    self.restore_default_cursor()
                if new_hover_idx != self._hovered_polygon_vertex_idx or invert_changed:
                    self._hovered_polygon_vertex_idx = new_hover_idx
                    self.update()
                event.accept()
                return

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
            self.hovering_yellow_edge_changed.emit(hovering_yellow)

        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self._dragging_polygon_vertex_idx is not None:
                self._dragging_polygon_vertex_idx = None
                self._hovered_polygon_vertex_idx = self._hit_test_polygon_vertex(event.position())
                if self._hovered_polygon_vertex_idx is not None:
                    self.setCursor(Qt.CursorShape.SizeAllCursor)
                else:
                    self.restore_default_cursor()
                self.update()
                event.accept()
                return

            if self._resizing_handle:
                self._resizing_handle = None
                self._resizing_target = None
                self.overlay_layout_changed.emit()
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

                if not was_pan and self.original_pixmap and not self.original_pixmap.isNull():
                    # 位移 < 6px：視為原地點擊，執行當前作業模式的點擊動作
                    if not self.state.is_normal:
                        if (
                            self.state.mode == ToolMode.POLYGON_MASK
                            and self.state.phase == 0
                            and self._is_near_polygon_start(press_local)
                        ):
                            self._hovering_polygon_start = False
                            self.polygon_close_requested.emit()
                        else:
                            if self.state.is_polygon_adjusting:
                                self._update_polygon_invert_from_pos(press_local)
                            click_pt = self._widget_to_image_point(press_local)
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
        super().leaveEvent(event)

    def moveEvent(self, event):
        super().moveEvent(event)
        self.overlay_layout_changed.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.overlay_layout_changed.emit()


# Custom QScrollArea to wrap the image display
class ImageScrollArea(QScrollArea):
    apply_rect_mask_requested = pyqtSignal()

    def __init__(self, display_label: ImageDisplayLabel, parent=None):
        super().__init__(parent)
        self.display_label = display_label
        self.setWidget(self.display_label)
        self.setWidgetResizable(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet("QScrollArea { background-color: transparent; border: none; }")

        # 方塊遮罩預覽的浮動「✓ 套用」按鈕（掛於 viewport 上，樣式由 assets/style.qss 定義）
        self.btn_apply_rect_mask = QPushButton("✓ 套用", self.viewport())
        self.btn_apply_rect_mask.setObjectName("btn_apply_rect_mask")
        self.btn_apply_rect_mask.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply_rect_mask.clicked.connect(self.apply_rect_mask_requested.emit)
        self.btn_apply_rect_mask.hide()

        self.horizontalScrollBar().valueChanged.connect(self.update_rect_mask_apply_button_pos)
        self.verticalScrollBar().valueChanged.connect(self.update_rect_mask_apply_button_pos)
        self.display_label.overlay_layout_changed.connect(self.update_rect_mask_apply_button_pos)

    def hide_rect_mask_apply_button(self):
        self.btn_apply_rect_mask.hide()

    def update_rect_mask_apply_button_pos(self):
        """更新方塊遮罩預覽的浮動「✓ 套用」按鈕位置（置於遮罩框中心；過小時退至框正下方，隨縮放與捲動動態跟隨）。"""
        state = self.display_label.state
        if (
            not state.is_rect_mask_adjusting
            or not self.display_label.original_pixmap
            or self.display_label.original_pixmap.isNull()
        ):
            self.btn_apply_rect_mask.hide()
            return

        w_left, w_top, w_right, w_bottom = self.display_label.get_rect_widget_coords(
            state.rect_mask_topleft,
            state.rect_mask_bottomright,
        )
        viewport = self.viewport()
        tl_in_vp = self.display_label.mapTo(viewport, QPoint(int(round(w_left)), int(round(w_top))))
        br_in_vp = self.display_label.mapTo(viewport, QPoint(int(round(w_right)), int(round(w_bottom))))

        self.btn_apply_rect_mask.adjustSize()
        btn_w = self.btn_apply_rect_mask.width()
        btn_h = self.btn_apply_rect_mask.height()

        mask_w = br_in_vp.x() - tl_in_vp.x()
        mask_h = br_in_vp.y() - tl_in_vp.y()
        center_x = (tl_in_vp.x() + br_in_vp.x()) / 2.0
        center_y = (tl_in_vp.y() + br_in_vp.y()) / 2.0

        # 一般尺寸置於遮罩框正中心；若框太小會擋住四條可拖曳邊線，改放於框正下方（接近圖片下緣則改放上方）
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
            # 水平方向避免超出圖片左右邊界
            if img_br_vp.x() - img_tl_vp.x() >= btn_w:
                x = max(img_tl_vp.x(), min(x, img_br_vp.x() - btn_w))

        self.btn_apply_rect_mask.move(x, y)
        self.btn_apply_rect_mask.show()
        self.btn_apply_rect_mask.raise_()

    def wheelEvent(self, event):
        self.display_label.wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.display_label.update_image()
        self.update_rect_mask_apply_button_pos()
