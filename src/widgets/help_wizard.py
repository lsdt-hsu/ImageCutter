from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.i18n import t
from src.widgets.help_illustrations import (
    CuttersBasicIllustrationWidget,
    CuttersFreeformIllustrationWidget,
    CuttersSmartIllustrationWidget,
    FoldersIllustrationWidget,
    HelpIllustrationWidget,
    MagneticLassoBasicIllustrationWidget,
    MagneticLassoLimitsIllustrationWidget,
    MagneticLassoPrecisionIllustrationWidget,
    MaskColorAdvancedIllustrationWidget,
    MaskColorPaletteIllustrationWidget,
    PanDragIllustrationWidget,
    PanOriginIllustrationWidget,
    RadialMenuIllustrationWidget,
    SelectBoxIllustrationWidget,
    UndoRedoIllustrationWidget,
    ZoomIllustrationWidget,
)


@dataclass(frozen=True)
class HelpPageSpec:
    """定義使用說明精靈單一分頁的結構描述。"""

    page_id: str
    title_key: str
    illustration_factory: Callable[[], HelpIllustrationWidget]
    badge_keys: tuple[str, ...] = ()


def create_default_help_pages() -> list[HelpPageSpec]:
    """建立預設使用說明分頁清單（依序介紹資料夾、縮放、平移、遮罩色、環狀選單、框選、Undo/Redo 與各裁切器總覽）。"""
    return [
        HelpPageSpec(
            page_id="folders",
            title_key="help.page.folders.title",
            illustration_factory=FoldersIllustrationWidget,
            badge_keys=(
                "help.page.folders.badge_source",
                "help.page.folders.badge_export",
                "help.page.folders.badge_switch",
            ),
        ),
        HelpPageSpec(
            page_id="zoom",
            title_key="help.page.zoom.title",
            illustration_factory=ZoomIllustrationWidget,
            badge_keys=(
                "help.page.zoom.badge_wheel",
                "help.page.zoom.badge_cursor",
            ),
        ),
        HelpPageSpec(
            page_id="pan_drag",
            title_key="help.page.pan_drag.title",
            illustration_factory=PanDragIllustrationWidget,
            badge_keys=(
                "help.page.pan_drag.badge_ratio",
                "help.page.pan_drag.badge_all_modes",
            ),
        ),
        HelpPageSpec(
            page_id="pan_origin",
            title_key="help.page.pan_origin.title",
            illustration_factory=PanOriginIllustrationWidget,
            badge_keys=(
                "help.page.pan_origin.badge_toggle",
                "help.page.pan_origin.badge_speed",
                "help.page.pan_origin.badge_exit",
            ),
        ),
        HelpPageSpec(
            page_id="mask_color_palette",
            title_key="help.page.mask_color_palette.title",
            illustration_factory=MaskColorPaletteIllustrationWidget,
            badge_keys=(
                "help.page.mask_color_palette.badge_split",
                "help.page.mask_color_palette.badge_custom",
                "help.page.mask_color_palette.badge_similar",
            ),
        ),
        HelpPageSpec(
            page_id="mask_color_advanced",
            title_key="help.page.mask_color_advanced.title",
            illustration_factory=MaskColorAdvancedIllustrationWidget,
            badge_keys=(
                "help.page.mask_color_advanced.badge_pick_canvas",
                "help.page.mask_color_advanced.badge_pick_screen",
                "help.page.mask_color_advanced.badge_blend",
            ),
        ),
        HelpPageSpec(
            page_id="radial_menu",
            title_key="help.page.radial_menu.title",
            illustration_factory=RadialMenuIllustrationWidget,
            badge_keys=(
                "help.page.radial_menu.badge_open",
                "help.page.radial_menu.badge_inner",
                "help.page.radial_menu.badge_outer",
            ),
        ),
        HelpPageSpec(
            page_id="select_box",
            title_key="help.page.select_box.title",
            illustration_factory=SelectBoxIllustrationWidget,
            badge_keys=(
                "help.page.select_box.badge_create",
                "help.page.select_box.badge_adjust",
                "help.page.select_box.badge_remove",
            ),
        ),
        HelpPageSpec(
            page_id="undo_redo",
            title_key="help.page.undo_redo.title",
            illustration_factory=UndoRedoIllustrationWidget,
            badge_keys=(
                "help.page.undo_redo.badge_undo",
                "help.page.undo_redo.badge_redo",
                "help.page.undo_redo.badge_menu",
            ),
        ),
        HelpPageSpec(
            page_id="cutters_basic",
            title_key="help.page.cutters_basic.title",
            illustration_factory=CuttersBasicIllustrationWidget,
            badge_keys=(
                "help.page.cutters_basic.badge_adjust",
                "help.page.cutters_basic.badge_mode",
                "help.page.cutters_basic.badge_back",
            ),
        ),
        HelpPageSpec(
            page_id="cutters_freeform",
            title_key="help.page.cutters_freeform.title",
            illustration_factory=CuttersFreeformIllustrationWidget,
            badge_keys=(
                "help.page.cutters_freeform.badge_adjust",
                "help.page.cutters_freeform.badge_shift",
                "help.page.cutters_freeform.badge_mode",
            ),
        ),
        HelpPageSpec(
            page_id="cutters_smart",
            title_key="help.page.cutters_smart.title",
            illustration_factory=CuttersSmartIllustrationWidget,
            badge_keys=(
                "help.page.cutters_smart.badge_panel",
                "help.page.cutters_smart.badge_size",
                "help.page.cutters_smart.badge_apply",
            ),
        ),
        HelpPageSpec(
            page_id="magnetic_lasso_basic",
            title_key="help.page.magnetic_lasso_basic.title",
            illustration_factory=MagneticLassoBasicIllustrationWidget,
            badge_keys=(
                "help.page.magnetic_lasso_basic.badge_snap",
                "help.page.magnetic_lasso_basic.badge_shift",
                "help.page.magnetic_lasso_basic.badge_close",
            ),
        ),
        HelpPageSpec(
            page_id="magnetic_lasso_precision",
            title_key="help.page.magnetic_lasso_precision.title",
            illustration_factory=MagneticLassoPrecisionIllustrationWidget,
            badge_keys=(
                "help.page.magnetic_lasso_precision.badge_zoom",
                "help.page.magnetic_lasso_precision.badge_mix",
                "help.page.magnetic_lasso_precision.badge_small",
            ),
        ),
        HelpPageSpec(
            page_id="magnetic_lasso_limits",
            title_key="help.page.magnetic_lasso_limits.title",
            illustration_factory=MagneticLassoLimitsIllustrationWidget,
            badge_keys=(
                "help.page.magnetic_lasso_limits.badge_in_view",
                "help.page.magnetic_lasso_limits.badge_remedy",
                "help.page.magnetic_lasso_limits.badge_undo",
            ),
        ),
    ]


