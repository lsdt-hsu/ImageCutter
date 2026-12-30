from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.constants import (
    CUTTER_CONTROL_CURSOR,
    CUTTER_CONTROL_PANEL,
    DEFAULT_CUTTER_CONTROL_MODE,
    DEFAULT_MAGNETIC_LASSO_SENSITIVITY,
    MAGNETIC_LASSO_MAX_SENSITIVITY,
    MAGNETIC_LASSO_MIN_SENSITIVITY,
    MAGNETIC_LASSO_NORMAL_MAX_PIXELS,
    MAGNETIC_LASSO_NORMAL_MAX_SIDE,
    MAGNETIC_LASSO_PRECISION_MAX_PIXELS,
    MAGNETIC_LASSO_PRECISION_PADDING,
    MAGNETIC_LASSO_SIMPLIFY_EPSILON,
    MAGNETIC_LASSO_VIEWPORT_DEBOUNCE_MS,
    VALID_CUTTER_CONTROL_MODES,
)
from src.cutters.base import CanvasContext, Cutter, MaskItem
from src.cutters.helpers import EDGE_HIT_TOLERANCE, RegionCutControlWidget
from src.cutters.magic_wand_cutter import iter_qimage_rgba_chunks
from src.cutters.polygon_cutter import PolygonCutter, PolygonMaskItem
from src.i18n import t

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    HAS_MAGNETIC_LASSO_DEPS = bool(
        hasattr(cv2, "segmentation")
        and hasattr(cv2.segmentation, "IntelligentScissorsMB")
    )
except ImportError:  # pragma: no cover - 依環境是否安裝加速套件而定
    cv2 = None
    np = None
    HAS_MAGNETIC_LASSO_DEPS = False


SEGMENT_MODE_NORMAL = "normal"
SEGMENT_MODE_PRECISION = "precision"
SEGMENT_MODE_STRAIGHT = "straight"

_LASSO_CHUNK_MAX_PIXELS = 524_288
_LASSO_BAND_MAX_BYTES = 8 * 1024 * 1024

_SEGMENT_COLORS: dict[str, tuple[str, str]] = {
    SEGMENT_MODE_NORMAL: ("#f59e0b", "#fbbf24"),
    SEGMENT_MODE_PRECISION: ("#38bdf8", "#7dd3fc"),
    SEGMENT_MODE_STRAIGHT: ("#a78bfa", "#c4b5fd"),
}


def clamp_sensitivity(value: int) -> int:
    return max(
        MAGNETIC_LASSO_MIN_SENSITIVITY,
        min(MAGNETIC_LASSO_MAX_SENSITIVITY, int(value)),
    )


def sensitivity_to_scissors_params(sensitivity: int) -> tuple[int, int, int]:
    """將 1..100 吸附敏感度映射為 (canny_low, canny_high, grad_limit)。"""
    s = clamp_sensitivity(sensitivity)
    canny_low = max(4, int(round(36.0 - 0.28 * s)))
    canny_high = max(canny_low + 8, int(round(160.0 - 1.1 * s)))
    grad_limit = max(20, int(round(300.0 - 2.0 * s)))
    return canny_low, canny_high, grad_limit


def _detect_alpha_and_bg_from_chunks(chunk_iter) -> Optional[tuple[int, int, int]]:
    """單趟分塊偵測影像是否含透明像素並計算高對比均勻底色 (R, G, B)，全不透明時回傳 None。"""
    has_transparent = False
    opaque_count = 0
    rgb_sum = np.zeros(3, dtype=np.int64)

    for _, _, chunk in chunk_iter:
        alpha = chunk[:, :, 3]
        if bool(np.all(alpha == 255)):
            opaque_count += int(alpha.size)
            rgb_sum += chunk[:, :, :3].sum(axis=(0, 1), dtype=np.int64)
        else:
            has_transparent = True
            opaque_mask = alpha > 0
            cnt = int(np.count_nonzero(opaque_mask))
            if cnt > 0:
                opaque_count += cnt
                rgb_sum += chunk[:, :, :3][opaque_mask].sum(axis=0, dtype=np.int64)

    if not has_transparent:
        return None

    if opaque_count > 0:
        mean_rgb = rgb_sum / float(opaque_count)
    else:
        mean_rgb = (128.0, 128.0, 128.0)

    return tuple(240 if float(c) < 128.0 else 16 for c in mean_rgb)


def _composite_rgba_chunk_to_bgr(
    rgba_chunk: "np.ndarray",
    bg_rgb: Optional[tuple[int, int, int]],
    out_bgr_chunk: "np.ndarray",
) -> None:
    """將單一 RGBA uint8 分塊以定點整數運算直接寫入 BGR uint8 目標切片。"""
    if bg_rgb is None:
        out_bgr_chunk[:, :, 0] = rgba_chunk[:, :, 2]
        out_bgr_chunk[:, :, 1] = rgba_chunk[:, :, 1]
        out_bgr_chunk[:, :, 2] = rgba_chunk[:, :, 0]
        return

    a16 = rgba_chunk[:, :, 3].astype(np.uint16)
    inv_a16 = np.uint16(255) - a16
    for dst_c, src_c in ((0, 2), (1, 1), (2, 0)):
        val = (
            rgba_chunk[:, :, src_c].astype(np.uint16) * a16
            + np.uint16(bg_rgb[src_c]) * inv_a16
        )
        out_bgr_chunk[:, :, dst_c] = ((val + np.uint16(127)) // np.uint16(255)).astype(
            np.uint8
        )


