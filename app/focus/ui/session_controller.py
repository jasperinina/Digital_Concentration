"""Тик мягкой сессии раз в секунду. События рабочего таймера здесь не используются."""

from PySide6.QtCore import QObject, QTimer, Signal
from sqlalchemy.exc import SQLAlchemyError

from app.focus.domain.errors import FocusError
from app.focus.domain.sessions import SessionInfo, SessionPlan, SessionService


class SessionController(QObject):
    changed = Signal()
    finished = Signal(object)
    recovered = Signal(object)

    def __init__(self, service: SessionService, parent=None, *, recovery_error: str = "") -> None:
        super().__init__(parent)
        self.service = service
        self.error = recovery_error
        self.warning = ""
        self.active: SessionInfo | None = None
        self._stop_requested = False
        self.recovery_pending = bool(recovery_error)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        if self.recovery_pending:
            return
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
        if self.recovery_pending:
            return False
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
        if self.recovery_pending:
            return False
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
        if self.recovery_pending:
            self._recover()
            return
        if self._stop_requested and self.active:
            self.stop(self.active.id)
        else:
            self.refresh()

    def refresh(self) -> None:
        if self.recovery_pending:
            return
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

    def _recover(self) -> None:
        try:
            info = self.service.recover()
        except FocusError as exc:
            self._failed(exc)
            return
        except SQLAlchemyError:
            self._failed(FocusError("Не удалось восстановить сессию: база данных недоступна"))
            return
        self.recovery_pending = False
        self.active = None
        self.error = ""
        self.warning = ""
        self.changed.emit()
        self.recovered.emit(info)
