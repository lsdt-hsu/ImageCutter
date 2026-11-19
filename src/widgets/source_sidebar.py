import os
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QScrollArea, QFrame, QFileDialog
)
from PyQt6.QtGui import QPixmap
from PyQt6.QtCore import Qt, QTimer, pyqtSignal

from .thumbnail import ThumbnailCard, ThumbnailLoader


class SourceSidebar(QWidget):
    """左側來源圖檔側邊欄元件，負責來源資料夾選擇、非同步縮圖載入與圖檔切換。"""

    folder_selected = pyqtSignal(str)
    image_selected = pyqtSignal(str)

    def __init__(self, source_folder: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("sourceSidebarArea")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(180)

        self.source_folder = source_folder
        self.file_paths: list[str] = []
        self.selected_path: str | None = None
        self.thumbnail_cards: dict[str, ThumbnailCard] = {}
        self.loader_thread: ThumbnailLoader | None = None
        self._interaction_enabled = True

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

        self.btn_source = QPushButton("📁 來源...")
        self.btn_source.setObjectName("SidebarActionButton")
        self.btn_source.setToolTip(self.source_folder or "選擇來源資料夾")
        self.btn_source.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_source.clicked.connect(self._on_choose_folder_clicked)
        toolbar_layout.addWidget(self.btn_source)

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

    def set_interaction_enabled(self, enabled: bool):
        """在工具模式（選取框／一刀切／遮罩）時停用資料夾切換與圖檔點擊。"""
        self._interaction_enabled = enabled
        self.btn_source.setEnabled(enabled)

    def _on_choose_folder_clicked(self):
        default_dir = (
            self.source_folder
            if self.source_folder and os.path.exists(self.source_folder)
            else os.path.join(os.path.expanduser("~"), "Desktop")
        )
        folder = QFileDialog.getExistingDirectory(self, "選擇要載入的來源資料夾", default_dir)
        if folder:
            self.folder_selected.emit(folder)

    def stop_loader(self):
        """安全中止並釋放背景縮圖載入執行緒。"""
        if self.loader_thread and self.loader_thread.isRunning():
            self.loader_thread.stop()
            self.loader_thread.wait()
        if self.loader_thread is not None:
            self.loader_thread.deleteLater()
            self.loader_thread = None

    def load_folder(self, folder_path: str, files: list[str] | None = None):
        self.source_folder = folder_path
        self.btn_source.setToolTip(folder_path)
        self.lbl_image_count.setToolTip(folder_path)
        self.stop_loader()
        self.clear()

        self.file_paths = list(files) if files is not None else []
        self.update_count()

        if folder_path and (files is None or len(files) > 0):
            self.loader_thread = ThumbnailLoader(folder_path, files=files)
            self.loader_thread.thumbnail_loaded.connect(self._on_thumbnail_loaded)
            self.loader_thread.finished_loading.connect(self.update_count)
            self.loader_thread.start()

    def clear(self):
        for card in list(self.thumbnail_cards.values()):
            card.clicked.disconnect(self._on_card_clicked)
            self.scroll_layout.removeWidget(card)
            card.deleteLater()
        self.thumbnail_cards.clear()
        self.file_paths = []
        self.selected_path = None
        self.update_count()

    def _add_card(self, file_path: str, pixmap) -> ThumbnailCard:
        card = ThumbnailCard(file_path, pixmap, show_filename=True)
        card.clicked.connect(self._on_card_clicked)
        self.thumbnail_cards[file_path] = card
        self.scroll_layout.insertWidget(self.scroll_layout.count() - 1, card)
        return card

    def _on_card_clicked(self, file_path: str):
        if not self._interaction_enabled:
            return
        if file_path == self.selected_path:
            return
        self.select_image(file_path, scroll_into_view=False)
        self.image_selected.emit(file_path)

    def _on_thumbnail_loaded(self, file_path: str, image):
        pixmap = QPixmap.fromImage(image)
        if pixmap.isNull():
            return
        card = self._add_card(file_path, pixmap)
        if self.selected_path == file_path:
            card.set_selected(True)
        self.update_count()

    def _ensure_card_visible(self, file_path: str):
        card = self.thumbnail_cards.get(file_path)
        if card is not None:
            self.scroll_area.ensureWidgetVisible(card, 0, 24)

    def select_image(self, file_path: str | None, scroll_into_view: bool = True):
        if self.selected_path in self.thumbnail_cards:
            self.thumbnail_cards[self.selected_path].set_selected(False)

        self.selected_path = file_path
        if file_path and file_path in self.thumbnail_cards:
            self.thumbnail_cards[file_path].set_selected(True)
            if scroll_into_view:
                QTimer.singleShot(0, lambda p=file_path: self._ensure_card_visible(p))

        self.update_count()

    def update_count(self):
        ordered_paths = self.file_paths if self.file_paths else list(self.thumbnail_cards.keys())
        total = len(ordered_paths)
        if total == 0:
            self.lbl_image_count.setText("0/0")
            return
        if self.selected_path in ordered_paths:
            selected_index = ordered_paths.index(self.selected_path)
            self.lbl_image_count.setText(f"{selected_index + 1}/{total}")
        else:
            self.lbl_image_count.setText(f"0/{total}")
