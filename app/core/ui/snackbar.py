"""Компонент Snackbar: короткое сообщение внизу окна по центру для отменяемых
действий (правило со страницы «Спецификации»: 5 с, внизу по центру). Пример —
«Запись «Созвон с клиентом» удалена · Отменить» (П3 · 07).

Плашка — дочерний виджет окна: остается в окне и не перехватывает фокус. Новая
плашка заменяет предыдущую.
"""

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, QWidget

from app.core.ui.icons import pixmap
from app.core.ui.theme import theme
from app.core.ui.widgets import text

SNACKBAR_TIMEOUT_MS = 5_000
BOTTOM_MARGIN = 88  # над нижней строкой раздела («Подтвердить день»)


class Snackbar(QFrame):
    def __init__(
        self,
        window: QWidget,
        message: str,
        action_label: str | None = None,
        on_action: Callable[[], None] | None = None,
        timeout_ms: int = SNACKBAR_TIMEOUT_MS,
    ) -> None:
        previous = window.findChild(Snackbar, options=Qt.FindChildOption.FindDirectChildrenOnly)
        if previous is not None:
            previous.dismiss()
        super().__init__(window)
        self.setObjectName("Snackbar")
        self._window = window
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 10, 10)
        layout.setSpacing(12)
        icon = QLabel()
        icon.setFixedSize(16, 16)
        icon.setPixmap(pixmap("check", theme().color("icon/inverse-positive"), 16))
        layout.addWidget(icon)
        self.message = text(message, "body-inverse")
        layout.addWidget(self.message)
        self.action_button: QPushButton | None = None
        if action_label and on_action is not None:
            button = QPushButton(action_label)
            button.setProperty("snackbarAction", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda: (self.dismiss(), on_action()))
            layout.addWidget(button)
            self.action_button = button
        close = QToolButton()
        close.setProperty("snackbarClose", True)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setIcon(pixmap("x", theme().color("icon/inverse"), 14))
        close.setToolTip("Закрыть")
        close.clicked.connect(self.dismiss)
        layout.addWidget(close)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(timeout_ms)
        self._timer.timeout.connect(self.dismiss)
        window.installEventFilter(self)

    def popup(self) -> None:
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        self._timer.start()

    def dismiss(self) -> None:
        self._timer.stop()
        self._window.removeEventFilter(self)
        self.hide()
        self.deleteLater()

    def _place(self) -> None:
        x = (self._window.width() - self.width()) // 2
        self.move(x, self._window.height() - self.height() - BOTTOM_MARGIN)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._window and event.type() == QEvent.Type.Resize:
            self._place()
        return super().eventFilter(watched, event)

    def enterEvent(self, event) -> None:
        self._timer.stop()  # пока курсор над плашкой, она не исчезает
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._timer.start()
        super().leaveEvent(event)
