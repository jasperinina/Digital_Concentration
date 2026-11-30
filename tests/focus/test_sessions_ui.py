from datetime import UTC, datetime, timedelta

import pytest
from PySide6.QtWidgets import QDialog, QLabel

from app.core.ui.theme import theme
from app.focus.blocker.base import MemoryBlocker
from app.focus.domain.errors import BlockerError
from app.focus.domain.models import EndReason
from app.focus.domain.profiles import ProfileDraft, ProfileService
from app.focus.domain.sessions import SessionService
from app.focus.ui.section import FocusSection
from app.focus.ui.sessions import SessionResultDialog, StartSessionDialog, StopSessionDialog


@pytest.fixture
def section(qtbot, qapp, session_factory):
    theme().install(qapp)
    profiles = ProfileService(session_factory)
    profiles.create(ProfileDraft("Работа", 5, sites=("example.com",)))
    clock = {"now": datetime(2026, 11, 30, 9, tzinfo=UTC)}
    blocker = MemoryBlocker()
    service = SessionService(session_factory, blocker, lambda: clock["now"])
    section = FocusSection(profiles, sessions=service)
    qtbot.addWidget(section)
    section.resize(1000, 760)
    section.show()
    section.profiles = profiles
    section.clock = clock
    section.blocker = blocker
    section.service = service
    section.dialogs = []
    section.answer = QDialog.DialogCode.Accepted

    def open_dialog(dialog):
        section.dialogs.append(dialog)
        return section.answer

    section.open_dialog = open_dialog
    return section


def start(section):
    section.start_profile(section.profiles.list()[0].id)
    section.session_controller.timer.stop()
    return section.session_controller.active


def test_cancel_preview_does_not_start_or_block(section):
    section.answer = QDialog.DialogCode.Rejected
    section.start_profile(section.profiles.list()[0].id)
    assert isinstance(section.dialogs[-1], StartSessionDialog)
    assert section.service.active() is None
    assert section.blocker.limits is None


def test_start_shows_countdown_and_simulation_warning(section):
    info = start(section)
    assert info is not None
    assert section.tabs.currentIndex() == 1
    assert section.active_view.countdown.text() == "05:00"
    assert section.active_view.profile_label.text() == "Работа"
    assert section.active_view.rules_label.text() == "Сайты: 1 · Программы: 0"
    assert any(
        "реальные ограничения не включены" in label.text()
        for label in section.dialogs[0].findChildren(QLabel)
    )
    assert all(not b.isEnabled() for b in section.list_page._start_buttons)


def test_tick_finishes_and_opens_result_once(section):
    info = start(section)
    section.clock["now"] += timedelta(minutes=2)
    section.session_controller.refresh()
    section.session_controller.timer.stop()
    assert section.active_view.countdown.text() == "03:00"
    assert section.active_view.progress.percent() == 40
    section.clock["now"] += timedelta(minutes=3)
    section.session_controller.refresh()
    assert section.service.get(info.id).end_reason is EndReason.COMPLETED
    assert isinstance(section.dialogs[-1], SessionResultDialog)
    assert section.active_view.currentIndex() == 0
    assert not section.session_controller.timer.isActive()
    count = len(section.dialogs)
    section.session_controller.refresh()
    assert len(section.dialogs) == count
    assert all(b.isEnabled() for b in section.list_page._start_buttons)


def test_early_end_requires_confirmation(section):
    info = start(section)
    section.answer = QDialog.DialogCode.Rejected
    section.active_view.stop_button.click()
    assert isinstance(section.dialogs[-1], StopSessionDialog)
    assert section.service.active().id == info.id
    section.answer = QDialog.DialogCode.Accepted
    section.clock["now"] += timedelta(seconds=75)
    section.active_view.stop_button.click()
    assert section.service.get(info.id).end_reason is EndReason.EARLY_SOFT
    assert section.service.get(info.id).actual_seconds == 75
    assert section.blocker.limits is None
    assert isinstance(section.dialogs[-1], SessionResultDialog)


def test_editing_profile_and_switching_tabs_do_not_stop_session(section):
    info = start(section)
    section.edit_profile(section.profiles.list()[0].id)
    section.editor.duration.set_value("25")
    section.editor.save()
    section.tabs.setCurrentIndex(2)
    assert section.service.active().id == info.id
    assert section.service.active().planned_seconds == 300
    assert section.blocker.limits.sites == ("example.com",)


def test_blocker_error_keeps_session_and_retry_completes_early_stop(section, monkeypatch):
    info = start(section)
    clear = section.blocker.clear

    def fail():
        raise BlockerError("Не удалось снять ограничения")

    monkeypatch.setattr(section.blocker, "clear", fail)
    section.active_view.stop_button.click()
    assert section.service.active().id == info.id
    assert section.session_error.text() == "Не удалось снять ограничения"
    assert not section.session_controller.timer.isActive()
    assert not any(isinstance(d, SessionResultDialog) for d in section.dialogs)
    assert section.active_view.retry_button.isVisible()
    monkeypatch.setattr(section.blocker, "clear", clear)
    section.active_view.retry_button.click()
    assert section.service.get(info.id).end_reason is EndReason.EARLY_SOFT
    assert section.service.active() is None


def test_empty_profile_reports_problem_before_confirmation(section):
    empty = section.profiles.create(ProfileDraft("Пустой", 5))
    section.start_profile(empty.id)
    assert section.dialogs == []
    assert "хотя бы один сайт" in section.session_error.text()
    assert section.service.active() is None


def test_process_warning_does_not_pause_countdown_and_disappears_after_retry(section):
    start(section)
    section.blocker.warnings = ("Не удалось закрыть программу",)
    section.session_controller.refresh()
    assert section.session_error.text() == "Не удалось закрыть программу"
    assert section.session_controller.timer.isActive()
    assert section.service.active() is not None
    section.blocker.warnings = ()
    section.session_controller.refresh()
    assert section.session_error.isHidden()
    section.session_controller.timer.stop()
