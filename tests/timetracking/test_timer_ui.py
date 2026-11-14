import pytest

from app.core.main_window import MainWindow
from app.core.ui.theme import DARK, LIGHT, TEXT_ROLES, ThemeMode, build_stylesheet, theme
from app.timetracking.timer import TimerService, TimerState
from app.timetracking.ui.controller import TimerController
from app.timetracking.ui.timer_card import TimerCard


@pytest.fixture
def controller(qtbot, timer, clock):
    return TimerController(timer, clock)


@pytest.fixture
def card(qtbot, controller):
    widget = TimerCard(controller)
    qtbot.addWidget(widget)
    return widget


def test_card_when_stopped(card):
    assert card.status_pill.label() == "Учёт не идёт"
    assert card.status_pill.tone() == "neutral"
    assert card.clock_label.text() == "0:00:00"
    assert card.clock_label.property("role") == "numeric-disabled"
    assert card.task_label.text() == "Выберите задачу"
    assert card.pause_button.isHidden()


def test_card_follows_running_timer(card, controller, task, clock):
    controller.start(task.id)
    clock.advance(minutes=42, seconds=10)
    controller.tick.emit()

    assert card.status_pill.label() == "Учёт идёт"
    assert card.status_pill.tone() == "positive"
    assert card.clock_label.text() == "0:42:10"
    assert card.clock_label.property("role") == "numeric"
    assert card.task_label.text() == "Макет главной"
    assert not card.pause_button.isHidden()
    assert card.pause_button.icon_name() == "pause"


def test_pause_button_toggles_pause(card, controller, task, clock):
    controller.start(task.id)
    clock.advance(minutes=5)
    card.pause_button.click()

    assert controller.status.state is TimerState.PAUSED
    assert card.status_pill.label() == "Пауза"
    assert card.clock_label.text() == "0:05:00"
    assert card.pause_button.icon_name() == "play"

    card.pause_button.click()
    assert controller.status.state is TimerState.RUNNING


def test_controller_reports_errors(controller, qtbot):
    with qtbot.waitSignal(controller.error) as signal:
        assert not controller.pause()
    assert signal.args == ["Таймер не запущен"]


def test_card_shows_unfinished_session(qtbot, session_factory, clock, task, timer):
    timer.start(task.id)
    clock.advance(hours=3)
    restarted = TimerController(TimerService(session_factory, clock), clock)
    card = TimerCard(restarted)
    qtbot.addWidget(card)

    assert card.status_pill.label() == "Не завершена"
    assert card.task_label.text() == "Уточните, когда закончилась сессия"


def test_focus_indicator(card):
    assert card.focus_indicator.isHidden()
    card.set_focus_indicator("Фокус · до 15:20")
    assert not card.focus_indicator.isHidden()
    card.set_focus_indicator(None)
    assert card.focus_indicator.isHidden()


def test_window_uses_injected_clock(qtbot, session_factory, clock, task):
    window = MainWindow(session_factory, clock)
    qtbot.addWidget(window)
    window.timer_controller.start(task.id)
    assert window.timer_card.status_pill.label() == "Учёт идёт"


@pytest.mark.parametrize("tokens", [LIGHT, DARK])
def test_stylesheet_has_no_unresolved_tokens(tokens):
    sheet = build_stylesheet(tokens)
    assert "{bg/" not in sheet and "{text/" not in sheet
    assert set(DARK) == set(LIGHT)
    for _size, _weight, token in TEXT_ROLES.values():
        assert token in tokens


def test_theme_mode_switch(qtbot):
    manager = theme()
    with qtbot.waitSignal(manager.changed):
        manager.set_mode(ThemeMode.DARK)
    assert manager.color("bg/app") == DARK["bg/app"]
    manager.set_mode(ThemeMode.LIGHT)
    assert manager.color("bg/app") == LIGHT["bg/app"]
    manager.set_mode(ThemeMode.SYSTEM)
