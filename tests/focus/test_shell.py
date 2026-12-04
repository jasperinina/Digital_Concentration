from datetime import UTC, datetime

import pytest
from PySide6.QtWidgets import QApplication, QDialog
from sqlalchemy.exc import SQLAlchemyError

from app.core.main_window import MainWindow
from app.core.models import Project, Task
from app.core.ui.theme import theme
from app.focus.blocker.base import MemoryBlocker
from app.focus.domain.errors import BlockerError
from app.focus.domain.models import EndReason
from app.focus.domain.profiles import ProfileDraft, ProfileService
from app.focus.domain.sessions import SessionService
from app.focus.startup import FocusStartup, prepare_focus
from app.focus.ui.section import FocusSection
from app.timetracking.clock import FakeClock


class FailingBlocker(MemoryBlocker):
    fail_clear = False
    clears = 0

    def clear(self):
        self.clears += 1
        if self.fail_clear:
            raise BlockerError("Нет доступа к hosts. Запустите от имени администратора")
        super().clear()


@pytest.fixture
def shell(qtbot, qapp, session_factory):
    theme().install(qapp)
    profiles = ProfileService(session_factory)
    profile = profiles.create(ProfileDraft("Работа", 5, sites=("example.com",)))
    clock = FakeClock(datetime(2026, 12, 4, 9, tzinfo=UTC))
    backend = FailingBlocker()
    service = SessionService(session_factory, backend, clock.now)

    def build(startup=None):
        window = MainWindow(session_factory, clock, focus=startup or FocusStartup(service))
        qtbot.addWidget(window)
        window.focus_section.open_dialog = lambda d: QDialog.DialogCode.Accepted
        return window

    return build, service, profiles, profile, backend, clock


def test_real_section_is_built_once_and_switching_does_not_recover_or_stop(shell):
    build, service, _, profile, backend, _ = shell
    window = build()
    section = window.focus_section
    assert isinstance(window.page_by_section["focus"], FocusSection)
    assert window.focus_tabs is section.tabs
    window.sidebar.select("focus")
    section.start_profile(profile.id)
    info = section.session_controller.active
    section.session_controller.timer.stop()
    for key in ("today", "history", "projects", "focus", "focus"):
        window.sidebar.select(key)
    for index in (0, 2, 1):
        section.tabs.setCurrentIndex(index)
    assert window.page_by_section["focus"] is section
    assert service.active().id == info.id
    assert backend.clears == 0
    assert backend.limits.sites == ("example.com",)


@pytest.mark.parametrize("with_session", [True, False])
def test_failed_startup_blocks_launch_until_explicit_cleanup_retry(
    shell, session_factory, with_session
):
    build, service, _, profile, backend, clock = shell
    if with_session:
        old = service.start(service.preview(profile.id))
    backend.fail_clear = True
    startup = prepare_focus(session_factory, blocker=backend, now=clock.now)
    assert "администратора" in startup.error
    clears = backend.clears
    window = build(startup)
    section = window.focus_section
    controller = section.session_controller
    assert controller.recovery_pending
    assert not controller.timer.isActive()
    assert section.recovery_retry.isVisibleTo(section.overview)
    assert "администратора" in section.session_error.text()
    assert all(not b.isEnabled() for b in section.list_page._start_buttons)
    section.start_profile(profile.id)
    controller.refresh()
    window.sidebar.select("focus")
    section.tabs.setCurrentIndex(2)
    assert backend.clears == clears
    assert service.history() == []
    section.recovery_retry.click()
    assert controller.recovery_pending
    backend.fail_clear = False
    section.recovery_retry.click()
    assert not controller.recovery_pending
    assert section.session_error.isHidden()
    assert section.recovery_retry.isHidden()
    assert not controller.timer.isActive()
    assert all(b.isEnabled() for b in section.list_page._start_buttons)
    assert startup.sessions.active() is None
    if with_session:
        assert startup.sessions.get(old.id).end_reason is EndReason.RECOVERED
        assert len(section.history_view.table.rows()) == 1
    assert "Ограничения сняты" in section.recovery_notice.text() or not with_session


