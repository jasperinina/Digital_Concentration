"""Тик мягкой сессии раз в секунду. События рабочего таймера здесь не используются."""

from PySide6.QtCore import QObject, QTimer, Signal

from app.focus.domain.errors import FocusError
from app.focus.domain.sessions import SessionInfo, SessionPlan, SessionService


class SessionController(QObject):
    changed = Signal()
    finished = Signal(object)

    def __init__(self, service: SessionService, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.error = ""
        self.warning = ""
        self.active: SessionInfo | None = None
        self._stop_requested = False
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        # Создание виджета не означает перезапуск приложения: recover вызывает точка входа.
        try:
            self.active = service.active()
        except FocusError as exc:
            self.error = str(exc)
        if self.active:
            self.timer.start()

    @property
    def remaining(self) -> int:
        return self.service.remaining_seconds(self.active) if self.active else 0

    def start(self, plan: SessionPlan) -> bool:
        try:
            self.active = self.service.start(plan)
        except FocusError as exc:
            self.error = str(exc)
            self.changed.emit()
            return False
        self.error = ""
        self._stop_requested = False
        self.warning = "\n".join(self.service.blocking_warnings)
        self.timer.start()
        self.changed.emit()
        return True

    def stop(self, session_id: int) -> bool:
        self._stop_requested = True
        try:
            finished = self.service.stop(session_id)
            self.active = self.service.active()
        except FocusError as exc:
            self._failed(exc)
            return False
        self.error = ""
        self._stop_requested = False
        self.warning = "\n".join(self.service.blocking_warnings)
        if self.active is None:
            self.timer.stop()
        self.changed.emit()
        self.finished.emit(finished)
        return True

    def retry(self) -> None:
        if self._stop_requested and self.active:
            self.stop(self.active.id)
        else:
            self.refresh()

    def refresh(self) -> None:
        try:
            finished = self.service.tick()
            self.active = self.service.active()
        except FocusError as exc:
            self._failed(exc)
            return
        self.error = ""
        self.warning = "\n".join(self.service.blocking_warnings)
        if self.active is None:
            self.timer.stop()
        else:
            self.timer.start()
        self.changed.emit()
        if finished is not None:
            self.finished.emit(finished)

    def _failed(self, exc: FocusError) -> None:
        self.error = str(exc)
        # Без серии одинаковых сообщений каждую секунду; повторяет пользователь.
        self.timer.stop()
        self.changed.emit()
