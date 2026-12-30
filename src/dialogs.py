from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QRadioButton, QButtonGroup, QGroupBox, QCheckBox, QComboBox
)
from PyQt6.QtCore import Qt

from src.constants import (
    EXPORT_FORMAT_PNG,
    EXPORT_FORMAT_ORIGINAL,
    DEFAULT_MASK_COLOR,
    UI_MODE_STANDARD,
    UI_MODE_COMPACT,
    DEFAULT_UI_MODE,
    DEFAULT_SUPPRESS_LOW_RES_PROMPT,
    SUPPORTED_LANGUAGES,
    DEFAULT_LANGUAGE,
    LANGUAGE_DISPLAY_NAMES,
)
from src.i18n import get_language, normalize_language, t


class RemoveSelectionConfirmDialog(QDialog):
    """「移除框選範圍」確認對話框（於黃框邊線／角落按右鍵時彈出）"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("dialog.title.confirm"))
        self.setMinimumSize(340, 130)
        self.result_code = None  # 'yes', 'no'

        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        label = QLabel(t("dialog.remove_selection.message"), self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)
        label.setStyleSheet("font-size: 14px; font-weight: bold; color: #ffffff;")
        layout.addWidget(label)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(16)

        self.btn_no = QPushButton(t("common.cancel"), self)
        self.btn_no.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_no.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_no.clicked.connect(self.on_no_clicked)
        btn_layout.addWidget(self.btn_no)

        self.btn_yes = QPushButton(t("dialog.remove_selection.confirm"), self)
        self.btn_yes.setDefault(True)
        self.btn_yes.setStyleSheet("background-color: #ef4444; border: 1px solid #f87171;")
        self.btn_yes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_yes.clicked.connect(self.on_yes_clicked)
        btn_layout.addWidget(self.btn_yes)

        layout.addLayout(btn_layout)

        self.btn_yes.setFocus()

    def on_yes_clicked(self):
        self.result_code = 'yes'
        self.accept()

    def on_no_clicked(self):
        self.result_code = 'no'
        self.reject()

    def keyPressEvent(self, event):
        focused = self.focusWidget()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if focused in (self.btn_yes, self.btn_no):
                focused.click()
            else:
                self.btn_yes.click()
            event.accept()
            return
        elif event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            buttons = [self.btn_no, self.btn_yes]
            if focused in buttons:
                idx = buttons.index(focused)
                delta = -1 if event.key() == Qt.Key.Key_Left else 1
                buttons[(idx + delta) % len(buttons)].setFocus()
            else:
                self.btn_yes.setFocus()
            event.accept()
            return
        elif event.key() == Qt.Key.Key_Escape:
            self.btn_no.click()
            event.accept()
            return

        super().keyPressEvent(event)


class ClearAllCropsConfirmDialog(QDialog):
    """
    「清除所有遮罩」的二次確認對話框。
    - 預設焦點 Focus 與 Default 設為「是 (清除)」。
    - 支援使用左右方向鍵在按鈕之間循環切換焦點。
    - 按下 Enter 鍵觸發當前 Focused 按鈕。
    - 按下 ESC 鍵固定對應「否 (保留)」。
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("dialog.title.confirm"))
        self.setMinimumSize(340, 130)
        self.result_code = None  # 'yes', 'no'

        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        label = QLabel(t("dialog.clear_masks.message"), self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)
        label.setStyleSheet("font-size: 14px; font-weight: bold; color: #ffffff;")
        layout.addWidget(label)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(20)

        self.btn_no = QPushButton(t("dialog.clear_masks.no"), self)
        self.btn_no.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_no.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_no.clicked.connect(self.on_no_clicked)
        btn_layout.addWidget(self.btn_no)

        self.btn_yes = QPushButton(t("dialog.clear_masks.yes"), self)
        self.btn_yes.setDefault(True)
        self.btn_yes.setStyleSheet("background-color: #ef4444; border: 1px solid #f87171;")
        self.btn_yes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_yes.clicked.connect(self.on_yes_clicked)
        btn_layout.addWidget(self.btn_yes)

        layout.addLayout(btn_layout)

        self.btn_yes.setFocus()

    def on_yes_clicked(self):
        self.result_code = 'yes'
        self.accept()

    def on_no_clicked(self):
        self.result_code = 'no'
        self.reject()

    def keyPressEvent(self, event):
        focused = self.focusWidget()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if focused in (self.btn_yes, self.btn_no):
                focused.click()
            else:
                self.btn_yes.click()
            event.accept()
            return
        elif event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            buttons = [self.btn_no, self.btn_yes]
            if focused in buttons:
                idx = buttons.index(focused)
                delta = -1 if event.key() == Qt.Key.Key_Left else 1
                buttons[(idx + delta) % len(buttons)].setFocus()
            else:
                self.btn_yes.setFocus()
            event.accept()
            return

        if event.key() == Qt.Key.Key_Escape:
            self.btn_no.click()
            event.accept()
            return

        super().keyPressEvent(event)


