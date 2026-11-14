"""Чистые функции над интервалами времени, без БД."""

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo

# Часовой пояс пользователя: функция, чтобы смена пояса в системе подхватывалась сразу.
# None — пояс системы.
TzProvider = Callable[[], tzinfo | None]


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


def month_period(moment: datetime) -> Period:
    """Календарный месяц, в который попадает moment, в его часовом поясе (для
    «Учтено в ноябре» берется местное время пользователя). Границы — в UTC."""
    if moment.tzinfo is None:
        raise ValueError("Ожидается время с часовым поясом")
    start = moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return Period(start.astimezone(UTC), end.astimezone(UTC))


def local_tz(tz: tzinfo | None = None) -> tzinfo:
    """Конкретный часовой пояс: заданный или текущий пояс системы."""
    return tz or datetime.now().astimezone().tzinfo


def local_days(started_at: datetime, ended_at: datetime, tz: tzinfo | None) -> list[date]:
    """Календарные дни пользователя, которые задевает интервал [started_at, ended_at)."""
    tz = local_tz(tz)
    first = started_at.astimezone(tz).date()
    last = max(ended_at - timedelta(microseconds=1), started_at).astimezone(tz).date()
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def day_period(day: date, tz: tzinfo) -> Period:
    """Календарные сутки day в часовом поясе tz."""
    start = datetime.combine(day, time.min, tzinfo=tz)
    return Period(start, start + timedelta(days=1))
