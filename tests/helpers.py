from __future__ import annotations

import os
from collections.abc import Callable
from typing import Optional

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QColor, QCursor, QImage
from PyQt6.QtWidgets import QApplication, QWidget

from src.cutters.base import MaskItem


_QAPP_REF: Optional[QApplication] = None


def ensure_qapp() -> QApplication:
    """確保測試程序具有單一 offscreen QApplication Instance（保留模組級參考防止被 GC）。"""
    global _QAPP_REF
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _QAPP_REF = app
    return app


def create_solid_image(width: int, height: int, color: str = "#ff0000") -> QImage:
    """建立實色 ARGB32_Premultiplied 測試用 QImage。"""
    img = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(color))
    return img


class FakeCanvasContext:
    """實作 CanvasContext Protocol 供各裁切器進行無頭單元測試。"""

    def __init__(self, width: int = 200, height: int = 200, scale_factor: float = 1.0, margin: float = 8.0):
        self._width = width
        self._height = height
        self._scale = scale_factor
        self._margin = margin
        self._hover_img_pos: Optional[QPoint] = None
        self._sample_image: Optional[QImage] = None

        self.committed_masks: list[MaskItem] = []
        self.commit_result: bool = True
        self.cancelled_count: int = 0
        self.repaint_count: int = 0
        self.hint_sync_count: int = 0
        self.restore_cursor_count: int = 0
        self.last_cursor: Optional[QCursor | Qt.CursorShape] = None

        self.floating_visible: bool = False
        self.floating_text: Optional[str] = None
        self.floating_anchors: Optional[tuple[QPoint, QPoint]] = None
        self.floating_callback: Optional[Callable[[], None]] = None

        self.floating_panel_visible: bool = False
        self.floating_panel_widget: Optional[QWidget] = None
        self.floating_panel_anchor: Optional[QPoint] = None
        self.floating_panel_title: str = ""

        self.min_zoom_scale_override: Optional[float] = None
        self.min_zoom_override_history: list[Optional[float]] = []
        self._visible_image_rect: QRect = QRect(0, 0, width, height)
        self.centered_points: list[QPoint] = []
        self.transient_messages: list[tuple[str, int]] = []
        self.transient_message_visible: bool = False
        self.last_transient_message: Optional[str] = None

    @property
    def parent_widget(self) -> Optional[QWidget]:
        return None

    def image_size(self) -> tuple[int, int]:
        return self._width, self._height

    def scale(self) -> float:
        return self._scale

    def widget_to_image(self, pos: QPointF) -> QPoint:
        x = int(round((pos.x() - self._margin) / self._scale))
        y = int(round((pos.y() - self._margin) / self._scale))
        x = max(0, min(x, self._width - 1))
        y = max(0, min(y, self._height - 1))
        return QPoint(x, y)

    def image_to_widget(self, pt: QPoint) -> QPointF:
        return QPointF(self._margin + pt.x() * self._scale, self._margin + pt.y() * self._scale)

    def hover_image_pos(self) -> Optional[QPoint]:
        return self._hover_img_pos

    def set_hover_image_pos(self, pt: Optional[QPoint]) -> None:
        self._hover_img_pos = pt

    def request_repaint(self) -> None:
        self.repaint_count += 1

    def set_cursor(self, cursor: QCursor | Qt.CursorShape) -> None:
        self.last_cursor = cursor

    def restore_cursor(self) -> None:
        self.restore_cursor_count += 1
        self.last_cursor = None

    def sync_hint(self) -> None:
        self.hint_sync_count += 1

    def commit_mask(self, mask: MaskItem) -> bool:
        if not self.commit_result:
            return False
        self.committed_masks.append(mask)
        return True

    def cancel_cutter(self) -> None:
        self.cancelled_count += 1

    def show_floating_action(
        self,
        text: str,
        anchor_p1: QPoint,
        anchor_p2: QPoint,
        on_click: Callable[[], None],
    ) -> None:
        self.floating_visible = True
        self.floating_text = text
        self.floating_anchors = (QPoint(anchor_p1), QPoint(anchor_p2))
        self.floating_callback = on_click

    def hide_floating_action(self) -> None:
        self.floating_visible = False
        self.floating_text = None
        self.floating_anchors = None
        self.floating_callback = None

    def set_sample_image(self, image: Optional[QImage]) -> None:
        self._sample_image = image

    def sample_composited_image(self) -> Optional[QImage]:
        return self._sample_image

    def sample_composited_region(self, rect: QRect) -> Optional[QImage]:
        if self._sample_image is None or self._sample_image.isNull():
            return None
        bounds = QRect(0, 0, self._sample_image.width(), self._sample_image.height())
        clipped = rect.intersected(bounds)
        if clipped.isEmpty():
            return None
        return self._sample_image.copy(clipped)

    def show_floating_panel(
        self,
        widget: QWidget,
        anchor_img_pt: QPoint,
        *,
        title: str = "",
        preserve_user_pos: bool = True,
    ) -> None:
        self.floating_panel_visible = True
        self.floating_panel_widget = widget
        self.floating_panel_anchor = QPoint(anchor_img_pt)
        self.floating_panel_title = title

    def hide_floating_panel(self) -> None:
        self.floating_panel_visible = False
        self.floating_panel_widget = None
        self.floating_panel_anchor = None
        self.floating_panel_title = ""

    def set_min_zoom_scale_override(self, min_scale: Optional[float]) -> None:
        self.min_zoom_scale_override = min_scale
        self.min_zoom_override_history.append(min_scale)

    def set_visible_image_rect(self, rect: QRect) -> None:
        self._visible_image_rect = QRect(rect)

    def visible_image_rect(self) -> QRect:
        return QRect(self._visible_image_rect)

    def center_viewport_on_image_point(self, img_pt: QPoint) -> None:
        self.centered_points.append(QPoint(img_pt))
        vw = max(1, min(self._visible_image_rect.width(), self._width))
        vh = max(1, min(self._visible_image_rect.height(), self._height))
        x0 = max(0, min(img_pt.x() - vw // 2, self._width - vw))
        y0 = max(0, min(img_pt.y() - vh // 2, self._height - vh))
        self._visible_image_rect = QRect(x0, y0, vw, vh)

    def show_transient_message(self, text: str, duration_ms: int = 3200) -> None:
        self.transient_message_visible = True
        self.last_transient_message = text
        self.transient_messages.append((text, duration_ms))

    def hide_transient_message(self) -> None:
        self.transient_message_visible = False


def install_settings_write_guard() -> None:
    """防止測試在未 patch 或未導向暫存檔時寫入專案根目錄的真實 settings.json。"""
    import src.settings_manager as settings_manager_mod
    from src.constants import PROJECT_ROOT

    cls = settings_manager_mod.SettingsManager
    if getattr(cls, "_test_write_guard_installed", False):
        return

    real_save = cls.save_settings
    protected_path = os.path.normcase(
        os.path.realpath(os.path.join(PROJECT_ROOT, "settings.json"))
    )

    def _guarded_save_settings(settings):
        target_path = os.path.normcase(
            os.path.realpath(os.path.abspath(settings_manager_mod.SETTINGS_FILE))
        )
        if target_path == protected_path:
            raise AssertionError(
                "Tests must not write to the real project settings.json. "
                "Patch SettingsManager.save_settings for the full test lifecycle "
                "or redirect src.settings_manager.SETTINGS_FILE to a temp path."
            )
        return real_save(settings)

    cls.save_settings = staticmethod(_guarded_save_settings)
    cls._test_write_guard_installed = True


install_settings_write_guard()
