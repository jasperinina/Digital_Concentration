"""Связь таймера с интерфейсом: единственная точка, через которую окно, трей и
горячие клавиши управляют таймером. Хранит последний снимок состояния, раз в
секунду сообщает о ходе времени и раз в 30 с сохраняет отметку активности (ФТ-5).
"""

import logging
from datetime import datetime

from PySide6.QtCore import QObject, QTimer, Signal

from app.timetracking.clock import Clock
from app.timetracking.errors import TimeTrackingError
from app.timetracking.timer import HEARTBEAT_INTERVAL_S, TimerService, TimerState, TimerStatus

log = logging.getLogger(__name__)

# Секундный тик, пришедший позже этого срока, означает сон компьютера или зависание:
# конец сессии надо уточнить у пользователя (П2 · 08)
SLEEP_GAP_S = 120


class TimerController(QObject):
    status_changed = Signal(object)  # TimerStatus
    tick = Signal()  # раз в секунду, пока идет учет
    error = Signal(str)  # текст ошибки для пользователя
    unfinished_detected = Signal()  # после сна осталась открытая запись

    def __init__(self, timer: TimerService, clock: Clock, parent: QObject | None = None):
        super().__init__(parent)
        self._timer = timer
        self._clock = clock
        self._status = timer.status()
        self._paused_elapsed = 0.0

        self._ticker = QTimer(self)
        self._ticker.setInterval(1000)
        self._ticker.timeout.connect(self._on_tick)
        self._last_tick = clock.now()
        self._heartbeat = QTimer(self)
        self._heartbeat.setInterval(HEARTBEAT_INTERVAL_S * 1000)
        self._heartbeat.timeout.connect(self._save_heartbeat)
        self._sync_timers()

    @property
    def status(self) -> TimerStatus:
        return self._status

    def now(self) -> datetime:
        return self._clock.now()

    def elapsed_seconds(self) -> float:
        """Время текущего отрезка. На паузе показывается отрезок до паузы
        (продуктовое предположение: так видно, сколько длился последний заход)."""
        if self._status.state is TimerState.PAUSED:
            return self._paused_elapsed
        return self._status.elapsed_seconds(self._clock.now())

    # --- действия ---

    def start(self, task_id: int, started_at: datetime | None = None) -> bool:
        return self._run(lambda: self._timer.start(task_id, started_at))

    def pause(self) -> bool:
        return self._run(self._timer.pause)

    def resume(self) -> bool:
        return self._run(self._timer.resume)

    def stop(self) -> bool:
        return self._run(self._timer.stop)

    def toggle_pause(self) -> bool:
        if self._status.state is TimerState.RUNNING:
            return self.pause()
        if self._status.state is TimerState.PAUSED:
            return self.resume()
        return False

    def resolve_unfinished(self, ended_at: datetime) -> bool:
        return self._run(lambda: self._timer.resolve_unfinished(ended_at))

    def refresh(self) -> None:
        self._set_status(self._timer.status())

    # --- внутреннее ---

    def _on_tick(self) -> None:
        now = self._clock.now()
        slept = (now - self._last_tick).total_seconds() > SLEEP_GAP_S
        self._last_tick = now
        if slept and self._status.state is TimerState.RUNNING:
            self._set_status(self._timer.mark_unfinished())
            self.unfinished_detected.emit()
            return
        self.tick.emit()

    def _run(self, action) -> bool:
        try:
            status = action()
        except TimeTrackingError as exc:
            self.error.emit(str(exc))
            self.refresh()
            return False
        self._set_status(status)
        return True

    def _set_status(self, status: TimerStatus) -> None:
        if status.state is TimerState.PAUSED:
            if self._status.state is TimerState.RUNNING:
                self._paused_elapsed = self._status.elapsed_seconds(self._clock.now())
        else:
            self._paused_elapsed = 0.0
        self._status = status
        self._sync_timers()
        self.status_changed.emit(status)

    def _sync_timers(self) -> None:
        running = self._status.state is TimerState.RUNNING
        for qtimer in (self._ticker, self._heartbeat):
            if running and not qtimer.isActive():
                self._last_tick = self._clock.now()
                qtimer.start()
            elif not running:
                qtimer.stop()

    def _save_heartbeat(self) -> None:
        try:
            self._timer.heartbeat()
        except Exception:  # сбой записи отметки не должен останавливать учет
            log.exception("Не удалось сохранить отметку активности")