def _repolish_widget_tree(root: QWidget) -> None:
    """於動態屬性變更後重新套用 QSS 樣式。"""
    for widget in [root, *root.findChildren(QWidget)]:
        style = widget.style()
        if style is not None:
            style.unpolish(widget)
            style.polish(widget)
        widget.update()


class HelpWizardDialog(QDialog):
    """分頁式圖解「使用說明」Setup Wizard 對話框，支援螢幕尺寸自適應與 640×480 最低解析度。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        pages: Sequence[HelpPageSpec] | None = None,
        initial_page: int = 0,
    ):
        super().__init__(parent)
        self.setObjectName("HelpWizardDialog")
        self.setModal(True)
        self.setWindowTitle(t("help.dialog_title"))
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self._pages: list[HelpPageSpec] = list(pages) if pages is not None else create_default_help_pages()
        if not self._pages:
            raise ValueError("HelpWizardDialog requires at least one HelpPageSpec")

        self._density: str = "normal"
        self._illustrations: list[HelpIllustrationWidget] = []
        self._dot_buttons: list[QPushButton] = []

        self._setup_ui()
        self._fit_to_screen()
        self._sync_density()
        self.go_to_page(initial_page)

    @staticmethod
    def compute_target_size(avail_w: int, avail_h: int) -> tuple[int, int]:
        """依可用螢幕空間計算最合適的對話框尺寸（完整支援 640×480 至 4K）。"""
        if avail_w <= 720 or avail_h <= 520:
            pad_w = 24
            pad_h = 44
            max_w = max(320, avail_w - pad_w)
            max_h = max(240, avail_h - pad_h)
            w = min(max_w, 600)
            h = min(max_h, 400)
            return w, h

        pad_w = 48
        pad_h = 64
        max_w = max(540, avail_w - pad_w)
        max_h = max(360, avail_h - pad_h)

        w = min(900, max(640, int(avail_w * 0.56)))
        h = min(620, max(450, int(avail_h * 0.66)))
        w = min(w, max_w)
        h = min(h, max_h)

        # 避免極端寬螢幕或窄高螢幕導致長寬比失衡
        w = min(w, int(h * 1.65))
        h = min(h, int(w * 0.80))
        return w, h

    def _resolve_available_geometry(self) -> QRect | None:
        parent = self.parentWidget()
        screen = parent.screen() if parent is not None else None
        if screen is None:
            screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return None
        avail = screen.availableGeometry()
        if not avail.isValid() or avail.width() <= 0 or avail.height() <= 0:
            return None
        return avail

    def fit_to_available_rect(self, avail: QRect) -> None:
        """依指定的螢幕可用矩形調整視窗大小、最小尺寸限制並置中夾限。"""
        avail_w = max(320, avail.width())
        avail_h = max(240, avail.height())

        if avail_w <= 720 or avail_h <= 520:
            max_w = max(320, avail_w - 24)
            max_h = max(240, avail_h - 44)
        else:
            max_w = max(540, avail_w - 48)
            max_h = max(360, avail_h - 64)

        self.setMinimumSize(min(540, max_w), min(360, max_h))
        target_w, target_h = self.compute_target_size(avail_w, avail_h)
        self.resize(target_w, target_h)

        parent = self.parentWidget()
        if parent is not None and parent.isVisible():
            center = parent.frameGeometry().center()
        else:
            center = avail.center()

        x = center.x() - target_w // 2
        y = center.y() - target_h // 2
        x = max(avail.left(), min(x, avail.right() - target_w + 1))
        y = max(avail.top(), min(y, avail.bottom() - target_h + 1))
        self.move(x, y)
        self._sync_density()

    def _fit_to_screen(self) -> None:
        avail = self._resolve_available_geometry()
        if avail is not None:
            self.fit_to_available_rect(avail)
        else:
            self.setMinimumSize(540, 360)
            self.resize(740, 500)

    def _setup_ui(self) -> None:
        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(0)

        # --- 1. 頂部 Header ---
        self._header = QFrame(self)
        self._header.setObjectName("HelpWizardHeader")
        self._header_layout = QHBoxLayout(self._header)
        self._header_layout.setContentsMargins(18, 12, 18, 12)
        self._header_layout.setSpacing(10)

        self.lbl_title = QLabel("", self._header)
        self.lbl_title.setObjectName("HelpWizardTitle")
        self._header_layout.addWidget(self.lbl_title, 1)

        self.lbl_step = QLabel("", self._header)
        self.lbl_step.setObjectName("HelpWizardStepBadge")
        self.lbl_step.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._header_layout.addWidget(self.lbl_step, 0)

        self._root_layout.addWidget(self._header, 0)

        # --- 2. 中央分頁內容區 ---
        body = QWidget(self)
        self._body_layout = QVBoxLayout(body)
        self._body_layout.setContentsMargins(16, 12, 16, 10)
        self._body_layout.setSpacing(8)

        self.stack = QStackedWidget(body)
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        for spec in self._pages:
            page_widget = QWidget(self.stack)
            page_layout = QVBoxLayout(page_widget)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.setSpacing(8)

            canvas_card = QFrame(page_widget)
            canvas_card.setObjectName("HelpWizardCanvasCard")
            card_layout = QVBoxLayout(canvas_card)
            card_layout.setContentsMargins(8, 8, 8, 8)
            card_layout.setSpacing(0)

            illustration = spec.illustration_factory()
            illustration.setParent(canvas_card)
            card_layout.addWidget(illustration, 1)
            self._illustrations.append(illustration)

            page_layout.addWidget(canvas_card, 1)

            if spec.badge_keys:
                legend_row = QHBoxLayout()
                legend_row.setContentsMargins(0, 0, 0, 0)
                legend_row.setSpacing(8)
                legend_row.addStretch()
                for key in spec.badge_keys:
                    badge = QLabel(t(key), page_widget)
                    badge.setObjectName("HelpWizardLegendBadge")
                    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    legend_row.addWidget(badge, 0)
                legend_row.addStretch()
                page_layout.addLayout(legend_row, 0)

            self.stack.addWidget(page_widget)

        self._body_layout.addWidget(self.stack, 1)
        self._root_layout.addWidget(body, 1)

        # --- 3. 底部 Wizard Footer ---
        self._footer = QFrame(self)
        self._footer.setObjectName("HelpWizardFooter")
        self._footer_layout = QHBoxLayout(self._footer)
        self._footer_layout.setContentsMargins(18, 10, 18, 10)
        self._footer_layout.setSpacing(12)

        self.btn_prev = QPushButton(t("help.btn_prev"), self._footer)
        self.btn_prev.setObjectName("HelpWizardNavButton")
        self.btn_prev.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_prev.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_prev.clicked.connect(self.go_prev)
        self._footer_layout.addWidget(self.btn_prev, 0)

        self._footer_layout.addStretch()

        dots_layout = QHBoxLayout()
        dots_layout.setContentsMargins(0, 0, 0, 0)
        dots_layout.setSpacing(6)
        for idx, spec in enumerate(self._pages):
            dot = QPushButton("", self._footer)
            dot.setObjectName("HelpWizardDotButton")
            dot.setCursor(Qt.CursorShape.PointingHandCursor)
            dot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            dot.setToolTip(t(spec.title_key))
            dot.clicked.connect(lambda _checked=False, page_idx=idx: self.go_to_page(page_idx))
            self._dot_buttons.append(dot)
            dots_layout.addWidget(dot)
        self._footer_layout.addLayout(dots_layout)

        self._footer_layout.addStretch()

        self.btn_next = QPushButton(t("help.btn_next"), self._footer)
        self.btn_next.setObjectName("HelpWizardPrimaryButton")
        self.btn_next.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_next.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_next.clicked.connect(self.go_next_or_finish)
        self._footer_layout.addWidget(self.btn_next, 0)

        self._root_layout.addWidget(self._footer, 0)

    @property
    def density(self) -> str:
        return self._density

    @property
    def current_index(self) -> int:
        return self.stack.currentIndex()

    @property
    def page_count(self) -> int:
        return len(self._pages)

    def current_illustration(self) -> HelpIllustrationWidget:
        return self._illustrations[self.current_index]

    def _sync_density(self) -> None:
        new_density = "compact" if (self.width() < 640 or self.height() < 440) else "normal"
        is_compact = (new_density == "compact")

        if is_compact:
            self._header_layout.setContentsMargins(14, 8, 14, 8)
            self._body_layout.setContentsMargins(10, 8, 10, 6)
            self._body_layout.setSpacing(6)
            self._footer_layout.setContentsMargins(14, 7, 14, 7)
        else:
            self._header_layout.setContentsMargins(18, 12, 18, 12)
            self._body_layout.setContentsMargins(16, 12, 16, 10)
            self._body_layout.setSpacing(8)
            self._footer_layout.setContentsMargins(18, 10, 18, 10)

        if self.property("density") != new_density:
            self._density = new_density
            self.setProperty("density", new_density)
            _repolish_widget_tree(self)
        else:
            self._density = new_density

        self._update_dot_sizes()

    def _update_dot_sizes(self) -> None:
        is_compact = (self._density == "compact")
        active_w, active_h = (18, 7) if is_compact else (22, 8)
        idle_sz = 7 if is_compact else 8
        cur = self.current_index
        for idx, dot in enumerate(self._dot_buttons):
            if idx == cur:
                dot.setFixedSize(active_w, active_h)
            else:
                dot.setFixedSize(idle_sz, idle_sz)

    def go_to_page(self, index: int) -> None:
        clamped = max(0, min(int(index), len(self._pages) - 1))
        self.stack.setCurrentIndex(clamped)

        spec = self._pages[clamped]
        self.lbl_title.setText(t(spec.title_key))
        self.lbl_step.setText(t("help.step_counter", current=clamped + 1, total=len(self._pages)))

        is_first = (clamped == 0)
        is_last = (clamped == len(self._pages) - 1)
        self.btn_prev.setEnabled(not is_first)
        self.btn_next.setText(t("help.btn_done") if is_last else t("help.btn_next"))

        done_prop = bool(is_last)
        if self.btn_next.property("done") != done_prop:
            self.btn_next.setProperty("done", done_prop)
            style = self.btn_next.style()
            if style is not None:
                style.unpolish(self.btn_next)
                style.polish(self.btn_next)

        for idx, dot in enumerate(self._dot_buttons):
            active = (idx == clamped)
            if dot.property("active") != active:
                dot.setProperty("active", active)
                style = dot.style()
                if style is not None:
                    style.unpolish(dot)
                    style.polish(dot)
        self._update_dot_sizes()

        # 僅於對話框可見時啟動當前分頁微動畫
        visible = self.isVisible()
        for idx, ill in enumerate(self._illustrations):
            ill.set_animation_active(visible and idx == clamped)

    def go_prev(self) -> None:
        if self.current_index > 0:
            self.go_to_page(self.current_index - 1)

    def go_next_or_finish(self) -> None:
        if self.current_index < len(self._pages) - 1:
            self.go_to_page(self.current_index + 1)
        else:
            self.accept()

    def _stop_all_animations(self) -> None:
        for ill in self._illustrations:
            ill.set_animation_active(False)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        cur = self.current_index
        for idx, ill in enumerate(self._illustrations):
            ill.set_animation_active(idx == cur)

    def hideEvent(self, event) -> None:
        self._stop_all_animations()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        self._stop_all_animations()
        super().closeEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_density()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_PageUp):
            self.go_prev()
            event.accept()
            return
        if key in (Qt.Key.Key_Right, Qt.Key.Key_PageDown):
            if self.current_index < len(self._pages) - 1:
                self.go_to_page(self.current_index + 1)
            event.accept()
            return
        if key == Qt.Key.Key_Home:
            self.go_to_page(0)
            event.accept()
            return
        if key == Qt.Key.Key_End:
            self.go_to_page(len(self._pages) - 1)
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.go_next_or_finish()
            event.accept()
            return
        if key == Qt.Key.Key_Escape:
            self._stop_all_animations()
            self.reject()
            event.accept()
            return
        super().keyPressEvent(event)
