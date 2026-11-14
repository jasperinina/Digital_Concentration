"""История · день (П3 · 01, 01в, 06, 07): места для проверки, шкала дня и список
записей с пропусками между ними.

Строка записи: время, задача и проект, пометка («Измерено», «Вручную», «Оценка»),
длительность, карандаш и меню «…». Правый щелчок открывает то же меню. Клавиши на
выбранной строке: Enter — изменить, S — разделить, R — переназначить, Ctrl+D —
дублировать, Delete — удалить.
"""

import sys
from datetime import date, tzinfo

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from app.core.ui.controls import Button, Card, Note
from app.core.ui.icons import pixmap
from app.core.ui.menu import PopupMenu
from app.core.ui.theme import set_role, theme
from app.core.ui.widgets import IconButton, StatusPill, text
from app.timetracking.day import Segment
from app.timetracking.formatting import format_duration, time_range
from app.timetracking.history import DayReview, DayStatus, EntryRow
from app.timetracking.intervals import day_period
from app.timetracking.ui.history.actions import HistoryActions
from app.timetracking.ui.history.presenters import issues_text, row_caption, source_label
from app.timetracking.ui.today.timeline import DayTimeline, legend

DUPLICATE_SHORTCUT = "⌘D" if sys.platform == "darwin" else "Ctrl+D"


class EntryRowWidget(QFrame):
    """Строка списка записей: запись или пропуск."""

    def __init__(
        self,
        actions: HistoryActions,
        day: date,
        tz: tzinfo,
        row: EntryRow | None = None,
        gap: Segment | None = None,
    ) -> None:
        super().__init__()
        self._actions, self._day, self.row, self.gap = actions, day, row, gap
        kind = "gap" if gap is not None else ("long" if row.is_long else "entry")
        self.setProperty("historyRow", kind)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if row else Qt.FocusPolicy.NoFocus)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(12)

        start, end = (gap.started_at, gap.ended_at) if gap else (row.started_at, row.ended_at)
        span = text(time_range(start, end, tz), "body-brand" if gap else "body")
        span.setFixedWidth(110)
        layout.addWidget(span)

        if gap is not None:
            self._build_gap(layout)
        else:
            self._build_entry(layout, tz)

    def _build_gap(self, layout: QHBoxLayout) -> None:
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(text("Пропуск — нет записи", "body-brand"))
        texts.addWidget(text("Учёта в это время не было", "caption"))
        layout.addLayout(texts, 1)
        duration = text(format_duration(self.gap.seconds), "body-medium")
        layout.addWidget(duration)
        self.restore_button = Button("Восстановить", "primary", icon="plus")
        self.restore_button.clicked.connect(lambda: self._actions.restore_gap(self._day, self.gap))
        layout.addWidget(self.restore_button)

    def _build_entry(self, layout: QHBoxLayout, tz: tzinfo) -> None:
        row = self.row
        dot = QFrame()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet(
            f"background: {theme().color(f'project/{row.color}')}; border-radius: 4px;"
        )
        layout.addWidget(dot)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(text(row.task_name, "body-medium"))
        caption = text(row_caption(row, tz), "caption")
        caption.setMinimumWidth(0)
        texts.addWidget(caption)
        layout.addLayout(texts, 1)

        if row.is_long:
            badge = QHBoxLayout()
            badge.setSpacing(6)
            warning_dot = QFrame()
            warning_dot.setFixedSize(6, 6)
            warning_dot.setStyleSheet(
                f"background: {theme().color('bg/warning')}; border-radius: 3px;"
            )
            badge.addWidget(warning_dot)
            badge.addWidget(text("Очень длинный", "caption-warning"))
            layout.addLayout(badge)
        else:
            label, tone = source_label(row)
            self.pill = StatusPill(label, tone)
            self.pill.setToolTip(SOURCE_TIPS.get(label, ""))
            layout.addWidget(self.pill)

        duration = text(format_duration(row.seconds), "heading")
        duration.setMinimumWidth(90)
        duration.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(duration)

        if row.is_long:
            self.check_button = Button("Проверить", "secondary")
            self.check_button.clicked.connect(
                lambda: self._actions.check_long_entry(self._day, row)
            )
            layout.addWidget(self.check_button)
        elif not row.is_running:
            edit = IconButton("pencil", "Изменить")
            edit.clicked.connect(lambda: self._actions.edit_entry(self._day, row))
            layout.addWidget(edit)
        if not row.is_running:
            self.more = IconButton("more", "Действия с записью")
            self.more.clicked.connect(lambda: self.menu().show_below(self.more))
            layout.addWidget(self.more)

    # --- меню и клавиши ---

    def menu(self) -> PopupMenu:
        menu = PopupMenu(self)
        day, row, a = self._day, self.row, self._actions
        if row.is_long:
            menu.add_item("Проверить интервал", lambda: a.check_long_entry(day, row),
                          "alert-triangle")  # fmt: skip
        menu.add_item("Изменить", lambda: a.edit_entry(day, row), "pencil", "Enter")
        menu.add_item("Разделить интервал", lambda: a.split_entry(day, row), "scissors", "S")
        menu.add_item("Переназначить задаче", lambda: a.reassign_entry(day, row), "folder", "R")
        menu.add_item("Дублировать", lambda: a.duplicate_entry(day, row), "copy",
                      DUPLICATE_SHORTCUT)  # fmt: skip
        menu.addSeparator()
        menu.add_item("Удалить запись", lambda: a.delete_entry(day, row), "trash", "Del",
                      danger=True)  # fmt: skip
        return menu

    def contextMenuEvent(self, event) -> None:
        if self.row is not None and not self.row.is_running:
            self.menu().popup(event.globalPos())

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self.row is None or self.row.is_running:
            super().keyPressEvent(event)
            return
        key, mods = event.key(), event.modifiers()
        day, row, a = self._day, self.row, self._actions
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            a.edit_entry(day, row)
        elif key == Qt.Key.Key_S and not mods:
            a.split_entry(day, row)
        elif key == Qt.Key.Key_R and not mods:
            a.reassign_entry(day, row)
        elif key == Qt.Key.Key_D and mods & Qt.KeyboardModifier.ControlModifier:
            a.duplicate_entry(day, row)  # на macOS Qt отдает ⌘ как ControlModifier
        elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            a.delete_entry(day, row)
        else:
            super().keyPressEvent(event)

    def enterEvent(self, event) -> None:
        set_role(self, "hovered", "true")
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        set_role(self, "hovered", "false")
        super().leaveEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if self.row is not None and not self.row.is_running:
            self._actions.edit_entry(self._day, self.row)


