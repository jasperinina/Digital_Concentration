"""Контекстное меню (компонент Menu): пункты с иконкой, подписью и сочетанием клавиш,
разделитель, пункт Danger для удаления."""

from collections.abc import Callable

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QWidget, QWidgetAction

from app.core.ui.icons import pixmap
from app.core.ui.theme import set_role, theme
from app.core.ui.widgets import text


class _MenuItem(QWidget):
    def __init__(self, label: str, icon: str | None, shortcut: str, danger: bool, menu: QMenu):
        super().__init__()
        self.setObjectName("MenuItem")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedSize(220, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._menu = menu
        self.callback: Callable[[], None] | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(8)
        icon_label = QLabel()
        icon_label.setFixedSize(16, 16)
        if icon:
            token = "icon/danger" if danger else "icon/primary"
            icon_label.setPixmap(pixmap(icon, theme().color(token), 16))
        layout.addWidget(icon_label)
        self.label = text(label, "menu-danger" if danger else "menu")
        layout.addWidget(self.label, 1)
        if shortcut:
            layout.addWidget(text(shortcut, "caption"))

    def enterEvent(self, event) -> None:
        set_role(self, "hovered", "true")
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        set_role(self, "hovered", "false")
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._menu.close()
            if self.callback is not None:
                self.callback()
        super().mouseReleaseEvent(event)


class PopupMenu(QMenu):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # прозрачные углы окна меню: скругление и рамку рисует QSS
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.items: dict[str, _MenuItem] = {}

    def add_item(
        self,
        label: str,
        callback: Callable[[], None],
        icon: str | None = None,
        shortcut: str = "",
        danger: bool = False,
    ) -> None:
        item = _MenuItem(label, icon, shortcut, danger, self)
        item.callback = callback
        action = QWidgetAction(self)
        action.setDefaultWidget(item)
        action.setText(label)
        action.triggered.connect(callback)
        self.addAction(action)
        self.items[label] = item

    def trigger(self, label: str) -> None:
        """Выбор пункта по подписи (для тестов и горячих клавиш)."""
        callback = self.items[label].callback
        if callback is not None:
            callback()

    def show_below(self, widget: QWidget) -> None:
        """Открывает меню под виджетом, выравнивая по его правому краю."""
        self.adjustSize()
        point = widget.mapToGlobal(
            QPoint(widget.width() - self.sizeHint().width(), widget.height())
        )
        self.popup(point)
