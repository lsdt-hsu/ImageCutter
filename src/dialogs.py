from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QRadioButton, QButtonGroup, QGroupBox, QFrame, QColorDialog, QCheckBox
)
from PyQt6.QtGui import QColor
from PyQt6.QtCore import Qt

from src.constants import (
    EXPORT_FORMAT_PNG,
    EXPORT_FORMAT_ORIGINAL,
    DEFAULT_MASK_COLOR,
    MASK_COLOR_PRESETS,
    UI_MODE_STANDARD,
    UI_MODE_COMPACT,
    DEFAULT_UI_MODE,
    DEFAULT_SUPPRESS_LOW_RES_PROMPT,
)


class RemoveSelectionConfirmDialog(QDialog):
    """「移除框選範圍」確認對話框（於黃框邊線／角落按右鍵時彈出）"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("確認")
        self.setFixedSize(320, 130)
        self.result_code = None  # 'yes', 'no'

        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        label = QLabel("確定移除框選範圍？", self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet("font-size: 14px; font-weight: bold; color: #ffffff;")
        layout.addWidget(label)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(16)

        self.btn_no = QPushButton("取消", self)
        self.btn_no.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_no.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_no.clicked.connect(self.on_no_clicked)
        btn_layout.addWidget(self.btn_no)

        self.btn_yes = QPushButton("移除", self)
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
        self.setWindowTitle("確認")
        self.setFixedSize(320, 130)
        self.result_code = None  # 'yes', 'no'

        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        label = QLabel("確定要清除所有遮罩？", self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet("font-size: 14px; font-weight: bold; color: #ffffff;")
        layout.addWidget(label)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(20)

        self.btn_no = QPushButton("否 (保留)", self)
        self.btn_no.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_no.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_no.clicked.connect(self.on_no_clicked)
        btn_layout.addWidget(self.btn_no)

        self.btn_yes = QPushButton("是 (清除)", self)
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
        self.setWindowTitle("低解析度偵測")
        self.setModal(True)
        self.setMinimumWidth(360)
        self.setMaximumWidth(420)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self.result_code = None  # 'switch', 'keep', or None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        msg = QLabel(
            f"偵測到目前螢幕邏輯解析度為 {screen_width} × {screen_height}，"
            "建議切換至「精簡模式」以維持介面完整並增加畫布操作空間。\n\n"
            "之後隨時可在「設定」中切回標準模式。",
            self,
        )
        msg.setWordWrap(True)
        msg.setStyleSheet("font-size: 13px; color: #e2e8f0;")
        layout.addWidget(msg)

        self.chk_dont_ask = QCheckBox("不再詢問", self)
        self.chk_dont_ask.setStyleSheet("font-size: 12px; color: #cbd5e1;")
        layout.addWidget(self.chk_dont_ask)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        btn_layout.setSpacing(10)

        self.btn_keep = QPushButton("維持標準模式", self)
        self.btn_keep.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_keep.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_keep.clicked.connect(self.on_keep_clicked)
        btn_layout.addWidget(self.btn_keep)

        self.btn_switch = QPushButton("切換至精簡模式", self)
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
    """「設定」對話框：管理輸出格式（PNG／原格式）、新建遮罩底色與介面模式。"""

    def __init__(
        self,
        export_format: str,
        mask_transparent: bool,
        mask_color: str,
        parent=None,
        *,
        ui_mode: str = DEFAULT_UI_MODE,
        suppress_low_res_prompt: bool = DEFAULT_SUPPRESS_LOW_RES_PROMPT,
    ):
        super().__init__(parent)
        self.setWindowTitle("設定")
        self.setModal(True)
        self.setMinimumWidth(380)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self._export_format = export_format
        c = QColor(mask_color)
        self._selected_color = c if c.isValid() else QColor(DEFAULT_MASK_COLOR)
        self._selected_color.setAlpha(255)
        self._mask_transparent = bool(mask_transparent) and (export_format == EXPORT_FORMAT_PNG)
        self._ui_mode = ui_mode if ui_mode in (UI_MODE_STANDARD, UI_MODE_COMPACT) else DEFAULT_UI_MODE
        self._suppress_low_res_prompt = bool(suppress_low_res_prompt)

        self._setup_ui()
        self._sync_ui_state()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        # --- 區塊 1：輸出格式 ---
        fmt_group = QGroupBox("輸出格式", self)
        fmt_group.setObjectName("SettingsGroupBox")
        fmt_layout = QVBoxLayout(fmt_group)
        fmt_layout.setContentsMargins(12, 14, 12, 10)
        fmt_layout.setSpacing(6)

        self.rb_png = QRadioButton("以 PNG 輸出", fmt_group)
        self.rb_original = QRadioButton("照原格式輸出（GIF 將以 PNG 輸出）", fmt_group)
        self.fmt_btn_group = QButtonGroup(self)
        self.fmt_btn_group.addButton(self.rb_png)
        self.fmt_btn_group.addButton(self.rb_original)

        if self._export_format == EXPORT_FORMAT_ORIGINAL:
            self.rb_original.setChecked(True)
        else:
            self.rb_png.setChecked(True)

        self.rb_png.toggled.connect(self._on_format_changed)
        self.rb_original.toggled.connect(self._on_format_changed)

        fmt_layout.addWidget(self.rb_png)
        fmt_layout.addWidget(self.rb_original)
        layout.addWidget(fmt_group)

        # --- 區塊 2：裁切（遮罩）底色 ---
        mask_group = QGroupBox("裁切（遮罩）底色", self)
        mask_group.setObjectName("SettingsGroupBox")
        mask_layout = QVBoxLayout(mask_group)
        mask_layout.setContentsMargins(12, 14, 12, 10)
        mask_layout.setSpacing(6)

        self.rb_transparent = QRadioButton("透明（全透明，僅 PNG 輸出可用）", mask_group)
        self.rb_solid = QRadioButton("實色", mask_group)
        self.mask_btn_group = QButtonGroup(self)
        self.mask_btn_group.addButton(self.rb_transparent)
        self.mask_btn_group.addButton(self.rb_solid)

        if self._mask_transparent:
            self.rb_transparent.setChecked(True)
        else:
            self.rb_solid.setChecked(True)

        self.rb_transparent.toggled.connect(self._sync_ui_state)
        self.rb_solid.toggled.connect(self._sync_ui_state)

        mask_layout.addWidget(self.rb_transparent)
        mask_layout.addWidget(self.rb_solid)

        # 實色控制列（色塊預覽 + Hex + 常用預設色 + 自訂選色按鈕）
        self.solid_controls = QFrame(mask_group)
        self.solid_controls.setObjectName("SolidColorRow")
        solid_row = QHBoxLayout(self.solid_controls)
        solid_row.setContentsMargins(22, 2, 0, 2)
        solid_row.setSpacing(8)

        self.color_preview = QLabel(self.solid_controls)
        self.color_preview.setFixedSize(24, 24)
        solid_row.addWidget(self.color_preview)

        self.lbl_color_hex = QLabel("", self.solid_controls)
        self.lbl_color_hex.setObjectName("SettingsHexLabel")
        self.lbl_color_hex.setFixedWidth(64)
        solid_row.addWidget(self.lbl_color_hex)

        # 常用預設色塊
        for hex_code, tooltip in MASK_COLOR_PRESETS:
            btn_preset = QPushButton("", self.solid_controls)
            btn_preset.setFixedSize(22, 22)
            btn_preset.setToolTip(f"{tooltip} ({hex_code.upper()})")
            btn_preset.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_preset.setStyleSheet(
                f"QPushButton {{ background-color: {hex_code}; border: 1.5px solid #64748b; border-radius: 4px; padding: 0px; }}"
                f"QPushButton:hover {{ border-color: #818cf8; }}"
            )
            btn_preset.clicked.connect(lambda _checked=False, hx=hex_code: self._select_solid_color(hx))
            solid_row.addWidget(btn_preset)

        solid_row.addStretch()

        self.btn_pick_color = QPushButton("選擇顏色...", self.solid_controls)
        self.btn_pick_color.setObjectName("SettingsPickColorButton")
        self.btn_pick_color.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pick_color.clicked.connect(self._on_pick_color_clicked)
        solid_row.addWidget(self.btn_pick_color)

        mask_layout.addWidget(self.solid_controls)

        hint_lbl = QLabel("變更底色僅套用於之後新增的遮罩，已套用的遮罩維持原底色。", mask_group)
        hint_lbl.setObjectName("SettingsHintLabel")
        hint_lbl.setWordWrap(True)
        mask_layout.addWidget(hint_lbl)

        layout.addWidget(mask_group)

        # --- 區塊 3：介面模式 ---
        mode_group = QGroupBox("介面模式", self)
        mode_group.setObjectName("SettingsGroupBox")
        mode_layout = QVBoxLayout(mode_group)
        mode_layout.setContentsMargins(12, 14, 12, 10)
        mode_layout.setSpacing(6)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(12)
        self.rb_ui_standard = QRadioButton("標準模式（高解析度／遠距）", mode_group)
        self.rb_ui_compact = QRadioButton("精簡模式（低解析度／大畫布）", mode_group)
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

        self.chk_low_res_prompt = QCheckBox("啟動時於低解析度螢幕提示切換精簡模式", mode_group)
        self.chk_low_res_prompt.setObjectName("SettingsCheckBox")
        self.chk_low_res_prompt.setStyleSheet("font-size: 12px; color: #cbd5e1;")
        self.chk_low_res_prompt.setChecked(not self._suppress_low_res_prompt)
        mode_layout.addWidget(self.chk_low_res_prompt)

        layout.addWidget(mode_group)

        # --- 底部按鈕列 ---
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        btn_layout.setSpacing(10)

        self.btn_cancel = QPushButton("取消", self)
        self.btn_cancel.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(self.btn_cancel)

        self.btn_ok = QPushButton("確定", self)
        self.btn_ok.setDefault(True)
        self.btn_ok.setStyleSheet("background-color: #4f46e5; border: 1px solid #6366f1;")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.clicked.connect(self.accept)
        btn_layout.addWidget(self.btn_ok)

        layout.addLayout(btn_layout)
        self._update_color_preview()

    def _on_format_changed(self):
        is_png = self.rb_png.isChecked()
        if not is_png and self.rb_transparent.isChecked():
            self.rb_solid.setChecked(True)
        self._sync_ui_state()

    def _sync_ui_state(self):
        is_png = self.rb_png.isChecked()
        self.rb_transparent.setEnabled(is_png)
        if not is_png:
            self.rb_transparent.setToolTip("僅 PNG 輸出支援透明底色")
        else:
            self.rb_transparent.setToolTip("")

    def _select_solid_color(self, color: QColor | str):
        c = QColor(color) if isinstance(color, str) else QColor(color)
        if not c.isValid():
            return
        c.setAlpha(255)
        self._selected_color = c
        self.rb_solid.setChecked(True)
        self._update_color_preview()

    def _on_pick_color_clicked(self):
        # 不開啟 ShowAlphaChannel，確保僅能選擇不透明實色
        color = QColorDialog.getColor(self._selected_color, self, "選擇遮罩底色")
        if color.isValid():
            self._select_solid_color(color)

    def _update_color_preview(self):
        hex_str = self._selected_color.name(QColor.NameFormat.HexRgb).upper()
        self.color_preview.setStyleSheet(
            f"background-color: {hex_str}; border: 1.5px solid #94a3b8; border-radius: 4px;"
        )
        self.lbl_color_hex.setText(hex_str)

    def get_settings(self) -> tuple[str, bool, str]:
        export_format = EXPORT_FORMAT_PNG if self.rb_png.isChecked() else EXPORT_FORMAT_ORIGINAL
        mask_transparent = (export_format == EXPORT_FORMAT_PNG) and self.rb_transparent.isChecked()
        mask_color = self._selected_color.name(QColor.NameFormat.HexRgb)
        return export_format, mask_transparent, mask_color

    def get_ui_settings(self) -> tuple[str, bool]:
        ui_mode = UI_MODE_COMPACT if self.rb_ui_compact.isChecked() else UI_MODE_STANDARD
        suppress_prompt = not self.chk_low_res_prompt.isChecked()
        return ui_mode, suppress_prompt
