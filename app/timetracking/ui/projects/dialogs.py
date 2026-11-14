"""Диалоги раздела «Проекты» (макеты Проекты 02, 03, 04, 06).

Диалог не знает о сервисах: он собирает черновик (ProjectDraft, TaskDraft) и
передает его в функцию save. Ошибку проверки из сервиса диалог показывает у поля,
к которому она относится (ValidationError.field), и остается открытым.
"""

from collections.abc import Callable, Sequence
from datetime import datetime

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.core.models import ProjectStatus, TaskState
from app.core.ui.controls import Button, Note
from app.core.ui.dialog import ModalDialog
from app.core.ui.forms import ComboField, SegmentedControl, TextField
from app.core.ui.icons import pixmap
from app.core.ui.theme import theme
from app.core.ui.widgets import text
from app.timetracking.errors import TimeTrackingError, ValidationError
from app.timetracking.formatting import (
    format_duration,
    format_plan_input,
    parse_duration,
    plural,
)
from app.timetracking.projects import DeletionImpact, ProjectDraft, TaskDraft, TaskSummary
from app.timetracking.ui.projects.presenters import (
    PROJECT_STATUS_LABELS,
    TASK_STATE_LABELS,
    last_entry_with_time,
)


def _labeled(label: str, widget: QWidget) -> QVBoxLayout:
    box = QVBoxLayout()
    box.setSpacing(8)
    box.addWidget(text(label, "label"))
    box.addWidget(widget)
    return box


def _entries_phrase(impact: DeletionImpact) -> str:
    """«6 записей (2 ч)»."""
    return (
        f"{plural(impact.entry_count, 'запись', 'записи', 'записей')} "
        f"({format_duration(impact.tracked_seconds)})"
    )


class _FormDialog(ModalDialog):
    """Диалог с полями: общая обработка ошибок проверки."""

    fields: dict[str, TextField | ComboField]

    def show_error(self, error: TimeTrackingError) -> None:
        field = getattr(error, "field", None)
        target = self.fields.get(field or "") or self.fields.get("name")
        if target is not None:
            target.set_error(str(error))

    def _plan_minutes(self, field: TextField) -> int | None:
        try:
            return parse_duration(field.value())
        except ValueError as exc:
            raise ValidationError(str(exc), field="plan") from exc


class ProjectDialog(_FormDialog):
    """Новый проект и правка проекта — один диалог (Проекты 04)."""

    def __init__(
        self,
        parent: QWidget | None,
        save: Callable[[ProjectDraft], object],
        clients: Sequence[str] = (),
        initial: ProjectDraft | None = None,
    ) -> None:
        editing = initial is not None
        super().__init__(
            parent,
            "Изменить проект" if editing else "Новый проект",
            "Обязательно только название",
            icon="folder",
        )
        self._save = save
        self._color = initial.color if initial else None
        initial = initial or ProjectDraft(name="")

        self.name = TextField("Название", "Например, Редизайн сайта", value=initial.name)
        self.client = ComboField("Клиент", clients, "Без клиента")
        self.client.set_value(initial.client or "")
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self.name, 1)
        row.addWidget(self.client, 1)
        self.body.addLayout(row)

        self.description = TextField(
            "Описание", "Что входит в работу, условия оплаты", value=initial.description or ""
        )
        self.body.addWidget(self.description)

        self.status = SegmentedControl(
            [(s.value, PROJECT_STATUS_LABELS[s]) for s in ProjectStatus], initial.status.value
        )
        self.plan = TextField(
            "План", "Например, 40 ч", "Можно оставить пустым",
            format_plan_input(initial.planned_minutes),
        )  # fmt: skip
        row = QHBoxLayout()
        row.setSpacing(12)
        status_box = _labeled("Статус", self.status)
        status_box.addStretch(1)
        row.addLayout(status_box)
        row.addWidget(self.plan, 1)
        self.body.addLayout(row)

        self.body.addWidget(
            Note(
                "Завершённый проект уходит в архив: записи и отчёты сохраняются, "
                "он участвует в поиске похожих проектов для оценки."
            )
        )
        self.fields = {"name": self.name, "plan": self.plan, "client": self.client}

        cancel = Button("Отмена", "ghost")
        cancel.clicked.connect(self.reject)
        self.footer_start.addWidget(cancel)
        self.submit_button = Button("Сохранить" if editing else "Создать проект", "primary")
        self.submit_button.clicked.connect(self.submit)
        self.footer_end.addWidget(self.submit_button)
        self.name.line.setFocus()

    def draft(self) -> ProjectDraft:
        return ProjectDraft(
            name=self.name.value(),
            client=self.client.value(),
            description=self.description.value(),
            status=ProjectStatus(self.status.value()),
            planned_minutes=self._plan_minutes(self.plan),
            color=self._color,
        )

    def submit(self) -> None:
        try:
            self.result_value = self._save(self.draft())
        except TimeTrackingError as error:
            self.show_error(error)
            return
        self.accept()


