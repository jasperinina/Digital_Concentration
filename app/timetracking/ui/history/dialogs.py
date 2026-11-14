"""Диалоги раздела «История» (П3 · 01б, 02, 03, 04, 04б, 04в, 05б).

- EntryDialog — добавить, восстановить пропуск, изменить запись. Поля проверяются
  на лету: «Сохранить» недоступна, пока время некорректно (04б). При пересечении
  предлагаются способы его разрешить и показываются итоги дня «было / стало» (04).
- SplitDialog — разделить интервал и назначить частям свои задачи (03, H11).
- LongEntryDialog — очень длинный интервал: закончить на последней активности,
  указать время или оставить как есть (01б, как H12).
- UnlockDayDialog — разблокировать подтвержденный день (05б).

Шкала исходной активности и подсказка задачи по приложениям в «Восстановить
пропуск» (H01) появятся вместе со сбором активности.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from enum import StrEnum

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.core.ui.controls import Button, Note
from app.core.ui.dialog import ModalDialog
from app.core.ui.forms import DateField, LabeledSwitch, OptionCard, TaskSelect, TextField
from app.core.ui.icons import pixmap
from app.core.ui.theme import set_role, theme
from app.core.ui.widgets import StatusPill, text
from app.timetracking.entries import (
    EntryDraft,
    EntryService,
    OverlapOptions,
    Resolution,
    SavePreview,
)
from app.timetracking.errors import (
    DayLockedError,
    OverlapError,
    TimeTrackingError,
    ValidationError,
)
from app.timetracking.formatting import (
    day_month,
    day_short,
    day_title,
    format_duration,
    parse_time_of_day,
    time_range,
)
from app.timetracking.history import DayReview, EntryRow
from app.timetracking.models import EntrySource
from app.timetracking.ui.history.presenters import (
    fit_title,
    overlap_message,
    parse_interval,
    split_default,
)
from app.timetracking.ui.unfinished_dialog import SessionBar, time_of_day_in_session

BAD_TIME_NOTE = (
    "Запись не сохранится, пока время некорректно. Также проверяем интервал в будущем "
    "и длиннее 16 часов. Итоги дня не изменились."
)


@dataclass(frozen=True)
class TaskChoice:
    task_id: int
    name: str
    project_name: str
    color: str

    @property
    def label(self) -> str:
        return f"{self.name} · {self.project_name}"


def _box(label: str, widget: QWidget) -> QVBoxLayout:
    box = QVBoxLayout()
    box.setSpacing(6)
    box.addWidget(text(label, "label"))
    box.addWidget(widget)
    return box


def _dot(color: str, size: int = 8) -> QFrame:
    dot = QFrame()
    dot.setFixedSize(size, size)
    dot.setStyleSheet(
        f"background: {theme().color(f'project/{color}')}; border-radius: {size // 2}px;"
    )
    return dot


def _signed(seconds: float) -> str:
    sign = "+" if seconds > 0 else "−"
    return f"{sign}{format_duration(abs(seconds))}"


class EntryMode(StrEnum):
    ADD = "add"
    RESTORE = "restore"  # восстановить пропуск (П3 · 02): всегда «оценка»
    EDIT = "edit"


class DayTotals(QFrame):
    """Итоги дня «было → стало» по проектам (П3 · 04)."""

    def __init__(self) -> None:
        super().__init__(objectName="Kpi")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(16, 12, 16, 12)
        self.box.setSpacing(8)

    def show_preview(self, preview: SavePreview) -> None:
        while self.box.count():
            item = self.box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                _clear(item.layout())
        head = QHBoxLayout()
        head.addWidget(text("ИТОГИ ДНЯ", "overline"), 1)
        head.addWidget(text("БЫЛО → СТАЛО", "overline"))
        self.box.addLayout(head)
        self.rows: list[tuple[str, str]] = []
        for delta in preview.projects:
            line = QHBoxLayout()
            line.setSpacing(8)
            line.addWidget(_dot(delta.color))
            line.addWidget(text(delta.name, "body-medium"), 1)
            change = f"{format_duration(delta.before)} → {format_duration(delta.after)}"
            line.addWidget(text(change, "body-secondary"))
            signed = text(
                _signed(delta.delta), "body-positive" if delta.delta > 0 else "body-medium"
            )
            signed.setMinimumWidth(80)
            signed.setAlignment(Qt.AlignmentFlag.AlignRight)
            line.addWidget(signed)
            self.box.addLayout(line)
            self.rows.append((delta.name, _signed(delta.delta)))
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {theme().color('border/default')};")
        self.box.addWidget(line)
        summary = QHBoxLayout()
        summary.setSpacing(8)
        icon = QLabel()
        icon.setPixmap(pixmap("check", theme().color("icon/positive"), 16))
        summary.addWidget(icon)
        before, after = preview.total_before, preview.total_after
        if abs(after - before) < 1:
            message = f"Итого {format_duration(after)} — без изменений, двойного учёта нет"
        else:
            message = (
                f"Итого {format_duration(before)} → {format_duration(after)}, двойного учёта нет"
            )
        self.summary = text(message, "body-positive")
        summary.addWidget(self.summary, 1)
        self.box.addLayout(summary)


class EntryDialog(ModalDialog):
    """Запись истории: добавить, восстановить пропуск или изменить."""

    def __init__(
        self,
        parent: QWidget | None,
        entries: EntryService,
        tasks: list[TaskChoice],
        tz: tzinfo,
        today: date,
        mode: EntryMode,
        day: date,
        started_at: datetime,
        ended_at: datetime,
        task_id: int | None = None,
        note: str = "",
        is_estimate: bool = False,
        entry: EntryRow | None = None,
        focus_task: bool = False,
    ) -> None:
        mode = EntryMode(mode)
        titles = {
            EntryMode.ADD: ("Добавить запись", f"Ручная запись · {day_title(day)}", "plus"),
            EntryMode.RESTORE: (
                "Восстановить пропуск",
                f"{day_title(day)} · {time_range(started_at, ended_at, tz)} · "
                f"{format_duration((ended_at - started_at).total_seconds())} без записи",
                "plus",
            ),
            EntryMode.EDIT: (
                "Изменить запись",
                f"{entry.task_name} · {entry.client or entry.project_name}" if entry else "",
                "pencil",
            ),
        }
        title, subtitle, icon = titles[mode]
        super().__init__(parent, title, subtitle, icon=icon, scrollable=True)
        self._entries = entries
        self._tz = tz
        self._mode = mode
        self._entry = entry
        self._original = (started_at, ended_at)
        self._draft: EntryDraft | None = None
        self._resolution: Resolution | None = None
        self._options: OverlapOptions | None = None
        self._updating = False
        self._tasks = {t.task_id: t for t in tasks}
        self.result_value = None

        top = Qt.AlignmentFlag.AlignTop
        self.task = TaskSelect([(t.task_id, t.label) for t in tasks])
        if task_id is not None:
            self.task.set_task_id(task_id)
        local_start = started_at.astimezone(tz)
        self.date = DateField("Дата", local_start.date(), latest=today)
        self.date.setVisible(mode is not EntryMode.RESTORE)
        row = QHBoxLayout()
        row.setSpacing(12)
        task_box = QWidget()
        task_box.setLayout(_box("Задача", self.task))
        task_box.layout().setContentsMargins(0, 0, 0, 0)
        row.addWidget(task_box, 3, top)
        row.addWidget(self.date, 2, top)
        self.body.addLayout(row)

        times = QVBoxLayout()
        times.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.start = TextField("Начало", "ЧЧ:ММ", value=f"{local_start:%H:%M}")
        self.end = TextField("Конец", "ЧЧ:ММ", value=f"{ended_at.astimezone(tz):%H:%M}")
        row.addWidget(self.start, 1, top)
        row.addWidget(self.end, 1, top)
        duration_box = QVBoxLayout()
        duration_box.setSpacing(6)
        duration_box.addWidget(text("Длительность", "label"))
        self.duration = text("", "body-medium")
        self.duration.setMinimumHeight(38)
        duration_box.addWidget(self.duration)
        duration_box.addStretch(1)
        row.addLayout(duration_box, 1)
        times.addLayout(row)
        # ошибка времени — одной строкой под полями, а не узкой колонкой под одним полем
        self.time_error = text("", "error")
        self.time_error.setWordWrap(True)
        self.time_error.setVisible(False)
        times.addWidget(self.time_error)
        self.body.addLayout(times)

        label = "Что делали (необязательно)" if mode is EntryMode.RESTORE else "Комментарий"
        self.note = TextField(label, "Например, правки по комментариям клиента", value=note or "")
        self.body.addWidget(self.note)

        if mode is EntryMode.RESTORE:
            estimate = QHBoxLayout()
            estimate.setSpacing(8)
            estimate.addWidget(StatusPill("Оценка", "brand"))
            estimate.addWidget(
                text(
                    "Восстановленное время хранится с пометкой «оценка» и отдельно видно в отчёте",
                    "caption",
                ),
                1,
            )
            self.body.addLayout(estimate)
            self.estimate = None
        else:
            self.estimate = LabeledSwitch("Оценка — время восстановлено по памяти")
            self.estimate.switch.setChecked(is_estimate)
            self.body.addWidget(self.estimate)

        self.overlap_box = QWidget()
        overlap = QVBoxLayout(self.overlap_box)
        overlap.setContentsMargins(0, 0, 0, 0)
        overlap.setSpacing(8)
        overlap.addWidget(text("КАК ПОСТУПИТЬ С ПЕРЕСЕЧЕНИЕМ", "overline"))
        self.trim_card = OptionCard("Обрезать соседние записи")
        self.fit_card = OptionCard("Подвинуть границы")
        self.cancel_card = OptionCard(
            "Отменить изменение", f"Вернуть {time_range(started_at, ended_at, tz)}"
        )
        self.cancel_card.setVisible(mode is EntryMode.EDIT)
        self._choices = QButtonGroup(self)
        for card in (self.trim_card, self.fit_card, self.cancel_card):
            self._choices.addButton(card.radio)
            overlap.addWidget(card)
            card.selected.connect(self._on_option)
        self.overlap_box.setVisible(False)
        self.body.addWidget(self.overlap_box)

        self.totals = DayTotals()
        self.totals.setVisible(False)
        self.body.addWidget(self.totals)
        self.problem = Note(BAD_TIME_NOTE)
        self.problem.setVisible(False)
        self.body.addWidget(self.problem)

        cancel = Button("Отмена", "ghost")
        cancel.clicked.connect(self.reject)
        self.footer_start.addWidget(cancel)
        self.save_button = Button("Сохранить" if mode is EntryMode.EDIT else "Добавить запись",
                                  "primary")  # fmt: skip
        self.save_button.clicked.connect(self.submit)
        self.footer_end.addWidget(self.save_button)

        for field in (self.start, self.end, self.note):
            field.line.textEdited.connect(self._recalc)
        self.date.changed.connect(self._recalc)
        self.task.currentIndexChanged.connect(self._recalc)
        if self.estimate is not None:
            self.estimate.switch.toggled.connect(self._recalc)
        self._recalc()
        (self.task if focus_task else self.start.line).setFocus()

    # --- проверка на лету ---

    def _day(self) -> date:
        if self._mode is EntryMode.RESTORE:
            return self._original[0].astimezone(self._tz).date()
        return self.date.value()

    def _recalc(self, *_args) -> None:
        if self._updating:
            return
        self._draft = None
        self._resolution = None
        self._time_error(None)
        self.problem.setVisible(False)
        self.overlap_box.setVisible(False)
        self.totals.setVisible(False)
        self.save_button.setEnabled(False)

        try:
            interval = parse_interval(self._day(), self.start.value(), self.end.value(), self._tz)
        except ValidationError as error:
            self._show_error(error)
            self._set_duration(None)
            return
        self._set_duration(interval)
        task_id = self.task.task_id()
        if task_id is None:
            return
        draft = EntryDraft(
            task_id=task_id,
            started_at=interval.started_at,
            ended_at=interval.ended_at,
            note=self.note.value(),
            is_estimate=self._mode is EntryMode.RESTORE
            or bool(self.estimate and self.estimate.switch.isChecked()),
            source=EntrySource.RESTORED if self._mode is EntryMode.RESTORE else EntrySource.MANUAL,
        )
        entry_id = self._entry.entry_id if self._entry else None
        resolution = None
        try:
            try:
                preview = self._entries.preview(draft, entry_id)
                self.overlap_box.setVisible(False)
                self._options = None
            except OverlapError:
                resolution = self._show_options(draft, entry_id)
                if resolution is None:
                    self.totals.setVisible(False)
                    return
                preview = self._entries.preview(draft, entry_id, resolution)
        except TimeTrackingError as error:
            self._show_error(error)
            return
        self.totals.show_preview(preview)
        self.totals.setVisible(bool(preview.projects))
        self.content_changed()
        self._draft = draft
        self._resolution = resolution
        self.save_button.setEnabled(True)
        if self._mode is EntryMode.RESTORE:
            seconds = (preview.ended_at - preview.started_at).total_seconds()
            self.save_button.set_content(f"Добавить {format_duration(seconds)}", "plus")

    def _set_duration(self, interval) -> None:
        if interval is None:
            self.duration.setText("—")
            return
        seconds = (interval.ended_at - interval.started_at).total_seconds()
        suffix = " · до следующего дня" if interval.next_day else ""
        self.duration.setText(format_duration(seconds) + suffix)

    def _time_error(self, message: str | None, field: TextField | None = None) -> None:
        """Ошибка времени: красная рамка у поля и текст под строкой полей."""
        for each in (self.start, self.end):
            set_role(each.editor, "invalid", "true" if each is field and message else "false")
        self.time_error.setText(message or "")
        self.time_error.setVisible(bool(message))
        self.content_changed()

    def _show_error(self, error: TimeTrackingError) -> None:
        field = getattr(error, "field", None)
        if field == "started_at":
            self._time_error(str(error), self.start)
        elif field in ("ended_at", "interval"):
            self._time_error(str(error), self.end)
        else:
            self.problem.label.setText(str(error))
            self.problem.setVisible(True)
            return
        self.problem.label.setText(
            str(error) if isinstance(error, DayLockedError) else BAD_TIME_NOTE
        )
        self.problem.setVisible(field != "interval")
        self.totals.setVisible(False)

    def _show_options(self, draft: EntryDraft, entry_id: int | None) -> Resolution | None:
        """Показывает способы разрешить пересечение и возвращает выбранный."""
        options = self._entries.overlap_options(draft, entry_id)
        self._options = options
        start, end = draft.started_at, draft.ended_at
        message = overlap_message(options.conflicts, start, end, self._tz)
        edge = self.start if options.conflicts[0].started_at < start else self.end
        self._time_error(message, edge)

        self._updating = True
        task = self._tasks.get(draft.task_id)
        task_name = task.name if task else "этой записи"
        if options.trims:
            if len(options.trims) == 1:
                trim = options.trims[0]
                if trim.new_ended_at != trim.ended_at:
                    moment = trim.new_ended_at.astimezone(self._tz)
                    title = f"Обрезать «{trim.task_name}» до {moment:%H:%M}"
                else:
                    moment = trim.new_started_at.astimezone(self._tz)
                    title = f"Начать «{trim.task_name}» в {moment:%H:%M}"
            else:
                title = "Обрезать соседние записи"
            lost = sum(t.lost_seconds for t in options.trims)
            self.trim_card.title.setText(title)
            self.trim_card.caption.setText(f"{format_duration(lost)} перейдут «{task_name}»")
            self.trim_card.caption.setVisible(True)
        else:
            self.trim_card.title.setText("Обрезать соседние записи")
            self.trim_card.caption.setText(
                "Нельзя: соседняя запись целиком внутри интервала или идёт сейчас"
            )
            self.trim_card.caption.setVisible(True)
        self.trim_card.setEnabled(options.trims is not None)
        neighbours = ", ".join(f"«{c.task_name}»" for c in options.conflicts)
        if options.fitted:
            self.fit_card.title.setText(fit_title(start, end, options.fitted, self._tz))
            self.fit_card.caption.setText(f"{neighbours} останется без изменений")
            self.fit_card.caption.setVisible(True)
        else:
            self.fit_card.title.setText("Подвинуть границы")
            self.fit_card.caption.setText("Нельзя: свободного времени в интервале нет")
            self.fit_card.caption.setVisible(True)
        self.fit_card.setEnabled(options.fitted is not None)

        chosen = None
        if self.trim_card.is_checked() and options.trims is not None:
            chosen = Resolution.TRIM_OTHERS
        elif self.fit_card.is_checked() and options.fitted is not None:
            chosen = Resolution.FIT
        elif options.trims is not None:
            self.trim_card.set_checked()
            chosen = Resolution.TRIM_OTHERS
        elif options.fitted is not None:
            self.fit_card.set_checked()
            chosen = Resolution.FIT
        self._updating = False
        self.overlap_box.setVisible(True)
        self.content_changed()
        return chosen

    def _on_option(self) -> None:
        if self._updating:
            return
        if self.cancel_card.is_checked():
            start, end = self._original
            self.date.set_value(start.astimezone(self._tz).date())
            self.start.set_value(f"{start.astimezone(self._tz):%H:%M}")
            self.end.set_value(f"{end.astimezone(self._tz):%H:%M}")
            self._updating = True
            self._choices.setExclusive(False)
            self.cancel_card.set_checked(False)
            self._choices.setExclusive(True)
            self._updating = False
        self._recalc()

    def resolution(self) -> Resolution | None:
        return self._resolution

    def submit(self) -> None:
        if self._draft is None or not self.save_button.isEnabled():
            return
        try:
            if self._entry is None:
                self.result_value = self._entries.add(self._draft, self._resolution)
            else:
                self.result_value = self._entries.update(
                    self._entry.entry_id, self._draft, self._resolution
                )
        except TimeTrackingError as error:
            self._show_error(error)
            self.save_button.setEnabled(False)
            return
        self.accept()


# --- разделение интервала ---


class SplitBar(QWidget):
    """Шкала интервала с маркером точки разделения, маркер можно перетащить."""

    moved = Signal(object)  # datetime

    def __init__(self, started_at: datetime, ended_at: datetime, tz: tzinfo, parent=None):
        super().__init__(parent)
        self.setFixedHeight(64)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self._start, self._end, self._tz = started_at, ended_at, tz
        self._at = started_at
        self._colors = ("indigo", "indigo")
        theme().changed.connect(self.update)

    def set_split(self, at: datetime, colors: tuple[str, str]) -> None:
        self._at = at
        self._colors = colors
        self.update()

    def _x(self, moment: datetime) -> float:
        total = (self._end - self._start).total_seconds()
        return (moment - self._start).total_seconds() / total * self.width()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = theme()
        top, height = 24, 40
        x = self._x(self._at)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.color(f"project/{self._colors[0]}")))
        painter.drawRoundedRect(QRectF(0, top, max(x - 12, 4), height), 6, 6)
        painter.setBrush(QColor(t.color(f"project/{self._colors[1]}")))
        painter.drawRoundedRect(QRectF(x + 12, top, max(self.width() - x - 12, 4), height), 6, 6)
        painter.setPen(QPen(QColor(t.color("bg/brand")), 3))
        painter.drawLine(QPointF(x, top - 2), QPointF(x, top + height + 2))
        label = f"{self._at.astimezone(self._tz):%H:%M}"
        font = painter.font()
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        width = painter.fontMetrics().horizontalAdvance(label) + 12
        box = QRectF(min(max(x - width / 2, 0), self.width() - width), 0, width, 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.color("bg/inverse")))
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(QColor(t.color("text/inverse")))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
        painter.end()

    def _moment_at(self, x: float) -> datetime:
        share = min(max(x / max(self.width(), 1), 0.0), 1.0)
        moment = self._start + (self._end - self._start) * share
        return moment.replace(second=0, microsecond=0)

    def mousePressEvent(self, event) -> None:
        self.moved.emit(self._moment_at(event.position().x()))

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.moved.emit(self._moment_at(event.position().x()))


class SplitPart(QFrame):
    def __init__(self, tasks: list[TaskChoice], task_id: int) -> None:
        super().__init__(objectName="Kpi")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)
        self.dot = QFrame()
        self.dot.setFixedSize(8, 8)
        layout.addWidget(self.dot)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.span = text("", "body-medium")
        self.duration = text("", "caption")
        texts.addWidget(self.span)
        texts.addWidget(self.duration)
        layout.addLayout(texts)
        layout.addStretch(1)
        self.task = TaskSelect([(t.task_id, t.label) for t in tasks])
        self.task.set_task_id(task_id)
        self.task.setFixedWidth(360)
        layout.addWidget(self.task)

    def set_part(self, start: datetime, end: datetime, color: str, tz) -> None:
        self.span.setText(time_range(start, end, tz))
        self.duration.setText(format_duration(max((end - start).total_seconds(), 0)))
        self.dot.setStyleSheet(
            f"background: {theme().color(f'project/{color}')}; border-radius: 4px;"
        )


class SplitDialog(ModalDialog):
    """Разделить интервал (П3 · 03, H11): точка разделения и задача каждой части."""

    def __init__(
        self,
        parent: QWidget | None,
        entries: EntryService,
        row: EntryRow,
        tasks: list[TaskChoice],
        tz: tzinfo,
    ) -> None:
        super().__init__(
            parent,
            "Разделить интервал",
            f"{row.task_name} · {time_range(row.started_at, row.ended_at, tz)} · "
            f"{format_duration(row.seconds)}",
            icon="scissors",
        )
        self._entries = entries
        self._row = row
        self._tz = tz
        self._tasks = {t.task_id: t for t in tasks}
        self._at: datetime | None = None
        self.result_value = None

        bar_box = QVBoxLayout()
        bar_box.setSpacing(4)
        self.bar = SplitBar(row.started_at, row.ended_at, tz)
        bar_box.addWidget(self.bar)
        scale = QHBoxLayout()
        scale.addWidget(text(f"{row.started_at.astimezone(tz):%H:%M}", "caption"))
        scale.addStretch(1)
        scale.addWidget(text(f"{row.ended_at.astimezone(tz):%H:%M}", "caption"))
        bar_box.addLayout(scale)
        self.body.addLayout(bar_box)

        second_task = next((t for t in tasks if t.task_id != row.task_id), None)
        self.first = SplitPart(tasks, row.task_id)
        self.second = SplitPart(tasks, second_task.task_id if second_task else row.task_id)
        parts = QVBoxLayout()
        parts.setSpacing(8)
        parts.addWidget(self.first)
        parts.addWidget(self.second)
        self.body.addLayout(parts)

        point = QHBoxLayout()
        point.setSpacing(12)
        default = split_default(row.started_at, row.ended_at)
        self.point = TextField("Точка разделения", "ЧЧ:ММ", value=f"{default.astimezone(tz):%H:%M}")
        self.point.setFixedWidth(160)
        point.addWidget(self.point)
        hint = text("или перетащите маркер на шкале", "caption")
        point.addWidget(hint, 0, Qt.AlignmentFlag.AlignBottom)
        point.addStretch(1)
        self.body.addLayout(point)
        source = {
            EntrySource.TIMER: "«измерено»",
            EntrySource.MANUAL: "«вручную»",
            EntrySource.RESTORED: "«восстановлено»",
        }[row.source]
        estimate = " и пометку «оценка»" if row.is_estimate else ""
        self.body.addWidget(
            Note(
                f"Обе части сохранят источник {source}{estimate}. Итог дня не изменится — "
                "время только переназначается."
            )
        )

        cancel = Button("Отмена", "ghost")
        cancel.clicked.connect(self.reject)
        self.footer_start.addWidget(cancel)
        self.split_button = Button("Разделить", "primary", icon="scissors")
        self.split_button.clicked.connect(self.submit)
        self.footer_end.addWidget(self.split_button)

        self.point.line.textEdited.connect(self._sync)
        self.bar.moved.connect(self._on_bar)
        self.first.task.currentIndexChanged.connect(self._sync)
        self.second.task.currentIndexChanged.connect(self._sync)
        self._sync()
        self.point.line.setFocus()

    def split_at(self) -> datetime:
        """Момент разделения из поля: время внутри интервала (интервал может
        переходить через полночь)."""
        try:
            moment = parse_time_of_day(self.point.value())
        except ValueError as exc:
            raise ValidationError(str(exc), field="split_at") from exc
        local_start = self._row.started_at.astimezone(self._tz)
        candidate = local_start.replace(
            hour=moment.hour, minute=moment.minute, second=0, microsecond=0
        )
        if candidate <= self._row.started_at:
            candidate += timedelta(days=1)
        if not (self._row.started_at < candidate < self._row.ended_at):
            raise ValidationError("Точка должна быть внутри интервала", field="split_at")
        return candidate

    def _on_bar(self, moment: datetime) -> None:
        self.point.set_value(f"{moment.astimezone(self._tz):%H:%M}")
        self.point.set_error(None)
        self._sync()

    def _color(self, part: SplitPart) -> str:
        task = self._tasks.get(part.task.task_id())
        return task.color if task else "indigo"

    def _sync(self, *_args) -> None:
        try:
            at = self.split_at()
        except ValidationError as error:
            self.point.set_error(str(error))
            self.split_button.setEnabled(False)
            self._at = None
            return
        self.point.set_error(None)
        self._at = at
        colors = (self._color(self.first), self._color(self.second))
        self.bar.set_split(at, colors)
        self.first.set_part(self._row.started_at, at, colors[0], self._tz)
        self.second.set_part(at, self._row.ended_at, colors[1], self._tz)
        self.split_button.setEnabled(True)

    def submit(self) -> None:
        if self._at is None:
            return
        try:
            self.result_value = self._entries.split(
                self._row.entry_id, self._at, self.first.task.task_id(),
                self.second.task.task_id(),
            )  # fmt: skip
        except TimeTrackingError as error:
            self.point.set_error(str(error))
            return
        self.accept()


# --- очень длинный интервал ---


class LongEntryDialog(ModalDialog):
    """Очень длинный интервал (П3 · 01б): по умолчанию — закончить на последней
    активности, если она известна; решение за человеком."""

    def __init__(
        self, parent: QWidget | None, entries: EntryService, row: EntryRow, tz: tzinfo
    ) -> None:
        super().__init__(
            parent,
            "Очень длинный интервал",
            f"{row.task_name} · {time_range(row.started_at, row.ended_at, tz)} · "
            f"{format_duration(row.seconds)}",
            icon="alert-triangle",
            tone="warning",
        )
        self._entries = entries
        self._row = row
        self._tz = tz
        last_seen = min(max(row.last_seen_at, row.started_at), row.ended_at)
        self._last_seen = last_seen
        known = row.started_at < last_seen < row.ended_at - timedelta(minutes=1)

        bar_box = QVBoxLayout()
        bar_box.setSpacing(6)
        bar_box.addWidget(SessionBar(row.started_at, last_seen if known else row.ended_at,
                                     row.ended_at))  # fmt: skip
        scale = QHBoxLayout()
        scale.addWidget(text(f"{row.started_at.astimezone(tz):%H:%M}", "caption"))
        scale.addStretch(1)
        if known:
            scale.addWidget(
                text(f"{last_seen.astimezone(tz):%H:%M} · последняя активность", "caption")
            )
            scale.addStretch(1)
        scale.addWidget(text(f"{row.ended_at.astimezone(tz):%H:%M}", "caption"))
        bar_box.addLayout(scale)
        self.body.addLayout(bar_box)

        counted = (last_seen - row.started_at).total_seconds()
        self.at_last_seen = OptionCard(
            f"Закончить в {last_seen.astimezone(tz):%H:%M}",
            f"Время последней активности · учтётся {format_duration(counted)}",
            badge="Рекомендуем",
        )
        self.at_last_seen.setVisible(known)
        self.custom = OptionCard(
            "Указать время окончания", "Например, если работали без компьютера"
        )
        self.custom_time = TextField("", "ЧЧ:ММ")
        self.custom_time.setFixedWidth(120)
        self.custom.extra.addWidget(self.custom_time)
        self.keep = OptionCard(
            "Оставить как есть",
            f"Учтётся {format_duration(row.seconds)} — выберите, только если это правда работа",
        )
        self._choices = QButtonGroup(self)
        for card in (self.at_last_seen, self.custom, self.keep):
            self._choices.addButton(card.radio)
            self.body.addWidget(card)
            card.selected.connect(self._sync)
        (self.at_last_seen if known else self.custom).set_checked()

        cancel = Button("Отмена", "ghost")
        cancel.clicked.connect(self.reject)
        self.footer_start.addWidget(cancel)
        save = Button("Сохранить", "primary", icon="check")
        save.clicked.connect(self.submit)
        self.footer_end.addWidget(save)
        self._sync()

    def _sync(self) -> None:
        self.custom_time.setVisible(self.custom.is_checked())
        if self.custom.is_checked():
            self.custom_time.line.setFocus()

    def submit(self) -> None:
        row = self._row
        try:
            if self.keep.is_checked():
                self._entries.mark_reviewed(row.entry_id)
                self.accept()
                return
            if self.at_last_seen.is_checked():
                ended_at = self._last_seen
            else:
                try:
                    ended_at = time_of_day_in_session(
                        self.custom_time.value(), row.started_at, row.ended_at, self._tz
                    )
                except ValueError as exc:
                    raise ValidationError(str(exc), field="ended_at") from exc
            draft = EntryDraft(row.task_id, row.started_at, ended_at, row.note, row.is_estimate)
            self._entries.update(row.entry_id, draft)
        except TimeTrackingError as error:
            self.custom.set_checked()
            self.custom_time.set_error(str(error))
            return
        self.accept()


# --- подтвержденный день ---


class UnlockDayDialog(ModalDialog):
    """Разблокировать подтвержденный день (П3 · 05б). Причина необязательна."""

    def __init__(self, parent: QWidget | None, review: DayReview, tz: tzinfo) -> None:
        confirmed = review.confirmed_at.astimezone(tz).date()
        super().__init__(
            parent,
            "День подтверждён",
            f"{day_short(review.day)} · {format_duration(review.tracked_seconds)} · "
            f"подтверждён {day_month(confirmed)}",
            icon="lock",
            width=600,
        )
        message = text(
            "Чтобы изменить запись, разблокируйте день. Правка сохранится в истории изменений.",
            "body-secondary",
        )
        message.setWordWrap(True)
        self.body.addWidget(message)
        self.reason = TextField("Причина (необязательно)", "Например, заказчик попросил уточнить")
        self.body.addWidget(self.reason)
        self.body.addWidget(Note("После правки подтвердите день снова.", "warning"))
        cancel = Button("Отмена", "ghost")
        cancel.clicked.connect(self.reject)
        self.footer_start.addWidget(cancel)
        unlock = Button("Разблокировать и изменить", "primary", icon="unlock")
        unlock.clicked.connect(self.accept)
        self.footer_end.addWidget(unlock)
        self.reason.line.setFocus()


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())
