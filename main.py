import sys
import os
import shutil
import json
import re
import ctypes
from functools import cmp_to_key
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QScrollArea, QFileDialog, QSplitter,
    QFrame, QMessageBox, QSizePolicy, QButtonGroup, QDialog
)
from PyQt6.QtGui import QPixmap, QImageReader, QKeySequence, QShortcut, QPen, QColor, QPainter, QCursor, QImage, QIcon, QPolygonF
from PyQt6.QtCore import Qt, QSize, pyqtSignal, QThread, QPoint, QRectF, QTimer, QDateTime, QPointF

# --- 自然排序輔助函式 (與 Windows 檔案總管行為相同) ---
_win_sort_available = False
if sys.platform == 'win32':
    try:
        shlwapi = ctypes.windll.shlwapi
        _StrCmpLogicalW = shlwapi.StrCmpLogicalW
        _StrCmpLogicalW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        _StrCmpLogicalW.restype = ctypes.c_int

        def win_cmp(path1, path2):
            return _StrCmpLogicalW(os.path.basename(path1), os.path.basename(path2))

        natural_sort_key_fn = cmp_to_key(win_cmp)
        _win_sort_available = True
    except Exception as e:
        print(f"Windows natural sort (StrCmpLogicalW) not available, falling back to Python: {e}")

if not _win_sort_available:
    def natural_sort_key_fallback(path):
        basename = os.path.basename(path)
        parts = []
        for text in re.split(r'(\d+)', basename):
            if text.isdigit():
                leading_zeros = len(text) - len(text.lstrip('0'))
                parts.append((1, int(text), -leading_zeros))
            else:
                parts.append((0, text.lower()))
        return parts, basename.lower()

    natural_sort_key_fn = natural_sort_key_fallback

import math

def get_line_abc(p1, p2):
    x1, y1 = p1.x(), p1.y()
    x2, y2 = p2.x(), p2.y()
    if x1 == x2 and y1 == y2:
        y2 = y1 + 1
    A = y2 - y1
    B = x1 - x2
    C = x2 * y1 - x1 * y2
    return A, B, C

def get_line_intersections(A, B, C, W, H):
    points = []
    # 1. Top edge: y = 0 -> A x + C = 0 -> x = -C / A
    if A != 0:
        x = -C / A
        if 0 <= x <= W:
            points.append(QPointF(x, 0))
    # 2. Bottom edge: y = H -> A x + B H + C = 0 -> x = -(B H + C) / A
    if A != 0:
        x = -(B * H + C) / A
        if 0 <= x <= W:
            points.append(QPointF(x, H))
    # 3. Left edge: x = 0 -> B y + C = 0 -> y = -C / B
    if B != 0:
        y = -C / B
        if 0 <= y <= H:
            points.append(QPointF(0, y))
    # 4. Right edge: x = W -> A W + B y + C = 0 -> y = -(A W + C) / B
    if B != 0:
        y = -(A * W + C) / B
        if 0 <= y <= H:
            points.append(QPointF(W, y))
            
    unique_points = []
    for p in points:
        duplicate = False
        for up in unique_points:
            if abs(up.x() - p.x()) < 1e-5 and abs(up.y() - p.y()) < 1e-5:
                duplicate = True
                break
        if not duplicate:
            unique_points.append(p)
    return unique_points


class CropConfirmDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("確認")
        self.setFixedSize(320, 130)
        self.result_code = None  # 'ok', 'not_ready', 'abandon'
        
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        label = QLabel("確定裁切？", self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet("font-size: 14px; font-weight: bold; color: #ffffff;")
        layout.addWidget(label)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self.btn_ok = QPushButton("確定", self)
        self.btn_ok.setDefault(True)
        self.btn_ok.setStyleSheet("background-color: #10b981; border: 1px solid #34d399;")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.clicked.connect(self.on_ok_clicked)
        btn_layout.addWidget(self.btn_ok)

        self.btn_not_ready = QPushButton("還沒好", self)
        self.btn_not_ready.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_not_ready.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_not_ready.clicked.connect(self.on_not_ready_clicked)
        btn_layout.addWidget(self.btn_not_ready)

        self.btn_abandon = QPushButton("放棄", self)
        self.btn_abandon.setStyleSheet("background-color: #ef4444; border: 1px solid #f87171;")
        self.btn_abandon.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_abandon.clicked.connect(self.on_abandon_clicked)
        btn_layout.addWidget(self.btn_abandon)

        layout.addLayout(btn_layout)

    def on_ok_clicked(self):
        self.result_code = 'ok'
        self.accept()

    def on_not_ready_clicked(self):
        self.result_code = 'not_ready'
        self.reject()

    def on_abandon_clicked(self):
        self.result_code = 'abandon'
        self.reject()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.result_code = 'not_ready'
            self.reject()
        else:
            super().keyPressEvent(event)

class RectMaskConfirmDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("確認")
        self.setFixedSize(320, 130)
        self.result_code = None  # 'ok', 'not_ready', 'abandon'
        
        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        label = QLabel("確定塗白區域？", self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet("font-size: 14px; font-weight: bold; color: #ffffff;")
        layout.addWidget(label)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self.btn_ok = QPushButton("確定", self)
        self.btn_ok.setDefault(True)
        self.btn_ok.setStyleSheet("background-color: #10b981; border: 1px solid #34d399;")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.clicked.connect(self.on_ok_clicked)
        btn_layout.addWidget(self.btn_ok)

        self.btn_not_ready = QPushButton("還沒好", self)
        self.btn_not_ready.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_not_ready.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_not_ready.clicked.connect(self.on_not_ready_clicked)
        btn_layout.addWidget(self.btn_not_ready)

        self.btn_abandon = QPushButton("放棄", self)
        self.btn_abandon.setStyleSheet("background-color: #ef4444; border: 1px solid #f87171;")
        self.btn_abandon.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_abandon.clicked.connect(self.on_abandon_clicked)
        btn_layout.addWidget(self.btn_abandon)

        layout.addLayout(btn_layout)

    def on_ok_clicked(self):
        self.result_code = 'ok'
        self.accept()

    def on_not_ready_clicked(self):
        self.result_code = 'not_ready'
        self.reject()

    def on_abandon_clicked(self):
        self.result_code = 'abandon'
        self.reject()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.result_code = 'not_ready'
            self.reject()
        else:
            super().keyPressEvent(event)

class SettingsManager:
    SETTINGS_FILE = "settings.json"

    @staticmethod
    def load_settings():
        defaults = {
            "width": 1100,
            "height": 750,
            "x": 100,
            "y": 100,
            "is_maximized": False,
            "splitter_sizes": [770, 330],
            "source_folder": "",
            "export_folder": ""
        }
        if os.path.exists(SettingsManager.SETTINGS_FILE):
            try:
                with open(SettingsManager.SETTINGS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    defaults.update(data)
            except Exception as e:
                print(f"Error loading settings: {e}")
        return defaults

    @staticmethod
    def save_settings(settings):
        try:
            with open(SettingsManager.SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(settings, f, ensure_ascii=False, indent=4)
        except Exception as e:
            print(f"Error saving settings: {e}")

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
        self.crop_topleft = None
        self.crop_bottomright = None
        self.setContentsMargins(8, 8, 8, 8)
        self.setMouseTracking(True)

    def set_pixmap(self, pixmap):
        self.original_pixmap = pixmap
        self.crop_topleft = None
        self.crop_bottomright = None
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
            
        # 3. 繪製預設的選取框或標記 (無論是否處於裁切模式皆顯示，且保持在最上層)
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
            
            # 如果在方塊遮罩模式下，繪製半透明白色遮罩 (alpha = 70%, 178/255)
            if main_window and getattr(main_window, 'rect_mask_mode_active', False):
                rect_mask = QRectF(w_left, w_top, w_right - w_left, w_bottom - w_top)
                painter.save()
                painter.setBrush(QColor(255, 255, 255, 178))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRect(rect_mask)
                painter.restore()
            else:
                # Draw black outline box (width 5px)
                pen_black_box = QPen(QColor("black"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
                painter.setPen(pen_black_box)
                rect_black = QRectF(w_left - 6, w_top - 6, w_right - w_left + 12, w_bottom - w_top + 12)
                painter.drawRect(rect_black)
                
                # Draw yellow box (width 3px)
                pen_yellow_box = QPen(QColor("yellow"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin)
                painter.setPen(pen_yellow_box)
                rect_yellow = QRectF(w_left - 2, w_top - 2, w_right - w_left + 4, w_bottom - w_top + 4)
                painter.drawRect(rect_yellow)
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
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoom_progress = min(1.0, self.zoom_progress + 0.05)  # 5% steps for smooth zooming
            elif delta < 0:
                self.zoom_progress = max(0.0, self.zoom_progress - 0.05)
            self.update_image()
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
                    
                    click_point = QPoint(orig_x, orig_y)
                    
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


# Custom widget to hold and resize the thumbnail image dynamically inside the card
class ThumbnailLabel(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.original_pixmap = None

    def set_pixmap(self, pixmap):
        self.original_pixmap = pixmap
        self.update_image()

    def update_image(self):
        if self.original_pixmap and not self.original_pixmap.isNull():
            scaled = self.original_pixmap.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation
            )
            super().setPixmap(scaled)
        else:
            super().setPixmap(QPixmap())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_image()


# Custom widget representing each card/thumbnail in the list
class ThumbnailCard(QFrame):
    clicked = pyqtSignal(str)  # Emits file path on click

    def __init__(self, file_path, thumbnail_pixmap, parent=None):
        super().__init__(parent)
        self.file_path = file_path
        self.setProperty("selected", "false")
        self.setObjectName("ThumbnailCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        # Vertical layout for square container
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(0)

        # Image thumbnail preview (dynamic resizing)
        self.img_label = ThumbnailLabel()
        self.img_label.setStyleSheet("border-radius: 4px; background-color: #0b0f19;")
        self.img_label.set_pixmap(thumbnail_pixmap)
        layout.addWidget(self.img_label)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.file_path)

    def set_selected(self, selected):
        self.setProperty("selected", "true" if selected else "false")
        self.style().polish(self)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w = self.width()
        if w > 0 and self.height() != w:
            self.setFixedHeight(w)


# Background thread worker for loading folder images and generating thumbnails
class ThumbnailLoader(QThread):
    thumbnail_loaded = pyqtSignal(str, QPixmap)
    finished_loading = pyqtSignal()

    def __init__(self, folder_path):
        super().__init__()
        self.folder_path = folder_path
        self.is_running = True

    def run(self):
        valid_exts = ('.png', '.jpg', '.jpeg', '.bmp', '.webp', '.gif')
        try:
            if not os.path.exists(self.folder_path):
                return

            # Scan and filter images
            files = [
                os.path.join(self.folder_path, f)
                for f in os.listdir(self.folder_path)
                if f.lower().endswith(valid_exts)
            ]
            # Sort naturally
            files.sort(key=natural_sort_key_fn)

            for file_path in files:
                if not self.is_running:
                    break

                if os.path.getsize(file_path) == 0:
                    continue

                # Read image dynamically with scaling
                reader = QImageReader(file_path)
                reader.setAutoTransform(True)
                orig_size = reader.size()
                if orig_size.isValid():
                    # Generate larger thumbnail size to ensure crisp display on up to 360px sidebar
                    thumb_size = orig_size.scaled(320, 320, Qt.AspectRatioMode.KeepAspectRatio)
                    reader.setScaledSize(thumb_size)
                    qimg = reader.read()
                    if not qimg.isNull():
                        pixmap = QPixmap.fromImage(qimg)
                        self.thumbnail_loaded.emit(file_path, pixmap)

                # Small sleep to keep UI highly responsive
                self.msleep(15)
        except Exception as e:
            print(f"Error loading images: {e}")
        self.finished_loading.emit()

    def stop(self):
        self.is_running = False


# Main Window application
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Image Cutter - 影像檢視器")
        self.setMinimumSize(640, 480)

        # Load settings
        self.settings = SettingsManager.load_settings()
        self.resize(self.settings["width"], self.settings["height"])
        self.move(self.settings["x"], self.settings["y"])

        # Track last normal window sizes/position for restoring after maximize
        self.last_width = self.settings["width"]
        self.last_height = self.settings["height"]
        self.last_x = self.settings["x"]
        self.last_y = self.settings["y"]

        # Application state
        self.source_folder = self.settings["source_folder"]
        self.source_images = []
        self.current_source_index = -1
        self.export_folder = self.settings["export_folder"]
        self.selected_file_path = None     # Currently active displayed source image path
        self.selected_sidebar_path = None  # Currently active selected sidebar image path
        self.thumbnail_cards = {}          # Cards in the sidebar (export images)
        self.loader_thread = None
        self.active_mode = 0               # 0: 拖曳平移, 1: 設定左上角, 2: 設定右下角
        
        # 裁切/遮罩相關狀態變數
        self.applied_masks = []
        self.crop_mode_active = False
        self.rect_mask_mode_active = False
        self.crop_phase = 0
        self.crop_p1 = None
        self.crop_p2 = None
        self.crop_mouse_pos = None
        self.last_esc_time = 0

        self.setup_ui()
        self.setup_stylesheet()
        self.setup_shortcuts()

        # Apply maximized status
        if self.settings["is_maximized"]:
            self.showMaximized()

    def setup_ui(self):
        # Base container using a horizontal splitter
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.setCentralWidget(self.main_splitter)

        # ------------------ LEFT IMAGE AREA ------------------
        left_widget = QWidget()
        left_widget.setObjectName("leftArea")
        left_widget.setMinimumWidth(360)  # Requirement: Min width 360
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(0)

        # Left Toolbar
        left_toolbar = QFrame()
        left_toolbar.setObjectName("ToolbarFrame")
        left_toolbar_layout = QHBoxLayout(left_toolbar)
        left_toolbar_layout.setContentsMargins(16, 8, 16, 8)
        left_toolbar_layout.setSpacing(12)

        self.btn_load_folder = QPushButton("📁 來源...")
        self.btn_load_folder.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_load_folder.clicked.connect(self.on_load_folder_clicked)
        left_toolbar_layout.addWidget(self.btn_load_folder)

        self.lbl_folder_path = QLabel("0/0")
        self.lbl_folder_path.setObjectName("FolderPathLabel")
        left_toolbar_layout.addWidget(self.lbl_folder_path)

        # Mode Selection Buttons (手掌, 左上角, 右下角)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)

        self.btn_mode_hand = QPushButton("✋")
        self.btn_mode_hand.setObjectName("btn_mode_hand")
        self.btn_mode_hand.setCheckable(True)
        self.btn_mode_hand.setChecked(True)
        self.btn_mode_hand.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode_hand.setToolTip("拖曳平移模式")

        self.btn_mode_topleft = QPushButton("↖️")
        self.btn_mode_topleft.setObjectName("btn_mode_topleft")
        self.btn_mode_topleft.setCheckable(True)
        self.btn_mode_topleft.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode_topleft.setToolTip("選取左上角")

        self.btn_mode_bottomright = QPushButton("↘️")
        self.btn_mode_bottomright.setObjectName("btn_mode_bottomright")
        self.btn_mode_bottomright.setCheckable(True)
        self.btn_mode_bottomright.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode_bottomright.setToolTip("選取右下角")

        self.mode_group.addButton(self.btn_mode_hand)
        self.mode_group.addButton(self.btn_mode_topleft)
        self.mode_group.addButton(self.btn_mode_bottomright)

        self.btn_mode_hand.clicked.connect(lambda: self.set_active_mode(0))
        self.btn_mode_topleft.clicked.connect(lambda: self.set_active_mode(1))
        self.btn_mode_bottomright.clicked.connect(lambda: self.set_active_mode(2))

        left_toolbar_layout.addWidget(self.btn_mode_hand)
        left_toolbar_layout.addWidget(self.btn_mode_topleft)
        left_toolbar_layout.addWidget(self.btn_mode_bottomright)

        # 裁切按鈕
        self.btn_mask_crop = QPushButton("✂️ 裁切")
        self.btn_mask_crop.setObjectName("btn_mask_crop")
        self.btn_mask_crop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mask_crop.clicked.connect(self.on_mask_crop_clicked)
        left_toolbar_layout.addWidget(self.btn_mask_crop)

        # 方塊遮罩按鈕
        self.btn_rect_mask = QPushButton("⬜ 方塊遮罩")
        self.btn_rect_mask.setObjectName("btn_rect_mask")
        self.btn_rect_mask.setCheckable(True)
        self.btn_rect_mask.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_rect_mask.clicked.connect(self.on_rect_mask_clicked)
        left_toolbar_layout.addWidget(self.btn_rect_mask)

        left_toolbar_layout.addStretch()

        self.btn_crop_export = QPushButton(" 導出")
        self.btn_crop_export.setObjectName("btn_crop_export")
        self.btn_crop_export.setCursor(Qt.CursorShape.PointingHandCursor)
        
        # 設定「導出」按鈕圖示
        script_dir = os.path.dirname(os.path.abspath(__file__))
        icon_path = os.path.join(script_dir, "assets", "export.png")
        self.btn_crop_export.setIcon(QIcon(icon_path))
        self.btn_crop_export.setIconSize(QSize(16, 16))
        
        self.btn_crop_export.clicked.connect(self.on_crop_export_clicked)
        self.btn_crop_export.hide()
        left_toolbar_layout.addWidget(self.btn_crop_export)

        left_layout.addWidget(left_toolbar, 0)

        # Left Image Display Panel
        self.image_display = ImageDisplayLabel()
        self.image_display.setObjectName("ImageDisplay")
        self.image_display.main_window = self

        # Custom scroll area for panning and zooming
        self.image_scroll_area = ImageScrollArea(self.image_display)
        self.image_scroll_area.setObjectName("ImageScrollArea")
        
        # Wrapped in a container for nicer layout padding
        image_container = QWidget()
        image_container.setObjectName("ImageContainer")
        image_container_layout = QVBoxLayout(image_container)
        image_container_layout.setContentsMargins(24, 24, 24, 24)
        image_container_layout.addWidget(self.image_scroll_area)
        
        left_layout.addWidget(image_container, 1)

        # ------------------ RIGHT SIDEBAR AREA ------------------
        right_widget = QWidget()
        right_widget.setObjectName("sidebarArea")
        right_widget.setMinimumWidth(240)  # Requirement: Min width 240
        right_widget.setMaximumWidth(360)  # Requirement: Max width 360
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        # Right Toolbar
        right_toolbar = QFrame()
        right_toolbar.setObjectName("ToolbarFrame")
        right_toolbar_layout = QHBoxLayout(right_toolbar)
        right_toolbar_layout.setContentsMargins(16, 8, 16, 8)
        right_toolbar_layout.setSpacing(12)

        self.btn_export = QPushButton("📤 輸出...")
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export.clicked.connect(self.on_export_clicked)
        right_toolbar_layout.addWidget(self.btn_export)

        self.lbl_image_count = QLabel("0/0")
        self.lbl_image_count.setObjectName("ImageCountLabel")
        right_toolbar_layout.addWidget(self.lbl_image_count)
        right_toolbar_layout.addStretch()

        right_layout.addWidget(right_toolbar, 0)

        # Right Scrollable list for thumbnails
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self.scroll_widget = QWidget()
        self.scroll_widget.setObjectName("ScrollContent")
        self.scroll_layout = QVBoxLayout(self.scroll_widget)
        self.scroll_layout.setContentsMargins(8, 8, 8, 8)
        self.scroll_layout.setSpacing(6)
        self.scroll_layout.addStretch(1)  # Keeps all thumbnails packed at the top

        self.scroll_area.setWidget(self.scroll_widget)
        right_layout.addWidget(self.scroll_area, 1)

        # Add left and right components to splitter
        self.main_splitter.addWidget(left_widget)
        self.main_splitter.addWidget(right_widget)
        self.main_splitter.setCollapsible(0, False)  # Left panel cannot be collapsed to 0
        self.main_splitter.setCollapsible(1, False)  # Right panel cannot be collapsed to 0

        # Set splitter sizes from settings
        self.main_splitter.setSizes(self.settings["splitter_sizes"])

    def setup_stylesheet(self):
        self.setStyleSheet("""
            /* Universal Style Settings */
            * {
                font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, "Microsoft JhengHei", sans-serif;
                color: #e2e8f0;
            }

            QMainWindow {
                background-color: #0b0f19;
            }

            /* Splitter Style */
            QSplitter::handle {
                background-color: #1e293b;
                width: 3px;
            }
            QSplitter::handle:hover {
                background-color: #6366f1;
            }

            /* Base Areas */
            #leftArea {
                background-color: #0b0f19;
            }
            #sidebarArea {
                background-color: #0f172a;
                border-left: 1px solid #1e293b;
            }
            #ImageContainer {
                background-color: #05070c;
            }
            #ImageScrollArea {
                background-color: transparent;
                border: none;
            }

            /* Toolbars styling */
            #ToolbarFrame {
                background-color: #1e293b;
                border-bottom: 1px solid #334155;
                min-height: 46px;
                max-height: 46px;
            }
            #FolderPathLabel {
                font-size: 12px;
                color: #94a3b8;
                font-style: italic;
            }
            #ImageCountLabel {
                font-size: 12px;
                color: #94a3b8;
                font-weight: bold;
            }

            /* Standard Buttons */
            QPushButton {
                background-color: #4f46e5;
                color: #ffffff;
                border: 1px solid #6366f1;
                border-radius: 6px;
                padding: 6px 14px;
                font-size: 13px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #6366f1;
                border-color: #818cf8;
            }
            QPushButton:pressed {
                background-color: #3730a3;
                border-color: #4f46e5;
            }

            /* Mode Toggle Buttons in Left Toolbar */
            QPushButton#btn_mode_hand, QPushButton#btn_mode_topleft, QPushButton#btn_mode_bottomright {
                background-color: #0f172a;
                color: #94a3b8;
                border: 1px solid #334155;
                padding: 6px 0px;
                min-width: 36px;
                max-width: 36px;
            }
            QPushButton#btn_mode_hand:hover, QPushButton#btn_mode_topleft:hover, QPushButton#btn_mode_bottomright:hover {
                background-color: #1e293b;
                color: #e2e8f0;
                border-color: #475569;
            }
            QPushButton#btn_mode_hand:checked, QPushButton#btn_mode_topleft:checked, QPushButton#btn_mode_bottomright:checked {
                background-color: #4f46e5;
                color: #ffffff;
                border-color: #6366f1;
            }

            /* Special Yellow background colors for Mode Toggle Buttons in rect mask mode (same as crop button) */
            QPushButton#btn_mode_hand[rect_mode="true"], QPushButton#btn_mode_topleft[rect_mode="true"], QPushButton#btn_mode_bottomright[rect_mode="true"] {
                background-color: #f59e0b;
                border-color: #fbbf24;
                color: #ffffff;
            }
            QPushButton#btn_mode_hand[rect_mode="true"]:hover, QPushButton#btn_mode_topleft[rect_mode="true"]:hover, QPushButton#btn_mode_bottomright[rect_mode="true"]:hover {
                background-color: #d97706;
                border-color: #f59e0b;
            }
            QPushButton#btn_mode_hand[rect_mode="true"]:checked, QPushButton#btn_mode_topleft[rect_mode="true"]:checked, QPushButton#btn_mode_bottomright[rect_mode="true"]:checked {
                background-color: #b45309;
                border-color: #d97706;
            }

            QPushButton#btn_crop_export {
                background-color: #10b981;
                color: #ffffff;
                border: 1px solid #34d399;
            }
            QPushButton#btn_crop_export:hover {
                background-color: #059669;
                border-color: #10b981;
            }
            QPushButton#btn_crop_export:pressed {
                background-color: #047857;
                border-color: #059669;
            }

            QPushButton#btn_mask_crop {
                background-color: #f59e0b;
                color: #ffffff;
                border: 1px solid #fbbf24;
            }
            QPushButton#btn_mask_crop:hover {
                background-color: #d97706;
                border-color: #f59e0b;
            }
            QPushButton#btn_mask_crop:pressed {
                background-color: #b45309;
                border-color: #d97706;
            }

            /* Rect Mask Button - Styled exactly same as btn_mask_crop */
            QPushButton#btn_rect_mask {
                background-color: #f59e0b;
                color: #ffffff;
                border: 1px solid #fbbf24;
            }
            QPushButton#btn_rect_mask:hover {
                background-color: #d97706;
                border-color: #f59e0b;
            }
            QPushButton#btn_rect_mask:pressed, QPushButton#btn_rect_mask:checked {
                background-color: #b45309;
                border-color: #d97706;
            }

            /* Universal Disabled Button Style */
            QPushButton:disabled {
                background-color: #0f172a !important;
                color: #475569 !important;
                border-color: #1e293b !important;
            }

            /* Scrollbars styling */
            QScrollArea {
                border: none;
                background-color: transparent;
            }
            #ScrollContent {
                background-color: transparent;
            }
            QScrollBar:vertical {
                border: none;
                background: #0f172a;
                width: 8px;
                margin: 0px 0px 0px 0px;
            }
            QScrollBar::handle:vertical {
                background: #334155;
                min-height: 25px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical:hover {
                background: #4f46e5;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
                background: none;
            }

            /* Thumbnail Cards */
            #ThumbnailCard {
                background-color: #1e293b;
                border: 1px solid #334155;
                border-radius: 8px;
            }
            #ThumbnailCard:hover {
                background-color: #334155;
                border-color: #475569;
            }
            #ThumbnailCard[selected="true"] {
                background-color: #1e1b4b;
                border-color: #6366f1;
            }

            #FilenameLabel {
                font-size: 12px;
                font-weight: 600;
                color: #f1f5f9;
            }
            #FilesizeLabel {
                font-size: 10px;
                color: #94a3b8;
            }
        """)

    def create_crosshair_cursor(self):
        pixmap = QPixmap(32, 32)
        pixmap.fill(Qt.GlobalColor.transparent)
        
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        
        cx, cy = 16, 16
        
        # Black outline (width 4px)
        pen_black = QPen(QColor("black"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen_black)
        painter.drawLine(cx - 8, cy, cx + 8, cy)
        painter.drawLine(cx, cy - 8, cx, cy + 8)
        
        # White crosshair (width 2px)
        pen_white = QPen(QColor("white"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(pen_white)
        painter.drawLine(cx - 8, cy, cx + 8, cy)
        painter.drawLine(cx, cy - 8, cx, cy + 8)
        
        painter.end()
        
        return QCursor(pixmap, cx, cy)

    def set_active_mode(self, mode):
        self.active_mode = mode
        if self.active_mode == 0:
            self.btn_mode_hand.setChecked(True)
            self.image_display.setCursor(Qt.CursorShape.OpenHandCursor)
        elif self.active_mode == 1:
            self.btn_mode_topleft.setChecked(True)
            if not hasattr(self, 'crosshair_cursor'):
                self.crosshair_cursor = self.create_crosshair_cursor()
            self.image_display.setCursor(self.crosshair_cursor)
        elif self.active_mode == 2:
            self.btn_mode_bottomright.setChecked(True)
            if not hasattr(self, 'crosshair_cursor'):
                self.crosshair_cursor = self.create_crosshair_cursor()
            self.image_display.setCursor(self.crosshair_cursor)

    def on_load_folder_clicked(self):
        # Open directory dialog
        folder = QFileDialog.getExistingDirectory(self, "選擇要載入的來源資料夾", self.source_folder)
        if folder:
            self.load_folder(folder)

    def load_folder(self, folder_path):
        self.source_folder = folder_path
        self.lbl_folder_path.setToolTip(folder_path)

        # Scan for images in the source folder
        valid_exts = ('.png', '.jpg', '.jpeg', '.bmp', '.webp', '.gif')
        try:
            files = [
                os.path.join(folder_path, f)
                for f in os.listdir(folder_path)
                if f.lower().endswith(valid_exts)
            ]
            # Sort naturally
            files.sort(key=natural_sort_key_fn)
            self.source_images = files
        except Exception as e:
            QMessageBox.critical(self, "錯誤", f"讀取資料夾發生錯誤：\n{str(e)}")
            self.source_images = []

        if self.source_images:
            self.select_source_image(0)
        else:
            self.current_source_index = -1
            self.selected_file_path = None
            self.image_display.set_pixmap(None)
            self.lbl_folder_path.setText("0/0")
            QMessageBox.information(self, "提示", "所選資料夾中未找到支援的影像檔案。")
        self.update_crop_export_button_visibility()

    def select_source_image(self, index):
        if 0 <= index < len(self.source_images):
            self.current_source_index = index
            self.selected_file_path = self.source_images[index]
            self.applied_masks = []

            # Load full image
            pixmap = QPixmap(self.selected_file_path)
            self.image_display.set_pixmap(pixmap)

            # Update left toolbar to show "n/m" without folder name
            self.lbl_folder_path.setText(f"{index + 1}/{len(self.source_images)}")

    def load_export_folder(self, folder_path):
        # Stop background thread if it is running
        if self.loader_thread and self.loader_thread.isRunning():
            self.loader_thread.stop()
            self.loader_thread.wait()

        self.clear_sidebar()

        # Start loading thumbnails from the export folder
        self.loader_thread = ThumbnailLoader(folder_path)
        self.loader_thread.thumbnail_loaded.connect(self.on_thumbnail_loaded)
        self.loader_thread.finished_loading.connect(self.on_finished_loading)
        self.loader_thread.start()
        self.update_crop_export_button_visibility()

    def clear_sidebar(self):
        # Remove cards from layout and delete widgets
        for card in list(self.thumbnail_cards.values()):
            self.scroll_layout.removeWidget(card)
            card.deleteLater()
        self.thumbnail_cards.clear()
        self.update_right_toolbar_count()
        self.update_crop_export_button_visibility()

    def on_thumbnail_loaded(self, file_path, pixmap):
        # Create thumbnail card UI
        card = ThumbnailCard(file_path, pixmap)
        card.clicked.connect(self.select_sidebar_image)
        self.thumbnail_cards[file_path] = card

        # Insert item right before the vertical spacer/stretch
        self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, card)

        # Keep the card highlighted if it matches the current sidebar selection
        if self.selected_sidebar_path == file_path:
            card.set_selected(True)

        self.update_right_toolbar_count()

    def on_finished_loading(self):
        self.update_right_toolbar_count()

    def update_right_toolbar_count(self):
        total = len(self.thumbnail_cards)
        if total == 0:
            self.lbl_image_count.setText("0/0")
            return
        if self.selected_sidebar_path in self.thumbnail_cards:
            try:
                selected_index = list(self.thumbnail_cards.keys()).index(self.selected_sidebar_path)
                self.lbl_image_count.setText(f"{selected_index + 1}/{total}")
            except ValueError:
                self.lbl_image_count.setText(f"0/{total}")
        else:
            self.lbl_image_count.setText(f"0/{total}")

    def select_sidebar_image(self, file_path):
        # Deselect old card
        if self.selected_sidebar_path in self.thumbnail_cards:
            self.thumbnail_cards[self.selected_sidebar_path].set_selected(False)

        # Select new card
        self.selected_sidebar_path = file_path
        if file_path in self.thumbnail_cards:
            self.thumbnail_cards[file_path].set_selected(True)

        self.update_right_toolbar_count()

    def on_export_clicked(self):
        # Open directory selection dialog to choose the export/output folder
        default_dir = self.export_folder if self.export_folder else os.path.join(os.path.expanduser("~"), "Desktop")
        folder = QFileDialog.getExistingDirectory(self, "選擇輸出資料夾", default_dir)
        if folder:
            self.export_folder = folder
            # Reload export folder thumbnails to sidebar
            self.load_export_folder(self.export_folder)

    def navigate_image(self, direction):
        if not self.source_images:
            return
        new_index = self.current_source_index + direction
        if 0 <= new_index < len(self.source_images):
            self.select_source_image(new_index)

    def setup_shortcuts(self):
        # Application-wide global shortcuts using QShortcut for window scope
        self.shortcut_left = QShortcut(QKeySequence("Left"), self)
        self.shortcut_left.activated.connect(lambda: self.navigate_image(-1))

        self.shortcut_right = QShortcut(QKeySequence("Right"), self)
        self.shortcut_right.activated.connect(lambda: self.navigate_image(1))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.isMaximized():
            self.last_width = self.width()
            self.last_height = self.height()

    def moveEvent(self, event):
        super().moveEvent(event)
        if not self.isMaximized():
            self.last_x = self.x()
            self.last_y = self.y()

    def closeEvent(self, event):
        # Stop background thread on window close
        if self.loader_thread and self.loader_thread.isRunning():
            self.loader_thread.stop()
            self.loader_thread.wait()

        # Save settings
        is_maximized = self.isMaximized()
        width = self.last_width if is_maximized else self.width()
        height = self.last_height if is_maximized else self.height()
        x = self.last_x if is_maximized else self.x()
        y = self.last_y if is_maximized else self.y()

        settings = {
            "width": width,
            "height": height,
            "x": x,
            "y": y,
            "is_maximized": is_maximized,
            "splitter_sizes": self.main_splitter.sizes(),
            "source_folder": self.source_folder,
            "export_folder": self.export_folder
        }
        SettingsManager.save_settings(settings)

        event.accept()

    def update_crop_export_button_visibility(self):
        has_selection = (
            self.image_display.crop_topleft is not None
            and self.image_display.crop_bottomright is not None
        )
        has_export_folder = bool(self.export_folder and os.path.exists(self.export_folder))
        
        if has_selection and has_export_folder:
            self.btn_crop_export.show()
        else:
            self.btn_crop_export.hide()

    def on_crop_export_clicked(self):
        # 1. 確保有選取區域與輸出資料夾
        if (self.image_display.crop_topleft is None or 
            self.image_display.crop_bottomright is None or 
            not self.export_folder or 
            not os.path.exists(self.export_folder)):
            return

        try:
            # 2. 獲取選取區域邊界
            x1, y1 = self.image_display.crop_topleft.x(), self.image_display.crop_topleft.y()
            x2, y2 = self.image_display.crop_bottomright.x(), self.image_display.crop_bottomright.y()
            
            left = min(x1, x2)
            right = max(x1, x2)
            top = min(y1, y2)
            bottom = max(y1, y2)
            
            w = right - left + 1
            h = bottom - top + 1

            if w <= 0 or h <= 0:
                return

            # 3. 取得新檔案主檔名
            valid_exts = ('.png', '.jpg', '.jpeg', '.bmp', '.webp', '.gif')
            files = [
                f for f in os.listdir(self.export_folder)
                if f.lower().endswith(valid_exts)
            ]
            
            if files:
                # 排序最後一個檔案
                files.sort(key=natural_sort_key_fn)
                last_file = files[-1]
                stem, _ = os.path.splitext(last_file)
                
                match = re.search(r'(\d+)$', stem)
                if match:
                    num_str = match.group(1)
                    num_val = int(num_str)
                    prefix = stem[:-len(num_str)]
                    new_val = num_val + 1
                    width = max(len(num_str), 3)
                    new_stem = f"{prefix}{new_val:0{width}d}"
                else:
                    new_stem = f"{stem}001"
            else:
                # 輸出資料夾為空，使用 "001"
                new_stem = "001"

            # 4. 1:1 剪裁並存為 PNG 檔
            original_image = QImage(self.selected_file_path)
            if original_image.isNull():
                QMessageBox.critical(self, "錯誤", "無法讀取原始影像。")
                return

            if self.applied_masks:
                original_image = original_image.convertToFormat(QImage.Format.Format_ARGB32)
                image_painter = QPainter(original_image)
                image_painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                for mask in self.applied_masks:
                    self.image_display.draw_mask_polygon(image_painter, mask, alpha=255, scale=1.0, margin_offset=0)
                image_painter.end()

            cropped_image = original_image.copy(left, top, w, h)
            new_file_path = os.path.join(self.export_folder, f"{new_stem}.png")
            
            if cropped_image.save(new_file_path, "PNG"):
                # 5. 生成縮圖並加入側邊欄
                thumb_size = cropped_image.size().scaled(320, 320, Qt.AspectRatioMode.KeepAspectRatio)
                scaled_qimg = cropped_image.scaled(
                    thumb_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation
                )
                pixmap = QPixmap.fromImage(scaled_qimg)
                
                # 手動將新卡片加入 sidebar
                self.add_new_export_thumbnail(new_file_path, pixmap)
                
                # 6. 清除當前的選取區域並更新隱藏按鈕
                self.image_display.crop_topleft = None
                self.image_display.crop_bottomright = None
                self.image_display.update()
                self.update_crop_export_button_visibility()
            else:
                QMessageBox.critical(self, "錯誤", "儲存剪裁影像失敗。")
        except Exception as e:
            QMessageBox.critical(self, "錯誤", f"導出發生錯誤：\n{str(e)}")

    def add_new_export_thumbnail(self, file_path, pixmap):
        # Create thumbnail card UI
        card = ThumbnailCard(file_path, pixmap)
        card.clicked.connect(self.select_sidebar_image)
        self.thumbnail_cards[file_path] = card

        # Insert item right before the vertical spacer/stretch
        self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, card)
        
        # Select the new card
        self.select_sidebar_image(file_path)
        
        # Ensure the scroll area scrolls to show the new thumbnail
        QTimer.singleShot(50, lambda: self.scroll_area.verticalScrollBar().setValue(
            self.scroll_area.verticalScrollBar().maximum()
        ))

    def on_mask_crop_clicked(self):
        if len(self.applied_masks) >= 10:
            QMessageBox.information(self, "提示", "已達裁切上限")
            return
        
        self.crop_mode_active = True
        self.crop_phase = 0
        self.crop_p1 = None
        self.crop_p2 = None
        self.crop_mouse_pos = None
        
        if not hasattr(self, 'crosshair_cursor'):
            self.crosshair_cursor = self.create_crosshair_cursor()
        self.image_display.setCursor(self.crosshair_cursor)
        
        self.set_widgets_enabled_for_crop(False)
        self.image_display.update()

    def exit_crop_mode(self):
        self.crop_mode_active = False
        self.crop_phase = 0
        self.crop_p1 = None
        self.crop_p2 = None
        self.crop_mouse_pos = None
        
        self.image_display.setCursor(Qt.CursorShape.OpenHandCursor)
        self.set_widgets_enabled_for_crop(True)
        self.update_crop_export_button_visibility()
        self.image_display.update()

    def handle_crop_mode_back_or_cancel(self):
        if self.crop_phase == 2:
            self.crop_phase = 1
            self.crop_p2 = None
            self.image_display.update()
        else:
            self.exit_crop_mode()

    def set_widgets_enabled_for_crop(self, enabled):
        self.btn_load_folder.setEnabled(enabled)
        self.btn_export.setEnabled(enabled)
        self.btn_mode_hand.setEnabled(enabled)
        self.btn_mode_topleft.setEnabled(enabled)
        self.btn_mode_bottomright.setEnabled(enabled)
        self.btn_crop_export.setEnabled(enabled)
        self.btn_mask_crop.setEnabled(enabled)
        self.btn_rect_mask.setEnabled(enabled)
        self.shortcut_left.setEnabled(enabled)
        self.shortcut_right.setEnabled(enabled)

    def on_rect_mask_clicked(self):
        if len(self.applied_masks) >= 10 and not self.rect_mask_mode_active:
            QMessageBox.information(self, "提示", "已達遮罩上限")
            self.btn_rect_mask.setChecked(False)
            return

        if self.rect_mask_mode_active:
            # Check if selection box is set
            if self.image_display.crop_topleft is None or self.image_display.crop_bottomright is None:
                self.exit_rect_mask_mode(abandon=True)
                return
            self.show_rect_mask_confirmation_dialog()
        else:
            self.rect_mask_mode_active = True
            self.btn_rect_mask.setChecked(True)
            self.btn_mode_hand.setProperty("rect_mode", "true")
            self.btn_mode_topleft.setProperty("rect_mode", "true")
            self.btn_mode_bottomright.setProperty("rect_mode", "true")
            self.btn_mode_hand.style().polish(self.btn_mode_hand)
            self.btn_mode_topleft.style().polish(self.btn_mode_topleft)
            self.btn_mode_bottomright.style().polish(self.btn_mode_bottomright)
            self.set_widgets_enabled_for_rect_mask(False)
            self.set_active_mode(1)
            self.image_display.update()

    def show_rect_mask_confirmation_dialog(self):
        dialog = RectMaskConfirmDialog(self)
        dialog.exec()
        
        if dialog.result_code == 'ok':
            self.exit_rect_mask_mode(apply=True)
        elif dialog.result_code == 'not_ready':
            self.btn_rect_mask.setChecked(True)
        elif dialog.result_code == 'abandon':
            self.exit_rect_mask_mode(abandon=True)

    def exit_rect_mask_mode(self, apply=False, abandon=False):
        self.rect_mask_mode_active = False
        self.btn_mode_hand.setProperty("rect_mode", "false")
        self.btn_mode_topleft.setProperty("rect_mode", "false")
        self.btn_mode_bottomright.setProperty("rect_mode", "false")
        self.btn_mode_hand.style().polish(self.btn_mode_hand)
        self.btn_mode_topleft.style().polish(self.btn_mode_topleft)
        self.btn_mode_bottomright.style().polish(self.btn_mode_bottomright)
        
        self.btn_rect_mask.setChecked(False)
        self.set_widgets_enabled_for_rect_mask(True)
        self.set_active_mode(0)
        
        if apply:
            if self.image_display.crop_topleft is not None and self.image_display.crop_bottomright is not None:
                x1, y1 = self.image_display.crop_topleft.x(), self.image_display.crop_topleft.y()
                x2, y2 = self.image_display.crop_bottomright.x(), self.image_display.crop_bottomright.y()
                left = min(x1, x2)
                right = max(x1, x2)
                top = min(y1, y2)
                bottom = max(y1, y2)
                w = right - left + 1
                h = bottom - top + 1
                if w > 0 and h > 0:
                    new_mask = {'rect': (left, top, w, h)}
                    self.applied_masks.append(new_mask)
            self.image_display.crop_topleft = None
            self.image_display.crop_bottomright = None
        elif abandon:
            self.image_display.crop_topleft = None
            self.image_display.crop_bottomright = None

        self.update_crop_export_button_visibility()
        self.image_display.update()

    def set_widgets_enabled_for_rect_mask(self, enabled):
        self.btn_load_folder.setEnabled(enabled)
        self.btn_export.setEnabled(enabled)
        self.btn_crop_export.setEnabled(enabled)
        self.btn_mask_crop.setEnabled(enabled)
        self.shortcut_left.setEnabled(enabled)
        self.shortcut_right.setEnabled(enabled)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.handle_esc_pressed()
            event.accept()
        else:
            if self.crop_mode_active or getattr(self, 'rect_mask_mode_active', False):
                event.accept()
            else:
                super().keyPressEvent(event)

    def handle_esc_pressed(self):
        if getattr(self, 'rect_mask_mode_active', False):
            self.exit_rect_mask_mode(abandon=True)
        elif self.crop_mode_active:
            self.handle_crop_mode_back_or_cancel()
        else:
            if self.applied_masks:
                current_time = QDateTime.currentMSecsSinceEpoch()
                if current_time - self.last_esc_time < 500:
                    self.confirm_clear_all_masks()
                    self.last_esc_time = 0
                else:
                    self.last_esc_time = current_time

    def confirm_clear_all_masks(self):
        reply = QMessageBox.question(
            self, 
            "放棄所有剪裁？", 
            "確定要放棄所有剪裁區域？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.applied_masks = []
            self.image_display.update()

    def show_crop_confirmation_dialog(self):
        dialog = CropConfirmDialog(self)
        dialog.exec()
        
        if dialog.result_code == 'ok':
            A, B, C = get_line_abc(self.crop_p1, self.crop_p2)
            xm, ym = self.crop_mouse_pos.x(), self.crop_mouse_pos.y()
            S = 1.0 if (A * xm + B * ym + C) >= 0 else -1.0
            
            new_mask = {'line': (A, B, C), 'side': S}
            self.applied_masks.append(new_mask)
            self.exit_crop_mode()
        elif dialog.result_code == 'not_ready':
            pass
        elif dialog.result_code == 'abandon':
            self.exit_crop_mode()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
