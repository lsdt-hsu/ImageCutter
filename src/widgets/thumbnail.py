from PyQt6.QtWidgets import QLabel, QFrame, QVBoxLayout, QSizePolicy
from PyQt6.QtGui import QPixmap, QImageReader
from PyQt6.QtCore import Qt, pyqtSignal, QThread

from src.constants import VALID_IMAGE_EXTS, THUMBNAIL_SIZE
from src.utils import natural_sort_key_fn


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
        try:
            if not self.folder_path or not __import__('os').path.exists(self.folder_path):
                return

            import os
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

                if os.path.getsize(file_path) == 0:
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
                        pixmap = QPixmap.fromImage(qimg)
                        self.thumbnail_loaded.emit(file_path, pixmap)

                # Small sleep to keep UI highly responsive
                self.msleep(15)
        except Exception as e:
            print(f"Error loading images: {e}")
        self.finished_loading.emit()

    def stop(self):
        self.is_running = False
