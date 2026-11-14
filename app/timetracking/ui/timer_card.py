"""Плашка текущего таймера в боковом меню (рамка «Current timer» в макетах).

Состояния:
- учет не идет — «Учёт не идёт», 0:00:00 бледным, «Выберите задачу»;
- учет идет — «Учёт идёт», время отрезка, точка цвета проекта и задача, кнопка паузы;
- пауза — «Пауза», время до паузы, кнопка продолжения;
- незавершенная сессия — «Не завершена», просьба уточнить конец (диалог П2 · 08).

Под таймером может показываться индикатор фокус-сессии («Фокус · до 15:20»): его
текст задает подсистема концентрации через set_focus_indicator.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.core.ui.icons import pixmap
from app.core.ui.theme import set_role, theme
from app.core.ui.widgets import IconButton, StatusPill, text
from app.timetracking.formatting import format_clock
from app.timetracking.timer import TimerState, TimerStatus
from app.timetracking.ui.controller import TimerController

# состояние → (подпись, тон индикатора Status)
STATE_LABELS: dict[TimerState, tuple[str, str]] = {
    TimerState.STOPPED: ("Учёт не идёт", "neutral"),
    TimerState.RUNNING: ("Учёт идёт", "positive"),
    TimerState.PAUSED: ("Пауза", "warning"),
    TimerState.UNFINISHED: ("Не завершена", "warning"),
}


class TimerCard(QFrame):
    def __init__(self, controller: TimerController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TimerCard")
        self._controller = controller

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(6)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.status_pill = StatusPill()
        self.pause_button = IconButton("pause", "Пауза")
        self.pause_button.clicked.connect(controller.toggle_pause)
        row.addWidget(self.status_pill)
        row.addStretch(1)
        row.addWidget(self.pause_button)
        root.addLayout(row)

        self.clock_label = text("0:00:00", "numeric-disabled")
        root.addWidget(self.clock_label)

        task_row = QHBoxLayout()
        task_row.setContentsMargins(0, 0, 0, 0)
        task_row.setSpacing(6)
        self.project_dot = QLabel()
        self.project_dot.setFixedSize(8, 8)
        self.task_label = text("", "caption")
        self.task_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        task_row.addWidget(self.project_dot)
        task_row.addWidget(self.task_label, 1)
        root.addLayout(task_row)

        self.focus_indicator = self._build_focus_indicator()
        root.addWidget(self.focus_indicator)

        controller.status_changed.connect(self._render)
        controller.tick.connect(self._render_clock)
        # подписка методом, а не лямбдой: PySide отключает ее при удалении виджета
        theme().changed.connect(self._on_theme_changed)
        self._render(controller.status)

    def set_focus_indicator(self, label: str | None) -> None:
        """Показывает «Фокус · до 15:20» под таймером; None — скрыть.
        Время фокуса показывается отдельно и не прибавляется к учтенному."""
        self._focus_text.setText(label or "")
        self.focus_indicator.setVisible(bool(label))

    def _on_theme_changed(self) -> None:
        self._render(self._controller.status)

    def _build_focus_indicator(self) -> QFrame:
        frame = QFrame(objectName="FocusIndicator")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(6)
        self._focus_icon = QLabel()
        self._focus_icon.setFixedSize(14, 14)
        self._focus_text = text("", "status-brand")
        layout.addWidget(self._focus_icon)
        layout.addWidget(self._focus_text, 1)
        frame.setVisible(False)
        return frame

    def _render(self, status: TimerStatus) -> None:
        label, tone = STATE_LABELS[status.state]
        self.status_pill.set_state(label, tone)

        has_task = status.task_name is not None
        if status.state is TimerState.UNFINISHED:
            self.task_label.setText("Уточните, когда закончилась сессия")
        elif has_task:
            self.task_label.setText(status.task_name)
        else:
            self.task_label.setText("Выберите задачу")
        self.task_label.setToolTip(
            f"{status.project_name} / {status.task_name}" if has_task else ""
        )
        active = status.state in (TimerState.RUNNING, TimerState.PAUSED)
        set_role(self.task_label, "role", "caption-secondary" if active else "caption")
        self.project_dot.setVisible(active and status.project_color is not None)
        if status.project_color:
            color = theme().color(f"project/{status.project_color}")
            self.project_dot.setStyleSheet(f"background: {color}; border-radius: 4px;")

        self.pause_button.setVisible(active)
        if status.state is TimerState.PAUSED:
            self.pause_button.set_icon_name("play", "Продолжить")
        else:
            self.pause_button.set_icon_name("pause", "Пауза")

        self._focus_icon.setPixmap(pixmap("target", theme().color("icon/brand"), 14))
        self._render_clock()

    def _render_clock(self) -> None:
        status = self._controller.status
        self.clock_label.setText(format_clock(self._controller.elapsed_seconds()))
        idle = status.state in (TimerState.STOPPED, TimerState.UNFINISHED)
        set_role(self.clock_label, "role", "numeric-disabled" if idle else "numeric")
