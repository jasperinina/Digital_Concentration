"""Источник текущего времени.

Сервисы получают время только через Clock, поэтому в тестах время задается явно.
"""

from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime:
        """Текущий момент в UTC с часовым поясом."""
        ...


class SystemClock:
    def now(self) -> datetime:
        # секундной точности достаточно (допуск учета ±1 мин), а записи читаются проще
        return datetime.now(UTC).replace(microsecond=0)


class FakeClock:
    """Управляемые часы для тестов и демонстрационных данных."""

    def __init__(self, start: datetime) -> None:
        if start.tzinfo is None:
            raise ValueError("Ожидается время с часовым поясом")
        self._now = start

    def now(self) -> datetime:
        return self._now

    def set(self, moment: datetime) -> None:
        self._now = moment

    def advance(self, **delta: float) -> datetime:
        self._now += timedelta(**delta)
        return self._now
