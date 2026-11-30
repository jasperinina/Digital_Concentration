import pytest
from PySide6.QtCore import Qt

from app.core.ui.theme import theme
from app.focus.domain.models import ResourceType
from app.focus.domain.profiles import ProfileDraft, ProfileService
from app.focus.ui.section import FocusSection


@pytest.fixture
def section(qtbot, qapp, session_factory):
    theme().install(qapp)
    profiles = ProfileService(session_factory)
    widget = FocusSection(profiles)
    qtbot.addWidget(widget)
    widget.resize(1000, 760)
    widget.show()
    widget.profiles = profiles
    return widget


def test_create_profile_through_editor_and_open_again(section, qtbot):
    assert section.list_page.table.is_empty()
    section.new_button.click()
    editor = section.editor
    editor.name.set_value("Работа")
    editor.duration.set_value("45")
    editor.site_input.set_value("https://www.VK.com/feed")
    qtbot.keyClick(editor.site_input.line, Qt.Key.Key_Return)
    assert editor.sites == ["vk.com"]
    editor.add_app(r"C:\Chat\chat.exe")
    editor.save_button.click()
    [profile] = section.profiles.list()
    assert (profile.name, profile.duration_min) == ("Работа", 45)
    assert section.currentWidget() is section.overview
    assert not section.list_page.table.is_empty()
    row = section.list_page.table.rows()[0]
    with qtbot.waitSignal(section.list_page.edit_requested):
        qtbot.mouseClick(row, Qt.MouseButton.LeftButton)
    assert section.currentWidget() is editor
    assert editor.name.value() == "Работа"
    assert editor.apps == [r"c:\chat\chat.exe"]


def test_save_includes_site_still_in_input(section):
    section.create_profile()
    section.editor.name.set_value("Работа")
    section.editor.site_input.set_value("example.com")
    section.editor.save()
    [profile] = section.profiles.list()
    assert [rule.value for rule in profile.rules] == ["example.com"]


def test_profile_can_be_opened_with_keyboard(section, qtbot):
    profile = section.profiles.create(ProfileDraft("Работа", 25))
    section.list_page.refresh()
    row = section.list_page.table.rows()[0]
    row.setFocus()
    qtbot.keyClick(row, Qt.Key.Key_Return)
    assert section.currentWidget() is section.editor
    assert section.editor.profile_id == profile.id


def test_invalid_site_prevents_save_and_keeps_draft(section):
    section.create_profile()
    editor = section.editor
    editor.name.set_value("Работа")
    editor.site_input.set_value("not-a-domain")
    editor.save()
    assert section.profiles.list() == []
    assert editor.site_input.help.isVisible()
    assert editor.site_input.line.property("invalid") == "true"
    assert editor.name.value() == "Работа"
    assert section.currentWidget() is editor


@pytest.mark.parametrize("value", ["", "abc", "25.5", "4", "481"])
def test_duration_errors_are_shown_on_field(section, value):
    section.create_profile()
    section.editor.name.set_value("Работа")
    section.editor.duration.set_value(value)
    section.editor.save()
    assert section.editor.duration.line.property("invalid") == "true"
    assert section.profiles.list() == []


def test_duplicate_name_error_does_not_discard_rule_draft(section):
    section.profiles.create(ProfileDraft("Работа", 25))
    section.create_profile()
    editor = section.editor
    editor.name.set_value("РАБОТА")
    editor.site_input.set_value("example.com")
    editor.save()
    assert editor.name.line.property("invalid") == "true"
    assert editor.sites == ["example.com"]
    assert len(section.profiles.list()) == 1


def test_cancel_does_not_write_changes_and_new_profile_starts_empty(section):
    original = section.profiles.create(ProfileDraft("Работа", 25, sites=("vk.com",)))
    section.edit_profile(original.id)
    editor = section.editor
    editor.name.set_value("Другое")
    editor.remove_rule("vk.com", False)
    editor.cancel_button.click()
    loaded = section.profiles.get(original.id)
    assert loaded.name == "Работа"
    assert [rule.value for rule in loaded.rules] == ["vk.com"]
    section.create_profile()
    assert editor.name.value() == ""
    assert editor.profile_id is None
    assert editor.sites == []


def test_edit_removes_rules_and_updates_same_profile(section):
    profile = section.profiles.create(ProfileDraft("Работа", 25, sites=("vk.com", "example.com")))
    section.edit_profile(profile.id)
    editor = section.editor
    editor.remove_rule("vk.com", False)
    editor.add_app(r"C:\Chat\chat.exe")
    editor.duration.set_value("50")
    editor.save()
    [loaded] = section.profiles.list()
    assert loaded.id == profile.id
    assert loaded.duration_min == 50
    assert [(rule.resource_type, rule.value) for rule in loaded.rules] == [
        (ResourceType.SITE, "example.com"),
        (ResourceType.APP, r"c:\chat\chat.exe"),
    ]


def test_file_picker_cancel_and_duplicates(section, monkeypatch):
    editor = section.editor
    monkeypatch.setattr("app.focus.ui.editor.QFileDialog.getOpenFileName", lambda *a: ("", ""))
    editor.choose_app()
    assert editor.apps == []
    monkeypatch.setattr(
        "app.focus.ui.editor.QFileDialog.getOpenFileName",
        lambda *a: (r"C:\Chat\chat.exe", "Программы Windows (*.exe)"),
    )
    editor.choose_app()
    editor.choose_app()
    assert editor.apps == [r"c:\chat\chat.exe"]
    assert not editor.add_app("invalid.txt")
    assert editor.apps_error.text()


def test_missing_profile_on_save_is_reported(section, session_factory):
    from app.focus.domain.models import FocusProfile

    profile = section.profiles.create(ProfileDraft("Работа", 25))
    section.edit_profile(profile.id)
    with session_factory.begin() as session:
        session.delete(session.get(FocusProfile, profile.id))
    section.editor.save()
    assert section.editor.error.text() == "Профиль не найден"
    assert section.currentWidget() is section.editor
