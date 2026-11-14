"""История · неделя (П3 · 05): итоги недели, статус каждого дня, доля оценки,
фильтр «Только восстановленное». Подтвержденный день отмечен замком — щелчок по
нему предлагает разблокировать день (05б). Щелчок по строке открывает день."""

from collections.abc import Callable
from datetime import date, tzinfo

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from app.core.ui.controls import Button, Note
from app.core.ui.table import Column, Table
from app.core.ui.theme import set_role, theme
from app.core.ui.widgets import IconButton, StatusPill, text
from app.timetracking.day import Segment
from app.timetracking.formatting import day_short, format_duration, plural
from app.timetracking.history import DayReview, DayStatus, WeekReview
from app.timetracking.ui.history.presenters import DAY_STATUS_LABELS
from app.timetracking.ui.today.page import Kpi

COLUMNS = [
    Column("День", 150),
    Column("Шкала"),
    Column("Учтено", 110),
    Column("Оценка", 100),
    Column("Статус", 170),
    Column("", 110, Qt.AlignmentFlag.AlignRight),
]


def hour_range(days: list[DayReview], tz: tzinfo) -> tuple[float, float]:
    """Общий диапазон часов для мини-шкал недели: от раннего начала до позднего конца."""
    starts, ends = [], []
    for day in days:
        for s in day.segments:
            local_start, local_end = s.started_at.astimezone(tz), s.ended_at.astimezone(tz)
            starts.append(local_start.hour + local_start.minute / 60)
            end = local_end.hour + local_end.minute / 60
            ends.append(24.0 if local_end.date() > day.day else end)
    if not starts:
        return 9.0, 18.0
    return float(int(min(starts))), float(min(int(max(ends)) + 1, 24))


class MiniTimeline(QWidget):
    """Мини-шкала дня в строке недели: записи цветом проекта, оценки — светлее
    с пунктиром."""

    def __init__(self, segments: list[Segment], hours: tuple[float, float], tz: tzinfo):
        super().__init__()
        self.setFixedHeight(12)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.segments = segments
        self._hours, self._tz = hours, tz
        theme().changed.connect(self.update)

    def sizeHint(self) -> QSize:
        # ячейка таблицы выравнивает виджет по левому краю и дает ему sizeHint:
        # большая ширина — значит «вся доступная»
        return QSize(2000, 12)

    def minimumSizeHint(self) -> QSize:
        return QSize(60, 12)

    def _x(self, moment) -> float:
        local = moment.astimezone(self._tz)
        hour = local.hour + local.minute / 60 + local.second / 3600
        start, end = self._hours
        return min(max((hour - start) / (end - start), 0.0), 1.0) * self.width()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = theme()
        for s in self.segments:
            left = self._x(s.started_at)
            crosses_midnight = (
                s.ended_at.astimezone(self._tz).date() > s.started_at.astimezone(self._tz).date()
            )
            right = self.width() if crosses_midnight else self._x(s.ended_at)
            rect = QRectF(left + 1, 1, max(right - left - 2, 4), self.height() - 2)
            color = QColor(t.color(f"project/{s.color}"))
            if s.is_estimate:
                painter.setPen(QPen(QColor(t.color("border/brand")), 1, Qt.PenStyle.DashLine))
                painter.setBrush(QColor(t.color("bg/brand-muted")))
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
            painter.drawRoundedRect(rect, 5, 5)
        painter.end()


class WeekView(QWidget):
    def __init__(
        self,
        open_day: Callable[[date], None],
        unlock_day: Callable[[date], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._open_day = open_day
        self._unlock_day = unlock_day
        self.week: WeekReview | None = None
        self.only_estimates = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        kpis = QHBoxLayout()
        kpis.setSpacing(12)
        self.kpi_tracked = Kpi("Учтено за неделю", "numeric-large")
        self.kpi_estimate = Kpi("Оценка", "numeric-brand")
        self.kpi_confirmed = Kpi("Подтверждено", "numeric-large")
        for kpi in (self.kpi_tracked, self.kpi_estimate, self.kpi_confirmed):
            kpis.addWidget(kpi, 1)
        layout.addLayout(kpis)

        self.table = Table(COLUMNS, "Восстановленного времени нет",
                           "За эту неделю все записи измерены или добавлены вручную")  # fmt: skip
        layout.addWidget(self.table, 1)
        note = Note(
            "Подтверждённые дни защищены от случайных изменений. Чтобы исправить запись, "
            "разблокируйте день — правка сохранится в истории изменений."
        )
        layout.addWidget(note)

    def set_week(self, week: WeekReview, tz: tzinfo) -> None:
        self.week = week
        tracked = week.tracked_seconds
        working = len(week.working_days)
        self.kpi_tracked.set(
            format_duration(tracked),
            plural(working, "рабочий день", "рабочих дня", "рабочих дней"),
        )
        estimate = week.estimate_seconds
        share = round(estimate / tracked * 100) if tracked else 0
        self.kpi_estimate.set(
            format_duration(estimate) if estimate else "—",
            f"{share}% времени восстановлено" if estimate else "всё время измерено",
        )
        pending = len(week.pending)
        self.kpi_confirmed.set(
            f"{week.confirmed_count} из {working} " + ("дня" if working == 1 else "дней"),
            f"{plural(pending, 'день ждёт', 'дня ждут', 'дней ждут')} проверки"
            if pending
            else "все прошедшие дни подтверждены",
        )
        done = pending == 0 and working > 0
        set_role(self.kpi_confirmed.value, "role", "numeric-positive" if done else "numeric-large")
        self._render_rows(tz)

    def set_only_estimates(self, only: bool, tz: tzinfo) -> None:
        self.only_estimates = only
        if self.week is not None:
            self._render_rows(tz)

    def _render_rows(self, tz: tzinfo) -> None:
        days = self.week.days
        hours = hour_range(days, tz)
        rows = []
        for day in days:
            segments = day.segments
            if self.only_estimates:
                segments = [s for s in segments if s.is_estimate]
                if not segments:
                    continue
            rows.append(self._row(day, segments, hours, tz))
        self.table.set_rows(rows)

    def _row(self, day: DayReview, segments, hours, tz):
        label, tone = DAY_STATUS_LABELS[day.status]
        estimate = day.estimate_seconds
        cells = [
            text(day_short(day.day), "cell-medium"),
            MiniTimeline(segments, hours, tz),
            text(format_duration(day.tracked_seconds) if day.rows else "—", "cell"),
            text(
                format_duration(estimate) if estimate else "—",
                "body-brand" if estimate else "cell-muted",
            ),  # fmt: skip
            StatusPill(label, tone),
            self._action(day),
        ]
        return self.table.row(cells, lambda d=day.day: self._open_day(d))

    def _action(self, day: DayReview) -> QWidget:
        if day.status is DayStatus.CONFIRMED:
            lock = IconButton("lock", "Разблокировать день")
            lock.clicked.connect(lambda: self._unlock_day(day.day))
            return lock
        if day.can_confirm:
            check = Button("Проверить", "secondary")
            check.clicked.connect(lambda: self._open_day(day.day))
            return check
        return QWidget()
