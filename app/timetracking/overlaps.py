"""Как поступить с пересечением при правке записи (П3 · 04): чистые функции без БД.

Записи истории не пересекаются (инвариант, ФТ-7), поэтому новый интервал, который
задевает соседние записи, сохраняется одним из способов:

- обрезать соседние записи по границам нового интервала («Обрезать «Макет» до 14:10»);
- подвинуть свои границы так, чтобы не задеть соседей («Начать созвон в 14:25»);
- отменить изменение (это решает интерфейс).

Способ недоступен, если он требует разрезать или удалить чужую запись: такие правки
делаются явно — разделением интервала или удалением.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.timetracking.errors import Conflict

# Короче этого интервал после подгонки границ не имеет смысла
MIN_ENTRY = timedelta(minutes=1)


@dataclass(frozen=True)
class Trim:
    """Соседняя запись после обрезки."""

    entry_id: int
    task_name: str
    started_at: datetime
    ended_at: datetime
    new_started_at: datetime
    new_ended_at: datetime

    @property
    def lost_seconds(self) -> float:
        before = (self.ended_at - self.started_at).total_seconds()
        return before - (self.new_ended_at - self.new_started_at).total_seconds()


def plan_trims(start: datetime, end: datetime, conflicts: list[Conflict]) -> list[Trim] | None:
    """Обрезка соседей: запись, задевающая начало интервала, заканчивается в start,
    задевающая конец — начинается в end. None — обрезать нельзя: соседняя запись
    идет сейчас, целиком внутри интервала или целиком его накрывает."""
    trims = []
    for c in conflicts:
        if c.ended_at is None:
            return None
        if c.started_at < start and c.ended_at > end:
            return None  # пришлось бы разрезать соседа
        if c.started_at >= start and c.ended_at <= end:
            return None  # сосед исчез бы целиком
        if c.started_at < start:
            new_start, new_end = c.started_at, start
        else:
            new_start, new_end = end, c.ended_at
        if new_end - new_start < MIN_ENTRY:
            return None
        trims.append(Trim(c.entry_id, c.task_name, c.started_at, c.ended_at, new_start, new_end))
    return trims


def fit_interval(
    start: datetime, end: datetime, conflicts: list[Conflict]
) -> tuple[datetime, datetime] | None:
    """Свои границы без пересечений: начало сдвигается за соседей, которые его
    задевают, конец — до соседей, которые задевают конец. None — так не выйдет
    (сосед внутри интервала или от интервала почти ничего не остается)."""
    ordered = sorted(conflicts, key=lambda c: c.started_at)
    new_start, new_end = start, end
    for c in ordered:
        if c.started_at <= new_start:
            if c.ended_at is None:
                return None
            new_start = max(new_start, c.ended_at)
    for c in reversed(ordered):
        c_end = c.ended_at or datetime.max.replace(tzinfo=end.tzinfo)
        if c.started_at < new_end <= c_end:
            new_end = c.started_at
    if new_end - new_start < MIN_ENTRY:
        return None
    for c in ordered:
        c_end = c.ended_at or datetime.max.replace(tzinfo=end.tzinfo)
        if c.started_at < new_end and c_end > new_start:
            return None  # сосед остался внутри
    return new_start, new_end
