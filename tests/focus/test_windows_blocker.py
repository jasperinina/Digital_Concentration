from datetime import UTC, datetime, timedelta

import psutil
import pytest

from app.focus.blocker.base import Limits
from app.focus.blocker.hosts import HostsBlocker
from app.focus.blocker.windows import WindowsBlocker
from app.focus.domain.errors import BlockerError
from app.focus.domain.profiles import ProfileDraft, ProfileService
from app.focus.domain.sessions import SessionService
from tests.focus.test_processes import FakeProcess, make_blocker


@pytest.fixture
def runtime(tmp_path):
    path = tmp_path / "hosts"
    path.write_bytes(b"# user entry\r\n127.0.0.1 localhost")
    processes = []
    blocker = WindowsBlocker(
        HostsBlocker(path, lambda: None),
        make_blocker(processes),
        admin_check=lambda: True,
    )
    return blocker, path, processes


def test_no_admin_for_sites_is_reported_without_changes(runtime):
    blocker, path, _ = runtime
    blocker._admin_check = lambda: False
    original = path.read_bytes()
    with pytest.raises(BlockerError, match="администратора"):
        blocker.apply(Limits(sites=("example.com",)))
    assert path.read_bytes() == original


def test_app_only_profile_does_not_require_admin(runtime):
    blocker, path, processes = runtime
    blocker._admin_check = lambda: False
    process = FakeProcess()
    processes.append(process)
    original = path.read_bytes()
    blocker.apply(Limits(apps=(process.path,)))
    assert process.terminated
    assert path.read_bytes() == original
    blocker.clear()


def test_invalid_program_does_not_partially_modify_hosts(runtime):
    blocker, path, _ = runtime
    original = path.read_bytes()
    with pytest.raises(BlockerError):
        blocker.apply(Limits(sites=("example.com",), apps=(r"C:\Windows\System32\notepad.exe",)))
    assert path.read_bytes() == original


def test_session_lifecycle_removes_only_owned_hosts_and_stops_process_control(
    runtime, session_factory
):
    blocker, path, processes = runtime
    original = path.read_bytes()
    profiles = ProfileService(session_factory)
    profile = profiles.create(
        ProfileDraft("Работа", 5, sites=("example.com",), apps=(r"C:\Apps\Chat.exe",))
    )
    clock = {"now": datetime(2026, 11, 30, 9, tzinfo=UTC)}
    sessions = SessionService(session_factory, blocker, lambda: clock["now"])
    info = sessions.start(sessions.preview(profile.id))
    assert b"0.0.0.0 example.com" in path.read_bytes()
    process = FakeProcess()
    processes.append(process)
    sessions.tick()
    assert process.terminated
    process.terminated = False
    clock["now"] += timedelta(minutes=5)
    assert sessions.tick().id == info.id
    assert path.read_bytes() == original
    assert not process.terminated
    process.terminated = False
    blocker.poll()
    assert not process.terminated


def test_failed_initial_process_block_rolls_back_hosts_via_session(runtime, session_factory):
    blocker, path, processes = runtime
    process = FakeProcess()
    process.terminate_error = psutil.AccessDenied(process.pid)
    processes.append(process)
    profiles = ProfileService(session_factory)
    profile = profiles.create(
        ProfileDraft("Работа", 5, sites=("example.com",), apps=(process.path,))
    )
    sessions = SessionService(session_factory, blocker)
    original = path.read_bytes()
    with pytest.raises(BlockerError, match="Не удалось закрыть"):
        sessions.start(sessions.preview(profile.id))
    assert sessions.active() is None
    assert path.read_bytes() == original
    assert not blocker.processes.paths


def test_later_process_denial_is_exposed_as_warning_and_retried(runtime, session_factory):
    blocker, _, processes = runtime
    profiles = ProfileService(session_factory)
    profile = profiles.create(ProfileDraft("Работа", 5, apps=(r"C:\Apps\Chat.exe",)))
    sessions = SessionService(session_factory, blocker)
    sessions.start(sessions.preview(profile.id))
    process = FakeProcess()
    process.terminate_error = psutil.AccessDenied(process.pid)
    processes.append(process)
    sessions.tick()
    assert sessions.active() is not None
    assert "Не удалось закрыть" in sessions.blocking_warnings[0]
    process.terminate_error = None
    sessions.tick()
    assert sessions.blocking_warnings == ()
