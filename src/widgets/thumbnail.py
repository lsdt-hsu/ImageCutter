import os
from collections import OrderedDict, deque

from PyQt6.QtCore import (
    Qt, QAbstractListModel, QModelIndex, QMutex, QMutexLocker,
    QRect, QRectF, QSize, QThread, QTimer, QWaitCondition, pyqtSignal
)
from PyQt6.QtGui import (
    QColor, QFont, QFontMetrics, QImage, QImageReader,
    QPainter, QPainterPath, QPen, QPixmap
)
from PyQt6.QtWidgets import (
    QAbstractItemView, QListView, QStyle, QStyledItemDelegate,
    QStyleOptionViewItem, QToolTip
)

from src.constants import (
    VALID_IMAGE_EXTS,
    THUMBNAIL_SIZE,
    THUMBNAIL_CACHE_MAX_ITEMS,
    THUMBNAIL_PREFETCH_MARGIN,
)
from src.utils import natural_sort_key_fn


def scan_image_files(folder_path: str) -> list[str]:
    """使用 os.scandir 快速掃描資料夾內支援的影像檔案並自然排序。"""
    if not folder_path or not os.path.isdir(folder_path):
        return []
    files: list[str] = []
    try:
        with os.scandir(folder_path) as entries:
            for entry in entries:
                try:
                    if entry.is_file() and entry.name.lower().endswith(VALID_IMAGE_EXTS):
                        files.append(entry.path)
                except OSError:
                    continue
    except OSError:
        return []
    files.sort(key=natural_sort_key_fn)
    return files


class ThumbnailCache:
    """固定容量的 LRU 縮圖快取，避免大量檔案導致記憶體無上限成長。"""

    def __init__(self, max_items: int = THUMBNAIL_CACHE_MAX_ITEMS):
        self.max_items = max(1, max_items)
        self._cache: OrderedDict[str, QPixmap] = OrderedDict()

    def get(self, file_path: str) -> QPixmap | None:
        pixmap = self._cache.get(file_path)
        if pixmap is not None:
            self._cache.move_to_end(file_path)
        return pixmap

    def put(self, file_path: str, pixmap: QPixmap) -> None:
        if file_path in self._cache:
            self._cache.move_to_end(file_path)
        self._cache[file_path] = pixmap
        while len(self._cache) > self.max_items:
            self._cache.popitem(last=False)

    def contains(self, file_path: str) -> bool:
        return file_path in self._cache

    def clear(self) -> None:
        self._cache.clear()

    def __len__(self) -> int:
        return len(self._cache)


