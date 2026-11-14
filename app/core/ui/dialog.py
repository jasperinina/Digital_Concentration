"""Диалог поверх окна: затемнение Scrim 36 % на все окно и карточка по центру.
Выглядит одинаково на Windows и macOS (рамку системы не используем).

Структура карточки по макетам: шапка (иконка в круге 40, заголовок Title 20,
подзаголовок, крестик), содержимое с отступами 24, подвал bg/subtle с кнопками:
слева — второстепенные, справа — основные. Ширина: 520 — простые вопросы,
560 — экспорт, 640 — правка записи и подтверждения.
"""

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QColor, QKeyEvent, QPainter
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.core.ui.controls import Button
from app.core.ui.icons import pixmap
from app.core.ui.theme import theme
from app.core.ui.widgets import IconButton, text

DIALOG_ICON_TOKENS = {"brand": "icon/brand", "danger": "icon/danger", "warning": "icon/warning"}


def _scrim_color(value: str) -> QColor:
    if value.startswith("rgba("):
        r, g, b, a = (int(part) for part in value[5:-1].split(","))
        return QColor(r, g, b, a)
    return QColor(value)


class _FitScrollArea(QScrollArea):
    """Прокрутка, которая хочет быть ровно по содержимому: пока диалог помещается
    в окно, полосы прокрутки нет; выше окна — карточку ограничивает maximumHeight."""

    def sizeHint(self) -> QSize:
        widget = self.widget()
        if widget is None:
            return super().sizeHint()
        hint = widget.sizeHint()
        return QSize(hint.width(), hint.height() + 2 * self.frameWidth())

    def minimumSizeHint(self) -> QSize:
        return QSize(super().minimumSizeHint().width(), 120)


class ModalDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        subtitle: str = "",
        icon: str | None = None,
        tone: str = "brand",
        width: int = 640,
        scrollable: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.card = QFrame(objectName="DialogCard")
        self.card.setFixedWidth(width)
        row.addWidget(self.card)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)

        content = QWidget()
        self.body = QVBoxLayout(content)
        self.body.setContentsMargins(24, 24, 24, 24)
        self.body.setSpacing(20)
        self.body.addLayout(self._header(title, subtitle, icon, tone))
        self._scroll: QScrollArea | None = None
        if scrollable:
            # длинный диалог (правка записи с пересечением) не выходит за окно:
            # содержимое прокручивается, подвал с кнопками всегда виден
            scroll = _FitScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(content)
            card_layout.addWidget(scroll)
            self._scroll = scroll
        else:
            card_layout.addWidget(content)

        footer = QFrame(objectName="DialogFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(24, 16, 24, 16)
        footer_layout.setSpacing(8)
        self.footer_start = QHBoxLayout()
        self.footer_start.setSpacing(8)
        self.footer_end = QHBoxLayout()
        self.footer_end.setSpacing(8)
        footer_layout.addLayout(self.footer_start)
        footer_layout.addStretch(1)
        footer_layout.addLayout(self.footer_end)
        card_layout.addWidget(footer)

        if parent is not None:
            self._follow(parent.window())

    def _header(self, title: str, subtitle: str, icon: str | None, tone: str) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(16)
        if icon:
            circle = QFrame()
            circle.setProperty("dialogIcon", tone)
            circle.setFixedSize(40, 40)
            circle_layout = QHBoxLayout(circle)
            circle_layout.setContentsMargins(10, 10, 10, 10)
            glyph = QLabel()
            glyph.setPixmap(pixmap(icon, theme().color(DIALOG_ICON_TOKENS[tone]), 20))
            circle_layout.addWidget(glyph)
            header.addWidget(circle)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title_label = text(title, "title")
        self.title_label.setWordWrap(True)
        titles.addWidget(self.title_label)
        self.subtitle_label = text(subtitle, "body-secondary")
        self.subtitle_label.setVisible(bool(subtitle))
        titles.addWidget(self.subtitle_label)
        header.addLayout(titles, 1)
        close = IconButton("x", "Закрыть")
        close.clicked.connect(self.reject)
        header.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        return header

    # --- затемнение на все окно ---

    def _follow(self, window: QWidget) -> None:
        self._window = window
        self.setGeometry(window.geometry())
        self.card.setMaximumHeight(max(window.height() - 48, 320))
        window.installEventFilter(self)

    def content_changed(self) -> None:
        """Содержимое выросло или уменьшилось — пересчитать высоту карточки."""
        if self._scroll is not None:
            self._scroll.updateGeometry()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is getattr(self, "_window", None) and event.type() in (
            QEvent.Type.Move,
            QEvent.Type.Resize,
        ):
            self.setGeometry(self._window.geometry())
            self.card.setMaximumHeight(max(self._window.height() - 48, 320))
        return super().eventFilter(watched, event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), _scrim_color(theme().color("bg/scrim")))
        painter.end()

    def mousePressEvent(self, event) -> None:
        # щелчок по затемнению вне карточки закрывает диалог, как Esc
        if not self.card.geometry().contains(event.position().toPoint()):
            self.reject()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.submit()
            return
        super().keyPressEvent(event)

    def submit(self) -> None:
        """Основное действие (Enter). Наследник проверяет данные и вызывает accept."""
        self.accept()

    def done(self, result: int) -> None:
        window = getattr(self, "_window", None)
        if window is not None:
            window.removeEventFilter(self)
        super().done(result)


class MessageDialog(ModalDialog):
    """Короткое сообщение с одной кнопкой (например, почему действие недоступно)."""

    def __init__(self, parent: QWidget | None, title: str, message: str) -> None:
        super().__init__(parent, title, icon="info", tone="warning", width=520)
        label = text(message, "body-secondary")
        label.setWordWrap(True)
        self.body.addWidget(label)
        ok = Button("Понятно", "primary")
        ok.clicked.connect(self.accept)
        self.footer_end.addWidget(ok)
