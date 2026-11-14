"""История (П3): правка с пересечениями, «было / стало», разделение, удаление
с отменой, подтверждение и разблокировка дней, журнал правок.

Часовой пояс пользователя — UTC, «сейчас» — 10 ноября 09:00 (см. conftest)."""

from datetime import UTC, date, timedelta

import pytest
from sqlalchemy import select

from app.timetracking.entries import EntryDraft, Resolution
from app.timetracking.errors import (
    DayLockedError,
    OverlapError,
    TimerStateError,
    ValidationError,
)
from app.timetracking.history import DayStatus
from app.timetracking.models import ChangeAction, EntrySource, HistoryChange, TimeEntry
from app.timetracking.module import TimeTracking
from app.timetracking.projects import ProjectDraft, TaskDraft
from tests.timetracking.conftest import at

YESTERDAY = date(2026, 11, 9)
TODAY = date(2026, 11, 10)


@pytest.fixture
def tt(session_factory, clock):
    return TimeTracking(session_factory, clock, tz=lambda: UTC)


@pytest.fixture
def call_task(tt):
    """Задача другого проекта — как «Созвон с клиентом» в макете П3 · 04."""
    project = tt.projects.create(ProjectDraft(name="Студия «Север»"))
    return tt.tasks.create(project.id, TaskDraft(name="Созвон с клиентом"))


def actions(session_factory):
    with session_factory() as session:
        return [c.action for c in session.scalars(select(HistoryChange).order_by("id"))]


# --- пересечения и «было / стало» ---


def test_overlap_requires_resolution(tt, task, call_task):
    tt.entries.add(EntryDraft(task.id, at(13, 0, 9), at(14, 25, 9)))
    with pytest.raises(OverlapError):
        tt.entries.add(EntryDraft(call_task.id, at(14, 10, 9), at(15, 10, 9)))


def test_preview_shows_before_after_and_saves_nothing(tt, session_factory, task, call_task):
    macket = tt.entries.add(EntryDraft(task.id, at(13, 0, 9), at(14, 25, 9)))
    call = tt.entries.add(EntryDraft(call_task.id, at(14, 25, 9), at(15, 10, 9)))
    draft = EntryDraft(call_task.id, at(14, 10, 9), at(15, 10, 9))

    options = tt.entries.overlap_options(draft, call.id)
    assert [c.entry_id for c in options.conflicts] == [macket.id]
    assert options.trims[0].new_ended_at == at(14, 10, 9)
    assert options.fitted == (at(14, 25, 9), at(15, 10, 9))

    preview = tt.entries.preview(draft, call.id, Resolution.TRIM_OTHERS)
    assert preview.day == YESTERDAY
    assert [(p.name, p.delta) for p in preview.projects] == [
        ("Редизайн сайта", -15 * 60),
        ("Студия «Север»", 15 * 60),
    ]
    assert preview.total_before == preview.total_after == 2 * 3600 + 10 * 60

    assert tt.entries.get(macket.id).ended_at == at(14, 25, 9)  # ничего не сохранено
    assert actions(session_factory) == [ChangeAction.ADDED, ChangeAction.ADDED]


def test_save_with_trim_cuts_neighbour(tt, session_factory, task, call_task):
    macket = tt.entries.add(EntryDraft(task.id, at(13, 0, 9), at(14, 25, 9)))
    call = tt.entries.add(EntryDraft(call_task.id, at(14, 25, 9), at(15, 10, 9)))
    tt.entries.update(
        call.id, EntryDraft(call_task.id, at(14, 10, 9), at(15, 10, 9)), Resolution.TRIM_OTHERS
    )
    assert tt.entries.get(macket.id).ended_at == at(14, 10, 9)
    assert tt.entries.get(call.id).started_at == at(14, 10, 9)
    assert actions(session_factory)[-2:] == [ChangeAction.UPDATED, ChangeAction.UPDATED]


def test_save_with_fit_moves_own_edges(tt, task, call_task):
    tt.entries.add(EntryDraft(task.id, at(13, 0, 9), at(14, 25, 9)))
    entry = tt.entries.add(EntryDraft(call_task.id, at(14, 10, 9), at(15, 10, 9)), Resolution.FIT)
    assert (entry.started_at, entry.ended_at) == (at(14, 25, 9), at(15, 10, 9))


def test_trim_refused_when_neighbour_would_disappear(tt, task, call_task):
    tt.entries.add(EntryDraft(task.id, at(14, 30, 9), at(14, 40, 9)))
    with pytest.raises(ValidationError, match="нельзя обрезать"):
        tt.entries.add(EntryDraft(call_task.id, at(14, 0, 9), at(15, 0, 9)), Resolution.TRIM_OTHERS)


