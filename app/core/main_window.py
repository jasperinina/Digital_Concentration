"""Главное окно приложения и значок в области уведомлений.

Каркас по макетам: боковое меню 240 px (логотип, текущий таймер, разделы,
«Настройки» внизу) и область раздела справа. Разделы учета времени — подсистема
app.timetracking, раздел «Фокус» — подсистема app.focus (вкладки «Профили /
Активная сессия / История»).
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QStackedWidget,
    QStyle,
    QSystemTrayIcon,
    QTabWidget,
    QWidget,
)
from sqlalchemy.orm import sessionmaker

from app.core.events import timer_events
from app.core.integration import FocusInfoFromDb
from app.core.ui.sidebar import NavSection, Sidebar
from app.core.ui.widgets import EmptyState, Page
from app.timetracking.clock import Clock
from app.timetracking.module import TimeTracking
from app.timetracking.ui.controller import TimerController
from app.timetracking.ui.projects.section import ProjectsSection
from app.timetracking.ui.timer_card import TimerCard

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


def placeholder(text: str) -> QWidget:
    label = QLabel(text)
    label.setAlignment(Qt.AlignCenter)
    label.setStyleSheet("color: palette(placeholder-text)")
    return label


def section_stub(title: str) -> Page:
    """Раздел, который еще не реализован."""
    page = Page(title)
    page.body.addWidget(EmptyState("Раздел в разработке", "Появится в следующих версиях"))
    return page


class MainWindow(QMainWindow):
    def __init__(self, session_factory: sessionmaker, clock: Clock | None = None) -> None:
        super().__init__()
        self.session_factory = session_factory
        self.setWindowTitle(APP_TITLE)
        self.setMinimumSize(1024, 680)
        self.resize(1280, 800)

        self.timetracking = TimeTracking(session_factory, clock, timer_events)
        self.timer_controller = TimerController(
            self.timetracking.timer, self.timetracking.clock, self
        )
        self.timer_card = TimerCard(self.timer_controller)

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

    def show_section(self, key: str) -> None:
        if self.sidebar.current() != key:
            self.sidebar.items[key].setChecked(True)
        page = self.page_by_section[key]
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
        if section.key == "focus":
            page = Page(section.title)
            page.body.addWidget(self._build_focus_tab())
            return page
        return section_stub(section.title)

    def _build_focus_tab(self) -> QWidget:
        self.focus_tabs = QTabWidget()
        self.focus_tabs.addTab(placeholder("Профили концентрации"), "Профили")
        self.focus_tabs.addTab(placeholder("Нет активной сессии"), "Активная сессия")
        self.focus_tabs.addTab(placeholder("История сессий"), "История")
        return self.focus_tabs

    def _build_tray(self) -> QSystemTrayIcon:
        icon = self.style().standardIcon(QStyle.SP_ComputerIcon)
        self.setWindowIcon(icon)
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip(APP_TITLE)

        menu = QMenu(self)
        open_action = QAction("Открыть", self)
        open_action.triggered.connect(self.show_and_raise)
        quit_action = QAction("Выход", self)
        quit_action.triggered.connect(QApplication.quit)
        menu.addAction(open_action)
        menu.addSeparator()
        menu.addAction(quit_action)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        return tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_and_raise()

    def show_and_raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def notify(self, title: str, message: str) -> None:
        self.tray.showMessage(title, message, QSystemTrayIcon.Information, 5000)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.tray.hide()
        super().closeEvent(event)
