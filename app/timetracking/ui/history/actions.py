"""Действия с историей, общие для разделов «История» и «Сегодня»: открыть диалог,
вызвать сервис, сообщить об изменении (changed).

Диалоги открываются через подменяемую фабрику open_dialog (в тестах — DialogScript).
Правка записи подтвержденного дня сначала предлагает его разблокировать (П3 · 05б).
Удаление записи — без диалога, с плашкой «Отменить» на 5 секунд (П3 · 07).
"""

from collections.abc import Callable
from datetime import date, datetime, time, timedelta, tzinfo

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QDialog, QWidget

from app.core.ui.dialog import MessageDialog
from app.core.ui.snackbar import Snackbar
from app.timetracking.day import Segment
from app.timetracking.errors import TimeTrackingError
from app.timetracking.history import EntryRow
from app.timetracking.intervals import local_tz
from app.timetracking.module import TimeTracking
from app.timetracking.ui.history.dialogs import (
    EntryDialog,
    EntryMode,
    LongEntryDialog,
    SplitDialog,
    TaskChoice,
    UnlockDayDialog,
)

DEFAULT_START = time(9, 0)  # начало ручной записи в день без записей
DEFAULT_LENGTH = timedelta(hours=1)


def exec_dialog(dialog: QDialog) -> int:
    return dialog.exec()


SnackbarFn = Callable[[str, str | None, Callable[[], None] | None], None]


