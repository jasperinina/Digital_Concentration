"""Предупреждение о длительном или забытом таймере (П2 · 10, аннотация Дениса 2.2).

Когда текущий интервал идет дольше порога без перерыва, показывается уведомление
«Таймер идёт 4 ч 12 мин без перерыва». Сбора активности пока нет, поэтому время
последней активности неизвестно — по аннотации макета кнопка «Остановить сейчас».

Продуктовые предположения: порог 4 ч (из аннотации макета); после «Да, продолжить»
следующее напоминание через 1 ч; если уведомление закрылось само — повтор через
30 мин (общее правило частоты уведомлений).
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from PySide6.QtCore import QObject

from app.timetracking.formatting import format_duration
from app.timetracking.timer import TimerState, TimerStatus
from app.timetracking.ui.controller import TimerController

DEFAULT_THRESHOLD = timedelta(hours=4)
MIN_INTERVAL = timedelta(minutes=30)
SNOOZE_AFTER_CONTINUE = timedelta(hours=1)


@dataclass
class LongTimerPolicy:
    threshold: timedelta = DEFAULT_THRESHOLD
    min_interval: timedelta = MIN_INTERVAL
    snooze: timedelta = SNOOZE_AFTER_CONTINUE
    _entry_id: int | None = field(default=None, init=False)
    _last_shown: datetime | None = field(default=None, init=False)
    _snoozed_until: datetime | None = field(default=None, init=False)

    def should_notify(self, status: TimerStatus, now: datetime) -> bool:
        if status.state is not TimerState.RUNNING or status.started_at is None:
            return False
        if status.entry_id != self._entry_id:  # новый интервал — счет заново
            self._entry_id = status.entry_id
            self._last_shown = self._snoozed_until = None
        if now - status.started_at < self.threshold:
            return False
        if self._snoozed_until is not None and now < self._snoozed_until:
            return False
        return self._last_shown is None or now - self._last_shown >= self.min_interval

    def shown(self, now: datetime) -> None:
        self._last_shown = now

    def keep_working(self, now: datetime) -> None:
        self._snoozed_until = now + self.snooze


def long_timer_texts(status: TimerStatus, now: datetime) -> tuple[str, str]:
    elapsed = format_duration((now - status.started_at).total_seconds())
    return (
        f"Таймер идёт {elapsed} без перерыва",
        f"«{status.task_name}» · {status.project_name}. Вы ещё работаете?",
    )


class LongTimerWatcher(QObject):
    """Проверяет таймер раз в секунду (вместе с тиком) и показывает уведомление.
    show_toast — фабрика уведомления: (заголовок, текст, [(кнопка, действие)])."""

    def __init__(
        self,
        controller: TimerController,
        show_toast: Callable[[str, str, list[tuple[str, Callable[[], None]]]], None],
        policy: LongTimerPolicy | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._show_toast = show_toast
        self.policy = policy or LongTimerPolicy()
        controller.tick.connect(self.check)

    def check(self) -> None:
        status = self._controller.status
        now = self._controller.now()
        if not self.policy.should_notify(status, now):
            return
        self.policy.shown(now)
        title, message = long_timer_texts(status, now)
        self._show_toast(
            title,
            message,
            [
                ("Да, продолжить", lambda: self.policy.keep_working(self._controller.now())),
                ("Остановить сейчас", self._controller.stop),
            ],
        )
