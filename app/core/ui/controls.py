"""Кнопки, карточки, заметки и шкала прогресса по компонентам макета."""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.ui.icons import pixmap
from app.core.ui.theme import set_role, theme
from app.core.ui.widgets import text

# вид кнопки → токен цвета иконки (как цвет подписи, правило из CLAUDE.md)
BUTTON_ICON_TOKENS = {
    "primary": "icon/on-brand",
    "danger": "icon/on-brand",
    "secondary": "icon/primary",
    "ghost": "icon/primary",
}


class Button(QPushButton):
    """Компонент Button. Primary — одно главное действие на экране, Secondary —
    остальные, Ghost — второстепенные, Danger — удаление."""

    def __init__(
        self, label: str, kind: str = "secondary", icon: str | None = None, parent=None
    ) -> None:
        # QSS не задает отступ между иконкой и подписью: 6 px из макета дает пробел
        super().__init__(f" {label}" if icon else label, parent)
        self.label = label
        self.setProperty("kind", kind)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(16, 16))
        self._icon_name = icon
        theme().changed.connect(self._refresh)
        self._refresh()

    def set_content(self, label: str, icon: str | None = None) -> None:
        """Сменить подпись и иконку (например, «Пауза» ↔ «Продолжить»)."""
        self.label = label
        self._icon_name = icon
        self.setText(f" {label}" if icon else label)
        if not icon:
            self.setIcon(QIcon())
        self._refresh()

    def set_kind(self, kind: str) -> None:
        set_role(self, "kind", kind)
        self._refresh()

    def _refresh(self) -> None:
        if self._icon_name:
            token = BUTTON_ICON_TOKENS[self.property("kind")]
            self.setIcon(pixmap(self._icon_name, theme().color(token), 16))


class Card(QFrame):
    """Белая карточка с рамкой border/default и скруглением 12."""

    def __init__(self, parent: QWidget | None = None, padding: int = 20) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(padding, padding, padding, padding)
        self.body.setSpacing(12)


class Note(QFrame):
    """Компонент Note: иконка info и текст на мягком фоне. Тон info или warning.
    Текст — text/primary (серый текст на цветном фоне не используем)."""

    ICON_TOKENS = {"info": "icon/secondary", "warning": "icon/warning"}

    def __init__(
        self, message: str, tone: str = "info", parent: QWidget | None = None, icon: str = "info"
    ):
        super().__init__(parent)
        self.setProperty("note", tone)
        self._icon_name = icon
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)
        self._icon = QLabel()
        self._icon.setFixedSize(18, 20)  # иконка у первой строки, а не по центру текста
        self._icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.label = text(message, "body")
        self.label.setWordWrap(True)
        layout.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.label, 1)
        self._tone = tone
        theme().changed.connect(self._refresh)
        self._refresh()

    def _refresh(self) -> None:
        token = self.ICON_TOKENS[self._tone]
        self._icon.setPixmap(pixmap(self._icon_name, theme().color(token), 18))


class ProgressBar(QWidget):
    """Шкала прогресса высотой 6: фон bg/muted, заполнение bg/brand,
    при перерасходе (больше 100 %) — bg/danger на всю ширину."""

    def __init__(self, width: int | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(6)
        if width:
            self.setFixedWidth(width)
        else:
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._percent = 0
        self._color_token: str | None = None
        theme().changed.connect(self.update)

    def set_color(self, token: str | None) -> None:
        """Цвет заполнения вместо bg/brand (например, цвет проекта project/teal)."""
        self._color_token = token
        self.update()

    def set_percent(self, percent: int | None) -> None:
        self._percent = percent or 0
        self.update()

    def percent(self) -> int:
        return self._percent

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect = QRectF(self.rect())
        radius = rect.height() / 2
        painter.setBrush(QColor(theme().color("bg/muted")))
        painter.drawRoundedRect(rect, radius, radius)
        if self._percent > 0:
            over = self._percent > 100
            fill = QRectF(rect)
            fill.setWidth(max(rect.width() * min(self._percent, 100) / 100, rect.height()))
            path = QPainterPath()
            path.addRoundedRect(fill, radius, radius)
            token = "bg/danger" if over else (self._color_token or "bg/brand")
            painter.fillPath(path, QColor(theme().color(token)))
        painter.end()
