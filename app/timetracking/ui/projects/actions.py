"""Действия над проектами и задачами, общие для списка и экрана проекта:
открыть диалог, вызвать сервис, сообщить об изменении (changed).

Диалоги открываются через фабрику open_dialog: в приложении это exec(), в тестах —
подмена, которая сразу возвращает нужный результат.
"""

from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QDialog, QWidget

from app.core.ui.dialog import MessageDialog
from app.timetracking.errors import HasTimeEntriesError, TimeTrackingError
from app.timetracking.module import TimeTracking
from app.timetracking.projects import ProjectDraft, ProjectSummary, TaskSummary
from app.timetracking.ui.ports import FocusInfo
from app.timetracking.ui.projects.dialogs import (
    ArchiveProjectDialog,
    DeleteDialog,
    ProjectDialog,
    TaskDialog,
)


def exec_dialog(dialog: QDialog) -> int:
    return dialog.exec()


class ProjectActions(QObject):
    changed = Signal()
    project_created = Signal(int)
    project_removed = Signal(int)  # удален или ушел в архив — экран проекта закрывается

    def __init__(
        self,
        tt: TimeTracking,
        focus: FocusInfo,
        parent_widget: Callable[[], QWidget],
        open_focus: Callable[[], None] | None = None,
        open_dialog: Callable[[QDialog], int] = exec_dialog,
    ) -> None:
        super().__init__()
        self._tt = tt
        self._focus = focus
        self._parent = parent_widget
        self._open_focus = open_focus
        self.open_dialog = open_dialog

    def now_local(self) -> datetime:
        return self._tt.clock.now().astimezone()

    # --- проекты ---

    def create_project(self) -> None:
        dialog = ProjectDialog(
            self._parent(), self._tt.projects.create, self._tt.projects.clients()
        )
        if self.open_dialog(dialog) == QDialog.DialogCode.Accepted:
            self.changed.emit()
            self.project_created.emit(dialog.result_value.id)

    def edit_project(self, summary: ProjectSummary) -> None:
        initial = ProjectDraft(
            name=summary.name,
            client=summary.client,
            description=summary.description,
            status=summary.status,
            planned_minutes=summary.planned_minutes,
            color=summary.color,
        )
        dialog = ProjectDialog(
            self._parent(),
            lambda draft: self._tt.projects.update(summary.project_id, draft),
            self._tt.projects.clients(),
            initial,
        )
        if self.open_dialog(dialog) == QDialog.DialogCode.Accepted:
            self.changed.emit()
            if dialog.result_value.archived_at is not None and summary.archived_at is None:
                self.project_removed.emit(summary.project_id)

    def complete_project(self, summary: ProjectSummary) -> None:
        if self._run(lambda: self._tt.projects.complete(summary.project_id)):
            self.project_removed.emit(summary.project_id)

    def archive_project(self, summary: ProjectSummary) -> None:
        dialog = ArchiveProjectDialog(self._parent(), summary.name, summary.tracked_seconds)
        if self.open_dialog(dialog) == QDialog.DialogCode.Accepted:
            if self._run(lambda: self._tt.projects.archive(summary.project_id)):
                self.project_removed.emit(summary.project_id)

    def unarchive_project(self, summary: ProjectSummary) -> None:
        self._run(lambda: self._tt.projects.unarchive(summary.project_id))

    def duplicate_project(self, summary: ProjectSummary) -> None:
        self._run(lambda: self._tt.projects.duplicate(summary.project_id))

    def delete_project(self, summary: ProjectSummary) -> None:
        impact = self._tt.projects.deletion_impact(summary.project_id)
        dialog = DeleteDialog.for_project(self._parent(), summary.name, impact)
        result = self.open_dialog(dialog)
        if result == QDialog.DialogCode.Accepted:
            action = lambda: self._tt.projects.delete(summary.project_id, summary.name)  # noqa: E731
        elif result == DeleteDialog.ARCHIVE:
            action = lambda: self._tt.projects.archive(summary.project_id)  # noqa: E731
        else:
            return
        if self._run(action):
            self.project_removed.emit(summary.project_id)

    # --- задачи ---

    def create_task(self, project: ProjectSummary) -> None:
        dialog = TaskDialog(
            self._parent(),
            project.name,
            lambda draft: self._tt.tasks.create(project.project_id, draft),
            focus_profile=self._focus_profile(project.project_id, None),
            on_open_focus=self._open_focus,
        )
        if self.open_dialog(dialog) == QDialog.DialogCode.Accepted:
            self.changed.emit()

    def edit_task(self, project: ProjectSummary, task: TaskSummary) -> None:
        dialog = TaskDialog(
            self._parent(),
            project.name,
            lambda draft: self._tt.tasks.update(task.task_id, draft),
            summary=task,
            focus_profile=self._focus_profile(project.project_id, task.task_id),
            now_local=self.now_local(),
            on_delete=lambda: self.delete_task(task),
            on_open_focus=self._open_focus,
        )
        if self.open_dialog(dialog) == QDialog.DialogCode.Accepted:
            self.changed.emit()

    def delete_task(self, task: TaskSummary) -> None:
        try:
            self._tt.tasks.delete(task.task_id)
        except HasTimeEntriesError:
            impact = self._tt.tasks.deletion_impact(task.task_id)
            dialog = DeleteDialog.for_task(self._parent(), task.name, impact)
            if self.open_dialog(dialog) != QDialog.DialogCode.Accepted:
                return
            self._run(lambda: self._tt.tasks.delete(task.task_id, with_entries=True))
            return
        except TimeTrackingError as error:
            self._show_error(error)
            return
        self.changed.emit()

    # --- внутреннее ---

    def _focus_profile(self, project_id: int, task_id: int | None) -> tuple[str, bool] | None:
        """Профиль задачи важнее профиля всего проекта."""
        names = self._focus.profile_names(project_id)
        if task_id is not None and task_id in names:
            return names[task_id], False
        if None in names:
            return names[None], True
        return None

    def _run(self, action: Callable[[], object]) -> bool:
        try:
            action()
        except TimeTrackingError as error:
            self._show_error(error)
            return False
        self.changed.emit()
        return True

    def _show_error(self, error: TimeTrackingError) -> None:
        self.open_dialog(MessageDialog(self._parent(), "Не получилось", str(error)))
