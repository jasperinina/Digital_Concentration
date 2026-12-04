from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import event, select

from app.core.db import init_db
from app.focus.blocker.base import MemoryBlocker
from app.focus.domain.errors import BlockerError, NotFoundError, SessionStateError, ValidationError
from app.focus.domain.models import EndReason, FocusProfile, FocusSession, Mode, SessionStatus
from app.focus.domain.profiles import ProfileDraft, ProfileService
from app.focus.domain.sessions import SessionService


class Clock:
    def __init__(self):
        self.value = datetime(2026, 11, 30, 9, tzinfo=UTC)

    def now(self):
        return self.value

    def advance(self, **kwargs):
        self.value += timedelta(**kwargs)


class FailingBlocker(MemoryBlocker):
    fail_apply = False
    fail_clear = False

    def apply(self, limits):
        super().apply(limits)
        if self.fail_apply:
            raise BlockerError("Не удалось применить ограничения")

    def clear(self):
        if self.fail_clear:
            raise BlockerError("Не удалось снять ограничения")
        super().clear()


@pytest.fixture
def setup(session_factory):
    clock = Clock()
    blocker = FailingBlocker()
    profiles = ProfileService(session_factory)
    profile = profiles.create(ProfileDraft("Работа", 5, sites=("example.com",)))
    service = SessionService(session_factory, blocker, clock.now)
    return service, profiles, profile, clock, blocker


def test_preview_does_not_start_or_apply_limits(setup):
    service, _, profile, _, blocker = setup
    plan = service.preview(profile.id)
    assert plan.profile_name == "Работа"
    assert plan.limits.sites == ("example.com",)
    assert blocker.limits is None
    assert service.active() is None


def test_launch_uses_reviewed_snapshot_even_if_profile_changes(setup, session_factory):
    service, profiles, profile, _, blocker = setup
    plan = service.preview(profile.id)
    profiles.update(profile.id, ProfileDraft("Другое", 25, sites=("vk.com",)))
    info = service.start(plan)
    profiles.update(profile.id, ProfileDraft("Учёба", 50))
    assert info.profile_name == "Работа"
    assert info.planned_seconds == 300
    assert info.limits.sites == ("example.com",)
    assert blocker.limits == plan.limits
    with session_factory() as session:
        snapshot = session.get(FocusSession, info.id).profile_snapshot
        assert snapshot["simulated"] is True
        assert snapshot["sites"] == ["example.com"]


def test_countdown_and_automatic_end_are_persistent(setup, db_path):
    service, _, profile, clock, blocker = setup
    info = service.start(service.preview(profile.id))
    clock.advance(seconds=60, microseconds=100)
    assert service.remaining_seconds(info) == 240
    assert service.tick() is None
    clock.advance(seconds=240)
    finished = service.tick()
    assert finished.id == info.id
    assert finished.end_reason is EndReason.COMPLETED
    assert blocker.limits is None
    assert service.remaining_seconds(finished) == 0
    assert service.tick() is None
    reopened = SessionService(init_db(db_path), MemoryBlocker(), clock.now)
    assert reopened.get(info.id).end_reason is EndReason.COMPLETED
    assert reopened.active() is None


def test_early_stop_records_actual_time_and_is_idempotent(setup):
    service, _, profile, clock, blocker = setup
    info = service.start(service.preview(profile.id))
    clock.advance(seconds=37)
    ended = service.stop(info.id)
    assert ended.actual_seconds == 37
    assert ended.end_reason is EndReason.EARLY_SOFT
    assert service.stop(info.id) == ended
    assert blocker.limits is None
    next_info = service.start(service.preview(profile.id))
    assert service.stop(info.id) == ended
    assert service.active().id == next_info.id
    assert blocker.limits is not None


def test_stop_after_deadline_is_completed_not_early(setup):
    service, _, profile, clock, _ = setup
    info = service.start(service.preview(profile.id))
    clock.advance(minutes=6)
    assert service.stop(info.id).end_reason is EndReason.COMPLETED


def test_second_start_does_not_clear_first_session(setup):
    service, _, profile, _, blocker = setup
    first = service.start(service.preview(profile.id))
    limits = blocker.limits
    with pytest.raises(SessionStateError):
        service.start(service.preview(profile.id))
    assert service.active().id == first.id
    assert blocker.limits == limits


def test_simultaneous_starts_allow_only_one_session(setup, session_factory):
    service, _, profile, clock, _ = setup
    plan = service.preview(profile.id)
    barrier = Barrier(2)

    def start():
        other = SessionService(session_factory, MemoryBlocker(), clock.now)
        barrier.wait(timeout=5)
        try:
            return other.start(plan)
        except SessionStateError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: start(), range(2)))
    assert sum(item is not None for item in results) == 1


def test_empty_profile_can_be_saved_but_not_started(setup):
    service, profiles, _, _, _ = setup
    empty = profiles.create(ProfileDraft("Пустой", 25))
    with pytest.raises(ValidationError) as exc:
        service.preview(empty.id)
    assert exc.value.field == "rules"


def test_deleted_profile_cannot_start_from_old_preview(setup, session_factory):
    service, _, profile, _, blocker = setup
    plan = service.preview(profile.id)
    with session_factory.begin() as session:
        session.delete(session.get(FocusProfile, profile.id))
    with pytest.raises(NotFoundError):
        service.start(plan)
    assert blocker.limits is None


