from __future__ import annotations

import hashlib
import math
import zlib
from collections.abc import Callable, Hashable
from dataclasses import dataclass, field
from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QImage, QPainter, QPen, qRgba
from PyQt6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.constants import (
    DEFAULT_MAGIC_WAND_CONSIDER_ALPHA,
    DEFAULT_MAGIC_WAND_TOLERANCE,
    DEFAULT_MASK_BLEND_MODE,
    DEFAULT_MASK_COLOR,
    MAGIC_WAND_MAX_TOLERANCE,
    MAGIC_WAND_MIN_TOLERANCE,
    MASK_BLEND_OVERLAY,
)
from src.cutters.base import CanvasContext, Cutter, MaskItem
from src.cutters.helpers import (
    draw_cross_marker,
    get_painter_visible_rect,
    resolve_mask_paint_params,
)
from src.mask_color import normalize_blend_mode, qcolor_from_argb_hex
from src.i18n import t

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    HAS_CV2_ACCEL = True
except ImportError:  # pragma: no cover - 依環境是否安裝加速套件而定
    cv2 = None
    np = None
    HAS_CV2_ACCEL = False


_DEBOUNCE_PIXEL_THRESHOLD = 500_000
_DEBOUNCE_DELAY_MS = 60
_CV2_DEBOUNCE_PIXEL_THRESHOLD = 4_000_000
_CV2_DEBOUNCE_DELAY_MS = 50
_RGBA_CHUNK_MAX_PIXELS = 524_288
_DIST_CHUNK_MAX_PIXELS = 262_144
_OUTLINE_CHUNK_MAX_PIXELS = 524_288
_REGION_MASK_STRIP_ROWS = 256
_SQ_SUM_TO_DIST_LUT = None
_BYTE_TO_8PX: Optional[tuple[bytes, ...]] = None


