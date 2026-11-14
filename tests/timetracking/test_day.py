from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from PySide6.QtCore import QPoint, QRect, QSize

from app.core.ui.toast import toast_position
from app.timetracking.day import day_period, find_gaps, project_totals
from app.timetracking.entries import EntryDraft
from app.timetracking.timer import TimerState, TimerStatus
from app.timetracking.ui.long_timer import LongTimerPolicy, long_timer_texts
from app.timetracking.ui.today.page import day_title, gap_title
from app.timetracking.ui.today.timeline import visible_hours
from app.timetracking.ui.tray_panel import chosen_start, place_panel
from app.timetracking.ui.unfinished_dialog import time_of_day_in_session
from tests.timetracking.conftest import at

MSK = timezone(timedelta(hours=3))


@pytest.fixture
def days(session_factory, clock):
    from app.timetracking.day import DayService

    return DayService(session_factory, clock)


def test_day_summary_totals_and_gaps(days, entries, task, other_task, clock):
    clock.set(at(18))
    entries.add(EntryDraft(task.id, at(9), at(10)))
    entries.add(EntryDraft(other_task.id, at(10, 5), at(11), is_estimate=True))  # пауза 5 мин
    entries.add(EntryDraft(task.id, at(11, 30), at(12)))  # пропуск 30 мин

    summary = days.summary(date(2026, 11, 10), UTC)
    assert summary.tracked_seconds == (60 + 55 + 30) * 60
    assert summary.estimate_seconds == 55 * 60
    assert [(g.started_at, g.ended_at) for g in summary.gaps] == [(at(11), at(11, 30))]
    assert summary.first_start == at(9) and summary.last_end == at(12)
    assert summary.task_seconds[task.id] == 90 * 60
    [project] = summary.projects
    assert project.task_names == ["Макет главной", "Адаптивная вёрстка"]


def test_day_is_clipped_by_local_midnight(days, entries, task, clock):
    clock.set(at(12, day=11))
    # 20:00–23:00 UTC = 23:00–02:00 по Москве
    entries.add(EntryDraft(task.id, at(20), at(23)))
    first = days.summary(date(2026, 11, 10), MSK)
    second = days.summary(date(2026, 11, 11), MSK)
    assert first.tracked_seconds == 3600
    assert second.tracked_seconds == 2 * 3600


def test_running_entry_counts_until_now(days, timer, task, clock):
    timer.start(task.id)
    clock.advance(minutes=25)
    summary = days.summary(date(2026, 11, 10), UTC)
    assert summary.tracked_seconds == 25 * 60
    assert summary.segments[0].is_running


def test_find_gaps_ignores_short_pauses_and_overlap():
    def seg(start, end):
        from app.timetracking.day import Segment

        return Segment(1, start, end, 1, "t", 1, "p", "indigo")

    segments = [seg(at(9), at(10)), seg(at(10, 9), at(11)), seg(at(11, 10), at(12))]
    assert [(g.started_at, g.ended_at) for g in find_gaps(segments)] == [(at(11), at(11, 10))]
    assert find_gaps([]) == []


def test_project_totals_sorted_by_time():
    from app.timetracking.day import Segment

    a = Segment(1, at(9), at(10), 1, "А", 1, "Первый", "indigo")
    b = Segment(2, at(10), at(13), 2, "Б", 2, "Второй", "teal")
    assert [p.name for p in project_totals([a, b])] == ["Второй", "Первый"]


def test_task_search_handles_cyrillic_case(tasks, task, other_task, project, projects):
    assert [t.name for t in tasks.search("МАКЕТ")] == ["Макет главной"]
    assert [t.name for t in tasks.search("север")] == ["Макет главной", "Адаптивная вёрстка"]
    projects.archive(project.id)
    assert tasks.search("макет") == []


def test_day_texts():
    assert day_title(datetime(2026, 11, 10, 9, tzinfo=MSK)) == "Вторник, 10 ноября"
    from app.timetracking.day import Segment

    gap = Segment(None, at(8, 40), at(9, 10))
    assert gap_title(gap, MSK) == "11:40–12:10 · пропуск 30 мин"
    assert day_period(date(2026, 11, 10), MSK).start == datetime(2026, 11, 9, 21, tzinfo=UTC)