def test_apply_error_cleans_partial_limits_without_writing_session(setup, session_factory):
    service, _, profile, _, blocker = setup
    blocker.fail_apply = True
    with pytest.raises(BlockerError):
        service.start(service.preview(profile.id))
    assert blocker.limits is None
    assert service.active() is None
    with session_factory() as session:
        assert list(session.scalars(select(FocusSession))) == []


def test_failed_start_and_failed_cleanup_can_be_retried_with_recover(setup):
    service, _, profile, _, blocker = setup
    blocker.fail_apply = blocker.fail_clear = True
    with pytest.raises(BlockerError, match="снять ограничения не удалось"):
        service.start(service.preview(profile.id))
    assert blocker.limits is not None
    assert service.active() is None
    blocker.fail_clear = False
    service.recover()
    assert blocker.limits is None


def test_commit_failure_cleans_applied_limits(setup, session_factory):
    service, _, profile, _, blocker = setup
    plan = service.preview(profile.id)

    def fail_commit(_session):
        raise RuntimeError("test commit failure")

    event.listen(session_factory, "before_commit", fail_commit)
    try:
        with pytest.raises(RuntimeError, match="test commit failure"):
            service.start(plan)
    finally:
        event.remove(session_factory, "before_commit", fail_commit)
    assert blocker.limits is None
    assert service.active() is None


@pytest.mark.parametrize("operation", ["stop", "tick", "recover"])
def test_clear_failure_does_not_report_success_or_close_session(setup, operation):
    service, _, profile, clock, blocker = setup
    info = service.start(service.preview(profile.id))
    clock.advance(minutes=6)
    blocker.fail_clear = True
    with pytest.raises(BlockerError):
        service.stop(info.id) if operation == "stop" else getattr(service, operation)()
    assert service.active().id == info.id
    assert blocker.limits is not None
    blocker.fail_clear = False
    assert service.stop(info.id).end_reason is EndReason.COMPLETED


def test_recovery_after_restart_closes_soft_session(setup, db_path):
    service, _, profile, clock, blocker = setup
    started = service.start(service.preview(profile.id))
    clock.advance(minutes=2)
    restarted = SessionService(init_db(db_path), blocker, clock.now)
    ended = restarted.recover()
    assert ended.id == started.id
    assert ended.end_reason is EndReason.RECOVERED
    assert ended.actual_seconds == 120
    assert restarted.active() is None
    assert blocker.limits is None
    assert restarted.recover() is None


def test_strict_session_is_never_cleared_by_soft_service(setup, session_factory):
    service, _, profile, _, blocker = setup
    info = service.start(service.preview(profile.id))
    with session_factory.begin() as session:
        session.get(FocusSession, info.id).mode = Mode.STRICT
    for operation in (service.recover, service.tick, lambda: service.stop(info.id)):
        with pytest.raises(SessionStateError):
            operation()
        assert blocker.limits is not None
    with session_factory() as session:
        assert session.get(FocusSession, info.id).status is SessionStatus.ACTIVE


def test_history_excludes_active_and_orders_by_start_then_id(setup):
    service, _, profile, clock, _ = setup
    assert service.history() == []
    plan = service.preview(profile.id)
    first = service.start(plan)
    assert service.history() == []
    service.stop(first.id)
    # Одинаковое время начала: более новая запись идёт первой.
    second = service.start(plan)
    service.stop(second.id)
    clock.advance(minutes=1)
    third = service.start(plan)
    service.stop(third.id)
    active = service.start(plan)
    assert [row.id for row in service.history()] == [third.id, second.id, first.id]
    assert service.active().id == active.id


def test_history_survives_profile_changes_deletion_and_database_reopen(
    setup, session_factory, db_path
):
    service, profiles, profile, clock, _ = setup
    info = service.start(service.preview(profile.id))
    clock.advance(seconds=75)
    service.stop(info.id)
    profiles.update(profile.id, ProfileDraft("Новое имя", 25, sites=("other.example",)))
    with session_factory.begin() as session:
        session.delete(session.get(FocusProfile, profile.id))
    factory = init_db(db_path)
    try:
        history = SessionService(factory, MemoryBlocker()).history()
        assert len(history) == 1
        assert history[0].profile_name == "Работа"
        assert history[0].limits.sites == ("example.com",)
        assert history[0].actual_seconds == 75
        assert history[0].end_reason is EndReason.EARLY_SOFT
        assert history[0].started_at == info.started_at
        assert history[0].started_at.tzinfo is UTC
        assert history[0].simulated is True
    finally:
        factory.kw["bind"].dispose()


@pytest.mark.parametrize("flag", [True, False, None])
def test_history_simulation_comes_from_snapshot_and_never_calls_blocker(
    setup, session_factory, flag
):
    service, _, profile, _, _ = setup
    info = service.start(service.preview(profile.id))
    service.stop(info.id)
    with session_factory.begin() as session:
        row = session.get(FocusSession, info.id)
        row.profile_snapshot = {} if flag is None else {"simulated": flag}

    class NoBlocking:
        def __getattr__(self, name):
            raise AssertionError(f"Чтение истории обратилось к блокировщику: {name}")

    history = SessionService(session_factory, NoBlocking()).history()
    assert len(history) == 1
    assert history[0].simulated is (flag is True)
    assert history[0].limits.sites == ()
