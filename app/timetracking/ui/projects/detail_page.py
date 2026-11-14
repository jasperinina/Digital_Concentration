"""Экран проекта (Проекты 05): задачи с состоянием, фактом и планом, прогрессом и
профилем фокуса; справа — «Сводка».

Кнопка запуска учета в строке задачи — продуктовое предположение (в макете 05 ее
нет): без нее из раздела «Проекты» нельзя начать работу, пока не готовы трей и
«Сегодня».
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from app.core.models import TaskState
from app.core.ui.controls import Button, Card, Note, ProgressBar
from app.core.ui.table import Column, Table
from app.core.ui.widgets import IconButton, Page, StatusPill, text
from app.timetracking.formatting import format_duration, format_plan
from app.timetracking.module import TimeTracking
from app.timetracking.projects import ProjectSummary, TaskSummary
from app.timetracking.timer import TimerState
from app.timetracking.ui.controller import TimerController
from app.timetracking.ui.ports import FocusInfo
from app.timetracking.ui.projects.actions import ProjectActions
from app.timetracking.ui.projects.presenters import (
    TASK_STATE_LABELS,
    TASK_STATE_TONES,
    project_badge,
    summary_caption,
    task_plan_caption,
    tasks_count,
    tracked_or_dash,
)


class ProjectDetailPage(Page):
    back = Signal()

    def __init__(
        self,
        tt: TimeTracking,
        controller: TimerController,
        actions: ProjectActions,
        focus: FocusInfo,
        parent=None,
    ) -> None:
        super().__init__("", " ", parent)
        self._tt = tt
        self._controller = controller
        self._actions = actions
        self._focus = focus
        self.project_id: int | None = None
        self.summary: ProjectSummary | None = None

        back = IconButton("chevron-left", "Все проекты")
        back.clicked.connect(self.back)
        self.top_bar.insertWidget(0, back, 0, Qt.AlignmentFlag.AlignTop)

        # Мета под заголовком: клиент · статус · план
        self.subtitle_label.hide()
        meta = QHBoxLayout()
        meta.setSpacing(8)
        self.client_label = text("", "body-secondary")
        self.badge = StatusPill()
        self.plan_label = text("", "body-secondary")
        meta.addWidget(self.client_label)
        meta.addWidget(self.badge)
        meta.addWidget(self.plan_label)
        meta.addStretch(1)
        self.header.addLayout(meta)

        self.edit_button = Button("Изменить проект", "secondary", icon="pencil")
        self.edit_button.clicked.connect(lambda: actions.edit_project(self.summary))
        self.add_task_button = Button("Задача", "primary", icon="plus")
        self.add_task_button.clicked.connect(lambda: actions.create_task(self.summary))
        self.top_bar.addWidget(self.edit_button, 0, Qt.AlignmentFlag.AlignTop)
        self.top_bar.addWidget(self.add_task_button, 0, Qt.AlignmentFlag.AlignTop)

        content = QHBoxLayout()
        content.setSpacing(16)
        self.tasks = Table(
            [
                Column("Задача"),
                Column("Состояние", 104),
                Column("Факт / план", 112),
                Column("Прогресс", 88),
                Column("Профиль фокуса", 140),
                Column("", 28),
            ],
            "В проекте пока нет задач",
            "Добавьте задачу, чтобы начать учёт",
        )
        content.addWidget(self.tasks, 1)
        content.addWidget(self._build_summary_card())
        self.body.addLayout(content, 1)

    # --- данные ---

    def show_project(self, project_id: int) -> None:
        self.project_id = project_id
        self.refresh()

    def refresh(self) -> None:
        if self.project_id is None:
            return
        summary = self._tt.projects.summary(self.project_id)
        self.summary = summary
        self.title_label.setText(summary.name)
        self.client_label.setText(summary.client or "Без клиента")
        badge = project_badge(summary)
        self.badge.set_state(badge.label, badge.tone)
        self.plan_label.setText(
            f"План {format_plan(summary.planned_minutes)}" if summary.planned_minutes else ""
        )
        profiles = self._focus.profile_names(summary.project_id)
        archived = summary.archived_at is not None
        self.tasks.set_rows([self._task_row(t, profiles, archived) for t in summary.tasks])
        self._render_summary(summary)

    # --- строки задач ---

    def _task_row(self, task: TaskSummary, profiles: dict, archived: bool) -> QWidget:
        name = text(task.name, "cell")
        name.setWordWrap(True)  # длинное название переносится, а не обрезается
        cells = [
            name,
            StatusPill(TASK_STATE_LABELS[task.state], TASK_STATE_TONES[task.state]),
            self._fact_cell(task),
            self._progress_cell(task),
            self._focus_cell(task, profiles),
            self._timer_button(task, archived),
        ]
        return self.tasks.row(cells, lambda: self._actions.edit_task(self.summary, task))

    @staticmethod
    def _fact_cell(task: TaskSummary) -> QWidget:
        cell = QWidget()
        layout = QVBoxLayout(cell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(text(tracked_or_dash(task.tracked_seconds), "cell"))
        layout.addWidget(text(task_plan_caption(task), "caption"))
        return cell

    @staticmethod
    def _progress_cell(task: TaskSummary) -> QWidget:
        if task.progress is None:
            return text("—", "cell-muted")
        cell = QWidget()
        layout = QVBoxLayout(cell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        role = "caption-danger" if task.is_over_plan else "caption-secondary"
        layout.addWidget(text(f"{task.progress}%", role))
        bar = ProgressBar(88)
        bar.set_percent(task.progress)
        layout.addWidget(bar)
        return cell

    @staticmethod
    def _focus_cell(task: TaskSummary, profiles: dict) -> QWidget:
        if task.task_id in profiles:
            label = profiles[task.task_id]
        elif None in profiles:
            label = f"{profiles[None]} · весь проект"
        else:
            label = "—"
        cell = text(label, "cell" if label != "—" else "cell-muted")
        cell.setWordWrap(True)
        return cell

    def _timer_button(self, task: TaskSummary, archived: bool) -> QWidget:
        status = self._controller.status
        running = status.state is TimerState.RUNNING and status.task_id == task.task_id
        if running:
            button = IconButton("pause", "Пауза")
            button.clicked.connect(self._controller.pause)
        else:
            button = IconButton("play", "Начать учёт")
            button.clicked.connect(lambda: self._controller.start(task.task_id))
        button.setVisible(running or (not archived and task.state is not TaskState.DONE))
        return button

    # --- «Сводка» ---

    def _build_summary_card(self) -> Card:
        card = Card()
        card.setFixedWidth(280)
        card.body.setSpacing(12)
        card.body.addWidget(text("Сводка", "heading"))
        self.total_label = text("", "numeric-large")
        self.total_caption = text("", "caption-regular-secondary")
        self.total_bar = ProgressBar()
        card.body.addWidget(self.total_label)
        card.body.addWidget(self.total_caption)
        card.body.addWidget(self.total_bar)

        self.kv: dict[str, QWidget] = {}
        for key, label in (
            (TaskState.IN_PROGRESS, "В работе"),
            (TaskState.DONE, "Готово"),
            (TaskState.NOT_STARTED, "Не начато"),
            ("focus", "Время фокуса"),
        ):
            row = QHBoxLayout()
            row.addWidget(text(label, "body-secondary"), 1)
            value = text("", "body-medium")
            row.addWidget(value)
            card.body.addLayout(row)
            self.kv[key] = value

        self.description_title = text("Описание", "body-medium")
        self.description = text("", "body-secondary")
        self.description.setWordWrap(True)
        card.body.addSpacing(4)
        card.body.addWidget(self.description_title)
        card.body.addWidget(self.description)
        card.body.addStretch(1)
        card.body.addWidget(Note("Время фокуса показано отдельно и не прибавляется к учтённому."))
        return card

    def _render_summary(self, summary: ProjectSummary) -> None:
        self.total_label.setText(format_duration(summary.tracked_seconds))
        self.total_caption.setText(summary_caption(summary))
        self.total_bar.setVisible(summary.progress is not None)
        self.total_bar.set_percent(summary.progress)
        for state, count in summary.task_counts.items():
            self.kv[state].setText(tasks_count(count))
        focus_seconds = self._focus.focus_seconds(summary.project_id)
        self.kv["focus"].setText(format_duration(focus_seconds) if focus_seconds else "—")
        self.description_title.setVisible(bool(summary.description))
        self.description.setText(summary.description or "")
        self.description.setVisible(bool(summary.description))