class TaskDialog(_FormDialog):
    """Новая задача и правка задачи (Проекты 06): название, состояние, план,
    привязка фокуса, учтенное время и удаление."""

    def __init__(
        self,
        parent: QWidget | None,
        project_name: str,
        save: Callable[[TaskDraft], object],
        summary: TaskSummary | None = None,
        focus_profile: tuple[str, bool] | None = None,
        now_local: datetime | None = None,
        on_delete: Callable[[], None] | None = None,
        on_open_focus: Callable[[], None] | None = None,
    ) -> None:
        editing = summary is not None
        super().__init__(
            parent,
            summary.name if editing else "Новая задача",
            f"Задача проекта «{project_name}»",
            icon="pencil" if editing else "plus",
        )
        self._save = save
        self.name = TextField(
            "Название", "Например, Макет главной", value=summary.name if editing else ""
        )
        self.body.addWidget(self.name)

        self.state = SegmentedControl(
            [(s.value, TASK_STATE_LABELS[s]) for s in TaskState],
            (summary.state if editing else TaskState.NOT_STARTED).value,
        )
        self.plan = TextField(
            "План", "Например, 12 ч", "Можно оставить пустым",
            format_plan_input(summary.planned_minutes if editing else None),
        )  # fmt: skip
        row = QHBoxLayout()
        row.setSpacing(12)
        state_box = _labeled("Состояние", self.state)
        state_box.addStretch(1)
        row.addLayout(state_box)
        row.addWidget(self.plan, 1)
        self.body.addLayout(row)

        if focus_profile is not None:
            self.body.addWidget(self._focus_block(*focus_profile, on_open_focus))
        if editing and now_local is not None:
            self.body.addLayout(self._stats(summary, now_local))
        self.fields = {"name": self.name, "plan": self.plan}

        if editing and on_delete is not None:
            delete = Button("Удалить задачу", "ghost", icon="trash")
            delete.clicked.connect(lambda: (self.reject(), on_delete()))
            self.footer_start.addWidget(delete)
        cancel = Button("Отмена", "secondary" if editing else "ghost")
        cancel.clicked.connect(self.reject)
        (self.footer_end if editing else self.footer_start).addWidget(cancel)
        self.submit_button = Button("Сохранить" if editing else "Добавить задачу", "primary")
        self.submit_button.clicked.connect(self.submit)
        self.footer_end.addWidget(self.submit_button)
        self.name.line.setFocus()

    def _focus_block(
        self, profile: str, whole_project: bool, on_open: Callable[[], None] | None
    ) -> QWidget:
        """Привязка фокуса показывается, но меняется в профиле (решение по макету 06)."""
        block = QFrame()
        block.setProperty("note", "info")
        layout = QHBoxLayout(block)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)
        icon = QLabel()
        icon.setPixmap(pixmap("target", theme().color("icon/brand"), 16))
        layout.addWidget(icon)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(text(f"Фокус: профиль «{profile}»", "body-medium"))
        scope = "ко всему проекту" if whole_project else "к этой задаче"
        hint = text(f"Привязан {scope} — предложим включить при старте задачи", "caption")
        hint.setWordWrap(True)
        texts.addWidget(hint)
        layout.addLayout(texts, 1)
        if on_open is not None:
            button = Button("Открыть профиль", "ghost")
            button.clicked.connect(lambda: (self.reject(), on_open()))
            layout.addWidget(button)
        return block

    @staticmethod
    def _stats(summary: TaskSummary, now_local: datetime) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(24)
        for caption, value in (
            ("Учтено", format_duration(summary.tracked_seconds)),
            ("Записей", str(summary.entry_count)),
            ("Последняя", last_entry_with_time(summary.last_entry_at, now_local)),
        ):
            box = QVBoxLayout()
            box.setSpacing(2)
            box.addWidget(text(caption, "caption"))
            box.addWidget(text(value, "body-medium"))
            row.addLayout(box)
        row.addStretch(1)
        return row

    def draft(self) -> TaskDraft:
        return TaskDraft(
            name=self.name.value(),
            planned_minutes=self._plan_minutes(self.plan),
            state=TaskState(self.state.value()),
        )

    def submit(self) -> None:
        try:
            self.result_value = self._save(self.draft())
        except TimeTrackingError as error:
            self.show_error(error)
            return
        self.accept()