def _build_bgr_from_qimage(
    image: QImage,
    work_w: int,
    work_h: int,
    bg_rgb: Optional[tuple[int, int, int]],
    *,
    max_band_bytes: int = _LASSO_BAND_MAX_BYTES,
) -> "np.ndarray":
    """分塊（或分帶降採樣）將 QImage 轉為目標工作尺寸 BGR uint8 陣列。"""
    img_w = image.width()
    img_h = image.height()
    if work_w <= 0 or work_h <= 0 or img_w <= 0 or img_h <= 0:
        return np.empty((0, 0, 3), dtype=np.uint8)

    if work_w == img_w and work_h == img_h:
        out_bgr = np.empty((img_h, img_w, 3), dtype=np.uint8)
        for y0, y1, chunk in iter_qimage_rgba_chunks(
            image, max_chunk_pixels=_LASSO_CHUNK_MAX_PIXELS
        ):
            _composite_rgba_chunk_to_bgr(chunk, bg_rgb, out_bgr[y0:y1])
        return out_bgr

    out_bgr = np.empty((work_h, work_w, 3), dtype=np.uint8)
    src_rows_per_out = max(1, math.ceil(img_h / float(work_h)))
    band_out_h = max(
        1,
        min(work_h, int(max_band_bytes) // max(1, img_w * 3 * src_rows_per_out)),
    )

    is_rgba8888 = image.format() == QImage.Format.Format_RGBA8888
    raw_view = None
    ptr = None
    if is_rgba8888:
        bpl = image.bytesPerLine()
        ptr = image.constBits()
        ptr.setsize(img_h * bpl)
        raw_view = np.frombuffer(ptr, dtype=np.uint8).reshape((img_h, bpl))

    try:
        for wy0 in range(0, work_h, band_out_h):
            wy1 = min(work_h, wy0 + band_out_h)
            sy0 = int(math.floor(wy0 * img_h / float(work_h)))
            sy1 = min(img_h, max(sy0 + 1, int(math.ceil(wy1 * img_h / float(work_h)))))
            band_src_h = sy1 - sy0
            band_bgr = np.empty((band_src_h, img_w, 3), dtype=np.uint8)

            if is_rgba8888 and raw_view is not None:
                chunk_rows = max(1, min(band_src_h, _LASSO_CHUNK_MAX_PIXELS // max(1, img_w)))
                for off0 in range(0, band_src_h, chunk_rows):
                    off1 = min(band_src_h, off0 + chunk_rows)
                    rgba_chunk = raw_view[sy0 + off0 : sy0 + off1, : img_w * 4].reshape(
                        (off1 - off0, img_w, 4)
                    )
                    _composite_rgba_chunk_to_bgr(rgba_chunk, bg_rgb, band_bgr[off0:off1])
            else:
                strip_img = image.copy(0, sy0, img_w, band_src_h)
                for off0, off1, rgba_chunk in iter_qimage_rgba_chunks(
                    strip_img, max_chunk_pixels=_LASSO_CHUNK_MAX_PIXELS
                ):
                    _composite_rgba_chunk_to_bgr(rgba_chunk, bg_rgb, band_bgr[off0:off1])
                del strip_img

            out_bgr[wy0:wy1] = cv2.resize(
                band_bgr,
                (work_w, wy1 - wy0),
                interpolation=cv2.INTER_AREA,
            )
            del band_bgr
    finally:
        if raw_view is not None:
            del raw_view
        if ptr is not None:
            del ptr

    return out_bgr


def prepare_bgr_for_scissors(rgba_arr: "np.ndarray") -> "np.ndarray":
    """將 RGBA8888 ndarray 轉為 BGR uint8；含透明像素時預先合成至高對比均勻底色。"""
    if cv2 is None or np is None:
        raise RuntimeError(t("radial.magnetic_lasso_dep_disabled"))

    h, w = rgba_arr.shape[:2]
    if h <= 0 or w <= 0:
        return np.empty((h, w, 3), dtype=np.uint8)

    chunk_rows = max(1, min(h, _LASSO_CHUNK_MAX_PIXELS // max(1, w)))
    bg_rgb = _detect_alpha_and_bg_from_chunks(
        (y, min(h, y + chunk_rows), rgba_arr[y : min(h, y + chunk_rows)])
        for y in range(0, h, chunk_rows)
    )
    out_bgr = np.empty((h, w, 3), dtype=np.uint8)
    for y0 in range(0, h, chunk_rows):
        y1 = min(h, y0 + chunk_rows)
        _composite_rgba_chunk_to_bgr(rgba_arr[y0:y1], bg_rgb, out_bgr[y0:y1])
    return out_bgr


def compute_normal_work_size(img_w: int, img_h: int) -> tuple[int, int, bool]:
    """依安全像素與長邊門檻計算一般模式工作影像尺寸與是否降採樣。"""
    if img_w <= 0 or img_h <= 0:
        return 0, 0, False

    scale = 1.0
    pixels = img_w * img_h
    if pixels > MAGNETIC_LASSO_NORMAL_MAX_PIXELS:
        scale = min(scale, math.sqrt(MAGNETIC_LASSO_NORMAL_MAX_PIXELS / float(pixels)))
    max_side = max(img_w, img_h)
    if max_side > MAGNETIC_LASSO_NORMAL_MAX_SIDE:
        scale = min(scale, MAGNETIC_LASSO_NORMAL_MAX_SIDE / float(max_side))

    if scale >= 1.0 - 1e-9:
        return img_w, img_h, False

    work_w = max(1, min(img_w, int(round(img_w * scale))))
    work_h = max(1, min(img_h, int(round(img_h * scale))))
    is_downscaled = (work_w < img_w) or (work_h < img_h)
    return work_w, work_h, is_downscaled


def compute_precision_roi(
    img_w: int,
    img_h: int,
    visible_rect: QRect,
    *,
    padding: int = MAGNETIC_LASSO_PRECISION_PADDING,
    max_pixels: int = MAGNETIC_LASSO_PRECISION_MAX_PIXELS,
) -> tuple[QRect, int, int]:
    """依可視原圖矩形外擴安全 Padding 並套用超高解析度上限保護。"""
    if img_w <= 0 or img_h <= 0:
        return QRect(), 0, 0

    img_bounds = QRect(0, 0, img_w, img_h)
    if visible_rect.isNull() or visible_rect.isEmpty():
        base = img_bounds
    else:
        base = visible_rect.intersected(img_bounds)
        if base.isEmpty():
            base = img_bounds

    pad = max(0, int(padding))
    x0 = max(0, base.left() - pad)
    y0 = max(0, base.top() - pad)
    x1 = min(img_w, base.right() + 1 + pad)
    y1 = min(img_h, base.bottom() + 1 + pad)
    roi = QRect(x0, y0, max(1, x1 - x0), max(1, y1 - y0))

    roi_pixels = roi.width() * roi.height()
    if roi_pixels <= max_pixels:
        return roi, roi.width(), roi.height()

    scale = math.sqrt(float(max_pixels) / float(roi_pixels))
    work_w = max(1, min(roi.width(), int(round(roi.width() * scale))))
    work_h = max(1, min(roi.height(), int(round(roi.height() * scale))))
    return roi, work_w, work_h


def _extract_cv_contour_xy_pairs(raw_contour) -> Optional["np.ndarray"]:
    """將 OpenCV 4.x (N, 1, 2) / 5.x (N, 2) 等點列統一正規化為 (N, 2)。"""
    if raw_contour is None or np is None:
        return None
    try:
        arr = np.asarray(raw_contour)
    except Exception:
        return None
    if arr.ndim == 0 or arr.size == 0 or arr.shape[-1] != 2 or (arr.size % 2) != 0:
        return None
    return arr.reshape((-1, 2))


def simplify_contour_points(
    points: Sequence[tuple[int, int]],
    *,
    epsilon: float = MAGNETIC_LASSO_SIMPLIFY_EPSILON,
) -> tuple[tuple[int, int], ...]:
    """移除相鄰重複點並以輕量 approxPolyDP 簡化共線冗餘點，同時強制保留首末點。"""
    dedup: list[tuple[int, int]] = []
    for x, y in points:
        pt = (int(x), int(y))
        if not dedup or dedup[-1] != pt:
            dedup.append(pt)

    if len(dedup) < 3 or epsilon <= 0.0 or cv2 is None or np is None:
        return tuple(dedup)

    arr = np.asarray(dedup, dtype=np.float32).reshape((-1, 1, 2))
    try:
        approx = cv2.approxPolyDP(arr, float(epsilon), False)
    except Exception:
        try:
            approx = cv2.approxPolyDP(arr.reshape((-1, 2)), float(epsilon), False)
        except Exception:
            return tuple(dedup)

    xy_pairs = _extract_cv_contour_xy_pairs(approx)
    if xy_pairs is None:
        return tuple(dedup)

    simplified: list[tuple[int, int]] = []
    for x_val, y_val in xy_pairs.tolist():
        pt = (int(round(float(x_val))), int(round(float(y_val))))
        if not simplified or simplified[-1] != pt:
            simplified.append(pt)

    if not simplified:
        return tuple(dedup)

    simplified[0] = dedup[0]
    if simplified[-1] != dedup[-1]:
        simplified.append(dedup[-1])

    final_pts: list[tuple[int, int]] = []
    for pt in simplified:
        if not final_pts or final_pts[-1] != pt:
            final_pts.append(pt)
    return tuple(final_pts)


@dataclass(frozen=True)
class LassoSegment:
    """磁性套索單一已鎖定段落（紀錄起終錨點、原圖點列與描繪模式）。"""

    start_anchor: tuple[int, int]
    end_anchor: tuple[int, int]
    points: tuple[tuple[int, int], ...]
    mode: str = SEGMENT_MODE_NORMAL


class _MagneticScissorsEngine:
    """封裝 OpenCV IntelligentScissorsMB 的一般／精確雙模式建圖與取線運算。"""

    def __init__(self, sensitivity: int = DEFAULT_MAGNETIC_LASSO_SENSITIVITY):
        self._sensitivity = clamp_sensitivity(sensitivity)
        self._normal_bgr = None
        self._bg_rgb: Optional[tuple[int, int, int]] = None
        self._roi_sampler: Optional[Callable[[QRect], Optional[QImage]]] = None
        self._fallback_source_image: Optional[QImage] = None
        self.img_w: int = 0
        self.img_h: int = 0

        self._normal_tool = None
        self._normal_work_w: int = 0
        self._normal_work_h: int = 0
        self.normal_is_downscaled: bool = False
        self._normal_map_anchor: Optional[tuple[int, int]] = None

        self._prec_tool = None
        self._prec_bgr = None
        self._prec_roi: QRect = QRect()
        self._prec_work_w: int = 0
        self._prec_work_h: int = 0
        self._prec_map_anchor: Optional[tuple[int, int]] = None

    @property
    def is_loaded(self) -> bool:
        return self._normal_bgr is not None and self.img_w > 0 and self.img_h > 0

    def clear(self) -> None:
        self._normal_bgr = None
        self._bg_rgb = None
        self._roi_sampler = None
        self._fallback_source_image = None
        self.img_w = 0
        self.img_h = 0
        self._normal_tool = None
        self._normal_work_w = 0
        self._normal_work_h = 0
        self.normal_is_downscaled = False
        self._normal_map_anchor = None
        self.clear_precision()

    def clear_precision(self) -> None:
        self._prec_tool = None
        self._prec_bgr = None
        self._prec_roi = QRect()
        self._prec_work_w = 0
        self._prec_work_h = 0
        self._prec_map_anchor = None

    def _create_tool(self, work_bgr: "np.ndarray"):
        tool = cv2.segmentation.IntelligentScissorsMB()
        canny_low, canny_high, grad_limit = sensitivity_to_scissors_params(self._sensitivity)
        tool.setEdgeFeatureCannyParameters(canny_low, canny_high)
        tool.setGradientMagnitudeMaxLimit(float(grad_limit))
        tool.applyImage(np.ascontiguousarray(work_bgr))
        return tool

    def _build_normal_tool(self) -> None:
        if self._normal_bgr is None or not HAS_MAGNETIC_LASSO_DEPS:
            return
        self._normal_tool = self._create_tool(self._normal_bgr)
        self._normal_map_anchor = None

    def _ensure_normal_tool(self) -> None:
        if self._normal_tool is None and self._normal_bgr is not None:
            self._build_normal_tool()

    def load_image(
        self,
        image: Optional[QImage],
        *,
        roi_sampler: Optional[Callable[[QRect], Optional[QImage]]] = None,
    ) -> bool:
        self.clear()
        if not HAS_MAGNETIC_LASSO_DEPS or image is None or image.isNull():
            return False
        img_w = image.width()
        img_h = image.height()
        if img_w <= 0 or img_h <= 0:
            return False

        work_w, work_h, downscaled = compute_normal_work_size(img_w, img_h)
        bg_rgb = _detect_alpha_and_bg_from_chunks(
            iter_qimage_rgba_chunks(image, max_chunk_pixels=_LASSO_CHUNK_MAX_PIXELS)
        )
        normal_bgr = _build_bgr_from_qimage(image, work_w, work_h, bg_rgb)

        self.img_w = img_w
        self.img_h = img_h
        self._normal_work_w = work_w
        self._normal_work_h = work_h
        self.normal_is_downscaled = downscaled
        self._bg_rgb = bg_rgb
        self._normal_bgr = normal_bgr
        self._roi_sampler = roi_sampler
        if roi_sampler is None and downscaled:
            self._fallback_source_image = QImage(image)

        # 在建構 OpenCV IntelligentScissorsMB 之前先釋放全圖 QImage 參考以壓低瞬時尖峰
        image = None
        self._build_normal_tool()
        return True

    def set_sensitivity(self, sensitivity: int) -> None:
        clamped = clamp_sensitivity(sensitivity)
        if clamped == self._sensitivity:
            return
        self._sensitivity = clamped
        if self.is_loaded and HAS_MAGNETIC_LASSO_DEPS:
            if self._normal_tool is not None:
                last_norm = self._normal_map_anchor
                self._build_normal_tool()
                if last_norm is not None:
                    self.build_normal_map(last_norm)
            if (
                not self._prec_roi.isEmpty()
                and self._prec_tool is not None
                and self._prec_bgr is not None
            ):
                last_prec = self._prec_map_anchor
                self._prec_tool = self._create_tool(self._prec_bgr)
                self._prec_map_anchor = None
                if last_prec is not None:
                    self.build_precision_map(last_prec)

    def _clamp_orig(self, pt: tuple[int, int]) -> tuple[int, int]:
        return (
            max(0, min(int(pt[0]), self.img_w - 1)),
            max(0, min(int(pt[1]), self.img_h - 1)),
        )

    @staticmethod
    def _orig_to_work(
        orig_pt: tuple[int, int],
        roi_x: int,
        roi_y: int,
        roi_w: int,
        roi_h: int,
        work_w: int,
        work_h: int,
    ) -> tuple[int, int]:
        lx = max(0, min(orig_pt[0] - roi_x, roi_w - 1))
        ly = max(0, min(orig_pt[1] - roi_y, roi_h - 1))
        if work_w <= 1 or roi_w <= 1:
            wx = 0
        elif work_w == roi_w:
            wx = lx
        else:
            wx = int(round(lx * (work_w - 1) / float(roi_w - 1)))
        if work_h <= 1 or roi_h <= 1:
            wy = 0
        elif work_h == roi_h:
            wy = ly
        else:
            wy = int(round(ly * (work_h - 1) / float(roi_h - 1)))
        return (
            max(0, min(wx, work_w - 1)),
            max(0, min(wy, work_h - 1)),
        )

    def _work_to_orig(
        self,
        wx: int,
        wy: int,
        roi_x: int,
        roi_y: int,
        roi_w: int,
        roi_h: int,
        work_w: int,
        work_h: int,
    ) -> tuple[int, int]:
        if work_w <= 1 or roi_w <= 1:
            lx = 0
        elif work_w == roi_w:
            lx = wx
        else:
            lx = int(round(wx * (roi_w - 1) / float(work_w - 1)))
        if work_h <= 1 or roi_h <= 1:
            ly = 0
        elif work_h == roi_h:
            ly = wy
        else:
            ly = int(round(wy * (roi_h - 1) / float(work_h - 1)))
        return self._clamp_orig((roi_x + lx, roi_y + ly))

    def _build_map_in_roi(
        self,
        tool,
        anchor: tuple[int, int],
        roi: QRect,
        work_w: int,
        work_h: int,
    ) -> Optional[tuple[int, int]]:
        if tool is None or not self.is_loaded:
            return None
        c_anchor = self._clamp_orig(anchor)
        work_pt = self._orig_to_work(
            c_anchor, roi.x(), roi.y(), roi.width(), roi.height(), work_w, work_h
        )
        try:
            tool.buildMap(work_pt)
            return c_anchor
        except Exception:
            return None

    def _get_contour_in_roi(
        self,
        tool,
        anchor: Optional[tuple[int, int]],
        target: tuple[int, int],
        roi: QRect,
        work_w: int,
        work_h: int,
    ) -> tuple[tuple[int, int], ...]:
        if not self.is_loaded or anchor is None:
            return ()
        seed_orig = self._clamp_orig(anchor)
        target_orig = self._clamp_orig(target)
        if tool is None or seed_orig == target_orig or (work_w <= 1 and work_h <= 1):
            return (seed_orig,) if seed_orig == target_orig else (seed_orig, target_orig)

        seed_work = self._orig_to_work(
            seed_orig, roi.x(), roi.y(), roi.width(), roi.height(), work_w, work_h
        )
        target_work = self._orig_to_work(
            target_orig, roi.x(), roi.y(), roi.width(), roi.height(), work_w, work_h
        )
        if seed_work == target_work:
            return (seed_orig, target_orig)

        try:
            contour = tool.getContour(target_work)
        except Exception:
            return (seed_orig, target_orig)

        xy_pairs = _extract_cv_contour_xy_pairs(contour)
        if xy_pairs is None:
            return (seed_orig, target_orig)

        pts: list[tuple[int, int]] = []
        for wx_val, wy_val in xy_pairs.tolist():
            wx = int(wx_val)
            wy = int(wy_val)
            op = self._work_to_orig(
                wx, wy, roi.x(), roi.y(), roi.width(), roi.height(), work_w, work_h
            )
            if not pts or pts[-1] != op:
                pts.append(op)

        if not pts:
            return (seed_orig, target_orig)

        pts[0] = seed_orig
        if pts[-1] != target_orig:
            pts.append(target_orig)
        return tuple(pts)

    def build_normal_map(self, anchor: tuple[int, int]) -> bool:
        if not self.is_loaded:
            return False
        self._ensure_normal_tool()
        if self._normal_tool is None:
            return False
        roi = QRect(0, 0, self.img_w, self.img_h)
        built = self._build_map_in_roi(
            self._normal_tool, anchor, roi, self._normal_work_w, self._normal_work_h
        )
        self._normal_map_anchor = built
        return built is not None

    def get_normal_contour(self, target: tuple[int, int]) -> tuple[tuple[int, int], ...]:
        self._ensure_normal_tool()
        roi = QRect(0, 0, self.img_w, self.img_h)
        return self._get_contour_in_roi(
            self._normal_tool,
            self._normal_map_anchor,
            target,
            roi,
            self._normal_work_w,
            self._normal_work_h,
        )

    def prepare_precision_roi(
        self,
        visible_rect: QRect,
        *,
        exact_roi: Optional[QRect] = None,
    ) -> bool:
        if not self.is_loaded or not HAS_MAGNETIC_LASSO_DEPS:
            return False
        if exact_roi is not None and not exact_roi.isEmpty():
            roi = exact_roi.intersected(QRect(0, 0, self.img_w, self.img_h))
            work_w, work_h = roi.width(), roi.height()
            if work_w * work_h > MAGNETIC_LASSO_PRECISION_MAX_PIXELS:
                roi, work_w, work_h = compute_precision_roi(self.img_w, self.img_h, roi, padding=0)
        else:
            roi, work_w, work_h = compute_precision_roi(self.img_w, self.img_h, visible_rect)

        if roi.isEmpty() or work_w <= 0 or work_h <= 0:
            return False

        if not self.normal_is_downscaled:
            crop_view = self._normal_bgr[
                roi.y() : roi.y() + roi.height(),
                roi.x() : roi.x() + roi.width(),
            ]
            if work_w != roi.width() or work_h != roi.height():
                crop = cv2.resize(crop_view, (work_w, work_h), interpolation=cv2.INTER_AREA)
            else:
                crop = crop_view.copy()
        else:
            if self._roi_sampler is not None:
                roi_img = self._roi_sampler(roi)
            elif self._fallback_source_image is not None:
                roi_img = self._fallback_source_image.copy(roi)
            else:
                roi_img = None
            if roi_img is None or roi_img.isNull():
                return False
            crop = _build_bgr_from_qimage(roi_img, work_w, work_h, self._bg_rgb)
            del roi_img

        # 進入精確模式時釋放閒置的一般模式 C++ 建圖物件與先前的精確工具
        self._normal_tool = None
        self._normal_map_anchor = None
        self._prec_tool = None
        self._prec_bgr = None

        self._prec_roi = roi
        self._prec_work_w = work_w
        self._prec_work_h = work_h
        self._prec_bgr = crop
        self._prec_tool = self._create_tool(crop)
        self._prec_map_anchor = None
        return True

    def precision_roi_covers(self, pt: tuple[int, int]) -> bool:
        return (not self._prec_roi.isEmpty()) and self._prec_roi.contains(QPoint(pt[0], pt[1]))

    def build_precision_map(self, anchor: tuple[int, int]) -> bool:
        if self._prec_tool is None or self._prec_roi.isEmpty():
            return False
        if not self.precision_roi_covers(anchor):
            return False
        built = self._build_map_in_roi(
            self._prec_tool, anchor, self._prec_roi, self._prec_work_w, self._prec_work_h
        )
        self._prec_map_anchor = built
        return built is not None

    def get_precision_contour(self, target: tuple[int, int]) -> tuple[tuple[int, int], ...]:
        return self._get_contour_in_roi(
            self._prec_tool,
            self._prec_map_anchor,
            target,
            self._prec_roi,
            self._prec_work_w,
            self._prec_work_h,
        )


class _LassoSensitivitySpinBox(QSpinBox):
    """支援於數值框內直接按 Enter 嘗試閉合與 Esc 返回／退出的數值框。"""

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


class _MagneticLassoOptionWidget(QWidget):
    """磁性套索描繪階段浮動面板（吸附／直線、精確 1:1、敏感度微調）。"""

    straight_mode_changed = pyqtSignal(bool)
    precision_mode_toggled = pyqtSignal(bool)
    sensitivity_changed = pyqtSignal(int)
    close_requested = pyqtSignal()
    cancel_requested = pyqtSignal()

    def __init__(
        self,
        *,
        straight_mode: bool = False,
        precision_mode: bool = False,
        precision_available: bool = True,
        sensitivity: int = DEFAULT_MAGNETIC_LASSO_SENSITIVITY,
        parent=None,
    ):
        super().__init__(parent)
        self._syncing = False
        self._density = "normal"
        self._precision_available = bool(precision_available)

        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(6)

        # 第 1 列：吸附 / 直線 + 精確 1:1
        self._mode_row = QHBoxLayout()
        self._mode_row.setContentsMargins(0, 0, 0, 0)
        self._mode_row.setSpacing(5)

        self.btn_magnetic = QPushButton(t("cutter.magnetic_lasso.mode_magnetic"), self)
        self.btn_magnetic.setObjectName("RegionCutModeButton")
        self.btn_magnetic.setCheckable(True)
        self.btn_magnetic.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_magnetic.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._mode_row.addWidget(self.btn_magnetic)

        self.btn_straight = QPushButton(t("cutter.magnetic_lasso.mode_straight"), self)
        self.btn_straight.setObjectName("RegionCutModeButton")
        self.btn_straight.setCheckable(True)
        self.btn_straight.setToolTip(t("cutter.magnetic_lasso.mode_straight_tooltip"))
        self.btn_straight.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_straight.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._mode_row.addWidget(self.btn_straight)

        self.btn_precision = QPushButton(t("cutter.magnetic_lasso.precision"), self)
        self.btn_precision.setObjectName("MagneticLassoPrecisionButton")
        self.btn_precision.setCheckable(True)
        self.btn_precision.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_precision.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._mode_row.addWidget(self.btn_precision)

        self._root_layout.addLayout(self._mode_row)

        # 第 2 列：吸附敏感度滑桿 + SpinBox
        self._sens_row = QHBoxLayout()
        self._sens_row.setContentsMargins(0, 0, 0, 0)
        self._sens_row.setSpacing(6)

        self.lbl_sensitivity = QLabel(t("cutter.magnetic_lasso.sensitivity"), self)
        self.lbl_sensitivity.setObjectName("MagicWandLabel")
        self._sens_row.addWidget(self.lbl_sensitivity)

        self.slider_sensitivity = QSlider(Qt.Orientation.Horizontal, self)
        self.slider_sensitivity.setObjectName("MagicWandSlider")
        self.slider_sensitivity.setRange(
            MAGNETIC_LASSO_MIN_SENSITIVITY, MAGNETIC_LASSO_MAX_SENSITIVITY
        )
        self.slider_sensitivity.setFixedWidth(106)
        self.slider_sensitivity.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._sens_row.addWidget(self.slider_sensitivity)

        self.spin_sensitivity = _LassoSensitivitySpinBox(self)
        self.spin_sensitivity.setObjectName("MagicWandSpinBox")
        self.spin_sensitivity.setRange(
            MAGNETIC_LASSO_MIN_SENSITIVITY, MAGNETIC_LASSO_MAX_SENSITIVITY
        )
        self.spin_sensitivity.setFixedSize(66, 26)
        self._sens_row.addWidget(self.spin_sensitivity)

        self._root_layout.addLayout(self._sens_row)

        self.sync_state(
            straight_effective=straight_mode,
            precision_enabled=precision_mode,
            precision_available=precision_available,
            sensitivity=sensitivity,
        )

        self.btn_magnetic.clicked.connect(self._on_magnetic_clicked)
        self.btn_straight.clicked.connect(self._on_straight_clicked)
        self.btn_precision.toggled.connect(self._on_precision_toggled)
        self.slider_sensitivity.valueChanged.connect(self._on_slider_value_changed)
        self.spin_sensitivity.valueChanged.connect(self._on_spin_value_changed)
        self.spin_sensitivity.apply_requested.connect(self.close_requested)
        self.spin_sensitivity.cancel_requested.connect(self.cancel_requested)

    def _sync_precision_tooltip(self) -> None:
        if self._precision_available:
            self.btn_precision.setToolTip(t("cutter.magnetic_lasso.precision_tooltip"))
        else:
            self.btn_precision.setToolTip(t("cutter.magnetic_lasso.precision_disabled_tooltip"))

    def retranslate_ui(self) -> None:
        self.btn_straight.setToolTip(t("cutter.magnetic_lasso.mode_straight_tooltip"))
        self._sync_precision_tooltip()
        self.set_density(self._density)

    def set_density(self, density: str) -> None:
        if density not in ("normal", "compact", "mini"):
            density = "normal"
        self._density = density
        if density == "mini":
            self._root_layout.setSpacing(4)
            self._mode_row.setSpacing(3)
            self._sens_row.setSpacing(4)
            self.btn_magnetic.setText(t("cutter.magnetic_lasso.mode_magnetic_mini"))
            self.btn_straight.setText(t("cutter.magnetic_lasso.mode_straight_mini"))
            self.btn_precision.setText(t("cutter.magnetic_lasso.precision_mini"))
            self.lbl_sensitivity.setText(t("cutter.magnetic_lasso.sensitivity_mini"))
            self.slider_sensitivity.setFixedWidth(56)
            self.spin_sensitivity.setFixedSize(46, 21)
        elif density == "compact":
            self._root_layout.setSpacing(5)
            self._mode_row.setSpacing(4)
            self._sens_row.setSpacing(5)
            self.btn_magnetic.setText(t("cutter.magnetic_lasso.mode_magnetic"))
            self.btn_straight.setText(t("cutter.magnetic_lasso.mode_straight"))
            self.btn_precision.setText(t("cutter.magnetic_lasso.precision"))
            self.lbl_sensitivity.setText(t("cutter.magnetic_lasso.sensitivity"))
            self.slider_sensitivity.setFixedWidth(84)
            self.spin_sensitivity.setFixedSize(56, 22)
        else:
            self._root_layout.setSpacing(6)
            self._mode_row.setSpacing(5)
            self._sens_row.setSpacing(6)
            self.btn_magnetic.setText(t("cutter.magnetic_lasso.mode_magnetic"))
            self.btn_straight.setText(t("cutter.magnetic_lasso.mode_straight"))
            self.btn_precision.setText(t("cutter.magnetic_lasso.precision"))
            self.lbl_sensitivity.setText(t("cutter.magnetic_lasso.sensitivity"))
            self.slider_sensitivity.setFixedWidth(106)
            self.spin_sensitivity.setFixedSize(66, 26)
        self.updateGeometry()

    def sync_state(
        self,
        *,
        straight_effective: bool,
        precision_enabled: bool,
        precision_available: bool,
        sensitivity: int,
    ) -> None:
        self._syncing = True
        try:
            self._precision_available = bool(precision_available)
            self.btn_magnetic.setChecked(not straight_effective)
            self.btn_straight.setChecked(bool(straight_effective))
            self.btn_precision.setEnabled(self._precision_available)
            self.btn_precision.setChecked(bool(precision_enabled) and self._precision_available)
            self._sync_precision_tooltip()

            clamped = clamp_sensitivity(sensitivity)
            self.slider_sensitivity.setValue(clamped)
            self.spin_sensitivity.setValue(clamped)
        finally:
            self._syncing = False

    def _on_magnetic_clicked(self) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.btn_magnetic.setChecked(True)
            self.btn_straight.setChecked(False)
        finally:
            self._syncing = False
        self.straight_mode_changed.emit(False)

    def _on_straight_clicked(self) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.btn_magnetic.setChecked(False)
            self.btn_straight.setChecked(True)
        finally:
            self._syncing = False
        self.straight_mode_changed.emit(True)

    def _on_precision_toggled(self, checked: bool) -> None:
        if not self._syncing:
            self.precision_mode_toggled.emit(bool(checked))

    def _on_slider_value_changed(self, value: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.spin_sensitivity.setValue(value)
        finally:
            self._syncing = False
        self.sensitivity_changed.emit(value)

    def _on_spin_value_changed(self, value: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            self.slider_sensitivity.setValue(value)
        finally:
            self._syncing = False
        self.sensitivity_changed.emit(value)


class MagneticLassoCutter(Cutter):
    """磁性套索裁切器：沿邊自動吸附（一般全圖／精確 1:1 視窗雙模式）-> 閉合 -> 切內外確認。"""

    cutter_id = "magnetic_lasso"
    display_name_key = "cutter.magnetic_lasso.name"
    accent = "amber"
    menu_accent_hex = "#d97706"

    START_HIT_TOLERANCE = 9.0
    EDGE_HIT_TOLERANCE = EDGE_HIT_TOLERANCE

    def __init__(
        self,
        *,
        sensitivity: int = DEFAULT_MAGNETIC_LASSO_SENSITIVITY,
        on_settings_changed: Optional[Callable[[int], None]] = None,
        control_mode: str = DEFAULT_CUTTER_CONTROL_MODE,
        on_control_mode_changed: Optional[Callable[[str], None]] = None,
    ):
        self.sensitivity: int = clamp_sensitivity(sensitivity)
        self._on_settings_changed = on_settings_changed

        self.phase: int = 0
        self.anchors: list[tuple[int, int]] = []
        self.segments: list[LassoSegment] = []
        self.invert: bool = False

        self.precision_mode: bool = False
        self._user_straight_mode: bool = False
        self._shift_held: bool = False
        self._precision_paused: bool = False

        self._preview_points: tuple[tuple[int, int], ...] = ()
        self._hovering_start: bool = False

        self._control_mode: str = (
            control_mode
            if control_mode in VALID_CUTTER_CONTROL_MODES
            else DEFAULT_CUTTER_CONTROL_MODE
        )
        self._on_control_mode_changed = on_control_mode_changed
        self._active_ctx: Optional[CanvasContext] = None
        self._option_widget: Optional[_MagneticLassoOptionWidget] = None
        self._control_widget: Optional[RegionCutControlWidget] = None

        self._engine = _MagneticScissorsEngine(self.sensitivity)
        self._viewport_debounce_timer: Optional[QTimer] = None

    @property
    def effective_straight_mode(self) -> bool:
        return self._user_straight_mode or self._shift_held

    @property
    def has_closed_polygon(self) -> bool:
        return self.phase == 2 and len(self.merged_polygon_points()) >= 3

    def is_available(self) -> bool:
        return HAS_MAGNETIC_LASSO_DEPS

    def unavailable_reason(self) -> str:
        return t("radial.magnetic_lasso_dep_disabled")

    def configure_settings(
        self,
        *,
        sensitivity: Optional[int] = None,
        on_settings_changed: Optional[Callable[[int], None]] = None,
    ) -> None:
        if sensitivity is not None:
            self.sensitivity = clamp_sensitivity(sensitivity)
            self._engine.set_sensitivity(self.sensitivity)
        if on_settings_changed is not None:
            self._on_settings_changed = on_settings_changed
        self._sync_option_widget()

    def configure_control_mode(
        self,
        *,
        control_mode: Optional[str] = None,
        on_control_mode_changed: Optional[Callable[[str], None]] = None,
    ) -> None:
        if control_mode is not None and control_mode in VALID_CUTTER_CONTROL_MODES:
            self._control_mode = control_mode
        if on_control_mode_changed is not None:
            self._on_control_mode_changed = on_control_mode_changed

    def supports_control_mode_switch(self) -> bool:
        return True

    def can_toggle_control_mode(self) -> bool:
        return self.phase == 2 and self.has_closed_polygon

    def get_control_mode(self) -> str:
        return self._control_mode

    def set_control_mode(
        self,
        mode: str,
        ctx: Optional[CanvasContext] = None,
        *,
        notify: bool = True,
    ) -> None:
        if mode not in VALID_CUTTER_CONTROL_MODES:
            mode = DEFAULT_CUTTER_CONTROL_MODE
        changed = mode != self._control_mode
        self._control_mode = mode
        active_ctx = ctx if ctx is not None else self._active_ctx
        if active_ctx is not None and self.phase == 2:
            self._sync_active_panel(active_ctx, preserve_user_pos=True)
            active_ctx.sync_hint()
            active_ctx.restore_cursor()
            active_ctx.request_repaint()
        if changed and notify and self._on_control_mode_changed is not None:
            self._on_control_mode_changed(self._control_mode)

    def uses_hand_cursor(self) -> bool:
        return self.phase == 2 and self._control_mode == CUTTER_CONTROL_PANEL

    def reset(self) -> None:
        self._stop_debounce_timer()
        self.phase = 0
        self.anchors.clear()
        self.segments.clear()
        self.invert = False
        self.precision_mode = False
        self._user_straight_mode = False
        self._shift_held = False
        self._precision_paused = False
        self._preview_points = ()
        self._hovering_start = False
        self._engine.clear()

    def enter(self, ctx: CanvasContext) -> None:
        super().enter(ctx)
        self._active_ctx = ctx
        self._ensure_debounce_timer()
        self._engine.load_image(
            ctx.sample_composited_image(),
            roi_sampler=getattr(ctx, "sample_composited_region", None),
        )
        self._sync_active_panel(ctx, preserve_user_pos=False)
        ctx.sync_hint()

    def exit(self, ctx: CanvasContext) -> None:
        self._stop_debounce_timer()
        ctx.set_min_zoom_scale_override(None)
        ctx.hide_transient_message()
        self._active_ctx = None
        super().exit(ctx)

    def retranslate_ui(self) -> None:
        if self._option_widget is not None:
            self._option_widget.retranslate_ui()
        if self._control_widget is not None:
            self._control_widget.retranslate_ui()

    def get_hint(self) -> tuple[str, str, str]:
        title = t("cutter.magnetic_lasso.name")
        if self.phase == 0:
            return (title, t("cutter.magnetic_lasso.step0"), self.accent)
        if self.phase == 1:
            if self.precision_mode and self._precision_paused:
                return (title, t("cutter.magnetic_lasso.step1_paused"), self.accent)
            if self.precision_mode:
                return (title, t("cutter.magnetic_lasso.step1_precision"), self.accent)
            return (title, t("cutter.magnetic_lasso.step1"), self.accent)
        if self._control_mode == CUTTER_CONTROL_PANEL:
            return (title, t("cutter.magnetic_lasso.step2_panel"), self.accent)
        return (title, t("cutter.magnetic_lasso.step2_cursor"), self.accent)

    def get_compact_hint(self) -> tuple[str, str, str]:
        title = t("cutter.magnetic_lasso.name_compact")
        if self.phase == 0:
            return (title, t("cutter.magnetic_lasso.step0_compact"), self.accent)
        if self.phase == 1:
            if self.precision_mode and self._precision_paused:
                return (title, t("cutter.magnetic_lasso.step1_paused_compact"), self.accent)
            if self.precision_mode:
                return (title, t("cutter.magnetic_lasso.step1_precision_compact"), self.accent)
            return (title, t("cutter.magnetic_lasso.step1_compact"), self.accent)
        if self._control_mode == CUTTER_CONTROL_PANEL:
            return (title, t("cutter.magnetic_lasso.step2_panel_compact"), self.accent)
        return (title, t("cutter.magnetic_lasso.step2_cursor_compact"), self.accent)

    # --- 內部計時器與面板同步 ---

    def _ensure_debounce_timer(self) -> QTimer:
        if self._viewport_debounce_timer is None:
            timer = QTimer()
            timer.setSingleShot(True)
            timer.setInterval(MAGNETIC_LASSO_VIEWPORT_DEBOUNCE_MS)
            timer.timeout.connect(self._on_viewport_debounce_timeout)
            self._viewport_debounce_timer = timer
        return self._viewport_debounce_timer

    def _stop_debounce_timer(self) -> None:
        if self._viewport_debounce_timer is not None:
            self._viewport_debounce_timer.stop()

    def _flush_precision_rebuild(self) -> None:
        """供測試或同步流程立即執行 Debounce 後的精確 ROI 重建。"""
        self._stop_debounce_timer()
        self._on_viewport_debounce_timeout()

    def _on_viewport_debounce_timeout(self) -> None:
        ctx = self._active_ctx
        if ctx is None or not self.precision_mode or self.phase not in (0, 1):
            return
        if self.phase == 1 and self.anchors and self._precision_paused:
            return
        self._rebuild_precision_roi_and_map(ctx)
        self._update_preview_from_hover(ctx)
        ctx.request_repaint()

    def _ensure_option_widget(self) -> _MagneticLassoOptionWidget:
        if self._option_widget is None:
            widget = _MagneticLassoOptionWidget(
                straight_mode=self.effective_straight_mode,
                precision_mode=self.precision_mode,
                precision_available=self._engine.normal_is_downscaled,
                sensitivity=self.sensitivity,
            )
            widget.straight_mode_changed.connect(self._on_panel_straight_changed)
            widget.precision_mode_toggled.connect(self._on_panel_precision_toggled)
            widget.sensitivity_changed.connect(self._on_panel_sensitivity_changed)
            widget.close_requested.connect(self._on_panel_close_requested)
            widget.cancel_requested.connect(self._on_panel_cancel_requested)
            self._option_widget = widget
        self._sync_option_widget()
        return self._option_widget

    def _sync_option_widget(self) -> None:
        if self._option_widget is not None:
            self._option_widget.sync_state(
                straight_effective=self.effective_straight_mode,
                precision_enabled=self.precision_mode,
                precision_available=self._engine.normal_is_downscaled,
                sensitivity=self.sensitivity,
            )

    def _ensure_control_widget(self) -> RegionCutControlWidget:
        if self._control_widget is None:
            widget = RegionCutControlWidget(self.invert)
            widget.invert_changed.connect(self._on_panel_invert_changed)
            widget.apply_requested.connect(self._on_panel_apply_requested)
            widget.switch_to_cursor_requested.connect(self._on_panel_switch_to_cursor)
            self._control_widget = widget
        else:
            self._control_widget.sync_invert(self.invert)
        return self._control_widget

    def _sync_active_panel(
        self,
        ctx: CanvasContext,
        *,
        preserve_user_pos: bool = True,
    ) -> None:
        if self.phase in (0, 1):
            widget = self._ensure_option_widget()
            anchor = QPoint(*self.anchors[-1]) if self.anchors else QPoint(0, 0)
            ctx.show_floating_panel(
                widget,
                anchor,
                title=self.display_name,
                preserve_user_pos=preserve_user_pos,
            )
        elif self.phase == 2 and self._control_mode == CUTTER_CONTROL_PANEL:
            widget = self._ensure_control_widget()
            pts = self.merged_polygon_points()
            anchor = (
                QPoint(max(p[0] for p in pts), max(p[1] for p in pts))
                if pts
                else QPoint(0, 0)
            )
            ctx.show_floating_panel(
                widget,
                anchor,
                title=self.display_name,
                preserve_user_pos=preserve_user_pos,
            )
        else:
            ctx.hide_floating_panel()

    def _on_panel_straight_changed(self, straight: bool) -> None:
        if self._active_ctx is not None:
            self.set_straight_mode(self._active_ctx, straight)

    def _on_panel_precision_toggled(self, enabled: bool) -> None:
        if self._active_ctx is not None:
            self.set_precision_mode(self._active_ctx, enabled)

    def _on_panel_sensitivity_changed(self, value: int) -> None:
        self.set_sensitivity(self._active_ctx, value)

    def _on_panel_close_requested(self) -> None:
        if self._active_ctx is not None and self.phase == 1:
            self.close_draft(self._active_ctx)

    def _on_panel_cancel_requested(self) -> None:
        if self._active_ctx is not None:
            if not self.on_back_or_cancel(self._active_ctx):
                self._active_ctx.cancel_cutter()

    def _on_panel_invert_changed(self, invert: bool) -> None:
        if self._active_ctx is not None:
            self.set_invert(self._active_ctx, invert)

    def _on_panel_apply_requested(self) -> None:
        if self._active_ctx is not None:
            self.apply_cut(self._active_ctx)

    def _on_panel_switch_to_cursor(self) -> None:
        if self._active_ctx is not None:
            self.set_control_mode(CUTTER_CONTROL_CURSOR, ctx=self._active_ctx, notify=True)

    # --- 參數與雙模式控制 ---

    def set_sensitivity(self, ctx: Optional[CanvasContext], value: int) -> None:
        clamped = clamp_sensitivity(value)
        if clamped != self.sensitivity:
            self.sensitivity = clamped
            self._engine.set_sensitivity(clamped)
            if self._on_settings_changed is not None:
                self._on_settings_changed(clamped)
        self._sync_option_widget()
        if ctx is not None:
            self._update_preview_from_hover(ctx)
            ctx.request_repaint()

    def set_straight_mode(self, ctx: CanvasContext, enabled: bool) -> None:
        self._user_straight_mode = bool(enabled)
        self._sync_option_widget()
        self._update_preview_from_hover(ctx)
        ctx.request_repaint()

    def set_invert(self, ctx: CanvasContext, invert: bool) -> None:
        new_invert = bool(invert)
        changed = new_invert != self.invert
        self.invert = new_invert
        if self._control_widget is not None:
            self._control_widget.sync_invert(self.invert)
        if changed:
            ctx.request_repaint()

    def _rebuild_precision_roi_and_map(self, ctx: CanvasContext) -> None:
        vis = ctx.visible_image_rect()
        self._engine.prepare_precision_roi(vis)
        if self.phase == 1 and self.anchors:
            self._engine.build_precision_map(self.anchors[-1])

    def _refresh_precision_anchor_visibility(
        self,
        ctx: CanvasContext,
        *,
        rebuild_if_visible: bool,
    ) -> None:
        if not self.precision_mode or self.phase != 1 or not self.anchors:
            return
        vis = ctx.visible_image_rect()
        last_anchor = self.anchors[-1]
        in_view = vis.isEmpty() or vis.contains(QPoint(last_anchor[0], last_anchor[1]))
        if not in_view:
            if not self._precision_paused:
                self._precision_paused = True
                ctx.sync_hint()
            if not self.effective_straight_mode:
                self._preview_points = ()
            ctx.show_transient_message(
                t("cutter.magnetic_lasso.msg_anchor_out_of_view"),
                duration_ms=0,
            )
            ctx.request_repaint()
            return

        if self._precision_paused:
            self._precision_paused = False
            ctx.hide_transient_message()
            ctx.sync_hint()

        if rebuild_if_visible:
            self._ensure_debounce_timer().start()

    def set_precision_mode(self, ctx: CanvasContext, enabled: bool) -> None:
        target_enabled = bool(enabled)
        if target_enabled and not self._engine.normal_is_downscaled:
            self.precision_mode = False
            self._precision_paused = False
            self._sync_option_widget()
            ctx.show_transient_message(t("cutter.magnetic_lasso.msg_already_native_res"))
            return

        if target_enabled == self.precision_mode:
            return

        if target_enabled:
            if self.phase == 1 and self.anchors:
                center_pt = QPoint(self.anchors[-1][0], self.anchors[-1][1])
            else:
                vis = ctx.visible_image_rect()
                if not vis.isEmpty():
                    center_pt = vis.center()
                else:
                    iw, ih = ctx.image_size()
                    center_pt = QPoint(max(0, iw // 2), max(0, ih // 2))

            self.precision_mode = True
            self._precision_paused = False
            ctx.set_min_zoom_scale_override(1.0)
            ctx.center_viewport_on_image_point(center_pt)
            self._stop_debounce_timer()
            self._rebuild_precision_roi_and_map(ctx)
            self._refresh_precision_anchor_visibility(ctx, rebuild_if_visible=False)
        else:
            self._stop_debounce_timer()
            self.precision_mode = False
            self._precision_paused = False
            ctx.set_min_zoom_scale_override(None)
            ctx.hide_transient_message()
            self._engine.clear_precision()
            if self.phase == 1 and self.anchors:
                self._engine.build_normal_map(self.anchors[-1])

        self._sync_option_widget()
        self._update_preview_from_hover(ctx)
        ctx.sync_hint()
        ctx.request_repaint()

    # --- 幾何、閉合與遮罩建構 ---

    def _compute_segment_points(
        self,
        start_anchor: tuple[int, int],
        target_pt: tuple[int, int],
        *,
        force_straight: bool = False,
    ) -> tuple[str, tuple[tuple[int, int], ...]]:
        if force_straight or self.effective_straight_mode:
            pts = (
                (start_anchor,)
                if start_anchor == target_pt
                else (start_anchor, target_pt)
            )
            return SEGMENT_MODE_STRAIGHT, pts

        if self.precision_mode:
            if self._precision_paused:
                return SEGMENT_MODE_PRECISION, ()
            raw = self._engine.get_precision_contour(target_pt)
            return SEGMENT_MODE_PRECISION, simplify_contour_points(raw)

        raw = self._engine.get_normal_contour(target_pt)
        return SEGMENT_MODE_NORMAL, simplify_contour_points(raw)

    def _build_merged_polygon_points(
        self,
        extra_segment: Optional[LassoSegment] = None,
    ) -> tuple[tuple[int, int], ...]:
        segs = list(self.segments)
        if extra_segment is not None:
            segs.append(extra_segment)
        if not segs:
            return ()

        merged: list[tuple[int, int]] = []
        for seg in segs:
            for pt in seg.points:
                if not merged or merged[-1] != pt:
                    merged.append(pt)
        if len(merged) >= 2 and merged[0] == merged[-1]:
            merged.pop()
        return tuple(merged)

    def merged_polygon_points(self) -> tuple[tuple[int, int], ...]:
        return self._build_merged_polygon_points()

    def _is_near_start(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        if self.phase != 1 or len(self.anchors) < 2:
            return False
        wp0 = ctx.image_to_widget(QPoint(self.anchors[0][0], self.anchors[0][1]))
        return math.hypot(local_pos.x() - wp0.x(), local_pos.y() - wp0.y()) <= (
            self.START_HIT_TOLERANCE + 1.0
        )

    def _can_close_to_start(self, ctx: CanvasContext, *, force_straight: bool = False) -> bool:
        if self.phase != 1 or len(self.anchors) < 2:
            return False
        if self.precision_mode and not (force_straight or self.effective_straight_mode):
            if self._precision_paused:
                return False
            vis = ctx.visible_image_rect()
            if not vis.isEmpty():
                s_pt = QPoint(self.anchors[0][0], self.anchors[0][1])
                e_pt = QPoint(self.anchors[-1][0], self.anchors[-1][1])
                if not vis.contains(s_pt) or not vis.contains(e_pt):
                    return False

        _, pts = self._compute_segment_points(
            self.anchors[-1],
            self.anchors[0],
            force_straight=force_straight,
        )
        if not pts:
            return False
        closing_seg = LassoSegment(
            start_anchor=self.anchors[-1],
            end_anchor=self.anchors[0],
            points=pts,
            mode=SEGMENT_MODE_STRAIGHT,
        )
        merged = self._build_merged_polygon_points(extra_segment=closing_seg)
        return len(merged) >= 3 and PolygonCutter.shoelace_area2(merged) != 0

    def _hit_test_edge(self, ctx: CanvasContext, pos: QPointF) -> bool:
        pts = self.merged_polygon_points()
        n = len(pts)
        if n < 3:
            return False
        w_pts = [ctx.image_to_widget(QPoint(p[0], p[1])) for p in pts]
        px, py = pos.x(), pos.y()
        for i in range(n):
            p1 = w_pts[i]
            p2 = w_pts[(i + 1) % n]
            if (
                PolygonCutter._point_to_segment_dist(
                    px, py, p1.x(), p1.y(), p2.x(), p2.y()
                )
                <= self.EDGE_HIT_TOLERANCE
            ):
                return True
        return False

    def _is_point_in_polygon(self, ctx: CanvasContext, pos: QPointF) -> bool:
        pts = self.merged_polygon_points()
        if len(pts) < 3:
            return False
        poly = QPolygonF([ctx.image_to_widget(QPoint(p[0], p[1])) for p in pts])
        return poly.containsPoint(pos, Qt.FillRule.OddEvenFill)

    def _update_invert_from_pos(self, ctx: CanvasContext, pos: QPointF) -> bool:
        if self.phase != 2 or self._control_mode != CUTTER_CONTROL_CURSOR:
            return False
        if self._hit_test_edge(ctx, pos):
            return False
        new_invert = not self._is_point_in_polygon(ctx, pos)
        if new_invert != self.invert:
            self.invert = new_invert
            if self._control_widget is not None:
                self._control_widget.sync_invert(self.invert)
            return True
        return False

    def _update_preview_from_hover(
        self,
        ctx: CanvasContext,
        hover_override: Optional[QPoint] = None,
    ) -> None:
        if self.phase != 1 or not self.anchors:
            self._preview_points = ()
            return
        hover_pt = hover_override if hover_override is not None else ctx.hover_image_pos()
        if hover_pt is None:
            self._preview_points = ()
            return
        target = (
            self.anchors[0]
            if self._hovering_start and len(self.anchors) >= 2
            else (hover_pt.x(), hover_pt.y())
        )
        _, pts = self._compute_segment_points(self.anchors[-1], target)
        self._preview_points = pts

    def close_draft(
        self,
        ctx: CanvasContext,
        *,
        force_straight: bool = False,
    ) -> bool:
        if self.phase != 1 or len(self.anchors) < 2:
            return False

        use_straight = bool(force_straight or self.effective_straight_mode)
        if self.precision_mode and not use_straight:
            vis = ctx.visible_image_rect()
            s_pt = QPoint(self.anchors[0][0], self.anchors[0][1])
            e_pt = QPoint(self.anchors[-1][0], self.anchors[-1][1])
            if (not vis.isEmpty() and (not vis.contains(s_pt) or not vis.contains(e_pt))) or self._precision_paused:
                ctx.show_transient_message(
                    t("cutter.magnetic_lasso.msg_close_start_out_of_view"),
                    duration_ms=4200,
                )
                return False

        seg_mode, pts = self._compute_segment_points(
            self.anchors[-1],
            self.anchors[0],
            force_straight=use_straight,
        )
        if not pts:
            return False
        closing_seg = LassoSegment(
            start_anchor=self.anchors[-1],
            end_anchor=self.anchors[0],
            points=pts,
            mode=seg_mode,
        )
        merged = self._build_merged_polygon_points(extra_segment=closing_seg)
        if len(merged) < 3 or PolygonCutter.shoelace_area2(merged) == 0:
            return False

        self._stop_debounce_timer()
        self.segments.append(closing_seg)
        self.phase = 2
        self.invert = False
        self._hovering_start = False
        self._preview_points = ()
        self._precision_paused = False
        ctx.hide_transient_message()
        if self.precision_mode:
            ctx.set_min_zoom_scale_override(None)
        self._sync_active_panel(ctx, preserve_user_pos=True)
        ctx.sync_hint()
        ctx.restore_cursor()
        ctx.request_repaint()
        return True

    def build_mask(self, ctx: CanvasContext) -> Optional[MaskItem]:
        """根據裁切器生成遮罩。"""
        if self.phase != 2:
            return None
        pts = self.merged_polygon_points()
        if len(pts) < 3 or PolygonCutter.shoelace_area2(pts) == 0:
            return None
        return PolygonMaskItem(points=pts, invert=bool(self.invert))

    def apply_cut(self, ctx: CanvasContext) -> bool:
        mask = self.build_mask(ctx)
        if mask is None:
            return False
        return ctx.commit_mask(mask)

    def get_preview_mask(self, ctx: CanvasContext) -> tuple[Optional[MaskItem], int]:
        """根據裁切器生成遮罩（供畫布即時預覽使用）。"""
        if self.phase != 2:
            return None, 0
        pts = self.merged_polygon_points()
        if len(pts) < 3:
            return None, 0
        return PolygonMaskItem(points=pts, invert=bool(self.invert)), 178

    # --- 事件處理 ---

    @staticmethod
    def _sync_shift_from_app() -> bool:
        return bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)

    def on_mouse_move(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> bool:
        if self._sync_shift_from_app() and not self._shift_held:
            self._shift_held = True
            self._sync_option_widget()

        if self.phase == 1 and self.anchors:
            near_start = self._is_near_start(ctx, local_pos)
            can_close = near_start and self._can_close_to_start(ctx)
            self._hovering_start = can_close
            if can_close:
                ctx.set_cursor(Qt.CursorShape.PointingHandCursor)
            else:
                ctx.restore_cursor()
            self._update_preview_from_hover(ctx, hover_override=img_pt)
            ctx.request_repaint()
            return True

        if self.phase == 2:
            self._hovering_start = False
            if self._update_invert_from_pos(ctx, local_pos):
                ctx.request_repaint()
            ctx.restore_cursor()
            return True

        return False

    def on_left_click(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> None:
        if self._sync_shift_from_app() and not self._shift_held:
            self._shift_held = True
            self._sync_option_widget()

        pt = (img_pt.x(), img_pt.y())
        if self.phase == 0:
            self.anchors = [pt]
            self.segments = []
            self.phase = 1
            if self.precision_mode:
                if not self._engine.precision_roi_covers(pt):
                    self._rebuild_precision_roi_and_map(ctx)
                else:
                    self._engine.build_precision_map(pt)
                self._refresh_precision_anchor_visibility(ctx, rebuild_if_visible=False)
            else:
                self._engine.build_normal_map(pt)
            self._sync_active_panel(ctx, preserve_user_pos=True)
            ctx.sync_hint()
            ctx.request_repaint()
            return

        if self.phase == 1:
            if self._is_near_start(ctx, local_pos) and self._can_close_to_start(ctx):
                self.close_draft(ctx)
                return

            if not self.anchors:
                return
            if pt == self.anchors[-1]:
                return

            if self.precision_mode and self._precision_paused and not self.effective_straight_mode:
                ctx.show_transient_message(
                    t("cutter.magnetic_lasso.msg_anchor_out_of_view"),
                    duration_ms=0,
                )
                return

            seg_mode, pts = self._compute_segment_points(self.anchors[-1], pt)
            if not pts:
                return
            self.segments.append(
                LassoSegment(
                    start_anchor=self.anchors[-1],
                    end_anchor=pt,
                    points=pts,
                    mode=seg_mode,
                )
            )
            self.anchors.append(pt)

            if self.precision_mode:
                if not self._engine.precision_roi_covers(pt):
                    self._rebuild_precision_roi_and_map(ctx)
                else:
                    self._engine.build_precision_map(pt)
                self._refresh_precision_anchor_visibility(ctx, rebuild_if_visible=False)
            else:
                self._engine.build_normal_map(pt)

            self._hovering_start = False
            self._preview_points = ()
            ctx.sync_hint()
            ctx.request_repaint()
            return

        if self.phase == 2 and self._control_mode == CUTTER_CONTROL_CURSOR:
            self._update_invert_from_pos(ctx, local_pos)
            self.apply_cut(ctx)

    def _step_back_one_anchor(self, ctx: CanvasContext) -> bool:
        if self.phase == 2:
            self.phase = 1
            self.invert = False
            if self.segments and len(self.segments) >= len(self.anchors):
                self.segments.pop()
            if self.precision_mode and self.anchors:
                ctx.set_min_zoom_scale_override(1.0)
                last_pt = QPoint(self.anchors[-1][0], self.anchors[-1][1])
                vis = ctx.visible_image_rect()
                if not vis.isEmpty() and not vis.contains(last_pt):
                    ctx.center_viewport_on_image_point(last_pt)
                self._rebuild_precision_roi_and_map(ctx)
                self._refresh_precision_anchor_visibility(ctx, rebuild_if_visible=False)
            elif self.anchors:
                self._engine.build_normal_map(self.anchors[-1])
            self._sync_active_panel(ctx, preserve_user_pos=True)
            self._update_preview_from_hover(ctx)
            ctx.sync_hint()
            ctx.restore_cursor()
            ctx.request_repaint()
            return True

        if self.phase == 1:
            if len(self.anchors) > 1:
                self.anchors.pop()
                if self.segments:
                    self.segments.pop()
                prev = self.anchors[-1]
                if self.precision_mode:
                    prev_pt = QPoint(prev[0], prev[1])
                    vis = ctx.visible_image_rect()
                    if not vis.isEmpty() and not vis.contains(prev_pt):
                        ctx.center_viewport_on_image_point(prev_pt)
                    self._precision_paused = False
                    ctx.hide_transient_message()
                    self._rebuild_precision_roi_and_map(ctx)
                else:
                    self._engine.build_normal_map(prev)
                self._hovering_start = False
                self._update_preview_from_hover(ctx)
                ctx.sync_hint()
                ctx.restore_cursor()
                ctx.request_repaint()
                return True

            if len(self.anchors) == 1:
                self.anchors.clear()
                self.segments.clear()
                self.phase = 0
                self._precision_paused = False
                self._preview_points = ()
                self._hovering_start = False
                ctx.hide_transient_message()
                ctx.sync_hint()
                ctx.restore_cursor()
                ctx.request_repaint()
                return True

        return False

    def on_back_or_cancel(self, ctx: CanvasContext) -> bool:
        return self._step_back_one_anchor(ctx)

    def on_key_press(self, ctx: CanvasContext, key: int) -> bool:
        if key == Qt.Key.Key_Shift:
            if not self._shift_held:
                self._shift_held = True
                self._sync_option_widget()
                if self.phase == 1:
                    self._update_preview_from_hover(ctx)
                    ctx.request_repaint()
            return True

        if key == Qt.Key.Key_Backspace and self.phase in (1, 2):
            return self._step_back_one_anchor(ctx)

        if key == Qt.Key.Key_Tab and self.can_toggle_control_mode():
            next_mode = (
                CUTTER_CONTROL_PANEL
                if self._control_mode == CUTTER_CONTROL_CURSOR
                else CUTTER_CONTROL_CURSOR
            )
            self.set_control_mode(next_mode, ctx=ctx, notify=True)
            return True

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.phase == 1 and len(self.anchors) >= 2:
                return self.close_draft(ctx)
            if self.phase == 2 and self.has_closed_polygon:
                self.apply_cut(ctx)
                return True
        return False

    def on_key_release(self, ctx: CanvasContext, key: int) -> bool:
        if key == Qt.Key.Key_Shift:
            if self._shift_held:
                self._shift_held = False
                self._sync_option_widget()
                if self.phase == 1:
                    self._update_preview_from_hover(ctx)
                    ctx.request_repaint()
            return True
        return False

    def on_viewport_changed(self, ctx: CanvasContext) -> None:
        if not self.precision_mode or self.phase not in (0, 1):
            return
        if self.phase == 1 and self.anchors:
            self._refresh_precision_anchor_visibility(ctx, rebuild_if_visible=True)
        else:
            self._ensure_debounce_timer().start()

    # --- 繪製輔助疊層與選單圖示 ---

    @staticmethod
    def _draw_polyline_pair(
        painter: QPainter,
        w_pts: list[QPointF],
        color_hex: str,
        *,
        dashed: bool = False,
        width: float = 2.0,
    ) -> None:
        if len(w_pts) < 2:
            return
        poly = QPolygonF(w_pts)
        style = Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine
        painter.setPen(
            QPen(
                QColor("#0f172a"),
                width + 2.0,
                style,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.drawPolyline(poly)
        painter.setPen(
            QPen(
                QColor(color_hex),
                width,
                style,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.drawPolyline(poly)

    def paint_overlay(self, painter: QPainter, ctx: CanvasContext) -> None:
        if not self.anchors and self.phase != 2:
            return

        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)

        if self.phase in (0, 1):
            for seg in self.segments:
                solid_hex, _ = _SEGMENT_COLORS.get(
                    seg.mode, _SEGMENT_COLORS[SEGMENT_MODE_NORMAL]
                )
                w_pts = [ctx.image_to_widget(QPoint(x, y)) for x, y in seg.points]
                self._draw_polyline_pair(painter, w_pts, solid_hex, dashed=False, width=2.0)

            if self.phase == 1 and self.anchors and len(self._preview_points) >= 2:
                if self.effective_straight_mode:
                    prev_mode = SEGMENT_MODE_STRAIGHT
                elif self.precision_mode:
                    prev_mode = SEGMENT_MODE_PRECISION
                else:
                    prev_mode = SEGMENT_MODE_NORMAL
                _, dash_hex = _SEGMENT_COLORS[prev_mode]
                w_prev = [ctx.image_to_widget(QPoint(x, y)) for x, y in self._preview_points]
                self._draw_polyline_pair(painter, w_prev, dash_hex, dashed=True, width=1.8)

            can_snap_start = self._hovering_start and len(self.anchors) >= 2
            for idx, (ax, ay) in enumerate(self.anchors):
                wp = ctx.image_to_widget(QPoint(ax, ay))
                if idx == 0 and can_snap_start:
                    painter.setPen(QPen(QColor("#0f172a"), 2.2))
                    painter.setBrush(QBrush(QColor("#10b981")))
                    painter.drawEllipse(wp, 7.0, 7.0)
                elif idx == 0:
                    painter.setPen(QPen(QColor("#0f172a"), 2.0))
                    painter.setBrush(QBrush(QColor("#fbbf24")))
                    painter.drawEllipse(wp, 5.2, 5.2)
                else:
                    painter.setPen(QPen(QColor("#0f172a"), 2.0))
                    painter.setBrush(QBrush(QColor("#f8fafc")))
                    painter.drawEllipse(wp, 4.0, 4.0)
        else:
            pts = self.merged_polygon_points()
            if len(pts) >= 3:
                w_pts = [ctx.image_to_widget(QPoint(x, y)) for x, y in pts]
                poly_closed = QPolygonF(w_pts)
                painter.setPen(
                    QPen(
                        QColor("#0f172a"),
                        4.0,
                        Qt.PenStyle.DashLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                )
                painter.drawPolygon(poly_closed)
                painter.setPen(
                    QPen(
                        QColor("#f59e0b"),
                        2.0,
                        Qt.PenStyle.DashLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                )
                painter.drawPolygon(poly_closed)

                for idx, (ax, ay) in enumerate(self.anchors):
                    wp = ctx.image_to_widget(QPoint(ax, ay))
                    painter.setPen(QPen(QColor("#0f172a"), 1.8))
                    painter.setBrush(QBrush(QColor("#fbbf24" if idx == 0 else "#f8fafc")))
                    painter.drawEllipse(wp, 3.8, 3.8)

        painter.restore()

    def draw_menu_icon(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        color: QColor,
    ) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 滑順傾斜橢圓套索繩環（不畫定位點，保持純粹套索輪廓）
        rope_pen = QPen(
            color,
            1.95,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(rope_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        loop = QPainterPath()
        loop.moveTo(cx - 5.8, cy + 1.8)
        loop.cubicTo(cx - 10.8, cy - 0.8, cx - 9.2, cy - 8.6, cx - 1.0, cy - 9.0)
        loop.cubicTo(cx + 6.4, cy - 9.4, cx + 8.2, cy - 2.8, cx + 2.2, cy + 0.6)
        loop.cubicTo(cx - 1.0, cy + 2.4, cx - 3.9, cy + 2.6, cx - 5.8, cy + 1.8)
        painter.drawPath(loop)

        # 套索垂尾（由左下收束處自然垂落的 S 形繩尾）
        tail = QPainterPath()
        tail.moveTo(cx - 5.8, cy + 1.8)
        tail.cubicTo(cx - 7.4, cy + 4.4, cx - 4.8, cy + 7.0, cx - 9.0, cy + 9.0)
        painter.drawPath(tail)

        # 收束繩結斜線（強化繩環收緊感，不使用圓點）
        cinch_pen = QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        painter.setPen(cinch_pen)
        painter.drawLine(QPointF(cx - 7.3, cy + 2.9), QPointF(cx - 4.3, cy + 1.6))

        # 右下 U 型磁鐵（與套索保持適度間距）
        mag = QPainterPath()
        mag.moveTo(cx + 2.2, cy + 3.8)
        mag.lineTo(cx + 2.2, cy + 6.0)
        mag.arcTo(QRectF(cx + 2.2, cy + 2.6, 6.8, 6.8), 180.0, 180.0)
        mag.lineTo(cx + 9.0, cy + 3.8)
        painter.setPen(
            QPen(color, 2.15, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin)
        )
        painter.drawPath(mag)

        # 磁鐵兩極端塊（以負空間細縫區隔，跟隨 color 以適配停用與懸停狀態）
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(color))
        painter.drawRect(QRectF(cx + 1.12, cy + 1.1, 2.16, 1.65))
        painter.drawRect(QRectF(cx + 7.92, cy + 1.1, 2.16, 1.65))

        painter.restore()
