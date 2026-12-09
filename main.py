import sys
from src.bootstrap import ensure_dependencies


def main() -> int:
    if not ensure_dependencies():
        return 1

    from PyQt6.QtWidgets import QApplication
    from src.main_window import MainWindow

    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
