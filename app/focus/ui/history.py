"""П6 · 11 «История фокуса»: сокращённый экран первой практики.

Требования: профиль, начало, фактическая длительность и причина завершения.
Основа — существующая таблица и токены П6; фильтры, задачи и журнал событий отложены.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget
from sqlalchemy.exc import SQLAlchemyError

from app.core.ui.table import Column, Table
from app.core.ui.widgets import text
from app.focus.domain.models import EndReason, ListMode
from app.focus.domain.sessions import SessionInfo, SessionService

REASONS = {
    EndReason.COMPLETED: "По времени",
    EndReason.EARLY_SOFT: "Досрочно",
    EndReason.RECOVERED: "После перезапуска",
    EndReason.PASSWORD: "По паролю",
}


def duration_label(seconds: int) -> str:
    hours, seconds = divmod(max(0, seconds), 3600)
    minutes, seconds = divmod(seconds, 60)
    parts = []
    if hours:
        parts.append(f"{hours} ч")
    if minutes:
        parts.append(f"{minutes} мин")
    if seconds or not parts:
        parts.append(f"{seconds} с")
    return " ".join(parts)


class SessionHistory(QWidget):
    def __init__(self, sessions: SessionService | None, parent=None) -> None:
        super().__init__(parent)
        self._sessions = sessions
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(16)
        self.error = text("", "error")
        self.error.setWordWrap(True)
        self.error.hide()
        root.addWidget(self.error)
        self.table = Table(
            [
                Column("Начало", 120),
                Column("Профиль"),
                Column("Длительность", 110),
                Column("Завершение"),
            ],
            "Пока нет завершённых сессий",
            "Завершите сессию — здесь появятся её длительность и результат",
        )
        root.addWidget(self.table, 1)
        caption = text("Время концентрации учитывается отдельно от рабочего.", "body-secondary")
        caption.setWordWrap(True)
        root.addWidget(caption)
        self.refresh()

    def refresh(self) -> None:
        try:
            sessions = self._sessions.history() if self._sessions else []
        except SQLAlchemyError:
            self.error.setText("Не удалось загрузить историю. Откройте вкладку ещё раз.")
            self.error.show()
            return
        self.error.hide()
        self.table.set_rows([self._row(info) for info in sessions])

    def _row(self, info: SessionInfo) -> QWidget:
        local_start = info.started_at.astimezone()
        started = text(f"{local_start:%d.%m.%Y}\n{local_start:%H:%M:%S}", "cell-secondary")
        profile = text(info.profile_name, "cell-medium")
        profile.setWordWrap(True)
        duration = text(
            duration_label(info.actual_seconds) if info.actual_seconds is not None else "—", "cell"
        )
        duration.setWordWrap(True)
        result = REASONS.get(info.end_reason, "Завершена")
        if info.simulated:
            result += "\nПроверка без ограничений"
        reason = text(result, "cell")
        reason.setWordWrap(True)
        row = self.table.row([started, profile, duration, reason])
        row.setCursor(Qt.CursorShape.ArrowCursor)
        row.setProperty("sessionId", info.id)
        tooltip = f"Начало: {local_start:%d.%m.%Y %H:%M:%S}"
        if info.ended_at:
            tooltip += f"\nОкончание: {info.ended_at.astimezone():%d.%m.%Y %H:%M:%S}"
        if info.end_reason is EndReason.RECOVERED:
            tooltip += "\nДлительность включает время до снятия ограничений при перезапуске."
        if info.limits.app_mode is ListMode.WHITE:
            tooltip += f"\nБелый список программ: {len(info.limits.apps)}"
        row.setToolTip(tooltip)
        return row
