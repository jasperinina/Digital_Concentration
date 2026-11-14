"""Тема оформления по токенам макетов Figma (коллекция Color, режимы Light и Dark).

Имена токенов совпадают с переменными Figma (bg/app, text/secondary, …), поэтому
значение из макета находится поиском по имени. Цвета в коде виджетов не задаются:
виджет получает роль (свойство role) или берет токен из текущей темы.

Тема по умолчанию следует системе (правило со страницы «Спецификации»).
"""

import re
from enum import StrEnum

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget

FONT_FAMILY = '"Inter", "Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Helvetica Neue"'

# Значения, отмеченные «нет в макете», в выгрузке переменных не встретились и подобраны
# по соседним токенам; сверить с коллекцией Color при следующем проходе по макетам.
LIGHT: dict[str, str] = {
    "bg/app": "#ffffff",
    "bg/subtle": "#f6f7f9",
    "bg/muted": "#eef0f3",
    "bg/hover": "#eef0f3",
    "bg/backdrop": "#f6f7f9",  # нет в макете
    "bg/brand": "#4f4fd6",
    "bg/brand-muted": "#e2e3ff",
    "bg/brand-subtle": "#f0f0ff",
    "bg/positive": "#22a35a",
    "bg/positive-subtle": "#ecfdf3",
    "bg/warning": "#f59e0b",
    "bg/warning-subtle": "#fff8eb",
    "bg/danger": "#dc2626",
    "bg/danger-subtle": "#fef2f2",
    "bg/brand-hover": "#4343c0",  # нет в макете
    "bg/danger-hover": "#c81e1e",  # нет в макете
    "bg/scrim": "rgba(16, 24, 40, 92)",  # Scrim 36 % («Спецификации»)
    "text/primary": "#1b1e24",
    "text/secondary": "#5a6270",
    "text/tertiary": "#79818f",
    "text/disabled": "#a3aab6",
    "text/brand": "#4f4fd6",
    "text/on-brand": "#ffffff",
    "text/positive": "#166534",
    "text/warning": "#b45309",
    "text/danger": "#b91c1c",
    "icon/primary": "#2d323b",
    "icon/secondary": "#79818f",
    "icon/brand": "#4f4fd6",
    "icon/on-brand": "#ffffff",
    "icon/positive": "#22a35a",  # нет в макете
    "icon/warning": "#d97706",  # нет в макете
    "icon/danger": "#dc2626",
    "border/default": "#e2e5ea",
    "border/strong": "#cdd2da",
    "border/brand": "#4f4fd6",  # нет в макете
    "border/focus": "#6366ea",
    "data/idle": "#e2e5ea",
    "data/disputed": "#d97706",
    "project/indigo": "#6366ea",
    "project/teal": "#14b8a6",
    "project/orange": "#f97316",
    "project/pink": "#ec4899",
    # Snackbar — инверсные цвета (П3 · 07); нет в макете, подобраны по токенам темной темы
    "bg/inverse": "#1b1e24",
    "text/inverse": "#ffffff",
    "text/brand-inverse": "#a5a6fb",
    "icon/inverse": "#a3aab6",
    "icon/inverse-positive": "#6cd59a",
}

DARK: dict[str, str] = {
    **LIGHT,
    "bg/app": "#1b1e24",
    "bg/subtle": "#121419",
    "bg/muted": "#2d323b",
    "bg/hover": "#23272f",
    "bg/backdrop": "#121419",
    "bg/brand": "#6366ea",
    "bg/brand-muted": "#2f2f75",
    "bg/brand-subtle": "#1c1b45",
    "bg/positive-subtle": "#0e2a1a",
    "bg/warning-subtle": "#2e2208",
    "bg/danger-subtle": "#2c1214",  # нет в макете
    "bg/brand-hover": "#5254d8",  # нет в макете
    "bg/scrim": "rgba(0, 0, 0, 120)",  # нет в макете
    "text/primary": "#f6f7f9",
    "text/secondary": "#a3aab6",
    "text/tertiary": "#79818f",
    "text/disabled": "#5a6270",
    "text/brand": "#a5a6fb",
    "text/positive": "#6cd59a",
    "text/warning": "#fbc65c",
    "text/danger": "#f87171",  # нет в макете
    "icon/primary": "#eef0f3",
    "icon/secondary": "#a3aab6",
    "icon/brand": "#a5a6fb",
    "icon/positive": "#6cd59a",
    "icon/warning": "#fbc65c",
    "icon/danger": "#f87171",  # нет в макете
    "border/default": "#2d323b",
    "border/strong": "#434a56",
    "border/brand": "#8183f4",
    "border/focus": "#8183f4",  # нет в макете
    "data/idle": "#434a56",
    "bg/inverse": "#eef0f3",
    "text/inverse": "#1b1e24",
    "text/brand-inverse": "#4f4fd6",
    "icon/inverse": "#5a6270",
    "icon/inverse-positive": "#22a35a",
}


