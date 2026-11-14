"""Модели данных подсистемы учета времени.

Основная таблица — time_entry: каждая запись — непрерывный интервал работы по задаче.
Пауза закрывает запись, продолжение открывает новую, поэтому итог за период —
сумма длительностей записей.
"""

from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import JSON, CheckConstraint, Date, ForeignKey, Index, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, UTCDateTime, str_enum_column, utc_now
from app.core.models import Task


class EntrySource(StrEnum):
    TIMER = "timer"  # измерено таймером
    MANUAL = "manual"  # добавлено вручную
    RESTORED = "restored"  # восстановлен пропуск в истории (всегда с пометкой «оценка»)


class TimeEntry(Base):
    __tablename__ = "time_entry"
    __table_args__ = (
        CheckConstraint("ended_at IS NULL OR ended_at > started_at", name="ends_after_start"),
        # Инвариант таймера: открыта не более одной записи. Индекс по константному
        # выражению с условием ended_at IS NULL допускает только одну такую строку.
        Index(
            "uq_time_entry_single_open",
            func.coalesce(text("ended_at"), 0),
            unique=True,
            sqlite_where=text("ended_at IS NULL"),
        ),
        Index("ix_time_entry_started_at", "started_at"),
        Index("ix_time_entry_task_id", "task_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # RESTRICT: задачу с записями нельзя удалить случайно — сервис удаляет записи явно
    task_id: Mapped[int] = mapped_column(ForeignKey("task.id", ondelete="RESTRICT"))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)  # NULL — учет идет
    source: Mapped[EntrySource] = mapped_column(
        str_enum_column(EntrySource), default=EntrySource.TIMER
    )
    is_estimate: Mapped[bool] = mapped_column(default=False)
    note: Mapped[str | None] = mapped_column(Text)
    # Последняя подтвержденная активность пользователя во время открытой записи;
    # по ней предлагается конец незавершенной сессии после сбоя или сна
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)
    # --- история (миграция 0003) ---
    # Пользователь посмотрел очень длинную запись и оставил ее как есть (П3 · 01б)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    task: Mapped[Task] = relationship()

    @property
    def is_open(self) -> bool:
        return self.ended_at is None

    def duration_seconds(self, now: datetime) -> float:
        """Длительность записи; у открытой записи — до момента now."""
        return ((self.ended_at or now) - self.started_at).total_seconds()


class DayConfirmation(Base):
    """Подтвержденный день истории (П3 · 05). День — календарная дата в часовом поясе
    пользователя. Записи подтвержденного дня защищены от правки до разблокировки."""

    __tablename__ = "day_confirmation"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    confirmed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class ChangeAction(StrEnum):
    ADDED = "added"
    UPDATED = "updated"
    DELETED = "deleted"
    RESTORED = "restored"  # отмена удаления
    SPLIT = "split"
    REVIEWED = "reviewed"  # длинная запись оставлена как есть
    DAY_CONFIRMED = "day_confirmed"
    DAY_UNLOCKED = "day_unlocked"


class HistoryChange(Base):
    """Журнал правок истории: что изменил пользователь вручную (таймер сюда не пишет).
    Нужен для доверия к отчету (П3 · 05б, 07; П4 · 06 — история проекта).
    Состояние записи до и после хранится снимком: запись могли удалить."""

    __tablename__ = "history_change"
    __table_args__ = (Index("ix_history_change_created_at", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    action: Mapped[ChangeAction] = mapped_column(str_enum_column(ChangeAction))
    entry_id: Mapped[int | None]  # без внешнего ключа: запись могла быть удалена
    day: Mapped[date | None] = mapped_column(Date)
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict | None] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