class LowResolutionPromptDialog(QDialog):
    """啟動時偵測到低邏輯解析度螢幕的切換精簡模式提示對話框。"""

    def __init__(self, screen_width: int, screen_height: int, parent=None):
        super().__init__(parent)
        self.setWindowTitle(t("dialog.title.low_res"))
        self.setModal(True)
        self.setMinimumWidth(360)
        self.setMaximumWidth(420)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self.result_code = None  # 'switch', 'keep', or None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        msg = QLabel(
            t("dialog.low_res.message", width=screen_width, height=screen_height),
            self,
        )
        msg.setWordWrap(True)
        msg.setStyleSheet("font-size: 13px; color: #e2e8f0;")
        layout.addWidget(msg)

        self.chk_dont_ask = QCheckBox(t("dialog.low_res.dont_ask"), self)
        self.chk_dont_ask.setStyleSheet("font-size: 12px; color: #cbd5e1;")
        layout.addWidget(self.chk_dont_ask)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        btn_layout.setSpacing(10)

        self.btn_keep = QPushButton(t("dialog.low_res.keep_standard"), self)
        self.btn_keep.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_keep.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_keep.clicked.connect(self.on_keep_clicked)
        btn_layout.addWidget(self.btn_keep)

        self.btn_switch = QPushButton(t("dialog.low_res.switch_compact"), self)
        self.btn_switch.setDefault(True)
        self.btn_switch.setStyleSheet("background-color: #4f46e5; border: 1px solid #6366f1;")
        self.btn_switch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_switch.clicked.connect(self.on_switch_clicked)
        btn_layout.addWidget(self.btn_switch)

        layout.addLayout(btn_layout)
        self.btn_switch.setFocus()

    @property
    def dont_ask_again(self) -> bool:
        return self.chk_dont_ask.isChecked()

    def on_switch_clicked(self):
        self.result_code = "switch"
        self.accept()

    def on_keep_clicked(self):
        self.result_code = "keep"
        self.reject()

    def keyPressEvent(self, event):
        focused = self.focusWidget()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if focused in (self.btn_keep, self.btn_switch):
                focused.click()
            else:
                self.btn_switch.click()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            buttons = [self.btn_keep, self.btn_switch]
            if focused in buttons:
                idx = buttons.index(focused)
                delta = -1 if event.key() == Qt.Key.Key_Left else 1
                buttons[(idx + delta) % len(buttons)].setFocus()
            else:
                self.btn_switch.setFocus()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.result_code = None
            self.reject()
            event.accept()
            return
        super().keyPressEvent(event)


