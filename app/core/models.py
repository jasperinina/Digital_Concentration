"""Общие модели данных.

Project и Task используют обе подсистемы: учет времени ведет по ним записи,
концентрация привязывает к ним профили. Подсистема учета времени расширяет эти
модели новыми полями, не меняя существующие (см. соглашение о взаимодействии подсистем).
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, UTCDateTime, str_enum_column, utc_now


class ProjectStatus(StrEnum):
    ACTIVE = "active"  # «Активный»
    ON_HOLD = "on_hold"  # «На паузе»
    COMPLETED = "completed"  # «Завершён» — проект уходит в архив


class TaskState(StrEnum):
    NOT_STARTED = "not_started"  # «Не начата»
    IN_PROGRESS = "in_progress"  # «В работе»
    DONE = "done"  # «Готова»


DEFAULT_PROJECT_COLOR = "indigo"


class Project(Base):
    __tablename__ = "project"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    # --- учет времени (миграция 0002) ---
    client: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ProjectStatus] = mapped_column(
        str_enum_column(ProjectStatus),
        default=ProjectStatus.ACTIVE,
        server_default=ProjectStatus.ACTIVE.value,
    )
    planned_minutes: Mapped[int | None]
    # Ключ цвета из палитры project/* макетов (indigo, teal, …), а не hex:
    # конкретный оттенок зависит от темы оформления
    color: Mapped[str] = mapped_column(
        String(20), default=DEFAULT_PROJECT_COLOR, server_default=DEFAULT_PROJECT_COLOR
    )
    archived_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    tasks: Mapped[list["Task"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="Task.id"
    )

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None


class Task(Base):
    __tablename__ = "task"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    planned_minutes: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    # --- учет времени (миграция 0002) ---
    state: Mapped[TaskState] = mapped_column(
        str_enum_column(TaskState),
        default=TaskState.NOT_STARTED,
        server_default=TaskState.NOT_STARTED.value,
    )

    project: Mapped[Project] = relationship(back_populates="tasks")

    @property
    def full_name(self) -> str:
        return f"{self.project.name} / {self.name}"


class AppSetting(Base):
    """Настройки «ключ — значение». Ключи имеют префикс подсистемы: focus., tt."""

    __tablename__ = "app_setting"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(String(1000))
