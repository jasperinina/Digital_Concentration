from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.db import init_db
from app.core.models import Project, Task
from app.focus.domain.errors import NotFoundError, ValidationError
from app.focus.domain.models import (
    FocusProfile,
    FocusRule,
    FocusSession,
    ListMode,
    Mode,
    ResourceType,
    RuleKind,
)
from app.focus.domain.profiles import ProfileDraft, ProfileService


@pytest.fixture
def profiles(session_factory):
    return ProfileService(session_factory)


def test_profile_and_rules_survive_reopening_database(profiles, db_path):
    created = profiles.create(
        ProfileDraft(
            name="  Работа  ",
            duration_min=25,
            sites=("https://www.VK.com/feed", "vk.com", "youtube.com"),
            apps=(r"C:\Chat\CHAT.EXE", r"c:\chat\chat.exe"),
        )
    )
    assert created.name == "Работа"
    assert created.mode is Mode.SOFT
    reopened = ProfileService(init_db(db_path))
    loaded = reopened.get(created.id)
    assert loaded.duration_min == 25
    assert [(r.resource_type, r.value) for r in loaded.rules] == [
        (ResourceType.SITE, "vk.com"),
        (ResourceType.SITE, "youtube.com"),
        (ResourceType.APP, r"c:\chat\chat.exe"),
    ]
    assert [p.id for p in reopened.list()] == [created.id]


@pytest.mark.parametrize("minutes", [5, 480])
def test_duration_boundaries(profiles, minutes):
    assert profiles.create(ProfileDraft("Работа", minutes)).duration_min == minutes


@pytest.mark.parametrize(
    ("draft", "field"),
    [
        (ProfileDraft("  ", 25), "name"),
        (ProfileDraft("x" * 101, 25), "name"),
        (ProfileDraft("Работа", 4), "duration_min"),
        (ProfileDraft("Работа", 481), "duration_min"),
        (ProfileDraft("Работа", 25.5), "duration_min"),
        (ProfileDraft("Работа", True), "duration_min"),
        (ProfileDraft("Работа", 25, sites=("vk.com", "invalid")), "sites"),
        (ProfileDraft("Работа", 25, apps=("chat.exe",)), "apps"),
    ],
)
def test_invalid_creation_leaves_no_partial_profile(profiles, draft, field):
    with pytest.raises(ValidationError) as error:
        profiles.create(draft)
    assert error.value.field == field
    assert profiles.list() == []


def test_names_are_unique_without_case_including_cyrillic(profiles):
    first = profiles.create(ProfileDraft("Работа", 25))
    with pytest.raises(ValidationError) as error:
        profiles.create(ProfileDraft("  РАБОТА ", 30))
    assert error.value.field == "name"
    assert [p.id for p in profiles.list()] == [first.id]


def test_update_replaces_rules_without_orphans(profiles, session_factory):
    profile = profiles.create(ProfileDraft("Работа", 25, sites=("vk.com",)))
    updated = profiles.update(
        profile.id,
        ProfileDraft(
            "Учёба",
            50,
            apps=(r"C:\Chat\chat.exe",),
        ),
    )
    assert (updated.name, updated.duration_min) == ("Учёба", 50)
    assert [r.value for r in updated.rules] == [r"c:\chat\chat.exe"]
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(FocusRule)) == 1
    assert profiles.get(profile.id).created_at == profile.created_at
    profiles.update(profile.id, ProfileDraft("Учёба", 50))
    assert profiles.get(profile.id).rules == []


def test_invalid_update_preserves_existing_profile_and_rules(profiles):
    profile = profiles.create(ProfileDraft("Работа", 25, sites=("vk.com",)))
    profiles.create(ProfileDraft("Учёба", 50))
    for draft in [
        ProfileDraft("РАБОТА", 25, sites=("invalid",)),
        ProfileDraft("Учёба", 50, sites=("youtube.com",)),
    ]:
        with pytest.raises(ValidationError):
            profiles.update(profile.id, draft)
        loaded = profiles.get(profile.id)
        assert (loaded.name, loaded.duration_min) == ("Работа", 25)
        assert [r.value for r in loaded.rules] == ["vk.com"]


def test_profile_can_keep_its_own_name(profiles):
    profile = profiles.create(ProfileDraft("Работа", 25))
    assert profiles.update(profile.id, ProfileDraft("Работа", 30)).duration_min == 30


def test_missing_profile_has_clear_error(profiles):
    with pytest.raises(NotFoundError):
        profiles.get(999)
    with pytest.raises(NotFoundError):
        profiles.update(999, ProfileDraft("Работа", 25))


@pytest.mark.parametrize("advanced", ["strict", "whitelist", "exception"])
def test_simple_editor_does_not_erase_unsupported_settings(profiles, session_factory, advanced):
    profile = profiles.create(ProfileDraft("Работа", 25, sites=("vk.com",)))
    with session_factory.begin() as session:
        stored = session.get(FocusProfile, profile.id)
        if advanced == "strict":
            stored.mode = Mode.STRICT
        elif advanced == "whitelist":
            stored.site_mode = ListMode.WHITE
        else:
            stored.rules.append(
                FocusRule(
                    resource_type=ResourceType.SITE,
                    kind=RuleKind.EXCEPTION,
                    value="dev.vk.com",
                )
            )
    before = profiles.get(profile.id)
    with pytest.raises(ValidationError) as error:
        profiles.update(profile.id, ProfileDraft("Другое", 50))
    assert error.value.field == "profile"
    after = profiles.get(profile.id)
    assert (after.name, after.mode, after.site_mode) == (before.name, before.mode, before.site_mode)
    assert [(r.kind, r.value) for r in after.rules] == [(r.kind, r.value) for r in before.rules]


def test_edit_keeps_existing_links_and_session_snapshot(profiles, session_factory):
    profile = profiles.create(ProfileDraft("Работа", 25, sites=("vk.com",)))
    start = datetime(2026, 11, 30, 9, tzinfo=UTC)
    snapshot = {"name": "Работа", "sites": ["vk.com"], "duration_min": 25}
    with session_factory.begin() as session:
        task = Task(name="Макет", project=Project(name="Проект"))
        session.add(task)
        session.flush()
        stored = session.get(FocusProfile, profile.id)
        stored.task_id = task.id
        session.add(
            FocusSession(
                profile_id=profile.id,
                profile_name="Работа",
                profile_snapshot=snapshot,
                mode=Mode.SOFT,
                task_id=task.id,
                started_at=start,
                planned_end_at=start + timedelta(minutes=25),
            )
        )
        task_id = task.id
    profiles.update(profile.id, ProfileDraft("Учёба", 50, sites=("youtube.com",)))
    assert profiles.get(profile.id).task_id == task_id
    with session_factory() as session:
        focus_session = session.scalars(select(FocusSession)).one()
        assert focus_session.profile_name == "Работа"
        assert focus_session.profile_snapshot == snapshot
        assert focus_session.planned_end_at == start + timedelta(minutes=25)
