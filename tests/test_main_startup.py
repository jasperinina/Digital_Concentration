from PySide6.QtWidgets import QMessageBox

from app import main as entry
from app.focus.blocker.base import MemoryBlocker
from app.focus.domain.errors import BlockerError
from app.focus.domain.models import EndReason
from app.focus.domain.profiles import ProfileDraft, ProfileService
from app.focus.domain.sessions import SessionService
from app.focus.startup import acquire_app_lock, prepare_focus


def configure(monkeypatch, qapp, session_factory, tmp_path, backend):
    monkeypatch.setattr(entry, "QApplication", lambda args: qapp)
    monkeypatch.setattr(qapp, "exec", lambda: 0)
    path = tmp_path / "app.lock"
    monkeypatch.setattr(entry, "acquire_app_lock", lambda: acquire_app_lock(path))
    monkeypatch.setattr(entry, "init_db", lambda: session_factory)
    monkeypatch.setattr(entry, "prepare_focus", lambda sf: prepare_focus(sf, blocker=backend))
    return path


def test_entrypoint_recovers_before_window_and_holds_lock_during_event_loop(
    monkeypatch, qapp, session_factory, tmp_path
):
    backend = MemoryBlocker()
    profile = ProfileService(session_factory).create(
        ProfileDraft("Работа", 5, sites=("example.com",))
    )
    service = SessionService(session_factory, backend)
    old = service.start(service.preview(profile.id))
    path = configure(monkeypatch, qapp, session_factory, tmp_path, backend)
    events = []

    class Window:
        def __init__(self, sf, *, focus):
            assert focus.recovered.id == old.id
            assert service.active() is None
            assert backend.limits is None
            assert path.exists()
            events.append("built")

        def show(self):
            events.append("shown")

    monkeypatch.setattr(entry, "MainWindow", Window)

    def loop():
        assert path.exists()
        events.append("loop")
        return 0

    monkeypatch.setattr(qapp, "exec", loop)
    assert entry.main() == 0
    assert events == ["built", "shown", "loop"]
    assert service.get(old.id).end_reason is EndReason.RECOVERED
    assert not path.exists()


def test_entrypoint_opens_focus_error_and_does_not_claim_success(
    monkeypatch, qapp, session_factory, tmp_path
):
    class Backend(MemoryBlocker):
        def clear(self):
            raise BlockerError("Нужны права администратора")

    path = configure(monkeypatch, qapp, session_factory, tmp_path, Backend())
    selected = []

    class Sidebar:
        def select(self, key):
            selected.append(key)

    class Window:
        sidebar = Sidebar()

        def __init__(self, sf, *, focus):
            assert "права администратора" in focus.error
            assert focus.recovered is None

        def show(self):
            pass

    monkeypatch.setattr(entry, "MainWindow", Window)
    assert entry.main() == 0
    assert selected == ["focus"]
    assert not path.exists()


def test_second_launch_does_not_initialize_db_or_recover(monkeypatch, qapp, tmp_path):
    path = tmp_path / "app.lock"
    owner = acquire_app_lock(path)
    monkeypatch.setattr(entry, "QApplication", lambda args: qapp)
    monkeypatch.setattr(entry, "acquire_app_lock", lambda: acquire_app_lock(path))
    messages = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: messages.append(args[-1]))

    def unexpected(*args):
        raise AssertionError("Второй запуск не должен читать БД или снимать ограничения")

    monkeypatch.setattr(entry, "init_db", unexpected)
    monkeypatch.setattr(entry, "prepare_focus", unexpected)
    try:
        assert entry.main() == 1
        assert "уже запущен" in messages[0]
        assert owner.isLocked()
    finally:
        owner.unlock()


def test_db_initialization_error_releases_instance_lock(
    monkeypatch, qapp, session_factory, tmp_path
):
    path = configure(monkeypatch, qapp, session_factory, tmp_path, MemoryBlocker())

    def unavailable():
        raise RuntimeError("test database unavailable")

    monkeypatch.setattr(entry, "init_db", unavailable)
    messages = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: messages.append(args[-1]))
    assert entry.main() == 1
    assert "Не удалось открыть базу данных" in messages[0]
    assert not path.exists()
