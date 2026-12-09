from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QColor

from src.constants import (
    MAX_MASKS,
    DEFAULT_MASK_COLOR,
    DEFAULT_MASK_TRANSPARENT,
)
from src.exporter import normalize_crop_rect
from src.utils import get_line_abc


class ToolMode(Enum):
    """主畫布工具模式列舉。"""
    NORMAL = 'normal'
    SELECT_BOX = 'select_box'
    RECT_MASK = 'rect_mask'
    ONE_CUT = 'one_cut'
    POLYGON_MASK = 'polygon_mask'


# (mode, phase) -> (標題, 步驟提示, 強調色)
MODE_HINT_CONFIG: dict[tuple[ToolMode, int], tuple[str, str, str]] = {
    (ToolMode.SELECT_BOX, 0): ("框選範圍", "點選第 1 角", "indigo"),
    (ToolMode.SELECT_BOX, 1): ("框選範圍", "點選第 2 角", "indigo"),
    (ToolMode.RECT_MASK, 0): ("方塊遮罩", "點選第 1 角", "amber"),
    (ToolMode.RECT_MASK, 1): ("方塊遮罩", "點選第 2 角", "amber"),
    (ToolMode.RECT_MASK, 2): ("方塊遮罩", "拖曳邊線微調", "amber"),
    (ToolMode.ONE_CUT, 0): ("一刀切", "點選起點", "amber"),
    (ToolMode.ONE_CUT, 1): ("一刀切", "點選切線方向", "amber"),
    (ToolMode.ONE_CUT, 2): ("一刀切", "點選去除留白側", "amber"),
    (ToolMode.POLYGON_MASK, 0): ("多邊形裁切", "點選頂點（>=3 點後點起點或 Enter 閉合）", "amber"),
    (ToolMode.POLYGON_MASK, 1): ("多邊形裁切", "拖曳頂點微調，移至框內／外並點擊套用", "amber"),
}


def normalize_points(p1: QPoint, p2: QPoint) -> tuple[QPoint, QPoint]:
    """將任意兩角點正規化為 (topleft, bottomright)。"""
    return (
        QPoint(min(p1.x(), p2.x()), min(p1.y(), p2.y())),
        QPoint(max(p1.x(), p2.x()), max(p1.y(), p2.y())),
    )


