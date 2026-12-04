"""Белый список приложений: реальные процессы здесь не закрываются."""

import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import psutil
import pytest
from sqlalchemy import select

from app.core.db import init_db
from app.focus.blocker import processes as process_module
from app.focus.blocker.base import Limits, MemoryBlocker
from app.focus.blocker.hosts import HostsBlocker
from app.focus.blocker.windows import WindowsBlocker
from app.focus.blocker.windows_image import query_session_id
from app.focus.domain.errors import BlockerError, SessionStateError, ValidationError
from app.focus.domain.models import EndReason, FocusSession, ListMode
from app.focus.domain.profiles import ProfileDraft, ProfileService
from app.focus.domain.sessions import SessionPlan, SessionService
from tests.focus.test_processes import FakeProcess, make_blocker

ALLOWED = r"C:\Apps\Work.exe"


def white_draft(name="Работа", apps=(ALLOWED,)):
    return ProfileDraft(name, 5, apps=apps, app_mode=ListMode.WHITE)


def test_whitelist_profile_survives_reopen_and_can_change_modes(session_factory, db_path):
    profiles = ProfileService(session_factory)
    profile = profiles.create(white_draft())
    factory = init_db(db_path)
    try:
        reopened = ProfileService(factory)
        loaded = reopened.get(profile.id)
        assert loaded.app_mode is ListMode.WHITE
        assert loaded.site_mode is ListMode.BLACK
        assert [rule.value for rule in loaded.rules] == [ALLOWED.lower()]
        reopened.update(profile.id, ProfileDraft("Работа", 10, apps=(ALLOWED,)))
        assert reopened.get(profile.id).app_mode is ListMode.BLACK
        reopened.update(profile.id, white_draft())
        assert reopened.get(profile.id).app_mode is ListMode.WHITE
    finally:
        factory.kw["bind"].dispose()


def test_invalid_app_mode_does_not_overwrite_profile(session_factory):
    profiles = ProfileService(session_factory)
    profile = profiles.create(white_draft())
    with pytest.raises(ValidationError) as error:
        profiles.update(profile.id, ProfileDraft("Другое", 25, app_mode="invalid"))
    assert error.value.field == "app_mode"
    assert profiles.get(profile.id).app_mode is ListMode.WHITE
    assert profiles.get(profile.id).name == "Работа"


def test_preview_keeps_whitelist_snapshot_after_profile_changes(session_factory):
    profiles = ProfileService(session_factory)
    profile = profiles.create(white_draft())
    backend = MemoryBlocker()
    sessions = SessionService(session_factory, backend)
    plan = sessions.preview(profile.id)
    assert plan.limits.app_mode is ListMode.WHITE
    profiles.update(profile.id, ProfileDraft("Другой", 10, apps=(r"C:\Other\Chat.exe",)))
    info = sessions.start(plan)
    profiles.update(profile.id, ProfileDraft("Изменён ещё раз", 25))
    assert info.limits.app_mode is ListMode.WHITE
    assert backend.limits.apps == (ALLOWED.lower(),)
    assert backend.limits.app_mode is ListMode.WHITE
    assert sessions.active().limits == info.limits
    with session_factory() as db:
        snapshot = db.get(FocusSession, info.id).profile_snapshot
        assert snapshot["version"] == 2
        assert snapshot["app_mode"] == "white"
    sessions.stop(info.id)
    assert sessions.history()[0].limits.app_mode is ListMode.WHITE


def test_empty_whitelist_can_save_but_cannot_start_even_with_sites(session_factory):
    profiles = ProfileService(session_factory)
    profile = profiles.create(
        ProfileDraft("Пустой белый", 5, sites=("example.com",), app_mode=ListMode.WHITE)
    )
    backend = MemoryBlocker()
    service = SessionService(session_factory, backend)
    with pytest.raises(ValidationError, match="разрешённую программу"):
        service.preview(profile.id)
    plan = SessionPlan(profile.id, profile.name, 5, Limits(app_mode=ListMode.WHITE))
    with pytest.raises(ValidationError, match="разрешённую программу"):
        service.start(plan)
    assert backend.limits is None
    with session_factory() as db:
        assert list(db.scalars(select(FocusSession))) == []


@pytest.mark.parametrize("operation", ["stop", "tick", "recover"])
def test_all_endings_clear_whitelist_and_keep_history_mode(session_factory, operation):
    profile = ProfileService(session_factory).create(white_draft())
    clock = {"now": datetime(2026, 12, 4, 9, tzinfo=UTC)}
    backend = MemoryBlocker()
    service = SessionService(session_factory, backend, lambda: clock["now"])
    info = service.start(service.preview(profile.id))
    clock["now"] += timedelta(seconds=300 if operation == "tick" else 75)
    result = service.stop(info.id) if operation == "stop" else getattr(service, operation)()
    assert result.limits.app_mode is ListMode.WHITE
    assert (
        result.end_reason
        is {
            "stop": EndReason.EARLY_SOFT,
            "tick": EndReason.COMPLETED,
            "recover": EndReason.RECOVERED,
        }[operation]
    )
    assert backend.limits is None
    assert service.active() is None


