"""Раздел «История» (путь П3): день и неделя, переход по дням, нижняя строка
со статусом и подтверждением.

Вход — из бокового меню, из «Сегодня» и из диалога незавершенной сессии.
"""

from datetime import date, timedelta

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from app.core.ui.controls import Button
from app.core.ui.forms import LabeledSwitch, SegmentedControl
from app.core.ui.icons import pixmap
from app.core.ui.theme import theme
from app.core.ui.widgets import IconButton, Page, text
from app.timetracking.formatting import day_title, week_title
from app.timetracking.history import DayStatus, week_start
from app.timetracking.module import TimeTracking
from app.timetracking.timer import TimerState
from app.timetracking.ui.controller import TimerController
from app.timetracking.ui.history.actions import HistoryActions
from app.timetracking.ui.history.day_view import DayView
from app.timetracking.ui.history.presenters import day_footer, week_footer
from app.timetracking.ui.history.week_view import WeekView

DAY, WEEK = "day", "week"
FOOTER_ICONS = {
    "warning": ("alert-triangle", "icon/warning"),
    "positive": ("lock", "icon/positive"),
    "neutral": ("clock", "icon/secondary"),
}
LIVE_REFRESH_MS = 60_000


class HistoryPage(QWidget):
    def __init__(
        self,
        tt: TimeTracking,
        controller: TimerController,
        actions: HistoryActions,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._tt = tt
        self._controller = controller
        self.actions = actions
        self.mode = DAY
        self.current_day = tt.history.today()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.content = Page("История")
        self.content.subtitle_label.setVisible(False)
        root.addWidget(self.content, 1)
        self._build_header()

        self.stack = QStackedWidget()
        self.day_view = DayView(actions)
        self.week_view = WeekView(self.show_day, self._unlock_from_week)
        self.stack.addWidget(self.day_view)
        self.stack.addWidget(self.week_view)
        self.content.body.addWidget(self.stack, 1)
        root.addWidget(self._build_footer())

        actions.changed.connect(self.refresh)
        controller.status_changed.connect(self._on_timer_changed)
        self._live = QTimer(self)
        self._live.setInterval(LIVE_REFRESH_MS)
        self._live.timeout.connect(self.refresh)

    # --- построение ---

    def _build_header(self) -> None:
        nav = QHBoxLayout()
        nav.setSpacing(4)
        self.prev_button = IconButton("chevron-left", "Назад")
        self.prev_button.clicked.connect(lambda: self._step(-1))
        self.next_button = IconButton("chevron-right", "Вперёд")
        self.next_button.clicked.connect(lambda: self._step(1))
        self.period_label = text("", "body-medium")
        nav.addWidget(self.prev_button)
        nav.addWidget(self.period_label)
        nav.addWidget(self.next_button)
        nav.addStretch(1)
        self.content.header.addLayout(nav)

        bar = self.content.top_bar
        bar.setSpacing(12)
        self.only_estimates = LabeledSwitch("Только восстановленное")
        self.only_estimates.switch.toggled.connect(
            lambda on: self.week_view.set_only_estimates(on, self.actions.tz())
        )
        top = Qt.AlignmentFlag.AlignTop
        bar.addWidget(self.only_estimates, 0, top)
        self.mode_switch = SegmentedControl([(DAY, "День"), (WEEK, "Неделя")], DAY)
        self.mode_switch.changed.connect(self._on_mode)
        bar.addWidget(self.mode_switch, 0, top)
        self.add_button = Button("Добавить запись", "secondary", icon="plus")
        self.add_button.clicked.connect(lambda: self.actions.add_entry(self.current_day))
        bar.addWidget(self.add_button, 0, top)

    def _build_footer(self) -> QFrame:
        footer = QFrame(objectName="PageFooter")
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(32, 14, 32, 14)
        layout.setSpacing(8)
        self.footer_icon = QLabel()
        self.footer_icon.setFixedSize(16, 16)
        layout.addWidget(self.footer_icon)
        self.footer_text = text("", "body-secondary")
        layout.addWidget(self.footer_text, 1)
        self.unlock_button = Button("Разблокировать", "secondary", icon="unlock")
        self.unlock_button.clicked.connect(lambda: self.actions.unlock_day(self.current_day))
        self.next_pending_button = Button("Проверить по очереди", "secondary")
        self.next_pending_button.clicked.connect(self._open_next_pending)
        self.confirm_button = Button("Подтвердить день", "primary", icon="check")
        self.confirm_button.clicked.connect(self._confirm)
        for button in (self.unlock_button, self.next_pending_button, self.confirm_button):
            layout.addWidget(button)
        self.footer = footer
        return footer

    # --- навигация ---

    def show_day(self, day: date) -> None:
        self.current_day = min(day, self._tt.history.today())
        self.mode_switch.set_value(DAY)
        self.mode = DAY
        self.refresh()

    def show_week(self, day: date | None = None) -> None:
        if day is not None:
            self.current_day = day
        self.mode_switch.set_value(WEEK)
        self.mode = WEEK
        self.refresh()

    def _on_mode(self, mode: str) -> None:
        self.mode = mode
        self.refresh()

    def _step(self, direction: int) -> None:
        delta = timedelta(days=direction * (7 if self.mode == WEEK else 1))
        today = self._tt.history.today()
        target = self.current_day + delta
        if self.mode == WEEK and target > today:
            target = today
        self.current_day = min(target, today)
        self.refresh()

    def _open_next_pending(self) -> None:
        day = self._tt.history.first_pending(self.current_day)
        if day is not None:
            self.show_day(day)

    def _unlock_from_week(self, day: date) -> None:
        self.actions.unlock_day(day)

    def _confirm(self) -> None:
        if self.mode == WEEK:
            self.actions.confirm_week(self.current_day)
        else:
            self.actions.confirm_day(self.current_day)

    def _on_timer_changed(self, status) -> None:
        running = status.state is TimerState.RUNNING
        if running and not self._live.isActive():
            self._live.start()
        elif not running:
            self._live.stop()
        if self.isVisible():
            self.refresh()

    # --- данные ---

    def refresh(self) -> None:
        tz = self.actions.tz()
        today = self._tt.history.today()
        week = self.mode == WEEK
        self.stack.setCurrentWidget(self.week_view if week else self.day_view)
        self.only_estimates.setVisible(week)
        self.add_button.setVisible(not week)
        if week:
            start = week_start(self.current_day)
            self.period_label.setText(week_title(start))
            self.next_button.setEnabled(start + timedelta(days=7) <= today)
            review = self._tt.history.week(self.current_day)
            self.week_view.set_week(review, tz)
            self._render_week_footer(len(review.pending))
        else:
            self.period_label.setText(day_title(self.current_day))
            self.next_button.setEnabled(self.current_day < today)
            review = self._tt.history.day(self.current_day)
            self.day_view.set_review(review, tz)
            self._render_day_footer(review, tz)

    def _render_day_footer(self, review, tz) -> None:
        self.footer.setVisible(review.status is not DayStatus.EMPTY)
        message, tone = day_footer(review, tz)
        self._set_footer(message, tone)
        self.unlock_button.setVisible(review.is_locked)
        self.next_pending_button.setVisible(False)
        self.confirm_button.set_content("Подтвердить день", "check")
        self.confirm_button.setVisible(review.can_confirm)

    def _render_week_footer(self, pending: int) -> None:
        self.footer.setVisible(True)
        self._set_footer(week_footer(pending), "warning" if pending else "positive")
        self.unlock_button.setVisible(False)
        self.next_pending_button.setVisible(pending > 0)
        self.confirm_button.set_content("Подтвердить неделю", "check")
        self.confirm_button.setVisible(pending > 0)

    def _set_footer(self, message: str, tone: str) -> None:
        name, token = FOOTER_ICONS[tone]
        self.footer_icon.setPixmap(pixmap(name, theme().color(token), 16))
        self.footer_text.setText(message)