@dataclass
class EditorState:
    """集中管理畫布工具模式、選取框、遮罩草稿與已套用遮罩的單一狀態來源。"""

    mode: ToolMode = ToolMode.NORMAL
    phase: int = 0
    hovering_yellow_edge: bool = False

    # 已套用的遮罩清單（每筆遮罩獨立記錄建立當下的 transparent 與 color）
    applied_masks: list[dict] = field(default_factory=list)

    # 當前新建遮罩使用的底色設定（變更設定不影響已套用的遮罩）
    mask_color: QColor = field(default_factory=lambda: QColor(DEFAULT_MASK_COLOR))
    mask_transparent: bool = DEFAULT_MASK_TRANSPARENT

    # 一般裁切選取框（黃框）
    crop_topleft: Optional[QPoint] = None
    crop_bottomright: Optional[QPoint] = None
    saved_crop_before_reselect: Optional[tuple[QPoint, QPoint]] = None

    # 方塊遮罩草稿框
    rect_mask_topleft: Optional[QPoint] = None
    rect_mask_bottomright: Optional[QPoint] = None

    # 一刀切草稿點位
    one_cut_p1: Optional[QPoint] = None
    one_cut_p2: Optional[QPoint] = None
    one_cut_mouse_pos: Optional[QPoint] = None

    # 多邊形遮罩草稿點位與方向（False = 切框內, True = 切框外）
    polygon_points: list[QPoint] = field(default_factory=list)
    polygon_invert: bool = False

    @property
    def is_normal(self) -> bool:
        return self.mode == ToolMode.NORMAL

    @property
    def has_crop_selection(self) -> bool:
        return self.crop_topleft is not None and self.crop_bottomright is not None

    @property
    def has_rect_mask_draft(self) -> bool:
        return self.rect_mask_topleft is not None and self.rect_mask_bottomright is not None

    @property
    def can_add_mask(self) -> bool:
        return len(self.applied_masks) < MAX_MASKS

    @property
    def is_rect_mask_adjusting(self) -> bool:
        return (
            self.mode == ToolMode.RECT_MASK
            and self.phase == 2
            and self.has_rect_mask_draft
        )

    @property
    def has_valid_polygon_draft(self) -> bool:
        return len(self.polygon_points) >= 3

    @property
    def is_polygon_adjusting(self) -> bool:
        return (
            self.mode == ToolMode.POLYGON_MASK
            and self.phase == 1
            and self.has_valid_polygon_draft
        )

    def clear_crop_selection(self):
        self.crop_topleft = None
        self.crop_bottomright = None
        self.hovering_yellow_edge = False

    def clear_rect_mask_draft(self):
        self.rect_mask_topleft = None
        self.rect_mask_bottomright = None

    def clear_one_cut_draft(self):
        self.one_cut_p1 = None
        self.one_cut_p2 = None
        self.one_cut_mouse_pos = None

    def clear_polygon_draft(self):
        self.polygon_points.clear()
        self.polygon_invert = False

    def enter_select_box(self):
        if self.has_crop_selection:
            self.saved_crop_before_reselect = (
                QPoint(self.crop_topleft),
                QPoint(self.crop_bottomright),
            )
        else:
            self.saved_crop_before_reselect = None

        self.crop_topleft = None
        self.crop_bottomright = None
        self.mode = ToolMode.SELECT_BOX
        self.phase = 0
        self.hovering_yellow_edge = False

    def enter_rect_mask(self):
        self.clear_rect_mask_draft()
        self.mode = ToolMode.RECT_MASK
        self.phase = 0
        self.hovering_yellow_edge = False

    def enter_one_cut(self):
        self.clear_one_cut_draft()
        self.mode = ToolMode.ONE_CUT
        self.phase = 0
        self.hovering_yellow_edge = False

    def enter_polygon_mask(self):
        self.clear_polygon_draft()
        self.mode = ToolMode.POLYGON_MASK
        self.phase = 0
        self.hovering_yellow_edge = False

    def exit_to_normal(self):
        self.mode = ToolMode.NORMAL
        self.phase = 0
        self.clear_one_cut_draft()
        self.clear_rect_mask_draft()
        self.clear_polygon_draft()
        self.hovering_yellow_edge = False

    def restore_saved_crop(self):
        if self.saved_crop_before_reselect is not None:
            self.crop_topleft, self.crop_bottomright = self.saved_crop_before_reselect
            self.saved_crop_before_reselect = None

    def normalize_crop_box(self):
        if self.has_crop_selection:
            self.crop_topleft, self.crop_bottomright = normalize_points(
                self.crop_topleft, self.crop_bottomright
            )

    def normalize_rect_mask_box(self):
        if self.has_rect_mask_draft:
            self.rect_mask_topleft, self.rect_mask_bottomright = normalize_points(
                self.rect_mask_topleft, self.rect_mask_bottomright
            )

    def set_mask_style(self, color: QColor | str, transparent: bool):
        c = QColor(color) if isinstance(color, str) else QColor(color)
        if not c.isValid():
            c = QColor(DEFAULT_MASK_COLOR)
        c.setAlpha(255)
        self.mask_color = c
        self.mask_transparent = bool(transparent)

    def _current_mask_style_dict(self) -> dict:
        return {
            'transparent': self.mask_transparent,
            'color': self.mask_color.name(QColor.NameFormat.HexRgb),
        }

    def apply_rect_mask(self) -> bool:
        if self.mode != ToolMode.RECT_MASK or not self.has_rect_mask_draft:
            return False
        left, top, w, h = normalize_crop_rect(self.rect_mask_topleft, self.rect_mask_bottomright)
        if w > 0 and h > 0:
            mask_entry = {'rect': (left, top, w, h)}
            mask_entry.update(self._current_mask_style_dict())
            self.applied_masks.append(mask_entry)
            return True
        return False

    def apply_one_cut_mask(self) -> bool:
        if not (self.one_cut_p1 and self.one_cut_p2 and self.one_cut_mouse_pos):
            return False
        A, B, C = get_line_abc(self.one_cut_p1, self.one_cut_p2)
        xm, ym = self.one_cut_mouse_pos.x(), self.one_cut_mouse_pos.y()
        S = 1.0 if (A * xm + B * ym + C) >= 0 else -1.0
        mask_entry = {'line': (A, B, C), 'side': S}
        mask_entry.update(self._current_mask_style_dict())
        self.applied_masks.append(mask_entry)
        return True

    def apply_polygon_mask(self) -> bool:
        if self.mode != ToolMode.POLYGON_MASK or len(self.polygon_points) < 3:
            return False
        pts = tuple((p.x(), p.y()) for p in self.polygon_points)
        # 鞋帶公式確認多邊形面積 > 0
        area2 = 0
        n = len(pts)
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            area2 += x1 * y2 - x2 * y1
        if area2 == 0:
            return False
        mask_entry = {
            'polygon': pts,
            'invert': bool(self.polygon_invert),
        }
        mask_entry.update(self._current_mask_style_dict())
        self.applied_masks.append(mask_entry)
        return True

    def undo_last_mask(self) -> bool:
        if self.is_normal and self.applied_masks:
            self.applied_masks.pop()
            return True
        return False

    def clear_all_masks(self):
        self.applied_masks.clear()