def test_legacy_snapshot_defaults_to_black_and_invalid_mode_is_not_guessed(session_factory):
    profile = ProfileService(session_factory).create(ProfileDraft("Старый", 5, apps=(ALLOWED,)))
    service = SessionService(session_factory, MemoryBlocker())
    info = service.start(service.preview(profile.id))
    with session_factory.begin() as db:
        db.get(FocusSession, info.id).profile_snapshot = {"version": 1, "apps": [ALLOWED]}
    assert service.get(info.id).limits.app_mode is ListMode.BLACK
    with session_factory.begin() as db:
        db.get(FocusSession, info.id).profile_snapshot = {"app_mode": "invalid"}
    with pytest.raises(SessionStateError, match="повреждён"):
        service.get(info.id)


def white_blocker(processes=(), **kwargs):
    kwargs.setdefault("session_id_reader", lambda _: 1)
    return make_blocker(processes, **kwargs)


def test_whitelist_keeps_allowed_path_and_closes_other_current_user_programs():
    allowed = FakeProcess(path=ALLOWED.upper())
    denied = FakeProcess(pid=101)
    other_drive = FakeProcess(pid=102, path=r"D:\Apps\Work.exe")
    other_user = FakeProcess(pid=103, user=r"PC\Other")
    blocker = white_blocker([allowed, denied, other_drive, other_user])
    blocker.apply((ALLOWED,), mode=ListMode.WHITE)
    assert blocker.poll().terminated == (101, 102)
    assert not allowed.terminated
    assert not other_user.terminated


@pytest.mark.parametrize("pid", [0, 4, 999, 222])
def test_whitelist_keeps_system_self_and_launcher_pids(pid):
    process = FakeProcess(pid=pid)
    blocker = white_blocker([process], protected_pids=(222,))
    blocker.apply((ALLOWED,), mode=ListMode.WHITE)
    assert blocker.poll().terminated == ()
    assert not process.terminated


@pytest.mark.parametrize(
    "path, name",
    [
        (r"C:\Windows\System32\any.exe", "any.exe"),
        (r"C:\TimeTracker\TimeTracker.exe", "TimeTracker.exe"),
        (r"C:\Other\shell.exe", "explorer.exe"),
    ],
)
def test_whitelist_keeps_protected_paths_and_process_names(path, name):
    process = FakeProcess(path=path, name=name)
    blocker = white_blocker([process])
    blocker.apply((ALLOWED,), mode=ListMode.WHITE)
    assert blocker.poll().terminated == ()


@pytest.mark.parametrize("session_id", [0, 2, None])
def test_whitelist_never_closes_services_other_sessions_or_unknown_sessions(session_id):
    process = FakeProcess()
    blocker = white_blocker(
        [process], session_id_reader=lambda pid: 1 if pid == 999 else session_id
    )
    blocker.apply((ALLOWED,), mode=ListMode.WHITE)
    assert blocker.poll().terminated == ()
    assert not process.terminated


@pytest.mark.parametrize("own_session", [0, None])
def test_whitelist_requires_known_interactive_session_before_changing_active_rules(own_session):
    blocker = white_blocker(session_id_reader=lambda _: own_session)
    blocker.apply((ALLOWED,))
    old = blocker.paths
    with pytest.raises(BlockerError, match="сессию Windows"):
        blocker.apply((ALLOWED,), mode=ListMode.WHITE)
    assert blocker.paths == old
    assert blocker.mode is ListMode.BLACK


def test_empty_whitelist_and_missing_allowed_executable_leave_previous_rules_unchanged():
    blocker = white_blocker(is_file=lambda path: path == ALLOWED.lower())
    blocker.apply((ALLOWED,))
    for values in ((), (r"C:\Missing\gone.exe",)):
        with pytest.raises(BlockerError):
            blocker.apply(values, mode=ListMode.WHITE)
        assert blocker.paths == frozenset((ALLOWED.lower(),))
        assert blocker.mode is ListMode.BLACK


def test_protected_program_can_be_selected_as_allowed():
    blocker = white_blocker()
    blocker.apply((r"C:\Windows\System32\notepad.exe",), mode=ListMode.WHITE)
    assert blocker.mode is ListMode.WHITE


def test_whitelist_reports_denial_retries_new_processes_and_stops_on_clear():
    process = FakeProcess()
    process.terminate_error = psutil.AccessDenied(process.pid)
    processes = [process]
    blocker = white_blocker(processes)
    blocker.apply((ALLOWED,), mode=ListMode.WHITE)
    assert blocker.poll().issues[0].pid == process.pid
    process.terminate_error = None
    assert blocker.poll().terminated == (process.pid,)
    next_process = FakeProcess(pid=101)
    processes[:] = [next_process]
    assert blocker.poll().terminated == (101,)
    next_process.terminated = False
    blocker.clear()
    assert blocker.poll().terminated == ()
    assert not next_process.terminated


