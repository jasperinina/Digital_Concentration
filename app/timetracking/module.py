"""Точка сборки подсистемы учета времени: все сервисы над одной БД и одними часами."""

from sqlalchemy.orm import sessionmaker

from app.core.events import TimerEvents
from app.timetracking.clock import Clock, SystemClock
from app.timetracking.day import DayService
from app.timetracking.entries import EntryService
from app.timetracking.history import HistoryService
from app.timetracking.intervals import TzProvider
from app.timetracking.projects import ProjectService, TaskService
from app.timetracking.timer import TimerService


class TimeTracking:
    def __init__(
        self,
        session_factory: sessionmaker,
        clock: Clock | None = None,
        events: TimerEvents | None = None,
        tz: TzProvider = lambda: None,
    ) -> None:
        self.clock = clock or SystemClock()
        self.tz = tz  # часовой пояс пользователя; None — пояс системы
        self.timer = TimerService(session_factory, self.clock, events)
        self.entries = EntryService(session_factory, self.clock, tz)
        self.projects = ProjectService(session_factory, self.clock)
        self.tasks = TaskService(session_factory, self.clock)
        self.days = DayService(session_factory, self.clock)
        self.history = HistoryService(session_factory, self.clock, tz)
