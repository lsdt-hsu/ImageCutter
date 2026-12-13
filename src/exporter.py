import os
import re
from typing import Optional
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmap
from PyQt6.QtCore import Qt, QPoint

from src.constants import (
    VALID_IMAGE_EXTS,
    THUMBNAIL_SIZE,
    EXPORT_FORMAT_PNG,
    DEFAULT_EXPORT_FORMAT,
    DEFAULT_MASK_COLOR,
    EXT_TO_QT_FORMAT,
)
from src.utils import natural_sort_key_fn
from src.cutters.base import MaskItem
from src.cutters.helpers import normalize_inclusive_rect
from src.i18n import t


class ExportError(Exception):
    """導出影像過程中的業務錯誤（可直接向使用者顯示訊息）。"""


def normalize_crop_rect(p1: QPoint, p2: QPoint) -> tuple[int, int, int, int]:
    """將兩角點正規化為含端點的 (left, top, width, height)。"""
    return normalize_inclusive_rect(p1, p2)


def resolve_export_target(source_path: str, export_format: str) -> tuple[str, str, int]:
    """
    依輸出格式設定與來源副檔名決定實際輸出的 (副檔名, Qt 格式名稱, 壓縮品質)。
    GIF 在原格式設定下亦固定以 PNG 輸出。
    """
    if export_format == EXPORT_FORMAT_PNG:
        return ".png", "PNG", -1

    src_ext = os.path.splitext(source_path)[1].lower()
    if src_ext == ".gif" or src_ext not in EXT_TO_QT_FORMAT:
        return ".png", "PNG", -1

    qt_fmt, quality = EXT_TO_QT_FORMAT[src_ext]
    return src_ext, qt_fmt, quality


def get_next_export_filename(export_folder: str, ext: str = ".png") -> str:
    """依目標資料夾內現有影像自然排序後的最後一個檔名，產生下一個遞增編號檔名。"""
    files = [
        f for f in os.listdir(export_folder)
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

    return f"{new_stem}{ext}"


def _apply_masks_to_image(
    image: QImage,
    applied_masks: list[MaskItem],
    *,
    offset: Optional[QPoint] = None,
) -> QImage:
    """將已套用遮罩依序繪製到指定 QImage 上（必要時轉為 ARGB32_Premultiplied）。"""
    if image.format() != QImage.Format.Format_ARGB32_Premultiplied:
        image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    image_painter = QPainter(image)
    image_painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if offset is not None and (offset.x() != 0 or offset.y() != 0):
        image_painter.translate(-float(offset.x()), -float(offset.y()))
    for mask in applied_masks:
        mask.draw(image_painter, alpha=255, scale=1.0, margin_offset=0.0)
    image_painter.end()
    return image


def export_cropped_image(
    source_path: str,
    p1: QPoint,
    p2: QPoint,
    applied_masks: list[MaskItem],
    export_folder: str,
    export_format: str = DEFAULT_EXPORT_FORMAT,
    fallback_bg_color: str = DEFAULT_MASK_COLOR,
    base_image: Optional[QImage] = None,
) -> tuple[str, QPixmap]:
    """
    讀取原圖（或使用記憶體暫存圖片）、依序套用各遮罩（依每筆遮罩獨立記錄的實色或全透明）、裁切指定區域並以自動編號儲存，同時回傳縮圖。

    Returns:
        (output_file_path, thumbnail_pixmap)
    Raises:
        ValueError: 裁切寬或高 <= 0
        ExportError: 讀取原圖或寫入輸出檔失敗
    """
    left, top, w, h = normalize_crop_rect(p1, p2)
    if w <= 0 or h <= 0:
        raise ValueError(t("error.invalid_crop_size"))

    if base_image is not None and not base_image.isNull():
        if applied_masks:
            working_image = _apply_masks_to_image(base_image.copy(), applied_masks)
            cropped_image = working_image.copy(left, top, w, h)
            working_image = None
        else:
            cropped_image = base_image.copy(left, top, w, h)
    else:
        original_image = QImage(source_path)
        if original_image.isNull():
            raise ExportError(t("error.read_source_failed"))

        if applied_masks:
            original_image = _apply_masks_to_image(original_image, applied_masks)

        cropped_image = original_image.copy(left, top, w, h)
        original_image = None

    target_ext, qt_format, quality = resolve_export_target(source_path, export_format)

    # 非透明格式（JPEG / BMP）若含有 Alpha 通道，先合成至不透明底色避免透明區變黑
    if qt_format in ("JPEG", "BMP") and cropped_image.hasAlphaChannel():
        bg = QColor(fallback_bg_color)
        if not bg.isValid():
            bg = QColor(DEFAULT_MASK_COLOR)
        rgb_image = QImage(cropped_image.size(), QImage.Format.Format_RGB888)
        rgb_image.fill(bg)
        bg_painter = QPainter(rgb_image)
        bg_painter.drawImage(0, 0, cropped_image)
        bg_painter.end()
        cropped_image = rgb_image

    filename = get_next_export_filename(export_folder, ext=target_ext)
    new_file_path = os.path.join(export_folder, filename)

    if not cropped_image.save(new_file_path, qt_format, quality):
        raise ExportError(t("error.save_cropped_failed"))

    thumb_size = cropped_image.size().scaled(
        THUMBNAIL_SIZE, THUMBNAIL_SIZE, Qt.AspectRatioMode.KeepAspectRatio
    )
    scaled_qimg = cropped_image.scaled(
        thumb_size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    pixmap = QPixmap.fromImage(scaled_qimg)
    scaled_qimg = None

    return new_file_path, pixmap
