"""Подписи раздела «Проекты» по макетам — чистые функции без Qt.

Статус проекта в списке объединяет статус и план (Проекты 01): «Активный»,
«На паузе», «Перерасход», «Без плана»; в архиве — «Завершён» или «В архиве».
"""

from dataclasses import dataclass
from datetime import datetime

from app.core.models import ProjectStatus, TaskState
from app.timetracking.formatting import format_duration, format_plan, plural, relative_day
from app.timetracking.projects import ProjectSummary, TaskSummary

PROJECT_STATUS_LABELS = {
    ProjectStatus.ACTIVE: "Активный",
    ProjectStatus.ON_HOLD: "На паузе",
    ProjectStatus.COMPLETED: "Завершён",
}

TASK_STATE_LABELS = {
    TaskState.NOT_STARTED: "Не начата",
    TaskState.IN_PROGRESS: "В работе",
    TaskState.DONE: "Готова",
}
TASK_STATE_TONES = {
    TaskState.NOT_STARTED: "neutral",
    TaskState.IN_PROGRESS: "brand",
    TaskState.DONE: "positive",
}


@dataclass(frozen=True)
class Badge:
    label: str
    tone: str  # neutral | positive | warning | brand


def project_badge(summary: ProjectSummary) -> Badge:
    if summary.archived_at is not None:
        if summary.status is ProjectStatus.COMPLETED:
            return Badge("Завершён", "neutral")
        return Badge("В архиве", "neutral")
    if summary.status is ProjectStatus.ON_HOLD:
        return Badge("На паузе", "neutral")
    if summary.is_over_plan:
        return Badge("Перерасход", "warning")
    if summary.planned_minutes is None:
        return Badge("Без плана", "neutral")
    return Badge("Активный", "positive")


def project_subtitle(summary: ProjectSummary) -> str:
    """Вторая строка в списке: клиент, иначе описание, иначе «Без клиента»."""
    if summary.client:
        return summary.client
    if summary.description:
        return summary.description.splitlines()[0]
    return "Без клиента"


def plan_caption(progress: int | None, planned_minutes: int | None) -> str:
    """«82% из 40 ч»; без плана — «—»."""
    if progress is None or not planned_minutes:
        return "—"
    return f"{progress}% из {format_plan(planned_minutes)}"


def tracked_or_dash(seconds: float) -> str:
    return format_duration(seconds) if seconds >= 60 else "—"


def task_plan_caption(task: TaskSummary) -> str:
    """Вторая строка «Факт / план»: «из 20 ч» или «без плана»."""
    return f"из {format_plan(task.planned_minutes)}" if task.planned_minutes else "без плана"


def projects_meta(active: int, archived: int) -> str:
    """«4 активных · 14 в архиве»."""
    return f"{plural(active, 'активный', 'активных', 'активных')} · {archived} в архиве"


def tasks_count(count: int) -> str:
    return plural(count, "задача", "задачи", "задач")


def summary_caption(summary: ProjectSummary) -> str:
    """Под итогом в «Сводке»: «учтено из 40 ч по плану · 82%»."""
    if summary.planned_minutes is None:
        return "учтено · план не задан"
    return f"учтено из {format_plan(summary.planned_minutes)} по плану · {summary.progress}%"


def last_entry_label(moment: datetime | None, now_local: datetime) -> str:
    return relative_day(moment, now_local)


def last_entry_with_time(moment: datetime | None, now_local: datetime) -> str:
    """«сегодня, 13:30» для диалога задачи."""
    if moment is None:
        return "—"
    local = moment.astimezone(now_local.tzinfo)
    return f"{relative_day(moment, now_local)}, {local:%H:%M}"
