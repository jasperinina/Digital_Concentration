"""Общие виджеты по компонентам макета (страница «Компоненты» в Figma)."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.core.ui.icons import pixmap
from app.core.ui.theme import set_role, theme


def text(value: str = "", role: str = "body") -> QLabel:
    """Надпись с текстовым стилем макета (роли — TEXT_ROLES в theme.py)."""
    label = QLabel(value)
    label.setProperty("role", role)
    return label


class StatusPill(QFrame):
    """Компонент Status: точка и подпись на цветной плашке. Тон: neutral, positive,
    warning, brand. Учет и сбор активности — всегда отдельными индикаторами (H06)."""

    def __init__(self, label: str = "", tone: str = "neutral", parent: QWidget | None = None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        # высота 24 и радиус 12 — ровно половина: больший радиус Qt не рисует вовсе
        self.setFixedHeight(24)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(6)
        self._dot = QFrame(objectName="StatusDot")
        self._dot.setFixedSize(8, 8)
        self._label = text(label)
        layout.addWidget(self._dot)
        layout.addWidget(self._label)
        self.set_state(label, tone)

    def set_state(self, label: str, tone: str) -> None:
        self._label.setText(label)
        set_role(self, "status", tone)
        set_role(self._label, "role", f"status-{tone}")
        # цвет точки задан правилом по свойству родителя — его нужно пересчитать явно
        self._dot.style().unpolish(self._dot)
        self._dot.style().polish(self._dot)

    def label(self) -> str:
        return self._label.text()

    def tone(self) -> str:
        return self.property("status")


class IconButton(QToolButton):
    """Компонент Icon button: 28×28, иконка 16, цвет icon/secondary."""

    def __init__(self, icon_name: str, tooltip: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("iconButton", True)
        self.setFixedSize(28, 28)
        self.setIconSize(QSize(16, 16))
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._icon_name = icon_name
        theme().changed.connect(self._refresh)
        self._refresh()

    def set_icon_name(self, name: str, tooltip: str) -> None:
        self._icon_name = name
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self._refresh()

    def icon_name(self) -> str:
        return self._icon_name

    def _refresh(self) -> None:
        self.setIcon(pixmap(self._icon_name, theme().color("icon/secondary"), 16))


class NavItem(QPushButton):
    """Компонент Nav item: иконка 18 и подпись через 12 px, отступы 8/12, скругление 8.
    Выбранный пункт — фон bg/brand-muted, иконка и текст брендового цвета."""

    def __init__(self, key: str, title: str, icon_name: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.key = key
        self.icon_name = icon_name
        self.setProperty("nav", True)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(title)
        self.setFixedHeight(36)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(12)
        self._icon = QLabel()
        self._icon.setFixedSize(18, 18)
        self._title = text(title, "nav")
        for child in (self._icon, self._title):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(child)
        layout.addStretch(1)

        self.toggled.connect(self._refresh)
        theme().changed.connect(self._refresh)
        self._refresh()

    def title(self) -> str:
        return self._title.text()

    def _refresh(self) -> None:
        active = self.isChecked()
        set_role(self._title, "role", "nav-active" if active else "nav")
        token = "icon/brand" if active else "icon/secondary"
        self._icon.setPixmap(pixmap(self.icon_name, theme().color(token), 18))


class Page(QWidget):
    """Каркас раздела: верхняя панель с заголовком (Display 28) и подзаголовком,
    под ней содержимое. Отступы 32 px, как в макетах главного окна."""

    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 24, 32, 24)
        root.setSpacing(16)

        header = QVBoxLayout()
        header.setSpacing(6)
        self.header = header  # заголовок и строка мета под ним
        self.title_label = text(title, "display")
        self.subtitle_label = text(subtitle, "body-secondary")
        self.subtitle_label.setVisible(bool(subtitle))
        header.addWidget(self.title_label)
        header.addWidget(self.subtitle_label)

        self.top_bar = QHBoxLayout()
        self.top_bar.addLayout(header, 1)
        root.addLayout(self.top_bar)

        self.body = QVBoxLayout()
        self.body.setSpacing(16)
        root.addLayout(self.body, 1)


class EmptyState(QWidget):
    """Пустое состояние: заголовок и пояснение по центру."""

    def __init__(self, title: str, caption: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        self.title_label = text(title, "heading")
        self.caption_label = text(caption, "body-secondary")
        for label in (self.title_label, self.caption_label):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addStretch(1)

    def set_text(self, title: str, caption: str = "") -> None:
        self.title_label.setText(title)
        self.caption_label.setText(caption)
