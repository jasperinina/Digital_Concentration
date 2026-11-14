"""Раздел «Проекты»: диалоги открываются через подменную фабрику, которая сразу
заполняет поля и нажимает кнопки, — так проверяется весь путь без модальных окон."""

import pytest
from PySide6.QtWidgets import QDialog, QLabel

from app.core.models import ProjectStatus, TaskState
from app.core.ui.dialog import MessageDialog
from app.core.ui.widgets import IconButton
from app.timetracking.entries import EntryDraft
from app.timetracking.module import TimeTracking
from app.timetracking.projects import ProjectDraft, TaskDraft
from app.timetracking.timer import TimerState
from app.timetracking.ui.controller import TimerController
from app.timetracking.ui.projects.dialogs import (
    ArchiveProjectDialog,
    DeleteDialog,
    ProjectDialog,
    TaskDialog,
)
from app.timetracking.ui.projects.section import ProjectsSection
from tests.timetracking.conftest import at


class FakeFocus:
    def __init__(self, profiles=None, seconds=0.0):
        self._profiles = profiles or {}
        self._seconds = seconds

    def profile_names(self, project_id):
        return self._profiles

    def focus_seconds(self, project_id):
        return self._seconds


class DialogScript:
    """Подмена exec(): для каждого типа диалога — функция, которая с ним что-то делает
    и возвращает код результата. Открытые диалоги запоминаются."""

    def __init__(self):
        self.handlers = {}
        self.opened = []

    def on(self, dialog_type, handler):
        self.handlers[dialog_type] = handler

    def __call__(self, dialog):
        self.opened.append(dialog)
        handler = self.handlers.get(type(dialog))
        return handler(dialog) if handler else QDialog.DialogCode.Rejected


@pytest.fixture
def tt(session_factory, clock):
    return TimeTracking(session_factory, clock)


@pytest.fixture
def section(qtbot, tt, clock):
    controller = TimerController(tt.timer, clock)
    widget = ProjectsSection(tt, controller, FakeFocus({None: "Глубокая работа"}, seconds=3600))
    widget.script = DialogScript()
    widget.actions.open_dialog = widget.script
    widget.controller = controller
    qtbot.addWidget(widget)
    widget.resize(1040, 760)
    return widget


def submit_with(**values):
    def handler(dialog):
        for name, value in values.items():
            getattr(dialog, name).set_value(value)
        dialog.submit()
        return dialog.result()

    return handler


def row_texts(table):
    return [
        [label.text() for label in row.findChildren(QLabel) if label.text()] for row in table.rows()
    ]


def test_empty_list_shows_hint(section):
    assert section.list_page.table.is_empty()
    assert section.list_page.subtitle_label.text() == "0 активных · 0 в архиве"


def test_create_project_opens_it(section, tt):
    section.script.on(ProjectDialog, submit_with(name="Брендбук", plan="1,5 ч", client="Своё"))
    section.list_page.new_button.click()

    [summary] = tt.projects.summaries()
    assert (summary.name, summary.planned_minutes, summary.client) == ("Брендбук", 90, "Своё")
    assert section.currentWidget() is section.detail_page
    assert section.detail_page.title_label.text() == "Брендбук"


def test_project_dialog_shows_errors_at_fields(qtbot, tt):
    dialog = ProjectDialog(None, tt.projects.create)
    qtbot.addWidget(dialog)
    dialog.submit()
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert dialog.name.help.text() == "Укажите название"

    dialog.name.set_value("Брендбук")
    dialog.plan.set_value("много")
    dialog.submit()
    assert dialog.plan.help.text().startswith("Например")
    assert tt.projects.summaries() == []


def test_list_rows_like_mockup(section, tt, clock):
    project = tt.projects.create(ProjectDraft("Брендбук", planned_minutes=90))
    task = tt.tasks.create(project.id, TaskDraft("Логотип"))
    tt.entries.add(EntryDraft(task.id, at(6), at(8)))
    section.list_page.refresh()

    [row] = row_texts(section.list_page.table)
    assert row[:4] == ["Брендбук", "Без клиента", "Перерасход", "2 ч"]
    assert "133% из 1,5 ч" in row
    assert section.list_page.table._header_labels[2].text() == "Учтено в ноябре"


def test_search_and_archive_scope(section, tt):
    tt.projects.create(ProjectDraft("Лендинг", client="Кофейня"))
    old = tt.projects.create(ProjectDraft("Пекарня"))
    tt.projects.archive(old.id)
    page = section.list_page
    page.refresh()
    assert page.scope.buttons["archive"].text() == "Архив (1)"

    page.search.setText("коф")
    assert [s.name for s in page.summaries()] == ["Лендинг"]
    page.search.setText("нет такого")
    assert page.table.is_empty()

    page.search.clear()
    page.scope.buttons["archive"].click()
    assert [s.name for s in page.summaries()] == ["Пекарня"]


def test_menu_archive_and_unarchive(section, tt):
    project = tt.projects.create(ProjectDraft("Брендбук"))
    section.list_page.refresh()
    section.script.on(ArchiveProjectDialog, lambda d: QDialog.DialogCode.Accepted)

    section.list_page._menu(section.list_page.summaries()[0]).trigger("Архивировать")
    assert tt.projects.summaries() == []

    section.list_page.scope.buttons["archive"].click()
    section.list_page._menu(section.list_page.summaries()[0]).trigger("Вернуть из архива")
    assert [s.project_id for s in tt.projects.summaries()] == [project.id]


