"""Поля форм по компонентам макета: Input, Select, Search, Segmented control.

Поле показывает подпись сверху, пояснение снизу; ошибка проверки заменяет
пояснение красным текстом и подсвечивает рамку.
"""

from collections.abc import Sequence
from datetime import date

from PySide6.QtCore import QDate, QLocale, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QCalendarWidget,
    QComboBox,
    QDateEdit,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from app.core.ui.icons import pixmap
from app.core.ui.theme import set_role, theme
from app.core.ui.widgets import StatusPill, text


class _Field(QWidget):
    """Подпись, элемент ввода и пояснение/ошибка под ним."""

    def __init__(self, label: str, editor: QWidget, help_text: str = "", parent=None):
        super().__init__(parent)
        self.editor = editor
        self._help_text = help_text
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.label = text(label, "label")
        self.label.setVisible(bool(label))
        self.help = text(help_text, "help")
        self.help.setWordWrap(True)
        self.help.setVisible(bool(help_text))
        layout.addWidget(self.label)
        layout.addWidget(editor)
        layout.addWidget(self.help)

    def set_error(self, message: str | None) -> None:
        set_role(self.editor, "invalid", "true" if message else "false")
        set_role(self.help, "role", "error" if message else "help")
        self.help.setText(message or self._help_text)
        self.help.setVisible(bool(message or self._help_text))


class TextField(_Field):
    def __init__(
        self, label: str, placeholder: str = "", help_text: str = "", value: str = "", parent=None
    ):
        self.line = QLineEdit(value)
        self.line.setPlaceholderText(placeholder)
        self.line.textEdited.connect(lambda _text: self.set_error(None))
        super().__init__(label, self.line, help_text, parent)

    def value(self) -> str:
        return self.line.text()

    def set_value(self, value: str) -> None:
        self.line.setText(value)


