"""Чистые функции над интервалами времени, без БД."""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Period:
    """Полуоткрытый интервал [start, end)."""

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError("Конец периода раньше начала")


def clipped_seconds(
    started_at: datetime, ended_at: datetime | None, now: datetime, period: Period | None = None
) -> float:
    """Длительность интервала (открытый интервал — до now), обрезанная по периоду."""
    end = ended_at or now
    start = started_at
    if period is not None:
        start = max(start, period.start)
        end = min(end, period.end)
    return max((end - start).total_seconds(), 0.0)


def total_seconds(
    intervals: Iterable[tuple[datetime, datetime | None]],
    now: datetime,
    period: Period | None = None,
) -> float:
    return sum(clipped_seconds(start, end, now, period) for start, end in intervals)


def progress_percent(tracked_seconds: float, planned_minutes: int | None) -> int | None:
    """Факт к плану в процентах; None, если плана нет. Перерасход дает больше 100."""
    if not planned_minutes:
        return None
    # округление «половина вверх», а не банковское: 32,5 % → 33 %
    return math.floor(tracked_seconds / (planned_minutes * 60) * 100 + 0.5)
