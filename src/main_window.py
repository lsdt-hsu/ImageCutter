import os
import re
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QScrollArea, QFileDialog, QSplitter,
    QFrame, QMessageBox, QSizePolicy, QButtonGroup
)
from PyQt6.QtGui import QPixmap, QKeySequence, QPen, QColor, QPainter, QCursor, QImage, QIcon
from PyQt6.QtCore import Qt, QSize, QPoint, QTimer, QDateTime

from src.constants import VALID_IMAGE_EXTS, THUMBNAIL_SIZE, MAX_MASKS
from src.utils import natural_sort_key_fn, get_line_abc
from src.settings_manager import SettingsManager
from src.dialogs import CropConfirmDialog, RectMaskConfirmDialog, ClearAllCropsConfirmDialog
from src.widgets import ImageDisplayLabel, ImageScrollArea, ThumbnailCard, ThumbnailLoader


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
        # __file__ is src/main_window.py, so we go up one level to project root
        project_root = os.path.dirname(script_dir)
        icon_path = os.path.join(project_root, "assets", "export.png")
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
        try:
            files = [
                os.path.join(folder_path, f)
                for f in os.listdir(folder_path)
                if f.lower().endswith(VALID_IMAGE_EXTS)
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
        # 修正 Memory Leak：明確釋放舊的 QThread C++ 物件，避免頻繁切換資料夾時累積未釋放的 Thread 物件
        if self.loader_thread is not None:
            self.loader_thread.deleteLater()
            self.loader_thread = None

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
            # 修正 Memory Leak：先斷開 Signal 連線，避免 deleteLater 延遲執行期間 Card 與 MainWindow 相互持有參考，阻礙 QPixmap Buffer 及時釋放
            card.clicked.disconnect(self.select_sidebar_image)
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
        from PyQt6.QtGui import QShortcut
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
            files = [
                f for f in os.listdir(self.export_folder)
                if f.lower().endswith(VALID_IMAGE_EXTS)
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
            # 修正 Memory Leak：裁切完成後立即解除對完整尺寸 QImage 的參考，
            # 避免高頻率導出時多份大型影像 Buffer 同時存留記憶體
            original_image = None
            new_file_path = os.path.join(self.export_folder, f"{new_stem}.png")

            if cropped_image.save(new_file_path, "PNG"):
                # 5. 生成縮圖並加入側邊欄
                thumb_size = cropped_image.size().scaled(THUMBNAIL_SIZE, THUMBNAIL_SIZE, Qt.AspectRatioMode.KeepAspectRatio)
                scaled_qimg = cropped_image.scaled(
                    thumb_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation
                )
                pixmap = QPixmap.fromImage(scaled_qimg)
                # 修正 Memory Leak：轉為 QPixmap 後立即解除 scaled_qimg 參考
                scaled_qimg = None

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
        if len(self.applied_masks) >= MAX_MASKS:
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
        if len(self.applied_masks) >= MAX_MASKS and not self.rect_mask_mode_active:
            QMessageBox.information(self, "提示", "已達遮罩上限")
            self.btn_rect_mask.setChecked(False)
            return

        if self.rect_mask_mode_active:
            # Check if selection box is set
            # 這裡改用獨立的 rect_mask_topleft 與 rect_mask_bottomright 進行檢查，以免干涉一般選取區
            if self.image_display.rect_mask_topleft is None or self.image_display.rect_mask_bottomright is None:
                self.exit_rect_mask_mode(abandon=True)
                return
            self.show_rect_mask_confirmation_dialog()
        else:
            self.rect_mask_mode_active = True
            # 注意：這裡不再清除一般選取區 (crop_topleft / crop_bottomright)
            # 因為功能是獨立的，且方塊遮罩模式下一般選取區仍需正常顯示在最上層。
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

        # 這裡的操作都是針對獨立的 rect_mask_topleft 與 rect_mask_bottomright，不會更動一般選取區。
        # 此設計避免了在一般模式選擇區域後，進入方塊遮罩模式時原本選擇的區域被誤用為遮罩的 Bug。
        if apply:
            if self.image_display.rect_mask_topleft is not None and self.image_display.rect_mask_bottomright is not None:
                x1, y1 = self.image_display.rect_mask_topleft.x(), self.image_display.rect_mask_topleft.y()
                x2, y2 = self.image_display.rect_mask_bottomright.x(), self.image_display.rect_mask_bottomright.y()
                left = min(x1, x2)
                right = max(x1, x2)
                top = min(y1, y2)
                bottom = max(y1, y2)
                w = right - left + 1
                h = bottom - top + 1
                if w > 0 and h > 0:
                    new_mask = {'rect': (left, top, w, h)}
                    self.applied_masks.append(new_mask)
            self.image_display.rect_mask_topleft = None
            self.image_display.rect_mask_bottomright = None
        elif abandon:
            self.image_display.rect_mask_topleft = None
            self.image_display.rect_mask_bottomright = None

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
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if getattr(self, 'rect_mask_mode_active', False):
                # 當處於方塊遮罩模式且已選取好區域時，按 Enter/Return 鍵等同於按下方塊遮罩按鈕進行確認
                if self.image_display.rect_mask_topleft is not None and self.image_display.rect_mask_bottomright is not None:
                    self.on_rect_mask_clicked()
                event.accept()
                return
            else:
                super().keyPressEvent(event)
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
        # 替換系統預設的 QMessageBox，使用自訂的深色樣式確認對話框，以支援自訂鍵盤行為
        dialog = ClearAllCropsConfirmDialog(self)
        dialog.exec()
        if dialog.result_code == 'yes':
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