def test_menu_duplicate_and_complete(section, tt):
    project = tt.projects.create(ProjectDraft("Брендбук"))
    tt.tasks.create(project.id, TaskDraft("Логотип", 60))
    section.list_page.refresh()
    menu = section.list_page._menu(section.list_page.summaries()[0])
    menu.trigger("Дублировать")
    names = [s.name for s in tt.projects.summaries()]
    assert names == ["Брендбук", "Брендбук (копия)"]
    copy = tt.projects.summaries()[1]
    assert [(t.name, t.planned_minutes) for t in copy.tasks] == [("Логотип", 60)]

    section.list_page._menu(tt.projects.summaries()[0]).trigger("Завершить и сдать")
    [archived] = tt.projects.summaries(archived=True)
    assert archived.status is ProjectStatus.COMPLETED


def test_delete_project_requires_name(section, tt, qtbot):
    tt.projects.create(ProjectDraft("Брендбук"))
    section.list_page.refresh()

    def type_wrong_then_right(dialog):
        dialog.confirm.set_value("Бренд")
        assert not dialog.delete_button.isEnabled()
        dialog.confirm.set_value("Брендбук")
        dialog.submit()
        return dialog.result()

    section.script.on(DeleteDialog, type_wrong_then_right)
    section.list_page._menu(section.list_page.summaries()[0]).trigger("Удалить проект…")
    assert tt.projects.summaries() == []


def test_delete_dialog_can_archive_instead(section, tt):
    tt.projects.create(ProjectDraft("Брендбук"))
    section.list_page.refresh()
    section.script.on(DeleteDialog, lambda d: DeleteDialog.ARCHIVE)
    section.list_page._menu(section.list_page.summaries()[0]).trigger("Удалить проект…")
    assert [s.name for s in tt.projects.summaries(archived=True)] == ["Брендбук"]


def test_running_timer_blocks_archive_with_message(section, tt):
    project = tt.projects.create(ProjectDraft("Брендбук"))
    task = tt.tasks.create(project.id, TaskDraft("Логотип"))
    section.controller.start(task.id)
    section.script.on(ArchiveProjectDialog, lambda d: QDialog.DialogCode.Accepted)
    section.list_page.refresh()

    section.list_page._menu(section.list_page.summaries()[0]).trigger("Архивировать")
    message = section.script.opened[-1]
    assert isinstance(message, MessageDialog)
    assert message.body.itemAt(1).widget().text() == "Сначала остановите таймер"


def test_detail_page_tasks_and_summary(section, tt):
    project = tt.projects.create(
        ProjectDraft("Редизайн сайта", "Студия «Север»", "Новый сайт", planned_minutes=40 * 60)
    )
    task = tt.tasks.create(project.id, TaskDraft("Первый экран", 6 * 60))
    tt.tasks.create(project.id, TaskDraft("Созвоны с клиентом"))
    tt.entries.add(EntryDraft(task.id, at(1), at(7, 40)))
    tt.tasks.set_state(task.id, TaskState.DONE)
    section.open_project(project.id)

    page = section.detail_page
    first, second = row_texts(page.tasks)
    assert first == ["Первый экран", "Готова", "6 ч 40 мин", "из 6 ч", "111%",
                     "Глубокая работа · весь проект"]  # fmt: skip
    assert second[:4] == ["Созвоны с клиентом", "Не начата", "—", "без плана"]
    assert page.total_label.text() == "6 ч 40 мин"
    assert page.total_caption.text() == "учтено из 40 ч по плану · 17%"
    assert page.kv[TaskState.DONE].text() == "1 задача"
    assert page.kv["focus"].text() == "1 ч"
    assert page.description.text() == "Новый сайт"


def test_start_timer_from_task_row(section, tt):
    project = tt.projects.create(ProjectDraft("Редизайн сайта"))
    tt.tasks.create(project.id, TaskDraft("Макет главной"))
    section.open_project(project.id)

    [row] = section.detail_page.tasks.rows()
    [button] = row.findChildren(IconButton)
    assert button.icon_name() == "play"
    button.click()
    assert section.controller.status.state is TimerState.RUNNING
    [row] = section.detail_page.tasks.rows()
    [button] = row.findChildren(IconButton)
    assert button.icon_name() == "pause"


def test_edit_task_and_delete_with_entries(section, tt):
    project = tt.projects.create(ProjectDraft("Редизайн сайта"))
    task = tt.tasks.create(project.id, TaskDraft("Макет"))
    tt.entries.add(EntryDraft(task.id, at(7), at(8)))
    section.open_project(project.id)

    section.script.on(TaskDialog, submit_with(name="Макет главной", plan="20"))
    section.detail_page.tasks.rows()[0].activated.emit()
    [summary] = tt.projects.summary(project.id).tasks
    assert (summary.name, summary.planned_minutes) == ("Макет главной", 20 * 60)

    section.script.on(DeleteDialog, lambda d: QDialog.DialogCode.Accepted)
    section.actions.delete_task(summary)
    assert tt.projects.summary(project.id).tasks == []


def test_back_and_reset_return_to_list(section, tt):
    project = tt.projects.create(ProjectDraft("Брендбук"))
    section.open_project(project.id)
    section.reset()
    assert section.currentWidget() is section.list_page