class ThemeMode(StrEnum):
    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


# Текстовые стили макета: роль → (размер, насыщенность, токен цвета)
TEXT_ROLES: dict[str, tuple[int, int, str]] = {
    "display": (28, 600, "text/primary"),
    "title": (20, 600, "text/primary"),
    "heading": (16, 600, "text/primary"),
    "body": (14, 400, "text/primary"),
    "body-medium": (14, 500, "text/primary"),
    "body-secondary": (14, 400, "text/secondary"),
    "caption": (12, 400, "text/tertiary"),
    "caption-secondary": (12, 500, "text/secondary"),
    "numeric": (20, 600, "text/primary"),
    "numeric-disabled": (20, 600, "text/disabled"),
    "nav": (14, 500, "text/secondary"),
    "nav-active": (14, 600, "text/brand"),
    # тона индикатора Status
    "status-neutral": (12, 500, "text/secondary"),
    "status-positive": (12, 500, "text/positive"),
    "status-warning": (12, 500, "text/warning"),
    "status-brand": (12, 500, "text/brand"),
    "label": (14, 500, "text/primary"),  # подпись поля формы
    "help": (12, 400, "text/tertiary"),  # пояснение под полем
    "error": (12, 400, "text/danger"),
    "column": (12, 500, "text/tertiary"),  # заголовок столбца таблицы
    "cell": (14, 400, "text/primary"),
    "cell-medium": (14, 500, "text/primary"),
    "cell-secondary": (14, 400, "text/secondary"),
    "cell-muted": (14, 400, "text/tertiary"),
    "caption-regular-secondary": (12, 400, "text/secondary"),
    "caption-danger": (12, 400, "text/danger"),
    "menu": (14, 400, "text/primary"),
    "menu-danger": (14, 400, "text/danger"),
    "numeric-large": (20, 600, "text/primary"),
    "numeric-brand": (20, 600, "text/brand"),
    "numeric-warning": (20, 600, "text/warning"),
    "numeric-muted": (20, 600, "text/secondary"),
    "numeric-display": (28, 600, "text/primary"),
    "overline": (11, 600, "text/tertiary"),
    "body-inverse": (14, 400, "text/inverse"),
    "numeric-positive": (20, 600, "text/positive"),
    "body-brand": (14, 500, "text/brand"),
    "caption-warning": (12, 500, "text/warning"),
    "caption-positive": (12, 500, "text/positive"),
    "body-positive": (14, 500, "text/positive"),
    "body-warning": (14, 400, "text/warning"),
}

# Индикатор Status: тон → (фон, точка)
STATUS_TONES: dict[str, tuple[str, str]] = {
    "neutral": ("bg/muted", "border/strong"),
    "positive": ("bg/positive-subtle", "bg/positive"),
    "warning": ("bg/warning-subtle", "bg/warning"),
    "brand": ("bg/brand-muted", "bg/brand"),
}

