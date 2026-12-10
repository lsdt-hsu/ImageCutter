import sys
from src.bootstrap import ensure_dependencies
from src.i18n import install_qt_translations, resolve_and_persist_language


def main() -> int:
    lang = resolve_and_persist_language()
    if not ensure_dependencies():
        return 1

    from PyQt6.QtWidgets import QApplication
    from src.main_window import MainWindow

    app = QApplication(sys.argv)
    install_qt_translations(app, lang)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
