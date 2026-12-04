import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from app.focus import startup
from app.focus.blocker.base import MemoryBlocker
from app.focus.blocker.hosts import HostsBlocker
from app.focus.blocker.windows import WindowsBlocker
from app.focus.domain.errors import BlockerError, FocusError
from app.focus.domain.models import EndReason, FocusSession, Mode
from app.focus.domain.profiles import ProfileDraft, ProfileService
from app.focus.domain.sessions import SessionService
from app.focus.startup import acquire_app_lock, prepare_focus


@pytest.mark.parametrize("with_session", [True, False])
def test_startup_clears_leftover_hosts_with_or_without_session(
    session_factory, tmp_path, with_session
):
    path = tmp_path / "hosts"
    original = b"# user settings\r\n127.0.0.1 localhost"
    path.write_bytes(original)
    backend = WindowsBlocker(HostsBlocker(path, lambda: None), admin_check=lambda: True)
    now = datetime(2026, 12, 4, 9, tzinfo=UTC)
    if with_session:
        profile = ProfileService(session_factory).create(
            ProfileDraft("Работа", 5, sites=("example.com",))
        )
        old = SessionService(session_factory, backend, lambda: now)
        info = old.start(old.preview(profile.id))
    else:
        backend.hosts.apply(("example.com",))
    assert b"TimeTracker-Focus BEGIN" in path.read_bytes()
    fresh_backend = WindowsBlocker(HostsBlocker(path, lambda: None), admin_check=lambda: True)
    result = prepare_focus(
        session_factory, blocker=fresh_backend, now=lambda: now + timedelta(seconds=75)
    )
    assert result.error == ""
    assert result.sessions.simulated is False
    assert result.sessions.active() is None
    assert path.read_bytes() == original
    if with_session:
        assert result.recovered.id == info.id
        assert result.recovered.actual_seconds == 75
        assert result.recovered.end_reason is EndReason.RECOVERED
    else:
        assert result.recovered is None


def test_default_startup_uses_windows_backend_and_recovers_once(session_factory, monkeypatch):
    class Backend(MemoryBlocker):
        simulated = False
        clears = 0

        def clear(self):
            self.clears += 1
            super().clear()

    backend = Backend()
    monkeypatch.setattr(startup, "WindowsBlocker", lambda: backend)
    result = prepare_focus(session_factory)
    assert result.sessions.simulated is False
    assert result.error == ""
    assert backend.clears == 1


def test_unavailable_platform_does_not_fall_back_to_simulation(session_factory, monkeypatch):
    def unavailable():
        raise BlockerError("Этот блокировщик сайтов поддерживает только Windows")

    monkeypatch.setattr(startup, "WindowsBlocker", unavailable)
    result = prepare_focus(session_factory)
    assert result.sessions is None
    assert "только Windows" in result.error


def test_strict_session_is_preserved_and_startup_reports_error(session_factory):
    backend = MemoryBlocker()
    profile = ProfileService(session_factory).create(
        ProfileDraft("Старый профиль", 5, sites=("example.com",))
    )
    service = SessionService(session_factory, backend)
    info = service.start(service.preview(profile.id))
    with session_factory.begin() as db:
        db.get(FocusSession, info.id).mode = Mode.STRICT
    result = prepare_focus(session_factory, blocker=backend)
    assert "Строгая сессия не поддерживается" in result.error
    assert result.recovered is None
    assert backend.limits is not None
    assert result.sessions.get(info.id).ended_at is None


def test_app_lock_rejects_second_instance_and_releases_on_exit(tmp_path, qapp):
    path = tmp_path / "app.lock"
    first = acquire_app_lock(path)
    try:
        with pytest.raises(FocusError, match="уже запущен"):
            acquire_app_lock(path)
        assert first.isLocked()
    finally:
        first.unlock()
    second = acquire_app_lock(path)
    second.unlock()


def test_app_lock_left_by_crashed_process_can_be_reacquired(tmp_path, qapp):
    path = tmp_path / "app.lock"
    script = """
import os, sys
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from app.focus.startup import acquire_app_lock
app = QCoreApplication(sys.argv)
lock = acquire_app_lock(Path(sys.argv[1]))
os._exit(23)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(path)],
        capture_output=True,
        timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    assert result.returncode == 23, result.stderr
    assert path.exists()
    lock = acquire_app_lock(path)
    lock.unlock()


def test_app_lock_reports_inaccessible_location(tmp_path):
    parent = tmp_path / "not-a-folder"
    parent.write_text("file", encoding="utf-8")
    with pytest.raises(FocusError, match="папку данных"):
        acquire_app_lock(parent / "app.lock")