# Подсказки при наведении объясняют пометки записей (П3 · 01в)
SOURCE_TIPS = {
    "Измерено": "Время измерено таймером",
    "Вручную": "Запись добавлена вручную",
    "Оценка": "Восстановлено вручную — в отчётах помечено как оценка",
    "Идёт": "Учёт идёт сейчас",
}


class EmptyDay(Card):
    """Пустой день (П3 · 06): явное «записей нет» с причиной и ручное добавление."""

    def __init__(self, on_add) -> None:
        super().__init__(padding=32)
        self.body.addStretch(1)
        circle = QFrame()
        circle.setFixedSize(56, 56)
        circle.setStyleSheet(f"background: {theme().color('bg/muted')}; border-radius: 28px;")
        circle_layout = QHBoxLayout(circle)
        circle_layout.setContentsMargins(16, 16, 16, 16)
        icon = QLabel()
        icon.setPixmap(pixmap("calendar", theme().color("icon/secondary"), 24))
        circle_layout.addWidget(icon)
        self.body.addWidget(circle, 0, Qt.AlignmentFlag.AlignHCenter)
        self.title = text("За этот день записей нет", "heading")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.addWidget(self.title)
        self.caption = text("", "body-secondary")
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption.setWordWrap(True)
        # без выравнивания в компоновке: иначе Qt не учитывает перенос строк в высоте
        self.body.addWidget(self.caption)
        self.add_button = Button("Добавить запись", "secondary", icon="plus")
        self.add_button.clicked.connect(on_add)
        self.body.addWidget(self.add_button, 0, Qt.AlignmentFlag.AlignHCenter)
        self.body.addStretch(1)

    def set_today(self, is_today: bool) -> None:
        self.caption.setText(
            "Сегодня учёт ещё не вёлся. Запустите таймер или добавьте запись вручную."
            if is_today
            else "Учёт не вёлся. Если вы работали без компьютера — добавьте запись вручную."
        )


