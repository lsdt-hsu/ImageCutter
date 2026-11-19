import os
from PyQt6.QtWidgets import QLabel, QFrame, QVBoxLayout, QSizePolicy
from PyQt6.QtGui import QPixmap, QImage, QImageReader, QFontMetrics, QPainter
from PyQt6.QtCore import Qt, pyqtSignal, QThread, QTimer

from src.constants import VALID_IMAGE_EXTS, THUMBNAIL_SIZE
from src.utils import natural_sort_key_fn


class ElidedFilenameLabel(QLabel):
    """單行檔名標籤：在 paintEvent 中自動中間省略，不觸發額外排版遞迴。"""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self._full_text = text
        self.setObjectName("ThumbnailFilenameLabel")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(16)

    def paintEvent(self, event):
        painter = QPainter(self)
        metrics = QFontMetrics(self.font())
        avail_w = max(0, self.width() - 4)
        elided = metrics.elidedText(self._full_text, Qt.TextElideMode.ElideMiddle, avail_w)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, elided)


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

    def __init__(self, file_path, thumbnail_pixmap, show_filename=False, parent=None):
        super().__init__(parent)
        self.file_path = file_path
        self.filename = os.path.basename(file_path)
        self.show_filename = show_filename
        self.setProperty("selected", "false")
        self.setObjectName("ThumbnailCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(self.filename)

        # Vertical layout for square container (+ optional filename footer)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4 if show_filename else 0)

        # Image thumbnail preview (dynamic resizing)
        self.img_label = ThumbnailLabel()
        self.img_label.setStyleSheet("border-radius: 4px; background-color: #0b0f19;")
        self.img_label.set_pixmap(thumbnail_pixmap)
        layout.addWidget(self.img_label, 1)

        self.name_label = None
        if show_filename:
            self.name_label = ElidedFilenameLabel(self.filename)
            layout.addWidget(self.name_label, 0)

        self._height_sync_pending = False

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.file_path)

    def set_selected(self, selected):
        self.setProperty("selected", "true" if selected else "false")
        self.style().polish(self)
        self.update()

    def _sync_aspect_height(self):
        self._height_sync_pending = False
        w = self.width()
        target_h = w + 20 if self.show_filename else w
        if w > 0 and self.height() != target_h:
            self.setFixedHeight(target_h)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w = self.width()
        target_h = w + 20 if self.show_filename else w
        if w > 0 and self.height() != target_h and not self._height_sync_pending:
            self._height_sync_pending = True
            QTimer.singleShot(0, self._sync_aspect_height)


# Background thread worker for loading folder images and generating thumbnails
class ThumbnailLoader(QThread):
    # 注意：QPixmap 只能在主執行緒（GUI 執行緒）建立，背景執行緒必須傳遞執行緒安全的 QImage
    thumbnail_loaded = pyqtSignal(str, QImage)
    finished_loading = pyqtSignal()

    def __init__(self, folder_path, files=None):
        super().__init__()
        self.folder_path = folder_path
        self.files = list(files) if files is not None else None
        self.is_running = True

    def run(self):
        try:
            if self.files is not None:
                files = self.files
            else:
                if not self.folder_path or not os.path.exists(self.folder_path):
                    return
                # Scan and filter images
                files = [
                    os.path.join(self.folder_path, f)
                    for f in os.listdir(self.folder_path)
                    if f.lower().endswith(VALID_IMAGE_EXTS)
                ]
                # Sort naturally
                files.sort(key=natural_sort_key_fn)

            for file_path in files:
                if not self.is_running:
                    break

                if not os.path.exists(file_path) or os.path.getsize(file_path) == 0:
                    continue

                # Read image dynamically with scaling
                reader = QImageReader(file_path)
                reader.setAutoTransform(True)
                orig_size = reader.size()
                if orig_size.isValid():
                    # Generate larger thumbnail size to ensure crisp display on up to 360px sidebar
                    thumb_size = orig_size.scaled(THUMBNAIL_SIZE, THUMBNAIL_SIZE, Qt.AspectRatioMode.KeepAspectRatio)
                    reader.setScaledSize(thumb_size)
                    qimg = reader.read()
                    if not qimg.isNull():
                        self.thumbnail_loaded.emit(file_path, qimg)

                # Small sleep to keep UI highly responsive
                self.msleep(15)
        except Exception as e:
            print(f"Error loading images: {e}")
        self.finished_loading.emit()

    def stop(self):
        self.is_running = False
