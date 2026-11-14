"""Ошибки подсистемы учета времени.

Текст ошибки предназначен для пользователя: интерфейс показывает его как есть.
"""

from dataclasses import dataclass
from datetime import date, datetime

from app.timetracking.formatting import MONTHS_GENITIVE


class TimeTrackingError(Exception):
    """Базовая ошибка подсистемы учета времени."""


class NotFoundError(TimeTrackingError):
    pass


class ValidationError(TimeTrackingError):
    """Некорректные данные формы: field — имя поля, к которому относится ошибка."""

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field


class TimerStateError(TimeTrackingError):
    """Действие недоступно в текущем состоянии таймера."""


@dataclass(frozen=True)
class Conflict:
    """Запись, с которой пересекается проверяемый интервал."""

    entry_id: int
    task_name: str
    started_at: datetime
    ended_at: datetime | None


class OverlapError(ValidationError):
    def __init__(self, conflicts: list[Conflict]) -> None:
        names = ", ".join(sorted({c.task_name for c in conflicts}))
        super().__init__(f"Интервал пересекается с другими записями: {names}", field="interval")
        self.conflicts = conflicts


class HasTimeEntriesError(TimeTrackingError):
    """Удаление затронет записи учета — нужно явное подтверждение."""

    def __init__(self, entry_count: int, tracked_seconds: float) -> None:
        super().__init__(f"Есть записи учета: {entry_count}")
        self.entry_count = entry_count
        self.tracked_seconds = tracked_seconds


class DayLockedError(TimeTrackingError):
    """Правка задевает подтвержденный день: сначала его нужно разблокировать (П3 · 05б)."""

    def __init__(self, day: date) -> None:
        super().__init__(
            f"{day.day} {MONTHS_GENITIVE[day.month - 1]} уже подтверждён — "
            "разблокируйте день, чтобы изменить записи"
        )
        self.day = day