def test_retry_database_error_preserves_pending_state(shell, session_factory, monkeypatch):
    build, service, _, _, backend, clock = shell
    backend.fail_clear = True
    startup = prepare_focus(session_factory, blocker=backend, now=clock.now)
    section = build(startup).focus_section

    def unavailable():
        raise SQLAlchemyError("test database unavailable")

    monkeypatch.setattr(startup.sessions, "recover", unavailable)
    section.recovery_retry.click()
    assert section.session_controller.recovery_pending
    assert "база данных недоступна" in section.session_error.text()
    assert service.active() is None


def test_successful_startup_displays_recovered_session_without_repeating_cleanup(
    shell, session_factory
):
    build, service, _, profile, backend, clock = shell
    old = service.start(service.preview(profile.id))
    clock.advance(seconds=75)
    startup = prepare_focus(session_factory, blocker=backend, now=clock.now)
    clears = backend.clears
    section = build(startup).focus_section
    assert startup.recovered.id == old.id
    assert len(section.history_view.table.rows()) == 1
    assert "после перезапуска" in section.recovery_notice.text()
    assert backend.clears == clears
    assert section.session_controller.active is None
    section.start_profile(profile.id)
    section.session_controller.timer.stop()
    assert section.recovery_notice.isHidden()


def test_window_close_cancellation_failure_and_success(shell):
    build, service, _, profile, backend, _ = shell
    window = build()
    window.show()
    section = window.focus_section
    section.start_profile(profile.id)
    section.session_controller.timer.stop()
    info = service.active()
    section.open_dialog = lambda d: QDialog.DialogCode.Rejected
    assert window.close() is False
    assert window.isVisible()
    assert backend.limits is not None
    section.open_dialog = lambda d: QDialog.DialogCode.Accepted
    backend.fail_clear = True
    assert window.close() is False
    assert service.active().id == info.id
    backend.fail_clear = False
    assert window.close() is True
    assert service.active() is None
    assert backend.limits is None
    assert service.get(info.id).end_reason is EndReason.EARLY_SOFT


def test_can_exit_after_failed_startup_to_restart_with_elevated_rights(shell, session_factory):
    build, _, _, _, backend, clock = shell
    backend.fail_clear = True
    startup = prepare_focus(session_factory, blocker=backend, now=clock.now)
    window = build(startup)
    window.show()
    assert window.close() is True


def test_unavailable_backend_keeps_profile_editor_but_disables_launch(shell):
    build, _, _, _, _, _ = shell
    window = build(FocusStartup(error="Блокировка поддерживается только в Windows"))
    section = window.focus_section
    assert "только в Windows" in section.session_error.text()
    assert section.session_controller is None
    assert all(not b.isEnabled() for b in section.list_page._start_buttons)
    section.create_profile()
    assert section.currentWidget() is section.editor


def test_work_timer_pause_and_stop_do_not_change_focus_session(shell, session_factory):
    build, service, _, profile, backend, clock = shell
    with session_factory.begin() as db:
        project = Project(name="Проект")
        db.add(project)
        db.flush()
        task = Task(project_id=project.id, name="Рабочая задача")
        db.add(task)
        db.flush()
        task_id = task.id
    window = build()
    window.focus_section.start_profile(profile.id)
    window.focus_section.session_controller.timer.stop()
    info = service.active()
    assert window.timer_controller.start(task_id)
    clock.advance(seconds=30)
    assert window.timer_controller.pause()
    assert service.active().id == info.id
    clock.advance(seconds=30)
    assert window.timer_controller.stop()
    assert service.active().id == info.id
    assert service.remaining_seconds(info) == 240
    assert backend.limits.sites == ("example.com",)


def test_tray_quit_uses_the_same_confirmation_and_cleanup(shell, monkeypatch):
    build, service, _, profile, backend, _ = shell
    window = build()
    section = window.focus_section
    section.start_profile(profile.id)
    section.session_controller.timer.stop()
    quits = []
    monkeypatch.setattr(QApplication, "quit", lambda: quits.append(True))
    quit_action = window.tray.contextMenu().actions()[-1]
    assert quit_action.text() == "Выход"
    section.open_dialog = lambda d: QDialog.DialogCode.Rejected
    quit_action.trigger()
    assert quits == []
    assert service.active() is not None
    section.open_dialog = lambda d: QDialog.DialogCode.Accepted
    quit_action.trigger()
    assert quits == [True]
    assert service.active() is None
    assert backend.limits is None