class SettingsDialog(QDialog):
    """「設定」對話框：管理輸出格式（PNG／原格式）、介面模式與語言。"""

    def __init__(
        self,
        export_format: str,
        mask_transparent: bool | None = None,
        mask_color: str | None = None,
        parent=None,
        *,
        ui_mode: str = DEFAULT_UI_MODE,
        suppress_low_res_prompt: bool = DEFAULT_SUPPRESS_LOW_RES_PROMPT,
        language: str | None = None,
        has_suppressed_dep_prompts: bool = False,
    ):
        super().__init__(parent)
        self.setWindowTitle(t("dialog.title.settings"))
        self.setModal(True)
        self.setMinimumWidth(400)
        self.setMaximumWidth(540)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self._export_format = export_format
        self._mask_transparent = bool(mask_transparent) if mask_transparent is not None else False
        self._mask_color = str(mask_color) if mask_color is not None else DEFAULT_MASK_COLOR
        self._ui_mode = ui_mode if ui_mode in (UI_MODE_STANDARD, UI_MODE_COMPACT) else DEFAULT_UI_MODE
        self._suppress_low_res_prompt = bool(suppress_low_res_prompt)
        self._language = normalize_language(language) or get_language()
        self._has_suppressed_dep_prompts = bool(has_suppressed_dep_prompts)
        self._reset_dep_prompts = False

        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(8)

        # --- 區塊 1：輸出格式 ---
        fmt_group = QGroupBox(t("settings.fmt.group"), self)
        fmt_group.setObjectName("SettingsGroupBox")
        fmt_layout = QVBoxLayout(fmt_group)
        fmt_layout.setContentsMargins(12, 10, 12, 8)
        fmt_layout.setSpacing(5)

        self.rb_png = QRadioButton(t("settings.fmt.png_option"), fmt_group)
        self.rb_original = QRadioButton(t("settings.fmt.original_option"), fmt_group)
        self.fmt_btn_group = QButtonGroup(self)
        self.fmt_btn_group.addButton(self.rb_png)
        self.fmt_btn_group.addButton(self.rb_original)

        if self._export_format == EXPORT_FORMAT_ORIGINAL:
            self.rb_original.setChecked(True)
        else:
            self.rb_png.setChecked(True)

        fmt_layout.addWidget(self.rb_png)
        fmt_layout.addWidget(self.rb_original)
        layout.addWidget(fmt_group)

        # --- 區塊 2：介面模式與語言 ---
        mode_group = QGroupBox(t("settings.ui_mode.group"), self)
        mode_group.setObjectName("SettingsGroupBox")
        mode_layout = QVBoxLayout(mode_group)
        mode_layout.setContentsMargins(12, 10, 12, 8)
        mode_layout.setSpacing(5)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(12)
        self.rb_ui_standard = QRadioButton(t("settings.ui_mode.standard_option"), mode_group)
        self.rb_ui_compact = QRadioButton(t("settings.ui_mode.compact_option"), mode_group)
        self.ui_mode_btn_group = QButtonGroup(self)
        self.ui_mode_btn_group.addButton(self.rb_ui_standard)
        self.ui_mode_btn_group.addButton(self.rb_ui_compact)

        if self._ui_mode == UI_MODE_COMPACT:
            self.rb_ui_compact.setChecked(True)
        else:
            self.rb_ui_standard.setChecked(True)

        mode_row.addWidget(self.rb_ui_standard)
        mode_row.addWidget(self.rb_ui_compact)
        mode_row.addStretch()
        mode_layout.addLayout(mode_row)

        self.chk_low_res_prompt = QCheckBox(t("settings.ui_mode.low_res_prompt_chk"), mode_group)
        self.chk_low_res_prompt.setObjectName("SettingsCheckBox")
        self.chk_low_res_prompt.setStyleSheet("font-size: 12px; color: #cbd5e1;")
        self.chk_low_res_prompt.setChecked(not self._suppress_low_res_prompt)
        mode_layout.addWidget(self.chk_low_res_prompt)

        lang_row = QHBoxLayout()
        lang_row.setSpacing(10)
        lbl_lang = QLabel(t("settings.language.label"), mode_group)
        lbl_lang.setStyleSheet("font-size: 13px; color: #e2e8f0;")
        lang_row.addWidget(lbl_lang)

        self.combo_language = QComboBox(mode_group)
        self.combo_language.setObjectName("SettingsLanguageCombo")
        self.combo_language.setCursor(Qt.CursorShape.PointingHandCursor)
        for code in SUPPORTED_LANGUAGES:
            self.combo_language.addItem(LANGUAGE_DISPLAY_NAMES.get(code, code), code)
        idx = self.combo_language.findData(self._language)
        if idx >= 0:
            self.combo_language.setCurrentIndex(idx)
        lang_row.addWidget(self.combo_language, 1)
        mode_layout.addLayout(lang_row)

        dep_row = QHBoxLayout()
        dep_row.setSpacing(10)
        lbl_dep = QLabel(t("settings.bootstrap.label"), mode_group)
        lbl_dep.setStyleSheet("font-size: 12px; color: #cbd5e1;")
        dep_row.addWidget(lbl_dep, 1)

        self.btn_reset_dep_prompts = QPushButton(
            t("settings.bootstrap.reset_btn")
            if self._has_suppressed_dep_prompts
            else t("settings.bootstrap.reset_none"),
            mode_group,
        )
        self.btn_reset_dep_prompts.setObjectName("SettingsResetDepPromptsBtn")
        self.btn_reset_dep_prompts.setToolTip(t("settings.bootstrap.reset_tooltip"))
        self.btn_reset_dep_prompts.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset_dep_prompts.setEnabled(self._has_suppressed_dep_prompts)
        self.btn_reset_dep_prompts.setStyleSheet(
            "font-size: 12px; padding: 3px 10px; background-color: #334155; border: 1px solid #475569;"
        )
        self.btn_reset_dep_prompts.clicked.connect(self._on_reset_dep_prompts_clicked)
        dep_row.addWidget(self.btn_reset_dep_prompts)
        mode_layout.addLayout(dep_row)

        layout.addWidget(mode_group)

        # --- 底部按鈕列 ---
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        btn_layout.setSpacing(10)

        self.btn_cancel = QPushButton(t("common.cancel"), self)
        self.btn_cancel.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(self.btn_cancel)

        self.btn_ok = QPushButton(t("common.ok"), self)
        self.btn_ok.setDefault(True)
        self.btn_ok.setStyleSheet("background-color: #4f46e5; border: 1px solid #6366f1;")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.clicked.connect(self.accept)
        btn_layout.addWidget(self.btn_ok)

        layout.addLayout(btn_layout)

    def get_export_format(self) -> str:
        return EXPORT_FORMAT_PNG if self.rb_png.isChecked() else EXPORT_FORMAT_ORIGINAL

    def get_settings(self) -> tuple[str, bool, str]:
        export_format = self.get_export_format()
        return export_format, self._mask_transparent, self._mask_color

    def get_ui_settings(self) -> tuple[str, bool]:
        ui_mode = UI_MODE_COMPACT if self.rb_ui_compact.isChecked() else UI_MODE_STANDARD
        suppress_prompt = not self.chk_low_res_prompt.isChecked()
        return ui_mode, suppress_prompt

    def _on_reset_dep_prompts_clicked(self) -> None:
        self._reset_dep_prompts = True
        self.btn_reset_dep_prompts.setText(t("settings.bootstrap.reset_pending"))
        self.btn_reset_dep_prompts.setEnabled(False)

    def should_reset_dep_prompts(self) -> bool:
        return self._reset_dep_prompts

    def get_language(self) -> str:
        data = self.combo_language.currentData()
        return normalize_language(data) or DEFAULT_LANGUAGE