def test_entry_longer_than_16_hours_is_rejected(tt, task):
    with pytest.raises(ValidationError, match="длиннее 16 часов") as error:
        tt.entries.add(EntryDraft(task.id, at(0, 0, 8), at(17, 0, 8)))
    assert error.value.field == "ended_at"


def test_restored_gap_is_always_an_estimate(tt, task):
    entry = tt.entries.add(
        EntryDraft(task.id, at(11, 40, 9), at(12, 40, 9), source=EntrySource.RESTORED)
    )
    assert entry.is_estimate
    assert entry.source is EntrySource.RESTORED


# --- разделение (H11) ---


def test_split_reassigns_part_without_changing_total(tt, session_factory, task, call_task):
    entry = tt.entries.add(EntryDraft(task.id, at(13, 0, 9), at(15, 10, 9), note="Правки"))
    first, second = tt.entries.split(entry.id, at(14, 25, 9), task.id, call_task.id)
    assert (first.started_at, first.ended_at, first.task_id) == (at(13, 0, 9), at(14, 25, 9),
                                                                 task.id)  # fmt: skip
    assert (second.started_at, second.ended_at, second.task_id) == (
        at(14, 25, 9), at(15, 10, 9), call_task.id,
    )  # fmt: skip
    assert second.note == "Правки"
    assert tt.history.day(YESTERDAY).tracked_seconds == 2 * 3600 + 10 * 60
    assert actions(session_factory)[-2:] == [ChangeAction.SPLIT, ChangeAction.ADDED]


def test_split_point_must_be_inside(tt, task):
    entry = tt.entries.add(EntryDraft(task.id, at(13, 0, 9), at(14, 0, 9)))
    with pytest.raises(ValidationError) as error:
        tt.entries.split(entry.id, at(14, 0, 9), task.id, task.id)
    assert error.value.field == "split_at"


def test_running_entry_cannot_be_split_or_deleted(tt, task, clock):
    status = tt.timer.start(task.id)
    clock.advance(hours=1)
    with pytest.raises(TimerStateError):
        tt.entries.split(status.entry_id, at(9, 30), task.id, task.id)
    with pytest.raises(TimerStateError):
        tt.entries.delete(status.entry_id)


# --- удаление с отменой (П3 · 07) ---


def test_delete_and_undo(tt, session_factory, task):
    entry = tt.entries.add(EntryDraft(task.id, at(12, 40, 9), at(13, 0, 9), note="Созвон"))
    snapshot = tt.entries.delete(entry.id)
    assert tt.history.day(YESTERDAY).rows == []

    restored = tt.entries.restore(snapshot)
    assert (restored.started_at, restored.ended_at, restored.note) == (
        at(12, 40, 9), at(13, 0, 9), "Созвон",
    )  # fmt: skip
    assert actions(session_factory)[-2:] == [ChangeAction.DELETED, ChangeAction.RESTORED]


# --- обзор дня и места для проверки ---


def test_day_review_finds_gap_and_long_entry(tt, task, call_task):
    tt.entries.add(EntryDraft(task.id, at(9, 0, 9), at(11, 40, 9)))
    tt.entries.add(EntryDraft(call_task.id, at(12, 40, 9), at(13, 0, 9)))
    long = tt.entries.add(EntryDraft(task.id, at(13, 0, 9), at(22, 30, 9)))

    review = tt.history.day(YESTERDAY)
    assert review.status is DayStatus.NEEDS_REVIEW
    assert [(g.started_at, g.ended_at) for g in review.gaps] == [(at(11, 40, 9), at(12, 40, 9))]
    assert [r.entry_id for r in review.long_rows] == [long.id]
    assert review.issue_count == 2

    tt.entries.mark_reviewed(long.id)
    assert tt.history.day(YESTERDAY).long_rows == []


def test_day_statuses(tt, task):
    assert tt.history.day(YESTERDAY).status is DayStatus.EMPTY
    assert tt.history.day(TODAY).status is DayStatus.IN_PROGRESS
    tt.entries.add(EntryDraft(task.id, at(9, 0, 9), at(10, 0, 9)))
    assert tt.history.day(YESTERDAY).status is DayStatus.NOT_REVIEWED


# --- подтверждение и разблокировка (П3 · 05, 05б) ---


