"""Сводка дня для раздела «Сегодня» и трея (П2 · 09): учтено, оценки, пропуски,
итоги по проектам и задачам, отрезки для шкалы дня.

День — календарные сутки в часовом поясе пользователя; границы переводятся в UTC.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo

from sqlalchemy.orm import sessionmaker

from app.timetracking.clock import Clock
from app.timetracking.entries import EntryService
from app.timetracking.intervals import Period

# Продуктовое предположение: перерыв между записями от 10 минут считается пропуском,
# более короткие паузы — обычные переходы между задачами
GAP_MIN_SECONDS = 10 * 60


def day_period(day: date, tz: tzinfo) -> Period:
    start = datetime.combine(day, time.min, tzinfo=tz)
    return Period(start, start + timedelta(days=1))


@dataclass(frozen=True)
class Segment:
    """Отрезок шкалы дня, уже обрезанный по границам дня."""

    entry_id: int | None  # None — пропуск
    started_at: datetime
    ended_at: datetime
    task_id: int | None = None
    task_name: str = ""
    project_id: int | None = None
    project_name: str = ""
    color: str = ""
    is_estimate: bool = False
    is_running: bool = False

    @property
    def seconds(self) -> float:
        return (self.ended_at - self.started_at).total_seconds()

    @property
    def is_gap(self) -> bool:
        return self.entry_id is None


@dataclass(frozen=True)
class ProjectDayTotal:
    project_id: int
    name: str
    color: str
    seconds: float
    task_names: list[str]


@dataclass(frozen=True)
class DaySummary:
    day: date
    period: Period
    segments: list[Segment] = field(default_factory=list)  # записи по времени
    gaps: list[Segment] = field(default_factory=list)
    projects: list[ProjectDayTotal] = field(default_factory=list)
    task_seconds: dict[int, float] = field(default_factory=dict)

    @property
    def tracked_seconds(self) -> float:
        return sum(s.seconds for s in self.segments)

    @property
    def estimate_seconds(self) -> float:
        return sum(s.seconds for s in self.segments if s.is_estimate)

    @property
    def gap_seconds(self) -> float:
        return sum(g.seconds for g in self.gaps)

    @property
    def first_start(self) -> datetime | None:
        return self.segments[0].started_at if self.segments else None

    @property
    def last_end(self) -> datetime | None:
        return max((s.ended_at for s in self.segments), default=None)


class DayService:
    def __init__(self, session_factory: sessionmaker, clock: Clock) -> None:
        self._entries = EntryService(session_factory, clock)
        self._clock = clock

    def summary(self, day: date, tz: tzinfo) -> DaySummary:
        period = day_period(day, tz)
        now = self._clock.now()
        segments = []
        for entry in self._entries.in_period(period):
            start = max(entry.started_at, period.start)
            end = min(entry.ended_at or now, period.end)
            if end <= start:
                continue
            project = entry.task.project
            segments.append(
                Segment(
                    entry_id=entry.id,
                    started_at=start,
                    ended_at=end,
                    task_id=entry.task_id,
                    task_name=entry.task.name,
                    project_id=project.id,
                    project_name=project.name,
                    color=project.color,
                    is_estimate=entry.is_estimate,
                    is_running=entry.ended_at is None,
                )
            )
        return DaySummary(
            day=day,
            period=period,
            segments=segments,
            gaps=find_gaps(segments),
            projects=project_totals(segments),
            task_seconds=task_totals(segments),
        )


def find_gaps(segments: list[Segment], min_seconds: float = GAP_MIN_SECONDS) -> list[Segment]:
    """Пропуски между записями дня — только внутри рабочего промежутка
    (от первой записи до последней), до первой и после последней не считаются."""
    gaps = []
    covered_until: datetime | None = None
    for segment in sorted(segments, key=lambda s: s.started_at):
        if covered_until is not None:
            pause = (segment.started_at - covered_until).total_seconds()
            if pause >= min_seconds:
                gaps.append(Segment(None, covered_until, segment.started_at))
        covered_until = max(covered_until or segment.ended_at, segment.ended_at)
    return gaps


def project_totals(segments: list[Segment]) -> list[ProjectDayTotal]:
    """Итоги по проектам: от большего к меньшему, задачи — в порядке первой работы."""
    seconds: dict[int, float] = defaultdict(float)
    tasks: dict[int, list[str]] = defaultdict(list)
    info: dict[int, tuple[str, str]] = {}
    for s in segments:
        seconds[s.project_id] += s.seconds
        info[s.project_id] = (s.project_name, s.color)
        if s.task_name not in tasks[s.project_id]:
            tasks[s.project_id].append(s.task_name)
    totals = [
        ProjectDayTotal(pid, info[pid][0], info[pid][1], secs, tasks[pid])
        for pid, secs in seconds.items()
    ]
    return sorted(totals, key=lambda t: t.seconds, reverse=True)


def task_totals(segments: list[Segment]) -> dict[int, float]:
    result: dict[int, float] = defaultdict(float)
    for s in segments:
        result[s.task_id] += s.seconds
    return dict(result)
