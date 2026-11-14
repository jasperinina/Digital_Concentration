from datetime import UTC, datetime

import pytest

from app.core.events import TimerEvents
from app.timetracking.clock import FakeClock
from app.timetracking.entries import EntryService
from app.timetracking.projects import ProjectDraft, ProjectService, TaskDraft, TaskService
from app.timetracking.timer import TimerService

# Понедельник, 10 ноября 2026, 09:00 UTC
T0 = datetime(2026, 11, 10, 9, 0, tzinfo=UTC)


def at(hour: int, minute: int = 0, day: int = 10) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=UTC)


@pytest.fixture
def clock():
    return FakeClock(T0)


@pytest.fixture
def events():
    return TimerEvents()


@pytest.fixture
def projects(session_factory, clock):
    return ProjectService(session_factory, clock)


@pytest.fixture
def tasks(session_factory, clock):
    return TaskService(session_factory, clock)


@pytest.fixture
def entries(session_factory, clock):
    return EntryService(session_factory, clock)


@pytest.fixture
def timer(session_factory, clock, events):
    return TimerService(session_factory, clock, events)


@pytest.fixture
def project(projects):
    return projects.create(ProjectDraft(name="Редизайн сайта", client="Студия «Север»"))


@pytest.fixture
def task(tasks, project):
    return tasks.create(project.id, TaskDraft(name="Макет главной", planned_minutes=20 * 60))


@pytest.fixture
def other_task(tasks, project):
    return tasks.create(project.id, TaskDraft(name="Адаптивная вёрстка"))
