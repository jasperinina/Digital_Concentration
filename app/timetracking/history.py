"""История учета (путь П3): обзор дня и недели, места для проверки, подтверждение
и разблокировка дней.

Места для проверки дня (П3 · 01): пропуски между записями и очень длинные записи.
Интервалы без активности появятся вместе со сбором активности (второй этап).

Подтвержденный день защищен от случайных правок (П3 · 05): записи меняются только
после разблокировки, разблокировка с необязательной причиной пишется в журнал правок.
Подтвердить можно только прошедший день — сегодня учет еще идет.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum

from sqlalchemy import delete, select
from sqlalchemy.orm import sessionmaker

from app.timetracking.clock import Clock
from app.timetracking.day import DayService, Segment
from app.timetracking.entries import EntryService, log_change
from app.timetracking.errors import NotFoundError, ValidationError
from app.timetracking.intervals import TzProvider, local_tz
from app.timetracking.models import ChangeAction, DayConfirmation, EntrySource, HistoryChange

# Продуктовое предположение: запись от 8 часов подряд — «очень длинная», ее стоит
# проверить (в макете П3 · 01 — 9 ч 30 мин). Порог уточнить после интервью.
LONG_ENTRY = timedelta(hours=8)
WORKDAYS = 5  # пн–пт показываются в неделе всегда, выходные — только с записями


class DayStatus(StrEnum):
    IN_PROGRESS = "in_progress"  # сегодня: день еще идет
    EMPTY = "empty"  # записей нет
    CONFIRMED = "confirmed"  # «Подтверждён»
    NEEDS_REVIEW = "needs_review"  # «Требует проверки»: есть места для проверки
    NOT_REVIEWED = "not_reviewed"  # «Не проверен»


@dataclass(frozen=True)
class EntryRow:
    """Строка списка записей дня."""

    entry_id: int
    task_id: int
    task_name: str
    project_id: int
    project_name: str
    client: str | None
    color: str
    started_at: datetime
    ended_at: datetime | None  # None — учет идет
    seconds: float
    source: EntrySource
    is_estimate: bool
    note: str | None
    last_seen_at: datetime
    is_long: bool = False  # очень длинная и еще не проверенная

    @property
    def is_running(self) -> bool:
        return self.ended_at is None


@dataclass(frozen=True)
class DayReview:
    day: date
    status: DayStatus
    confirmed_at: datetime | None
    rows: list[EntryRow] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)  # записи на шкале, обрезаны днем
    gaps: list[Segment] = field(default_factory=list)

    @property
    def tracked_seconds(self) -> float:
        return sum(s.seconds for s in self.segments)

    @property
    def estimate_seconds(self) -> float:
        return sum(s.seconds for s in self.segments if s.is_estimate)

    @property
    def long_rows(self) -> list[EntryRow]:
        return [r for r in self.rows if r.is_long]

    @property
    def issue_count(self) -> int:
        return len(self.gaps) + len(self.long_rows)

    @property
    def is_locked(self) -> bool:
        return self.status is DayStatus.CONFIRMED

    @property
    def can_confirm(self) -> bool:
        return self.status in (DayStatus.NEEDS_REVIEW, DayStatus.NOT_REVIEWED)


@dataclass(frozen=True)
class WeekReview:
    start: date  # понедельник
    days: list[DayReview]  # дни недели, которые показываются (без будущих)

    @property
    def end(self) -> date:
        return self.start + timedelta(days=6)

    @property
    def tracked_seconds(self) -> float:
        return sum(d.tracked_seconds for d in self.days)

    @property
    def estimate_seconds(self) -> float:
        return sum(d.estimate_seconds for d in self.days)

    @property
    def working_days(self) -> list[DayReview]:
        """Дни с записями."""
        return [d for d in self.days if d.rows]

    @property
    def confirmed_count(self) -> int:
        return sum(d.is_locked for d in self.days)

    @property
    def pending(self) -> list[DayReview]:
        """Прошедшие дни с записями, которые еще не подтверждены."""
        return [d for d in self.days if d.can_confirm]


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


class HistoryService:
    def __init__(
        self, session_factory: sessionmaker, clock: Clock, tz: TzProvider = lambda: None
    ) -> None:
        self._session_factory = session_factory
        self._clock = clock
        self._tz = tz
        self._days = DayService(session_factory, clock)
        self._entries = EntryService(session_factory, clock, tz)

    def today(self) -> date:
        return self._clock.now().astimezone(local_tz(self._tz())).date()

    # --- обзор ---

    def day(self, day: date) -> DayReview:
        tz = local_tz(self._tz())
        now = self._clock.now()
        summary = self._days.summary(day, tz)
        rows = []
        for e in self._entries.in_period(summary.period):
            seconds = e.duration_seconds(now)
            project = e.task.project
            rows.append(
                EntryRow(
                    entry_id=e.id,
                    task_id=e.task_id,
                    task_name=e.task.name,
                    project_id=project.id,
                    project_name=project.name,
                    client=project.client,
                    color=project.color,
                    started_at=e.started_at,
                    ended_at=e.ended_at,
                    seconds=seconds,
                    source=e.source,
                    is_estimate=e.is_estimate,
                    note=e.note,
                    last_seen_at=e.last_seen_at,
                    is_long=(
                        not e.is_open
                        and seconds >= LONG_ENTRY.total_seconds()
                        and e.reviewed_at is None
                    ),
                )
            )
        with self._session_factory() as session:
            confirmation = session.get(DayConfirmation, day)
            confirmed_at = confirmation.confirmed_at if confirmation else None
        review = DayReview(day, DayStatus.EMPTY, confirmed_at, rows, summary.segments,
                           summary.gaps)  # fmt: skip
        return DayReview(
            day, self._status(review), confirmed_at, rows, summary.segments, summary.gaps
        )

    def week(self, any_day: date) -> WeekReview:
        start = week_start(any_day)
        today = self.today()
        days = []
        for offset in range(7):
            day = start + timedelta(days=offset)
            if day > today:
                break
            review = self.day(day)
            if offset < WORKDAYS or review.rows:
                days.append(review)
        return WeekReview(start, days)

    def first_pending(self, any_day: date) -> date | None:
        """Первый неподтвержденный день недели — для «Проверить по очереди»."""
        pending = self.week(any_day).pending
        return pending[0].day if pending else None

    # --- подтверждение ---

    def confirm_day(self, day: date) -> None:
        review = self.day(day)
        if review.status is DayStatus.IN_PROGRESS:
            raise ValidationError("День ещё идёт — подтвердить его можно будет завтра")
        if review.status is DayStatus.EMPTY:
            raise ValidationError("В этот день записей нет — подтверждать нечего")
        if any(r.is_running for r in review.rows):
            raise ValidationError("Сначала остановите таймер")
        if review.is_locked:
            return
        with self._session_factory.begin() as session:
            session.add(DayConfirmation(day=day, confirmed_at=self._clock.now()))
            log_change(session, ChangeAction.DAY_CONFIRMED, day=day)

    def confirm_week(self, any_day: date) -> list[date]:
        """Подтверждает все прошедшие дни недели с записями. Возвращает подтвержденные."""
        confirmed = []
        for review in self.week(any_day).pending:
            if any(r.is_running for r in review.rows):
                continue
            self.confirm_day(review.day)
            confirmed.append(review.day)
        return confirmed

    def unlock_day(self, day: date, reason: str | None = None) -> None:
        """Разблокировать подтвержденный день для правки (П3 · 05б). После правки
        день нужно подтвердить снова."""
        with self._session_factory.begin() as session:
            if session.get(DayConfirmation, day) is None:
                raise NotFoundError("День не подтверждён")
            session.execute(delete(DayConfirmation).where(DayConfirmation.day == day))
            log_change(session, ChangeAction.DAY_UNLOCKED, day=day, reason=reason)

    def changes(self, limit: int = 100) -> list[HistoryChange]:
        """Журнал правок, новые сверху (для истории проекта, П4 · 06)."""
        with self._session_factory() as session:
            query = select(HistoryChange).order_by(HistoryChange.id.desc()).limit(limit)
            return list(session.scalars(query))

    # --- внутреннее ---

    def _status(self, review: DayReview) -> DayStatus:
        if review.confirmed_at is not None:
            return DayStatus.CONFIRMED
        if review.day >= self.today():
            return DayStatus.IN_PROGRESS
        if not review.rows:
            return DayStatus.EMPTY
        if review.issue_count:
            return DayStatus.NEEDS_REVIEW
        return DayStatus.NOT_REVIEWED
