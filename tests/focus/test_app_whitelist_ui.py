from datetime import UTC, datetime

import pytest
from PySide6.QtWidgets import QDialog, QLabel

from app.core.ui.theme import theme
from app.focus.blocker.base import MemoryBlocker
from app.focus.domain.models import ListMode
from app.focus.domain.profiles import ProfileDraft, ProfileService
from app.focus.domain.sessions import SessionService
from app.focus.ui.section import FocusSection
from app.focus.ui.sessions import StartSessionDialog

ALLOWED = r"C:\Apps\Work.exe"


@pytest.fixture
def section(qtbot, qapp, session_factory):
    theme().install(qapp)
    profiles = ProfileService(session_factory)
    backend = MemoryBlocker()
    sessions = SessionService(
        session_factory, backend, lambda: datetime(2026, 12, 4, 9, tzinfo=UTC)
    )
    section = FocusSection(profiles, sessions=sessions)
    qtbot.addWidget(section)
    section.resize(1000, 760)
    section.show()
    section.profiles = profiles
    section.backend = backend
    section.sessions = sessions
    section.dialogs = []

    def accept(dialog):
        section.dialogs.append(dialog)
        return QDialog.DialogCode.Accepted

    section.open_dialog = accept
    return section


def white_profile(section):
    return section.profiles.create(
        ProfileDraft("Работа", 5, apps=(ALLOWED,), app_mode=ListMode.WHITE)
    )


def texts(widget):
    return [label.text() for label in widget.findChildren(QLabel)]


def test_editor_saves_and_reopens_whitelist_with_rules(section):
    section.create_profile()
    editor = section.editor
    editor.name.set_value("Работа")
    editor.app_mode.buttons["white"].click()
    assert "Остальные пользовательские" in editor.apps_caption.text()
    editor.add_app(ALLOWED)
    editor.save_button.click()
    profile = section.profiles.list()[0]
    assert profile.app_mode is ListMode.WHITE
    assert profile.site_mode is ListMode.BLACK
    assert any("Разрешено программ: 1" in value for value in texts(section.list_page))
    section.edit_profile(profile.id)
    assert editor.app_mode.value() == "white"
    assert editor.apps == [ALLOWED.lower()]
    editor.app_mode.buttons["black"].click()
    editor.save_button.click()
    assert section.profiles.get(profile.id).app_mode is ListMode.BLACK
    assert [rule.value for rule in section.profiles.get(profile.id).rules] == [ALLOWED.lower()]


def test_cancel_mode_change_does_not_overwrite_profile(section):
    profile = white_profile(section)
    section.edit_profile(profile.id)
    section.editor.app_mode.buttons["black"].click()
    section.editor.cancel_button.click()
    assert section.profiles.get(profile.id).app_mode is ListMode.WHITE
    section.create_profile()
    assert section.editor.app_mode.value() == "black"


def test_empty_whitelist_is_not_started_or_confirmed(section):
    section.create_profile()
    section.editor.name.set_value("Пустой")
    section.editor.app_mode.buttons["white"].click()
    section.editor.save_button.click()
    profile = section.profiles.list()[0]
    section.start_profile(profile.id)
    assert "разрешённую программу" in section.session_error.text()
    assert section.dialogs == []
    assert section.sessions.active() is None
    assert section.backend.limits is None


def test_real_preview_names_allowed_programs_and_warns_about_others(section, qtbot):
    profile = white_profile(section)
    plan = section.sessions.preview(profile.id)
    dialog = StartSessionDialog(section, plan, section.sessions.now(), simulated=False)
    qtbot.addWidget(dialog)
    labels = texts(dialog)
    assert any("Разрешённые программы (белый список)" in label for label in labels)
    assert any("вне белого списка будут закрываться" in label for label in labels)
    assert any("процессы запуска TimeTracker защищены" in label for label in labels)
    assert section.backend.limits is None


def test_whitelist_session_active_summary_history_and_profile_edits(section):
    profile = white_profile(section)
    section.start_profile(profile.id)
    controller = section.session_controller
    controller.timer.stop()
    info = controller.active
    assert section.backend.limits.app_mode is ListMode.WHITE
    assert "Белый список программ: 1" in section.active_view.rules_label.text()
    section.edit_profile(profile.id)
    section.editor.app_mode.buttons["black"].click()
    section.editor.save_button.click()
    assert section.sessions.active().limits.app_mode is ListMode.WHITE
    assert section.backend.limits.apps == (ALLOWED.lower(),)
    section.stop_session(info.id)
    assert section.backend.limits is None
    assert "Белый список программ: 1" in section.history_view.table.rows()[0].toolTip()