class Select(QComboBox):
    """Компонент Select: список со стрелкой chevron-down из макета."""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        arrow = pixmap("chevron-down", theme().color("icon/secondary"), 16)
        painter.drawPixmap(self.width() - 28, (self.height() - 16) // 2, arrow)
        painter.end()


class ComboField(_Field):
    """Select с возможностью ввести свое значение (например, нового клиента)."""

    def __init__(self, label: str, options: Sequence[str] = (), placeholder: str = "", parent=None):
        self.combo = Select()
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.combo.addItems(list(options))
        self.combo.setCurrentIndex(-1)
        self.combo.lineEdit().setPlaceholderText(placeholder)
        super().__init__(label, self.combo, "", parent)

    def value(self) -> str:
        return self.combo.currentText()

    def set_value(self, value: str) -> None:
        self.combo.setCurrentText(value)


class SearchField(QLineEdit):
    """Компонент Search: поле с иконкой поиска слева."""

    def __init__(self, placeholder: str, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("search", True)
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)
        self._icon = QLabel(self)
        self._icon.setFixedSize(16, 16)
        theme().changed.connect(self._refresh)
        self._refresh()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._icon.move(12, (self.height() - 16) // 2)

    def _refresh(self) -> None:
        self._icon.setPixmap(pixmap("search", theme().color("icon/secondary"), 16))


class SegmentedControl(QFrame):
    """Компонент Segmented control: контейнер bg/muted, отступ 2, промежуток 2.
    Значения — ключи, подписи — текст сегментов."""

    changed = Signal(str)

    def __init__(
        self,
        options: Sequence[tuple[str, str]],
        value: str | None = None,
        compact: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("Segmented")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(2)
        self._group = QButtonGroup(self)
        self.buttons: dict[str, QPushButton] = {}
        for key, label in options:
            button = QPushButton(label)
            button.setProperty("segment", True)
            button.setProperty("compact", compact)
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, k=key: self._select(k))
            self._group.addButton(button)
            layout.addWidget(button)
            self.buttons[key] = button
        self.set_value(value if value is not None else options[0][0])

    def value(self) -> str:
        for key, button in self.buttons.items():
            if button.isChecked():
                return key
        raise LookupError("Сегмент не выбран")

    def set_value(self, key: str) -> None:
        self.buttons[key].setChecked(True)

    def set_label(self, key: str, label: str) -> None:
        self.buttons[key].setText(label)

    def _select(self, key: str) -> None:
        self.set_value(key)
        self.changed.emit(key)


class OptionCard(QFrame):
    """Компонент Option card: вариант ответа с переключателем, заголовком,
    пояснением и необязательной меткой («Рекомендуем»). Выбранная карточка —
    фон bg/brand-subtle и рамка border/brand."""

    selected = Signal()

    def __init__(self, title: str, caption: str = "", badge: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("OptionCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)
        self.radio = QRadioButton()
        self.radio.toggled.connect(self._sync)
        root.addWidget(self.radio, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        head = QHBoxLayout()
        self.title = text(title, "body-medium")
        head.addWidget(self.title, 1)
        if badge:
            head.addWidget(StatusPill(badge, "brand"), 0, Qt.AlignmentFlag.AlignTop)
        texts.addLayout(head)
        self.caption = text(caption, "body-secondary")
        self.caption.setWordWrap(True)
        self.caption.setVisible(bool(caption))
        texts.addWidget(self.caption)
        self.extra = QVBoxLayout()  # место для поля, которое нужно только этому варианту
        texts.addLayout(self.extra)
        root.addLayout(texts, 1)
        self._sync()

    def is_checked(self) -> bool:
        return self.radio.isChecked()

    def set_checked(self, checked: bool = True) -> None:
        self.radio.setChecked(checked)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_checked()
        super().mouseReleaseEvent(event)

    def _sync(self) -> None:
        set_role(self, "checked", "true" if self.radio.isChecked() else "false")
        if self.radio.isChecked():
            self.selected.emit()


RUSSIAN = QLocale(QLocale.Language.Russian, QLocale.Country.Russia)


class DateEdit(QDateEdit):
    """Поле даты как Select: значок календаря справа вместо системной стрелки."""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        icon = pixmap("calendar", theme().color("icon/secondary"), 16)
        painter.drawPixmap(self.width() - 28, (self.height() - 16) // 2, icon)
        painter.end()


class DateField(_Field):
    """Дата с календарем (П3 · 04в): будущие дни недоступны, неделя с понедельника,
    ввод с клавиатуры тоже работает."""

    changed = Signal()

    def __init__(self, label: str, value: date, latest: date | None = None, parent=None):
        self.edit = DateEdit()
        self.edit.setLocale(RUSSIAN)
        self.edit.setDisplayFormat("d MMMM yyyy")
        self.edit.setCalendarPopup(True)
        self.edit.setButtonSymbols(QDateEdit.ButtonSymbols.NoButtons)
        calendar = QCalendarWidget()
        calendar.setLocale(RUSSIAN)
        calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        calendar.setGridVisible(False)
        calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.edit.setCalendarWidget(calendar)
        if latest is not None:
            self.edit.setMaximumDate(QDate(latest.year, latest.month, latest.day))
        self.set_value(value)
        super().__init__(label, self.edit, "", parent)
        self.edit.dateChanged.connect(lambda _d: (self.set_error(None), self.changed.emit()))

    def value(self) -> date:
        return self.edit.date().toPython()

    def set_value(self, value: date) -> None:
        self.edit.setDate(QDate(value.year, value.month, value.day))


class TaskSelect(Select):
    """Выбор задачи: «Задача · Проект», значение — номер задачи."""

    def __init__(self, choices: Sequence[tuple[int, str]] = (), parent=None) -> None:
        super().__init__(parent)
        self.set_choices(choices)

    def set_choices(self, choices: Sequence[tuple[int, str]]) -> None:
        self.blockSignals(True)
        self.clear()
        for task_id, label in choices:
            self.addItem(label, task_id)
        self.blockSignals(False)

    def task_id(self) -> int | None:
        return self.currentData()

    def set_task_id(self, task_id: int) -> None:
        index = self.findData(task_id)
        if index >= 0:
            self.setCurrentIndex(index)


class Switch(QAbstractButton):
    """Компонент Switch: дорожка 32×18, бегунок 14. Включенный — bg/brand."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(32, 18)
        theme().changed.connect(self.update)

    def sizeHint(self) -> QSize:
        return QSize(32, 18)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        on = self.isChecked()
        painter.setBrush(QColor(theme().color("bg/brand" if on else "border/strong")))
        painter.drawRoundedRect(QRectF(self.rect()), 9, 9)
        painter.setBrush(QColor(theme().color("bg/app")))
        x = self.width() - 16 if on else 2
        painter.drawEllipse(QRectF(x, 2, 14, 14))
        painter.end()


class LabeledSwitch(QWidget):
    """Переключатель с подписью справа («Только восстановленное»)."""

    def __init__(self, label: str, parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.switch = Switch()
        layout.addWidget(self.switch)
        self.label = text(label, "body")
        layout.addWidget(self.label)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.switch.toggle()
        super().mouseReleaseEvent(event)
