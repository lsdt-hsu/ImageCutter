import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QFrame, QFileDialog
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal

from .thumbnail import ThumbnailListView, scan_image_files
from src.i18n import t


class ExportSidebar(QWidget):
    """右側輸出縮圖側邊欄元件，採用虛擬化縮圖清單與按需非同步載入。"""

    folder_changed = pyqtSignal(str)

    def __init__(self, export_folder: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("sidebarArea")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(180)

        self.export_folder = export_folder
        self.selected_path: str | None = None
        self._compact_mode = False

        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Toolbar
        toolbar = QFrame()
        toolbar.setObjectName("ToolbarFrame")
        self._toolbar_layout = QHBoxLayout(toolbar)
        self._toolbar_layout.setContentsMargins(10, 8, 10, 8)
        self._toolbar_layout.setSpacing(6)

        self.btn_export = QPushButton(t("sidebar.export.btn"))
        self.btn_export.setObjectName("SidebarActionButton")
        self.btn_export.setToolTip(self.export_folder or t("sidebar.export.tooltip"))
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export.clicked.connect(self._on_choose_folder_clicked)
        self._toolbar_layout.addWidget(self.btn_export)

        self.lbl_image_count = QLabel("0/0")
        self.lbl_image_count.setObjectName("ImageCountLabel")
        self._toolbar_layout.addWidget(self.lbl_image_count)
        self._toolbar_layout.addStretch()

        layout.addWidget(toolbar, 0)

        # Virtualized scrollable list for thumbnails
        self.list_view = ThumbnailListView(show_filename=False, parent=self)
        self.list_view.item_clicked.connect(self.select_image)
        layout.addWidget(self.list_view, 1)

    def set_compact_mode(self, compact: bool) -> None:
        self._compact_mode = bool(compact)
        if self._compact_mode:
            self.setMinimumWidth(124)
            self.btn_export.setText(t("sidebar.export.btn_compact"))
            self._toolbar_layout.setContentsMargins(6, 4, 6, 4)
            self._toolbar_layout.setSpacing(4)
        else:
            self.setMinimumWidth(180)
            self.btn_export.setText(t("sidebar.export.btn"))
            self._toolbar_layout.setContentsMargins(10, 8, 10, 8)
            self._toolbar_layout.setSpacing(6)
        self.list_view.set_compact_mode(self._compact_mode)

    def retranslate_ui(self) -> None:
        self.btn_export.setText(
            t("sidebar.export.btn_compact") if self._compact_mode else t("sidebar.export.btn")
        )
        self.btn_export.setToolTip(self.export_folder or t("sidebar.export.tooltip"))

    def set_export_button_enabled(self, enabled: bool):
        self.btn_export.setEnabled(enabled)

    def _on_choose_folder_clicked(self):
        default_dir = (
            self.export_folder
            if self.export_folder
            else os.path.join(os.path.expanduser("~"), "Desktop")
        )
        folder = QFileDialog.getExistingDirectory(self, t("sidebar.export.dialog_title"), default_dir)
        if folder:
            self.load_folder(folder)
            self.folder_changed.emit(folder)

    def stop_loader(self):
        """安全中止並釋放背景縮圖載入執行緒。"""
        self.list_view.stop_loader()

    def load_folder(self, folder_path: str):
        self.export_folder = folder_path
        self.btn_export.setToolTip(folder_path or t("sidebar.export.tooltip"))
        self.selected_path = None
        files = scan_image_files(folder_path)
        self.list_view.set_files(files)
        self.update_count()

    def clear(self):
        self.selected_path = None
        self.list_view.clear_files()
        self.update_count()

    def append_thumbnail(self, file_path: str, pixmap):
        """將新導出的影像縮圖加入列表尾端、設為選取狀態並捲動至底部。"""
        self.list_view.append_file(file_path, pixmap=pixmap)
        self.select_image(file_path)
        QTimer.singleShot(0, self.list_view.scrollToBottom)

    def select_image(self, file_path: str):
        self.selected_path = file_path
        self.list_view.select_path(file_path, scroll_into_view=False)
        self.update_count()

    def update_count(self):
        model = self.list_view.thumbnail_model
        total = model.rowCount()
        if total == 0:
            self.lbl_image_count.setText("0/0")
            return
        selected_index = model.row_of(self.selected_path)
        if selected_index >= 0:
            self.lbl_image_count.setText(f"{selected_index + 1}/{total}")
        else:
            self.lbl_image_count.setText(f"0/{total}")
