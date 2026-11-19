import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QScrollArea, QFrame, QFileDialog
)
from PyQt6.QtGui import QPixmap
from PyQt6.QtCore import Qt, QTimer, pyqtSignal

from .thumbnail import ThumbnailCard, ThumbnailLoader


class ExportSidebar(QWidget):
    """右側輸出縮圖側邊欄元件，負責輸出資料夾選擇、非同步縮圖載入與清單管理。"""

    folder_changed = pyqtSignal(str)

    def __init__(self, export_folder: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("sidebarArea")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(180)

        self.export_folder = export_folder
        self.selected_path = None
        self.thumbnail_cards = {}
        self.loader_thread = None

        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Toolbar
        toolbar = QFrame()
        toolbar.setObjectName("ToolbarFrame")
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(10, 8, 10, 8)
        toolbar_layout.setSpacing(6)

        self.btn_export = QPushButton("📤 輸出...")
        self.btn_export.setObjectName("SidebarActionButton")
        self.btn_export.setToolTip(self.export_folder or "選擇輸出資料夾")
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export.clicked.connect(self._on_choose_folder_clicked)
        toolbar_layout.addWidget(self.btn_export)

        self.lbl_image_count = QLabel("0/0")
        self.lbl_image_count.setObjectName("ImageCountLabel")
        toolbar_layout.addWidget(self.lbl_image_count)
        toolbar_layout.addStretch()

        layout.addWidget(toolbar, 0)

        # Scrollable list for thumbnails
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)

        self.scroll_widget = QWidget()
        self.scroll_widget.setObjectName("ScrollContent")
        self.scroll_layout = QVBoxLayout(self.scroll_widget)
        self.scroll_layout.setContentsMargins(8, 8, 8, 8)
        self.scroll_layout.setSpacing(6)
        self.scroll_layout.addStretch(1)

        self.scroll_area.setWidget(self.scroll_widget)
        layout.addWidget(self.scroll_area, 1)

    def set_export_button_enabled(self, enabled: bool):
        self.btn_export.setEnabled(enabled)

    def _on_choose_folder_clicked(self):
        default_dir = (
            self.export_folder
            if self.export_folder
            else os.path.join(os.path.expanduser("~"), "Desktop")
        )
        folder = QFileDialog.getExistingDirectory(self, "選擇輸出資料夾", default_dir)
        if folder:
            self.load_folder(folder)
            self.folder_changed.emit(folder)

    def stop_loader(self):
        """安全中止並釋放背景縮圖載入執行緒。"""
        if self.loader_thread and self.loader_thread.isRunning():
            self.loader_thread.stop()
            self.loader_thread.wait()
        if self.loader_thread is not None:
            self.loader_thread.deleteLater()
            self.loader_thread = None

    def load_folder(self, folder_path: str):
        self.export_folder = folder_path
        self.btn_export.setToolTip(folder_path or "選擇輸出資料夾")
        self.stop_loader()
        self.clear()

        self.loader_thread = ThumbnailLoader(folder_path)
        self.loader_thread.thumbnail_loaded.connect(self._on_thumbnail_loaded)
        self.loader_thread.finished_loading.connect(self.update_count)
        self.loader_thread.start()

    def clear(self):
        for card in list(self.thumbnail_cards.values()):
            card.clicked.disconnect(self.select_image)
            self.scroll_layout.removeWidget(card)
            card.deleteLater()
        self.thumbnail_cards.clear()
        self.update_count()

    def _add_card(self, file_path: str, pixmap) -> ThumbnailCard:
        card = ThumbnailCard(file_path, pixmap)
        card.clicked.connect(self.select_image)
        self.thumbnail_cards[file_path] = card
        self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, card)
        return card

    def _on_thumbnail_loaded(self, file_path: str, image):
        pixmap = QPixmap.fromImage(image)
        if pixmap.isNull():
            return
        card = self._add_card(file_path, pixmap)
        if self.selected_path == file_path:
            card.set_selected(True)
        self.update_count()

    def append_thumbnail(self, file_path: str, pixmap):
        """將新導出的影像縮圖加入列表尾端、設為選取狀態並捲動至底部。"""
        self._add_card(file_path, pixmap)
        self.select_image(file_path)
        QTimer.singleShot(50, self._scroll_to_bottom)

    def _scroll_to_bottom(self):
        scrollbar = self.scroll_area.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def select_image(self, file_path: str):
        if self.selected_path in self.thumbnail_cards:
            self.thumbnail_cards[self.selected_path].set_selected(False)

        self.selected_path = file_path
        if file_path in self.thumbnail_cards:
            self.thumbnail_cards[file_path].set_selected(True)

        self.update_count()

    def update_count(self):
        total = len(self.thumbnail_cards)
        if total == 0:
            self.lbl_image_count.setText("0/0")
            return
        if self.selected_path in self.thumbnail_cards:
            try:
                selected_index = list(self.thumbnail_cards.keys()).index(self.selected_path)
                self.lbl_image_count.setText(f"{selected_index + 1}/{total}")
            except ValueError:
                self.lbl_image_count.setText(f"0/{total}")
        else:
            self.lbl_image_count.setText(f"0/{total}")
