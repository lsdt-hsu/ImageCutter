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
from src.cutters.base import Cutter, MaskItem
from src.cutters.helpers import normalize_points


class ToolMode(Enum):
    """主畫布工具模式列舉。"""
    NORMAL = 'normal'
    SELECT_BOX = 'select_box'
    CUTTER = 'cutter'


# (mode, phase) -> (標題, 步驟提示, 強調色)
MODE_HINT_CONFIG: dict[tuple[ToolMode, int], tuple[str, str, str]] = {
    (ToolMode.SELECT_BOX, 0): ("框選範圍", "點選第 1 角", "indigo"),
    (ToolMode.SELECT_BOX, 1): ("框選範圍", "點選第 2 角", "indigo"),
}


@dataclass
class EditorState:
    """集中管理畫布工具模式、選取框、活躍裁切器與已套用影像遮罩的單一狀態來源。"""

    mode: ToolMode = ToolMode.NORMAL
    phase: int = 0
    hovering_yellow_edge: bool = False

    # 當前操作中的裁切器 Instance
    active_cutter: Optional[Cutter] = None

    # 已套用的影像遮罩清單（每筆遮罩獨立記錄建立當下的 transparent 與 color）
    applied_masks: list[MaskItem] = field(default_factory=list)

    # 當前新建遮罩使用的底色設定（變更設定不影響已套用的遮罩）
    mask_color: QColor = field(default_factory=lambda: QColor(DEFAULT_MASK_COLOR))
    mask_transparent: bool = DEFAULT_MASK_TRANSPARENT

    # 一般裁切選取框（黃框）
    crop_topleft: Optional[QPoint] = None
    crop_bottomright: Optional[QPoint] = None
    saved_crop_before_reselect: Optional[tuple[QPoint, QPoint]] = None

    @property
    def is_normal(self) -> bool:
        return self.mode == ToolMode.NORMAL

    @property
    def is_cutter_mode(self) -> bool:
        return self.mode == ToolMode.CUTTER and self.active_cutter is not None

    @property
    def has_crop_selection(self) -> bool:
        return self.crop_topleft is not None and self.crop_bottomright is not None

    @property
    def can_add_mask(self) -> bool:
        return len(self.applied_masks) < MAX_MASKS

    def clear_crop_selection(self):
        self.crop_topleft = None
        self.crop_bottomright = None
        self.hovering_yellow_edge = False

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
        self.active_cutter = None
        self.mode = ToolMode.SELECT_BOX
        self.phase = 0
        self.hovering_yellow_edge = False

    def enter_cutter(self, cutter: Cutter):
        self.active_cutter = cutter
        self.mode = ToolMode.CUTTER
        self.phase = 0
        self.hovering_yellow_edge = False

    def exit_to_normal(self):
        self.mode = ToolMode.NORMAL
        self.phase = 0
        self.active_cutter = None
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

    def set_mask_style(self, color: QColor | str, transparent: bool):
        c = QColor(color) if isinstance(color, str) else QColor(color)
        if not c.isValid():
            c = QColor(DEFAULT_MASK_COLOR)
        c.setAlpha(255)
        self.mask_color = c
        self.mask_transparent = bool(transparent)

    def add_mask(self, mask: MaskItem) -> bool:
        """將遮罩套用目前底色設定並加入已套用清單，若已達上限回傳 False。"""
        if not self.can_add_mask:
            return False
        styled = mask.with_style(
            transparent=self.mask_transparent,
            color=self.mask_color.name(QColor.NameFormat.HexRgb),
        )
        self.applied_masks.append(styled)
        return True

    def undo_last_mask(self) -> bool:
        if self.is_normal and self.applied_masks:
            self.applied_masks.pop()
            return True
        return False

    def clear_all_masks(self):
        self.applied_masks.clear()
