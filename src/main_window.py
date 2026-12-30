import os
from typing import Optional
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QSplitter, QFrame, QMessageBox, QDialog
)
from PyQt6.QtGui import QColor, QImage, QPixmap, QKeySequence, QIcon, QShortcut, QImageReader, QCursor
from PyQt6.QtCore import Qt, QEvent, QSize, QPoint, QPointF, QRect, QTimer, QDateTime

from src.constants import (
    ASSETS_DIR,
    VALID_IMAGE_EXTS,
    MAX_MASKS,
    EXPORT_FORMAT_PNG,
    DEFAULT_MAGIC_WAND_TOLERANCE,
    DEFAULT_MAGIC_WAND_CONSIDER_ALPHA,
    CUTTER_CONTROL_CURSOR,
    CUTTER_CONTROL_PANEL,
    VALID_CUTTER_CONTROL_MODES,
    DEFAULT_CUTTER_CONTROL_MODE,
    DEFAULT_MASK_BLEND_MODE,
    DEFAULT_MASK_COLOR_ARGB,
    UI_MODE_STANDARD,
    UI_MODE_COMPACT,
    DEFAULT_UI_MODE,
    DEFAULT_SUPPRESS_LOW_RES_PROMPT,
    DEFAULT_SUPPRESS_OPTIONAL_DEP_PROMPT,
    DEFAULT_SUPPRESS_OPENCV_VERSION_PROMPT,
    DEFAULT_SUPPRESSED_VERSION_WARNINGS,
    LOW_RES_PROMPT_WIDTH_THRESHOLD,
    LOW_RES_PROMPT_HEIGHT_THRESHOLD,
    SUPPORTED_LANGUAGES,
    DEFAULT_LANGUAGE,
)
from src.i18n import (
    get_language,
    install_qt_translations,
    normalize_language,
    set_language,
    t,
)
from src.utils import natural_sort_key_fn
from src.settings_manager import SettingsManager
from src.exporter import (
    ExportError,
    _apply_masks_to_image,
    export_cropped_image,
    resolve_export_target,
)
from src.mask_color import (
    format_argb_display,
    format_supports_alpha,
    normalize_argb_hex,
    normalize_blend_mode,
    normalize_custom_colors,
    normalize_recent_colors,
    qcolor_from_argb_hex,
)
from src.editor_state import (
    EditorState,
    ToolMode,
    get_compact_mode_hint,
    get_mode_hint,
)
from src.cutters import create_default_cutter_registry
from src.cutters.base import Cutter, MaskItem
from src.cutters.helpers import normalize_points
from src.dialogs import (
    RemoveSelectionConfirmDialog,
    ClearAllCropsConfirmDialog,
    SettingsDialog,
    LowResolutionPromptDialog,
)
from src.widgets import (
    ImageDisplayLabel, ImageScrollArea, ExportSidebar, SourceSidebar,
    RadialMenuWidget, OperationHintWidget, SidebarToggleButton, HelpButton, HelpWizardDialog,
    MaskColorButton, MaskColorDialog,
)


class _MainWindowCanvasContext:
    """實作 CanvasContext Protocol，橋接裁切器與 MainWindow／畫布元件。"""

    def __init__(self, main_window: "MainWindow"):
        self._mw = main_window

    @property
    def parent_widget(self) -> Optional[QWidget]:
        return self._mw

    def image_size(self) -> tuple[int, int]:
        return self._mw.image_display.image_size()

    def scale(self) -> float:
        return self._mw.image_display.get_current_scale()

    def widget_to_image(self, pos: QPointF) -> QPoint:
        return self._mw.image_display._widget_to_image_point(pos)

    def image_to_widget(self, pt: QPoint) -> QPointF:
        return self._mw.image_display._image_to_widget_point(pt)

    def hover_image_pos(self) -> Optional[QPoint]:
        if self._mw.image_display.should_hide_hover_overlay():
            return None
        return self._mw.image_display._hover_img_pos

    def request_repaint(self) -> None:
        self._mw.image_display.update()

    def set_cursor(self, cursor: QCursor | Qt.CursorShape) -> None:
        self._mw.image_display.setCursor(cursor)

    def restore_cursor(self) -> None:
        self._mw.image_display.restore_default_cursor()

    def sync_hint(self) -> None:
        self._mw.update_operation_hint()

    def commit_mask(self, mask: MaskItem) -> bool:
        return self._mw.commit_mask(mask)

    def cancel_cutter(self) -> None:
        self._mw.exit_to_normal_mode()

    def show_floating_action(self, text: str, anchor_p1: QPoint, anchor_p2: QPoint, on_click) -> None:
        self._mw.image_scroll_area.show_floating_action(text, anchor_p1, anchor_p2, on_click)

    def hide_floating_action(self) -> None:
        self._mw.image_scroll_area.hide_floating_action()

    def sample_composited_image(self) -> Optional[QImage]:
        state = self._mw.state
        if state.has_temp_image:
            if not state.applied_masks:
                return QImage(state.temp_image)
            if state.temp_image.format() != QImage.Format.Format_ARGB32_Premultiplied:
                base = state.temp_image.convertToFormat(
                    QImage.Format.Format_ARGB32_Premultiplied
                )
            else:
                base = state.temp_image.copy()
        else:
            pm = self._mw.image_display.original_pixmap
            if pm is None or pm.isNull():
                return None
            base = pm.toImage()

        if state.applied_masks:
            base = _apply_masks_to_image(base, state.applied_masks)
        return base

    def sample_composited_region(self, rect: QRect) -> Optional[QImage]:
        state = self._mw.state
        if state.has_temp_image:
            src = state.temp_image
            bounds = QRect(0, 0, src.width(), src.height())
            clipped = rect.intersected(bounds)
            if clipped.isEmpty():
                return None
            sub = src.copy(clipped)
        else:
            pm = self._mw.image_display.original_pixmap
            if pm is None or pm.isNull():
                return None
            bounds = QRect(0, 0, pm.width(), pm.height())
            clipped = rect.intersected(bounds)
            if clipped.isEmpty():
                return None
            sub = pm.copy(clipped).toImage()

        if state.applied_masks:
            sub = _apply_masks_to_image(
                sub,
                state.applied_masks,
                offset=clipped.topLeft(),
            )
        return sub

    def show_floating_panel(
        self,
        widget: QWidget,
        anchor_img_pt: QPoint,
        *,
        title: str = "",
        preserve_user_pos: bool = True,
    ) -> None:
        self._mw.image_scroll_area.show_floating_panel(
            widget,
            anchor_img_pt,
            title=title,
            preserve_user_pos=preserve_user_pos,
        )

    def hide_floating_panel(self) -> None:
        self._mw.image_scroll_area.hide_floating_panel()

    def set_min_zoom_scale_override(self, min_scale: Optional[float]) -> None:
        self._mw.image_display.set_min_zoom_scale_override(min_scale)

    def visible_image_rect(self) -> QRect:
        return self._mw.image_scroll_area.visible_image_rect()

    def center_viewport_on_image_point(self, img_pt: QPoint) -> None:
        self._mw.image_scroll_area.center_viewport_on_image_point(img_pt)

    def show_transient_message(self, text: str, duration_ms: int = 3200) -> None:
        self._mw.image_scroll_area.show_transient_message(text, duration_ms=duration_ms)

    def hide_transient_message(self) -> None:
        self._mw.image_scroll_area.hide_transient_message()