STYLESHEET = """
QWidget {
    font-family: %(font)s;
    font-size: 14px;
    color: {text/primary};
}
QMainWindow, QWidget#Content, QStackedWidget#Pages {
    background: {bg/app};
}
QWidget#Sidebar {
    background: {bg/subtle};
    border-right: 1px solid {border/default};
}
QFrame#TimerCard {
    background: {bg/app};
    border: 1px solid {border/default};
    border-radius: 12px;
}
QPushButton[nav="true"] {
    background: transparent;
    border: none;
    border-radius: 8px;
}
QPushButton[nav="true"]:hover {
    background: {bg/hover};
}
QPushButton[nav="true"]:checked {
    background: {bg/brand-muted};
}
QPushButton[nav="true"]:focus {
    outline: none;
}
QToolButton[iconButton="true"] {
    background: transparent;
    border: none;
    border-radius: 6px;
}
QToolButton[iconButton="true"]:hover {
    background: {bg/hover};
}
QFrame#FocusIndicator {
    background: {bg/brand-subtle};
    border-radius: 6px;
}

/* Button: Primary, Secondary, Ghost, Danger */
QPushButton[kind] {
    border-radius: 8px;
    padding: 8px 16px;
    font-weight: 500;
    min-height: 20px;
}
QPushButton[kind="primary"] { background: {bg/brand}; color: {text/on-brand}; border: none; }
QPushButton[kind="primary"]:hover { background: {bg/brand-hover}; }
QPushButton[kind="secondary"] {
    background: {bg/app}; color: {text/primary}; border: 1px solid {border/strong};
    padding: 7px 15px;
}
QPushButton[kind="secondary"]:hover { background: {bg/hover}; }
QPushButton[kind="ghost"] { background: transparent; color: {text/primary}; border: none; }
QPushButton[kind="ghost"]:hover { background: {bg/hover}; }
QPushButton[kind="danger"] { background: {bg/danger}; color: {text/on-brand}; border: none; }
QPushButton[kind="danger"]:hover { background: {bg/danger-hover}; }
QPushButton[kind]:disabled { background: {bg/muted}; color: {text/disabled}; border: none; }
QPushButton[kind]:focus { outline: none; }

/* Input, Select, Search */
QLineEdit, QComboBox, QDateEdit {
    background: {bg/app};
    border: 1px solid {border/strong};
    border-radius: 8px;
    padding: 8px 12px;
    color: {text/primary};
    selection-background-color: {bg/brand-muted};
    selection-color: {text/primary};
}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus {
    border: 2px solid {border/focus}; padding: 7px 11px;
}
QLineEdit[invalid="true"] { border: 1px solid {bg/danger}; }
QLineEdit[search="true"] { padding-left: 36px; }
QLineEdit[search="true"]:focus { padding-left: 35px; }
QComboBox::drop-down, QDateEdit::drop-down { border: none; width: 28px; }
QComboBox::down-arrow, QDateEdit::down-arrow { image: none; }
QComboBox QAbstractItemView {
    background: {bg/app};
    border: 1px solid {border/default};
    border-radius: 8px;
    padding: 4px;
    outline: none;
    selection-background-color: {bg/hover};
    selection-color: {text/primary};
}

/* Календарь даты (П3 · 04в) */
QCalendarWidget QWidget#qt_calendar_navigationbar { background: {bg/app}; }
QCalendarWidget QToolButton {
    background: transparent; color: {text/primary}; border: none; font-weight: 600;
    padding: 4px 8px;
}
QCalendarWidget QToolButton:hover { background: {bg/hover}; border-radius: 6px; }
QCalendarWidget QAbstractItemView {
    background: {bg/app}; color: {text/primary}; outline: none;
    selection-background-color: {bg/brand}; selection-color: {text/on-brand};
}
QCalendarWidget QAbstractItemView:disabled { color: {text/disabled}; }

/* Segmented control */
QFrame#Segmented { background: {bg/muted}; border-radius: 8px; }
QPushButton[segment="true"] {
    background: transparent; border: none; border-radius: 6px;
    padding: 4px 12px; color: {text/secondary}; font-weight: 500;
}
QPushButton[segment="true"][compact="true"] { padding: 4px 6px; }
QPushButton[segment="true"]:checked { background: {bg/app}; color: {text/primary}; }
QPushButton[segment="true"]:focus { outline: none; }

/* Option card */
QFrame#OptionCard {
    background: {bg/app}; border: 1px solid {border/default}; border-radius: 12px;
}
QFrame#OptionCard[checked="true"] {
    background: {bg/brand-subtle}; border: 1px solid {border/brand};
}
/* размер индикатора с рамкой — 16 px; радиус не больше половины, иначе Qt его не рисует */
QRadioButton::indicator {
    width: 14px; height: 14px; border-radius: 8px;
    border: 1px solid {border/strong}; background: {bg/app};
}
QRadioButton::indicator:checked {
    width: 6px; height: 6px; border: 5px solid {bg/brand}; background: {bg/app};
}

/* Toast */
QFrame#Toast {
    background: {bg/app}; border: 1px solid {border/default}; border-radius: 12px;
}

/* Трей */
QFrame#TrayPanel {
    background: {bg/app}; border: 1px solid {border/default}; border-radius: 12px;
}
QFrame[taskRow="true"] { background: transparent; border-radius: 8px; }
QFrame[taskRow="true"][hovered="true"] { background: {bg/subtle}; }
QFrame[taskRow="true"][selected="true"] { background: {bg/brand-subtle}; }
QLabel[kbd="true"] {
    border: 1px solid {border/strong}; border-radius: 4px; padding: 1px 5px;
    font-size: 11px; color: {text/secondary};
}

/* Шкала и плитки «Сегодня» */
QFrame#Kpi {
    background: {bg/app}; border: 1px solid {border/default}; border-radius: 12px;
}

/* Card, Note, таблица */
QFrame#Card {
    background: {bg/app};
    border: 1px solid {border/default};
    border-radius: 12px;
}
QFrame[note="info"] { background: {bg/subtle}; border-radius: 12px; }
QFrame[note="warning"] { background: {bg/warning-subtle}; border-radius: 12px; }
QFrame#TableHeader { background: transparent; }
QFrame[tableRow="true"] {
    background: transparent;
    border: none;
    border-top: 1px solid {border/default};
}
QFrame[tableRow="true"][hovered="true"] { background: {bg/subtle}; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: {border/strong}; border-radius: 3px; min-height: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

/* История (П3): строки записей, пропуски, длинные записи, нижняя строка раздела */
QFrame[historyRow] { background: transparent; border: 1px solid transparent; border-radius: 8px; }
QFrame[historyRow="entry"][hovered="true"], QFrame[historyRow="entry"]:focus {
    background: {bg/subtle};
}
QFrame[historyRow="gap"] { background: {bg/brand-subtle}; border: 1px dashed {border/brand}; }
QFrame[historyRow="long"] { background: {bg/warning-subtle}; }
QFrame#PageFooter { background: {bg/subtle}; border: none; border-top: 1px solid {border/default}; }
QFrame#Snackbar { background: {bg/inverse}; border-radius: 8px; }
QPushButton[snackbarAction="true"] {
    background: transparent; border: none; color: {text/brand-inverse}; font-weight: 600;
    padding: 2px 4px;
}
QToolButton[snackbarClose="true"] { background: transparent; border: none; padding: 2px; }

/* Dialog */
QFrame#DialogCard {
    background: {bg/app};
    border: 1px solid {border/default};
    border-radius: 12px;
}
QFrame#DialogFooter {
    background: {bg/subtle};
    border-top: 1px solid {border/default};
    border-bottom-left-radius: 12px;
    border-bottom-right-radius: 12px;
}
QFrame[dialogIcon] { border-radius: 20px; }
QFrame[dialogIcon="brand"] { background: {bg/brand-subtle}; }
QFrame[dialogIcon="danger"] { background: {bg/danger-subtle}; }
QFrame[dialogIcon="warning"] { background: {bg/warning-subtle}; }

/* Menu */
QMenu {
    background: {bg/app};
    border: 1px solid {border/default};
    border-radius: 8px;
    padding: 4px;
}
QMenu::separator { height: 1px; background: {border/default}; margin: 2px 0; }
QWidget#MenuItem { border-radius: 6px; }
QWidget#MenuItem[hovered="true"] { background: {bg/hover}; }
QToolTip {
    background: {text/primary}; color: {bg/app}; border: none; padding: 4px 8px;
    border-radius: 6px;
}
%(roles)s
%(tones)s
"""


