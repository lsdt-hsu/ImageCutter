from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Optional

from PyQt6.QtGui import QColor

from src.constants import (
    DEFAULT_CUSTOM_MASK_COLOR,
    DEFAULT_MASK_BLEND_MODE,
    DEFAULT_MASK_COLOR_ARGB,
    MASK_BLEND_OVERLAY,
    MASK_BLEND_REPLACE,
    MASK_CUSTOM_COLOR_COUNT,
    MASK_RECENT_COLOR_COUNT,
    MASK_SIMILAR_COLOR_THRESHOLD,
    VALID_MASK_BLEND_MODES,
)


def parse_hex_color(raw: str) -> Optional[QColor]:
    """解析 6 碼 (#RRGGBB / RRGGBB) 或 8 碼 (#AARRGGBB / AARRGGBB) 十六進位色碼。"""
    if not isinstance(raw, str):
        return None
    s = raw.strip().lstrip("#")
    if len(s) not in (6, 8):
        return None
    try:
        int(s, 16)
    except ValueError:
        return None
    c = QColor(f"#{s}")
    if not c.isValid():
        return None
    if len(s) == 6:
        c.setAlpha(255)
    return c


def normalize_argb_hex(
    value: QColor | str | None,
    *,
    default: str = DEFAULT_MASK_COLOR_ARGB,
) -> str:
    """將顏色正規化為小寫 9 碼 '#aarrggbb'（7 碼 '#rrggbb' 自動補上 ff）。"""
    c = qcolor_from_argb_hex(value, default=default)
    return c.name(QColor.NameFormat.HexArgb).lower()


def qcolor_from_argb_hex(
    value: QColor | str | None,
    *,
    default: str = DEFAULT_MASK_COLOR_ARGB,
) -> QColor:
    """將 '#aarrggbb'、'#rrggbb' 或 QColor 解析為完整 RGBA 之 QColor。"""
    if isinstance(value, QColor):
        if value.isValid():
            return QColor(value)
    elif isinstance(value, str):
        parsed = parse_hex_color(value)
        if parsed is not None:
            return parsed
        c = QColor(value)
        if c.isValid():
            return c

    fallback = parse_hex_color(default)
    if fallback is not None:
        return fallback
    return QColor(255, 255, 255, 0)


def format_argb_display(value: QColor | str) -> str:
    """回傳供 UI 顯示之大寫 '#AARRGGBB' 字串。"""
    return normalize_argb_hex(value).upper()


def normalize_blend_mode(value: object) -> str:
    """正規化半透明遮罩合成模式（僅允許 'replace' / 'overlay'）。"""
    if isinstance(value, str) and value in VALID_MASK_BLEND_MODES:
        return value
    return DEFAULT_MASK_BLEND_MODE


def normalize_custom_colors(
    values: object,
    *,
    count: int = MASK_CUSTOM_COLOR_COUNT,
    default_slot: str = DEFAULT_CUSTOM_MASK_COLOR,
) -> list[str]:
    """正規化為固定長度的 '#aarrggbb' 自訂色清單，不足或無效槽位補純白。"""
    fill = normalize_argb_hex(default_slot, default="#ffffffff")
    out: list[str] = []
    if isinstance(values, (list, tuple)):
        for item in values:
            if len(out) >= count:
                break
            out.append(normalize_argb_hex(item if isinstance(item, str) else None, default=fill))
    while len(out) < count:
        out.append(fill)
    return out


def normalize_recent_colors(
    values: object,
    *,
    max_count: int = MASK_RECENT_COLOR_COUNT,
) -> list[str]:
    """正規化並去重最近使用色清單（保留最前順序，上限 max_count）。"""
    out: list[str] = []
    seen: set[str] = set()
    if isinstance(values, (list, tuple)):
        for item in values:
            if not isinstance(item, str):
                continue
            parsed = parse_hex_color(item)
            if parsed is None:
                continue
            hx = parsed.name(QColor.NameFormat.HexArgb).lower()
            if hx not in seen:
                seen.add(hx)
                out.append(hx)
                if len(out) >= max_count:
                    break
    return out


def rgba_distance(c1: QColor | str, c2: QColor | str) -> float:
    """計算兩個顏色的 4D RGBA 歐氏距離。"""
    q1 = qcolor_from_argb_hex(c1)
    q2 = qcolor_from_argb_hex(c2)
    return math.sqrt(
        float(q1.red() - q2.red()) ** 2
        + float(q1.green() - q2.green()) ** 2
        + float(q1.blue() - q2.blue()) ** 2
        + float(q1.alpha() - q2.alpha()) ** 2
    )


