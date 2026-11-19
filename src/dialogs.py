from PyQt6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel
from PyQt6.QtCore import Qt


class CropConfirmDialog(QDialog):
    """「一刀切」確認對話框（確定 / 還沒好 / 放棄）"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("確認")
        self.setFixedSize(320, 130)
        self.result_code = None  # 'ok', 'not_ready', 'abandon'

        self.setModal(True)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        label = QLabel("確定一刀切？", self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet("font-size: 14px; font-weight: bold; color: #ffffff;")
        layout.addWidget(label)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self.btn_ok = QPushButton("確定", self)
        self.btn_ok.setDefault(True)
        self.btn_ok.setStyleSheet("background-color: #10b981; border: 1px solid #34d399;")
        self.btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ok.clicked.connect(self.on_ok_clicked)
        btn_layout.addWidget(self.btn_ok)

        self.btn_not_ready = QPushButton("還沒好", self)
        self.btn_not_ready.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_not_ready.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_not_ready.clicked.connect(self.on_not_ready_clicked)
        btn_layout.addWidget(self.btn_not_ready)

        self.btn_abandon = QPushButton("放棄", self)
        self.btn_abandon.setStyleSheet("background-color: #ef4444; border: 1px solid #f87171;")
        self.btn_abandon.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_abandon.clicked.connect(self.on_abandon_clicked)
        btn_layout.addWidget(self.btn_abandon)

        layout.addLayout(btn_layout)

        # 預設將 Focus 設在確定按鈕上
        self.btn_ok.setFocus()

    def on_ok_clicked(self):
        self.result_code = 'ok'
        self.accept()

    def on_not_ready_clicked(self):
        self.result_code = 'not_ready'
        self.reject()

    def on_abandon_clicked(self):
        self.result_code = 'abandon'
        self.reject()

    def keyPressEvent(self, event):
        focused = self.focusWidget()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if focused in (self.btn_ok, self.btn_not_ready, self.btn_abandon):
                focused.click()
                event.accept()
                return
            else:
                self.btn_ok.click()
                event.accept()
                return
        elif event.key() == Qt.Key.Key_Left:
            buttons = [self.btn_ok, self.btn_not_ready, self.btn_abandon]
            if focused in buttons:
                idx = buttons.index(focused)
                buttons[(idx - 1) % len(buttons)].setFocus()
            else:
                self.btn_ok.setFocus()
            event.accept()
            return
        elif event.key() == Qt.Key.Key_Right:
            buttons = [self.btn_ok, self.btn_not_ready, self.btn_abandon]
            if focused in buttons:
                idx = buttons.index(focused)
                buttons[(idx + 1) % len(buttons)].setFocus()
            else:
                self.btn_ok.setFocus()
            event.accept()
            return

        if event.key() == Qt.Key.Key_Escape:
            self.result_code = 'not_ready'
            self.reject()
        else:
            super().keyPressEvent(event)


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