def test_confirmed_day_is_locked_until_unlocked(tt, session_factory, task, clock):
    entry = tt.entries.add(EntryDraft(task.id, at(9, 0, 9), at(10, 0, 9)))
    tt.history.confirm_day(YESTERDAY)
    review = tt.history.day(YESTERDAY)
    assert review.status is DayStatus.CONFIRMED
    assert review.confirmed_at == clock.now()

    with pytest.raises(DayLockedError, match="9 ноября уже подтверждён") as error:
        tt.entries.update(entry.id, EntryDraft(task.id, at(9, 0, 9), at(10, 30, 9)))
    assert error.value.day == YESTERDAY
    with pytest.raises(DayLockedError):
        tt.entries.add(EntryDraft(task.id, at(11, 0, 9), at(12, 0, 9)))
    with pytest.raises(DayLockedError):
        tt.entries.delete(entry.id)

    tt.history.unlock_day(YESTERDAY, "Заказчик попросил уточнить время созвона")
    tt.entries.update(entry.id, EntryDraft(task.id, at(9, 0, 9), at(10, 30, 9)))
    assert tt.history.day(YESTERDAY).status is DayStatus.NOT_REVIEWED

    with session_factory() as session:
        unlock = session.scalar(
            select(HistoryChange).where(HistoryChange.action == ChangeAction.DAY_UNLOCKED)
        )
    assert unlock.day == YESTERDAY
    assert unlock.reason == "Заказчик попросил уточнить время созвона"


def test_trim_into_locked_day_is_refused(tt, task, call_task):
    """Ночная запись задевает подтвержденный день — обрезка соседа тоже запрещена."""
    tt.entries.add(EntryDraft(task.id, at(22, 0, 8), at(23, 30, 8)))
    tt.history.confirm_day(date(2026, 11, 8))
    with pytest.raises(DayLockedError):
        tt.entries.add(EntryDraft(call_task.id, at(23, 0, 8), at(1, 0, 9)), Resolution.FIT)


def test_cannot_confirm_today_or_empty_day(tt, task):
    tt.entries.add(EntryDraft(task.id, at(7), at(8)))
    with pytest.raises(ValidationError, match="День ещё идёт"):
        tt.history.confirm_day(TODAY)
    with pytest.raises(ValidationError, match="записей нет"):
        tt.history.confirm_day(YESTERDAY)


def test_week_review_and_confirm_week(tt, task, clock):
    clock.set(at(9, 0, 13))  # пятница, 13 ноября
    tt.entries.add(EntryDraft(task.id, at(9, 0, 9), at(17, 0, 9)))  # пн, длинная
    tt.entries.add(EntryDraft(task.id, at(9, 0, 10), at(12, 0, 10), is_estimate=True))  # вт
    tt.entries.add(EntryDraft(task.id, at(9, 0, 12), at(10, 0, 12)))  # чт
    tt.history.confirm_day(date(2026, 11, 12))

    week = tt.history.week(date(2026, 11, 11))
    assert week.start == date(2026, 11, 9)
    assert [d.day.day for d in week.days] == [9, 10, 11, 12, 13]  # будущих дней нет
    assert week.tracked_seconds == 12 * 3600
    assert week.estimate_seconds == 3 * 3600
    assert len(week.working_days) == 3
    assert week.confirmed_count == 1
    assert [d.day.day for d in week.pending] == [9, 10]
    assert tt.history.first_pending(date(2026, 11, 11)) == date(2026, 11, 9)

    assert tt.history.confirm_week(date(2026, 11, 11)) == [date(2026, 11, 9),
                                                           date(2026, 11, 10)]  # fmt: skip
    week = tt.history.week(date(2026, 11, 11))
    assert week.confirmed_count == 3
    assert week.pending == []


def test_weekend_is_shown_only_with_entries(tt, task, clock):
    clock.set(at(9, 0, 16))  # понедельник следующей недели
    tt.entries.add(EntryDraft(task.id, at(10, 0, 15), at(11, 0, 15)))  # воскресенье
    week = tt.history.week(date(2026, 11, 15))
    assert [d.day.day for d in week.days] == [9, 10, 11, 12, 13, 15]


def test_tasks_for_history_include_archived_only_on_request(tt, task, other_task):
    archived = tt.projects.create(ProjectDraft(name="Старый сайт"))
    old_task = tt.tasks.create(archived.id, TaskDraft(name="Баннер"))
    tt.projects.archive(archived.id)
    assert [t.name for t in tt.tasks.for_history()] == ["Макет главной", "Адаптивная вёрстка"]
    names = [t.name for t in tt.tasks.for_history((old_task.id,))]
    assert "Баннер" in names


def test_timer_entries_are_not_logged(tt, session_factory, task, clock):
    tt.timer.start(task.id)
    clock.advance(minutes=30)
    tt.timer.stop()
    assert actions(session_factory) == []
    with session_factory() as session:
        assert session.scalar(select(TimeEntry)).source is EntrySource.TIMER


def test_long_entry_threshold(tt, task):
    tt.entries.add(EntryDraft(task.id, at(8, 0, 9), at(15, 59, 9)))
    assert tt.history.day(YESTERDAY).long_rows == []
    tt.entries.add(EntryDraft(task.id, at(8, 0, 8), at(8, 0, 8) + timedelta(hours=8)))
    assert len(tt.history.day(date(2026, 11, 8)).long_rows) == 1
