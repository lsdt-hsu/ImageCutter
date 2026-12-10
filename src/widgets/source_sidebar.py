import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QFrame, QFileDialog
)
from PyQt6.QtCore import Qt, pyqtSignal

from .thumbnail import ThumbnailListView, scan_image_files
from src.i18n import t


class SourceSidebar(QWidget):
    """左側來源圖檔側邊欄元件，採用虛擬化縮圖清單與按需非同步載入。"""

    folder_selected = pyqtSignal(str)
    image_selected = pyqtSignal(str)

    def __init__(self, source_folder: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("sourceSidebarArea")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(180)

        self.source_folder = source_folder
        self.selected_path: str | None = None
        self._interaction_enabled = True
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

        self.btn_source = QPushButton(t("sidebar.source.btn"))
        self.btn_source.setObjectName("SidebarActionButton")
        self.btn_source.setToolTip(self.source_folder or t("sidebar.source.tooltip"))
        self.btn_source.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_source.clicked.connect(self._on_choose_folder_clicked)
        self._toolbar_layout.addWidget(self.btn_source)

        self.lbl_image_count = QLabel("0/0")
        self.lbl_image_count.setObjectName("ImageCountLabel")
        self._toolbar_layout.addWidget(self.lbl_image_count)
        self._toolbar_layout.addStretch()

        layout.addWidget(toolbar, 0)

        # Virtualized scrollable list for thumbnails
        self.list_view = ThumbnailListView(show_filename=True, parent=self)
        self.list_view.item_clicked.connect(self._on_item_clicked)
        layout.addWidget(self.list_view, 1)

    def set_compact_mode(self, compact: bool) -> None:
        self._compact_mode = bool(compact)
        if self._compact_mode:
            self.setMinimumWidth(124)
            self.btn_source.setText(t("sidebar.source.btn_compact"))
            self._toolbar_layout.setContentsMargins(6, 4, 6, 4)
            self._toolbar_layout.setSpacing(4)
        else:
            self.setMinimumWidth(180)
            self.btn_source.setText(t("sidebar.source.btn"))
            self._toolbar_layout.setContentsMargins(10, 8, 10, 8)
            self._toolbar_layout.setSpacing(6)
        self.list_view.set_compact_mode(self._compact_mode)

    def retranslate_ui(self) -> None:
        self.btn_source.setText(
            t("sidebar.source.btn_compact") if self._compact_mode else t("sidebar.source.btn")
        )
        self.btn_source.setToolTip(self.source_folder or t("sidebar.source.tooltip"))

    def set_interaction_enabled(self, enabled: bool):
        """在工具模式（選取框／一刀切／遮罩）時停用資料夾切換與圖檔點擊。"""
        self._interaction_enabled = enabled
        self.btn_source.setEnabled(enabled)
        self.list_view.set_interaction_enabled(enabled)

    def _on_choose_folder_clicked(self):
        default_dir = (
            self.source_folder
            if self.source_folder and os.path.exists(self.source_folder)
            else os.path.join(os.path.expanduser("~"), "Desktop")
        )
        folder = QFileDialog.getExistingDirectory(self, t("sidebar.source.dialog_title"), default_dir)
        if folder:
            self.folder_selected.emit(folder)

    def stop_loader(self):
        """安全中止並釋放背景縮圖載入執行緒。"""
        self.list_view.stop_loader()

    def load_folder(self, folder_path: str, files: list[str] | None = None):
        self.source_folder = folder_path
        self.btn_source.setToolTip(folder_path or t("sidebar.source.tooltip"))
        self.lbl_image_count.setToolTip(folder_path or "")

        file_list = list(files) if files is not None else scan_image_files(folder_path)
        self.selected_path = None
        self.list_view.set_files(file_list)
        self.update_count()

    def clear(self):
        self.selected_path = None
        self.list_view.clear_files()
        self.update_count()

    def _on_item_clicked(self, file_path: str):
        if not self._interaction_enabled:
            return
        if file_path == self.selected_path:
            return
        self.select_image(file_path, scroll_into_view=False)
        self.image_selected.emit(file_path)

    def select_image(self, file_path: str | None, scroll_into_view: bool = True):
        self.selected_path = file_path
        self.list_view.select_path(file_path, scroll_into_view=scroll_into_view)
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
