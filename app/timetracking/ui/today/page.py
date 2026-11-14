"""Раздел «Сегодня» (П2 · 09, первый этап).

Есть: итоги дня (учтено, восстановлено, пропуски), шкала дня, суммы по проектам
и список «Требуют решения» с пропусками между записями.

«Добавить запись» и «Восстановить» у пропуска открывают диалоги раздела «История»
(общие действия HistoryActions), «Подтвердить день» — в «Истории».

Второй этап (нужен сбор активности): спорные интервалы бездействия и «Разобрать».
"""

from datetime import datetime, tzinfo

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

from app.core.ui.controls import Button, Card, Note, ProgressBar
from app.core.ui.icons import pixmap
from app.core.ui.theme import theme
from app.core.ui.widgets import Page, StatusPill, text
from app.timetracking.day import DaySummary, Segment
from app.timetracking.formatting import day_title as format_day_title
from app.timetracking.formatting import format_duration
from app.timetracking.module import TimeTracking
from app.timetracking.timer import TimerState
from app.timetracking.ui.controller import TimerController
from app.timetracking.ui.today.timeline import DayTimeline, legend

LIVE_REFRESH_MS = 30_000


def day_title(moment: datetime) -> str:
    """«Вторник, 10 ноября»."""
    return format_day_title(moment.date())


def tracked_caption(summary: DaySummary, tz: tzinfo | None) -> str:
    if summary.first_start is None:
        return "записей пока нет"
    first = summary.first_start.astimezone(tz)
    last = summary.last_end.astimezone(tz)
    return f"с {first:%H:%M} до {last:%H:%M}"


def gap_title(gap: Segment, tz: tzinfo | None) -> str:
    start, end = gap.started_at.astimezone(tz), gap.ended_at.astimezone(tz)
    return f"{start:%H:%M}–{end:%H:%M} · пропуск {format_duration(gap.seconds)}"


class Kpi(QFrame):
    """Плитка итога: подпись, число, пояснение."""

    def __init__(self, caption: str, role: str) -> None:
        super().__init__()
        self.setObjectName("Kpi")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(4)
        layout.addWidget(text(caption, "caption-regular-secondary"))
        self.value = text("", role)
        self.caption = text("", "caption")
        layout.addWidget(self.value)
        layout.addWidget(self.caption)

    def set(self, value: str, caption: str) -> None:
        self.value.setText(value)
        self.caption.setText(caption)


