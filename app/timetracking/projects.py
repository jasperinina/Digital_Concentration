"""Проекты и задачи (ФТ-1, ФТ-2): создание, правка, архив, удаление и сводки
«факт / план» для разделов «Проекты» (макеты Проекты 01–06).
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.core.models import DEFAULT_PROJECT_COLOR, Project, ProjectStatus, Task, TaskState
from app.timetracking.clock import Clock
from app.timetracking.errors import (
    HasTimeEntriesError,
    NotFoundError,
    TimerStateError,
    ValidationError,
)
from app.timetracking.intervals import Period, clipped_seconds, progress_percent
from app.timetracking.models import TimeEntry

NAME_MAX_LENGTH = 200
PLAN_MAX_MINUTES = 10_000 * 60

# Палитра project/* из макетов; оттенки для светлой и темной темы задает интерфейс
PROJECT_COLORS = ("indigo", "teal", "orange", "pink")


# --- формы ---


@dataclass(frozen=True)
class ProjectDraft:
    """Данные диалога «Новый проект» / правки проекта. Обязательно только название."""

    name: str
    client: str | None = None
    description: str | None = None
    status: ProjectStatus = ProjectStatus.ACTIVE
    planned_minutes: int | None = None
    color: str | None = None  # None — подобрать автоматически


@dataclass(frozen=True)
class TaskDraft:
    name: str
    planned_minutes: int | None = None
    state: TaskState = TaskState.NOT_STARTED


# --- сводки ---


@dataclass(frozen=True)
class TaskSummary:
    task_id: int
    name: str
    state: TaskState
    planned_minutes: int | None
    tracked_seconds: float
    entry_count: int
    last_entry_at: datetime | None

    @property
    def progress(self) -> int | None:
        return progress_percent(self.tracked_seconds, self.planned_minutes)

    @property
    def is_over_plan(self) -> bool:
        return self.progress is not None and self.progress > 100


@dataclass(frozen=True)
class ProjectSummary:
    """Строка списка проектов и правая колонка «Сводка» экрана проекта."""

    project_id: int
    name: str
    client: str | None
    description: str | None
    status: ProjectStatus
    color: str
    planned_minutes: int | None
    archived_at: datetime | None
    tracked_seconds: float  # за все время
    period_seconds: float  # за выбранный период, например «Учтено в ноябре»
    last_entry_at: datetime | None
    tasks: list[TaskSummary] = field(default_factory=list)

    @property
    def progress(self) -> int | None:
        return progress_percent(self.tracked_seconds, self.planned_minutes)

    @property
    def is_over_plan(self) -> bool:
        return self.progress is not None and self.progress > 100

    @property
    def task_counts(self) -> dict[TaskState, int]:
        counts = Counter(t.state for t in self.tasks)
        return {state: counts.get(state, 0) for state in TaskState}


@dataclass(frozen=True)
class DeletionImpact:
    """Что удалится вместе с проектом или задачей — показывается в подтверждении."""

    entry_count: int
    tracked_seconds: float


# --- проверки ---


def clean_name(name: str, what: str = "название") -> str:
    name = (name or "").strip()
    if not name:
        raise ValidationError(f"Укажите {what}", field="name")
    if len(name) > NAME_MAX_LENGTH:
        raise ValidationError(f"Не длиннее {NAME_MAX_LENGTH} символов", field="name")
    return name


def clean_optional(text: str | None) -> str | None:
    return (text or "").strip() or None


def clean_plan(minutes: int | None) -> int | None:
    if minutes is None or minutes == 0:
        return None
    if minutes < 0 or minutes > PLAN_MAX_MINUTES:
        raise ValidationError("План должен быть от 1 минуты до 10 000 часов", field="plan")
    return minutes


def clean_color(color: str | None) -> str | None:
    if color is not None and color not in PROJECT_COLORS:
        raise ValidationError("Неизвестный цвет проекта", field="color")
    return color


# --- сервисы ---


class ProjectService:
    def __init__(self, session_factory: sessionmaker, clock: Clock) -> None:
        self._session_factory = session_factory
        self._clock = clock

    def create(self, draft: ProjectDraft) -> Project:
        with self._session_factory.begin() as session:
            project = Project(name=clean_name(draft.name))
            self._apply(session, project, draft)
            project.color = clean_color(draft.color) or self._next_color(session)
            session.add(project)
            session.flush()
            return project

    def update(self, project_id: int, draft: ProjectDraft) -> Project:
        with self._session_factory.begin() as session:
            project = _get_project(session, project_id)
            project.name = clean_name(draft.name)
            self._apply(session, project, draft)
            if draft.color is not None:
                project.color = clean_color(draft.color)
            return project

    def archive(self, project_id: int) -> None:
        """Архив вместо удаления: проект уходит из трея и быстрого старта, записи
        и отчеты сохраняются (Проекты 02)."""
        with self._session_factory.begin() as session:
            project = _get_project(session, project_id)
            _ensure_no_running_timer(session, project_id=project_id)
            if project.archived_at is None:
                project.archived_at = self._clock.now()

    def complete(self, project_id: int) -> None:
        """«Завершить и сдать»: статус «Завершён», проект уходит в архив.
        Сравнение плана и факта при сдаче (П5 · 05) — следующий этап."""
        with self._session_factory.begin() as session:
            project = _get_project(session, project_id)
            _ensure_no_running_timer(session, project_id=project_id)
            project.status = ProjectStatus.COMPLETED
            if project.archived_at is None:
                project.archived_at = self._clock.now()

    def duplicate(self, project_id: int) -> Project:
        """Копия проекта с задачами и планом, без записей учета. Продуктовое
        предположение: копия активна, задачи начинаются заново («Не начата»)."""
        with self._session_factory.begin() as session:
            source = session.get(Project, project_id, options=[selectinload(Project.tasks)])
            if source is None:
                raise NotFoundError("Проект не найден")
            copy = Project(
                name=clean_name(f"{source.name} (копия)"[:NAME_MAX_LENGTH]),
                client=source.client,
                description=source.description,
                planned_minutes=source.planned_minutes,
                color=source.color,
                status=ProjectStatus.ACTIVE,
            )
            copy.tasks = [
                Task(name=t.name, planned_minutes=t.planned_minutes) for t in source.tasks
            ]
            session.add(copy)
            session.flush()
            return copy

    def unarchive(self, project_id: int) -> None:
        with self._session_factory.begin() as session:
            project = _get_project(session, project_id)
            project.archived_at = None
            if project.status is ProjectStatus.COMPLETED:
                # Продуктовое предположение: возвращенный из архива проект снова активен
                project.status = ProjectStatus.ACTIVE

    def deletion_impact(self, project_id: int) -> DeletionImpact:
        with self._session_factory() as session:
            _get_project(session, project_id)
            return _impact(session, Task.project_id == project_id, self._clock.now())

    def delete(self, project_id: int, confirmed_name: str) -> None:
        """Удаление проекта вместе с задачами и записями. Подтверждается вводом
        названия (правило со страницы «Спецификации»)."""
        with self._session_factory.begin() as session:
            project = _get_project(session, project_id)
            if confirmed_name.strip() != project.name:
                raise ValidationError("Название не совпадает", field="confirm")
            _ensure_no_running_timer(session, project_id=project_id)
            task_ids = select(Task.id).where(Task.project_id == project_id)
            for entry in session.scalars(select(TimeEntry).where(TimeEntry.task_id.in_(task_ids))):
                session.delete(entry)
            session.flush()
            session.delete(project)

    def get(self, project_id: int) -> Project:
        with self._session_factory() as session:
            project = session.get(Project, project_id, options=[selectinload(Project.tasks)])
            if project is None:
                raise NotFoundError("Проект не найден")
            return project

    def clients(self) -> list[str]:
        """Клиенты из уже созданных проектов — варианты для поля «Клиент»."""
        with self._session_factory() as session:
            query = (
                select(Project.client)
                .where(Project.client.is_not(None))
                .distinct()
                .order_by(func.lower(Project.client))
            )
            return list(session.scalars(query))

    def summaries(
        self, archived: bool = False, period: Period | None = None, search: str = ""
    ) -> list[ProjectSummary]:
        """Список проектов (Проекты 01): активные или архив, с учтенным временем."""
        with self._session_factory() as session:
            query = select(Project).options(selectinload(Project.tasks)).order_by(Project.id)
            query = query.where(
                Project.archived_at.is_not(None) if archived else Project.archived_at.is_(None)
            )
            projects = list(session.scalars(query))
            needle = search.strip().casefold()
            if needle:
                projects = [
                    p
                    for p in projects
                    if needle in p.name.casefold() or needle in (p.client or "").casefold()
                ]
            return _summarize(session, projects, self._clock.now(), period)

    def summary(self, project_id: int, period: Period | None = None) -> ProjectSummary:
        """Экран проекта (Проекты 05): задачи, факт и план, состояния."""
        with self._session_factory() as session:
            project = session.get(Project, project_id, options=[selectinload(Project.tasks)])
            if project is None:
                raise NotFoundError("Проект не найден")
            return _summarize(session, [project], self._clock.now(), period)[0]

    def _apply(self, session: Session, project: Project, draft: ProjectDraft) -> None:
        project.client = clean_optional(draft.client)
        project.description = clean_optional(draft.description)
        project.planned_minutes = clean_plan(draft.planned_minutes)
        project.status = draft.status
        # Статус «Завершён» переносит проект в архив (аннотация Проекты 04)
        if draft.status is ProjectStatus.COMPLETED and project.archived_at is None:
            if project.id is not None:
                _ensure_no_running_timer(session, project_id=project.id)
            project.archived_at = self._clock.now()

    @staticmethod
    def _next_color(session: Session) -> str:
        """Цвет нового проекта — наименее занятый из палитры (по порядку палитры)."""
        used = Counter(session.scalars(select(Project.color)))
        return min(PROJECT_COLORS, key=lambda c: used.get(c, 0))


class TaskService:
    def __init__(self, session_factory: sessionmaker, clock: Clock) -> None:
        self._session_factory = session_factory
        self._clock = clock

    def create(self, project_id: int, draft: TaskDraft) -> Task:
        with self._session_factory.begin() as session:
            _get_project(session, project_id)
            task = Task(project_id=project_id)
            self._apply(task, draft)
            session.add(task)
            session.flush()
            return task

    def update(self, task_id: int, draft: TaskDraft) -> Task:
        with self._session_factory.begin() as session:
            task = _get_task(session, task_id)
            self._apply(task, draft)
            return task

    def set_state(self, task_id: int, state: TaskState) -> None:
        with self._session_factory.begin() as session:
            _get_task(session, task_id).state = state

    def deletion_impact(self, task_id: int) -> DeletionImpact:
        with self._session_factory() as session:
            _get_task(session, task_id)
            return _impact(session, Task.id == task_id, self._clock.now())

    def delete(self, task_id: int, with_entries: bool = False) -> None:
        """Задачу с записями учета можно удалить только вместе с ними и только после
        подтверждения (with_entries=True), иначе — HasTimeEntriesError."""
        with self._session_factory.begin() as session:
            task = _get_task(session, task_id)
            _ensure_no_running_timer(session, task_id=task_id)
            entries = list(session.scalars(select(TimeEntry).where(TimeEntry.task_id == task_id)))
            if entries and not with_entries:
                impact = _impact(session, Task.id == task_id, self._clock.now())
                raise HasTimeEntriesError(impact.entry_count, impact.tracked_seconds)
            for entry in entries:
                session.delete(entry)
            session.flush()
            session.delete(task)

    def recent(self, limit: int = 5) -> list[Task]:
        """Недавние задачи для быстрого старта и смены задачи (H03): последние по
        времени записи, только из проектов вне архива."""
        with self._session_factory() as session:
            last_used = func.max(TimeEntry.started_at).label("last_used")
            query = (
                select(Task)
                .join(TimeEntry, TimeEntry.task_id == Task.id)
                .join(Project, Project.id == Task.project_id)
                .options(selectinload(Task.project))
                .where(Project.archived_at.is_(None), Task.state != TaskState.DONE)
                .group_by(Task.id)
                .order_by(last_used.desc())
                .limit(limit)
            )
            return list(session.scalars(query))

    def search(self, query: str, limit: int = 8) -> list[Task]:
        """Поиск задачи для старта и переключения (трей): по задаче, проекту и клиенту,
        только незавершенные задачи проектов вне архива. Сравнение в Python: LOWER
        в SQLite не понимает кириллицу."""
        needle = query.strip().casefold()
        with self._session_factory() as session:
            tasks = session.scalars(
                select(Task)
                .join(Project, Project.id == Task.project_id)
                .options(selectinload(Task.project))
                .where(Project.archived_at.is_(None), Task.state != TaskState.DONE)
                .order_by(Task.id)
            )
            found = [
                t
                for t in tasks
                if not needle
                or needle in t.name.casefold()
                or needle in t.project.name.casefold()
                or needle in (t.project.client or "").casefold()
            ]
        return found[:limit]

    def for_history(self, include_task_ids: tuple[int, ...] = ()) -> list[Task]:
        """Задачи для выбора в записи истории: все задачи проектов вне архива (и готовые —
        время могли забыть учесть) плюс задачи include_task_ids, даже из архива.
        Порядок: проект, затем задача по созданию."""
        with self._session_factory() as session:
            tasks = session.scalars(
                select(Task)
                .join(Project, Project.id == Task.project_id)
                .options(selectinload(Task.project))
                .where(Project.archived_at.is_(None) | Task.id.in_(include_task_ids))
                .order_by(Project.name, Task.id)
            )
            return list(tasks)

    @staticmethod
    def _apply(task: Task, draft: TaskDraft) -> None:
        task.name = clean_name(draft.name)
        task.planned_minutes = clean_plan(draft.planned_minutes)
        task.state = draft.state


# --- общие функции ---


def _get_project(session: Session, project_id: int) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise NotFoundError("Проект не найден")
    return project


def _get_task(session: Session, task_id: int) -> Task:
    task = session.get(Task, task_id)
    if task is None:
        raise NotFoundError("Задача не найдена")
    return task


def _ensure_no_running_timer(
    session: Session, project_id: int | None = None, task_id: int | None = None
) -> None:
    query = select(TimeEntry.id).join(Task).where(TimeEntry.ended_at.is_(None))
    if project_id is not None:
        query = query.where(Task.project_id == project_id)
    if task_id is not None:
        query = query.where(Task.id == task_id)
    if session.scalar(query) is not None:
        raise TimerStateError("Сначала остановите таймер")


def _impact(session: Session, task_filter, now: datetime) -> DeletionImpact:
    rows = session.execute(
        select(TimeEntry.started_at, TimeEntry.ended_at).join(Task).where(task_filter)
    ).all()
    return DeletionImpact(len(rows), sum(clipped_seconds(s, e, now) for s, e in rows))


def _summarize(
    session: Session, projects: list[Project], now: datetime, period: Period | None
) -> list[ProjectSummary]:
    """Сводки по проектам. Длительности считаются в Python: открытая запись идет до now,
    а записи на границе периода обрезаются по нему."""
    task_ids = [t.id for p in projects for t in p.tasks]
    rows = (
        session.execute(
            select(TimeEntry.task_id, TimeEntry.started_at, TimeEntry.ended_at).where(
                TimeEntry.task_id.in_(task_ids)
            )
        ).all()
        if task_ids
        else []
    )
    by_task: dict[int, list[tuple[datetime, datetime | None]]] = defaultdict(list)
    for task_id, started_at, ended_at in rows:
        by_task[task_id].append((started_at, ended_at))

    result = []
    for project in projects:
        tasks = []
        period_seconds = 0.0
        for task in project.tasks:
            intervals = by_task.get(task.id, [])
            if period is not None:
                period_seconds += sum(clipped_seconds(s, e, now, period) for s, e in intervals)
            tasks.append(
                TaskSummary(
                    task_id=task.id,
                    name=task.name,
                    state=task.state,
                    planned_minutes=task.planned_minutes,
                    tracked_seconds=sum(clipped_seconds(s, e, now) for s, e in intervals),
                    entry_count=len(intervals),
                    last_entry_at=max((s for s, _ in intervals), default=None),
                )
            )
        tracked = sum(t.tracked_seconds for t in tasks)
        result.append(
            ProjectSummary(
                project_id=project.id,
                name=project.name,
                client=project.client,
                description=project.description,
                status=project.status,
                color=project.color or DEFAULT_PROJECT_COLOR,
                planned_minutes=project.planned_minutes,
                archived_at=project.archived_at,
                tracked_seconds=tracked,
                period_seconds=period_seconds if period is not None else tracked,
                last_entry_at=max(
                    (t.last_entry_at for t in tasks if t.last_entry_at), default=None
                ),
                tasks=tasks,
            )
        )
    return result
