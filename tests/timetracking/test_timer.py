from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.models import TaskState
from app.timetracking.errors import OverlapError, TimerStateError, ValidationError
from app.timetracking.intervals import Period
from app.timetracking.models import EntrySource, TimeEntry
from app.timetracking.timer import TimerService, TimerState
from tests.timetracking.conftest import T0, at


def all_entries(session_factory) -> list[TimeEntry]:
    with session_factory() as s:
        return list(s.scalars(select(TimeEntry).order_by(TimeEntry.started_at)))


def test_start_opens_entry_immediately(timer, task, session_factory):
    status = timer.start(task.id)

    assert status.state is TimerState.RUNNING
    assert status.task_name == "Макет главной"
    assert status.project_name == "Редизайн сайта"
    [entry] = all_entries(session_factory)
    assert entry.started_at == T0 and entry.ended_at is None
    assert entry.source is EntrySource.TIMER


def test_ten_minute_session_is_exact(timer, task, clock, entries):
    """Показатель успеха: сеанс 10 мин учитывается с отклонением не более 1 мин."""
    timer.start(task.id)
    clock.advance(minutes=10)
    timer.stop()

    [entry] = entries.in_period(Period(T0, T0 + timedelta(hours=1)))
    assert entry.duration_seconds(clock.now()) == 600


def test_pause_closes_entry_and_resume_opens_new(timer, task, clock, session_factory):
    timer.start(task.id)
    clock.advance(minutes=25)
    assert timer.pause().state is TimerState.PAUSED
    clock.advance(minutes=5)
    status = timer.resume()
    clock.advance(minutes=15)
    timer.stop()

    assert status.task_id == task.id
    first, second = all_entries(session_factory)
    assert (first.started_at, first.ended_at) == (at(9), at(9, 25))
    assert (second.started_at, second.ended_at) == (at(9, 30), at(9, 45))


def test_switching_task_closes_current_and_opens_new(
    timer, task, other_task, clock, events, session_factory
):
    switched = []
    events.task_switched.connect(lambda old, new: switched.append((old, new)))

    timer.start(task.id)
    clock.advance(minutes=40)
    status = timer.start(other_task.id)

    assert status.task_id == other_task.id
    first, second = all_entries(session_factory)
    assert first.ended_at == second.started_at == at(9, 40)
    assert second.ended_at is None
    assert switched == [(task.id, other_task.id)]


def test_starting_same_task_again_is_noop(timer, task, clock, session_factory):
    timer.start(task.id)
    clock.advance(minutes=1)
    timer.start(task.id)
    assert len(all_entries(session_factory)) == 1


def test_database_allows_only_one_open_entry(session_factory, task):
    with session_factory() as s:
        s.add_all(
            [
                TimeEntry(task_id=task.id, started_at=at(8), last_seen_at=at(8)),
                TimeEntry(task_id=task.id, started_at=at(9), last_seen_at=at(9)),
            ]
        )
        with pytest.raises(IntegrityError):
            s.commit()


def test_events_follow_state_machine(timer, task, clock, events):
    log = []
    for name in ("task_started", "timer_paused", "timer_resumed", "timer_stopped"):
        getattr(events, name).connect(lambda *args, n=name: log.append((n, *args)))

    timer.start(task.id)
    clock.advance(minutes=1)
    timer.pause()
    timer.resume()
    clock.advance(minutes=1)
    timer.stop()

    assert log == [
        ("task_started", task.id),
        ("timer_paused", task.id),
        ("timer_resumed", task.id),
        ("timer_stopped", task.id),
    ]


def test_invalid_transitions_raise(timer, task):
    with pytest.raises(TimerStateError):
        timer.pause()
    with pytest.raises(TimerStateError):
        timer.resume()
    with pytest.raises(TimerStateError):
        timer.stop()


def test_stop_in_same_second_leaves_no_empty_entry(timer, task, session_factory):
    timer.start(task.id)
    timer.stop()
    assert all_entries(session_factory) == []


def test_stop_from_pause_keeps_closed_entry(timer, task, clock, session_factory):
    timer.start(task.id)
    clock.advance(minutes=5)
    timer.pause()
    assert timer.stop().state is TimerState.STOPPED
    assert len(all_entries(session_factory)) == 1


def test_start_sets_task_in_progress(timer, task, tasks, project, projects):
    timer.start(task.id)
    states = {t.task_id: t.state for t in projects.summary(project.id).tasks}
    assert states[task.id] is TaskState.IN_PROGRESS


def test_retroactive_start(timer, task, clock, session_factory):
    clock.advance(minutes=30)
    timer.start(task.id, started_at=at(9, 10))
    [entry] = all_entries(session_factory)
    assert entry.started_at == at(9, 10)


def test_retroactive_start_cannot_overlap_previous_entry(timer, task, other_task, clock):
    timer.start(task.id)
    clock.advance(minutes=30)
    timer.stop()
    clock.advance(minutes=30)
    with pytest.raises(OverlapError):
        timer.start(other_task.id, started_at=at(9, 20))
    assert timer.state is TimerState.STOPPED


def test_retroactive_start_cannot_be_in_future(timer, task):
    with pytest.raises(ValidationError):
        timer.start(task.id, started_at=T0 + timedelta(minutes=5))


def test_cannot_start_task_of_archived_project(timer, task, project, projects):
    projects.archive(project.id)
    with pytest.raises(ValidationError):
        timer.start(task.id)


def test_heartbeat_saves_last_activity(timer, task, clock, session_factory):
    timer.start(task.id)
    clock.advance(seconds=30)
    timer.heartbeat()
    clock.advance(seconds=30)
    timer.heartbeat(active_at=at(9) + timedelta(seconds=45))

    [entry] = all_entries(session_factory)
    assert entry.last_seen_at == at(9) + timedelta(seconds=45)


def test_restart_with_open_entry_asks_for_end(timer, task, clock, session_factory, events):
    """ФТ-6: после перезапуска открытая запись — незавершенная сессия; по умолчанию
    предлагается время последней активности."""
    timer.start(task.id)
    clock.advance(minutes=92)
    timer.heartbeat()
    clock.advance(hours=14)  # компьютер спал

    restarted = TimerService(session_factory, clock, events)
    status = restarted.status()
    assert status.state is TimerState.UNFINISHED
    assert status.last_seen_at == at(10, 32)
    with pytest.raises(TimerStateError):
        restarted.start(task.id)

    restarted.resolve_unfinished(status.last_seen_at)
    assert restarted.state is TimerState.STOPPED
    [entry] = all_entries(session_factory)
    assert entry.ended_at == at(10, 32)


def test_unfinished_end_must_be_after_start(timer, task, clock, session_factory):
    timer.start(task.id)
    clock.advance(hours=1)
    restarted = TimerService(session_factory, clock)
    with pytest.raises(ValidationError):
        restarted.resolve_unfinished(at(8))
    assert restarted.state is TimerState.UNFINISHED
