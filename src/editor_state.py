from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QColor, QImage, QPainter

from src.constants import (
    MAX_MASKS,
    DEFAULT_MASK_COLOR,
    DEFAULT_MASK_TRANSPARENT,
)
from src.cutters.base import Cutter, MaskItem
from src.cutters.helpers import normalize_points
from src.i18n import t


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

COMPACT_MODE_HINT_CONFIG: dict[tuple[ToolMode, int], tuple[str, str, str]] = {
    (ToolMode.SELECT_BOX, 0): ("框選", "點第 1 角", "indigo"),
    (ToolMode.SELECT_BOX, 1): ("框選", "點第 2 角", "indigo"),
}


def get_mode_hint(mode: ToolMode, phase: int) -> Optional[tuple[str, str, str]]:
    """取得目前語系的工具模式標準提示 (標題, 步驟提示, 強調色)。"""
    if mode == ToolMode.SELECT_BOX:
        if phase == 0:
            return (t("hint.select_box.title"), t("hint.select_box.step0"), "indigo")
        if phase == 1:
            return (t("hint.select_box.title"), t("hint.select_box.step1"), "indigo")
    return MODE_HINT_CONFIG.get((mode, phase))


def get_compact_mode_hint(mode: ToolMode, phase: int) -> Optional[tuple[str, str, str]]:
    """取得目前語系的工具模式精簡提示 (短標題, 精簡步驟提示, 強調色)。"""
    if mode == ToolMode.SELECT_BOX:
        if phase == 0:
            return (t("hint.select_box.title_compact"), t("hint.select_box.step0_compact"), "indigo")
        if phase == 1:
            return (t("hint.select_box.title_compact"), t("hint.select_box.step1_compact"), "indigo")
    return COMPACT_MODE_HINT_CONFIG.get((mode, phase))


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

    # 已復原（可重做）的遮罩堆疊（LIFO，保留每筆遮罩原本的 transparent 與 color 快照）
    redo_stack: list[MaskItem] = field(default_factory=list)

    # 記憶體中保留的暫存圖片（原始解析度 QImage，作為遮罩合併與 Undo 的基準圖）
    temp_image: Optional[QImage] = None
    baked_mask_count: int = 0
    temp_image_version: int = 0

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
    def has_temp_image(self) -> bool:
        return self.temp_image is not None and not self.temp_image.isNull()

    @property
    def has_baked_masks(self) -> bool:
        return self.baked_mask_count > 0

    @property
    def has_any_masks(self) -> bool:
        return bool(self.applied_masks) or self.baked_mask_count > 0

    @property
    def can_undo(self) -> bool:
        return bool(self.applied_masks)

    @property
    def can_redo(self) -> bool:
        return bool(self.redo_stack)

    @property
    def can_add_mask(self) -> bool:
        return self.has_temp_image or len(self.applied_masks) < MAX_MASKS

    def clear_crop_selection(self):
        self.crop_topleft = None
        self.crop_bottomright = None
        self.saved_crop_before_reselect = None
        self.hovering_yellow_edge = False

    def select_full_image(self, width: int, height: int) -> bool:
        """將裁切選取框設為整張圖片範圍 (0, 0) ~ (width - 1, height - 1)。"""
        if width <= 0 or height <= 0:
            return False
        self.crop_topleft = QPoint(0, 0)
        self.crop_bottomright = QPoint(width - 1, height - 1)
        self.saved_crop_before_reselect = None
        self.hovering_yellow_edge = False
        return True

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

    def set_temp_image(self, image: Optional[QImage]) -> None:
        """設定或重置記憶體中的暫存圖片，並歸零已合併遮罩計數。"""
        if self.temp_image is not None:
            _old = self.temp_image
            self.temp_image = None
            del _old

        if image is not None and not image.isNull():
            self.temp_image = QImage(image)

        self.baked_mask_count = 0
        self.redo_stack.clear()
        self.temp_image_version += 1

    def _bake_mask_to_temp_image(self, mask: MaskItem) -> None:
        """將單一遮罩合併繪製至記憶體暫存圖片中。"""
        if self.temp_image is None or self.temp_image.isNull():
            return

        if self.temp_image.format() != QImage.Format.Format_ARGB32_Premultiplied:
            self.temp_image = self.temp_image.convertToFormat(
                QImage.Format.Format_ARGB32_Premultiplied
            )

        painter = QPainter(self.temp_image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        mask.draw(painter, alpha=255, scale=1.0, margin_offset=0.0)
        painter.end()

        self.baked_mask_count += 1
        self.temp_image_version += 1

    def add_mask(self, mask: MaskItem) -> bool:
        """將遮罩套用目前底色設定並加入已套用清單；達上限時將最舊遮罩合併至暫存圖片。"""
        styled = mask.with_style(
            transparent=self.mask_transparent,
            color=self.mask_color.name(QColor.NameFormat.HexRgb),
        )
        if len(self.applied_masks) >= MAX_MASKS:
            if not self.has_temp_image:
                return False
            oldest = self.applied_masks.pop(0)
            self._bake_mask_to_temp_image(oldest)

        self.applied_masks.append(styled)
        self.redo_stack.clear()
        return True

    def undo_last_mask(self) -> bool:
        if self.is_normal and self.applied_masks:
            self.redo_stack.append(self.applied_masks.pop())
            return True
        return False

    def redo_last_mask(self) -> bool:
        if not (self.is_normal and self.redo_stack):
            return False
        if len(self.applied_masks) >= MAX_MASKS:
            if not self.has_temp_image:
                return False
            oldest = self.applied_masks.pop(0)
            self._bake_mask_to_temp_image(oldest)
        self.applied_masks.append(self.redo_stack.pop())
        return True

    def clear_all_masks(self):
        self.applied_masks.clear()
        self.redo_stack.clear()