class ArchiveProjectDialog(ModalDialog):
    """Архивировать проект (Проекты 02)."""

    def __init__(self, parent: QWidget | None, name: str, tracked_seconds: float) -> None:
        super().__init__(
            parent, f"Архивировать «{name}»?", "Проект исчезнет из трея и быстрого старта",
            icon="archive", width=640,
        )  # fmt: skip
        tracked = f"Записи ({format_duration(tracked_seconds)})" if tracked_seconds else "Записи"
        message = text(
            f"{tracked}, отчёты и история сохранятся. Проект появится в архиве и в подборе "
            "аналогов для оценки. Вернуть можно в любой момент.",
            "body-secondary",
        )
        message.setWordWrap(True)
        self.body.addWidget(message)
        cancel = Button("Отмена", "ghost")
        cancel.clicked.connect(self.reject)
        self.footer_start.addWidget(cancel)
        confirm = Button("Архивировать", "primary", icon="archive")
        confirm.clicked.connect(self.accept)
        self.footer_end.addWidget(confirm)


class DeleteDialog(ModalDialog):
    """Удаление с подтверждением вводом названия (Проекты 03; задача с записями —
    так же, по аннотации 06). Рядом — более мягкая альтернатива («Архивировать»).
    Результат: accept — удалить, ARCHIVE — выбрана альтернатива."""

    ARCHIVE = 2

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        consequences: str,
        confirm_name: str,
        confirm_label: str,
        alternative_note: str | None = None,
        alternative_label: str | None = None,
    ) -> None:
        super().__init__(parent, title, "Это нельзя отменить", icon="trash", tone="danger")
        self._confirm_name = confirm_name
        message = text(consequences, "body-secondary")
        message.setWordWrap(True)
        self.body.addWidget(message)
        self.confirm = TextField(confirm_label)
        self.confirm.line.textChanged.connect(self._sync)
        self.body.addWidget(self.confirm)
        if alternative_note:
            self.body.addWidget(Note(alternative_note, "warning"))

        cancel = Button("Отмена", "ghost")
        cancel.clicked.connect(self.reject)
        self.footer_start.addWidget(cancel)
        if alternative_label:
            alternative = Button(alternative_label, "secondary", icon="archive")
            alternative.clicked.connect(lambda: self.done(self.ARCHIVE))
            self.footer_end.addWidget(alternative)
        self.delete_button = Button("Удалить навсегда", "danger", icon="trash")
        self.delete_button.clicked.connect(self.submit)
        self.footer_end.addWidget(self.delete_button)
        self._sync()
        self.confirm.line.setFocus()

    def _sync(self) -> None:
        self.delete_button.setEnabled(self.confirm.value().strip() == self._confirm_name)

    def submit(self) -> None:
        if self.delete_button.isEnabled():
            self.accept()

    @classmethod
    def for_project(cls, parent, name: str, impact: DeletionImpact) -> "DeleteDialog":
        entries = f"Удалятся {_entries_phrase(impact)}, " if impact.entry_count else "Удалятся "
        return cls(
            parent,
            f"Удалить проект «{name}»?",
            f"{entries}задачи и план проекта. Отчёты, которые вы уже отправили, "
            "останутся у заказчика.",
            name,
            "Введите название проекта для подтверждения",
            "Нужно просто убрать проект из списка? Архивируйте его — история сохранится.",
            "Архивировать",
        )

    @classmethod
    def for_task(cls, parent, name: str, impact: DeletionImpact) -> "DeleteDialog":
        return cls(
            parent,
            f"Удалить задачу «{name}»?",
            f"Вместе с задачей удалятся {_entries_phrase(impact)}. Итоги проекта "
            "и отчёты пересчитаются.",
            name,
            "Введите название задачи для подтверждения",
            "Задача закончена? Отметьте её «Готова» — время останется в истории.",
        )
