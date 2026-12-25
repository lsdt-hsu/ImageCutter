from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Hashable
from dataclasses import dataclass, field, replace
from typing import Optional, Protocol, TYPE_CHECKING

from PyQt6.QtCore import QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QColor, QCursor, QImage, QPainter

from src.constants import (
    CUTTER_CONTROL_CURSOR,
    DEFAULT_MASK_BLEND_MODE,
    DEFAULT_MASK_COLOR,
)
from src.mask_color import normalize_blend_mode, qcolor_from_argb_hex
from src.i18n import t

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QWidget


@dataclass(frozen=True)
class MaskItem(ABC):
    """已套用或預覽中的影像遮罩抽象資料與繪製介面（不依賴任何 Widget）。"""

    transparent: bool = field(default=False, kw_only=True)
    color: str = field(default=DEFAULT_MASK_COLOR, kw_only=True)
    blend_mode: str = field(default=DEFAULT_MASK_BLEND_MODE, kw_only=True)

    def with_style(
        self,
        *,
        transparent: Optional[bool] = None,
        color: str,
        blend_mode: Optional[str] = None,
    ) -> "MaskItem":
        """回傳套用指定透明、顏色與半透明合成模式的新影像遮罩 Instance。"""
        is_trans = (
            (qcolor_from_argb_hex(color).alpha() == 0)
            if transparent is None
            else bool(transparent)
        )
        eff_blend = (
            self.blend_mode if blend_mode is None else normalize_blend_mode(blend_mode)
        )
        return replace(self, transparent=is_trans, color=str(color), blend_mode=eff_blend)

    @abstractmethod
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
        """在指定 QPainter 上繪製此影像遮罩。"""

    @abstractmethod
    def cache_key(self) -> Hashable:
        """回傳可供離屏快取辨識幾何與樣式變更的雜湊鍵。"""


class CanvasContext(Protocol):
    """主程式提供給裁切器的標準畫布互動能力介面。"""

    @property
    def parent_widget(self) -> Optional["QWidget"]:
        """供需要彈出對話框的裁切器作為父視窗。"""
        ...

    def image_size(self) -> tuple[int, int]:
        """取得原始影像尺寸 (width, height)。"""
        ...

    def scale(self) -> float:
        """取得目前畫布縮放比例。"""
        ...

    def widget_to_image(self, pos: QPointF) -> QPoint:
        """將 Widget 座標轉換為原始影像像素座標。"""
        ...

    def image_to_widget(self, pt: QPoint) -> QPointF:
        """將原始影像座標轉換為 Widget 座標。"""
        ...

    def hover_image_pos(self) -> Optional[QPoint]:
        """取得目前滑鼠懸停的原始影像座標（若無則回傳 None）。"""
        ...

    def request_repaint(self) -> None:
        """請求主畫布重繪。"""
        ...

    def set_cursor(self, cursor: QCursor | Qt.CursorShape) -> None:
        """設定畫布當前游標。"""
        ...

    def restore_cursor(self) -> None:
        """還原為當前模式與階段的預設游標。"""
        ...

    def sync_hint(self) -> None:
        """通知主視窗依當前裁切器階段更新操作提示。"""
        ...

    def commit_mask(self, mask: MaskItem) -> bool:
        """提交生成的影像遮罩至編輯狀態並結束當前裁切器。"""
        ...

    def cancel_cutter(self) -> None:
        """取消並退出當前裁切器。"""
        ...

    def show_floating_action(
        self,
        text: str,
        anchor_p1: QPoint,
        anchor_p2: QPoint,
        on_click: Callable[[], None],
    ) -> None:
        """在指定影像矩形區域附近顯示浮動操作按鈕。"""
        ...

    def hide_floating_action(self) -> None:
        """隱藏浮動操作按鈕。"""
        ...

    def sample_composited_image(self) -> Optional[QImage]:
        """取得目前原始解析度且已套用所有遮罩的合成影像（供像素分析型裁切器取樣）。"""
        ...

    def sample_composited_region(self, rect: QRect) -> Optional[QImage]:
        """取得指定原圖矩形範圍內已套用遮罩的合成影像（供精確 ROI 局部取樣使用）。"""
        ...

    def show_floating_panel(
        self,
        widget: "QWidget",
        anchor_img_pt: QPoint,
        *,
        title: str = "",
        preserve_user_pos: bool = True,
    ) -> None:
        """在指定影像座標旁顯示可拖曳的浮動參數面板。"""
        ...

    def hide_floating_panel(self) -> None:
        """隱藏浮動參數面板並重置手動拖曳狀態。"""
        ...

    def set_min_zoom_scale_override(self, min_scale: Optional[float]) -> None:
        """暫時覆寫畫布最小縮放倍率下限（傳入 None 表示解除覆寫）。"""
        ...

    def visible_image_rect(self) -> QRect:
        """取得目前視窗可視範圍對應的原圖像素矩形（半開區間 [x0, x1) × [y0, y1)）。"""
        ...

    def center_viewport_on_image_point(self, img_pt: QPoint) -> None:
        """依圖片－視窗邊緣規則將視窗盡可能置中於指定原圖像素座標。"""
        ...

    def show_transient_message(self, text: str, duration_ms: int = 3200) -> None:
        """於畫布頂部顯示滑鼠穿透的短暫／狀態浮動提示訊息（duration_ms <= 0 表示持續顯示）。"""
        ...

    def hide_transient_message(self) -> None:
        """立即隱藏畫布頂部的浮動提示訊息。"""
        ...


