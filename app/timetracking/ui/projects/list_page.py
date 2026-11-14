"""Список проектов (Проекты 01): активные или архив, поиск по проекту и клиенту,
учтенное за текущий месяц, прогресс к плану, последняя запись, меню «…»."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from app.core.ui.controls import Button, ProgressBar
from app.core.ui.forms import SearchField, SegmentedControl
from app.core.ui.menu import PopupMenu
from app.core.ui.table import Column, Table
from app.core.ui.theme import theme
from app.core.ui.widgets import IconButton, Page, StatusPill, text
from app.timetracking.formatting import MONTHS_PREPOSITIONAL
from app.timetracking.intervals import month_period
from app.timetracking.module import TimeTracking
from app.timetracking.projects import ProjectSummary
from app.timetracking.ui.projects.actions import ProjectActions
from app.timetracking.ui.projects.presenters import (
    last_entry_label,
    plan_caption,
    project_badge,
    project_subtitle,
    projects_meta,
    tracked_or_dash,
)

ACTIVE, ARCHIVE = "active", "archive"


class ProjectsListPage(Page):
    open_project = Signal(int)

    def __init__(self, tt: TimeTracking, actions: ProjectActions, parent=None) -> None:
        super().__init__("Проекты", " ", parent)
        self._tt = tt
        self._actions = actions
        self._summaries: list[ProjectSummary] = []

        self.new_button = Button("Новый проект", "primary", icon="plus")
        self.new_button.clicked.connect(actions.create_project)
        self.top_bar.addWidget(self.new_button, 0, Qt.AlignmentFlag.AlignTop)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(12)
        self.search = SearchField("Найти проект или клиента")
        self.search.setFixedWidth(280)
        self.search.textChanged.connect(lambda _text: self.refresh())
        self.scope = SegmentedControl([(ACTIVE, "Активные"), (ARCHIVE, "Архив")])
        self.scope.changed.connect(lambda _key: self.refresh())
        toolbar.addWidget(self.search)
        toolbar.addWidget(self.scope)
        toolbar.addStretch(1)
        self.body.addLayout(toolbar)

        self.table = Table(
            [
                Column("Проект"),
                Column("Статус", 110),
                Column("Учтено", 120),
                Column("План", 150),
                Column("Последняя запись", 110),
                Column("", 28),
            ],
            "Пока нет проектов",
            "Создайте первый проект — обязательно только название",
        )
        self.body.addWidget(self.table, 1)

    def summaries(self) -> list[ProjectSummary]:
        return self._summaries

    def refresh(self) -> None:
        now_local = self._actions.now_local()
        month = month_period(now_local)
        archived = self.scope.value() == ARCHIVE
        projects = self._tt.projects
        active_count = len(projects.summaries())
        archived_count = len(projects.summaries(archived=True))
        self.subtitle_label.setText(projects_meta(active_count, archived_count))
        self.scope.set_label(ACTIVE, f"Активные ({active_count})")
        self.scope.set_label(ARCHIVE, f"Архив ({archived_count})")
        month_name = MONTHS_PREPOSITIONAL[now_local.month - 1]
        self.table.set_column_title(2, f"Учтено в {month_name}")

        self._summaries = projects.summaries(
            archived=archived, period=month, search=self.search.text()
        )
        searching = bool(self.search.text().strip())
        self._set_empty_text(searching, archived)
        self.table.set_rows([self._row(s, now_local) for s in self._summaries])

    # --- строки ---

    def _row(self, summary: ProjectSummary, now_local) -> QWidget:
        badge = project_badge(summary)
        more = IconButton("more", "Действия с проектом")
        more.clicked.connect(lambda: self._menu(summary).show_below(more))
        cells = [
            self._name_cell(summary),
            StatusPill(badge.label, badge.tone),
            text(tracked_or_dash(summary.period_seconds), "cell"),
            self._plan_cell(summary),
            text(last_entry_label(summary.last_entry_at, now_local), "cell-secondary"),
            more,
        ]
        return self.table.row(cells, lambda: self.open_project.emit(summary.project_id))

    @staticmethod
    def _name_cell(summary: ProjectSummary) -> QWidget:
        cell = QWidget()
        layout = QHBoxLayout(cell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        dot = QFrame()
        dot.setFixedSize(10, 10)
        color = theme().color(f"project/{summary.color}")
        dot.setStyleSheet(f"background: {color}; border-radius: 5px;")
        layout.addWidget(dot)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(text(summary.name, "cell-medium"))
        texts.addWidget(text(project_subtitle(summary), "caption"))
        layout.addLayout(texts, 1)
        return cell

    @staticmethod
    def _plan_cell(summary: ProjectSummary) -> QWidget:
        if summary.progress is None:
            return text("—", "cell-muted")
        cell = QWidget()
        layout = QVBoxLayout(cell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        bar = ProgressBar(110)
        bar.set_percent(summary.progress)
        layout.addWidget(bar)
        layout.addWidget(
            text(
                plan_caption(summary.progress, summary.planned_minutes), "caption-regular-secondary"
            )
        )
        return cell

    def _menu(self, summary: ProjectSummary) -> PopupMenu:
        menu = PopupMenu(self)
        actions = self._actions
        if summary.archived_at is None:
            menu.add_item("Изменить", lambda: actions.edit_project(summary), "pencil", "Enter")
            menu.add_item("Завершить и сдать", lambda: actions.complete_project(summary), "check")
            menu.add_item("Архивировать", lambda: actions.archive_project(summary), "archive")
        else:
            menu.add_item(
                "Вернуть из архива", lambda: actions.unarchive_project(summary), "archive"
            )
        menu.add_item("Дублировать", lambda: actions.duplicate_project(summary), "copy")
        menu.addSeparator()
        menu.add_item(
            "Удалить проект…", lambda: actions.delete_project(summary), "trash", danger=True
        )
        self.last_menu = menu
        return menu

    # --- оформление ---

    def _set_empty_text(self, searching: bool, archived: bool) -> None:
        if searching:
            title, caption = "Ничего не найдено", "Проверьте название проекта или клиента"
        elif archived:
            title, caption = "Архив пуст", "Сюда попадают завершённые и архивированные проекты"
        else:
            title, caption = (
                "Пока нет проектов",
                "Создайте первый проект — обязательно только название",
            )
        self.table.set_empty_text(title, caption)