def _mono_bytes_per_line(w: int) -> int:
    """回傳 QImage Format_Mono 所需的 4-byte 對齊掃描列寬度。"""
    return ((w + 31) // 32) * 4


def _get_byte_to_8px_lut() -> tuple[bytes, ...]:
    """延遲建立 1-bit MSB-first 位元組轉 8 個 0/1 位元組的純 Python 解碼查表。"""
    global _BYTE_TO_8PX
    if _BYTE_TO_8PX is None:
        _BYTE_TO_8PX = tuple(
            bytes((b >> shift) & 1 for shift in range(7, -1, -1))
            for b in range(256)
        )
    return _BYTE_TO_8PX


def _encode_mask_to_compressed_strips(
    w: int,
    h: int,
    mask_source: Optional[bytes | "np.ndarray"],
    *,
    strip_rows: int = _REGION_MASK_STRIP_ROWS,
) -> tuple[tuple[bytes, ...], int, bytes]:
    """將 (H, W) 二值遮罩打包為 4-byte 對齊 1-bit 格式並以 256 列分帶 zlib(level=1) 壓縮。"""
    empty_digest = hashlib.blake2b(b"", digest_size=16).digest()
    if w <= 0 or h <= 0 or mask_source is None:
        return (), 0, empty_digest

    step = max(1, int(strip_rows))
    bpl = _mono_bytes_per_line(w)
    hasher = hashlib.blake2b(digest_size=16)
    strips: list[bytes] = []

    if HAS_CV2_ACCEL and np is not None:
        if isinstance(mask_source, np.ndarray):
            arr = mask_source
            if arr.ndim == 1:
                if arr.size < w * h:
                    return (), 0, empty_digest
                arr = arr[: w * h].reshape((h, w))
            elif arr.ndim >= 2:
                if arr.shape[0] < h or arr.shape[1] < w:
                    return (), 0, empty_digest
                arr = arr[:h, :w]
            else:
                return (), 0, empty_digest
        else:
            if len(mask_source) < w * h:
                return (), 0, empty_digest
            arr = np.frombuffer(mask_source, dtype=np.uint8, count=w * h).reshape((h, w))

        packed_cols = (w + 7) // 8
        for y0 in range(0, h, step):
            y1 = min(h, y0 + step)
            ch = y1 - y0
            packed = np.packbits(arr[y0:y1], axis=1, bitorder="big")
            if packed.shape[1] == bpl:
                strip_mono = packed.tobytes()
            else:
                padded = np.zeros((ch, bpl), dtype=np.uint8)
                padded[:, :packed_cols] = packed
                strip_mono = padded.tobytes()
            hasher.update(strip_mono)
            strips.append(zlib.compress(strip_mono, level=1))
        return tuple(strips), bpl, hasher.digest()

    if np is not None and isinstance(mask_source, np.ndarray):
        if mask_source.ndim == 1:
            if mask_source.size < w * h:
                return (), 0, empty_digest
            raw_bytes = np.ascontiguousarray(mask_source[: w * h], dtype=np.uint8).tobytes()
        elif mask_source.ndim >= 2:
            if mask_source.shape[0] < h or mask_source.shape[1] < w:
                return (), 0, empty_digest
            raw_bytes = np.ascontiguousarray(mask_source[:h, :w], dtype=np.uint8).tobytes()
        else:
            return (), 0, empty_digest
        mv = memoryview(raw_bytes)
    else:
        if len(mask_source) < w * h:
            return (), 0, empty_digest
        mv = memoryview(mask_source)

    full_bytes = w >> 3
    rem = w & 7
    tail_offset = full_bytes * 8
    for y0 in range(0, h, step):
        y1 = min(h, y0 + step)
        ch = y1 - y0
        buf = bytearray(ch * bpl)
        for dy in range(ch):
            src_row = (y0 + dy) * w
            dst_row = dy * bpl
            for bx in range(full_bytes):
                sx = src_row + bx * 8
                val = 0
                if mv[sx]:
                    val |= 0x80
                if mv[sx + 1]:
                    val |= 0x40
                if mv[sx + 2]:
                    val |= 0x20
                if mv[sx + 3]:
                    val |= 0x10
                if mv[sx + 4]:
                    val |= 0x08
                if mv[sx + 5]:
                    val |= 0x04
                if mv[sx + 6]:
                    val |= 0x02
                if mv[sx + 7]:
                    val |= 0x01
                buf[dst_row + bx] = val
            if rem:
                sx = src_row + tail_offset
                val = 0
                for bit in range(rem):
                    if mv[sx + bit]:
                        val |= 0x80 >> bit
                buf[dst_row + full_bytes] = val
        strip_mono = bytes(buf)
        hasher.update(strip_mono)
        strips.append(zlib.compress(strip_mono, level=1))
    return tuple(strips), bpl, hasher.digest()


def _decode_compressed_strips_to_mask_bytes(
    w: int,
    h: int,
    compressed_strips: tuple[bytes, ...],
    strip_rows: int,
    bytes_per_line: int,
) -> bytes:
    """將分帶壓縮的 1-bit 遮罩完整還原為 1 byte/px（值為 0 或 1）的 bytes。"""
    if w <= 0 or h <= 0 or not compressed_strips or bytes_per_line <= 0:
        return b""

    step = max(1, int(strip_rows))
    if HAS_CV2_ACCEL and np is not None:
        out = bytearray(w * h)
        out_arr = np.frombuffer(out, dtype=np.uint8).reshape((h, w))
        try:
            row = 0
            for comp in compressed_strips:
                if row >= h:
                    break
                raw = zlib.decompress(comp)
                ch = min(step, h - row)
                expected_len = ch * bytes_per_line
                if len(raw) < expected_len:
                    return b""
                packed = np.frombuffer(raw, dtype=np.uint8, count=expected_len).reshape(
                    (ch, bytes_per_line)
                )
                out_arr[row : row + ch] = np.unpackbits(
                    packed, axis=1, count=w, bitorder="big"
                )
                row += ch
        finally:
            del out_arr
        return bytes(out)

    lut = _get_byte_to_8px_lut()
    out = bytearray(w * h)
    full_bytes = w >> 3
    rem = w & 7
    tail_offset = full_bytes * 8
    row = 0
    for comp in compressed_strips:
        if row >= h:
            break
        raw = zlib.decompress(comp)
        ch = min(step, h - row)
        if len(raw) < ch * bytes_per_line:
            return b""
        for dy in range(ch):
            src_row = dy * bytes_per_line
            dst_row = (row + dy) * w
            for bx in range(full_bytes):
                out[dst_row + bx * 8 : dst_row + bx * 8 + 8] = lut[raw[src_row + bx]]
            if rem:
                tail = lut[raw[src_row + full_bytes]]
                out[dst_row + tail_offset : dst_row + w] = tail[:rem]
        row += ch
    return bytes(out)


def _clamp_tolerance(value: int) -> int:
    return max(MAGIC_WAND_MIN_TOLERANCE, min(MAGIC_WAND_MAX_TOLERANCE, int(value)))


def qimage_to_rgba8888(image: QImage) -> QImage:
    """將任意 QImage 轉為非 Premultiplied 的 Format_RGBA8888 格式。"""
    if image.format() == QImage.Format.Format_RGBA8888:
        return image
    return image.convertToFormat(QImage.Format.Format_RGBA8888)


def qimage_rgba_to_numpy(rgba_img: QImage) -> "np.ndarray":
    """將 Format_RGBA8888 QImage 轉為唯讀或複製的 (H, W, 4) uint8 ndarray。"""
    w = rgba_img.width()
    h = rgba_img.height()
    bpl = rgba_img.bytesPerLine()
    ptr = rgba_img.constBits()
    ptr.setsize(h * bpl)
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((h, bpl))
    return arr[:, : w * 4].reshape((h, w, 4)).copy()


def iter_qimage_rgba_chunks(
    image: QImage,
    *,
    max_chunk_pixels: int = _RGBA_CHUNK_MAX_PIXELS,
):
    """逐列條帶產生 (y0, y1, (ch, w, 4) uint8 RGBA view)，避免配置整張轉換暫存圖。"""
    if np is None:
        raise RuntimeError(t("error.cv2_not_installed"))
    if image is None or image.isNull():
        return
    w = image.width()
    h = image.height()
    if w <= 0 or h <= 0:
        return

    chunk_rows = max(1, min(h, int(max_chunk_pixels) // max(1, w)))
    if image.format() == QImage.Format.Format_RGBA8888:
        bpl = image.bytesPerLine()
        ptr = image.constBits()
        ptr.setsize(h * bpl)
        raw = np.frombuffer(ptr, dtype=np.uint8).reshape((h, bpl))
        try:
            for y0 in range(0, h, chunk_rows):
                y1 = min(h, y0 + chunk_rows)
                chunk = raw[y0:y1, : w * 4].reshape((y1 - y0, w, 4))
                yield y0, y1, chunk
        finally:
            del raw
            del ptr
        return

    for y0 in range(0, h, chunk_rows):
        y1 = min(h, y0 + chunk_rows)
        ch = y1 - y0
        strip = image.copy(0, y0, w, ch).convertToFormat(QImage.Format.Format_RGBA8888)
        bpl = strip.bytesPerLine()
        ptr = strip.constBits()
        ptr.setsize(ch * bpl)
        raw = np.frombuffer(ptr, dtype=np.uint8).reshape((ch, bpl))
        chunk = raw[:, : w * 4].reshape((ch, w, 4))
        try:
            yield y0, y1, chunk
        finally:
            del chunk
            del raw
            del ptr
            del strip


def qimage_to_rgba8888_numpy(
    image: QImage,
    *,
    max_chunk_pixels: int = _RGBA_CHUNK_MAX_PIXELS,
) -> "np.ndarray":
    """分塊將任意 QImage 寫入單一 (H, W, 4) uint8 RGBA8888 ndarray。"""
    if np is None:
        raise RuntimeError(t("error.cv2_not_installed"))
    w = image.width()
    h = image.height()
    if w <= 0 or h <= 0:
        return np.empty((0, 0, 4), dtype=np.uint8)
    out = np.empty((h, w, 4), dtype=np.uint8)
    for y0, y1, chunk in iter_qimage_rgba_chunks(image, max_chunk_pixels=max_chunk_pixels):
        out[y0:y1] = chunk
    return out


def _get_sq_sum_to_dist_lut() -> "np.ndarray":
    """延遲建立平方差總和 (0..195075) 對應至 uint8 色彩距離 ceil(sqrt(sq/3)) 的靜態查表（約 195 KB）。"""
    global _SQ_SUM_TO_DIST_LUT
    if _SQ_SUM_TO_DIST_LUT is None:
        thresholds = 3 * (np.arange(256, dtype=np.int32) ** 2)
        _SQ_SUM_TO_DIST_LUT = np.searchsorted(
            thresholds,
            np.arange(3 * 255 * 255 + 1, dtype=np.int32),
            side="left",
        ).astype(np.uint8)
    return _SQ_SUM_TO_DIST_LUT


def compute_distance_map_np(
    rgba_arr: "np.ndarray",
    sx: int,
    sy: int,
    *,
    consider_alpha: bool,
) -> "np.ndarray":
    """計算整張 RGBA 影像各像素相對於種子點 (sx, sy) 的色彩距離圖（uint8, 0..255）。"""
    h, w = rgba_arr.shape[:2]
    if h <= 0 or w <= 0:
        return np.empty((h, w), dtype=np.uint8)

    sr = int(rgba_arr[sy, sx, 0])
    sg = int(rgba_arr[sy, sx, 1])
    sb = int(rgba_arr[sy, sx, 2])
    sa = int(rgba_arr[sy, sx, 3])

    if consider_alpha and sa == 0:
        return rgba_arr[:, :, 3].copy()

    vals = np.arange(256, dtype=np.int32)
    sq_r = (vals - sr) ** 2
    sq_g = (vals - sg) ** 2
    sq_b = (vals - sb) ** 2
    da_lut = np.abs(vals - sa).astype(np.uint8) if consider_alpha else None
    dist_lut = _get_sq_sum_to_dist_lut()

    out = np.empty((h, w), dtype=np.uint8)
    chunk_rows = max(1, min(h, _DIST_CHUNK_MAX_PIXELS // max(1, w)))
    for y0 in range(0, h, chunk_rows):
        y1 = min(h, y0 + chunk_rows)
        chunk = rgba_arr[y0:y1]
        sq = sq_r[chunk[:, :, 0]]
        sq += sq_g[chunk[:, :, 1]]
        sq += sq_b[chunk[:, :, 2]]
        d_rgb = dist_lut[sq]
        if da_lut is not None:
            np.maximum(d_rgb, da_lut[chunk[:, :, 3]], out=out[y0:y1])
        else:
            out[y0:y1] = d_rgb
    return out


def _flood_fill_from_dist_map_cv2_array(
    dist_map: "np.ndarray",
    sx: int,
    sy: int,
    tolerance: int,
) -> Optional[tuple[tuple[int, int, int, int], "np.ndarray"]]:
    """依預計算距離圖使用 OpenCV 4-連通 Flood Fill 並回傳緊密 (bbox, uint8 2D mask view)。"""
    h, w = dist_map.shape
    if not (0 <= sx < w and 0 <= sy < h):
        return None
    tol = _clamp_tolerance(tolerance)

    within_bool = dist_map <= tol
    if not within_bool.flags.c_contiguous:
        within_bool = np.ascontiguousarray(within_bool)
    within = within_bool.view(np.uint8)
    del within_bool

    ff_mask = np.zeros((h + 2, w + 2), dtype=np.uint8)
    area, _, _, rect = cv2.floodFill(
        within,
        ff_mask,
        (sx, sy),
        2,
        0,
        0,
        4 | (1 << 8) | cv2.FLOODFILL_MASK_ONLY,
    )
    del within

    left, top, bw, bh = int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])
    if area <= 0 or bw <= 0 or bh <= 0:
        return None

    mask_view = ff_mask[top + 1 : top + 1 + bh, left + 1 : left + 1 + bw]
    return (left, top, bw, bh), mask_view


def flood_fill_from_dist_map_cv2(
    dist_map: "np.ndarray",
    sx: int,
    sy: int,
    tolerance: int,
) -> Optional[tuple[tuple[int, int, int, int], bytes]]:
    """依預計算距離圖使用 OpenCV 4-連通 Flood Fill 並回傳緊密 (bbox, mask_bytes)。"""
    result = _flood_fill_from_dist_map_cv2_array(dist_map, sx, sy, tolerance)
    if result is None:
        return None
    bbox, mask_view = result
    mask_bytes = mask_view.tobytes()
    del mask_view
    return bbox, mask_bytes


def flood_fill_rgba_python(
    rgba_img: QImage,
    sx: int,
    sy: int,
    tolerance: int,
    *,
    consider_alpha: bool,
) -> Optional[tuple[tuple[int, int, int, int], bytes]]:
    """純 Python Scanline 4-連通 Flood Fill Fallback，數學條件與加速引擎完全一致。"""
    w = rgba_img.width()
    h = rgba_img.height()
    if w <= 0 or h <= 0 or not (0 <= sx < w and 0 <= sy < h):
        return None

    tol = _clamp_tolerance(tolerance)
    bpl = rgba_img.bytesPerLine()
    ptr = rgba_img.constBits()
    ptr.setsize(h * bpl)
    buf = memoryview(ptr)

    off0 = sy * bpl + sx * 4
    sr, sg, sb, sa = buf[off0], buf[off0 + 1], buf[off0 + 2], buf[off0 + 3]
    transparent_seed = consider_alpha and (sa == 0)
    max_sq = 3 * tol * tol

    def _matches(offset: int) -> bool:
        a = buf[offset + 3]
        if transparent_seed:
            return a <= tol
        if consider_alpha and abs(a - sa) > tol:
            return False
        dr = buf[offset] - sr
        dg = buf[offset + 1] - sg
        db = buf[offset + 2] - sb
        return (dr * dr + dg * dg + db * db) <= max_sq

    visited = bytearray(w * h)
    stack = [(sx, sy)]
    min_x = sx
    max_x = sx
    min_y = sy
    max_y = sy
    has_any = False

    while stack:
        x, y = stack.pop()
        row_v = y * w
        if visited[row_v + x]:
            continue
        row_b = y * bpl
        if not _matches(row_b + x * 4):
            continue

        lx = x
        while lx > 0:
            nx = lx - 1
            if visited[row_v + nx] or not _matches(row_b + nx * 4):
                break
            lx = nx

        rx = x
        while rx < w - 1:
            nx = rx + 1
            if visited[row_v + nx] or not _matches(row_b + nx * 4):
                break
            rx = nx

        span_len = rx - lx + 1
        visited[row_v + lx : row_v + rx + 1] = b"\x01" * span_len
        has_any = True
        if lx < min_x:
            min_x = lx
        if rx > max_x:
            max_x = rx
        if y < min_y:
            min_y = y
        if y > max_y:
            max_y = y

        for ny in (y - 1, y + 1):
            if 0 <= ny < h:
                nrow_v = ny * w
                nrow_b = ny * bpl
                in_span = False
                for cx in range(lx, rx + 1):
                    if visited[nrow_v + cx]:
                        in_span = False
                        continue
                    if _matches(nrow_b + cx * 4):
                        if not in_span:
                            stack.append((cx, ny))
                            in_span = True
                    else:
                        in_span = False

    if not has_any:
        return None

    bw = max_x - min_x + 1
    bh = max_y - min_y + 1
    cropped = bytearray(bw * bh)
    for row in range(bh):
        src_start = (min_y + row) * w + min_x
        dst_start = row * bw
        cropped[dst_start : dst_start + bw] = visited[src_start : src_start + bw]

    return (min_x, min_y, bw, bh), bytes(cropped)


def flood_fill_region(
    image: QImage,
    seed: QPoint | tuple[int, int],
    tolerance: int,
    *,
    consider_alpha: bool = True,
    engine: str = "auto",
) -> Optional[tuple[tuple[int, int, int, int], bytes]]:
    """執行 4-連通近似色區域選取，回傳緊密 (bbox, mask_data) 或 None。"""
    if image is None or image.isNull():
        return None
    sx, sy = (seed.x(), seed.y()) if isinstance(seed, QPoint) else (int(seed[0]), int(seed[1]))
    w, h = image.width(), image.height()
    if not (0 <= sx < w and 0 <= sy < h):
        return None

    use_cv2 = (engine == "cv2") or (engine == "auto" and HAS_CV2_ACCEL)
    if use_cv2:
        if not HAS_CV2_ACCEL:
            raise RuntimeError(t("error.cv2_not_installed"))
        rgba_arr = qimage_to_rgba8888_numpy(image)
        dist_map = compute_distance_map_np(rgba_arr, sx, sy, consider_alpha=consider_alpha)
        del rgba_arr
        return flood_fill_from_dist_map_cv2(dist_map, sx, sy, tolerance)

    rgba_img = qimage_to_rgba8888(image)
    return flood_fill_rgba_python(
        rgba_img,
        sx,
        sy,
        tolerance,
        consider_alpha=consider_alpha,
    )


def build_outline_image(
    bbox: tuple[int, int, int, int],
    mask_data: bytes | "np.ndarray",
) -> Optional[QImage]:
    """依選取區域遮罩建立外擴 1px 高對比輪廓圖（0=透明, 1=深底, 2=琥珀色邊線）。"""
    _, _, w, h = bbox
    if w <= 0 or h <= 0:
        return None
    is_ndarray = np is not None and isinstance(mask_data, np.ndarray)
    if is_ndarray:
        if mask_data.ndim < 2 or mask_data.shape[0] < h or mask_data.shape[1] < w:
            return None
    elif len(mask_data) < w * h:
        return None

    out_w = w + 2
    out_h = h + 2
    color_table = [
        qRgba(0, 0, 0, 0),
        qRgba(15, 23, 42, 230),
        qRgba(245, 158, 11, 255),
    ]

    if HAS_CV2_ACCEL:
        img = QImage(out_w, out_h, QImage.Format.Format_Indexed8)
        img.setColorTable(color_table)
        img.fill(0)

        if is_ndarray:
            mask_u8 = mask_data[:h, :w]
        else:
            mask_u8 = np.frombuffer(mask_data, dtype=np.uint8, count=w * h).reshape((h, w))
        bpl = img.bytesPerLine()
        ptr = img.bits()
        ptr.setsize(out_h * bpl)
        out_view = np.frombuffer(ptr, dtype=np.uint8).reshape((out_h, bpl))[:, :out_w]

        chunk_rows = max(1, min(out_h, _OUTLINE_CHUNK_MAX_PIXELS // max(1, out_w)))
        try:
            for oy0 in range(0, out_h, chunk_rows):
                oy1 = min(out_h, oy0 + chunk_rows)
                ch = oy1 - oy0
                strip = np.zeros((ch + 2, out_w + 2), dtype=bool)
                my_start = max(0, oy0 - 2)
                my_end = min(h, oy1)
                if my_end > my_start:
                    sr0 = my_start - (oy0 - 2)
                    sr1 = sr0 + (my_end - my_start)
                    strip[sr0:sr1, 2 : 2 + w] = mask_u8[my_start:my_end, :] != 0

                center = strip[1 : ch + 1, 1 : out_w + 1]
                up = strip[0:ch, 1 : out_w + 1]
                down = strip[2 : ch + 2, 1 : out_w + 1]
                left = strip[1 : ch + 1, 0:out_w]
                right = strip[1 : ch + 1, 2 : out_w + 2]

                inner = center & (~(up & down & left & right))
                outer = (~center) & (up | down | left | right)

                dst = out_view[oy0:oy1]
                dst[outer] = 1
                dst[inner] = 2
        finally:
            del out_view
            del ptr
            del mask_u8
        return img

    mask_bytes = (
        np.ascontiguousarray(mask_data[:h, :w], dtype=np.uint8).tobytes()
        if is_ndarray
        else mask_data
    )
    out_buf = bytearray(out_w * out_h)
    # 標記外圍 1px 深底（0 的像素只要有任一 4-鄰居為 1）
    # 並標記內側 1px 亮邊（1 的像素只要有任一 4-鄰居為 0）
    for y in range(h):
        row_off = y * w
        for x in range(w):
            if mask_bytes[row_off + x]:
                up = y > 0 and mask_bytes[(y - 1) * w + x]
                down = y < h - 1 and mask_bytes[(y + 1) * w + x]
                left = x > 0 and mask_bytes[row_off + x - 1]
                right = x < w - 1 and mask_bytes[row_off + x + 1]
                if not (up and down and left and right):
                    out_buf[(y + 1) * out_w + (x + 1)] = 2
                    if not up:
                        out_buf[y * out_w + (x + 1)] = 1
                    if not down:
                        out_buf[(y + 2) * out_w + (x + 1)] = 1
                    if not left:
                        out_buf[(y + 1) * out_w + x] = 1
                    if not right:
                        out_buf[(y + 1) * out_w + (x + 2)] = 1
    raw = bytes(out_buf)

    img = QImage(raw, out_w, out_h, out_w, QImage.Format.Format_Indexed8)
    img.setColorTable(color_table)
    return img.copy()


@dataclass(frozen=True, init=False)
class RegionMaskItem(MaskItem):
    """像素級區域影像遮罩資料與繪製實作（1-bit 分帶壓縮儲存並精準貼合單像素與孔洞）。"""

    bbox: tuple[int, int, int, int]  # (left, top, width, height)
    compressed_strips: tuple[bytes, ...] = field(default=(), repr=False)
    strip_rows: int = field(default=_REGION_MASK_STRIP_ROWS, repr=False)
    bytes_per_line: int = field(default=0, repr=False)
    mask_digest: bytes = field(default=b"", repr=False)

    def __init__(
        self,
        bbox: tuple[int, int, int, int],
        mask_data: Optional[bytes | "np.ndarray"] = None,
        *,
        transparent: bool = False,
        color: str = DEFAULT_MASK_COLOR,
        blend_mode: str = DEFAULT_MASK_BLEND_MODE,
        mask_digest: bytes = b"",
        compressed_strips: Optional[tuple[bytes, ...]] = None,
        strip_rows: int = _REGION_MASK_STRIP_ROWS,
        bytes_per_line: int = 0,
    ) -> None:
        norm_bbox = (int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3]))
        object.__setattr__(self, "transparent", bool(transparent))
        object.__setattr__(self, "color", str(color))
        object.__setattr__(self, "blend_mode", normalize_blend_mode(blend_mode))
        object.__setattr__(self, "bbox", norm_bbox)

        if compressed_strips is not None:
            strips_tuple = tuple(compressed_strips)
            norm_strip_rows = max(1, int(strip_rows))
            norm_bpl = int(bytes_per_line)
            digest = mask_digest
        else:
            w, h = norm_bbox[2], norm_bbox[3]
            norm_strip_rows = max(1, int(strip_rows))
            strips_tuple, norm_bpl, computed_digest = _encode_mask_to_compressed_strips(
                w, h, mask_data, strip_rows=norm_strip_rows
            )
            digest = mask_digest if mask_digest else computed_digest

        object.__setattr__(self, "compressed_strips", strips_tuple)
        object.__setattr__(self, "strip_rows", norm_strip_rows)
        object.__setattr__(self, "bytes_per_line", norm_bpl)
        object.__setattr__(self, "mask_digest", digest)

    @classmethod
    def from_mask_array(
        cls,
        bbox: tuple[int, int, int, int],
        mask_arr: "np.ndarray",
        *,
        transparent: bool = False,
        color: str = DEFAULT_MASK_COLOR,
        blend_mode: str = DEFAULT_MASK_BLEND_MODE,
        strip_rows: int = _REGION_MASK_STRIP_ROWS,
    ) -> "RegionMaskItem":
        """直接從 2D uint8 NumPy 遮罩陣列建立分帶壓縮的 RegionMaskItem。"""
        return cls(
            bbox=bbox,
            mask_data=mask_arr,
            transparent=transparent,
            color=color,
            blend_mode=blend_mode,
            strip_rows=strip_rows,
        )

    def with_style(
        self,
        *,
        transparent: Optional[bool] = None,
        color: str,
        blend_mode: Optional[str] = None,
    ) -> "RegionMaskItem":
        """以 O(1) 複用既有壓縮分帶回傳套用指定樣式的新 RegionMaskItem。"""
        is_trans = (
            (qcolor_from_argb_hex(color).alpha() == 0)
            if transparent is None
            else bool(transparent)
        )
        eff_blend = (
            self.blend_mode if blend_mode is None else normalize_blend_mode(blend_mode)
        )
        return RegionMaskItem(
            bbox=self.bbox,
            transparent=is_trans,
            color=str(color),
            blend_mode=eff_blend,
            mask_digest=self.mask_digest,
            compressed_strips=self.compressed_strips,
            strip_rows=self.strip_rows,
            bytes_per_line=self.bytes_per_line,
        )

    @property
    def mask_data(self) -> bytes:
        """延遲還原完整 1 byte/px 二值遮罩（僅供測試與外部檢視相容使用）。"""
        _, _, w, h = self.bbox
        return _decode_compressed_strips_to_mask_bytes(
            w, h, self.compressed_strips, self.strip_rows, self.bytes_per_line
        )

    @property
    def compressed_nbytes(self) -> int:
        """回傳所有壓縮分帶合計位元組數。"""
        return sum(len(s) for s in self.compressed_strips)

    def cache_key(self) -> Hashable:
        return (
            "region_mask",
            self.bbox,
            self.mask_digest,
            self.transparent,
            self.color,
            self.blend_mode,
        )

    def draw(
        self,
        painter: QPainter,
        *,
        alpha: int = 255,
        scale: float = 1.0,
        margin_offset: float = 0.0,
        color: QColor | str | None = None,
        transparent: bool | None = None,
    ) -> None:
        left, top, w, h = self.bbox
        if (
            w <= 0
            or h <= 0
            or not self.compressed_strips
            or self.bytes_per_line <= 0
            or scale <= 0.0
        ):
            return

        target_rect = QRectF(
            margin_offset + left * scale,
            margin_offset + top * scale,
            w * scale,
            h * scale,
        )
        src_rect = QRectF(0.0, 0.0, float(w), float(h))
        vis = get_painter_visible_rect(painter)
        if vis is not None:
            draw_target = target_rect.intersected(vis)
            if draw_target.isEmpty():
                return
            sx0 = max(0.0, (draw_target.left() - target_rect.left()) / scale)
            sy0 = max(0.0, (draw_target.top() - target_rect.top()) / scale)
            sx1 = min(float(w), (draw_target.right() - target_rect.left()) / scale)
            sy1 = min(float(h), (draw_target.bottom() - target_rect.top()) / scale)
            if sx1 <= sx0 or sy1 <= sy0:
                return
            src_rect = QRectF(sx0, sy0, sx1 - sx0, sy1 - sy0)
        else:
            draw_target = target_rect

        row_start = max(0, math.floor(src_rect.top()))
        row_end = min(h, math.ceil(src_rect.bottom()))
        if row_end <= row_start:
            return

        strip_start = row_start // self.strip_rows
        strip_end = min(len(self.compressed_strips) - 1, (row_end - 1) // self.strip_rows)
        if strip_start > strip_end:
            return

        base_row = strip_start * self.strip_rows
        total_rows = min(h, (strip_end + 1) * self.strip_rows) - base_row
        if total_rows <= 0:
            return

        if strip_start == strip_end:
            mono_buf = zlib.decompress(self.compressed_strips[strip_start])
        else:
            mono_buf = b"".join(
                zlib.decompress(self.compressed_strips[idx])
                for idx in range(strip_start, strip_end + 1)
            )
        if len(mono_buf) < total_rows * self.bytes_per_line:
            return

        clamped_alpha = max(0, min(255, int(alpha)))
        is_transparent = self.transparent if transparent is None else bool(transparent)
        mask_color = self.color if color is None else color

        mask_img = QImage(
            mono_buf, w, total_rows, self.bytes_per_line, QImage.Format.Format_Mono
        )
        local_src_rect = QRectF(
            src_rect.x(),
            src_rect.y() - float(base_row),
            src_rect.width(),
            src_rect.height(),
        )
        c, is_trans, eff_blend = resolve_mask_paint_params(
            color=mask_color,
            transparent=is_transparent,
            blend_mode=self.blend_mode,
        )
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        if is_trans:
            mask_img.setColorTable([qRgba(0, 0, 0, 0), qRgba(0, 0, 0, clamped_alpha)])
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.drawImage(draw_target, mask_img, local_src_rect)
        elif c.alpha() == 255 or eff_blend == MASK_BLEND_OVERLAY:
            eff_a = max(0, min(255, int(round(c.alpha() * clamped_alpha / 255.0))))
            if eff_a > 0:
                mask_img.setColorTable(
                    [qRgba(0, 0, 0, 0), qRgba(c.red(), c.green(), c.blue(), eff_a)]
                )
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
                painter.drawImage(draw_target, mask_img, local_src_rect)
        else:
            # 半透明 replace：Pass 1 依比例挖空原圖，Pass 2 疊加預乘半透明色
            mask_img.setColorTable([qRgba(0, 0, 0, 0), qRgba(0, 0, 0, clamped_alpha)])
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.drawImage(draw_target, mask_img, local_src_rect)
            eff_a = max(0, min(255, int(round(c.alpha() * clamped_alpha / 255.0))))
            if eff_a > 0:
                mask_img.setColorTable(
                    [qRgba(0, 0, 0, 0), qRgba(c.red(), c.green(), c.blue(), eff_a)]
                )
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
                painter.drawImage(draw_target, mask_img, local_src_rect)
        painter.restore()
        del mask_img
        del mono_buf


class _ToleranceSpinBox(QSpinBox):
    """支援於數字框內直接按 Enter 套用與 Esc 返回的數值框。"""

    apply_requested = pyqtSignal()
    cancel_requested = pyqtSignal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.interpretText()
            self.apply_requested.emit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.cancel_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _MagicWandOptionWidget(QWidget):
    """近似色裁切器浮動參數面板內容（門檻滑桿／數值框、Alpha 切換、套用按鈕）。"""

    tolerance_changed = pyqtSignal(int, bool)  # (value, immediate)
    consider_alpha_changed = pyqtSignal(bool)
    apply_requested = pyqtSignal()
    cancel_requested = pyqtSignal()

    def __init__(self, tolerance: int, consider_alpha: bool, parent=None):
        super().__init__(parent)
        self._syncing = False
        self._slider_pressed = False
        self._density = "normal"

        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(8)

        # 第一列：門檻滑桿 + SpinBox
        self._tol_row = QHBoxLayout()
        self._tol_row.setContentsMargins(0, 0, 0, 0)
        self._tol_row.setSpacing(8)

        self.lbl_tol = QLabel(t("cutter.magic_wand.tolerance"), self)
        self.lbl_tol.setObjectName("MagicWandLabel")
        self._tol_row.addWidget(self.lbl_tol)

        self.slider_tolerance = QSlider(Qt.Orientation.Horizontal, self)
        self.slider_tolerance.setObjectName("MagicWandSlider")
        self.slider_tolerance.setRange(MAGIC_WAND_MIN_TOLERANCE, MAGIC_WAND_MAX_TOLERANCE)
        self.slider_tolerance.setFixedWidth(120)
        self.slider_tolerance.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._tol_row.addWidget(self.slider_tolerance)

        self.spin_tolerance = _ToleranceSpinBox(self)
        self.spin_tolerance.setObjectName("MagicWandSpinBox")
        self.spin_tolerance.setRange(MAGIC_WAND_MIN_TOLERANCE, MAGIC_WAND_MAX_TOLERANCE)
        self.spin_tolerance.setFixedSize(74, 26)
        self._tol_row.addWidget(self.spin_tolerance)

        self._root_layout.addLayout(self._tol_row)

        # 第二列：考量透明度 + ✓ 套用
        self._action_row = QHBoxLayout()
        self._action_row.setContentsMargins(0, 0, 0, 0)
        self._action_row.setSpacing(10)

        self.chk_consider_alpha = QCheckBox(t("cutter.magic_wand.consider_alpha"), self)
        self.chk_consider_alpha.setObjectName("MagicWandCheckBox")
        self.chk_consider_alpha.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._action_row.addWidget(self.chk_consider_alpha)

        self._action_row.addStretch()

        self.btn_apply = QPushButton(t("cutter.common.apply"), self)
        self.btn_apply.setObjectName("MagicWandApplyButton")
        self.btn_apply.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._action_row.addWidget(self.btn_apply)

        self._root_layout.addLayout(self._action_row)

        self.sync_values(tolerance, consider_alpha)

        self.slider_tolerance.sliderPressed.connect(self._on_slider_pressed)
        self.slider_tolerance.sliderReleased.connect(self._on_slider_released)
        self.slider_tolerance.valueChanged.connect(self._on_slider_value_changed)
        self.spin_tolerance.valueChanged.connect(self._on_spin_value_changed)
        self.spin_tolerance.apply_requested.connect(self.apply_requested)
        self.spin_tolerance.cancel_requested.connect(self.cancel_requested)
        self.chk_consider_alpha.toggled.connect(self._on_alpha_toggled)
        self.btn_apply.clicked.connect(self.apply_requested)

    def retranslate_ui(self) -> None:
        self.set_density(self._density)

    def set_density(self, density: str) -> None:
        if density not in ("normal", "compact", "mini"):
            density = "normal"
        self._density = density
        if density == "mini":
            self._root_layout.setSpacing(5)
            self._tol_row.setSpacing(5)
            self._action_row.setSpacing(6)
            self.lbl_tol.setText(t("cutter.magic_wand.tolerance_mini"))
            self.slider_tolerance.setFixedWidth(68)
            self.spin_tolerance.setFixedSize(52, 21)
            self.chk_consider_alpha.setText(t("cutter.magic_wand.consider_alpha_mini"))
            self.chk_consider_alpha.setToolTip(t("cutter.magic_wand.consider_alpha"))
            self.btn_apply.setText(t("cutter.common.apply_mini"))
        elif density == "compact":
            self._root_layout.setSpacing(6)
            self._tol_row.setSpacing(6)
            self._action_row.setSpacing(8)
            self.lbl_tol.setText(t("cutter.magic_wand.tolerance"))
            self.slider_tolerance.setFixedWidth(92)
            self.spin_tolerance.setFixedSize(58, 22)
            self.chk_consider_alpha.setText(t("cutter.magic_wand.consider_alpha"))
            self.chk_consider_alpha.setToolTip("")
            self.btn_apply.setText(t("cutter.common.apply"))
        else:
            self._root_layout.setSpacing(8)
            self._tol_row.setSpacing(8)
            self._action_row.setSpacing(10)
            self.lbl_tol.setText(t("cutter.magic_wand.tolerance"))
            self.slider_tolerance.setFixedWidth(120)
            self.spin_tolerance.setFixedSize(74, 26)
            self.chk_consider_alpha.setText(t("cutter.magic_wand.consider_alpha"))
            self.chk_consider_alpha.setToolTip("")
            self.btn_apply.setText(t("cutter.common.apply"))
        self.updateGeometry()

    def sync_values(self, tolerance: int, consider_alpha: bool) -> None:
        self._syncing = True
        try:
            tol = _clamp_tolerance(tolerance)
            self.slider_tolerance.setValue(tol)
            self.spin_tolerance.setValue(tol)
            self.chk_consider_alpha.setChecked(bool(consider_alpha))
        finally:
            self._syncing = False

    def _on_slider_pressed(self) -> None:
        self._slider_pressed = True

    def _on_slider_released(self) -> None:
        self._slider_pressed = False
        if not self._syncing:
            self.tolerance_changed.emit(self.slider_tolerance.value(), True)

    def _on_slider_value_changed(self, value: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.spin_tolerance.setValue(value)
        finally:
            self._syncing = False
        self.tolerance_changed.emit(value, not self._slider_pressed)

    def _on_spin_value_changed(self, value: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.slider_tolerance.setValue(value)
        finally:
            self._syncing = False
        self.tolerance_changed.emit(value, True)

    def _on_alpha_toggled(self, checked: bool) -> None:
        if not self._syncing:
            self.consider_alpha_changed.emit(bool(checked))


class MagicWandCutter(Cutter):
    """近似色裁切器：點擊取樣 -> 旁側浮動列調整門檻與 Alpha -> Enter 或套用確認。"""

    cutter_id = "magic_wand"
    display_name_key = "cutter.magic_wand.name"
    accent = "amber"
    menu_accent_hex = "#d97706"

    _HINT_KEYS: dict[int, str] = {
        0: "cutter.magic_wand.step0",
        1: "cutter.magic_wand.step1",
    }

    _COMPACT_HINT_KEYS: dict[int, str] = {
        0: "cutter.magic_wand.step0_compact",
        1: "cutter.magic_wand.step1_compact",
    }

    def __init__(
        self,
        *,
        tolerance: int = DEFAULT_MAGIC_WAND_TOLERANCE,
        consider_alpha: bool = DEFAULT_MAGIC_WAND_CONSIDER_ALPHA,
        on_settings_changed: Optional[Callable[[int, bool], None]] = None,
        engine: str = "auto",
    ):
        self.tolerance: int = _clamp_tolerance(tolerance)
        self.consider_alpha: bool = bool(consider_alpha)
        self._on_settings_changed = on_settings_changed
        self._engine: str = engine

        self.phase: int = 0
        self.seed_point: Optional[QPoint] = None
        self._sampled_size: Optional[tuple[int, int]] = None
        self._sampled_rgba: Optional[QImage] = None
        self._cached_rgba_arr = None
        self._cached_dist_map = None
        self._cached_dist_key: Optional[tuple[int, int, bool]] = None
        self._draft_mask: Optional[RegionMaskItem] = None
        self._outline_image: Optional[QImage] = None

        self._active_ctx: Optional[CanvasContext] = None
        self._option_widget: Optional[_MagicWandOptionWidget] = None
        self._debounce_timer: Optional[QTimer] = None
        self._pending_recompute: bool = False

    def configure_settings(
        self,
        *,
        tolerance: Optional[int] = None,
        consider_alpha: Optional[bool] = None,
        on_settings_changed: Optional[Callable[[int, bool], None]] = None,
    ) -> None:
        """從主程式設定注入記憶的門檻／Alpha 開關與持久化 Callback。"""
        if tolerance is not None:
            self.tolerance = _clamp_tolerance(tolerance)
        if consider_alpha is not None:
            self.consider_alpha = bool(consider_alpha)
        if on_settings_changed is not None:
            self._on_settings_changed = on_settings_changed
        if self._option_widget is not None:
            self._option_widget.sync_values(self.tolerance, self.consider_alpha)

    def _clear_draft(self) -> None:
        self._draft_mask = None
        self._outline_image = None
        self._cached_dist_map = None
        self._cached_dist_key = None
        self._pending_recompute = False
        if self._debounce_timer is not None:
            self._debounce_timer.stop()

    def reset(self) -> None:
        self.phase = 0
        self.seed_point = None
        self._sampled_size = None
        self._sampled_rgba = None
        self._cached_rgba_arr = None
        self._clear_draft()

    def enter(self, ctx: CanvasContext) -> None:
        super().enter(ctx)
        self._active_ctx = ctx

    def exit(self, ctx: CanvasContext) -> None:
        self._active_ctx = None
        super().exit(ctx)

    def get_hint(self) -> tuple[str, str, str]:
        step_key = self._HINT_KEYS.get(self.phase, self._HINT_KEYS[0])
        return (t("cutter.magic_wand.name"), t(step_key), "amber")

    def get_compact_hint(self) -> tuple[str, str, str]:
        step_key = self._COMPACT_HINT_KEYS.get(self.phase, self._COMPACT_HINT_KEYS[0])
        return (t("cutter.magic_wand.name_compact"), t(step_key), "amber")

    def retranslate_ui(self) -> None:
        if self._option_widget is not None:
            self._option_widget.retranslate_ui()

    def _notify_settings_changed(self) -> None:
        if self._on_settings_changed is not None:
            self._on_settings_changed(self.tolerance, self.consider_alpha)

    def _ensure_option_widget(self) -> _MagicWandOptionWidget:
        if self._option_widget is None:
            widget = _MagicWandOptionWidget(self.tolerance, self.consider_alpha)
            widget.tolerance_changed.connect(self._on_panel_tolerance_changed)
            widget.consider_alpha_changed.connect(self._on_panel_alpha_changed)
            widget.apply_requested.connect(self._on_panel_apply_requested)
            widget.cancel_requested.connect(self._on_panel_cancel_requested)
            self._option_widget = widget
        else:
            self._option_widget.sync_values(self.tolerance, self.consider_alpha)
        return self._option_widget

    def _on_panel_tolerance_changed(self, value: int, immediate: bool) -> None:
        if self._active_ctx is not None:
            self.set_tolerance(self._active_ctx, value, immediate=immediate)

    def _on_panel_alpha_changed(self, checked: bool) -> None:
        if self._active_ctx is not None:
            self.set_consider_alpha(self._active_ctx, checked)

    def _on_panel_apply_requested(self) -> None:
        if self._active_ctx is not None:
            self.apply_cut(self._active_ctx)

    def _on_panel_cancel_requested(self) -> None:
        if self._active_ctx is not None:
            if not self.on_back_or_cancel(self._active_ctx):
                self._active_ctx.cancel_cutter()

    def _ensure_sampled_image(self, ctx: CanvasContext) -> bool:
        if self._use_cv2_engine():
            if not HAS_CV2_ACCEL:
                raise RuntimeError(t("error.cv2_not_installed"))
            if self._cached_rgba_arr is not None and self._sampled_size is not None:
                return True
            sampled = ctx.sample_composited_image()
            if sampled is None or sampled.isNull():
                return False
            self._sampled_size = (sampled.width(), sampled.height())
            self._cached_rgba_arr = qimage_to_rgba8888_numpy(sampled)
            del sampled
            self._sampled_rgba = None
            self._cached_dist_map = None
            self._cached_dist_key = None
            return True

        if self._sampled_rgba is not None and not self._sampled_rgba.isNull():
            if self._sampled_size is None:
                self._sampled_size = (self._sampled_rgba.width(), self._sampled_rgba.height())
            return True
        sampled = ctx.sample_composited_image()
        if sampled is None or sampled.isNull():
            return False
        self._sampled_rgba = qimage_to_rgba8888(sampled)
        self._sampled_size = (self._sampled_rgba.width(), self._sampled_rgba.height())
        self._cached_rgba_arr = None
        self._cached_dist_map = None
        self._cached_dist_key = None
        return True

    def _use_cv2_engine(self) -> bool:
        return (self._engine == "cv2") or (self._engine == "auto" and HAS_CV2_ACCEL)

    def _should_debounce(self) -> bool:
        if self._sampled_size is None:
            return False
        pixels = self._sampled_size[0] * self._sampled_size[1]
        if self._use_cv2_engine():
            return pixels > _CV2_DEBOUNCE_PIXEL_THRESHOLD
        return pixels > _DEBOUNCE_PIXEL_THRESHOLD

    def _debounce_delay_ms(self) -> int:
        return _CV2_DEBOUNCE_DELAY_MS if self._use_cv2_engine() else _DEBOUNCE_DELAY_MS

    def _recompute_selection(self) -> None:
        self._pending_recompute = False
        # 先釋放舊的預覽遮罩與輪廓圖，避免大圖重算時新舊同時存活
        self._draft_mask = None
        self._outline_image = None
        if self.seed_point is None or self._sampled_size is None:
            return

        sx, sy = self.seed_point.x(), self.seed_point.y()
        w, h = self._sampled_size
        if not (0 <= sx < w and 0 <= sy < h):
            return

        if self._use_cv2_engine():
            if not HAS_CV2_ACCEL:
                raise RuntimeError(t("error.cv2_not_installed"))
            if self._cached_rgba_arr is None:
                return
            dist_key = (sx, sy, self.consider_alpha)
            if self._cached_dist_map is None or self._cached_dist_key != dist_key:
                # 先釋放舊距離圖，再配置新距離圖
                self._cached_dist_map = None
                self._cached_dist_key = None
                self._cached_dist_map = compute_distance_map_np(
                    self._cached_rgba_arr,
                    sx,
                    sy,
                    consider_alpha=self.consider_alpha,
                )
                self._cached_dist_key = dist_key
            result = _flood_fill_from_dist_map_cv2_array(
                self._cached_dist_map, sx, sy, self.tolerance
            )
            if result is None:
                return
            bbox, mask_view = result
            self._draft_mask = RegionMaskItem.from_mask_array(bbox=bbox, mask_arr=mask_view)
            self._outline_image = build_outline_image(bbox, mask_view)
            del mask_view
            return

        if self._sampled_rgba is None or self._sampled_rgba.isNull():
            return
        result = flood_fill_rgba_python(
            self._sampled_rgba,
            sx,
            sy,
            self.tolerance,
            consider_alpha=self.consider_alpha,
        )
        if result is None:
            return

        bbox, mask_data = result
        self._draft_mask = RegionMaskItem(bbox=bbox, mask_data=mask_data)
        self._outline_image = build_outline_image(bbox, mask_data)

    def _on_debounce_timeout(self) -> None:
        if not self._pending_recompute:
            return
        self._recompute_selection()
        if self._active_ctx is not None:
            self._active_ctx.request_repaint()

    def set_tolerance(
        self,
        ctx: CanvasContext,
        value: int,
        *,
        immediate: bool = True,
    ) -> None:
        new_tol = _clamp_tolerance(value)
        changed = (new_tol != self.tolerance)
        self.tolerance = new_tol
        if self._option_widget is not None:
            self._option_widget.sync_values(self.tolerance, self.consider_alpha)
        if changed:
            self._notify_settings_changed()

        if self.phase == 1 and self.seed_point is not None:
            if not immediate and self._should_debounce():
                self._pending_recompute = True
                if self._debounce_timer is None:
                    self._debounce_timer = QTimer()
                    self._debounce_timer.setSingleShot(True)
                    self._debounce_timer.timeout.connect(self._on_debounce_timeout)
                self._debounce_timer.start(self._debounce_delay_ms())
            else:
                if self._debounce_timer is not None:
                    self._debounce_timer.stop()
                self._recompute_selection()
                ctx.request_repaint()

    def set_consider_alpha(self, ctx: CanvasContext, consider_alpha: bool) -> None:
        new_val = bool(consider_alpha)
        changed = (new_val != self.consider_alpha)
        self.consider_alpha = new_val
        self._cached_dist_map = None
        self._cached_dist_key = None
        if self._option_widget is not None:
            self._option_widget.sync_values(self.tolerance, self.consider_alpha)
        if changed:
            self._notify_settings_changed()

        if self.phase == 1 and self.seed_point is not None:
            if self._debounce_timer is not None:
                self._debounce_timer.stop()
            self._recompute_selection()
            ctx.request_repaint()

    def build_mask(self, ctx: CanvasContext) -> Optional[MaskItem]:
        """根據裁切器生成遮罩。"""
        if self.phase != 1:
            return None
        if self._pending_recompute:
            self._recompute_selection()
        return self._draft_mask

    def apply_cut(self, ctx: CanvasContext) -> bool:
        """提交近似色選取區域遮罩至編輯狀態。"""
        mask = self.build_mask(ctx)
        if mask is None:
            return False
        return ctx.commit_mask(mask)

    def get_preview_mask(self, ctx: CanvasContext) -> tuple[Optional[MaskItem], int]:
        """根據裁切器生成遮罩（供畫布即時預覽使用）。"""
        if self.phase != 1 or self._draft_mask is None:
            return None, 0
        return self._draft_mask, 178

    def paint_overlay(self, painter: QPainter, ctx: CanvasContext) -> None:
        if self.phase != 1 or self.seed_point is None:
            return

        scale = ctx.scale()
        if self._outline_image is not None and self._draft_mask is not None and scale > 0.0:
            left, top, w, h = self._draft_mask.bbox
            target = QRectF(
                8.0 + (left - 1) * scale,
                8.0 + (top - 1) * scale,
                (w + 2) * scale,
                (h + 2) * scale,
            )
            out_w = float(self._outline_image.width())
            out_h = float(self._outline_image.height())
            src_rect = QRectF(0.0, 0.0, out_w, out_h)
            vis = get_painter_visible_rect(painter)
            if vis is not None:
                draw_target = target.intersected(vis)
                if draw_target.isEmpty():
                    draw_target = None
                else:
                    sx0 = max(0.0, (draw_target.left() - target.left()) / scale)
                    sy0 = max(0.0, (draw_target.top() - target.top()) / scale)
                    sx1 = min(out_w, (draw_target.right() - target.left()) / scale)
                    sy1 = min(out_h, (draw_target.bottom() - target.top()) / scale)
                    if sx1 <= sx0 or sy1 <= sy0:
                        draw_target = None
                    else:
                        src_rect = QRectF(sx0, sy0, sx1 - sx0, sy1 - sy0)
            else:
                draw_target = target

            if draw_target is not None:
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
                painter.drawImage(draw_target, self._outline_image, src_rect)
                painter.restore()

        w_seed = ctx.image_to_widget(self.seed_point)
        draw_cross_marker(painter, int(round(w_seed.x())), int(round(w_seed.y())))

    def on_left_click(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> None:
        if not self._ensure_sampled_image(ctx):
            return
        self._active_ctx = ctx
        self.seed_point = QPoint(img_pt)
        self._recompute_selection()
        self.phase = 1

        opt_widget = self._ensure_option_widget()
        ctx.show_floating_panel(
            opt_widget,
            self.seed_point,
            title=self.display_name,
            preserve_user_pos=True,
        )
        ctx.sync_hint()
        ctx.request_repaint()

    def on_back_or_cancel(self, ctx: CanvasContext) -> bool:
        if self.phase == 1:
            self.phase = 0
            self.seed_point = None
            self._clear_draft()
            ctx.hide_floating_panel()
            ctx.sync_hint()
            ctx.request_repaint()
            return True
        return False

    def on_key_press(self, ctx: CanvasContext, key: int) -> bool:
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.phase == 1:
            self.apply_cut(ctx)
            return True
        if key in (Qt.Key.Key_BracketLeft, Qt.Key.Key_Minus):
            self.set_tolerance(ctx, self.tolerance - 2, immediate=True)
            return True
        if key in (Qt.Key.Key_BracketRight, Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.set_tolerance(ctx, self.tolerance + 2, immediate=True)
            return True
        return False

    def draw_menu_icon(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        color: QColor,
    ) -> None:
        painter.save()
        # 斜向魔術棒棒身（左下至右上）
        shaft_pen = QPen(
            color,
            2.4,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(shaft_pen)
        painter.drawLine(QPointF(cx - 9.0, cy + 9.0), QPointF(cx + 2.0, cy - 2.0))

        # 頂端高光星芒（四角星）
        sx, sy = cx + 5.0, cy - 5.0
        spark_pen = QPen(color, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(spark_pen)
        painter.drawLine(QPointF(sx - 5.5, sy), QPointF(sx + 5.5, sy))
        painter.drawLine(QPointF(sx, sy - 5.5), QPointF(sx, sy + 5.5))
        painter.drawLine(QPointF(sx - 3.2, sy - 3.2), QPointF(sx + 3.2, sy + 3.2))
        painter.drawLine(QPointF(sx - 3.2, sy + 3.2), QPointF(sx + 3.2, sy - 3.2))

        # 周圍點綴小星點
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawEllipse(QPointF(cx - 3.5, cy - 7.5), 1.4, 1.4)
        painter.drawEllipse(QPointF(cx + 8.5, cy + 3.0), 1.4, 1.4)
        painter.restore()
