import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from app.core.db import default_db_path, init_db
from app.core.main_window import APP_TITLE, MainWindow
from app.core.ui.theme import theme
from app.focus.domain.errors import FocusError
from app.focus.startup import acquire_app_lock, prepare_focus


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("NormDev")
    theme().install(app)

    try:
        instance_lock = acquire_app_lock()
    except FocusError as exc:
        QMessageBox.warning(None, APP_TITLE, str(exc))
        return 1

    try:
        try:
            session_factory = init_db()
        except Exception as exc:  # без БД приложение работать не может
            QMessageBox.critical(
                None, APP_TITLE, f"Не удалось открыть базу данных:\n{default_db_path()}\n\n{exc}"
            )
            return 1

        focus = prepare_focus(session_factory)
        window = MainWindow(session_factory, focus=focus)
        if focus.error:
            window.sidebar.select("focus")
        window.show()
        return app.exec()
    finally:
        instance_lock.unlock()


if __name__ == "__main__":
    sys.exit(main())
