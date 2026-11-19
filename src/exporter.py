import os
import re
from PyQt6.QtGui import QImage, QPainter, QPixmap
from PyQt6.QtCore import Qt, QPoint

from src.constants import VALID_IMAGE_EXTS, THUMBNAIL_SIZE
from src.utils import natural_sort_key_fn
from src.mask_renderer import draw_mask_polygon


class ExportError(Exception):
    """導出影像過程中的業務錯誤（可直接向使用者顯示訊息）。"""


def normalize_crop_rect(p1: QPoint, p2: QPoint) -> tuple[int, int, int, int]:
    """將兩角點正規化為含端點的 (left, top, width, height)。"""
    left, right = min(p1.x(), p2.x()), max(p1.x(), p2.x())
    top, bottom = min(p1.y(), p2.y()), max(p1.y(), p2.y())
    return left, top, right - left + 1, bottom - top + 1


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


def export_cropped_image(
    source_path: str,
    p1: QPoint,
    p2: QPoint,
    applied_masks: list,
    export_folder: str,
) -> tuple[str, QPixmap]:
    """
    讀取原圖、套用遮罩、裁切指定區域並以自動編號儲存為 PNG，同時回傳縮圖。

    Returns:
        (output_file_path, thumbnail_pixmap)
    Raises:
        ValueError: 裁切寬或高 <= 0
        ExportError: 讀取原圖或寫入輸出檔失敗
    """
    left, top, w, h = normalize_crop_rect(p1, p2)
    if w <= 0 or h <= 0:
        raise ValueError("裁切區域尺寸無效。")

    original_image = QImage(source_path)
    if original_image.isNull():
        raise ExportError("無法讀取原始影像。")

    if applied_masks:
        original_image = original_image.convertToFormat(QImage.Format.Format_ARGB32)
        image_painter = QPainter(original_image)
        image_painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for mask in applied_masks:
            draw_mask_polygon(image_painter, mask, alpha=255, scale=1.0, margin_offset=0)
        image_painter.end()

    cropped_image = original_image.copy(left, top, w, h)
    original_image = None

    filename = get_next_export_filename(export_folder, ext=".png")
    new_file_path = os.path.join(export_folder, filename)

    if not cropped_image.save(new_file_path, "PNG"):
        raise ExportError("儲存剪裁影像失敗。")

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