def find_closest_similar_color(
    current_hex: str,
    custom_colors: Sequence[str],
    recent_colors: Sequence[str],
    *,
    threshold: float = MASK_SIMILAR_COLOR_THRESHOLD,
) -> Optional[tuple[str, str]]:
    """
    若當前色與任一自訂色或最近使用色完全相等則回傳 None；
    否則尋找 0 < distance <= threshold 中最接近者並回傳 (matched_hex, source)。
    source 為 'custom' 或 'recent'（同距離優先 'custom'）。
    """
    cur = normalize_argb_hex(current_hex)
    norm_custom = [normalize_argb_hex(c) for c in custom_colors]
    norm_recent = [normalize_argb_hex(c) for c in recent_colors]

    if cur in norm_custom or cur in norm_recent:
        return None

    best_match: Optional[tuple[str, str]] = None
    best_dist = float(threshold) + 1e-9

    for source, palette in (("custom", norm_custom), ("recent", norm_recent)):
        for cand in palette:
            dist = rgba_distance(cur, cand)
            if 0.0 < dist <= threshold and dist < best_dist - 1e-9:
                best_dist = dist
                best_match = (cand, source)
    return best_match


def apply_recent_colors_on_confirm(
    current_hex: str,
    custom_colors: Sequence[str],
    recent_colors: Sequence[str],
    *,
    picked_from_basic: bool,
    max_recent: int = MASK_RECENT_COLOR_COUNT,
) -> list[str]:
    """
    點擊「確定」時依兩階段順序更新最近使用色清單：
    1. 若當前色（完整 #aarrggbb，含 alpha）已是最近使用色之一 -> 移至第 1 格。
    2. 否則若當前色不是自訂色、也不是直接點擊基本顏色選取的 -> 插入第 1 格。
    """
    cur = normalize_argb_hex(current_hex)
    norm_custom = {normalize_argb_hex(c) for c in custom_colors}
    norm_recent = normalize_recent_colors(list(recent_colors), max_count=max_recent)

    if cur in norm_recent:
        updated = [cur] + [c for c in norm_recent if c != cur]
        return updated[:max_recent]

    if cur not in norm_custom and not picked_from_basic:
        return ([cur] + norm_recent)[:max_recent]

    return norm_recent


def assign_custom_color_slot(
    slot_index: int,
    current_hex: str,
    custom_colors: Sequence[str],
    recent_colors: Sequence[str],
) -> tuple[list[str], list[str]]:
    """
    右鍵覆寫指定自訂色槽位為當前色；
    若該色碼（含 alpha）存在於最近使用色清單中，同步將其自最近使用色移除。
    """
    norm_custom = normalize_custom_colors(list(custom_colors))
    norm_recent = normalize_recent_colors(list(recent_colors))
    if not (0 <= slot_index < len(norm_custom)):
        return norm_custom, norm_recent

    cur = normalize_argb_hex(current_hex)
    norm_custom[slot_index] = cur
    if cur in norm_recent:
        norm_recent = [c for c in norm_recent if c != cur]
    return norm_custom, norm_recent


def format_supports_alpha(qt_format: str) -> bool:
    """依 Qt 輸出格式判斷是否支援透明／半透明通道。"""
    if not isinstance(qt_format, str):
        return False
    return qt_format.strip().upper() not in ("JPEG", "JPG", "BMP")


def effective_mask_color_for_format(
    argb_hex: str,
    blend_mode: str,
    *,
    format_supports_transparent: bool,
) -> tuple[str, bool, str]:
    """
    計算實際建立／預覽遮罩時應採用的 (argb_hex, is_fully_transparent, effective_blend_mode)。
    - 當輸出格式不支援透明時，若 alpha < 255 則強制降級為不透明純色 (#ffrrggbb, False, 'replace')。
    - alpha == 0 且支援透明 -> (hex, True, 'replace')。
    - alpha == 255 -> (hex, False, 'replace')。
    - 0 < alpha < 255 且支援透明 -> (hex, False, normalized_blend_mode)。
    """
    c = qcolor_from_argb_hex(argb_hex)
    a = c.alpha()
    hex_full = c.name(QColor.NameFormat.HexArgb).lower()
    if a == 255:
        return hex_full, False, MASK_BLEND_REPLACE

    if not format_supports_transparent:
        opaque = QColor(c.red(), c.green(), c.blue(), 255)
        return opaque.name(QColor.NameFormat.HexArgb).lower(), False, MASK_BLEND_REPLACE

    if a == 0:
        return hex_full, True, MASK_BLEND_REPLACE

    mode = MASK_BLEND_OVERLAY if blend_mode == MASK_BLEND_OVERLAY else MASK_BLEND_REPLACE
    return hex_full, False, mode
