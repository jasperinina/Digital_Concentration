"""Шкала дня (П2 · 09): записи цветом проекта, оценки — светлее с пунктиром,
пропуски — пунктирной рамкой. Часы подписаны под шкалой."""

from datetime import datetime, timedelta, tzinfo

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QToolTip, QWidget

from app.core.ui.theme import theme
from app.core.ui.widgets import text
from app.timetracking.day import Segment

DEFAULT_HOURS = (9, 18)  # рабочий день по умолчанию, расширяется под записи
BAR_HEIGHT = 40
LABEL_HEIGHT = 20


def visible_hours(segments: list[Segment], tz: tzinfo | None) -> tuple[int, int]:
    """Диапазон часов шкалы: 9–18 или шире, если записи выходят за него."""
    start, end = DEFAULT_HOURS
    for s in segments:
        local_start = s.started_at.astimezone(tz)
        local_end = s.ended_at.astimezone(tz)
        start = min(start, local_start.hour)
        end_hour = local_end.hour + (1 if local_end.minute or local_end.second else 0)
        if local_end.date() > local_start.date():
            end_hour = 24
        end = max(end, end_hour)
    return start, min(end, 24)


def segment_tooltip(segment: Segment, tz: tzinfo | None) -> str:
    span = f"{segment.started_at.astimezone(tz):%H:%M}–{segment.ended_at.astimezone(tz):%H:%M}"
    if segment.is_gap:
        return f"{span} · пропуск, нет записи"
    estimate = " · оценка" if segment.is_estimate else ""
    return f"{span} · {segment.task_name} ({segment.project_name}){estimate}"


def legend(label: str, token: str | None, dashed: bool) -> QWidget:
    """Пункт легенды шкалы: кружок цвета и подпись."""
    item = QWidget()
    layout = QHBoxLayout(item)
    layout.setContentsMargins(12, 0, 0, 0)
    layout.setSpacing(6)
    dot = QFrame()
    dot.setFixedSize(10, 10)
    border = f"1px dashed {theme().color('border/strong')}" if dashed else "none"
    fill = theme().color(token) if token else "transparent"
    dot.setStyleSheet(f"background: {fill}; border: {border}; border-radius: 5px;")
    layout.addWidget(dot)
    layout.addWidget(text(label, "caption-regular-secondary"))
    return item


class DayTimeline(QWidget):
    """Шкала дня. Щелчок по отрезку — segment_clicked (запись или пропуск)."""

    segment_clicked = Signal(object)  # Segment

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(BAR_HEIGHT + LABEL_HEIGHT + 8)
        self.setMouseTracking(True)
        self._segments: list[Segment] = []
        self._day_start: datetime | None = None
        self._tz: tzinfo | None = None
        self._hours = DEFAULT_HOURS
        theme().changed.connect(self.update)

    def set_day(self, day_start: datetime, segments: list[Segment], tz: tzinfo | None) -> None:
        self._day_start = day_start
        self._segments = segments
        self._tz = tz
        self._hours = visible_hours(segments, tz)
        self.update()

    def segments(self) -> list[Segment]:
        return self._segments

    def hours(self) -> tuple[int, int]:
        return self._hours

    # --- геометрия ---

    def _x(self, moment: datetime) -> float:
        start_hour, end_hour = self._hours
        origin = self._day_start + timedelta(hours=start_hour)
        span = (end_hour - start_hour) * 3600
        share = (moment - origin).total_seconds() / span
        return min(max(share, 0.0), 1.0) * self.width()

    def _rect(self, segment: Segment) -> QRectF:
        left = self._x(segment.started_at)
        right = self._x(segment.ended_at)
        return QRectF(left + 1, 0.5, max(right - left - 2, 3), BAR_HEIGHT - 1)

    def segment_at(self, x: float) -> Segment | None:
        for segment in self._segments:
            rect = self._rect(segment)
            if rect.left() <= x <= rect.right():
                return segment
        return None

    # --- рисование ---

    def paintEvent(self, _event) -> None:
        if self._day_start is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = theme()
        for segment in self._segments:
            rect = self._rect(segment)
            if segment.is_gap:
                pen = QPen(QColor(t.color("border/strong")), 1, Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            else:
                color = QColor(t.color(f"project/{segment.color}"))
                if segment.is_estimate:
                    color.setAlphaF(0.35)
                    painter.setPen(QPen(QColor(t.color(f"project/{segment.color}")), 1,
                                        Qt.PenStyle.DashLine))  # fmt: skip
                else:
                    painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
            painter.drawRoundedRect(rect, 6, 6)

        painter.setPen(QColor(t.color("text/tertiary")))
        font = painter.font()
        font.setPixelSize(12)
        painter.setFont(font)
        start_hour, end_hour = self._hours
        step = 1 if end_hour - start_hour <= 10 else 2
        for hour in range(start_hour, end_hour + 1, step):
            x = self._x(self._day_start + timedelta(hours=hour))
            label = f"{hour % 24:02d}:00"
            width = painter.fontMetrics().horizontalAdvance(label)
            x = min(max(x - width / 2, 0), self.width() - width)
            painter.drawText(QPointF(x, BAR_HEIGHT + LABEL_HEIGHT), label)
        painter.end()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= BAR_HEIGHT:
            segment = self.segment_at(event.position().x())
            if segment is not None:
                self.segment_clicked.emit(segment)
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event) -> None:
        segment = self.segment_at(event.position().x())
        clickable = segment is not None and event.position().y() <= BAR_HEIGHT
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor
        )
        if segment is not None and event.position().y() <= BAR_HEIGHT:
            QToolTip.showText(event.globalPosition().toPoint(), segment_tooltip(segment, self._tz))
        else:
            QToolTip.hideText()
        super().mouseMoveEvent(event)
