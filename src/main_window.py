import os
import re
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QScrollArea, QFileDialog, QSplitter,
    QFrame, QMessageBox
)
from PyQt6.QtGui import QPixmap, QKeySequence, QPen, QColor, QPainter, QCursor, QImage, QIcon, QShortcut
from PyQt6.QtCore import Qt, QSize, QPoint, QRect, QTimer, QDateTime

from src.constants import VALID_IMAGE_EXTS, THUMBNAIL_SIZE, MAX_MASKS
from src.utils import natural_sort_key_fn, get_line_abc
from src.settings_manager import SettingsManager
from src.dialogs import CropConfirmDialog, RemoveSelectionConfirmDialog, ClearAllCropsConfirmDialog
from src.widgets import (
    ImageDisplayLabel, ImageScrollArea, ThumbnailCard, ThumbnailLoader,
    RadialMenuWidget, OperationHintWidget
)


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

        # 統一模式狀態機：'normal' | 'select_box' | 'rect_mask' | 'one_cut'
        self.mode = 'normal'
        self.mode_phase = 0
        self._hovering_yellow_edge = False
        self._saved_crop_before_reselect = None

        # 遮罩與一刀切相關狀態變數
        self.applied_masks = []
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

        # 修正瑕疵：啟動時若已記憶且存在的輸出資料夾，自動載入右側縮圖欄，保持與導出按鈕狀態同步
        if self.export_folder and os.path.exists(self.export_folder):
            QTimer.singleShot(0, lambda: self.load_export_folder(self.export_folder))

    def setup_ui(self):
        # Base container using a horizontal splitter
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.setCentralWidget(self.main_splitter)

        # ------------------ LEFT IMAGE AREA ------------------
        left_widget = QWidget()
        left_widget.setObjectName("leftArea")
        left_widget.setMinimumWidth(360)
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

        # 動態操作提示區（滑鼠圖示＋模式狀態）
        self.op_hint = OperationHintWidget()
        left_toolbar_layout.addWidget(self.op_hint)

        left_toolbar_layout.addStretch()

        self.btn_crop_export = QPushButton(" 導出")
        self.btn_crop_export.setObjectName("btn_crop_export")
        self.btn_crop_export.setCursor(Qt.CursorShape.PointingHandCursor)

        # 設定「導出」按鈕圖示
        script_dir = os.path.dirname(os.path.abspath(__file__))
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

        # 方塊遮罩預覽的浮動「✓ 套用」按鈕（掛於 viewport 上，獨立設定樣式避免受父容器影響）
        self.btn_apply_rect_mask = QPushButton("✓ 套用", self.image_scroll_area.viewport())
        self.btn_apply_rect_mask.setObjectName("btn_apply_rect_mask")
        self.btn_apply_rect_mask.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply_rect_mask.setStyleSheet("""
            QPushButton#btn_apply_rect_mask {
                background-color: rgba(15, 23, 42, 200);
                color: #ffffff;
                border: 1.5px solid rgba(226, 232, 240, 180);
                border-radius: 14px;
                padding: 4px 12px;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton#btn_apply_rect_mask:hover {
                background-color: rgba(30, 41, 59, 230);
                border-color: #ffffff;
            }
            QPushButton#btn_apply_rect_mask:pressed {
                background-color: rgba(15, 23, 42, 245);
                border-color: #34d399;
            }
        """)
        self.btn_apply_rect_mask.clicked.connect(self.apply_rect_mask)
        self.btn_apply_rect_mask.hide()

        # 點擊式 4 格環形選單
        self.radial_menu = RadialMenuWidget(self)
        self.radial_menu.action_selected.connect(self.on_radial_action)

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
        right_widget.setMinimumWidth(240)
        right_widget.setMaximumWidth(360)
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        # Right Toolbar
        right_toolbar = QFrame()
        right_toolbar.setObjectName("ToolbarFrame")
        right_toolbar_layout = QHBoxLayout(right_toolbar)
        right_toolbar_layout.setContentsMargins(16, 8, 16, 8)
        right_toolbar_layout.setSpacing(12)

        self.btn_export = QPushButton("📤 輸出資料夾...")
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
        self.scroll_layout.addStretch(1)

        self.scroll_area.setWidget(self.scroll_widget)
        right_layout.addWidget(self.scroll_area, 1)

        # Add left and right components to splitter
        self.main_splitter.addWidget(left_widget)
        self.main_splitter.addWidget(right_widget)
        self.main_splitter.setCollapsible(0, False)
        self.main_splitter.setCollapsible(1, False)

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

            QToolTip {
                background-color: #0f172a;
                color: #f8fafc;
                border: 1px solid #475569;
                border-radius: 5px;
                padding: 4px 8px;
                font-size: 12px;
                font-weight: 600;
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
            #HintTextLabel {
                font-size: 12px;
                color: #cbd5e1;
                font-weight: 500;
            }
            #HintSepLabel {
                font-size: 12px;
                color: #475569;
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

            /* Floating Apply Button for Rect Mask (semi-transparent dark pill for crisp contrast on white preview) */
            QPushButton#btn_apply_rect_mask {
                background-color: rgba(15, 23, 42, 200);
                color: #ffffff;
                border: 1.5px solid rgba(226, 232, 240, 180);
                border-radius: 14px;
                padding: 4px 12px;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton#btn_apply_rect_mask:hover {
                background-color: rgba(30, 41, 59, 230);
                border-color: #ffffff;
            }
            QPushButton#btn_apply_rect_mask:pressed {
                background-color: rgba(15, 23, 42, 245);
                border-color: #34d399;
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
        """)

    def get_crosshair_cursor(self):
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

    # --- 動態提示與模式 UI 同步 ---

    def set_hovering_yellow_edge(self, hovering: bool):
        self._hovering_yellow_edge = hovering
        if self.mode == 'normal':
            self.update_operation_hint()

    def update_operation_hint(self):
        if self.mode == 'normal':
            if self._hovering_yellow_edge:
                self.op_hint.set_hover_yellow_edge_hint()
            else:
                self.op_hint.set_normal_hint()
        elif self.mode == 'select_box':
            step = "點選第 1 角" if self.mode_phase == 0 else "點選第 2 角"
            self.op_hint.set_mode_hint("框選範圍", step, "→ 返回", accent="indigo")
        elif self.mode == 'rect_mask':
            if self.mode_phase == 0:
                self.op_hint.set_mode_hint("方塊遮罩", "點選第 1 角", "→ 返回", accent="amber")
            elif self.mode_phase == 1:
                self.op_hint.set_mode_hint("方塊遮罩", "點選第 2 角", "→ 返回", accent="amber")
            else:
                self.op_hint.set_mode_hint("方塊遮罩", "拖曳邊線微調", "→ 返回", accent="amber")
        elif self.mode == 'one_cut':
            if self.mode_phase == 0:
                self.op_hint.set_mode_hint("一刀切", "點選起點", "→ 返回", accent="amber")
            elif self.mode_phase == 1:
                self.op_hint.set_mode_hint("一刀切", "點選切線方向", "→ 返回", accent="amber")
            else:
                self.op_hint.set_mode_hint("一刀切", "點選去除留白側", "→ 返回", accent="amber")

    def set_widgets_enabled_for_tool_mode(self, enabled: bool):
        self.btn_load_folder.setEnabled(enabled)
        self.btn_export.setEnabled(enabled)
        self.btn_crop_export.setEnabled(enabled)
        self.shortcut_left.setEnabled(enabled)
        self.shortcut_right.setEnabled(enabled)

    # --- 環形選單 ---

    def show_radial_menu(self, global_pos: QPoint):
        if self.mode != 'normal':
            return
        if not self.image_display.original_pixmap or self.image_display.original_pixmap.isNull():
            return

        disabled_ids = {}
        if not self.applied_masks:
            disabled_ids['undo'] = "無可復原的遮罩"
        if len(self.applied_masks) >= MAX_MASKS:
            limit_msg = f"已達遮罩上限 ({MAX_MASKS})"
            disabled_ids['one_cut'] = limit_msg
            disabled_ids['rect_mask'] = limit_msg

        viewport = self.image_scroll_area.viewport()
        vp_top_left = viewport.mapToGlobal(QPoint(0, 0))
        bounds_rect = QRect(vp_top_left, viewport.size())

        self.radial_menu.show_at(global_pos, bounds_rect=bounds_rect, disabled_ids=disabled_ids)

    def on_radial_action(self, action_id: str):
        if action_id == 'select_box':
            self.enter_select_box_mode()
        elif action_id == 'one_cut':
            self.enter_one_cut_mode()
        elif action_id == 'rect_mask':
            self.enter_rect_mask_mode()
        elif action_id == 'undo':
            self.undo_last_mask()

    # --- 模式進入／退出／互動 ---

    def enter_select_box_mode(self):
        # 備份原有黃框，若中途右鍵放棄可安全還原
        if self.image_display.crop_topleft is not None and self.image_display.crop_bottomright is not None:
            self._saved_crop_before_reselect = (
                QPoint(self.image_display.crop_topleft),
                QPoint(self.image_display.crop_bottomright),
            )
        else:
            self._saved_crop_before_reselect = None

        self.image_display.crop_topleft = None
        self.image_display.crop_bottomright = None
        self.mode = 'select_box'
        self.mode_phase = 0
        self._hovering_yellow_edge = False

        self.set_widgets_enabled_for_tool_mode(False)
        self.update_crop_export_button_visibility()
        self.update_operation_hint()
        self.image_display.restore_default_cursor()
        self.image_display.update()

    def enter_rect_mask_mode(self):
        if len(self.applied_masks) >= MAX_MASKS:
            QMessageBox.information(self, "提示", f"已達遮罩上限（{MAX_MASKS}）")
            return

        self.image_display.rect_mask_topleft = None
        self.image_display.rect_mask_bottomright = None
        self.mode = 'rect_mask'
        self.mode_phase = 0
        self._hovering_yellow_edge = False

        self.set_widgets_enabled_for_tool_mode(False)
        self.btn_apply_rect_mask.hide()
        self.update_operation_hint()
        self.image_display.restore_default_cursor()
        self.image_display.update()

    def enter_one_cut_mode(self):
        if len(self.applied_masks) >= MAX_MASKS:
            QMessageBox.information(self, "提示", f"已達遮罩上限（{MAX_MASKS}）")
            return

        self.mode = 'one_cut'
        self.mode_phase = 0
        self.crop_p1 = None
        self.crop_p2 = None
        self.crop_mouse_pos = None
        self._hovering_yellow_edge = False

        self.set_widgets_enabled_for_tool_mode(False)
        self.update_operation_hint()
        self.image_display.restore_default_cursor()
        self.image_display.update()

    def exit_to_normal_mode(self):
        self.mode = 'normal'
        self.mode_phase = 0
        self.crop_p1 = None
        self.crop_p2 = None
        self.crop_mouse_pos = None
        self.image_display.rect_mask_topleft = None
        self.image_display.rect_mask_bottomright = None
        self._hovering_yellow_edge = False
        self.btn_apply_rect_mask.hide()

        self.set_widgets_enabled_for_tool_mode(True)
        self.update_crop_export_button_visibility()
        self.update_operation_hint()
        self.image_display.restore_default_cursor()
        self.image_display.update()

    def handle_tool_left_click(self, click_pt: QPoint):
        """處理作業模式下位移 < 6px 的原地點擊事件。"""
        if self.mode == 'select_box':
            if self.mode_phase == 0:
                self.image_display.crop_topleft = click_pt
                self.mode_phase = 1
                self.update_operation_hint()
                self.image_display.update()
            elif self.mode_phase == 1:
                p1 = self.image_display.crop_topleft
                self.image_display.crop_topleft = QPoint(min(p1.x(), click_pt.x()), min(p1.y(), click_pt.y()))
                self.image_display.crop_bottomright = QPoint(max(p1.x(), click_pt.x()), max(p1.y(), click_pt.y()))
                self._saved_crop_before_reselect = None
                self.exit_to_normal_mode()

        elif self.mode == 'rect_mask':
            if self.mode_phase == 0:
                self.image_display.rect_mask_topleft = click_pt
                self.mode_phase = 1
                self.update_operation_hint()
                self.image_display.update()
            elif self.mode_phase == 1:
                p1 = self.image_display.rect_mask_topleft
                self.image_display.rect_mask_topleft = QPoint(min(p1.x(), click_pt.x()), min(p1.y(), click_pt.y()))
                self.image_display.rect_mask_bottomright = QPoint(max(p1.x(), click_pt.x()), max(p1.y(), click_pt.y()))
                self.mode_phase = 2
                self.update_operation_hint()
                self.image_display.restore_default_cursor()
                self.image_display.update()
                self.update_rect_mask_apply_button_pos()

        elif self.mode == 'one_cut':
            if self.mode_phase == 0:
                self.crop_p1 = click_pt
                self.crop_mouse_pos = click_pt
                self.mode_phase = 1
                self.update_operation_hint()
                self.image_display.update()
            elif self.mode_phase == 1:
                self.crop_p2 = click_pt
                self.crop_mouse_pos = click_pt
                self.mode_phase = 2
                self.update_operation_hint()
                self.image_display.update()
            elif self.mode_phase == 2:
                self.show_crop_confirmation_dialog()

    def handle_back_or_cancel(self):
        """所有作業模式統一的右鍵／Esc「上一步／退出」行為。"""
        if self.mode == 'select_box':
            if self.mode_phase == 1:
                self.image_display.crop_topleft = None
                self.mode_phase = 0
                self.update_operation_hint()
                self.image_display.update()
            else:
                if self._saved_crop_before_reselect is not None:
                    self.image_display.crop_topleft, self.image_display.crop_bottomright = self._saved_crop_before_reselect
                    self._saved_crop_before_reselect = None
                self.exit_to_normal_mode()

        elif self.mode == 'rect_mask':
            if self.mode_phase == 2:
                self.image_display.rect_mask_bottomright = None
                self.mode_phase = 1
                self.btn_apply_rect_mask.hide()
                self.update_operation_hint()
                self.image_display.restore_default_cursor()
                self.image_display.update()
            elif self.mode_phase == 1:
                self.image_display.rect_mask_topleft = None
                self.mode_phase = 0
                self.update_operation_hint()
                self.image_display.update()
            else:
                self.exit_to_normal_mode()

        elif self.mode == 'one_cut':
            if self.mode_phase == 2:
                self.crop_p2 = None
                self.mode_phase = 1
                self.update_operation_hint()
                self.image_display.update()
            elif self.mode_phase == 1:
                self.crop_p1 = None
                self.mode_phase = 0
                self.update_operation_hint()
                self.image_display.update()
            else:
                self.exit_to_normal_mode()

    def update_rect_mask_apply_button_pos(self):
        """更新方塊遮罩預覽的浮動「✓ 套用」按鈕位置（置於遮罩框中心；過小時退至框正下方，隨縮放與捲動動態跟隨）。"""
        if (
            self.mode != 'rect_mask'
            or self.mode_phase != 2
            or self.image_display.rect_mask_topleft is None
            or self.image_display.rect_mask_bottomright is None
            or not self.image_display.original_pixmap
            or self.image_display.original_pixmap.isNull()
        ):
            self.btn_apply_rect_mask.hide()
            return

        w_left, w_top, w_right, w_bottom = self.image_display.get_rect_widget_coords(
            self.image_display.rect_mask_topleft,
            self.image_display.rect_mask_bottomright,
        )
        viewport = self.image_scroll_area.viewport()
        tl_in_vp = self.image_display.mapTo(viewport, QPoint(int(round(w_left)), int(round(w_top))))
        br_in_vp = self.image_display.mapTo(viewport, QPoint(int(round(w_right)), int(round(w_bottom))))

        self.btn_apply_rect_mask.adjustSize()
        btn_w = self.btn_apply_rect_mask.width()
        btn_h = self.btn_apply_rect_mask.height()

        mask_w = br_in_vp.x() - tl_in_vp.x()
        mask_h = br_in_vp.y() - tl_in_vp.y()
        center_x = (tl_in_vp.x() + br_in_vp.x()) / 2.0
        center_y = (tl_in_vp.y() + br_in_vp.y()) / 2.0

        # 一般尺寸置於遮罩框正中心；若框太小會擋住四條可拖曳邊線，改放於框正下方（接近圖片下緣則改放上方）
        img_tl_vp = self.image_display.mapTo(viewport, QPoint(8, 8))
        img_br_vp = self.image_display.mapTo(
            viewport, QPoint(self.image_display.width() - 8, self.image_display.height() - 8)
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

    def apply_rect_mask(self):
        if (
            self.mode != 'rect_mask'
            or self.image_display.rect_mask_topleft is None
            or self.image_display.rect_mask_bottomright is None
        ):
            return

        x1, y1 = self.image_display.rect_mask_topleft.x(), self.image_display.rect_mask_topleft.y()
        x2, y2 = self.image_display.rect_mask_bottomright.x(), self.image_display.rect_mask_bottomright.y()
        left, right = min(x1, x2), max(x1, x2)
        top, bottom = min(y1, y2), max(y1, y2)
        w = right - left + 1
        h = bottom - top + 1
        if w > 0 and h > 0:
            self.applied_masks.append({'rect': (left, top, w, h)})

        self.exit_to_normal_mode()

    def undo_last_mask(self):
        if self.mode == 'normal' and self.applied_masks:
            self.applied_masks.pop()
            self.image_display.update()

    def confirm_remove_selection(self):
        if self.image_display.crop_topleft is None or self.image_display.crop_bottomright is None:
            return
        dialog = RemoveSelectionConfirmDialog(self)
        dialog.exec()
        if dialog.result_code == 'yes':
            self.image_display.crop_topleft = None
            self.image_display.crop_bottomright = None
            self._hovering_yellow_edge = False
            self.update_crop_export_button_visibility()
            self.update_operation_hint()
            self.image_display.restore_default_cursor()
            self.image_display.update()

    def show_crop_confirmation_dialog(self):
        dialog = CropConfirmDialog(self)
        dialog.exec()

        if dialog.result_code == 'ok':
            A, B, C = get_line_abc(self.crop_p1, self.crop_p2)
            xm, ym = self.crop_mouse_pos.x(), self.crop_mouse_pos.y()
            S = 1.0 if (A * xm + B * ym + C) >= 0 else -1.0

            self.applied_masks.append({'line': (A, B, C), 'side': S})
            self.exit_to_normal_mode()
        elif dialog.result_code == 'not_ready':
            pass
        elif dialog.result_code == 'abandon':
            self.exit_to_normal_mode()

    # --- 來源與輸出資料夾 ---

    def on_load_folder_clicked(self):
        folder = QFileDialog.getExistingDirectory(self, "選擇要載入的來源資料夾", self.source_folder)
        if folder:
            self.load_folder(folder)

    def load_folder(self, folder_path):
        self.source_folder = folder_path
        self.lbl_folder_path.setToolTip(folder_path)

        try:
            files = [
                os.path.join(folder_path, f)
                for f in os.listdir(folder_path)
                if f.lower().endswith(VALID_IMAGE_EXTS)
            ]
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
            self.applied_masks = []
            self.image_display.set_pixmap(None)
            self.lbl_folder_path.setText("0/0")
            QMessageBox.information(self, "提示", "所選資料夾中未找到支援的影像檔案。")
        self.update_crop_export_button_visibility()

    def select_source_image(self, index):
        if 0 <= index < len(self.source_images):
            if self.mode != 'normal':
                self.exit_to_normal_mode()
            self.current_source_index = index
            self.selected_file_path = self.source_images[index]
            self.applied_masks = []

            pixmap = QPixmap(self.selected_file_path)
            self.image_display.set_pixmap(pixmap)
            self.lbl_folder_path.setText(f"{index + 1}/{len(self.source_images)}")

    def load_export_folder(self, folder_path):
        if self.loader_thread and self.loader_thread.isRunning():
            self.loader_thread.stop()
            self.loader_thread.wait()
        if self.loader_thread is not None:
            self.loader_thread.deleteLater()
            self.loader_thread = None

        self.clear_sidebar()

        self.loader_thread = ThumbnailLoader(folder_path)
        self.loader_thread.thumbnail_loaded.connect(self.on_thumbnail_loaded)
        self.loader_thread.finished_loading.connect(self.on_finished_loading)
        self.loader_thread.start()
        self.update_crop_export_button_visibility()

    def clear_sidebar(self):
        for card in list(self.thumbnail_cards.values()):
            card.clicked.disconnect(self.select_sidebar_image)
            self.scroll_layout.removeWidget(card)
            card.deleteLater()
        self.thumbnail_cards.clear()
        self.update_right_toolbar_count()
        self.update_crop_export_button_visibility()

    def on_thumbnail_loaded(self, file_path, pixmap):
        card = ThumbnailCard(file_path, pixmap)
        card.clicked.connect(self.select_sidebar_image)
        self.thumbnail_cards[file_path] = card

        self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, card)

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
        if self.selected_sidebar_path in self.thumbnail_cards:
            self.thumbnail_cards[self.selected_sidebar_path].set_selected(False)

        self.selected_sidebar_path = file_path
        if file_path in self.thumbnail_cards:
            self.thumbnail_cards[file_path].set_selected(True)

        self.update_right_toolbar_count()

    def on_export_clicked(self):
        default_dir = self.export_folder if self.export_folder else os.path.join(os.path.expanduser("~"), "Desktop")
        folder = QFileDialog.getExistingDirectory(self, "選擇輸出資料夾", default_dir)
        if folder:
            self.export_folder = folder
            self.load_export_folder(self.export_folder)

    def navigate_image(self, direction):
        if self.mode != 'normal' or not self.source_images:
            return
        new_index = self.current_source_index + direction
        if 0 <= new_index < len(self.source_images):
            self.select_source_image(new_index)

    # --- 快捷鍵與視窗事件 ---

    def setup_shortcuts(self):
        self.shortcut_left = QShortcut(QKeySequence("Left"), self)
        self.shortcut_left.activated.connect(lambda: self.navigate_image(-1))

        self.shortcut_right = QShortcut(QKeySequence("Right"), self)
        self.shortcut_right.activated.connect(lambda: self.navigate_image(1))

        self.shortcut_undo = QShortcut(QKeySequence("Ctrl+Z"), self)
        self.shortcut_undo.activated.connect(self.undo_last_mask)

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
        if self.loader_thread and self.loader_thread.isRunning():
            self.loader_thread.stop()
            self.loader_thread.wait()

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

    # --- 導出裁切影像 ---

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
        if (
            self.image_display.crop_topleft is None
            or self.image_display.crop_bottomright is None
            or not self.export_folder
            or not os.path.exists(self.export_folder)
        ):
            return

        try:
            x1, y1 = self.image_display.crop_topleft.x(), self.image_display.crop_topleft.y()
            x2, y2 = self.image_display.crop_bottomright.x(), self.image_display.crop_bottomright.y()

            left, right = min(x1, x2), max(x1, x2)
            top, bottom = min(y1, y2), max(y1, y2)
            w = right - left + 1
            h = bottom - top + 1

            if w <= 0 or h <= 0:
                return

            files = [
                f for f in os.listdir(self.export_folder)
                if f.lower().endswith(VALID_IMAGE_EXTS)
            ]

            if files:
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
                new_stem = "001"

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
            original_image = None
            new_file_path = os.path.join(self.export_folder, f"{new_stem}.png")

            if cropped_image.save(new_file_path, "PNG"):
                thumb_size = cropped_image.size().scaled(THUMBNAIL_SIZE, THUMBNAIL_SIZE, Qt.AspectRatioMode.KeepAspectRatio)
                scaled_qimg = cropped_image.scaled(
                    thumb_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation
                )
                pixmap = QPixmap.fromImage(scaled_qimg)
                scaled_qimg = None

                self.add_new_export_thumbnail(new_file_path, pixmap)

                self.image_display.crop_topleft = None
                self.image_display.crop_bottomright = None
                self._hovering_yellow_edge = False
                self.image_display.update()
                self.update_crop_export_button_visibility()
                self.update_operation_hint()
            else:
                QMessageBox.critical(self, "錯誤", "儲存剪裁影像失敗。")
        except Exception as e:
            QMessageBox.critical(self, "錯誤", f"導出發生錯誤：\n{str(e)}")

    def add_new_export_thumbnail(self, file_path, pixmap):
        card = ThumbnailCard(file_path, pixmap)
        card.clicked.connect(self.select_sidebar_image)
        self.thumbnail_cards[file_path] = card

        self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, card)
        self.select_sidebar_image(file_path)

        QTimer.singleShot(50, lambda: self.scroll_area.verticalScrollBar().setValue(
            self.scroll_area.verticalScrollBar().maximum()
        ))

    # --- 鍵盤事件 ---

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.handle_esc_pressed()
            event.accept()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.mode == 'rect_mask' and self.mode_phase == 2:
                self.apply_rect_mask()
                event.accept()
                return
            super().keyPressEvent(event)
        else:
            if self.mode != 'normal':
                event.accept()
            else:
                super().keyPressEvent(event)

    def handle_esc_pressed(self):
        if self.mode != 'normal':
            self.handle_back_or_cancel()
        else:
            if self.applied_masks:
                current_time = QDateTime.currentMSecsSinceEpoch()
                if current_time - self.last_esc_time < 500:
                    self.confirm_clear_all_masks()
                    self.last_esc_time = 0
                else:
                    self.last_esc_time = current_time

    def confirm_clear_all_masks(self):
        dialog = ClearAllCropsConfirmDialog(self)
        dialog.exec()
        if dialog.result_code == 'yes':
            self.applied_masks = []
            self.image_display.update()