class HistoryActions(QObject):
    changed = Signal()

    def __init__(
        self,
        tt: TimeTracking,
        parent_widget: Callable[[], QWidget | None],
        open_dialog: Callable[[QDialog], int] = exec_dialog,
        show_snackbar: SnackbarFn | None = None,
    ) -> None:
        super().__init__()
        self._tt = tt
        self._parent = parent_widget
        self.open_dialog = open_dialog
        self.show_snackbar = show_snackbar or self._snackbar

    def tz(self) -> tzinfo:
        return local_tz(self._tt.tz())

    def task_choices(self, include: tuple[int, ...] = ()) -> list[TaskChoice]:
        return [
            TaskChoice(t.id, t.name, t.project.name, t.project.color)
            for t in self._tt.tasks.for_history(include)
        ]

    # --- добавление ---

    def add_entry(
        self,
        day: date,
        task_id: int | None = None,
        started_at: datetime | None = None,
        ended_at: datetime | None = None,
        note: str = "",
    ) -> bool:
        if not self._unlocked(day):
            return False
        if started_at is None or ended_at is None:
            started_at, ended_at = self._free_slot(day)
        tasks = self.task_choices()
        if not tasks:
            self._message("Сначала создайте проект", "Запись ведётся по задаче проекта.")
            return False
        return self._open_entry(
            EntryMode.ADD, day, started_at, ended_at, tasks, task_id=task_id, note=note
        )

    def restore_gap(self, day: date, gap: Segment) -> bool:
        if not self._unlocked(day):
            return False
        tasks = self.task_choices()
        if not tasks:
            self._message("Сначала создайте проект", "Запись ведётся по задаче проекта.")
            return False
        previous = self._task_before(day, gap.started_at)
        return self._open_entry(
            EntryMode.RESTORE, day, gap.started_at, gap.ended_at, tasks, task_id=previous
        )

    def duplicate_entry(self, day: date, row: EntryRow) -> bool:
        """Копия записи сразу после нее (продуктовое предположение: так ее не нужно
        двигать от пересечения с оригиналом), потом время можно поправить."""
        length = (row.ended_at or self._tt.clock.now()) - row.started_at
        start = row.ended_at or self._tt.clock.now()
        end = min(start + length, self._tt.clock.now())
        if end <= start:
            start, end = self._free_slot(day)
        return self.add_entry(day, row.task_id, start, end, row.note or "")

    # --- правка ---

    def edit_entry(self, day: date, row: EntryRow, focus_task: bool = False) -> bool:
        if row.is_running:
            self._message("Запись ещё идёт", "Остановите таймер, чтобы изменить запись.")
            return False
        if not self._unlocked(day):
            return False
        tasks = self.task_choices((row.task_id,))
        return self._open_entry(
            EntryMode.EDIT, day, row.started_at, row.ended_at, tasks, task_id=row.task_id,
            note=row.note or "", is_estimate=row.is_estimate, entry=row, focus_task=focus_task,
        )  # fmt: skip

    def reassign_entry(self, day: date, row: EntryRow) -> bool:
        return self.edit_entry(day, row, focus_task=True)

    def split_entry(self, day: date, row: EntryRow) -> bool:
        if row.is_running:
            self._message("Запись ещё идёт", "Остановите таймер, чтобы разделить интервал.")
            return False
        if row.seconds < 2 * 60:
            self._message("Интервал слишком короткий", "Разделить можно интервал от 2 минут.")
            return False
        if not self._unlocked(day):
            return False
        dialog = SplitDialog(
            self._parent(), self._tt.entries, row, self.task_choices((row.task_id,)), self.tz()
        )
        return self._accepted(dialog)

    def check_long_entry(self, day: date, row: EntryRow) -> bool:
        if not self._unlocked(day):
            return False
        return self._accepted(LongEntryDialog(self._parent(), self._tt.entries, row, self.tz()))

    def delete_entry(self, day: date, row: EntryRow) -> bool:
        if row.is_running:
            self._message("Запись ещё идёт", "Остановите таймер, чтобы удалить запись.")
            return False
        if not self._unlocked(day):
            return False
        try:
            snapshot = self._tt.entries.delete(row.entry_id)
        except TimeTrackingError as error:
            self._message("Не получилось", str(error))
            return False
        self.changed.emit()
        self.show_snackbar(
            f"Запись «{row.task_name}» удалена", "Отменить", lambda: self._undo_delete(snapshot)
        )
        return True

    def _undo_delete(self, snapshot) -> None:
        try:
            self._tt.entries.restore(snapshot)
        except TimeTrackingError as error:
            self._message("Не получилось вернуть запись", str(error))
            return
        self.changed.emit()

    # --- подтверждение ---

    def confirm_day(self, day: date) -> bool:
        return self._run(lambda: self._tt.history.confirm_day(day))

    def confirm_week(self, day: date) -> list[date]:
        try:
            confirmed = self._tt.history.confirm_week(day)
        except TimeTrackingError as error:
            self._message("Не получилось", str(error))
            return []
        self.changed.emit()
        return confirmed

    def unlock_day(self, day: date) -> bool:
        """Разблокировать день без правки (кнопка в нижней строке и замок в неделе)."""
        review = self._tt.history.day(day)
        if not review.is_locked:
            return True
        dialog = UnlockDayDialog(self._parent(), review, self.tz())
        if self.open_dialog(dialog) != QDialog.DialogCode.Accepted:
            return False
        return self._run(lambda: self._tt.history.unlock_day(day, dialog.reason.value()))

    # --- внутреннее ---

    def _unlocked(self, day: date) -> bool:
        return self.unlock_day(day)

    def _open_entry(self, mode: EntryMode, day: date, started_at, ended_at, tasks, **kwargs):
        dialog = EntryDialog(
            self._parent(), self._tt.entries, tasks, self.tz(), self._tt.history.today(),
            mode, day, started_at, ended_at, **kwargs,
        )  # fmt: skip
        return self._accepted(dialog)

    def _accepted(self, dialog: QDialog) -> bool:
        if self.open_dialog(dialog) == QDialog.DialogCode.Accepted:
            self.changed.emit()
            return True
        return False

    def _free_slot(self, day: date) -> tuple[datetime, datetime]:
        """Время новой записи по умолчанию: после последней записи дня (или с 9:00),
        час, но не позже текущего момента."""
        tz = self.tz()
        now = self._tt.clock.now().replace(second=0, microsecond=0)
        review = self._tt.history.day(day)
        ends = [s.ended_at for s in review.segments]
        start = max(ends) if ends else datetime.combine(day, DEFAULT_START, tzinfo=tz)
        start = start.replace(second=0, microsecond=0)
        end = min(start + DEFAULT_LENGTH, now)
        if end <= start:
            end = now
            start = end - DEFAULT_LENGTH
        return start, end

    def _task_before(self, day: date, moment: datetime) -> int | None:
        """Задача записи прямо перед пропуском — вероятная задача пропуска."""
        before = [r for r in self._tt.history.day(day).rows if r.ended_at and r.ended_at <= moment]
        return before[-1].task_id if before else None

    def _run(self, action) -> bool:
        try:
            action()
        except TimeTrackingError as error:
            self._message("Не получилось", str(error))
            return False
        self.changed.emit()
        return True

    def _message(self, title: str, message: str) -> None:
        self.open_dialog(MessageDialog(self._parent(), title, message))

    def _snackbar(self, message: str, action: str | None, callback) -> None:
        parent = self._parent()
        if parent is None:
            return
        Snackbar(parent.window(), message, action, callback).popup()
