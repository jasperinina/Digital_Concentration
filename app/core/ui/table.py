"""Таблица из макетов: карточка с заголовком столбцов и строками, разделенными
линией. Строки — обычные виджеты (а не QTableView): ячейки содержат индикаторы,
шкалы и кнопки, и так проще повторить макет один в один.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QEnterEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.ui.theme import set_role
from app.core.ui.widgets import EmptyState, text


@dataclass(frozen=True)
class Column:
    title: str
    width: int | None = None  # None — столбец растягивается
    align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft


class TableRow(QFrame):
    """Строка таблицы: подсветка при наведении, щелчок — activated."""

    activated = Signal()

    def __init__(self, columns: Sequence[Column], cells: Sequence[QWidget], padding: int = 12):
        super().__init__()
        self.setProperty("tableRow", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(padding, padding, padding, padding)
        layout.setSpacing(12)
        for column, cell in zip(columns, cells, strict=True):
            _place(layout, column, cell)

    def enterEvent(self, event: QEnterEvent) -> None:
        set_role(self, "hovered", "true")
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        set_role(self, "hovered", "false")
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.activated.emit()
        super().mouseReleaseEvent(event)


class Table(QFrame):
    """Карточка-таблица. set_rows принимает уже построенные строки."""

    def __init__(
        self,
        columns: Sequence[Column],
        empty_title: str = "",
        empty_caption: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.columns = list(columns)
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(0)

        header = QFrame(objectName="TableHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 8, 12, 8)
        header_layout.setSpacing(12)
        self._header_labels = []
        for column in self.columns:
            label = text(column.title, "column")
            self._header_labels.append(label)
            _place(header_layout, column, label)
        root.addWidget(header)

        self._rows_host = QWidget()
        self._rows = QVBoxLayout(self._rows_host)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(0)
        self._rows.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self._rows_host)
        root.addWidget(scroll, 1)
        self._scroll = scroll

        self._empty = EmptyState(empty_title, empty_caption)
        self._empty.setVisible(False)
        root.addWidget(self._empty, 1)

    def set_rows(self, rows: Sequence[QWidget]) -> None:
        while self._rows.count() > 1:
            item = self._rows.takeAt(0)
            if item.widget():
                # скрыть сразу: иначе до удаления старая строка рисуется под новой
                item.widget().hide()
                item.widget().deleteLater()
        for index, row in enumerate(rows):
            self._rows.insertWidget(index, row)
        empty = not rows
        self._empty.setVisible(empty)
        self._scroll.setVisible(not empty)

    def set_column_title(self, index: int, title: str) -> None:
        self._header_labels[index].setText(title)

    def set_empty_text(self, title: str, caption: str = "") -> None:
        self._empty.set_text(title, caption)

    def is_empty(self) -> bool:
        return self._empty.isVisibleTo(self)

    def rows(self) -> list[QWidget]:
        return [
            self._rows.itemAt(i).widget()
            for i in range(self._rows.count())
            if self._rows.itemAt(i).widget() is not None
        ]

    def row(self, cells: Sequence[QWidget], on_activate: Callable[[], None] | None = None):
        row = TableRow(self.columns, cells)
        if on_activate is not None:
            row.activated.connect(on_activate)
        return row


def _place(layout: QHBoxLayout, column: Column, widget: QWidget) -> None:
    holder = QWidget()
    holder_layout = QHBoxLayout(holder)
    holder_layout.setContentsMargins(0, 0, 0, 0)
    holder_layout.addWidget(widget, 0 if column.width else 1, column.align)
    if column.width is not None:
        holder.setFixedWidth(column.width)
        layout.addWidget(holder)
    else:
        holder.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(holder, 1)
