"""Диалог незавершенной сессии (П2 · 08, ФТ-6, гипотеза H12).

Запись осталась открытой: приложение закрыли, компьютер уснул или случился сбой.
Пользователь выбирает конец сессии; по умолчанию — время последней активности.
Третий вариант — учесть все до текущего момента — сопровождается предупреждением
о большом остатке.
"""

from collections.abc import Callable
from datetime import datetime, timedelta, tzinfo

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QVBoxLayout, QWidget

from app.core.ui.controls import Button
from app.core.ui.dialog import ModalDialog
from app.core.ui.forms import OptionCard, TextField
from app.core.ui.theme import theme
from app.core.ui.widgets import text
from app.timetracking.errors import TimeTrackingError
from app.timetracking.formatting import format_duration, relative_day
from app.timetracking.timer import TimerStatus


def time_of_day_in_session(
    value: str, started_at: datetime, now: datetime, tz: tzinfo | None = None
) -> datetime:
    """«18:42» (местное время, tz) → момент внутри сессии: последний такой момент
    не позже now и позже начала. Сессия может начаться вчера — дата подбирается сама.
    ValueError — если время не разобрано или не попадает в сессию."""
    try:
        hours, minutes = (int(part) for part in value.strip().replace(".", ":").split(":"))
        if not (0 <= hours < 24 and 0 <= minutes < 60):
            raise ValueError
    except ValueError as exc:
        raise ValueError("Укажите время в формате ЧЧ:ММ") from exc
    local_now = now.astimezone(tz)
    candidate = local_now.replace(hour=hours, minute=minutes, second=0, microsecond=0)
    while candidate > now:
        candidate -= timedelta(days=1)
    if candidate <= started_at:
        raise ValueError("Время окончания должно быть позже начала сессии")
    return candidate


class SessionBar(QWidget):
    """Шкала сессии: от начала до последней активности — цветом, дальше — серым."""

    def __init__(self, started_at: datetime, last_seen: datetime, now: datetime, parent=None):
        super().__init__(parent)
        self.setFixedHeight(24)
        total = max((now - started_at).total_seconds(), 1)
        self._share = min(max((last_seen - started_at).total_seconds() / total, 0.0), 1.0)
        theme().changed.connect(self.update)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect = QRectF(self.rect())
        painter.setBrush(QColor(theme().color("data/idle")))
        painter.drawRoundedRect(rect, 6, 6)
        if self._share > 0:
            filled = QRectF(rect)
            filled.setWidth(max(rect.width() * self._share, 12))
            painter.setBrush(QColor(theme().color("project/indigo")))
            painter.drawRoundedRect(filled, 6, 6)
        painter.end()


class UnfinishedSessionDialog(ModalDialog):
    """Закрытие без ответа оставляет запись открытой: учет не продолжится, а плашка
    в меню и трей напоминают уточнить конец сессии."""

    def __init__(
        self,
        parent: QWidget | None,
        status: TimerStatus,
        now: datetime,
        resolve: Callable[[datetime], bool],
        after_sleep: bool = False,
        on_open_history: Callable[[], None] | None = None,
    ) -> None:
        local_now = now.astimezone()
        started = status.started_at.astimezone(local_now.tzinfo)
        last_seen = max(status.last_seen_at or status.started_at, status.started_at)
        last_seen_local = last_seen.astimezone(local_now.tzinfo)
        when = relative_day(started, local_now)
        super().__init__(
            parent,
            "Таймер шёл, пока компьютер спал" if after_sleep else "Таймер остался включённым",
            f"«{status.task_name}» · запущен {when} в {started:%H:%M}. "
            f"Последняя активность — {last_seen_local:%H:%M}.",
            icon="clock",
            width=560,
        )
        self.subtitle_label.setWordWrap(True)
        self._status = status
        self._now = now
        self._resolve = resolve

        bar_box = QVBoxLayout()
        bar_box.setSpacing(6)
        bar_box.addWidget(SessionBar(status.started_at, last_seen, now))
        scale = QHBoxLayout()
        scale.addWidget(text(f"{started:%H:%M}", "caption"))
        scale.addStretch(1)
        scale.addWidget(text(f"{last_seen_local:%H:%M}", "caption"))
        scale.addStretch(1)
        scale.addWidget(text("сон" if after_sleep else "нет данных", "caption"))
        scale.addStretch(1)
        scale.addWidget(text(f"{local_now:%H:%M}", "caption"))
        bar_box.addLayout(scale)
        self.body.addLayout(bar_box)

        counted = (last_seen - status.started_at).total_seconds()
        self.at_last_seen = OptionCard(
            f"Закончить в {last_seen_local:%H:%M}",
            f"Время последней активности · учтётся {format_duration(counted)}",
            badge="Рекомендуем",
        )
        self.custom = OptionCard(
            "Указать время окончания", "Например, если работали без компьютера"
        )
        self.custom_time = TextField("", "ЧЧ:ММ")
        self.custom_time.setFixedWidth(120)
        self.custom_time.setVisible(False)
        self.custom.extra.addWidget(self.custom_time)
        extra = (now - last_seen).total_seconds()
        self.until_now = OptionCard(
            f"Учесть всё до {local_now:%H:%M}",
            f"+{format_duration(extra)} — выберите, только если это правда работа",
        )
        # переключатели лежат в разных карточках, поэтому взаимоисключение — группой
        self._choices = QButtonGroup(self)
        for card in (self.at_last_seen, self.custom, self.until_now):
            self._choices.addButton(card.radio)
            self.body.addWidget(card)
            card.selected.connect(self._sync)
        self.at_last_seen.set_checked()

        if on_open_history is not None:
            history = Button("Открыть историю", "ghost", icon="history")
            history.clicked.connect(lambda: (self.reject(), on_open_history()))
            self.footer_start.addWidget(history)
        self.save_button = Button("Сохранить", "primary")
        self.save_button.clicked.connect(self.submit)
        self.footer_end.addWidget(self.save_button)
        self._last_seen = last_seen

    def chosen_end(self) -> datetime:
        if self.at_last_seen.is_checked():
            if self._last_seen <= self._status.started_at:
                raise ValueError("Активности после старта не было — укажите время окончания")
            return self._last_seen
        if self.until_now.is_checked():
            return self._now
        return time_of_day_in_session(self.custom_time.value(), self._status.started_at, self._now)

    def submit(self) -> None:
        try:
            ended_at = self.chosen_end()
        except ValueError as exc:
            self.custom.set_checked()
            self.custom_time.set_error(str(exc))
            return
        try:
            ok = self._resolve(ended_at)
        except TimeTrackingError as exc:
            self.custom_time.set_error(str(exc))
            return
        if ok:
            self.accept()

    def _sync(self) -> None:
        self.custom_time.setVisible(self.custom.is_checked())
        if self.custom.is_checked():
            self.custom_time.line.setFocus()
