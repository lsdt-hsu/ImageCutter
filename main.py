import sys
from src.bootstrap import run_startup_dependency_check, show_startup_incompatible_error
from src.i18n import install_qt_translations, resolve_and_persist_language


def main() -> int:
    lang = resolve_and_persist_language()
    check_result = run_startup_dependency_check()
    if not check_result.should_launch:
        return 1

    try:
        from PyQt6.QtWidgets import QApplication
        from src.main_window import MainWindow

        app = QApplication(sys.argv)
        install_qt_translations(app, lang)
        window = MainWindow()
        window.show()
    except (ImportError, AttributeError, RuntimeError) as exc:
        if check_result.forced_required_mismatches:
            show_startup_incompatible_error(check_result.forced_required_mismatches, exc)
            return 1
        raise

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