class Cutter(ABC):
    """裁切器操作流程抽象介面（由各裁切器模組各自實作階段狀態、預覽與輔助線繪製）。"""

    cutter_id: str = ""
    display_name_key: str = ""
    accent: str = "amber"
    menu_accent_hex: str = "#d97706"

    @property
    def display_name(self) -> str:
        return t(self.display_name_key) if self.display_name_key else ""

    def retranslate_ui(self) -> None:
        """語系切換時更新裁切器內部浮動控制元件文字。"""

    @abstractmethod
    def draw_menu_icon(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        color: QColor,
    ) -> None:
        """繪製環形選單扇區中的向量圖示。"""

    @abstractmethod
    def reset(self) -> None:
        """重設裁切器內部草稿與階段狀態。"""

    @abstractmethod
    def get_hint(self) -> tuple[str, str, str]:
        """回傳 (標題, 當前步驟提示, 強調色)。"""

    def get_compact_hint(self) -> tuple[str, str, str]:
        """回傳精簡模式使用的 (短標題, 精簡步驟提示, 強調色)。"""
        return self.get_hint()

    @abstractmethod
    def build_mask(self, ctx: CanvasContext) -> Optional[MaskItem]:
        """根據裁切器生成遮罩。"""

    @abstractmethod
    def get_preview_mask(self, ctx: CanvasContext) -> tuple[Optional[MaskItem], int]:
        """根據裁切器生成遮罩（供畫布即時預覽使用，回傳 (MaskItem 或 None, alpha)）。"""

    @abstractmethod
    def paint_overlay(self, painter: QPainter, ctx: CanvasContext) -> None:
        """在畫布最上層繪製此裁切器專屬的輔助線、邊框、標記與控制點。"""

    def enter(self, ctx: CanvasContext) -> None:
        """進入此裁切器模式。"""
        self.reset()
        ctx.hide_floating_action()
        ctx.hide_floating_panel()

    def exit(self, ctx: CanvasContext) -> None:
        """離開此裁切器模式。"""
        self.reset()
        ctx.hide_floating_action()
        ctx.hide_floating_panel()

    def cleanup(self) -> None:
        """視窗關閉或釋放裁切器時停止內部計時器並釋放浮動控制元件與草稿資源。"""
        self.reset()
        for attr in ("_debounce_timer", "_viewport_debounce_timer"):
            timer = getattr(self, attr, None)
            if timer is not None:
                timer.stop()
                timer.deleteLater()
                setattr(self, attr, None)
        for attr in ("_option_widget", "_control_widget"):
            widget = getattr(self, attr, None)
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
                setattr(self, attr, None)

    def uses_hand_cursor(self) -> bool:
        """目前階段預設游標是否為手掌游標（False 表示十字準星）。"""
        return False

    def supports_control_mode_switch(self) -> bool:
        """此裁切器是否支援「指哪切哪」／「浮動控制列」操作模式切換。"""
        return False

    def can_toggle_control_mode(self) -> bool:
        """目前階段是否允許切換「指哪切哪」與「浮動控制列」模式。"""
        return False

    def get_control_mode(self) -> str:
        """取得此裁切器目前的操作模式（'cursor' 或 'panel'）。"""
        return CUTTER_CONTROL_CURSOR

    def set_control_mode(
        self,
        mode: str,
        ctx: Optional[CanvasContext] = None,
        *,
        notify: bool = True,
    ) -> None:
        """設定操作模式（支援雙模式的裁切器覆寫此方法）。"""

    def on_mouse_press(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        """
        處理左鍵按下事件。
        回傳 True 表示由裁切器攔截此次拖曳（不觸發畫布平移）；回傳 False 交由主畫布處理平移或原地點擊。
        """
        return False

    def on_mouse_move(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> bool:
        """處理滑鼠移動事件。回傳 True 表示已處理。"""
        return False

    def on_mouse_release(self, ctx: CanvasContext, local_pos: QPointF) -> bool:
        """處理拖曳攔截後的左鍵放開事件。回傳 True 表示已處理。"""
        return False

    def on_left_click(self, ctx: CanvasContext, local_pos: QPointF, img_pt: QPoint) -> None:
        """處理未觸發畫布平移的原地左鍵點擊事件。"""

    def on_back_or_cancel(self, ctx: CanvasContext) -> bool:
        """
        處理右鍵或 Esc「上一步／退出」。
        回傳 True 表示退回上一步並留在裁切器內；回傳 False 表示退出回 Normal 模式。
        """
        return False

    def on_key_press(self, ctx: CanvasContext, key: int) -> bool:
        """處理裁切器專屬鍵盤事件（例如 Enter 確認或閉合）。回傳 True 表示已處理。"""
        return False

    def on_key_release(self, ctx: CanvasContext, key: int) -> bool:
        """處理裁切器專屬鍵盤放開事件（例如放開 Shift 恢復模式）。回傳 True 表示已處理。"""
        return False

    def is_available(self) -> bool:
        """目前執行環境是否具備此裁切器所需的相依套件或能力。"""
        return True

    def unavailable_reason(self) -> str:
        """當 is_available() 為 False 時，回傳顯示於選單 Tooltip 或提示的說明文字。"""
        return ""

    def on_viewport_changed(self, ctx: CanvasContext) -> None:
        """畫布縮放、捲動或尺寸改變時的同步通知。"""