def test_preflight_does_not_change_running_whitelist_session_identity():
    values = {999: 1, 100: 1}
    process = FakeProcess()
    blocker = white_blocker([process], session_id_reader=values.get)
    blocker.apply((ALLOWED,), mode=ListMode.WHITE)
    values[999] = 2
    blocker.validate((ALLOWED,), mode=ListMode.WHITE)
    assert blocker.poll().terminated == (100,)


def test_windows_whitelist_failure_compensates_hosts_and_process_control(session_factory, tmp_path):
    path = tmp_path / "hosts"
    original = b"# user settings\r\n127.0.0.1 localhost"
    path.write_bytes(original)
    process = FakeProcess()
    process.terminate_error = psutil.AccessDenied(process.pid)
    processes = white_blocker([process])
    backend = WindowsBlocker(HostsBlocker(path, lambda: None), processes, lambda: True)
    profile = ProfileService(session_factory).create(
        ProfileDraft("Работа", 5, sites=("example.com",), apps=(ALLOWED,), app_mode=ListMode.WHITE)
    )
    service = SessionService(session_factory, backend)
    with pytest.raises(BlockerError, match="Не удалось закрыть"):
        service.start(service.preview(profile.id))
    assert path.read_bytes() == original
    assert service.active() is None
    assert not processes.paths
    assert processes.mode is ListMode.BLACK


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 API")
def test_windows_session_reader_is_read_only_and_handles_missing_process():
    assert query_session_id(psutil.Process().pid) is not None
    assert query_session_id(0xFFFFFFFF) is None


def test_white_mode_protects_actual_launcher_chain_but_black_mode_does_not_query_it(monkeypatch):
    launcher = FakeProcess(pid=222)
    reads = []

    class Current:
        def parents(self):
            reads.append(True)
            return [SimpleNamespace(pid=222)]

    monkeypatch.setattr(process_module.psutil, "Process", lambda: Current())
    blocker = process_module.ProcessBlocker(
        processes=lambda: [launcher],
        username=r"PC\Anna",
        own_executables=(r"C:\TimeTracker\TimeTracker.exe",),
        is_file=lambda _: True,
        session_id_reader=lambda _: 1,
    )
    blocker.apply((ALLOWED,))
    assert reads == []
    blocker.apply((ALLOWED,), mode=ListMode.WHITE)
    assert reads
    assert blocker.poll().terminated == ()
    assert not launcher.terminated


def test_unreadable_launcher_chain_rejects_white_mode_without_changing_black_rules(monkeypatch):
    class Current:
        def parents(self):
            raise psutil.AccessDenied(222)

    monkeypatch.setattr(process_module.psutil, "Process", lambda: Current())
    blocker = process_module.ProcessBlocker(
        username=r"PC\Anna",
        own_executables=(r"C:\TimeTracker\TimeTracker.exe",),
        is_file=lambda _: True,
        session_id_reader=lambda _: 1,
    )
    blocker.apply((ALLOWED,))
    with pytest.raises(BlockerError, match="процессы запуска"):
        blocker.apply((ALLOWED,), mode=ListMode.WHITE)
    assert blocker.mode is ListMode.BLACK
    assert blocker.paths == frozenset((ALLOWED.lower(),))


def test_white_preflight_failure_does_not_modify_hosts_or_enumerate_processes(tmp_path):
    path = tmp_path / "hosts"
    original = b"# user settings\r\n127.0.0.1 localhost"
    path.write_bytes(original)
    calls = []
    processes = make_blocker(session_id_reader=lambda _: None)
    processes._processes = lambda: calls.append(True) or []
    backend = WindowsBlocker(HostsBlocker(path, lambda: None), processes, lambda: True)
    with pytest.raises(BlockerError, match="сессию Windows"):
        backend.apply(Limits(("example.com",), (ALLOWED,), ListMode.WHITE))
    assert path.read_bytes() == original
    assert calls == []


def test_white_windows_lifecycle_keeps_allowed_and_releases_others_without_admin(tmp_path):
    path = tmp_path / "hosts"
    path.write_bytes(b"# user settings")
    allowed, denied = FakeProcess(path=ALLOWED), FakeProcess(pid=101)
    processes = white_blocker([allowed, denied])
    backend = WindowsBlocker(HostsBlocker(path, lambda: None), processes, lambda: False)
    backend.apply(Limits(apps=(ALLOWED,), app_mode=ListMode.WHITE))
    assert not allowed.terminated
    assert denied.terminated
    denied.terminated = False
    backend.clear()
    backend.poll()
    assert not denied.terminated
    assert path.read_bytes() == b"# user settings"
