"""Главное окно приложения и значок в области уведомлений.

Каркас по макетам: боковое меню 240 px (логотип, текущий таймер, разделы,
«Настройки» внизу) и область раздела справа. Разделы учета времени — подсистема
app.timetracking, раздел «Фокус» — подсистема app.focus (вкладки «Профили /
Активная сессия / История»).
"""

from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QStackedWidget,
    QStyle,
    QSystemTrayIcon,
    QWidget,
)
from sqlalchemy.orm import sessionmaker

from app.core.events import timer_events
from app.core.integration import FocusInfoFromDb
from app.core.ui.sidebar import NavSection, Sidebar
from app.core.ui.toast import Toast
from app.core.ui.widgets import EmptyState, Page
from app.focus.domain.profiles import ProfileService
from app.focus.startup import FocusStartup
from app.focus.ui.section import FocusSection
from app.timetracking.clock import Clock
from app.timetracking.module import TimeTracking
from app.timetracking.timer import TimerState
from app.timetracking.ui.controller import TimerController
from app.timetracking.ui.history.actions import HistoryActions
from app.timetracking.ui.history.page import HistoryPage
from app.timetracking.ui.long_timer import LongTimerWatcher
from app.timetracking.ui.projects.section import ProjectsSection
from app.timetracking.ui.timer_card import TimerCard
from app.timetracking.ui.today.page import TodayPage
from app.timetracking.ui.tray_panel import TrayPanel
from app.timetracking.ui.unfinished_dialog import UnfinishedSessionDialog

APP_TITLE = "NormDev — учет времени и концентрация"

# Разделы бокового меню в порядке макетов
SECTIONS = [
    NavSection("today", "Сегодня", "clock"),
    NavSection("history", "История", "history"),
    NavSection("projects", "Проекты", "folder"),
    NavSection("reports", "Отчёты", "file-text"),
    NavSection("stats", "Статистика", "chart"),
    NavSection("focus", "Фокус", "target"),
    NavSection("settings", "Настройки", "settings", bottom=True),
]
DEFAULT_SECTION = "today"


def section_stub(title: str) -> Page:
    """Раздел, который еще не реализован."""
    page = Page(title)
    page.body.addWidget(EmptyState("Раздел в разработке", "Появится в следующих версиях"))
    return page


