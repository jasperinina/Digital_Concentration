"""Способы разрешить пересечение при правке записи (П3 · 04) — чистые функции."""

from app.timetracking.errors import Conflict
from app.timetracking.overlaps import fit_interval, plan_trims
from tests.timetracking.conftest import at


def conflict(entry_id, start, end, name="Макет главной"):
    return Conflict(entry_id, name, start, end)


def test_trim_neighbour_on_the_left_and_right():
    left = conflict(1, at(13), at(14, 25))
    right = conflict(2, at(15), at(16), "Вёрстка")
    trims = plan_trims(at(14, 10), at(15, 30), [left, right])
    assert [(t.entry_id, t.new_started_at, t.new_ended_at) for t in trims] == [
        (1, at(13), at(14, 10)),
        (2, at(15, 30), at(16)),
    ]
    assert trims[0].lost_seconds == 15 * 60


def test_trim_is_impossible_when_neighbour_would_be_cut_or_removed():
    inside = conflict(1, at(14, 30), at(14, 45))
    covering = conflict(2, at(13), at(17))
    running = conflict(3, at(14), None)
    assert plan_trims(at(14), at(15), [inside]) is None
    assert plan_trims(at(14), at(15), [covering]) is None
    assert plan_trims(at(14, 30), at(15), [running]) is None


def test_fit_moves_own_start_after_neighbour():
    left = conflict(1, at(13), at(14, 25))
    assert fit_interval(at(14, 10), at(15, 10), [left]) == (at(14, 25), at(15, 10))


def test_fit_moves_both_edges():
    left = conflict(1, at(13), at(14))
    right = conflict(2, at(15), at(16))
    assert fit_interval(at(13, 30), at(15, 30), [left, right]) == (at(14), at(15))


def test_fit_stops_before_running_entry():
    running = conflict(1, at(15), None)
    assert fit_interval(at(14), at(15, 30), [running]) == (at(14), at(15))


def test_fit_is_impossible_with_neighbour_inside_or_nothing_left():
    inside = conflict(1, at(14, 20), at(14, 40))
    assert fit_interval(at(14), at(15), [inside]) is None
    covering = conflict(2, at(13), at(16))
    assert fit_interval(at(14), at(15), [covering]) is None