# Main Window application
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        # Load settings
        self.settings = SettingsManager.load_settings()
        saved_lang = normalize_language(self.settings.get("language"))
        if saved_lang is not None:
            self.language = set_language(saved_lang)
        else:
            self.language = get_language()
        app_inst = QApplication.instance()
        if app_inst is not None:
            install_qt_translations(app_inst, self.language)

        self.setWindowTitle(t("app.title"))
        self.setMinimumSize(720, 480)
        self.resize(self.settings["width"], self.settings["height"])
        self.move(self.settings["x"], self.settings["y"])

        # Track last normal window sizes/position for restoring after maximize
        self.last_width = self.settings["width"]
        self.last_height = self.settings["height"]
        self.last_x = self.settings["x"]
        self.last_y = self.settings["y"]

        # Application state
        self.source_folder = self.settings["source_folder"]
        self.source_images = []
        self.current_source_index = -1
        self.export_folder = self.settings["export_folder"]
        self.selected_file_path = None     # Currently active displayed source image path

        # 輸出格式與新建遮罩底色設定（支援完整 #aarrggbb 與半透明合成模式，並相容舊版 7 碼設定遷移）
        self.export_format = self.settings["export_format"]
        self.mask_color = SettingsManager._normalize_mask_color(
            self.settings.get("mask_color", DEFAULT_MASK_COLOR_ARGB),
            legacy_transparent=bool(self.settings.get("mask_transparent", True)),
        )
        self.mask_transparent = (qcolor_from_argb_hex(self.mask_color).alpha() == 0)
        self.mask_blend_mode = normalize_blend_mode(
            self.settings.get("mask_blend_mode", DEFAULT_MASK_BLEND_MODE)
        )
        self.mask_custom_colors = normalize_custom_colors(
            self.settings.get("mask_custom_colors", [])
        )
        self.mask_recent_colors = normalize_recent_colors(
            self.settings.get("mask_recent_colors", [])
        )
        self._pending_mask_color_dialog: Optional[MaskColorDialog] = None
        self.magic_wand_tolerance = self.settings.get(
            "magic_wand_tolerance", DEFAULT_MAGIC_WAND_TOLERANCE
        )
        self.magic_wand_consider_alpha = self.settings.get(
            "magic_wand_consider_alpha", DEFAULT_MAGIC_WAND_CONSIDER_ALPHA
        )
        self.brush_size = SettingsManager._normalize_brush_size(self.settings.get("brush_size"))
        self.brush_shape = SettingsManager._normalize_brush_shape(self.settings.get("brush_shape"))
        self.magnetic_lasso_sensitivity = (
            SettingsManager._normalize_magnetic_lasso_sensitivity(
                self.settings.get("magnetic_lasso_sensitivity")
            )
        )
        raw_ctrl_mode = self.settings.get("cutter_control_mode", DEFAULT_CUTTER_CONTROL_MODE)
        self.cutter_control_mode = (
            raw_ctrl_mode if raw_ctrl_mode in VALID_CUTTER_CONTROL_MODES else DEFAULT_CUTTER_CONTROL_MODE
        )
        raw_ui_mode = self.settings.get("ui_mode", DEFAULT_UI_MODE)
        self.ui_mode = raw_ui_mode if raw_ui_mode in (UI_MODE_STANDARD, UI_MODE_COMPACT) else DEFAULT_UI_MODE
        self.suppress_low_res_prompt = bool(
            self.settings.get("suppress_low_res_prompt", DEFAULT_SUPPRESS_LOW_RES_PROMPT)
        )
        self.suppress_optional_dep_prompt = bool(
            self.settings.get(
                "suppress_optional_dep_prompt", DEFAULT_SUPPRESS_OPTIONAL_DEP_PROMPT
            )
        )
        self.suppress_opencv_version_prompt = bool(
            self.settings.get(
                "suppress_opencv_version_prompt", DEFAULT_SUPPRESS_OPENCV_VERSION_PROMPT
            )
        )
        raw_suppressed_ver = self.settings.get(
            "suppressed_version_warnings", DEFAULT_SUPPRESSED_VERSION_WARNINGS
        )
        self.suppressed_version_warnings = (
            dict(raw_suppressed_ver) if isinstance(raw_suppressed_ver, dict) else {}
        )
        self._has_checked_startup_resolution = False
        self._is_closed = False

        # GIF 提示狀態（僅於本次執行期間有效）
        self._has_shown_gif_open_notice = False
        self._has_shown_gif_save_notice_for_current = False

        # 記住左右側邊欄展開時的寬度，收合再展開時還原
        init_sizes = self.settings["splitter_sizes"]
        min_sidebar_w = self._sidebar_min_width()
        self._last_left_sidebar_width = max(min_sidebar_w, init_sizes[0]) if len(init_sizes) >= 1 else 220
        self._last_right_sidebar_width = max(min_sidebar_w, init_sizes[2]) if len(init_sizes) >= 3 else 220

        # 集中管理的畫布編輯狀態與裁切器註冊表
        self.cutter_registry = create_default_cutter_registry()
        magic_wand = self.cutter_registry.get("magic_wand")
        if magic_wand is not None and hasattr(magic_wand, "configure_settings"):
            magic_wand.configure_settings(
                tolerance=self.magic_wand_tolerance,
                consider_alpha=self.magic_wand_consider_alpha,
                on_settings_changed=self._on_magic_wand_settings_changed,
            )
        brush_cutter = self.cutter_registry.get("brush_cutter")
        if brush_cutter is not None and hasattr(brush_cutter, "configure_settings"):
            brush_cutter.configure_settings(
                brush_size=self.brush_size,
                brush_shape=self.brush_shape,
                on_settings_changed=self._on_brush_settings_changed,
            )
        magnetic_lasso = self.cutter_registry.get("magnetic_lasso")
        if magnetic_lasso is not None and hasattr(magnetic_lasso, "configure_settings"):
            magnetic_lasso.configure_settings(
                sensitivity=self.magnetic_lasso_sensitivity,
                on_settings_changed=self._on_magnetic_lasso_settings_changed,
            )
        for cutter in self.cutter_registry.all_cutters():
            if cutter.supports_control_mode_switch() and hasattr(cutter, "configure_control_mode"):
                cutter.configure_control_mode(
                    control_mode=self.cutter_control_mode,
                    on_control_mode_changed=self._on_cutter_control_mode_changed,
                )
        self.state = EditorState()
        self.last_esc_time = 0
        self._swallow_mouse_release_buttons: set[Qt.MouseButton] = set()

        self.setup_ui()
        self._sync_mask_style_to_state()
        self.apply_ui_mode(self.ui_mode, adjust_splitter=False)
        self.main_splitter.setSizes(self.settings["splitter_sizes"])
        self._clamp_window_geometry_to_screen()
        self.setup_shortcuts()
        if app_inst is not None:
            app_inst.installEventFilter(self)

        # Apply maximized status
        if self.settings["is_maximized"]:
            self.showMaximized()

        # 啟動時若已記憶且存在的來源／輸出資料夾，自動載入對應側邊欄
        if self.source_folder and os.path.exists(self.source_folder):
            QTimer.singleShot(
                0,
                self._load_startup_source_folder,
            )

        if self.export_folder and os.path.exists(self.export_folder):
            QTimer.singleShot(0, self._load_startup_export_folder)

    def _load_startup_source_folder(self) -> None:
        if self._is_closed or not self.source_folder or not os.path.exists(self.source_folder):
            return
        self.load_folder(self.source_folder, show_empty_warning=False)

    def _load_startup_export_folder(self) -> None:
        if self._is_closed or not self.export_folder or not os.path.exists(self.export_folder):
            return
        self.export_sidebar.load_folder(self.export_folder)

    def setup_ui(self):
        # Base container using a 3-pane horizontal splitter (Source | Canvas | Export)
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.setCentralWidget(self.main_splitter)

        # ------------------ LEFT SOURCE SIDEBAR AREA ------------------
        self.source_sidebar = SourceSidebar(source_folder=self.source_folder)
        self.source_sidebar.folder_selected.connect(self.load_folder)
        self.source_sidebar.image_selected.connect(self.on_source_image_selected)

        # ------------------ CENTER IMAGE AREA ------------------
        self._center_widget = QWidget()
        self._center_widget.setObjectName("centerArea")
        self._center_widget.setMinimumWidth(self._center_min_width())
        center_layout = QVBoxLayout(self._center_widget)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.setSpacing(0)

        # Center Toolbar
        center_toolbar = QFrame()
        center_toolbar.setObjectName("ToolbarFrame")
        self._center_toolbar_layout = QHBoxLayout(center_toolbar)
        self._center_toolbar_layout.setContentsMargins(10, 8, 10, 8)
        self._center_toolbar_layout.setSpacing(10)

        # 左側邊欄開關按鈕
        self.btn_toggle_source_sidebar = SidebarToggleButton(side="left")
        self.btn_toggle_source_sidebar.toggled.connect(self.toggle_source_sidebar)
        self._center_toolbar_layout.addWidget(self.btn_toggle_source_sidebar)

        # 動態操作提示區（滑鼠圖示＋模式狀態）
        self.op_hint = OperationHintWidget()
        self._center_toolbar_layout.addWidget(self.op_hint)

        self._center_toolbar_layout.addStretch()

        self.btn_cutter_control_mode = QPushButton("")
        self.btn_cutter_control_mode.setObjectName("btn_cutter_control_mode")
        self.btn_cutter_control_mode.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cutter_control_mode.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_cutter_control_mode.clicked.connect(self.toggle_cutter_control_mode)
        self.btn_cutter_control_mode.hide()
        self._center_toolbar_layout.addWidget(self.btn_cutter_control_mode)

        self.btn_crop_export = QPushButton(t("toolbar.export"))
        self.btn_crop_export.setObjectName("btn_crop_export")
        self.btn_crop_export.setCursor(Qt.CursorShape.PointingHandCursor)

        # 設定「導出」按鈕圖示
        icon_path = os.path.join(ASSETS_DIR, "export.png")
        self.btn_crop_export.setIcon(QIcon(icon_path))
        self.btn_crop_export.setIconSize(QSize(16, 16))

        self.btn_crop_export.clicked.connect(self.on_crop_export_clicked)
        self.btn_crop_export.hide()
        self._center_toolbar_layout.addWidget(self.btn_crop_export)

        # 獨立「遮罩色」入口按鈕（置於設定按鈕左側，保留 help 按鈕位於 settings 右側）
        self.btn_mask_color = MaskColorButton(self.mask_color)
        self.btn_mask_color.clicked.connect(self.open_mask_color_dialog)
        self._update_mask_color_button_tooltip()
        self._center_toolbar_layout.addWidget(self.btn_mask_color)

        # 設定按鈕（點擊開啟設定對話框）
        self.btn_settings = QPushButton(f"⚙ {t('toolbar.settings')}")
        self.btn_settings.setObjectName("btn_settings")
        self.btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_settings.clicked.connect(self.open_settings_dialog)
        self._update_settings_button_tooltip()
        self._center_toolbar_layout.addWidget(self.btn_settings)

        # 使用說明按鈕（點擊開啟 Setup Wizard）
        self.btn_help = HelpButton()
        self.btn_help.setToolTip(t("toolbar.help_tooltip"))
        self.btn_help.clicked.connect(self.open_help_dialog)
        self._center_toolbar_layout.addWidget(self.btn_help)

        # 右側邊欄開關按鈕
        self.btn_toggle_export_sidebar = SidebarToggleButton(side="right")
        self.btn_toggle_export_sidebar.toggled.connect(self.toggle_export_sidebar)
        self._center_toolbar_layout.addWidget(self.btn_toggle_export_sidebar)

        center_layout.addWidget(center_toolbar, 0)

        # Center Image Display Panel
        self.image_display = ImageDisplayLabel(editor_state=self.state)
        self.image_display.setObjectName("ImageDisplay")
        self.image_display.hovering_yellow_edge_changed.connect(self.set_hovering_yellow_edge)
        self.image_display.pixmap_changed.connect(self.update_crop_export_button_visibility)
        self.image_display.pan_mode_changed.connect(self._on_pan_mode_changed)
        self.image_display.tool_left_clicked.connect(self.handle_tool_left_click)
        self.image_display.back_or_cancel_requested.connect(self.handle_back_or_cancel)
        self.image_display.radial_menu_requested.connect(self.show_radial_menu)
        self.image_display.remove_selection_requested.connect(self.confirm_remove_selection)
        self.image_display.color_picked.connect(self._on_color_picked)

        # Custom scroll area for panning and zooming (also manages floating action button)
        self.image_scroll_area = ImageScrollArea(self.image_display)
        self.image_scroll_area.setObjectName("ImageScrollArea")

        self._canvas_context = _MainWindowCanvasContext(self)
        self.image_display.set_canvas_context(self._canvas_context)

        # 點擊式動態環形選單
        self.radial_menu = RadialMenuWidget(
            cutters=self.cutter_registry.all_cutters(),
            parent=self,
        )
        self.radial_menu.action_selected.connect(self.on_radial_action)

        # Wrapped in a container for nicer layout padding
        image_container = QWidget()
        image_container.setObjectName("ImageContainer")
        self._image_container_layout = QVBoxLayout(image_container)
        self._image_container_layout.setContentsMargins(24, 24, 24, 24)
        self._image_container_layout.addWidget(self.image_scroll_area)

        center_layout.addWidget(image_container, 1)

        # ------------------ RIGHT EXPORT SIDEBAR AREA ------------------
        self.export_sidebar = ExportSidebar(export_folder=self.export_folder)
        self.export_sidebar.folder_changed.connect(self.on_export_folder_changed)

        # Add left, center and right components to splitter
        self.main_splitter.addWidget(self.source_sidebar)
        self.main_splitter.addWidget(self._center_widget)
        self.main_splitter.addWidget(self.export_sidebar)
        self.main_splitter.setCollapsible(0, False)
        self.main_splitter.setCollapsible(1, False)
        self.main_splitter.setCollapsible(2, False)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)

        # 套用側邊欄最大寬度限制（視窗 1/4，且不小於 180）與初始尺寸
        self.update_sidebar_max_widths()
        self.main_splitter.setSizes(self.settings["splitter_sizes"])

        # 套用上次記憶的左右側邊欄開關狀態
        show_source = bool(self.settings.get("show_source_sidebar", True))
        show_export = bool(self.settings.get("show_export_sidebar", True))
        self.btn_toggle_source_sidebar.blockSignals(True)
        self.btn_toggle_source_sidebar.setChecked(show_source)
        self.btn_toggle_source_sidebar.blockSignals(False)
        self.source_sidebar.setVisible(show_source)

        self.btn_toggle_export_sidebar.blockSignals(True)
        self.btn_toggle_export_sidebar.setChecked(show_export)
        self.btn_toggle_export_sidebar.blockSignals(False)
        self.export_sidebar.setVisible(show_export)
        self._update_sidebar_toggle_tooltips()

    def _update_sidebar_toggle_tooltips(self):
        self.btn_toggle_source_sidebar.setToolTip(
            t("toolbar.hide_source_sidebar") if self.source_sidebar.isVisible() else t("toolbar.show_source_sidebar")
        )
        self.btn_toggle_export_sidebar.setToolTip(
            t("toolbar.hide_export_sidebar") if self.export_sidebar.isVisible() else t("toolbar.show_export_sidebar")
        )

    def _sidebar_min_width(self) -> int:
        return 124 if self.ui_mode == UI_MODE_COMPACT else 180

    def _center_min_width(self) -> int:
        return 300 if self.ui_mode == UI_MODE_COMPACT else 340

    def update_sidebar_max_widths(self):
        """動態更新左右側邊欄最大寬度為視窗寬度的 1/4（且不小於當前模式最小寬度）。"""
        min_w = self._sidebar_min_width()
        max_w = max(min_w, self.width() // 4)
        self.source_sidebar.setMaximumWidth(max_w)
        self.export_sidebar.setMaximumWidth(max_w)

    def toggle_source_sidebar(self, visible: bool):
        min_w = self._sidebar_min_width()
        if not visible:
            if self.source_sidebar.isVisible() and self.source_sidebar.width() >= min_w:
                self._last_left_sidebar_width = self.source_sidebar.width()
            self.source_sidebar.setVisible(False)
        else:
            self.update_sidebar_max_widths()
            self.source_sidebar.setVisible(True)
            max_w = max(min_w, self.width() // 4)
            target_w = min(max_w, max(min_w, self._last_left_sidebar_width))
            sizes = self.main_splitter.sizes()
            if len(sizes) == 3:
                right_w = sizes[2] if self.export_sidebar.isVisible() else 0
                center_w = max(self._center_min_width(), sum(sizes) - target_w - right_w)
                self.main_splitter.setSizes([target_w, center_w, right_w])
        self._update_sidebar_toggle_tooltips()

    def toggle_export_sidebar(self, visible: bool):
        min_w = self._sidebar_min_width()
        if not visible:
            if self.export_sidebar.isVisible() and self.export_sidebar.width() >= min_w:
                self._last_right_sidebar_width = self.export_sidebar.width()
            self.export_sidebar.setVisible(False)
        else:
            self.update_sidebar_max_widths()
            self.export_sidebar.setVisible(True)
            max_w = max(min_w, self.width() // 4)
            target_w = min(max_w, max(min_w, self._last_right_sidebar_width))
            sizes = self.main_splitter.sizes()
            if len(sizes) == 3:
                left_w = sizes[0] if self.source_sidebar.isVisible() else 0
                center_w = max(self._center_min_width(), sum(sizes) - left_w - target_w)
                self.main_splitter.setSizes([left_w, center_w, target_w])
        self._update_sidebar_toggle_tooltips()

    def setup_stylesheet(self):
        qss_path = os.path.join(ASSETS_DIR, "style.qss")
        qss_parts: list[str] = []
        if os.path.exists(qss_path):
            with open(qss_path, "r", encoding="utf-8") as f:
                qss_parts.append(f.read())
        if self.ui_mode == UI_MODE_COMPACT:
            compact_path = os.path.join(ASSETS_DIR, "style_compact.qss")
            if os.path.exists(compact_path):
                with open(compact_path, "r", encoding="utf-8") as f:
                    qss_parts.append(f.read())
        if qss_parts:
            self.setStyleSheet("\n".join(qss_parts))

    def apply_ui_mode(self, mode: str, *, adjust_splitter: bool = True) -> None:
        if mode not in (UI_MODE_STANDARD, UI_MODE_COMPACT):
            mode = DEFAULT_UI_MODE
        self.ui_mode = mode
        is_compact = (mode == UI_MODE_COMPACT)

        if is_compact:
            self.setMinimumSize(600, 360)
            self._image_container_layout.setContentsMargins(6, 6, 6, 6)
            self._center_toolbar_layout.setContentsMargins(4, 4, 4, 4)
            self._center_toolbar_layout.setSpacing(4)
            self.btn_crop_export.setText(t("toolbar.export_compact"))
            self.btn_crop_export.setIconSize(QSize(14, 14))
            self.btn_settings.setText("⚙")
        else:
            self.setMinimumSize(720, 480)
            self._image_container_layout.setContentsMargins(24, 24, 24, 24)
            self._center_toolbar_layout.setContentsMargins(10, 8, 10, 8)
            self._center_toolbar_layout.setSpacing(10)
            self.btn_crop_export.setText(t("toolbar.export"))
            self.btn_crop_export.setIconSize(QSize(16, 16))
            self.btn_settings.setText(f"⚙ {t('toolbar.settings')}")

        self._center_widget.setMinimumWidth(self._center_min_width())
        self.btn_toggle_source_sidebar.set_compact_mode(is_compact)
        self.btn_toggle_export_sidebar.set_compact_mode(is_compact)
        self.btn_mask_color.set_compact_mode(is_compact)
        self.btn_help.set_compact_mode(is_compact)
        self.op_hint.set_compact_mode(is_compact)
        self.source_sidebar.set_compact_mode(is_compact)
        self.export_sidebar.set_compact_mode(is_compact)
        self.radial_menu.set_compact_mode(is_compact)
        self.image_scroll_area.set_compact_mode(is_compact)

        self.setup_stylesheet()
        self.update_sidebar_max_widths()
        self.update_operation_hint()
        self.update_cutter_control_mode_button()
        self._update_mask_color_button_tooltip()
        self._update_settings_button_tooltip()

        if adjust_splitter:
            sizes = self.main_splitter.sizes()
            if len(sizes) == 3:
                total = sum(sizes)
                left_vis = self.source_sidebar.isVisible()
                right_vis = self.export_sidebar.isVisible()
                if is_compact:
                    cap = 132 if self.width() <= 960 else 156
                    left_w = max(124, min(sizes[0], cap)) if left_vis else 0
                    right_w = max(124, min(sizes[2], cap)) if right_vis else 0
                    self._last_left_sidebar_width = left_w if left_vis else min(self._last_left_sidebar_width, cap)
                    self._last_right_sidebar_width = right_w if right_vis else min(self._last_right_sidebar_width, cap)
                else:
                    left_w = max(180, sizes[0]) if left_vis else 0
                    right_w = max(180, sizes[2]) if right_vis else 0
                    self._last_left_sidebar_width = left_w if left_vis else max(180, self._last_left_sidebar_width)
                    self._last_right_sidebar_width = right_w if right_vis else max(180, self._last_right_sidebar_width)
                center_w = max(self._center_min_width(), total - left_w - right_w)
                self.main_splitter.setSizes([left_w, center_w, right_w])

        self.image_display.update_image()

    def apply_language(self, language: str) -> None:
        """即時切換應用程式語系與 Qt 內建翻譯並更新所有介面元件文字。"""
        resolved = set_language(language)
        self.language = resolved
        app_inst = QApplication.instance()
        if app_inst is not None:
            install_qt_translations(app_inst, resolved)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        """依目前語系重新設定主視窗與所有子元件文字。"""
        self.setWindowTitle(t("app.title"))
        is_compact = (self.ui_mode == UI_MODE_COMPACT)
        self.btn_crop_export.setText(
            t("toolbar.export_compact") if is_compact else t("toolbar.export")
        )
        self.btn_settings.setText("⚙" if is_compact else f"⚙ {t('toolbar.settings')}")
        self._update_mask_color_button_tooltip()
        self._update_settings_button_tooltip()
        self.btn_help.setToolTip(t("toolbar.help_tooltip"))
        self._update_sidebar_toggle_tooltips()
        self.source_sidebar.retranslate_ui()
        self.export_sidebar.retranslate_ui()
        self.image_display.retranslate_ui()
        self.image_scroll_area.retranslate_ui()
        self.radial_menu.retranslate_ui()
        for cutter in self.cutter_registry.all_cutters():
            cutter.retranslate_ui()
        if self.state.is_cutter_mode and self.state.active_cutter is not None:
            if self.image_scroll_area.floating_panel.isVisible():
                self.image_scroll_area.floating_panel.set_title(self.state.active_cutter.display_name)
                self.image_scroll_area.floating_panel.adjustSize()
                self.image_scroll_area.floating_panel.clamp_to_viewport()
        self.op_hint.retranslate_ui()
        self.update_operation_hint()
        self.update_cutter_control_mode_button()

    # --- 動態提示與模式 UI 同步 ---

    def set_hovering_yellow_edge(self, hovering: bool):
        self.state.hovering_yellow_edge = hovering
        if self.state.is_normal:
            self.update_operation_hint()

    def update_operation_hint(self):
        if self.image_display.is_pan_mode_active:
            self.op_hint.set_pan_mode_hint()
            self.update_cutter_control_mode_button()
            return

        if self.state.is_normal:
            if self.state.hovering_yellow_edge:
                self.op_hint.set_hover_yellow_edge_hint()
            else:
                self.op_hint.set_normal_hint()
            self.update_cutter_control_mode_button()
            return

        if self.state.is_cutter_mode and self.state.active_cutter is not None:
            title, step, accent = self.state.active_cutter.get_hint()
            c_title, c_step, _ = self.state.active_cutter.get_compact_hint()
            self.op_hint.set_mode_hint(
                title,
                step,
                t("hint.return"),
                accent=accent,
                compact_badge_text=c_title,
                compact_left_text=c_step,
                compact_right_text=t("hint.return_compact"),
            )
            self.update_cutter_control_mode_button()
            return

        hint = get_mode_hint(self.state.mode, self.state.phase)
        if hint:
            title, step, accent = hint
            c_hint = get_compact_mode_hint(self.state.mode, self.state.phase)
            c_title, c_step = (c_hint[0], c_hint[1]) if c_hint else (title, step)
            self.op_hint.set_mode_hint(
                title,
                step,
                t("hint.return"),
                accent=accent,
                compact_badge_text=c_title,
                compact_left_text=c_step,
                compact_right_text=t("hint.return_compact"),
            )
        self.update_cutter_control_mode_button()

    def update_cutter_control_mode_button(self) -> None:
        cutter = self.state.active_cutter
        visible = bool(
            self.state.is_cutter_mode
            and cutter is not None
            and cutter.can_toggle_control_mode()
        )
        if hasattr(self, "shortcut_tab"):
            self.shortcut_tab.setEnabled(visible and not self.image_display.is_pan_mode_active)

        if not visible:
            self.btn_cutter_control_mode.hide()
            return

        mode = cutter.get_control_mode()
        is_compact = (self.ui_mode == UI_MODE_COMPACT)
        if mode == CUTTER_CONTROL_PANEL:
            text = t("toolbar.control_panel_compact") if is_compact else t("toolbar.control_panel")
            tooltip = t("toolbar.control_panel_tooltip")
        else:
            text = t("toolbar.control_cursor_compact") if is_compact else t("toolbar.control_cursor")
            tooltip = t("toolbar.control_cursor_tooltip")

        self.btn_cutter_control_mode.setText(text)
        self.btn_cutter_control_mode.setToolTip(tooltip)
        if self.btn_cutter_control_mode.property("mode") != mode:
            self.btn_cutter_control_mode.setProperty("mode", mode)
            style = self.btn_cutter_control_mode.style()
            if style is not None:
                style.unpolish(self.btn_cutter_control_mode)
                style.polish(self.btn_cutter_control_mode)
        self.btn_cutter_control_mode.show()

    def set_cutter_control_mode(self, mode: str, *, persist: bool = True) -> None:
        if mode not in VALID_CUTTER_CONTROL_MODES:
            mode = DEFAULT_CUTTER_CONTROL_MODE
        self.cutter_control_mode = mode
        active = self.state.active_cutter if self.state.is_cutter_mode else None
        for cutter in self.cutter_registry.all_cutters():
            if cutter.supports_control_mode_switch():
                ctx = self._canvas_context if cutter is active else None
                cutter.set_control_mode(mode, ctx=ctx, notify=False)
        self.update_cutter_control_mode_button()
        self.update_operation_hint()
        if persist:
            self._persist_settings()

    def toggle_cutter_control_mode(self) -> None:
        cutter = self.state.active_cutter
        if not (
            self.state.is_cutter_mode
            and cutter is not None
            and cutter.can_toggle_control_mode()
        ):
            return
        next_mode = (
            CUTTER_CONTROL_PANEL
            if cutter.get_control_mode() == CUTTER_CONTROL_CURSOR
            else CUTTER_CONTROL_CURSOR
        )
        self.set_cutter_control_mode(next_mode, persist=True)

    def _on_cutter_control_mode_changed(self, mode: str) -> None:
        if mode not in VALID_CUTTER_CONTROL_MODES:
            mode = DEFAULT_CUTTER_CONTROL_MODE
        self.cutter_control_mode = mode
        active = self.state.active_cutter if self.state.is_cutter_mode else None
        for cutter in self.cutter_registry.all_cutters():
            if cutter is not active and cutter.supports_control_mode_switch():
                cutter.set_control_mode(mode, ctx=None, notify=False)
        self.update_cutter_control_mode_button()
        self._persist_settings()

    def set_widgets_enabled_for_tool_mode(self, enabled: bool):
        self.source_sidebar.set_interaction_enabled(enabled)
        self.export_sidebar.set_export_button_enabled(enabled)
        self.btn_crop_export.setEnabled(enabled)
        self.btn_mask_color.setEnabled(enabled)
        self.btn_settings.setEnabled(enabled)
        self.shortcut_left.setEnabled(enabled)
        self.shortcut_right.setEnabled(enabled)

    def _on_pan_mode_changed(self, active: bool) -> None:
        if active:
            self.set_widgets_enabled_for_tool_mode(False)
            self.shortcut_undo.setEnabled(False)
            self.shortcut_redo.setEnabled(False)
            self.shortcut_redo_alt.setEnabled(False)
            if hasattr(self, "shortcut_select_all"):
                self.shortcut_select_all.setEnabled(False)
            self.btn_cutter_control_mode.setEnabled(False)
            self.btn_help.setEnabled(False)
            if hasattr(self, "shortcut_help"):
                self.shortcut_help.setEnabled(False)
        else:
            self.set_widgets_enabled_for_tool_mode(self.state.is_normal)
            self.shortcut_undo.setEnabled(True)
            self.shortcut_redo.setEnabled(True)
            self.shortcut_redo_alt.setEnabled(True)
            if hasattr(self, "shortcut_select_all"):
                self.shortcut_select_all.setEnabled(True)
            self.btn_cutter_control_mode.setEnabled(True)
            self.btn_help.setEnabled(True)
            if hasattr(self, "shortcut_help"):
                self.shortcut_help.setEnabled(True)
        self.update_operation_hint()

    def _on_magic_wand_settings_changed(self, tolerance: int, consider_alpha: bool) -> None:
        self.magic_wand_tolerance = int(tolerance)
        self.magic_wand_consider_alpha = bool(consider_alpha)

    def _on_brush_settings_changed(self, brush_size: int, brush_shape: str) -> None:
        self.brush_size = int(brush_size)
        self.brush_shape = str(brush_shape)

    def _on_magnetic_lasso_settings_changed(self, sensitivity: int) -> None:
        self.magnetic_lasso_sensitivity = int(sensitivity)

    def _current_target_format_info(self) -> tuple[str, bool]:
        """依目前載入圖片與輸出格式選項計算實際儲存格式與是否支援透明。"""
        if self.selected_file_path:
            _, qt_fmt, _ = resolve_export_target(self.selected_file_path, self.export_format)
            return qt_fmt.upper(), format_supports_alpha(qt_fmt)
        if self.export_format == EXPORT_FORMAT_PNG:
            return "PNG", True
        return "PNG", True

    def _sync_mask_style_to_state(self) -> None:
        _qt_fmt, supports_alpha = self._current_target_format_info()
        self.mask_color = normalize_argb_hex(self.mask_color)
        self.mask_transparent = (qcolor_from_argb_hex(self.mask_color).alpha() == 0)
        self.state.set_mask_style(
            self.mask_color,
            self.mask_transparent,
            blend_mode=self.mask_blend_mode,
            format_supports_alpha=supports_alpha,
        )
        if hasattr(self, "btn_mask_color"):
            self.btn_mask_color.set_color(self.mask_color)
            self._update_mask_color_button_tooltip()

    def _update_mask_color_button_tooltip(self) -> None:
        if not hasattr(self, "btn_mask_color"):
            return
        self.btn_mask_color.setToolTip(
            t("toolbar.mask_color_tooltip", color=format_argb_display(self.mask_color))
        )

    def _update_settings_button_tooltip(self):
        fmt_label = (
            t("settings.fmt.png_short")
            if self.export_format == EXPORT_FORMAT_PNG
            else t("settings.fmt.original_short")
        )
        mode_label = (
            t("settings.ui_mode.compact_short")
            if self.ui_mode == UI_MODE_COMPACT
            else t("settings.ui_mode.standard_short")
        )
        self.btn_settings.setToolTip(
            t("toolbar.settings_tooltip", fmt=fmt_label, mode=mode_label)
        )

    def _dispose_pending_mask_color_dialog(self) -> None:
        dlg = self._pending_mask_color_dialog
        self._pending_mask_color_dialog = None
        if dlg is not None:
            dlg.setParent(None)
            dlg.deleteLater()

    def open_mask_color_dialog(self) -> None:
        if not self.state.is_normal:
            return
        if self.image_display.is_pan_mode_active:
            self.image_display.exit_middle_pan_mode(suppress_wheel_debounce=False)
        self._dispose_pending_mask_color_dialog()
        qt_fmt, supports_alpha = self._current_target_format_info()
        dialog = MaskColorDialog(
            current_color=self.mask_color,
            blend_mode=self.mask_blend_mode,
            custom_colors=self.mask_custom_colors,
            recent_colors=self.mask_recent_colors,
            format_supports_alpha=supports_alpha,
            target_format_name=qt_fmt,
            parent=self,
        )
        self._run_mask_color_dialog(dialog)

    def _run_mask_color_dialog(self, dialog: MaskColorDialog) -> None:
        qt_fmt, supports_alpha = self._current_target_format_info()
        dialog.set_format_info(
            format_supports_alpha=supports_alpha,
            target_format_name=qt_fmt,
        )
        res = dialog.exec()
        if res == MaskColorDialog.RESULT_PICK_SCREEN:
            self._pending_mask_color_dialog = dialog
            dialog.hide()
            self._enter_color_pick_mode()
            return

        if res == QDialog.DialogCode.Accepted:
            (
                self.mask_color,
                self.mask_blend_mode,
                self.mask_custom_colors,
                self.mask_recent_colors,
            ) = dialog.get_result()
            self._sync_mask_style_to_state()
            self._persist_settings()
            self.image_display.update()

        self._pending_mask_color_dialog = None
        if hasattr(dialog, "deleteLater"):
            dialog.deleteLater()

    def _enter_color_pick_mode(self) -> None:
        self.state.enter_color_pick()
        self._sync_ui_for_mode_change(enabled=False)
        self.image_display.restore_default_cursor()

    def _resume_mask_color_dialog(self, picked_color: Optional[QColor] = None) -> None:
        self.image_display.hide_color_pick_loupe()
        dlg = self._pending_mask_color_dialog
        self._pending_mask_color_dialog = None
        self.exit_to_normal_mode()
        if dlg is not None and not self._is_closed:
            if picked_color is not None and picked_color.isValid():
                dlg.apply_picked_color(picked_color)
            self._run_mask_color_dialog(dlg)
        elif dlg is not None:
            dlg.deleteLater()

    def _on_color_picked(self, color: QColor) -> None:
        if self.state.mode == ToolMode.COLOR_PICK:
            self._resume_mask_color_dialog(color)

    def open_settings_dialog(self):
        has_suppressed_dep = bool(
            self.suppress_optional_dep_prompt
            or self.suppressed_version_warnings
            or self.suppress_opencv_version_prompt
        )
        dialog = SettingsDialog(
            export_format=self.export_format,
            parent=self,
            ui_mode=self.ui_mode,
            suppress_low_res_prompt=self.suppress_low_res_prompt,
            language=self.language,
            has_suppressed_dep_prompts=has_suppressed_dep,
        )
        accepted = False
        reset_dep_prompts = False
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                accepted = True
                self.export_format = dialog.get_export_format()
                new_ui_mode, new_suppress = dialog.get_ui_settings()
                new_language = dialog.get_language()
                reset_dep_prompts = dialog.should_reset_dep_prompts()
        finally:
            if hasattr(dialog, "deleteLater"):
                dialog.deleteLater()

        if accepted:
            self.suppress_low_res_prompt = new_suppress
            if reset_dep_prompts:
                self.suppress_optional_dep_prompt = False
                self.suppress_opencv_version_prompt = False
                self.suppressed_version_warnings = {}
            self._sync_mask_style_to_state()
            if new_language != self.language:
                self.apply_language(new_language)
            if new_ui_mode != self.ui_mode:
                self.apply_ui_mode(new_ui_mode, adjust_splitter=True)
            else:
                self._update_settings_button_tooltip()
            self._persist_settings()
            self.image_display.update()

    def open_help_dialog(self) -> None:
        """開啟「使用說明」Setup Wizard 對話框（不中斷目前裁切草稿，平移模式中則先安全退出）。"""
        if self.image_display.is_pan_mode_active:
            self.image_display.exit_middle_pan_mode(suppress_wheel_debounce=False)
        dialog = HelpWizardDialog(parent=self)
        try:
            dialog.exec()
        finally:
            if hasattr(dialog, "deleteLater"):
                dialog.deleteLater()

    # --- 環形選單 ---

    def _build_radial_disabled_ids(self) -> dict[str, str]:
        disabled_ids: dict[str, str] = {}
        if not self.state.can_undo:
            disabled_ids['undo'] = (
                t("radial.undo_baked_disabled")
                if self.state.has_baked_masks
                else t("radial.undo_empty_disabled")
            )
        if not self.state.can_redo:
            disabled_ids['redo'] = t("radial.redo_empty_disabled")
        if not self.state.can_add_mask:
            limit_msg = t("radial.mask_limit_disabled", max_masks=MAX_MASKS)
            for cutter_id in self.cutter_registry.cutter_ids():
                disabled_ids[cutter_id] = limit_msg
        else:
            for cutter in self.cutter_registry.all_cutters():
                if not cutter.is_available():
                    disabled_ids[cutter.cutter_id] = cutter.unavailable_reason()
        return disabled_ids

    def show_radial_menu(self, global_pos: QPoint):
        if not self.state.is_normal:
            return
        if not self.image_display.original_pixmap or self.image_display.original_pixmap.isNull():
            return

        disabled_ids = self._build_radial_disabled_ids()
        viewport = self.image_scroll_area.viewport()
        vp_top_left = viewport.mapToGlobal(QPoint(0, 0))
        bounds_rect = QRect(vp_top_left, viewport.size())

        self.radial_menu.show_at(global_pos, bounds_rect=bounds_rect, disabled_ids=disabled_ids)

    def on_radial_action(self, action_id: str):
        if action_id == ToolMode.SELECT_BOX.value:
            self.enter_select_box_mode()
        elif action_id == 'undo':
            self.undo_last_mask()
            if self.radial_menu.isVisible():
                self.radial_menu.update_disabled_ids(self._build_radial_disabled_ids())
        elif action_id == 'redo':
            self.redo_last_mask()
            if self.radial_menu.isVisible():
                self.radial_menu.update_disabled_ids(self._build_radial_disabled_ids())
        else:
            cutter = self.cutter_registry.get(action_id)
            if cutter is not None:
                self.enter_cutter(cutter)

    # --- 模式進入／退出／互動 ---

    def _check_mask_limit(self) -> bool:
        if not self.state.can_add_mask:
            QMessageBox.information(
                self, t("dialog.title.info"), t("msg.mask_limit_reached", max_masks=MAX_MASKS)
            )
            return False
        return True

    def _sync_ui_for_mode_change(self, *, enabled: bool):
        self.set_widgets_enabled_for_tool_mode(enabled)
        self.update_crop_export_button_visibility()
        self.update_operation_hint()
        self.image_display.restore_default_cursor()
        self.image_display.sync_crop_march_state()
        self.image_display.update()

    def enter_select_box_mode(self):
        self.state.enter_select_box()
        self._sync_ui_for_mode_change(enabled=False)

    def enter_cutter(self, cutter: Cutter):
        if not cutter.is_available():
            reason = cutter.unavailable_reason()
            if reason:
                QMessageBox.information(self, t("dialog.title.info"), reason)
            return
        if not self._check_mask_limit():
            return
        self.state.enter_cutter(cutter)
        cutter.enter(self._canvas_context)
        self._sync_ui_for_mode_change(enabled=False)

    def commit_mask(self, mask: MaskItem) -> bool:
        prev_version = self.state.temp_image_version
        if self.state.add_mask(mask):
            if self.state.temp_image_version != prev_version:
                self.image_display.refresh_base_from_temp_image()
            self.exit_to_normal_mode()
            return True
        return False

    def exit_to_normal_mode(self):
        if self.state.active_cutter is not None:
            self.state.active_cutter.exit(self._canvas_context)
        self.state.exit_to_normal()
        self.image_display.set_min_zoom_scale_override(None)
        self.image_scroll_area.hide_transient_message()
        self.image_scroll_area.hide_floating_action()
        self.image_scroll_area.hide_floating_panel()
        self._sync_ui_for_mode_change(enabled=True)

    def handle_tool_left_click(self, click_pt: QPoint):
        """處理框選範圍模式下位移 < 6px 的原地點擊事件。"""
        if self.state.mode == ToolMode.SELECT_BOX:
            if self.state.phase == 0:
                self.state.crop_topleft = click_pt
                self.state.phase = 1
                self.update_operation_hint()
                self.image_display.sync_crop_march_state()
                self.image_display.update()
            elif self.state.phase == 1:
                self.state.crop_topleft, self.state.crop_bottomright = normalize_points(
                    self.state.crop_topleft, click_pt
                )
                self.state.saved_crop_before_reselect = None
                self.exit_to_normal_mode()
                self.image_display.start_crop_march_hold()

    def handle_back_or_cancel(self):
        """所有作業模式統一的右鍵／Esc「上一步／退出」行為。"""
        if self.state.mode == ToolMode.COLOR_PICK:
            self._resume_mask_color_dialog(None)
            return

        if self.state.mode == ToolMode.SELECT_BOX:
            if self.state.phase == 1:
                self.state.crop_topleft = None
                self.state.phase = 0
                self.update_operation_hint()
                self.image_display.sync_crop_march_state()
                self.image_display.update()
            else:
                self.state.restore_saved_crop()
                self.exit_to_normal_mode()
            return

        if self.state.is_cutter_mode and self.state.active_cutter is not None:
            if not self.state.active_cutter.on_back_or_cancel(self._canvas_context):
                self.exit_to_normal_mode()

    def undo_last_mask(self):
        if self.state.undo_last_mask():
            self.image_display.update()

    def redo_last_mask(self):
        prev_version = self.state.temp_image_version
        if self.state.redo_last_mask():
            if self.state.temp_image_version != prev_version:
                self.image_display.refresh_base_from_temp_image()
            else:
                self.image_display.update()

    def _clear_crop_selection_and_sync(self):
        self.state.clear_crop_selection()
        self.update_crop_export_button_visibility()
        self.update_operation_hint()
        self.image_display.restore_default_cursor()
        self.image_display.sync_crop_march_state()
        self.image_display.update()

    def select_all_crop_box(self) -> bool:
        """在一般模式或框選範圍模式下框選整張圖片。"""
        if (
            self.image_display.is_pan_mode_active
            or self.image_display.is_left_interaction_active
            or self.state.mode not in (ToolMode.NORMAL, ToolMode.SELECT_BOX)
        ):
            return False

        img_w, img_h = self.image_display.image_size()
        if img_w <= 0 or img_h <= 0:
            return False

        if not self.state.select_full_image(img_w, img_h):
            return False

        if self.state.mode == ToolMode.SELECT_BOX:
            self.exit_to_normal_mode()
        else:
            self.update_crop_export_button_visibility()
            self.update_operation_hint()
            self.image_display.update()

        self.image_display.sync_crop_box_hover_state()
        return True

    def confirm_remove_selection(self):
        if not self.state.has_crop_selection:
            return
        dialog = RemoveSelectionConfirmDialog(self)
        try:
            dialog.exec()
            result_code = dialog.result_code
        finally:
            if hasattr(dialog, "deleteLater"):
                dialog.deleteLater()
        if result_code == 'yes':
            self._clear_crop_selection_and_sync()

    # --- 來源與輸出資料夾 ---

    def load_folder(self, folder_path, show_empty_warning: bool = True):
        self.source_folder = folder_path

        try:
            files = [
                os.path.join(folder_path, f)
                for f in os.listdir(folder_path)
                if f.lower().endswith(VALID_IMAGE_EXTS)
            ]
            files.sort(key=natural_sort_key_fn)
            self.source_images = files
        except Exception as e:
            QMessageBox.critical(
                self, t("dialog.title.error"), t("msg.read_folder_error", error=str(e))
            )
            self.source_images = []

        self.source_sidebar.load_folder(folder_path, files=self.source_images)

        if self.source_images:
            self.select_source_image(0, scroll_sidebar=True)
        else:
            self.current_source_index = -1
            self.selected_file_path = None
            self.state.clear_all_masks()
            self.state.set_temp_image(None)
            self.image_display.set_pixmap(None, sync_temp_image=False)
            self.source_sidebar.select_image(None, scroll_into_view=False)
            self._sync_mask_style_to_state()
            if show_empty_warning:
                QMessageBox.information(
                    self, t("dialog.title.info"), t("msg.no_supported_images")
                )
        self.update_crop_export_button_visibility()

    def on_source_image_selected(self, file_path: str):
        if not self.state.is_normal:
            return
        if file_path == self.selected_file_path:
            return
        try:
            index = self.source_images.index(file_path)
        except ValueError:
            return
        self.select_source_image(index, scroll_sidebar=False)

    def _is_special_gif(self, file_path: str) -> bool:
        """檢查 GIF 是否為動態／多幀等特殊 GIF。"""
        reader = QImageReader(file_path)
        image_count = reader.imageCount()
        if image_count > 1:
            return True
        if image_count <= 0 and reader.supportsAnimation():
            if not reader.read().isNull() and reader.jumpToNextImage():
                return True
        return False

    def _check_and_notify_gif_open(self, file_path: str):
        if not file_path or not file_path.lower().endswith(".gif"):
            return
        if self._is_special_gif(file_path):
            self._has_shown_gif_open_notice = True
            QMessageBox.information(
                self,
                t("dialog.title.gif_notice"),
                t("msg.gif_animated_notice"),
            )
        elif not self._has_shown_gif_open_notice:
            self._has_shown_gif_open_notice = True
            QMessageBox.information(
                self,
                t("dialog.title.gif_notice"),
                t("msg.gif_static_notice"),
            )

    def select_source_image(self, index, scroll_sidebar: bool = True):
        if 0 <= index < len(self.source_images):
            if not self.state.is_normal:
                self.exit_to_normal_mode()
            self.current_source_index = index
            self.selected_file_path = self.source_images[index]
            self._has_shown_gif_save_notice_for_current = False
            self.state.clear_all_masks()

            source_image = QImage(self.selected_file_path)
            if source_image.isNull():
                self.state.set_temp_image(None)
                pixmap = QPixmap()
            else:
                self.state.set_temp_image(source_image)
                pixmap = QPixmap.fromImage(source_image)

            self.image_display.set_pixmap(pixmap, sync_temp_image=False)
            self._sync_mask_style_to_state()
            self.source_sidebar.select_image(
                self.selected_file_path,
                scroll_into_view=scroll_sidebar
            )
            self.update_crop_export_button_visibility()
            self._check_and_notify_gif_open(self.selected_file_path)

    def on_export_folder_changed(self, folder_path: str):
        self.export_folder = folder_path
        self.update_crop_export_button_visibility()

    def navigate_image(self, direction):
        if not self.state.is_normal or not self.source_images:
            return
        new_index = self.current_source_index + direction
        if 0 <= new_index < len(self.source_images):
            self.select_source_image(new_index)

    # --- 快捷鍵與視窗事件 ---

    def setup_shortcuts(self):
        self.shortcut_left = QShortcut(QKeySequence("Left"), self)
        self.shortcut_left.activated.connect(lambda: self.navigate_image(-1))

        self.shortcut_right = QShortcut(QKeySequence("Right"), self)
        self.shortcut_right.activated.connect(lambda: self.navigate_image(1))

        self.shortcut_undo = QShortcut(QKeySequence("Ctrl+Z"), self)
        self.shortcut_undo.activated.connect(self.undo_last_mask)

        self.shortcut_redo = QShortcut(QKeySequence("Ctrl+Y"), self)
        self.shortcut_redo.activated.connect(self.redo_last_mask)

        self.shortcut_redo_alt = QShortcut(QKeySequence("Ctrl+Shift+Z"), self)
        self.shortcut_redo_alt.activated.connect(self.redo_last_mask)

        self.shortcut_select_all = QShortcut(QKeySequence("Ctrl+A"), self)
        self.shortcut_select_all.activated.connect(self.select_all_crop_box)

        self.shortcut_tab = QShortcut(QKeySequence(Qt.Key.Key_Tab), self)
        self.shortcut_tab.setAutoRepeat(False)
        self.shortcut_tab.setEnabled(False)
        self.shortcut_tab.activated.connect(self.toggle_cutter_control_mode)

        self.shortcut_help = QShortcut(QKeySequence(Qt.Key.Key_F1), self)
        self.shortcut_help.activated.connect(self.open_help_dialog)

    def _clamp_window_geometry_to_screen(self) -> None:
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        if not avail.isValid() or avail.width() <= 0 or avail.height() <= 0:
            return
        min_w = self.minimumWidth()
        min_h = self.minimumHeight()
        max_w = max(min_w, avail.width())
        max_h = max(min_h, avail.height())
        w = max(min_w, min(self.last_width, max_w))
        h = max(min_h, min(self.last_height, max_h))
        x = max(avail.left(), min(self.last_x, avail.right() - w + 1))
        y = max(avail.top(), min(self.last_y, avail.bottom() - h + 1))
        self.last_width, self.last_height, self.last_x, self.last_y = w, h, x, y
        if not self.settings.get("is_maximized", False):
            self.resize(w, h)
            self.move(x, y)

    def _get_current_screen_logical_size(self) -> Optional[tuple[int, int]]:
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return None
        geom = screen.geometry()
        if not geom.isValid() or geom.width() <= 0 or geom.height() <= 0:
            return None
        return geom.width(), geom.height()

    @staticmethod
    def _is_low_resolution(width: int, height: int) -> bool:
        return width < LOW_RES_PROMPT_WIDTH_THRESHOLD or height < LOW_RES_PROMPT_HEIGHT_THRESHOLD

    def _check_startup_low_resolution_prompt(self) -> None:
        if self._is_closed or not self.isVisible():
            return
        if self.ui_mode == UI_MODE_COMPACT or self.suppress_low_res_prompt:
            return
        size = self._get_current_screen_logical_size()
        if size is None:
            return
        sw, sh = size
        if not self._is_low_resolution(sw, sh):
            return

        dialog = LowResolutionPromptDialog(sw, sh, parent=self)
        try:
            dialog.exec()
            result_code = dialog.result_code
            dont_ask_again = dialog.dont_ask_again
        finally:
            if hasattr(dialog, "deleteLater"):
                dialog.deleteLater()
        if result_code == "switch":
            if dont_ask_again:
                self.suppress_low_res_prompt = True
            self.apply_ui_mode(UI_MODE_COMPACT, adjust_splitter=True)
            self._persist_settings()
        elif result_code == "keep":
            if dont_ask_again:
                self.suppress_low_res_prompt = True
                self._persist_settings()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._has_checked_startup_resolution:
            self._has_checked_startup_resolution = True
            QTimer.singleShot(0, self._check_startup_low_resolution_prompt)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_sidebar_max_widths()
        if not self.isMaximized():
            self.last_width = self.width()
            self.last_height = self.height()

    def moveEvent(self, event):
        super().moveEvent(event)
        if not self.isMaximized():
            self.last_x = self.x()
            self.last_y = self.y()

    def _persist_settings(self):
        is_maximized = self.isMaximized()
        width = self.last_width if is_maximized else self.width()
        height = self.last_height if is_maximized else self.height()
        x = self.last_x if is_maximized else self.x()
        y = self.last_y if is_maximized else self.y()

        current_sizes = self.main_splitter.sizes()
        min_sidebar_w = self._sidebar_min_width()
        if len(current_sizes) == 3:
            left_w = current_sizes[0] if self.source_sidebar.isVisible() and current_sizes[0] >= min_sidebar_w else self._last_left_sidebar_width
            right_w = current_sizes[2] if self.export_sidebar.isVisible() and current_sizes[2] >= min_sidebar_w else self._last_right_sidebar_width
            center_w = max(self._center_min_width(), current_sizes[1])
            saved_sizes = [left_w, center_w, right_w]
        else:
            saved_sizes = current_sizes

        settings = {
            "width": width,
            "height": height,
            "x": x,
            "y": y,
            "is_maximized": is_maximized,
            "splitter_sizes": saved_sizes,
            "show_source_sidebar": self.source_sidebar.isVisible(),
            "show_export_sidebar": self.export_sidebar.isVisible(),
            "source_folder": self.source_folder,
            "export_folder": self.export_folder,
            "export_format": self.export_format,
            "mask_transparent": self.mask_transparent,
            "mask_color": self.mask_color,
            "mask_blend_mode": self.mask_blend_mode,
            "mask_custom_colors": list(self.mask_custom_colors),
            "mask_recent_colors": list(self.mask_recent_colors),
            "magic_wand_tolerance": self.magic_wand_tolerance,
            "magic_wand_consider_alpha": self.magic_wand_consider_alpha,
            "brush_size": self.brush_size,
            "brush_shape": self.brush_shape,
            "magnetic_lasso_sensitivity": self.magnetic_lasso_sensitivity,
            "cutter_control_mode": self.cutter_control_mode,
            "ui_mode": self.ui_mode,
            "suppress_low_res_prompt": self.suppress_low_res_prompt,
            "suppress_optional_dep_prompt": self.suppress_optional_dep_prompt,
            "suppress_opencv_version_prompt": self.suppress_opencv_version_prompt,
            "suppressed_version_warnings": dict(self.suppressed_version_warnings),
            "language": self.language,
        }
        self.settings = settings
        SettingsManager.save_settings(settings)

    def closeEvent(self, event):
        self._is_closed = True
        self.image_display.hide_color_pick_loupe(destroy=True)
        self._dispose_pending_mask_color_dialog()
        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.removeEventFilter(self)
        self.image_display.exit_middle_pan_mode(suppress_wheel_debounce=False)
        self._persist_settings()
        if self.state.active_cutter is not None:
            self.state.active_cutter.exit(self._canvas_context)
        self.state.exit_to_normal()
        self.image_scroll_area.hide_floating_action()
        self.image_scroll_area.hide_floating_panel()
        self.image_scroll_area.hide_transient_message()
        for cutter in self.cutter_registry.all_cutters():
            cutter.cleanup()
        self.image_display.clear_caches()
        self.image_display.original_pixmap = None
        self.source_sidebar.stop_loader()
        self.export_sidebar.stop_loader()
        self.state.clear_all_masks()
        self.state.set_temp_image(None)
        event.accept()

    # --- 導出裁切影像 ---

    def update_crop_export_button_visibility(self):
        has_export_folder = bool(self.export_folder and os.path.exists(self.export_folder))

        if self.state.has_crop_selection and has_export_folder:
            self.btn_crop_export.show()
        else:
            self.btn_crop_export.hide()

    def on_crop_export_clicked(self):
        if (
            not self.state.has_crop_selection
            or not self.export_folder
            or not os.path.exists(self.export_folder)
        ):
            return

        if (
            self.selected_file_path
            and self.selected_file_path.lower().endswith(".gif")
            and not self._has_shown_gif_save_notice_for_current
        ):
            self._has_shown_gif_save_notice_for_current = True
            QMessageBox.information(
                self, t("dialog.title.gif_export_notice"), t("msg.gif_export_notice")
            )

        try:
            new_file_path, pixmap = export_cropped_image(
                source_path=self.selected_file_path,
                p1=self.state.crop_topleft,
                p2=self.state.crop_bottomright,
                applied_masks=self.state.applied_masks,
                export_folder=self.export_folder,
                export_format=self.export_format,
                fallback_bg_color=self.mask_color,
                base_image=self.state.temp_image,
            )
            self.export_sidebar.append_thumbnail(new_file_path, pixmap)
            self._clear_crop_selection_and_sync()
        except ValueError:
            return
        except ExportError as e:
            QMessageBox.critical(self, t("dialog.title.error"), str(e))
        except Exception as e:
            QMessageBox.critical(
                self, t("dialog.title.error"), t("msg.export_error", error=str(e))
            )

    # --- 事件過濾與鍵盤事件 ---

    def eventFilter(self, obj, event):
        if self._is_closed:
            return False
        is_own_widget = obj is self or (isinstance(obj, QWidget) and obj.window() is self)
        if not is_own_widget:
            return False

        etype = event.type()

        if etype == QEvent.Type.WindowDeactivate and obj is self:
            self.image_display.set_space_pan_held(False)
            self.image_display.exit_middle_pan_mode(suppress_wheel_debounce=False)
            if self.state.is_cutter_mode and self.state.active_cutter is not None:
                self.state.active_cutter.on_key_release(self._canvas_context, Qt.Key.Key_Shift)
            self._swallow_mouse_release_buttons.clear()
            return False

        if (
            etype == QEvent.Type.MouseButtonRelease
            and event.button() in self._swallow_mouse_release_buttons
        ):
            self._swallow_mouse_release_buttons.discard(event.button())
            return True

        if self.image_display.is_pan_mode_active:
            if etype in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
                btn = event.button()
                if btn in (
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.RightButton,
                    Qt.MouseButton.MiddleButton,
                ):
                    self._swallow_mouse_release_buttons.add(btn)
                    self.image_display.exit_middle_pan_mode(
                        suppress_wheel_debounce=(btn == Qt.MouseButton.MiddleButton)
                    )
                    return True
            if etype in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
                if etype == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                    self.image_display.exit_middle_pan_mode(suppress_wheel_debounce=False)
                return True
            if etype == QEvent.Type.Wheel:
                return True
            return False

        if etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and event.key() == Qt.Key.Key_Space:
            if (
                QApplication.activePopupWidget() is not None
                or QApplication.activeModalWidget() is not None
            ):
                return False
            mods = event.modifiers() & (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.AltModifier
                | Qt.KeyboardModifier.MetaModifier
            )
            if mods:
                return False
            if etype == QEvent.Type.KeyPress:
                if event.isAutoRepeat():
                    return self.image_display.is_space_pan_held
                if (
                    self.image_display.can_start_pan()
                    and not self.image_display.is_left_interaction_active
                    and self.image_display._right_press_global_pos is None
                ):
                    self.image_display.set_space_pan_held(True)
                    return True
            else:
                if event.isAutoRepeat():
                    return self.image_display.is_space_pan_held
                if self.image_display.is_space_pan_held:
                    self.image_display.set_space_pan_held(False)
                    return True

        if etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and event.key() == Qt.Key.Key_Shift:
            if (
                QApplication.activePopupWidget() is not None
                or QApplication.activeModalWidget() is not None
            ):
                return False
            if (
                self.state.is_cutter_mode
                and self.state.active_cutter is not None
                and not event.isAutoRepeat()
            ):
                if etype == QEvent.Type.KeyPress:
                    self.state.active_cutter.on_key_press(self._canvas_context, event.key())
                else:
                    self.state.active_cutter.on_key_release(self._canvas_context, event.key())
            return False

        return False

    def keyPressEvent(self, event):
        if self.image_display.is_pan_mode_active:
            if event.key() == Qt.Key.Key_Escape:
                self.image_display.exit_middle_pan_mode(suppress_wheel_debounce=False)
            event.accept()
            return

        if event.key() == Qt.Key.Key_Escape:
            self.handle_esc_pressed()
            event.accept()
            return

        if event.key() == Qt.Key.Key_Tab and event.isAutoRepeat():
            event.accept()
            return

        if self.state.is_cutter_mode and self.state.active_cutter is not None:
            if self.state.active_cutter.on_key_press(self._canvas_context, event.key()):
                event.accept()
                return
            event.accept()
            return

        if (
            event.key() == Qt.Key.Key_A
            and event.modifiers() == Qt.KeyboardModifier.ControlModifier
            and not event.isAutoRepeat()
        ):
            self.select_all_crop_box()
            event.accept()
            return

        if not self.state.is_normal:
            event.accept()
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if self.state.is_cutter_mode and self.state.active_cutter is not None:
            if self.state.active_cutter.on_key_release(self._canvas_context, event.key()):
                event.accept()
                return
        super().keyReleaseEvent(event)

    def handle_esc_pressed(self):
        if not self.state.is_normal:
            self.handle_back_or_cancel()
        else:
            if self.state.has_any_masks:
                current_time = QDateTime.currentMSecsSinceEpoch()
                if current_time - self.last_esc_time < 500:
                    self.confirm_clear_all_masks()
                    self.last_esc_time = 0
                else:
                    self.last_esc_time = current_time

    def confirm_clear_all_masks(self):
        dialog = ClearAllCropsConfirmDialog(self)
        try:
            dialog.exec()
            result_code = dialog.result_code
        finally:
            if hasattr(dialog, "deleteLater"):
                dialog.deleteLater()
        if result_code == 'yes':
            had_baked = self.state.has_baked_masks
            self.state.clear_all_masks()
            if had_baked:
                if self.selected_file_path:
                    clean_image = QImage(self.selected_file_path)
                    if not clean_image.isNull():
                        self.state.set_temp_image(clean_image)
                        self.image_display.refresh_base_from_temp_image()
                    else:
                        QMessageBox.warning(
                            self,
                            t("dialog.title.info"),
                            t("msg.reload_source_failed"),
                        )
                        self.image_display.update()
                else:
                    self.image_display.update()
            else:
                self.image_display.update()