class DayView(QWidget):
    def __init__(self, actions: HistoryActions, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._actions = actions
        self.review: DayReview | None = None
        self.rows: list[EntryRowWidget] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        self.issues = Note("", "warning", icon="alert-triangle")
        layout.addWidget(self.issues)

        self.timeline_card = Card()
        head = QHBoxLayout()
        head.addWidget(text("Шкала дня", "heading"), 1)
        for label, token, dashed in (
            ("Измерено", "project/indigo", False),
            ("Оценка", "bg/brand-muted", True),
            ("Пропуск", None, True),
        ):
            head.addWidget(legend(label, token, dashed))
        self.timeline_card.body.addLayout(head)
        self.timeline = DayTimeline()
        self.timeline.segment_clicked.connect(self._on_segment)
        self.timeline_card.body.addWidget(self.timeline)
        layout.addWidget(self.timeline_card)

        self.records = Card(padding=20)
        head = QHBoxLayout()
        head.addWidget(text("Записи", "heading"), 1)
        self.totals = text("", "caption-regular-secondary")
        head.addWidget(self.totals)
        self.records.body.addLayout(head)
        host = QWidget()
        self.rows_box = QVBoxLayout(host)
        self.rows_box.setContentsMargins(0, 0, 0, 0)
        self.rows_box.setSpacing(4)
        self.rows_box.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(host)
        self.records.body.addWidget(scroll, 1)
        layout.addWidget(self.records, 1)

        self.empty = EmptyDay(lambda: self._actions.add_entry(self.review.day))
        layout.addWidget(self.empty, 1)

    def set_review(self, review: DayReview, tz: tzinfo) -> None:
        self.review = review
        empty = not review.rows
        self.empty.setVisible(empty)
        self.empty.set_today(review.status is DayStatus.IN_PROGRESS)
        for widget in (self.timeline_card, self.records):
            widget.setVisible(not empty)
        message = issues_text(review)
        self.issues.label.setText(message or "")
        self.issues.setVisible(bool(message))
        if empty:
            self._set_rows([])
            return

        day_start = day_period(review.day, tz).start
        self.timeline.set_day(day_start, review.segments + review.gaps, tz)
        totals = f"Итого {format_duration(review.tracked_seconds)}"
        if review.estimate_seconds:
            totals += f" · оценка {format_duration(review.estimate_seconds)}"
        self.totals.setText(totals)

        items: list[tuple] = [(r.started_at, r, None) for r in review.rows]
        items += [(g.started_at, None, g) for g in review.gaps]
        items.sort(key=lambda item: item[0])
        widgets = [
            EntryRowWidget(self._actions, review.day, tz, row=row, gap=gap) for _, row, gap in items
        ]
        self._set_rows(widgets)

    def _set_rows(self, widgets: list[EntryRowWidget]) -> None:
        while self.rows_box.count() > 1:
            item = self.rows_box.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        for index, widget in enumerate(widgets):
            self.rows_box.insertWidget(index, widget)
        self.rows = widgets

    def _on_segment(self, segment: Segment) -> None:
        day = self.review.day
        if segment.is_gap:
            self._actions.restore_gap(day, segment)
            return
        row = next((r for r in self.review.rows if r.entry_id == segment.entry_id), None)
        if row is None:
            return
        if row.is_long:
            self._actions.check_long_entry(day, row)
        elif not row.is_running:
            self._actions.edit_entry(day, row)
