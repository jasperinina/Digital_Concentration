import pytest

from app.timetracking.entries import EntryDraft
from app.timetracking.errors import OverlapError, TimerStateError, ValidationError
from app.timetracking.intervals import Period
from app.timetracking.models import EntrySource
from tests.timetracking.conftest import at


def test_add_manual_entry(entries, task):
    entry = entries.add(EntryDraft(task.id, at(7), at(8), note="  Созвон  ", is_estimate=True))

    assert entry.source is EntrySource.MANUAL
    assert entry.is_estimate
    assert entry.note == "Созвон"
    assert entry.task.project.name == "Редизайн сайта"


@pytest.mark.parametrize(
    ("start", "end", "field"),
    [
        (at(8), at(8), "ended_at"),  # конец равен началу
        (at(8), at(7), "ended_at"),  # конец раньше начала
        (at(8), at(10), "ended_at"),  # конец в будущем
        (at(10), at(11), "started_at"),  # начало в будущем
    ],
)
def test_interval_bounds_are_checked(entries, task, start, end, field):
    with pytest.raises(ValidationError) as error:
        entries.add(EntryDraft(task.id, start, end))
    assert error.value.field == field


def test_overlapping_entries_are_rejected(entries, task, other_task):
    entries.add(EntryDraft(task.id, at(7), at(8)))
    with pytest.raises(OverlapError) as error:
        entries.add(EntryDraft(other_task.id, at(7, 30), at(8, 30)))
    assert [c.task_name for c in error.value.conflicts] == ["Макет главной"]


def test_adjacent_entries_do_not_overlap(entries, task):
    entries.add(EntryDraft(task.id, at(7), at(8)))
    entries.add(EntryDraft(task.id, at(8), at(8, 30)))
    assert len(entries.in_period(Period(at(0), at(23)))) == 2


def test_running_timer_counts_as_overlap(entries, timer, task, clock):
    timer.start(task.id, started_at=at(8))
    with pytest.raises(OverlapError):
        entries.add(EntryDraft(task.id, at(8, 30), at(8, 45)))


def test_update_excludes_entry_itself_from_overlap(entries, task, other_task):
    entry = entries.add(EntryDraft(task.id, at(7), at(8)))
    updated = entries.update(entry.id, EntryDraft(other_task.id, at(7, 15), at(8)))
    assert updated.task_id == other_task.id
    assert updated.started_at == at(7, 15)


def test_open_entry_cannot_be_edited_or_deleted(entries, timer, task):
    status = timer.start(task.id)
    with pytest.raises(TimerStateError):
        entries.delete(status.entry_id)
    with pytest.raises(TimerStateError):
        entries.update(status.entry_id, EntryDraft(task.id, at(8), at(8, 30)))
    entries.set_note(status.entry_id, "Шапка и меню")
    assert entries.get(status.entry_id).note == "Шапка и меню"


def test_in_period_includes_entries_crossing_boundary(entries, task):
    entries.add(EntryDraft(task.id, at(23, 0, day=8), at(1, 0, day=9)))
    entries.add(EntryDraft(task.id, at(2, 0, day=9), at(3, 0, day=9)))
    day = Period(at(0, 0, day=9), at(0, 0, day=10))
    assert len(entries.in_period(day)) == 2
    assert entries.in_period(Period(at(0, 0, day=10), at(5, 0, day=10))) == []
