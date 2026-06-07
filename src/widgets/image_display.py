import math
import weakref
from PyQt6.QtWidgets import QLabel, QScrollArea, QSizePolicy
from PyQt6.QtGui import QPixmap, QPen, QColor, QPainter, QPolygonF
from PyQt6.QtCore import Qt, QSize, QRectF, QPointF

from src.utils import get_line_abc, get_line_intersections


# Custom widget to hold and resize the main image dynamically
class ImageDisplayLabel(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(100, 100)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.original_pixmap = None
        self.zoom_progress = 0.0
        self.setText("請點擊「來源...」以載入影像")
        self.setStyleSheet("font-size: 16px; color: #64748b; font-weight: bold;")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.drag_start_pos = None
        # 修正 Memory Leak（問題二）：使用 weakref 儲存 main_window 參考，
        # 避免 ImageDisplayLabel ↔ MainWindow 形成強循環參考（Strong Reference Cycle）。
        # 強循環參考會導致兩個物件都無法被 Python 引用計數 GC 即時回收，
        # 需等 cyclic GC 介入，期間所有大型 QPixmap buffer 全部被鎖住。
        self._main_window_ref = None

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

        # 這裡的設計是為了將一般模式下的選取區域與方塊遮罩模式下的選取區域解耦。
        # 兩者共用設定頂點的操作按鈕，但是內部使用不同的變數來儲存狀態。
        # 一般模式選取框：使用 crop_topleft 和 crop_bottomright 儲存。
        # 方塊遮罩模式：使用 rect_mask_topleft 和 rect_mask_bottomright 儲存。
        self.crop_topleft = None
        self.crop_bottomright = None
        self.rect_mask_topleft = None
        self.rect_mask_bottomright = None

        self.setContentsMargins(8, 8, 8, 8)
        self.setMouseTracking(True)

    def set_pixmap(self, pixmap):
        # 修正 Memory Leak（問題一）：明確釋放舊的 QPixmap，不依賴 Python GC 延遲回收。
        # 高頻切換影像時，若直接覆蓋 original_pixmap，舊的大型 QPixmap buffer 在循環參考情境下
        # 可能需等 cyclic GC 才能釋放，造成多份高解析度 buffer 同時存活於記憶體中。
        if self.original_pixmap is not None:
            _old = self.original_pixmap
            self.original_pixmap = None
            del _old  # 強制觸發 C++ 端 pixel buffer 釋放
        self.original_pixmap = pixmap
        # 切換影像時，清除所有選取狀態與方塊遮罩選取狀態
        self.crop_topleft = None
        self.crop_bottomright = None
        self.rect_mask_topleft = None
        self.rect_mask_bottomright = None
        main_window = getattr(self, 'main_window', None)
        if main_window:
            main_window.update_crop_export_button_visibility()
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
                    if R_min < 1.0:
                        self.zoom_progress = 0.0  # Default to fit size (minimum)
                    else:
                        self.zoom_progress = 1.0  # Default to fit size (maximum)
                else:
                    self.zoom_progress = 0.0
            else:
                self.zoom_progress = 0.0
        else:
            self.zoom_progress = 0.0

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

                # Expand fixed size by 16px (contents margin 8px on all sides)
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

    def paintEvent(self, event):
        # Call the base paint event first to draw the image
        super().paintEvent(event)

        # If no image or markers, do nothing
        if not self.original_pixmap or self.original_pixmap.isNull():
            return

        scale = (self.width() - 16) / self.original_pixmap.width()

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 設定視口裁剪，只在圖片範圍內繪製遮罩與標記
        img_w = self.original_pixmap.width() * scale
        img_h = self.original_pixmap.height() * scale
        painter.setClipRect(QRectF(8, 8, img_w, img_h))

        # 1. 繪製已套用的遮罩 (不透明白 alpha = 255)
        main_window = getattr(self, 'main_window', None)
        if main_window and hasattr(main_window, 'applied_masks'):
            for mask in main_window.applied_masks:
                self.draw_mask_polygon(painter, mask, alpha=255, scale=scale, margin_offset=8)

        def draw_marker(cx, cy):
            # Black outline cross (width 4px)
            pen_black = QPen(QColor("black"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen_black)
            painter.drawLine(cx - 10, cy, cx + 10, cy)
            painter.drawLine(cx, cy - 10, cx, cy + 10)

            # Yellow cross (width 2px)
            pen_yellow = QPen(QColor("yellow"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen_yellow)
            painter.drawLine(cx - 10, cy, cx + 10, cy)
            painter.drawLine(cx, cy - 10, cx, cy + 10)

        # 2. 繪製裁切/遮罩模式的即時指示線與預覽遮罩
        if main_window and main_window.crop_mode_active:
            # 繪製 Phase 2 預覽遮罩 (70% alpha)
            if main_window.crop_phase == 2 and main_window.crop_p1 and main_window.crop_p2 and main_window.crop_mouse_pos:
                A, B, C = get_line_abc(main_window.crop_p1, main_window.crop_p2)
                xm, ym = main_window.crop_mouse_pos.x(), main_window.crop_mouse_pos.y()
                S = 1.0 if (A * xm + B * ym + C) >= 0 else -1.0
                preview_mask = {'line': (A, B, C), 'side': S}
                self.draw_mask_polygon(painter, preview_mask, alpha=178, scale=scale, margin_offset=8)

            # 繪製紅色指示線 (虛線/實線)
            if main_window.crop_p1:
                p1 = main_window.crop_p1
                p2 = main_window.crop_mouse_pos if main_window.crop_phase == 1 else main_window.crop_p2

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
                        length = math.sqrt(dx*dx + dy*dy)
                        if length > 0:
                            ux = dx / length
                            uy = dy / length
                        else:
                            ux, uy = 1.0, 0.0
                        pt1 = QPointF(p1.x() - 100000 * ux, p1.y() - 100000 * uy)
                        pt2 = QPointF(p1.x() + 100000 * ux, p1.y() + 100000 * uy)

                    s_pt1 = QPointF(8 + pt1.x() * scale, 8 + pt1.y() * scale)
                    s_pt2 = QPointF(8 + pt2.x() * scale, 8 + pt2.y() * scale)

                    painter.save()
                    pen = QPen(QColor("red"), 3)
                    if main_window.crop_phase == 1:
                        pen.setStyle(Qt.PenStyle.DashLine)
                    else:
                        pen.setStyle(Qt.PenStyle.SolidLine)
                    painter.setPen(pen)
                    painter.drawLine(s_pt1, s_pt2)
                    painter.restore()

            # 繪製黃色十字起點
            if main_window.crop_p1:
                cx = int(round(8 + main_window.crop_p1.x() * scale))
                cy = int(round(8 + main_window.crop_p1.y() * scale))
                draw_marker(cx, cy)

        # 3. 繪製方塊遮罩預覽 (僅在方塊遮罩模式啟用，且 `rect_mask_topleft` 與 `rect_mask_bottomright` 皆不為 None 時繪製半透明白色遮罩)
        if main_window and getattr(main_window, 'rect_mask_mode_active', False):
            if self.rect_mask_topleft is not None and self.rect_mask_bottomright is not None:
                rx1, ry1 = self.rect_mask_topleft.x(), self.rect_mask_topleft.y()
                rx2, ry2 = self.rect_mask_bottomright.x(), self.rect_mask_bottomright.y()

                r_left = min(rx1, rx2)
                r_right = max(rx1, rx2)
                r_top = min(ry1, ry2)
                r_bottom = max(ry1, ry2)

                rw_left = 8 + r_left * scale
                rw_right = 8 + r_right * scale
                rw_top = 8 + r_top * scale
                rw_bottom = 8 + r_bottom * scale

                rect_mask = QRectF(rw_left, rw_top, rw_right - rw_left, rw_bottom - rw_top)
                painter.save()
                painter.setBrush(QColor(255, 255, 255, 178))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRect(rect_mask)
                painter.restore()
            else:
                if self.rect_mask_topleft is not None:
                    tx = int(round(8 + self.rect_mask_topleft.x() * scale))
                    ty = int(round(8 + self.rect_mask_topleft.y() * scale))
                    draw_marker(tx, ty)

                if self.rect_mask_bottomright is not None:
                    bx = int(round(8 + self.rect_mask_bottomright.x() * scale))
                    by = int(round(8 + self.rect_mask_bottomright.y() * scale))
                    draw_marker(bx, by)

        # 4. 繪製預設的一般選取框或標記 (無論是否處於遮罩模式皆顯示，且保持在最上層)
        # 此處繪製於方塊遮罩預覽之後，以落實「在方塊遮罩模式下，一般選取區必須正常顯示，而且在最上層」之需求。
        if self.crop_topleft is not None and self.crop_bottomright is not None:
            x1, y1 = self.crop_topleft.x(), self.crop_topleft.y()
            x2, y2 = self.crop_bottomright.x(), self.crop_bottomright.y()

            left = min(x1, x2)
            right = max(x1, x2)
            top = min(y1, y2)
            bottom = max(y1, y2)

            w_left = 8 + left * scale
            w_right = 8 + right * scale
            w_top = 8 + top * scale
            w_bottom = 8 + bottom * scale

            # Draw black outline box (width 5px)
            pen_black_box = QPen(QColor("black"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
            painter.save()
            painter.setPen(pen_black_box)
            rect_black = QRectF(w_left - 6, w_top - 6, w_right - w_left + 12, w_bottom - w_top + 12)
            painter.drawRect(rect_black)
            painter.restore()

            # Draw yellow box (width 3px)
            pen_yellow_box = QPen(QColor("yellow"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
            painter.save()
            painter.setPen(pen_yellow_box)
            rect_yellow = QRectF(w_left - 2, w_top - 2, w_right - w_left + 4, w_bottom - w_top + 4)
            painter.drawRect(rect_yellow)
            painter.restore()
        else:
            if self.crop_topleft is not None:
                tx = int(round(8 + self.crop_topleft.x() * scale))
                ty = int(round(8 + self.crop_topleft.y() * scale))
                draw_marker(tx, ty)

            if self.crop_bottomright is not None:
                bx = int(round(8 + self.crop_bottomright.x() * scale))
                by = int(round(8 + self.crop_bottomright.y() * scale))
                draw_marker(bx, by)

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

        length = math.sqrt(A*A + B*B)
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
            # 1. 取得 QScrollArea 視口與滾動條資訊
            viewport = self.parent()
            scroll_area = None
            if viewport:
                parent_area = viewport.parent()
                if isinstance(parent_area, QScrollArea):
                    scroll_area = parent_area

            # 2. 若存在滾動區域，計算縮放前的滑鼠相對座標
            if scroll_area:
                from PyQt6.QtGui import QCursor
                global_pos = QCursor.pos()
                pos_in_viewport = scroll_area.viewport().mapFromGlobal(global_pos)
                x_viewport = pos_in_viewport.x()
                y_viewport = pos_in_viewport.y()

                # 精確地將視口相對座標轉換為 Widget 本地座標。
                # mapFromGlobal 能自動完美處理置中對齊（圖片小於視區）或滾動對齊（圖片大於視區）時的複合偏移量。
                pos_global = scroll_area.viewport().mapToGlobal(pos_in_viewport)
                pos_in_widget = self.mapFromGlobal(pos_global)
                x_widget_before = pos_in_widget.x()
                y_widget_before = pos_in_widget.y()

                w_before = self.width()
                h_before = self.height()

            # 3. 執行縮放 progress 計算與圖片重繪
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoom_progress = min(1.0, self.zoom_progress + 0.05)  # 5% 步長
            elif delta < 0:
                self.zoom_progress = max(0.0, self.zoom_progress - 0.05)
            self.update_image()

            # 4. 根據縮放後的比例調整滾動條數值，在滿足顯示原則的前提下儘量對齊滑鼠游標
            if scroll_area and w_before > 0 and h_before > 0:
                w_after = self.width()
                h_after = self.height()

                # 按比例縮放滑鼠在 Widget 上對應的特徵點座標
                x_widget_after = x_widget_before * (w_after / w_before)
                y_widget_after = y_widget_before * (h_after / h_before)

                h_bar = scroll_area.horizontalScrollBar()
                v_bar = scroll_area.verticalScrollBar()

                # 計算新的滾動條數值以對齊視口滑鼠位置
                new_h_val = int(round(x_widget_after - x_viewport))
                new_v_val = int(round(y_widget_after - y_viewport))

                # 寫入滾動條數值。
                # Qt 的 QScrollBar 會自動將數值限制在合法範圍 [0, maximum()] 之間：
                # - 當大於影像區時，最大值能有效防止右緣/下緣內縮，0 能防止左緣/上緣內縮 (原則 1)
                # - 當小於影像區時，maximum() 為 0，寫入後強制為 0，且 QScrollArea 會依據 Alignment 置中 (原則 2)
                h_bar.setValue(new_h_val)
                v_bar.setValue(new_v_val)

            event.accept()
        else:
            super().wheelEvent(event)

    def mousePressEvent(self, event):
        main_window = getattr(self, 'main_window', None)
        if main_window and getattr(main_window, 'rect_mask_mode_active', False):
            if event.button() == Qt.MouseButton.RightButton:
                main_window.exit_rect_mask_mode(abandon=True)
                event.accept()
                return

        if main_window and main_window.crop_mode_active:
            if event.button() == Qt.MouseButton.RightButton:
                main_window.handle_crop_mode_back_or_cancel()
                event.accept()
                return
            if event.button() == Qt.MouseButton.LeftButton:
                if self.original_pixmap and not self.original_pixmap.isNull():
                    click_pos = event.position()
                    scale = (self.width() - 16) / self.original_pixmap.width()
                    img_x = click_pos.x() - 8
                    img_y = click_pos.y() - 8

                    orig_x = int(round(img_x / scale))
                    orig_y = int(round(img_y / scale))
                    orig_x = max(0, min(orig_x, self.original_pixmap.width() - 1))
                    orig_y = max(0, min(orig_y, self.original_pixmap.height() - 1))
                    from PyQt6.QtCore import QPoint
                    click_point = QPoint(orig_x, orig_y)

                    if main_window.crop_phase == 0:
                        main_window.crop_p1 = click_point
                        main_window.crop_phase = 1
                        main_window.crop_mouse_pos = click_point
                        self.update()
                    elif main_window.crop_phase == 1:
                        main_window.crop_p2 = click_point
                        main_window.crop_phase = 2
                        main_window.crop_mouse_pos = click_point
                        self.update()
                    elif main_window.crop_phase == 2:
                        main_window.show_crop_confirmation_dialog()
                event.accept()
                return

        if event.button() == Qt.MouseButton.LeftButton:
            if main_window and getattr(main_window, 'active_mode', 0) in (1, 2):
                # Coordinate selection mode
                if self.original_pixmap and not self.original_pixmap.isNull():
                    click_pos = event.position()
                    scale = (self.width() - 16) / self.original_pixmap.width()

                    # Offset click pos by margin 8px
                    img_x = click_pos.x() - 8
                    img_y = click_pos.y() - 8

                    orig_x = int(round(img_x / scale))
                    orig_y = int(round(img_y / scale))

                    # Clip to original image boundaries
                    orig_x = max(0, min(orig_x, self.original_pixmap.width() - 1))
                    orig_y = max(0, min(orig_y, self.original_pixmap.height() - 1))

                    from PyQt6.QtCore import QPoint
                    click_point = QPoint(orig_x, orig_y)

                    # 一般模式與方塊遮罩模式共用設定按鈕 (active_mode 1 與 2)，但更新不同的變數以實作獨立選取。
                    if getattr(main_window, 'rect_mask_mode_active', False):
                        if main_window.active_mode == 1:
                            self.rect_mask_topleft = click_point
                            if self.rect_mask_bottomright is None:
                                main_window.set_active_mode(2)
                        else:
                            self.rect_mask_bottomright = click_point
                            if self.rect_mask_topleft is None:
                                main_window.set_active_mode(1)
                    else:
                        if main_window.active_mode == 1:
                            self.crop_topleft = click_point
                            if self.crop_bottomright is None:
                                main_window.set_active_mode(2)
                        else:
                            self.crop_bottomright = click_point
                            if self.crop_topleft is None:
                                main_window.set_active_mode(1)

                    self.update()
                    main_window.update_crop_export_button_visibility()
                event.accept()
            else:
                # Hand/Pan mode
                self.drag_start_pos = event.globalPosition().toPoint()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        main_window = getattr(self, 'main_window', None)
        if main_window and main_window.crop_mode_active:
            if self.original_pixmap and not self.original_pixmap.isNull():
                click_pos = event.position()
                scale = (self.width() - 16) / self.original_pixmap.width()
                img_x = click_pos.x() - 8
                img_y = click_pos.y() - 8

                orig_x = int(round(img_x / scale))
                orig_y = int(round(img_y / scale))
                orig_x = max(0, min(orig_x, self.original_pixmap.width() - 1))
                orig_y = max(0, min(orig_y, self.original_pixmap.height() - 1))
                from PyQt6.QtCore import QPoint
                main_window.crop_mouse_pos = QPoint(orig_x, orig_y)
                self.update()
            event.accept()
            return

        if main_window and getattr(main_window, 'active_mode', 0) in (1, 2):
            event.accept()
        else:
            if self.drag_start_pos is not None:
                current_pos = event.globalPosition().toPoint()
                delta = current_pos - self.drag_start_pos
                self.drag_start_pos = current_pos

                viewport = self.parent()
                if viewport:
                    scroll_area = viewport.parent()
                    if isinstance(scroll_area, QScrollArea):
                        h_bar = scroll_area.horizontalScrollBar()
                        v_bar = scroll_area.verticalScrollBar()
                        h_bar.setValue(h_bar.value() - delta.x())
                        v_bar.setValue(v_bar.value() - delta.y())
                event.accept()
            else:
                super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        main_window = getattr(self, 'main_window', None)
        if main_window and main_window.crop_mode_active:
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            if main_window and getattr(main_window, 'active_mode', 0) in (1, 2):
                event.accept()
            else:
                self.drag_start_pos = None
                self.setCursor(Qt.CursorShape.OpenHandCursor)
                event.accept()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        main_window = getattr(self, 'main_window', None)
        if main_window and main_window.crop_mode_active:
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton:
            # 雙擊左鍵時，根據目前所處的模式清除對應的選取框變數，以免干擾到另一個獨立功能的選取區。
            if main_window and getattr(main_window, 'rect_mask_mode_active', False):
                self.rect_mask_topleft = None
                self.rect_mask_bottomright = None
            else:
                self.crop_topleft = None
                self.crop_bottomright = None
            self.update()
            if main_window:
                main_window.update_crop_export_button_visibility()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


# Custom QScrollArea to wrapper the image display
class ImageScrollArea(QScrollArea):
    def __init__(self, display_label, parent=None):
        super().__init__(parent)
        self.display_label = display_label
        self.setWidget(self.display_label)
        self.setWidgetResizable(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet("background-color: transparent; border: none;")

    def wheelEvent(self, event):
        # Redirect all scroll events to display label zoom handler
        self.display_label.wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Update image scale bounding limits when scroll area viewport resizes
        self.display_label.update_image()
