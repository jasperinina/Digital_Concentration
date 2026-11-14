"""Раздел «Проекты»: список проектов и экран проекта в одном стеке."""

from collections.abc import Callable

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QStackedWidget, QWidget

from app.timetracking.errors import NotFoundError
from app.timetracking.module import TimeTracking
from app.timetracking.timer import TimerState
from app.timetracking.ui.controller import TimerController
from app.timetracking.ui.ports import FocusInfo, NoFocusInfo
from app.timetracking.ui.projects.actions import ProjectActions
from app.timetracking.ui.projects.detail_page import ProjectDetailPage
from app.timetracking.ui.projects.list_page import ProjectsListPage

# пока идет учет, итоги на экране пересчитываются раз в 30 с
LIVE_REFRESH_MS = 30_000


class ProjectsSection(QStackedWidget):
    def __init__(
        self,
        tt: TimeTracking,
        controller: TimerController,
        focus: FocusInfo | None = None,
        open_focus: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        focus = focus or NoFocusInfo()
        self.actions = ProjectActions(tt, focus, lambda: self.window(), open_focus)
        self.list_page = ProjectsListPage(tt, self.actions)
        self.detail_page = ProjectDetailPage(tt, controller, self.actions, focus)
        self.addWidget(self.list_page)
        self.addWidget(self.detail_page)

        self.list_page.open_project.connect(self.open_project)
        self.detail_page.back.connect(self.show_list)
        self.actions.changed.connect(self.refresh)
        self.actions.project_created.connect(self.open_project)
        self.actions.project_removed.connect(self._on_project_removed)

        self._controller = controller
        self._live = QTimer(self)
        self._live.setInterval(LIVE_REFRESH_MS)
        self._live.timeout.connect(self.refresh)
        controller.status_changed.connect(self._on_timer_changed)
        self.refresh()

    def reset(self) -> None:
        """Повторный выбор раздела в меню возвращает к списку."""
        self.show_list()

    def show_list(self) -> None:
        self.setCurrentWidget(self.list_page)
        self.list_page.refresh()

    def open_project(self, project_id: int) -> None:
        self.detail_page.show_project(project_id)
        self.setCurrentWidget(self.detail_page)

    def refresh(self) -> None:
        if self.currentWidget() is self.detail_page:
            try:
                self.detail_page.refresh()
            except NotFoundError:  # проект удалили — возвращаемся к списку
                self.show_list()
        else:
            self.list_page.refresh()

    def _on_project_removed(self, project_id: int) -> None:
        if self.detail_page.project_id == project_id:
            self.show_list()

    def _on_timer_changed(self, status) -> None:
        if status.state is TimerState.RUNNING:
            self._live.start()
        else:
            self._live.stop()
        self.refresh()