class MainWindow(QMainWindow):
    def __init__(
        self,
        session_factory: sessionmaker,
        clock: Clock | None = None,
        *,
        focus: FocusStartup | None = None,
    ) -> None:
        super().__init__()
        self.session_factory = session_factory
        self.focus_startup = focus or FocusStartup()
        self.setWindowTitle(APP_TITLE)
        self.setMinimumSize(1024, 680)
        self.resize(1280, 800)

        self.timetracking = TimeTracking(session_factory, clock, timer_events)
        self.timer_controller = TimerController(
            self.timetracking.timer, self.timetracking.clock, self
        )
        self.timer_card = TimerCard(self.timer_controller)
        # действия с историей общие для «Истории» и «Сегодня»
        self.history_actions = HistoryActions(self.timetracking, lambda: self)

        self.sidebar = Sidebar(SECTIONS, self.timer_card)
        self.pages = QStackedWidget(objectName="Pages")
        self.page_by_section: dict[str, QWidget] = {}
        for section in SECTIONS:
            page = self._build_page(section)
            self.page_by_section[section.key] = page
            self.pages.addWidget(page)
        self.sidebar.section_selected.connect(self.show_section)

        central = QWidget(objectName="Content")
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(central)
        self.sidebar.select(DEFAULT_SECTION)

        self.tray = self._build_tray()
        self._init_timetracking_shell()

    # --- учет времени: трей, незавершенная сессия, долгий таймер ---

    def _init_timetracking_shell(self) -> None:
        controller = self.timer_controller
        self.tray_panel = TrayPanel(self.timetracking, controller)
        self.tray_panel.open_app.connect(self.show_and_raise)
        self.tray_panel.open_settings.connect(
            lambda: (self.show_and_raise(), self.show_section("settings"))
        )
        self.tray_panel.resolve_unfinished.connect(lambda: self.ask_unfinished(False))
        controller.unfinished_detected.connect(lambda: self.ask_unfinished(True))
        controller.status_changed.connect(self._update_tray_tooltip)
        self.long_timer = LongTimerWatcher(controller, self.show_toast, parent=self)
        self._update_tray_tooltip(controller.status)
        self._asked_on_start = False
        # ручные правки истории могли задеть текущую запись таймера и сводки проектов
        self.history_actions.changed.connect(controller.refresh)
        self.history_actions.changed.connect(self.projects.refresh)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._asked_on_start:
            self._asked_on_start = True
            if self.timer_controller.status.state is TimerState.UNFINISHED:
                # после отрисовки окна, чтобы диалог встал поверх него
                QTimer.singleShot(0, lambda: self.ask_unfinished(False))

    def ask_unfinished(self, after_sleep: bool) -> None:
        """Диалог «Таймер шёл, пока компьютер спал» (П2 · 08)."""
        status = self.timer_controller.status
        if status.state is not TimerState.UNFINISHED:
            return
        self.show_and_raise()
        dialog = UnfinishedSessionDialog(
            self,
            status,
            self.timer_controller.now(),
            self.timer_controller.resolve_unfinished,
            after_sleep=after_sleep,
            on_open_history=lambda: self.show_section("history"),
        )
        dialog.exec()

    def show_toast(self, title: str, message: str, actions) -> None:
        toast = Toast(title, message)
        for index, (label, callback) in enumerate(actions):
            toast.add_action(label, callback, "primary" if index == 0 else "secondary")
        toast.popup()

    def toggle_tray_panel(self) -> None:
        if self.tray_panel.isVisible():
            self.tray_panel.hide()
        else:
            self.tray_panel.show_near(self.tray.geometry())

    def _update_tray_tooltip(self, status) -> None:
        if status.state is TimerState.RUNNING:
            tip = f"Учёт идёт · {status.task_name}"
        elif status.state is TimerState.PAUSED:
            tip = f"Пауза · {status.task_name}"
        elif status.state is TimerState.UNFINISHED:
            tip = "Уточните конец прошлой сессии"
        else:
            tip = "Учёт не идёт"
        self.tray.setToolTip(f"{APP_TITLE}\n{tip}")

    def show_section(self, key: str) -> None:
        if self.sidebar.current() != key:
            self.sidebar.items[key].setChecked(True)
        page = self.page_by_section[key]
        if isinstance(page, (TodayPage, HistoryPage)):
            page.refresh()
        if self.pages.currentWidget() is page and isinstance(page, ProjectsSection):
            page.reset()  # повторный выбор раздела возвращает к его началу
        self.pages.setCurrentWidget(page)

    def _build_page(self, section: NavSection) -> QWidget:
        if section.key == "projects":
            self.projects = ProjectsSection(
                self.timetracking,
                self.timer_controller,
                FocusInfoFromDb(self.session_factory),
                open_focus=lambda: self.show_section("focus"),
            )
            return self.projects
        if section.key == "today":
            self.today = TodayPage(
                self.timetracking, self.timer_controller, actions=self.history_actions
            )
            return self.today
        if section.key == "history":
            self.history = HistoryPage(
                self.timetracking, self.timer_controller, self.history_actions
            )
            return self.history
        if section.key == "focus":
            return self._build_focus_tab()
        return section_stub(section.title)

    def _build_focus_tab(self) -> QWidget:
        startup = self.focus_startup
        self.focus_section = FocusSection(
            ProfileService(self.session_factory),
            sessions=startup.sessions,
            recovery_error=startup.error,
            recovered=startup.recovered,
        )
        self.focus_tabs = self.focus_section.tabs
        return self.focus_section

    def _build_tray(self) -> QSystemTrayIcon:
        icon = self.style().standardIcon(QStyle.SP_ComputerIcon)
        self.setWindowIcon(icon)
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip(APP_TITLE)

        menu = QMenu(self)
        # панель учета времени (П2 · 02, 03); на macOS щелчок по значку открывает меню
        panel_action = QAction("Учёт времени…", self)
        panel_action.triggered.connect(self.toggle_tray_panel)
        menu.addAction(panel_action)
        open_action = QAction("Открыть", self)
        open_action.triggered.connect(self.show_and_raise)
        quit_action = QAction("Выход", self)
        quit_action.triggered.connect(self.request_quit)
        menu.addAction(open_action)
        menu.addSeparator()
        menu.addAction(quit_action)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        return tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.Trigger:
            self.toggle_tray_panel()
        elif reason == QSystemTrayIcon.DoubleClick:
            self.show_and_raise()

    def show_and_raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def notify(self, title: str, message: str) -> None:
        self.tray.showMessage(title, message, QSystemTrayIcon.Information, 5000)

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self.focus_section.prepare_close():
            event.ignore()
            return
        self.tray.hide()
        super().closeEvent(event)

    def request_quit(self) -> None:
        if self.close():
            QApplication.quit()