def _role_rules() -> str:
    return "\n".join(
        f'QLabel[role="{role}"] {{ font-size: {size}px; font-weight: {weight}; '
        f"color: {{{token}}}; background: transparent; }}"
        for role, (size, weight, token) in TEXT_ROLES.items()
    )


def _tone_rules() -> str:
    return "\n".join(
        f'QFrame[status="{tone}"] {{ background: {{{bg}}}; border-radius: 12px; }}\n'
        f'QFrame[status="{tone}"] QFrame#StatusDot {{ background: {{{dot}}}; border-radius: 4px; }}'
        for tone, (bg, dot) in STATUS_TONES.items()
    )


_TOKEN = re.compile(r"\{([a-z\-]+/[a-z\-]+)\}")


def build_stylesheet(tokens: dict[str, str]) -> str:
    template = STYLESHEET % {"font": FONT_FAMILY, "roles": _role_rules(), "tones": _tone_rules()}
    return _TOKEN.sub(lambda m: tokens[m.group(1)], template)


def set_role(widget: QWidget, name: str, value: str) -> None:
    """Меняет динамическое свойство, по которому QSS выбирает оформление, и
    пересчитывает стиль (без этого Qt не применит новое правило)."""
    if widget.property(name) == value:
        return
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class ThemeManager(QObject):
    """Текущая тема приложения. Виджеты, рисующие цвет сами (иконки, шкалы),
    подписываются на changed и перерисовываются."""

    changed = Signal()

    def __init__(self, mode: ThemeMode = ThemeMode.SYSTEM) -> None:
        super().__init__()
        self._mode = mode
        self._tokens = LIGHT
        hints = QGuiApplication.styleHints()
        hints.colorSchemeChanged.connect(lambda _scheme: self._apply())

    @property
    def mode(self) -> ThemeMode:
        return self._mode

    @property
    def is_dark(self) -> bool:
        return self._tokens is DARK

    def set_mode(self, mode: ThemeMode) -> None:
        self._mode = mode
        self._apply()

    def color(self, token: str) -> str:
        return self._tokens[token]

    def install(self, app: QApplication) -> None:
        # Fusion выглядит одинаково на Windows и macOS (требование НФТ-1)
        app.setStyle("Fusion")
        self._apply()

    def _apply(self) -> None:
        dark = self._mode is ThemeMode.DARK or (
            self._mode is ThemeMode.SYSTEM
            and QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        )
        self._tokens = DARK if dark else LIGHT
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setStyleSheet(build_stylesheet(self._tokens))
        self.changed.emit()


_manager: ThemeManager | None = None


def theme() -> ThemeManager:
    """Общий экземпляр темы (создается при первом обращении, нужен QApplication)."""
    global _manager
    if _manager is None:
        _manager = ThemeManager()
    return _manager