class ThumbnailWorker(QThread):
    """按需背景縮圖解碼執行緒：僅解碼可視區與緩衝區項目，空閒時休眠。"""

    # 注意：QPixmap 只能在主執行緒建立，背景執行緒傳遞執行緒安全的 QImage
    thumbnail_ready = pyqtSignal(int, str, QImage)
    thumbnail_failed = pyqtSignal(int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mutex = QMutex()
        self._cond = QWaitCondition()
        self._queue: deque[tuple[int, str]] = deque()
        self._generation = 0
        self._stop_requested = False

    def request_paths(self, paths: list[str], generation: int) -> None:
        """以最新優先順序取代待解碼佇列（可視區在前、緩衝區在後）。"""
        with QMutexLocker(self._mutex):
            if self._stop_requested:
                return
            self._generation = generation
            self._queue.clear()
            for p in paths:
                self._queue.append((generation, p))
            if self._queue:
                self._cond.wakeOne()

    def invalidate(self, generation: int) -> None:
        """切換資料夾或清空時，立即丟棄舊世代尚未開始的解碼任務。"""
        with QMutexLocker(self._mutex):
            self._generation = generation
            self._queue.clear()

    def stop(self) -> None:
        with QMutexLocker(self._mutex):
            self._stop_requested = True
            self._queue.clear()
            self._cond.wakeAll()

    def run(self) -> None:
        while True:
            self._mutex.lock()
            while not self._stop_requested and not self._queue:
                self._cond.wait(self._mutex)

            if self._stop_requested:
                self._mutex.unlock()
                break

            gen, file_path = self._queue.popleft()
            if gen != self._generation:
                self._mutex.unlock()
                continue
            self._mutex.unlock()

            qimg = self._decode_thumbnail(file_path)

            with QMutexLocker(self._mutex):
                if self._stop_requested or gen != self._generation:
                    continue

            if qimg is not None and not qimg.isNull():
                self.thumbnail_ready.emit(gen, file_path, qimg)
            else:
                self.thumbnail_failed.emit(gen, file_path)

    @staticmethod
    def _decode_thumbnail(file_path: str) -> QImage | None:
        try:
            if not os.path.exists(file_path) or os.path.getsize(file_path) == 0:
                return None

            reader = QImageReader(file_path)
            reader.setAutoTransform(True)
            orig_size = reader.size()
            if orig_size.isValid():
                if orig_size.width() > THUMBNAIL_SIZE or orig_size.height() > THUMBNAIL_SIZE:
                    thumb_size = orig_size.scaled(
                        THUMBNAIL_SIZE,
                        THUMBNAIL_SIZE,
                        Qt.AspectRatioMode.KeepAspectRatio,
                    )
                    reader.setScaledSize(thumb_size)
                return reader.read()
        except Exception:
            return None
        return None


class ThumbnailListModel(QAbstractListModel):
    """虛擬化縮圖清單資料模型，搭配 LRU 快取與 O(1) 路徑索引查詢。"""

    FilePathRole = Qt.ItemDataRole.UserRole + 1
    FilenameRole = Qt.ItemDataRole.UserRole + 2
    PixmapRole = Qt.ItemDataRole.UserRole + 3

    def __init__(self, cache_max_items: int = THUMBNAIL_CACHE_MAX_ITEMS, parent=None):
        super().__init__(parent)
        self._files: list[str] = []
        self._path_to_row: dict[str, int] = {}
        self._cache = ThumbnailCache(max_items=cache_max_items)
        self._failed: set[str] = set()
        self._generation = 0

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def files(self) -> list[str]:
        return self._files

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._files)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = index.row()
        if row < 0 or row >= len(self._files):
            return None

        file_path = self._files[row]
        if role == self.FilePathRole:
            return file_path
        if role in (self.FilenameRole, Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return os.path.basename(file_path)
        if role == self.PixmapRole:
            return self._cache.get(file_path)
        return None

    def set_files(self, files: list[str]) -> int:
        self.beginResetModel()
        self._generation += 1
        self._files = list(files)
        self._path_to_row = {p: i for i, p in enumerate(self._files)}
        self._cache.clear()
        self._failed.clear()
        self.endResetModel()
        return self._generation

    def append_file(self, file_path: str, pixmap: QPixmap | None = None) -> int:
        """於清單尾端加入單一圖檔並可選擇預填縮圖快取。"""
        cached_pm = self._prepare_pixmap(pixmap)
        existing_row = self._path_to_row.get(file_path, -1)
        if existing_row >= 0:
            if cached_pm is not None:
                self._cache.put(file_path, cached_pm)
                self._failed.discard(file_path)
                idx = self.index(existing_row, 0)
                self.dataChanged.emit(idx, idx, [self.PixmapRole])
            return existing_row

        row = len(self._files)
        self.beginInsertRows(QModelIndex(), row, row)
        self._files.append(file_path)
        self._path_to_row[file_path] = row
        if cached_pm is not None:
            self._cache.put(file_path, cached_pm)
        self._failed.discard(file_path)
        self.endInsertRows()
        return row

    def clear(self) -> int:
        return self.set_files([])

    def row_of(self, file_path: str | None) -> int:
        if not file_path:
            return -1
        return self._path_to_row.get(file_path, -1)

    def file_at(self, row: int) -> str | None:
        if 0 <= row < len(self._files):
            return self._files[row]
        return None

    def needs_loading(self, file_path: str) -> bool:
        return not self._cache.contains(file_path) and file_path not in self._failed

    def on_thumbnail_ready(self, generation: int, file_path: str, image: QImage) -> None:
        if generation != self._generation:
            return
        row = self._path_to_row.get(file_path, -1)
        if row < 0:
            return
        pixmap = QPixmap.fromImage(image)
        if pixmap.isNull():
            self._failed.add(file_path)
            return
        self._cache.put(file_path, pixmap)
        idx = self.index(row, 0)
        self.dataChanged.emit(idx, idx, [self.PixmapRole])

    def on_thumbnail_failed(self, generation: int, file_path: str) -> None:
        if generation != self._generation:
            return
        self._failed.add(file_path)

    @staticmethod
    def _prepare_pixmap(pixmap: QPixmap | None) -> QPixmap | None:
        if pixmap is None or pixmap.isNull():
            return None
        if pixmap.width() > THUMBNAIL_SIZE or pixmap.height() > THUMBNAIL_SIZE:
            return pixmap.scaled(
                THUMBNAIL_SIZE,
                THUMBNAIL_SIZE,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        return pixmap


class ThumbnailDelegate(QStyledItemDelegate):
    """自訂縮圖卡片繪製器：還原卡片圓角、Hover/選取高亮、圖片比例置中與中間省略檔名。"""

    OUTER_H_MARGIN = 8
    OUTER_V_MARGIN = 3
    INNER_PADDING = 6
    FILENAME_HEIGHT = 16
    FILENAME_SPACING = 4

    COMPACT_H_GAP = 3
    COMPACT_V_GAP = 3
    COMPACT_DIVIDER_HEIGHT = 1

    COLOR_CARD_BG = QColor("#1e293b")
    COLOR_CARD_BORDER = QColor("#334155")
    COLOR_HOVER_BG = QColor("#334155")
    COLOR_HOVER_BORDER = QColor("#475569")
    COLOR_SELECTED_BG = QColor("#1e1b4b")
    COLOR_SELECTED_BORDER = QColor("#6366f1")
    COLOR_IMG_BG = QColor("#0b0f19")
    COLOR_PLACEHOLDER_BORDER = QColor("#1e293b")
    COLOR_TEXT = QColor("#94a3b8")
    COLOR_TEXT_SELECTED = QColor("#e2e8f0")

    COLOR_COMPACT_HOVER_BG = QColor("#1e293b")
    COLOR_COMPACT_SELECTED_BG = QColor("#3730a3")
    COLOR_COMPACT_DIVIDER = QColor("#334155")
    COLOR_COMPACT_TEXT_SELECTED = QColor("#ffffff")

    def __init__(self, show_filename: bool = False, parent=None):
        super().__init__(parent)
        self.show_filename = show_filename
        self.compact_mode = False
        self.outer_h_margin = self.OUTER_H_MARGIN
        self.outer_v_margin = self.OUTER_V_MARGIN
        self.inner_padding = self.INNER_PADDING
        self.filename_height = self.FILENAME_HEIGHT
        self.filename_spacing = self.FILENAME_SPACING
        self.card_height_ratio = 1.0
        self.filename_font_px = 11

    def set_compact_mode(self, compact: bool) -> None:
        self.compact_mode = bool(compact)
        if self.compact_mode:
            self.outer_h_margin = self.COMPACT_H_GAP
            self.outer_v_margin = self.COMPACT_V_GAP
            self.inner_padding = 0
            self.filename_height = 14
            self.filename_spacing = 2
            self.card_height_ratio = 0.72
            self.filename_font_px = 10
        else:
            self.outer_h_margin = self.OUTER_H_MARGIN
            self.outer_v_margin = self.OUTER_V_MARGIN
            self.inner_padding = self.INNER_PADDING
            self.filename_height = self.FILENAME_HEIGHT
            self.filename_spacing = self.FILENAME_SPACING
            self.card_height_ratio = 1.0
            self.filename_font_px = 11

    def item_height_for_width(self, viewport_width: int) -> int:
        if self.compact_mode:
            img_w = max(64, viewport_width - self.COMPACT_H_GAP * 2)
            img_h = int(round(img_w * self.card_height_ratio))
            extra = (self.filename_height + self.filename_spacing) if self.show_filename else 0
            return img_h + extra + self.COMPACT_V_GAP * 2 + self.COMPACT_DIVIDER_HEIGHT

        card_w = max(80, viewport_width - self.outer_h_margin * 2)
        img_base_h = int(round(card_w * self.card_height_ratio))
        extra = (self.filename_height + self.filename_spacing) if self.show_filename else 0
        card_h = img_base_h + extra
        return card_h + self.outer_v_margin * 2

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        widget = option.widget
        viewport_w = widget.viewport().width() if widget is not None else 180
        if viewport_w <= 0:
            viewport_w = 180
        return QSize(viewport_w, self.item_height_for_width(viewport_w))

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        if self.compact_mode:
            self._paint_compact(painter, option, index)
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        card_rect = option.rect.adjusted(
            self.outer_h_margin,
            self.outer_v_margin,
            -self.outer_h_margin,
            -self.outer_v_margin,
        )

        # 卡片背景與邊框
        if is_selected:
            bg_color = self.COLOR_SELECTED_BG
            border_color = self.COLOR_SELECTED_BORDER
        elif is_hovered:
            bg_color = self.COLOR_HOVER_BG
            border_color = self.COLOR_HOVER_BORDER
        else:
            bg_color = self.COLOR_CARD_BG
            border_color = self.COLOR_CARD_BORDER

        card_rect_f = QRectF(card_rect).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(bg_color)
        painter.setPen(QPen(border_color, 1.0))
        painter.drawRoundedRect(card_rect_f, 8.0, 8.0)

        # 計算圖片區與檔名區
        pad = self.inner_padding
        if self.show_filename:
            img_h = max(1, card_rect.height() - pad * 2 - self.filename_height - self.filename_spacing)
            img_rect = QRect(
                card_rect.left() + pad,
                card_rect.top() + pad,
                max(1, card_rect.width() - pad * 2),
                img_h,
            )
            text_rect = QRect(
                card_rect.left() + pad,
                img_rect.bottom() + 1 + self.filename_spacing,
                max(1, card_rect.width() - pad * 2),
                self.filename_height,
            )
        else:
            img_rect = card_rect.adjusted(pad, pad, -pad, -pad)
            text_rect = QRect()

        # 圖片容器圓角背景
        img_path = QPainterPath()
        img_path.addRoundedRect(QRectF(img_rect), 4.0, 4.0)
        painter.fillPath(img_path, self.COLOR_IMG_BG)

        pixmap = index.data(ThumbnailListModel.PixmapRole)
        if isinstance(pixmap, QPixmap) and not pixmap.isNull():
            scaled_size = pixmap.size().scaled(
                img_rect.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
            )
            x = img_rect.left() + (img_rect.width() - scaled_size.width()) // 2
            y = img_rect.top() + (img_rect.height() - scaled_size.height()) // 2
            target_rect = QRect(x, y, scaled_size.width(), scaled_size.height())

            painter.save()
            painter.setClipPath(img_path)
            painter.drawPixmap(target_rect, pixmap)
            painter.restore()
        else:
            painter.setPen(QPen(self.COLOR_PLACEHOLDER_BORDER, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(img_rect).adjusted(0.5, 0.5, -0.5, -0.5), 4.0, 4.0)

        # 底部單行省略檔名
        if self.show_filename and text_rect.isValid():
            filename = index.data(ThumbnailListModel.FilenameRole) or ""
            font = QFont(option.font)
            font.setPixelSize(self.filename_font_px)
            font.setWeight(QFont.Weight.DemiBold if is_selected else QFont.Weight.Normal)
            painter.setFont(font)
            painter.setPen(self.COLOR_TEXT_SELECTED if is_selected else self.COLOR_TEXT)

            metrics = QFontMetrics(font)
            avail_w = max(0, text_rect.width() - 4)
            elided = metrics.elidedText(filename, Qt.TextElideMode.ElideMiddle, avail_w)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, elided)

        painter.restore()

    def _paint_compact(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex,
    ) -> None:
        """精簡模式：無卡片外框，以底色區分選取／Hover、極窄外距、項目間 1px 細線分隔。"""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        content_rect = option.rect.adjusted(0, 0, 0, -self.COMPACT_DIVIDER_HEIGHT)
        if is_selected:
            painter.fillRect(content_rect, self.COLOR_COMPACT_SELECTED_BG)
        elif is_hovered:
            painter.fillRect(content_rect, self.COLOR_COMPACT_HOVER_BG)

        h_gap = self.COMPACT_H_GAP
        v_gap = self.COMPACT_V_GAP
        if self.show_filename:
            img_h = max(1, content_rect.height() - v_gap * 2 - self.filename_height - self.filename_spacing)
            img_rect = QRect(
                content_rect.left() + h_gap,
                content_rect.top() + v_gap,
                max(1, content_rect.width() - h_gap * 2),
                img_h,
            )
            text_rect = QRect(
                content_rect.left() + h_gap,
                img_rect.bottom() + 1 + self.filename_spacing,
                max(1, content_rect.width() - h_gap * 2),
                self.filename_height,
            )
        else:
            img_rect = content_rect.adjusted(h_gap, v_gap, -h_gap, -v_gap)
            text_rect = QRect()

        pixmap = index.data(ThumbnailListModel.PixmapRole)
        if isinstance(pixmap, QPixmap) and not pixmap.isNull():
            scaled_size = pixmap.size().scaled(
                img_rect.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
            )
            x = img_rect.left() + (img_rect.width() - scaled_size.width()) // 2
            y = img_rect.top() + (img_rect.height() - scaled_size.height()) // 2
            target_rect = QRect(x, y, scaled_size.width(), scaled_size.height())
            painter.fillRect(target_rect, self.COLOR_IMG_BG)
            painter.drawPixmap(target_rect, pixmap)
        else:
            painter.fillRect(img_rect, self.COLOR_IMG_BG)
            painter.setPen(QPen(self.COLOR_PLACEHOLDER_BORDER, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(img_rect).adjusted(0.5, 0.5, -0.5, -0.5))

        if self.show_filename and text_rect.isValid():
            filename = index.data(ThumbnailListModel.FilenameRole) or ""
            font = QFont(option.font)
            font.setPixelSize(self.filename_font_px)
            font.setWeight(QFont.Weight.DemiBold if is_selected else QFont.Weight.Normal)
            painter.setFont(font)
            painter.setPen(self.COLOR_COMPACT_TEXT_SELECTED if is_selected else self.COLOR_TEXT)

            metrics = QFontMetrics(font)
            avail_w = max(0, text_rect.width() - 2)
            elided = metrics.elidedText(filename, Qt.TextElideMode.ElideMiddle, avail_w)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, elided)

        model = index.model()
        row_count = model.rowCount() if model is not None else 0
        if index.row() < row_count - 1:
            painter.fillRect(
                option.rect.left(),
                option.rect.bottom(),
                option.rect.width(),
                self.COMPACT_DIVIDER_HEIGHT,
                self.COLOR_COMPACT_DIVIDER,
            )

        painter.restore()


class ThumbnailListView(QListView):
    """虛擬化縮圖清單視圖：整合可視區按需載入、寬度自適應、Tooltip 與互動鎖定。"""

    item_clicked = pyqtSignal(str)

    def __init__(
        self,
        show_filename: bool = False,
        cache_max_items: int = THUMBNAIL_CACHE_MAX_ITEMS,
        prefetch_margin: int = THUMBNAIL_PREFETCH_MARGIN,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("ThumbnailListView")
        self._prefetch_margin = max(0, prefetch_margin)
        self._interaction_enabled = True

        self._model = ThumbnailListModel(cache_max_items=cache_max_items, parent=self)
        self._delegate = ThumbnailDelegate(show_filename=show_filename, parent=self)
        self.setModel(self._model)
        self.setItemDelegate(self._delegate)

        # 虛擬化與捲動設定
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setViewportMargins(0, 5, 0, 5)
        self.verticalScrollBar().setSingleStep(24)

        # 背景按需解碼器
        self._worker: ThumbnailWorker | None = None

        # 可視區載入排程 debounce
        self._load_timer = QTimer(self)
        self._load_timer.setSingleShot(True)
        self._load_timer.setInterval(20)
        self._load_timer.timeout.connect(self._dispatch_visible_load)

        self.verticalScrollBar().valueChanged.connect(self.schedule_visible_load)
        self._model.modelReset.connect(self.schedule_visible_load)

    @property
    def thumbnail_model(self) -> ThumbnailListModel:
        return self._model

    def _ensure_worker(self) -> ThumbnailWorker:
        if self._worker is None:
            self._worker = ThumbnailWorker(self)
            self._worker.thumbnail_ready.connect(self._model.on_thumbnail_ready)
            self._worker.thumbnail_failed.connect(self._model.on_thumbnail_failed)
            self._worker.start()
        elif not self._worker.isRunning():
            self._worker.start()
        return self._worker

    def stop_loader(self) -> None:
        """安全中止並釋放背景縮圖解碼執行緒。"""
        self._load_timer.stop()
        if self._worker is not None:
            if self._worker.isRunning():
                self._worker.stop()
                self._worker.wait()
            self._worker.deleteLater()
            self._worker = None

    def set_interaction_enabled(self, enabled: bool) -> None:
        self._interaction_enabled = enabled
        if not enabled:
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)

    def set_compact_mode(self, compact: bool) -> None:
        self._delegate.set_compact_mode(compact)
        if compact:
            self.setViewportMargins(0, 0, 0, 0)
        else:
            self.setViewportMargins(0, 5, 0, 5)
        self.scheduleDelayedItemsLayout()
        self.viewport().update()
        self.schedule_visible_load()

    def set_files(self, files: list[str]) -> None:
        gen = self._model.set_files(files)
        if self._worker is not None:
            self._worker.invalidate(gen)
        self.clearSelection()
        self.verticalScrollBar().setValue(0)
        self.schedule_visible_load()

    def append_file(self, file_path: str, pixmap: QPixmap | None = None) -> int:
        row = self._model.append_file(file_path, pixmap=pixmap)
        self.schedule_visible_load()
        return row

    def clear_files(self) -> None:
        gen = self._model.clear()
        if self._worker is not None:
            self._worker.invalidate(gen)
        self.clearSelection()

    def select_path(self, file_path: str | None, scroll_into_view: bool = True) -> int:
        row = self._model.row_of(file_path)
        if row < 0:
            self.clearSelection()
            return -1
        idx = self._model.index(row, 0)
        self.setCurrentIndex(idx)
        if scroll_into_view:
            self.scrollTo(idx, QAbstractItemView.ScrollHint.EnsureVisible)
            self.schedule_visible_load()
        return row

    def schedule_visible_load(self) -> None:
        if not self.isVisible() or self._model.rowCount() == 0:
            return
        self._load_timer.start()

    def _dispatch_visible_load(self) -> None:
        if not self.isVisible():
            return
        count = self._model.rowCount()
        if count == 0:
            return

        viewport_w = self.viewport().width()
        viewport_h = self.viewport().height()
        if viewport_w <= 0 or viewport_h <= 0:
            return

        item_h = max(1, self._delegate.item_height_for_width(viewport_w))
        scroll_y = self.verticalScrollBar().value()

        first_row = max(0, scroll_y // item_h)
        last_row = min(count - 1, (scroll_y + viewport_h) // item_h + 1)

        # 建立優先清單：可視區最優先，接著往上下兩側交錯擴展預載
        ordered_rows: list[int] = list(range(first_row, last_row + 1))
        for offset in range(1, self._prefetch_margin + 1):
            below = last_row + offset
            above = first_row - offset
            if below < count:
                ordered_rows.append(below)
            if above >= 0:
                ordered_rows.append(above)

        paths_to_load: list[str] = []
        for row in ordered_rows:
            path = self._model.file_at(row)
            if path and self._model.needs_loading(path):
                paths_to_load.append(path)

        if paths_to_load:
            worker = self._ensure_worker()
            worker.request_paths(paths_to_load, self._model.generation)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.scheduleDelayedItemsLayout()
        self.schedule_visible_load()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.scheduleDelayedItemsLayout()
        self.schedule_visible_load()

    def mouseMoveEvent(self, event) -> None:
        index = self.indexAt(event.pos())
        if self._interaction_enabled and index.isValid():
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if not self._interaction_enabled:
            event.ignore()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            index = self.indexAt(event.pos())
            if index.isValid():
                file_path = index.data(ThumbnailListModel.FilePathRole)
                if file_path:
                    self.item_clicked.emit(file_path)
            event.accept()
            return
        super().mousePressEvent(event)

    def viewportEvent(self, event) -> bool:
        if event.type() == event.Type.ToolTip:
            index = self.indexAt(event.pos())
            if index.isValid():
                filename = index.data(ThumbnailListModel.FilenameRole)
                if filename:
                    QToolTip.showText(event.globalPos(), filename, self.viewport())
                    return True
            QToolTip.hideText()
            return True
        return super().viewportEvent(event)
