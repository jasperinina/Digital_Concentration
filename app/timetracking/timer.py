"""Таймер учета времени — конечный автомат (отчет, раздел 5.2).

Состояния: остановлен → идет учет ⇄ пауза; незавершенная сессия — запись осталась
открытой после закрытия приложения, сна или сбоя. Инвариант: в любой момент открыта
не более одной записи time_entry (его дополнительно гарантирует уникальный индекс в БД).

Пауза закрывает запись, продолжение открывает новую запись той же задачи. Запуск
другой задачи закрывает текущую запись и открывает новую в тот же момент (ФТ-4).
Начало записи сохраняется сразу, а отметка последней активности — при каждом вызове
heartbeat (интерфейс вызывает его раз в 30 с), поэтому при сбое теряется не больше
30 с (ФТ-5, НФТ-4).
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, sessionmaker

from app.core.events import TimerEvents
from app.core.models import Task, TaskState
from app.timetracking.clock import Clock
from app.timetracking.entries import check_interval, get_task
from app.timetracking.errors import TimerStateError, ValidationError
from app.timetracking.models import EntrySource, TimeEntry

HEARTBEAT_INTERVAL_S = 30


class TimerState(StrEnum):
    STOPPED = "stopped"
    RUNNING = "running"
    PAUSED = "paused"
    UNFINISHED = "unfinished"  # после перезапуска нужно уточнить конец прошлой сессии


@dataclass(frozen=True)
class TimerStatus:
    """Снимок состояния таймера для интерфейса."""

    state: TimerState
    task_id: int | None = None
    task_name: str | None = None
    project_name: str | None = None
    project_color: str | None = None
    entry_id: int | None = None
    started_at: datetime | None = None  # начало текущей записи
    last_seen_at: datetime | None = None

    def elapsed_seconds(self, now: datetime) -> float:
        if self.state is not TimerState.RUNNING or self.started_at is None:
            return 0.0
        return max((now - self.started_at).total_seconds(), 0.0)


STOPPED = TimerStatus(TimerState.STOPPED)


class TimerService:
    def __init__(
        self, session_factory: sessionmaker, clock: Clock, events: TimerEvents | None = None
    ) -> None:
        self._session_factory = session_factory
        self._clock = clock
        self._events = events
        self._state = TimerState.STOPPED
        self._task_id: int | None = None  # задача текущей записи или запомненная на паузе
        self._entry_id: int | None = None  # открытая запись
        self._restore()

    # --- чтение состояния ---

    @property
    def state(self) -> TimerState:
        return self._state

    def status(self) -> TimerStatus:
        if self._state is TimerState.STOPPED:
            return STOPPED
        with self._session_factory() as session:
            task = session.get(Task, self._task_id, options=[joinedload(Task.project)])
            if task is None:  # задачу удалили во время паузы
                self._reset()
                return STOPPED
            entry = session.get(TimeEntry, self._entry_id) if self._entry_id else None
            return TimerStatus(
                state=self._state,
                task_id=task.id,
                task_name=task.name,
                project_name=task.project.name,
                project_color=task.project.color,
                entry_id=entry.id if entry else None,
                started_at=entry.started_at if entry else None,
                last_seen_at=entry.last_seen_at if entry else None,
            )

    # --- переходы ---

    def start(self, task_id: int, started_at: datetime | None = None) -> TimerStatus:
        """Запуск задачи. Если идет другая задача — переключение (ФТ-4).
        started_at — старт задним числом (не раньше начала текущей записи)."""
        self._require_not_unfinished()
        if self._state is TimerState.RUNNING and self._task_id == task_id and not started_at:
            return self.status()

        now = self._clock.now()
        at = started_at or now
        previous_task_id = self._task_id if self._state is TimerState.RUNNING else None
        with self._session_factory.begin() as session:
            task = get_task(session, task_id)
            if task.project.is_archived:
                raise ValidationError("Проект в архиве — верните его из архива, чтобы вести учет")
            if self._state is TimerState.RUNNING:
                self._close(session, at, explicit=started_at is not None)
            entry = self._open(session, task, at, now)
        self._state, self._task_id, self._entry_id = TimerState.RUNNING, task_id, entry.id

        if previous_task_id is not None and previous_task_id != task_id:
            self._emit("task_switched", previous_task_id, task_id)
        else:
            self._emit("task_started", task_id)
        return self.status()

    def pause(self, at: datetime | None = None) -> TimerStatus:
        self._require(TimerState.RUNNING, "Таймер не запущен")
        with self._session_factory.begin() as session:
            self._close(session, at or self._clock.now(), explicit=at is not None)
        self._state, self._entry_id = TimerState.PAUSED, None
        self._emit("timer_paused", self._task_id)
        return self.status()

    def resume(self) -> TimerStatus:
        self._require(TimerState.PAUSED, "Таймер не на паузе")
        now = self._clock.now()
        with self._session_factory.begin() as session:
            task = session.get(Task, self._task_id)
            if task is None:
                self._reset()
                raise TimerStateError("Задача удалена")
            entry = self._open(session, task, now, now)
        self._state, self._entry_id = TimerState.RUNNING, entry.id
        self._emit("timer_resumed", self._task_id)
        return self.status()

    def stop(self, at: datetime | None = None) -> TimerStatus:
        if self._state not in (TimerState.RUNNING, TimerState.PAUSED):
            raise TimerStateError("Таймер не запущен")
        task_id = self._task_id
        if self._state is TimerState.RUNNING:
            with self._session_factory.begin() as session:
                self._close(session, at or self._clock.now(), explicit=at is not None)
        self._reset()
        self._emit("timer_stopped", task_id)
        return STOPPED

    def heartbeat(self, active_at: datetime | None = None) -> None:
        """Сохраняет отметку последней активности открытой записи.
        active_at — время последнего ввода (по умолчанию — сейчас)."""
        if self._state is not TimerState.RUNNING:
            return
        moment = min(active_at or self._clock.now(), self._clock.now())
        with self._session_factory.begin() as session:
            entry = session.get(TimeEntry, self._entry_id)
            if entry is not None and moment > entry.last_seen_at:
                entry.last_seen_at = moment

    # --- незавершенная сессия (ФТ-6) ---

    def mark_unfinished(self) -> TimerStatus:
        """Компьютер выходил из сна, пока шел учет: запись остается открытой, а конец
        сессии уточняет пользователь — так же, как после перезапуска (П2 · 08)."""
        self._require(TimerState.RUNNING, "Таймер не запущен")
        self._state = TimerState.UNFINISHED
        return self.status()

    def resolve_unfinished(self, ended_at: datetime) -> TimerStatus:
        """Закрывает запись, оставшуюся открытой после перезапуска или сна.
        По умолчанию интерфейс предлагает ended_at = last_seen_at."""
        self._require(TimerState.UNFINISHED, "Нет незавершенной сессии")
        task_id = self._task_id
        with self._session_factory.begin() as session:
            self._close(session, ended_at, explicit=True)
        self._reset()
        self._emit("timer_stopped", task_id)
        return STOPPED

    # --- внутреннее ---

    def _restore(self) -> None:
        """При запуске приложения открытая запись означает незавершенную сессию."""
        with self._session_factory() as session:
            entry = session.scalar(select(TimeEntry).where(TimeEntry.ended_at.is_(None)))
        if entry is not None:
            self._state = TimerState.UNFINISHED
            self._task_id, self._entry_id = entry.task_id, entry.id

    def _open(self, session: Session, task: Task, at: datetime, now: datetime) -> TimeEntry:
        check_interval(session, at, None, now)
        # Продуктовое предположение: запуск таймера переводит задачу «Не начата» в «В работе»
        if task.state is TaskState.NOT_STARTED:
            task.state = TaskState.IN_PROGRESS
        entry = TimeEntry(
            task_id=task.id, started_at=at, last_seen_at=now, source=EntrySource.TIMER
        )
        session.add(entry)
        session.flush()
        return entry

    def _close(self, session: Session, at: datetime, explicit: bool) -> None:
        """Закрывает открытую запись в момент at. Нулевая запись (старт и стоп в одну
        секунду) удаляется. Явно указанный момент проверяется на допустимость."""
        entry = session.get(TimeEntry, self._entry_id)
        if entry is None:
            return
        now = self._clock.now()
        if at > now:
            raise ValidationError("Конец не может быть в будущем", field="ended_at")
        if at < entry.started_at or (explicit and at == entry.started_at):
            raise ValidationError("Конец должен быть позже начала записи", field="ended_at")
        if at == entry.started_at:
            session.delete(entry)
        else:
            entry.ended_at = at
            entry.last_seen_at = min(max(entry.last_seen_at, entry.started_at), at)
        session.flush()

    def _require(self, state: TimerState, message: str) -> None:
        if self._state is not state:
            raise TimerStateError(message)

    def _require_not_unfinished(self) -> None:
        if self._state is TimerState.UNFINISHED:
            raise TimerStateError("Сначала уточните, когда закончилась прошлая сессия")

    def _reset(self) -> None:
        self._state, self._task_id, self._entry_id = TimerState.STOPPED, None, None

    def _emit(self, signal: str, *args: int) -> None:
        if self._events is not None:
            getattr(self._events, signal).emit(*args)
