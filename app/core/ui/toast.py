"""Компонент Toast: уведомление приложения поверх других окон.

Правила со страницы «Спецификации»: на Windows — снизу справа, на macOS — сверху
справа; скрывается через 8 с; не чаще раза в 30 мин (частоту ограничивает тот,
кто показывает уведомление). Окно не забирает фокус у текущей программы.
"""

import sys
from collections.abc import Callable

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.core.ui.controls import Button
from app.core.ui.icons import pixmap
from app.core.ui.widgets import text

TOAST_WIDTH = 400
TOAST_TIMEOUT_MS = 8_000
MARGIN = 16


def toast_position(size: QSize, available: QRect, platform: str = sys.platform) -> QPoint:
    x = available.right() - size.width() - MARGIN
    if platform == "darwin":
        return QPoint(x, available.top() + MARGIN)
    return QPoint(x, available.bottom() - size.height() - MARGIN)


class Toast(QWidget):
    def __init__(
        self, title: str, message: str, timeout_ms: int = TOAST_TIMEOUT_MS, parent=None
    ) -> None:
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        super().__init__(parent, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame(objectName="Toast")
        card.setFixedWidth(TOAST_WIDTH)
        outer.addWidget(card)
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 16, 16, 16)
        row.setSpacing(12)
        logo = QLabel()
        logo.setFixedSize(32, 32)
        logo.setPixmap(pixmap("logo", "", 32, 3.0))
        row.addWidget(logo, 0, Qt.AlignmentFlag.AlignTop)
        body = QVBoxLayout()
        body.setSpacing(4)
        self.title = text(title, "body-medium")
        self.title.setWordWrap(True)
        self.message = text(message, "body-secondary")
        self.message.setWordWrap(True)
        body.addWidget(self.title)
        body.addWidget(self.message)
        self.actions = QHBoxLayout()
        self.actions.setContentsMargins(0, 8, 0, 0)
        self.actions.setSpacing(8)
        body.addLayout(self.actions)
        row.addLayout(body, 1)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(timeout_ms)
        self._timer.timeout.connect(self.close)

    def add_action(self, label: str, callback: Callable[[], None], kind: str = "secondary"):
        button = Button(label, kind)
        button.clicked.connect(lambda: (self.close(), callback()))
        self.actions.addWidget(button)
        return button

    def popup(self) -> None:
        self.actions.addStretch(1)
        self.adjustSize()
        available = self.screen().availableGeometry()
        self.move(toast_position(self.sizeHint(), available))
        self.show()
        self._timer.start()

    def enterEvent(self, event) -> None:
        self._timer.stop()  # пока курсор над уведомлением, оно не исчезает
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._timer.start()
        super().leaveEvent(event)
