import pytest

from app.core.models import ProjectStatus, TaskState
from app.timetracking.entries import EntryDraft
from app.timetracking.errors import HasTimeEntriesError, TimerStateError, ValidationError
from app.timetracking.intervals import Period
from app.timetracking.projects import PROJECT_COLORS, ProjectDraft, TaskDraft
from tests.timetracking.conftest import at


def test_only_name_is_required(projects):
    project = projects.create(ProjectDraft(name="  Брендбук "))
    assert project.name == "Брендбук"
    assert project.client is None
    assert project.status is ProjectStatus.ACTIVE
    assert project.color in PROJECT_COLORS


@pytest.mark.parametrize("name", ["", "   ", "x" * 201])
def test_invalid_name_is_rejected(projects, name):
    with pytest.raises(ValidationError) as error:
        projects.create(ProjectDraft(name=name))
    assert error.value.field == "name"


def test_new_projects_get_different_colors(projects):
    colors = [projects.create(ProjectDraft(name=f"П{i}")).color for i in range(4)]
    assert sorted(colors) == sorted(PROJECT_COLORS)


def test_completed_status_moves_project_to_archive(projects, project, clock):
    projects.update(project.id, ProjectDraft(name=project.name, status=ProjectStatus.COMPLETED))

    assert projects.summaries() == []
    [archived] = projects.summaries(archived=True)
    assert archived.archived_at == clock.now()

    projects.unarchive(project.id)
    [active] = projects.summaries()
    assert active.status is ProjectStatus.ACTIVE


def test_cannot_archive_project_with_running_timer(projects, project, task, timer):
    timer.start(task.id)
    with pytest.raises(TimerStateError):
        projects.archive(project.id)


def test_clients_are_distinct_and_sorted(projects):
    for name, client in [
        ("А", "Кофейня «Зерно»"),
        ("Б", "Студия «Север»"),
        ("В", "Кофейня «Зерно»"),
    ]:
        projects.create(ProjectDraft(name=name, client=client))
    projects.create(ProjectDraft(name="Без клиента"))
    assert projects.clients() == ["Кофейня «Зерно»", "Студия «Север»"]


def test_search_by_name_and_client(projects, project):
    projects.create(ProjectDraft(name="Лендинг", client="Кофейня"))
    assert [p.name for p in projects.summaries(search="север")] == ["Редизайн сайта"]
    assert [p.name for p in projects.summaries(search="ЛЕНД")] == ["Лендинг"]


def test_project_summary_fact_and_plan(projects, project, task, other_task, entries, timer, clock):
    """Контрольный набор данных: итоги по задачам и проекту, перерасход, открытая запись."""
    projects.update(project.id, ProjectDraft(name=project.name, planned_minutes=40 * 60))
    entries.add(EntryDraft(task.id, at(1), at(7)))  # 6 ч
    entries.add(EntryDraft(other_task.id, at(7), at(8, 30)))  # 1,5 ч
    timer.start(task.id)
    clock.advance(minutes=30)  # еще 30 мин идет таймер

    summary = projects.summary(project.id)
    by_name = {t.name: t for t in summary.tasks}
    assert by_name["Макет главной"].tracked_seconds == 6.5 * 3600
    assert by_name["Макет главной"].entry_count == 2
    assert by_name["Макет главной"].progress == 33  # 6,5 из 20 ч
    assert by_name["Адаптивная вёрстка"].progress is None  # без плана
    assert summary.tracked_seconds == 8 * 3600
    assert summary.progress == 20
    assert summary.task_counts == {
        TaskState.NOT_STARTED: 1,
        TaskState.IN_PROGRESS: 1,
        TaskState.DONE: 0,
    }
    assert summary.last_entry_at == at(9)


def test_period_seconds_are_clipped(projects, project, task, entries):
    entries.add(EntryDraft(task.id, at(22, 0, day=9), at(2, 0, day=10)))
    day = Period(at(0, 0, day=10), at(0, 0, day=11))
    [summary] = projects.summaries(period=day)
    assert summary.period_seconds == 2 * 3600
    assert summary.tracked_seconds == 4 * 3600


def test_over_plan_task(projects, project, tasks, entries):
    small = tasks.create(project.id, TaskDraft(name="Первый экран", planned_minutes=60))
    entries.add(EntryDraft(small.id, at(6), at(7, 30)))
    [summary] = [t for t in projects.summary(project.id).tasks if t.task_id == small.id]
    assert summary.progress == 150
    assert summary.is_over_plan


def test_task_with_entries_needs_confirmation(tasks, task, entries):
    entries.add(EntryDraft(task.id, at(7), at(8)))
    with pytest.raises(HasTimeEntriesError) as error:
        tasks.delete(task.id)
    assert error.value.entry_count == 1
    assert error.value.tracked_seconds == 3600

    tasks.delete(task.id, with_entries=True)
    assert entries.in_period(Period(at(0), at(9))) == []


def test_task_without_entries_is_deleted_directly(tasks, project, projects, other_task):
    tasks.delete(other_task.id)
    assert projects.summary(project.id).tasks == []


def test_project_delete_requires_typed_name(projects, project, task, entries):
    entries.add(EntryDraft(task.id, at(7), at(8)))
    impact = projects.deletion_impact(project.id)
    assert (impact.entry_count, impact.tracked_seconds) == (1, 3600)

    with pytest.raises(ValidationError):
        projects.delete(project.id, confirmed_name="Редизайн")
    projects.delete(project.id, confirmed_name="Редизайн сайта")
    assert projects.summaries() == []
    assert entries.in_period(Period(at(0), at(9))) == []


def test_recent_tasks_for_quick_switch(tasks, task, other_task, entries, project, projects):
    entries.add(EntryDraft(task.id, at(6), at(7)))
    entries.add(EntryDraft(other_task.id, at(7), at(8)))
    assert [t.name for t in tasks.recent()] == ["Адаптивная вёрстка", "Макет главной"]

    tasks.set_state(other_task.id, TaskState.DONE)
    assert [t.name for t in tasks.recent()] == ["Макет главной"]

    projects.archive(project.id)
    assert tasks.recent() == []


def test_plan_validation(tasks, project):
    no_plan = tasks.create(project.id, TaskDraft(name="Без плана", planned_minutes=0))
    assert no_plan.planned_minutes is None
    with pytest.raises(ValidationError):
        tasks.create(project.id, TaskDraft(name="Ошибка", planned_minutes=-5))
