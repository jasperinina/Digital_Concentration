"""Панель трея (П2 · 02, 03): запуск и переключение задачи в пару действий
(НФТ-5, гипотеза H03), старт задним числом, пауза и остановка.

- Учет не идет: поиск, недавние задачи, «Когда начали: сейчас / 5 / 15 / 30 мин / …»,
  кнопка «Начать с 14:17».
- Учет идет: время и задача, «Пауза» и «Стоп», ниже — переключение на другую задачу
  с «Когда переключились» и пояснением, где закончится текущий интервал.
- Незавершенная сессия: просьба уточнить конец, другие действия недоступны.

Сбор активности и «Пауза сбора» (П2 · 06, 07) — второй этап. Глобальное сочетание
клавиш из макета появится вместе с настройками, поэтому подсказка Ctrl+Alt+T не
показывается.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLayout, QVBoxLayout, QWidget

from app.core.models import Task
from app.core.ui.controls import Button
from app.core.ui.forms import SearchField, SegmentedControl, TextField
from app.core.ui.theme import set_role, theme
from app.core.ui.widgets import IconButton, StatusPill, text
from app.timetracking.formatting import format_clock
from app.timetracking.module import TimeTracking
from app.timetracking.timer import TimerState, TimerStatus
from app.timetracking.ui.controller import TimerController
from app.timetracking.ui.timer_card import STATE_LABELS

PANEL_WIDTH = 360
START_OFFSETS = [
    ("0", "Сейчас"),
    ("5", "5 мин"),
    ("15", "15 мин"),
    ("30", "30 мин"),
    ("custom", "…"),
]
SWITCH_OFFSETS = [
    ("0", "Сейчас"),
    ("5", "5 мин"),
    ("10", "10 мин"),
    ("15", "15 мин"),
    ("custom", "…"),
]
RECENT_LIMIT = 5


# --- чистая логика (тестируется без Qt) ---


def chosen_start(
    offset_key: str, custom: str, now: datetime, not_before: datetime | None, tz: tzinfo | None
) -> datetime:
    """Момент старта по выбранному сегменту. «…» — время ЧЧ:ММ сегодня (местное).
    not_before — начало текущей записи при переключении: раньше него нельзя."""
    if offset_key == "custom":
        try:
            hours, minutes = (int(p) for p in custom.strip().replace(".", ":").split(":"))
            moment = now.astimezone(tz).replace(hour=hours, minute=minutes, second=0, microsecond=0)
        except ValueError as exc:
            raise ValueError("Укажите время в формате ЧЧ:ММ") from exc
    else:
        moment = now - timedelta(minutes=int(offset_key))
    if moment > now:
        raise ValueError("Время не может быть в будущем")
    if not_before is not None and moment <= not_before:
        raise ValueError(f"Текущая задача начата в {not_before.astimezone(tz):%H:%M}")
    return moment


def place_panel(size: QSize, tray: QRect, available: QRect, cursor: QPoint) -> QPoint:
    """Позиция панели у значка трея: под ним, если значок вверху экрана (строка меню
    macOS), иначе над ним (панель задач Windows). Без геометрии значка — у курсора."""
    anchor = tray if tray.isValid() and not tray.isEmpty() else QRect(cursor, QSize(1, 1))
    x = anchor.center().x() - size.width() // 2
    top_half = anchor.center().y() < available.center().y()
    y = anchor.bottom() + 8 if top_half else anchor.top() - size.height() - 8
    x = max(available.left() + 8, min(x, available.right() - size.width() - 8))
    y = max(available.top() + 8, min(y, available.bottom() - size.height() - 8))
    return QPoint(x, y)


@dataclass(frozen=True)
class TaskChoice:
    task_id: int
    name: str
    project_name: str
    color: str
    today_seconds: float


# --- виджеты ---


class _TaskRow(QFrame):
    chosen = Signal(int)
    start_now = Signal(int)

    def __init__(self, choice: TaskChoice) -> None:
        super().__init__()
        self.choice = choice
        self.setProperty("taskRow", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 8, 8)
        layout.setSpacing(12)
        dot = QFrame()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet(
            f"background: {theme().color(f'project/{choice.color}')}; border-radius: 4px;"
        )
        layout.addWidget(dot)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(text(choice.name, "body-medium"))
        texts.addWidget(text(choice.project_name, "caption"))
        layout.addLayout(texts, 1)
        layout.addWidget(text(format_clock(choice.today_seconds)[:-3], "body-secondary"))
        play = IconButton("play", "Начать сейчас")
        play.clicked.connect(lambda: self.start_now.emit(choice.task_id))
        layout.addWidget(play)

    def set_selected(self, selected: bool) -> None:
        set_role(self, "selected", "true" if selected else "false")

    def enterEvent(self, event) -> None:
        set_role(self, "hovered", "true")
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        set_role(self, "hovered", "false")
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.chosen.emit(self.choice.task_id)
        super().mouseReleaseEvent(event)


class TrayPanel(QWidget):
    open_app = Signal()
    open_settings = Signal()
    resolve_unfinished = Signal()

    def __init__(
        self,
        tt: TimeTracking,
        controller: TimerController,
        tz: Callable[[], tzinfo | None] = lambda: None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._tt = tt
        self._controller = controller
        self._tz = tz
        self._selected: int | None = None
        self._rows: list[_TaskRow] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        # окно всегда по размеру содержимого: список задач меняет высоту панели
        outer.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        card = QFrame(objectName="TrayPanel")
        card.setFixedWidth(PANEL_WIDTH)
        outer.addWidget(card)
        root = QVBoxLayout(card)
        root.setContentsMargins(16, 16, 16, 12)
        root.setSpacing(12)

        header = QHBoxLayout()
        self.status_pill = StatusPill()
        header.addWidget(self.status_pill)
        header.addStretch(1)
        settings = IconButton("settings", "Настройки")
        settings.clicked.connect(lambda: (self.hide(), self.open_settings.emit()))
        header.addWidget(settings)
        root.addLayout(header)

        self.running_box = QWidget()
        running = QVBoxLayout(self.running_box)
        running.setContentsMargins(0, 0, 0, 0)
        running.setSpacing(4)
        self.clock = text("0:00:00", "numeric-display")
        self.task_label = text("", "body-medium")
        self.task_caption = text("", "caption")
        for widget in (self.clock, self.task_label, self.task_caption):
            running.addWidget(widget)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 8, 0, 0)
        buttons.setSpacing(8)
        self.pause_button = Button("Пауза", "secondary", icon="pause")
        self.pause_button.clicked.connect(controller.toggle_pause)
        self.stop_button = Button("Стоп", "secondary")
        self.stop_button.clicked.connect(controller.stop)
        buttons.addWidget(self.pause_button, 1)
        buttons.addWidget(self.stop_button, 1)
        running.addLayout(buttons)
        root.addWidget(self.running_box)

        self.unfinished_box = QWidget()
        unfinished = QVBoxLayout(self.unfinished_box)
        unfinished.setContentsMargins(0, 0, 0, 0)
        unfinished.setSpacing(8)
        message = text("Прошлая сессия не закрыта — уточните, когда закончили работу.", "body")
        message.setWordWrap(True)
        unfinished.addWidget(message)
        resolve = Button("Уточнить конец сессии", "primary")
        resolve.clicked.connect(lambda: (self.hide(), self.resolve_unfinished.emit()))
        unfinished.addWidget(resolve)
        root.addWidget(self.unfinished_box)

        self.picker = QWidget()
        picker = QVBoxLayout(self.picker)
        picker.setContentsMargins(0, 0, 0, 0)
        picker.setSpacing(8)
        self.search = SearchField("Найти задачу или проект")
        self.search.textChanged.connect(lambda _text: self._reload_tasks())
        picker.addWidget(self.search)
        self.list_title = text("НЕДАВНИЕ", "overline")
        picker.addWidget(self.list_title)
        self.list_box = QVBoxLayout()
        self.list_box.setSpacing(2)
        picker.addLayout(self.list_box)
        self.empty_label = text("", "body-secondary")
        self.empty_label.setWordWrap(True)
        picker.addWidget(self.empty_label)

        self.when_title = text("Когда начали", "label")
        picker.addWidget(self.when_title)
        self.start_offsets = SegmentedControl(START_OFFSETS, compact=True)
        self.switch_offsets = SegmentedControl(SWITCH_OFFSETS, compact=True)
        for control in (self.start_offsets, self.switch_offsets):
            control.changed.connect(lambda _key: self._sync_action())
            picker.addWidget(control)
        self.custom_time = TextField("", "ЧЧ:ММ")
        self.custom_time.line.textChanged.connect(lambda _text: self._sync_action())
        picker.addWidget(self.custom_time)
        self.hint = text("", "caption")
        self.hint.setWordWrap(True)
        picker.addWidget(self.hint)
        self.action_button = Button("Начать", "primary", icon="play")
        self.action_button.clicked.connect(self.submit)
        picker.addWidget(self.action_button)
        root.addWidget(self.picker)

        footer = QHBoxLayout()
        open_app = Button("Открыть TimeTracker", "ghost")
        open_app.clicked.connect(lambda: (self.hide(), self.open_app.emit()))
        footer.addWidget(open_app)
        footer.addStretch(1)
        root.addLayout(footer)

        controller.status_changed.connect(self._on_status)
        controller.tick.connect(self._render_clock)
        self._on_status(controller.status)

    # --- открытие ---

    def show_near(self, tray: QRect) -> None:
        self.search.clear()
        self._selected = None
        self.start_offsets.set_value("0")
        self.switch_offsets.set_value("0")
        self.custom_time.set_value("")
        self._on_status(self._controller.status)
        self.adjustSize()
        screen = self.screen().availableGeometry()
        self.move(place_panel(self.sizeHint(), tray, screen, QCursor.pos()))
        self.show()
        self.raise_()
        self.activateWindow()
        self.search.setFocus()

    # --- состояние ---

    def _on_status(self, status: TimerStatus) -> None:
        label, tone = STATE_LABELS[status.state]
        self.status_pill.set_state(label, tone)
        active = status.state in (TimerState.RUNNING, TimerState.PAUSED)
        unfinished = status.state is TimerState.UNFINISHED
        self.running_box.setVisible(active)
        self.unfinished_box.setVisible(unfinished)
        self.picker.setVisible(not unfinished)
        if active:
            started = status.started_at.astimezone(self._tz()) if status.started_at else None
            self.task_label.setText(status.task_name or "")
            since = f" · с {started:%H:%M}" if started else ""
            self.task_caption.setText(f"{status.project_name}{since}")
            paused = status.state is TimerState.PAUSED
            if paused:
                self.pause_button.set_content("Продолжить", "play")
            else:
                self.pause_button.set_content("Пауза", "pause")
        switching = self._switching()
        self.when_title.setText("Когда переключились" if switching else "Когда начали")
        self.start_offsets.setVisible(not switching)
        self.switch_offsets.setVisible(switching)
        self._render_clock()
        self._reload_tasks()

    @property
    def offsets(self) -> SegmentedControl:
        """Сегменты времени текущего режима: старт или переключение."""
        return self.switch_offsets if self._switching() else self.start_offsets

    def _switching(self) -> bool:
        return self._controller.status.state is TimerState.RUNNING

    def _render_clock(self) -> None:
        self.clock.setText(format_clock(self._controller.elapsed_seconds()))

    def _reload_tasks(self) -> None:
        query = self.search.text().strip()
        tasks = self._tt.tasks.search(query) if query else self._tt.tasks.recent(RECENT_LIMIT)
        current = self._controller.status.task_id
        if self._controller.status.state is TimerState.RUNNING:
            tasks = [t for t in tasks if t.id != current]
        self.list_title.setText("НАЙДЕНО" if query else "НЕДАВНИЕ")
        now_local = self._controller.now().astimezone(self._tz())
        today = self._tt.days.summary(now_local.date(), now_local.tzinfo).task_seconds
        choices = [self._choice(t, today) for t in tasks]
        for row in self._rows:
            row.hide()
            row.deleteLater()
        self._rows = []
        for choice in choices:
            row = _TaskRow(choice)
            row.chosen.connect(self._select)
            row.start_now.connect(self._start_now)
            self.list_box.addWidget(row)
            self._rows.append(row)
        if self._selected not in {c.task_id for c in choices}:
            self._selected = choices[0].task_id if choices else None
        if query and not choices:
            self.empty_label.setText("Ничего не найдено")
        elif not choices:
            self.empty_label.setText("Задач пока нет — создайте проект и задачу в TimeTracker")
        self.empty_label.setVisible(not choices)
        self.list_title.setVisible(bool(choices))
        self._sync_action()

    @staticmethod
    def _choice(task: Task, today: dict[int, float]) -> TaskChoice:
        return TaskChoice(
            task.id, task.name, task.project.name, task.project.color, today.get(task.id, 0.0)
        )

    def _select(self, task_id: int) -> None:
        self._selected = task_id
        self._sync_action()

    def _sync_action(self) -> None:
        for row in self._rows:
            row.set_selected(row.choice.task_id == self._selected)
        custom = self.offsets.value() == "custom"
        self.custom_time.setVisible(custom)
        status = self._controller.status
        switching = self._switching()
        self.action_button.setEnabled(self._selected is not None)
        self.hint.setVisible(False)
        self.custom_time.set_error(None)
        try:
            moment = self._start_moment()
        except ValueError as exc:
            if custom and self.custom_time.value():
                self.custom_time.set_error(str(exc))
            self.action_button.setEnabled(False)
            label = "Переключить" if switching else "Начать"
        else:
            at = moment.astimezone(self._tz())
            if switching:
                label = "Переключить"
                chosen = next(
                    (r.choice for r in self._rows if r.choice.task_id == self._selected), None
                )
                if chosen is not None:
                    self.hint.setText(
                        f"«{status.task_name}» закончится в {at:%H:%M}, "
                        f"«{chosen.name}» начнётся с {at:%H:%M}."
                    )
                    self.hint.setVisible(True)
            else:
                label = "Начать сейчас" if self.offsets.value() == "0" else f"Начать с {at:%H:%M}"
        self.action_button.set_content(label, "chevron-right" if switching else "play")

    def _start_moment(self) -> datetime:
        status = self._controller.status
        not_before = status.started_at if status.state is TimerState.RUNNING else None
        return chosen_start(
            self.offsets.value(), self.custom_time.value(), self._controller.now(),
            not_before, self._tz(),
        )  # fmt: skip

    # --- действия ---

    def submit(self) -> None:
        if self._selected is None:
            return
        try:
            moment = self._start_moment()
        except ValueError:
            return
        offset = self.offsets.value()
        started_at = None if offset == "0" else moment
        if self._controller.start(self._selected, started_at):
            self.hide()

    def _start_now(self, task_id: int) -> None:
        if self._controller.start(task_id):
            self.hide()
