"""П6 · 03, 04, 08, 10: запуск, мягкая сессия, подтверждение завершения и итог.

Привязка к задаче из макета отложена. Подменный блокировщик явно отмечается в UI.
"""

from datetime import datetime, timedelta

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from app.core.ui.controls import Button, Card, Note, ProgressBar
from app.core.ui.dialog import ModalDialog
from app.core.ui.widgets import EmptyState, StatusPill, text
from app.focus.domain.models import EndReason, ListMode
from app.focus.domain.sessions import SessionInfo, SessionPlan

SIMULATION_TEXT = "Проверка сценария: реальные ограничения не включены. Сайты и программы доступны."


def clock_label(seconds: int) -> str:
    hours, rest = divmod(max(seconds, 0), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


class StartSessionDialog(ModalDialog):
    def __init__(self, parent, plan: SessionPlan, now: datetime, simulated: bool) -> None:
        super().__init__(
            parent, "Начать фокус?", plan.profile_name, "target", width=560, scrollable=True
        )
        self.plan = plan
        self.body.addWidget(StatusPill("Мягкий режим", "brand"), 0, Qt.AlignmentFlag.AlignLeft)
        end = (now + timedelta(minutes=plan.duration_min)).astimezone().strftime("%H:%M")
        self.body.addWidget(text(f"{plan.duration_min} мин · окончание около {end}", "heading"))
        self.body.addWidget(text("Ограничения", "heading"))
        white = plan.limits.app_mode is ListMode.WHITE
        apps_title = "Разрешённые программы (белый список)" if white else "Запрещённые программы"
        for title, values in (
            ("Запрещённые сайты", plan.limits.sites),
            (apps_title, plan.limits.apps),
        ):
            label = text(f"{title}:\n" + ("\n".join(values) or "Не выбраны"), "body")
            label.setWordWrap(True)
            self.body.addWidget(label)
        self.body.addWidget(
            Note(
                SIMULATION_TEXT
                if simulated
                else (
                    "Пользовательские программы вне белого списка будут закрываться. "
                    "Сохраните открытые документы. Системные процессы, службы и процессы "
                    "запуска TimeTracker защищены."
                    if white
                    else (
                        "Выбранные программы будут закрываться. Сохраните открытые в них документы."
                    )
                ),
                "warning",
                icon="alert-triangle",
            )
        )
        if not simulated and plan.limits.sites:
            limits_note = text(
                "Для сайтов ограничиваются указанный домен и адреса с www и m. "
                "Остальные поддомены добавьте отдельно. Уже открытые страницы может "
                "потребоваться обновить после начала сессии.",
                "body-secondary",
            )
            limits_note.setWordWrap(True)
            self.body.addWidget(limits_note)
        label = text(
            "Можно завершить досрочно с подтверждением. "
            "Рабочий таймер и время концентрации учитываются отдельно.",
            "body-secondary",
        )
        label.setWordWrap(True)
        self.body.addWidget(label)
        cancel = Button("Отмена")
        cancel.clicked.connect(self.reject)
        self.start_button = Button("Начать фокус", "primary", "play")
        self.start_button.clicked.connect(self.accept)
        self.footer_end.addWidget(cancel)
        self.footer_end.addWidget(self.start_button)


class StopSessionDialog(ModalDialog):
    def __init__(self, parent, info: SessionInfo) -> None:
        super().__init__(
            parent, "Завершить фокус досрочно?", info.profile_name, "target", width=520
        )
        self.session_id = info.id
        label = text(
            "Сессия завершится сейчас. Досрочное завершение сохранится в истории.", "body-secondary"
        )
        label.setWordWrap(True)
        self.body.addWidget(label)
        keep = Button("Продолжить фокус")
        keep.clicked.connect(self.reject)
        self.stop_button = Button("Завершить фокус", "danger")
        self.stop_button.clicked.connect(self.accept)
        self.footer_end.addWidget(keep)
        self.footer_end.addWidget(self.stop_button)


class SessionResultDialog(ModalDialog):
    def __init__(self, parent, info: SessionInfo, simulated: bool) -> None:
        super().__init__(parent, "Сессия завершена", info.profile_name, "check", width=520)
        reasons = {
            EndReason.COMPLETED: "Завершена по времени",
            EndReason.EARLY_SOFT: "Завершена досрочно",
            EndReason.RECOVERED: "Закрыта после перезапуска",
        }
        self.body.addWidget(text(reasons.get(info.end_reason, "Завершена"), "heading"))
        self.body.addWidget(text(f"Длительность: {clock_label(info.actual_seconds or 0)}", "body"))
        self.body.addWidget(
            Note(SIMULATION_TEXT if simulated else "Ограничения сняты. Сессия сохранена.")
        )
        done = Button("Готово", "primary")
        done.clicked.connect(self.accept)
        self.footer_end.addWidget(done)


class ActiveSessionView(QStackedWidget):
    stop_requested = Signal(int)
    retry_requested = Signal()

    def __init__(self, simulated: bool, parent=None) -> None:
        super().__init__(parent)
        self.info: SessionInfo | None = None
        self.empty = EmptyState("Нет активной сессии", "Выберите профиль во вкладке «Профили»")
        self.addWidget(self.empty)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(16)
        card = Card()
        header = QHBoxLayout()
        self.profile_label = text("", "heading")
        self.profile_label.setWordWrap(True)
        header.addWidget(self.profile_label, 1)
        header.addWidget(StatusPill("Мягкий режим", "brand"))
        card.body.addLayout(header)
        caption = text("Осталось", "body-secondary")
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.body.addWidget(caption)
        self.countdown = text("00:00", "numeric-display")
        self.countdown.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card.body.addWidget(self.countdown)
        self.progress = ProgressBar()
        card.body.addWidget(self.progress)
        self.timing = text("", "body-secondary")
        self.timing.setWordWrap(True)
        card.body.addWidget(self.timing)
        self.rules_label = text("", "body")
        self.rules_label.setWordWrap(True)
        card.body.addWidget(self.rules_label)
        self.stop_button = Button("Завершить досрочно")
        self.stop_button.clicked.connect(self._stop)
        card.body.addWidget(self.stop_button, 0, Qt.AlignmentFlag.AlignLeft)
        root.addWidget(card)
        root.addWidget(
            Note(
                "Пауза, остановка рабочего таймера и смена задачи не завершают сессию концентрации."
            )
        )
        if simulated:
            root.addWidget(Note(SIMULATION_TEXT, "warning", icon="alert-triangle"))
        self.retry_button = Button("Повторить")
        self.retry_button.clicked.connect(self.retry_requested.emit)
        root.addWidget(self.retry_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.retry_button.hide()
        root.addStretch(1)
        scroll.setWidget(host)
        self.addWidget(scroll)
        self.refresh(None, 0, "")

    def refresh(self, info: SessionInfo | None, remaining: int, error: str) -> None:
        self.info = info
        self.setCurrentIndex(1 if info is not None else 0)
        self.retry_button.setVisible(bool(error and info))
        if info is None:
            return
        self.profile_label.setText(info.profile_name)
        self.countdown.setText(clock_label(remaining))
        percent = (info.planned_seconds - remaining) * 100 // max(info.planned_seconds, 1)
        self.progress.set_percent(percent)
        self.timing.setText(
            f"Начало: {info.started_at.astimezone():%H:%M} · "
            f"Окончание: {info.planned_end_at.astimezone():%H:%M}"
        )
        self.rules_label.setText(
            f"Сайты: {len(info.limits.sites)} · Программы: {len(info.limits.apps)}"
        )
        if info.limits.app_mode is ListMode.WHITE:
            self.rules_label.setText(
                f"Запрещено сайтов: {len(info.limits.sites)} · "
                f"Белый список программ: {len(info.limits.apps)}"
            )

    def _stop(self) -> None:
        if self.info is not None:
            self.stop_requested.emit(self.info.id)
