"""Трей, «Сегодня», незавершенная сессия и сон — на настоящих сервисах и FakeClock."""

from datetime import UTC

import pytest

from app.core.main_window import MainWindow
from app.timetracking.entries import EntryDraft
from app.timetracking.module import TimeTracking
from app.timetracking.timer import TimerService, TimerState
from app.timetracking.ui.controller import SLEEP_GAP_S, TimerController
from app.timetracking.ui.long_timer import LongTimerWatcher
from app.timetracking.ui.today.page import TodayPage
from app.timetracking.ui.tray_panel import TrayPanel
from app.timetracking.ui.unfinished_dialog import UnfinishedSessionDialog
from tests.timetracking.conftest import at


@pytest.fixture
def tt(session_factory, clock):
    return TimeTracking(session_factory, clock)


@pytest.fixture
def controller(tt, clock):
    return TimerController(tt.timer, clock)


@pytest.fixture
def panel(qtbot, tt, controller):
    widget = TrayPanel(tt, controller, tz=lambda: UTC)
    qtbot.addWidget(widget)
    return widget


def task_names(panel):
    return [row.choice.name for row in panel._rows]


def test_panel_starts_retroactively(panel, controller, task, other_task, clock, entries):
    entries.add(EntryDraft(other_task.id, at(7), at(8)))  # недавняя задача
    panel._reload_tasks()
    assert task_names(panel) == ["Адаптивная вёрстка"]

    panel.search.setText("макет")
    assert task_names(panel) == ["Макет главной"]
    panel.start_offsets.buttons["15"].click()
    assert panel.action_button.label == "Начать с 08:45"
    panel.submit()

    status = controller.status
    assert status.state is TimerState.RUNNING
    assert status.task_name == "Макет главной"
    assert status.started_at == at(8, 45)


def test_panel_switches_task_with_hint(panel, controller, task, other_task, clock):
    controller.start(task.id)
    clock.advance(minutes=40)
    panel.search.setText("вёрст")
    panel.switch_offsets.buttons["10"].click()
    assert panel.when_title.text() == "Когда переключились"
    assert panel.hint.text() == (
        "«Макет главной» закончится в 09:30, «Адаптивная вёрстка» начнётся с 09:30."
    )
    panel.submit()
    assert controller.status.task_name == "Адаптивная вёрстка"
    assert controller.status.started_at == at(9, 30)


def test_running_task_is_not_offered_for_switch(panel, controller, task, other_task, entries):
    entries.add(EntryDraft(task.id, at(7), at(8)))
    entries.add(EntryDraft(other_task.id, at(6), at(7)))
    controller.start(task.id)
    assert task_names(panel) == ["Адаптивная вёрстка"]


def test_panel_pause_and_play_from_row(panel, controller, task, entries, clock):
    entries.add(EntryDraft(task.id, at(7), at(8)))
    panel._reload_tasks()
    panel._rows[0].start_now.emit(task.id)
    assert controller.status.state is TimerState.RUNNING
    clock.advance(minutes=1)
    panel.pause_button.click()
    assert controller.status.state is TimerState.PAUSED
    assert panel.pause_button.label == "Продолжить"


def test_panel_custom_time_validation(panel, task, entries):
    entries.add(EntryDraft(task.id, at(7), at(8)))
    panel._reload_tasks()
    panel.start_offsets.buttons["custom"].click()
    panel.custom_time.set_value("23:00")
    assert not panel.action_button.isEnabled()
    assert panel.custom_time.help.text() == "Время не может быть в будущем"
    panel.custom_time.set_value("08:20")
    assert panel.action_button.isEnabled()


def test_sleep_marks_session_unfinished(qtbot, controller, task, clock):
    controller.start(task.id)
    clock.advance(seconds=30)
    controller._on_tick()
    assert controller.status.state is TimerState.RUNNING
    clock.advance(seconds=SLEEP_GAP_S + 60)
    with qtbot.waitSignal(controller.unfinished_detected):
        controller._on_tick()
    assert controller.status.state is TimerState.UNFINISHED


def test_unfinished_dialog_resolves_at_last_activity(qtbot, session_factory, tt, task, clock):
    tt.timer.start(task.id)
    clock.advance(minutes=92)
    tt.timer.heartbeat()
    clock.advance(hours=14)
    restarted = TimerController(TimerService(session_factory, clock), clock)
    dialog = UnfinishedSessionDialog(
        None, restarted.status, clock.now(), restarted.resolve_unfinished
    )
    qtbot.addWidget(dialog)
    assert dialog.at_last_seen.title.text() == "Закончить в " + (
        at(10, 32).astimezone().strftime("%H:%M")
    )
    dialog.submit()
    assert restarted.status.state is TimerState.STOPPED
    summary = tt.projects.summary(task.project_id)
    assert summary.tracked_seconds == 92 * 60


def test_unfinished_dialog_custom_time_errors(qtbot, session_factory, tt, task, clock):
    tt.timer.start(task.id)
    clock.advance(hours=3)
    restarted = TimerController(TimerService(session_factory, clock), clock)
    dialog = UnfinishedSessionDialog(
        None, restarted.status, clock.now(), restarted.resolve_unfinished
    )
    qtbot.addWidget(dialog)
    dialog.custom.set_checked()
    assert not dialog.at_last_seen.is_checked()
    dialog.custom_time.set_value("ерунда")
    dialog.submit()
    assert dialog.custom_time.help.text() == "Укажите время в формате ЧЧ:ММ"
    assert restarted.status.state is TimerState.UNFINISHED

    dialog.until_now.set_checked()
    dialog.submit()
    assert restarted.status.state is TimerState.STOPPED
    assert tt.projects.summary(task.project_id).tracked_seconds == 3 * 3600


def test_today_page_kpis_and_gaps(qtbot, tt, controller, task, other_task, entries, clock):
    clock.set(at(15))
    entries.add(EntryDraft(task.id, at(9), at(10)))
    entries.add(EntryDraft(other_task.id, at(10, 30), at(11), is_estimate=True))
    page = TodayPage(tt, controller)
    qtbot.addWidget(page)
    page.refresh()

    assert page.kpi_tracked.value.text() == "1 ч 30 мин"
    assert page.kpi_estimate.value.text() == "30 мин"
    assert page.kpi_gaps.value.text() == "30 мин"
    assert page.decisions_count.label() == "1"
    assert page.projects_total.text() == "1 ч 30 мин"
    assert len(page.timeline.segments()) == 3  # две записи и пропуск


def test_long_timer_watcher_shows_toast_once(qtbot, controller, task, clock):
    shown = []
    watcher = LongTimerWatcher(controller, lambda t, m, a: shown.append((t, a)))
    controller.start(task.id)
    clock.advance(hours=4)
    watcher.check()
    watcher.check()
    assert len(shown) == 1
    title, actions = shown[0]
    assert title == "Таймер идёт 4 ч без перерыва"
    dict(actions)["Остановить сейчас"]()
    assert controller.status.state is TimerState.STOPPED


def test_main_window_has_today_and_tray_panel(qtbot, session_factory, clock, task):
    window = MainWindow(session_factory, clock)
    qtbot.addWidget(window)
    assert window.pages.currentWidget() is window.today
    window.timer_controller.start(task.id)
    assert "Учёт идёт · Макет главной" in window.tray.toolTip()