class TodayPage(Page):
    def __init__(
        self, tt: TimeTracking, controller: TimerController, tz=None, actions=None, parent=None
    ):
        super().__init__("Сегодня", " ", parent)
        self._tt = tt
        self._controller = controller
        self._tz = tz or tt.tz
        self._actions = actions  # HistoryActions: добавить запись, восстановить пропуск
        self.summary: DaySummary | None = None

        if actions is not None:
            self.add_button = Button("Добавить запись", "secondary", icon="plus")
            self.add_button.clicked.connect(lambda: actions.add_entry(self._today()))
            self.top_bar.addWidget(self.add_button, 0, Qt.AlignmentFlag.AlignTop)
            actions.changed.connect(self.refresh)

        kpis = QHBoxLayout()
        kpis.setSpacing(12)
        self.kpi_tracked = Kpi("Учтено", "numeric-large")
        self.kpi_estimate = Kpi("Восстановлено", "numeric-brand")
        self.kpi_disputed = Kpi("Спорное", "numeric-warning")
        self.kpi_gaps = Kpi("Пропуски", "numeric-muted")
        for kpi in (self.kpi_tracked, self.kpi_estimate, self.kpi_disputed, self.kpi_gaps):
            kpis.addWidget(kpi, 1)
        self.body.addLayout(kpis)

        self.body.addWidget(self._timeline_card())

        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        bottom.addWidget(self._projects_card(), 1)
        bottom.addWidget(self._decisions_card(), 1)
        self.body.addLayout(bottom, 1)

        self._live = QTimer(self)
        self._live.setInterval(LIVE_REFRESH_MS)
        self._live.timeout.connect(self.refresh)
        controller.status_changed.connect(self._on_timer_changed)
        self._on_timer_changed(controller.status)

    # --- построение ---

    def _timeline_card(self) -> Card:
        card = Card()
        head = QHBoxLayout()
        head.addWidget(text("Шкала дня", "heading"), 1)
        for label, token, dashed in (
            ("Измерено", "project/indigo", False),
            ("Восстановлено", "bg/brand-muted", True),
            ("Пропуск", None, True),
        ):
            head.addWidget(legend(label, token, dashed))
        card.body.addLayout(head)
        self.timeline = DayTimeline()
        card.body.addWidget(self.timeline)
        return card

    def _projects_card(self) -> Card:
        card = Card()
        head = QHBoxLayout()
        head.addWidget(text("По проектам", "heading"), 1)
        self.projects_total = text("", "body-medium")
        head.addWidget(self.projects_total)
        card.body.addLayout(head)
        self.projects_box = QVBoxLayout()
        self.projects_box.setSpacing(12)
        card.body.addLayout(self.projects_box)
        self.projects_empty = text("Сегодня учёта ещё не было", "body-secondary")
        card.body.addWidget(self.projects_empty)
        card.body.addStretch(1)
        return card

    def _decisions_card(self) -> Card:
        card = Card()
        head = QHBoxLayout()
        head.addWidget(text("Требуют решения", "heading"))
        self.decisions_count = StatusPill("0", "warning")
        head.addWidget(self.decisions_count)
        head.addStretch(1)
        card.body.addLayout(head)
        self.decisions_box = QVBoxLayout()
        self.decisions_box.setSpacing(8)
        card.body.addLayout(self.decisions_box)
        self.decisions_empty = text("Пропусков между записями нет", "body-secondary")
        card.body.addWidget(self.decisions_empty)
        card.body.addStretch(1)
        card.body.addWidget(
            Note(
                "Спорные интервалы бездействия появятся здесь, когда будет включён сбор активности."
            )
        )
        return card

    # --- данные ---

    def _on_timer_changed(self, status) -> None:
        if status.state is TimerState.RUNNING:
            self._live.start()
        else:
            self._live.stop()
        self.refresh()

    def _today(self):
        return self._controller.now().astimezone(self._tz()).date()

    def refresh(self) -> None:
        now_local = self._controller.now().astimezone(self._tz())
        tz = now_local.tzinfo
        summary = self._tt.days.summary(now_local.date(), tz)
        self.summary = summary
        self.subtitle_label.setText(day_title(now_local))

        self.kpi_tracked.set(format_duration(summary.tracked_seconds), tracked_caption(summary, tz))
        estimate = summary.estimate_seconds
        self.kpi_estimate.set(
            format_duration(estimate) if estimate else "—",
            "помечено как оценка" if estimate else "оценок нет",
        )
        self.kpi_disputed.set("—", "нужен сбор активности")
        gaps = summary.gap_seconds
        self.kpi_gaps.set(format_duration(gaps) if gaps else "—", "нет записи" if gaps else "нет")

        self.timeline.set_day(summary.period.start, summary.segments + summary.gaps, tz)
        self._render_projects(summary)
        self._render_decisions(summary, tz)

    def _render_projects(self, summary: DaySummary) -> None:
        _clear(self.projects_box)
        self.projects_total.setText(format_duration(summary.tracked_seconds))
        top = max((p.seconds for p in summary.projects), default=0)
        for project in summary.projects:
            row = QVBoxLayout()
            row.setSpacing(6)
            line = QHBoxLayout()
            line.setSpacing(8)
            dot = QFrame()
            dot.setFixedSize(8, 8)
            dot.setStyleSheet(
                f"background: {theme().color(f'project/{project.color}')}; border-radius: 4px;"
            )
            line.addWidget(dot)
            line.addWidget(text(project.name, "body-medium"))
            tasks = text(", ".join(project.task_names), "caption")
            tasks.setMinimumWidth(0)
            line.addWidget(tasks, 1)
            line.addWidget(text(format_duration(project.seconds), "body-medium"))
            row.addLayout(line)
            bar = ProgressBar()
            bar.set_color(f"project/{project.color}")
            bar.set_percent(round(project.seconds / top * 100) if top else 0)
            row.addWidget(bar)
            self.projects_box.addLayout(row)
        self.projects_empty.setVisible(not summary.projects)

    def _render_decisions(self, summary: DaySummary, tz: tzinfo | None) -> None:
        _clear(self.decisions_box)
        for gap in summary.gaps:
            self.decisions_box.addWidget(self._gap_item(gap, tz, summary.day))
        count = len(summary.gaps)
        self.decisions_count.set_state(str(count), "warning")
        self.decisions_count.setVisible(count > 0)
        self.decisions_empty.setVisible(count == 0)

    def _gap_item(self, gap: Segment, tz: tzinfo | None, day) -> QFrame:
        item = QFrame(objectName="Kpi")
        layout = QHBoxLayout(item)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        icon = QLabel()
        icon.setFixedSize(16, 16)
        icon.setPixmap(pixmap("clock", theme().color("icon/secondary"), 16))
        layout.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(text(gap_title(gap, tz), "body-medium"))
        hint = text("Нет записи — восстановите её с пометкой «оценка»", "caption")
        hint.setWordWrap(True)
        texts.addWidget(hint)
        layout.addLayout(texts, 1)
        if self._actions is not None:
            restore = Button("Восстановить", "secondary")
            restore.clicked.connect(lambda: self._actions.restore_gap(day, gap))
            layout.addWidget(restore, 0, Qt.AlignmentFlag.AlignVCenter)
        return item


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())