def test_timeline_hours_grow_with_entries():
    from app.timetracking.day import Segment

    assert visible_hours([], UTC) == (9, 18)
    late = Segment(1, at(7, 30), at(20, 15), 1, "t", 1, "p", "indigo")
    assert visible_hours([late], UTC) == (7, 21)


# --- трей ---


def test_chosen_start_offsets():
    now = datetime(2026, 11, 10, 11, 32, tzinfo=UTC)
    assert chosen_start("0", "", now, None, UTC) == now
    assert chosen_start("15", "", now, None, UTC) == now - timedelta(minutes=15)
    assert chosen_start("custom", "10:05", now, None, MSK) == datetime(
        2026, 11, 10, 7, 5, tzinfo=UTC
    )
    with pytest.raises(ValueError):
        chosen_start("custom", "23:00", now, None, UTC)  # в будущем
    with pytest.raises(ValueError):
        chosen_start("custom", "ab", now, None, UTC)
    with pytest.raises(ValueError, match="начата в 11:30"):
        chosen_start("5", "", now, now - timedelta(minutes=2), UTC)


def test_place_panel_near_tray():
    screen = QRect(0, 0, 1440, 900)
    size = QSize(360, 500)
    # строка меню macOS — панель под значком
    top = place_panel(size, QRect(1200, 0, 22, 22), screen, QPoint())
    assert top.y() > 22 and top.x() + 360 <= 1440
    # панель задач Windows — над значком
    bottom = place_panel(size, QRect(1300, 860, 24, 40), screen, QPoint())
    assert bottom.y() + 500 <= 860
    # без геометрии значка — у курсора
    near_cursor = place_panel(size, QRect(), screen, QPoint(100, 800))
    assert near_cursor.y() + 500 <= 800


def test_toast_corner_by_platform():
    screen = QRect(0, 0, 1440, 900)
    assert toast_position(QSize(400, 120), screen, "win32") == QPoint(1023, 763)
    assert toast_position(QSize(400, 120), screen, "darwin") == QPoint(1023, 16)


# --- незавершенная сессия ---


def test_time_of_day_in_session_picks_date():
    started = datetime(2026, 11, 9, 14, 10, tzinfo=UTC)  # вчера 17:10 по Москве
    now = datetime(2026, 11, 10, 5, 55, tzinfo=UTC)  # сегодня 08:55
    assert time_of_day_in_session("18:42", started, now, MSK) == datetime(
        2026, 11, 9, 15, 42, tzinfo=UTC
    )
    assert time_of_day_in_session("8:30", started, now, MSK) == datetime(
        2026, 11, 10, 5, 30, tzinfo=UTC
    )
    with pytest.raises(ValueError):
        time_of_day_in_session("17:00", started, now, MSK)  # раньше начала
    with pytest.raises(ValueError):
        time_of_day_in_session("25:00", started, now, MSK)


# --- долгий таймер ---


def running(started_at, entry_id=1):
    return TimerStatus(TimerState.RUNNING, 1, "Макет главной", "Редизайн сайта", "indigo",
                       entry_id, started_at, started_at)  # fmt: skip


def test_long_timer_policy():
    policy = LongTimerPolicy()
    status = running(at(9))
    assert not policy.should_notify(status, at(12, 59))
    assert policy.should_notify(status, at(13, 0))
    policy.shown(at(13, 0))
    assert not policy.should_notify(status, at(13, 20))  # не чаще раза в 30 мин
    assert policy.should_notify(status, at(13, 30))
    policy.shown(at(13, 30))
    policy.keep_working(at(13, 30))
    assert not policy.should_notify(status, at(14, 15))  # «Да, продолжить» — час тишины
    assert policy.should_notify(status, at(14, 30))
    # новый интервал — отсчет заново
    assert not policy.should_notify(running(at(14, 0), entry_id=2), at(14, 30))
    paused = TimerStatus(TimerState.PAUSED, 1, "x")
    assert not policy.should_notify(paused, at(20))


def test_long_timer_texts():
    title, message = long_timer_texts(running(at(9)), at(13, 12))
    assert title == "Таймер идёт 4 ч 12 мин без перерыва"
    assert message == "«Макет главной» · Редизайн сайта. Вы ещё работаете?"
