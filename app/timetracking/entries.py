"""Записи учета: ручное добавление, правка, разделение, удаление с отменой и выборка
(ФТ-7, путь П3 «Исправление истории»).

Проверки границ интервала общие для ручного ввода и таймера (старт задним числом):
конец позже начала, нет будущего времени, нет пересечений с другими записями.

Ручные правки истории:
- не трогают подтвержденные дни (DayLockedError) — сначала день разблокируют;
- при пересечении сохраняются только с выбранным способом (Resolution);
- до сохранения показывают «было / стало» по проектам (preview);
- пишутся в журнал правок (HistoryChange). Таймер в журнал не пишет.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from enum import StrEnum

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from app.core.models import Task
from app.timetracking.clock import Clock
from app.timetracking.errors import (
    Conflict,
    DayLockedError,
    NotFoundError,
    OverlapError,
    TimerStateError,
    ValidationError,
)
from app.timetracking.intervals import (
    Period,
    TzProvider,
    clipped_seconds,
    day_period,
    local_days,
    local_tz,
)
from app.timetracking.models import (
    ChangeAction,
    DayConfirmation,
    EntrySource,
    HistoryChange,
    TimeEntry,
)
from app.timetracking.overlaps import MIN_ENTRY, Trim, fit_interval, plan_trims

NOTE_MAX_LENGTH = 2000
# «Также проверяем интервал в будущем и длиннее 16 часов» (П3 · 04б)
MAX_ENTRY = timedelta(hours=16)


@dataclass(frozen=True)
class EntryDraft:
    """Данные формы записи. ended_at обязателен: открытую запись создает только таймер.
    source учитывается только при добавлении: правка источник записи не меняет."""

    task_id: int
    started_at: datetime
    ended_at: datetime
    note: str | None = None
    is_estimate: bool = False
    source: EntrySource = EntrySource.MANUAL


class Resolution(StrEnum):
    """Способ сохранить запись, которая пересекается с соседними (П3 · 04)."""

    TRIM_OTHERS = "trim_others"  # обрезать соседние записи
    FIT = "fit"  # подвинуть свои границы


@dataclass(frozen=True)
class OverlapOptions:
    conflicts: list[Conflict]
    trims: list[Trim] | None  # None — обрезать соседей нельзя
    fitted: tuple[datetime, datetime] | None  # None — подвинуть свои границы нельзя


@dataclass(frozen=True)
class ProjectDelta:
    project_id: int
    name: str
    color: str
    before: float
    after: float

    @property
    def delta(self) -> float:
        return self.after - self.before


@dataclass(frozen=True)
class SavePreview:
    """Что получится после сохранения: итоговые границы и итоги дня «было / стало»."""

    day: date
    started_at: datetime
    ended_at: datetime
    trims: list[Trim]
    projects: list[ProjectDelta]  # только изменившиеся проекты
    total_before: float
    total_after: float


@dataclass(frozen=True)
class EntrySnapshot:
    """Состояние записи: для отмены удаления и для журнала правок."""

    entry_id: int
    task_id: int
    task_name: str
    started_at: datetime
    ended_at: datetime | None
    source: EntrySource
    is_estimate: bool
    note: str | None
    last_seen_at: datetime

    @classmethod
    def of(cls, entry: TimeEntry) -> "EntrySnapshot":
        return cls(
            entry.id, entry.task_id, entry.task.name, entry.started_at, entry.ended_at,
            entry.source, entry.is_estimate, entry.note, entry.last_seen_at,
        )  # fmt: skip

    def as_json(self) -> dict:
        return {
            "task_id": self.task_id,
            "task_name": self.task_name,
            "started_at": self.started_at.isoformat(),
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
            "source": self.source.value,
            "is_estimate": self.is_estimate,
            "note": self.note,
        }


# --- проверки ---


def check_bounds(started_at: datetime, ended_at: datetime | None, now: datetime) -> None:
    if started_at.tzinfo is None or (ended_at is not None and ended_at.tzinfo is None):
        raise ValueError("Ожидается время с часовым поясом")
    if started_at > now:
        raise ValidationError("Начало не может быть в будущем", field="started_at")
    if ended_at is not None:
        if ended_at <= started_at:
            raise ValidationError("Конец должен быть позже начала", field="ended_at")
        if ended_at > now:
            raise ValidationError("Конец не может быть в будущем", field="ended_at")


def check_interval(
    session: Session,
    started_at: datetime,
    ended_at: datetime | None,
    now: datetime,
    exclude_entry_id: int | None = None,
) -> None:
    """Проверяет границы интервала. ended_at=None — интервал еще идет (до now)."""
    check_bounds(started_at, ended_at, now)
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


def ensure_unlocked(session: Session, started_at: datetime, ended_at: datetime, tz) -> None:
    """Интервал не задевает подтвержденные дни."""
    days = local_days(started_at, ended_at, tz)
    locked = session.scalar(
        select(DayConfirmation.day)
        .where(DayConfirmation.day.in_(days))
        .order_by(DayConfirmation.day)
    )
    if locked is not None:
        raise DayLockedError(locked)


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


def log_change(
    session: Session,
    action: ChangeAction,
    entry_id: int | None = None,
    day: date | None = None,
    before: EntrySnapshot | None = None,
    after: EntrySnapshot | None = None,
    reason: str | None = None,
) -> None:
    session.add(
        HistoryChange(
            action=action,
            entry_id=entry_id,
            day=day,
            before=before.as_json() if before else None,
            after=after.as_json() if after else None,
            reason=(reason or "").strip()[:500] or None,
        )
    )


def project_seconds(session: Session, period: Period, now: datetime) -> dict[int, ProjectDelta]:
    """Учтенное за период по проектам (before = after = сумма)."""
    entries = session.scalars(
        select(TimeEntry)
        .options(joinedload(TimeEntry.task).joinedload(Task.project))
        .where(
            TimeEntry.started_at < period.end,
            or_(TimeEntry.ended_at.is_(None), TimeEntry.ended_at > period.start),
        )
    )
    totals: dict[int, ProjectDelta] = {}
    for e in entries:
        project = e.task.project
        seconds = clipped_seconds(e.started_at, e.ended_at, now, period)
        known = totals.get(project.id)
        total = seconds + (known.before if known else 0.0)
        totals[project.id] = ProjectDelta(project.id, project.name, project.color, total, total)
    return totals


class EntryService:
    def __init__(
        self, session_factory: sessionmaker, clock: Clock, tz: TzProvider = lambda: None
    ) -> None:
        self._session_factory = session_factory
        self._clock = clock
        self._tz = tz

    # --- добавление и правка ---

    def add(self, draft: EntryDraft, resolution: Resolution | None = None) -> TimeEntry:
        """Ручное добавление закрытой записи."""
        with self._session_factory.begin() as session:
            entry, _ = self._save(session, draft, None, resolution)
            return self._load(session, entry.id)

    def update(
        self, entry_id: int, draft: EntryDraft, resolution: Resolution | None = None
    ) -> TimeEntry:
        """Правка закрытой записи. Открытую запись меняет только таймер."""
        with self._session_factory.begin() as session:
            entry, _ = self._save(session, draft, entry_id, resolution)
            return self._load(session, entry.id)

    def preview(
        self, draft: EntryDraft, entry_id: int | None = None, resolution: Resolution | None = None
    ) -> SavePreview:
        """Проверяет черновик и считает итоги дня «было / стало», ничего не сохраняя.
        Ошибки — те же, что при сохранении (при пересечении без способа — OverlapError)."""
        now = self._clock.now()
        with self._session_factory() as session:
            try:
                day = draft.started_at.astimezone(local_tz(self._tz())).date()
                period = self._day_period(day)
                before = project_seconds(session, period, now)
                entry, trims = self._save(session, draft, entry_id, resolution)
                started_at, ended_at = entry.started_at, entry.ended_at
                session.flush()
                after = project_seconds(session, period, now)
            finally:
                session.rollback()
        changed = []
        for pid in sorted(before.keys() | after.keys()):
            old = before.get(pid)
            new = after.get(pid)
            info = new or old
            delta = ProjectDelta(
                pid, info.name, info.color, old.before if old else 0.0, new.after if new else 0.0
            )
            if abs(delta.delta) >= 1:
                changed.append(delta)
        return SavePreview(
            day=day,
            started_at=started_at,
            ended_at=ended_at,
            trims=trims,
            projects=sorted(changed, key=lambda d: d.delta),
            total_before=sum(d.before for d in before.values()),
            total_after=sum(d.after for d in after.values()),
        )

    def overlap_options(self, draft: EntryDraft, entry_id: int | None = None) -> OverlapOptions:
        """Пересечения черновика с соседями и доступные способы их разрешить."""
        with self._session_factory() as session:
            conflicts = find_overlaps(session, draft.started_at, draft.ended_at, entry_id)
        return OverlapOptions(
            conflicts,
            plan_trims(draft.started_at, draft.ended_at, conflicts),
            fit_interval(draft.started_at, draft.ended_at, conflicts),
        )

    # --- другие правки ---

    def set_note(self, entry_id: int, note: str | None) -> None:
        """Комментарий можно менять и у открытой записи («Что было сделано?»)."""
        with self._session_factory.begin() as session:
            self._get(session, entry_id).note = clean_note(note)

    def split(
        self, entry_id: int, at: datetime, first_task_id: int, second_task_id: int
    ) -> tuple[TimeEntry, TimeEntry]:
        """Делит закрытую запись в момент at на две (гипотеза H11). Обе части сохраняют
        источник и пометку «оценка», итог дня не меняется — время только переназначается."""
        with self._session_factory.begin() as session:
            entry = self._get_closed(session, entry_id)
            if not (entry.started_at + MIN_ENTRY <= at <= entry.ended_at - MIN_ENTRY):
                raise ValidationError(
                    "Точка разделения должна быть внутри интервала", field="split_at"
                )
            ensure_unlocked(session, entry.started_at, entry.ended_at, self._tz())
            get_task(session, first_task_id)
            get_task(session, second_task_id)
            before = EntrySnapshot.of(entry)
            second = TimeEntry(
                task_id=second_task_id,
                started_at=at,
                ended_at=entry.ended_at,
                last_seen_at=min(max(entry.last_seen_at, at), entry.ended_at),
                source=entry.source,
                is_estimate=entry.is_estimate,
                note=entry.note,
                reviewed_at=entry.reviewed_at,
            )
            entry.task_id = first_task_id
            entry.ended_at = at
            entry.last_seen_at = min(entry.last_seen_at, at)
            session.add(second)
            session.flush()
            session.expire(entry, ["task"])
            log_change(session, ChangeAction.SPLIT, entry.id, before=before,
                       after=EntrySnapshot.of(entry))  # fmt: skip
            log_change(session, ChangeAction.ADDED, second.id, after=EntrySnapshot.of(second))
            return self._load(session, entry.id), self._load(session, second.id)

    def mark_reviewed(self, entry_id: int) -> None:
        """Очень длинная запись проверена и оставлена как есть (П3 · 01б)."""
        with self._session_factory.begin() as session:
            entry = self._get_closed(session, entry_id)
            entry.reviewed_at = self._clock.now()
            log_change(session, ChangeAction.REVIEWED, entry.id, before=EntrySnapshot.of(entry))

    def delete(self, entry_id: int) -> EntrySnapshot:
        """Удаляет запись и возвращает ее снимок: удаление можно отменить (П3 · 07)."""
        with self._session_factory.begin() as session:
            entry = self._get_closed(session, entry_id)
            ensure_unlocked(session, entry.started_at, entry.ended_at, self._tz())
            snapshot = EntrySnapshot.of(entry)
            session.delete(entry)
            log_change(session, ChangeAction.DELETED, entry_id, before=snapshot)
            return snapshot

    def restore(self, snapshot: EntrySnapshot) -> TimeEntry:
        """Отмена удаления: запись возвращается с прежними полями (новым номером)."""
        with self._session_factory.begin() as session:
            get_task(session, snapshot.task_id)
            ended_at = snapshot.ended_at or self._clock.now()
            check_interval(session, snapshot.started_at, ended_at, self._clock.now())
            ensure_unlocked(session, snapshot.started_at, ended_at, self._tz())
            entry = TimeEntry(
                task_id=snapshot.task_id,
                started_at=snapshot.started_at,
                ended_at=ended_at,
                last_seen_at=min(snapshot.last_seen_at, ended_at),
                source=snapshot.source,
                is_estimate=snapshot.is_estimate,
                note=snapshot.note,
            )
            session.add(entry)
            session.flush()
            log_change(session, ChangeAction.RESTORED, entry.id, after=EntrySnapshot.of(entry))
            return self._load(session, entry.id)

    # --- чтение ---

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

    # --- внутреннее ---

    def _save(
        self,
        session: Session,
        draft: EntryDraft,
        entry_id: int | None,
        resolution: Resolution | None,
    ) -> tuple[TimeEntry, list[Trim]]:
        """Общая часть добавления, правки и предпросмотра (без commit)."""
        now = self._clock.now()
        tz = self._tz()
        entry = self._get_closed(session, entry_id) if entry_id is not None else None
        get_task(session, draft.task_id)
        check_bounds(draft.started_at, draft.ended_at, now)
        if draft.ended_at - draft.started_at > MAX_ENTRY:
            raise ValidationError("Запись длиннее 16 часов — разделите её", field="ended_at")
        note = clean_note(draft.note)
        if entry is not None:
            ensure_unlocked(session, entry.started_at, entry.ended_at, tz)
        ensure_unlocked(session, draft.started_at, draft.ended_at, tz)

        trims: list[Trim] = []
        conflicts = find_overlaps(session, draft.started_at, draft.ended_at, entry_id)
        if conflicts:
            if resolution is None:
                raise OverlapError(conflicts)
            if resolution is Resolution.TRIM_OTHERS:
                trims = plan_trims(draft.started_at, draft.ended_at, conflicts)
                if trims is None:
                    raise ValidationError(
                        "Соседние записи нельзя обрезать — измените границы", field="interval"
                    )
                self._apply_trims(session, trims, tz)
            else:
                fitted = fit_interval(draft.started_at, draft.ended_at, conflicts)
                if fitted is None:
                    raise ValidationError(
                        "Свободного времени в этом интервале нет — измените границы",
                        field="interval",
                    )
                draft = replace(draft, started_at=fitted[0], ended_at=fitted[1])

        if entry is None:
            entry = TimeEntry(
                task_id=draft.task_id,
                started_at=draft.started_at,
                ended_at=draft.ended_at,
                last_seen_at=draft.ended_at,
                source=draft.source,
                is_estimate=draft.is_estimate or draft.source is EntrySource.RESTORED,
                note=note,
            )
            session.add(entry)
            session.flush()
            log_change(session, ChangeAction.ADDED, entry.id, after=EntrySnapshot.of(entry))
        else:
            before = EntrySnapshot.of(entry)
            entry.task_id = draft.task_id
            entry.started_at = draft.started_at
            entry.ended_at = draft.ended_at
            entry.last_seen_at = min(max(entry.last_seen_at, draft.started_at), draft.ended_at)
            entry.note = note
            entry.is_estimate = draft.is_estimate
            session.flush()
            session.expire(entry, ["task"])
            log_change(session, ChangeAction.UPDATED, entry.id, before=before,
                       after=EntrySnapshot.of(entry))  # fmt: skip
        return entry, trims

    def _apply_trims(self, session: Session, trims: list[Trim], tz) -> None:
        for trim in trims:
            other = self._get_closed(session, trim.entry_id)
            ensure_unlocked(session, other.started_at, other.ended_at, tz)
            before = EntrySnapshot.of(other)
            other.started_at = trim.new_started_at
            other.ended_at = trim.new_ended_at
            other.last_seen_at = min(
                max(other.last_seen_at, trim.new_started_at), trim.new_ended_at
            )
            log_change(session, ChangeAction.UPDATED, other.id, before=before,
                       after=EntrySnapshot.of(other))  # fmt: skip
        session.flush()

    def _day_period(self, day: date) -> Period:
        return day_period(day, local_tz(self._tz()))

    def _get_closed(self, session: Session, entry_id: int) -> TimeEntry:
        entry = self._get(session, entry_id)
        if entry.is_open:
            raise TimerStateError("Сначала остановите таймер")
        return entry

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
