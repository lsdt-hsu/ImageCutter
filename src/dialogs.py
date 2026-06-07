from PyQt6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel
from PyQt6.QtCore import Qt


class CropConfirmDialog(QDialog):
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

        label = QLabel("確定裁切？", self)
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
            # 若目前有 Focus 在對話框內的任一按鈕，則按下 Enter/Return 直接觸發點擊該按鈕
            if focused in (self.btn_ok, self.btn_not_ready, self.btn_abandon):
                focused.click()
                event.accept()
                return
            else:
                # 預設點擊確定按鈕
                self.btn_ok.click()
                event.accept()
                return
        elif event.key() == Qt.Key.Key_Left:
            # 左鍵向左循環切換 Focus
            buttons = [self.btn_ok, self.btn_not_ready, self.btn_abandon]
            if focused in buttons:
                idx = buttons.index(focused)
                next_idx = (idx - 1) % len(buttons)
                buttons[next_idx].setFocus()
            else:
                self.btn_ok.setFocus()
            event.accept()
            return
        elif event.key() == Qt.Key.Key_Right:
            # 右鍵向右循環切換 Focus
            buttons = [self.btn_ok, self.btn_not_ready, self.btn_abandon]
            if focused in buttons:
                idx = buttons.index(focused)
                next_idx = (idx + 1) % len(buttons)
                buttons[next_idx].setFocus()
            else:
                self.btn_ok.setFocus()
            event.accept()
            return

        if event.key() == Qt.Key.Key_Escape:
            self.result_code = 'not_ready'
            self.reject()
        else:
            super().keyPressEvent(event)


class RectMaskConfirmDialog(QDialog):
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

        label = QLabel("確定塗白區域？", self)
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
            # 若目前有 Focus 在對話框內的任一按鈕，則按下 Enter/Return 直接觸發點擊該按鈕
            if focused in (self.btn_ok, self.btn_not_ready, self.btn_abandon):
                focused.click()
                event.accept()
                return
            else:
                # 預設點擊確定按鈕
                self.btn_ok.click()
                event.accept()
                return
        elif event.key() == Qt.Key.Key_Left:
            # 左鍵向左循環切換 Focus
            buttons = [self.btn_ok, self.btn_not_ready, self.btn_abandon]
            if focused in buttons:
                idx = buttons.index(focused)
                next_idx = (idx - 1) % len(buttons)
                buttons[next_idx].setFocus()
            else:
                self.btn_ok.setFocus()
            event.accept()
            return
        elif event.key() == Qt.Key.Key_Right:
            # 右鍵向右循環切換 Focus
            buttons = [self.btn_ok, self.btn_not_ready, self.btn_abandon]
            if focused in buttons:
                idx = buttons.index(focused)
                next_idx = (idx + 1) % len(buttons)
                buttons[next_idx].setFocus()
            else:
                self.btn_ok.setFocus()
            event.accept()
            return

        if event.key() == Qt.Key.Key_Escape:
            self.result_code = 'not_ready'
            self.reject()
        else:
            super().keyPressEvent(event)


class ClearAllCropsConfirmDialog(QDialog):
    """
    「放棄所有剪裁」的二次確認對話框。
    設計要求：
    - 預設焦點 Focus 與 Default 均設為「是 (放棄)」。
    - 支援使用左右方向鍵在「是」與「否」按鈕之間循環切換焦點。
    - 按下 Enter 鍵觸發當前 Focused 按鈕，無 Focus 時預設觸發「是」。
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

        label = QLabel("確定要放棄所有剪裁區域？", self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet("font-size: 14px; font-weight: bold; color: #ffffff;")
        layout.addWidget(label)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(20)

        # 否 (保留) 按鈕
        self.btn_no = QPushButton("否 (保留)", self)
        self.btn_no.setStyleSheet("background-color: #4b5563; border: 1px solid #6b7280;")
        self.btn_no.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_no.clicked.connect(self.on_no_clicked)
        btn_layout.addWidget(self.btn_no)

        # 是 (放棄) 按鈕 - 預設選取
        self.btn_yes = QPushButton("是 (放棄)", self)
        self.btn_yes.setDefault(True)
        self.btn_yes.setStyleSheet("background-color: #ef4444; border: 1px solid #f87171;")
        self.btn_yes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_yes.clicked.connect(self.on_yes_clicked)
        btn_layout.addWidget(self.btn_yes)

        layout.addLayout(btn_layout)

        # 預設將焦點 Focus 設在「是」上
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
            # 若目前有 Focus 在對話框內的任一按鈕，則按下 Enter 直接觸發點擊該按鈕
            if focused in (self.btn_yes, self.btn_no):
                focused.click()
                event.accept()
                return
            else:
                # 預設執行「是 (放棄)」
                self.btn_yes.click()
                event.accept()
                return
        elif event.key() == Qt.Key.Key_Left:
            # 左右方向鍵循環切換 Focus
            buttons = [self.btn_yes, self.btn_no]
            if focused in buttons:
                idx = buttons.index(focused)
                next_idx = (idx - 1) % len(buttons)
                buttons[next_idx].setFocus()
            else:
                self.btn_yes.setFocus()
            event.accept()
            return
        elif event.key() == Qt.Key.Key_Right:
            # 左右方向鍵循環切換 Focus
            buttons = [self.btn_yes, self.btn_no]
            if focused in buttons:
                idx = buttons.index(focused)
                next_idx = (idx + 1) % len(buttons)
                buttons[next_idx].setFocus()
            else:
                self.btn_yes.setFocus()
            event.accept()
            return

        if event.key() == Qt.Key.Key_Escape:
            # ESC 鍵固定對應「否」，觸發點擊「否 (保留)」按鈕
            self.btn_no.click()
            event.accept()
            return

        super().keyPressEvent(event)
