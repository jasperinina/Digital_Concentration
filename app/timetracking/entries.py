"""Записи учета: ручное добавление, правка, удаление и выборка (ФТ-7).

Проверки границ интервала общие для ручного ввода и таймера (старт задним числом):
конец позже начала, нет будущего времени, нет пересечений с другими записями.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from app.core.models import Task
from app.timetracking.clock import Clock
from app.timetracking.errors import (
    Conflict,
    NotFoundError,
    OverlapError,
    TimerStateError,
    ValidationError,
)
from app.timetracking.intervals import Period
from app.timetracking.models import EntrySource, TimeEntry

NOTE_MAX_LENGTH = 2000


@dataclass(frozen=True)
class EntryDraft:
    """Данные формы записи. ended_at обязателен: открытую запись создает только таймер."""

    task_id: int
    started_at: datetime
    ended_at: datetime
    note: str | None = None
    is_estimate: bool = False


def check_interval(
    session: Session,
    started_at: datetime,
    ended_at: datetime | None,
    now: datetime,
    exclude_entry_id: int | None = None,
) -> None:
    """Проверяет границы интервала. ended_at=None — интервал еще идет (до now)."""
    if started_at.tzinfo is None or (ended_at is not None and ended_at.tzinfo is None):
        raise ValueError("Ожидается время с часовым поясом")
    if started_at > now:
        raise ValidationError("Начало не может быть в будущем", field="started_at")
    if ended_at is not None:
        if ended_at <= started_at:
            raise ValidationError("Конец должен быть позже начала", field="ended_at")
        if ended_at > now:
            raise ValidationError("Конец не может быть в будущем", field="ended_at")

    conflicts = find_overlaps(session, started_at, ended_at or now, exclude_entry_id)
    if conflicts:
        raise OverlapError(conflicts)


def find_overlaps(
    session: Session, started_at: datetime, ended_at: datetime, exclude_entry_id: int | None = None
) -> list[Conflict]:
    """Записи, пересекающиеся с [started_at, ended_at). Открытая запись идет «до сих пор»,
    поэтому пересекается со всем, что заканчивается после ее начала."""
    query = (
        select(TimeEntry)
        .options(joinedload(TimeEntry.task))
        .where(
            TimeEntry.started_at < ended_at,
            or_(TimeEntry.ended_at.is_(None), TimeEntry.ended_at > started_at),
        )
        .order_by(TimeEntry.started_at)
    )
    if exclude_entry_id is not None:
        query = query.where(TimeEntry.id != exclude_entry_id)
    return [Conflict(e.id, e.task.name, e.started_at, e.ended_at) for e in session.scalars(query)]


def clean_note(note: str | None) -> str | None:
    note = (note or "").strip()
    if len(note) > NOTE_MAX_LENGTH:
        raise ValidationError(f"Комментарий длиннее {NOTE_MAX_LENGTH} символов", field="note")
    return note or None


def get_task(session: Session, task_id: int) -> Task:
    task = session.get(Task, task_id)
    if task is None:
        raise NotFoundError("Задача не найдена")
    return task


class EntryService:
    def __init__(self, session_factory: sessionmaker, clock: Clock) -> None:
        self._session_factory = session_factory
        self._clock = clock

    def add(self, draft: EntryDraft) -> TimeEntry:
        """Ручное добавление закрытой записи."""
        with self._session_factory.begin() as session:
            get_task(session, draft.task_id)
            check_interval(session, draft.started_at, draft.ended_at, self._clock.now())
            entry = TimeEntry(
                task_id=draft.task_id,
                started_at=draft.started_at,
                ended_at=draft.ended_at,
                last_seen_at=draft.ended_at,
                source=EntrySource.MANUAL,
                is_estimate=draft.is_estimate,
                note=clean_note(draft.note),
            )
            session.add(entry)
            session.flush()
            return self._load(session, entry.id)

    def update(self, entry_id: int, draft: EntryDraft) -> TimeEntry:
        """Правка закрытой записи. Открытую запись меняет только таймер."""
        with self._session_factory.begin() as session:
            entry = self._get(session, entry_id)
            if entry.is_open:
                raise TimerStateError("Сначала остановите таймер")
            get_task(session, draft.task_id)
            check_interval(session, draft.started_at, draft.ended_at, self._clock.now(), entry_id)
            entry.task_id = draft.task_id
            entry.started_at = draft.started_at
            entry.ended_at = draft.ended_at
            entry.last_seen_at = min(max(entry.last_seen_at, draft.started_at), draft.ended_at)
            entry.note = clean_note(draft.note)
            entry.is_estimate = draft.is_estimate
            session.flush()
            return self._load(session, entry.id)

    def set_note(self, entry_id: int, note: str | None) -> None:
        """Комментарий можно менять и у открытой записи («Что было сделано?»)."""
        with self._session_factory.begin() as session:
            self._get(session, entry_id).note = clean_note(note)

    def delete(self, entry_id: int) -> None:
        with self._session_factory.begin() as session:
            entry = self._get(session, entry_id)
            if entry.is_open:
                raise TimerStateError("Сначала остановите таймер")
            session.delete(entry)

    def get(self, entry_id: int) -> TimeEntry:
        with self._session_factory() as session:
            return self._load(session, entry_id)

    def in_period(self, period: Period, task_id: int | None = None) -> list[TimeEntry]:
        """Записи, пересекающиеся с периодом, по времени начала. Задача и проект
        загружены сразу: объекты используются после закрытия сессии."""
        with self._session_factory() as session:
            query = (
                select(TimeEntry)
                .options(joinedload(TimeEntry.task).joinedload(Task.project))
                .where(
                    TimeEntry.started_at < period.end,
                    or_(TimeEntry.ended_at.is_(None), TimeEntry.ended_at > period.start),
                )
                .order_by(TimeEntry.started_at)
            )
            if task_id is not None:
                query = query.where(TimeEntry.task_id == task_id)
            return list(session.scalars(query))

    @staticmethod
    def _get(session: Session, entry_id: int) -> TimeEntry:
        entry = session.get(TimeEntry, entry_id)
        if entry is None:
            raise NotFoundError("Запись не найдена")
        return entry

    @staticmethod
    def _load(session: Session, entry_id: int) -> TimeEntry:
        entry = session.scalar(
            select(TimeEntry)
            .options(joinedload(TimeEntry.task).joinedload(Task.project))
            .where(TimeEntry.id == entry_id)
        )
        if entry is None:
            raise NotFoundError("Запись не найдена")
        return entry
